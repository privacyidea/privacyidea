# (c) NetKnights GmbH 2025,  https://netknights.it
#
#  2020-02-16 Cornelius Kölbel <cornelius.koelbel@netknights.it>
#             Add QR codes for Authenticator Apps
#  2016-02-07 Cornelius Kölbel <cornelius.koelbel@netknights.it>
#             Add tokenwizard
#  2015-10-25 Cornelius Kölbel <cornelius.koelbel@netknights.it>
#             Add default token type for tokenenrollment
#  2015-09-20 Cornelius Kölbel <cornelius.koelbel@netknights.it>
#             Add decorator to sign a response
#  2015-04-03 Cornelius Kölbel <cornelius.koelbel@netknights.it>
#             Add logout time config
#  2015-03-31 Cornelius Kölbel <cornelius.koelbel@netknights.it>
#             Add postpolicy for offline information
#  2015-02-06 Cornelius Kölbel <cornelius@privacyidea.org>
#             Create this module for enabling decorators for API calls
#
#  License:  AGPLv3
#  contact:  http://www.privacyidea.org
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
# SPDX-FileCopyrightText: 2025 Paul Lettich <paul.lettich@netknights.it>
# SPDX-License-Identifier: AGPL-3.0-or-later
#
"""
These are the policy decorators as POST conditions for the API calls.
I.e. these conditions are executed after the wrapped API call.
This module uses the policy base functions from
privacyidea.lib.policy but also components from flask like g.

Wrapping the functions in a decorator class enables easy modular testing.

The functions of this module are tested in tests/test_api_lib_policy.py
"""
import copy
import datetime
import functools
import json
import logging
import re
import traceback
from collections.abc import Collection
from typing import NamedTuple, NoReturn
from urllib.parse import quote

from flask import g, current_app, Request, Response
from flask_babel import _, lazy_gettext

from privacyidea.api.lib.utils import (get_all_params, get_optional, get_optional_one_of, log_authentication,
                                      hardening_action_active)
from privacyidea.lib.conditional_access.authentication_event_types import (AuthEventType, AuthEventReason,
                                                                          build_reason_detail)
from privacyidea.lib.conditional_access.request_context import get_ca_context, claimed_ca_message
from privacyidea.config import ConfigKey
from privacyidea.lib.auth import ROLE
from privacyidea.lib.config import (get_multichallenge_enrollable_types, get_token_class, get_privacyidea_node)
from privacyidea.lib.crypto import get_sign_object
from privacyidea.lib.error import PolicyError, PrivacyIDEAError, ValidateError, UserError, TokenAdminError
from privacyidea.lib.info.rss import FETCH_DAYS
from privacyidea.lib.machine import get_auth_items
from privacyidea.lib.policy import (DEFAULT_ANDROID_APP_URL, DEFAULT_IOS_APP_URL, DEFAULT_PREFERRED_CLIENT_MODE_LIST,
                                    SCOPE, AUTOASSIGNVALUE, AUTHORIZED, SESSION_PERSISTENCE, Match)
from privacyidea.lib.remembered_device import (CookieAction, apply_cookie_action, count_user_devices,
                                               create_remembered_device, remove_idle_devices, user_identity)
from privacyidea.lib.subscriptions import (subscription_status,
                                           get_subscription,
                                           EXPIRE_MESSAGE)
from privacyidea.lib.token import get_tokens, assign_token, get_one_token, init_token, remove_token, enable_token
from privacyidea.lib.tokenclass import ChallengeSession, TokenClass
from privacyidea.lib.tokenrolloutstate import RolloutState
from privacyidea.lib.tokens.passkeytoken import PasskeyTokenClass
from privacyidea.lib.user import User
from privacyidea.lib.utils import (create_img, get_version, AUTH_RESPONSE,
                                   get_plugin_info_from_useragent, is_true, is_utf8_encodable)
from .policyhelper import get_remember_device_duration, name_conflicting_action
from .prepolicy import check_max_token_user, check_max_token_realm, fido2_enroll, rss_age, container_registration_config
from ...lib.challenge import get_challenges
from ...lib.container import (get_all_containers, init_container, init_registration, find_container_by_serial,
                              create_container_tokens_from_template, get_container_challenge_user)
from ...lib.containers.container_info import SERVER_URL, CHALLENGE_TTL, REGISTRATION_TTL, SSL_VERIFY, RegistrationState
from ...lib.policies.actions import PolicyAction
from ...lib.users.internal_user_attributes import InternalUserAttributes

log = logging.getLogger(__name__)

DEFAULT_LOGOUT_TIME = 120
DEFAULT_AUDIT_PAGE_SIZE = 10
DEFAULT_PAGE_SIZE = 15
DEFAULT_TOKENTYPE = "hotp"
DEFAULT_CONTAINER_TYPE = "generic"
DEFAULT_TIMEOUT_ACTION = "lockscreen"
DEFAULT_SESSION_PERSISTENCE = SESSION_PERSISTENCE.TAB
DEFAULT_POLICY_TEMPLATE_URL = "/static/policy-templates/"
BODY_TEMPLATE = lazy_gettext("""
<--- Please describe your Problem in detail --->

<--- Please provide as much additional information as possible --->

privacyIDEA Version: {version}
Subscriber: {subscriber_name}
Subscriptions: {subscriptions}
""")


class postpolicy:
    """
    Decorator that allows one to call a specific function after the decorated
    function.
    The postpolicy decorator is to be used in the API calls.
    """

    def __init__(self, function: callable, request: Request):
        """
        :param function: This is the policy function the is to be called
        :type function: function
        :param request: The original request object, that needs to be passed
        :type request: Request Object
        """
        if request is None:
            # A missing request is not a usable default: policy functions
            # match on request.User, so a silently-None request disables
            # every user/realm-scoped condition of the wrapped policy
            # function instead of raising.
            raise ValueError(f"postpolicy({function.__name__}, ...) requires a request to be passed explicitly.")
        self.request = request
        self.function = function

    def __call__(self, wrapped_function):
        """
        This decorates the given function. The postpolicy decorator is ment
        for API functions on the API level.
        The wrapped_function should return a response object.

        :param wrapped_function: The function, that is decorated.
        :type wrapped_function: API function
        :return: Response object
        """

        @functools.wraps(wrapped_function)
        def policy_wrapper(*args, **kwds):
            response = wrapped_function(*args, **kwds)
            return self.function(self.request, response, *args, **kwds)

        return policy_wrapper


def remove_new_token_on_error(function: callable) -> callable:
    """
    Wraps a post-policy function of the /token/init endpoint. If the policy function raises an error, a token that was
    created by the request is deleted, so that it does not stay active without the enrollment policies applied. A
    token that existed before the request (rollover, second step of a 2step enrollment or verify enrollment) is not
    deleted but disabled, because it may already carry the new key. The endpoint stores the token returned by
    init_token in g.enrolled_token, its attribute newly_created tells whether the request created it. The error is
    raised again.

    :param function: The post-policy function to wrap
    :return: The wrapped post-policy function
    """

    @functools.wraps(function)
    def policy_wrapper(request, response, *args, **kwds):
        try:
            return function(request, response, *args, **kwds)
        except Exception:
            token = g.get("enrolled_token")
            if token:
                serial = token.get_serial()
                try:
                    if token.newly_created:
                        log.warning(f"Post-policy {function.__name__} failed, deleting the new token {serial}.")
                        remove_token(serial=serial)
                    else:
                        log.warning(f"Post-policy {function.__name__} failed, disabling the existing token {serial}.")
                        enable_token(serial, enable=False)
                except Exception as ex:
                    # The error of the policy is returned to the client, not the error of the removal or disabling
                    log.warning(f"Failed to handle the token {serial} after the failed post-policy: {ex}")
                    log.debug(traceback.format_exc())
            raise

    return policy_wrapper


class postrequest:
    """
    Decorator that is supposed to be used with after_request.
    """

    def __init__(self, function: callable, request: Request):
        """
        :param function: This is the policy function the is to be called
        :type function: function
        :param request: The original request object, that needs to be passed
        :type request: Request Object
        """
        if request is None:
            # A missing request is not a usable default: policy functions
            # match on request.User, so a silently-None request disables
            # every user/realm-scoped condition of the wrapped policy
            # function instead of raising.
            raise ValueError(f"postrequest({function.__name__}, ...) requires request= to be passed explicitly.")
        self.request = request
        self.function = function

    def __call__(self, wrapped_function):
        @functools.wraps(wrapped_function)
        def policy_wrapper(*args, **kwds):
            response = wrapped_function(*args, **kwds)
            return self.function(self.request, response, **kwds)

        return policy_wrapper


