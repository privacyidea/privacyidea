# (c) NetKnights GmbH 2026,  https://netknights.it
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
#
# SPDX-FileCopyrightText: 2026 NetKnights GmbH <https://netknights.it>
# SPDX-License-Identifier: AGPL-3.0-or-later
import logging
from enum import Enum

from privacyidea.lib.autoresync import LOG_AUTORESYNC_KEY

log = logging.getLogger(__name__)

# Key under which the classified AuthEventType is carried from lib to api layer.
#
# **Every one of these keys travels in a dict the api layer also answers the client with.** A view reads them by
# popping (this key directly, the reason via :func:`~privacyidea.api.lib.utils.pop_auth_event_reason`), and whatever a
# view forgets is dropped where the response body is built - see INTERNAL_CLASSIFICATION_KEYS and
# :func:`strip_internal_classification` below. Popping is therefore how a view *reads* the classification, not what
# keeps it out of the response: that is the boundary's job, so a new caller cannot leak by forgetting.
#
# Carrying it in the reply is what stays, for now. The alternatives - handing it over on ``g``, or giving every policy
# helper a return type that separates the two halves - are a refactor of the whole policy-helper layer rather than of
# this feature, and both trade "the view must pop" for "the value must not go stale between two lib calls in one
# request", which fails more quietly. The channel is the status quo made safe at its exit rather than made ideal.
AUTH_EVENT_TYPE_KEY = "authentication_event_type"

# Key set on token.auth_details when the token is verified without a first factor (knowledge factor), i.e. otppin=none.
NO_FIRST_FACTOR_KEY = "no_first_factor"

# Key set on token.auth_details when the answered transaction holds only expired challenges for this token. Recorded
# where they are read (TokenClass.has_db_challenge_response) because that is the last moment they exist: checking the
# answer ends in challenge_janitor(), which deletes exactly those rows.
CHALLENGE_LAPSED_KEY = "challenge_lapsed"

# Keys carrying the classified AuthEventReason (and its detail dict) from lib to api, alongside AUTH_EVENT_TYPE_KEY -
# stripped at the same boundary. The detail dict is the one of the three that is specific to a request (which policy
# decided, which serial failed for which reason), so it is the one a leak would actually tell the client something by.
# The reason travels the same three routes the event type does: token.auth_details for a per-token finding, the
# reply_dict for the request's classification, and the view's own context dict. A per-token finding is a single
# reason, while the request-level classification is the list of them (see order_request_reasons); the api layer
# accepts either and always records a list (see pop_auth_event_reason).
AUTH_EVENT_REASON_KEY = "authentication_event_reason"
#: Reply-dict key carrying the classified reason's detail from the lib layer to the api layer.
AUTH_EVENT_REASON_DETAIL_KEY = "authentication_event_reason_detail"

# The key the reason's detail dict is stored under inside the row's ``other_info``. One namespace of its own, so the
# rest of other_info stays what a token reported about itself and neither has to know about the other.
#: Key the reason's detail dict is stored under inside an entry's ``other_info``.
REASON_DETAIL_INFO_KEY = "reason_detail"

# Key carrying the serials of the tokens the classified event came from, from lib to api, for the log row's ``serial``
# column - stripped at the same boundary as the keys above. Internal because the response names at most the one token
# it is about (see check_token_list) while the log names every one: a wrong first factor is checked against each of
# the user's usable tokens, and each takes the failcount increment (IncFailCountOnFalsePin), so a row naming none of
# them could not explain why those failcounters rose.
#
# Set for a failed outcome only, and empty where no token produced the event (the NO_USABLE_TOKEN fallback) - which is
# what tells the WebUI whether the row's findings (see AUTH_EVENT_REASON_DETAIL_KEY) are its explanation or the
# context beside it.
AUTH_EVENT_SERIALS_KEY = "authentication_event_serials"


# Key set on token.auth_details when the token logged its own outcome and no terminal event should be added on top.
# A push_wait timeout sets this: the unanswered challenge is recorded only as CHALLENGE_TRIGGERED, not an MFA_FAIL.
SUPPRESS_TERMINAL_EVENT_KEY = "suppress_terminal_authentication_event"

# Key a token sets in its reply to carry the challenge transaction_id to the terminal authentication-log row without
# exposing it in the response. push_wait uses it so its LOGIN_SUCCESS row correlates with the trigger and out-of-band
# answer; the API layer pops it from the response details before sending.
LOG_TRANSACTION_ID_KEY = "log_transaction_id"

# Every key that travels from the lib layer to the api layer in a dict the response is then built from, and that must
# never reach the client. The keys a token only ever sets on its own ``auth_details`` (NO_FIRST_FACTOR_KEY,
# CHALLENGE_LAPSED_KEY, SUPPRESS_TERMINAL_EVENT_KEY) are deliberately not here: that dict is the token layer's own
# state and is never handed to a client - a key that starts travelling in a reply belongs in this set.
#: The classification keys stripped at the lib/api boundary, so none of them can reach a client.
INTERNAL_CLASSIFICATION_KEYS = frozenset({AUTH_EVENT_TYPE_KEY, AUTH_EVENT_REASON_KEY, AUTH_EVENT_REASON_DETAIL_KEY,
                                          AUTH_EVENT_SERIALS_KEY, LOG_TRANSACTION_ID_KEY, LOG_AUTORESYNC_KEY})


