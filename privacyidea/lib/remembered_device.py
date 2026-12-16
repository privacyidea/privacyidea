# SPDX-FileCopyrightText: (C) 2026 NetKnights GmbH <https://netknights.it>
#
# SPDX-License-Identifier: AGPL-3.0-or-later
#
# This code is free software; you can redistribute it and/or
# modify it under the terms of the GNU AFFERO GENERAL PUBLIC LICENSE
# as published by the Free Software Foundation; either
# version 3 of the License, or any later version.
#
# This code is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the
# GNU AFFERO GENERAL PUBLIC LICENSE for more details.
#
# You should have received a copy of the GNU Affero General Public
# License along with this program.  If not, see <http://www.gnu.org/licenses/>.
"""
This module implements persistent ("remember this device") authentication
devices using a rotating-token scheme.

A device is represented by a cookie of the form ``series_id:counter``. The
``series_id`` identifies the row in the ``remembered_devices`` table, which stores
its SHA-256 digest (see :func:`hash_series_id`); the ``counter``
is bumped on every use, both in the cookie and in the database. If a request
presents a valid ``series_id`` with a stale ``counter``, the token has been
replayed - a sign the cookie was stolen - so the whole series is deleted and
authentication fails.

The cookie never carries the API key. A device is bound to a specific API
client via ``client_id``, which is matched against ``g.client_id`` (set by the
API-key middleware) on every validation.
"""
import enum
import hashlib
import logging
import re
import secrets
from collections.abc import Callable
from datetime import datetime, timedelta
from typing import NamedTuple, TYPE_CHECKING

from flask_babel import _

from sqlalchemy import func, update
from sqlalchemy.orm import InstrumentedAttribute, Query
from sqlalchemy.sql import ColumnElement

from privacyidea.lib.error import AuthError, ParameterError
from privacyidea.lib.framework import get_app_config_value
from privacyidea.lib.sqlutils import delete_matching_rows, match_condition
from privacyidea.lib.utils import parse_timedelta
from privacyidea.models import Client, RememberedDevice, Realm, db

if TYPE_CHECKING:
    from privacyidea.lib.tokenclass import TokenClass
    from privacyidea.lib.user import User
from privacyidea.models.utils import utc_now, utc_isoformat

log = logging.getLogger(__name__)

# Name of the cookie carrying the remembered device token.
PERSISTENT_COOKIE_NAME = "pi_remember_device"
# Number of random bytes in a series id.
SERIES_ID_BYTES = 32
# Bytes of entropy in the public device_id (the non-secret management handle
# used to list and revoke a device). It is not a credential; randomness only
# keeps it opaque and non-enumerable.
DEVICE_ID_BYTES = 16
# Default grace window (seconds) during which the immediately-previous counter
# is still accepted, to tolerate concurrent/duplicate requests without treating
# them as cookie theft. Overridable via PI_REMEMBER_DEVICE_GRACE_SECONDS in
# pi.cfg; set to 0 for strict fail-secure (no grace).
DEFAULT_GRACE_SECONDS = 10
# Column limits of the identity binding, mirroring the remembered_devices model. The
# identity is a lookup key, so it is stored and matched verbatim (never
# truncated); a user whose identity would overflow simply gets no device.
RESOLVER_MAX_LEN = 120
USER_ID_MAX_LEN = 320
# Hard cap on the durations of the remember-device policies, so an absurd
# remember_device_validity or remember_device_idle_timeout value cannot overflow
# the date arithmetic.
MAX_DEVICE_VALIDITY_DAYS = 3650


def _grace_window_seconds() -> int:
    """Return the configured replay grace window in seconds (0 disables it)."""
    try:
        return max(0, int(get_app_config_value("PI_REMEMBER_DEVICE_GRACE_SECONDS",
                                               DEFAULT_GRACE_SECONDS)))
    except (TypeError, ValueError):
        return DEFAULT_GRACE_SECONDS


def parse_device_duration(value: str | None) -> timedelta | None:
    """
    Parse the duration of a remember-device policy action, like ``30d``, ``8h`` or
    ``90m`` (the units of :func:`~privacyidea.lib.utils.parse_timedelta`). A number
    without a unit counts as days.

    :param value: the value of the policy action
    :return: the duration, at most ``MAX_DEVICE_VALIDITY_DAYS``, or ``None`` if the
        value is empty, malformed or not positive
    """
    text = str(value or "").strip()
    # The policy splits an action value at whitespace, so "8 h" would be read as the two values "8" and "h"
    if not text or text.startswith("-") or re.search(r"\s", text):
        return None
    if text.isdecimal():
        text = f"{text}d"
    max_duration = timedelta(days=MAX_DEVICE_VALIDITY_DAYS)
    try:
        duration = parse_timedelta(text)
    except (TypeError, ValueError):
        return None
    except OverflowError:
        return max_duration
    if duration <= timedelta(0):
        return None
    return min(duration, max_duration)


def hash_series_id(series_id: str) -> str:
    """
    Return the value the ``remembered_devices`` table stores for a series id: its
    SHA-256 digest as 64 hex characters. The cookie carries the series id itself,
    so a presented cookie is looked up by the digest of its series id.

    :param series_id: the series id of a cookie
    :return: the hex digest
    """
    return hashlib.sha256(series_id.encode("utf-8")).hexdigest()


def build_cookie_value(series_id: str, counter: int) -> str:
    """
    Build the cookie value ``series_id:counter``.

    :param series_id: the series id
    :param counter: the current counter
    :return: the cookie value
    """
    return f"{series_id}:{counter}"


def parse_cookie(cookie_value: str | None) -> tuple[str, int] | tuple[None, None]:
    """
    Parse a remember-device cookie of the form ``series_id:counter``.

    :param cookie_value: the raw cookie value
    :return: a ``(series_id, counter)`` tuple, or ``(None, None)`` if malformed
    """
    if not cookie_value or ":" not in cookie_value:
        return None, None
    series_id, _sep, counter_str = cookie_value.partition(":")
    if not series_id:
        return None, None
    try:
        counter = int(counter_str)
    except ValueError:
        return None, None
    return series_id, counter


