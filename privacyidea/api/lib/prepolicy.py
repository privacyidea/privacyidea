#  2020-01-28 Jean-Pierre Höhmann <jean-pierre.hoehmann@netknights.it>
#             Add WebAuthn token
#  2019-02-10 Cornelius Kölbel <cornelius.koelbel@netknights.it>
#             Add push token enrollment policy
#  2018-11-14 Cornelius Kölbel <cornelius.koelbel@netknights.it>
#             Implement remaining pin policies
#  2018-11-12 Cornelius Kölbel <cornelius.koelbel@netknights.it>
#             In case of "setrealm" allow a user no to be in the
#             original realm.
#  2017-04-22 Cornelius Kölbel <cornelius.koelbel@netknights.it>
#             Add wrapper for U2F token
#  2017-01-18 Cornelius Kölbel <cornelius.koelbel@netknights.it>
#             Add token specific PIN policies based on
#             Quynh's pull request.
#  2016-11-29 Cornelius Kölbel <cornelius.koelbel@netknights.it>
#             Add timelimit for audit entries
#  2016-08-30 Cornelius Kölbel <cornelius.koelbel@netknights.it>
#             Add decorator to save the client type to the database
#  2016-07-17 Cornelius Kölbel <cornelius.koelbel@netknights.it>
#             Add realmadmin decorator
#  2016-05-18 Cornelius Kölbel <cornelius.koelbel@netknights.it>
#             Add resolver to check_base_action
#  2016-04-29 Cornelius Kölbel <cornelius.koelbel@netknights.it>
#             Add init_token_defaults to set default parameters
#             during token init.
#  2016-04-08 Cornelius Kölbel <cornelius.koelbel@netknights.it>
#             Avoid "None" as redundant 2nd argument
#  2015-12-28 Cornelius Kölbel <cornelius.koelbel@netknights.it>
#             Add ACTION.REQUIREDEMAIL
#  2015-12-12 Cornelius Kölbel <cornelius.koelbel@netknights.it>
#             Change eval to importlib
#  2015-11-04 Cornelius Kölbel <cornelius.koelbel@netknights.it>
#             Add check for REMOTE_USER
#  2015-04-13 Cornelius Kölbel <cornelius.koelbel@netknights.it>
#             Add hook for external decorator for init and assign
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
"""
These are the policy decorators as PRE conditions for the API calls.
I.e. these conditions are executed before the wrapped API call.
This module uses the policy base functions from
privacyidea.lib.policy but also components from flask like g.

Wrapping the functions in a decorator class enables easy modular testing.

The functions of this module are tested in tests/test_api_lib_policy.py
"""

import functools
import importlib
import logging
import re
from dataclasses import replace
from datetime import timedelta

import jwt
from flask import g, current_app, Request
from flask_babel import _

from privacyidea.api.lib.policyhelper import (get_init_tokenlabel_parameters,
                                              get_pushtoken_add_config,
                                              check_token_action_allowed,
                                              check_container_action_allowed,
                                              user_is_owner,
                                              UserAttributes,
                                              get_container_user_attributes,
                                              get_request_identity)
from privacyidea.api.lib.utils import (attestation_certificate_allowed, is_fqdn, get_optional,
                                      log_authentication, resolve_token_owner)
from privacyidea.lib.conditional_access.authentication_event_types import AuthEventReason, AuthEventType
from privacyidea.lib.conditional_access.request_context import confirm_attempt_for_serials
from privacyidea.lib.auth import ROLE
from privacyidea.lib.clientapplication import save_clientapplication
from privacyidea.lib.config import get_token_class
from privacyidea.lib.container import find_container_by_serial, get_container_realms
from privacyidea.lib.containers.container_info import CHALLENGE_TTL, REGISTRATION_TTL, SERVER_URL
from privacyidea.lib.crypto import generate_password
from privacyidea.lib.error import (PolicyError, RegistrationError,
                                   TokenAdminError, ResourceNotFoundError, AuthError, ParameterError)
from privacyidea.lib.fido2.policy_action import FIDO2PolicyAction, PasskeyAction
from privacyidea.lib.policies.actions import PolicyAction
from privacyidea.lib.policies.helper import (check_max_auth_fail, check_max_auth_success,
                                             DEFAULT_JWT_VALIDITY, admin_granted_realms, policy_realm_names,
                                             admin_granted_resolvers)
from privacyidea.lib.policy import Match, PolicyClass, check_pin
from privacyidea.lib.policy import SCOPE, REMOTE_USER
from privacyidea.lib.realm import get_realms, split_realms, normalize_realm_name, get_ordered_resolvers
from privacyidea.lib.resolver import get_resolver_list
from privacyidea.lib.token import get_one_token
from privacyidea.lib.token import (get_tokens, get_realms_of_token, get_token_type,
                                   get_token_owner)
from privacyidea.lib.tokenclass import TokenClass
from privacyidea.lib.tokenrolloutstate import RolloutState
from privacyidea.lib.tokens.certificatetoken import ACTION as CERTIFICATE_ACTION
from privacyidea.lib.tokens.indexedsecrettoken import PIIXACTION
from privacyidea.lib.tokens.passkeytoken import PasskeyTokenClass, DEFAULT_USER_LABEL
from privacyidea.lib.tokens.push_types import PushAction
# Token specific imports!
from privacyidea.lib.tokens.webauthn import (AUTHENTICATOR_ATTACHMENT_TYPES,
                                             USER_VERIFICATION_LEVELS, ATTESTATION_LEVELS,
                                             ATTESTATION_FORMS)
from privacyidea.lib.tokens.webauthntoken import (DEFAULT_PUBLIC_KEY_CREDENTIAL_ALGORITHM_PREFERENCE,
                                                  PUBLIC_KEY_CREDENTIAL_ALGORITHMS,
                                                  PUBKEY_CRED_ALGORITHMS_ORDER,
                                                  DEFAULT_TIMEOUT, DEFAULT_ALLOWED_TRANSPORTS,
                                                  DEFAULT_USER_VERIFICATION_REQUIREMENT,
                                                  DEFAULT_AUTHENTICATOR_ATTESTATION_LEVEL,
                                                  DEFAULT_AUTHENTICATOR_ATTESTATION_FORM,
                                                  WebAuthnTokenClass,
                                                  is_webauthn_assertion_response)
from privacyidea.lib.user import (get_user_from_param, get_default_realm,
                                  split_user, User)
from privacyidea.lib.utils import (parse_timedelta, is_true,
                                   generate_charlists_from_pin_policy,
                                   get_module_class, check_module_allowed,
                                   determine_logged_in_userparams, parse_string_to_dict, refuse_unencodable_pin,
                                   get_user_agent_string)
from privacyidea.lib.pinhandling.base import PIN_HANDLERS
from privacyidea.config import ConfigKey

log = logging.getLogger(__name__)


class prepolicy:
    """
    This is the decorator wrapper to call a specific function before an API
    call.
    The prepolicy decorator is to be used in the API calls.
    A prepolicy decorator then will modify the request data or raise an
    exception
    """

    def __init__(self, function, request, action=None):
        """
        :param function: This is the policy function the is to be called
        :type function: function
        :param request: The original request object, that needs to be passed
        :type request: Request Object
        """
        self.action = action
        self.request = request
        self.function = function

    def __call__(self, wrapped_function):
        """
        This decorates the given function. The prepolicy decorator is ment
        for API functions on the API level.

        If some error occurs, a PolicyException is raised.

        The decorator function can modify the request data.

        :param wrapped_function: The function, that is decorated.
        :type wrapped_function: API function
        :return: None
        """

        @functools.wraps(wrapped_function)
        def policy_wrapper(*args, **kwds):
            self.function(request=self.request, action=self.action)
            return wrapped_function(*args, **kwds)

        return policy_wrapper


def _generate_pin_from_policy(policy, size=6):
    """
    This helper function creates a string of allowed characters from the value of a pincontents policy.

    :param policy: The policy that describes the allowed contents of the PIN (see check_pin_contents).
    :param size: The desired length of the generated pin
    :return: The generated PIN
    """

    charlists_dict = generate_charlists_from_pin_policy(policy)

    pin = generate_password(size=size, characters=charlists_dict['base'],
                            requirements=charlists_dict['requirements'])
    return pin


def set_random_pin(request=None, action=None):
    """
    This policy function is to be used as a decorator in the API setrandompin function
    If the policy is set accordingly it adds a random PIN to the
    request.all_data like.

    It uses the policy ACTION.OTPPINSETRANDOM in SCOPE.ADMIN or SCOPE.USER to set a random OTP PIN
    """
    params = request.all_data
    # Determine the user and admin. We still pass the "username" and "realm" explicitly,
    # since we could have an admin request with only a realm, but not a complete user_object.
    user_object = request.User
    (role, username, realm, adminuser, adminrealm) = determine_logged_in_userparams(g.logged_in_user, params)

    # get the length of the random PIN from the policies
    pin_pols = Match.generic(g, action=PolicyAction.OTPPINSETRANDOM,
                             scope=role,
                             adminrealm=adminrealm,
                             adminuser=adminuser,
                             user=username,
                             realm=realm,
                             user_object=user_object).action_values(unique=True)

    if len(pin_pols) == 0:
        # We do this to avoid that an admin sets a random PIN manually!
        raise TokenAdminError(f"You need to specify a policy '{PolicyAction.OTPPINSETRANDOM!s}' in scope "
                              f"{role!s}.")
    elif len(pin_pols) == 1:
        # check pin contents policy per token type, otherwise fall back
        # The names of the type-specific PIN policy actions are in lower case
        tokentype = (get_token_type(request.all_data.get("serial")) or "").lower()
        pol_contents = Match.admin_or_user(g, action=f"{tokentype!s}_{PolicyAction.OTPPINCONTENTS!s}",
                                           user_obj=request.User).action_values(unique=True)
        if not pol_contents:
            pol_contents = Match.admin_or_user(g, action=PolicyAction.OTPPINCONTENTS,
                                               user_obj=request.User).action_values(unique=True)

        if len(pol_contents) == 1:
            log.info(f"Creating random OTP PIN with length {list(pin_pols)[0]!s} "
                     f"matching the contents policy {list(pol_contents)[0]!s}")
            # generate a pin which matches the contents requirement
            r = _generate_pin_from_policy(list(pol_contents)[0], size=int(list(pin_pols)[0]))
            request.all_data["pin"] = r
        else:
            log.debug(f"Creating random OTP PIN with length {list(pin_pols)[0]!s}")
            request.all_data["pin"] = generate_password(size=int(list(pin_pols)[0]))

    return True


def _get_single_token(serial: str | None) -> TokenClass | None:
    """
    Return the token with the given serial, or None if there is not exactly one.
    """
    if serial:
        tokensobject_list = get_tokens(serial=serial)
        if len(tokensobject_list) == 1:
            return tokensobject_list[0]
    return None


def _continues_enrollment(token: TokenClass | None, params: dict) -> bool:
    """
    Check if the request continues the enrollment of an existing token.

    A request against a token in a pending enrollment state (the second step of a two-step enrollment, the
    verification of the enrollment) continues the enrollment that started with the first request. It keeps the
    PIN of that first request. A restart of a two-step enrollment (``2stepinit`` and ``rollover`` for a token in
    the state clientwait) starts the enrollment anew, like :meth:`TokenClass.update` does.

    :param token: The token of the request, None if the request names no single existing token
    :param params: The request data
    :return: True if the token of the request exists and its enrollment is pending
    """
    if token is None or token.rollout_state not in RolloutState.enrollment_pending_states():
        return False
    restart = (token.rollout_state == RolloutState.CLIENTWAIT
               and is_true(get_optional(params, "2stepinit")) and is_true(get_optional(params, "rollover")))
    return not restart


def init_random_pin(request: Request = None, action: str = None) -> bool:
    """
    This policy function is to be used as a decorator in the API init function
    If the policy is set accordingly it adds a random PIN to the
    request.all_data like.

    It uses the policy SCOPE.ENROLL, ACTION.OTPPINRANDOM and ACTION.OTPPINCONTENTS
    to set a random OTP PIN during Token enrollment

    These policies and the pinhandling policy are matched for the owner of an existing token, otherwise for the
    user of the request parameters. A request that continues an enrollment keeps the PIN of the first request.
    """
    params = request.all_data
    token = _get_single_token(get_optional(params, "serial"))
    owner = resolve_token_owner(token.get_serial()) if token is not None else None
    user_object = owner or get_user_from_param(params)
    # get the length of the random PIN from the policies
    pin_pols = Match.user(g, scope=SCOPE.ENROLL, action=PolicyAction.OTPPINRANDOM,
                          user_object=user_object).action_values(unique=True)
    if len(pin_pols) == 1:
        if _continues_enrollment(token, params):
            # The random PIN was created and handled with the first request of the enrollment. A PIN in this
            # request must not replace it.
            log.debug("The request continues the enrollment, keeping the random PIN of the first request.")
            request.all_data.pop("pin", None)
            return True
        # check pin contents policy per token type, otherwise fall back.
        # Use the same user_object the OTPPINRANDOM/PINHANDLING lookups use
        # (the owner of an existing token, else the user of the request params),
        # so all of this enrollment's PIN policies resolve the same user.
        # Token types are stored in lower case, and so are the names of the type-specific PIN policy actions
        tokentype = (request.all_data.get("type") or "hotp").lower()
        pol_contents = Match.admin_or_user(g, action=f"{tokentype!s}_{PolicyAction.OTPPINCONTENTS!s}",
                                           user_obj=user_object).action_values(unique=True)
        if not pol_contents:
            pol_contents = Match.admin_or_user(g, action=PolicyAction.OTPPINCONTENTS,
                                               user_obj=user_object).action_values(unique=True)

        if len(pol_contents) == 1:
            log.info(f"Creating random OTP PIN with length {list(pin_pols)[0]!s} "
                     f"matching the contents policy {list(pol_contents)[0]!s}")
            # generate a pin which matches the contents requirement
            r = _generate_pin_from_policy(list(pol_contents)[0], size=int(list(pin_pols)[0]))
            request.all_data["pin"] = r
        else:
            log.debug(f"Creating random OTP PIN with length {list(pin_pols)[0]!s}")
            request.all_data["pin"] = generate_password(size=int(list(pin_pols)[0]))

        # handle the PIN
        handle_pols = Match.user(g, scope=SCOPE.ENROLL, action=PolicyAction.PINHANDLING,
                                 user_object=user_object).action_values(unique=False)
        # We can have more than one pin handler policy. So we can process the
        #  PIN in several ways!
        for handle_pol in handle_pols:
            log.debug(f"Handle the random PIN with the class {handle_pol!s}")
            # The class comes from the policy action value, so unlike the modules named in
            # pi.cfg it is checked before it is imported. This is the load site rather than a
            # write site, because the value is a plain policy action and so reaches the server
            # through every path a policy can be written or imported through.
            check_module_allowed(handle_pol, PIN_HANDLERS, ConfigKey.PIN_HANDLER_MODULES,
                                 "pin handler class")
            package_name, class_name = handle_pol.rsplit(".", 1)
            pin_handler_class = get_module_class(package_name, class_name)
            pin_handler = pin_handler_class()
            # Send the PIN
            pin_handler.send(request.all_data["pin"],
                             request.all_data.get("serial", "N/A"),
                             user_object,
                             tokentype=tokentype,
                             logged_in_user=g.logged_in_user)

    return True


def realmadmin(request=None, action=None):
    """
    This decorator narrows what an administrator reads to what the matching admin policies grant.

    For the user-list action the realm, resolver and user conditions of the policies are all honoured, whether a
    realm was given or not, see :func:`_restrict_user_list`: ``request.pi_allowed_resolvers`` holds the resolvers
    the administrator may list in each realm, and ``request.pi_user_filter`` checks each user of a resolver for
    which every matching policy names the users. Both are None when they restrict nothing, and the user list
    applies them. Without a realm parameter, the realms with a resolver to list are added as the realm parameter.

    For any other action, without a realm parameter (or with an empty one), a realm granted by the matching
    policies (see :func:`~privacyidea.lib.policies.helper.admin_granted_realms`) is added to the parameters as a
    single realm string, as these endpoints expect one: the default realm if it is granted, otherwise the first
    one. A policy granting every realm leaves the parameter unset. A policy scoped only by user or resolver has
    no realm to add, so a request that names no user is refused.

    :param request: The HTTP request
    :param action: The action like ACTION.USERLIST
    """
    request.pi_allowed_resolvers = None
    request.pi_user_filter = None
    # This decorator is only valid for admins
    if g.logged_in_user.get("role") == ROLE.ADMIN:
        params = request.all_data
        if action == PolicyAction.USERLIST:
            # Without any admin policy nothing restricts the list.
            if g.policy_object.list_policies(scope=SCOPE.ADMIN, active=True):
                _restrict_user_list(request)
        elif not params.get("realm"):
            # An empty realm (e.g. "?realm=") is treated the same as an absent one:
            # otherwise a realm-restricted admin would be evaluated against an
            # empty realm instead of falling back to their granted realm(s).
            # A policy with no realm restriction means "all realms", and so does no matching policy at
            # all: both leave request.all_data without a realm filter so the downstream function queries
            # every realm.
            granted_realms = admin_granted_realms(action)
            if granted_realms == []:
                # The policies that grant this action are scoped by user or by resolver and carry no
                # realm, so the boundary cannot be written as a realm filter. Leaving the realm unset
                # would hand back every realm, which is what the request was supposed to be narrowed
                # away from. If the request names a user, check_base_action has scoped it against
                # that user and there is nothing unbounded left to refuse; if it names nobody, there
                # is no boundary left to apply and the request has to be turned away.
                if not params.get("user"):
                    raise PolicyError(_("Your permissions for this action are restricted to "
                                        "individual users or resolvers rather than to realms, so "
                                        "this request has to name the realm it applies to."))
            elif granted_realms:
                default_realm = get_default_realm()
                request.all_data["realm"] = default_realm if default_realm in granted_realms else granted_realms[0]

    return True