def strip_internal_classification(details):
    """
    Remove every :data:`INTERNAL_CLASSIFICATION_KEYS` entry from *details*, in place, and return it.

    The last thing that happens to a response body before it is built (see
    :func:`~privacyidea.lib.utils.prepare_result` and :func:`~privacyidea.api.lib.utils.send_error`), so that a view
    that forgot to take the classification off a lib call's reply cannot leak it. Views still pop the keys where they
    read them - this is the backstop, not the mechanism, and it is deliberately at the boundary rather than in each
    view, because "every future caller remembers" is exactly what a boundary is for.

    :param details: the reply/details dict about to be answered with, or anything that is not a dict (left alone)
    :return: *details*
    """
    if isinstance(details, dict):
        for key in INTERNAL_CLASSIFICATION_KEYS:
            details.pop(key, None)
    return details


class AuthEventType(str, Enum):
    """
    Event types written to the authentication log.

    ``str`` is used instead of ``StrEnum`` (3.11+) for compatibility with Python 3.10. The ``__str__`` override
    normalizes ``str()``/f-string output to the value across all supported versions (3.10-3.14); without it the
    output would differ between versions.
    """
    # An authorization policy or the server configuration blocked the authentication
    NOT_AUTHORIZED = "NOT_AUTHORIZED"
    # Wrong user store password
    PASSWORD_FAIL = "PASSWORD_FAIL"
    # Wrong token pin
    PIN_FAIL = "PIN_FAIL"
    # PIN skipped (otppin=none / otponly=1) but the OTP itself is wrong.
    TOKEN_ONLY_FAIL = "TOKEN_ONLY_FAIL"
    # Correct first factor (pin / password), but the second factor failed, e.g. wrong OTP.
    MFA_FAIL = "MFA_FAIL"
    # Username not found in any resolver, or the resolved user is empty.
    USER_UNKNOWN = "USER_UNKNOWN"
    # The credential identified its user, but the login name and realm that a session carries do not lead back to
    # them: another user of the realm has the same login name and the realm's resolver order finds them first, so
    # the session would act as that other user. Unlike USER_UNKNOWN the login name resolves - just to somebody
    # else.
    LOGIN_NAME_NOT_UNIQUE = "LOGIN_NAME_NOT_UNIQUE"
    # The user store failed to answer the lookup of the login name (e.g. the LDAP server is busy, the SQL query
    # failed, the HTTP user store answered with a server error). Unlike USER_UNKNOWN it says nothing about the login
    # name, so the request is refused without anything being decided about the user.
    USER_STORE_UNAVAILABLE = "USER_STORE_UNAVAILABLE"
    # User is known but has no tokens assigned, or the requested token does not exist.
    NO_TOKEN = "NO_TOKEN"
    # Tokens exist but every one is unusable (revoked, locked, disabled, expired, or over max-fail).
    NO_USABLE_TOKEN = "NO_USABLE_TOKEN"
    # The request named no token type the endpoint can start an authentication for: the type parameter is missing, or
    # names a type this endpoint does not support. About the *request*, not about the tokens a user owns - which is what
    # NO_TOKEN / NO_USABLE_TOKEN above are for.
    INVALID_TOKEN_TYPE = "INVALID_TOKEN_TYPE"
    # Authentication fully succeeded.
    LOGIN_SUCCESS = "LOGIN_SUCCESS"
    # Challenge answered correctly, but the token requires at least one further challenge.
    CHALLENGE_CONTINUED = "CHALLENGE_CONTINUED"
    # A challenge was created and sent to the client (push notification, trigger_challenge, passkey, …).
    CHALLENGE_TRIGGERED = "CHALLENGE_TRIGGERED"
    # A challenge was asked for but the server could not produce one - a required policy is missing, or creating it
    # failed. The failure counterpart of CHALLENGE_TRIGGERED, as CHALLENGE_ANSWERED_FAIL is of the ANSWERED pair.
    # E.g. used for /validate/initialize where a challenge is NOT triggered by a password / pin.
    CHALLENGE_TRIGGER_FAIL = "CHALLENGE_TRIGGER_FAIL"
    # Push challenge approved on the smartphone (out-of-band, signature verified).
    CHALLENGE_ANSWERED_OUT_OF_BAND = "CHALLENGE_ANSWERED_OUT_OF_BAND"
    # Challenge response is wrong, expired, or the transaction_id is unknown. A FIDO2 answer (passkey, WebAuthn) that
    # does not verify is one too.
    CHALLENGE_ANSWERED_FAIL = "CHALLENGE_ANSWERED_FAIL"
    # Push challenge rejected on the smartphone without saying why: a legacy app that does not send a decline
    # reason at all, or one that sent a reason this server version does not know. The unspecified bucket, so an
    # unrecognized reason is never read as the repudiation below.
    CHALLENGE_DECLINED = "CHALLENGE_DECLINED"
    # The user rejected a push challenge they say they did not trigger (decline reason "unknown_trigger"). Unlike
    # every other failure here, this is the user attesting to an attempt rather than the server inferring one from
    # a failed credential - and the attestation is signed by the smartphone, so it cannot be forged or suppressed
    # by whoever triggered the challenge. Where the challenge came from /validate/check it also means the first
    # factor was accepted, i.e. someone else is holding a working credential.
    CHALLENGE_DECLINED_UNKNOWN_TRIGGER = "CHALLENGE_DECLINED_UNKNOWN_TRIGGER"
    # The user aborted a push challenge they triggered themselves (decline reason "cancelled"). Abandonment, not a
    # failed attempt, which is why the failure rate limits in policy_template do not count it.
    CHALLENGE_CANCELLED = "CHALLENGE_CANCELLED"
    # a successful authentication triggered the enrollment of a new token type to complete the authentication
    ENROLLMENT_TRIGGERED = "ENROLLMENT_TRIGGERED"
    # cancelling the enrollment failed (unknown or already-consumed transaction_id).
    ENROLLMENT_CANCELED_FAIL = "ENROLLMENT_CANCELED_FAIL"
    # Completing the enrollment of a token during authentication failed: a required enrollment policy is missing, or
    # the registration data from the authenticator was rejected.
    ENROLLMENT_FAIL = "ENROLLMENT_FAIL"
    # Fallback used when authentication fails but no other event type was set, so the failure is still recorded.
    UNKNOWN_FAIL_REASON = "UNKNOWN_FAIL_REASON"
    # The request was classified as a success or a pending challenge, but still ended in an error response, e.g.
    # raised by a post-policy. An error after a failed authentication keeps the failure's own type. The error message
    # is recorded in the other info.
    POST_AUTHENTICATION_FAIL = "POST_AUTHENTICATION_FAIL"

    # --- written by conditional access itself, before any credential check ---------------------------------------
    # These three classify a request the conditional-access pre-check turned away, which is why none of them is ever
    # produced by a token flow (see CA_ENFORCEMENT_EVENT_TYPES). Each names the condition that ended the
    # request, like USER_UNKNOWN or NO_TOKEN above.
    #
    # A user lock in force turned the request away. Note the word order: USER_LOCKED is the rejection, while the
    # LOCK_USER action (in conditional_access_outcome.action_type) is the lock being created.
    USER_LOCKED = "USER_LOCKED"
    # A source-IP block in force turned the request away.
    IP_BLOCKED = "IP_BLOCKED"
    # A conditional-access policy's DENY action decided this single request. Named after the effect rather than the
    # action, because DENY is a ConditionalAccessAction value stored in the adjacent outcome table.
    ACCESS_DENIED = "ACCESS_DENIED"

    # --- written by the remembered-device and API-client layers, outside any token flow ----------------------------
    # Unlike the three above, these are trackable: they are signals about the request's *client*, not a rejection
    # conditional access itself issued, so a policy counting them (e.g. a threshold of one, to lock or notify
    # immediately) does not feed itself.
    #
    # A presented remember-device cookie carried a stale counter beyond the grace window - the rotating-token scheme's
    # definition of a stolen cookie (see privacyidea.lib.remembered_device). The whole device series has already been
    # deleted by the time this is logged.
    DEVICE_TOKEN_REUSED = "DEVICE_TOKEN_REUSED"
    # A request carried a valid API key (correct secret) whose client is suspended. The request was not identified
    # by it (g.client_id stays None), so whatever the request does otherwise proceeds unauthenticated by that key.
    SUSPENDED_API_KEY_USED = "SUSPENDED_API_KEY_USED"

    # --- written by /validate/offlinerefill ------------------------------------------------------------------------
    # Kept apart from LOGIN_SUCCESS and the token-flow failures: a refill is an offline client renewing its material,
    # not a login, so a policy counting logins must not count refills by accident.
    #
    # The refilltoken was accepted and the client received fresh offline material and a new refilltoken.
    OFFLINE_REFILL_SUCCESS = "OFFLINE_REFILL_SUCCESS"
    # The refill was refused; the reasons say why (token state, WRONG_OTP or one of the offline refill reasons).
    OFFLINE_REFILL_FAIL = "OFFLINE_REFILL_FAIL"

    def __str__(self) -> str:
        return self.value