class UserIdentity(NamedTuple):
    """
    The resolver-stable identity a remembered device is bound to.

    Binding on ``(resolver, user_id, realm_id)`` - where ``user_id`` is the
    resolver's immutable id, **not** the login - means a remembered device
    survives a login rename and can never be recognised for a *different* account
    that later reuses a freed login name. This mirrors how a token is bound to
    its owner (:class:`~privacyidea.models.TokenOwner`).
    """
    resolver: str
    user_id: str
    realm_id: int


def user_identity(user: "User | None") -> UserIdentity | None:
    """
    Build the resolver-stable identity a remembered device binds to.

    :param user: the ``User`` object (or None)
    :return: a :class:`UserIdentity`, or ``None`` if the user does not resolve to
        one - a userless (serial-only) auth, or an account that no longer exists
    """
    if not user or not user.resolver or not user.uid or not user.realm_id:
        return None
    resolver, user_id = user.resolver, str(user.uid)
    if len(resolver) > RESOLVER_MAX_LEN or len(user_id) > USER_ID_MAX_LEN:
        # The identity is a lookup key stored verbatim; one that does not fit the
        # column could never be matched, so bind no device to it rather than
        # issue a cookie that is silently never recognised.
        log.warning(f"Remember-device unavailable for a user of realm_id {user.realm_id}: "
                    f"identity exceeds the storable length.")
        return None
    return UserIdentity(resolver, user_id, user.realm_id)


class TokenUsability(NamedTuple):
    """
    The tokens of a user, split by whether a login could use them right now (see :func:`token_usability`).
    """
    usable: list["TokenClass"]
    # Why a login could not use each of the other tokens, by serial
    unusable: dict[str, str]


def token_usability(user: "User") -> TokenUsability:
    """
    Split the tokens of the user by whether they could be used to log in right now, by the checks a login applies to
    each token (:meth:`~privacyidea.lib.tokenclass.TokenClass.check_all`): it is active (a revoked token is not),
    neither its fail counter nor its authentication counters are exceeded, it is within its validity period and it is
    fully enrolled. Like a login, this first clears a fail counter whose clear timeout has passed. A token type that
    cannot verify a login (see :attr:`~privacyidea.lib.tokenclass.TokenClass.verifies_login`) is not usable, and
    neither is a token that excludes itself from a login without a ``service_id``, like an application-specific
    password.

    A remembered device stands in for the second factor, so it is recognised only while the user has a token to
    present one with. The token restrictions of the policies are the caller's to apply.

    :param user: the user the device is bound to
    :return: the usable tokens of the user, and why each other token is not usable
    """
    # Imported lazily: privacyidea.lib.token pulls in a large part of the library, and this module is imported early
    # through the policy evaluators.
    from privacyidea.lib.token import get_tokens
    usable = []
    unusable = {}
    for token in get_tokens(user=user):
        if not token.verifies_login:
            unusable[token.get_serial()] = f"Token type {token.get_tokentype()} cannot verify a login"
            continue
        # Revocation first, as a login checks it: revoke() also locks the token, and check_reset_failcount() calls
        # the lock-protected reset() once the clear timeout has passed, which would raise for a revoked token.
        if token.is_revoked():
            unusable[token.get_serial()] = "Token is revoked"
            continue
        if not token.use_for_authentication({}):
            # A recognition carries no service_id, so a token that a login without one does not use does not count.
            # Like a login, this comes before the fail counter is cleared, and push and passkey tokens report a
            # disabled state here.
            unusable[token.get_serial()] = ("Token is disabled" if not token.is_active()
                                            else "Token is only used with a service ID")
            continue
        token.check_reset_failcount()
        messages = []
        if not token.check_all(messages):
            unusable[token.get_serial()] = messages[0]
        else:
            usable.append(token)
    return TokenUsability(usable, unusable)


def create_remembered_device(identity: UserIdentity, client_id: str, ip_address: str | None = None,
                             user_agent: str | None = None,
                             validity: timedelta | None = None) -> tuple[RememberedDevice, str]:
    """
    Create and persist a new remembered device.

    :param identity: the resolver-stable identity of the authenticated user (see
        :func:`user_identity`)
    :param client_id: id of the API client the device is bound to
    :param ip_address: the client IP address the device was created from
    :param user_agent: the user agent the device was created from
    :param validity: device lifetime; ``None`` (or a non-positive value) uses the
        model default (``DEFAULT_DEVICE_VALIDITY``)
    :return: a tuple of the stored ``RememberedDevice`` and the cookie value
        (``series_id:1``) to send to the client
    """
    series_id = secrets.token_urlsafe(SERIES_ID_BYTES)
    device_id = secrets.token_urlsafe(DEVICE_ID_BYTES)
    if validity and validity > timedelta(0):
        # Cap the validity so an absurd policy value cannot overflow the expiry date and
        # turn an already-successful auth into a 500.
        expires_at = utc_now() + min(validity, timedelta(days=MAX_DEVICE_VALIDITY_DAYS))
    else:
        expires_at = None
    # The identity is a lookup key and is stored verbatim (user_identity
    # has already ensured it fits its columns). Only the free-form metadata
    # (ip/user agent) is truncated, so an over-long value there can never raise on
    # save and turn an already-successful auth into a 500.
    device = RememberedDevice(series_id=hash_series_id(series_id), device_id=device_id, client_id=client_id,
                              resolver=identity.resolver, user_id=identity.user_id,
                              realm_id=identity.realm_id,
                              ip_address=(ip_address or None) and ip_address[:64],
                              user_agent=(user_agent or None) and user_agent[:255], counter=1,
                              expires_at=expires_at)
    device.save()
    return device, build_cookie_value(series_id, device.counter)