def resolver_realm_access(request=None, action=None):
    """
    Bind an operation that addresses a user store by resolver to the realms the admin may administer.

    An admin policy grants an action in a realm, while these endpoints take the user store from the
    resolver in the request. The two are independent: creating and deleting a user carry no realm at all,
    and where a realm is given nothing ties it to the resolver. Each resolver the request names is therefore
    resolved to the realms containing it, and for each at least one of them has to be granted by a matching
    policy. The user the request acts on is matched by the policy check of the endpoint.

    :param request: The HTTP request
    :param action: The action like PolicyAction.ADDUSER
    """
    if g.logged_in_user.get("role") != ROLE.ADMIN:
        return True

    params = request.all_data
    # Every resolver the request names, e.g. a resolver parameter next to the resolver of the path
    named_resolvers = (get_optional(params, "resolver"), get_optional(params, "resolvername"))
    resolvers = sorted({resolver for resolver in named_resolvers if resolver})
    if not resolvers:
        return True

    granted_realms = admin_granted_realms(action)
    if granted_realms is None:
        # Nothing restricts this admin: no admin policy at all, or one that carries no target scope
        return True
    if not granted_realms:
        # Restricted along a dimension a realm list cannot carry, so this resolver cannot be shown to
        # be inside the boundary. Refuse rather than widen it.
        raise PolicyError(_("You are not allowed to administer the resolver {0!s}.").format(resolvers[0]))

    realms = get_realms()
    for resolver in resolvers:
        resolver_realms = {realm for realm, realm_config in realms.items()
                           if resolver in [entry.get("name") for entry in realm_config.get("resolver", [])]}
        if not resolver_realms & set(granted_realms):
            raise PolicyError(_("You are not allowed to administer the resolver {0!s}.").format(resolver))

    return True


def resolver_config_access(request: Request = None, action: str = None) -> bool:
    """
    Verify the action like :func:`check_base_action` and bind the configuration of the stored resolver named in the
    request to the resolvers the admin's policies grant in every realm the resolver is part of, see
    :func:`~privacyidea.lib.policies.helper.admin_granted_resolvers`. A changed resolver changes the users of all
    these realms, like a stored bind password sent to another server. A request without a resolver name, or with the
    name of a resolver that does not exist yet, configures no stored resolver and passes.

    :param request: The HTTP request
    :param action: The action like PolicyAction.RESOLVERWRITE
    :return: True
    :raises PolicyError: if the admin may not administer the resolver
    """
    check_base_action(request=request, action=action)
    resolver = get_optional(request.all_data, "resolver")
    # The name of a stored resolver also matches it in another case, see save_resolver
    stored_resolvers = get_resolver_list(filter_resolver_name=resolver) if resolver else {}
    if not stored_resolvers:
        return True
    granted_resolvers = admin_granted_resolvers(action, every_realm=True)
    denied = sorted(set(stored_resolvers) - granted_resolvers) if granted_resolvers is not None else []
    if denied:
        raise PolicyError(_("You are not allowed to administer the resolver {0!s}.").format(", ".join(denied)))
    return True


def realm_membership_access(request: Request = None, action: str = None) -> bool:
    """
    Verify the action like :func:`check_base_action` and allow a request to change the resolvers of a realm only if
    the admin's policies grant every resolver the realm contains on any node, before and after the request, see
    :func:`~privacyidea.lib.policies.helper.admin_granted_resolvers`. The priorities decide which resolver a login
    name of the realm is resolved in, so any change to a realm with a resolver the admin may not administer, a
    priority as well, can redirect the users of that resolver. A policy for the whole realm grants all of its
    resolvers and the resolvers that are part of no realm, but not a resolver of another realm the request adds to it.

    Covers ``POST /realm/<realm>`` (the node-less resolvers, from the ``resolvers`` parameter),
    ``POST /realm/<realm>/node/<nodeid>`` (the resolvers of the node, from the ``resolver`` list of the body) and
    ``DELETE /realm/<realm>``, which removes every resolver of the realm on every node and, for the default realm,
    the default realm, see :func:`default_realm_access`. A POST that creates or changes the only realm also makes it
    the default realm, which needs ``resolverwrite`` for the whole realm, like ``POST /defaultrealm/<realm>``.
    Malformed resolver entries are left to the endpoint, which refuses them.

    :param request: The HTTP request
    :param action: The action like PolicyAction.RESOLVERWRITE
    :return: True
    :raises PolicyError: if the admin may not administer a resolver of the realm or the default realm
    """
    realm = _normalize_realm_of_path(request)
    check_base_action(request=request, action=action)
    if request.method == "DELETE":
        _check_default_realm_granted(request, action)
    elif get_default_realm() != realm and not [other for other in get_realms() if other != realm]:
        # set_realm makes the only realm the default realm
        _check_promoted_default_realm_granted(realm)
    granted_resolvers = admin_granted_resolvers(action)
    if granted_resolvers is None:
        return True
    params = request.all_data
    node = params.get("nodeid") if "nodeid" in request.view_args else None
    deletes = request.method == "DELETE"
    if deletes:
        names = []
    elif node:
        entries = params.get("resolver")
        names = ([entry.get("name") for entry in entries if isinstance(entry, dict)]
                 if isinstance(entries, list) else [])
    else:
        resolvers = params.get("resolvers") or []
        names = resolvers if isinstance(resolvers, list) else resolvers.split(",")
    # set_realm strips the names and skips empty ones, so " reso" and "reso" are the same resolver
    requested = {name.strip() for name in names if isinstance(name, str) and name.strip()}
    stored = {entry.get("name") for entry in get_realms(realm).get(realm, {}).get("resolver", [])}
    denied = sorted((stored | requested) - granted_resolvers)
    if denied:
        raise PolicyError(_("You are not allowed to administer the resolver {0!s}.").format(", ".join(denied)))
    return True


def default_realm_access(request: Request = None, action: str = None) -> bool:
    """
    Verify the action like :func:`check_base_action` and allow changing or removing the default realm only if the
    admin's policies grant the whole current default realm and, for ``POST /defaultrealm/<realm>``, the whole new one.
    The default realm decides where users without a realm are looked up, so replacing it changes the realm of those
    users. :func:`check_base_action` alone also accepts a policy for the new realm that grants only some of its users.
    ``DELETE /realm/<realm>`` only removes the default realm if it deletes that realm, so only then it is checked.

    :param request: The HTTP request
    :param action: The action like PolicyAction.RESOLVERDELETE
    :return: True
    :raises PolicyError: if the admin's policies do not grant the whole current or new default realm
    """
    _normalize_realm_of_path(request)
    check_base_action(request=request, action=action)
    _check_default_realm_granted(request, action)
    return True


def _normalize_realm_of_path(request: Request) -> str | None:
    """
    Write the realm of the request path to the request data as the endpoint reads it, with
    :func:`~privacyidea.lib.realm.normalize_realm_name`, so :func:`check_base_action` matches the policies against
    the realm that is acted on and not against another spelling of it, like a space for "-".

    :param request: The HTTP request
    :return: the normalized realm, or None if the path has no realm
    """
    if "realm" not in request.view_args:
        return None
    realm = normalize_realm_name(request.view_args["realm"])
    request.all_data["realm"] = realm
    return realm


def _check_default_realm_granted(request: Request, action: str) -> None:
    """
    The default realm part of :func:`default_realm_access`, which :func:`realm_membership_access` runs as well for
    ``DELETE /realm/<realm>``. :func:`~privacyidea.lib.realm.delete_realm` makes the last remaining realm the default
    realm if no default realm is left, so that realm needs ``resolverwrite`` for the whole realm, like
    ``POST /defaultrealm/<realm>``.

    :raises PolicyError: if the admin's policies do not grant the whole current, new or promoted default realm
    """
    default_realm = get_default_realm()
    new_realm = normalize_realm_name(request.view_args["realm"]) if request.method == "POST" else None
    promoted_realm = None
    if request.method == "DELETE" and "realm" in request.view_args:
        deleted_realm = normalize_realm_name(request.view_args["realm"])
        if default_realm and deleted_realm != default_realm:
            return
        remaining_realms = [realm for realm in get_realms() if realm != deleted_realm]
        if len(remaining_realms) == 1:
            promoted_realm = remaining_realms[0]
    if not default_realm and not new_realm and not promoted_realm:
        return
    granted_realms = admin_granted_realms(action, whole_realms=True)
    if granted_realms is not None:
        if default_realm and default_realm not in granted_realms:
            raise PolicyError(_("You are not allowed to change the default realm {0!s}.").format(default_realm))
        if new_realm and new_realm not in granted_realms:
            raise PolicyError(_("You are not allowed to set the realm {0!s} as default realm.").format(new_realm))
    if promoted_realm:
        _check_promoted_default_realm_granted(promoted_realm)


def _check_promoted_default_realm_granted(realm: str) -> None:
    """
    A realm that becomes the default realm as a side effect - the only realm that is left or created - needs
    ``resolverwrite`` for the whole realm, like ``POST /defaultrealm/<realm>``.

    :param realm: the realm that becomes the default realm
    :raises PolicyError: if the admin's policies do not grant ``resolverwrite`` for the whole realm
    """
    writable_realms = admin_granted_realms(PolicyAction.RESOLVERWRITE, whole_realms=True)
    if writable_realms is not None and realm not in writable_realms:
        raise PolicyError(_("You are not allowed to set the realm {0!s} as default realm.").format(realm))


def _field_matches(policy_values: list[str] | None, value: str, case_insensitive: bool = False) -> bool:
    """
    Whether a target field of a policy matches the value, compared the way the policy engine compares it: the field
    is empty, or names the value - also as ``*`` or a regular expression - without excluding it.
    """
    if not policy_values:
        return True
    if case_insensitive:
        policy_values = [policy_value.lower() for policy_value in policy_values]
        value = value.lower()
    value_found, value_excluded = PolicyClass._search_value(policy_values, value)
    return value_found and not value_excluded


def _restrict_user_list(request: Request) -> None:
    """
    Keep the resolvers the administrator may list in each realm, and a check of the users of those resolvers for
    which every matching policy names the users, see :func:`realmadmin`. Without a realm parameter, the realms
    with a resolver to list become the realm parameter.

    Only the realms the user list will query are matched, each once. The resolver and the user fields are then
    compared here, with the policy engine's own comparison, rather than in another match: given a resolver without
    a user, the engine drops every policy with check_all_resolvers, and a match per listed user would scan every
    policy again for each of them. A policy with check_all_resolvers therefore grants the resolvers its field names,
    like any other policy.
    """
    params = request.all_data
    all_realms = get_realms()
    requested_realms = split_realms(params.get("realm"))
    requested_resolver = get_optional(params, "resolver")
    if requested_realms:
        realms = [realm for realm in requested_realms if realm in all_realms]
    elif requested_resolver:
        realms = [realm for realm, realm_config in all_realms.items()
                  if requested_resolver in [entry.get("name") for entry in realm_config.get("resolver", [])]]
    else:
        realms = list(all_realms)

    allowed_resolvers = {}
    user_restricted = {}
    everything_allowed = True
    for realm in realms:
        realm_policies = Match.generic(g, scope=SCOPE.ADMIN, action=PolicyAction.USERLIST, realm=realm,
                                       adminrealm=g.logged_in_user.get("realm"),
                                       adminuser=g.logged_in_user.get("username")).policies(write_to_audit_log=False)
        allowed_resolvers[realm] = []
        for resolver in [entry.get("name") for entry in all_realms[realm].get("resolver", [])]:
            policies = [policy for policy in realm_policies if _field_matches(policy.get("resolver"), resolver)]
            if not policies:
                everything_allowed = False
                continue
            allowed_resolvers[realm].append(resolver)
            if all(policy.get("user") for policy in policies):
                user_restricted[(realm, resolver)] = policies
    if not everything_allowed:
        request.pi_allowed_resolvers = allowed_resolvers
        if not params.get("realm"):
            listed_realms = [realm for realm, resolvers in allowed_resolvers.items() if resolvers]
            if listed_realms:
                request.all_data["realm"] = listed_realms if len(listed_realms) > 1 else listed_realms[0]
    if user_restricted:
        def user_allowed(realm: str, resolver: str, username: str | None) -> bool:
            policies = user_restricted.get((realm, resolver))
            if policies is None:
                return True
            # A user without a login name can not match a policy that names the users.
            return bool(username) and any(
                _field_matches(policy.get("user"), username, bool(policy.get("user_case_insensitive")))
                for policy in policies)

        request.pi_user_filter = user_allowed


def check_otp_pin(request: Request | None = None, action: str | None = None) -> bool:
    """
    This policy function checks if the OTP PIN that is about to be set
    follows the OTP PIN policies ACTION.OTPPINMAXLEN, ACTION.OTPPINMINLEN and
    ACTION.OTPPINCONTENTS and token-type-specific PIN policy actions in the
    SCOPE.USER or SCOPE.ADMIN. It is used to decorate the API functions.

    The PIN that is checked is the parameter the endpoint stores: "otppin" for setting the PIN
    (``action`` SETPIN), "pin" everywhere else. A PIN that is not given is checked as an empty one.
    For a rollover, the verification of an enrollment or the continuation of an enrollment (the second
    step of a two-step enrollment, only for ``action`` INIT), the PIN policies only apply when a PIN is given.

    Token types that do not use a PIN at all (``using_pin = False``) are exempt, whether the
    request identifies the token by serial or, as at enrollment, only by its type. The
    exemption by type only applies when no PIN was supplied at all: the enrollment form does
    not offer a PIN for these types, but the certificate token encrypts the PKCS#12 container
    with the PIN when one is given, so a PIN that is actually sent still has to satisfy the
    policies.

    :param request: The request that is intercepted during the API call
    :param action: The action of the endpoint: INIT for the enrollment (/token/init and the container template
        enrollment), SETPIN for /token/setpin, ASSIGN for /token/assign. Only INIT may continue a pending
        enrollment, so any other value (including None) always applies the PIN policies.
    :return: True if the PIN policies are met or do not apply
    :raises PolicyError: If the PIN does not match the minimum length, maximum length or contents policy
    """
    params = request.all_data
    pin_parameter = "otppin" if action == PolicyAction.SETPIN else "pin"
    pin = params.get(pin_parameter) or ""
    serial = params.get("serial")
    tokentype = params.get("type")
    rollover = params.get("rollover")
    verify = params.get("verify")
    # Only the enrollment (/token/init and the container template enrollment) passes the action INIT and may
    # continue a pending enrollment. Every other caller always applies the PIN policies: /token/assign and
    # /token/setpin store the PIN they are given, and an unknown caller must not skip them by accident.
    token = _get_single_token(serial)
    continues_enrollment = action == PolicyAction.INIT and _continues_enrollment(token, params)
    if (rollover or verify or continues_enrollment) and params.get(pin_parameter) is None:
        log.debug(f"No PIN given for the rollover ({rollover}), verification ({verify}) or continued enrollment, "
                  f"skipping the PIN policies.")
        return True
    if not serial and action == PolicyAction.SETPIN:
        path_elems = request.path.split("/")
        serial = path_elems[-1]
        # Also set it for later use
        request.all_data["serial"] = serial
        token = _get_single_token(serial)
    pin_user = request.User
    if serial:
        # if this is a token, that does not use a pin, we ignore this check
        # And immediately return true
        if token is not None:
            if token.using_pin is False:
                return True
            tokentype = token.token.tokentype
            # Fall back to the token owner only when no user was supplied, so an admin setting a
            # PIN by serial still gets the owner's realm/user-scoped PIN policy. Guarding on
            # token_owner matters: for an unowned token .user is None, and passing None to
            # check_pin would match every policy instead of only the unscoped ones.
            token_owner = token.user
            if token_owner and not request.User:
                pin_user = token_owner
    # the default tokentype is still HOTP. Token types are stored in lower case, and so are the names of the
    # type-specific PIN policy actions.
    tokentype = (tokentype or "hotp").lower()
    token_class = get_token_class(tokentype)
    if token_class and token_class.using_pin is False and not pin:
        log.debug(f"Token type {tokentype} does not use a PIN and none was given, skipping the PIN policies.")
        return True
    check_pin(g, pin, tokentype, pin_user)
    return True


def check_application_tokentype(request=None, action=None):
    """
    This pre policy checks if the request is allowed to specify the tokentype.
    If the policy is not set, a possibly set parameter "type" is removed
    from the request.

    Check ACTION.APPLICATION_TOKENTYPE

    This decorator should wrap
        /validate/check and /validate/triggerchallenge.

    :param request: The request that is intercepted during the API call
    :type request: Request Object
    :param action: An optional Action
    :type action: basestring
    :returns: Always true. Modified the parameter request
    """
    application_allowed = Match.generic(g, scope=SCOPE.AUTHZ,
                                        action=PolicyAction.APPLICATION_TOKENTYPE,
                                        user_object=request.User,
                                        active=True).any()

    # if the application is not allowed, we remove the tokentype
    if not application_allowed and "type" in request.all_data:
        log.info("Removing parameter 'type' from request, "
                 "since application is not allowed to authenticate by token type.")
        del request.all_data["type"]

    return True


def sms_identifiers(request=None, action=None):
    """
    This is a token specific wrapper for sms tokens
    to be used with the endpoint /token/init.
    According to the policy scope=SCOPE.ADMIN or scope=SCOPE.USER
    action=SMSACTION.GATEWAYS the sms.identifier is only allowed to be set to the listed gateways.

    :param request:
    :param action:
    :return:
    """
    sms_identifier = request.all_data.get("sms.identifier")
    if sms_identifier:
        from privacyidea.lib.tokens.smstoken import SMSAction
        pols = Match.admin_or_user(g, action=SMSAction.GATEWAYS, user_obj=request.User).action_values(unique=False)
        gateway_identifiers = []

        for p in pols:
            gateway_identifiers.append(p)
        if sms_identifier not in gateway_identifiers:
            log.warning(f"{sms_identifier!s} not in {gateway_identifiers!s}")
            raise PolicyError("The requested sms.identifier is not allowed to be enrolled.")

    return True


