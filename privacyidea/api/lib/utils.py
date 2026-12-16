#  privacyIDEA is a fork of LinOTP
#  May 08, 2014 Cornelius Kölbel
#  License:  AGPLv3
#  contact:  http://www.privacyidea.org
#
#  Copyright (C) 2010 - 2014 LSE Leading Security Experts GmbH
#  License:  AGPLv3
#  contact:  http://www.linotp.org
#            http://www.lsexperts.de
#            linotp@lsexperts.de
#
# This code is free software; you can redistribute it and/or
# modify it under the terms of the GNU AFFERO GENERAL PUBLIC LICENSE
# License as published by the Free Software Foundation; either
# version 3 of the License, or any later version.
#
# This code is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
# GNU AFFERO GENERAL PUBLIC LICENSE for more details.
#
# You should have received a copy of the GNU Affero General Public
# License along with this program.  If not, see <http://www.gnu.org/licenses/>.
#
import json
import logging
import re
import string
import threading
import time
from copy import copy
from typing import TYPE_CHECKING
from urllib.parse import unquote

import jwt
from flask import jsonify, current_app, Response, Request, request, g, has_request_context, make_response
from flask_babel import _

from privacyidea.lib import lazy_gettext
from privacyidea.lib.conditional_access.authentication_event_types import (AuthEventType,
                                                                          AuthLogUserRole,
                                                                          CLIENT_SIGNAL_EVENT_TYPES,
                                                                          AUTH_EVENT_REASON_KEY,
                                                                          AUTH_EVENT_REASON_DETAIL_KEY,
                                                                          AUTH_EVENT_SERIALS_KEY,
                                                                          REASON_DETAIL_INFO_KEY,
                                                                          strip_internal_classification)
from privacyidea.lib.conditional_access.authentication_log import (ClientLabelSource,
                                                                    PendingAuthEvent)
from privacyidea.lib.conditional_access.request_context import AuthPrincipal, get_ca_context, claimed_ca_message
from privacyidea.lib.error import ResolverError, UserError
from privacyidea.lib.user import User
from privacyidea.lib.resolver import get_resolver_object
from privacyidea.lib.audit import getAudit
from privacyidea.lib.config import get_from_config, SYSCONF
from privacyidea.lib.event import EventConfiguration
from privacyidea.lib.utils import (prepare_result, get_version, to_unicode,
                                   get_client_ip_info, get_plugin_info_from_useragent, get_user_agent_string,
                                   get_useragent_name,
                                   AUTH_RESPONSE)
# Re-exported from privacyidea.lib.params for backwards-compatibility with
# callers that import these names from privacyidea.api.lib.utils.
from privacyidea.lib.params import (  # noqa: F401
    _get_param,
    get_required,
    get_required_one_of,
    get_optional,
    get_optional_one_of,
    require_in,
    attestation_certificate_allowed,
)
from privacyidea.lib.policy import PolicyClass
# check_policy_name lives in lib/policy; re-exported here for backward compatibility
from privacyidea.lib.policy import check_policy_name  # noqa: F401
from privacyidea.lib.policy import Match, SCOPE
from privacyidea.lib.policies.actions import PolicyAction
from ...lib.error import (ConflictError, PolicyError, ResourceNotFoundError,
                          PrivacyIDEAError, AuthError, Error)
from ...lib.log import log_with

if TYPE_CHECKING:
    from privacyidea.lib.conditional_access.context import CAContext

log = logging.getLogger(__name__)

# The error message of an ordinary failed authentication
GENERIC_AUTH_FAILURE = lazy_gettext("Authentication failed.")
ENCODING = "utf-8"
TRUSTED_JWT_ALGOS = ["ES256", "ES384", "ES512",
                     "RS256", "RS384", "RS512",
                     "PS256", "PS384", "PS512"]

INTERNAL_OPTION_KEYS = frozenset({
    "session",  # stamps a challenge as enrollment -> enroll_via_validate
    "data",  # email/SMS concurrent_challenges OTP cache
    "initTime",  # overrides server time -> strips the TOTP time window
    "radius_result",  # short-circuits the real RADIUS Access-Request
    "radius_state",  # RADIUS intra-request state
    # NOTE: "challenge" is intentionally NOT stripped — it is a legitimate OCRA/DisplayTAN
    # client input (the transaction to sign, read by ocratoken.create_challenge); on the
    # transaction_id path check_challenge_response overwrites it from the stored challenge,
    # so it cannot be used to bypass authentication.
    "push_triggered",  # set by create_challenges_from_tokens
    "valid_token_num",  # server-set count of already-valid tokens (check_token_list -> pushtoken)
    "answered_enrollment_challenge",  # set by TokenClass.check_challenge_response for the further challenge
})

# The following user-agents (with versions) do not need extra unquoting
# TODO: we should probably switch this when we do not do the extra unquote anymore
NO_UNQUOTE_USER_AGENTS = {
    'privacyidea-cp': None,
    'privacyidea-ldap-proxy': None,
    'simplesamlphp': None,
    'pam': None,
    'privacyidea-pam': None
}

SESSION_KEY_LENGTH = 32


def to_list_param(value):
    """
    Normalize a request parameter that may arrive as a JSON list or a comma-separated
    string into a list of stripped, non-empty string entries. Empty entries are
    dropped, so ``"a,"`` yields ``["a"]`` and a blank value (``""`` / ``","``) yields
    an empty list ``[]`` — never ``[""]``, which would otherwise filter on an empty
    string. A not-supplied parameter (``None``) still yields ``None``.

    An empty list is returned (rather than ``None``) for a supplied-but-blank value so
    every caller gets an iterable: filter builders treat ``[]`` as "no filter" just like
    ``None``, while callers that iterate the result (e.g. setting container realms) do
    not choke on ``None``.

    Unlike :func:`privacyidea.lib.utils.to_list`, this splits a comma-separated string
    into its entries rather than wrapping the whole string as a single-element list.
    """
    if value is None:
        return None
    items = value if isinstance(value, (list, tuple)) else str(value).split(",")
    return [entry for entry in (str(item).strip() for item in items) if entry]