class ValidDevice(NamedTuple):
    """
    A live device matched by :func:`get_valid_device`, with the stored values that the cookie was validated
    against.

    ``is_grace`` is ``False`` for a fresh use (the caller rotates the device with :func:`rotate_device`) and ``True``
    for a tolerated grace-window hit (the caller must **not** rotate).

    The values are copied from the row when the cookie is validated, because the request can expire the database
    session before the device is rotated: a commit does, and so does the token lookup of the recognition checks
    (:func:`~privacyidea.lib.token.get_tokens`). An expired row is read again on the next access, and by then another
    request can have rotated or deleted it.
    """
    # The primary key of the device, the digest of the series id
    series_id: str
    # The stored counter. For a fresh use it is the counter of the cookie, for a grace-window hit the next one.
    counter: int
    expires_at: datetime
    is_grace: bool


class MissReason(str, enum.Enum):
    """
    Why a presented cookie matches no live device of the user (see :func:`get_valid_device`).

    * ``MALFORMED`` - the cookie is not a ``series_id:counter`` value.
    * ``UNKNOWN`` - no device of the user on this client has the series. It was never issued, it was revoked or
      removed, or it belongs to another user.
    * ``EXPIRED`` - the device is past its validity and is deleted.
    * ``IDLE`` - the device was not used within the idle timeout and is deleted.
    """
    MALFORMED = "malformed"
    UNKNOWN = "unknown"
    EXPIRED = "expired"
    IDLE = "idle"


def get_valid_device(cookie_value: str, client_id: str, identity: UserIdentity,
                     client_ip: str | None = None, idle_timeout: timedelta | None = None) -> ValidDevice | MissReason:
    """
    Look up and validate a remember-device cookie **without** rotating it.

    The device is matched on ``series_id`` **and** ``client_id`` **and** the
    full user identity (``resolver`` / ``user_id`` / ``realm_id``) so a cookie
    only ever validates for the client it was issued to and the user it was
    issued for.

    * Returns a :class:`MissReason` if the cookie is malformed, no matching device
      exists, it has expired or it was not used within ``idle_timeout`` (such a
      device is deleted). A stale counter on an idle device is still a replay,
      see below.
    * If the presented counter matches the stored one, returns a
      :class:`ValidDevice` with ``is_grace=False`` (a fresh use; the caller should rotate it).
    * If the presented counter is the immediately-previous one and the request
      arrives within the grace window from the same source IP, returns a
      :class:`ValidDevice` with ``is_grace=True`` - a tolerated concurrent/duplicate request. The caller
      must **not** rotate in this case (it converges on the current token).
    * Any other counter mismatch is treated as replay (stolen cookie): the whole
      series is deleted and an ``AuthError`` is raised.

    Accepted trade-off: because this is a rotating-token scheme, *any* stale
    counter beyond the grace window is treated as theft - including a benign one.
    If a client rotated the cookie but never received the response and retries
    after the grace window, it still holds the old counter, so the series is
    destroyed and a reuse warning is logged even though nothing was stolen. The
    user is never wrongly authenticated, but the cost is no longer confined to
    the one series: the caller escalates a detection to
    :func:`handle_device_theft`, which revokes every remembered device that user
    holds, and records an event a conditional-access policy may act on. A dropped
    response therefore costs this user a re-registration on every integration,
    and as much again as whatever policy an administrator configured. Widening
    ``PI_REMEMBER_DEVICE_GRACE_SECONDS`` trades theft-detection tightness for
    fewer such false positives, and is the knob to reach for first.

    :param cookie_value: the raw cookie value from the request
    :param client_id: the id of the API client making the request (g.client_id)
    :param identity: the resolver-stable identity the cookie must be bound to
        (see :func:`user_identity`)
    :param client_ip: the source IP of the request; used to bound the grace
        window (a grace hit must come from the IP the device was last seen at)
    :param idle_timeout: if given, a device whose last recognition (or, if it was
        never recognised, its creation) lies further back than this is no longer valid
    :return: a :class:`MissReason` if there is no live device for this cookie
        (malformed, unknown, expired or idle); otherwise a :class:`ValidDevice` whose
        ``is_grace`` is ``False`` for a fresh use (the caller should rotate the
        token) and ``True`` for a tolerated grace-window hit (the caller must
        **not** rotate - it converges on the current token)
    :raises AuthError: if cookie reuse (theft) is detected
    """
    series_id, counter = parse_cookie(cookie_value)
    if not series_id or counter is None:
        return MissReason.MALFORMED
    if not identity:
        return MissReason.UNKNOWN

    device = RememberedDevice.query.filter_by(series_id=hash_series_id(series_id), client_id=client_id,
                                          resolver=identity.resolver, user_id=identity.user_id,
                                          realm_id=identity.realm_id).first()
    if not device:
        return MissReason.UNKNOWN

    # The caller logs what came of the cookie. Never log the series_id: it is the secret half of the cookie.
    if device.expires_at and device.expires_at < utc_now():
        device.delete()
        return MissReason.EXPIRED

    is_grace = device.counter != counter and _is_within_grace(device, counter, client_ip)
    if device.counter != counter and not is_grace:
        # Any other counter mismatch means the cookie was replayed. Invalidate the
        # whole series so neither the legitimate client nor the attacker can use it.
        # This comes before the idle timeout, so a replay is reported as one also when
        # the device has not been used for a while.
        device.delete()
        raise AuthError(_("Authentication failure. Device token reuse detected."))

    if idle_timeout and (device.last_used_at or device.created_at) + idle_timeout < utc_now():
        device.delete()
        return MissReason.IDLE

    if is_grace:
        # Concurrent/duplicate request presenting the just-superseded counter -
        # tolerate it without rotating (single-step, time- and IP-bounded).
        # last_used_at is deliberately NOT refreshed here: the window stays
        # anchored to the rotation, so a client that never persists the rotated
        # cookie is tolerated only briefly and then treated as theft, rather than
        # being kept alive indefinitely (which would defeat rotation).
        log.debug(f"Remembered device for client {client_id!r}: accepting previous "
                  f"counter within the grace window.")
    return ValidDevice(device.series_id, device.counter, device.expires_at, is_grace)