def papertoken_count(request=None, action=None):
    """
    This is a token specific wrapper for paper token for the endpoint
    /token/init.
    According to the policy scope=SCOPE.ENROLL,
    action=PAPERACTION.PAPER_COUNT it sets the parameter papertoken_count to
    enroll a paper token with such many OTP values.

    :param request:
    :param action:
    :return:
    """
    from privacyidea.lib.tokens.papertoken import PAPERACTION
    pols = Match.user(g, scope=SCOPE.ENROLL, action=PAPERACTION.PAPERTOKEN_COUNT,
                      user_object=request.User).action_values(unique=True)
    if pols:
        papertoken_count = list(pols)[0]
        request.all_data["papertoken_count"] = papertoken_count

    return True


def tantoken_count(request=None, action=None):
    """
    This is a token specific wrapper for tan token for the endpoint
    /token/init.
    According to the policy scope=SCOPE.ENROLL,
    action=TANACTION.TANTOKEN_COUNT it sets the parameter tantoken_count to
    enroll a tan token with such many OTP values.

    :param request:
    :param action:
    :return:
    """
    from privacyidea.lib.tokens.tantoken import TANAction
    pols = Match.user(g, scope=SCOPE.ENROLL, action=TANAction.TANTOKEN_COUNT,
                      user_object=request.User).action_values(unique=True)
    if pols:
        tantoken_count = list(pols)[0]
        request.all_data["tantoken_count"] = tantoken_count

    return True


def encrypt_pin(request=None, action=None):
    """
    This policy function is to be used as a decorator for several API functions.
    E.g. token/assign, token/setpin, token/init
    If the policy is set to define the PIN to be encrypted,
    the request.all_data is modified like this:
    encryptpin = True

    It uses the policy SCOPE.ENROLL, ACTION.ENCRYPTPIN
    """
    params = request.all_data
    user_object = get_user_from_param(params)
    # get the length of the random PIN from the policies
    pin_pols = Match.user(g, scope=SCOPE.ENROLL, action=PolicyAction.ENCRYPTPIN,
                          user_object=user_object).policies()
    if pin_pols:
        request.all_data["encryptpin"] = "True"
    else:
        if "encryptpin" in request.all_data:
            del request.all_data["encryptpin"]

    return True


def enroll_pin(request=None, action=None):
    """
    This policy function is used as decorator for init token.
    It checks, if the user or the admin is allowed to set a token PIN during
    enrollment. If not, and a PIN is provided, it raises a PolicyError to
    block the enrollment.
    """
    resolver = request.User.resolver if request.User else None
    (role, username, userrealm, adminuser, adminrealm) = determine_logged_in_userparams(g.logged_in_user,
                                                                                        request.all_data)
    allowed_action = Match.generic(g, scope=role,
                                   action=PolicyAction.ENROLLPIN,
                                   user_object=request.User,
                                   user=username,
                                   resolver=resolver,
                                   realm=userrealm,
                                   adminrealm=adminrealm,
                                   adminuser=adminuser,
                                   active=True).allowed()

    if not allowed_action:
        # Not allowed to set a PIN during enrollment!
        if "pin" in request.all_data:
            raise PolicyError(f"Setting a PIN is not allowed due to missing '{PolicyAction.ENROLLPIN}' right.")
    return True


def refuse_unencodable_pins(request: Request = None, action: str = None) -> bool:
    """
    This policy function refuses a request that sets a PIN that UTF-8 cannot encode, for example with a lone surrogate
    character. The PIN is refused like a character that the PIN contents policy does not allow.

    It decorates ``/token/init``, ``/token/assign`` and ``/token/setpin``, and checks only the parameters that the
    endpoint stores as a PIN: "otppin", "userpin" and "sopin" for setting the PIN (``action`` SETPIN), "pin"
    everywhere else, and also "motppin" for an mOTP token (``action`` "init"). The endpoint ignores the other
    parameters, so their values are not checked. The passkey token ignores "pin" at enrollment, so it is not checked
    there.

    On ``/token/assign`` and ``/token/setpin`` it runs before the other policy functions. On ``/token/init`` it runs
    after check_token_init, which checks the rights on an existing token and writes the type of the token to the
    request data: the type of an existing token, else the requested type or hotp. So the type of a token is not told
    to a caller without rights on it. It also runs after init_random_pin, which replaces the PIN of the request with
    a random PIN, so only the PIN that the token gets is checked. In both cases it runs before the pre event
    handlers, so a refused request changes nothing. Because of this, a pre event handler that removes or replaces
    the PIN of the request does not prevent the refusal.

    :raises PolicyError: if one of the checked parameters cannot be encoded
    """
    params = request.all_data
    # Only /token/init reads the type. The PIN check on /token/assign and /token/setpin does not depend on a type, so a
    # type value in their request data does not change the check. On /token/init, check_token_init wrote the type in
    # lower case.
    if action == PolicyAction.SETPIN:
        pin_parameters = ["otppin", "userpin", "sopin"]
    elif action != "init":
        pin_parameters = ["pin"]
    elif params.get("type") == "passkey":
        pin_parameters = []
    elif params.get("type") == "motp":
        # The mOTP token stores the parameter motppin as its user PIN
        pin_parameters = ["pin", "motppin"]
    else:
        pin_parameters = ["pin"]
    for key in pin_parameters:
        refuse_unencodable_pin(params.get(key))
    return True


def init_token_defaults(request=None, action=None):
    """
    This policy function is used as a decorator for the API init function.
    Depending on policy settings it can add token specific default values
    like totp_hashlib, hotp_hashlib, totp_otplen...
    """
    params = request.all_data
    ttype = params.get("type") or "hotp"
    token_class = get_token_class(ttype)
    if token_class is None:
        raise ParameterError(f"Unknown token type: {ttype}")
    default_settings = token_class.get_default_settings(g, params)
    log.debug(f"Adding default settings {default_settings!s} for token type {ttype!s}")
    request.all_data.update(default_settings)
    return True


def init_token_length_contents(request=None, action=None):
    """
    This policy function is to be used as a decorator in the API token init function.

    It sets the length and the contents of the password, which is generated for token types that are derived from
    the password token, like 'pw', 'registration' and 'applspec'.

    The values are taken from the policies ``<type>.length`` and ``<type>.contents`` or, if there is no policy, from
    the defaults of the token class. They are added to request.all_data as

    { 'pw.length': '10', 'pw.contents': 'cn' }

    Both values are always set, so that request parameters of the same names can not define the generated password.
    """
    from privacyidea.lib.tokens.passwordtoken import PasswordTokenClass
    no_content_policy = True
    no_length_policy = True
    params = request.all_data
    tokentype = params.get("type")
    token_class = get_token_class(tokentype) if isinstance(tokentype, str) else None
    if not token_class or not issubclass(token_class, PasswordTokenClass):
        return True
    length_action, contents_action = token_class.get_password_policy_actions()

    user_object = get_user_from_param(params)
    length_pols = Match.user(g, scope=SCOPE.ENROLL, action=length_action,
                             user_object=user_object).action_values(unique=True)
    if len(length_pols) == 1:
        request.all_data[length_action] = list(length_pols)[0]
        no_length_policy = False
    content_pols = Match.user(g, scope=SCOPE.ENROLL, action=contents_action,
                              user_object=user_object).action_values(unique=True)
    if len(content_pols) == 1:
        request.all_data[contents_action] = list(content_pols)[0]
        no_content_policy = False
    # if there is no policy, set defaults.
    if no_length_policy:
        request.all_data[length_action] = token_class.default_length
    if no_content_policy:
        request.all_data[contents_action] = token_class.default_contents
    return True


def init_tokenlabel(request=None, action=None):
    """
    This policy function is to be used as a decorator in the API init function.
    It adds the tokenlabel definition to the params like this:
    params : { "tokenlabel": "<u>@<r>" }

    In addition, it adds the tokenissuer to the params like this:
    params : { "tokenissuer": "privacyIDEA instance" }

    It also checks if the force_app_pin policy is set and adds the corresponding
    value to params.

    It uses the policy SCOPE.ENROLL, ACTION.TOKENLABEL and ACTION.TOKENISSUER
    to set the tokenlabel and tokenissuer
    of Smartphone tokens during enrollment and this fill the details of the
    response.
    """
    params = request.all_data
    user_object = get_user_from_param(params)
    token_type = get_optional(params, "type", default="hotp").lower()
    request.all_data = get_init_tokenlabel_parameters(g, params=params, token_type=token_type, user_object=user_object)
    return True


def init_ca_connector(request=None, action=None):
    """
    This is a pre decorator for the endpoint '/token/init'.
    It reads the policy scope=enrollment, action=certificate_ca_connector and
    sets the API parameter "ca" accordingly.

    :param request: The request to enhance
    :return: None, but we modify the request
    """
    params = request.all_data
    user_object = get_user_from_param(params)
    token_type = get_optional(request.all_data, "type")
    if token_type and token_type.lower() == "certificate":
        # get the CA connectors from the policies
        ca_pols = Match.user(g, scope=SCOPE.ENROLL, action=CERTIFICATE_ACTION.CA_CONNECTOR,
                             user_object=user_object).action_values(unique=True)
        if len(ca_pols) == 1:
            # The policy was set, so we need to set the CA in the request
            request.all_data["ca"] = list(ca_pols)[0]


def init_ca_template(request=None, action=None):
    """
    This is a pre decorator for the endpoint '/token/init'.
    It reads the policy scope=enrollment, action=certificate_template and
    sets the API parameter "template" accordingly.

    :param request: The request to enhance
    :return: None, but we modify the request
    """
    params = request.all_data
    user_object = get_user_from_param(params)
    token_type = get_optional(request.all_data, "type")
    if token_type and token_type.lower() == "certificate":
        # get the CA template from the policies
        template_pols = Match.user(g, scope=SCOPE.ENROLL, action=CERTIFICATE_ACTION.CERTIFICATE_TEMPLATE,
                                   user_object=user_object).action_values(unique=True)
        if len(template_pols) == 1:
            # The policy was set, so we need to set the template in the request
            request.all_data["template"] = list(template_pols)[0]


def init_subject_components(request=None, action=None):
    """
    This is a pre decorator for the endpoint '/token/init'.
    It reads the policy scope=enrollment, action=certificate_request_subject_component and
    sets the API parameter "subject_component" accordingly.

    :param request: The request to enhance
    :return: None, but we modify the request
    """
    params = request.all_data
    user_object = get_user_from_param(params)
    token_type = get_optional(request.all_data, "type")
    if token_type and token_type.lower() == "certificate":
        # get the subject list from the policies
        subject_pols = Match.user(g, scope=SCOPE.ENROLL,
                                  action=CERTIFICATE_ACTION.CERTIFICATE_REQUEST_SUBJECT_COMPONENT,
                                  user_object=user_object).action_values(unique=False)
        if len(list(subject_pols)):
            # The policy was set, we need to add the list to the parameters
            request.all_data["subject_components"] = list(subject_pols)


def twostep_enrollment_activation(request=None, action=None):
    """
    This policy function enables the two-step enrollment process according
    to the configured policies.
    It is used to decorate the ``/token/init`` endpoint.

    If a ``<type>_2step`` policy matches, the ``2stepinit`` parameter is handled according to the policy.
    With ``force``, it is set for a new token and for a token that is rolled over: like
    :func:`check_token_init`, a request for a token whose enrollment is not pending rolls it over, with or without the
    ``rollover`` parameter. Such a request must not contain ``verify``, because only a token in the state ``verify``
    is verified. If no policy matches, the ``2stepinit`` parameter is removed from the request data.

    The policies are matched for ``request.User``: for a request that names only the serial of a token, this is the
    owner of the token.
    """
    user_object = request.User
    serial = get_optional(request.all_data, "serial")
    # check_token_init runs before and writes the type of an existing token to the request data
    token_type = get_optional(request.all_data, "type", default="hotp").lower()
    token = _get_single_token(serial)
    # Differentiate between an admin enrolling a token for the
    # user and a user self-enrolling a token.
    # In any case, the policy's user attribute is matched against the
    # currently logged-in user (which may be the admin or the
    # self-enrolling user).
    # Tokentypes have separate twostep actions
    action = f"{token_type}_2step"
    twostep_enabled_pols = Match.admin_or_user(g, action=action, user_obj=user_object).action_values(unique=True)
    if twostep_enabled_pols:
        enabled_setting = list(twostep_enabled_pols)[0]
        if enabled_setting == "allow":
            # The user is allowed to pass 2stepinit=1
            pass
        elif enabled_setting == "force":
            # A token in a pending enrollment state is in the second step of its enrollment or in its
            # verification, every other token is rolled over
            rolled_over = token is not None and token.rollout_state not in RolloutState.enrollment_pending_states()
            if rolled_over and get_optional(request.all_data, "verify"):
                raise ParameterError(f"The token {serial} is not waiting for the verification of its enrollment.")
            if not token or rolled_over:
                request.all_data["2stepinit"] = 1
        else:
            raise PolicyError(f"Unknown 2step policy setting: {enabled_setting}")
    else:
        # If no policy matches, the user is not allowed
        # to pass 2stepinit
        # Force two-step initialization to be None
        if "2stepinit" in request.all_data:
            del request.all_data["2stepinit"]
    return True


def twostep_enrollment_parameters(request=None, action=None):
    """
    If the ``2stepinit`` parameter is set to true, this policy function
    reads additional configuration from policies and adds it
    to ``request.all_data``, that is:

     * ``{type}_2step_serversize`` is written to ``2step_serversize``
     * ``{type}_2step_clientsize`` is written to ``2step_clientsize``
     * ``{type}_2step_difficulty`` is written to ``2step_difficulty``

    If no policy matches, the value passed by the user is kept.

    This policy function is used to decorate the ``/token/init`` endpoint.
    """
    # check_token_init runs before and writes the type of an existing token to the request data
    token_type = get_optional(request.all_data, "type", default="hotp").lower()
    # Differentiate between an admin enrolling a token for the
    # user and a user self-enrolling a token.
    (role, username, userrealm, adminuser, adminrealm) = determine_logged_in_userparams(g.logged_in_user,
                                                                                        request.all_data)
    # Tokentypes have separate twostep actions
    if is_true(get_optional(request.all_data, "2stepinit")):
        parameters = ("2step_serversize", "2step_clientsize", "2step_difficulty")
        for parameter in parameters:
            action = f"{token_type}_{parameter}"
            # SCOPE.ENROLL does not have an admin realm
            action_values = Match.generic(g, action=action,
                                          scope=SCOPE.ENROLL,
                                          user=username,
                                          realm=userrealm,
                                          user_object=request.User).action_values(unique=True)
            if action_values:
                request.all_data[parameter] = list(action_values)[0]


def verify_enrollment(request=None, action=None):
    """
    This is used to verify an already enrolled token.
    The parameter "verify" is used to do so. If successful,
    the current rollout_state "verify" of the token will be changed to "enrolled".

    :param request:
    :param action:
    :return:
    """
    serial = get_optional(request.all_data, "serial")
    # Early exit: no serial provided
    if not serial:
        return

    # Lookup the token
    token_list = get_tokens(serial=serial)
    if len(token_list) != 1:
        log.debug(
            f"Found {len(token_list)!s} tokens with serial {serial!s}. Expected 1. Enrollment can not be verified."

        )
        return

    token = token_list[0]
    # Early exit: token not in verify_pending state
    if token.rollout_state != RolloutState.VERIFY_PENDING:
        return

    # Check if verify parameter is present
    verify = get_optional(request.all_data, "verify")
    if not verify:
        raise ParameterError("Token is in verify_pending state but 'verify' parameter is missing.")

    # Verify the token enrollment
    log.debug(f"Verifying the token enrollment for token {serial!s}.")
    r = token.verify_enrollment(verify)
    log.info(f"Result of enrollment verification for token {serial!s}: {r!s}")
    if r:
        token.token.rollout_state = RolloutState.ENROLLED
        token.token.save()  # todo evaluate
    else:
        raise ParameterError("Verification of the new token failed.")


