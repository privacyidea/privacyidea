# http://www.privacyidea.org
# (c) cornelius kölbel, privacyidea.org
#
# 2020-01-30 Jean-Pierre Höhmann <jean-pierre.hohemann@netknights.it>
#            Add WebAuthn token
# 2018-01-22 Cornelius Kölbel <cornelius.koelbel@netknights.it>
#            Add offline refill
# 2016-12-20 Cornelius Kölbel <cornelius.koelbel@netknights.it>
#            Add triggerchallenge endpoint
# 2016-10-23 Cornelius Kölbel <cornelius.koelbel@netknights.it>
#            Add subscription decorator
# 2016-09-05 Cornelius Kölbel <cornelius.koelbel@netknights.it>
#            SAML attributes on fail
# 2016-08-30 Cornelius Kölbel <cornelius.koelbel@netknights.it>
#            save client application type to database
# 2016-08-09 Cornelius Kölbel <cornelius@privacyidea.org>
#            Add possibility to check OTP only
# 2015-11-19 Cornelius Kölbel <cornelius@privacyidea.org>
#            Add support for transaction_id to saml_check
# 2015-06-17 Cornelius Kölbel <cornelius@privacyidea.org>
#            Add policy decorator for API key requirement
# 2014-12-08 Cornelius Kölbel, <cornelius@privacyidea.org>
#            Complete rewrite during flask migration
#            Try to provide REST API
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

__doc__ = """
The validate REST API verifies one-time passwords, drives challenge-
response flows, and supports out-of-band token polling. It is the
endpoint group that consumers (RADIUS plugins, SAML adapters, PAM
modules, web applications) call to actually authenticate a user.

This is distinct from :ref:`rest_auth`, which issues the JWT-based
admin/user session tokens for the management API.

The endpoints fall in five groups:

* :http:post:`/validate/check` — verify a user/serial + password and,
  for challenge-response tokens, trigger or complete the challenge.
  The ``/validate/radiuscheck`` URL alias shapes the response into
  RADIUS-friendly status codes (204 / 400) for protocol adapters.
* :http:post:`/validate/triggerchallenge` — admin-only, requires the
  ``triggerchallenge`` policy. Forces a challenge for every matching
  challenge-response token of a user.
* :http:get:`/validate/polltransaction` — anonymous. Out-of-band
  tokens (push, container) poll this to see whether a challenge has
  been answered.
* :http:post:`/validate/initialize` — anonymous. Bootstraps a
  FIDO2/passkey challenge before login.
* :http:post:`/validate/offlinerefill` — refills the OTP buffer of a
  token attached to a machine for offline use.

**Authentication workflow**

In case of authenticating a user:

 * :func:`privacyidea.lib.token.check_user_pass`
 * :func:`privacyidea.lib.token.check_token_list`
 * :func:`privacyidea.lib.tokenclass.TokenClass.authenticate`
 * :func:`privacyidea.lib.tokenclass.TokenClass.check_pin`
 * :func:`privacyidea.lib.tokenclass.TokenClass.check_otp`

In case of authenticating a serial number:

 * :func:`privacyidea.lib.token.check_serial_pass`
 * :func:`privacyidea.lib.token.check_token_list`
 * :func:`privacyidea.lib.tokenclass.TokenClass.authenticate`
 * :func:`privacyidea.lib.tokenclass.TokenClass.check_pin`
 * :func:`privacyidea.lib.tokenclass.TokenClass.check_otp`

See :ref:`client_modes` for the per-token-type interaction model that
clients consume from challenge responses.
"""

import copy
import json
import logging
import threading
from functools import partial

from flask import (Blueprint, request, g, Response)
from flask_babel import _

from privacyidea.api.auth import admin_required
from privacyidea.api.lib.decorators import add_serial_from_response_to_g
from privacyidea.api.lib.postpolicy import (postpolicy,
                                            check_tokentype, check_serial,
                                            check_tokeninfo, serial_allowed, tokeninfo_mismatch,
                                            no_detail_on_fail,
                                            no_detail_on_success, autoassign,
                                            offline_info,
                                            add_user_detail_to_response,
                                            mangle_challenge_response, is_authorized, raise_if_not_authorized,
                                            multichallenge_enroll_via_validate, preferred_client_mode,
                                            issue_remembered_device, RememberedDeviceRequest)
from privacyidea.api.lib.prepolicy import (prepolicy, set_realm,
                                           api_key_required, mangle,
                                           save_client_application_type,
                                           check_base_action, pushtoken_validate, fido2_auth,
                                           webauthntoken_authz,
                                           webauthntoken_request, check_application_tokentype,
                                           increase_failcounter_on_challenge, get_first_policy_value, fido2_enroll,
                                           disabled_token_types, load_challenge_text,
                                           rerun_user_dependent_prepolicies)
from privacyidea.api.lib.conditional_access import (conditional_access_gate, conditional_access_precheck,
                                                    RejectionShape, REMEMBER_DEVICE_REJECTION,
                                                    TRIGGER_CHALLENGE_REJECTION)
from privacyidea.api.lib.utils import (get_all_params, get_before_request_config, get_optional_one_of, get_optional,
                                       INTERNAL_OPTION_KEYS, add_autoresync_to_audit, get_auth_token_from_request,
                                       verify_auth_token)
from privacyidea.api.recover import recover_blueprint
from privacyidea.lib.remembered_device import (consume_remember_device_cookie, user_identity, apply_cookie_action,
                                               CookieAction, PERSISTENT_COOKIE_NAME, RememberStatus,
                                               handle_device_theft, token_usability, MissReason)
from privacyidea.api.register import register_blueprint
from privacyidea.lib.applications.offline import MachineApplication, OFFLINE_TOKEN_TYPES
from privacyidea.lib.auth import ROLE
from privacyidea.lib.cache import ChallengeDTO
from privacyidea.lib.challenge import get_challenges, extract_answered_challenges, cancel_enrollment_via_multichallenge
from privacyidea.lib.config import ensure_no_config_object, get_privacyidea_node
from privacyidea.lib.container import (find_container_for_token, find_container_by_serial, check_container_challenge,
                                       get_container_owner, get_container_challenge_user)
from privacyidea.lib.resolver import get_resolver_object
from privacyidea.lib.error import (ParameterError, PolicyError, ResourceNotFoundError, Error, AuthError, UserError,
                                   TokenAdminError, EnrollmentError, ValidateError, ResolverError, PrivacyIDEAError)
from privacyidea.lib.event import event
from privacyidea.lib.machine import list_machine_tokens, get_auth_items, attach_token
from privacyidea.lib.policy import Match
from privacyidea.lib.policy import SCOPE
from privacyidea.lib.policies.conditions import ConditionSection
from privacyidea.lib.policies.helper import check_auth_time_limit, check_max_auth_fail, check_max_auth_success
from privacyidea.lib.policydecorators import reset_all_user_tokens_active, reset_token_failcounters
from privacyidea.lib.subscriptions import CheckSubscription
from privacyidea.lib.token import (check_user_pass, check_serial_pass,
                                   check_otp, get_one_token, trigger_challenges)
from privacyidea.lib.token import get_tokens
from privacyidea.lib.token.auth import check_token_state
from privacyidea.lib.tokenclass import CHALLENGE_REFUSAL_STATUS, TokenClass
from privacyidea.lib.tokenrolloutstate import RolloutState
from privacyidea.lib.tokens.passkeytoken import PasskeyTokenClass
from privacyidea.lib.tokens.pushtoken import PushAction
from privacyidea.lib.tokens.webauthntoken import (WebAuthnTokenClass, require_fido2_assertion,
                                                 require_fido2_registration)
from privacyidea.lib.user import log_used_user, User, split_user
from privacyidea.models import Challenge
from privacyidea.lib.utils import (get_plugin_info_from_useragent, get_user_agent_string, get_useragent_name,
                                   AUTH_RESPONSE)
from privacyidea.lib.utils import is_true, get_computer_name_from_user_agent
from .lib.policyhelper import (check_last_auth_policy, get_realm_for_authentication, get_request_identity,
                               get_remember_device_duration, name_conflicting_action, check_token_action_allowed,
                               get_token_user_attributes, user_is_owner, UserAttributes)
from .lib.utils import (get_required, get_auth_error_status_code, send_error, send_result,
                        log_authentication, pop_auth_event_reason, pop_auth_event_serials)
from ..lib.conditional_access.authentication_event_types import (AuthEventType, AuthEventReason,
                                                                AUTH_EVENT_TYPE_KEY, AUTH_EVENT_REASON_KEY,
                                                                AUTH_EVENT_REASON_DETAIL_KEY,
                                                                AUTH_EVENT_SERIALS_KEY, build_reason_detail,
                                                                LOG_TRANSACTION_ID_KEY)
from ..lib.autoresync import LOG_AUTORESYNC_KEY
from ..lib.conditional_access.request_context import (continue_attempt, confirm_attempt,
                                                      confirm_attempt_for_serials, get_ca_context,
                                                      recheck_conditional_access_gate)
from ..lib.decorators import (check_user_serial_or_cred_id_in_request)
from ..lib.fido2.challenge import (create_fido2_challenge, verify_fido2_challenge, ChallengeExpiredError,
                                   record_fido2_login_success)
from ..lib.fido2.policy_action import FIDO2PolicyAction
from ..lib.fido2.util import (get_fido2_token_by_credential_id, get_fido2_token_by_transaction_id,
                              token_belongs_to_user)
from ..lib.framework import get_app_config_value
from ..lib.policies.actions import PolicyAction
from ..lib.realm import get_default_realm
from ..lib.users.internal_user_attributes import InternalUserAttributes

log = logging.getLogger(__name__)

validate_blueprint = Blueprint('validate_blueprint', __name__)


@validate_blueprint.before_request
@register_blueprint.before_request
@recover_blueprint.before_request
def before_request():
    """
    This is executed before the request
    """
    ensure_no_config_object()
    # Save the request data
    g.request_data = get_all_params(request)
    request.all_data = copy.deepcopy(g.request_data)

    # Join the attempt here because the attempt id lives in the challenge, which the token logic deletes once
    # answered, leaving nothing to read it from later. ``state`` is the RADIUS alias of ``transaction_id``.
    continue_attempt(get_optional_one_of(request.all_data, ["transaction_id", "state"]))

    privacyidea_server = get_app_config_value("PI_AUDIT_SERVERNAME", get_privacyidea_node(request.host))
    get_before_request_config()
    g.serial = get_optional(request.all_data, "serial", default=None)
    ua_name, ua_version, _ua_comment = get_plugin_info_from_useragent(get_user_agent_string(request))
    g.user_agent = ua_name

    # Log the request before the user is resolved. Resolving raises if the requested realm
    # or resolver does not exist, and such a request has to appear in the audit log as
    # well. The user is logged the way it was requested and is replaced by the resolved
    # user further down.
    g.audit_object.log({"success": False,
                        "action_detail": "",
                        "client": g.client_ip,
                        "user_agent": ua_name,
                        "user_agent_version": ua_version,
                        "privacyidea_server": privacyidea_server,
                        "action": f"{request.method!s} {request.url_rule!s}",
                        "thread_id": f"{threading.current_thread().ident!s}",
                        "info": "",
                        "user": request.all_data.get("user") or "",
                        "realm": request.all_data.get("realm") or "",
                        "resolver": request.all_data.get("resolver") or ""})

    # Get user
    username = request.all_data.get("user", "")
    username, realm = split_user(username)
    realm = request.all_data.get("realm", realm)
    if username and not realm:
        realm = get_default_realm()
    # Check if a policy defines the realm
    realm = get_realm_for_authentication(g, username, realm)
    resolver = request.all_data.get("resolver")
    try:
        request.User = User(username, realm, resolver)
    except ResolverError:
        if request.blueprint == validate_blueprint.name:
            # Lowercase like the realm of a User object, which this request could not build
            log_authentication(AuthEventType.USER_STORE_UNAVAILABLE, request, username=username,
                               realm=realm.lower() if realm else None,
                               transaction_id=get_optional_one_of(request.all_data, ["transaction_id", "state"]))
        raise
    request.all_data["realm"] = realm

    # Replace the requested user with the user it was resolved to
    g.audit_object.log({
        "user": request.User.login,
        "resolver": request.User.resolver,
        "realm": request.User.realm})