class AuthEventReason(str, Enum):
    """
    Why an :class:`AuthEventType` came out the way it did.

    The event type answers *what* happened to a request; several distinct causes share one of them, and the cause is
    what an admin has to act on. ``NO_USABLE_TOKEN`` is the clearest case: it is the same event whether every token is
    disabled, past its failcount, outside its validity period or simply not yet enrolled, which are four different
    pieces of advice for the person reading the log. Recording the reasons separately keeps the event vocabulary small
    (a row is still classified by exactly one event) while making the log answer "why".

    A reason is **machine-readable and low-cardinality**, so it can be filtered on like an event type. Anything
    specific to one request (which policy denied it, which serial failed for which reason) goes in the row's
    ``other_info`` instead; see :data:`AUTH_EVENT_REASON_DETAIL_KEY`.

    An entry carries **every** reason its request produced - a user's tokens can fail differently within one request,
    and each of those is a separate piece of advice, filterable on its own. They are listed in the order declared
    below (see :func:`order_request_reasons`), which is for determinism rather than importance: no reason outranks
    another, and none is dropped in favour of one. Not every event has one: ``LOGIN_SUCCESS`` needs none, and a
    request nobody classified simply has an empty list, which is why the reasons are rows of their own and no code
    path is obliged to add any.

    The order the members are declared in therefore *is* the order they are recorded in: keep the groups below
    together when adding one.

    ``str``/``Enum`` (not ``StrEnum``) for Python 3.10, like :class:`AuthEventType`.
    """
    # --- the token's own state (see TokenClass.check_all and the filters ahead of it) -----------------------------
    # The token is disabled.
    TOKEN_DISABLED = "TOKEN_DISABLED"
    # The token is revoked, which is permanent - unlike being disabled.
    TOKEN_REVOKED = "TOKEN_REVOKED"
    # The token's failcounter is at or past its maximum.
    TOKEN_FAILCOUNT_EXCEEDED = "TOKEN_FAILCOUNT_EXCEEDED"
    # The token's own success/failure auth counter is exhausted (count_auth_max / count_auth_success_max).
    TOKEN_AUTH_COUNTER_EXCEEDED = "TOKEN_AUTH_COUNTER_EXCEEDED"
    # Now is outside the token's validity period.
    TOKEN_OUTSIDE_VALIDITY_PERIOD = "TOKEN_OUTSIDE_VALIDITY_PERIOD"
    # The token's enrollment was never completed (rollout state clientwait / verify_pending).
    TOKEN_NOT_YET_ENROLLED = "TOKEN_NOT_YET_ENROLLED"
    # A policy disabled this token's whole type for the request (PolicyAction.DISABLED_TOKEN_TYPES).
    TOKEN_TYPE_DISABLED = "TOKEN_TYPE_DISABLED"
    # The token type excluded itself from *this* request (TokenClass.use_for_authentication) - e.g. an
    # application-specific password whose service_id does not match the one the request names - or can not be
    # triggered at /validate/triggerchallenge (TokenClass.can_trigger_challenge), e.g. a passkey without
    # passkey_trigger_by_pin.
    TOKEN_NOT_APPLICABLE = "TOKEN_NOT_APPLICABLE"
    # The token type has no challenge mode, so no challenge can be triggered for it (e.g. spass, sshkey).
    TOKEN_NO_CHALLENGE_MODE = "TOKEN_NO_CHALLENGE_MODE"

    # --- authorization, i.e. a policy or the server configuration refusing the request ---------------------------
    # An authorization policy denied the request outright (PolicyAction.AUTHORIZED = deny). The others below are
    # authorization decisions too, each naming the specific policy or limit that refused it; this one is the plain deny.
    AUTHORIZATION_DENIED = "AUTHORIZATION_DENIED"
    # The type of the token used is not one the tokentype policy allows (PolicyAction.TOKENTYPE).
    TOKENTYPE_NOT_ALLOWED = "TOKENTYPE_NOT_ALLOWED"
    # The serial of the token used does not match the serial policy (PolicyAction.SERIAL).
    SERIAL_NOT_ALLOWED = "SERIAL_NOT_ALLOWED"
    # A tokeninfo field of the token used does not match the tokeninfo policy (PolicyAction.TOKENINFO).
    TOKENINFO_MISMATCH = "TOKENINFO_MISMATCH"
    # The user made too many failed attempts inside the policy's time limit (auth_max_fail).
    AUTH_MAX_FAIL = "AUTH_MAX_FAIL"
    # The user made too many *successful* authentications inside the policy's time limit (auth_max_success).
    AUTH_MAX_SUCCESS = "AUTH_MAX_SUCCESS"
    # The token's last successful authentication is too long ago (last_auth).
    LAST_AUTH_TOO_OLD = "LAST_AUTH_TOO_OLD"
    # The WebUI login is disabled for the user (login_mode=disable), for the password and the passkey login alike.
    LOGIN_MODE_DISABLED = "LOGIN_MODE_DISABLED"
    # A WebUI login without a username was refused because WEBUI_PASSKEY_LOGIN_ENABLED is off in pi.cfg.
    WEBUI_PASSKEY_LOGIN_DISABLED = "WEBUI_PASSKEY_LOGIN_DISABLED"

    # --- the credentials themselves ------------------------------------------------------------------------------
    # The first factor was right (or not required) but the OTP was not. There is deliberately no reason for a wrong
    # first factor: the event type already says which credential failed (PASSWORD_FAIL, PIN_FAIL), so a reason
    # repeating it would add nothing. WRONG_OTP earns its place because MFA_FAIL is also what a token in a state the
    # request never got to check looks like.
    WRONG_OTP = "WRONG_OTP"

    # --- challenge-response --------------------------------------------------------------------------------------
    # The challenge could not be sent to the user: the SMS or email gateway failed, or a push token has no push
    # gateway or its push gateway failed while polling is not allowed.
    CHALLENGE_NOT_DELIVERED = "CHALLENGE_NOT_DELIVERED"
    # The response did not match the challenge.
    CHALLENGE_WRONG_RESPONSE = "CHALLENGE_WRONG_RESPONSE"
    # A passkey or WebAuthn token gave a valid answer to the challenge, but did not verify the user (with a PIN or a
    # fingerprint, for example), and the request requires the user verification. The event type stays the one of a
    # wrong answer, so conditional access counts it in the same way.
    USER_VERIFICATION_MISSING = "USER_VERIFICATION_MISSING"
    # The transaction the response names holds no challenge for this token: already consumed, belonging to another
    # token, never issued - or expired and no longer stored (see CHALLENGE_EXPIRED).
    CHALLENGE_UNKNOWN_TRANSACTION = "CHALLENGE_UNKNOWN_TRANSACTION"
    # The challenge was still stored but had lapsed when the response arrived. Worth telling apart from a wrong
    # response: the user answered correctly, only too late, which is a timeout to raise rather than an attack.
    #
    # Best-effort, since it depends on the lapsed challenge still being readable: the database backend keeps the row
    # until a janitor removes it, while the Redis backend gives the key a TTL of the challenge validity plus a small
    # buffer (``_TTL_BUFFER_SECONDS``), so an answer arriving well after the expiry finds nothing and is recorded as
    # CHALLENGE_UNKNOWN_TRANSACTION instead.
    CHALLENGE_EXPIRED = "CHALLENGE_EXPIRED"
    # The response matched, but the token may not complete a challenge (its state changed since the trigger).
    TOKEN_NOT_FIT_FOR_CHALLENGE = "TOKEN_NOT_FIT_FOR_CHALLENGE"
    # The challenge was explicitly rejected on the device. Carried by all three decline event types, and says only
    # where the refusal came from: which refusal it was is the event type's job (CHALLENGE_DECLINED_UNKNOWN_TRIGGER,
    # CHALLENGE_CANCELLED, or the unspecified CHALLENGE_DECLINED), so a reason per variant would repeat it - the same
    # reasoning that leaves a wrong first factor without a reason of its own.
    CHALLENGE_DECLINED_ON_DEVICE = "CHALLENGE_DECLINED_ON_DEVICE"

    # --- offline refill (/validate/offlinerefill) ----------------------------------------------------------------
    # The refilltoken the client sent does not match the stored one: stale after a missed rotation, or replayed.
    REFILLTOKEN_MISMATCH = "REFILLTOKEN_MISMATCH"
    # The token is not attached to any machine with the offline application.
    NOT_AN_OFFLINE_TOKEN = "NOT_AN_OFFLINE_TOKEN"
    # A WebAuthn/Passkey refill whose user agent names no machine, so no machine-specific refilltoken can be looked up.
    MACHINE_NOT_IDENTIFIED = "MACHINE_NOT_IDENTIFIED"

    def __str__(self) -> str:
        return self.value