def check_max_token_user(request=None, action=None, token_type=None):
    """
    Pre Policy
    This checks the maximum token per user policy.
    Check ACTION.MAXTOKENUSER
    Check ACTION.MAXACTIVETOKENUSER

    This decorator can wrap:
        /token/init  (with a realm and user)
        /token/assign

    :param request:
    :param action:
    :param token_type:
    :return: True otherwise raises an Exception
    """
    error_msg = "The number of tokens for this user is limited!"
    error_msg_type = "The number of tokens of type {0!s} for this user is limited!"
    error_msg_active_limit = "The number of active tokens for this user is limited!"
    error_msg_type_limit = "The number of active tokens of type {0!s} for this user is limited!"
    params = request.all_data
    serial = get_optional(params, "serial")
    user_object = get_user_from_param(params)
    if user_object.is_empty() and serial:
        try:
            user_object = get_token_owner(serial) or User()
        except ResourceNotFoundError:
            # in case of token init the token does not yet exist in the db
            pass
    if user_object.login:
        # prefer the explicit token_type
        tokentype = token_type or get_optional(params, "type")
        if not tokentype:
            if serial:
                # If we have a serial but no tokentype, we can get the tokentype from
                # the token, if it exists
                tokentype = get_token_type(serial) or "hotp"
            else:
                tokentype = "hotp"
        # Token types are stored in lower case, and so are the names of the type-specific policy actions
        tokentype = tokentype.lower()

        # check maximum number of type specific tokens of user
        limit_list = Match.user(g, scope=SCOPE.ENROLL,
                                action=f"{tokentype!s}_{PolicyAction.MAXTOKENUSER!s}",
                                user_object=user_object).action_values(unique=False, write_to_audit_log=False)
        if limit_list:
            # we need to check how many tokens of this specific type the user already has assigned!
            tokenobject_list = get_tokens(user=user_object, tokentype=tokentype)
            if serial and serial in [tok.token.serial for tok in tokenobject_list]:
                # If a serial is provided and this token already exists, the
                # token can be regenerated
                pass
            else:
                already_assigned_tokens = len(tokenobject_list)
                max_value = max([int(x) for x in limit_list])
                if already_assigned_tokens >= max_value:
                    g.audit_object.add_policy(limit_list.get(str(max_value)))
                    raise PolicyError(error_msg_type.format(tokentype))

        # check maximum tokens of user
        limit_list = Match.user(g, scope=SCOPE.ENROLL, action=PolicyAction.MAXTOKENUSER,
                                user_object=user_object).action_values(unique=False, write_to_audit_log=False)
        if limit_list:
            # we need to check how many tokens the user already has assigned!
            tokenobject_list = get_tokens(user=user_object)
            if serial and serial in [tok.token.serial for tok in tokenobject_list]:
                # If a serial is provided and this token already exists, the
                # token can be regenerated
                pass
            else:
                already_assigned_tokens = len(tokenobject_list)
                max_value = max([int(x) for x in limit_list])
                if already_assigned_tokens >= max_value:
                    g.audit_object.add_policy(limit_list.get(str(max_value)))
                    raise PolicyError(error_msg)

        # check maximum active tokens of user
        limit_list = Match.user(g, scope=SCOPE.ENROLL,
                                action=f"{tokentype!s}_{PolicyAction.MAXACTIVETOKENUSER!s}",
                                user_object=user_object).action_values(unique=False, write_to_audit_log=False)
        if limit_list:
            # we need to check how many active tokens the user already has assigned!
            tokenobject_list = get_tokens(user=user_object, active=True, tokentype=tokentype)
            if serial and serial in [tok.token.serial for tok in tokenobject_list]:
                # If a serial is provided and this token already exists, the
                # token can be regenerated
                pass
            else:
                already_assigned_tokens = len(tokenobject_list)
                max_value = max([int(x) for x in limit_list])
                if already_assigned_tokens >= max_value:
                    g.audit_object.add_policy(limit_list.get(str(max_value)))
                    raise PolicyError(error_msg_type_limit.format(tokentype))

        # check maximum active tokens of user
        limit_list = Match.user(g, scope=SCOPE.ENROLL, action=PolicyAction.MAXACTIVETOKENUSER,
                                user_object=user_object).action_values(unique=False, write_to_audit_log=False)
        if limit_list:
            # we need to check how many active tokens the user already has assigned!
            tokenobject_list = get_tokens(user=user_object, active=True)
            if serial and serial in [tok.token.serial for tok in tokenobject_list]:
                # If a serial is provided and this token already exists (and is active), the
                # token can be regenerated. If the token would be inactive, regenerating this
                # token would reactivate it and thus the user would have more tokens!
                pass
            else:
                already_assigned_tokens = len(tokenobject_list)
                max_value = max([int(x) for x in limit_list])
                if already_assigned_tokens >= max_value:
                    g.audit_object.add_policy(limit_list.get(str(max_value)))
                    raise PolicyError(error_msg_active_limit)

    return True


def check_max_token_realm(request=None, action=None):
    """
    Pre Policy
    This checks the maximum token per realm.
    Check ACTION.MAXTOKENREALM

    This decorator can wrap:
        /token/init  (with a realm and user)
        /token/assign
        /token/tokenrealms

    :param request: The request that is intercepted during the API call
    :type request: Request Object
    :param action: An optional Action
    :type action: basestring
    :return: True otherwise raises an Exception
    """
    ERROR = "The number of tokens in this realm is limited!"
    params = request.all_data
    user_object = get_user_from_param(params)
    if user_object:
        realm = user_object.realm
    else:  # pragma: no cover
        realm = params.get("realm")

    if realm:
        limit_list = Match.realm(g, scope=SCOPE.ENROLL, action=PolicyAction.MAXTOKENREALM,
                                 realm=realm).action_values(unique=False, write_to_audit_log=False)
        if limit_list:
            # we need to check how many tokens the realm already has assigned!
            tokenobject_list = get_tokens(realm=realm)
            serial = params.get("serial")
            if serial and serial in [token.token.serial for token in tokenobject_list]:
                # The token of the request is already in the realm, so the request does not add a token to the
                # realm: for example the second step or the verification of an enrollment, or an assignment
                return True
            already_assigned_tokens = len(tokenobject_list)
            max_value = max([int(x) for x in limit_list])
            if already_assigned_tokens >= max_value:
                g.audit_object.add_policy(limit_list.get(str(max_value)))
                raise PolicyError(ERROR)
    return True


def set_realm(request=None, action=None):
    """
    Pre Policy
    This pre condition gets the current realm and verifies if the realm
    should be rewritten due to the policy definition of the setrealm action in the authorization scope.
    I takes the realm from the request and - if a policy matches - replaces
    this realm with the realm defined in the policy

    The policy set_realm in the authentication scope takes precedence over this policy.

    Check ACTION.SETREALM

    This decorator should wrap
        /validate/check

    :param request: The request that is intercepted during the API call
    :type request: Request Object
    :param action: An optional Action
    :type action: basestring
    :returns: Always true. Modified the parameter request
    """
    # At the moment a realm parameter with no user parameter returns a user
    # object like "@realm". If this is changed one day, we need to also fetch
    #  the realm
    if request.User and request.User.login and not g.get("policies", {}).get(PolicyAction.SET_REALM):
        user_object = request.User
        username = user_object.login
        policy_match = Match.user(g, scope=SCOPE.AUTHZ, action=PolicyAction.SETREALM,
                                  user_object=user_object)
        new_realm = policy_match.action_values(unique=False)
        if len(new_realm) > 1:
            raise PolicyError("I do not know, to which realm I should set the "
                              "new realm. Conflicting policies exist.")
        elif len(new_realm) == 1:
            # There is one specific realm, which we set in the request
            request.all_data["realm"] = list(new_realm)[0]
            # We also need to update the user
            request.User = User(username, request.all_data["realm"])

    return True


def required_email(request=None, action=None):
    """
    This precondition checks if the "email" parameter matches the regular
    expression in the policy scope=register, action=requiredemail.
    See :ref:`policy_requiredemail`.

    Check ACTION.REQUIREDEMAIL

    This decorator should wrap POST /register

    :param request: The Request Object
    :param action: An optional Action
    :return: Modifies the request parameters or raises an Exception
    """
    email = get_optional(request.all_data, "email")
    email_found = False
    email_pols = Match.action_only(g, scope=SCOPE.REGISTER, action=PolicyAction.REQUIREDEMAIL).action_values(
        unique=False)
    if email and email_pols:
        for email_pol in email_pols:
            # The policy is only "/regularexpr/".
            search = email_pol.strip("/")
            if re.findall(search, email):
                email_found = True
        if not email_found:
            raise RegistrationError("This email address is not allowed to "
                                    "register!")

    return True


def check_custom_user_attributes(request=None, action=None):
    """
    This pre condition checks for the policies delete_custom_user_attributes and
    set_custom_user_attributes, if the user or admin is allowed to set or deleted
    the requested attribute.

    It decorates POST /user/attribute and DELETE /user/attribute/...

    :param request: The request that is intercepted during the API call
    :type request: Request Object
    :param action: An optional action, (would be set/delete)
    :return: Raises a PolicyError, if the wrong attribute is given.
    """
    ERROR = "You are not allowed to {0!s} the custom user attribute {1!s}!"
    is_allowed = False
    if action == "delete":
        attr_pol_dict = Match.admin_or_user(g, action=PolicyAction.DELETE_USER_ATTRIBUTES,
                                            user_obj=request.User).action_values(unique=False,
                                                                                 allow_white_space_in_action=True)
        attr_key = request.all_data.get("attrkey")
        for attr_pol_val in attr_pol_dict:
            attr_pol_list = [x.strip() for x in attr_pol_val.strip().split() if x]
            if attr_key in attr_pol_list or "*" in attr_pol_list:
                is_allowed = True
                break
        if is_allowed:
            g.audit_object.add_policy(attr_pol_dict.get(attr_pol_val))
        else:
            raise PolicyError(ERROR.format(action, attr_key))
    elif action == "set":
        attr_pol_dict = Match.admin_or_user(g, action=PolicyAction.SET_USER_ATTRIBUTES,
                                            user_obj=request.User).action_values(unique=False,
                                                                                 allow_white_space_in_action=True)
        attr_key = request.all_data.get("key")
        attr_value = request.all_data.get("value")
        for pol_string in attr_pol_dict:
            pol_dict = parse_string_to_dict(pol_string)
            if attr_value in pol_dict.get(attr_key, []):
                # It is allowed to set the key to this value
                is_allowed = True
                break
            if attr_value in pol_dict.get("*", []):
                # this value can be set in any key
                is_allowed = True
                break
            if "*" in pol_dict.get(attr_key, []):
                # This key can be set to any value
                is_allowed = True
                break
            if "*" in pol_dict.get("*", []):
                # Any key can be set to any value
                is_allowed = True
                break
        if is_allowed:
            g.audit_object.add_policy(attr_pol_dict.get(pol_string))
        else:
            raise PolicyError(ERROR.format(action, attr_key))


def auditlog_age(request=None, action=None):
    """
    This pre condition checks for the policy auditlog_age and set the
    "timelimit" parameter of the audit search API.

    Check ACTION.AUDIT_AGE

    The decorator can wrap GET /audit/

    :param request: The request that is intercepted during the API call
    :type request: Request Object
    :param action: An optional Action
    :type action: basestring
    :returns: Always true. Modified the parameter request
    """
    user = request.User
    if g.logged_in_user.get("role") == ROLE.ADMIN:
        user = None
    policies = Match.admin_or_user(g, action=PolicyAction.AUDIT_AGE, user_obj=user).policies(write_to_audit_log=False)
    if policies:
        # Only the policies with the highest priority apply
        highest_priority = policies[0]["priority"]
        policies = [policy for policy in policies if policy["priority"] == highest_priority]
    audit_age = g.policy_object.extract_action_values(policies, PolicyAction.AUDIT_AGE)
    if audit_age:
        # Different values of these policies are no conflict. The time limit applies to the whole audit query and not
        # per realm, so the shortest time applies: then no entry is older than the time that one of the policies allows.
        # A time of 0 sets no limit, so it counts as the longest time.
        times = {value: parse_timedelta(value) or timedelta.max for value in audit_age}
        shortest_time = min(times.values())
        shortest_values = [value for value, time in times.items() if time == shortest_time]
        timelimit = shortest_values[0]
        g.audit_object.add_policy({name for value in shortest_values for name in audit_age[value]})
        log.debug(f"auditlog_age: {timelimit!s}")
        request.all_data["timelimit"] = timelimit

    return True


def hide_audit_columns(request=None, action=None):
    """
    This pre condition checks for the policy hide_audit_columns and sets the
    "hidden_columns" parameter for the audit search. The given columns will be
    removed from the returned audit dict.

    Check ACTION.HIDE_AUDIT_COLUMNS

    The decorator should wrap GET /audit/

    :param request: The request that is intercepted during the API call
    :type request: Request Object
    :param action: An optional Action
    :type action: basestring
    :returns: Always true. Modified the parameter request
    """
    hidden_columns = Match.admin_or_user(g, action=PolicyAction.HIDE_AUDIT_COLUMNS,
                                         user_obj=request.User).action_values(unique=False)
    request.all_data["hidden_columns"] = list(hidden_columns)

    return True


def mangle(request=None, action=None):
    """
    This pre condition checks if either of the parameters pass, user or realm
    in a validate/check request should be rewritten based on an
    authentication policy with action "mangle".
    See :ref:`policy_mangle` for an example.

    The policy set_realm in the authentication scope takes precedence over this policy.

    Check ACTION.MANGLE

    This decorator should wrap
        /validate/check

    :param request: The request that is intercepted during the API call
    :type request: Request Object
    :param action: An optional Action
    :type action: basestring
    :returns: Always true. Modified the parameter request
    """
    auth_realm_policy = g.get("policies", {}).get(PolicyAction.SET_REALM)
    user_object = request.User

    mangle_pols = Match.user(g, scope=SCOPE.AUTH, action=PolicyAction.MANGLE,
                             user_object=user_object).action_values(unique=False, write_to_audit_log=False)
    # We can have several mangle policies! One for user, one for realm and
    # one for pass. So we do no checking here.
    for mangle_pol_action in mangle_pols:
        # mangle_pol_action looks like this:
        # keyword/search/replace/. Where "keyword" can be "user", "pass" or
        # "realm".
        mangle_key, search, replace, _rest = mangle_pol_action.split("/", 3)
        if mangle_key == "realm" and auth_realm_policy:
            # set_realm policy takes precedence over mangle realm
            continue
        mangle_value = request.all_data.get(mangle_key)
        if mangle_value:
            log.debug(f"mangling authentication data: {mangle_key!s}")
            request.all_data[mangle_key] = re.sub(search, replace,
                                                  mangle_value)
            # If we mangled something, we add the name of the policies
            g.audit_object.add_policy(mangle_pols.get(mangle_pol_action))
            if mangle_key in ["user", "realm"]:
                request.User = get_user_from_param(request.all_data)
    return True


def check_anonymous_user(request=None, action=None):
    """
    This decorator function takes the request and verifies the given action
    for the SCOPE USER without an authenticated user but the user from the
    parameters.

    This is used with password_reset

    A resolver named in the request has to be one of the resolvers of the realm, otherwise the policies of the realm
    would be checked for a user who is not in it.

    :param request:
    :param action:
    :return: True otherwise raises an Exception
    """
    ERROR = "User actions are defined, but this action is not allowed!"
    params = request.all_data
    user_obj = get_user_from_param(params)
    if user_obj.resolver and user_obj.resolver not in get_ordered_resolvers(user_obj.realm):
        raise PolicyError(ERROR)

    action_allowed = Match.user(g, scope=SCOPE.USER, action=action, user_object=user_obj).allowed()
    if not action_allowed:
        raise PolicyError(ERROR)
    return True


def check_admin_tokenlist(request=None, action=PolicyAction.TOKENLIST):
    """
    Depending on the policy scope=admin, action=tokenlist, the
    allowed_realms parameter is set to define, the token of which
    realms and administrator is allowed to see.

    Sets the allowed_realms
    None: means the admin has no restrictions
    []: the admin can not see any realms
    ["realm1", "realm2"...]: the admin can see these realms

    :param request:
    :param action: The action to be checked (tokenlist or container_list)
    :return:
    """
    allowed_realms = None
    wildcard = False
    role = g.logged_in_user.get("role")
    if role == ROLE.USER:
        return True
    serial = request.all_data.get("serial")
    container_serial = request.all_data.get("container_serial")

    policy_object = g.policy_object
    pols = Match.admin(g, action=action, serial=serial, container_serial=container_serial).policies()
    pols_at_all = policy_object.list_policies(scope=SCOPE.ADMIN, active=True)

    if pols_at_all:
        allowed_realms = []
        for pol in pols:
            realm_names = policy_realm_names(pol.get("realm"))
            if realm_names is None:
                # A tokenlist/container_list policy whose realm field restricts nothing - no realm, or "*" - is a
                # wildcard, which also shows the tokens that are in no realm.
                wildcard = True
            else:
                # "*" with exclusions names every other realm, and a token in no realm is not among them.
                allowed_realms.extend(realm_names)

        allowed_realms = None if wildcard else list(dict.fromkeys(allowed_realms))

    if action == PolicyAction.CONTAINER_LIST:
        request.pi_allowed_container_realms = allowed_realms
    else:
        request.pi_allowed_realms = allowed_realms
    return True


def check_base_action(request=None, action=None, anonymous=False):
    """
    This decorator function takes the request and verifies the given action
    for the SCOPE ADMIN or USER.

    :param request:
    :param action:
    :param anonymous: If set to True, the user data is taken from the request
                      parameters.
    :return: True otherwise raises an Exception
    """
    ERROR = {"user": f"User actions are defined, but the action {action} is not "
                     "allowed!",
             "admin": f"Admin actions are defined, but the action {action} is not "
                      "allowed!"}
    params = request.all_data
    user = request.User
    resolver = user.resolver if user else None
    (role, username, realm, adminuser, adminrealm) = determine_logged_in_userparams(g.logged_in_user, params)

    # In certain cases we can not resolve the user by the serial!
    if role == ROLE.ADMIN and action in (PolicyAction.AUDIT, PolicyAction.AUDIT_DOWNLOAD,
                                         PolicyAction.AUTHENTICATION_LOG_READ):
        # For an admin, realm/user only filter the log and must not drive the policy match, since the realm restriction
        # is enforced separately (audit: get_admin_audit_params; authentication log:
        # get_policy_visibility_scopes), so they are cleared here. For a user reading their own log, realm/username come
        # from their own identity (determine_logged_in_userparams) and are kept so a realm/resolver-scoped user-scope
        # policy still matches - the user only ever sees their own entries anyway.
        realm = username = resolver = None
    elif action in (PolicyAction.AUDIT, PolicyAction.AUTHENTICATION_LOG_READ):
        pass
    else:
        realm = params.get("realm")
        resolver = resolver or params.get("resolver")
        # get the realm by the token serial:
        if not realm and params.get("serial"):
            realm = get_realms_of_token(params.get("serial"),
                                        only_first_realm=True)

    # In this case we do not pass the user_object, since the realm is also determined
    # by the pure serial number given.
    # Several realms, as a list or comma-separated, are matched one by one: matched as a single value, a policy
    # granting any one of them would grant all of them, and a "!realm" exclusion would not apply at all. An empty
    # value keeps its meaning for the match.
    for single_realm in split_realms(realm) or [realm]:
        if not Match.generic(g, scope=role,
                             action=action,
                             user=username,
                             resolver=resolver,
                             realm=single_realm,
                             adminrealm=adminrealm,
                             adminuser=adminuser).allowed():
            raise PolicyError(ERROR.get(role))
    return True