def _offline_refill_identity() -> User:
    """
    The owner of the token a ``/validate/offlinerefill`` request names, for the conditional-access gate to check.

    Read from the serial alone: the refill hands out the material of whatever token the serial names, so a ``user``
    parameter naming somebody else must not be what the gate checks. Falls back to an empty user when the serial does
    not resolve to exactly one owned token, so the source-IP block still applies.
    """
    serial = get_optional(request.all_data, "serial")
    if not serial:
        return User()
    try:
        token = get_one_token(serial=serial, silent_fail=True)
    except Exception as ex:
        log.debug(f"Conditional-access pre-check could not resolve the owner of {serial!r}: {ex!r}")
        return User()
    return token.user if (token and token.user) else User()


def _hide_offline_refill_error() -> bool:
    """Whether a failed refill is answered with the unspecific error rather than its own."""
    return Match.user(g, scope=SCOPE.TOKEN, action=PolicyAction.HIDE_SPECIFIC_ERROR_MESSAGE_FOR_OFFLINE_REFILL,
                      user_object=request.User if hasattr(request, "User") else None).any()


def _refuse_offline_refill(message: str | None) -> tuple[Response, int]:
    """
    Answer a refill conditional access refused the way every failed refill is answered: an error response. A silent
    rejection is masked like any other failure; a configured message is shown either way, as it is past
    ``hide_specific_error_message`` on the other endpoints.

    A ``ValidateError`` (401), the code a wrong OTP is answered with, and never a ``ParameterError`` (905): the
    privacyIDEA Credential Provider reads 905 on a refill as "no longer an offline token" and deletes the
    WebAuthn/Passkey offline data, which a restriction that lifts again must not cost.
    """
    error = ValidateError(message or _("Failed offline token refill"))
    if not message and _hide_offline_refill_error():
        return send_error("Failed offline token refill", error_code=Error.VALIDATE), get_auth_error_status_code(error)
    return send_error(str(error), error_code=error.id), get_auth_error_status_code(error)


OFFLINE_REFILL_REJECTION = RejectionShape(render=_refuse_offline_refill)


@validate_blueprint.route('/offlinerefill', methods=['POST'])
# First decorator to act on the request; see conditional_access_gate for why it sits exactly here.
@conditional_access_gate(_offline_refill_identity, shape=OFFLINE_REFILL_REJECTION)
@check_user_serial_or_cred_id_in_request(request)
@event("validate_offlinerefill", request, g)
def offlinerefill():
    """
    Replenish the OTP buffer of a token that is attached to a machine
    for offline use. Each successful refill rotates the
    ``refilltoken`` so that the previous one cannot be reused.

    For HOTP tokens, the response carries enough fresh OTP values to
    bring the offline buffer back up to the configured count. The
    caller must supply the last password (PIN+OTP) the end user
    entered so the server can advance the counter to the right
    position. For WebAuthn / Passkey tokens, the response carries
    only the new ``refilltoken`` and the WebAuthn/Passkey machine
    name is read from the user agent string; ``pass`` should be an
    empty string in that case.

    The response carries the new ``refilltoken``, the token serial,
    and the OTP material under
    ``response.auth_items.offline``. Failures may be masked into a
    generic error by the
    ``hide_specific_error_message_for_offline_refill`` token-scope
    policy.

    :jsonparam serial: token serial number (required).
    :jsonparam refilltoken: the refill authorization token issued on
        the previous refill (or, for HOTP tokens, by the first online
        ``/validate/check`` that returned the offline bag) (required).
    :jsonparam pass: the last PIN+OTP the user entered (required;
        empty string for WebAuthn / Passkey).
    :status 200: refill payload in the response body, with the new
        ``refilltoken`` and OTP material under
        ``auth_items.offline``.
    :status 400: the token does not exist, is not marked for offline
        use, the refilltoken is wrong, or the calling machine cannot
        be identified from the user agent (WebAuthn/Passkey).
    """
    serial = get_required(request.all_data, "serial")
    refilltoken_request = get_required(request.all_data, "refilltoken")
    password = get_required(request.all_data, "pass", allow_empty=True)
    reason = None
    try:
        tokens = get_tokens(serial=serial)
        if len(tokens) != 1:
            raise ParameterError(_("The token does not exist"))

        token = tokens[0]
        # check if token is disabled or otherwise not fit for auth
        message_list = []
        if not token.check_all(message_list):
            reason = token.auth_details.get(AUTH_EVENT_REASON_KEY)
            log.info(f"Failed to offline refill: {message_list}")
            raise ParameterError(_("The token is not valid."))
        token_attachments = list_machine_tokens(serial=serial, application="offline")
        if token_attachments and token.type.lower() not in OFFLINE_TOKEN_TYPES:
            # The token is attached to the offline application, but its type has no offline values to renew. The
            # answer is the generic one, only the authentication log names the reason.
            reason = AuthEventReason.NOT_AN_OFFLINE_TOKEN
            raise ParameterError(_("Token is not an offline token or refill token is incorrect"))
        if token_attachments:
            # TODO: Currently we do not distinguish, if a token had more than one offline attachment
            if (token.type.lower() in ["webauthn", "passkey"]
                    and not get_computer_name_from_user_agent(request.user_agent.string)):
                reason = AuthEventReason.MACHINE_NOT_IDENTIFIED
                log.warning(f"Unable to refill because user agent does not contain a valid machine name: "
                            f"{request.user_agent.string}")
                raise ParameterError(_("Machine can not be identified by user agent!"))
            # The refill token of a JSON request can be any JSON value
            if isinstance(refilltoken_request, str):
                # We need the options to pass the count and the rounds for the next offline OTP values,
                # which could have changed in the meantime.
                options = token_attachments[0].get("options")
                try:
                    refill = MachineApplication.refill(token, password, refilltoken_request, options,
                                                       request.user_agent.string)
                except ValidateError:
                    reason = AuthEventReason.WRONG_OTP
                    raise
                if refill is not None:
                    response = send_result(True)
                    content = response.json
                    content["auth_items"] = {"offline": [{"refilltoken": refill.refilltoken,
                                                          "response": refill.otps,
                                                          "serial": serial}]}
                    response.set_data(json.dumps(content))
                    log_authentication(AuthEventType.OFFLINE_REFILL_SUCCESS, request, serial=serial)
                    return response
        reason = AuthEventReason.REFILLTOKEN_MISMATCH if token_attachments else AuthEventReason.NOT_AN_OFFLINE_TOKEN
        raise ParameterError(_("Token is not an offline token or refill token is incorrect"))

    except Exception as e:
        log_authentication(AuthEventType.OFFLINE_REFILL_FAIL, request, serial=serial,
                           reasons=[reason] if reason else None)
        if _hide_offline_refill_error():
            return send_error("Failed offline token refill", error_code=Error.VALIDATE), get_auth_error_status_code(e)
        raise


def _challenge_owner(challenge) -> User:
    """
    Resolve the owner (a token owner or the first container user) of a single
    challenge. Returns an empty :class:`User` when no owner can be resolved.
    """
    challenge_type = challenge.get_data().get("type", "token")
    try:
        if challenge_type == "container":
            users = find_container_by_serial(challenge.serial).get_users()
            return users[0] if users else User()
        token = get_one_token(serial=challenge.serial, silent_fail=True)
        return token.user if (token and token.user) else User()
    except Exception as ex:
        log.debug(f"Could not resolve the owner of challenge {challenge.serial}: {ex!r}")
        return User()


def _enrollment_owner(challenge: Challenge | ChallengeDTO) -> User:
    """
    Resolve the owner of the token or container of an enrollment challenge.

    Returns an empty :class:`User` when the token or container has no owner, or when the owner can not be resolved,
    for example because its resolver no longer exists. An error of the user store is not caught: the request fails
    with it, as every request does that can not reach the user store.

    :param challenge: The challenge of the enrollment
    :return: The owner, or an empty user
    :raises ResolverError: if the user store does not answer
    """
    owner = None
    try:
        if challenge.get_data().get("type") == "container":
            owner = get_container_owner(challenge.serial)
        else:
            token = get_one_token(serial=challenge.serial, silent_fail=True)
            owner = token.user if token else None
    except ResolverError:
        raise
    except PrivacyIDEAError as error:
        log.info(f"Could not resolve the owner of the enrollment {challenge.serial}: {error!r}")
    return owner or User()


def _user_in_user_store(user: User | None) -> User | None:
    """
    Return the user with its login name if the user exists in a user store, else None.

    Some user stores, for example the HTTP resolver, answer an empty login name also for a failed request. For a user
    with a user id but without a login name, the user store is therefore asked again with ``lookup_username``, which
    raises for a failed request.

    :param user: The user to check, for example the owner of a token
    :return: The user with the login name, or None
    :raises ResolverError: if the user store does not answer
    """
    if not user or not user.exist():
        return None
    if user.login:
        return user
    resolver = get_resolver_object(user.resolver) if user.resolver else None
    login = resolver.lookup_username(user.uid) if resolver else ""
    if not login:
        return None
    return User(login=login, realm=user.realm, resolver=user.resolver)


def _owner_started_enrollment(challenge: Challenge | ChallengeDTO, owner: User) -> bool:
    """
    Whether the owner is the user the enrollment of the challenge was created for. A container challenge stores this
    user, as the completion of the enrollment checks it too. A token challenge stores no user, so for a token only
    its current owner is checked.

    :param challenge: The challenge of the enrollment
    :param owner: The owner of the token or container
    :return: True if the owner started the enrollment
    """
    data = challenge.get_data()
    if data.get("type") != "container":
        return True
    return data.get("user") == get_container_challenge_user(owner)