def send_result(obj, rid=1, details=None, **kwargs) -> Response:
    """
    sendResult - return a json result document

    :param obj: simple result object like dict, sting or list
    :type obj: dict or list or string/unicode
    :param rid: id value, for future versions
    :type rid: int
    :param details: optional parameter, which allows to provide more detail
    :type  details: None or simple type like dict, list or string/unicode

    :return: the result response, a :class:`~flask.Response` with a status of ``200``
    """
    return jsonify(prepare_result(obj, rid, details, **kwargs))


def send_error(errstring, rid=1, context=None, error_code=-311, details=None) -> Response:
    """
    sendError - return a json error result document

    remark:
     the 'context' is especially required to catch errors from the _before_
     methods. The return of a _before_ must be of type response and
     must have the attribute response._exception set, to stop further
     processing, which otherwise will have ugly results!!

    :param errstring: An error message
    :type errstring: basestring
    :param rid: id value, for future versions
    :type rid: int
    :param context: default is None or 'before'
    :type context: string
    :param error_code: The error code in the JSON object along with the error
    message.
    :type error_code: int
    :param details: dict with additional details about the error (like
        challenges)
    :type details: dict

    :return: the error response. A :class:`~flask.Response`, not a string - it carries a status of its own, which
        a caller building an error outside an error handler has to set (they default to ``200``).
    """
    if details:
        # The same backstop prepare_result applies to a successful response: an error's details are built from the
        # lib call's reply too (an AuthError carries it straight through), so a forgotten pop cannot leak here either.
        strip_internal_classification(details)
        details["threadid"] = threading.current_thread().ident
    res = {"jsonrpc": "2.0",
           "detail": details,
           "result": {"status": False,
                      "error": {"code": error_code,
                                "message": errstring}
                      },
           "version": get_version(),
           "id": rid,
           "time": time.time()
           }

    ret = jsonify(res)
    return ret


def send_html(output):
    """
    Send the output as HTML to the client with the correct mimetype.

    :param output: The HTML to send to the client
    :type output: str
    :return: The generated response
    :rtype: flask.Response
    """
    return current_app.response_class(output, mimetype='text/html')


def send_file(output, filename, content_type='text/csv'):
    """
    Send the output to the client with the "Content-disposition" header to
    declare it as a downloadable file.

    :param output: The data that should be sent as a file
    :type output: str
    :param filename: The proposed filename
    :type filename: str
    :param content_type: The proposed content type of the data
    :type content_type: str (should be something from this list:
                             https://www.iana.org/assignments/media-types/media-types.xhtml)
    :return: The generated response
    :rtype: flask.Response
    """
    headers = {'Content-disposition': f'attachment; filename={filename!s}'}
    return current_app.response_class(output, headers=headers, mimetype=content_type)


def send_csv_result(obj, data_key="tokens",
                    filename="privacyidea-tokendata.csv"):
    """
    returns a CSV document of the input data (like in /token/list)

    It takes an obj as a dict like:
    { "tokens": [ { ...token1... }, { ...token2....}, ... ],
      "count": 100,
      "....": .... }

    :param obj: The data, that gets serialized as CSV
    :type obj: dict
    :param data_key: The key, from which the list should be returned as CSV.
    Usually this is "tokens".
    :type data_key: basestring
    :param filename: The filename to save the CSV to.
    :type filename: basestring
    :return: The result serialized as a CSV
    :rtype: Response object
    """
    delim = "'"
    output = ""
    # check if there is any data
    if data_key in obj and len(obj[data_key]) > 0:
        # Do the header
        for k, _v in obj.get(data_key)[0].items():
            output += f"{delim!s}{k!s}{delim!s}, "
        output += "\n"

        # Do the data
        for row in obj.get(data_key):
            for val in row.values():
                if isinstance(val, str):
                    value = val.replace("\n", " ")
                else:
                    value = val
                output += f"{delim!s}{value!s}{delim!s}, "
            output += "\n"

    return send_file(output, filename)


@log_with(log)
def getLowerParams(param):
    ret = {}
    for key in param:
        lkey = key.lower()
        # strip the session parameter!
        if "session" != lkey:
            lval = param[key]
            ret[lkey] = lval
    return ret


def _determine_user_role(user: User | None, internal_admin: bool) -> AuthLogUserRole:
    """
    Classify the authenticating principal for the authentication log. A local database admin is only knowable at the
    caller (``/auth`` via ``verify_db_admin``/``db_admin_exists``) and is signalled by *internal_admin*. Otherwise a
    user whose realm is a configured ``SUPERUSER_REALM`` is an external (admin-realm) admin; everyone else is a
    regular user. The superuser realms are only readable inside an app context, so outside one the principal is
    treated as a regular user - which no authentication reaches, since every authentication is a request.
    """
    if internal_admin:
        return AuthLogUserRole.ADMIN_INTERNAL
    if user and user.realm and has_request_context():
        superuser_realms = [realm.lower() for realm in current_app.config.get("SUPERUSER_REALM", [])]
        if user.realm.lower() in superuser_realms:
            return AuthLogUserRole.ADMIN_EXTERNAL
    return AuthLogUserRole.USER


def _user_id_not_in_user_store(user: User) -> bool:
    """
    Whether the user store answers that the user id of the user does not exist, for example for the owner of a token
    whose user was deleted. As for an orphaned token, an empty login name means that the user does not exist. Unlike
    the orphan check, this function makes an exception for an LDAP resolver with several login name attributes.

    Only a user with a user id but without a login name is asked for, since the user store or its cache gave the
    login name of every other user. A user that the request names by a login name exists.

    An LDAP resolver with several login name attributes answers an empty login name also for an entry without the
    attribute that it maps to the username. For such a resolver, the user information of the user id shows whether
    the entry exists. Other resolvers do not decide by the user information, because an HTTP resolver fills in the
    mapped attributes also for a successful answer without a user. An error of the user store is no answer, so the
    user id then counts as existing.

    :param user: The user with a resolver
    :return: True if the user store does not know the user id
    """
    if not user.uid or user.login or user.used_login:
        return False
    try:
        resolver = get_resolver_object(user.resolver)
        if resolver is None:
            return True
        if resolver.lookup_username(user.uid):
            return False
        return not (resolver.has_multiple_loginnames and resolver.get_user_info(user.uid))
    except Exception as error:
        log.debug(f"Could not look up the user id {user.uid!r} in the resolver {user.resolver!r}: {error!r}")
        return False