def sign_response(request, response):
    """
    This decorator is used to sign the response. It adds the nonce from the
    request, if it exists and adds the nonce and the signature to the response.

    .. note:: This only works for JSON responses. So if we fail to decode the
       JSON, we just pass on.

    The usual way to use it is to wrap the after_request, so that we can also
    sign errors, like this::

        @postrequest(sign_response, request=request)
        def after_request(response):
            ...

    :param request: The Request object
    :param response: The Response object
    """
    if current_app.config.get(ConfigKey.NO_RESPONSE_SIGN):
        return response

    private_key_file = current_app.config.get(ConfigKey.AUDIT_KEY_PRIVATE)

    # Disable the costly checking of private RSA keys when loading them.
    check_private_key = not current_app.config.get(ConfigKey.RESPONSE_NO_PRIVATE_KEY_CHECK, False)
    try:
        sign_object = get_sign_object(private_key_file, check_private_key=check_private_key)
    except (OSError, ValueError, TypeError) as e:
        log.info('Could not load private key from '
                 f'file {private_key_file!s}: {e!r}!')
        log.debug(traceback.format_exc())
        return response

    # Save the request data. This runs in the after-request path, so it must
    # never raise: a malformed request body (e.g. invalid JSON) makes
    # get_all_params() raise a BadRequest, which would otherwise abort response
    # finalization. We only need the request data to echo back the nonce, so
    # fall back to no params (and thus no nonce) instead.
    try:
        g.request_data = get_all_params(request)
    except Exception as exx:
        log.debug(f"Could not read request params while signing the response: {exx!s}")
        g.request_data = {}
    request.all_data = copy.deepcopy(g.request_data)
    # response can be either a Response object or a Tuple (Response, ErrorID)
    response_value = 200
    response_is_tuple = False
    if type(response).__name__ == "tuple":
        response_is_tuple = True
        response_value = response[1]
        response_object = response[0]
    else:
        response_object = response
    if response_object.is_json:
        content = response_object.json
        nonce = request.all_data.get("nonce")
        if nonce:
            content["nonce"] = nonce

        content["signature"] = sign_object.sign(json.dumps(content, sort_keys=True))
        response_object.set_data(json.dumps(content, sort_keys=True))
    else:
        # The response.data is no JSON (but CSV or policy export)
        # We do no signing in this case.
        log.info("We only sign JSON response data.")

    if response_is_tuple:
        resp = (response_object, response_value)
    else:
        resp = response_object
    return resp


def strip_version_from_response(response, strip_nested=False):
    """
    Remove the version information from a JSON response in place.

    Always removes the top-level ``version`` and ``versionnumber`` fields. When
    ``strip_nested`` is set, also removes ``privacyideaVersionNumber`` from the
    nested ``result.value`` (used by the /config endpoint). A non-JSON body or a
    non-dict top-level body is a no-op, so this never raises a 500 out of an
    after_request handler. The (potentially large) body is only re-serialized
    when something was actually removed.

    :param response: the response object to rewrite
    :param strip_nested: also strip the nested privacyideaVersionNumber
    :return: True if any field was removed
    """
    if not response.is_json:
        return False
    content = response.json
    if not isinstance(content, dict):
        return False
    removed = content.pop("version", None) is not None
    removed = content.pop("versionnumber", None) is not None or removed
    if strip_nested:
        result = content.get("result")
        if isinstance(result, dict) and isinstance(result.get("value"), dict):
            removed = result["value"].pop("privacyideaVersionNumber", None) is not None or removed
    if removed:
        response.set_data(json.dumps(content))
    return removed


def hide_version(request, response):
    """
    This policy function is used as a postrequest decorator.
    If the policy action HIDE_VERSION is set in the HARDENING scope,
    the version and versionnumber fields are removed from JSON responses
    for unauthenticated requests (before login). Authenticated users
    will still see the version number.

    :param request: The request object
    :param response: The response object
    :return: The (maybe modified) response
    """
    # Only hide the version for unauthenticated requests
    logged_in_user = getattr(g, "logged_in_user", None)
    if logged_in_user:
        return response

    if response.is_json and hardening_action_active(g, request, PolicyAction.HIDE_VERSION):
        strip_version_from_response(response, strip_nested=True)
    return response


def _reject_not_authorized(request: Request, reason: AuthEventReason, policies: list[str],
                           error: PrivacyIDEAError, serial: str | None = None) -> NoReturn:
    """
    Refuse the request with *error*, classified as ``NOT_AUTHORIZED`` for *reason* by the authorization *policies*
    that refused it.

    The staged event is corrected where there is one, else an event is logged. Nothing is classified when conditional
    access already turned the request away before any token logic ran: its rejection row already records why, and a
    NOT_AUTHORIZED row here would bury that reason and hand the conditional-access counters an attempt the lock itself
    produced.

    The staged event is replaced even when it records a failed authentication, e.g. a wrong OTP for a token whose
    type the tokentype policy does not allow: the request is answered with the policy's refusal rather than with the
    failure, and the log records what the client received. The per-token findings, e.g. the wrong OTP, stay in the
    reason detail. :func:`~privacyidea.api.before_after.record_post_authentication_failure` keeps a failure's type
    instead, because the error it handles is unexpected and says nothing about the request, while this refusal is a
    deliberate decision about it.

    Classifying and raising are one step, so the event is marked as answered by this very error (see
    ``rejected_by_post_policy``) only when that error is the response.

    :param request: the request object
    :param reason: why the policies refused the request
    :param policies: the names of the policies that refused the request
    :param error: the error the request is refused with
    :param serial: the serial for the event that is logged when nothing is staged
    :raises PrivacyIDEAError: *error*, always
    """
    context = get_ca_context()
    if not context.rejected_by_conditional_access:
        # Name the policies: with several authorization policies in play, "which rule do I have to change" is the
        # whole question the log has to answer.
        reason_detail = build_reason_detail(policies=policies)
        if context.amendable is not None:
            # The detail is merged, so the per-serial reasons the token layer recorded survive alongside the policy
            # that overrode them. The policy applies whatever the tokens looked like, so it *replaces* the token
            # layer's reasons rather than joining them: it is the one thing to act on now.
            context.reclassify(AuthEventType.NOT_AUTHORIZED, reasons=[reason], reason_detail=reason_detail)
        else:
            # The transaction of the request, so that a filter by transaction also finds the refusal
            log_authentication(AuthEventType.NOT_AUTHORIZED, request, user=request.User, reasons=[reason],
                               reason_detail=reason_detail, serial=serial,
                               transaction_id=get_optional_one_of(getattr(request, "all_data", None) or {},
                                                                  ["transaction_id", "state"]))
        context.rejected_by_post_policy = True
    raise error


def _policy_names(action_values: dict) -> list[str]:
    """The names of the policies behind *action_values* (see ``Match.action_values``), each once, in order."""
    return list(dict.fromkeys(name for names in action_values.values() for name in names))


def check_tokentype(request, response):
    """
    This policy function is to be used in a decorator of an API function.
    It checks, if the token, that was used in the API call is of a type that
    is allowed to be used.

    If not, a PolicyException is raised.

    :param request: The request object
    :param response: The response of the decorated function
    :type response: Response object
    :return: A new (maybe modified) response
    """
    token_type = response.json.get("detail", {}).get("type")
    if not hasattr(request, "User"):
        raise PolicyError("No user object in request, unable to perform check_tokentype!")
    user = request.User
    allowed_token_types = Match.user(g, scope=SCOPE.AUTHZ, action=PolicyAction.TOKENTYPE,
                                     user_object=user).action_values(unique=False)
    if token_type and allowed_token_types and token_type not in allowed_token_types:
        # If we have tokentype policies, but the tokentype is not allowed, we raise an exception
        g.audit_object.log({"action_detail": f"Tokentype {token_type!r} not allowed for authentication"})
        _reject_not_authorized(request, AuthEventReason.TOKENTYPE_NOT_ALLOWED, _policy_names(allowed_token_types),
                               PolicyError("Tokentype not allowed for authentication!"))
    return response


def check_serial(request, response):
    """
    This policy function is to be used in a decorator of an API function.
    It checks, if the token, that was used in the API call has a serial
    number that is allowed to be used.

    If not, a PolicyException is raised.

    :param request: The request object
    :param response: The response of the decorated function
    :type response: Response object
    :return: A new (maybe modified) response
    """
    serial = response.json.get("detail", {}).get("serial")
    # get the serials from a policy definition
    allowed_serials = Match.action_only(g, scope=SCOPE.AUTHZ, action=PolicyAction.SERIAL).action_values(unique=False)

    if serial and not serial_allowed(serial, allowed_serials):
        g.audit_object.log({"action_detail": "Serial is not allowed for authentication!"})
        # Raises the error
        _reject_not_authorized(request, AuthEventReason.SERIAL_NOT_ALLOWED, _policy_names(allowed_serials),
                               PolicyError("Serial is not allowed for authentication!"))
    return response


def serial_allowed(serial: str, allowed_serials: Collection[str]) -> bool:
    """
    Whether the serial matches one of the regular expressions of the authz ``serial`` policies. Without such a
    policy, every serial is allowed.

    :param serial: the serial of the token
    :param allowed_serials: the values of the matching ``serial`` policies
    """
    return not allowed_serials or any(re.search(allowed_serial, serial) for allowed_serial in allowed_serials)