def order_request_reasons(reasons) -> list[AuthEventReason]:
    """
    Order the per-token reasons of one request into the list that goes in the entry's reason rows, in the order
    :class:`AuthEventReason` declares them (token state, then authorization, then the credentials, then
    challenge-response), with duplicates removed. A request rarely fails for one reason - a user with three tokens can
    have one revoked, one past its failcount and one that simply got the wrong OTP - and every one of them is
    recorded, so a filter on any of them finds the request. Which token failed for which reason stays in
    ``other_info`` (see :data:`AUTH_EVENT_REASON_DETAIL_KEY`).

    The order is the vocabulary's own, deliberately, and says nothing about which reason matters more: they are all
    recorded and all filterable, so ranking them would be a judgement nobody needs made - and a second list to keep in
    step with this enum, which a new member could be forgotten from. What the order does buy is determinism: the same
    findings always read the same way, in the log and in the WebUI.

    Values that are not a member are logged and dropped, so a caller that recorded a bare string on
    ``token.auth_details`` degrades the classification rather than breaking the authentication (mirrors
    :func:`reduce_request_events`). Accepting plain strings is what keeps that promise: converting them in the
    *caller's* generator would raise ``ValueError`` past this guard and turn a mislabelled reason into a failed
    authentication.

    :param reasons: an iterable of :class:`AuthEventReason` members or of their values
    :return: the known reasons, in vocabulary order and deduplicated; empty if *reasons* holds none
    """
    known: set[AuthEventReason] = set()
    for reason in reasons:
        try:
            known.add(AuthEventReason(reason))
        except ValueError:
            log.debug(f"Ignoring authentication reason {reason!r}, which is not an AuthEventReason.")
    return [reason for reason in AuthEventReason if reason in known]


