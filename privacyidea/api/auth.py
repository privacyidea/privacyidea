# 2020-02-15 Jean-Pierre Höhmann <jean-pierre.hoehmann@netknights.it>
#            Add webAuthn token
# 2018-06-15 Cornelius Kölbel <cornelius.koelbel@netknights.it>
#            Add translation for authentication failure - since
#            this is a message that is displayed in the UI.
# 2016-04-08 Cornelius Kölbel <cornelius.koelbel@netknights.it>
#            Avoid "None" as redundant 2nd argument
# 2015-11-04 Cornelius Kölbel <cornelius.koelbel@netknights.it>
#            Add REMOTE_USER check
# 2015-04-03 Cornelius Kölbel <cornelius.koelbel@netknights.it>
#            Add logout time to response
# 2014-12-15 Cornelius Kölbel, info@privacyidea.org
#            Initial creation
#
# (c) Cornelius Kölbel
# Info: http://www.privacyidea.org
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
"""
The auth REST API issues the JWT-based authentication tokens that
every other administrative or user-self endpoint expects. Four
authentication paths are supported:

* **Password** — username and password verified against the local
  admin database, then against the user store. Token authentication
  may be required on top by the WebUI ``login_mode`` policy.
* **FIDO2 / Passkey** — ``credential_id`` plus ``transaction_id``
  from a prior call to :http:post:`/validate/initialize`. A
  ``login_mode=disable`` policy refuses it like the password login.
* **REMOTE_USER** — when an upstream web server (Apache, nginx) has
  already authenticated the request, ``REMOTE_USER`` is honored if
  the WebUI ``remote_user`` policy is active.
* **Trusted JWT** — JWTs signed by an external IdP are accepted on
  any authenticated endpoint when the IdP's public key, algorithm
  and a username regex are listed in ``PI_TRUSTED_JWT``.

A successful login returns a JWT carrying ``username``, ``realm``,
``role`` (``user`` or ``admin``), ``rights`` (the policy-derived list
of allowed actions), ``authtype`` (``password`` / ``pi`` /
``remote_user``) and an ``exp`` claim. The default validity is one
hour; the WebUI ``jwt_validity`` policy overrides it.

Subsequent requests carry the token in the ``PI-Authorization``
header (``Authorization`` is also accepted as a fallback). Calls
that require authentication return a 401 response if the token is
absent, malformed or expired.

This API is distinct from :ref:`rest_validate`, which checks OTP
values for end users.
"""
import copy
import logging
import threading
import traceback
from dataclasses import dataclass
from datetime import (datetime, UTC)
from functools import wraps
from typing import NoReturn

import jwt
from flask import (Blueprint, request, current_app, g)
from flask_babel import _

from privacyidea.api.lib.conditional_access import (conditional_access_login_gate,
                                                    reject_locked_fallback_user)
from privacyidea.api.lib.policyhelper import (check_last_auth_policy, get_realm_for_authentication,
                                              get_login_mode_values)
from privacyidea.api.lib.postpolicy import (postpolicy, add_user_detail_to_response, check_tokentype,
                                            check_tokeninfo, check_serial, no_detail_on_success,
                                            get_webui_settings)
from privacyidea.api.lib.prepolicy import (is_remote_user_allowed, prepolicy,
                                           pushtoken_disable_wait, webauthntoken_authz, webauthntoken_request,
                                           fido2_auth, increase_failcounter_on_challenge,
                                           disabled_token_types, auth_timelimit, load_challenge_text,
                                           rerun_user_dependent_prepolicies)
from privacyidea.api.lib.utils import (GENERIC_AUTH_FAILURE, send_result, get_all_params, INTERNAL_OPTION_KEYS,
                                       verify_auth_token, get_optional, get_required, log_authentication,
                                       get_auth_token_from_request, logged_in_user_from_token,
                                       pop_auth_event_reason, pop_auth_event_serials, add_autoresync_to_audit)
from privacyidea.lib.audit import getAudit
from privacyidea.lib.auth import (check_webui_user, ROLE, verify_db_admin,
                                  db_admin_exists)
from privacyidea.lib.conditional_access.authentication_event_types import (AuthEventType, AuthEventReason,
                                                                          AUTH_EVENT_TYPE_KEY, build_reason_detail,
                                                                          LOG_TRANSACTION_ID_KEY)
from privacyidea.lib.autoresync import LOG_AUTORESYNC_KEY
from privacyidea.lib.conditional_access.request_context import (confirm_attempt, continue_attempt,
                                                               filter_authentication_tokens)
from privacyidea.lib.config import get_from_config, SYSCONF, ensure_no_config_object, get_privacyidea_node
from privacyidea.lib.crypto import geturandom, init_hsm
from privacyidea.lib.error import AuthError, Error, ResourceNotFoundError, PolicyError, ResolverError
from privacyidea.lib.event import event, EventConfiguration
from privacyidea.lib.fido2.challenge import (verify_fido2_challenge, has_unbound_challenge,
                                             ChallengeExpiredError, record_fido2_login_success)
from privacyidea.lib.fido2.util import get_fido2_token_by_credential_id, token_belongs_to_user
from privacyidea.lib.framework import get_app_config_value
from privacyidea.lib.tokenclass import TokenClass
from privacyidea.lib.tokens.passkeytoken import PasskeyTokenClass
from privacyidea.lib.tokens.webauthntoken import require_fido2_assertion
from privacyidea.lib.tokens.webauthn import UserVerificationLevel
from privacyidea.lib.policies.actions import PolicyAction
from privacyidea.lib.policies.helper import get_jwt_validity
from privacyidea.lib.policy import PolicyClass, REMOTE_USER, LOGINMODE
from privacyidea.lib.policydecorators import reset_all_user_tokens_active, reset_token_failcounters
from privacyidea.lib.realm import get_default_realm, realm_is_defined
from privacyidea.lib.token import get_tokens
from privacyidea.lib.token.auth import check_token_state
from privacyidea.lib.user import User, split_user, log_used_user, get_user_from_param
from privacyidea.lib.utils import (get_client_ip_info, hexlify_and_unicode, to_unicode, get_plugin_info_from_useragent,
                                   AUTH_RESPONSE)