def tokeninfo_mismatch(token: TokenClass, tokeninfo_policy: Collection[str]) -> tuple[str, str, str, str] | None:
    """
    The first value of the authz ``tokeninfo`` policies (``key/<regexp>/``) that the tokeninfo of the token does not
    match. A value of another form is logged and skipped.

    :param token: the token to check
    :param tokeninfo_policy: the values of the matching ``tokeninfo`` policies
    :return: the first policy value it does not match, with its key, its regular expression and the token's value, or
        None if it matches all of them
    """
    for tokeninfo_pol in tokeninfo_policy:
        try:
            key, regex, _r = tokeninfo_pol.split("/")
        except ValueError:
            log.warning(f"Invalid tokeninfo policy: {tokeninfo_pol!s}")
            continue
        value = token.get_tokeninfo(key, "")
        if not re.search(regex, value):
            return tokeninfo_pol, key, regex, value
        log.debug(f"Regular expression {regex!s} matches the tokeninfo field {key!s}.")
    return None


def check_tokeninfo(request, response):
    """
    This policy function is used as a decorator for the validate API.
    It checks after a successful authentication if the token has a matching
    tokeninfo field. If it does not match, authorization is denied. Then
    a PolicyException is raised.

    :param request: The request object
    :param response: The response of the decorated function
    :type response: Response object
    :return: A new modified response
    """
    serial = response.json.get("detail", {}).get("serial")

    if serial:
        tokeninfo_policy = (Match.action_only(g, scope=SCOPE.AUTHZ, action=PolicyAction.TOKENINFO)
                            .action_values(unique=False, allow_white_space_in_action=True))
        if tokeninfo_policy:
            tokens = get_tokens(serial=serial)
            if len(tokens) == 1:
                mismatch = tokeninfo_mismatch(tokens[0], tokeninfo_policy)
                if mismatch:
                    tokeninfo_pol, key, regex, value = mismatch
                    log.info(f"Tokeninfo field {key!s} with contents {value!s} "
                             f"does not match {regex!s}")
                    # Raises the error
                    _reject_not_authorized(request, AuthEventReason.TOKENINFO_MISMATCH,
                                           tokeninfo_policy[tokeninfo_pol],
                                           PolicyError(f"Tokeninfo field {key!s} with contents does not"
                                                       " match regular expression."))

    return response


def no_detail_on_success(request, response):
    """
    This policy function is used with the AUTHZ scope.
    If the boolean value no_detail_on_success is set,
    the details will be stripped if
    the authentication request was successful.

    :param request:
    :param response:
    :return:
    """
    content = response.json

    # get the serials from a policy definition
    policy = Match.action_only(g, scope=SCOPE.AUTHZ, action=PolicyAction.NODETAILSUCCESS).policies(
        write_to_audit_log=False)
    if policy and content.get("result", {}).get("value"):
        # The policy was set, we need to strip the details, if the
        # authentication was successful. (value=true)
        # None assures that we do not get an error, if "detail" does not exist.
        # TODO: This would strip away the details for challenge-response
        #  authentication for the /auth endpoint since it contains a
        #  dictionary in result->value
        content.pop("detail", None)
        response.set_data(json.dumps(content))
        g.audit_object.add_policy({p.get("name") for p in policy})

    return response


def preferred_client_mode(request, response):
    """
    This policy function is used to add the preferred client mode.
    The admin can set the list of client modes in the policy in the
    same order as he preferred them. The function will pick the first
    client mode from the list, that is also in the multichallenge and
    set it as preferred_client_mode

    :param request:
    :param response:
    :return:
    """
    content = response.json
    user = request.User

    # get the preferred client mode from a policy definition
    preferred_client_mode_pol = Match.user(g, scope=SCOPE.AUTH, action=PolicyAction.PREFERREDCLIENTMODE,
                                           user_object=user).action_values(allow_white_space_in_action=True,
                                                                           unique=True)
    if preferred_client_mode_pol:
        # Split at whitespaces and strip
        preferred_client_mode_list = str.split(list(preferred_client_mode_pol)[0])
    else:
        preferred_client_mode_list = DEFAULT_PREFERRED_CLIENT_MODE_LIST

    # check policy if client mode per user shall be used. This is an opt-in toggle,
    # so use enforced()/any() rather than the fail-open allowed(), which would
    # enable it by default on any system without auth policies defined at all.
    client_mode_per_user_pol = Match.user(g, scope=SCOPE.AUTH, action=PolicyAction.CLIENT_MODE_PER_USER,
                                          user_object=user).enforced()
    last_used_token_type = None
    if client_mode_per_user_pol:
        user_agent, __, __ = get_plugin_info_from_useragent(request.user_agent.string)
        last_used_map = user.internal_attributes.get(InternalUserAttributes.LAST_USED_TOKEN) or {}
        last_used_token_type = last_used_map.get(user_agent)

    if content.get("detail"):
        detail = content.get("detail")
        if detail.get("multi_challenge"):
            multi_challenge = detail.get("multi_challenge")

            # First, try to use the users' preferred token type
            preferred = None
            if last_used_token_type:
                for challenge in multi_challenge:
                    if challenge.get('type') == last_used_token_type:
                        preferred = challenge.get('client_mode')
                        content.setdefault("detail", {})["preferred_client_mode"] = preferred
                        break

            if not preferred:
                # User preferred_client_mode not found, check the policy
                client_modes = [x.get('client_mode') for x in multi_challenge]
                try:
                    preferred = [x for x in preferred_client_mode_list if x in client_modes][0]
                    content.setdefault("detail", {})["preferred_client_mode"] = preferred
                except IndexError as err:
                    content.setdefault("detail", {})["preferred_client_mode"] = 'interactive'
                    log.error('There was no acceptable client mode in the multi-challenge list. '
                              'The preferred client mode is set to "interactive". '
                              f'Please check Your policy ({preferred_client_mode_list}). '
                              f'Error: {err} ')
                except Exception as err:  # pragma no cover
                    content.setdefault("detail", {})["preferred_client_mode"] = 'interactive'
                    log.error('Something went wrong during setting the preferred '
                              f'client mode. Error: {err}')

    response.set_data(json.dumps(content))
    return response


def add_user_detail_to_response(request, response):
    """
    This policy decorated is used in the AUTHZ scope.
    If the boolean value add_user_in_response is set,
    the details will contain a dictionary "user" with all user details.

    :param request:
    :param response:
    :return:
    """
    content = response.json

    # Check for ADD USER IN RESPONSE
    policy = (Match.user(g, scope=SCOPE.AUTHZ, action=PolicyAction.ADDUSERINRESPONSE, user_object=request.User)
              .policies(write_to_audit_log=False))
    if policy and content.get("result", {}).get("authentication") == AUTH_RESPONSE.ACCEPT and request.User:
        # The policy was set, we need to add the user details
        ui = request.User.info.copy()
        ui["password"] = ""  # nosec B105 # Hide a potential password
        for key, value in ui.items():
            if isinstance(value, datetime.datetime):
                ui[key] = str(value)
        content.setdefault("detail", {})["user"] = ui
        g.audit_object.add_policy({p.get("name") for p in policy})

    # Check for ADD RESOLVER IN RESPONSE
    policy = (Match.user(g, scope=SCOPE.AUTHZ, action=PolicyAction.ADDRESOLVERINRESPONSE, user_object=request.User)
              .policies(write_to_audit_log=False))
    if policy and content.get("result", {}).get("value") and request.User:
        # The policy was set, we need to add the resolver and the realm
        content.setdefault("detail", {})["user-resolver"] = request.User.resolver
        content["detail"]["user-realm"] = request.User.realm
        g.audit_object.add_policy({p.get("name") for p in policy})

    response.set_data(json.dumps(content))
    return response


def no_detail_on_fail(request, response):
    """
    This policy function is used with the AUTHZ scope.
    If the boolean value no_detail_on_fail is set,
    the details will be stripped if
    the authentication request failed.

    A conditional-access message is the one thing that survives, exactly as it survives
    :func:`hide_specific_error_message`: this action strips what privacyIDEA volunteers about the attempt, whereas
    that message is something an admin either wrote on a stage or turned on by policy. Without this a lock would
    say nothing on the very requests it refuses.

    Read from the claim (:func:`~privacyidea.lib.conditional_access.request_context.claimed_ca_message`) rather than
    from the response body: the gate builds its rejection inside the decorator stack, so the claim is what carries
    the configured wording across this strip.

    :param request:
    :param response:
    :return:
    """
    # Guarded like hide_specific_error_message, so this is safe wherever it sits: construct_radius_response
    # replaces the body with a non-JSON one, and Response.json is then None rather than a dict.
    if not response or not response.json:
        return response
    content = response.json

    # get the serials from a policy definition
    detail_policy = (Match.action_only(g, scope=SCOPE.AUTHZ, action=PolicyAction.NODETAILFAIL)
                     .policies(write_to_audit_log=False))
    if detail_policy and content.get("result", {}).get("value") is False:
        # The policy was set, we need to strip the details, if the
        # authentication failed. (value=False)
        # TODO: this strips away possible transactions ids during a
        #  challenge-response authentication. We should consider the
        #  result->authentication entry and only strip away possible user information
        ca_message = claimed_ca_message()
        if ca_message:
            content["detail"] = {"message": ca_message}
        else:
            del content["detail"]
        response.set_data(json.dumps(content))
        g.audit_object.add_policy({p.get("name") for p in detail_policy})

    return response