@validate_blueprint.route('/check', methods=['POST', 'GET'])
@validate_blueprint.route('/radiuscheck', methods=['POST', 'GET'])
@postpolicy(issue_remembered_device, request=request)
@postpolicy(is_authorized, request=request)
@postpolicy(multichallenge_enroll_via_validate, request=request)
@postpolicy(mangle_challenge_response, request=request)
@postpolicy(preferred_client_mode, request=request)
@postpolicy(no_detail_on_fail, request=request)
@postpolicy(no_detail_on_success, request=request)
@postpolicy(add_user_detail_to_response, request=request)
@postpolicy(offline_info, request=request)
@postpolicy(check_tokeninfo, request=request)
@postpolicy(check_tokentype, request=request)
@postpolicy(check_serial, request=request)
@postpolicy(autoassign, request=request)
@add_serial_from_response_to_g
@prepolicy(check_application_tokentype, request=request)
@prepolicy(pushtoken_validate, request=request)
@prepolicy(set_realm, request=request)
@prepolicy(mangle, request=request)
# Below set_realm and mangle in particular, because both *rewrite the identity*
# Besides of them, CA gate should the first step to run before any other authentication step starts
@conditional_access_gate(partial(get_request_identity, request))
@prepolicy(increase_failcounter_on_challenge, request=request)
@prepolicy(save_client_application_type, request=request)
@prepolicy(webauthntoken_request, request=request)
@prepolicy(webauthntoken_authz, request=request)
@prepolicy(disabled_token_types, request=request)
@prepolicy(load_challenge_text, request=request)
@prepolicy(fido2_auth, request=request)
@check_user_serial_or_cred_id_in_request(request, allow_cancel_enrollment=True)
@CheckSubscription(request)
@prepolicy(api_key_required, request=request)
@event("validate_check", request, g)
def check():
    """
    Verify an authentication attempt.

    The endpoint is bound to two URL paths that share the same
    request shape but produce different response shapes for protocol
    adapters:

    * ``/validate/check`` — standard JSON response, ``result.value``
      is ``true`` / ``false``.
    * ``/validate/radiuscheck`` — RADIUS adapter shape: the body is
      always empty. A successful authentication returns ``204``; any
      other outcome returns ``400``. Unlike ``/validate/check``, this
      includes server-side faults (e.g. an unknown serial or an
      internal error): they are collapsed into the same empty ``400``
      rather than surfacing the JSON error body and its status code,
      because a RADIUS adapter only consumes the status code. Inspect
      the audit log or use ``/validate/check`` to diagnose failures.

    To return user attributes alongside the authentication result
    (the former ``/validate/samlcheck`` use case), enable the AUTHZ
    policies :ref:`policy_add_user_in_response` and/or
    :ref:`policy_add_resolver_in_response` on ``/validate/check``;
    the user info is then included under ``detail.user``.

    Either ``user`` (with optional ``realm``) or ``serial`` is
    required. The PIN+OTP is sent in ``pass``. Subsequent legs of a
    challenge-response flow carry ``transaction_id`` (and any
    additional fields the token type needs). The authorization
    decision can be vetoed by the AUTHZ-scope ``authorized=deny_access``
    policy (see :ref:`authorization_policies`).

    :jsonparam serial: token serial. Either ``serial`` or ``user`` is
        required.
    :jsonparam user: login name of the user. Either ``serial`` or
        ``user`` is required.
    :jsonparam realm: realm of the user; defaults to the default
        realm if omitted.
    :jsonparam pass: PIN concatenated with OTP. For WebAuthn/Passkey
        endpoints it may be empty. A request without ``pass`` gets the
        answer of a request with an empty ``pass``.
    :jsonparam type: restrict the authentication to tokens of this
        type. Requires the AUTHZ policy
        :ref:`application_tokentype_policy`. Ignored when a serial
        is supplied.
    :jsonparam otponly: ``1`` to skip the PIN check and only verify
        the OTP value. Used by the management UI; only meaningful
        with ``serial``. The request needs the session token of a login in
        the ``PI-Authorization`` header: of an administrator with the admin
        right ``tokenlist`` for the token, or of the owner of the token.
        Without such a session, the request is refused. The token has to be
        usable (active, within its validity period, below its fail counter),
        and a wrong value counts as a failed authentication.
    :jsonparam transaction_id: transaction id for the second leg of
        a challenge-response flow.
    :jsonparam state: alias of ``transaction_id`` for legacy callers.
    :jsonparam exception: ``1`` to surface delivery failures (SMS,
        email, push) as HTTP 500 instead of returning a generic
        challenge-creation error.
    :jsonparam credential_id: FIDO2 credential id for passkey /
        WebAuthn authentication.
    :jsonparam cancel_enrollment: ``1`` together with
        ``transaction_id`` cancels an in-progress
        ``enroll_via_multichallenge`` flow without authenticating.
        The challenge of the enrollment must not be expired, and the
        enrolled token or container must have an owner in a user store.
        A ``serial`` in the request must be the serial of the enrolled
        token or container.

    The request selects the method it is answered with, in this order:
    ``credential_id`` (FIDO2), then ``serial``, then ``user``. A FIDO2
    request that does not carry everything it needs is malformed and is
    answered with a 400, without counting as an authentication attempt.
    A ``serial`` or ``user`` request without ``pass`` counts as an
    attempt with an empty ``pass``. A FIDO2 request always
    needs ``transaction_id`` and the ``Origin`` header, and beyond
    that either the assertion (``authenticatorData``,
    ``clientDataJSON`` and ``signature``, or their legacy spellings
    ``authenticatordata``, ``clientdata`` and ``signaturedata``) or,
    when it answers an ``enroll_via_multichallenge`` enrollment, the
    registration (``attestationObject``, ``clientDataJSON``, ``rawId``
    and ``authenticatorAttachment``).

    **Example Validation Request**:

        .. sourcecode:: http

            POST /validate/check HTTP/1.1
            Host: example.com
            Accept: application/json

            user=user
            realm=realm1
            pass=s3cret123456

    **Example response** for a successful authentication:

        .. sourcecode:: http

            HTTP/1.1 200 OK
            Content-Type: application/json

            {
              "detail": {
                "message": "matching 1 tokens",
                "serial": "PISP0000AB00",
                "type": "spass"
              },
              "id": 1,
              "jsonrpc": "2.0",
              "result": {
                "status": true,
                "value": true
              },
              "version": "privacyIDEA unknown"
            }

    **Example response** for this first part of a challenge response authentication:

        .. sourcecode:: http

            HTTP/1.1 200 OK
            Content-Type: application/json

            {
              "detail": {
                "serial": "PIEM0000AB00",
                "type": "email",
                "transaction_id": "12345678901234567890",
                "multi_challenge": [ {"serial": "PIEM0000AB00",
                                      "transaction_id":  "12345678901234567890",
                                      "message": "Please enter otp from your email",
                                      "client_mode": "interactive"},
                                     {"serial": "PISM12345678",
                                      "transaction_id": "12345678901234567890",
                                      "message": "Please enter otp from your SMS",
                                      "client_mode": "interactive"}
                ]
              },
              "id": 2,
              "jsonrpc": "2.0",
              "result": {
                "status": true,
                "value": false
              },
              "version": "privacyIDEA unknown"
            }

    In this example two challenges are triggered, one with an email and one
    with an SMS. The application and thus the user has to decide, which one
    to use. They can use either.

    The challenges also contain the information of the "client_mode". This
    tells the plugin, whether it should display an input field to ask for the
    OTP value or e.g. to poll for an answered authentication.
    Read more at :ref:`client_modes`.

    .. note:: All challenge response tokens have the same ``transaction_id`` in
       this case.


    """
    # A request without pass, or with null in JSON, gets the answer of an empty pass. The handlers, the token options,
    # the policy decorators of the lib and the post-policies read pass from the request data. The post-policies also
    # run after a cancellation.
    if request.all_data.get("pass") is None:
        request.all_data["pass"] = ""

    # Handle Enrollment Cancellation (Immediate Return)
    if is_true(request.all_data.get("cancel_enrollment")):
        response = _handle_enrollment_cancellation(request.all_data)
        get_ca_context().answered_by_view = True
        return response

    # This dictionary carries state across the extracted helper functions
    # to avoid changing the functional signatures of the underlying libraries yet.
    context = {
        "user": request.User,
        "result": False,
        "details": {},
        "response_params": {},
        "serial_list": [],
        "is_container_challenge": False,
        # Whether a token (or a container) verified this request, rather than a policy accepting it without one
        "token_verified": False,
        AUTH_EVENT_TYPE_KEY: None,
        AUTH_EVENT_REASON_KEY: [],
        AUTH_EVENT_REASON_DETAIL_KEY: None,
        # Kept apart from ``serial_list``, which also feeds the audit entry (see _finalize_auth_response): the tokens
        # a failure was made against belong on the authentication-log row alone.
        AUTH_EVENT_SERIALS_KEY: [],
        # Audit-only, never part of the response (see LOG_AUTORESYNC_KEY)
        LOG_AUTORESYNC_KEY: None,
        # Build the token options from the request, but strip the internal keys
        "options": {k: v for k, v in request.all_data.items() if k not in INTERNAL_OPTION_KEYS}
    }
    # Add standard context to options and the user object again, because options is passed down to every function
    context["options"].update({"g": g, "clientip": g.client_ip})
    context["options"]["user"] = context["user"]

    # Dispatch to Logic Handlers
    credential_id = get_optional_one_of(request.all_data, ["credential_id", "credentialid"])
    serial = get_optional(request.all_data, "serial")

    try:
        if credential_id:
            _handle_fido2_auth(context, credential_id)
        elif serial:
            _handle_serial_auth(context, serial)
        else:
            _handle_standard_auth(context)
        response = _finalize_auth_response(context)
    except TokenAdminError as error:
        # A locked token raises before the lib can classify it, so classify it here instead.
        if error.id == Error.TOKEN_LOCKED:
            context[AUTH_EVENT_TYPE_KEY] = AuthEventType.NO_USABLE_TOKEN
            # TOKEN_LOCKED is raised only for a revoked token: check_token_list drops those before any other check.
            _record_context_reason(context, AuthEventReason.TOKEN_REVOKED)
        raise
    except ResolverError:
        # A user store that failed after the request was let in, e.g. on a later lookup of the token owner
        context[AUTH_EVENT_TYPE_KEY] = AuthEventType.USER_STORE_UNAVAILABLE
        raise
    finally:
        # Stage the single authentication-log row for this request; it is written at teardown, which then lets the
        # conditional-access engine react to the classified outcome.
        _log_authentication_event(context)
    get_ca_context().answered_by_view = True
    return response


def _record_context_reason(context: dict, reason: AuthEventReason, serial: str | None = None,
                           policies: list[str] | None = None) -> None:
    """
    Record *reason* on the request context, for a handler that classifies an event itself instead of taking it off a
    lib call's details.

    Those handlers know exactly why they turned the request away, and a row with no reason there would answer "no
    cause recorded" for a cause the code had in hand - so filtering by reason would silently miss the endpoint. Such a
    handler knows exactly one reason, so it *replaces* the list. *serial* also puts the reason in the per-serial
    detail, matching what the token layer records. *policies* does the same for a policy-decided reason, matching
    how :func:`~privacyidea.lib.policydecorators.auth_lastauth` attributes the same LASTAUTH check.
    """
    context[AUTH_EVENT_REASON_KEY] = [reason]
    if serial:
        context[AUTH_EVENT_REASON_DETAIL_KEY] = build_reason_detail(reasons={serial: reason})
    elif policies:
        context[AUTH_EVENT_REASON_DETAIL_KEY] = build_reason_detail(policies=policies)


def _handle_enrollment_cancellation(data: dict) -> Response:
    """
    Handles the specific case where a user cancels enroll_via_multichallenge (possible if policy is enabled).
    Returns the Flask response object directly.
    """
    transaction_id = get_required(data, "transaction_id")

    # The enrollment challenge belongs to the user it was created for. Resolve that owner from the challenge, so
    # the cancellation, its response and its log entry are tied to that user rather than to a user named in the
    # request.
    challenges = get_challenges(transaction_id=transaction_id)
    owner = _user_in_user_store(_enrollment_owner(challenges[0])) if challenges else None
    # The log entry of a refusal is for the owner only if the request acts for the owner. A container owner who
    # did not start the enrollment did not send this request. Only an entry for the owner names the serial of the
    # token or container: for a serial, the authentication log looks up its owner if the entry has no user.
    log_user = request.User
    log_serial = None

    # Only the owner of the enrolled token or container can cancel the enrollment. The refusals before
    # confirm_attempt below do not settle on the attempt of the transaction, so each is logged as an attempt of its
    # own: no challenge, no owner in a user store, a container owner who did not start the enrollment, a request
    # that names a different user, the conditional access gate and the authorization policy of the owner. A request
    # without the API key that the owner needs is refused with the error and without an entry, as every request.
    # The enrollment stays as it is.
    success = False
    refusal_event = AuthEventType.ENROLLMENT_CANCELED_FAIL
    refusal_reasons = None
    details = {}
    if not challenges:
        log.warning(f"No challenge found for transaction_id {transaction_id}. The cancellation is refused.")
    elif owner is None:
        log.warning(f"The token or container of transaction_id {transaction_id} has no owner that can be resolved "
                    f"in a user store. The cancellation is refused.")
    elif not _owner_started_enrollment(challenges[0], owner):
        log.warning(f"The owner of the container of transaction_id {transaction_id} is not the user the enrollment "
                    f"was created for. The cancellation is refused.")
    else:
        log_user = owner
        log_serial = challenges[0].serial
        if request.User and request.User.login and request.User != owner:
            log_authentication(AuthEventType.ENROLLMENT_CANCELED_FAIL, request, user=request.User,
                               transaction_id=transaction_id)
            raise PolicyError(_("The user does not match the enrollment."))

        # A successful cancellation ends the login of the owner. Like a request that names the owner, it is subject
        # to the conditional access gate, the API key policy, the authorization policy and the authentication limits
        # of the owner. All of them are checked before the enrollment is removed.
        request.User = owner
        g.audit_object.log({"user": owner.login, "realm": owner.realm, "resolver": owner.resolver,
                            "serial": challenges[0].serial})
        rejection = recheck_conditional_access_gate()
        if rejection is not None:
            return rejection
        api_key_required(request)
        raise_if_not_authorized(request, serial=log_serial)

        # Cancelling the enrollment step of a chain is a step of that chain: the request acts on this very
        # transaction, so it settles the attempt claimed for it rather than starting one of its own. A refusal of
        # the library, for example for an expired challenge, is therefore logged with the attempt of the enrollment,
        # and so is a refusal by the authentication limits, as for the answer to a challenge.
        confirm_attempt(transaction_id)
        time_limit = check_auth_time_limit(owner)
        if time_limit.allowed:
            success = cancel_enrollment_via_multichallenge(transaction_id)
        else:
            details.update(time_limit.reply_dict)
            refusal_event = AuthEventType.NOT_AUTHORIZED
            refusal_reasons = [time_limit.reason]
    user = log_user

    if success:
        details["message"] = _("Cancelled enrollment via multichallenge")
        message = _("Cancelled enrollment via multichallenge for transaction_id ") + f"{transaction_id}"
    else:
        # A refusal by the authentication limits keeps its own message, as on the other paths
        details.setdefault("message", _("Failed to cancel enrollment via multichallenge"))
        message = _("Failed to cancel enrollment via multichallenge for transaction_id ") + f"{transaction_id}"

    ret = send_result(success, rid=2, details=details)

    g.audit_object.log({
        "success": success,
        "authentication": ret.json.get("result", {}).get("authentication", ""),
        "action_detail": message,
    })

    log_authentication(
        AuthEventType.LOGIN_SUCCESS if success else refusal_event,
        request,
        user=user,
        serial=log_serial,
        transaction_id=transaction_id,
        reasons=None if success else refusal_reasons,
    )
    return ret