def _is_within_grace(device: RememberedDevice, counter: int, client_ip: str) -> bool:
    """
    Whether a presented ``counter`` qualifies for the grace window: it must be
    exactly the immediately-previous counter, the device must have been used
    within the grace window, and (when both are known) the source IP must match
    the one the device was last seen at - which :func:`rotate_device` keeps current,
    so a device that moves networks stays inside its own window.
    """
    grace = _grace_window_seconds()
    if grace <= 0 or counter != device.counter - 1 or device.last_used_at is None:
        return False
    if (utc_now() - device.last_used_at).total_seconds() > grace:
        return False
    if device.ip_address and client_ip and device.ip_address != client_ip:
        return False
    return True


class RotatedDevice(NamedTuple):
    """A rotated device's new counter and its expiry (see :func:`rotate_device`)."""
    counter: int
    expires_at: datetime | None


def rotate_device(device: ValidDevice, client_ip: str | None = None) -> RotatedDevice | None:
    """
    Rotate a validated device: bump the counter, refresh ``last_used_at`` and
    return the new counter plus its expiry. The device stores only the digest of the
    series id, so the caller builds the new cookie value from the presented cookie.

    The counter is moved with a single conditional UPDATE from the counter this request validated, so of
    several requests presenting the same cookie at the same moment only one rotates it. The others get
    ``None`` and are answered as a later request with the previous cookie is. A device that another request
    deleted after the validation is not rotated either.

    :param device: a fresh use returned by :func:`get_valid_device`
    :param client_ip: the source of this request, recorded as where the device was last seen
    :return: a :class:`RotatedDevice` ``(counter, expires_at)``, or None if another request rotated or deleted
        the device first
    """
    values = {"counter": device.counter + 1, "last_used_at": utc_now()}
    if client_ip:
        # Follow the device as it moves. The grace window compares the presented request's source
        # against this, and a device that keeps the address it was first registered from would stop
        # qualifying the moment its client changed network - turning a tolerated duplicate request
        # into a detected theft, which revokes every remembered device that user holds.
        values["ip_address"] = client_ip[:64]
    # End the transaction that read the device, so the UPDATE compares with the current row and
    # MariaDB >= 11.6.2 does not refuse it with 1020.
    db.session.commit()
    statement = (update(RememberedDevice)
                 .where(RememberedDevice.series_id == device.series_id,
                        RememberedDevice.counter == device.counter)
                 .values(**values)
                 .execution_options(synchronize_session=False))
    rotated = db.session.execute(statement).rowcount == 1
    db.session.commit()
    if not rotated:
        return None
    return RotatedDevice(device.counter + 1, device.expires_at)


class RememberStatus(str, enum.Enum):
    """
    Outcome status of consuming a presented remember-device cookie.

    * ``RECOGNIZED`` - a fresh, valid use; ``cookie_value`` and ``expires_at``
      carry the rotated token to send back to the client.
    * ``GRACE`` - a tolerated concurrent/duplicate request; the client keeps the
      cookie it has, so no new one is sent.
    * ``FOREIGN`` - the series is live but bound to a *different* user on the
      same client (a shared browser). Not recognised, but the caller must **not**
      clear it, or one user logging in would wipe another user's cookie.
    * ``MISS`` - no live device for this cookie, and ``miss`` says why; the caller
      should clear it.
    * ``THEFT`` - replay detected; the series has already been invalidated and
      the caller must clear the cookie.
    * ``REFUSED`` - the device is live, but the caller's ``check_refusal`` refused
      its recognition, and ``refusal`` says why. The device is neither rotated nor
      deleted, and the caller must not clear the cookie.

    Inherits from ``str`` so members compare equal to their plain string value
    (e.g. ``RememberStatus.RECOGNIZED == "recognized"``).
    """
    RECOGNIZED = "recognized"
    GRACE = "grace"
    FOREIGN = "foreign"
    MISS = "miss"
    THEFT = "theft"
    REFUSED = "refused"


class ConsumeResult(NamedTuple):
    """
    Outcome of consuming a presented remember-device cookie. See
    :class:`RememberStatus` for the meaning of each ``status``.
    """
    status: RememberStatus
    cookie_value: str | None
    expires_at: datetime | None
    refusal: str | None = None
    miss: MissReason | None = None