def save_pin_change(request, response, serial=None):
    """
    This policy function checks if the next_pin_change date should be
    stored in the tokeninfo table.

    1. Check scope:enrollment and
       ACTION.CHANGE_PIN_FIRST_USE.
       This action is used, when the administrator enrolls a token or sets a PIN

    2. Check scope:enrollment and
       ACTION.CHANGE_PIN_EVERY is used, if the user changes the PIN.

    This function decorates /token/init and /token/setpin. The parameter
    "pin" and "otppin" is investigated.

    :param request:
    :param response:
    :param serial:
    :return:
    """
    serial = serial or request.all_data.get("serial")
    if not serial:
        # No serial in request, so we look into the response
        serial = response.json.get("detail", {}).get("serial")
    if not serial:
        log.error("Can not determine serial number. Have no idea of any "
                  "realm!")
    else:
        token = get_one_token(serial=serial, silent_fail=True)

        if g.logged_in_user.get("role") == ROLE.ADMIN:
            policy = Match.token(g, scope=SCOPE.ENROLL, action=PolicyAction.CHANGE_PIN_FIRST_USE,
                                 token=token).policies()
            if policy:
                token.set_next_pin_change(diff="0d")

        elif g.logged_in_user.get("role") == ROLE.USER:
            # Check for parameter "pin" or "otppin".
            otppin = request.all_data.get("otppin")
            pin = request.all_data.get("pin")
            # The user sets a pin or enrolls a token. -> delete the pin_change
            if otppin or pin:
                token.remove_tokeninfo("next_pin_change")

                # If there is a change_pin_every policy, we need to set the PIN anew.
                policy = Match.token(g, scope=SCOPE.ENROLL, action=PolicyAction.CHANGE_PIN_EVERY,
                                     token=token).action_values(unique=True)
                if policy:
                    token.set_next_pin_change(diff=list(policy)[0])

    # we do not modify the response!
    return response


def offline_info(request, response):
    """
    This decorator is used with the function /validate/check.
    It is not triggered by an ordinary policy but by a MachineToken definition.
    If for the given Token an offline application is defined, the hashes of OTP values or FIDO2 credential information
    is added to the response.

    """
    content = response.json
    # check if the authentication was successful
    if content.get("result").get("value") is True and g.client_ip:
        # check if there is a MachineToken definition
        serial = content.get("detail", {}).get("serial")
        if serial:
            try:
                auth_items = get_auth_items(serial=serial, application="offline",
                                            challenge=request.all_data.get("pass"),
                                            user_agent=request.user_agent.string)
                if auth_items:
                    content["auth_items"] = auth_items
                    response.set_data(json.dumps(content))
            except Exception as exx:
                log.info(exx)
    return response