def _handle_fido2_auth(context: dict, credential_id: str):
    """
    Handles FIDO2/Passkey authentication and enroll_via_multichallenge of passkeys.
    Updates the context with the result.
    """
    # A request without its transaction_id is malformed, not an authentication attempt, so it is rejected before
    # anything classifies it and leaves no authentication event.
    transaction_id = get_required(request.all_data, "transaction_id")
    # The same applies to the rest of the request: the parameters the answer is verified with are read in the
    # token class, after the checks below have classified the request. Requiring them here keeps an incomplete
    # request a malformed request instead of a failed authentication. Which ones are required follows from the
    # method the request selected, so the registration data decides that before anything else is read.
    attestation_object = get_optional_one_of(request.all_data, ["attestationObject", "attestationobject"])
    if attestation_object:
        require_fido2_registration(request.all_data)
    else:
        require_fido2_assertion(request.all_data)
    # The origin binds the answer to the site it was made for and is taken from the request environment, never
    # from a parameter, so it is required from there.
    get_required(request.environ, "HTTP_ORIGIN")
    # A passkey answer is verified against this very transaction, so it continues that attempt. The token layer's
    # own settling does not apply here: this path resolves and checks the token itself.
    confirm_attempt(transaction_id)
    serial = get_optional(request.all_data, "serial")

    # Resolve Token
    if serial:
        try:
            token = get_one_token(serial=serial)
            if token.get_type() not in (PasskeyTokenClass.get_class_type(), WebAuthnTokenClass.get_class_type()):
                # Only a FIDO2 token answers on this path, so any other token counts as not found
                raise ResourceNotFoundError(_("The requested token could not be found."))
        except ResourceNotFoundError:
            context[AUTH_EVENT_TYPE_KEY] = AuthEventType.NO_TOKEN
            context[AUTH_EVENT_SERIALS_KEY] = [serial]
            raise
    else:
        token = get_fido2_token_by_credential_id(credential_id)

    if not token:
        log.debug(f"No token found for credential id {credential_id}. Checking transaction id...")
        token = get_fido2_token_by_transaction_id(transaction_id, credential_id)
        if not token:
            log.debug(f"No token found for transaction id {transaction_id}.")
            context["details"]["message"] = "No token found for the given credential ID or transaction ID!"
            context[AUTH_EVENT_TYPE_KEY] = AuthEventType.NO_TOKEN
            return  # Result remains False

    if not token.user:
        context["details"]["message"] = "No user found for the token with the given credential ID!"
        context[AUTH_EVENT_TYPE_KEY] = AuthEventType.USER_UNKNOWN
        return  # Result remains False

    # A request that names a user authenticates that user, so the token has to be one of theirs. A request without a
    # user is a usernameless login, which authenticates the token owner.
    if request.User and request.User.login:
        if not token_belongs_to_user(token, request.User):
            log.warning(f"The token {token.get_serial()} does not belong to the user {request.User} named in the "
                        "request.")
            context["details"]["message"] = _("Authentication failed.")
            context[AUTH_EVENT_TYPE_KEY] = AuthEventType.NO_TOKEN
            context[AUTH_EVENT_SERIALS_KEY] = [token.get_serial()]
            return  # Result remains False
        user = request.User
    else:
        user = token.user

    # Update User in Context
    request.User = user
    context["user"] = user
    context["options"]["user"] = user

    # Policy Checks
    # disabled_token_types already ran once before the token (and therefore the user) could be
    # resolved from the credential_id, so a user/realm/resolver-scoped SCOPE.AUTH restriction was
    # evaluated without a user and only matched unscoped policies. Re-run it now that request.User
    # is set, same reasoning as fido2_auth/fido2_enroll below.
    disabled_token_types(request, None)
    if (PolicyAction.DISABLED_TOKEN_TYPES in request.all_data and
            token.get_type() in request.all_data[PolicyAction.DISABLED_TOKEN_TYPES]):
        context[AUTH_EVENT_TYPE_KEY] = AuthEventType.NO_USABLE_TOKEN
        _record_context_reason(context, AuthEventReason.TOKEN_TYPE_DISABLED, token.get_serial())
        raise PolicyError(_("The authentication method is not available."))

    # The registration has to answer the enroll_via_multichallenge challenge of a token that waits for it. An
    # enrollment started at /token/init is completed there. (attestation_object was read with the shape check above)
    answers_enrollment = False
    if attestation_object:
        enrollment_challenges = [challenge for challenge in
                                 get_challenges(serial=token.get_serial(), transaction_id=transaction_id)
                                 if challenge.is_valid()
                                 and challenge.get_data().get(PolicyAction.ENROLL_VIA_MULTICHALLENGE)]
        answers_enrollment = bool(token.get_type() == PasskeyTokenClass.get_class_type()
                                  and token.rollout_state == RolloutState.CLIENTWAIT and enrollment_challenges)

    # The registration completes the login of the user the enrollment was created for. As for the cancellation of the
    # enrollment and for the answer by serial, the token needs an owner in a user store. This is checked before the
    # authentication limits, as on the serial path.
    if answers_enrollment and not _user_in_user_store(user):
        log.warning(f"The registration for token {token.get_serial()} answers an enrollment, but the token has no "
                    f"owner that can be resolved in a user store.")
        context["details"]["message"] = "No user found for the token with the given credential ID!"
        context[AUTH_EVENT_TYPE_KEY] = AuthEventType.USER_UNKNOWN
        context[AUTH_EVENT_SERIALS_KEY] = [token.get_serial()]
        return  # Result remains False

    # Also for the answers of enrollment challenges, as check_user_pass does
    if not _check_time_limit(context, user, token.get_serial()):
        return  # Result remains False

    # Handle Enrollment vs Authentication
    if attestation_object:
        if not answers_enrollment:
            log.warning(f"Registration data for token {token.get_serial()} does not answer a pending enrollment.")
            context["details"]["message"] = _("Authentication failed.")
            # The transaction holds no enrollment challenge of this token
            context[AUTH_EVENT_TYPE_KEY] = AuthEventType.CHALLENGE_ANSWERED_FAIL
            context[AUTH_EVENT_SERIALS_KEY] = [token.get_serial()]
            _record_context_reason(context, AuthEventReason.CHALLENGE_UNKNOWN_TRANSACTION, token.get_serial())
            context["serial_list"].append(token.get_serial())
            return  # Result remains False

        # Enrollment
        context[AUTH_EVENT_TYPE_KEY] = AuthEventType.ENROLLMENT_FAIL
        context[AUTH_EVENT_SERIALS_KEY] = [token.get_serial()]
        request.all_data.update({"type": "passkey"})
        fido2_enroll(request, None)
        try:
            registration_details = token.update(request.all_data)
            # Double-check the enrollment was successful
            if token.rollout_state != RolloutState.ENROLLED:
                raise EnrollmentError(f"The registration data did not enroll the token {token.get_serial()}.")
            evm = registration_details.pop(PolicyAction.ENROLL_VIA_MULTICHALLENGE, None)

            # Check if offline data should be appended here already (policy)
            if evm and Match.user(g, scope=SCOPE.AUTH,
                                  action=PolicyAction.ENROLL_VIA_MULTICHALLENGE_PASSKEY_OFFLINE,
                                  user_object=user).any():
                __ = attach_token(token.get_serial(), "offline")
                offline_data = get_auth_items(serial=token.get_serial(), application="offline",
                                              user_agent=request.user_agent.string)
                if offline_data:
                    context["response_params"]["auth_items"] = offline_data

            context["result"] = True
        except Exception as ex:
            log.error(f"Error updating token: {ex}")
            context["result"] = False
    else:
        # Actual Authentication
        # The fido2_auth prepolicy already ran before the token (and therefore the user) could be
        # resolved from the credential_id, so any user/realm/resolver-scoped SCOPE.AUTH policy for
        # AllowedAuthenticatorDeviceTypes or EnforceUserHandle was evaluated without a user and only
        # matched unscoped policies. Re-run it now that request.User is set, mirroring fido2_enroll
        # above for the enrollment branch.
        fido2_auth(request, None)
        # The same applies to the authorization restrictions of WebAuthn tokens
        if token.get_type() == WebAuthnTokenClass.get_class_type():
            webauthntoken_request(request, None)
            webauthntoken_authz(request, None)

        last_auth_ok, last_auth_policies = check_last_auth_policy(g, token, user)
        if not last_auth_ok:
            log.debug(f"Last authentication policy check failed for token {token.get_serial()}.")
            context["details"]["message"] = _(
                "Last authentication policy check failed for token {serial}").format(
                serial=token.get_serial())
            context[AUTH_EVENT_TYPE_KEY] = AuthEventType.NOT_AUTHORIZED
            _record_context_reason(context, AuthEventReason.LAST_AUTH_TOO_OLD, policies=last_auth_policies)
            return

        token_state = check_token_state(token)
        if not token_state.usable:
            log.debug(f"Authentication attempted with unusable token {token.get_serial()}: "
                      f"{token_state.message}")
            context["details"]["message"] = token_state.message
            # Explicit audit for the unusable token
            g.audit_object.log({
                "info": log_used_user(user, token_state.message),
                "success": False,
                "authentication": AUTH_RESPONSE.REJECT,
                "serial": token.get_serial(),
                "token_type": context["details"].get("type")
            })
            # Owned-but-unusable token (disabled, expired, counters exceeded) -> NO_USABLE_TOKEN
            context[AUTH_EVENT_TYPE_KEY] = AuthEventType.NO_USABLE_TOKEN
            _record_context_reason(context, token_state.reason, token.get_serial())
            return

        try:
            fido_verification_result = verify_fido2_challenge(transaction_id, token, request.all_data)
        except (ResourceNotFoundError, AuthError) as error:
            # A challenge that fails to verify (wrong serial, expired) propagates as a failure; record it on the
            # context since check() logs it once in its finally. No first factor was checked on this path, so it is
            # a failed answer to a challenge, like for any other token.
            context[AUTH_EVENT_TYPE_KEY] = AuthEventType.CHALLENGE_ANSWERED_FAIL
            context[AUTH_EVENT_SERIALS_KEY] = [token.get_serial()]
            _record_context_reason(context, AuthEventReason.CHALLENGE_EXPIRED
                                   if isinstance(error, ChallengeExpiredError)
                                   else AuthEventReason.CHALLENGE_UNKNOWN_TRANSACTION, token.get_serial())
            context["serial_list"].append(token.get_serial())
            raise
        except PolicyError:
            # An authorization policy does not allow this authenticator. The refusal counts as a failed login.
            g.audit_object.log({"authentication": AUTH_RESPONSE.REJECT, "serial": token.get_serial(),
                                "token_type": token.get_type()})
            context[AUTH_EVENT_TYPE_KEY] = AuthEventType.NOT_AUTHORIZED
            context[AUTH_EVENT_SERIALS_KEY] = [token.get_serial()]
            raise
        context["result"] = fido_verification_result.success > 0
        if context["result"]:
            # This path never reaches check_token_list, so the authentication is counted here, as it is
            # for every other token type.
            record_fido2_login_success(token)

    # Success Handling
    if context["result"]:
        context["token_verified"] = True
        context["details"].update({
            "username": user.login,
            "message": _("Found matching challenge"),
            "serial": token.get_serial()
        })
        context["serial_list"].append(token.get_serial())

        # FIDO2/passkey authentication does not pass through check_token_list,
        # so the reset_all_user_tokens policy is applied here explicitly. This
        # must only happen for actual authentication, not for enrollment via
        # multichallenge (attestation_object present), which also ends up here.
        if not attestation_object and reset_all_user_tokens_active(g, user):
            reset_token_failcounters(get_tokens(user=user))
    else:
        context["details"]["message"] = _("Authentication failed.")

    if context["result"]:
        context[AUTH_EVENT_TYPE_KEY] = AuthEventType.LOGIN_SUCCESS
    elif not attestation_object:
        context[AUTH_EVENT_TYPE_KEY] = AuthEventType.CHALLENGE_ANSWERED_FAIL
        context[AUTH_EVENT_SERIALS_KEY] = [token.get_serial()]
        # The token names a more exact reason, for example a missing user verification
        reason = token.auth_details.get(AUTH_EVENT_REASON_KEY) or AuthEventReason.CHALLENGE_WRONG_RESPONSE
        _record_context_reason(context, reason, token.get_serial())