def request_endpoint() -> str | None:
    """
    The endpoint of the current request, as its path with a trailing slash removed (``/auth``,
    ``/validate/check``, ``/ttype/push``) - or ``None`` outside a request context.

    The path rather than the Flask endpoint or the matched URL rule: the rule would read ``/ttype/<ttype>`` where
    the path names the token type that authenticated, and every route that authenticates has a static path anyway.
    Normalizing the trailing slash keeps one endpoint one value however it was called - which matters twice over,
    since this is both what the authentication log stores and what an ``ENDPOINT`` conditional-access condition
    compares against.
    """
    if not has_request_context():
        return None
    return request.path.rstrip("/") or request.path


def pop_auth_event_reason(details: dict | None) -> tuple[list[str], dict | None]:
    """
    Take the classified reasons and their detail dict off *details*, the way the event type itself is taken off it.

    Both are internal keys the lib layer sets alongside the event type (see
    :data:`~privacyidea.lib.conditional_access.authentication_event_types.AUTH_EVENT_REASON_KEY`) and neither may
    reach the client, so they are popped rather than read.

    A view calls this to *read* the classification off a lib call's reply, which is the same dict the response is
    built from. Forgetting does not leak it - :func:`~privacyidea.lib.conditional_access.authentication_event_types.
    strip_internal_classification` drops whatever is left when the body is built - it loses it: the row is then logged
    without a reason. Calling this on a dict that carries none is free, so the habit is to pop unconditionally rather
    than to reason about whether this particular path classifies anything.

    The layer below records either a list of reasons (the request-level classification) or a single one (a layer that
    only ever finds one), so both are accepted and a list always comes back.

    :param details: the reply/details dict a lib call returned, or None
    :return: ``(reasons, reason_detail)`` - an empty list and None when the layer below classified none
    """
    if not details:
        return [], None
    reason = details.pop(AUTH_EVENT_REASON_KEY, None)
    detail = details.pop(AUTH_EVENT_REASON_DETAIL_KEY, None)
    reasons = list(reason) if isinstance(reason, (list, tuple)) else ([reason] if reason else [])
    return [str(item) for item in reasons if item], (detail or None)


def pop_auth_event_serials(details: dict | None) -> list[str]:
    """
    Take the serials of the tokens the classified failure was made against off *details*, the way the reasons
    themselves are taken off it (see :func:`pop_auth_event_reason` and
    :data:`~privacyidea.lib.conditional_access.authentication_event_types.AUTH_EVENT_SERIALS_KEY`). Only a failed
    outcome carries any, so a success or a challenge gets an empty list and keeps naming its token as it already does.

    :param details: the reply/details dict a lib call returned, or None
    :return: the serials, or an empty list when the layer below recorded none
    """
    if not details:
        return []
    serials = details.pop(AUTH_EVENT_SERIALS_KEY, None)
    if not serials:
        return []
    return [str(serial) for serial in serials] if isinstance(serials, (list, tuple)) else [str(serials)]


def add_autoresync_to_audit(autoresync_info: str | None) -> None:
    """
    Append the autoresync outcome of the checked tokens to the info of the audit entry (see
    :data:`~privacyidea.lib.autoresync.LOG_AUTORESYNC_KEY`).

    :param autoresync_info: the outcome the lib layer recorded, or None if no autoresync took place
    """
    if autoresync_info:
        g.audit_object.add_to_log({"info": autoresync_info}, add_with_comma=True)