def get_webui_settings(request, response):
    """
    This decorator is used in the /auth API to add configuration information
    like the logout_time or the policy_template_url to the response.

    :param request: flask request object
    :param response: flask response object
    :return: the response
    """
    content = response.json
    # If the authentication was successful (and not a challenge request), add the settings to the result
    if content.get("result").get("status") and isinstance(content.get("result").get("value"), dict):
        role = content.get("result").get("value").get("role")
        username = content.get("result").get("value").get("username")
        realm = content.get("result").get("value").get("realm")

        # Usually the user is already resolved in the request, except for local admins
        user = request.User if not request.User.is_empty() else None

        # At this point the logged-in user is not necessarily a user object. It can
        # also be a local admin.
        logout_time_pol = Match.generic(g, scope=SCOPE.WEBUI, action=PolicyAction.LOGOUTTIME, user_object=user,
                                        user=username, realm=realm).action_values(unique=True)
        timeout_action_pol = Match.generic(g, scope=SCOPE.WEBUI, action=PolicyAction.TIMEOUT_ACTION, user_object=user,
                                           user=username, realm=realm).action_values(unique=True)
        session_persistence_pol = Match.generic(g, scope=SCOPE.WEBUI, action=PolicyAction.SESSION_PERSISTENCE,
                                                user_object=user, user=username,
                                                realm=realm).action_values(unique=True)
        audit_page_size_pol = Match.generic(g, scope=SCOPE.WEBUI, action=PolicyAction.AUDITPAGESIZE, user_object=user,
                                            user=username, realm=realm).action_values(unique=True)
        token_page_size_pol = Match.generic(g, scope=SCOPE.WEBUI, action=PolicyAction.TOKENPAGESIZE, user_object=user,
                                            user=username, realm=realm).action_values(unique=True)
        user_page_size_pol = Match.generic(g, scope=SCOPE.WEBUI, action=PolicyAction.USERPAGESIZE, user_object=user,
                                           user=username, realm=realm).action_values(unique=True)
        token_wizard_2nd = bool(role == ROLE.USER
                                and Match.generic(g, scope=SCOPE.WEBUI, action=PolicyAction.TOKENWIZARD2ND,
                                                  user_object=user,
                                                  user=username, realm=realm).policies())
        admin_dashboard = (role == ROLE.ADMIN
                           and Match.generic(g, scope=SCOPE.WEBUI, action=PolicyAction.ADMIN_DASHBOARD,
                                             user_object=user,
                                             user=username, realm=realm).any())
        token_rollover = Match.generic(g, scope=SCOPE.WEBUI, action=PolicyAction.TOKENROLLOVER, user_object=user,
                                       user=username, realm=realm).action_values(unique=False)
        token_wizard = False
        dialog_no_token = False
        container_wizard = {"enabled": False}
        if role == ROLE.USER:
            user_token_num = get_tokens(user=user, count=True)
            token_wizard_pol = Match.user(g, scope=SCOPE.WEBUI, action=PolicyAction.TOKENWIZARD, user_object=user).any()
            # We also need to check, if the user has no tokens assigned.
            # If the user has no tokens, we run the wizard. If the user
            # already has tokens, we do not run the wizard.
            token_wizard = token_wizard_pol and (user_token_num == 0)

            dialog_no_token_pol = Match.user(g, scope=SCOPE.WEBUI, action=PolicyAction.DIALOG_NO_TOKEN,
                                             user_object=user).any()
            dialog_no_token = dialog_no_token_pol and (user_token_num == 0)
            # This only works for users, because the value of the policy does not change while logged in.
            if Match.user(g, SCOPE.USER, "indexedsecret_force_attribute", user).action_values(unique=False):
                content["result"]["value"]["indexedsecret_force_attribute"] = 1

            user_container = get_all_containers(user=user, page=1, pagesize=1)
            if user_container["count"] == 0:
                container_wizard_type_policy = Match.user(g, SCOPE.WEBUI, PolicyAction.CONTAINER_WIZARD_TYPE,
                                                          user_object=user).action_values(unique=True)
                if container_wizard_type_policy:
                    container_wizard_type = list(container_wizard_type_policy.keys())[0]
                    container_wizard_template_policy = Match.user(g, SCOPE.WEBUI,
                                                                  PolicyAction.CONTAINER_WIZARD_TEMPLATE,
                                                                  user_object=user).action_values(unique=True)
                    if container_wizard_template_policy:
                        template = list(container_wizard_template_policy.keys())[0]
                        # The template policy contains the name and the type: Extract only the name
                        container_wizard_template = template.split(f"({container_wizard_type})")[0]
                    else:
                        container_wizard_template = None
                    container_wizard_registration = Match.user(g, SCOPE.WEBUI,
                                                               PolicyAction.CONTAINER_WIZARD_REGISTRATION,
                                                               user_object=user).any()
                    container_wizard = {"enabled": True, "type": container_wizard_type,
                                        "template": container_wizard_template,
                                        "registration": container_wizard_registration}

        user_details_pol = Match.generic(g, scope=SCOPE.WEBUI, action=PolicyAction.USERDETAILS, user_object=user,
                                         user=username, realm=realm).policies()
        search_on_enter = Match.generic(g, scope=SCOPE.WEBUI, action=PolicyAction.SEARCH_ON_ENTER, user_object=user,
                                        user=username, realm=realm).policies()
        hide_welcome = Match.generic(g, scope=SCOPE.WEBUI, action=PolicyAction.HIDE_WELCOME, user_object=user,
                                     user=username, realm=realm).any()
        hide_buttons = Match.generic(g, scope=SCOPE.WEBUI, action=PolicyAction.HIDE_BUTTONS, user_object=user,
                                     user=username, realm=realm).any()
        deletion_confirmation = Match.generic(g, scope=SCOPE.WEBUI, action=PolicyAction.DELETION_CONFIRMATION,
                                              user_object=user, user=username, realm=realm).any()
        default_tokentype_pol = Match.generic(g, scope=SCOPE.WEBUI, action=PolicyAction.DEFAULT_TOKENTYPE,
                                              user_object=user,
                                              user=username, realm=realm).action_values(unique=True)
        default_container_type_pol = Match.generic(g, scope=SCOPE.WEBUI, action=PolicyAction.DEFAULT_CONTAINER_TYPE,
                                                   user_object=user, user=username,
                                                   realm=realm).action_values(unique=True)
        show_seed = Match.generic(g, scope=SCOPE.WEBUI, action=PolicyAction.SHOW_SEED, user_object=user,
                                  user=username, realm=realm).any()
        show_node = Match.generic(g, scope=SCOPE.WEBUI, action=PolicyAction.SHOW_NODE, realm=realm,
                                  user_object=user).any()
        qr_ios_authenticator = Match.generic(g, scope=SCOPE.WEBUI, action=PolicyAction.SHOW_IOS_AUTHENTICATOR,
                                             user_object=user, user=username, realm=realm).any()
        qr_android_authenticator = Match.generic(g, scope=SCOPE.WEBUI, action=PolicyAction.SHOW_ANDROID_AUTHENTICATOR,
                                                 user_object=user, user=username, realm=realm).any()
        qr_custom_authenticator_url = Match.generic(g, scope=SCOPE.WEBUI, action=PolicyAction.SHOW_CUSTOM_AUTHENTICATOR,
                                                    user_object=user, user=username,
                                                    realm=realm).action_values(unique=True)
        logout_redirect_url_pol = Match.generic(g, scope=SCOPE.WEBUI, action=PolicyAction.LOGOUT_REDIRECT,
                                                user_object=user,
                                                user=username, realm=realm).action_values(unique=True)
        require_description = Match.generic(g, scope=SCOPE.ENROLL, action=PolicyAction.REQUIRE_DESCRIPTION,
                                            user_object=user,
                                            user=username, realm=realm).action_values(unique=False)

        qr_url_android = DEFAULT_ANDROID_APP_URL if qr_android_authenticator else None
        qr_url_ios = DEFAULT_IOS_APP_URL if qr_ios_authenticator else None
        qr_url_custom = list(qr_custom_authenticator_url)[0] if qr_custom_authenticator_url else None
        qr_image_android = create_img(qr_url_android) if qr_url_android else None
        qr_image_ios = create_img(qr_url_ios) if qr_url_ios else None
        qr_image_custom = create_img(qr_url_custom) if qr_url_custom else None
        audit_page_size = DEFAULT_AUDIT_PAGE_SIZE
        token_page_size = DEFAULT_PAGE_SIZE
        user_page_size = DEFAULT_PAGE_SIZE
        # The WebUI compares these with the token types as privacyIDEA stores them, that is in lower case
        require_description = [token_type.lower() for token_type in require_description.keys()]
        default_tokentype = DEFAULT_TOKENTYPE
        default_container_type = DEFAULT_CONTAINER_TYPE
        logout_redirect_url = ""
        if len(audit_page_size_pol) == 1:
            audit_page_size = int(list(audit_page_size_pol)[0])
        if len(token_page_size_pol) == 1:
            token_page_size = int(list(token_page_size_pol)[0])
        if len(user_page_size_pol) == 1:
            user_page_size = int(list(user_page_size_pol)[0])
        if len(default_tokentype_pol) == 1:
            default_tokentype = list(default_tokentype_pol)[0]
        if len(default_container_type_pol) == 1:
            default_container_type = list(default_container_type_pol)[0]
        if len(logout_redirect_url_pol) == 1:
            logout_redirect_url = list(logout_redirect_url_pol)[0]

        logout_time = DEFAULT_LOGOUT_TIME
        if len(logout_time_pol) == 1:
            logout_time = int(list(logout_time_pol)[0])

        timeout_action = DEFAULT_TIMEOUT_ACTION
        if len(timeout_action_pol) == 1:
            timeout_action = list(timeout_action_pol)[0]

        # The WebUI stores its bearer token in the browser storage this value selects, so it is
        # the deployment's decision, not the user's: a session that outlives the tab it was
        # opened in leaves the token on disk until the JWT expires.
        session_persistence = DEFAULT_SESSION_PERSISTENCE
        if len(session_persistence_pol) == 1:
            session_persistence = list(session_persistence_pol)[0]

        policy_template_url_pol = Match.action_only(g, scope=SCOPE.WEBUI,
                                                    action=PolicyAction.POLICYTEMPLATEURL).action_values(unique=True)
        policy_template_url = DEFAULT_POLICY_TEMPLATE_URL
        if len(policy_template_url_pol) == 1:
            policy_template_url = list(policy_template_url_pol)[0]

        indexed_preset_attribute = Match.realm(g, scope=SCOPE.WEBUI, action="indexedsecret_preset_attribute",
                                               realm=realm).action_values(unique=True)
        if len(indexed_preset_attribute) == 1:
            content["result"]["value"]["indexedsecret_preset_attribute"] = list(indexed_preset_attribute)[0]

        content["result"]["value"]["logout_time"] = logout_time
        content["result"]["value"]["audit_page_size"] = audit_page_size
        content["result"]["value"]["token_page_size"] = token_page_size
        content["result"]["value"]["user_page_size"] = user_page_size
        content["result"]["value"]["policy_template_url"] = policy_template_url
        content["result"]["value"]["default_tokentype"] = default_tokentype
        content["result"]["value"]["default_container_type"] = default_container_type
        content["result"]["value"]["user_details"] = len(user_details_pol) > 0
        content["result"]["value"]["token_wizard"] = token_wizard
        content["result"]["value"]["token_wizard_2nd"] = token_wizard_2nd
        content["result"]["value"]["admin_dashboard"] = admin_dashboard
        content["result"]["value"]["dialog_no_token"] = dialog_no_token
        content["result"]["value"]["search_on_enter"] = len(search_on_enter) > 0
        content["result"]["value"]["timeout_action"] = timeout_action
        content["result"]["value"]["session_persistence"] = session_persistence
        content["result"]["value"]["token_rollover"] = token_rollover
        content["result"]["value"]["hide_welcome"] = hide_welcome
        content["result"]["value"]["hide_buttons"] = hide_buttons
        content["result"]["value"]["deletion_confirmation"] = deletion_confirmation
        content["result"]["value"]["show_seed"] = show_seed
        content["result"]["value"]["show_node"] = get_privacyidea_node() if show_node else ""
        subscription_state = subscription_status()
        content["result"]["value"]["subscription_status"] = subscription_state
        content["result"]["value"]["qr_image_android"] = qr_image_android
        content["result"]["value"]["qr_image_ios"] = qr_image_ios
        content["result"]["value"]["qr_image_custom"] = qr_image_custom
        content["result"]["value"]["qr_url_android"] = qr_url_android
        content["result"]["value"]["qr_url_ios"] = qr_url_ios
        content["result"]["value"]["qr_url_custom"] = qr_url_custom
        content["result"]["value"]["logout_redirect_url"] = logout_redirect_url
        content["result"]["value"]["require_description"] = require_description
        rss_age(request, None)
        content["result"]["value"]["rss_age"] = request.all_data.get("rss_age", FETCH_DAYS)
        content["result"]["value"]["container_wizard"] = container_wizard

        if role == ROLE.ADMIN:
            # Any subscription, also one of a plugin or one that expired, means that the system has support. The
            # WebUI then addresses the email with the system documentation to the support.
            content["result"]["value"]["has_subscription"] = len(get_subscription()) > 0
            # Add a support mailto, for administrators with systemwrite rights.
            subscriptions = get_subscription("privacyidea")
            if len(subscriptions) == 1:
                subscription = subscriptions[0]
                version = get_version()
                # State 2 is what subscription_status() reports when the subscription no
                # longer holds, so the support mail is addressed at that. It was checked
                # above already; checking again would run the user count a second time.
                subject = EXPIRE_MESSAGE if subscription_state == 2 else f"Problem with {version!s}"
                # Check policy, if the admin is allowed to save config. This is a genuine
                # permission check: an admin on a system without admin policies effectively
                # has systemwrite rights, so the fail-open allowed() is intended here.
                action_allowed = Match.generic(g, scope=role,
                                               action=PolicyAction.SYSTEMWRITE,
                                               adminuser=username,
                                               adminrealm=realm).allowed()
                if action_allowed:
                    body = str(BODY_TEMPLATE).format(subscriptions=subscriptions,
                                                     version=version,
                                                     subscriber_name=subscription.get("for_name"))

                    body = quote(body)
                    content["result"]["value"]["supportmail"] = (f"mailto:{subscription.get('by_email')}?subject="
                                                                 f"{subject}&body={body}")
        response.set_data(json.dumps(content))
    return response