def consume_remember_device_cookie(cookie_value: str, client_id: str, identity: UserIdentity,
                                   client_ip: str | None = None,
                                   idle_timeout: timedelta | None = None,
                                   check_refusal: Callable[[], str | None] | None = None) -> ConsumeResult:
    """
    Consume a presented remember-device cookie: validate it (see
    :func:`get_valid_device`) and rotate it on a fresh use. This is the single
    place a presented cookie is consumed.

    Recognition only: this performs no authentication, triggers no challenge and
    writes no audit record - the caller decides what to do with the outcome. That
    includes the response to a theft: this function invalidates the replayed
    series and reports the status, and the caller records the incident and then
    calls :func:`handle_device_theft` to escalate it (see there for why the two
    are not merged).

    :param cookie_value: the raw cookie value from the request
    :param client_id: the id of the API client making the request (g.client_id)
    :param identity: the resolver-stable identity the cookie must be bound to
        (see :func:`user_identity`)
    :param client_ip: the source IP of the request (bounds the grace window)
    :param idle_timeout: if given, a device not used for longer than this is no
        longer recognised (see :func:`get_valid_device`)
    :param check_refusal: if given, called once the cookie belongs to a live device of
        this user, before the device is rotated. It returns why the device is not
        recognised, or ``None``. A theft, a dead cookie or an idle device is
        therefore handled before it, whatever it returns.
    :return: a :class:`ConsumeResult`. Theft is reported as ``status ==
        "theft"`` (the series has already been invalidated) rather than raised,
        so the caller can answer "not recognised" uniformly.
    """
    series_id, _counter = parse_cookie(cookie_value)
    try:
        result = get_valid_device(cookie_value, client_id, identity, client_ip, idle_timeout)
    except AuthError:
        return ConsumeResult(RememberStatus.THEFT, None, None)
    if isinstance(result, MissReason):
        # A miss can mean the cookie is dead (unknown/expired) or that it simply
        # belongs to a different user on this same client - a shared browser,
        # where the cookie is a single browser-level value. Distinguish the two:
        # if the series is still live for some user of this client, treat it as a
        # "foreign" soft miss so we do not clear it and wipe that user's device.
        if series_id:
            other = RememberedDevice.query.filter_by(series_id=hash_series_id(series_id), client_id=client_id).first()
            if other and not (other.expires_at and other.expires_at < utc_now()):
                return ConsumeResult(RememberStatus.FOREIGN, None, None)
        return ConsumeResult(RememberStatus.MISS, None, None, miss=result)
    if check_refusal and (refusal := check_refusal()):
        return ConsumeResult(RememberStatus.REFUSED, None, None, refusal)
    if result.is_grace:
        return ConsumeResult(RememberStatus.GRACE, None, None)
    rotated = rotate_device(result, client_ip)
    if rotated is None:
        # Another request rotated the device between the validation above and the rotation, so this one
        # presents what is now the previous counter. Validate once more and answer it the way a later
        # request with that cookie is answered: tolerated within the grace window, reuse otherwise. If the
        # other request deleted the device, the cookie is dead.
        try:
            again = get_valid_device(cookie_value, client_id, identity, client_ip, idle_timeout)
        except AuthError:
            return ConsumeResult(RememberStatus.THEFT, None, None)
        if isinstance(again, MissReason):
            return ConsumeResult(RememberStatus.MISS, None, None, miss=again)
        if again.is_grace:
            return ConsumeResult(RememberStatus.GRACE, None, None)
        return ConsumeResult(RememberStatus.MISS, None, None, miss=MissReason.UNKNOWN)
    return ConsumeResult(RememberStatus.RECOGNIZED, build_cookie_value(series_id, rotated.counter), rotated.expires_at)


def set_persistent_cookie(response, cookie_value: str, expires_at) -> None:
    """
    Attach the remember-device cookie to a response.

    The cookie is ``HttpOnly``, ``Secure`` and ``SameSite=Strict`` and never
    contains the API key - only the ``series_id:counter`` token.

    :param response: the Flask response to attach the cookie to
    :param cookie_value: the ``series_id:counter`` value
    :param expires_at: the cookie's expiry (a datetime)
    """
    # Emit both Max-Age and Expires: Max-Age is a relative lifetime that takes
    # precedence per RFC 6265 and is robust against client clock skew, which a
    # non-browser client (e.g. a credential provider relaying the cookie) needs;
    # Expires stays as a fallback. On a rotation this is the *remaining* lifetime,
    # since the window is fixed at issuance.
    max_age = max(0, int((expires_at - utc_now()).total_seconds()))
    response.set_cookie(PERSISTENT_COOKIE_NAME, cookie_value,
                        max_age=max_age, expires=expires_at,
                        httponly=True, secure=True, samesite="Strict")


def clear_persistent_cookie(response) -> None:
    """
    Remove the remember-device cookie from the client.

    Used when a presented cookie is invalid, expired or has been invalidated
    (e.g. after reuse detection), so the client stops sending it.

    :param response: the Flask response to clear the cookie on
    """
    response.delete_cookie(PERSISTENT_COOKIE_NAME, httponly=True, secure=True, samesite="Strict")


class CookieAction(NamedTuple):
    """
    What to do with the remember-device cookie on a response: ``kind`` is
    ``"set"`` (send ``value`` with ``expires_at``) or ``"clear"`` (drop it).
    See :func:`apply_cookie_action`.
    """
    kind: str
    value: str | None = None
    expires_at: datetime | None = None


def apply_cookie_action(response, action: CookieAction | None) -> None:
    """
    Apply a :class:`CookieAction` to a response: set, clear, or (for ``None``)
    leave the cookie untouched.

    :param response: the Flask response to act on
    :param action: the action to apply, or ``None`` for no change
    """
    if not action:
        return
    if action.kind == "set":
        set_persistent_cookie(response, action.value, action.expires_at)
    elif action.kind == "clear":
        clear_persistent_cookie(response)


def cleanup_expired_remembered_devices(chunk_size: int | None = None) -> int:
    """
    Delete expired remembered devices from the remembered_devices
    table.

    A presented cookie deletes its own expired row lazily during validation, but
    devices that are never presented again (abandoned or superseded) are only
    reclaimed here. Run this periodically and out of band from request handling
    (see the packaged crontab); the delete is chunked to avoid table-wide locks.

    :param chunk_size: delete in chunks of this size to avoid deadlocks (``None``
        runs a single delete statement)
    :return: the number of deleted rows
    """
    criterion = RememberedDevice.expires_at < utc_now()
    return delete_matching_rows(db.session, RememberedDevice.__table__, criterion, chunk_size)


def get_client_device(client_id: str, device_id: str) -> RememberedDevice | None:
    """
    Return a single remembered device of a client by its public ``device_id``, or
    ``None``. Scoped to ``client_id`` so a client id cannot reach another client's
    device. The lookup uses ``device_id``, never the secret ``series_id``.

    :param client_id: the id of the API client the device must belong to
    :param device_id: the public management id of the device
    :return: the ``RememberedDevice`` or ``None``
    """
    return RememberedDevice.query.filter_by(device_id=device_id, client_id=client_id).first()