def _check_time_limit(context: dict, user: User, serial: str) -> bool:
    """
    Check the auth_max_fail and auth_max_success policies of the user, which check_user_pass applies to an
    authentication with a user, and record a refusal in the context.

    :param context: The context of the authentication request
    :param user: The user who authenticates
    :param serial: The serial of the token the request authenticates with
    :return: True if the user may authenticate
    """
    time_limit = check_auth_time_limit(user)
    if not time_limit.allowed:
        context["details"].update(time_limit.reply_dict)
        context[AUTH_EVENT_TYPE_KEY] = AuthEventType.NOT_AUTHORIZED
        context[AUTH_EVENT_SERIALS_KEY] = [serial]
        _record_context_reason(context, time_limit.reason)
    return time_limit.allowed


def _require_otponly_session(serial: str) -> None:
    """
    ``otponly`` skips the PIN check, so only a logged-in administrator or the owner of the token can use it. The
    request carries the session token of the login in the ``PI-Authorization`` header. An administrator needs the
    admin right ``tokenlist`` for the owner or for a realm of the token, matched as for the other actions on a token.

    :param serial: The serial of the token that the request checks
    :raises PolicyError: if the request has no session that may check the token without the PIN
    """
    refusal = PolicyError(_("The parameter otponly requires the session of an administrator who may list the token, "
                            "or of the owner of the token."))
    try:
        session = verify_auth_token(get_auth_token_from_request(), required_role=[ROLE.ADMIN, ROLE.USER])
    except AuthError as error:
        log.warning(f"Refused otponly for the token {serial}, because the request has no valid session: {error!s}")
        raise refusal
    role = session.get("role")
    username = session.get("username")
    realm = session.get("realm")
    if role == ROLE.ADMIN:
        admin_attributes = UserAttributes(role=ROLE.ADMIN, adminuser=username, adminrealm=realm)
        allowed = check_token_action_allowed(g, PolicyAction.TOKENLIST, serial, admin_attributes)
    else:
        token_owner = get_token_user_attributes(serial).user
        allowed = user_is_owner(User(login=username, realm=realm), token_owner)
    if not allowed:
        log.warning(f"Refused otponly for the token {serial}, because the {role} {username} in the realm "
                    f"'{realm}' may not check it.")
        raise refusal


def _answers_enrollment_challenge(token: TokenClass | None) -> bool:
    """
    Whether the request answers a challenge of an enrollment via multichallenge of the token.

    :param token: The token that the request names, or None
    :return: True if the transaction of the request holds an enrollment challenge of the token
    """
    transaction_id = get_optional_one_of(request.all_data, ["transaction_id", "state"])
    if not token or not transaction_id:
        return False
    # The challenges are looked up with the serial of the token, as the token layer does: a database can find the
    # token for a serial in other letter case, while the challenge cache compares the serial exactly.
    return any(challenge.get_data().get(PolicyAction.ENROLL_VIA_MULTICHALLENGE)
               for challenge in get_challenges(serial=token.get_serial(), transaction_id=transaction_id))


def _handle_serial_auth(context: dict, serial: str):
    """
    Handles authentication with serial provided
    """
    user = context["user"]
    password = get_optional(request.all_data, "pass")
    otp_only = get_optional(request.all_data, "otponly")
    if otp_only:
        _require_otponly_session(serial)

    # Validate ownership if user is present
    owned_tokens = []
    if user:
        try:
            owned_tokens = get_tokens(user=user, serial=serial)
            # The count also finds a token of the user whose type has no token class, which the list leaves out
            if not owned_tokens and not get_tokens(user=user, serial=serial, count=True):
                raise ParameterError(_("Given serial does not belong to given user!"))
        except ResourceNotFoundError:
            raise ParameterError(_("Given serial does not belong to given user!"))

    # The attempt is matched with the serial as the token stores it, and the log entries and the audit entry name
    # this serial. A database can find the token for a serial in other letter case.
    # One serial names at most one token, so the token of the ownership query is the token of the serial. A serial
    # with commas names a list of tokens, and the token of the user is not always the only one in the list.
    if owned_tokens and "," not in serial:
        token = owned_tokens[0]
    else:
        token = get_one_token(serial=serial, silent_fail=True)
    token_serial = token.get_serial() if token else serial

    # Resolve the token owner so the auth log, audit log and per-user policies see the authenticating user even
    # when the request only carries a serial.
    if not user or not user.exist():
        if token and token.user:
            user = token.user
            request.User = user
            context["user"] = user
            context["options"]["user"] = user
            rerun_user_dependent_prepolicies(request, context["options"])
            # Not one of the shared pre-policies, since /auth disables the push wait
            pushtoken_validate(request, None)
            context["options"][PushAction.WAIT] = request.all_data[PushAction.WAIT]

    # The answer to an enrollment challenge completes the login of the user the enrollment was created for. As for
    # the cancellation of the enrollment, the token needs an owner in a user store.
    if _answers_enrollment_challenge(token):
        # The request answers a challenge of this token, so a refused answer is still a step of the attempt of that
        # challenge, as on the passkey path.
        confirm_attempt_for_serials([token_serial])
        if not _user_in_user_store(user):
            log.warning(f"The token {token_serial} answers an enrollment challenge, but has no owner that can be "
                        f"resolved in a user store.")
            context["details"]["message"] = _("No user found for the token.")
            context[AUTH_EVENT_TYPE_KEY] = AuthEventType.USER_UNKNOWN
            context[AUTH_EVENT_SERIALS_KEY] = [token_serial]
            return  # Result remains False

    if user and user.exist():
        # A refused answer is still a step of the attempt of the challenge it answers, as in the token layer
        confirm_attempt_for_serials([token_serial])
        if not _check_time_limit(context, user, token_serial):
            return  # Result remains False

    # Perform Check
    if not otp_only:
        success, details = check_serial_pass(serial, password, options=context["options"])
        context[AUTH_EVENT_TYPE_KEY] = details.pop(AUTH_EVENT_TYPE_KEY, None)
        context[AUTH_EVENT_REASON_KEY], context[AUTH_EVENT_REASON_DETAIL_KEY] = pop_auth_event_reason(details)
        context[AUTH_EVENT_SERIALS_KEY] = pop_auth_event_serials(details)
        context[LOG_TRANSACTION_ID_KEY] = details.pop(LOG_TRANSACTION_ID_KEY, None)
    else:
        success, details = check_otp(serial, password)
        # otponly verifies only the token (no PIN/password as first factor): a wrong value is a token-only failure. A
        # token that can not be used is classified by check_otp.
        context[AUTH_EVENT_TYPE_KEY] = details.pop(AUTH_EVENT_TYPE_KEY, None) or (
            AuthEventType.LOGIN_SUCCESS if success else AuthEventType.TOKEN_ONLY_FAIL)
        context[AUTH_EVENT_REASON_KEY], context[AUTH_EVENT_REASON_DETAIL_KEY] = pop_auth_event_reason(details)
        # The one token the request named and check_otp verified. Recorded here because check_otp reports back only
        # a message, so without this the rows would name no token although the request named exactly one. The audit
        # entry is logged directly, since serial_list would also update the last authentication on success.
        context[AUTH_EVENT_SERIALS_KEY] = [token_serial]
        g.audit_object.log({"serial": token_serial})
    context[LOG_AUTORESYNC_KEY] = details.pop(LOG_AUTORESYNC_KEY, None)

    context["result"] = success
    context["token_verified"] = success
    context["details"] = details

    if "serial" in details:
        context["serial_list"].append(details["serial"])


def _handle_standard_auth(context: dict):
    """
    Handles username+otp/password authentication, or container challenges.
    """
    transaction_id = request.all_data.get("transaction_id")
    container_result = check_container_challenge(transaction_id, context["user"])

    success = container_result.get("success", False)
    details = container_result.get("details", {})
    context["is_container_challenge"] = success

    if not success:
        # Fallback to standard user check
        token_type = get_optional(request.all_data, "type")
        context["options"]["token_type"] = token_type

        try:
            success, details = check_user_pass(context["user"], get_optional(request.all_data, "pass"),
                                               options=context["options"])
        except (UserError, AuthError):
            # The auth_user_does_not_exist policy decorator rejects an unknown user before check_user_pass can
            # classify it, so classify it here; check() logs it once in its finally.
            if not context["user"] or not context["user"].exist():
                context[AUTH_EVENT_TYPE_KEY] = AuthEventType.USER_UNKNOWN
            raise

    # The token layer classifies every request it decides. A policy that accepts a login without a token (passOnNoToken,
    # passOnNoUser, passthru, the authentication cache) leaves it unclassified.
    context["token_verified"] = success and (context["is_container_challenge"] or AUTH_EVENT_TYPE_KEY in details)
    if AUTH_EVENT_TYPE_KEY not in details:
        # An absent key means nothing classified this request; a token suppressing its own terminal event (push_wait
        # timeout) leaves it present but None, which must survive so nothing overwrites the logged CHALLENGE_TRIGGERED.
        if success:
            # A successful container challenge or a policy decorator (passthru, passonnouser, authcache,
            # accept-no-token) can accept a login the token layer never classified, defaulting to LOGIN_SUCCESS.
            details[AUTH_EVENT_TYPE_KEY] = AuthEventType.LOGIN_SUCCESS
        else:
            details[AUTH_EVENT_TYPE_KEY] = AuthEventType.UNKNOWN_FAIL_REASON

    context["result"] = success
    context["details"] = details

    event_type = details.pop(AUTH_EVENT_TYPE_KEY, None)
    context[AUTH_EVENT_TYPE_KEY] = event_type
    # Why it came out that way, classified by the token layer alongside the event itself.
    context[AUTH_EVENT_REASON_KEY], context[AUTH_EVENT_REASON_DETAIL_KEY] = pop_auth_event_reason(details)
    # The tokens a failure was made against, which the response names at most one of (see AUTH_EVENT_SERIALS_KEY).
    context[AUTH_EVENT_SERIALS_KEY] = pop_auth_event_serials(details)
    # Log-only transaction_id (push_wait): correlate the terminal row without exposing it in the response.
    context[LOG_TRANSACTION_ID_KEY] = details.pop(LOG_TRANSACTION_ID_KEY, None)
    context[LOG_AUTORESYNC_KEY] = details.pop(LOG_AUTORESYNC_KEY, None)

    # Extract serials for logging
    if 'multi_challenge' in details:
        context["serial_list"].extend([c["serial"] for c in details["multi_challenge"]])
    elif "serial" in details:
        context["serial_list"].append(details["serial"])
    elif transaction_id:
        # A response that does not match the challenges of more than one token names no
        # token at all, since there is no single token the response could be attributed
        # to. Take the tokens that were challenged from the transaction instead, so that
        # the failed attempt is logged against the tokens it was made against.
        challenged_serials = _challenged_token_serials(transaction_id, context["user"])
        context["serial_list"].extend(challenged_serials)
        if challenged_serials:
            # The event handlers take the token of the event from the audit entry. The
            # response is attributed to none of these tokens, so a handler does not act on
            # them either.
            g.audit_serial_unattributed = True