def autoassign(request, response):
    """
    This decorator decorates the function /validate/check.
    Depending on ACTION.AUTOASSIGN it checks if the user has no token and if
    the given OTP-value matches a token in the users realm, that is not yet
    assigned to any user.

    If a token can be found, it assigns the token to the user also taking
    into account ACTION.MAXTOKENUSER and ACTION.MAXTOKENREALM.
    :return:
    """
    if get_ca_context().rejected_by_conditional_access:
        # The pre-auth conditional-access gate already refused this request - its rejection carries the same
        # "value": false shape as an ordinary failed authentication (see conditional_access_gate), which is
        # exactly what this function otherwise treats as "no token yet, try the submitted OTP against the
        # realm's unassigned ones". Verifying the OTP here would flip a locked/blocked account's rejection into a
        # success and additionally assign it a token. rejected_by_conditional_access reads true as soon as the
        # rejection stages its enforcement-type event (conditional_access_rejection/_reject_restricted_login), so
        # this also covers /auth and /ttype/push, not just conditional_access_gate's own endpoints.
        return response
    content = response.json
    # check, if the authentication was successful, then we need to do nothing
    if content.get("result").get("value") is False:
        user = request.User
        # user_obj = get_user_from_param(request.all_data)
        password = request.all_data.get("pass", "")
        if user.login and user.realm:
            # If there is no user in the request (because it is a serial
            # authentication request) we immediately bail out
            # check if the policy is defined
            autoassign_values = Match.user(g, scope=SCOPE.ENROLL, action=PolicyAction.AUTOASSIGN,
                                           user_object=user).action_values(unique=True, write_to_audit_log=False)
            # check if the user has no token
            if autoassign_values and get_tokens(user=user, count=True) == 0:
                # Check if the token would match
                # get all unassigned tokens in the realm and look for
                # a matching OTP:
                realm_tokens = get_tokens(realm=user.realm,
                                          assigned=False)

                for token in realm_tokens:
                    (res, pin, otp) = token.split_pin_pass(password)
                    # A PIN that UTF-8 cannot encode can not be set, so the token can not be assigned with it. The
                    # OTP value is not checked, so the counter does not move, and the answer is the failed one.
                    if res and is_utf8_encodable(pin):
                        pin_check = True
                        if list(autoassign_values)[0] == AUTOASSIGNVALUE.USERSTORE:
                            # If the autoassign policy is set to userstore, we need to check against the userstore.
                            pin_check = user.check_password(pin)
                        if pin_check:
                            otp_check = token.check_otp(otp)
                            if otp_check >= 0:
                                # we found a matching token, check MAXTOKENUSER and MAXTOKENREALM
                                check_max_token_user(request=request)
                                check_max_token_realm(request=request)
                                # Assign token
                                assign_token(serial=token.token.serial, user=user, pin=pin)
                                # Set the response to true
                                content.get("result")["value"] = True
                                # Set the serial number
                                detail = content.setdefault("detail", {})
                                detail["serial"] = token.token.serial
                                detail["otplen"] = token.token.otplen
                                detail["type"] = token.type
                                detail["message"] = "Token assigned to user via Autoassignment"
                                response.set_data(json.dumps(content))

                                g.audit_object.log(
                                    {"success": True,
                                     "info": "Token assigned via auto assignment",
                                     "serial": token.token.serial})
                                # The token was assigned by autoassign. We save the first policy name
                                g.audit_object.add_policy(next(iter(autoassign_values.values())))
                                break

    return response


def container_create_via_multichallenge(request: Request, content: dict, container_type: str) -> dict:
    """
    Checks if the user has no registered container of the given type. If not, the container is created and registration
    is initialized. The registration data is written to the response data as multi challenge.
    If the according policy is set, the container is created from a template.
    Any errors that could occur (template not found, max user tokens reached, missing registration policies) are only
    logged and the content is returned unchanged to not break the authentication flow.

    :param request: The request object
    :param content: The content of the response
    :param container_type: The type of the container to create (e.g., "smartphone")
    :return: The modified content with the registration data or unchanged content if no container was created
    """
    result = content.get("result")
    user = request.User
    containers = get_all_containers(user, ctype=container_type).get("containers")
    container = None
    container_already_exists = False
    template_tokens = None
    if len(containers) == 0:
        # User has no container of that type: create a new one
        # Check if a template should be used
        template_policies = Match.user(g, scope=SCOPE.AUTH, action=PolicyAction.ENROLL_VIA_MULTICHALLENGE_TEMPLATE,
                                       user_object=user).action_values(unique=True, write_to_audit_log=False)
        template_name = list(template_policies)[0] if template_policies else None

        init_result = init_container({"type": container_type, "template_name": template_name})
        template_tokens = init_result["template_tokens"]
        container_serial = init_result.get("container_serial")
        container = find_container_by_serial(container_serial)
        # The container belongs to the user who passed the first step, with the same user id and resolver. Without
        # this owner, the enrollment can not be completed or cancelled, so the container is not kept.
        try:
            container.add_user(user)
        except (UserError, TokenAdminError) as error:
            log.warning(f"Could not assign the container {container_serial} to the user {user}: {error}. The "
                        f"container is not enrolled via multichallenge.")
            container.delete()
            return content
        # Template tokens are created later to be sure that the registration policies are set. Otherwise, we would
        # create and afterward delete the tokens if the registration fails.
    elif len(containers) == 1:
        # If the user has exactly one smartphone container, we can (re)init the registration
        container = containers[0]
        container_already_exists = True
        registration_state = container.registration_state
        if registration_state not in [RegistrationState.NOT_REGISTERED, RegistrationState.CLIENT_WAIT]:
            # Container is already registered: nothing to do here
            container = None

    if container:
        # Get message
        message_policies = Match.user(g, scope=SCOPE.AUTH, action=PolicyAction.ENROLL_VIA_MULTICHALLENGE_TEXT,
                                      user_object=user).action_values(unique=True, write_to_audit_log=False,
                                                                      allow_white_space_in_action=True)
        message = _("Please scan the QR code to register the container.")
        if message_policies:
            message = list(message_policies)[0]
        # Registration
        # Get params from policies
        request.all_data["container_serial"] = container.serial
        try:
            # We can not check this policy earlier as the container serial is required
            container_registration_config(request)
        except PolicyError:
            log.warning("Missing container registration policy. Can not enroll container via multichallenge.")
            if not container_already_exists:
                # If a new container was created but the registration failed, we need to delete the container
                container.delete()
            return content

        # Create tokens from template
        if template_tokens:
            # Some token policies require the logged_in_user to be set
            g.logged_in_user = {"role": ROLE.USER, "username": user.login, "realm": user.realm,
                                "resolver": user.resolver}
            create_container_tokens_from_template(container.serial, template_tokens, request, ROLE.USER)
            del g.logged_in_user

        # Init registration
        server_url = request.all_data.get(SERVER_URL)
        challenge_ttl = request.all_data.get(CHALLENGE_TTL)
        registration_ttl = request.all_data.get(REGISTRATION_TTL)
        ssl_verify = request.all_data.get(SSL_VERIFY)
        res = init_registration(container, False, server_url, registration_ttl, ssl_verify, challenge_ttl,
                                request.all_data)
        challenge = get_challenges(container.serial, transaction_id=res["transaction_id"])[0]
        challenge.session = ChallengeSession.ENROLLMENT
        # Only the user who passed the first factor can complete the authentication with the answered challenge
        challenge.set_data({**challenge.get_data(), "user": get_container_challenge_user(user)})
        challenge.save()

        # Write registration info to the response
        detail = content.setdefault("detail", {})
        challenge_data = {"serial": container.serial, "type": container_type,
                          "message": message,
                          "image": res["container_url"]["img"],
                          "link": res["container_url"]["value"],
                          "client_mode": "poll",
                          "transaction_id": res["transaction_id"]}
        detail["multi_challenge"] = [challenge_data]
        detail.update(challenge_data)
        # Change result to challenge
        result["value"] = False
        result["authentication"] = AUTH_RESPONSE.CHALLENGE
    return content