def log_authentication(event_type: AuthEventType | None, request: Request | None = None, user: User | None = None,
                       serial: str | None = None, transaction_id: str | None = None,
                       username: str | None = None,
                       realm: str | None = None,
                       internal_admin: bool = False,
                       immediate: bool = False,
                       reasons: list[str] | None = None,
                       reason_detail: dict | None = None,
                       other_info: dict | None = None) -> "PendingAuthEvent | None":
    """
    Record one authentication_log entry for the current request.

    This is the single API-layer persistence point: the lib layer classifies
    the outcome and the views call this to record it. ``source_ip`` uses the
    same client-IP resolution as the audit log; ``client_label`` is the
    ``client_id`` parameter if supplied, otherwise the client header (``X-PI-Client``, else ``User-Agent``);
    ``endpoint`` is the request path that authenticated (``/auth``,
    ``/validate/check``, ``/ttype/push``, ...).

    The entry is **staged**, not written: it goes into this request's conditional-access buffer and is written once,
    with everything else the request staged, at request teardown. A later stage can therefore still amend it (a
    post-policy correcting the classification just assigns to the returned event), and the request produces one row
    per event rather than a row plus corrections. The returned :class:`PendingAuthEvent` is that handle; its
    ``row_id`` is filled in when the row is written.

    Pass *immediate* to flush the buffer on the spot. Needed only when this row has to be ordered ahead of a row that
    **another request** writes while this one is still running - the ``push_wait`` trigger, whose answer arrives out of
    band at ``/ttype/push`` during the wait, and whose row ``id`` must therefore stay below that answer's.

    The ``(resolver, uid, realm)`` identity tuple is only written for a resolved
    user; an unresolvable user (e.g. USER_UNKNOWN) is logged with resolver and uid
    None while realm and username are still captured from the User object. An
    entry for the owner of a token whose user id the user store no longer
    resolves keeps the resolver, but not the uid, whatever its event type, and
    also after a later stage changes its event type. The principal for
    conditional access then has no uid either.

    ``username`` overrides the login name derived from the User object. It is needed for
    local administrators, who have no User object (the login name is not stored there) but
    whose login name should still be recorded. With *internal_admin* it is recorded as the ``admin`` table spells
    it rather than as it was typed, since that name is the whole identity conditional access counts and locks such
    an admin by - see :func:`~privacyidea.lib.auth.canonical_db_admin_login`.

    ``realm`` likewise overrides the realm derived from the User object, for a login that has no User object because
    looking it up failed.

    Some requests identify a token but not its user (e.g. the smartphone ``/ttype/push`` confirm carries only the
    serial). In that case the token owner is resolved from the serial, so a row that names a single token always also
    records that token's user, keeping the log symmetric.

    ``source_ip`` (from ``g``) as well as ``client_label`` and ``endpoint`` (from ``request``) are only read inside a
    request context, so that a caller outside a view (tests, lib code) records an event rather than raising: worst
    case those columns are empty and the event itself is never lost. No authentication takes that path - every
    authentication reaches the server as a request, ``push_wait`` included, which triggers and awaits its challenge
    within the one request. ``endpoint`` comes from :func:`request_endpoint`, the same
    reading an ``ENDPOINT`` conditional-access condition is evaluated against.

    ``reasons`` says *why* the event came out this way: every
    :class:`~privacyidea.lib.conditional_access.authentication_event_types.AuthEventReason` the request produced,
    in the order that vocabulary declares them, each becoming a row of its own. ``reason_detail`` carries what is
    specific to this request - the deciding policies, the per-serial reasons - into ``other_info`` under its own
    :data:`REASON_DETAIL_INFO_KEY`
    key. Both are optional: an event nobody found a reason for is logged without any. ``other_info`` is whatever the
    caller has to say about the row itself (a conditional-access rejection records what it did), and shares
    ``other_info`` with the reason detail without either overwriting the other.

    Both are recorded together with their derivation, taken off the ``ClientIpInfo`` ``before_request`` published:
    the TCP peer, which hop the effective address came from, the whole path that was considered, and whether the
    label is a ``client_id`` the client chose or its client header (``X-PI-Client``, else ``User-Agent``). The engine
    still evaluates ``source_ip`` alone -
    the rest is the forensic record of how that address was arrived at.

    ``user_role`` records whether the principal is a regular user or an admin (see :class:`AuthLogUserRole`). Pass
    ``internal_admin=True`` for a local database admin (``/auth`` only); an admin-realm admin is detected from the
    user's realm, so the caller need not flag it.

    ``attempt_id`` groups all rows of one logical authentication attempt and is taken off this request's
    conditional-access context, which resolved it once (see
    :attr:`~privacyidea.lib.conditional_access.request_context.ConditionalAccessContext.attempt_id`) - there is
    nothing for a caller to pass.
    """
    if not event_type:
        log.debug("Not logging authentication event, because no event type is given.")
        return
    client_label = client_label_source = None
    source_ip = peer_ip = source_ip_source = ip_chain = None
    endpoint = None
    if has_request_context():
        client_ip_info = g.get("client_ip_info")
        if client_ip_info is not None:
            source_ip = client_ip_info.ip
            peer_ip = client_ip_info.peer_ip
            source_ip_source = str(client_ip_info.source) if client_ip_info.source else None
            if len(client_ip_info.chain) > 1:
                # Only a chain with something to say is stored: one hop is exactly peer_ip, which the row
                # already carries. The effective hop is marked by index, not by address, because the same
                # address can legitimately appear twice in a chain.
                ip_chain = [{"ip": hop.ip, "source": str(hop.source),
                             **({"effective": True} if index == client_ip_info.effective_index else {})}
                            for index, hop in enumerate(client_ip_info.chain)]
        else:
            # before_request never got as far as publishing the derivation (an early AuthError, say). The
            # address is still known; how it was reached is not, and is left NULL rather than guessed at.
            source_ip = g.get("client_ip")
        if request is not None:
            client_id = get_optional(request.all_data, "client_id")
            if client_id:
                client_label, client_label_source = client_id, str(ClientLabelSource.CLIENT_ID)
            elif client := get_user_agent_string(request):
                client_label, client_label_source = client, str(ClientLabelSource.USER_AGENT)
            endpoint = request_endpoint()
    # TODO: replace by user function (after related PR is merged)
    resolved = bool(user and user.resolver)
    if not resolved and serial and "," not in serial:
        # The request has a serial but no resolved user, so resolve the token owner here to log the user alongside the
        # serial; any failure here is swallowed so it can never break logging.
        try:
            from privacyidea.lib.token import get_one_token
            token = get_one_token(serial=serial, silent_fail=True)
            if token is not None and token.user and token.user.resolver:
                user = token.user
                resolved = True
        except Exception as ex:
            log.debug(f"Could not resolve the token owner for the authentication log: {ex!r}")
    principal_user = user
    logged_uid = user.uid if resolved else None
    if resolved and _user_id_not_in_user_store(user):
        # The owner of a token whose user id the user store no longer resolves. The row and the principal keep the
        # resolver but carry no user id, so that conditional access does not count the event for a user id that the
        # user store can give to another user later, and does not lock that user id.
        principal_user = User(realm=user.realm, resolver=user.resolver)
        logged_uid = None
    # The login this row is recorded under: the caller's override where it has one, else the User object's. Resolved
    # before the canonicalization below rather than after, because a caller that leaves the override out - the
    # restricted-login rejection does - would otherwise canonicalize nothing and record the typed spelling.
    login_name = username or ((user.login or None) if user else None)
    if internal_admin:
        # The name the account is stored under, which is what makes every spelling of it one subject to count and
        # one row to lock; see canonical_db_admin_login.
        # Deferred: lib.auth reaches back into this module through lib.container, so importing it at
        # module level would close a cycle.
        from privacyidea.lib.auth import canonical_db_admin_login
        login_name = canonical_db_admin_login(login_name)
    context = get_ca_context()
    # Falls back to this row's own transaction id when before_request has not already resolved the attempt;
    # before_request must resolve a challenge-answering request's attempt before the token logic deletes that challenge,
    # so this only catches /ttype/push's out-of-band answer and a challenge triggered and resolved within one request
    # (push_wait).
    context.continue_attempt(transaction_id)
    if not context.attempt_resolved:
        answered = get_optional_one_of(getattr(request, "all_data", None) or {}, ["transaction_id", "state"])
        if answered:
            # A continued transaction with no challenge recording an attempt starts a new attempt of its own - expected
            # for a stale or forged transaction_id, but otherwise the fingerprint of a broken invariant: an endpoint
            # that answers a challenge before before_request resolves the attempt, or a set_data call that replaces a
            # challenge's data instead of updating it.
            log.debug(f"Transaction {answered} has no challenge recording an authentication attempt. The log row for "
                      f"this request starts a new attempt rather than joining that transaction's.")
    # Records the authenticating principal, including the token owner resolved just above that the caller doesn't know
    # about, on the request context so policy evaluation and the logged row agree on the same subject; kept as an
    # AuthPrincipal rather than a bare User because a local database admin has no user object.
    #
    # A CLIENT_SIGNAL_EVENT_TYPES event is the exception: it says nothing about who the request authenticated. It
    # names no user on purpose - it describes the client a request arrived with, and attributing it to a
    # caller-supplied name would let whoever produces it write rows against any account - and it is logged on the way
    # out, after the view has already recorded who did authenticate. Overwriting that with an empty principal would
    # leave the request's own evaluation to run against nobody.
    if event_type not in CLIENT_SIGNAL_EVENT_TYPES:
        context.principal = AuthPrincipal(user=principal_user or User(), username=login_name,
                                          internal_admin=internal_admin)
    context.source_ip = source_ip
    # The caller's own info and the reason detail share the row's other_info, the detail under a key of its own
    # (see REASON_DETAIL_INFO_KEY), so neither has to know about the other.
    info = dict(other_info) if other_info else {}
    if reason_detail:
        info[REASON_DETAIL_INFO_KEY] = reason_detail
    event = PendingAuthEvent(
        event_type=event_type,
        reasons=list(reasons or []),
        transaction_id=transaction_id,
        resolver=user.resolver if resolved else None,
        uid=logged_uid,
        realm=realm or ((user.realm or None) if user else None),
        username=login_name,
        user_role=_determine_user_role(user, internal_admin),
        source_ip=source_ip,
        peer_ip=peer_ip,
        source_ip_source=source_ip_source,
        client_label=client_label,
        client_label_source=client_label_source,
        ip_chain=ip_chain,
        endpoint=endpoint,
        serial=serial,
        attempt_id=context.attempt_id,
        immediate=immediate,
        other_info=info or None,
    )
    context.stage(event)
    if immediate:
        context.flush()
    return event