def build_reason_detail(reasons: dict | None = None, policies: list | None = None) -> dict | None:
    """
    Build the reason-detail dict recorded under :data:`REASON_DETAIL_INFO_KEY`, or ``None`` when there is nothing to
    record.

    The one place its structure is defined, so every layer that adds to it - the token layer with its per-serial
    findings, a policy layer with the rules that decided - writes the same shape. The detail is *merged* on the way
    into the row (see :meth:`~privacyidea.lib.conditional_access.request_context.ConditionalAccessContext.reclassify`),
    so each layer only passes its own half.

    :param reasons: what each token was found to be, keyed by serial
    :param policies: the names of the policies that decided the request
    :return: the detail dict, or ``None`` if both parts are empty
    """
    detail = {}
    if reasons:
        detail["reasons"] = {serial: str(reason) for serial, reason in reasons.items()}
    if policies:
        detail["policies"] = policies
    return detail or None


class AuthEventOutcome(str, Enum):
    """
    Outcome class of an :class:`AuthEventType`: did the authentication ``SUCCESS`` (succeed), ``FAILURE`` (fail/get
    denied), or is it ``PENDING`` (still in flight -- a challenge was sent/continued/approved out of band, or an
    enrollment was triggered).

    This is a domain classification, not a presentation/severity choice: it lets callers group events by result --
    e.g. a conditional-access policy condition selecting all failed events, or the WebUI coloring a row -- without
    enumerating each event type. ``str``/``Enum`` (not ``StrEnum``) for 3.10 compatibility, like :class:`AuthEventType`.
    """
    SUCCESS = "success"
    FAILURE = "failure"
    PENDING = "pending"

    def __str__(self) -> str:
        return self.value