def multichallenge_enroll_via_validate(request, response):
    """
    This is a post decorator to allow enrolling tokens via /validate/check.
    It checks the AUTH policy ENROLL_VIA_MULTICHALLENGE and enrolls the
    corresponding token type.
    It also modifies the response accordingly, so that the client/plugin can
    display necessary data for the enrollment to the user.

    A request that cancels an enrollment (``cancel_enrollment``) never starts a new one.

    :param request:
    :param response:
    :return:
    """
    # A cancel request never starts a new enrollment, whether the cancellation succeeded or not. The request can also
    # name the user, who has no token of the enrolled type after a successful cancellation. The check is the same as
    # in the view, which answers such a request with the cancellation only and never checks a password.
    if is_true(request.all_data.get("cancel_enrollment")):
        return response

    content = response.json
    result = content.get("result")
    # Check if the authentication was successful, only then attempt to enroll a new token
    if not result.get("value") or result.get("authentication") != AUTH_RESPONSE.ACCEPT:
        # Authentication was not successful, so we do not enroll a token
        return response

    user = request.User
    if not user.login or not user.realm:
        return response
    # A token or container is enrolled only for a user of a user store, who becomes its owner. A user that the user
    # store does not know, for example one accepted by passOnNoUser, gets no enrollment.
    if not user.exist():
        return response

    # Check if we have a policy to enroll a token and which type
    enroll_policies = Match.user(g, scope=SCOPE.AUTH, action=PolicyAction.ENROLL_VIA_MULTICHALLENGE,
                                 user_object=user).action_values(unique=True, write_to_audit_log=False)
    if not enroll_policies:
        # No policy to enroll a token via multichallenge, so we do nothing
        return response

    # Check if the type is a valid multichallenge enrollable type
    enroll_type = list(enroll_policies)[0]
    enroll_type = enroll_type.lower()
    if enroll_type not in get_multichallenge_enrollable_types():
        return response

    if enroll_type == "smartphone":
        content = container_create_via_multichallenge(request, content, enroll_type)
    else:
        tokentype = enroll_type
        # Check if the user already has a token of the type that should be enrolled
        # If so, do not enroll another one
        if len(get_tokens(tokentype=tokentype, user=user)) == 0:
            # Check if another policy restricts the token count and exit early if true
            try:
                check_max_token_user(request=request, token_type=tokentype)
                check_max_token_realm(request=request)
            except PolicyError as e:
                g.audit_object.log({"success": True, "action_detail": f"{e}"})
                return response

            # Get the alternative text from the policies
            text_policies = Match.user(g, scope=SCOPE.AUTH,
                                       action=PolicyAction.ENROLL_VIA_MULTICHALLENGE_TEXT,
                                       user_object=user).action_values(unique=True,
                                                                       write_to_audit_log=False,
                                                                       allow_white_space_in_action=True)
            message = None
            if text_policies:
                message = list(text_policies)[0]

            # -----------------------------
            # TODO this is not perfect yet, but the improved implementation of enroll_via_validate
            # TODO should go in this direction instead of putting the stuff in the token class
            if tokentype == PasskeyTokenClass.get_class_type().lower():
                request.all_data["type"] = tokentype
                fido2_enroll(request, None)
                token = init_token(request.all_data, user)
                try:
                    params = request.all_data.copy()
                    params["policies"] = g.get("policies", {})
                    init_details = token.get_init_detail(params, user)
                    if not init_details:
                        token.delete_token()
                    content.get("result")["value"] = False
                    content.get("result")["authentication"] = AUTH_RESPONSE.CHALLENGE
                    detail = content.setdefault("detail", {})
                    detail["transaction_id"] = init_details["transaction_id"]
                    detail["transaction_ids"] = [init_details["transaction_id"]]
                    detail["multi_challenge"] = [init_details]
                    detail["serial"] = token.token.serial
                    detail["type"] = tokentype
                    detail.pop("otplen", None)
                    detail["message"] = PasskeyTokenClass.get_default_challenge_text_register()
                    detail["client_mode"] = "webauthn"
                except Exception as e:
                    log.error(f"Error during enroll_via_validate: {e}")
                    token.delete_token()
                    raise e
            # ------------------------------
            else:
                tokenclass = get_token_class(tokentype)
                tokenclass.enroll_via_validate(g, content, user, message)

    # Write the enroll_via_multichallenge_optional information to the challenge, also generally marking the challenge as
    # enroll_via_multichallenge
    # TODO this is not optimal because we load the challenge again
    transaction_id = content.get("detail", {}).get("transaction_id")
    if transaction_id:
        enrollment_optional = False
        challenges = get_challenges(transaction_id=transaction_id, serial=None)
        if challenges:
            challenge = challenges[0]
            # enroll_via_multichallenge_optional
            enrollment_optional = Match.user(g, scope=SCOPE.AUTH,
                                             action=PolicyAction.ENROLL_VIA_MULTICHALLENGE_OPTIONAL,
                                             user_object=user).any(write_to_audit_log=False)
            # Set the enroll_via_multichallenge and enroll_via_multichallenge_optional flags
            data = challenge.get_data()
            data.update({"enroll_via_multichallenge": True})
            data.update({"enroll_via_multichallenge_optional": enrollment_optional})
            if "type" not in data:
                data.update({"type": enroll_type})
            challenge.set_data(data)
            challenge.save()
        content.get("detail", {})["enroll_via_multichallenge"] = True
        content.get("detail", {})["enroll_via_multichallenge_optional"] = enrollment_optional
        # The response is a challenge now, logged as a challenge step is: the login completes with its answer.
        g.audit_object.log({"success": False, "authentication": AUTH_RESPONSE.CHALLENGE})

        # Reclassifies the staged authentication-log event, or creates one if none exists yet
        enrolled_serial = content.get("detail", {}).get("serial")
        context = get_ca_context()
        if context.amendable is not None:
            # Pass only what this policy determined, so an absent serial does not clear the logged one.
            corrections = {}
            if enrolled_serial is not None:
                corrections["serial"] = enrolled_serial
            if transaction_id:
                corrections["transaction_id"] = transaction_id
            context.reclassify(AuthEventType.ENROLLMENT_TRIGGERED, **corrections)
        else:
            log_authentication(AuthEventType.ENROLLMENT_TRIGGERED, request, user=user,
                               serial=enrolled_serial, transaction_id=transaction_id)
    response.set_data(json.dumps(content))

    return response


def mangle_challenge_response(request, response):
    """
    This policy decorator is used in the AUTH scope to
    decorate the /validate/check endpoint.
    It can modify the contents of the response "detail"->"message"
    to allow a better readability for a challenge response text.

    :param request:
    :param response:
    :return:
    """
    if not response.is_json:
        # This can happen with the validate/radiuscheck endpoint
        return response
    content = response.json
    user_obj = request.User

    header_pol = Match.user(g, scope=SCOPE.AUTH, action=PolicyAction.CHALLENGETEXT_HEADER,
                            user_object=user_obj).action_values(unique=True, allow_white_space_in_action=True)
    footer_pol = Match.user(g, scope=SCOPE.AUTH, action=PolicyAction.CHALLENGETEXT_FOOTER,
                            user_object=user_obj).action_values(unique=True, allow_white_space_in_action=True)
    if header_pol:
        multi_challenge = content.get("detail", {}).get("multi_challenge")
        if multi_challenge:
            message = list(header_pol)[0]
            footer = ""
            if footer_pol:
                footer = list(footer_pol)[0]
            # We actually have challenge response
            messages = content.get("detail", {}).get("messages") or []
            messages = sorted(set(messages))
            if message[-4:].lower() in ["<ol>", "<ul>"]:
                for m in messages:
                    message += f"<li>{m!s}</li>\n"
            else:
                message += "\n"
                message += ", ".join(messages)
                message += "\n"
            # Add the footer
            message += footer

            content["detail"]["message"] = message
            response.set_data(json.dumps(content))

    return response


def is_authorized(request, response):
    """
    This policy decorator is used in the AUTHZ scope to
    decorate the /validate/check and /validate/triggerchallenge endpoint.
    It will cause authentication to fail, if the policy
    authorized=deny_access is set.

    :param request:
    :param response:
    :return:
    """
    if not response.is_json:
        # This can happen with the validate/radiuscheck endpoint
        return response

    raise_if_not_authorized(request)
    return response


def raise_if_not_authorized(request: Request, serial: str | None = None) -> None:
    """
    Refuse the request if the AUTHZ policy authorized=deny_access applies to the user of the request.

    :func:`is_authorized` calls it for the response of an authentication. A view calls it directly when it has to
    decide before it changes anything, for example before the cancellation of an enrollment deletes the token.

    :param request: The request object
    :param serial: The serial of the token or container that the request acts on, for the log entry of a refusal
        when the request staged no entry
    :raises ValidateError: if the policy denies the authentication
    """
    authorized_pol = Match.user(g, scope=SCOPE.AUTHZ, action=PolicyAction.AUTHORIZED,
                                user_object=request.User).action_values(unique=True, allow_white_space_in_action=True)

    if authorized_pol:
        if list(authorized_pol)[0] == AUTHORIZED.DENY:
            # Raises the error
            _reject_not_authorized(request, AuthEventReason.AUTHORIZATION_DENIED, _policy_names(authorized_pol),
                                   ValidateError("User is not authorized to authenticate under these conditions."),
                                   serial=serial)