def check_admin_base_action(request=None, action=None, anonymous=False):
    """
    Like ``check_base_action``, but only enforces the action when the
    caller is an admin. User-role callers are passed through untouched
    so endpoints that admins and users share (e.g. ``GET /system/``)
    can be gated against an admin-only policy without breaking the
    user-side path.
    """
    if g.logged_in_user.get("role") == ROLE.USER:
        return True
    return check_base_action(request=request, action=action, anonymous=anonymous)


def check_token_action(request: Request = None, action: str = None):
    """
    This decorator function takes the request and verifies the given action for the SCOPE ADMIN or USER. This decorator
    is used for api calls that perform actions on a single token or a list of tokens in the request. The action is
    verified for each token in the list. In case of a list of tokens it does not throw an exception if the action is
    not allowed for a token, but removes the token from the list and writes it to the log. Additionally, a list of the
    not authorized serials is added to the request with the key 'not_authorized_serials'.

    If a serial is passed in the request and the logged-in user is an admin, the user attributes (username, realm,
    resolver) are determined from the token. Otherwise, they are determined from the request parameters.
    If no user attributes are available, they are set to empty strings "". Therefore, only policies that do not specify
    the respective parameter in the conditions are matched. Only for the action 'assign' the user attributes are set to
    None if they cannot be determined from the token. Therefore, all policies are matched regardless of the user
    condition. This allows helpdesk admins to assign their users to tokens without any owner. Note that the token
    realms are still considered.

    Additionally, for admins, the token realms are determined and passed as additional_realms to the policy match.
    That means all policies either matching the user attribute triplet or at least one out of the token realms are
    considered.

    :param request: The request object
    :param action: The action to check if the user is allowed to perform it
    :return: True otherwise raises an Exception
    """
    params = request.all_data
    user = request.User
    resolver = user.resolver if user else None
    (role, username, realm, adminuser, adminrealm) = determine_logged_in_userparams(g.logged_in_user, params)
    user_attributes = UserAttributes(role, username, realm, resolver, adminuser, adminrealm)
    user_attributes.user = user if user else None

    # Unify serial collection from 'serial' (single or CSV) and 'serials' (list/str) parameters.
    all_serials = set()
    serials = params.get("serials") or []
    if isinstance(serials, str):
        serials = serials.replace("[", "").replace("]", "").split(",")
        for s in serials:
            stripped = s.strip()
            all_serials.add(stripped)
    elif isinstance(serials, list):
        for s in serials:
            all_serials.add(s)

    serial_param = params.get("serial")
    if serial_param:
        for s in serial_param.split(','):
            stripped = s.strip()
            if stripped:
                all_serials.add(stripped)

    # Check if a user is given in the params, which would mean that the operation should be done on all the users token
    if not all_serials and user:
        tokens = get_tokens(user=user)
        for token in tokens:
            all_serials.add(token.token.serial)

    if not all_serials:
        raise ParameterError("Missing parameter: 'serial' or 'serials'")

    # Process the collected serials
    authorized_serials = []
    not_authorized_serials = []
    not_found_serials = []
    for serial in all_serials:
        try:
            allowed = check_token_action_allowed(g, action, serial, replace(user_attributes))
        except ResourceNotFoundError:
            not_found_serials.append(serial)
            continue
        except Exception as ex:  # pragma: no cover
            allowed = False
            log.error(f"Error while checking action '{action}' on token {serial}: {ex}")

        if allowed:
            authorized_serials.append(serial)
        else:
            not_authorized_serials.append(serial)

    # The view of a route with the serial in the path acts on that token, whatever else the request names.
    path_serial = (request.view_args or {}).get("serial")
    if path_serial is not None and path_serial not in authorized_serials:
        if path_serial in not_found_serials:
            raise ResourceNotFoundError(f"No token found for serials: {path_serial}")
        raise PolicyError(f"{role.capitalize()} actions are defined, but the action {action} is not allowed!")

    # If any serial was not authorized, and it was the only one provided, raise an error.
    # This preserves the behavior of failing hard on single-token operations.
    if not_authorized_serials and len(all_serials) == 1 and len(not_found_serials) == 0:
        raise PolicyError(f"{role.capitalize()} actions are defined, but the action {action} is not allowed!")

    # None of the serials was authorized, and at least one of them exists
    if not authorized_serials and not_authorized_serials:
        raise PolicyError(f"{role.capitalize()} actions are defined, but the action {action} is not allowed for any "
                          f"of the serials provided!")

    # None of the serials was found
    if not authorized_serials and not not_authorized_serials and not_found_serials:
        raise ResourceNotFoundError(f"No token found for serials: {','.join(not_found_serials)}")

    # For multi-token operations, log the ones that were skipped.
    for serial in not_authorized_serials:
        log.info(f"User {g.logged_in_user} is not allowed to manage token {serial}. "
                 f"It is removed from the token list and will not be further processed in the request.")

    # Update the request with the list of serials the user is authorized to act on.
    request.all_data["serials"] = authorized_serials
    request.all_data["serial"] = ",".join(authorized_serials)
    request.all_data["not_authorized_serials"] = not_authorized_serials
    request.all_data["not_found_serials"] = not_found_serials
    return True


def check_copy_token_action(request: Request = None, action: str = None):
    """
    This decorator function takes the request and verifies the given action for both tokens of a copy operation.

    The copy endpoints name their tokens ``from`` and ``to`` instead of ``serial``, so ``check_token_action`` does not
    pick them up. Both ends are verified, because the operation reads the source token and writes to the destination
    token. As in ``check_token_action``, the token realms are passed as additional_realms to the policy match, so an
    admin restricted to certain realms only passes for tokens in those realms.

    A serial that does not resolve to exactly one token is skipped here: the copy functions in the lib reject it with
    a dedicated error, which stays the caller-visible result.

    :param request: The request object
    :param action: The action to check if the user is allowed to perform it
    :return: True otherwise raises an Exception
    """
    params = request.all_data
    user = request.User
    resolver = user.resolver if user else None
    (role, username, realm, adminuser, adminrealm) = determine_logged_in_userparams(g.logged_in_user, params)
    user_attributes = UserAttributes(role, username, realm, resolver, adminuser, adminrealm)
    user_attributes.user = user if user else None

    serials = []
    for parameter_name in ["from", "to"]:
        serial = params.get(parameter_name)
        if not serial:
            raise ParameterError(f"Missing parameter: '{parameter_name}'")
        serials.append(serial)

    for serial in serials:
        try:
            allowed = check_token_action_allowed(g, action, serial, replace(user_attributes))
        except ResourceNotFoundError:
            continue
        if not allowed:
            raise PolicyError(f"{role.capitalize()} actions are defined, but the action {action} is not allowed "
                              f"for the token {serial}!")
    return True


def check_token_list_action(request: Request = None, action: str = None):
    """
    This decorator function takes the request and verifies the given action for the SCOPE ADMIN or USER.
    It expects a serial list of tokens in the request. The action is verified for each token in the list.
    It does not throw an exception if the action is not allowed for a token, but removes the token from the list
    and writes it to the log. Additionally, a list of the not authorized serials is added to the request with the
    key 'not_authorized_serials'.

    Additionally, for admins, the token realms are determined and passed as additional_realms to the policy match.
    That means all policies either matching the user attribute triplet or at least one out of the token realms are
    considered.

    :param request: The request object
    :param action: The action to check if the user is allowed to perform it
    :return: True
    """
    params = request.all_data
    user = request.User
    resolver = user.resolver if user else None
    (role, username, realm, adminuser, adminrealm) = determine_logged_in_userparams(g.logged_in_user, params)
    user_attributes = UserAttributes(role, username, realm, resolver, adminuser, adminrealm)
    user_attributes.user = user if user else None

    serial_list = params.get("serial")
    serial_list = serial_list.replace(" ", "").split(",") if serial_list else []
    new_serial_list = []
    not_authorized_serials = []
    for serial in serial_list:
        action_allowed = check_token_action_allowed(g, action, serial, replace(user_attributes))
        if action_allowed:
            new_serial_list.append(serial)
        else:
            not_authorized_serials.append(serial)
            log.info(f"User {g.logged_in_user} is not allowed to manage token {serial}. "
                     f"It is removed from the token list and will not further processed in the request.")
    request.all_data["serial"] = ",".join(new_serial_list)
    request.all_data["not_authorized_serials"] = not_authorized_serials
    return True


def check_container_action(request: Request = None, action: str = None):
    """
    This decorator function takes the request and verifies the given action for the SCOPE ADMIN or USER. This decorator
    is used for api calls that perform actions on container.

    If a container_serial is passed in the request and the logged-in user is an admin, the user attributes (username,
    realm, resolver) are determined from the container. Otherwise, they are determined from the request parameters.
    If no user attributes are available, they are set to empty strings "". Therefore, only policies that do not specify
    the respective parameter in the conditions are matched. Only for the action 'assign' the user attributes are set to
    None if they cannot be determined from the container. Therefore, all policies are matched regardless of the user
    condition. This allows helpdesk admins to assign their users to containers without any owner.
    Note that the container realms are still considered.

    For admins additionally the container realms are determined and passed as additional_realms to the policy match.
    That means all policies either matching the user attribute triplet or at least one out of the container realms are
    considered.

    :param request: The request object
    :param action: The action to check if the user is allowed to perform it
    :return: True if the action is allowed, otherwise raises an Exception
    """
    params = request.all_data
    user = request.User
    resolver = user.resolver if user else None
    (role, username, realm, adminuser, adminrealm) = determine_logged_in_userparams(g.logged_in_user, params)
    user_attributes = UserAttributes(role, username, realm, resolver, adminuser, adminrealm)
    # Explicitly set to None if an empty user object is passed
    user_attributes.user = user if user else None

    container_serial = params.get("container_serial")
    action_allowed = check_container_action_allowed(g, action, container_serial, user_attributes)

    if not action_allowed:
        raise PolicyError(f"{role.capitalize()} actions are defined, but the action {action} is not allowed!")
    return True


def check_client_container_action(request=None, action=None):
    """
    This decorator function takes the request and verifies the given action for the SCOPE CONTAINER.
    This decorator is used for api calls that perform actions on container requested from a client.

    :param request: The request object
    :param action: The action to check if the user is allowed to perform it
    :return: True if action is allowed, otherwise raises an Exception
    """
    params = request.all_data
    container_serial = params.get("container_serial")
    user = request.User

    # get additional container realms
    try:
        container_realms = get_container_realms(container_serial)
    except ResourceNotFoundError:
        container_realms = None
        log.error(f"Could not find container with serial {container_serial}.")

    # Check action for container
    match = Match.generic(g,
                          scope=SCOPE.CONTAINER,
                          action=action,
                          user_object=user,
                          additional_realms=container_realms,
                          container_serial=container_serial)
    action_allowed = match.allowed()

    if not action_allowed:
        raise PolicyError(f"Container actions are defined, but the action {action} is not allowed!")
    return True


def check_client_container_disabled_action(request=None, action=None):
    """
    This decorator function takes the request and verifies the given action for the SCOPE CONTAINER.
    This decorator is used for api calls that perform actions on container requested from a client.
    It verifies policies that explicitly disable an action.

    Example for the action 'disable_client_container_unregister':
    If a policy contains this action, the client is not allowed to unregister the container. This function searches for
    these policies and raises a PolicyError. If no policy is found defining this action, the client is allowed to
    unregister containers and hence this function returns True meaning the client is allowed to unregister the
    container.

    :param request: The request object
    :param action: The action to check if the user is allowed to perform it
    :return: Raises an Exception if the action is enabled, True otherwise
    """
    params = request.all_data
    container_serial = params.get("container_serial")
    user_attributes = get_container_user_attributes(container_serial)

    # If the container has no owner, check for generic policies only
    user_attributes.username = user_attributes.username or ""
    user_attributes.realm = user_attributes.realm or ""
    user_attributes.resolver = user_attributes.resolver or ""

    # Check action for container
    match = Match.generic(g,
                          scope=SCOPE.CONTAINER,
                          action=action,
                          user_object=user_attributes.user,
                          user=user_attributes.username,
                          resolver=user_attributes.resolver,
                          realm=user_attributes.realm,
                          additional_realms=user_attributes.additional_realms,
                          active=True,
                          container_serial=container_serial)
    # Check if the action is explicitly disabled
    policies_at_all = match.policies(write_to_audit_log=True)

    action_allowed = len(policies_at_all) == 0

    if not action_allowed:
        # A policy with the passed action is defined, hence it is explicitly disabled
        raise PolicyError(f"The action is not allowed! Policy {action} is set.")
    return True


def check_user_params(request=None, action=None):
    """
    This decorator function takes the request and verifies the given action for the SCOPE ADMIN or USER. This decorator
    verifies if the logged-in user is allowed to set the passed user attributes.
    With the role USER, the user is only allowed to set its own attributes. For the role ADMIN, policy matching is
    done with the user attributes from the parameters in the request.

    :param request: The request object
    :param action: The action to check if the user is allowed to perform it
    :return: True if action is allowed, otherwise raises an Exception
    """
    params = request.all_data
    user = request.User
    resolver = user.resolver if user else None
    if "logged_in_user" in g:
        (role, username, realm, adminuser, adminrealm) = determine_logged_in_userparams(g.logged_in_user, params)
    else:
        role, adminuser, adminrealm = None, None, None
        username, realm = "", ""

    param_user = params.get("user")
    param_realm = params.get("realm")
    if param_user and "@" in param_user:
        param_user, param_realm = split_user(param_user)
    param_resolver = params.get("resolver") or resolver

    action_allowed = True
    if role == "user":
        # User is only allowed to set its own attributes
        if param_user and param_user != username:
            action_allowed = False
        elif param_realm and param_realm != realm:
            action_allowed = False
        elif param_resolver and param_resolver != resolver:
            action_allowed = False

    # Check if admin is allowed to set user or whether the user also matches the extended userinfo conditions
    if action_allowed and (param_user or param_realm or param_resolver):
        container_serial = params.get("container_serial")
        token_serial = params.get("serial")
        action_allowed = Match.generic(g,
                                       scope=role,
                                       action=action,
                                       user_object=user,
                                       user=param_user,
                                       resolver=param_resolver,
                                       realm=param_realm,
                                       adminrealm=adminrealm,
                                       adminuser=adminuser,
                                       serial=token_serial,
                                       container_serial=container_serial).allowed()

    if not action_allowed:
        raise PolicyError(f"{role.capitalize()} actions are defined, but the action {action} is not allowed!")
    return True


def check_container_register_rollover(request=None, action=None):
    """
    Checks if the user is allowed to register or rollover the container.
    Checks for the container_rollover action if the parameter 'rollover' is set in the request to True. Checks for the
    container_register action otherwise.

    :param request: The request object
    :return: True if the action is allowed, otherwise raises an Exception
    """
    params = request.all_data
    container_rollover = get_optional(params, "rollover")
    if container_rollover:
        return check_container_action(request, PolicyAction.CONTAINER_ROLLOVER)
    else:
        return check_container_action(request, PolicyAction.CONTAINER_REGISTER)


def check_token_upload(request=None, action=None):
    """
    This decorator function takes the request and verifies the given action
    for scope ADMIN

    :param request:
    :param action:
    :return:
    """
    tokenrealms = request.all_data.get("tokenrealms")
    upload_allowed = True
    if tokenrealms:
        for trealm in tokenrealms.split(","):
            if not Match.generic(g, scope=SCOPE.ADMIN, action=PolicyAction.IMPORT,
                                 adminuser=g.logged_in_user.get("username"),
                                 adminrealm=g.logged_in_user.get("realm"), realm=trealm).allowed():
                upload_allowed = False
    else:
        upload_allowed = Match.generic(g, scope=SCOPE.ADMIN, action=PolicyAction.IMPORT,
                                       adminuser=g.logged_in_user.get("username"),
                                       adminrealm=g.logged_in_user.get("realm")).allowed()
    if not upload_allowed:
        raise PolicyError("Admin actions are defined, but you are not allowed to upload token files.")
    return True