# Outcome of each event type. Every AuthEventType must be classified here; EventTypeOutcomeTestCase asserts
# completeness so a new event type cannot be added without giving it an outcome.
#: The :class:`AuthEventOutcome` of every :class:`AuthEventType`; read through :func:`outcome_of`.
EVENT_TYPE_OUTCOME: dict[AuthEventType, AuthEventOutcome] = {
    AuthEventType.LOGIN_SUCCESS: AuthEventOutcome.SUCCESS,
    AuthEventType.CHALLENGE_TRIGGERED: AuthEventOutcome.PENDING,
    AuthEventType.CHALLENGE_CONTINUED: AuthEventOutcome.PENDING,
    AuthEventType.CHALLENGE_ANSWERED_OUT_OF_BAND: AuthEventOutcome.PENDING,
    AuthEventType.ENROLLMENT_TRIGGERED: AuthEventOutcome.PENDING,
    AuthEventType.NOT_AUTHORIZED: AuthEventOutcome.FAILURE,
    AuthEventType.PASSWORD_FAIL: AuthEventOutcome.FAILURE,
    AuthEventType.PIN_FAIL: AuthEventOutcome.FAILURE,
    AuthEventType.TOKEN_ONLY_FAIL: AuthEventOutcome.FAILURE,
    AuthEventType.MFA_FAIL: AuthEventOutcome.FAILURE,
    AuthEventType.USER_UNKNOWN: AuthEventOutcome.FAILURE,
    AuthEventType.LOGIN_NAME_NOT_UNIQUE: AuthEventOutcome.FAILURE,
    AuthEventType.USER_STORE_UNAVAILABLE: AuthEventOutcome.FAILURE,
    AuthEventType.NO_TOKEN: AuthEventOutcome.FAILURE,
    AuthEventType.NO_USABLE_TOKEN: AuthEventOutcome.FAILURE,
    AuthEventType.INVALID_TOKEN_TYPE: AuthEventOutcome.FAILURE,
    AuthEventType.CHALLENGE_ANSWERED_FAIL: AuthEventOutcome.FAILURE,
    AuthEventType.CHALLENGE_TRIGGER_FAIL: AuthEventOutcome.FAILURE,
    AuthEventType.CHALLENGE_DECLINED: AuthEventOutcome.FAILURE,
    AuthEventType.CHALLENGE_DECLINED_UNKNOWN_TRIGGER: AuthEventOutcome.FAILURE,
    AuthEventType.CHALLENGE_CANCELLED: AuthEventOutcome.FAILURE,
    AuthEventType.ENROLLMENT_CANCELED_FAIL: AuthEventOutcome.FAILURE,
    AuthEventType.ENROLLMENT_FAIL: AuthEventOutcome.FAILURE,
    AuthEventType.UNKNOWN_FAIL_REASON: AuthEventOutcome.FAILURE,
    AuthEventType.POST_AUTHENTICATION_FAIL: AuthEventOutcome.FAILURE,
    AuthEventType.USER_LOCKED: AuthEventOutcome.FAILURE,
    AuthEventType.IP_BLOCKED: AuthEventOutcome.FAILURE,
    AuthEventType.ACCESS_DENIED: AuthEventOutcome.FAILURE,
    AuthEventType.DEVICE_TOKEN_REUSED: AuthEventOutcome.FAILURE,
    AuthEventType.SUSPENDED_API_KEY_USED: AuthEventOutcome.FAILURE,
    AuthEventType.OFFLINE_REFILL_SUCCESS: AuthEventOutcome.SUCCESS,
    AuthEventType.OFFLINE_REFILL_FAIL: AuthEventOutcome.FAILURE,
}


# The event types conditional access writes itself, when its pre-check rejects a request before any credential check.
#
# They are deliberately **not trackable** by a policy. Counting them would let a lock feed itself: a locked user's
# rejected requests would keep the count at or above the threshold, so a timed LOCK_USER with
# retrigger_above_threshold would refresh itself on every rejection and never expire. A successful login cannot clear
# it either (since_last_success is unreachable for a locked user, so the count only ever grows), and a DENY policy
# tracking ACCESS_DENIED would be judging its own prior denials. The legitimate use case - escalate to an IP block
# after repeated attempts - is a second, higher-threshold stage on the underlying failure events.
#
# Excluding them from the vocabulary makes that structural rather than a warning: the policy-selection join in
# evaluate_conditional_access_policies can then never match one.
#: The event types conditional access writes for its own rejections, which no policy may count -
#: otherwise a lock would keep refreshing itself on the requests it refuses.
CA_ENFORCEMENT_EVENT_TYPES: frozenset[AuthEventType] = frozenset({
    AuthEventType.USER_LOCKED,
    AuthEventType.IP_BLOCKED,
    AuthEventType.ACCESS_DENIED,
})

#: Event types that describe the *client* a request arrived with rather than the outcome of an authentication.
#: They are written to the log and can be filtered and reported on there - which is what they are for - but a policy
#: cannot count them, and they must never be the row that classifies an attempt (see
#: :func:`~privacyidea.lib.conditional_access.engine._count_matching_attempts`), nor stand in for a request that
#: reached an outcome of its own (see
#: :attr:`~privacyidea.lib.conditional_access.request_context.ConditionalAccessContext.classifying`).
#:
#: Both exclusions are about interference: such a row is staged after the outcome it sits beside, so left in it
#: would replace that outcome - dropping an already-counted failure out of a rate limit, and standing in for the
#: request's classification so the policies tracking its real outcome are never asked about it.
#:
#: They are kept out of the trackable vocabulary because no way of counting one does what an administrator would
#: expect. These rows name no user, so a ``user`` target never sees them and the default ``DISTINCT_USERS`` mode of
#: a ``source_ip`` target collapses any number of them into one; ``PER_ATTEMPT`` is excluded by the rule above. That
#: leaves ``source_ip`` with ``PER_REQUEST`` as the single working combination out of five, and it is the default of
#: neither axis - a policy configured any other way would save, show its events accumulating in the log, and never
#: fire. Offering a vocabulary entry that behaves like that is worse than not offering it, so until such an event
#: can be evaluated in its own right, it is a signal to look at rather than one to count.
CLIENT_SIGNAL_EVENT_TYPES: frozenset[AuthEventType] = frozenset({
    AuthEventType.SUSPENDED_API_KEY_USED,
})

#: Event types that record the server failing to process an authentication rather than anything the request did. They
#: are the outcome of their attempt, but a policy cannot count them: the user did nothing wrong, and while a user store
#: is down every login fails, so counting them would lock users and block the source IPs of every client in front of
#: privacyIDEA for the outage.
SERVER_FAILURE_EVENT_TYPES: frozenset[AuthEventType] = frozenset({
    AuthEventType.USER_STORE_UNAVAILABLE,
})