log = logging.getLogger(__name__)

jwtauth = Blueprint('jwtauth', __name__)


@dataclass
class FailedUserLookup:
    """
    The user of a login that the user store failed to look up in ``before_request``: the user the request names, or
    the owner of the passkey a login without a username is made with. The login goes on, so that a local admin of
    the same name can still log in, and every refusal of it is logged as ``USER_STORE_UNAVAILABLE`` with what is
    known about the user.

    :ivar login_name: The login name the request names, None for a login without a username
    :ivar realm: The realm of the named login, None for a login without a username
    :ivar serial: The passkey of a login without a username. None for a named login, as the authentication log would
        take the token owner as the user of the row, who is not necessarily the user named.
    """
    login_name: str | None = None
    realm: str | None = None
    serial: str | None = None


@jwtauth.before_request
def before_request():
    """
    This is executed before the request
    """
    ensure_no_config_object()
    # Save the request data
    g.request_data = get_all_params(request)
    request.all_data = copy.deepcopy(g.request_data)

    # Join the attempt here because the attempt id lives in the challenge, which the token logic deletes once
    # answered, leaving nothing to read it from later.
    continue_attempt(get_optional(request.all_data, "transaction_id"))

    privacyidea_server = get_app_config_value("PI_AUDIT_SERVERNAME", get_privacyidea_node(request.host))
    g.policy_object = PolicyClass()
    g.audit_object = getAudit(current_app.config)
    g.event_config = EventConfiguration()
    # access_route contains the ip addresses of all clients, hops and proxies.
    g.client_ip_info = get_client_ip_info(request,
                                          get_from_config(SYSCONF.OVERRIDECLIENT))
    g.client_ip = g.client_ip_info.ip
    # Save the HTTP header in the localproxy object
    g.request_headers = request.headers
    g.serial = get_optional(request.all_data, "serial")
    ua_name, ua_version, _ua_comment = get_plugin_info_from_useragent(request.user_agent.string)
    g.user_agent = ua_name
    g.audit_object.log({"success": False,
                        "client": g.client_ip,
                        "user_agent": ua_name,
                        "user_agent_version": ua_version,
                        "privacyidea_server": privacyidea_server,
                        "action": f"{request.method!s} {request.url_rule!s}",
                        "action_detail": "",
                        "thread_id": f"{threading.current_thread().ident!s}",
                        "info": ""})
    g.resolved_user = {"is_local_admin": False, "failed_user_lookup": None}

    request.User = User()
    username = request.all_data.get("username")
    credential_id = request.all_data.get("credential_id")
    if username:
        # We only fill request.User, if we really have a username.
        # On endpoints like /auth/rights, this is not available
        login_name, realm = split_user(username)
        # overwrite the split realm if we have a realm parameter. Default back to default_realm
        realm = get_optional(request.all_data, "realm") or realm
        # Prefill the request.User. This is used by some pre-event handlers
        if not realm and db_admin_exists(login_name):
            # TODO: create an own local admin user object
            g.resolved_user["is_local_admin"] = True
            request.User = User(login_name)
        else:
            realm = realm or get_default_realm()
            # Check if realm should be overwritten
            realm = get_realm_for_authentication(g, login_name, realm)
            request.all_data["realm"] = realm
            try:
                request.User = User(login_name, realm)
            except Exception as e:
                request.User = None
                g.resolved_user["failed_user_lookup"] = FailedUserLookup(login_name, realm.lower())
                log.warning(f"Problem resolving user {login_name} in realm {realm}: {e!s}.")
                log.debug(f"{traceback.format_exc()!s}")
    elif credential_id:
        # Get user for passkey and webauthn login
        token = get_fido2_token_by_credential_id(credential_id)
        if token:
            try:
                request.User = token.user
            except Exception as e:
                # Refused in the view, after the conditional access gate, without looking the owner up again
                request.User = None
                g.resolved_user["failed_user_lookup"] = FailedUserLookup(serial=token.get_serial())
                log.warning(f"Problem resolving the owner of the token {token.get_serial()}: {e!s}")


def _refuse_disabled_login(login_disabled_policies: list[str], user: User, serial: str | None = None,
                           transaction_id: str | None = None) -> NoReturn:
    """
    Refuse a WebUI login that a ``login_mode=disable`` policy disables. A user who does not exist gets the same
    response as one who does, only the authentication log tells them apart: ``USER_UNKNOWN`` instead of
    ``NOT_AUTHORIZED``, or ``USER_STORE_UNAVAILABLE`` if the user store failed to look the user up.

    :param login_disabled_policies: The names of the policies that disable the login
    :param user: The user who tries to log in
    :param serial: The serial of the token the login was made with, if any
    :param transaction_id: The transaction the login answered, if any
    :raises PolicyError: always
    """
    failed_lookup = g.resolved_user.get("failed_user_lookup")
    username = None
    realm = None
    if user.exist():
        event_type = AuthEventType.NOT_AUTHORIZED
    elif failed_lookup:
        event_type = AuthEventType.USER_STORE_UNAVAILABLE
        username = failed_lookup.login_name
        realm = failed_lookup.realm
    else:
        event_type = AuthEventType.USER_UNKNOWN
    log_authentication(event_type, request, user=user, serial=serial, transaction_id=transaction_id,
                       username=username, realm=realm, reasons=[AuthEventReason.LOGIN_MODE_DISABLED],
                       reason_detail=build_reason_detail(policies=login_disabled_policies))
    raise PolicyError(_("The login for this user is disabled."))


def _realm_parameter_fits_remote_user(remote_user: str) -> bool:
    """
    Whether the realm parameter the client sent is empty or names the realm of REMOTE_USER (the default realm if
    REMOTE_USER contains none). The REMOTE_USER login is only for the account REMOTE_USER names; a realm parameter
    for another realm does not move it there.
    """
    realm_parameter = get_optional(g.request_data, "realm")
    if not realm_parameter:
        return True
    remote_user_realm = split_user(remote_user)[1] or get_default_realm()
    return realm_parameter.lower() == (remote_user_realm or "").lower()