def check_token_init(request: Request | None = None, action: str | None = None) -> bool:
    """
    This decorator function takes the request and verifies
    if the requested tokentype is allowed to be enrolled in the SCOPE ADMIN
    or the SCOPE USER.

    It determines the type of the token that the request acts on and writes it to the request data, so that the
    following pre-policies, the request data conditions of the policies and init_token() use the same type. Hence, it
    has to run before all other pre-policies.
    For the serial of an existing token, this is the type of that token: init_token() does not change the type of a
    token, so the request continues the enrollment of, or rolls over, a token of that type. For a new token, it is
    the requested type or the default type hotp.

    If the request carries the serial of a token that already exists, init_token() updates that token instead
    of creating one. As long as the enrollment of that token is still under way, e.g. the second request of a
    two-step or a FIDO2 enrollment, that is part of the enrollment. Once the token is in use, the same request
    gives it a new secret, which is a modification of a token somebody may already authenticate with, so it
    additionally requires the token_rollover action. The existing token is matched against its owner or one of its
    realms, like for the other token actions, rather than against the realm passed in the request; a token in a
    pending enrollment state is matched the same way with the enrollment action. A user only continues the
    enrollment of, or rolls over, a token they own. For a token of another user, the user gets the same error in every
    rollout state.

    :param request: The token init request
    :param action: Not used, part of the pre-policy signature
    :return: True
    :raises ParameterError: If the requested type differs from the type of the existing token
    :raises PolicyError: If the caller is not allowed to enroll or roll over the token
    """
    ERROR = {"user": "User actions are defined, you are not allowed to "
                     "enroll this token type!",
             "admin": "Admin actions are defined, but you are not allowed to "
                      "enroll this token type!"}
    ROLLOVER_ERROR = {"user": "You are not allowed to roll over this token!",
                      "admin": "You are not allowed to roll over this token!"}
    params = request.all_data
    resolver = request.User.resolver if request.User else None
    (role, username, userrealm, adminuser, adminrealm) = determine_logged_in_userparams(g.logged_in_user, params)

    # Pin the token type for all following checks: an existing token keeps its type, a new one gets the requested
    # type or hotp
    serial = get_optional(params, "serial")
    existing_token = get_one_token(serial=serial, silent_fail=True) if serial else None
    requested_type = (get_optional(params, "type") or "").lower()
    tokentype = existing_token.get_tokentype().lower() if existing_token else requested_type or "hotp"
    params["type"] = tokentype
    if g.get("request_data") is not None:
        g.request_data["type"] = tokentype

    action = f"enroll{tokentype.upper()}"

    # The rights on an existing token are checked before the enroll right of its type, so that the type of the token
    # is not revealed to a caller without rights on it
    if existing_token:
        enrollment_pending = existing_token.token.rollout_state in RolloutState.enrollment_pending_states()
        token_action = action if enrollment_pending else PolicyAction.TOKENROLLOVER
        if role == ROLE.USER:
            # A user continues the enrollment of, or rolls over, only a token they own. For a token of another user,
            # the error is the same in every rollout state.
            token_owner = existing_token.user
            if not user_is_owner(request.User, token_owner):
                log.info(f"The user is not the owner of the token {serial}.")
                raise PolicyError(ERROR.get(role))
            allowed = enrollment_pending or Match.generic(g, action=PolicyAction.TOKENROLLOVER,
                                                          user=token_owner.login,
                                                          resolver=token_owner.resolver,
                                                          realm=token_owner.realm,
                                                          scope=role,
                                                          user_object=token_owner).allowed()
        else:
            # The existing token is matched like for the other token actions: by its owner or one of its realms
            allowed = check_token_action_allowed(g, token_action, serial,
                                                 UserAttributes(role=role, adminuser=adminuser,
                                                                adminrealm=adminrealm))
        if not allowed:
            log.info(f"The {role} is not allowed to {'enroll' if enrollment_pending else 'roll over'} the existing "
                     f"token {serial}.")
            raise PolicyError(ERROR.get(role) if enrollment_pending else ROLLOVER_ERROR.get(role))

    init_allowed = Match.generic(g, action=action,
                                 user=username,
                                 resolver=resolver,
                                 realm=userrealm,
                                 scope=role,
                                 adminrealm=adminrealm,
                                 adminuser=adminuser,
                                 user_object=request.User).allowed()
    if not init_allowed:
        raise PolicyError(ERROR.get(role))

    if not existing_token:
        return True

    if requested_type and requested_type != tokentype:
        log.info(f"The requested type {requested_type} differs from the type {tokentype} of the existing token "
                 f"{serial}.")
        raise ParameterError(
            _("Token {serial} already exists with type {token_type}. Can not initialize it with type "
              "{requested_type}.").format(serial=serial, token_type=tokentype, requested_type=requested_type))
    return True


def force_server_generate_key(request: Request, action=None):
    """
    Checks if for the given token type a policy to force the server to generate the key is set.

    :param request:
    :param action:
    :return: True
    """
    params = request.all_data
    tokentype = params.get("type", "HOTP")
    action = f"{tokentype.lower()}_{PolicyAction.FORCE_SERVER_GENERATE}"
    # This is an opt-in enforcement toggle: the server is only forced to generate
    # the key if a policy explicitly says so. Use enforced()/any() rather than the
    # fail-open allowed(), which would force key generation on any system that has
    # no admin/user policies defined at all.
    force_genkey = Match.admin_or_user(g, action=action, user_obj=request.User).enforced()
    g.policies[action] = force_genkey

    return True


def check_external(request=None, action="init"):
    """
    This decorator is a hook to an external check function, that is called
    before the token/init or token/assign API.

    :param request: The REST request
    :type request: flask Request object
    :param action: This is either "init" or "assign"
    :type action: basestring
    :return: either True or an Exception is raised
    """
    function_name = None
    module = None
    try:
        module_func = current_app.config.get("PI_INIT_CHECK_HOOK")
        if module_func:
            module_name = ".".join(module_func.split(".")[:-1])
            module = importlib.import_module(module_name)
            function_name = module_func.split(".")[-1]
    except Exception as exx:
        log.error(f"Error importing external check function: {exx!s}")

    # Import of function was successful
    if function_name:
        external_func = getattr(module, function_name)
        external_func(request, action)
    return True


_api_key_required_deprecation_warned = False


def _warn_api_key_required_deprecated():
    """
    Log the ``api_key_required`` deprecation once per process, so a deployment
    that still relies on it is nudged toward API clients without spamming the log
    on every request.
    """
    global _api_key_required_deprecation_warned
    if not _api_key_required_deprecation_warned:
        _api_key_required_deprecation_warned = True
        log.warning("The 'api_key_required' policy (and the JWT minted by 'pi-manage api "
                    "createtoken') is deprecated and will be removed in a future release. "
                    "The X-API-Key API clients feature is intended to replace it.")


def api_key_required(request=None, action=None):
    """
    This is a decorator for check_user_pass and check_serial_pass.
    It checks, if a policy scope=auth, action=apikeyrequired is set.
    If so, the validate request will only be performed, if a JWT token is passed
    with role=validate.

    .. deprecated:: 3.14
        The ``api_key_required`` policy and its ``Authorization`` JWT (minted by
        ``pi-manage api createtoken``) are deprecated and will be removed in a
        future release. The X-API-Key API clients feature is intended to replace
        them; it does not yet cover this use case.
    """
    # Without any such policy the user does not matter. Listed regardless of the conditions, which can not be
    # evaluated without the user.
    if not g.policy_object.list_policies(scope=SCOPE.AUTHZ, action=PolicyAction.APIKEY, active=True):
        return True
    # A request that names only a serial or a credential id is matched for the owner of the token
    user_object = get_request_identity(request)

    # Get the policies
    action = Match.user(g, scope=SCOPE.AUTHZ, action=PolicyAction.APIKEY, user_object=user_object).policies()
    # Do we have a policy?
    if action:
        _warn_api_key_required_deprecated()
        # check if we were passed a correct JWT
        # Get the Authorization token from the header
        auth_token = request.headers.get('PI-Authorization')
        if not auth_token:
            auth_token = request.headers.get('Authorization')
        try:
            r = jwt.decode(auth_token, current_app.secret_key, algorithms=['HS256'])
            g.logged_in_user = {"username": r.get("username", ""),
                                "realm": r.get("realm", ""),
                                "role": r.get("role", "")}
        except (AttributeError, jwt.InvalidTokenError):
            # PyJWT 1.3.0 raises AttributeError, newer versions raise a subclass of InvalidTokenError
            # (e.g. DecodeError or ExpiredSignatureError).
            raise PolicyError("No valid API key was passed.")

        role = g.logged_in_user.get("role")
        if role != ROLE.VALIDATE:
            raise PolicyError("A correct JWT was passed, but it was no API key.")

    # If everything went fine, we call the original function
    return True


def mock_success(req, action):
    """
    This is a mock function as an example for check_external. This function
    returns success and the API call will go on unmodified.
    """
    return True


def mock_fail(req, action):
    """
    This is a mock function as an example for check_external. This function
    creates a problem situation and the token/init or token/assign will show
    this exception accordingly.
    """
    raise Exception("This is an Exception in an external check function")


def is_remote_user_allowed(req, write_to_audit_log=True):
    """
    Checks if the REMOTE_USER server variable is allowed to be used.

    .. note:: This is not used as a decorator!

    :param req: The flask request, containing the remote user and the client IP
    :param write_to_audit_log: whether the policy name should be added to the audit log entry
    :type write_to_audit_log: bool
    :return: Return a value or REMOTE_USER, can be "disable", "active" or "force".
    :rtype: str
    """
    if req.remote_user:
        loginname, realm = split_user(req.remote_user)
        realm = realm or get_default_realm()
        try:
            remote_user = User(loginname, realm)
            remote_user = remote_user if remote_user.exist() else None
        except Exception as error:  # the user store may be unreachable, the login page still has to work
            log.warning(f"The REMOTE_USER {req.remote_user} could not be resolved: {error}")
            remote_user = None
        if remote_user:
            # Match the account that REMOTE_USER names, so that the realm, the resolver, the user and the user
            # conditions of the policy apply to it
            match = Match.user(g, scope=SCOPE.WEBUI, action=PolicyAction.REMOTE_USER, user_object=remote_user)
        else:
            # A local administrator or a name that does not exist in the realm
            match = Match.generic(g, scope=SCOPE.WEBUI, action=PolicyAction.REMOTE_USER, user=loginname, realm=realm)
        ruser_active = match.action_values(unique=False, write_to_audit_log=write_to_audit_log)
        # there should be only one action value here
        if ruser_active:
            return list(ruser_active)[0]

    # Return default "disable"
    return REMOTE_USER.DISABLE


def save_client_application_type(request, action):
    """
    This decorator is used to write the client IP and the client string from the X-PI-Client header, else the
    HTTP user agent (clienttype) to the database.

    In fact this is not a **policy** decorator, as it checks no policy. In
    fact, we could however one day
    define this as a policy, too.
    :param req:
    :return:
    """
    # retrieve the IP. This will also be the mapped IP!
    client_ip = g.client_ip or "0.0.0.0"  # nosec B104 # default IP if no IP in request
    # ...and the user agent.
    save_clientapplication(client_ip, get_user_agent_string(request) or "unknown")
    return True


def pushtoken_disable_wait(request, action):
    """
    This is used for the /auth endpoint and sets the
    PUSH_ACTION.WAIT parameter to False.

    :param request:
    :param action:
    :return:
    """
    request.all_data[PushAction.WAIT] = False


def pushtoken_validate(request, action):
    """
    This is an auth specific wrapper to decorate /validate/check
    According to the policy scope=SCOPE.AUTH, action=push_wait
    and scope=SCOPE.AUTH, action=push_require_presence

    :param request:
    :param action:
    :return:
    """
    # Without a user only the policies without a user, realm or resolver match, as for the other pre-policies. A
    # request that names only a serial matches them again for the token owner.
    waiting = Match.user(g, scope=SCOPE.AUTH, action=PushAction.WAIT, user_object=request.User).action_values(
        unique=True, allow_white_space_in_action=True)
    if len(waiting) >= 1:
        request.all_data[PushAction.WAIT] = int(list(waiting)[0])
    else:
        request.all_data[PushAction.WAIT] = False


def pushtoken_add_config(request, action):
    """
    This is a token specific wrapper for push token for the endpoint
    /token/init
    According to the policy scope=SCOPE.ENROLL,
    action=SSL_VERIFY or action=FIREBASE_CONFIG the parameters are added to the
    enrollment step.
    :param request:
    :param action:
    :return:
    """
    ttype = request.all_data.get("type")
    if ttype and ttype.lower() == "push":
        push_config = get_pushtoken_add_config(g, request.all_data, request.User)
        g.policies.update(push_config)


def indexedsecret_force_attribute(request, action):
    """
    This is a token specific wrapper for indexedsecret token for the endpoint
    /token/init
    The otpkey is overwritten with the value from
    the user attribute specified in
    policy scope=SCOPE.USER and SCOPE.ADMIN,
    action=PIIXACTION.FORCE_ATTRIBUTE.
    :param request:
    :param action:
    :return:
    """
    ttype = request.all_data.get("type")
    if ttype and ttype.lower() == "indexedsecret" and request.User:
        # We only need to check the policies, if the token is actually enrolled
        # to a user.
        attributes = Match.admin_or_user(g, f"indexedsecret_{PIIXACTION.FORCE_ATTRIBUTE!s}",
                                         user_obj=request.User).action_values(unique=True)
        if not attributes:
            # If there is no policy set, we simply do nothing
            return True

        attribute_key = list(attributes)[0]
        attribute_value = request.User.get_specific_info([attribute_key]).get(attribute_key)
        request.all_data["otpkey"] = attribute_value

    return True


def webauthntoken_request(request, action):
    """
    This is a WebAuthn token specific wrapper for all endpoints using WebAuthn tokens.

    This wraps the endpoints /token/init, /validate/triggerchallenge, /auth, and
    /validate/check. It will add WebAuthn configuration information to the
    requests, wherever a piece of information is needed for several different
    requests and thus cannot be provided by one of the more specific wrappers
    without adding unnecessary redundancy.

    Depending on the type of request, the request will be augmented with some
    (or all) of the authenticator timeout, user verification requirement and
    list of allowed AAGUIDs for the current scope, as specified by the
    policies with the determined scope and the actions WEBAUTHNACTION.TIMEOUT,
    WEBAUTHNACTION.USER_VERIFICATION_REQUIREMENT, and
    WEBAUTHNACTION.AUTHENTICATOR_SELECTION_LIST, respectively.

    The value of the ORIGIN http header will also be added to the request for
    the ENROLL and AUTHZ scopes. This is to make the unit tests not require
    mocking.

    :param request:
    :type request:
    :param action:
    :type action:
    :return:
    :rtype:
    """
    # The origin is what binds an assertion to the site it was made for, so it may only come from the
    # request itself. It is set from the environment further down, but only for a request recognised as
    # a WebAuthn one; dropping a parameter of the same name here means a request that is not recognised
    # reaches the verifier without an origin, and is refused, rather than with the one the client chose.
    request.all_data.pop("HTTP_ORIGIN", None)

    scope = None

    # Check if this is an enrollment request for a WebAuthn token.
    ttype = request.all_data.get("type")
    if ttype and (ttype.lower() == WebAuthnTokenClass.get_class_type()
                  or ttype.lower() == PasskeyTokenClass.get_class_type()):
        scope = SCOPE.ENROLL

    # Check if a WebAuthn token is being used for authentication.
    if is_webauthn_assertion_response(request.all_data):
        scope = SCOPE.AUTH

    # Check if this is an auth request (as opposed to an enrollment), and it
    # is not a WebAuthn authorization, and the request is either for
    # authentication with a WebAuthn token, or not for any particular token at
    # all (since authentication requests contain almost no parameters, it is
    # necessary to define them by what they are not, rather than by what they
    # are).
    #
    # This logic means that we will add WebAuthn specific information to any
    # unspecific authentication request, even if the user does not actually
    # have any WebAuthn tokens enrolled, but  since this decorator is entirely
    # passive and will just pull values from policies and add them to properly
    # prefixed fields in the request data, this is not a problem.
    if not request.all_data.get("type") and not is_webauthn_assertion_response(request.all_data) and (
            'serial' not in request.all_data
            or request.all_data['serial'].startswith(WebAuthnTokenClass.get_class_prefix())):
        scope = SCOPE.AUTH

    # If this is a WebAuthn token, or an authentication request for no particular token.
    if scope:
        user_object = request.User if hasattr(request, 'User') else None
        timeout_policies = Match.user(g, scope=scope, action=FIDO2PolicyAction.TIMEOUT,
                                      user_object=user_object).action_values(unique=True)
        timeout = int(list(timeout_policies)[0]) if timeout_policies else DEFAULT_TIMEOUT

        request.all_data[FIDO2PolicyAction.TIMEOUT] = timeout * 1000

        user_verification_requirement_policies = Match.user(
            g, scope=scope, action=FIDO2PolicyAction.USER_VERIFICATION_REQUIREMENT,
            user_object=user_object).action_values(unique=True)
        user_verification_requirement = (list(user_verification_requirement_policies)[0]
                                         if user_verification_requirement_policies
                                         else DEFAULT_USER_VERIFICATION_REQUIREMENT)
        if user_verification_requirement not in USER_VERIFICATION_LEVELS:
            raise PolicyError(
                "{!s} must be one of {!s}"
                .format(FIDO2PolicyAction.USER_VERIFICATION_REQUIREMENT,
                        ", ".join(USER_VERIFICATION_LEVELS)))

        request.all_data[FIDO2PolicyAction.USER_VERIFICATION_REQUIREMENT] = user_verification_requirement

        allowed_aaguids_pols = Match.user(
            g, scope=SCOPE.AUTHZ if scope == SCOPE.AUTH else scope,
            action=FIDO2PolicyAction.AUTHENTICATOR_SELECTION_LIST,
            user_object=user_object).action_values(unique=False, allow_white_space_in_action=True)
        allowed_aaguids = set(
            aaguid
            for allowed_aaguid_pol in allowed_aaguids_pols
            for aaguid in allowed_aaguid_pol.split()
        )

        if allowed_aaguids:
            request.all_data[FIDO2PolicyAction.AUTHENTICATOR_SELECTION_LIST] = list(allowed_aaguids)
        elif scope == SCOPE.AUTH:
            # Only a policy restricts the authenticators that may authenticate
            request.all_data.pop(FIDO2PolicyAction.AUTHENTICATOR_SELECTION_LIST, None)

        request.all_data['HTTP_ORIGIN'] = request.environ.get('HTTP_ORIGIN')

    return True


def webauthntoken_authz(request, action):
    """
    This is a WebAuthn token specific wrapper for the /auth, and /validate/check endpoints.

    This will enrich the authorization request for WebAuthn tokens with the
    necessary configuration information from policy actions with
    scope=SCOPE.AUTHZ. This is currently the authorization pendant to
    webauthntoken_allowed(), but maybe expanded to cover other authorization
    policies in the future, should any be added. The request will as of now
    simply be augmented with the policies the attestation certificate is to be
    matched against.

    :param request:
    :type request:
    :param action:
    :type action:
    :return:
    :rtype:
    """

    # If a WebAuthn token is being authorized.
    if is_webauthn_assertion_response(request.all_data):
        allowed_certs_pols = Match \
            .user(g,
                  scope=SCOPE.AUTHZ,
                  action=FIDO2PolicyAction.REQ,
                  user_object=request.User if hasattr(request, 'User') else None) \
            .action_values(unique=False)

        request.all_data[FIDO2PolicyAction.REQ] \
            = list(allowed_certs_pols)

    return True