#: Every event type that must never be an attempt's representative - the row whose type classifies the whole
#: attempt: the rejections conditional access wrote itself, and the signals about the request's client. What they
#: have in common is that neither is an outcome the attempt reached.
NON_REPRESENTATIVE_EVENT_TYPES: frozenset[AuthEventType] = CA_ENFORCEMENT_EVENT_TYPES | CLIENT_SIGNAL_EVENT_TYPES

#: Every event type a conditional-access policy may not count: the rejections conditional access wrote itself, the
#: signals about the request's client, and the server failures. The first two are no outcome an authentication attempt
#: reached, which is also why neither may represent one - see :data:`NON_REPRESENTATIVE_EVENT_TYPES`. A server failure
#: is the outcome of its attempt and represents it, which is why the two sets answer different questions: one what a
#: policy may count, the other what may stand for an attempt.
UNTRACKABLE_EVENT_TYPES: frozenset[AuthEventType] = (CA_ENFORCEMENT_EVENT_TYPES | CLIENT_SIGNAL_EVENT_TYPES
                                                     | SERVER_FAILURE_EVENT_TYPES)

# The event types a conditional-access policy may count, i.e. everything an authentication attempt itself can produce.
# This is what the policy CRUD validates against and what the policy editor offers; the authentication log's own
# event-type endpoint still lists *all* types, because an admin must be able to filter for a rejection - or for a
# client signal, which is the whole point of recording one.
TRACKABLE_EVENT_TYPES: list[AuthEventType] = [event_type for event_type in AuthEventType
                                              if event_type not in UNTRACKABLE_EVENT_TYPES]


def outcome_of(event_type: AuthEventType) -> AuthEventOutcome:
    """Return the :class:`AuthEventOutcome` of *event_type* (see :data:`EVENT_TYPE_OUTCOME`)."""
    return EVENT_TYPE_OUTCOME[event_type]


class CountMode(str, Enum):
    """
    How a conditional-access policy counts the tracked :class:`AuthEventType`\\ s against its stage thresholds. The
    valid modes depend on the policy target (see ``_COUNT_MODES_BY_TARGET`` in the CRUD layer): both targets support the
    volume modes; :attr:`DISTINCT_USERS` is additionally available for a ``source_ip`` target (and its default).

    :attr:`PER_REQUEST` counts individual ``authentication_log`` rows. :attr:`PER_ATTEMPT` counts whole
    authentication *attempts*: the rows sharing one ``attempt_id`` are collapsed into a single attempt, so a
    multi-request challenge / multichallenge login counts once. Both are volume modes and track the same vocabulary
    (:class:`AuthEventType` names); the mode only changes the unit that is counted. For a ``source_ip`` target they
    give plain per-IP rate limiting (raw request / attempt volume from one IP).

    :attr:`DISTINCT_USERS` counts the number of distinct accounts a subject targeted rather than the volume of events
    -- the password-spraying / enumeration signal for a ``source_ip`` policy (one IP hitting many accounts). It is
    specific to the ``source_ip`` target (there is no distinct-accounts notion for a single-user policy).

    ``str``/``Enum`` (not ``StrEnum``) for Python 3.10, like :class:`AuthEventType`.
    """
    PER_REQUEST = "PER_REQUEST"
    PER_ATTEMPT = "PER_ATTEMPT"
    DISTINCT_USERS = "DISTINCT_USERS"

    def __str__(self) -> str:
        return self.value


class AuthLogUserRole(str, Enum):
    """
    Role of the authenticating principal recorded in the authentication log. The two admin values are kept distinct
    because conditional-access rules may treat them differently: ``admin-external`` admins come from an admin realm
    (an external identity source) and are the everyday admins, while ``admin-internal`` admins are local database
    accounts (created via the CLI, used for initial setup and as fallback/recovery) that authenticate only at the
    ``/auth`` endpoint. Both share the ``admin-`` prefix so a single ``user_role=admin*`` filter matches either.

    ``str`` is used instead of ``StrEnum`` (3.11+) for compatibility with Python 3.10; the ``__str__`` override
    normalizes ``str()``/f-string output to the value across versions (mirrors :class:`AuthEventType`).
    """
    USER = "user"
    ADMIN_INTERNAL = "admin-internal"
    ADMIN_EXTERNAL = "admin-external"

    def __str__(self) -> str:
        return self.value


class RestrictionCause(str, Enum):
    """
    Who imposed a live conditional-access restriction: the engine acting on a policy (:attr:`POLICY`) or an
    administrator by hand (:attr:`MANUAL`).

    It is stored on the state row itself because a manual restriction has nowhere else to live. What a policy
    did is recorded as a
    :class:`~privacyidea.models.conditional_access_outcome.ConditionalAccessOutcome` hanging off the
    ``authentication_log`` row of the request that triggered it - and a manual lock has no such request. The
    cause is written together with the expiry, so it always describes the restriction now in force rather than
    the first one ever written.

    ``str``/``Enum`` (not ``StrEnum``) for Python 3.10, like :class:`AuthEventType`.
    """
    POLICY = "POLICY"
    MANUAL = "MANUAL"

    def __str__(self) -> str:
        return self.value