def build_ca_context(user, internal_admin: bool | None = None) -> "CAContext":
    """
    Assemble the :class:`~privacyidea.lib.conditional_access.context.CAContext`
    for the current request — the single parameter object the conditional-access
    engine evaluates against.

    This is the one place that reads Flask state (``g`` / ``request``) for the
    engine, keeping the lib layer free of it. Outside a request context (a caller
    that is not a view, such as a test) the request-scoped fields are simply
    ``None``; nothing here raises.

    ``internal_admin`` flags a local database admin, which
    :func:`_determine_user_role` cannot infer from the user object alone (such an
    admin has no realm to match against ``SUPERUSER_REALM``). Left at ``None`` it
    is taken from ``g.resolved_user``, which ``/auth``'s ``before_request`` fills
    in from its own ``db_admin_exists`` lookup — so the **pre-auth** check
    classifies a local admin correctly without a second query, and endpoints that
    never see one (``/validate/*``, where ``g.resolved_user`` is absent) fall back
    to ``False``. Pass it explicitly to override where a caller knows better.

    The pre-auth check (:func:`~privacyidea.api.lib.conditional_access._evaluate_rejection`) is what this assembles
    the context for. The post-response evaluation does not come through here: its context is built from the
    authentication-log row that was just written, by
    :meth:`~privacyidea.lib.conditional_access.request_context.ConditionalAccessContext.run_post_eval`.

    Note the pre-auth value is a claimed identity: it says an admin of that name
    exists and no realm was given, not that the password was right. That is the
    same standing as the admin-realm classification, which likewise reads the
    realm before any credential is checked, and it is what lets a break-glass
    condition (``USER_ROLE NOT_IN [admin-internal]``) exempt the emergency account
    from a pre-auth DENY.

    The login name travels with it, since a local database admin *is* their login name as far as the engine is
    concerned - canonicalized here for the same reason :func:`log_authentication` canonicalizes what it records,
    so the pre-auth check and the post-response evaluation key one admin the same way.

    :param user: the authenticating user
    :param internal_admin: True for a local database admin; ``None`` to derive it
        from the request
    :return: the context describing this request
    """
    from privacyidea.lib.conditional_access.context import CAContext
    source_ip = None
    endpoint = request_endpoint()
    if has_request_context():
        # Uses g.get, not g.client_ip, because an AuthError raised early in before_request can leave client_ip unset -
        # the same reason hardening_action_active re-derives it - and this must never turn an authentication into a 500;
        # a missing source IP simply means source_ip-target policies do not apply.
        source_ip = g.get("client_ip")
        if internal_admin is None:
            internal_admin = g.get("resolved_user", {}).get("is_local_admin", False)
    username = (user.login or None) if user else None
    if internal_admin:
        # Deferred: lib.auth reaches back into this module through lib.container, so importing it at
        # module level would close a cycle.
        from privacyidea.lib.auth import canonical_db_admin_login
        username = canonical_db_admin_login(username)
    return CAContext(user=user or None, username=username, source_ip=source_ip, endpoint=endpoint,
                     user_role=str(_determine_user_role(user, bool(internal_admin))))


def check_unquote(request, data):
    """
    Check if we need to unquote the given data.
    Based on the user-agent header of the request we unquote the given values
    in `data`. The user-agent string parsing is based on
    https://httpwg.org/specs/rfc9110.html#field.user-agent

    :param request: The Flask request context
    :type request: Flask.Request
    :param data: The dictionary containing the requested data
    :type data: dict
    :return: New dictionary with the possibly unquoted values
    :rtype: dict
    """
    ua_name, ua_version, _ua_comment = get_plugin_info_from_useragent(request.user_agent.string)
    # if no user agent is available, we assume that we must unquote the data
    if not ua_name:
        return {key: unquote(value) for (key, value) in data.items()}

    if ua_name.lower() not in NO_UNQUOTE_USER_AGENTS:
        return {key: unquote(value) for (key, value) in data.items()}
    else:
        return copy(data)