def _remote_user_login_mode() -> str:
    """
    Returns the value of the remote_user policy for the login. If the policy check fails, the login does not use
    REMOTE_USER and checks the password, and the log file gets the error. Examples are ``Raise an error`` for missing
    data and an invalid comparison. The WebUI start page also does not offer the REMOTE_USER login in this case.
    """
    try:
        return is_remote_user_allowed(request)
    except PolicyError as error:
        log.error(f"The login does not use REMOTE_USER and checks the password, because the check of the policy "
                  f"'{PolicyAction.REMOTE_USER}' failed: {error}")
        return REMOTE_USER.DISABLE


def _owner_is_session_user(token: TokenClass, owner: User) -> bool:
    """
    Whether a session built from the owner's login name and realm - which is all the JWT carries - would act as
    the owner themselves.

    A usernameless passkey login identifies its user by resolver and user id, while every later request of the
    session resolves the login name through the realm's resolver order. The two part company when the same login
    name exists in a resolver the order finds first, and the session then acts as that other user.
    """
    try:
        # The same lookup `before_after.resolve_logged_in_user` makes for a role-user request, which takes the
        # login name and the realm out of the JWT and leaves the resolver to the realm's resolver order.
        session_user = get_user_from_param({"user": owner.login, "realm": owner.realm})
    except ResolverError:
        # A user store that cannot be asked is not an ambiguous login name. The failure belongs to whoever reports
        # a failing store, so it passes through instead of being classified here.
        raise
    except Exception as error:
        log.warning(f"The login name {owner.login} of the owner of {token.get_serial()} could not be resolved in "
                    f"realm {owner.realm}: {error!s}")
        return False
    if ((session_user.resolver or "").lower() == (owner.resolver or "").lower()
            and str(session_user.uid) == str(owner.uid)):
        return True
    log.warning(f"The login name {owner.login} of the owner of {token.get_serial()} (resolver {owner.resolver}) "
                f"resolves to resolver {session_user.resolver} in realm {owner.realm}; the passkey login is "
                f"refused.")
    return False