# Request-level precedence, highest signal first. Every non-enforcement (trackable) event type appears here, even the
# handful - INVALID_TOKEN_TYPE, UNKNOWN_FAIL_REASON, POST_AUTHENTICATION_FAIL,
# DEVICE_TOKEN_REUSED, SUSPENDED_API_KEY_USED, OFFLINE_REFILL_SUCCESS, OFFLINE_REFILL_FAIL - that never actually reach
# reduce_request_events, which reduces the per-token outcomes of one token flow and none of these comes from one. The
# CA_ENFORCEMENT_EVENT_TYPES are the only ones left out: they
# classify a request the pre-check rejected before any token logic ran, so they never reach reduce_request_events
# either, and are excluded from the trackable vocabulary anyway (see CA_ENFORCEMENT_EVENT_TYPES).
#: Request-level precedence, highest signal first: which staged event classifies a request that
#: produced several (see :func:`reduce_request_events`).
REQUEST_EVENT_PRECEDENCE: list[AuthEventType] = [
    AuthEventType.NOT_AUTHORIZED,
    AuthEventType.ENROLLMENT_TRIGGERED,
    AuthEventType.LOGIN_SUCCESS,
    AuthEventType.CHALLENGE_ANSWERED_OUT_OF_BAND,
    AuthEventType.CHALLENGE_CONTINUED,
    AuthEventType.CHALLENGE_TRIGGERED,
    # Ranked above the other challenge failures: it is the only one carrying a statement from the user rather than
    # an inference from a credential, so wherever a request produced it as well, it is what that request was about.
    AuthEventType.CHALLENGE_DECLINED_UNKNOWN_TRIGGER,
    AuthEventType.CHALLENGE_ANSWERED_FAIL,
    AuthEventType.CHALLENGE_DECLINED,
    # Lowest of the three declines: the user abandoning their own attempt says least about the request.
    AuthEventType.CHALLENGE_CANCELLED,
    # A token whose challenge could not be created still matched the first factor, so the request was meant for it.
    AuthEventType.CHALLENGE_TRIGGER_FAIL,
    AuthEventType.ENROLLMENT_CANCELED_FAIL,
    AuthEventType.ENROLLMENT_FAIL,
    AuthEventType.MFA_FAIL,
    AuthEventType.TOKEN_ONLY_FAIL,
    AuthEventType.PASSWORD_FAIL,
    AuthEventType.PIN_FAIL,
    AuthEventType.NO_USABLE_TOKEN,
    AuthEventType.NO_TOKEN,
    AuthEventType.USER_UNKNOWN,
    # Next to USER_UNKNOWN, which it is the counterpart of: the login name resolves, just not to the user the
    # credential identified. Like it, it classifies a request the endpoint refused before any token flow ran, so
    # it never actually reaches reduce_request_events and is ranked here to satisfy the invariant.
    AuthEventType.LOGIN_NAME_NOT_UNIQUE,
    # Refused before any token flow ran as well, and is the only event of its request.
    AuthEventType.USER_STORE_UNAVAILABLE,
    # Ranked lowest of the real failures, above the UNKNOWN_FAIL_REASON fallback: it describes the *request* the
    # endpoint refused rather than an outcome one of the request's tokens reached, so whenever a token did reach one it
    # is the better classification. In practice it reduces against nothing - the endpoint that emits it classifies a
    # request with a single event - and it is listed here because every non-enforcement type must be.
    AuthEventType.INVALID_TOKEN_TYPE,
    AuthEventType.UNKNOWN_FAIL_REASON,
    # Never reduced against anything either: it is assigned on the way out of the request, by reclassifying the event
    # the request already staged (see record_post_authentication_failure in api/before_after.py).
    AuthEventType.POST_AUTHENTICATION_FAIL,
    # Neither of these is produced by a token flow at all - they come from the remembered-device and API-client
    # layers respectively - so, like the three above, they are listed only to satisfy the invariant that every
    # trackable type has a rank, and reduce_request_events never sees one. SUSPENDED_API_KEY_USED is not even
    # alone on its request: it is logged on the way out of *every* endpoint, beside whatever that endpoint
    # classified the request as, which is why it is a CLIENT_SIGNAL_EVENT_TYPES member and neither classifies an
    # attempt nor stands in for a request's own outcome.
    AuthEventType.DEVICE_TOKEN_REUSED,
    AuthEventType.SUSPENDED_API_KEY_USED,
    # Classify a refill, which is a single event on a request of its own; listed for the same invariant.
    AuthEventType.OFFLINE_REFILL_SUCCESS,
    AuthEventType.OFFLINE_REFILL_FAIL,
]

# Precedence rank of each event.
_EVENT_RANK: dict[AuthEventType, int] = {event: rank for rank, event in enumerate(REQUEST_EVENT_PRECEDENCE)}


def reduce_request_events(events: list[AuthEventType]) -> AuthEventType | None:
    """
    Reduce the per-token outcomes of one authentication request to the single event that classifies the whole request,
    by the fixed :data:`REQUEST_EVENT_PRECEDENCE`.

    Events without a defined precedence (e.g. a new :class:`AuthEventType` member that was not added to
    :data:`REQUEST_EVENT_PRECEDENCE`) are logged and ignored, so an oversight degrades the classification rather than
    breaking the authentication.

    :param events: an iterable of :class:`AuthEventType` members
    :return: the highest-precedence known event, or ``None`` if *events* holds no known event
    """
    winner = None
    winner_rank: int | None = None
    for event in events:
        rank = _EVENT_RANK.get(event)
        if rank is None:
            log.debug(
                f"Ignoring authentication event {event!r} without a defined precedence in REQUEST_EVENT_PRECEDENCE.")
            continue
        if winner_rank is None or rank < winner_rank:
            winner = event
            winner_rank = rank
    return winner