def get_all_params(request):
    """
    Retrieve all parameters from a request, no matter if these are GET or POST requests
    or parameters are contained as viewargs like the serial in DELETE /token/<serial>

    :param request: The flask request object
    """
    param = request.values
    body = request.data
    return_param = {}
    if param:
        log.debug(f"Update params in request {request.method!s} {request.base_url!s} with values.")
        # Add the unquoted HTML and form parameters
        return_param = check_unquote(request, request.values)

    if request.is_json:
        log.debug(f"Update params in request {request.method!s} {request.base_url!s} with JSON data.")
        # Add the original JSON data
        return_param.update(request.json)
    elif body:
        # In case of serialized JSON data in the body, add these to the values.
        try:
            json_data = json.loads(to_unicode(body))
            for k, v in json_data.items():
                return_param[k] = v
        except Exception as exx:
            log.debug(f"Can not get param: {exx!s}")

    if request.view_args:
        log.debug(f"Update params in request {request.method!s} {request.base_url!s} with view_args.")
        # We add the unquoted view_args
        return_param.update(check_unquote(request, request.view_args))

    return return_param


def get_before_request_config():
    """
    Gets the policy object, the audit object and the event configuration object and sets them to the global flask
    variable. Additionally, reads the client IP and the HTTP headers from the request object and writes them to the
    global flask variable.

    Every blueprint's before_request has to call this, so no request handler relies on request-local data that
    another request left behind. A before_request that creates no audit object, like the one of the WebUI login
    blueprint, calls :func:`set_request_context` instead.
    """
    g.policy_object = PolicyClass()
    g.audit_object = getAudit(current_app.config, g.startdate)
    g.event_config = EventConfiguration()
    # access_route contains the ip addresses of all clients, hops and proxies. The derivation is published
    # alongside the address so the authentication log can record how the client was determined, not only what
    # it was determined to be.
    g.client_ip_info = get_client_ip_info(request, get_from_config(SYSCONF.OVERRIDECLIENT))
    g.client_ip = g.client_ip_info.ip
    set_request_context()


def set_request_context() -> None:
    """
    Writes the request-local data the policy checks read to the global flask variable: the HTTP headers, the
    policies collected for the response and the cache of the token owners.

    A before_request that does not call :func:`get_before_request_config` has to call this.
    """
    g.request_headers = request.headers
    g.policies = {}
    # The owners of the tokens of this request and the errors their lookup failed with, see resolve_token_owner()
    g.token_owners = {}
    g.token_owner_errors = {}


def resolve_token_owner(serial: str) -> User | None:
    """
    The owner of a token, or the owner as far as the database knows them - the realm and the resolver, but no
    login name - if they can not be looked up because their resolver was deleted or is unreachable.

    Looking an owner up queries the user store and waits out the timeout of an unreachable resolver, while the
    request hook and every policy check of one request ask for the same owner. The result is therefore kept for
    the rest of the request. A failed lookup is kept as well, to be reported by
    :func:`report_owner_lookup_error` once the audit entry of the request exists.

    :param serial: serial number of the token
    :return: the owner of the token, or None if the token has no owner
    :raises ResourceNotFoundError: if the token does not exist
    """
    # privacyidea.lib.token imports this module
    from privacyidea.lib.token import get_token_owner, get_token_owner_without_lookup

    owners = g.setdefault("token_owners", {})
    if serial not in owners:
        try:
            owners[serial] = get_token_owner(serial)
        except (UserError, ResolverError) as error:
            g.setdefault("token_owner_errors", {})[serial] = error
            owners[serial] = get_token_owner_without_lookup(serial)
    return owners[serial]


def report_owner_lookup_error(serial: str) -> None:
    """
    Report that the owner of a token could not be looked up by :func:`resolve_token_owner`, if that happened and
    was not reported yet. Does nothing otherwise.

    Without this, the request is only recorded with an empty user name next to the realm and the resolver of the
    owner, which looks exactly like a token without an owner. Writing the error to the audit entry lets the empty
    user explain itself where administrators look for it, so a misconfigured resolver - a wrong bind password or
    duplicate user ids raise the same ResolverError as an unreachable one - is not mistaken for a token that was
    never assigned.

    :param serial: serial number of the token whose owner was resolved
    """
    error = g.get("token_owner_errors", {}).pop(serial, None)
    if error is None:
        return
    message = f"The owner of the token {serial} can not be looked up: {error}"
    # A deleted resolver leaves a token orphaned for good, an unreachable one is a problem of its own
    log.log(logging.WARNING if isinstance(error, ResolverError) else logging.INFO, message)
    g.audit_object.add_to_log({"info": message}, add_with_comma=True)


def get_priority_from_param(param):
    """
    Return a dictionary of priorities as int from params like
    priority.key1=value1

    :param param: The params dictionary
    :type param: dict
    :return: dict
    """
    priority = {}
    for k, v in param.items():
        if k.startswith("priority.") and isinstance(v, int):
            priority[k[len("priority."):]] = int(v)
    return priority