def load_challenge_text(request, action):
    """
    Checks if the policy CHALLENGE_TEXT is active, and if so, add the value to the request data.
    """
    user = request.User if hasattr(request, "User") else None
    text = get_first_policy_value(PolicyAction.CHALLENGETEXT, "", scope=SCOPE.AUTH, user=user)
    if text:
        request.all_data[PolicyAction.CHALLENGETEXT] = text
    return True


def fido2_auth(request, action):
    """
    Add policy values for FIDO2 tokens to the request.
    The following policy values are added:
    - WEBAUTHNACTION.ALLOWED_TRANSPORTS
    - ACTION.CHALLENGETEXT for WebAuthn and Passkey token
    - PasskeyAction.EnableTriggerByPIN
    - PasskeyAction.AllowedAuthenticatorDeviceTypes (SCOPE.AUTH)
    - PasskeyAction.EnforceUserHandle (SCOPE.AUTH)
    """
    user_object = request.User if hasattr(request, "User") else None
    allowed_transports_policies = (Match.user(g,
                                              scope=SCOPE.AUTH,
                                              action=FIDO2PolicyAction.ALLOWED_TRANSPORTS,
                                              user_object=user_object)
                                   .action_values(unique=False, allow_white_space_in_action=True))
    allowed_transports = set(
        transport
        for allowed_transports_policy in (
            list(allowed_transports_policies)
            if allowed_transports_policies
            else [DEFAULT_ALLOWED_TRANSPORTS]
        )
        for transport in allowed_transports_policy.split()
    )
    # Challenge texts: authentication policies, matched with the user like every other one
    for t in [WebAuthnTokenClass, PasskeyTokenClass]:
        action = f"{t.get_class_type().lower()}_{PolicyAction.CHALLENGETEXT}"
        challenge_text = _first_policy_value_or_default(action, t.get_default_challenge_text_auth(), scope=SCOPE.AUTH,
                                                        user=user_object)
        request.all_data[action] = challenge_text

    request.all_data[FIDO2PolicyAction.ALLOWED_TRANSPORTS] = list(allowed_transports)

    # The relying party of the user's realm. A passkey authentication without a user reads it without one: policies
    # of several realms that conflict then leave the passkey challenge without a relying party, instead of failing
    # every request that runs this prepolicy.
    rp_id = _first_policy_value_or_default(FIDO2PolicyAction.RELYING_PARTY_ID, "", scope=SCOPE.ENROLL,
                                           user=user_object or None)
    if rp_id:
        request.all_data[FIDO2PolicyAction.RELYING_PARTY_ID] = rp_id
    else:
        request.all_data[FIDO2PolicyAction.RELYING_PARTY_ID] = ""

    passkey_trigger_by_pin = (Match.user(g,
                                         scope=SCOPE.AUTH,
                                         action=PasskeyAction.EnableTriggerByPIN,
                                         user_object=user_object).any())
    request.all_data[PasskeyAction.EnableTriggerByPIN] = passkey_trigger_by_pin

    # Checking policy scope=SCOPE.AUTH, action=PasskeyAction.AllowedAuthenticatorDeviceTypes. Independent of the
    # same-named ENROLL scope policy: an admin may allow enrolling both device types but only allow authentication
    # with one of them, or vice versa.
    request.all_data[PasskeyAction.AllowedAuthenticatorDeviceTypes] = get_policy_value_set(
        PasskeyAction.AllowedAuthenticatorDeviceTypes, scope=SCOPE.AUTH, user=user_object)

    request.all_data[PasskeyAction.EnforceUserHandle] = (Match.user(g,
                                                                     scope=SCOPE.AUTH,
                                                                     action=PasskeyAction.EnforceUserHandle,
                                                                     user_object=user_object).any())

    return True


def get_first_policy_value(policy_action: str, default: str, scope: str, user: User | None = None,
                           allowed_values: list | None = None) -> str:
    """
    Get the first policy value for the given policy action and scope, using Match.user. If the policy does not exist,
    return the default value. If allowed_values is provided, check if the policy value is in the allowed values.
    """
    policies = (Match.user(g, scope=scope, action=policy_action, user_object=user)
                .action_values(unique=True, allow_white_space_in_action=True, write_to_audit_log=False))
    policy_value = list(policies)[0] if policies else default
    if allowed_values and policy_value not in allowed_values:
        raise PolicyError(f"{policy_value} must be one of {', '.join(allowed_values)}")
    return policy_value


def _first_policy_value_or_default(policy_action: str, default: str, scope: str, user: User | None = None) -> str:
    """
    Like :func:`get_first_policy_value`, but policies with conflicting values of the same priority return the default
    and log a warning instead of failing the request.
    """
    try:
        return get_first_policy_value(policy_action, default, scope=scope, user=user)
    except PolicyError as error:
        log.warning(f"Conflicting policies for {policy_action}, using {default!r}: {error}")
        return default


def get_policy_value_set(policy_action: str, scope: str, user: User | None = None) -> list:
    """
    Get the deduplicated set of space-separated values from every matching policy for the given action and
    scope, using Match.user. An empty list means no policy is set, i.e. no restriction.
    """
    policies = (Match.user(g, scope=scope, action=policy_action, user_object=user)
               .action_values(unique=False, allow_white_space_in_action=True))
    return list(set(value for policy in policies for value in policy.split()))


def fido2_enroll(request, action):
    """
    This is a token specific wrapper for FIDO2 token and the endpoint /token/init.

    This will enrich the initialization request for WebAuthn tokens with the
    necessary configuration information from policy actions with
    scope=SCOPE.ENROLL. The request will be augmented with a name and id for
    the relying party, as specified by the with actions
    WEBAUTHNACTION.RELYING_PARTY_NAME and WEBAUTHNACTION.RELYING_PARTY_ID,
    respectively, authenticator attachment preference, public key credential
    algorithm preferences, authenticator attestation requirement level,
    authenticator attestation requirement form, allowed AAGUIDs, and the text
    to display to the user when asking to confirm the challenge on the token,
    as specified by the actions WEBAUTHNACTION.AUTHENTICATOR_ATTACHMENT,
    WEBAUTHNACTION.PUBLIC_KEY_CREDENTIAL_ALGORITHM_PREFERENCE,
    WEBAUTHNACTION.AUTHENTICATOR_ATTESTATION_LEVEL,
    WEBAUTHNACTION.AUTHENTICATOR_ATTESTATION_FORM,
    WEBAUTHNACTION.AVOID_DOUBLE_REGISTRATION,
    WEBAUTHNACTION.AUTHENTICATOR_SELECTION_LIST, and
    ACTION.CHALLENGETEXT, respectively.

    Setting WEBAUTHNACTION.RELYING_PARTY_NAME and
    WEBAUTHNACTION.RELYING_PARTY_ID is mandatory, and if either of these is not
    set, we bail out.

    :param request:
    :type request:
    :param action:
    :type action:
    :return:
    :rtype:
    """
    # Check if this is an enrollment request for a WebAuthn/Passkey token. If not, exit immediately.
    token_type = request.all_data.get("type")
    if not token_type or token_type.lower() not in [WebAuthnTokenClass.get_class_type().lower(),
                                                    PasskeyTokenClass.get_class_type().lower()]:
        return True

    user_object = request.User if hasattr(request, 'User') else None
    rp_id_policies = (Match.user(g,
                                 scope=SCOPE.ENROLL,
                                 action=FIDO2PolicyAction.RELYING_PARTY_ID,
                                 user_object=user_object)
                      .action_values(unique=True))
    if rp_id_policies:
        rp_id = list(rp_id_policies)[0]
    else:
        raise PolicyError(f"Missing enrollment policy for WebauthnToken: {FIDO2PolicyAction.RELYING_PARTY_ID}")

    rp_name_policies = Match.user(g,
                                  scope=SCOPE.ENROLL,
                                  action=FIDO2PolicyAction.RELYING_PARTY_NAME,
                                  user_object=user_object).action_values(unique=True,
                                                                         allow_white_space_in_action=True)
    if rp_name_policies:
        rp_name = list(rp_name_policies)[0]
    else:
        raise PolicyError(f"Missing enrollment policy for WebauthnToken: {FIDO2PolicyAction.RELYING_PARTY_NAME}")

    # The RP ID is a domain name and thus may not contain any punctuation except '-' and '.'.
    if not is_fqdn(rp_id):
        message = f"Illegal value for {FIDO2PolicyAction.RELYING_PARTY_ID} (must be a domain name): {rp_id}"
        log.warning(message)
        raise PolicyError(message)

    authenticator_attachment_policies = Match.user(g,
                                                   scope=SCOPE.ENROLL,
                                                   action=FIDO2PolicyAction.AUTHENTICATOR_ATTACHMENT,
                                                   user_object=user_object).action_values(unique=True)
    authenticator_attachment = None
    if (authenticator_attachment_policies
            and list(authenticator_attachment_policies)[0] in AUTHENTICATOR_ATTACHMENT_TYPES):
        authenticator_attachment = list(authenticator_attachment_policies)[0]

    # We need to set 'unique' to False since this policy can contain multiple values
    pubkey_credential_algo_pref_policies = Match.user(
        g,
        scope=SCOPE.ENROLL,
        action=FIDO2PolicyAction.PUBLIC_KEY_CREDENTIAL_ALGORITHMS,
        user_object=user_object).action_values(unique=False)

    pubkey_credential_algo_pref = (pubkey_credential_algo_pref_policies.keys()
                                   if pubkey_credential_algo_pref_policies
                                   else DEFAULT_PUBLIC_KEY_CREDENTIAL_ALGORITHM_PREFERENCE)

    if not all([x in PUBLIC_KEY_CREDENTIAL_ALGORITHMS for x in pubkey_credential_algo_pref]):
        raise PolicyError(f"{FIDO2PolicyAction.PUBLIC_KEY_CREDENTIAL_ALGORITHMS} must be one "
                          f"of {', '.join(PUBLIC_KEY_CREDENTIAL_ALGORITHMS.keys())}")

    authenticator_attestation_level = get_first_policy_value(
        policy_action=FIDO2PolicyAction.AUTHENTICATOR_ATTESTATION_LEVEL,
        default=DEFAULT_AUTHENTICATOR_ATTESTATION_LEVEL, scope=SCOPE.ENROLL, user=user_object,
        allowed_values=ATTESTATION_LEVELS)

    authenticator_attestation_form = get_first_policy_value(
        policy_action=FIDO2PolicyAction.AUTHENTICATOR_ATTESTATION_FORM, default=DEFAULT_AUTHENTICATOR_ATTESTATION_FORM,
        scope=SCOPE.ENROLL, user=user_object, allowed_values=ATTESTATION_FORMS)

    user_verification_requirement = get_first_policy_value(
        policy_action=FIDO2PolicyAction.USER_VERIFICATION_REQUIREMENT, default=DEFAULT_USER_VERIFICATION_REQUIREMENT,
        scope=SCOPE.ENROLL, user=user_object, allowed_values=USER_VERIFICATION_LEVELS)

    avoid_double_registration_policy = Match.user(g,
                                                  scope=SCOPE.ENROLL,
                                                  action=FIDO2PolicyAction.AVOID_DOUBLE_REGISTRATION,
                                                  user_object=user_object).any()

    # Challenge texts
    for t in [PasskeyTokenClass, WebAuthnTokenClass]:
        action = f"{t.get_class_type().lower()}_{PolicyAction.CHALLENGETEXT}"
        challenge_text = get_first_policy_value(action, t.get_default_challenge_text_register(), SCOPE.ENROLL,
                                                user=user_object)
        request.all_data[action] = challenge_text

    request.all_data[FIDO2PolicyAction.RELYING_PARTY_ID] = rp_id
    request.all_data[FIDO2PolicyAction.RELYING_PARTY_NAME] = rp_name

    request.all_data[FIDO2PolicyAction.AUTHENTICATOR_ATTACHMENT] = authenticator_attachment
    request.all_data[FIDO2PolicyAction.PUBLIC_KEY_CREDENTIAL_ALGORITHMS] = ([PUBLIC_KEY_CREDENTIAL_ALGORITHMS[x]
                                                                             for x in PUBKEY_CRED_ALGORITHMS_ORDER
                                                                             if
                                                                             x in pubkey_credential_algo_pref])
    request.all_data[FIDO2PolicyAction.AUTHENTICATOR_ATTESTATION_LEVEL] = authenticator_attestation_level
    request.all_data[FIDO2PolicyAction.AUTHENTICATOR_ATTESTATION_FORM] = authenticator_attestation_form

    request.all_data[FIDO2PolicyAction.AVOID_DOUBLE_REGISTRATION] = avoid_double_registration_policy
    request.all_data[FIDO2PolicyAction.USER_VERIFICATION_REQUIREMENT] = user_verification_requirement
    passkey_attestation_policies = Match.user(g,
                                              scope=SCOPE.ENROLL,
                                              action=PasskeyAction.AttestationConveyancePreference,
                                              user_object=user_object).action_values(unique=True)

    passkey_attestation = (list(passkey_attestation_policies)[0]
                           if passkey_attestation_policies
                           else None)
    if passkey_attestation:
        request.all_data[PasskeyAction.AttestationConveyancePreference] = passkey_attestation

    request.all_data[PasskeyAction.UserLabel] = get_first_policy_value(
        PasskeyAction.UserLabel, default=DEFAULT_USER_LABEL, scope=SCOPE.ENROLL, user=user_object)

    # Checking policy scope=SCOPE.ENROLL, action=PasskeyAction.AllowedAuthenticatorDeviceTypes. The device type
    # cannot be requested up front (unlike resident_key/user_verification), it is only known once the
    # authenticator has responded, so PasskeyTokenClass.update() rejects the registration after the fact if it
    # does not match.
    request.all_data[PasskeyAction.AllowedAuthenticatorDeviceTypes] = get_policy_value_set(
        PasskeyAction.AllowedAuthenticatorDeviceTypes, scope=SCOPE.ENROLL, user=user_object)

    # Checking policy scope=SCOPE.ENROLL, action=PasskeyAction.DisablePrf. Always set, so that only the policy
    # decides and not a parameter of the request.
    request.all_data[PasskeyAction.DisablePrf] = Match.user(g, scope=SCOPE.ENROLL, action=PasskeyAction.DisablePrf,
                                                            user_object=user_object).any()

    if request and hasattr(request, "environ"):
        request.all_data['HTTP_ORIGIN'] = request.environ.get('HTTP_ORIGIN')
    else:
        log.debug("request or request.environ is not available. Unable to add HTTP_ORIGIN to request data.")
    return True


def webauthntoken_allowed(request, action):
    """
    Prepare WebAuthn enrollment authorization constraints for ``/token/init``.

    This prepolicy hook is invoked for token initialization requests. For
    second-step WebAuthn enrollment requests (``type=webauthn`` and
    ``regdata`` present), it resolves the applicable enrollment policies and
    stores them in ``request.all_data`` so downstream WebAuthn processing can
    enforce them.

    Policy actions read from ``scope=SCOPE.ENROLL``:

    - ``FIDO2PolicyAction.REQ``: one or more attestation-certificate matching
      expressions.
    - ``FIDO2PolicyAction.AUTHENTICATOR_SELECTION_LIST``: one or more
      whitespace-separated AAGUID allowlists.

    Request data added:

    - ``request.all_data[FIDO2PolicyAction.REQ]`` contains the matched
      certificate policies.
    - ``request.all_data[FIDO2PolicyAction.AUTHENTICATOR_SELECTION_LIST]``
      contains a deduplicated set of allowed AAGUID values.

    Note: This function does not perform the cryptographic attestation/AAGUID
    verification itself; it forwards policy constraints for later WebAuthn
    enrollment validation.

    :param request: Flask request proxy with ``all_data`` and optional
        ``User``.
    :type request: flask.Request
    :param action: Unused prepolicy action context parameter.
    :type action: str
    :return: Always ``True``.
    :rtype: bool
    """
    ttype = request.all_data.get("type")

    # Get the registration data of the 2nd step of enrolling a WebAuthn token
    reg_data = request.all_data.get("regdata")

    # If a WebAuthn token is being enrolled.
    if ttype and ttype.lower() == WebAuthnTokenClass.get_class_type() and reg_data:
        allowed_certs_pols = Match.user(g, scope=SCOPE.ENROLL, action=FIDO2PolicyAction.REQ,
                                        user_object=request.User if hasattr(request, 'User')
                                        else None).action_values(unique=False)

        allowed_aaguids_pols = Match.user(g, scope=SCOPE.ENROLL, action=FIDO2PolicyAction.AUTHENTICATOR_SELECTION_LIST,
                                          user_object=request.User if hasattr(request, 'User')
                                          else None).action_values(unique=False, allow_white_space_in_action=True)

        allowed_aaguids = set(
            aaguid
            for allowed_aaguid_pol in allowed_aaguids_pols
            for aaguid in allowed_aaguid_pol.split()
        )

        request.all_data[FIDO2PolicyAction.REQ] = allowed_certs_pols
        request.all_data[FIDO2PolicyAction.AUTHENTICATOR_SELECTION_LIST] = allowed_aaguids
    return True


def _attestation_certificate_allowed(attestation_cert, allowed_certs_pols):
    """
    Check a certificate against a set of policies.

    This will check an attestation certificate of a U2F-, or WebAuthn-Token,
    against a list of policies. It is used to verify, whether a token with the
    given attestation may be enrolled, or authorized, respectively.

    The certificate info may be None, in which case, true will be returned if
    the policies are also empty.

    This is a wrapper for attestation_certificate_allowed(). It is needed,
    because during enrollment, we still have an actual certificate to check
    against, while attestation_certificate_required() expects the plain fields
    from the token info, containing just the issuer, serial and subject.

    :param attestation_cert: The attestation certificate.
    :type attestation_cert: cryptography.x509.Certificate or None
    :param allowed_certs_pols: The policies restricting enrollment, or authorization.
    :type allowed_certs_pols: dict or None
    :return: Whether the token should be allowed to complete enrollment, or authorization, based on its attestation.
    :rtype: bool
    """

    cert_info = {
        "attestation_issuer": attestation_cert.issuer.rfc4514_string(),
        "attestation_serial": f"{attestation_cert.serial_number}",
        "attestation_subject": attestation_cert.subject.rfc4514_string()
    } \
        if attestation_cert \
        else None

    return attestation_certificate_allowed(cert_info, allowed_certs_pols)