def _challenged_token_serials(transaction_id: str, user: User) -> list[str]:
    """
    Return the serials of the tokens of the given user that were challenged in the given
    transaction.

    Only tokens of that user are returned: a request can name the transaction id of
    somebody else, and the audit entry of this request must not name their tokens.
    Challenges of a container carry the container serial instead of a token serial and are
    left out, because the audit log keeps the two in separate columns.

    :param transaction_id: the transaction id of the challenges
    :param user: the user the request authenticates
    :return: a sorted list of unique token serials
    """
    if not user or not user.login:
        return []
    try:
        challenged = {challenge.serial for challenge in get_challenges(transaction_id=transaction_id)
                      if challenge.get_data().get("type", "token") != "container"}
        if not challenged:
            return []
        owned = {token.get_serial() for token in get_tokens(user=user)}
    except Exception as exx:  # noqa: BLE001 - naming the tokens must not fail the request
        # The authentication result is already decided at this point, only the audit entry
        # is still being filled in. A challenge or token store that can not be read must
        # therefore cost the entry its serials, never turn the response into an error.
        log.debug(f"Could not read the challenged tokens of {user!r} for the audit log: {exx!r}")
        return []
    return sorted(challenged & owned)


def _finalize_auth_response(context):
    """
    Handles final state updates (last_auth), audit logging, and response construction.
    """
    user = context["user"]
    details = context["details"]
    success = context["result"]

    # Update Last Authentication
    # FIDO2 tokens update this internally during verify, so we skip them here mostly,
    # but check if we have serials from standard flows.
    if success:
        for serial in context["serial_list"]:
            if not context["is_container_challenge"]:
                try:
                    container = find_container_for_token(serial)
                    if container:
                        container.update_last_authentication()
                except Exception as e:
                    log.debug(f"Could not find container for token {serial}: {e}")

            # Client Mode Per User Policy: an opt-in, the last used token type is only stored when the policy is set
            if Match.user(g, scope=SCOPE.AUTH, action=PolicyAction.CLIENT_MODE_PER_USER,
                          user_object=user).enforced():
                token = get_one_token(serial=serial, silent_fail=True)
                if token:
                    user_agent = get_useragent_name(request)
                    if user.exist():
                        # Read-modify-write on a per-user dict. Concurrent auths from
                        # different user-agents can race here and lose one update.
                        # Accepted: the value is a UX hint (preferred client mode) —
                        # at worst the user sees their second-most-recent choice.
                        last_used = dict(user.internal_attributes.get(
                            InternalUserAttributes.LAST_USED_TOKEN) or {})
                        last_used[user_agent] = token.get_tokentype()
                        user.set_internal_attribute(InternalUserAttributes.LAST_USED_TOKEN, last_used)

    # Audit Logging
    # Ensure user is logged even if we switched users (e.g. FIDO2)
    g.audit_object.log({"user": user.login, "resolver": user.resolver, "realm": user.realm})

    serials_str = ",".join(context["serial_list"])

    if success:
        # The issue_remembered_device postpolicy issues the remembered device the client may have asked for, once all
        # other postpolicies have accepted this authentication.
        g.remembered_device_request = RememberedDeviceRequest(user, context["token_verified"])

    ret = send_result(context["result"], rid=2, details=details, **context["response_params"])

    audit_entry = {
        "info": log_used_user(user, details.get("message")),
        "success": success,
        "authentication": ret.json.get("result", {}).get("authentication", "")
    }
    # Keep the token a handler logged on its own. A request that is rejected before any
    # token is used (e.g. a disabled token, which is not part of the serial list) names
    # its token there, and the empty serial list must not overwrite it.
    if serials_str:
        audit_entry["serial"] = serials_str
    if details.get("type"):
        audit_entry["token_type"] = details.get("type")
    g.audit_object.log(audit_entry)
    add_autoresync_to_audit(context[LOG_AUTORESYNC_KEY])

    return ret


def _log_authentication_event(context):
    """
    Stage the single authentication-log row for this /validate/check request.

    Called from check()'s finally, so it runs exactly once whether the request succeeded or a handler raised. The
    classified outcome is read from the explicit *context* dict (no framework global), and log_authentication is a
    no-op if nothing classified the request. The row itself is written at request teardown, so a post-policy that
    runs after this - enroll_via_multichallenge, is_authorized - can still correct the staged event.
    """
    request_txn = request.all_data.get("transaction_id") or request.all_data.get("state")
    # The log-only transaction id (push_wait success) stands in for the challenge transaction id, which the
    # response never carries.
    details_txn = context["details"].get("transaction_id") or context.get(LOG_TRANSACTION_ID_KEY)
    # The newly-created challenge's transaction id is preferred over the answered challenge's; both share the same
    # attempt_id, so the answered challenge remains correlated regardless.
    logged_txn = details_txn or request_txn
    log_authentication(
        context[AUTH_EVENT_TYPE_KEY],
        request,
        user=context["user"],
        # The tokens the failure was made against where the token layer named any, else what the response named.
        # Only this row gets them: ``serial_list`` also feeds the audit entry, whose serial integrations parse.
        serial=",".join(context[AUTH_EVENT_SERIALS_KEY] or context["serial_list"]) or None,
        transaction_id=logged_txn,
        reasons=context.get(AUTH_EVENT_REASON_KEY),
        reason_detail=context.get(AUTH_EVENT_REASON_DETAIL_KEY),
    )


# Why a presented cookie is dead, as the audit info and the log say it
_MISS_INFO = {
    MissReason.MALFORMED: "the cookie is malformed",
    MissReason.UNKNOWN: "the cookie matches no remembered device of the user on this client",
    MissReason.EXPIRED: "the remembered device expired and is removed",
    MissReason.IDLE: "the remembered device was not used within the remember_device_idle_timeout and is removed",
}


def _recognition_refusal(user: User, idle_timeout_conflict: str | None) -> str | None:
    """
    Why a live remembered device of *user* is not recognised, as the audit info, or ``None``. The
    ``remember_device_idle_timeout`` policies of the same priority can set different values, which
    *idle_timeout_conflict* describes. Otherwise a login of the user would be refused as well: by a time limit (see
    :func:`_time_limit_refusal`), or because none of the user's tokens can be used for it (see
    :func:`_token_refusal`). The time limits come first, as a login checks them before its tokens.
    """
    if idle_timeout_conflict:
        log.warning(f"Remembered device of user {user.login!r} in realm {user.realm!r} is not recognised: "
                    f"{idle_timeout_conflict}. The device is kept and can be recognised again once the policies "
                    f"agree.")
        return f"device not recognised: {idle_timeout_conflict}"
    return _time_limit_refusal(user) or _token_refusal(user)


def _time_limit_refusal(user: User) -> str | None:
    """
    Why a remembered device of *user* is not recognised because ``auth_max_fail`` or ``auth_max_success`` refuses a
    login of the user, as the audit info, or ``None`` if both allow a login. A recognition is not an authentication,
    so it counts toward neither limit.

    These are the checks of :func:`~privacyidea.lib.policies.helper.check_auth_time_limit` in the same order, one by
    one, so that the audit info names the action that refuses.
    """
    user_search_dict = {"user": user.login, "realm": user.realm}
    for action, check_time_limit in ((PolicyAction.AUTHMAXFAIL, check_max_auth_fail),
                                     (PolicyAction.AUTHMAXSUCCESS, check_max_auth_success)):
        try:
            allowed, reply_dict = check_time_limit(user, user_search_dict)
        except PolicyError as exc:
            # Policies of the same priority that set different values, which refuse a login as well
            conflict = name_conflicting_action(action, exc).get_description()
            log.warning(f"Remembered device of user {user.login!r} in realm {user.realm!r} is not recognised: "
                        f"{conflict}. The device is kept and can be recognised again once the policies agree.")
            return f"device not recognised: {conflict}"
        if not allowed:
            message = reply_dict["message"]
            log.info(f"Remembered device of user {user.login!r} in realm {user.realm!r} is not recognised: {action}: "
                     f"{message} The device is kept and can be recognised again once the time limit allows a "
                     f"login.")
            return f"device not recognised: {action}: {message}"
    return None


def _token_refusal(user: User) -> str | None:
    """
    Why a remembered device of *user* is not recognised because of the user's tokens, as the audit info, or ``None``
    if a login could use one of them. A token has to pass the checks a login applies to it (see
    :func:`~privacyidea.lib.remembered_device.token_usability`) and the token restrictions of the policies (see
    :func:`_policies_refusing_tokens`).
    """
    usability = token_usability(user)
    if not usability.usable:
        if usability.unusable:
            # By serial, as the database returns the tokens in no fixed order
            refusal = "the user has no usable token: " + ", ".join(f"{serial} ({reason})" for serial, reason
                                                                   in sorted(usability.unusable.items()))
        else:
            refusal = "the user has no token"
        log.info(f"Remembered device of user {user.login!r} in realm {user.realm!r} is not recognised: {refusal}. "
                 f"The device is kept and can be recognised again once a token of the user is usable.")
        return f"device not recognised: {refusal}"
    try:
        refusing_policies = _policies_refusing_tokens(user, usability.usable)
    except PolicyError as exc:
        # last_auth policies of the same priority that set different values, which refuse a login as well
        log.warning(f"Remembered device of user {user.login!r} in realm {user.realm!r} is not recognised: "
                    f"{exc.get_description()}. The device is kept and can be recognised again once the policies "
                    f"agree.")
        return f"device not recognised: {exc.get_description()}"
    if refusing_policies:
        policy_names = ", ".join(refusing_policies)
        log.warning(f"Remembered device of user {user.login!r} in realm {user.realm!r} is not recognised: the "
                    f"policies {policy_names} allow none of the user's tokens for a login (disabled_token_types, "
                    f"tokentype, serial, tokeninfo or last_auth). The device is kept and can be recognised again "
                    f"once a policy allows a token of the user.")
        return f"device not recognised: the policies {policy_names} allow none of the user's tokens"
    return None


def _policies_refusing_tokens(user: User, tokens: list[TokenClass]) -> list[str]:
    """
    The names of the policies whose token restrictions leave none of *tokens* usable for a login of *user*, or an
    empty list if a login could use one of them. These are the restrictions a login applies to the token it is made
    with, matched as a login matches them: the auth policy ``disabled_token_types`` and the authz policies
    ``tokentype``, ``serial``, ``tokeninfo`` and ``last_auth``. A recognition has no such token, so it needs one of the
    user's tokens to pass them all. A recognition does not update the ``last_auth`` of a token, so ``last_auth`` ends
    the recognition of a device once the last login with each of the user's tokens is too long ago.

    :param user: the user the device is bound to
    :param tokens: the usable tokens of the user, at least one
    :raises PolicyError: if ``last_auth`` policies of the same priority set different values
    """
    disabled_types = Match.user(g, scope=SCOPE.AUTH, action=PolicyAction.DISABLED_TOKEN_TYPES,
                                user_object=user).action_values(unique=False)
    allowed_types = Match.user(g, scope=SCOPE.AUTHZ, action=PolicyAction.TOKENTYPE,
                               user_object=user).action_values(unique=False)
    allowed_serials = Match.action_only(g, scope=SCOPE.AUTHZ, action=PolicyAction.SERIAL).action_values(unique=False)
    tokeninfo_policy = Match.action_only(g, scope=SCOPE.AUTHZ, action=PolicyAction.TOKENINFO).action_values(
        unique=False, allow_white_space_in_action=True)
    try:
        last_auth = Match.user(g, scope=SCOPE.AUTHZ, action=PolicyAction.LASTAUTH,
                               user_object=user).action_values(unique=True, write_to_audit_log=False)
    except PolicyError as exc:
        raise name_conflicting_action(PolicyAction.LASTAUTH, exc) from exc
    refusing = set()
    for token in tokens:
        if token.type in disabled_types:
            refusing.update(disabled_types[token.type])
        elif allowed_types and token.type not in allowed_types:
            refusing.update(name for names in allowed_types.values() for name in names)
        elif not serial_allowed(token.get_serial(), allowed_serials):
            refusing.update(name for names in allowed_serials.values() for name in names)
        elif tokeninfo_mismatch(token, tokeninfo_policy):
            refusing.update(name for names in tokeninfo_policy.values() for name in names)
        elif last_auth and not token.check_last_auth_newer(next(iter(last_auth))):
            refusing.update(next(iter(last_auth.values())))
        else:
            return []
    return sorted(refusing)