def verify_auth_token(auth_token, required_role=None):
    """
    Check if a given auth token is valid.

    Return a dictionary describing the authenticated user.

    :param auth_token: The Auth Token
    :param required_role: list of "user" and "admin"
    :return: dict with authtype, realm, rights, role, username, exp, nonce
    :rtype: dict
    """
    r = None
    if required_role is None:
        required_role = ["admin", "user"]
    if auth_token is None:
        raise AuthError(_("Authentication failure. Missing Authorization header."), id=Error.AUTHENTICATE_AUTH_HEADER)

    try:
        headers = jwt.get_unverified_header(auth_token)
    except jwt.DecodeError as err:
        raise AuthError(_("Authentication failure. Error decoding the Authorization token:") + f" {err!s}",
                        id=Error.AUTHENTICATE_DECODING_ERROR)
    algorithm = headers.get("alg")
    wrong_username = None
    if algorithm in TRUSTED_JWT_ALGOS:
        # The trusted JWTs are RSA, PSS or elliptic curve signed
        trusted_jwts = current_app.config.get("PI_TRUSTED_JWT", [])
        for trusted_jwt in trusted_jwts:
            try:
                if trusted_jwt.get("algorithm") in TRUSTED_JWT_ALGOS:
                    j = jwt.decode(auth_token, trusted_jwt.get("public_key"), algorithms=[trusted_jwt.get("algorithm")])
                    if (dict((k, j.get(k)) for k in ("role", "resolver", "realm")) ==
                            dict((k, trusted_jwt.get(k)) for k in ("role", "resolver", "realm"))):
                        username = j.get("username")
                        if isinstance(username, str) and re.match(trusted_jwt.get("username") + "$", username):
                            r = j
                            break
                        else:
                            r = wrong_username = username
                else:
                    log.warning("Unsupported JWT algorithm in PI_TRUSTED_JWT.")
            except jwt.ExpiredSignatureError as err:
                # We have the correct token. It expired, so we raise an error
                raise AuthError(_("Authentication failure. Your token has expired:") + f" {err!s}",
                                id=Error.AUTHENTICATE_TOKEN_EXPIRED)
            except jwt.InvalidTokenError:
                # Wrong signature, wrong/disallowed algorithm, malformed, ... -> this
                # definition simply does not match; try the next one.
                log.info("A given JWT definition does not match.")

    if not r:
        try:
            r = jwt.decode(auth_token, current_app.secret_key, algorithms=['HS256'])
        except jwt.ExpiredSignatureError as err:
            raise AuthError(_("Authentication failure. Your token has expired:") + f" {err!s}",
                            id=Error.AUTHENTICATE_TOKEN_EXPIRED)
        except jwt.InvalidTokenError as err:
            # Covers DecodeError as well as InvalidAlgorithmError (a token whose alg is a
            # trusted-JWT algorithm but matches no PI_TRUSTED_JWT entry decodes here against
            # HS256 and would otherwise raise InvalidAlgorithmError). Normalising every
            # invalid token to an AuthError keeps callers from leaking an HTTP 500.
            raise AuthError(_("Authentication failure. Error decoding the Authorization token:") + f" {err!s}",
                            id=Error.AUTHENTICATE_DECODING_ERROR)
    if wrong_username:
        raise AuthError(_("Authentication failure. The username {wrong_username} "
                          "is not allowed to impersonate via JWT.").format(wrong_username=wrong_username))
    # Without a login name the user object of the request only restricts to a realm, or to nothing at all
    username = r.get("username")
    if not isinstance(username, str) or not username:
        raise AuthError(_("Authentication failure. The Authorization token does not name a user."),
                        id=Error.AUTHENTICATE_MISSING_USERNAME)
    if required_role and r.get("role") not in required_role:
        # If we require a certain role like "admin", but the users role does
        # not match
        raise AuthError(_("Authentication failure. You do not have the necessary "
                          "role ({required_role}) to access this resource!").format(required_role=required_role),
                        id=Error.AUTHENTICATE_MISSING_RIGHT)
    return r


def get_auth_token_from_request():
    """
    Return the auth token presented on the current request, looking at the
    ``PI-Authorization`` header first and falling back to ``Authorization``.

    :return: the token string, or None if neither header is set
    """
    return request.headers.get("PI-Authorization") or request.headers.get("Authorization")


def logged_in_user_from_token(token_payload):
    """
    Build the standard ``g.logged_in_user`` dict from a verified/decoded auth
    token payload.

    :param token_payload: the dict returned by ``verify_auth_token`` (or a
        decoded JWT) carrying ``username``, ``realm`` and ``role``
    :return: dict with ``username``, ``realm`` and ``role``
    """
    return {"username": token_payload.get("username"),
            "realm": token_payload.get("realm"),
            "role": token_payload.get("role")}


def is_fqdn(x):
    """
    Check whether a given string could plausibly be a FQDN.

    This checks, whether a string could be a FQDN. Please note, that this
    function will currently return true for plenty of strings, that are not
    actually valid FQDNs. This is expected. This function performs a simple
    plausibility check to ward against obvious mistakes, like a user
    accidentally putting in a full url with protocol. The caller should not
    rely on this function, if it is absolutely crucial, that the checked
    string is a valid FQDN. It is solely intended to be used to implement user
    convenience, by alerting the user early on, if they have misunderstood
    a particular fields purpose.

    :param x: String to check.
    :type x: basestring
    :return: Whether the given string may plausibly be a FQDN.
    :rtype: bool
    """
    return set(string.punctuation).intersection(x).issubset({'-', '.'})


def map_error_to_code(error: Exception, default: int = 500) -> int:
    error_mapping: dict[type[Exception], int] = {
        PrivacyIDEAError: 400,
        AuthError: 401,
        PolicyError: 403,
        ResourceNotFoundError: 404,
        ConflictError: 409,
        NotImplementedError: 501,
    }
    # return the code for the closest ancestor that is in the map
    for cls in type(error).mro():
        if cls in error_mapping:
            return error_mapping[cls]
    return default


def hardening_action_active(g, request, action) -> bool:
    """
    Return whether the given HARDENING-scope policy action matches the current
    request.

    Hardening policies are evaluated without user/realm/resolver/time conditions
    (client IP and user agent matching still apply). The evaluation is
    defensive: an incomplete request context (for example an error raised early
    in before_request, before g.client_ip was set) or a failure of the policy
    backend results in ``False`` rather than an exception, so callers in error
    handlers cannot themselves fail with a 500.
    """
    try:
        _complete_policy_context(g, request)
        # Skip the policy evaluation entirely when no hardening policy is
        # configured. This keeps high-volume endpoints fast while the feature is
        # disabled instead of running a full policy match on every request.
        if not g.policy_object.list_policies(scope=SCOPE.HARDENING, active=True):
            return False
        # Match.action_only matches the client IP and user agent implicitly.
        return Match.action_only(g, scope=SCOPE.HARDENING, action=action).any(write_to_audit_log=False)
    except Exception:
        return False


def _complete_policy_context(g, request) -> None:
    """
    Set the values that policy matching reads from ``g`` and that the request does not have yet: the policy object,
    the client IP, the serial and the user agent.

    ``before_request`` sets them, but an error that it raises before it sets them leaves them out, for example a
    failed database read. The error handlers and the response hooks match policies for such a request as well. The
    client IP comes from the request, with the override configuration if the configuration can be read. The serial
    is None.

    :param g: the flask ``g`` object
    :param request: the current request
    """
    if not hasattr(g, "policy_object"):
        g.policy_object = PolicyClass()
    if not hasattr(g, "client_ip") or not g.client_ip:
        try:
            override_client = get_from_config(SYSCONF.OVERRIDECLIENT)
        except Exception:
            override_client = None
        g.client_ip_info = get_client_ip_info(request, override_client)
        g.client_ip = g.client_ip_info.ip
    if not hasattr(g, "serial"):
        g.serial = None
    if not g.get("user_agent"):
        g.user_agent = get_useragent_name(request)