@jwtauth.route('', methods=['POST'])
# The conditional-access gate sits above the pre-policies (decorators run top-down) so it can refuse a locked user
# before auth_timelimit logs a trackable event for them; see conditional_access_login_gate.
@conditional_access_login_gate()
@prepolicy(auth_timelimit, request=request)
@prepolicy(increase_failcounter_on_challenge, request=request)
@prepolicy(pushtoken_disable_wait, request)
@prepolicy(webauthntoken_request, request=request)
@prepolicy(webauthntoken_authz, request=request)
@prepolicy(disabled_token_types, request=request)
@prepolicy(load_challenge_text, request=request)
@prepolicy(fido2_auth, request=request)
@postpolicy(get_webui_settings, request=request)
@postpolicy(no_detail_on_success, request=request)
@postpolicy(add_user_detail_to_response, request=request)
@postpolicy(check_tokentype, request=request)
@postpolicy(check_tokeninfo, request=request)
@postpolicy(check_serial, request=request)
@event("auth", request, g)
def get_auth_token():
    """
    Verify credentials and issue a JWT authentication token.

    Four credential shapes are accepted, see the module-level
    description for the full picture:

    * password (``username`` + ``password``);
    * passkey / FIDO2 (``credential_id`` + ``transaction_id``);
    * REMOTE_USER, when allowed by the WebUI ``remote_user`` policy;
    * a trusted external JWT, when configured via ``PI_TRUSTED_JWT``.

    The returned JWT carries ``username``, ``realm``, ``role`` (``user``
    or ``admin``), ``rights``, ``authtype`` and ``exp``. The default
    validity is one hour; this is overridable per user/realm via the
    WebUI :ref:`policy_jwt_validity` policy. The WebUI also reads
    ``log_level`` and ``menus`` from the response to render the right
    chrome.

    ``rights`` lists the actions of the matching admin or user policies.
    Without an active policy in the scope of the role, it lists the bool
    actions of the scope except ``<type>_force_server_generate``. An
    action with a value, like ``otp_pin_set_random`` or ``hotp_hashlib``,
    takes effect only through a policy, so the list does not contain it.

    Several policy actions affect this endpoint, including
    :ref:`policy_login_mode` (whether token auth is required on top of
    password), :ref:`policy_remote_user` (whether REMOTE_USER is
    honored) and the FIDO2/passkey, push, WebAuthn and time-limit
    policies enforced by the registered prepolicies.

    Multi-step (challenge-response) login: when the user is configured
    with a challenge-response token type, the first call returns a
    200 with ``result.value=False`` and ``detail.multi_challenge``
    listing the active challenges. The caller submits the OTP via a
    second :http:post:`/auth` call carrying the same fields plus
    ``transaction_id``.

    :jsonparam username: login name (required for password / REMOTE_USER
        flows).
    :jsonparam password: password / credentials (required for password
        flow).
    :jsonparam realm: optional realm to scope the user lookup; defaults
        to the realm in ``username@realm`` syntax, otherwise the
        default realm. With a REMOTE_USER login it must be empty or the
        realm of REMOTE_USER.
    :jsonparam credential_id: FIDO2 credential id (required for passkey
        flow).
    :jsonparam transaction_id: transaction id from a prior
        :http:post:`/validate/initialize` (required for passkey and
        for the second leg of a challenge-response flow).

    The request selects the method it is answered with, in this order:
    ``credential_id`` (passkey), then ``username`` with ``password``.
    A request that does not carry everything the selected method needs
    is malformed and is answered with a 400, without counting as an
    authentication attempt. A passkey request needs ``transaction_id``,
    the ``Origin`` header and the assertion itself:
    ``authenticatorData``, ``clientDataJSON`` and ``signature``, or
    their legacy spellings ``authenticatordata``, ``clientdata`` and
    ``signaturedata``.

    :status 200: success — the JWT is in ``result.value.token``;
        or first leg of a challenge-response — ``result.value`` is
        ``False`` and ``detail.multi_challenge`` describes the next
        step.
    :status 401: authentication failed (wrong or missing credentials,
        unknown realm, expired token).
    :status 403: the login is disabled for the user by the
        :ref:`policy_login_mode` policy.

    **Example request**:

    .. sourcecode:: http

       POST /auth HTTP/1.1
       Host: example.com
       Content-Type: application/x-www-form-urlencoded

       username=admin&password=topsecret

    **Example response**:

    .. sourcecode:: http

       HTTP/1.1 200 OK
       Content-Type: application/json

       {
         "id": 1,
         "jsonrpc": "2.0",
         "result": {
           "status": true,
           "value": {
             "token": "eyJhbGciOiJIUz....jdpn9kIjuGRnGejmbFbM",
             "role": "admin",
             "username": "admin",
             "realm": "",
             "log_level": 30,
             "rights": ["enrollHOTP", "enrollTOTP"],
             "menus": ["tokens", "users"],
             "auth": true
           }
         },
         "version": "privacyIDEA unknown"
       }
    """
    # TODO: Get rid of username / realm params and use a user object
    #  maybe a new user object that is not directly evaluated against the user store and where we can store some more
    #  information like the role (local / external admin) would be helpful
    user = request.User or User()
    username = get_optional(request.all_data, "username")
    password = get_optional(request.all_data, "password")
    realm_param = get_optional(request.all_data, "realm")
    details = {}
    auth_event_type = None
    # Why that event, classified by the layer below (see AuthEventReason): every reason the request produced, highest
    # signal first. Only the user-login path can produce any; an admin login leaves them empty, so they are
    # initialised here rather than in that branch.
    auth_reasons: list[str] = []
    auth_reason_detail = None
    # A token can deliberately suppress its terminal event (push_wait timeout)
    terminal_event_suppressed = False
    serials = None
    # The authentication log's own serial, where it is not the one the response named (see AUTH_EVENT_SERIALS_KEY).
    log_serials = None
    # Log-only transaction_id (push_wait success): correlates the terminal row without being exposed in the response.
    log_transaction_id = None
    # FIDO2 login: a passkey login without a username, or the WebAuthn second factor
    credential_id = get_optional(request.all_data, "credential_id")
    passkey_login_success = False
    if credential_id:
        # A passkey request without its transaction_id is malformed, not an authentication attempt: nothing was
        # checked, so the parameter error is not logged as an authentication event.
        transaction_id: str = get_required(request.all_data, "transaction_id")
        # The same applies to the parameters the assertion is verified with: they are read in the token class,
        # after the checks below have classified the request, so an incomplete request would be logged as a
        # failed authentication. Requiring them here keeps it the malformed request it is.
        require_fido2_assertion(request.all_data)
        # The origin binds the answer to the site it was made for and is taken from the request environment,
        # never from a parameter, so it is required from there.
        get_required(request.environ, "HTTP_ORIGIN")
        # The passkey branch is the only one that consumes the transaction it was given, so it is where the
        # attempt claimed in before_request is settled. The password branch below never reads it, and echoes
        # it onto its row regardless, which is why naming a transaction cannot settle an attempt by itself.
        confirm_attempt(transaction_id)
        # A challenge from /validate/initialize starts a passkey login without a username, which
        # WEBUI_PASSKEY_LOGIN_ENABLED switches off. Challenges bound to a token were triggered with the PIN or password.
        usernameless_login = has_unbound_challenge(transaction_id)
        if usernameless_login and not get_app_config_value("WEBUI_PASSKEY_LOGIN_ENABLED", True):
            log.debug("WebUI passkey login disabled in pi.cfg!")
            log_authentication(AuthEventType.NOT_AUTHORIZED, request, user=user, transaction_id=transaction_id,
                               reasons=[AuthEventReason.WEBUI_PASSKEY_LOGIN_DISABLED])
            raise AuthError(_("Authentication with passkey disabled."), id=Error.AUTHENTICATE_ILLEGAL_METHOD)
        token = get_fido2_token_by_credential_id(credential_id)
        if not token or not filter_authentication_tokens([token]):
            log_authentication(AuthEventType.NO_TOKEN, request, user=user, transaction_id=transaction_id)
            raise AuthError(_("Authentication failure. The passkey is not registered."),
                            id=Error.AUTHENTICATE_WRONG_CREDENTIALS)
        failed_lookup = g.resolved_user.get("failed_user_lookup")
        if failed_lookup:
            # Without the user store, neither the token owner nor whether the token belongs to the named user is known
            log_authentication(AuthEventType.USER_STORE_UNAVAILABLE, request, serial=failed_lookup.serial,
                               transaction_id=transaction_id, username=failed_lookup.login_name,
                               realm=failed_lookup.realm)
            raise AuthError(_("Authentication failure using passkey."),
                            id=Error.AUTHENTICATE_WRONG_CREDENTIALS)
        # The WebAuthn second factor sends the username along; it may only be answered with a token of that user.
        # A passkey login without a username authenticates the token owner.
        if username and not token_belongs_to_user(token, user):
            log.warning(f"The token {token.get_serial()} does not belong to the user {username} named in the "
                        "request.")
            log_authentication(AuthEventType.NO_TOKEN, request, user=user, serial=token.get_serial(),
                               transaction_id=transaction_id)
            raise AuthError(_("Authentication failure using passkey."),
                            id=Error.AUTHENTICATE_WRONG_CREDENTIALS)
        token_state = check_token_state(token)
        if not token_state.usable:
            log.debug(f"Authentication attempted with unusable token {token.get_serial()}: "
                      f"{token_state.message}")
            g.audit_object.log({"info": log_used_user(user, token_state.message),
                                "success": False,
                                "authentication": AUTH_RESPONSE.REJECT,
                                "serial": token.get_serial(),
                                "token_type": token.get_type()})
            # The user owns this passkey but it may not authenticate -> NO_USABLE_TOKEN
            log_authentication(AuthEventType.NO_USABLE_TOKEN, request, user=token.user,
                               transaction_id=transaction_id,
                               reasons=[token_state.reason],
                               reason_detail=build_reason_detail(
                                   reasons={token.get_serial(): token_state.reason}))
            return send_result(False, rid=2, details={"message": token_state.message})

        if not token.user:
            log_authentication(AuthEventType.USER_UNKNOWN, request, transaction_id=transaction_id)
            raise AuthError(_("Authentication failure. Token has no user."),
                            id=Error.AUTHENTICATE_MISSING_USERNAME)
        if token.get_type() in request.all_data.get("disabled_token_types", []):
            log_authentication(AuthEventType.NO_TOKEN, request, user=token.user, transaction_id=transaction_id,
                               reasons=[AuthEventReason.TOKEN_TYPE_DISABLED],
                               reason_detail=build_reason_detail(
                                   reasons={token.get_serial(): AuthEventReason.TOKEN_TYPE_DISABLED}))
            raise AuthError(
                _("Authentication failure. The token type {token_type} is disabled.").format(
                    token_type=token.get_type()),
                id=Error.AUTHENTICATE_WRONG_CREDENTIALS)
        # The login is for the named user, or for the token owner if no user is named
        login_user = user if username else token.user
        # A passkey login carries no password, so of the login modes only disable applies to it, and policies that
        # disagree on the other modes do not affect it.
        login_disabled_policies = get_login_mode_values(g, login_user).get(LOGINMODE.DISABLE)
        if login_disabled_policies:
            g.audit_object.log({"user": login_user.login, "realm": login_user.realm,
                                "authentication": AUTH_RESPONSE.REJECT, "serial": token.get_serial(),
                                "token_type": token.get_type()})
            _refuse_disabled_login(login_disabled_policies, login_user, serial=token.get_serial(),
                                   transaction_id=transaction_id)
        last_auth_ok, last_auth_policies = check_last_auth_policy(g, token, login_user)
        if not last_auth_ok:
            log.debug(f"Last authentication policy check failed for token {token.get_serial()}.")
            log_authentication(AuthEventType.NOT_AUTHORIZED, request, user=token.user,
                               transaction_id=transaction_id,
                               reasons=[AuthEventReason.LAST_AUTH_TOO_OLD],
                               reason_detail=build_reason_detail(policies=last_auth_policies))
            raise AuthError(
                _("Authentication failure. Last authentication policy check failed for token {serial}").format(
                    serial=token.get_serial()), id=Error.AUTHENTICATE_MISSING_RIGHT)

        # Without a username, the authenticator is the only factor of the login and has to verify the user. A passkey
        # always verifies the user. A WebAuthn token answering a challenge that was triggered with the PIN or password
        # keeps the value of the policy.
        minimum_user_verification = None
        if usernameless_login or token.get_type() == PasskeyTokenClass.get_class_type():
            minimum_user_verification = UserVerificationLevel.REQUIRED
        try:
            passkey_login_result = verify_fido2_challenge(transaction_id, token, request.all_data,
                                                          minimum_user_verification=minimum_user_verification)
        except (ResourceNotFoundError, AuthError) as error:
            # A challenge that fails to verify (wrong serial, expired) propagates as a failure response, so log
            # the failed attempt here. No first factor was checked, so it is a failed answer to a challenge.
            reason = (AuthEventReason.CHALLENGE_EXPIRED if isinstance(error, ChallengeExpiredError)
                      else AuthEventReason.CHALLENGE_UNKNOWN_TRANSACTION)
            log_authentication(AuthEventType.CHALLENGE_ANSWERED_FAIL, request, user=token.user,
                               serial=token.get_serial(), transaction_id=transaction_id, reasons=[reason],
                               reason_detail=build_reason_detail(reasons={token.get_serial(): reason}))
            raise
        except PolicyError:
            # An authorization policy does not allow this authenticator. The refusal counts as a failed login.
            g.audit_object.log({"authentication": AUTH_RESPONSE.REJECT, "serial": token.get_serial(),
                                "token_type": token.get_type()})
            log_authentication(AuthEventType.NOT_AUTHORIZED, request, user=token.user, serial=token.get_serial(),
                               transaction_id=transaction_id)
            raise
        if passkey_login_result.success > 0:
            if not username and not _owner_is_session_user(token, login_user):
                # The session would act as another user of the realm with the same login name, so the login is
                # refused rather than issuing a JWT that does not name its owner. A login that named the user
                # cannot get here: token_belongs_to_user already compared the owner above.
                g.audit_object.log({"user": login_user.login, "realm": login_user.realm,
                                    "resolver": login_user.resolver,
                                    "authentication": AUTH_RESPONSE.REJECT,
                                    "serial": token.get_serial(), "token_type": token.get_type()})
                log_authentication(AuthEventType.LOGIN_NAME_NOT_UNIQUE, request, user=login_user,
                                   serial=token.get_serial(), transaction_id=transaction_id)
                raise AuthError(str(GENERIC_AUTH_FAILURE), id=Error.AUTHENTICATE_WRONG_CREDENTIALS)
            user = login_user
            login_name = user.login
            realm = user.realm
            username = user.login
            passkey_login_success = True
            auth_event_type = AuthEventType.LOGIN_SUCCESS
            # Record the passkey serial for the authentication log
            serials = token.get_serial()
            # This path never reaches check_token_list, so the authentication is counted here, as it is
            # for every other token type.
            record_fido2_login_success(token)
            # Passkey login bypasses check_token_list, so the reset_all_user_tokens
            # policy is applied explicitly here (mirrors the /validate FIDO2 path).
            if reset_all_user_tokens_active(g, user):
                reset_token_failcounters(filter_authentication_tokens(get_tokens(user=user)))
        else:
            reason = AuthEventReason.CHALLENGE_WRONG_RESPONSE
            log_authentication(AuthEventType.CHALLENGE_ANSWERED_FAIL, request, user=token.user,
                               serial=token.get_serial(), transaction_id=transaction_id, reasons=[reason],
                               reason_detail=build_reason_detail(reasons={token.get_serial(): reason}))
            raise AuthError(_("Authentication failure using passkey."), id=Error.AUTHENTICATE_WRONG_CREDENTIALS)
    # End passkey login
    else:
        # The realm parameter has precedence! Check if it exists
        if realm_param and not realm_is_defined(realm_param):
            log_authentication(AuthEventType.USER_UNKNOWN, request, user=user, serial=details.get("serial"),
                               transaction_id=details.get("transaction_id"))
            raise AuthError(_("Authentication failure. Unknown realm:") + f" {realm_param}.",
                            id=Error.AUTHENTICATE_WRONG_CREDENTIALS)

        if username is None:
            log_authentication(AuthEventType.USER_UNKNOWN, request, user=user, serial=details.get("serial"),
                               transaction_id=details.get("transaction_id"))
            raise AuthError(_("Authentication failure. Missing Username"), id=Error.AUTHENTICATE_MISSING_USERNAME)

        if not user or not user.realm:
            # The user could not be resolved, but it could still be a local administrator
            login_name, realm = split_user(username)
            realm = realm_param or realm or get_default_realm()
            realm = realm.lower() if realm else None
            user = User()
        else:
            realm = user.realm
            login_name = user.login

    # Failsafe to have the user attempt in the log, whatever happens
    # This can be overwritten later
    g.audit_object.log({"user": username, "realm": realm})

    secret = current_app.secret_key
    superuser_realms = [x.lower() for x in current_app.config.get("SUPERUSER_REALM", [])]
    # This is the default role for the logged-in user. The role privileges may be risen to "admin"
    role = ROLE.USER
    # The way the user authenticated. This could be:
    # "password" = The admin user DB or the user store
    # "pi" = The admin or the user is authenticated against privacyIDEA
    # "remote_user" = authenticated by webserver
    authtype = "password"
    # Verify the password
    admin_auth = False
    user_auth = False
    # Records whether the authenticated admin is internal or external, for the auth log.
    internal_admin = False

    if passkey_login_success:
        authtype = "pi"
        # Login is already completed, get the role of the logged-in user
        if user.realm in superuser_realms:
            role = ROLE.ADMIN
            admin_auth = True
        else:
            user_auth = True
        g.audit_object.log({
            "user": user.login,
            "realm": user.realm,
            "resolver": user.resolver,
            "serial": token.get_serial(),
            "token_type": token.get_type(),
            "info": log_used_user(user)
        })
    # Check if the remote user is allowed
    elif (request.remote_user == username and _realm_parameter_fits_remote_user(request.remote_user)
          and _remote_user_login_mode() != REMOTE_USER.DISABLE):
        # Authenticated by the Web Server
        # Check if the username exists
        # 1. in local admins
        # 2. in a realm
        # 2a. is an admin realm
        log.debug(f"Checking remote user: {username}")
        authtype = "remote_user"
        if db_admin_exists(username):
            role = ROLE.ADMIN
            admin_auth = True
            internal_admin = True
            # A local administrator is in no realm, as with the password login
            realm = ""
            g.audit_object.log({"success": True, "user": "", "administrator": username, "info": "internal admin"})
            user = User()
        else:
            # Check if the user exists
            g.audit_object.log({"user": user.login, "realm": user.realm, "info": log_used_user(user)})
            if user.exist():
                user_auth = True
                if user.realm in superuser_realms:
                    role = ROLE.ADMIN
                    admin_auth = True
        auth_event_type = AuthEventType.LOGIN_SUCCESS if admin_auth or user_auth else AuthEventType.USER_UNKNOWN

    elif verify_db_admin(username, password):
        role = ROLE.ADMIN
        admin_auth = True
        internal_admin = True
        log.info(f"Local admin '{username}' successfully logged in.")
        # This admin is not in the default realm!
        realm = ""
        user = User()
        auth_event_type = AuthEventType.LOGIN_SUCCESS
        g.audit_object.log({"success": True,
                            "user": "",
                            "realm": "",
                            "administrator": username,
                            "info": "internal admin"})

    else:
        # The user could not be identified against the admin database, so we do the rest of the check
        if password is None:
            auth_event_type = AuthEventType.PASSWORD_FAIL
            g.audit_object.add_to_log({"info": 'Missing parameter "password"'}, add_with_comma=True)
        else:
            local_admin_exist = g.get("resolved_user", {}).get("is_local_admin", False)
            if local_admin_exist:
                # The user is a local admin, but a user with the same username can still exist in the default realm
                try:
                    user = User(login_name, realm)
                    reload_policies = True
                except Exception:
                    # Either this is already logged in before_request (user is no local admin) or the user is a local
                    # admin that tries to authenticate with an invalid password (no need to log this)
                    reload_policies = False

                if reload_policies:
                    # We need to reload the pre-policies as they were not matched with the users realm since we
                    # expected a local admin
                    request.User = user
                    g.resolved_user["is_local_admin"] = False
                    # And for the same reason the login gate has to see this user: it judged the request a local
                    # admin's, which the failed admin password has just settled it is not. It runs before
                    # auth_timelimit for the reason the gate itself documents - that pre-policy logs a trackable
                    # row, which a refused login must not be given the chance to write.
                    reject_locked_fallback_user(user)
                    auth_timelimit(request, None)
                    rerun_user_dependent_prepolicies(request)

            if local_admin_exist and not user.exist():
                # Only a local admin's wrong password is left, and the WebUI login mode does not apply to local admins
                login_mode = LOGINMODE.USERSTORE
            else:
                login_mode_values = get_login_mode_values(g, user)
                # A disable policy refuses the login, also when a policy of the same priority sets another mode
                login_disabled_policies = login_mode_values.get(LOGINMODE.DISABLE)
                if login_disabled_policies:
                    _refuse_disabled_login(login_disabled_policies, user)
                if len(login_mode_values) > 1:
                    policy_names = sorted({name for names in login_mode_values.values() for name in names})
                    raise PolicyError(f"There are policies with conflicting actions: {policy_names!r}")
                login_mode = next(iter(login_mode_values), LOGINMODE.USERSTORE)
            failed_lookup = g.resolved_user.get("failed_user_lookup")
            if failed_lookup:
                # The credentials can not be checked without the user, and a passOnNoUser policy would take the empty
                # user for one that does not exist and accept the login
                log_authentication(AuthEventType.USER_STORE_UNAVAILABLE, request, username=failed_lookup.login_name,
                                   realm=failed_lookup.realm,
                                   transaction_id=get_optional(request.all_data, "transaction_id"))
                raise AuthError(str(GENERIC_AUTH_FAILURE), id=Error.AUTHENTICATE_WRONG_CREDENTIALS)
            options = {"g": g, "clientip": g.client_ip}
            for key, value in request.all_data.items():
                # Never copy internal keys
                if value and key not in ["g", "clientip"] and key not in INTERNAL_OPTION_KEYS:
                    options[key] = value
            user_auth, role, details = check_webui_user(user, password, options=options,
                                                        superuser_realms=superuser_realms,
                                                        check_otp=login_mode == LOGINMODE.PRIVACYIDEA)
            details = details or {}
            # The lib layer stashes the classification in details; capture it for the authentication log, then
            # pop it so it never reaches the client.
            # A present-but-None value means a token suppressed its terminal event (push_wait timeout); an absent
            # key means nothing classified the request.
            terminal_event_suppressed = AUTH_EVENT_TYPE_KEY in details and details[AUTH_EVENT_TYPE_KEY] is None
            auth_event_type = details.pop(AUTH_EVENT_TYPE_KEY, None)
            # Why it came out that way, classified alongside the event (see AuthEventReason).
            auth_reasons, auth_reason_detail = pop_auth_event_reason(details)
            # The tokens a failure was made against (see AUTH_EVENT_SERIALS_KEY). Kept apart from the audit entry's
            # ``serials`` below, which stays what the response named: that column is output integrations parse.
            log_serials = ",".join(pop_auth_event_serials(details)) or None
            # Pop the log-only transaction_id (push_wait success) so it never reaches the client, mirroring
            # /validate/check; it stands in for the challenge transaction_id the response doesn't carry.
            log_transaction_id = details.pop(LOG_TRANSACTION_ID_KEY, None)
            # LOG_AUTORESYNC_KEY stays in details until the exit that writes the audit info: on a failure that is
            # auth_error, which appends it after the failure message.
            if details.get("multi_challenge"):
                serials = ",".join([challenge_info["serial"] for challenge_info in details["multi_challenge"]])
                token_types = ",".join([challenge_info["type"] for challenge_info in details["multi_challenge"]
                                        if challenge_info.get("type")])
                # The lib distinguishes an initial challenge (CHALLENGE_TRIGGERED) from one that answered a
                # challenge and created the next (CHALLENGE_CONTINUED); keep the latter and only default to TRIGGERED.
                if auth_event_type != AuthEventType.CHALLENGE_CONTINUED:
                    auth_event_type = AuthEventType.CHALLENGE_TRIGGERED
            else:
                serials = details.get('serial')
                token_types = details.get('type')
                if not serials:
                    # A response that does not match the challenges of more than one token names no token at
                    # all. Take the tokens that were challenged in the transaction instead, so a failed attempt
                    # is still logged against the tokens it was made against, mirroring /validate/check.
                    answered_transaction_id = get_optional(request.all_data, "transaction_id")
                    if answered_transaction_id:
                        # Deferred import: validate.py imports from this module, so a module-level import here
                        # would be circular.
                        from privacyidea.api.validate import _challenged_token_serials
                        challenged_serials = _challenged_token_serials(answered_transaction_id, user)
                        serials = ",".join(challenged_serials) or None
            if local_admin_exist and user_auth and realm == get_default_realm():
                # If there is a local admin with the same login name as the user
                # in the default realm, we inform about this in the log file.
                # This condition can only be checked if the user was authenticated as it
                # is the only way to verify if such a user exists.
                log.warning(f"A user '{user.login}' exists as local admin and as user in your default realm!")
            g.audit_object.log({
                "realm": user.realm,
                "resolver": user.resolver,
                "serial": serials,
                "token_type": token_types,
                "info": log_used_user(user, f"loginmode={details.get('loginmode')}")})
            if role == ROLE.ADMIN:
                g.audit_object.log({"user": "", "administrator": user.login})
            else:
                g.audit_object.log({"user": user.login})

            # A username matching a local DB admin (verify_db_admin already rejected the password), with no same-named
            # realm user, can only be that admin's wrong password, so classify it as an internal-admin password failure.
            if local_admin_exist and not user_auth and not user.exist():
                auth_event_type = AuthEventType.PASSWORD_FAIL
                internal_admin = True
                # The reasons classified above describe the *user* attempt this turned out not to be: they were
                # found while checking a user's tokens, which a local admin has none of. The event alone says what
                # happened here.
                auth_reasons = []
                auth_reason_detail = None
                # Same for the tokens they were found on: a local admin owns none.
                log_serials = None
                # A local admin has no user attributes; its login name is logged separately.
                user = User()

            if not user_auth and "multi_challenge" in details and len(details["multi_challenge"]) > 0:
                # Do not return user data in case of a challenge request.
                # Mark the audit entry as CHALLENGE so check_max_auth_fail does
                # not count it as a failure (mirrors _finalize_auth_response()
                # in validate.py).
                g.audit_object.log({"authentication": AUTH_RESPONSE.CHALLENGE})
                log_authentication(auth_event_type, request, user=user, serial=log_serials or serials,
                                   transaction_id=details.get("transaction_id"),
                                   reasons=auth_reasons, reason_detail=auth_reason_detail)
                add_autoresync_to_audit(details.pop(LOG_AUTORESYNC_KEY, None))
                return send_result(False, rid=2, details=details)

    # Authentication log
    log_realm = None
    failed_lookup = g.resolved_user.get("failed_user_lookup")
    if failed_lookup and not admin_auth and not user_auth:
        # Without the user, the credential check failed only because the user store did not answer
        auth_event_type = AuthEventType.USER_STORE_UNAVAILABLE
        log_realm = failed_lookup.realm
    if auth_event_type is None and not terminal_event_suppressed:
        # When nothing classified the request: a success defaults to LOGIN_SUCCESS, and an unclassified failure logs
        # as UNKNOWN_FAIL_REASON rather than PASSWORD_FAIL, which would wrongly skew password-failure
        # conditional-access counters.
        # A push_wait-suppressed terminal event leaves auth_event_type None, so log_authentication below is a
        # no-op and adds no row on top of the one the token already wrote.
        auth_event_type = AuthEventType.LOGIN_SUCCESS if (
                admin_auth or user_auth) else AuthEventType.UNKNOWN_FAIL_REASON
    log_authentication(auth_event_type, request, user=user,
                       serial=log_serials or serials or details.get("serial"),
                       transaction_id=(get_optional(request.all_data, "transaction_id")
                                       or details.get("transaction_id") or log_transaction_id),
                       username=login_name,
                       realm=log_realm,
                       internal_admin=internal_admin,
                       reasons=auth_reasons, reason_detail=auth_reason_detail)

    if not admin_auth and not user_auth:
        # The ordinary failed login, whatever conditional access made of this request. Anything it had in force
        # was refused by the pre-check before the credentials were ever checked, and a stage this request trips
        # applies from the next login onwards - so nothing here is a statement about conditional access, and the
        # staged row is left to request teardown to flush and evaluate like any other.
        # Resolved to a str here, not left lazy: auth_error hands the message to the audit log, which stores only
        # str and would drop the whole entry on a lazy proxy.
        raise AuthError(str(GENERIC_AUTH_FAILURE), id=Error.AUTHENTICATE_WRONG_CREDENTIALS, details=details or {})
    else:
        g.audit_object.log({"success": True, "authentication": AUTH_RESPONSE.ACCEPT})
        add_autoresync_to_audit(details.pop(LOG_AUTORESYNC_KEY, None))
        request.User = user

    # If the HSM is not ready, we need to create the nonce in another way!
    hsm = init_hsm()
    if hsm.is_ready:
        nonce = geturandom(hex=True)
        # Add the role to the JWT, so that we can verify it internally and use the authtype for access definitions
        rights = g.policy_object.ui_get_rights(role, realm, login_name, g.client_ip, g.get("user_agent"))
        menus = g.policy_object.ui_get_main_menus({"username": login_name, "role": role, "realm": realm}, g.client_ip,
                                                  g.get("user_agent"))
    else:
        import os
        nonce = hexlify_and_unicode(os.urandom(20))
        rights = []
        menus = []

    # What is the log level?
    log_level = current_app.config.get("PI_LOGLEVEL", 30)

    validity = get_jwt_validity(request.User)
    token = jwt.encode({"username": login_name,
                        "realm": realm,
                        "nonce": nonce,
                        "role": role,
                        "authtype": authtype,
                        "exp": datetime.now(UTC) + validity,
                        "rights": rights},
                       secret, algorithm='HS256')

    # set the logged-in user for post-policies and post-events
    g.logged_in_user = {"username": login_name, "realm": realm, "role": role}

    # Add the role to the response, so that the WebUI can make decisions
    # based on this (only show self-service, not the admin part)
    return send_result({"token": to_unicode(token),
                        "role": role,
                        "username": login_name,
                        "realm": realm,
                        "log_level": log_level,
                        "rights": rights,
                        "menus": menus,
                        "auth": True},
                       rid=2,
                       details=details)