def count_user_devices(client_id: str, resolver: str, user_id: str, realm_id: int) -> int:
    """
    Number of **live** (non-expired) remembered devices a user has on a client,
    counted by the resolver-stable identity. Used to enforce a per-user device
    cap at issuance (see the ``remember_device_max_devices`` policy).

    :return: the count of the user's non-expired devices for this client
    """
    return RememberedDevice.query.filter(
        RememberedDevice.client_id == client_id,
        RememberedDevice.resolver == resolver,
        RememberedDevice.user_id == user_id,
        RememberedDevice.realm_id == realm_id,
        (RememberedDevice.expires_at.is_(None)) | (RememberedDevice.expires_at >= utc_now()),
    ).count()


def remove_idle_devices(client_id: str, identity: UserIdentity, idle_timeout: timedelta) -> int:
    """
    Remove the remembered devices of a user on a client that were not used within the idle timeout. They are no
    longer recognised (see :func:`get_valid_device`), but a device whose cookie is not presented again would otherwise
    stay until it expires, listed among the client's devices and counted towards the
    ``remember_device_max_devices`` cap.

    :param client_id: the id of the API client
    :param identity: the resolver-stable identity of the user
    :param idle_timeout: the time since the last recognition, or since the creation of a device never recognised,
        after which a device is idle
    :return: the number of removed devices
    """
    count = RememberedDevice.query.filter(
        RememberedDevice.client_id == client_id,
        RememberedDevice.resolver == identity.resolver,
        RememberedDevice.user_id == identity.user_id,
        RememberedDevice.realm_id == identity.realm_id,
        func.coalesce(RememberedDevice.last_used_at, RememberedDevice.created_at) < utc_now() - idle_timeout,
    ).delete(synchronize_session=False)
    db.session.commit()
    return count


def find_user_identity(login: str, realm: str) -> UserIdentity | None:
    """
    Resolve a login in one realm to the identity a remembered device is bound to.

    Devices store the resolver-stable identity and not the login, so the login is
    looked up in the user store of the realm (an LDAP round trip for LDAP
    resolvers). It is matched exactly, without a wildcard.

    The login is resolved as a ``user`` parameter is everywhere else (see
    :func:`~privacyidea.lib.user.get_user_from_param`), so a listing filtered by a
    login names the same user a revoke for that login acts on: with SplitAtSign
    on, ``alex@staff`` is the login ``alex`` if ``staff`` is a realm, and *realm*
    takes the place of the realm in the login.

    :param login: the login to resolve
    :param realm: the name of the realm to resolve the login in
    :return: the identity of the account the login names, or ``None`` if it names none
    """
    # Imported lazily: privacyidea.lib.user pulls in a large part of the library.
    from privacyidea.lib.error import UserError
    from privacyidea.lib.user import get_user_from_param
    try:
        return user_identity(get_user_from_param({"user": login, "realm": realm}))
    except UserError as error:
        log.debug(f"The login does not resolve in realm {realm!r}: {error}")
        return None


#: The columns a listing of a client's remembered devices may be sorted by, keyed by the name the API accepts. The
#: user is not among them: a device stores the resolver-stable identity of its user, not the login. The realm sorts by
#: its name, which needs a join with the realm table.
SORTABLE_DEVICE_COLUMNS: dict[str, InstrumentedAttribute] = {
    "realm": Realm.name,
    "created_at": RememberedDevice.created_at,
    "last_used_at": RememberedDevice.last_used_at,
    "expires_at": RememberedDevice.expires_at,
    "ip_address": RememberedDevice.ip_address,
    "user_agent": RememberedDevice.user_agent,
}


def get_client_devices(client_id: str, realm_ids: list[int] | set[int] | None = None,
                       realm_id: int | None = None, identity: UserIdentity | None = None,
                       ip_address: str | None = None, user_agent: str | None = None,
                       sort_by: str = "created_at", sort_dir: str = "desc",
                       page: int = 1, page_size: int = 50) -> dict:
    """
    Return a page of the remembered devices belonging to a client, newest
    first unless sorted otherwise, optionally restricted to a set of realms
    and/or narrowed to a single realm, to one user, an IP address and a user agent.

    The IP address and user agent match the whole value, or with ``*`` as the
    only wildcard (see :func:`~privacyidea.lib.sqlutils.match_condition`). They
    are matched case-insensitively on purpose, as a plain comparison would
    behave differently depending on the database configuration and collation.
    Every condition is combined with the client id, so a match that no index
    can serve still only reads the rows of this one client.

    Paginated: a client shared across many browsers/devices per user can
    accumulate a very large number of devices, and returning them all in one
    response would also force resolving a login for every distinct user in the
    result within a single request.

    :param client_id: the id of the API client
    :param realm_ids: if given, only devices bound to one of these realms are
        considered (used to scope a listing to a realm-restricted admin's allowed
        realms); ``None`` considers all, an empty set considers none
    :param realm_id: if given, further narrows the listing to this single realm
        (e.g. an admin-selected realm filter)
    :param identity: if given, only devices bound to this user identity are considered
        (see :func:`find_user_identity`)
    :param ip_address: if given, only devices whose IP address matches it are considered
    :param user_agent: if given, only devices whose user agent matches it are considered
    :param sort_by: the column to sort by, one of :data:`SORTABLE_DEVICE_COLUMNS`
    :param sort_dir: ``asc`` or ``desc``, see :func:`device_sort_order`
    :param page: 1-indexed page number
    :param page_size: number of devices per page
    :return: dict with ``devices`` (the page, as ``RememberedDevice`` objects),
        ``count`` (total matching devices across all pages), ``prev`` and
        ``next`` (page numbers, or ``None`` when there is no such page)
    :raises ParameterError: if *sort_by* or *sort_dir* is not one of the accepted values
    """
    order = device_sort_order(sort_by, sort_dir)
    query = RememberedDevice.query.filter_by(client_id=client_id)
    if realm_ids is not None:
        query = query.filter(RememberedDevice.realm_id.in_(realm_ids))
    if realm_id is not None:
        query = query.filter_by(realm_id=realm_id)
    if identity is not None:
        # Together with the client id, this is the ix_remembered_devices_identity index
        query = query.filter_by(resolver=identity.resolver, user_id=identity.user_id, realm_id=identity.realm_id)
    for column, value in ((RememberedDevice.ip_address, ip_address), (RememberedDevice.user_agent, user_agent)):
        condition = match_condition(column, value, case_insensitive=True)
        if condition is not None:
            query = query.filter(condition)
    if sort_by == "realm":
        query = query.join(Realm, Realm.id == RememberedDevice.realm_id)
    return _device_page(query, page, page_size, order)


