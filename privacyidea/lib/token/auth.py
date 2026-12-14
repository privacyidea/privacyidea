# SPDX-FileCopyrightText: 2026 NetKnights GmbH <https://netknights.it>
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Authentication and validation against tokens (the check_* family)."""

import json
import logging
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime
from typing import TYPE_CHECKING

from privacyidea.lib import _
from privacyidea.lib.challengeresponsedecorators import (generic_challenge_response_reset_pin,
                                                         generic_challenge_response_resync,
                                                         pin_change_via_validate_follows, PIN_CHANGE_FOLLOWS_KEY)
from privacyidea.lib.conditional_access.request_context import confirm_attempt_for_serials
from privacyidea.lib.conditional_access.authentication_event_types import (AuthEventType, AUTH_EVENT_TYPE_KEY,
                                                                           AuthEventReason, AUTH_EVENT_REASON_KEY,
                                                                           AUTH_EVENT_REASON_DETAIL_KEY,
                                                                           AUTH_EVENT_SERIALS_KEY,
                                                                           build_reason_detail,
                                                                           CHALLENGE_LAPSED_KEY,
                                                                           NO_FIRST_FACTOR_KEY, reduce_request_events,
                                                                           order_request_reasons, outcome_of,
                                                                           AuthEventOutcome,
                                                                           SUPPRESS_TERMINAL_EVENT_KEY)
from privacyidea.lib.autoresync import AUTORESYNC_KEY, LOG_AUTORESYNC_KEY
from privacyidea.lib.config import (get_from_config,
                                    get_inc_fail_count_on_false_pin, SYSCONF)
from privacyidea.lib.error import (TokenAdminError, Error)
from privacyidea.lib.log import log_with
from privacyidea.lib.policies.actions import PolicyAction
from privacyidea.lib.policydecorators import (libpolicy,
                                              auth_user_does_not_exist,
                                              auth_user_has_no_token,
                                              auth_user_passthru,
                                              auth_user_timelimit,
                                              auth_lastauth,
                                              auth_cache,
                                              reset_all_user_tokens, force_challenge_response)
from privacyidea.lib.tokenclass import AuthenticationMode, TokenClass, ANSWERED_ENROLLMENT_CHALLENGE_KEY
from privacyidea.lib.user import User
from privacyidea.lib.utils import (is_true, create_tag_dict,
                                   redacted_phone_number, redacted_email)

from privacyidea.lib.token.query import get_one_token, get_tokens
from privacyidea.models import db

if TYPE_CHECKING:
    from privacyidea.models import Challenge

log = logging.getLogger(__name__)


@log_with(log)
def check_realm_pass(realm: str, passw: str, options: dict | None = None,
                     include_types: list | str | None = None,
                     exclude_types: list | str | None = None) -> tuple[bool, dict]:
    """
    This function checks, if the given passw matches any token in the given
    realm. This can be used for the 4-eyes token.
    Only tokens that are assigned are tested.

    The options dictionary may contain a key/value pair 'exclude_types' or
    'include_types' with the value containing a list of token types to
    exclude/include from/in the search.

    It returns the res True/False and a reply_dict, which contains the
    serial number of the matching token.

    :param realm: The realm of the user
    :param passw: The password containing PIN+OTP
    :param options: Additional options that are passed to the tokens
    :type options: dict
    :param include_types: List of token types to use
    :type include_types: list or str
    :param exclude_types: List to token types *not* to use
    :type exclude_types: list or str
    :return: tuple of bool and dict
    """
    reply_dict = {}
    # since an attacker does not know, which token is tested, we restrict to
    # only active tokens. He would not guess that the given OTP value is that
    #  of an inactive token.
    tokenobject_list = get_tokens(realm=realm, assigned=True, active=True)
    if not tokenobject_list:
        reply_dict["message"] = _("There is no active and assigned token in this realm")
        return False, reply_dict
    else:
        # reduce tokens by type
        if include_types:
            incl = include_types if isinstance(include_types, list) else [include_types]
            tokenobject_list = [tok for tok in tokenobject_list if tok.type in incl]
        elif exclude_types:
            excl = exclude_types if isinstance(exclude_types, list) else [exclude_types]
            tokenobject_list = [tok for tok in tokenobject_list if tok.type not in excl]

        if not tokenobject_list:
            reply_dict["message"] = _('There is no active and assigned token in '
                                      'this realm, included types: {0!s}, excluded '
                                      'types: {1!s}').format(include_types, exclude_types)
            return False, reply_dict

        return check_token_list(tokenobject_list, passw, options=options,
                                allow_reset_all_tokens=False)


@log_with(log, hide_args=[1])
@libpolicy(auth_lastauth)
def check_serial_pass(serial: str, passw: str, options: dict | None = None) -> tuple[bool, dict]:
    """
    This function checks the otp for a given serial

    If the OTP matches, True is returned and the otp counter is increased.

    The function tries to determine the user (token owner), to derive possible
    additional policies from the user.

    :param serial: The serial number of the token
    :type serial: basestring
    :param passw: The password usually consisting of pin + otp
    :type passw: basestring
    :param options: Additional options. Token specific.
    :type options: dict
    :return: tuple of result (True, False) and additional dict
    :rtype: tuple
    """
    token_object = get_one_token(serial=serial)
    res, reply_dict = check_token_list([token_object], passw,
                                       user=token_object.user,
                                       options=options,
                                       allow_reset_all_tokens=True)

    return res, reply_dict


@log_with(log, hide_args=[1])
def check_otp(serial: str, otpval: str) -> tuple[bool, dict]:
    """
    This function checks the OTP for a given serial number, without a PIN. The token has to be usable as for any
    other authentication (not revoked, active, within its validity period, below its fail counter), a wrong value
    increases the fail counter and a correct one is counted as a successful authentication.

    :param serial:
    :param otpval:
    :return: tuple of result and dictionary containing a message if the
        verification failed, and the authentication event of an unusable token
    :rtype: tuple(bool, dict)
    """
    reply_dict = {}
    token_object = get_one_token(serial=serial)
    if token_object.is_revoked():
        raise TokenAdminError(_("This action is not possible, since the token is locked"), id=Error.TOKEN_LOCKED)
    increase_auth_counters = not is_true(get_from_config(key="no_auth_counter"))
    token_object.check_reset_failcount()
    messages = []
    if not token_object.check_all(messages):
        reason = token_object.auth_details.get(AUTH_EVENT_REASON_KEY)
        reply_dict["message"] = ", ".join(messages)
        reply_dict[AUTH_EVENT_TYPE_KEY] = AuthEventType.NO_USABLE_TOKEN
        if reason:
            reply_dict[AUTH_EVENT_REASON_KEY] = [reason]
            reply_dict[AUTH_EVENT_REASON_DETAIL_KEY] = build_reason_detail(reasons={token_object.get_serial(): reason})
        return False, reply_dict
    res = token_object.check_otp(otpval) >= 0
    if res:
        record_successful_authentication(token_object)
        token_object.post_success()
    else:
        token_object.inc_failcount()
        if increase_auth_counters:
            token_object.inc_count_auth()
        reply_dict["message"] = _("OTP verification failed.")
    # The audit entry names the serial as the token stores it
    _add_autoresync_info(reply_dict, [token_object], token_object.get_serial())
    return res, reply_dict


@libpolicy(auth_cache)
@libpolicy(auth_user_does_not_exist)
@libpolicy(auth_user_has_no_token)
@libpolicy(auth_user_timelimit)
@libpolicy(auth_lastauth)
@libpolicy(auth_user_passthru)
@libpolicy(force_challenge_response)
@log_with(log)
def check_user_pass(user: User, passw: str, options: dict | None = None) -> tuple[bool, dict]:
    """
    This function checks the otp for a given user.
    It is called by the API /validate/check

    If the OTP matches, True is returned and the otp counter is increased.

    :param user: The user who is trying to authenticate
    :type user: User object
    :param passw: The password usually consisting of pin + otp
    :type passw: basestring
    :param options: Additional options. Token specific.
    :type options: dict
    :return: tuple of result (True, False) and additional dict
    :rtype: tuple
    """
    options = dict(options) if options else {}
    token_type = options.pop("token_type", None)
    token_objects = get_tokens(user=user, tokentype=token_type)
    reply_dict = {}
    if not token_objects:
        # The user has no tokens assigned
        res = False
        reply_dict["message"] = _("The user has no tokens assigned")
        reply_dict[AUTH_EVENT_TYPE_KEY] = (
            AuthEventType.USER_UNKNOWN if not user or user.is_empty() else AuthEventType.NO_TOKEN)
    else:
        token_object = token_objects[0]
        res, reply_dict = check_token_list(token_objects, passw,
                                           user=token_object.user,
                                           options=options,
                                           allow_reset_all_tokens=True)

    return res, reply_dict


def _mark_further_enrollment_challenge(token_object: TokenClass, options: dict, reply_dict: dict) -> None:
    """
    Mark the further challenge that follows a challenge of an enrollment via multichallenge as a challenge of the
    same enrollment, for example the challenge with the OTP after the email address of an email token. The checks
    for the answer to an enrollment challenge then also apply to the answer of the last step.

    :param token_object: The token that answered the challenge and created the further challenge
    :param options: The options of the request. TokenClass.check_challenge_response sets
        ANSWERED_ENROLLMENT_CHALLENGE_KEY in them when it answers the challenge of an enrollment via multichallenge.
    :param reply_dict: The reply with the transaction id of the further challenge
    """
    transaction_id = reply_dict.get("transaction_id")
    if not options.get(ANSWERED_ENROLLMENT_CHALLENGE_KEY) or not transaction_id:
        return
    from privacyidea.lib.challenge import get_challenges
    for challenge in get_challenges(serial=token_object.token.serial, transaction_id=transaction_id):
        challenge.set_data({**challenge.get_data(), PolicyAction.ENROLL_VIA_MULTICHALLENGE: True})
        challenge.save()


def create_challenges_from_tokens(token_list: list[TokenClass], reply_dict: dict,
                                  options: dict | None = None) -> list[TokenClass]:
    """
    Get a list of active tokens and create challenges for these tokens.
    The reply_dict is modified accordingly. The transaction_id and
    the messages are added to the reply_dict.

    :param token_list: The list of the token objects, that can do challenge response
    :param reply_dict: The dictionary that is passed to the API response. Why check_all refused a token is only its
        message if no token got a challenge.
    :param options: Additional options. Passed from the upper layer
    :return: The tokens that got no challenge, because check_all refused them or creating the challenge failed. Each
        records why in its ``auth_details``, if it named a reason.
    """
    options = options or {}
    options["push_triggered"] = False
    options["passkey_nonce"] = None
    reply_dict["multi_challenge"] = []
    transaction_id = None
    message_list = []
    refusals = []
    unchallenged = []
    for token in token_list:
        if not token.check_all(refusals):
            unchallenged.append(token)
        else:
            challenge_created, message, new_transaction_id, challenge_info = token.create_challenge(
                transactionid=transaction_id, options=options)

            if message:
                # Pass the presence answer on for tag replacement
                additional_tags = {}
                if token.get_type() == "push" and "presence_answer" in challenge_info:
                    additional_tags["presence_answer"] = challenge_info["presence_answer"]
                # Add the reply to the response
                message = challenge_text_replace(message, user=token.user, token_obj=token,
                                                 additional_tags=additional_tags)
                message_list.append(message)

            if challenge_created:
                if new_transaction_id:
                    transaction_id = new_transaction_id
                challenge_info = challenge_info or {}
                challenge_info["transaction_id"] = transaction_id
                challenge_info["serial"] = token.token.serial
                token_type = token.get_tokentype()
                challenge_info["type"] = token_type
                # Only set client_mode if it has not been returned by the tokenclass creating the challenge
                challenge_info["client_mode"] = challenge_info.get("client_mode") or token.client_mode
                challenge_info["message"] = message
                # If they exist, add next pin and next password change
                next_pin = token.get_tokeninfo("next_pin_change")
                if next_pin:
                    challenge_info["next_pin_change"] = next_pin
                    challenge_info["pin_change"] = token.is_pin_change()
                next_passw = token.get_tokeninfo("next_password_change")
                if next_passw:
                    challenge_info["next_password_change"] = next_passw
                    challenge_info["password_change"] = token.is_pin_change(password=True)

                # If a passkey challenge has been triggered, reuse the nonce for all other passkey challenges
                # Normally, you would use allowCredentials, but we do one challenge per one token
                if token_type == "passkey":
                    passkey_nonce = challenge_info["challenge"]
                    options["passkey_nonce"] = passkey_nonce

                # Further push tokens reuse the presence options of this challenge, so every smartphone shows the same
                # answer
                if token_type == "push":
                    options["push_triggered"] = True

                reply_dict["multi_challenge"].append(challenge_info)
                reply_dict.update(challenge_info)  # FIXME: This is deprecated and should be removed one day
            else:
                unchallenged.append(token)

    if not reply_dict["multi_challenge"]:
        message_list.extend(refusals)
    if message_list:
        unique_messages = set(message_list)
        reply_dict["message"] = ", ".join(unique_messages)
    # The "messages" element is needed by some decorators
    reply_dict["messages"] = message_list
    # TODO: This line is deprecated: Add the information for the old administrative triggerchallenge
    reply_dict["transaction_ids"] = [challenge.get("transaction_id") for challenge in
                                     reply_dict.get("multi_challenge", [])]
    return unchallenged


def weigh_token_type(token_obj: TokenClass) -> int:
    """
    This method returns a weight of a token type, which is used
    to sort the tokentype list. Other weighing functions can be implemented.

    The Push token weighs the most, so that it will be sorted to the end.

    :param token_obj: token object
    :return: weight of the tokentype
    :rtype: int
    """
    if token_obj.type.upper() == "PUSH":
        return 1000
    else:
        return ord(token_obj.type[0])


def _token_event(token: TokenClass, default_event: AuthEventType) -> AuthEventType:
    """
    Return the outcome a token classified for itself, if any, else *default_event*.

    A policy decorator (e.g. ``auth_otppin`` marking a wrong userstore password as PASSWORD_FAIL) records its more
    specific reason in ``token.auth_details[AUTH_EVENT_TYPE_KEY]``; this lets such a token override the default reason
    the orchestrator derived from the (pin_match, otp_count) tuple.
    """
    return token.auth_details.get(AUTH_EVENT_TYPE_KEY) or default_event


def _keep_usable(tokens: list[TokenClass], token_reasons: dict[str, str], is_usable, reason) -> list[TokenClass]:
    """
    Return the tokens *is_usable* accepts, recording *reason* against each one it rejects.

    One pass, so the predicate is asked exactly once per token: the filters here run for every token a user owns on
    every authentication, and a predicate evaluated twice can also drift out of step with the reason it explains.

    *reason* is either an :class:`AuthEventReason` or a callable taking the rejected token, for a filter whose reason
    depends on why the token was rejected.
    """
    kept = []
    for token in tokens:
        if is_usable(token):
            kept.append(token)
        else:
            rejected_reason = reason(token) if callable(reason) else reason
            token_reasons[token.get_serial()] = str(rejected_reason)
    return kept


def keep_tokens_usable_for_request(token_object_list: list[TokenClass], options: dict,
                                   token_reasons: dict[str, str]) -> list[TokenClass]:
    """
    Return the tokens that may authenticate this request: those of a type the policy ``disabled_token_types`` does
    not exclude and that do not exclude themselves, see
    :meth:`~privacyidea.lib.tokenclass.TokenClass.use_for_authentication`.

    Every answer that can end in a successful authentication has to pass this filter, also the answers of the PIN
    change via ``/validate/check``, which do not reach the rest of :func:`check_token_list`.

    :param token_object_list: The tokens of the request
    :param options: The options of the request, with the disabled token types and for example the service_id
    :param token_reasons: Why each removed token could not authenticate, by serial, changed in place
    :return: The tokens that may authenticate this request
    """
    # Remove disabled token types from token_object_list
    if PolicyAction.DISABLED_TOKEN_TYPES in options and options[PolicyAction.DISABLED_TOKEN_TYPES]:
        disabled_types = options[PolicyAction.DISABLED_TOKEN_TYPES]
        token_object_list = _keep_usable(token_object_list, token_reasons,
                                        lambda token: token.type not in disabled_types,
                                        AuthEventReason.TOKEN_TYPE_DISABLED)

    # Remove certain disabled tokens from token_object_list
    if len(token_object_list) > 0:
        # A type that excludes itself here usually means "not applicable to this request" (an
        # application-specific password whose service_id does not match), but push and passkey express *disabled*
        # through this very hook - and they are then never seen by check_all, which would have named that state. So
        # ask the token whether it is disabled before falling back to the generic reason.
        token_object_list = _keep_usable(
            token_object_list, token_reasons,
            lambda token: token.use_for_authentication(options),
            lambda token: (AuthEventReason.TOKEN_DISABLED if not token.is_active()
                           else AuthEventReason.TOKEN_NOT_APPLICABLE))
    return token_object_list


@dataclass
class TokenState:
    """
    Whether a token may authenticate, and the state that refuses it if it may not.
    """
    usable: bool
    message: str = ""
    reason: AuthEventReason | None = None


def check_token_state(token: TokenClass) -> TokenState:
    """
    Apply the token checks that :func:`check_token_list` runs before any verification: revoked, authentication
    counters, active, fail counter, validity period and rollout state.

    For the answers that do not go through :func:`check_token_list`: a FIDO2 answer that carries a credential_id,
    whose token the view gets from the credential, and the answers of the PIN change via ``/validate/check``. The
    state is returned and not raised, because each caller writes its own response and its own authentication log
    entry from the reason.

    :param token: The token to check
    :return: The state of the token
    """
    # Revocation first, as check_serial_pass does: revoke() also locks the token, and check_reset_failcount()
    # calls the lock-protected reset() once the clear timeout has elapsed, which would raise here instead of
    # letting the token report that it is revoked.
    if token.is_revoked():
        return TokenState(False, "Token is revoked", AuthEventReason.TOKEN_REVOKED)
    token.check_reset_failcount()
    messages = []
    if not token.check_all(messages):
        return TokenState(False, ", ".join(messages), token.auth_details.get(AUTH_EVENT_REASON_KEY))
    return TokenState(True)


def record_successful_authentication(token: TokenClass, count_authentication: bool = True) -> None:
    """
    The bookkeeping of the step that completes a successful authentication: count the authentication, unless the
    no_auth_counter config switches the counters off, and reset the fail counter.

    :param token: The token of the authentication
    :param count_authentication: False if a later step counts the authentication, for example the confirmation of
        the PIN change via /validate/check
    """
    if count_authentication and not is_true(get_from_config(key="no_auth_counter")):
        token.inc_count_auth_success()
    token.reset()


def _note_event(request_events: list, event_serials: dict[str, set[str]], event: AuthEventType,
                token: TokenClass) -> None:
    """
    Record *event* as one of this request's per-token outcomes, remembering which token produced it.

    The serial is what lets the row's reason agree with the row's event: a request where one token's PIN was wrong
    while two unrelated tokens sat past their failcounter is classified PIN_FAIL, and its reason has to be the wrong
    PIN - not the failcounter of tokens that had no part in the outcome. Without this the reason would be whichever
    token's reason ranks highest, which is only correct when no token produced an event at all (NO_USABLE_TOKEN).
    """
    request_events.append(event)
    event_serials.setdefault(str(event), set()).add(token.get_serial())


def _record_reason(token_reasons: dict[str, str], token: TokenClass,
                   default_reason: AuthEventReason | None = None, overwrite: bool = True) -> None:
    """
    Record why *token* could not authenticate, in ``token_reasons`` keyed by serial.

    The reason a check recorded on the token itself wins over *default_reason*: ``check_all`` names the state that
    made the token unusable, and ``auth_otppin`` names a wrong user store password where the orchestrator only knows
    "the first factor did not match". This mirrors :func:`_token_event`, which does the same for the event type - the
    token knows the specific answer, the caller only the generic one.

    With *overwrite* false an already recorded reason is kept, for a pass that revisits tokens an earlier one
    classified more precisely.
    """
    reason = token.auth_details.get(AUTH_EVENT_REASON_KEY) or default_reason
    if reason is None:
        return
    serial = token.get_serial()
    if overwrite or serial not in token_reasons:
        token_reasons[serial] = str(reason)


@dataclass(frozen=True)
class ChallengeTrigger:
    """The classification of :func:`trigger_challenges` for the authentication log."""
    event_type: AuthEventType
    # The tokens the event is about: the challenged ones, or for CHALLENGE_TRIGGER_FAIL the ones that got none
    serials: list[str]
    # The reasons explaining a failed event, in vocabulary order
    reasons: list[AuthEventReason]
    # What each token was found to be, keyed by serial
    token_reasons: dict[str, str]


def trigger_challenges(token_list: list[TokenClass], reply_dict: dict, options: dict) -> ChallengeTrigger:
    """
    Create challenges for the usable challenge-response tokens of *token_list*, as /validate/triggerchallenge does.

    A token is only used if a challenge can be triggered for it at all (see :meth:`TokenClass.can_trigger_challenge`),
    and then, like at :func:`check_token_list`, if it is not revoked, passes :func:`keep_tokens_usable_for_request`,
    is active and passes ``check_all``. Only those tokens get their failcounter increased by
    ``increase_failcounter_on_challenge``. Every token left out records why.

    :param token_list: The tokens of the user or serial of the request
    :param reply_dict: The details of the response, which get the challenges, see
        :func:`create_challenges_from_tokens`, or, if no token is left to challenge, the message why the tokens
        were refused
    :param options: The request options passed to the tokens, with the disabled token types
    :return: The event, serials and reasons for the authentication log
    """
    token_reasons: dict[str, str] = {}
    # The token type decides first: the state of a token that can not be triggered at all does not matter here
    tokens = _keep_usable(token_list, token_reasons,
                          lambda token: token.can_trigger_challenge(options),
                          lambda token: (AuthEventReason.TOKEN_NO_CHALLENGE_MODE
                                         if AuthenticationMode.CHALLENGE not in token.mode
                                         else AuthEventReason.TOKEN_NOT_APPLICABLE))
    tokens = _keep_usable(tokens, token_reasons, lambda token: not (token.is_revoked() or token.is_locked()),
                          AuthEventReason.TOKEN_REVOKED)
    # A challenge that /validate/check would refuse to accept the answer for is not created
    tokens = keep_tokens_usable_for_request(tokens, options, token_reasons)
    tokens = _keep_usable(tokens, token_reasons, lambda token: token.is_active(), AuthEventReason.TOKEN_DISABLED)
    challenge_tokens = []
    messages = []
    for token in tokens:
        token.check_reset_failcount()
        if token.check_all(messages):
            challenge_tokens.append(token)
        else:
            _record_reason(token_reasons, token)
    if is_true(options.get("increase_failcounter_on_challenge")):
        for token in challenge_tokens:
            token.inc_failcount()

    unchallenged = create_challenges_from_tokens(challenge_tokens, reply_dict, options)
    if reply_dict["multi_challenge"]:
        return ChallengeTrigger(AuthEventType.CHALLENGE_TRIGGERED,
                                [challenge["serial"] for challenge in reply_dict["multi_challenge"]], [], {})
    if challenge_tokens:
        for token in unchallenged:
            _record_reason(token_reasons, token)
        serials = [token.get_serial() for token in unchallenged]
        return ChallengeTrigger(AuthEventType.CHALLENGE_TRIGGER_FAIL, serials,
                                order_request_reasons(token_reasons[serial] for serial in serials
                                                      if serial in token_reasons),
                                token_reasons)
    if token_list:
        # As at /validate/check, why the tokens were refused is only the message when no token was left to challenge
        if messages:
            reply_dict["message"] = ", ".join(set(messages))
        return ChallengeTrigger(AuthEventType.NO_USABLE_TOKEN, [], order_request_reasons(token_reasons.values()),
                                token_reasons)
    return ChallengeTrigger(AuthEventType.NO_TOKEN, [], [], {})


@log_with(log, hide_args=[1])
@libpolicy(reset_all_user_tokens)
@libpolicy(generic_challenge_response_reset_pin)
@libpolicy(generic_challenge_response_resync)
def check_token_list(token_object_list: list[TokenClass], passw: str, user: User | None = None,
                     options: dict | None = None, allow_reset_all_tokens: bool = False) -> tuple[bool, dict]:
    """
    Takes a list of token objects and tries to find the matching token for the given passw. It also tests
    * if the token is active or
    * the max fail count is reached,
    * if the validity period is ok...

    This function is called by check_serial_pass, check_user_pass and
    check_yubikey_pass.

    :param token_object_list: list of identified tokens
    :param passw: the provided password, can be just the PIN or PIN+OTP
    :param user: the identified use - as class object
    :param options: additional parameters, which are passed to the token
    :param allow_reset_all_tokens: If set to True, the policy reset_all_user_tokens is evaluated to
        reset all user tokens accordingly. Note: This parameter is used in the decorator. # TODO not good

    :return: tuple of success and optional response
    :rtype: (bool, dict)
    """
    res = False
    reply_dict = {}
    increase_auth_counters = not is_true(get_from_config(key="no_auth_counter"))

    # Add the user to the options, so that every token with access to options can see the user
    if options:
        options = options.copy()
    else:
        options = {}
    options.update({'user': user})

    # If there has been one token in challenge mode, we only handle challenges
    challenge_response_token_list = []
    challenge_request_token_list = []
    pin_matching_token_list = []
    # Tokens whose PIN matched but that could not create the challenge they wait for (push_wait)
    untriggered_token_list = []
    invalid_token_list = []
    valid_token_list = []
    messages = []
    # Per-token outcomes for the authentication log
    request_events: list[AuthEventType] = []
    # Why each token could not authenticate, by serial: the row's "reason" is reduced from these, and the whole map is
    # recorded in other_info so a request whose tokens failed differently keeps every reason (see AuthEventReason).
    token_reasons: dict[str, str] = {}
    # Serials whose challenge had already lapsed when the answer arrived (see CHALLENGE_LAPSED_KEY).
    lapsed_challenge_serials: set[str] = set()
    # Which token produced which of the events above, so the row's reasons can be taken from the tokens whose event
    # won the reduction rather than from every token the request happened to look at.
    event_serials: dict[str, set[str]] = {}
    # Set when a token logged its own outcome and no terminal event should be added (push_wait timeout).
    terminal_event_suppressed = False
    num_all_tokens = len(token_object_list)

    # A request answering a challenge is a request about the token that challenge was issued for. Settle the
    # attempt it claimed in before_request if the claimed challenge belongs to one of these tokens - before they are
    # filtered, because a revoked, disabled or otherwise unusable token still makes this a step of that attempt.
    # A request that merely carries a transaction id it never uses matches none of them and keeps its own attempt.
    confirm_attempt_for_serials(token.token.serial for token in token_object_list)

    # Remove locked tokens from token_object_list
    if len(token_object_list) > 0:
        token_object_list = _keep_usable(token_object_list, token_reasons,
                                        lambda token: not token.is_revoked(),
                                        AuthEventReason.TOKEN_REVOKED)

        if len(token_object_list) == 0:
            # If there is no unlocked token left.
            raise TokenAdminError(_("This action is not possible, since the token is locked"),
                                  id=Error.TOKEN_LOCKED)

    # Remove the tokens of disabled types and the tokens that are not for this request
    token_object_list = keep_tokens_usable_for_request(token_object_list, options, token_reasons)

    for token_object in sorted(token_object_list, key=weigh_token_type):
        if log.isEnabledFor(logging.DEBUG):
            # Avoid a SQL query triggered by ``token_object.user`` in case the log level is not DEBUG
            log.debug(f"Found user with loginId {token_object.user}: {token_object.get_serial()}")

        # Reset exceeded fail counter if reset timeout is reached
        token_object.check_reset_failcount()

        if not token_object.check_all(messages):
            # token can not be used for authentication (e.g. maxfail exceeded, disabled, not within validity period).
            # check_all recorded which of those it was on the token's auth_details.
            _record_reason(token_reasons, token_object)
        elif token_object.is_challenge_response(passw, user=user, options=options):
            # This is a challenge response, and it still has a challenge DB entry
            if token_object.has_db_challenge_response(passw, user=user, options=options):
                challenge_response_token_list.append(token_object)
                # has_db_challenge_response read the challenges to decide this, and noted there whether they had all
                # lapsed - the last moment they exist, since checking the answer deletes the expired ones.
                if token_object.auth_details.get(CHALLENGE_LAPSED_KEY):
                    lapsed_challenge_serials.add(token_object.token.serial)
            else:
                # This is a transaction_id, that either never existed or has expired or is not for this token.
                # We add this to the invalid_token_list
                invalid_token_list.append(token_object)
                _note_event(request_events, event_serials, AuthEventType.CHALLENGE_ANSWERED_FAIL, token_object)
                token_reasons[token_object.get_serial()] = str(AuthEventReason.CHALLENGE_UNKNOWN_TRANSACTION)
        elif token_object.is_challenge_request(passw, user=user, options=options):
            # This is a challenge request
            challenge_request_token_list.append(token_object)
        else:
            if not (PolicyAction.FORCE_CHALLENGE_RESPONSE in options and is_true(
                    options[PolicyAction.FORCE_CHALLENGE_RESPONSE])):
                # This is a normal authentication attempt
                try:
                    # Pass the length of the valid_token_list to ``authenticate`` so that
                    # the push token can react accordingly
                    options["valid_token_num"] = len(valid_token_list)
                    pin_match, otp_count, repl = token_object.authenticate(passw, user, options=options)
                except TokenAdminError as tae:
                    # Token is locked
                    pin_match = False
                    otp_count = -1
                    repl = {'message': tae.message}
                repl = repl or {}
                reply_dict.update(repl)
                if otp_count >= 0:
                    # LOGIN_SUCCESS is classified once, later in the final valid_token_list block, after it
                    # re-checks check_all - so it is not appended here too, avoiding a duplicate event.
                    valid_token_list.append(token_object)
                elif (pin_match and token_object.auth_details.get(AUTH_EVENT_TYPE_KEY)
                      == AuthEventType.CHALLENGE_TRIGGER_FAIL):
                    # The token could not create the challenge it waits for, so no OTP was checked. As for a
                    # challenge request that creates no challenge, the failcounter is only increased with
                    # increase_failcounter_on_challenge.
                    untriggered_token_list.append(token_object)
                    if is_true(options.get("increase_failcounter_on_challenge")):
                        token_object.inc_failcount()
                    _note_event(request_events, event_serials, AuthEventType.CHALLENGE_TRIGGER_FAIL, token_object)
                    _record_reason(token_reasons, token_object)
                elif pin_match:
                    # The PIN matched but the OTP did not; the classification below depends on whether a PIN was
                    # required at all.
                    pin_matching_token_list.append(token_object)
                    if token_object.auth_details.get(SUPPRESS_TERMINAL_EVENT_KEY):
                        # The token logged its own outcome (push_wait timeout); do not add a terminal event on top.
                        terminal_event_suppressed = True
                    else:
                        default_event = (AuthEventType.TOKEN_ONLY_FAIL
                                         if token_object.auth_details.get(NO_FIRST_FACTOR_KEY)
                                         else AuthEventType.MFA_FAIL)
                        _note_event(request_events, event_serials, _token_event(token_object, default_event),
                                    token_object)
                        _record_reason(token_reasons, token_object, AuthEventReason.WRONG_OTP)
                else:
                    # Nothing matches at all: a wrong first factor (PIN_FAIL, or PASSWORD_FAIL with otppin=userstore).
                    # This is classified PIN_FAIL even under otppin=none, if a pin was given unexpectedly.
                    invalid_token_list.append(token_object)
                    _note_event(request_events, event_serials,
                                _token_event(token_object, AuthEventType.PIN_FAIL), token_object)
                    # No reason of its own: PIN_FAIL / PASSWORD_FAIL already names the credential that did not match.
                    # Only what a check recorded on the token itself - a state that made it unusable - is kept.
                    _record_reason(token_reasons, token_object)
            else:
                invalid_token_list.append(token_object)
                # The event comes from the token when it classified itself: is_challenge_request already ran
                # check_pin, so with otppin=userstore auth_otppin has recorded PASSWORD_FAIL, and PIN_FAIL is only the
                # fallback. Like the sibling branch above, the wrong credential gets no reason of its own.
                _note_event(request_events, event_serials,
                            _token_event(token_object, AuthEventType.PIN_FAIL), token_object)
                _record_reason(token_reasons, token_object)
                log.info(f"Skipping authentication try for token {token_object.get_serial()}"
                         f" because policy force_challenge_response is set.")

    """
    There might be
    2 in pin_matching_token_list
    0 in valid_token_list
    10 in invalid_token_list
    0 in challenge_token_list.

    in this case, the failcounter of the 2 tokens in pin_matching_token_list
    needs to be increased. And return False

    If there is
    0 pin_matching
    0 valid
    10 invalid
    0 challenge

    AND incFailCountOnFalsePin is True, then the failcounter of the
    10 invalid tokens need to be increased. And return False

    If there is
    X pin_matching
    1+ valid
    X invalid
    0 challenge

    Then the authentication with the valid tokens was successful and the
    <count> of the valid tokens need to be increased to the new count.
    """
    if valid_token_list:
        # One or more successfully authenticating tokens found
        # We need to return success
        message_list = [_("matching {0:d} tokens").format(len(valid_token_list))]
        # A login that continues with the PIN change via /validate/check is complete with the confirmation of the new
        # PIN only. The confirmation counts the authentication, the login triggers the challenge for the new PIN.
        pin_change_follows = (len(valid_token_list) == 1
                              and pin_change_via_validate_follows(valid_token_list[0], options))
        # write serial numbers or something to audit log
        for token_obj in valid_token_list:
            # Reset the failcounter, if there is a timeout set
            token_obj.check_reset_failcount()
            # Check if the max auth is succeeded.
            # We need to set the offsets, since we are in the n+1st authentication.
            if token_obj.check_all(message_list):
                # The token is active and the auth counters are ok.
                res = True
                if pin_change_follows:
                    reply_dict[PIN_CHANGE_FOLLOWS_KEY] = True
                    request_events.append(AuthEventType.CHALLENGE_TRIGGERED)
                else:
                    request_events.append(AuthEventType.LOGIN_SUCCESS)
                if not reply_dict.get("type"):
                    reply_dict["type"] = token_obj.token.tokentype
                if reply_dict["type"] != token_obj.token.tokentype:
                    reply_dict["type"] = "undetermined"
                # Count the authentication and reset the failcounter of valid token
                record_successful_authentication(token_obj, count_authentication=not pin_change_follows)
                # Run the token post method. e.g. registration token deletes itself.
                token_obj.post_success()
        if len(valid_token_list) == 1:
            # If only one token was found, we add the serial number,
            # the token type and the OTP length
            reply_dict["serial"] = valid_token_list[0].token.serial
            reply_dict["type"] = valid_token_list[0].token.tokentype
            reply_dict["otplen"] = valid_token_list[0].token.otplen
            # If they exist, add next pin and next password change
            next_pin = valid_token_list[0].get_tokeninfo("next_pin_change")
            if next_pin:
                reply_dict["next_pin_change"] = next_pin
                reply_dict["pin_change"] = valid_token_list[0].is_pin_change()
            next_passw = valid_token_list[0].get_tokeninfo("next_password_change")
            if next_passw:
                reply_dict["next_password_change"] = next_passw
                reply_dict["password_change"] = valid_token_list[0].is_pin_change(password=True)
        reply_dict["message"] = ", ".join(message_list)

    elif challenge_response_token_list:
        # The RESPONSE for a previous request of a challenge response token was found.
        matching_challenge = False
        further_challenge = False
        for token_object in challenge_response_token_list:
            # TokenClass.check_challenge_response sets the key again when this token answers the challenge of an
            # enrollment via multichallenge
            options.pop(ANSWERED_ENROLLMENT_CHALLENGE_KEY, None)
            if token_object.check_challenge_response(passw=passw, options=options) >= 0:
                reply_dict["serial"] = token_object.token.serial
                matching_challenge = True
                messages = []
                if not token_object.is_fit_for_challenge(messages, options=options):
                    messages.insert(0, _("Challenge matches, but token is not fit for challenge"))
                    # is_fit_for_challenge runs check_all, so the token has usually named the state that makes it
                    # unfit (disabled, past its failcounter); "not fit" is only the fallback.
                    _record_reason(token_reasons, token_object, AuthEventReason.TOKEN_NOT_FIT_FOR_CHALLENGE)
                    reply_dict["message"] = ". ".join(messages)
                    log.info("Received a valid response to a "
                             "challenge for a non-fit token {!s}. {!s}".format(token_object.token.serial,
                                                                               reply_dict["message"]))
                else:
                    # Challenge matches, token is active and token is fit for challenge
                    from privacyidea.lib.challenge import cancel_challenge, delete_challenges
                    transaction_id = str(options.get("transaction_id") or options.get("state"))
                    token_object.challenge_janitor()
                    # has_further_challenge reads the answered challenge of the token classes that keep it, so it
                    # is asked before the challenge is consumed below.
                    further_challenge_follows = token_object.has_further_challenge(options)
                    if not token_object.consumes_answered_challenge:
                        # The token class left the answered challenge in place, so this is the only point at which
                        # this request can claim it. Of several requests answering the same step only the one that
                        # removes the challenge continues; the others end like a response that did not match. An
                        # intermediate step is claimed too, or one answer would buy a follow-up challenge per
                        # request instead of one.
                        # The commit ends the transaction that read the challenge, so the DELETE starts a new one
                        # and MariaDB >= 11.6.2 does not refuse it with 1020 (as consume_challenge does the same).
                        db.session.commit()
                        if delete_challenges(serial=token_object.token.serial,
                                             transaction_id=transaction_id).removed < 1:
                            log.info(f"The challenge {transaction_id} of token {token_object.token.serial} has "
                                     f"already been used by another request.")
                            reply_dict["message"] = _("Response did not match the challenge.")
                            continue
                    # As after a login, a PIN change via /validate/check can follow the last challenge. The
                    # confirmation of the new PIN then counts the authentication.
                    pin_change_follows = (not further_challenge_follows
                                          and pin_change_via_validate_follows(token_object, options))
                    res = True
                    reply_dict["message"] = _("Found matching challenge")
                    # If they exist, add next pin and next password change
                    next_pin = token_object.get_tokeninfo("next_pin_change")
                    if next_pin:
                        reply_dict["next_pin_change"] = next_pin
                        reply_dict["pin_change"] = token_object.is_pin_change()
                    next_passw = token_object.get_tokeninfo("next_password_change")
                    if next_passw:
                        reply_dict["next_password_change"] = next_passw
                        reply_dict["password_change"] = token_object.is_pin_change(password=True)
                    if further_challenge_follows:
                        # Each correct answer counts as a successful authentication, also one that is followed by
                        # a further challenge
                        if increase_auth_counters:
                            token_object.inc_count_auth_success()
                        # The token creates further challenges, so create the new challenge
                        # and new transaction_id
                        create_challenges_from_tokens([token_object], reply_dict, options)
                        _mark_further_enrollment_challenge(token_object, options, reply_dict)
                        further_challenge = True
                        res = False
                        request_events.append(AuthEventType.CHALLENGE_CONTINUED)
                    else:
                        # This was the last successful challenge, so count the authentication and
                        # reset the fail counter of the challenge response token
                        record_successful_authentication(token_object, count_authentication=not pin_change_follows)
                        token_object.post_success()
                        if pin_change_follows:
                            reply_dict[PIN_CHANGE_FOLLOWS_KEY] = True
                            request_events.append(AuthEventType.CHALLENGE_CONTINUED)
                        else:
                            request_events.append(_token_event(token_object, AuthEventType.LOGIN_SUCCESS))

                    # Clean up all challenges with this transaction_id from
                    # both Redis (when active) and the DB.
                    cancel_challenge(transaction_id)
                    # Authentication is successful, stop here
                    break

        if not res and not further_challenge:
            # We did not find any successful response, so we need to increase the failcounters
            for token_obj in challenge_response_token_list:
                if not token_obj.is_outofband():
                    token_obj.inc_failcount()
                # A token that knows better classifies itself: a push challenge the user refused on the
                # phone ends this request as that refusal, not as an answer that did not match - nothing
                # was answered here, and the reason it carries says so too (see _record_reason).
                _note_event(request_events, event_serials,
                            _token_event(token_obj, AuthEventType.CHALLENGE_ANSWERED_FAIL), token_obj)
                # Not fit for challenge is recorded above, where the response *did* match; anything left here is
                # either a lapsed challenge or a response that did not match.
                _record_reason(token_reasons, token_obj,
                               AuthEventReason.CHALLENGE_EXPIRED
                               if token_obj.token.serial in lapsed_challenge_serials
                               else AuthEventReason.CHALLENGE_WRONG_RESPONSE,
                               overwrite=False)
            if not matching_challenge:
                if len(challenge_response_token_list) == 1:
                    reply_dict["serial"] = challenge_response_token_list[0].token.serial
                    reply_dict["type"] = challenge_response_token_list[0].token.tokentype
                    reply_dict["message"] = _("Response did not match the challenge.")
                else:
                    reply_dict["message"] = _("Response did not match for "
                                              "{0!s} tokens.").format(len(challenge_response_token_list))

    elif challenge_request_token_list:
        # This is the initial REQUEST of a challenge response token
        active_challenge_token = [t for t in challenge_request_token_list if t.token.active]
        if len(active_challenge_token) == 0:
            reply_dict["message"] = _("No active challenge response token found")
        else:
            for token_obj in challenge_request_token_list:
                token_obj.check_reset_failcount()
                if is_true(options.get("increase_failcounter_on_challenge")):
                    token_obj.inc_failcount()
            unchallenged = create_challenges_from_tokens(active_challenge_token, reply_dict, options)
            if reply_dict["multi_challenge"]:
                request_events.append(AuthEventType.CHALLENGE_TRIGGERED)
            else:
                for token in unchallenged:
                    _note_event(request_events, event_serials, AuthEventType.CHALLENGE_TRIGGER_FAIL, token)
                    _record_reason(token_reasons, token)

    elif pin_matching_token_list:
        # We did not find a valid token and no challenge.
        # But there are tokens, with a matching pin.
        # So we increase the failcounter. Return failure.
        for token_object in pin_matching_token_list:
            token_object.inc_failcount()
            if get_from_config(SYSCONF.RESET_FAILCOUNTER_ON_PIN_ONLY, False, return_bool=True):
                token_object.check_reset_failcount()
            reply_dict["message"] = _("wrong otp value")
            if len(pin_matching_token_list) == 1:
                # If there is only one pin matching token, we look if it was
                # a previous OTP value
                token = pin_matching_token_list[0]
                _r, pin, otp = token.split_pin_pass(passw)
                if token.is_previous_otp(otp):
                    reply_dict["message"] += _(". previous otp used again")
            if increase_auth_counters:
                for token_obj in pin_matching_token_list:
                    token_obj.inc_count_auth()
            # write the serial numbers to the audit log
            if len(pin_matching_token_list) == 1:
                reply_dict["serial"] = pin_matching_token_list[0].token.serial
                reply_dict["type"] = pin_matching_token_list[0].token.tokentype
                reply_dict["otplen"] = pin_matching_token_list[0].token.otplen

    elif untriggered_token_list:
        # The PIN matched, but no challenge was created. The reply keeps the message of the token, and, as after a
        # challenge request, the failcounters of the tokens whose PIN did not match stay as they are.
        if len(untriggered_token_list) == 1:
            reply_dict["serial"] = untriggered_token_list[0].token.serial
            reply_dict["type"] = untriggered_token_list[0].token.tokentype

    elif invalid_token_list:
        # There were only tokens, that did not match the OTP value and
        # not even the PIN.
        # Depending on IncFailCountOnFalsePin, we increase the failcounter.
        reply_dict["message"] = _("wrong otp pin")
        if get_inc_fail_count_on_false_pin():
            for token_object in invalid_token_list:
                token_object.inc_failcount()
                if increase_auth_counters:
                    token_object.inc_count_auth()

    elif messages:
        reply_dict["message"] = ", ".join(set(messages))

    else:
        # There is no suitable token for authentication
        reply_dict["message"] = _("No suitable token found for authentication.")

    # Reduce the per-token events collected during the walk to the single highest-precedence one for the
    # authentication log: no event means NO_USABLE_TOKEN if every owned token was unusable (revoked, disabled,
    # disabled type, max-fail exceeded, out of validity), or NO_TOKEN if the user owns none at all.
    reduced_event = reduce_request_events(request_events)
    # When a token suppressed its terminal event (push_wait timeout), leave the classification empty instead of
    # falling back, so no terminal row is logged on top of the one the token logged itself.
    if reduced_event is None and not terminal_event_suppressed:
        reduced_event = AuthEventType.NO_USABLE_TOKEN if num_all_tokens else AuthEventType.NO_TOKEN
    reply_dict[AUTH_EVENT_TYPE_KEY] = reduced_event

    # Why, alongside what: the row carries every reason the request produced, in the vocabulary's own order, while
    # other_info keeps the whole per-serial map, so which token failed for which reason is not lost either.
    # Only a failed request gets any: a success needs no reason, and the finding of a token that lost to a succeeding
    # one would be noise on that row.
    # The reasons are read from the tokens that produced the winning event, so they explain that event (see
    # _note_event); only where no token produced it - a NO_USABLE_TOKEN from the fallback above, where every token was
    # turned away before it could contribute - does the whole set decide. A token that produced the event without
    # recording a reason (a wrong PIN, which the event type already names) therefore leaves the row without one,
    # rather than borrowing the finding of a token this request never failed on.
    event_producers = event_serials.get(str(reduced_event), set())
    deciding_serials = event_producers & token_reasons.keys()
    deciding_reasons = ([token_reasons[serial] for serial in deciding_serials] if event_producers
                        else list(token_reasons.values()))
    if challenge_response_token_list:
        # A stale transaction_id next to a live one is not a finding worth surfacing: the credentials could still
        # have been right, just for the wrong (expired/foreign) transaction, and pairing CHALLENGE_WRONG_RESPONSE
        # with CHALLENGE_UNKNOWN_TRANSACTION on the same row would read as two separate problems rather than one.
        # The per-serial detail keeps it regardless, since which token said what is still worth recording there.
        deciding_reasons = [reason for reason in deciding_reasons
                            if reason != str(AuthEventReason.CHALLENGE_UNKNOWN_TRANSACTION)]
    # Passed as recorded: order_request_reasons coerces and drops what it cannot, while converting here would raise
    # past that guard, from inside the generator, and fail the authentication over a mislabelled reason.
    ordered_reasons = order_request_reasons(deciding_reasons)
    if token_reasons and reduced_event and outcome_of(reduced_event) == AuthEventOutcome.FAILURE:
        # The per-serial map is recorded whenever a token was found to be something, even where none of those
        # findings explains the winning event: "which token was in which state" is what the detail is for.
        if ordered_reasons:
            reply_dict[AUTH_EVENT_REASON_KEY] = ordered_reasons
        reply_dict[AUTH_EVENT_REASON_DETAIL_KEY] = build_reason_detail(reasons=token_reasons)

    # Which tokens the failure was made against, for the log row's serial column: the tokens that produced the winning
    # event, which for a wrong first factor is every usable token the credential was checked against and whose
    # failcounter went up with it. Recorded independently of the reasons above - a token that produced the event
    # without a finding of its own still belongs on the row, and a single-token user has no findings at all.
    outcome_serials = event_producers
    if challenge_response_token_list:
        # The reason filter above, applied to the tokens rather than to their findings: a token that only reported a
        # stale transaction next to a live challenge is not one the answer was made against. Where no token held a
        # live challenge such a token is named, because then it is the whole story.
        outcome_serials = {serial for serial in outcome_serials
                           if token_reasons.get(serial) != str(AuthEventReason.CHALLENGE_UNKNOWN_TRANSACTION)}
    if reduced_event and outcome_of(reduced_event) == AuthEventOutcome.FAILURE and outcome_serials:
        reply_dict[AUTH_EVENT_SERIALS_KEY] = sorted(outcome_serials)

    _add_autoresync_info(reply_dict, token_object_list, reply_dict.get("serial"))
    return res, reply_dict


def _add_autoresync_info(reply_dict: dict, token_list: list[TokenClass], logged_serial: str | None) -> None:
    """
    Add the autoresync outcome of the given tokens to the reply for the audit log (see LOG_AUTORESYNC_KEY). The
    serial is left out if the audit entry already names the token.

    :param reply_dict: The reply of the authentication, changed in place
    :param token_list: The tokens checked in the authentication
    :param logged_serial: The serial the audit entry names, if any
    """
    autoresync_tokens = [token for token in token_list if AUTORESYNC_KEY in token.auth_details]
    if len(autoresync_tokens) == 1 and autoresync_tokens[0].get_serial() == logged_serial:
        reply_dict[LOG_AUTORESYNC_KEY] = f"autoresync {autoresync_tokens[0].auth_details[AUTORESYNC_KEY]}"
    elif autoresync_tokens:
        reply_dict[LOG_AUTORESYNC_KEY] = ", ".join(
            f"autoresync {token.auth_details[AUTORESYNC_KEY]} for {token.get_serial()}" for token in autoresync_tokens)


def challenge_text_replace(message: str, user: User | None, token_obj: TokenClass,
                           additional_tags: dict | None = None) -> str:
    # TODO this function should be a token function since most of the info is from that token anyway, optionally pass
    # TODO environment stuff into that function
    serial = token_obj.token.serial if token_obj.token.serial else None
    tokenowner = user if user else None
    token_type = token_obj.token.tokentype if token_obj.token.tokentype else ""
    tags = create_tag_dict(serial=serial, tokenowner=tokenowner, tokentype=token_type)
    if additional_tags:
        tags.update(additional_tags)

    if token_type == "sms":
        if is_true(token_obj.get_tokeninfo("dynamic_phone")):
            phone = token_obj.user.get_user_phone("mobile")
            if isinstance(phone, list) and phone:
                # if there is a non-empty list, we use the first entry
                phone = phone[0]
        else:
            phone = token_obj.get_tokeninfo("phone")
        if phone:
            tags["phone"] = phone
            tags["phone_redacted"] = redacted_phone_number(phone)

    if token_type == "email":
        if is_true(TokenClass.get_tokeninfo(token_obj, "dynamic_email")):
            email = token_obj.user.get_specific_info([token_obj.EMAIL_ADDRESS_KEY]).get(token_obj.EMAIL_ADDRESS_KEY)
            if isinstance(email, list) and email:
                # If there is a non-empty list, we use the first entry
                email = email[0]
        else:
            email = TokenClass.get_tokeninfo(token_obj, token_obj.EMAIL_ADDRESS_KEY)
        if email:
            tags["email"] = email
            tags["email_redacted"] = redacted_email(email)

    # If the message is for a pushtoken and the presence_answer is set, but there is no tag for placing that answer,
    # Append the answer to the message
    presence_answer = tags.get("presence_answer", None)
    if presence_answer and token_type == "push" and "{presence_answer}" not in message:
        # The placeholder is filled by format_map below, after the lookup: a value formatted into the msgid would never
        # match the catalog.
        message += _(" Please press: {presence_answer}")

    message = message.format_map(defaultdict(str, tags))

    return message


def create_challenge(serial: str, transaction_id: str = None, challenge: str = '',
                     data: dict | None = None, session: str = '',
                     validitytime: int = 120, expiration: datetime | None = None) -> "Challenge":
    """
    Create a new challenge and persist it - to Redis if available, to the DB otherwise.

    This is the single entry point for challenge creation. When the challenge
    cache is enabled (PI_REDIS_URL set *and* PI_REDIS_CACHE_CHALLENGES on), the
    challenge is written to Redis only and the SQL INSERT is skipped. If the
    cache is off or Redis fails, the challenge falls back to the database so it
    is never silently lost.

    Always returns a ``Challenge`` instance. On the cache path that instance is
    the in-memory object used to build the Redis payload; it is not added to the
    SQL session, so its ``.id`` is ``None`` and it must not be ``save()``-ed or
    mutated by the caller. Use ``transaction_id`` for identity - it's the only
    stable identifier across both backends. To read the challenge back (from
    whichever backend holds it) use ``get_challenges()``.

    The stored data always also records the conditional-access ``attempt_id`` of the request creating the challenge, so
    that a later request answering it logs its authentication events under the same attempt - see
    :meth:`~privacyidea.lib.conditional_access.request_context.ConditionalAccessContext.continue_attempt`. The challenge
    is the natural carrier for that: it is exactly what the client hands back, and it is created here in one place.

    :param serial: Serial number of the token this challenge belongs to
    :param transaction_id: Transaction id of the challenge. A new one is generated if None.
    :param challenge: The challenge string
    :param data: Challenge data dict. Pass None or {} for no data.
    :param session: Session string
    :param validitytime: Validity period in seconds (default: 120), used if no expiration is given
    :param expiration: The time the challenge expires, timezone-aware
    :return: The created Challenge object
    """
    from privacyidea.lib.cache import cache_challenge, redis_feature_enabled
    from privacyidea.lib.conditional_access.request_context import ATTEMPT_ID_CHALLENGE_KEY, current_attempt_id
    from privacyidea.models import Challenge
    challenge_data = dict(data) if data else {}
    attempt_id = current_attempt_id()
    if attempt_id:
        challenge_data[ATTEMPT_ID_CHALLENGE_KEY] = attempt_id
    db_challenge = Challenge(serial,
                             transaction_id=transaction_id,
                             challenge=challenge,
                             data=challenge_data,
                             session=session if session is not None else '',
                             validitytime=validitytime,
                             expiration=expiration)
    if redis_feature_enabled("challenges"):
        # Cache only, skip the DB write. Redis TTL handles expiry;
        # challenges are ephemeral by nature.
        cache_challenge(
            serial=db_challenge.serial,
            transaction_id=db_challenge.transaction_id,
            challenge=db_challenge.challenge,
            # Serialise the caller's dict the same way Challenge.set_data does
            # rather than reading it back through the decrypting ``.data``
            # property, and hand over the ciphertext the Challenge above already
            # produced. Both avoid an HSM round trip on the authentication hot
            # path: going through the property would decrypt only to re-encrypt,
            # and without the ciphertext the cache layer would encrypt the same
            # value a second time.
            data=json.dumps(challenge_data) if challenge_data else '',
            data_ciphertext=db_challenge.encrypted_data,
            session=db_challenge.session,
            timestamp=db_challenge.timestamp,
            expiration=db_challenge.expiration,
        )
        # If cache_challenge() failed it called _disable_redis(), so the flag
        # check now returns False. Fall back to DB so the challenge is not lost.
        if not redis_feature_enabled("challenges"):
            db_challenge.save()
    else:
        db_challenge.save()
    return db_challenge