@validate_blueprint.route('/capabilities', methods=['GET'])
def get_capabilities():
    """
    Discovery endpoint for API clients.

    Requires an identified API client (the ``X-API-Key`` header, resolved into
    ``g.client_id`` by the API-key middleware). Returns the capabilities this
    server offers to the client.

    .. important::

       This is **client-level** discovery only. ``remember_device: true`` means
       a ``remember_device`` policy exists for this server; it is **not** a
       per-user guarantee. A ``remember_device`` policy scoped to specific
       users/realms still gates the feature per user at issuance
       (``/validate/check``) and
       recognition (``/validate/remember_device``). The request has no user,
       token or container. If a condition of a ``remember_device`` policy
       raises an error because of this missing data, the endpoint skips the
       conditions on user, token and container in every ``remember_device``
       policy. Then only the conditions on the data of the request decide.
       Issuance and recognition check the skipped conditions. A client should
       treat ``true`` as "worth attempting" and rely on those endpoints for
       the authoritative per-user answer.

    :status 200: capabilities in ``result.value``.
    :status 401: no API client is identified.

    **Example response**:

    .. sourcecode:: http

       HTTP/1.1 200 OK
       Content-Type: application/json

       {
         "id": 1,
         "jsonrpc": "2.0",
         "result": {
           "status": true,
           "value": {"capabilities": {"remember_device": true}}
         },
         "version": "privacyIDEA unknown"
       }
    """
    if g.get("client_id") is None:
        raise AuthError(_("Authentication failure. A valid API key is required."),
                        id=Error.AUTHENTICATE_AUTH_HEADER)
    # Whether "remember device" is offered depends on whether a remember_device
    # policy (SCOPE.AUTH) exists at all - this is a client-level "is it worth
    # attempting" answer, not the per-user decision made at issuance/recognition.
    try:
        remember_device = Match.generic(g, scope=SCOPE.AUTH, action=PolicyAction.REMEMBER_DEVICE).any()
    except PolicyError:
        # A condition raised for missing data. This request has no user, no token and no container. Issuance and
        # recognition check the conditions on them, so this check skips them in every remember_device policy, also
        # in the policies that did not raise. Only the conditions on the data of this request decide.
        sections_of_the_request = [ConditionSection.HTTP_REQUEST_HEADER, ConditionSection.HTTP_ENVIRONMENT,
                                   ConditionSection.REQUEST_DATA]
        remember_device = Match.generic(g, scope=SCOPE.AUTH, action=PolicyAction.REMEMBER_DEVICE,
                                        extended_condition_check=sections_of_the_request).any()
    # A successful discovery is a success in the audit log; validate's
    # before_request seeds success=False, so record it explicitly.
    g.audit_object.log({"success": True})
    return send_result({"capabilities": {"remember_device": remember_device}})


@validate_blueprint.route('/remember_device', methods=['POST'])
@prepolicy(set_realm, request=request)
@prepolicy(mangle, request=request)
def check_remember_device():
    """
    Recognition endpoint for the persistent "remember device" cookie.

    Answers a single question - *is this device remembered for this user and
    client?* - and rotates the cookie on a hit. It is deliberately **not** an
    authentication: it verifies no credential, triggers no challenge (no push,
    no SMS) and does not feed the authentication accounting. A recognised device
    lets the calling client skip the second factor; enforcing a first factor
    beforehand is the client's responsibility.

    Requires an identified API client (``X-API-Key`` -> ``g.client_id``) and the
    ``user``/``realm`` the cookie was issued for. The ``setrealm`` and ``mangle``
    policies rewrite them as on ``/validate/check``. The cookie is bound to that
    exact user and client, so it can never be replayed for another account or a
    different client. A stale counter is treated as theft: the whole series is
    invalidated and the cookie cleared. Recognition is only offered when the
    ``remember_device`` policy allows it (the same gate ``/validate/capabilities``
    reports); otherwise the answer is always ``false`` and a presented cookie is
    left untouched. A device that was not recognised for the
    ``remember_device_idle_timeout`` is removed and its cookie cleared. A live
    device is also not recognised while ``auth_max_fail`` or ``auth_max_success``
    refuses a login of the user, which a recognition does not count toward, or
    while none of the user's tokens could be used for a login: every token is
    disabled, revoked, has a counter exceeded, is outside its validity period, not
    yet enrolled or of a type that cannot verify a login, or is excluded by the
    ``disabled_token_types``, ``tokentype``, ``serial``, ``tokeninfo`` or
    ``last_auth`` policies. The cookie is then left untouched, so the device can
    be recognised again once a login is possible. The same holds while
    ``remember_device_idle_timeout`` policies of the same priority set different
    values. A refusal is no recognition, so the device still expires and becomes
    idle meanwhile. These checks come after the cookie is looked up, so a theft, a dead
    cookie or an idle device is handled whatever the user's tokens are. While the
    idle timeout policies conflict, the cookie is looked up without an idle timeout.

    Conditional access refuses recognition for a locked user, a blocked source IP
    or a policy whose *deny* action decides this request, answering ``false``
    without touching the presented cookie - the same body a device that is simply
    not remembered gets, unless an administrator configured a message to show.
    The headers still differ: a dead cookie is cleared on a miss and left alone on
    a refusal, so a caller holding a valid API key can tell the two apart by that.
    Accepted: clearing it on a refusal would cost the user their device on every
    temporary lock, and a caller with a key learns the same from
    ``/validate/check``.

    Issuing a cookie stays on ``/validate/check`` (``request_persistent_cookie=1``).

    :reqheader X-API-Key: the API client's key
    :reqheader Cookie: ``pi_remember_device=<series>:<counter>``
    :formparam user: the username the cookie was issued for
    :formparam realm: the user's realm
    :status 200: ``result.value`` is ``true`` when the device is recognised,
        ``false`` otherwise (a miss is a normal answer, not an error, and so is a
        recognition conditional access refused).
    :status 401: no API client is identified.
    """
    if g.get("client_id") is None:
        raise AuthError(_("Authentication failure. A valid API key is required."),
                        id=Error.AUTHENTICATE_AUTH_HEADER)

    user = request.User
    # Recognition is what lets the calling client skip the second factor, so it is gated like an authentication:
    # a lock or block that did not reach here would leave the one path that skips MFA the one path conditional
    # access does not guard. Two orderings matter. It runs *after* the API-key requirement above, so that an
    # unidentified caller cannot write a rejection - and the authentication-log row classifying it - for any
    # username it cares to post; this is the only /validate endpoint that can insist on that. And it runs *before*
    # the cookie is read, as every other gate runs before the credentials it refuses: a refused request consumes
    # and rotates nothing, so a stolen cookie replayed while the lock is in force is neither usable nor spent, and
    # is detected on the first presentation after the lock lifts. A refusal is audited as every conditional-access
    # rejection is, success false and authentication REJECT, which is the one answer here that belongs in the
    # authentication accounting the rest of this endpoint stays out of: a hit is not a successful authentication and
    # a miss is not a failed one, but a refusal is a request that was turned away.
    rejection = conditional_access_precheck(user, shape=REMEMBER_DEVICE_REJECTION)
    if rejection is not None:
        return rejection

    recognised = False
    cookie_action = None

    # Only evaluate the remember_device policy (which also writes a policy-match
    # audit entry) once we know there is actually a cookie and a bindable user to
    # recognise, so a cookie-less poll does not pay for a discarded evaluation.
    # Resolving the user to a stable identity (resolver, user_id, realm) is itself
    # the existence check: a deleted/removed account no longer resolves, so
    # user_identity returns None and its remembered devices stop being
    # recognised - i.e. deleting the account revokes them.
    presented = request.cookies.get(PERSISTENT_COOKIE_NAME)
    identity = user_identity(user)

    if not presented:
        info = "device not recognised: no cookie presented"
    elif not identity:
        info = "device not recognised: the user does not resolve"
    elif not Match.user(g, scope=SCOPE.AUTH, action=PolicyAction.REMEMBER_DEVICE, user_object=user).any():
        info = "device not recognised: no remember_device policy applies to the user"
    else:
        idle_timeout_conflict = None
        try:
            idle_timeout = get_remember_device_duration(g, user, PolicyAction.REMEMBER_DEVICE_IDLE_TIMEOUT)
        except PolicyError as exc:
            # Policies of the same priority that set different idle timeouts. The cookie is still looked up, without
            # an idle timeout, so a replayed or a dead cookie is handled as always. A live device is then refused.
            idle_timeout = None
            idle_timeout_conflict = exc.get_description()
        result = consume_remember_device_cookie(presented, g.client_id, identity, g.get("client_ip"), idle_timeout,
                                                check_refusal=lambda: _recognition_refusal(user, idle_timeout_conflict))
        if result.status == RememberStatus.RECOGNIZED:
            recognised = True
            cookie_action = CookieAction("set", result.cookie_value, result.expires_at)
            info = "remembered device recognised"
        elif result.status == RememberStatus.REFUSED:
            # The idle timeout policies conflict, or a full login would fail as well, and the device stands in for
            # the second factor: a time limit refuses the login, or the user has no token left to present one with.
            # The cookie is neither consumed nor cleared, so the device can be recognised again later, like after a
            # refusal by conditional access.
            info = result.refusal
        elif result.status == RememberStatus.GRACE:
            # Tolerated concurrent/duplicate request: recognised, but do not
            # rotate (the client keeps the cookie it already has).
            recognised = True
            info = "remembered device recognised again within the grace window, cookie not rotated"
        elif result.status == RememberStatus.FOREIGN:
            # The cookie is live but belongs to a different user on this same
            # client (a shared browser). Not recognised, but leave the cookie
            # alone - clearing it would wipe the rightful user's remembered device
            # off the shared browser just because someone else logged in.
            info = "device not recognised: the cookie belongs to another user of this client"
        elif result.status == RememberStatus.THEFT:
            # consume_remember_device_cookie has already invalidated the stolen series. Record the detection
            # first - in action_detail (which the error path does not overwrite) and as a DEVICE_TOKEN_REUSED
            # authentication event, so conditional access can lock the account, block the source IP or notify as
            # configured - and only then escalate. The order matters: handle_device_theft commits, so a lock wait
            # or deadlock on its bulk delete would otherwise raise out of the view with the stolen series already
            # gone and the incident recorded nowhere. What the escalation does, and why it reaches beyond the one
            # replayed series, is handle_device_theft's to state.
            log.warning(f"Remembered device of user {user.login!r} in realm {user.realm!r} on API client "
                        f"{g.client_id!r} is not recognised: cookie reuse detected. The device is deleted, and all "
                        f"other remembered devices of the user are revoked next.")
            g.audit_object.add_to_log({"action_detail": "persistent cookie reuse detected"},
                                      add_with_comma=True)
            log_authentication(AuthEventType.DEVICE_TOKEN_REUSED, request, user=user,
                               other_info={"client_id": g.get("client_id")})
            revoked = handle_device_theft(identity)
            cookie_action = CookieAction("clear")
            info = (f"device not recognised: cookie reuse detected, the device is deleted and the other "
                    f"remembered devices of the user are revoked ({revoked})")
        else:  # miss: the cookie is dead - clear it
            cookie_action = CookieAction("clear")
            miss = _MISS_INFO[result.miss]
            log.info(f"Remembered device of user {user.login!r} in realm {user.realm!r} on API client "
                     f"{g.client_id!r} is not recognised: {miss}. The cookie is cleared.")
            info = f"device not recognised: {miss}, the cookie is cleared"

    # A recognition is its own audit action ("POST /validate/remember_device") and
    # is intentionally not marked as an authentication (no ACCEPT/REJECT), so it
    # never counts towards the auth success/failure accounting.
    g.audit_object.log({
        "user": user.login, "resolver": user.resolver, "realm": user.realm,
        "success": recognised,
        "info": info,
    })

    # Default rid (1) so send_result does not stamp result.authentication
    # (ACCEPT/REJECT): recognition is not an authentication - the answer is
    # result.value / detail.remembered_device, and the audit records no ACCEPT/REJECT.
    ret = send_result(recognised, details={"remembered_device": recognised})
    apply_cookie_action(ret, cookie_action)
    return ret