def get_user_devices(identity: UserIdentity, page: int = 1, page_size: int = 50) -> dict:
    """
    Return a page of the remembered devices of one user on all API clients, newest first.

    :param identity: the resolver-stable identity of the user (see :func:`user_identity`)
    :param page: 1-indexed page number
    :param page_size: number of devices per page
    :return: dict with ``devices``, ``count``, ``prev`` and ``next`` as :func:`get_client_devices` returns it
    """
    query = RememberedDevice.query.filter_by(resolver=identity.resolver, user_id=identity.user_id,
                                             realm_id=identity.realm_id)
    return _device_page(query, page, page_size)


def device_sort_order(sort_by: str, sort_dir: str) -> tuple[ColumnElement, ColumnElement]:
    """
    Check a requested sort order of remembered devices and build its ``ORDER BY`` clauses.

    Devices with the same value are ordered by their device id, so that each page query returns the same order and
    a device appears on exactly one page. Where NULLs sort is left to the database.

    :param sort_by: the column to sort by, one of :data:`SORTABLE_DEVICE_COLUMNS`
    :param sort_dir: ``asc`` or ``desc``
    :return: the clauses to pass to ``order_by``
    :raises ParameterError: if *sort_by* or *sort_dir* is not one of the accepted values
    """
    sort_column = SORTABLE_DEVICE_COLUMNS.get(sort_by)
    if sort_column is None:
        raise ParameterError(f"Remembered devices cannot be sorted by {sort_by!r}. "
                             f"Use one of {', '.join(SORTABLE_DEVICE_COLUMNS)}.")
    if sort_dir == "asc":
        return sort_column.asc(), RememberedDevice.device_id.asc()
    if sort_dir == "desc":
        return sort_column.desc(), RememberedDevice.device_id.desc()
    raise ParameterError(f"The sort direction must be 'asc' or 'desc', not {sort_dir!r}.")


def _device_page(query: Query, page: int, page_size: int,
                 order: tuple[ColumnElement, ColumnElement] | None = None) -> dict:
    """
    Return one page of the devices *query* selects, with the total count and the adjacent pages.

    :param query: the query selecting the devices
    :param page: 1-indexed page number
    :param page_size: number of devices per page
    :param order: the ``ORDER BY`` clauses from :func:`device_sort_order`; ``None`` sorts newest first
    :return: dict with ``devices``, ``count``, ``prev`` and ``next`` as :func:`get_client_devices` returns it
    """
    if order is None:
        order = device_sort_order("created_at", "desc")
    total_count = query.count()
    offset = (page - 1) * page_size
    devices = query.order_by(*order).limit(page_size).offset(offset).all()
    return {
        "devices": devices,
        "count": total_count,
        "prev": page - 1 if page > 1 else None,
        "next": page + 1 if offset + page_size < total_count else None,
    }


def revoke_client_devices(client_id: str, realm_id: int | None = None, resolver: str | None = None,
                           user_id: str | None = None, realm_ids: list[int] | None = None) -> int:
    """
    Revoke (delete) remembered devices of a client in bulk, optionally narrowed
    to a single realm (``realm_id``), a set of realms (``realm_ids``), or a
    single ``(resolver, user_id, realm_id)`` identity.

    The delete is always scoped to ``client_id`` so a client's id can never be
    used to revoke another client's devices. Unlike collecting series ids in the
    caller and deleting them one by one, this is a single atomic server-side
    delete, so devices created between listing and revoking are still caught -
    which is the point of a bulk revoke (incident response).

    :param client_id: the id of the API client whose devices to revoke
    :param realm_id: if given, only devices bound to this realm are revoked
    :param resolver: if given (with ``user_id`` and ``realm_id``), narrows to one
        user's identity
    :param user_id: if given (with ``resolver`` and ``realm_id``), narrows to one
        user's identity
    :param realm_ids: if given, only devices bound to one of these realms are
        revoked (used to scope an unfiltered revoke to an admin's allowed realms
        in a single statement); an empty list revokes nothing
    :return: the number of revoked remembered devices
    """
    query = RememberedDevice.query.filter_by(client_id=client_id)
    if realm_id is not None:
        query = query.filter_by(realm_id=realm_id)
    if resolver is not None:
        query = query.filter_by(resolver=resolver)
    if user_id is not None:
        query = query.filter_by(user_id=user_id)
    if realm_ids is not None:
        query = query.filter(RememberedDevice.realm_id.in_(realm_ids))
    count = query.delete(synchronize_session=False)
    db.session.commit()
    return count


def revoke_devices(realm_id: int | None = None, resolver: str | None = None, user_id: str | None = None) -> int:
    """
    Revoke (delete) remembered devices across **all** clients, filtered by realm
    and/or a ``(resolver, user_id, realm_id)`` user identity. This is the
    client-independent counterpart to :func:`revoke_client_devices`, for
    realm-wide or per-user incident response and offboarding.

    Refuses to run with no filter at all, so it can never wipe every device on
    the system by omission.

    :param realm_id: if given, restrict to devices bound to this realm
    :param resolver: if given, restrict to this resolver (part of a user identity)
    :param user_id: if given, restrict to this resolver user id (part of a user identity)
    :return: the number of revoked remembered devices
    :raises ParameterError: if no filter is given
    """
    criteria = {}
    if realm_id is not None:
        criteria["realm_id"] = realm_id
    if resolver is not None:
        criteria["resolver"] = resolver
    if user_id is not None:
        criteria["user_id"] = user_id
    if not criteria:
        raise ParameterError("Refusing to revoke devices without a realm or user filter.")
    count = RememberedDevice.query.filter_by(**criteria).delete(synchronize_session=False)
    db.session.commit()
    return count