def admin_required(f):
    """
    Route decorator that requires the request to carry a valid auth
    token belonging to a principal with the ``admin`` role. Raises
    ``AuthError`` (HTTP 401) otherwise.
    """

    @wraps(f)
    def decorated_function(*args, **kwargs):
        check_auth_token(required_role=[ROLE.ADMIN])
        return f(*args, **kwargs)

    return decorated_function


def user_required(f):
    """
    Route decorator that requires the request to carry a valid auth
    token belonging to either a ``user`` or an ``admin`` principal.
    Raises ``AuthError`` (HTTP 401) otherwise.
    """

    @wraps(f)
    def decorated_function(*args, **kwargs):
        check_auth_token(required_role=["user", "admin"])
        return f(*args, **kwargs)

    return decorated_function


def check_auth_token(required_role=None):
    """
    Verify the JWT auth token carried by the current request.

    The token is read from the ``PI-Authorization`` header; for
    backwards compatibility the standard ``Authorization`` header is
    accepted as a fallback. Raises ``AuthError`` (HTTP 401) if the
    token is missing, malformed, expired, or if its role does not
    match ``required_role``.

    On success ``g.logged_in_user`` is populated with ``username``,
    ``realm`` and ``role``.

    :param required_role: a list restricting which roles may pass —
        e.g. ``["admin"]`` or ``["user", "admin"]``. ``None`` means
        either role is acceptable.
    """
    auth_token = get_auth_token_from_request()
    r = verify_auth_token(auth_token, required_role)
    g.logged_in_user = logged_in_user_from_token(r)


@jwtauth.route('/rights', methods=['GET'])
@user_required
def get_rights():
    """
    Return the token types the logged-in principal is allowed to
    enroll, computed from the active enrollment policies and the
    request's IP, user-agent and identity. The WebUI calls this
    immediately after login to render the enrollment UI.

    Requires authentication (any role).

    :reqheader PI-Authorization: JWT auth token returned by
        :http:post:`/auth`. ``Authorization`` is accepted as a
        fallback.
    :status 200: list of allowed enrollment token types in
        ``result.value``.
    """
    enroll_types = g.policy_object.ui_get_enroll_tokentypes(g.client_ip, g.logged_in_user, g.get("user_agent"))
    g.audit_object.log({"success": True})
    return send_result(enroll_types)