def required_piv_attestation(request, action=None):
    """
    This is a token specific decorator for certificate tokens for the endpoint
    /token/init
    According to the policy scope=SCOPE.ENROLL,
    action=REQUIRE_ATTESTATION an exception is raised, if no attestation parameter is given.

    It also checks the policy if the attestation should be verified and sets the
    parameter verify_attestation accordingly.

    :param request:
    :param action:
    :return:
    """
    from privacyidea.lib.tokens.certificatetoken import ACTION, REQUIRE_ACTIONS
    ttype = request.all_data.get("type")
    if ttype and ttype.lower() == "certificate":
        # Get attestation certificate requirement
        require_att = Match.user(g, scope=SCOPE.ENROLL, action=ACTION.REQUIRE_ATTESTATION,
                                 user_object=request.User if request.User else None).action_values(unique=True)
        if REQUIRE_ACTIONS.REQUIRE_AND_VERIFY in list(require_att):
            if not request.all_data.get("attestation"):
                # There is no attestation certificate in the request, although it is required!
                log.warning(f"The request is missing an attestation certificate. {require_att!s}")
                raise PolicyError("A policy requires that you provide an attestation certificate.")

        # Add parameter verify_attestation
        request.all_data["verify_attestation"] = REQUIRE_ACTIONS.VERIFY in list(require_att) or \
                                                 REQUIRE_ACTIONS.REQUIRE_AND_VERIFY in list(require_att)


def hide_tokeninfo(request=None, action=None):
    """
    This decorator checks for the policy `hide_tokeninfo` and sets the
    `hidden_tokeninfo` parameter.

    The given tokeninfo keys will be removed from the response.

    The decorator wraps GET /token/

    :param request: The request that is intercepted during the API call
    :type request: Request Object
    :param action: An optional Action
    :type action: str
    :return: Always true. Modifies the parameter `request`
    :rtype: bool
    """
    hidden_fields = Match.admin_or_user(g, action=PolicyAction.HIDE_TOKENINFO,
                                        user_obj=request.User).action_values(unique=False)

    request.all_data['hidden_tokeninfo'] = list(hidden_fields)
    return True


def hide_container_info(request=None, action=None):
    """
    This decorator checks for the policy `hide_container_info` and sets the `hide_container_info` parameter in the
    request object containing a list of container info keys that shall be hidden in the response.

    :param request: The request that is intercepted during the API call
    :type request: Request Object
    :param action: An optional action (not used in this decorator)
    :return: Always true. Modifies the parameter `request`
    :rtype: bool
    """
    # If no user is available (e.g. container/list without any query parameters), policies with conditions will not be
    # matched. That's why we also use the allowed_realms to find matching policies. However, if multiple containers
    # are returned, there might be different policies for each container. Actually all policies will simply add all
    # matching hide_container_info keys, but not specific to the returned containers.
    # That is not a problem as the container info is only displayed on the container details page (where a user object
    # is available) and not in the list view. But the info is still contained in the response for the list view.
    container_serial = request.all_data.get("container_serial")
    try:
        container_realms = get_container_realms(container_serial) if container_serial else None
    except ResourceNotFoundError:
        container_realms = None
    hidden_fields = Match.admin_or_user(g=g, action=PolicyAction.HIDE_CONTAINER_INFO, user_obj=request.User,
                                        additional_realms=container_realms,
                                        container_serial=container_serial).action_values(unique=False)

    request.all_data["hide_container_info"] = list(hidden_fields)
    return True


def increase_failcounter_on_challenge(request=None, action=None):
    """
    This is a decorator for /validate/check, validate/triggerchallenge and auth
    which sets the parameter increase_failcounter_on_challenge
    """
    inc_fail_counter = Match.user(g, scope=SCOPE.AUTH, action=PolicyAction.INCREASE_FAILCOUNTER_ON_CHALLENGE,
                                  user_object=request.User if hasattr(request, 'User') else None).any()
    request.all_data["increase_failcounter_on_challenge"] = inc_fail_counter


def require_description(request=None, action=None):
    """
    Pre Policy
    This checks if a description is required to roll out a specific token.
    scope=SCOPE.ENROLL, action=REQUIRE_DESCRIPTION

    An exception is raised, if the tokentypes specified in the
    REQUIRE_DESCRIPTION policy match the token to be rolled out,
    but no description is given.

    :param request:
    :param action:
    :return:
    """
    params = request.all_data
    user_object = request.User
    (role, username, realm, admin_user, admin_realm) = determine_logged_in_userparams(g.logged_in_user, params)

    action_values = Match.generic(g, action=PolicyAction.REQUIRE_DESCRIPTION,
                                  scope=SCOPE.ENROLL,
                                  adminrealm=admin_realm,
                                  adminuser=admin_user,
                                  user=username,
                                  realm=realm,
                                  user_object=user_object).action_values(unique=False)

    # Token types are stored in lower case, so both the request and the policy are compared in lower case
    token_types = [token_type.lower() for token_type in action_values.keys()]
    type_value = (request.all_data.get("type") or 'hotp').lower()
    if type_value in token_types:
        token = None
        serial = get_optional(params, "serial")
        if serial:
            token = (get_one_token(serial=serial, rollout_state=RolloutState.VERIFY_PENDING, silent_fail=True)
                     or get_one_token(serial=serial, rollout_state=RolloutState.CLIENTWAIT, silent_fail=True))
        # only if no token exists, yet, we need to check the description
        if not token and not request.all_data.get("description"):
            log.error(f"Missing description for {type_value} token.")
            raise PolicyError(
                _("Description required for {type_value} token.").format(type_value=type_value))


def require_description_on_edit(request=None, action=None):
    """
    Pre Policy
    This checks whether a description is required while editing a specific token.
    scope=SCOPE.TOKEN, action=REQUIRE_DESCRIPTION_ON_EDIT

    An exception is raised, if the token types specified in the
    REQUIRE_DESCRIPTION_ON_EDIT policy match the token to be edited,
    but no description is given.

    :param request:
    :param action:
    :return:
    """
    params = request.all_data
    user_object = request.User
    (role, username, realm, admin_user, admin_realm) = determine_logged_in_userparams(g.logged_in_user, params)

    action_values = Match.generic(g, action=PolicyAction.REQUIRE_DESCRIPTION_ON_EDIT,
                                  scope=SCOPE.TOKEN,
                                  adminrealm=admin_realm,
                                  adminuser=admin_user,
                                  user=username,
                                  realm=realm,
                                  user_object=user_object).action_values(unique=False)

    # Token types are stored in lower case, so both the token and the policy are compared in lower case
    token_types = [token_type.lower() for token_type in action_values.keys()]
    type_value = (request.all_data.get("type") or 'hotp').lower()
    if type_value in token_types:
        description = request.all_data.get("description", "").strip()
        if not description:
            log.error(f"Missing description for {type_value} token.")
            raise PolicyError(
                _("Description required for {type_value} token.").format(
                    type_value=type_value
                )
            )


def jwt_validity(request, action):
    """
    This is a decorator for the /auth endpoint to adapt the validity period of the issued JWT.
    :param request:
    :param action:
    :return:
    """
    validity_time_pol = (Match.user(g, scope=SCOPE.WEBUI, action=PolicyAction.JWTVALIDITY,
                                    user_object=request.User if hasattr(request, 'User') else None)
                         .action_values(unique=True))

    validity_time = DEFAULT_JWT_VALIDITY
    if len(validity_time_pol) == 1:
        try:
            validity_time = int(list(validity_time_pol)[0])
        except ValueError:
            log.warning(f"Invalid JWT validity period: {validity_time}. Using the default of 1 hour.")
    request.all_data[PolicyAction.JWTVALIDITY] = validity_time
    return True


def container_registration_config(request, action=None):
    """
    This decorator gets the configuration for the container registration from the policies.

    :param request: The request object
    :param action: The action parameter is not used in this decorator
    :return: True on success, otherwise raises a PolicyError
    """
    user = request.User
    if not user:
        user = None
    container_serial = request.all_data.get("container_serial")

    # get additional container realms
    try:
        container_realms = get_container_realms(container_serial)
    except ResourceNotFoundError:
        container_realms = None
        log.error(f"Could not find container with serial {container_serial}.")

    # Get server url the client can contact
    server_url_config = list(Match.generic(g, scope=SCOPE.CONTAINER, action=PolicyAction.CONTAINER_SERVER_URL,
                                           user_object=user, additional_realms=container_realms,
                                           container_serial=container_serial).action_values(unique=True))
    if len(server_url_config) == 0:
        raise PolicyError(f"Missing enrollment policy {PolicyAction.CONTAINER_SERVER_URL}. Cannot register container.")
    request.all_data[SERVER_URL] = server_url_config[0]

    # Get validity time for the registration
    registration_ttl_config = list(Match.generic(g, scope=SCOPE.CONTAINER,
                                                 action=PolicyAction.CONTAINER_REGISTRATION_TTL,
                                                 user_object=user, additional_realms=container_realms,
                                                 container_serial=container_serial).action_values(unique=True))
    if len(registration_ttl_config) > 0:
        request.all_data[REGISTRATION_TTL] = int(registration_ttl_config[0])
        if request.all_data[REGISTRATION_TTL] <= 0:
            # default 10 min
            request.all_data[REGISTRATION_TTL] = 10
    else:
        request.all_data[REGISTRATION_TTL] = 10

    # Get validity time for further challenges
    challenge_ttl_config = list(Match.generic(g, scope=SCOPE.CONTAINER,
                                              action=PolicyAction.CONTAINER_CHALLENGE_TTL,
                                              user_object=user, additional_realms=container_realms,
                                              container_serial=container_serial).action_values(unique=True))
    if len(challenge_ttl_config) > 0:
        request.all_data[CHALLENGE_TTL] = int(challenge_ttl_config[0])
        if request.all_data[CHALLENGE_TTL] <= 0:
            # default 2 min
            request.all_data[CHALLENGE_TTL] = 2
    else:
        request.all_data[CHALLENGE_TTL] = 2

    # Get ssl verify
    ssl_verify_config = list(Match.generic(g, scope=SCOPE.CONTAINER, action=PolicyAction.CONTAINER_SSL_VERIFY,
                                           user_object=user, additional_realms=container_realms,
                                           container_serial=container_serial).action_values(unique=True))
    if len(ssl_verify_config) > 0:
        request.all_data["ssl_verify"] = ssl_verify_config[0]
        if request.all_data["ssl_verify"] not in ["True", "False"]:
            log.debug(
                f"Invalid value for {PolicyAction.CONTAINER_SSL_VERIFY}: "
                f"{request.all_data['ssl_verify']}. Using 'True'.")
            request.all_data["ssl_verify"] = 'True'
    else:
        request.all_data["ssl_verify"] = 'True'

    return True


def smartphone_config(request, action=None):
    """
    This decorator gets the smartphone specific configurations from the policies.
    It is only applied for containers of type smartphone. For all other types or if the type could not be determined,
    the configuration is not fetched.
    Raises a PolicyError if conflicting policies exist.

    :param request: The request object
    :param action: The action parameter is not used in this decorator
    :return: True on success, False if the container is not a smartphone
    """
    # Get container type
    params = request.all_data
    # This should be the container owner
    user = request.User
    container_serial = params.get("container_serial")
    try:
        container = find_container_by_serial(container_serial)
    except ResourceNotFoundError:
        container = None
        log.info(f"Container type could not be determined for Container {container_serial}. "
                 f"Ignoring smartphone configurations.")

    is_smartphone = False
    # Get configuration for smartphones
    if container and container.type == "smartphone":
        is_smartphone = True

        container_realms = [realm.name for realm in container.realms]

        policies = {}
        actions = [PolicyAction.CONTAINER_CLIENT_ROLLOVER,
                   PolicyAction.INITIALLY_ADD_TOKENS_TO_CONTAINER,
                   PolicyAction.DISABLE_CLIENT_TOKEN_DELETION,
                   PolicyAction.DISABLE_CLIENT_CONTAINER_UNREGISTER]

        for action in actions:
            # Check if action is allowed for the client
            action_policies = Match.generic(g,
                                            scope=SCOPE.CONTAINER,
                                            action=action,
                                            user_object=user,
                                            additional_realms=container_realms,
                                            container_serial=container_serial).policies()
            if len(action_policies) > 0:
                policies[action] = action_policies[0]['action'][action]
            else:
                policies[action] = False

        request.all_data["client_policies"] = policies
    else:
        # The client policies are derived from the server side policies, they are not taken from the request
        request.all_data.pop("client_policies", None)
    return is_smartphone


def rss_age(request, action):
    """
    This is a decorator for the /info/rss endpoint to adapt the age of the displayed news feed

    :param request: Request object
    :param action: action value is not used in this decorator
    :return: True
    """
    age_list = (Match.user(g, scope=SCOPE.WEBUI, action=PolicyAction.RSS_AGE,
                           user_object=request.User if hasattr(request, 'User') else None).action_values(unique=True))
    # The default age for normal users is 0
    age = 0
    if g.get("logged_in_user", {}).get("role") == ROLE.ADMIN:
        # The default age for admins is 180
        age = 180
    if len(age_list) == 1:
        try:
            age = int(list(age_list)[0])
        except ValueError:
            log.warning(f"Invalid RSS_AGE: {age_list}. Using the default.")
    request.all_data[PolicyAction.RSS_AGE] = age
    return True


def disabled_token_types(request, action):
    """
    This decorator retrieves the disabled token types from the policies and adds them to the request data,
    to disable them for the authentication in check_token_list.

    :param request: The request object
    :param action: The action parameter is not used in this decorator
    :return: True
    """
    disabled = Match.user(g, scope=SCOPE.AUTH, action=PolicyAction.DISABLED_TOKEN_TYPES,
                          user_object=request.User if hasattr(request, 'User') else None).action_values(unique=False)

    if disabled:
        request.all_data[PolicyAction.DISABLED_TOKEN_TYPES] = list(disabled)
    else:
        request.all_data[PolicyAction.DISABLED_TOKEN_TYPES] = []

    return True


def rerun_user_dependent_prepolicies(request: Request, options: dict | None = None) -> None:
    """
    Match the pre-policies that depend on the user again, for a request whose user is only known after the
    pre-policies ran, e.g. the owner of the token named by serial or credential id.

    The pre-policies that rewrite the user (set_realm, mangle) are not run again, nor the ones an endpoint sets up
    differently (pushtoken_validate, pushtoken_disable_wait).

    :param request: The request object with the user to match the policies for in request.User
    :param options: A copy of request.all_data taken before, which gets the same changes, including the parameters a
        pre-policy removes
    """
    previous = dict(request.all_data)
    increase_failcounter_on_challenge(request, None)
    webauthntoken_request(request, None)
    webauthntoken_authz(request, None)
    disabled_token_types(request, None)
    load_challenge_text(request, None)
    fido2_auth(request, None)
    if options is not None:
        for key in previous.keys() - request.all_data.keys():
            options.pop(key, None)
        options.update({key: value for key, value in request.all_data.items()
                        if key not in previous or previous[key] != value})


def auth_timelimit(request, action):
    """
    This decorator retrieves the auth timelimit from the policies and adds it to the request data.
    The auth timelimit is used to limit the time a user has to complete the authentication process.

    :param request: The request object
    :param action: The action parameter is not used in this decorator
    :return: True
    """
    if not hasattr(request, 'User') or not request.User:
        return False

    user = request.User
    # check if the user is an admin
    admin_realms = [x.lower() for x in current_app.config.get("SUPERUSER_REALM", [])]
    local_admin = g.get("resolved_user", {}).get("is_local_admin", False)
    if local_admin:
        # local admin
        if get_default_realm() in admin_realms:
            # for external admins the username is always written to the "administrator" column, which is also done for
            # local admins if the default realm is an admin realm
            user_search_dict = {"administrator": user.login}
        else:
            user_search_dict = {"user": user.login}
    elif user.realm and user.realm.lower() in admin_realms:
        # external admin
        user_search_dict = {"administrator": user.login, "realm": user.realm}
    else:
        # normal user
        user_search_dict = {"user": user.login, "realm": user.realm}

    # Check policies. Which limit was hit is classified here rather than by the checks, which this caller can do
    # since it knows which of the two said no: their reply_dict is handed to the client as the error details, so the
    # two most-reused policy helpers put nothing internal in it in the first place. The rest of the classification
    # does travel in the reply (see AUTH_EVENT_TYPE_KEY), where the response boundary is what keeps it in.
    reason = AuthEventReason.AUTH_MAX_FAIL
    result, reply_dict = check_max_auth_fail(user, user_search_dict, check_validate_check=not local_admin)
    if result:
        if local_admin:
            user_search_dict = {"administrator": user.login}
        reason = AuthEventReason.AUTH_MAX_SUCCESS
        result, reply_dict = check_max_auth_success(user, user_search_dict, check_validate_check=not local_admin)

    if not result:
        transaction_id = get_optional(request.all_data, "transaction_id")
        if transaction_id and not local_admin and user.exist():
            # A refused answer is still a step of the attempt of the challenge it answers, as in the token layer. A
            # user who does not exist owns no token, so the challenge is someone else's.
            confirm_attempt_for_serials(token.token.serial for token in get_tokens(user=user))
        log_authentication(AuthEventType.NOT_AUTHORIZED, request, user=user, transaction_id=transaction_id,
                           reasons=[reason])
        raise AuthError(_("Authentication failure. The account has exceeded the authentication time limit!"),
                        details=reply_dict)

    return True