def handle_device_theft(identity: UserIdentity) -> int:
    """
    Escalate a detected cookie replay: revoke every remembered device *identity* holds, on every client.

    :func:`consume_remember_device_cookie` has already invalidated the replayed series by the time this runs - this
    is the response to the detection, not the detection itself. It reaches every device of the user because a
    replayed cookie means the browser, or its cookie jar, is compromised rather than the one series that happened
    to be presented, so recognition is withdrawn everywhere until the user re-registers.

    Named and kept here, beside the invalidation it escalates, so that a caller which detects theft cannot
    accidentally implement a different response - but it is deliberately **not** called from
    :func:`consume_remember_device_cookie`. The caller has to record the incident first (an audit note and a
    ``DEVICE_TOKEN_REUSED`` authentication event): this commits, so a lock wait or a deadlock here would otherwise
    raise with the series already gone and nothing written down. Detect, record, then escalate.

    :param identity: the resolver-stable identity whose devices to revoke
    :return: the number of revoked remembered devices, the replayed series not among them
    """
    return revoke_devices(realm_id=identity.realm_id, resolver=identity.resolver, user_id=identity.user_id)


def devices_to_dicts(devices: list[RememberedDevice], include_client: bool = False) -> list[dict]:
    """
    Serialise a list of remembered devices, resolving all their realm names in a
    single query instead of one per device (avoiding an N+1 pattern when listing
    a client's devices).

    :param devices: the remembered devices to serialise
    :param include_client: also add the display name and type of each device's API
        client, for a listing that spans several clients
    :return: a list of JSON-serialisable dicts, in input order
    """
    realm_ids = {device.realm_id for device in devices if device.realm_id is not None}
    realm_names = {}
    if realm_ids:
        realm_names = {realm.id: realm.name
                       for realm in Realm.query.filter(Realm.id.in_(realm_ids)).all()}
    # Resolve each distinct user identity only once: a client accumulates a new
    # device per opt-in, so many rows share the same (resolver, user_id, realm),
    # and each login resolution hits the user store (an LDAP round trip for LDAP
    # resolvers). Deduping turns an N-device listing into one lookup per user.
    logins = {}
    for device in devices:
        realm_name = realm_names.get(device.realm_id)
        identity = (device.resolver, device.user_id, realm_name)
        if identity not in logins:
            logins[identity] = _resolve_login(device.resolver, device.user_id, realm_name)
    clients = None
    if include_client:
        client_ids = {device.client_id for device in devices}
        clients = {}
        if client_ids:
            clients = {client.id: client for client in Client.query.filter(Client.id.in_(client_ids)).all()}
    return [device_to_dict(device, realm_names=realm_names, logins=logins, clients=clients) for device in devices]


def device_to_dict(device: RememberedDevice, realm_names: dict[int, str] | None = None,
                   logins: dict | None = None, clients: dict | None = None) -> dict:
    """
    Serialise a remembered device for API output. Neither the secret
    ``series_id`` nor the rotating ``counter`` (i.e. no part of the cookie) is
    exposed; the device is identified only by its non-secret ``device_id``, which
    is what listing and revocation target.

    The bound user is reported both as the resolver-stable identity it is stored
    as (``resolver`` / ``user_id`` / ``realm``) and, best-effort, as the current
    ``user`` login for display. The login is resolved on read (it can change in
    the backing store), so it may be ``None`` if the account no longer resolves.

    :param device: the ``RememberedDevice`` to serialise
    :param realm_names: an optional pre-resolved ``{realm_id: name}`` map (see
        :func:`devices_to_dicts`); when omitted the realm name is looked up here
    :param logins: an optional pre-resolved ``{(resolver, user_id, realm): login}``
        map (see :func:`devices_to_dicts`); when omitted the login is resolved here
    :param clients: an optional ``{client_id: Client}`` map; when given, the display
        name and type of the device's API client are added as ``client_name`` and
        ``client_type``
    :return: a JSON-serialisable dict
    """
    if realm_names is not None:
        realm_name = realm_names.get(device.realm_id)
    else:
        realm = Realm.query.filter_by(id=device.realm_id).first()
        realm_name = realm.name if realm else None
    if logins is not None:
        login = logins.get((device.resolver, device.user_id, realm_name))
    else:
        login = _resolve_login(device.resolver, device.user_id, realm_name)
    result = {
        "device_id": device.device_id,
        "client_id": device.client_id,
        "resolver": device.resolver,
        "user_id": device.user_id,
        "realm": realm_name,
        "user": login,
        "ip_address": device.ip_address,
        "user_agent": device.user_agent,
        "created_at": utc_isoformat(device.created_at),
        "last_used_at": utc_isoformat(device.last_used_at),
        "expires_at": utc_isoformat(device.expires_at),
    }
    if clients is not None:
        client = clients.get(device.client_id)
        result["client_name"] = client.display_name if client else None
        result["client_type"] = client.client_type if client else None
    return result


def _resolve_login(resolver: str, user_id: str, realm_name: str) -> str | None:
    """
    Best-effort resolution of a stored ``(resolver, user_id, realm)`` identity to
    the current login, for display only. Returns ``None`` if the account no
    longer resolves (e.g. it was deleted).
    """
    if not realm_name:
        return None
    # Imported lazily: privacyidea.lib.user pulls in a large part of the library.
    from privacyidea.lib.user import User
    try:
        return User(uid=user_id, resolver=resolver, realm=realm_name).login or None
    except Exception:  # noqa: BLE001 - display resolution must never break the listing
        return None