@validate_blueprint.route('/triggerchallenge', methods=['POST', 'GET'])
@admin_required
@postpolicy(is_authorized, request=request)
@postpolicy(mangle_challenge_response, request=request)
@postpolicy(preferred_client_mode, request=request)
@add_serial_from_response_to_g
# First decorator to act on the request; see conditional_access_gate for why it sits exactly here.
@conditional_access_gate(partial(get_request_identity, request), shape=TRIGGER_CHALLENGE_REJECTION)
@check_user_serial_or_cred_id_in_request(request)
@prepolicy(check_application_tokentype, request=request)
@prepolicy(increase_failcounter_on_challenge, request=request)
@prepolicy(disabled_token_types, request=request)
@prepolicy(check_base_action, request, action=PolicyAction.TRIGGERCHALLENGE)
@prepolicy(webauthntoken_request, request=request)
@prepolicy(load_challenge_text, request=request)
@prepolicy(fido2_auth, request=request)
@event("validate_triggerchallenge", request, g)
def trigger_challenge():
    """
    Trigger a fresh challenge for every challenge-response token
    matching the given user and/or serial. Used by the WebUI and by
    automation that must initiate challenge-response flows on behalf
    of a user (for example pre-positioning a push prompt).

    Requires admin authentication and the policy action
    :ref:`policy_triggerchallenge`. The request must carry a valid
    ``PI-Authorization`` header.

    Only tokens that are not revoked, of a type that the AUTH-scope ``disabled_token_types`` policy allows, active
    and usable (failcounter, authentication counters, validity period, completed enrollment) are challenged, as at
    ``/validate/check``. If the AUTH-scope ``increase_failcounter_on_challenge`` policy is active, the fail counter of
    these tokens is incremented before the challenges are created.

    :jsonparam user: user the challenges should be created for.
    :jsonparam realm: realm of the user; defaults to the default
        realm.
    :jsonparam serial: restrict to a specific token.
    :jsonparam type: restrict to tokens of this type. Requires the
        AUTHZ policy :ref:`application_tokentype_policy`. Ignored
        when ``serial`` is supplied.
    :reqheader PI-Authorization: admin auth token.
    :status 200: ``result.value`` is the number of created
        challenges; ``detail.multi_challenge`` lists them.

    **Example response** for a successful triggering of challenge:

       .. sourcecode:: http

            HTTP/1.1 200 OK
            Content-Type: application/json

            {
               "detail": {
                    "client_mode": "interactive",
                    "message": "please enter otp: , please enter otp: ",
                    "messages":     [
                        "please enter otp: ",
                        "please enter otp: "
                    ],
                    "multi_challenge": [
                        {
                            "client_mode": "interactive",
                            "message": "please enter otp: ",
                            "serial": "TOTP000026CB",
                            "transaction_id": "11451135673179897001",
                            "type": "totp"
                        },
                        {
                            "client_mode": "interactive",
                            "message": "please enter otp: ",
                            "serial": "OATH0062752C",
                            "transaction_id": "11451135673179897001",
                            "type": "hotp"
                        }
                    ],
                    "serial": "OATH0062752C",
                    "threadid": 140329819764480,
                    "transaction_id": "11451135673179897001",
                    "transaction_ids": [
                        "11451135673179897001",
                        "11451135673179897001"
                    ],
                    "type": "hotp"
               },
               "id": 2,
               "jsonrpc": "2.0",
               "result": {
                   "status": true,
                   "value": 2
               }

    **Example response** for response, if the user has no challenge token:

        .. sourcecode:: http

            HTTP/1.1 200 OK
            Content-Type: application/json

            {
              "detail": {"messages": [],
                         "threadid": 140031212377856,
                         "transaction_ids": []},
              "id": 1,
              "jsonrpc": "2.0",
              "result": {"status": true,
                         "value": 0},
              "signature": "205530282...54508",
              "time": 1484303812.346576,
              "version": "privacyIDEA 2.17",
              "versionnumber": "2.17"
            }

    **Example response** for a failed triggering of a challenge. In this case
    the ``status`` will be ``false``.

        .. sourcecode:: http

            HTTP/1.1 200 OK
            Content-Type: application/json

            {
              "detail": null,
              "id": 1,
              "jsonrpc": "2.0",
              "result": {"error": {"code": 905,
                                   "message": "ERR905: The user can not be
                                   found in any resolver in this realm!"},
                         "status": false},
              "signature": "14468...081555",
              "time": 1484303933.72481,
              "version": "privacyIDEA 2.17"
            }

    """
    user = request.User
    serial = get_optional(request.all_data, "serial")
    token_type = get_optional(request.all_data, "type")
    details = {"messages": [], "transaction_ids": []}

    # Add request params to the options, minus the internal token-engine state keys
    options: dict = {k: v for k, v in request.all_data.items() if k not in INTERNAL_OPTION_KEYS}
    options.update({"g": g, "clientip": g.client_ip, "user": user})

    tokens = get_tokens(serial=serial, user=user, tokentype=token_type)
    trigger = trigger_challenges(tokens, details, options)
    triggered_challenges = len(details["multi_challenge"])
    # Every challenged serial, not just details["serial"], which create_challenges_from_tokens leaves as only the
    # last challenge it created.
    challenge_serials = [challenge_info["serial"] for challenge_info in details["multi_challenge"]]

    log_authentication(
        trigger.event_type,
        request,
        user=user,
        serial=",".join(trigger.serials) or None,
        transaction_id=details.get("transaction_id"),
        reasons=trigger.reasons or None,
        reason_detail=build_reason_detail(reasons=trigger.token_reasons),
    )

    r = send_result(triggered_challenges, rid=2, details=details)
    g.audit_object.log({
        "user": user.login,
        "resolver": user.resolver,
        "realm": user.realm,
        "success": triggered_challenges > 0,
        "authentication": r.json.get("result").get("authentication"),
        "info": log_used_user(user, f"triggered {triggered_challenges!s} challenges"),
        "serial": ",".join(challenge_serials),
    })
    get_ca_context().answered_by_view = True
    return r


@validate_blueprint.route('/polltransaction', methods=['GET'])
@validate_blueprint.route('/polltransaction/<transaction_id>', methods=['GET'])
@prepolicy(mangle, request=request)
@CheckSubscription(request)
@prepolicy(api_key_required, request=request)
@event("validate_poll_transaction", request, g)
def poll_transaction(transaction_id=None):
    """
    Report whether a challenge has been answered. Out-of-band tokens
    (push) poll this endpoint to learn when the user has
    interacted with the challenge so that the calling client can
    follow up with :http:post:`/validate/check`.

    This endpoint is anonymous — no authentication header is
    required.

    :param transaction_id: optional path component, the transaction
        id to check. May also be supplied as a query parameter.
    :query transaction_id: alternative to the path component.
    :status 200: ``result.value`` is ``true`` if at least one
        non-expired challenge with this transaction id has been
        answered, ``false`` otherwise. ``detail.challenge_status`` is
        one of ``accept`` (an answered challenge exists),
        ``declined`` (the user declined a challenge they did not
        trigger), ``cancelled`` (the user aborted a challenge they
        triggered themselves), or ``pending`` (the challenges are
        still open or no matching challenge exists at all).
    """

    if transaction_id is None:
        transaction_id = get_required(request.all_data, "transaction_id")
    # Fetch a list of challenges that are not expired with the given transaction ID
    # and determine whether it contains at least one non-expired answered challenge.
    matching_challenges = [challenge for challenge in get_challenges(transaction_id=transaction_id)
                           if challenge.is_valid()]
    answered_challenges = extract_answered_challenges(matching_challenges)
    if answered_challenges:
        result = True
        log_challenges = answered_challenges
        details = {"challenge_status": "accept"}
    else:
        result = False
        # Group refused challenges by the status they report and report them in the precedence
        # defined by CHALLENGE_REFUSAL_STATUS: "declined" (not-me) outranks "cancelled"
        # (self-abort) as the higher-suspicion signal for conditional access.
        refused_challenges = {}
        for challenge in matching_challenges:
            status = CHALLENGE_REFUSAL_STATUS.get(challenge.session)
            if status:
                refused_challenges.setdefault(status, []).append(challenge)
        for status in CHALLENGE_REFUSAL_STATUS.values():
            if refused_challenges.get(status):
                log_challenges = refused_challenges[status]
                details = {"challenge_status": status}
                break
        else:
            log_challenges = matching_challenges
            details = {"challenge_status": "pending"}

    # We now determine the information that should be written to the audit log:
    # * If there are no answered valid challenges, we log all token serials of challenges matching
    #   the transaction ID and the corresponding token owner
    # * If there are any answered valid challenges, we log their token serials and the corresponding user
    user = User()
    if log_challenges:
        g.audit_object.log({
            "serial": ",".join(challenge.serial for challenge in log_challenges),
        })
        # Resolve the token/container owner of the first logged challenge.
        user = _challenge_owner(log_challenges[0])

        if user:
            g.audit_object.log({
                "user": user.login,
                "resolver": user.resolver,
                "realm": user.realm,
            })

    # The poll outcome is deliberately NOT written to the authentication log or fed to the engine: the smartphone's
    # answer was already logged at /ttype/push, so polling would double-count what that row already records.

    # In any case, we log the transaction ID
    g.audit_object.log({
        "info": f"status: {details.get('challenge_status')}",
        "action_detail": f"transaction_id: {transaction_id}",
        "success": result
    })

    return send_result(result, rid=2, details=details)


@validate_blueprint.route('/initialize', methods=['POST', 'GET'])
# First decorator to act on the request; see conditional_access_gate for why it sits exactly here.
@conditional_access_gate()
@prepolicy(fido2_auth, request=request)
@prepolicy(disabled_token_types, request=request)
def initialize():
    """
    Initialize an authentication by requesting a fresh challenge for
    a token type. Currently only the ``passkey`` type is supported;
    the WebUI calls this to obtain the FIDO2 challenge it then
    forwards to the browser's ``navigator.credentials.get`` call.

    For ``passkey``, the ``webauthn_relying_party_id`` policy must
    be set (the FIDO2 prepolicy reads it from the AUTH scope); the
    user-verification requirement is taken from the
    ``user_verification_requirement`` policy and defaults to
    ``preferred``.

    This endpoint is anonymous — no authentication header is
    required.

    :jsonparam type: the token type to initialize a challenge for
        (``passkey``; required).
    :status 200: ``result.value`` is ``false`` (no authentication
        decision yet); ``detail.transaction_id`` carries the
        transaction id and ``detail.passkey`` carries the FIDO2
        challenge payload that the client must pass to the
        authenticator. ``detail.passkey.validity_time`` is the
        number of seconds that privacyIDEA accepts an answer to the
        challenge.
    :status 400: the requested ``type`` is unsupported, the token
        type is disabled by policy, or the relying-party id policy
        is missing.
    """
    details = {}
    # Covers both ways the request can fail to name an initializable type: the missing parameter (get_required
    # raises before we can assign) and a type that is not passkey.
    event_type = AuthEventType.INVALID_TOKEN_TYPE
    try:
        token_type = get_required(request.all_data, "type")
        if token_type in request.all_data.get(PolicyAction.DISABLED_TOKEN_TYPES, []):
            event_type = AuthEventType.NO_USABLE_TOKEN
            raise PolicyError(_("The authentication method is not available."))
        if token_type.lower() != "passkey":
            raise ParameterError(
                _("Unsupported token type '{token_type}' for authentication initialization!").format(
                    token_type=token_type
                )
            )

        # From here on the type is a valid passkey, so any failure below is the server failing to produce the
        # challenge (missing policy, or an error building it), not the client failing a factor.
        event_type = AuthEventType.CHALLENGE_TRIGGER_FAIL
        rp_id = request.all_data[FIDO2PolicyAction.RELYING_PARTY_ID]
        if not rp_id:
            raise PolicyError(
                f"Missing policy for {FIDO2PolicyAction.RELYING_PARTY_ID}, unable to create challenge!")

        user_verification = get_first_policy_value(policy_action=FIDO2PolicyAction.USER_VERIFICATION_REQUIREMENT,
                                                   default="preferred", scope=SCOPE.AUTH)
        challenge = create_fido2_challenge(rp_id, user_verification=user_verification)
        if f"passkey_{PolicyAction.CHALLENGETEXT}" in request.all_data:
            challenge["message"] = request.all_data[f"passkey_{PolicyAction.CHALLENGETEXT}"]
        details["passkey"] = challenge
        details["transaction_id"] = challenge["transaction_id"]
        event_type = AuthEventType.CHALLENGE_TRIGGERED
    finally:
        log_authentication(event_type, request, transaction_id=details.get("transaction_id"))

    g.audit_object.log({"success": True})
    response = send_result(False, rid=2, details=details)
    return response