def check_verify_enrollment(request, response):
    """
    This policy decorator is used in the ENROLL scope to
    decorate the /token/init
    It will check for action=verify_enrollment and ask the user
    in a 2nd step to provide information to verify, that the token was successfully enrolled.

    :param request:
    :param response:
    :return:
    """
    serial = response.json.get("detail", {}).get("serial")
    if not serial:
        log.info("No serial number found in response. Can not do check_verify_enrollment.")
        return response

    verify = request.all_data.get("verify")
    two_step = request.all_data.get("2stepinit")
    if verify or two_step:
        # In case we are in the 2nd step of verification or 2step-enrollment, we must exit early
        return response
    tokens = get_tokens(serial=serial)
    if len(tokens) == 1:
        token = tokens[0]
        # check if this token type can do verify enrollment
        if token.can_verify_enrollment:
            # Get policies
            verify_pol_dict = Match.user(g, scope=SCOPE.ENROLL, action=PolicyAction.VERIFY_ENROLLMENT,
                                         user_object=request.User).action_values(unique=False,
                                                                                 allow_white_space_in_action=True,
                                                                                 write_to_audit_log=False)
            # verify_pol_dict.keys() is a list of actions from several policies. It could look like this:
            # ["hotp totp", "hotp email"]
            # The key is the token type(s)
            do_verify_enrollment = False
            audit_policies = set()
            for policy_key in verify_pol_dict:
                if token.get_tokentype().upper() in [x.upper() for x in policy_key.split(" ")]:
                    # This token is supposed to do verify enrollment
                    do_verify_enrollment = True
                    audit_policies.add(policy_key)
            g.audit_object.add_policy(audit_policies)
            if do_verify_enrollment:
                content = response.json
                options = {"g": g, "user": request.User, "exception": request.all_data.get("exception", 0)}
                content["detail"]["verify"] = token.prepare_verify_enrollment(options=options)
                content["detail"]["rollout_state"] = RolloutState.VERIFY_PENDING
                token.token.rollout_state = RolloutState.VERIFY_PENDING
                token.token.save()
                response.set_data(json.dumps(content))
    else:
        log.warning("No distinct token object found in enrollment response!")

    return response


class RememberedDeviceRequest(NamedTuple):
    """The successful authentication a remembered device may be issued for (see :func:`issue_remembered_device`)."""
    user: User
    token_verified: bool


def issue_remembered_device(request: Request, response: Response) -> Response:
    """
    Postpolicy of ``/validate/check`` that issues the remembered device the client asked for with
    ``request_persistent_cookie``. It is the outermost postpolicy, so it runs after all others: a device is only
    created when the response still reports a successful authentication. A login that an authorization policy refuses
    afterwards (tokentype, serial, tokeninfo, authorized) raises before this runs and gets no device.
    """
    candidate = g.pop("remembered_device_request", None)
    if not candidate or not response.is_json or response.json.get("result", {}).get("value") is not True:
        return response
    # Issuing is optional on an already successful authentication, so a failure here (e.g. a transient database
    # error while storing the device) must not turn that success into an error - the login succeeds without a device.
    try:
        cookie_action = _resolve_persistent_cookie(request, candidate.user, candidate.token_verified)
    except PolicyError as exc:
        # Policies of the same priority that set different remember-device values
        log.warning(f"Could not issue a remembered device for user {candidate.user.login!r} in realm "
                    f"{candidate.user.realm!r}, the login succeeds without one: {exc.get_description()}")
        g.audit_object.add_to_log({"action_detail": f"remembered device not issued: {exc.get_description()}"},
                                  add_with_comma=True)
        cookie_action = None
    except Exception as exc:  # noqa: BLE001 - issuance is best-effort, never fatal
        log.warning(f"Could not issue a remembered device for user {candidate.user.login!r} in realm "
                    f"{candidate.user.realm!r}, the login succeeds without one: {exc!r}")
        g.audit_object.add_to_log({"action_detail": "remembered device not issued: storing it failed"},
                                  add_with_comma=True)
        cookie_action = None
    apply_cookie_action(response, cookie_action)
    return response


def _resolve_persistent_cookie(request: Request, user: User, token_verified: bool) -> CookieAction | None:
    """
    Decide whether to *issue* a new persistent ("remember device") cookie after a
    successful authentication, returning a ``"set"`` :class:`CookieAction` or
    ``None``.

    ``/validate/check`` only issues cookies. A presented cookie is consumed and
    rotated by the dedicated recognition endpoint (``/validate/remember_device``),
    never here, so this endpoint carries no cookie theft/rotation logic. A cookie
    is issued when the request verified a token, is made by an identified API
    client, opts in (``request_persistent_cookie``) and the ``remember_device``
    policy (scope auth, matched on user/realm) allows it. A remembered device lets
    the client skip the second factor later, so it is only issued after a login in
    which the user presented one.
    """
    if not is_true(get_optional(request.all_data, "request_persistent_cookie")):
        return None
    # From here on the client asked for a remembered device, so the audit entry and the log say what came of it
    if not g.get("client_id"):
        return _no_remembered_device(user, "no API client is identified by an X-API-Key header")
    if not token_verified:
        return _no_remembered_device(user, "the login was accepted without a token")
    identity = user_identity(user)
    if not identity:
        # The recognition endpoint binds and matches on the resolver-stable user
        # identity, so a remembered device for a userless (serial-only) auth could
        # never be recognised. Do not issue a cookie that can never be redeemed.
        return _no_remembered_device(user, "the login names no user the device could be bound to")
    if not Match.user(g, scope=SCOPE.AUTH, action=PolicyAction.REMEMBER_DEVICE, user_object=user).any():
        return _no_remembered_device(user, "no remember_device policy applies to the user")
    # A device past the idle timeout is no longer recognised. Remove the user's idle devices on this client first, so
    # they are not listed until they expire and do not take up a place of the device cap below.
    idle_timeout = get_remember_device_duration(g, user, PolicyAction.REMEMBER_DEVICE_IDLE_TIMEOUT)
    if idle_timeout:
        removed = remove_idle_devices(g.client_id, identity, idle_timeout)
        if removed:
            log.info(f"Removed {removed} remembered devices of user {user.login!r} in realm {user.realm!r} on API "
                     f"client {g.client_id!r} that were not used within the remember_device_idle_timeout.")
    # Optional per-user device cap (remember_device_max_devices, off by default):
    # once the user has this many live devices for this client, opt-in issues no
    # new cookie - the existing devices keep working. Unset / invalid / <=0 =
    # unlimited. Each opt-in otherwise mints a new series (a client cannot be
    # deduped reliably, and multiple devices per user are legitimate), so this is
    # the knob for admins who want to bound that growth.
    # Best-effort: count-then-create is not atomic, so two concurrent logins can
    # both pass the check and overshoot the cap by the concurrency. That is an
    # accepted trade-off - the cap bounds accumulation, it is not a security
    # control, and serialising issuance per user is not worth the contention.
    try:
        max_pols = Match.user(g, scope=SCOPE.AUTH, action=PolicyAction.REMEMBER_DEVICE_MAX_DEVICES,
                              user_object=user).action_values(unique=True)
    except PolicyError as exc:
        raise name_conflicting_action(PolicyAction.REMEMBER_DEVICE_MAX_DEVICES, exc) from exc
    if max_pols:
        try:
            max_devices = int(list(max_pols)[0])
        except (ValueError, TypeError):
            max_devices = 0
        if max_devices > 0:
            device_count = count_user_devices(g.client_id, identity.resolver, identity.user_id, identity.realm_id)
            if device_count >= max_devices:
                return _no_remembered_device(user, f"the user has reached remember_device_max_devices "
                                                   f"({max_devices}) on this client")
    # The cookie lifetime is a policy value so it can differ per realm/user/client
    # (e.g. a shorter lifetime for admins). Unset / invalid -> the model default.
    validity = get_remember_device_duration(g, user, PolicyAction.REMEMBER_DEVICE_VALIDITY)
    device, cookie_value = create_remembered_device(identity,
                                                    client_id=g.client_id,
                                                    ip_address=g.client_ip,
                                                    user_agent=g.get("user_agent"),
                                                    validity=validity)
    expires = f"{device.expires_at:%Y-%m-%d %H:%M} UTC"
    log.info(f"Remembered a device of user {user.login!r} in realm {user.realm!r} on API client {g.client_id!r}, "
             f"device id {device.device_id!r}, valid until {expires}.")
    g.audit_object.add_to_log({"action_detail": f"remembered device issued, device id {device.device_id}, "
                                                f"valid until {expires}"}, add_with_comma=True)
    return CookieAction("set", cookie_value, device.expires_at)


def _no_remembered_device(user: User, reason: str) -> None:
    """
    Record in the log and in the audit entry of the request why the remembered device the client asked for is not
    issued, and return None - no cookie.
    """
    log.info(f"No remembered device issued for user {user.login!r} in realm {user.realm!r}: {reason}.")
    g.audit_object.add_to_log({"action_detail": f"remembered device not issued: {reason}"}, add_with_comma=True)
    return None