def _is_authentication_endpoint(request) -> bool:
    """
    True if the current request targets an authentication endpoint: any
    /validate route, or the /auth login (not other jwtauth routes such as
    /auth/rights).
    """
    # The blueprint names are stable string constants, so we compare against
    # them directly instead of importing the blueprints (which would import
    # from this module) on the error-handling path.
    if request.blueprint == "validate_blueprint":
        return True
    return request.blueprint == "jwtauth" and request.path.endswith("/auth")


def get_auth_error_status_code(error: Exception) -> int:
    """
    Determine the HTTP status code for an error raised during authentication.

    Normally this is the error's mapped status code (e.g. 401 for AuthError,
    403 for PolicyError, 404 for ResourceNotFoundError, 400 for other
    PrivacyIDEAErrors such as a denied authorization). If the
    hide_auth_error_status policy (HARDENING scope) is set, the distinct 4xx
    codes are collapsed into a uniform 401, so the status code cannot be used
    to distinguish why the authentication failed.

    Server faults (5xx) are never masked, so a real internal error is not
    disguised as an authentication failure. Only requests to the authentication
    endpoints (the /auth login and /validate) are affected, so the same error
    types raised on other endpoints keep their regular status code.
    """
    mapped_code = map_error_to_code(error)
    # Already 401 -> nothing to normalize (avoids a policy match on the
    # high-volume failed-login path). Never collapse server faults to 401.
    if mapped_code == 401 or mapped_code >= 500:
        return mapped_code
    if not _is_authentication_endpoint(request):
        return mapped_code
    return 401 if hardening_action_active(g, request, PolicyAction.HIDE_AUTH_ERROR_STATUS) else mapped_code


def hide_specific_error_message(request, response):
    """
    Mask the specific reason of a failed authentication when the
    ``hide_specific_error_message`` policy (AUTH scope) matches the request
    user.

    This is the single implementation of the masking behaviour. It is applied
    once, centrally, from the shared after-request handler
    (:func:`privacyidea.api.before_after.mask_authentication_error_response`) for the
    ``/validate/check`` and ``/auth`` endpoints, so it has to handle every shape
    a failed-authentication response can take:

    * a *rejected* authentication returned by the view - ``result.status`` is
      ``True``, ``result.value`` is falsy and ``result.authentication`` is
      ``REJECT`` - where only the ``detail`` object exists, and
    * an *error* response built by an error handler - ``result.status`` is
      ``False`` - where both ``result.error`` and ``detail`` exist.

    A successful authentication or an open challenge is left untouched. The
    message is replaced by a generic string - or, where a conditional-access
    gate claimed one, by that message - and the error code (if present) is
    remapped to the generic ``AUTHENTICATE`` id, so a masked failure is
    indistinguishable from any other unspecified authentication failure. The
    original, specific message is expected to have been written to the audit log
    already, so the administrator still sees the real reason.

    If the policy check fails, for example because the database is not available, the response is masked as well.

    :param request: the request object
    :param response: the response object
    :return: the (in-place modified) response
    """
    if not response.is_json:
        return response
    content = response.json
    if not isinstance(content, dict):
        return response
    result = content.get("result") or {}
    rejected = not result.get("value") and result.get("authentication") == AUTH_RESPONSE.REJECT
    errored = result.get("status") is False
    if not (rejected or errored):
        return response

    user_object = request.User if hasattr(request, "User") else None
    try:
        # The error response of a request whose before_request failed early passes this hook as well.
        _complete_policy_context(g, request)
        hide = Match.user(g, scope=SCOPE.AUTH, action=PolicyAction.HIDE_SPECIFIC_ERROR_MESSAGE,
                          user_object=user_object).any(write_to_audit_log=g.get("audit_object") is not None)
    except Exception as error:
        # A response hook must not raise: Flask then skips the remaining hooks, the response signature among them.
        # Without an answer from the policy check, the response is masked, so that a failed check never shows a
        # message that the policy hides.
        log.warning(f"Could not check the policy action {PolicyAction.HIDE_SPECIFIC_ERROR_MESSAGE!r} "
                    f"for this response, so the response is masked: {error!r}")
        hide = True
    if not hide:
        return response

    # A conditional-access message is kept: an admin either wrote it on the stage or turned it on by policy, so it
    # is not what this action is here to suppress. Taken from the claim rather than from the body: the claim holds
    # only what conditional access itself said, where the body holds the token's own reason whenever a rejection said
    # nothing - and that reason is exactly what this does suppress.
    message = claimed_ca_message() or str(GENERIC_AUTH_FAILURE)
    error = result.get("error")
    if isinstance(error, dict):
        error["message"] = message
        # Remap to the generic AUTHENTICATE id, so a masked failure is
        # indistinguishable from any other unspecified auth failure.
        error["code"] = Error.AUTHENTICATE
    # Overwrite the whole detail object, so it always has the same content and
    # future additions cannot accidentally leak information either.
    threadid = (content.get("detail") or {}).get("threadid") or threading.current_thread().ident
    content["detail"] = {"message": message, "threadid": threadid}
    response.set_data(json.dumps(content))
    return response


def construct_radius_response(request, response):
    """
    Shape a ``/validate/radiuscheck`` response into the RADIUS adapter format:
    an empty body with HTTP ``204`` for a successful authentication and an empty
    HTTP ``400`` for every other outcome (a failed authentication or any error,
    including a server fault).

    A RADIUS adapter only consumes the status code, so the JSON body is dropped
    entirely. This is the single implementation, applied centrally from the
    shared after-request handler; it is a no-op for any other route.

    :param request: the request object
    :param response: the response object
    :return: the (possibly replaced) response
    """
    url_rule = getattr(request, "url_rule", None)
    if url_rule is None or url_rule.rule != "/validate/radiuscheck":
        return response
    return_code = 400  # generic 400 error by default
    if response.is_json:
        content = response.json
        if isinstance(content, dict):
            result = content.get("result") or {}
            if result.get("status") and result.get("value"):
                # user was successfully authenticated
                return_code = 204
    # send empty body
    resp = make_response("", return_code)
    # tell other handlers (e.g. sign_response) there is no JSON content
    resp.mimetype = "text/plain"
    return resp
