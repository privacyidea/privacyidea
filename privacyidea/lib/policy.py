#  2021-09-06 Cornelius Kölbel <cornelius.koelbel@netknights.it>
#             Add extended condition for HTTP environment
#  2021-02-01 Cornelius Kölbel <cornelius.koelbel@netknights.it>
#             Add custom user attributes
#  2020-06-05 Cornelius Kölbel <cornelius.koelbel@netknights.it>
#             Add privacyIDEA nodes
#  2019-09-26 Friedrich Weber <friedrich.weber@netknights.it>
#             Add a high-level API for policy matching
#  2019-07-01 Cornelius Kölbel <cornelius.koelbel@netknights.it>
#             Add admin read policies
#  2019-06-19 Friedrich Weber <friedrich.weber@netknights.it>
#             Add handling of policy conditions
#  2019-05-25 Cornelius Kölbel <cornelius.koelbel@netknights.it>
#             Add max_active_token_per_user
#  2019-05-23 Cornelius Kölbel <cornelius.koelbel@netknights.it>
#             Add passthru_assign policy
#  2018-09-07 Cornelius Kölbel <cornelius.koelbel@netknights.it>
#             Add App Image URL
#  2018-01-15 Cornelius Kölbel <cornelius.koelbel@netknights.it>
#             Add tokeninfo field policy
#             Add add_resolver_in_result
#  2017-11-14 Cornelius Kölbel <cornelius.koelbel@netknights.it>
#             Add policy action for customization of menu and baseline
#  2017-01-22 Cornelius Kölbel <cornelius.koelbel@netknights.it>
#             Add policy action groups
#  2016-12-19 Cornelius Kölbel <cornelius.koelbel@netknights.it>
#             Add check_all_resolvers logic
#  2016-11-20 Cornelius Kölbel <cornelius.koelbel@netknights.it>
#             Add audit log age functionality
#  2016-08-30 Cornelius Kölbel <cornelius.koelbel@netknights.it>
#             Add registration body
#  2016-06-21 Cornelius Kölbel <cornelius.koelbel@netknights.it>
#             Change PIN policies
#  2016-05-07 Cornelius Kölbel <cornelius.koelbel@netknights.it>
#             Add realm dropdown
#  2016-04-06 Cornelius Kölbel <cornelius.koelbel@netknights.it>
#             Add time dependency in policy
#  2016-02-22 Cornelius Kölbel <cornelius.koelbel@netknights.it>
#             Add RADIUS passthru policy
#  2016-02-05 Cornelius Kölbel <cornelius.koelbel@netknights.it>
#             Add tokenwizard in scope UI
#  2015-12-30 Cornelius Kölbel <cornelius.koelbel@netknights.it>
#             Add password reset policy
#  2015-12-28 Cornelius Kölbel <cornelius.koelbel@netknights.it>
#             Add registration policy
#  2015-12-16 Cornelius Kölbel <cornelius.koelbel@netknights.it>
#             Add tokenissuer policy
#  2015-11-29 Cornelius Kölbel <cornelius.koelbel@netknights.it>
#             Add getchallenges policy
#  2015-10-31 Cornelius Kölbel <cornelius.koelbel@netknights.it>
#             Add last_auth policy.
#  2015-10-30 Cornelius Kölbel <cornelius.koelbel@netknights.it>
#             Display user details in token list
#  2015-10-26 Cornelius Kölbel <cornelius.koelbel@netknights.it>
#             Add default token type for enrollment
#  2015-10-14 Cornelius Kölbel <cornelius.koelbel@netknights.it>
#             Add auth_max_success and auth_max_fail actions to
#             scope authorization
#  2015-10-09 Cornelius Kölbel <cornelius.koelbel@netknights.it>
#             Add token_page_size and user_page_size policy
#  2015-09-06 Cornelius Kölbel <cornelius.koelbel@netkngihts.it>
#             Add challenge_response authentication policy
#  2015-06-30 Cornelius Kölbel <cornelius.koelbel@netknights.it>
#             Add the OTP PIN handling
#  2015-06-29 Cornelius Kölbel <cornelius.koelbel@netknights.it>
#             Add the mangle policy
#  2015-04-03 Cornelius Kölbel <cornelius.koelbel@netknights.it>
#             Add WebUI logout time.
#  2015-03-27 Cornelius Kölbel <cornelius.koelbel@netknights.it>
#             Add PIN policies in USER scope
#  2015-02-06 Cornelius Kölbel <cornelius@privacyidea.org>
#             Rewrite for flask migration.
#             Policies are not handled by decorators as
#             1. precondition for API calls
#             2. internal modifications of LIB-functions
#             3. postcondition for API calls
#
#  Jul 07, 2014 add check_machine_policy, Cornelius Kölbel
#  May 08, 2014 Cornelius Kölbel
#
#  License:  AGPLv3
#  contact:  http://www.privacyidea.org
#
#  privacyIDEA is a fork of LinOTP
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
# SPDX-FileCopyrightText: 2025 Paul Lettich <paul.lettich@netknights.it>
# SPDX-License-Identifier: AGPL-3.0-or-later
#
"""
Base function to handle the policy entries in the database.
This module only depends on the db/models.py

The functions of this module are tested in tests/test_lib_policy.py

A policy has the attributes

 * name
 * scope
 * action
 * realm
 * resolver
 * user
 * client
 * active

``name`` is the unique identifier of a policy. ``scope`` is the area,
where this policy is meant for. This can be values like admin, selfservice,
authentication...
``scope`` takes only one value.

``active`` is bool and indicates, whether a policy is active or not.

``action``, ``realm``, ``resolver``, ``user`` and ``client`` can take a comma
separated list of values.

realm and resolver
------------------
If these are empty '*', this policy matches each requested realm.

user
----
If the user is empty or '*', this policy matches each user.
You can exclude users from matching this policy, by prepending a '-' or a '!'.
``*, -admin`` will match for all users except the admin.

You can also use regular expressions to match the user like ``customer_.*``
to match any user, starting with *customer_*.

.. note:: Regular expression will only work for exact matches.
   *user1234* will not match *user1* but only *user1...*

client
------
The client is identified by its IP address. A policy can contain a list of
IP addresses or subnets.
You can exclude clients from subnets by prepending the client with a '-' or
a '!'.
``172.16.0.0/24, -172.16.0.17`` will match each client in the subnet except
the 172.16.0.17.

time
----
You can specify a time in which the policy should be active.
Time formats are::

<dow>-<dow>:<hh>:<mm>-<hh>:<mm>, ...
<dow>:<hh>:<mm>-<hh>:<mm>
<dow>:<hh>-<hh>

and any combination of it. ``dow`` being day of week Mon, Tue, Wed, Thu, Fri,
Sat, Sun.
"""
import ast
import copy
import functools
import logging
import re
import traceback
from dataclasses import dataclass
from datetime import datetime
from operator import itemgetter
from types import MappingProxyType

from configobj import ConfigObj
from netaddr import AddrFormatError
from sqlalchemy import Text, select
from werkzeug.datastructures.headers import EnvironHeaders

from privacyidea.lib import _, lazy_gettext
from privacyidea.lib.cache.user import cached_user_id
from privacyidea.lib.config import (get_token_classes, get_token_types,
                                    get_config_object, get_privacyidea_node,
                                    get_multichallenge_enrollable_types,
                                    get_email_validators, get_privacyidea_nodes, get_enrollable_token_types)
from privacyidea.lib.error import ParameterError, PolicyError, ResourceNotFoundError, ServerError
from privacyidea.lib.error import PrivacyIDEAError
from privacyidea.lib.radiusserver import get_radiusservers
from privacyidea.lib.realm import get_realms, get_ordered_resolvers
from privacyidea.lib.resolver import get_resolver_list, get_resolver_object
from privacyidea.lib.smtpserver import get_smtpservers
from privacyidea.lib.user import User
from privacyidea.lib.utils import (check_time_in_range, check_pin_contents,
                                   fetch_one_resource, is_true, check_ip_in_policy,
                                   determine_logged_in_userparams, parse_string_to_dict,
                                   SQL_LIKE_ESCAPE, convert_wildcard_to_sql_like, escape_sql_like,
                                   USER_AGENT_NAME_PATTERN)
from privacyidea.lib.utils.compare import COMPARATOR_DESCRIPTIONS
from privacyidea.lib.utils.export import (register_import, register_export, get_import_names, import_entries)
from .log import log_with
from .policies.actions import PolicyAction, PasskeyLoginButtonOptions
from .policies.conditions import PolicyConditionClass, ConditionCheck, ConditionSection
from .policies.evaluators import EVALUATOR_FUNCTIONS
from ..models import (Policy, db, save_config_timestamp, PolicyDescription, PolicyCondition)
from ..models.policy import parse_action_string

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class ResolverLogin:
    """
    A login name in a resolver, the key for remembering whether the resolver contains the user.
    """
    resolver: str
    login: str


def _user_in_resolver(login: str, resolver_name: str) -> bool:
    """
    Check if a user with the given login name is contained in the resolver.

    :param login: The login name of the user
    :param resolver_name: The name of the resolver
    :return: True if the resolver knows a user id for the login name
    :raises ResolverError: if the resolver can not load its config, e.g. because its user store is not reachable
    """
    resolver = get_resolver_object(resolver_name)
    return resolver is not None and cached_user_id(resolver, resolver_name, login) not in (None, "")


def check_policy_name(name):
    """
    Check that the given name is a valid policy name.

    :param name: The name of the policy
    :raises ParameterError: if the name is not valid
    """
    disallowed_patterns = [("^check$", re.IGNORECASE),
                           ("^pi-update-policy-", re.IGNORECASE)]
    for disallowed_pattern in disallowed_patterns:
        if re.search(disallowed_pattern[0], name, flags=disallowed_pattern[1]):
            raise ParameterError(_("Invalid policy name:") + f" {name}")

    if not re.match(r'^[a-zA-Z0-9_.\- ]*$', name):
        raise ParameterError(_("The name of the policy may only contain the characters a-zA-Z0-9_. -"))


DEFAULT_ANDROID_APP_URL = "https://play.google.com/store/apps/details?id=it.netknights.piauthenticator"
DEFAULT_IOS_APP_URL = "https://apps.apple.com/us/app/privacyidea-authenticator/id1445401301"
DEFAULT_PREFERRED_CLIENT_MODE_LIST = ['interactive', 'webauthn', 'poll']
# The name of a user agent as get_plugin_info_from_useragent extracts it from the request
USER_AGENT_NAME_RE = re.compile(USER_AGENT_NAME_PATTERN)

comma_escape_text = lazy_gettext("Note: If you use a comma in the message, you "
                                 "need to escape it with a backslash.")


class SCOPE:
    __doc__ = """This is the list of the allowed scopes that can be used in
    policy definitions.
    """
    AUTHZ = "authorization"
    ADMIN = "admin"
    AUTH = "authentication"
    AUDIT = "audit"
    USER = "user"  # was selfservice
    ENROLL = "enrollment"
    WEBUI = "webui"
    REGISTER = "register"
    CONTAINER = "container"
    TOKEN = "token"
    HARDENING = "hardening"
    CONDITIONAL_ACCESS = "conditional_access"

    @classmethod
    def get_all_scopes(cls) -> list[str]:
        """
        Return all valid scopes as a list
        """
        valid_scopes = [cls.AUTHZ, cls.ADMIN, cls.AUTH, cls.AUDIT, cls.USER, cls.ENROLL, cls.WEBUI, cls.REGISTER,
                        cls.CONTAINER, cls.TOKEN, cls.HARDENING, cls.CONDITIONAL_ACCESS]
        return valid_scopes


# The scopes that grant rights. In these scopes, a policy without actions applies to every action of the scope. In the
# other scopes, a policy without actions applies to no action.
SCOPES_WITH_ALL_ACTIONS_FOR_POLICY_WITHOUT_ACTIONS = (SCOPE.ADMIN, SCOPE.USER, SCOPE.CONTAINER)


class TYPE:
    INT = "int"
    STRING = "str"
    BOOL = "bool"


class AUTHORIZED:
    ALLOW = "grant_access"
    DENY = "deny_access"


class GROUP:
    __doc__ = """These are the allowed policy action groups. The policies
    will be grouped in the UI."""
    TOOLS = "tools"
    SYSTEM = "system"
    TOKEN = "token"  # nosec B105 # group name
    ENROLLMENT = "enrollment"
    GENERAL = "general"
    MACHINE = "machine"
    USER = "user"
    PIN = "pin"
    MODIFYING_RESPONSE = "modifying response"
    CONDITIONS = "conditions"
    SETTING_ACTIONS = "setting actions"
    TOKENGROUP = "tokengroup"
    SERVICEID = "service ID"
    CLIENTS = "API clients"
    CONTAINER = "container"
    REGISTRATION = "registration and synchronization"
    SMARTPHONE = "smartphone"
    WIZARD = "wizard"


class MAIN_MENU:
    __doc__ = """These are the allowed top level menu items. These are used
    to toggle the visibility of the menu items depending on the rights of the
    user"""
    TOKENS = "tokens"
    USERS = "users"
    MACHINES = "machines"
    CONFIG = "config"
    AUDIT = "audit"
    COMPONENTS = "components"


class LOGINMODE:
    __doc__ = """This is the list of possible values for the login mode."""
    USERSTORE = "userstore"
    PRIVACYIDEA = "privacyIDEA"
    DISABLE = "disable"


class REMOTE_USER:
    __doc__ = """The list of possible values for the remote_user policy."""
    DISABLE = "disable"
    ACTIVE = "allowed"
    FORCE = "force"


class ACTIONVALUE:
    __doc__ = """This is a list of usual action values for e.g. policy
    action-values like otppin."""
    TOKENPIN = "tokenpin"
    USERSTORE = "userstore"
    DISABLE = "disable"
    NONE = "none"


class AUTOASSIGNVALUE:
    __doc__ = """This is the possible values for autoassign"""
    USERSTORE = "userstore"
    NONE = "any_pin"


class TIMEOUT_ACTION:
    __doc__ = """This is a list of actions values for idle users"""
    LOGOUT = "logout"
    LOCKSCREEN = 'lockscreen'


class SESSION_PERSISTENCE:
    __doc__ = """This is a list of action values for where the WebUI keeps a session"""
    TAB = "tab"
    BROWSER = "browser"


class PolicyClass:
    """
    A policy object can be used to query the current set of policies.
    The policy object itself does not store any policies.
    Instead, every query uses ``get_config_object`` to retrieve the request-local
    config object which contains the current set of policies.

    Hence, reloading the request-local config object also reloads the set of policies.

    The object remembers whether a user is contained in a resolver checked for a policy with
    ``check_all_resolvers``, so that each resolver is asked once per object, i.e. once per request.
    """

    def __init__(self):
        self._resolver_membership: dict[ResolverLogin, bool] = {}

    @property
    def policies(self):
        """
        Shorthand to retrieve the set of policies of the request-local config object
        """
        return get_config_object().policies

    @classmethod
    def _search_value(cls, policy_attributes, searchvalue):
        """
        Searches a given value in a policy attribute. The policy_attribute is
        a list like searching the resolver name "resolver1" in the given
        resolvers of a policy:

            policy.get("resolver") = ["resolver1", "resolver2"]

        It returns a tuple of booleans if the searched value is
        contained/found or excluded.

        :param policy_attributes:
        :param searchvalue:
        :return: tuple of value_found and value_excluded
        """
        value_found = False
        value_excluded = False
        for value in policy_attributes:
            if value and value[0] in ["!", "-"]:
                # A leading "!" or "-" marks the remaining string as excluded. The searchvalue can be a single
                # value or a list of values (for example the realms of a token). It counts as excluded if it
                # equals the excluded value or, for a list, if it contains the excluded value.
                excluded_value = value[1:]
                if isinstance(searchvalue, list):
                    if excluded_value in searchvalue:
                        value_excluded = True
                elif searchvalue == excluded_value:
                    value_excluded = True
            elif isinstance(searchvalue, list) and value in searchvalue + ["*"]:
                value_found = True
            elif value in [searchvalue, "*"]:
                value_found = True
            elif not isinstance(searchvalue, list):
                # Do not do this search style for resolvers, which come as a list
                # check regular expression only for exact matches
                # avoid matching user1234 -> user1
                if re.search(f"^{value!s}$", searchvalue):
                    value_found = True

        return value_found, value_excluded

    @log_with(log, log_exit=False)
    def list_policies(self, name: str | None = None, scope: str | None = None, realm: str | None = None,
                      active: bool | None = None, resolver: str | None = None, user: str | None = None,
                      client: str | None = None, action: str | None = None, pinode: str | None = None,
                      adminrealm: str | None = None, adminuser: str | None = None,
                      sort_by_priority: bool = True, additional_realms: list | None = None,
                      user_agent: str | None = None, unknown_login: bool = False) -> list[dict]:
        """
        Return the policies, filtered by the given values.

        The following rule holds for all filter arguments:

        If ``None`` is passed as a value, policies are not filtered according to the
        argument at all. As an example, if ``realm=None`` is passed,
        policies are matched regardless of their ``realm`` attribute.
        If any value is passed (even the empty string), policies are filtered
        according to the given value. As an example, if ``realm=''`` is passed,
        only policies that have a matching (or empty) realm attribute are returned.

        The only exception is the ``client`` parameter, which does not accept the empty string,
        and throws a ParameterError if the empty string is passed.

        If additional_realms are passed as well as a user, all policies applicable to a realm of the additional_realms
        list or applicable to the user realm combination are returned. The user is only matched in combination with the
        realm parameter and not with the additional realms. A policy for users without a realm matches these users in
        every realm, as it does without additional realms.

        :param name: The name of the policy
        :param scope: The scope of the policy
        :param realm: The realm of a user in the policy
        :param active: One of None, True, False: All policies, only active or only inactive policies
        :param resolver: Only policies with this resolver
        :param pinode: Only policies with this privacyIDEA node
        :param user: Only policies with this user
        :param client:
        :param action: Only policies, that contain this very action.
        :param adminrealm: This is the realm of the admin. This is only
            evaluated in the scope admin.
        :param adminuser: This is the username of the admin. This in only
            evaluated in the scope admin.
        :param additional_realms: A list of realms that should be additionally checked besides the user realm
            combination
        :param sort_by_priority: If true, sort the resulting list by priority, ascending
            by their policy numbers.
        :param user_agent: The user agent of the request. ``None`` returns the user-agent-restricted
            policies as well, which is what a caller wants that dumps or counts the policies rather
            than matching a request - an export, the configuration report, or the check whether a
            scope is configured at all. Pass the empty string to match only the policies that carry
            no user agent restriction.
        :param unknown_login: The user exists, but their login name could not be looked up. A policy that names
            users can not be checked then, so only the policies without a user and those for every user (``*``)
            are returned.
        :return: list of policies
        :rtype: list of dicts
        """
        reduced_policies = self.policies

        # Do exact matches for "name", "active" and "scope", as these fields
        # can only contain one entry
        p = [("name", name), ("active", active), ("scope", scope)]
        for searchkey, searchvalue in p:
            if searchvalue is not None:
                reduced_policies = [policy for policy in reduced_policies if
                                    policy.get(searchkey) == searchvalue]
                log.debug("Policies after matching {!s}={!s}: {!s}".format(
                    searchkey, searchvalue, [p.get('name') for p in reduced_policies]))

        if additional_realms:
            if realm and realm not in additional_realms:
                additional_realms.append(realm)
            p = [("action", action), ("realm", additional_realms)]
        else:
            p = [("action", action), ("realm", realm)]
        q = [("user", user)]
        # If this is an admin-policy, we also do check the adminrealm
        if scope == SCOPE.ADMIN:
            p.append(("adminrealm", adminrealm))
            q.append(("adminuser", adminuser))
        for searchkey, searchvalue in p:
            if searchvalue is not None:
                new_policies = []
                # first we find policies, that really match!
                # Either with the real value or with a "*"
                # values can be excluded by a leading "!" or "-"
                for policy in reduced_policies:
                    if not policy.get(searchkey):
                        # We also find the policies with no distinct information
                        # about the request value
                        if (searchkey == "action"
                                and policy.get("scope") not in SCOPES_WITH_ALL_ACTIONS_FOR_POLICY_WITHOUT_ACTIONS):
                            continue
                        new_policies.append(policy)
                    else:
                        value_found, value_excluded = self._search_value(policy.get(searchkey), searchvalue)
                        if value_found and not value_excluded:
                            new_policies.append(policy)
                reduced_policies = new_policies
                log.debug("Policies after matching {!s}={!s}: {!s}".format(
                    searchkey, searchvalue, [p.get('name') for p in reduced_policies]))

        if unknown_login:
            reduced_policies = [policy for policy in reduced_policies
                                if all(value == "*" for value in policy.get("user") or [])]

        for searchkey, searchvalue in q:
            if searchvalue is not None:
                new_policies = []
                # first we find policies, that really match!
                # Either with the real value or with a "*"
                # values can be excluded by a leading "!" or "-"
                for policy in reduced_policies:
                    if not policy.get(searchkey):
                        # We also find the policies with no distinct information
                        # about the request value
                        new_policies.append(policy)
                    else:
                        searchkeys = policy.get(searchkey)
                        current_searchvalue = searchvalue
                        if policy.get("user_case_insensitive"):
                            current_searchvalue = current_searchvalue.lower()
                            searchkeys = [x.lower() for x in searchkeys]
                        value_found, value_excluded = self._search_value(searchkeys, current_searchvalue)
                        if value_found and not value_excluded:
                            if searchkey == "user" and additional_realms and len(additional_realms) > 1 and realm:
                                # The user only matches together with the user realm, not with one of the additional
                                # realms. A policy without realms matches the user in every realm.
                                policy_realms = policy.get("realm")
                                realm_found, realm_excluded = (self._search_value(policy_realms, realm)
                                                               if policy_realms else (True, False))
                                if realm_found and not realm_excluded:
                                    new_policies.append(policy)
                            else:
                                new_policies.append(policy)
                reduced_policies = new_policies
                log.debug("Policies after matching {!s}={!s}: {!s}".format(
                    searchkey, searchvalue, [p.get('name') for p in reduced_policies]))

        # Match the privacyIDEA node
        if pinode is not None:
            new_policies = []
            for policy in reduced_policies:
                # The policy either matches if it has no pinode defined or if the pinode is contained in the list.
                # The node names are compared exactly, set_policy rejects wildcards and negations.
                if not policy.get("pinode") or pinode in policy.get("pinode"):
                    new_policies.append(policy)

            reduced_policies = new_policies
            log.debug("Policies after matching pinode={!s}: {!s}".format(
                pinode, [p.get('name') for p in reduced_policies]))

        # Match the user agent
        if user_agent is not None:
            new_policies = []
            for policy in reduced_policies:
                policy_matches = False
                # The policy either matches if it has no user agents defined
                # or if the user agent is contained in the list
                if not policy.get("user_agents"):
                    # If no user agent is defined, we match this policy
                    policy_matches = True
                elif user_agent:
                    policy_agents = [agent.lower() for agent in policy.get("user_agents") if agent]
                    if user_agent.lower() in policy_agents:
                        policy_matches = True

                if policy_matches:
                    new_policies.append(policy)

            reduced_policies = new_policies
            log.debug("Policies after matching the user_agent={!s}: {!s}".format(
                user_agent, [p.get('name') for p in reduced_policies]))

        # Match the client IP.
        # Client IPs may be direct match, may be located in subnets or may
        # be excluded by a leading "-" or "!" sign.
        # The client definition in the policy may ba a comma separated list.
        # It may start with a "-" or a "!" to exclude the client
        # from a subnet.
        # Thus a client 10.0.0.2 matches a policy "10.0.0.0/8, -10.0.0.1" but
        # the client 10.0.0.1 does not match the policy "10.0.0.0/8, -10.0.0.1".
        # An empty client definition in the policy matches all clients.
        if client is not None:
            if not client:
                raise ParameterError("client argument must be a non-empty string")

            new_policies = []
            for policy in reduced_policies:
                client_found, client_excluded = check_ip_in_policy(client, policy.get("client"))
                if client_found and not client_excluded:
                    # The client was contained in the defined subnets and was
                    #  not excluded
                    new_policies.append(policy)

            # If there is a policy without any client, we also add it to the
            # accepted list.
            for policy in reduced_policies:
                if not policy.get("client"):
                    new_policies.append(policy)
            reduced_policies = new_policies
            log.debug("Policies after matching client={!s}: {!s}".format(
                client, [p.get('name') for p in reduced_policies]))

        # We need to act individually on the resolver key word
        # We either match the resolver exactly or, only if the check_all_resolvers flag in the policy is set,
        # a resolver of the realm with a lower priority than the user's resolver that also contains the user.
        # This filter runs last, because check_all_resolvers can ask the user store. A policy that another filter
        # removes does not cause a request to the user store.
        if resolver is not None:
            new_policies = []
            user_resolvers = []
            for policy in reduced_policies:
                if policy.get("check_all_resolvers"):
                    if realm and user:
                        # The user's resolver and the resolvers of the realm ranked below it, in priority order.
                        # A resolver ranked above can not hold another possible resolver of the user.
                        # If the user's resolver is not in the list of the realm, for example because it is pinned
                        # to another node, its rank is unknown and all resolvers of the realm are checked.
                        if not user_resolvers:
                            realm_resolvers = get_ordered_resolvers(realm)
                            if resolver in realm_resolvers:
                                user_resolvers = realm_resolvers[realm_resolvers.index(resolver):]
                            else:
                                user_resolvers = [resolver] + realm_resolvers
                        for reso in user_resolvers:
                            value_found, value_excluded = self._search_value(
                                policy.get("resolver"), reso)
                            # An excluded resolver is left out, as a realm or a user excluded with "!" is.
                            # A listed resolver only counts if the user is contained in it.
                            if value_found and not value_excluded:
                                key = ResolverLogin(resolver=reso, login=user)
                                if key not in self._resolver_membership:
                                    try:
                                        self._resolver_membership[key] = (reso == resolver
                                                                          or _user_in_resolver(user, reso))
                                    except Exception as error:
                                        log.error(f"Could not check if the user {user!r} is contained in the "
                                                  f"resolver {reso!r} of the policy {policy.get('name')!r} with "
                                                  f"check_all_resolvers: {error}")
                                        raise
                                if self._resolver_membership[key]:
                                    new_policies.append(policy)
                                    break
                elif not policy.get("resolver"):
                    # We also find the policies with no distinct information
                    # about the request value
                    new_policies.append(policy)
                else:
                    value_found, value_excluded = self._search_value(
                        policy.get("resolver"), resolver)
                    if value_found and not value_excluded:
                        new_policies.append(policy)

            reduced_policies = new_policies
            log.debug("Policies after matching resolver={!s}: {!s}".format(
                resolver, [p.get('name') for p in reduced_policies]))

        if sort_by_priority:
            reduced_policies = sorted(reduced_policies, key=itemgetter("priority"))

        return reduced_policies

    @log_with(log)
    def match_policies(self, name: str | None = None, scope: str | None = None, realm: str | None = None,
                       active: bool | None = None, resolver: str | None = None, user: str | None = None,
                       user_object: User | None = None, pinode: str | None = None, client: str | None = None,
                       action: str | None = None, adminrealm: str | None = None, adminuser: str | None = None,
                       time: datetime | None = None, sort_by_priority: bool = True,
                       audit_data: dict | None = None, request_headers: EnvironHeaders | None = None,
                       serial: str | None = None, extended_condition_check: int | list[str] | None = None,
                       additional_realms: list | None = None, container_serial: str | None = None,
                       request_data: dict | None = None, user_agent: str | None = None) -> list[dict]:
        """
        Return all policies matching the given context.
        Optionally, write the matching policies to the audit log.

        In order to retrieve policies matching the current user,
        callers can *either* pass a user(name), resolver and realm,
        *or* pass a user object from which login name, resolver and realm will be read.
        In case of conflicting parameters, a ParameterError will be raised.

        This function takes all parameters taken by ``list_policies``, plus
        some additional parameters.

        :param name: see ``list_policies``
        :param scope: see ``list_policies``
        :param realm: see ``list_policies``
        :param active: see ``list_policies``
        :param resolver: see ``list_policies``
        :param user: the user name
        :param user_object: the currently active user, or None
        :param pinode: the privacyIDEA node name
        :param client: see ``list_policies``
        :param action: see ``list_policies``
        :param adminrealm: see ``list_policies``
        :param adminuser: see ``list_policies``
        :param time: return only policies that are valid at the specified time.
            Defaults to the current time.
        :type time: datetime or None
        :param sort_by_priority:
        :param audit_data: A dictionary with audit data collected during a request. This
            method will add found policies to the dictionary.
        :param request_headers: A dict with HTTP headers
        :param serial: The serial number of the token
        :param extended_condition_check: One of ConditionCheck (1 - no condition check, None - check all conditions)
            or a list of conditions to check for the policies
        :param additional_realms: A list of realms that should be additionally checked besides the user realm
            combination
        :param container_serial: The container serial from the request if available
        :param request_data: The request data as dictionary
        :param user_agent: The user agent of the request
        :return: a list of policy dictionaries
        """
        if user_object is not None:
            # if a user_object is passed, we check, if it differs from potentially passed user, resolver, realm:
            if ((user and user.lower().strip() not in {user_object.login.lower().strip(),
                                                       user_object.used_login.lower().strip()})
                    or (resolver and resolver.lower() != user_object.resolver.lower())
                    or (realm and realm.lower() != user_object.realm)):
                tb_str = ''.join(traceback.format_stack())
                log.warning(
                    f"Cannot pass user_object as well as user, resolver, realm in policy {(name, scope, action)}. "
                    f"{user_object} - {user}@{realm} in resolver {resolver}")
                log.warning(f"Possible programming error: {tb_str!s}")
                raise ParameterError(f"Cannot pass user_object ({user_object}) as well as user ({user}), "
                                     f"resolver ({resolver}), realm ({realm}) in policy {(name, scope, action)}")
            user = user_object.login
            realm = user_object.realm
            resolver = user_object.resolver
        # An owner that can not be looked up has a resolver, but no login name
        unknown_login = user_object is not None and bool(user_object.resolver) and not user_object.login

        log.debug("Trying to match policy for action \"{!s}\". Policies: {!s}".format(
            action, [p.get("name") for p in self.policies]))
        reduced_policies = self.list_policies(name=name, scope=scope, realm=realm, active=active,
                                              resolver=resolver, user=user, client=client, action=action,
                                              adminrealm=adminrealm, adminuser=adminuser, pinode=pinode,
                                              sort_by_priority=sort_by_priority, additional_realms=additional_realms,
                                              user_agent=user_agent, unknown_login=unknown_login)

        # filter policy for time. If no time is set or if a time is set, and
        # it matches the time_range, then we add this policy
        policies_match_time = []
        for policy in reduced_policies:
            if policy.get("time"):
                try:
                    if check_time_in_range(policy.get("time"), time):
                        policies_match_time.append(policy)
                except (ValueError, ParameterError):
                    log.error("Wrong time range format: <dow>-<dow>:<hh:mm>-<hh:mm>")
                    log.debug(f"{traceback.format_exc()}")
            else:
                policies_match_time.append(policy)
        reduced_policies = policies_match_time
        log.debug("Policies after matching time={!s}: {!s}".format(
            time, [p.get('name') for p in reduced_policies]))

        # filter policies by the policy conditions
        if extended_condition_check != ConditionCheck.DO_NOT_CHECK_AT_ALL:
            try:
                reduced_policies = self.filter_policies_by_conditions(reduced_policies, user_object, request_headers,
                                                                      serial, extended_condition_check,
                                                                      container_serial, request_data)
            except PolicyError:
                # Add the information on which actions triggered the error to the logs
                log.error(f"Error checking extended conditions for action '{action}'.")
                raise
            log.debug("Policies after matching extended conditions: {!s}".format(
                [p.get('name') for p in reduced_policies]))

        if audit_data is not None:
            audit_policies = set(audit_data.get("policies", []))
            for p in reduced_policies:
                audit_policies.add(p.get("name"))
            audit_data["policies"] = list(audit_policies)

        return reduced_policies

    @staticmethod
    def get_policy_condition_from_tuple(condition_tuple: tuple, policy_name: str,
                                        pass_if_inactive: bool = False) -> PolicyConditionClass:
        """
        Converts the condition tuple into a PolicyConditionClass object.

        :param condition_tuple: A tuple of 5 or 6 values (section, key, comparator, value, active, handle_missing_data)
        :param policy_name: The name of the policy (used for the error message)
        :param pass_if_inactive: If True, no error is raised for invalid parameters if the condition is inactive
        :return: A PolicyConditionClass object
        """
        # Check if the condition tuple contains the correct number of values
        if len(condition_tuple) not in [5, 6]:
            raise ParameterError(
                f"Condition of policy '{policy_name}' has {len(condition_tuple)} values, but should have 5 or 6.")

        # Set handle_missing data if available
        handle_missing_data = None
        if len(condition_tuple) == 6:
            handle_missing_data = condition_tuple[5]

        # Get condition and evaluate the tuple parameters
        try:
            condition = PolicyConditionClass(section=condition_tuple[0], key=condition_tuple[1],
                                             comparator=condition_tuple[2],
                                             value=condition_tuple[3], active=condition_tuple[4],
                                             handle_missing_data=handle_missing_data, pass_if_inactive=pass_if_inactive)
        except ParameterError as e:
            raise ParameterError(f"Invalid condition of policy '{policy_name}': {e}")
        return condition

    def filter_policies_by_conditions(self, policies: list[dict], user_object: User | None = None,
                                      request_headers: EnvironHeaders | None = None, serial: str | None = None,
                                      extended_condition_check: None | int | list[str] = None,
                                      container_serial: str | None = None,
                                      request_data: dict | None = None) -> list[dict]:
        """
        Evaluates for each policy condition if it matches the actual request (user / token / request headers) and
        returns a list of all matching policies.
        Raises a PolicyError if any condition misconfiguration (unknown comparator or section) occurs and depending on
        the condition definition also if some required data is missing.

        :param policies: a list of policy dictionaries
        :param user_object: a User object, or None if there is no current user
        :param request_headers: The HTTP headers
        :param serial: The serial of a token or None if not contained in the request data
        :param extended_condition_check: One of CONDITION_CHECK (1 - not check, list of sections to check,
            None - check all).
        :param container_serial: The serial of a container or None if not contained in the request data
        :param request_data: The request data as dictionary, if available
        :return: a list of matching policy dictionaries
        """
        reduced_policies = []
        # If we have several token specific conditions, we only create the db_token (query token DB) once.
        for policy in policies:
            include_policy = True
            policy_name = policy.get("name")
            for condition_tuple in policy['conditions']:
                # raise a PolicyError if the condition is not valid
                try:
                    condition = self.get_policy_condition_from_tuple(condition_tuple, policy_name,
                                                                     pass_if_inactive=True)
                except ParameterError as e:
                    raise PolicyError(e.message)

                if (extended_condition_check is ConditionCheck.CHECK_AND_HANDLE_MISSING_DATA
                        or condition.section in extended_condition_check):
                    # We check conditions, either if we are supposed to check everything or if
                    # the section is contained in the extended condition check
                    include_policy = condition.match(policy_name, user_object, serial, request_headers,
                                                     container_serial, request_data)

                    if not include_policy:
                        # condition does not match request, no need to check the remaining conditions
                        break

            if include_policy:
                reduced_policies.append(policy)
        return reduced_policies

    @staticmethod
    def check_for_conflicts(policies, action):
        """
        Given a (not necessarily sorted) list of policy dictionaries and an action name,
        check that there are no action value conflicts.

        This raises a PolicyError if there are multiple policies with the highest
        priority which define different values for **action**.

        Otherwise, the function just returns nothing.

        :param policies: list of dictionaries
        :param action: string
        """
        if len(policies) > 1:
            prioritized_policy = min(policies, key=itemgetter("priority"))
            prioritized_action = prioritized_policy["action"][action]
            highest_priority = prioritized_policy["priority"]
            for other_policy in policies:
                if (other_policy["priority"] == highest_priority
                        and other_policy["action"][action] != prioritized_action):
                    raise PolicyError(f"Contradicting {action!s} policies.")

    @staticmethod
    def extract_action_values(policies, action, unique=False, allow_white_space_in_action=False):
        """
        Given an action, extract all values the given policies specify for that action.

        :param policies: a list of policy dictionaries
        :type policies: list
        :param action: a policy action
        :type action: action
        :param unique: if True, only consider the policy with the highest priority
                       and check for policy conflicts (in this case, raise a PolicyError).
        :type unique: bool
        :param allow_white_space_in_action: Some policies like emailtext
            would allow entering text with whitespaces. These whitespaces
            must not be used to separate action values!
        :return: a dictionary mapping action values to lists of matching policies.
        """
        policy_values = {}
        # If unique = True, only consider the policies with the highest priority
        if policies and unique:
            highest_priority = policies[0]['priority']
            policies = [p for p in policies if p['priority'] == highest_priority]
        for pol in policies:
            action_dict = pol.get("action", {})
            action_value = action_dict.get(action, "")
            policy_name = pol.get("name")
            """
            We must distinguish actions like:
                tokentype=totp hotp motp,
            where the string represents a list divided by spaces, and
                smstext='your otp is <otp>'
            where the spaces are part of the string.
            """
            # By saving the policynames in a dict with the values being the key,
            # we achieve unique policy_values.
            # Save the policynames in a list
            if action_value.startswith("'") and action_value.endswith("'"):
                action_key = action_dict.get(action)[1:-1]
                policy_values.setdefault(action_key, []).append(policy_name)
            elif allow_white_space_in_action:
                action_key = action_dict.get(action)
                policy_values.setdefault(action_key, []).append(policy_name)
            else:
                for action_key in action_dict.get(action, "").split():
                    policy_values.setdefault(action_key, []).append(policy_name)

        # Check if the policies with the highest priority agree on the action values
        if unique and len(policy_values) > 1:
            names = [p['name'] for p in policies]
            raise PolicyError(f"There are policies with conflicting actions: {names!r}")
        return policy_values

    @log_with(log)
    def get_action_values(self, action: str, scope: str = SCOPE.AUTHZ, realm: str | None = None,
                          resolver: str | None = None, user: str | None = None, client: str | None = None,
                          unique: bool = False, allow_white_space_in_action: bool = False,
                          adminrealm: str | None = None, adminuser: str | None = None,
                          user_object: User | None = None, audit_data=None, user_agent: str | None = None):
        """
        Get the defined action values for a certain actions.

        Calling the function with parameters like::

            scope: authorization
            action: tokentype

        would return a dictionary of ``{tokentype: policyname}``.

        A call with the parameters::

            scope: authorization
            action: serial

        would return a dictionary of ``{serial: policyname}``

        All parameters not described below are covered in the documentation of ``match_policies``.

        :param unique: if set, the function will only consider the policy with the
            highest priority and check for policy conflicts.
        :param allow_white_space_in_action: Some policies like emailtext
            would allow entering text with whitespaces. These whitespaces
            must not be used to separate action values!
        :type allow_white_space_in_action: bool
        :param audit_data: This is a dictionary, that can take audit_data in the g object.
            If set, this dictionary will be filled with the list of triggered policynames in the
            key "policies". This can be useful for policies like ACTION.OTPPIN - where it is clear, that the
            found policy will be used. It could make less sense with an action like ACTION.LASTAUTH - where
            the value of the action needs to be evaluated in a more special case.
        :param user_agent: The user agent of the request
        :rtype: dict
        """
        policies = self.match_policies(scope=scope, adminrealm=adminrealm, adminuser=adminuser, action=action,
                                       active=True, realm=realm, resolver=resolver, user=user, user_object=user_object,
                                       client=client, sort_by_priority=True, user_agent=user_agent)
        policy_values = self.extract_action_values(policies, action,
                                                   unique=unique,
                                                   allow_white_space_in_action=allow_white_space_in_action)

        if audit_data is not None:
            audit_policies = set(audit_data.get("policies", []))
            for action_value, policy_names in policy_values.items():
                for p_name in policy_names:
                    audit_policies.add(p_name)
            audit_data["policies"] = list(audit_policies)

        return policy_values

    @log_with(log)
    def ui_get_main_menus(self, logged_in_user: dict, client: str | None = None,
                          user_agent: str | None = None) -> list:
        """
        Get the list of allowed main menus derived from the policies for the
        given user - admin or normal user.
        It fetches all policies for this user and compiles a list of allowed
        menus to display or hide in the UI.

        :param logged_in_user: The logged in user, a dictionary with keys
            "username", "realm" and "role".
        :param client: The IP address of the client
        :param user_agent: The user agent of the request
        :return: A list of MENUs to be displayed
        """
        role = logged_in_user.get("role")
        user_rights = self.ui_get_rights(role,
                                         logged_in_user.get("realm"),
                                         logged_in_user.get("username"),
                                         client,
                                         user_agent)
        main_menus = []
        action_menus = get_policy_action_menus(role)
        for r in user_rights:
            main_menus.extend(action_menus.get(r, ()))

        main_menus = list(set(main_menus))
        return main_menus

    @log_with(log)
    def ui_get_rights(self, scope: str, realm: str, username: str, client: str | None = None,
                      user_agent: str | None = None):
        """
        Get the rights derived from the policies for the given realm and user.
        Works for admins and normal users.
        It fetches all policies for this user and compiles a maximum list of
        allowed rights, that can be used to hide certain UI elements.
        Without active policies in the scope, the bool actions of the scope are returned except the actions with
        "permissive": False (see get_rights_without_policies).

        :param scope: Can be SCOPE.ADMIN or SCOPE.USER
        :param realm: Is either user users realm or the adminrealm
        :param username: The loginname of the user
        :param client: The HTTP client IP
        :param user_agent: The user agent of the request
        :return: A list of actions
        """
        rights = set()
        if scope == SCOPE.ADMIN:
            # If the logged-in user is an admin, we match for username/adminrealm only
            admin_user = username
            admin_realm = realm
            user_object = None
            # During login of the admin there is no token, no tokeninfo and no user info available.
            # Also, the http header is only passed down to the policy Match-class, but not in the get_rights method.
            # Thus, we can not check any extended conditions for admins at this point.
            extended_condition_check = ConditionCheck.DO_NOT_CHECK_AT_ALL
        elif scope == SCOPE.USER:
            admin_user = None
            admin_realm = None
            # If the logged-in user is a user, we pass a user object to allow matching for userinfo attributes
            user_object = User(username, realm)
            # During login of the admin there is no token and no tokeninfo available.
            # Also, the http header is only passed down to the policy Match-class, but not in the get_rights method.
            # Thus, we can only check the extended condition "userinfo" for users at this point.
            extended_condition_check = ConditionCheck.ONLY_CHECK_USERINFO
        else:
            raise PolicyError(f"Unknown scope: {scope}")
        pols = self.match_policies(scope=scope,
                                   user_object=user_object,
                                   adminrealm=admin_realm,
                                   adminuser=admin_user,
                                   active=True,
                                   client=client,
                                   extended_condition_check=extended_condition_check,
                                   user_agent=user_agent)
        for pol in pols:
            for action, action_value in pol.get("action").items():
                if action_value:
                    rights.add(action)
                    # if the action has an actual non-boolean value, return it
                    if isinstance(action_value, str):
                        rights.add(f"{action}={action_value}")
        # check if we have policies at all:
        pols = self.list_policies(scope=scope, active=True)
        if not pols:
            # We do not have any policies in this scope, so we return the bool actions of the scope except the
            # actions with "permissive": False (see get_rights_without_policies).
            log.debug('No policies defined, so we set the bool actions as rights, except "permissive": False.')
            rights = get_rights_without_policies(scope)
        rights = list(rights)
        log.debug(f"returning the admin rights: {rights!s}")
        return rights

    @log_with(log)
    def ui_get_enroll_tokentypes(self, client: str, logged_in_user: dict, user_agent: str | None = None):
        """
        Return a dictionary of the allowed tokentypes for the logged in user.
        This used for the token enrollment UI.

        It looks like this:

           {"hotp": "HOTP: event based One Time Passwords",
            "totp": "TOTP: time based One Time Passwords",
            "spass": "SPass: Simple Pass token. Static passwords",
            "motp": "mOTP: classical mobile One Time Passwords",
            "sshkey": "SSH Public Key: The public SSH key",
            "yubikey": "Yubikey AES mode: One Time Passwords with Yubikey",
            "remote": "Remote Token: Forward authentication request to another server",
            "yubico": "Yubikey Cloud mode: Forward authentication request to YubiCloud",
            "radius": "RADIUS: Forward authentication request to a RADIUS server",
            "email": "EMail: Send a One Time Password to the users email address",
            "sms": "SMS: Send a One Time Password to the users mobile phone",
            "certificate": "Certificate: Enroll an x509 Certificate Token."}

        :param client: Client IP address
        :type client: basestring
        :param logged_in_user: The Dict of the logged in user
        :type logged_in_user: dict
        :param user_agent: The user agent of the request
        :return: list of token types, the user may enroll
        """
        enroll_types = {}
        # In this case we do not distinguish the userobject as for whom an administrator would enroll a token
        # We simply want to know which tokentypes a user or an admin in generally allowed to enroll. This is
        # why we pass an empty params.
        (role, username, userrealm, adminuser, adminrealm) = determine_logged_in_userparams(logged_in_user, {})
        user_object = None
        if username and userrealm:
            # We need a user_object to do user-attribute specific policy matching
            user_object = User(username, userrealm)
        # check, if we have a policy definition at all.
        pols = self.list_policies(scope=role, active=True)
        tokenclasses = get_token_classes()
        enrollable_token_types = get_enrollable_token_types()
        for tokenclass in tokenclasses:
            # Check if the tokenclass is ui enrollable for "user" or "admin"
            if role in tokenclass.get_class_info("ui_enroll") and tokenclass.get_class_type() in enrollable_token_types:
                enroll_types[tokenclass.get_class_type()] = tokenclass.get_class_info("description")

        if role == SCOPE.ADMIN:
            extended_condition_check = ConditionCheck.DO_NOT_CHECK_AT_ALL
        else:
            extended_condition_check = ConditionCheck.ONLY_CHECK_USERINFO
        if pols:
            # Admin policies or user policies are set, so we need to
            # test, which tokens are allowed to be enrolled for this user
            filtered_enroll_types = {}
            for tokentype in enroll_types.keys():
                # determine, if there is an enrollment policy for this very type
                typepols = self.match_policies(scope=role, client=client,
                                               user=username,
                                               realm=userrealm,
                                               user_object=user_object,
                                               active=True,
                                               action="enroll" + tokentype.upper(),
                                               adminrealm=adminrealm,
                                               adminuser=adminuser,
                                               extended_condition_check=extended_condition_check,
                                               user_agent=user_agent)
                if typepols:
                    # If there is no policy allowing the enrollment of this
                    # tokentype, it is deleted.
                    filtered_enroll_types[tokentype] = enroll_types[tokentype]
            enroll_types = filtered_enroll_types

        return enroll_types


# --------------------------------------------------------------------------
#
#  NEW STUFF
#
#


def set_policy_conditions(conditions: list[PolicyConditionClass], policy: Policy):
    """
    This function writes the policy conditions to the database. Old conditions are removed.
    It does not commit the database session as we assume that the calling function is also doing some database
    operations and will do a single final commit.
    It raises a ParameterError if the conditions are not valid.

    :param conditions: A list of policy conditions
    :param policy: The policy to which the conditions belong
    """
    policy.conditions = []
    for condition in conditions:
        db_condition = PolicyCondition(section=condition.section, Key=condition.key, comparator=condition.comparator,
                                       Value=condition.value, active=condition.active,
                                       handle_missing_data=condition.handle_missing_data.value)
        policy.conditions.append(db_condition)


def remove_wildcards_and_negations(value_list: list[str]) -> list[str]:
    """
    Removes leading negation characters ("!" or "-") from the strings in a list. Removes wildcard ("*") and empty
    strings from the list.

    :param value_list: A list of values to be processed
    :return: A list of values without leading negation characters and wildcards
    """
    raw_values = []
    for value in value_list:
        if value == "*" or value == "":
            # Wildcard is allowed
            continue
        elif value[0] in ("!", "-"):
            # remove leading negation characters
            value = value[1:]
        raw_values.append(value)
    return raw_values


def _action_definitions_for_scope(scope: str) -> dict:
    """Return the definitions of the actions of the given scope (static + dynamic), keyed by the action name."""
    from .token import get_dynamic_policy_definitions
    return get_static_policy_definitions(scope) | get_dynamic_policy_definitions(scope)


def _allowed_actions_for_scope(scope: str) -> set:
    """Return the set of action names defined for the given scope (static + dynamic)."""
    return set(_action_definitions_for_scope(scope))


def _bool_actions_for_scope(scope: str) -> set:
    """Return the names of the boolean actions of the given scope."""
    return {name for name, definition in _action_definitions_for_scope(scope).items()
            if definition.get("type") == "bool"}


def _bool_action_value(value) -> bool | None:
    """
    What the value of a boolean action means: True for an empty value or a value is_true accepts, False for False, 0,
    "0" and "false" in any case, None for any other value, like "hotp".
    """
    if isinstance(value, str):
        value = value.strip()
        if value.lower() in ("false", "0"):
            return False
        return True if value == "" or is_true(value) else None
    if value is None or is_true(value):
        return True
    return False if value is False or value == 0 else None


def negate_disabled_bool_actions(scope: str, action: str | dict) -> str | dict:
    """
    Turn a boolean action with a false value (like ``policywrite=False``) into the excluded action ``-policywrite``.
    The policy matching only checks whether an action is set, so a disabled boolean action is stored as its exclusion.
    A boolean action with an empty value is stored without the value, any other value stays as it is.

    :param scope: The scope of the policy
    :param action: The policy actions as a dict or comma separated string
    :return: The policy actions in the same form
    """
    bool_actions = _bool_actions_for_scope(scope)

    def stored_key(key, value):
        # The key a boolean action is stored with, or None if it keeps its value
        if value is None or (isinstance(value, str) and not value.strip()):
            return key
        if _bool_action_value(value) is False:
            return f"-{key}"
        return None

    if isinstance(action, dict):
        negated_action = {}
        for key, value in action.items():
            new_key = stored_key(key, value) if key in bool_actions else None
            if new_key:
                negated_action[new_key] = True
            else:
                negated_action[key] = value
        return negated_action

    # Only replace the changed actions, so that the other actions are stored exactly as given
    parts = []
    for part in re.split(r'(?<!\\),', action):
        key_value = part.strip().split("=", 1)
        if len(key_value) == 2 and key_value[0] in bool_actions:
            new_key = stored_key(*key_value)
            if new_key:
                # Keep the space after the separating comma
                part = part[:len(part) - len(part.lstrip())] + new_key
        parts.append(part)
    return ",".join(parts)


def validate_actions(scope: str, action: str | dict) -> bool:
    """
    Check if the given actions are valid for the given scope.

    :param scope: The scope of the policy
    :param action: The policy actions
    :return: True if all actions are valid, raises a Parameter Error otherwise
    """
    allowed_actions = _allowed_actions_for_scope(scope)
    if isinstance(action, dict):
        actions = dict(action)
    elif isinstance(action, str):
        actions = parse_action_string(action)
    else:
        raise ParameterError(f"Invalid actions type {type(action)}. Must be a string or a dictionary.")
    action_keys = list(actions.keys())

    raw_actions = remove_wildcards_and_negations(action_keys)
    invalid_actions = sorted(set(raw_actions) - allowed_actions)

    if len(invalid_actions) > 0:
        log.error(f"The following actions are not valid for scope '{scope}': {invalid_actions}")
        raise ParameterError(f"Invalid actions for scope '{scope}': {invalid_actions}!")

    # Evaluate the action values
    for action_key, action_value in actions.items():
        evaluator = EVALUATOR_FUNCTIONS.get(action_key)
        if evaluator:
            try:
                evaluator(action_value)
            except ParameterError as e:
                raise ParameterError(f"Invalid value for action '{action_key}': {e.message}")

    return True


def filter_invalid_actions(scope: str, action: str | dict) -> tuple[dict, list]:
    """
    Remove the actions that are not valid for the given scope.

    This is used to import a policy that was exported from a different
    privacyIDEA version which still contained actions (e.g. of a removed token
    type) that are no longer available.

    :param scope: The scope of the policy
    :param action: The policy actions as a dict or comma separated string
    :return: A tuple ``(cleaned_actions, dropped_actions)`` where
        ``cleaned_actions`` is a dict of the actions that are valid for the
        scope and ``dropped_actions`` is the list of action keys that were
        removed because they are not valid for the scope.
    """
    allowed_actions = _allowed_actions_for_scope(scope)

    if isinstance(action, dict):
        actions = dict(action)
    elif isinstance(action, str):
        actions = parse_action_string(action)
    else:
        return {}, []

    cleaned = {}
    dropped = []
    for action_key, action_value in actions.items():
        # check the action key without its wildcard/negation prefix
        raw = remove_wildcards_and_negations([action_key])
        if raw and raw[0] not in allowed_actions:
            dropped.append(action_key)
        else:
            cleaned[action_key] = action_value
    return cleaned, dropped


def validate_values(values: str | list | None, allowed_values: list, name: str) -> bool:
    """
    Checks if all values are contained in the 'allowed_values' list.

    :param values: Values to be evaluated whether they are defined. Either passed as list of strings or as a comma
        separated list as single string
    :param allowed_values: A list of allowed values
    :param name: The name of the parameter used for an error message
    :return: True if all values are valid, raise a ParameterError otherwise
    """
    if values is not None:
        if isinstance(values, str):
            values = values.replace(" ", "").split(",")
        elif not isinstance(values, list):
            raise ParameterError(f"Invalid {name} type '{type(values)}'!")
        values = remove_wildcards_and_negations(values)
        undefined_values = sorted(set(values) - set(allowed_values))
        if undefined_values:
            raise ParameterError(f"Undefined {name}: {undefined_values}!")
    return True


def _split_values(values: str | list | None, name: str) -> list[str]:
    """
    Splits the values into a list of stripped, non-empty strings. Each entry of a list is also split at the commas,
    as the stored value is split at the commas when the policy is read.

    :param values: Either a list of strings or a comma separated list as single string
    :param name: The name of the parameter used for an error message
    :return: A list of the values
    """
    if values is None:
        return []
    if isinstance(values, str):
        values = [values]
    elif not isinstance(values, list):
        raise ParameterError(f"Invalid {name} type '{type(values)}'!")
    if any(value is not None and not isinstance(value, str) for value in values):
        raise ParameterError(f"Invalid {name}: all values must be strings!")
    return [part.strip() for value in values if value for part in value.split(",") if part.strip()]


def validate_user_agents(user_agents: str | list | None) -> list[str]:
    """
    Checks that each user agent is a plain user agent name like "privacyidea-cp". The policy match compares the
    name from the user agent of the request (see :func:`privacyidea.lib.utils.get_useragent_name`), so a version,
    a comment, a wildcard or a "!" would let the policy apply on no request. A leading "-" is part of the name, as
    in the request.

    :param user_agents: Either a list of strings or a comma separated list as single string
    :return: The user agents without empty entries, raise a ParameterError if one is invalid
    """
    agents = _split_values(user_agents, "User-Agents")
    invalid_agents = sorted(agent for agent in agents if not USER_AGENT_NAME_RE.fullmatch(agent))
    if invalid_agents:
        raise ParameterError(f"Invalid User-Agents: {invalid_agents}! A user agent must be a plain name that only "
                             f"contains letters, digits, '_' and '-', without a version or wildcards.")
    return agents


@log_with(log)
def rename_policy(name: str, new_name: str) -> int:
    """
    Rename a policy and invalidate the config object so that policies are reloaded.

    :param name: The name of the policy to be renamed
    :param new_name: The new name of the policy
    :return: The database ID of the renamed policy
    """
    check_policy_name(new_name)
    stmt = select(Policy).where(Policy.name == name)
    policy = db.session.scalars(stmt).first()
    if not policy:
        raise ParameterError(_("Policy does not exist:") + f" {name}")
    # A probe for one row rather than SELECT EXISTS(...): Oracle has no boolean type and
    # rejects EXISTS in the select list (ORA-00936).
    new_name_stmt = select(Policy.id).where(Policy.name == new_name).limit(1)
    if db.session.scalar(new_name_stmt) is not None:
        raise ParameterError(_("Policy already exists:") + f" {new_name}")

    policy.name = new_name
    save_config_timestamp()
    db.session.commit()

    return policy.id


def get_policies(active: bool | None = None, name: str | None = None, scope: str | None = None,
                 action: str | None = None, realm: str | None = None, admin_realm: str | None = None,
                 admin_user: str | None = None, resolver: str | None = None, pi_node: str | None = None,
                 user: str | None = None, client: str | None = None, time: str | None = None,
                 priority: int | None = None, user_agent: str | None = None) -> list[dict]:
    """
    Get all policies from the database, optionally filtered by the given parameters.

    :param active: If the policy is active or not
    :param name: The name of the policy
    :param scope: The scope of the policy
    :param action: A scope specific action or a comma separated list of actions
    :param realm: A realm, for which this policy is valid
    :param admin_realm: The name of the realm of administrators
    :param admin_user: A comma separated list of administrator user names
    :param resolver: A resolver, for which this policy is valid
    :param pi_node: A privacyIDEA node or a list of privacyIDEA node names
    :param user: A username or a list of usernames
    :param client: A client for which this policy is valid
    :param time: A time frame when the policy is valid, e.g. "Mon-Fri: 8-16"
    :param priority: The priority of the policy
    :param user_agent: A list of user agents for which this policy is valid
    :return: A list of all policies as dictionaries
    """
    policies = []
    stmt = select(Policy)

    # Filter for all attributes that are strings
    filter_options = {"name": name, "scope": scope, "action": action, "realm": realm, "adminrealm": admin_realm,
                      "adminuser": admin_user, "resolver": resolver, "pinode": pi_node, "user": user,
                      "client": client, "time": time, "user_agents": user_agent}

    for attribute, value in filter_options.items():
        if value is not None:
            column = getattr(Policy, attribute)
            if "*" in value:
                stmt = stmt.filter(column.ilike(convert_wildcard_to_sql_like(value), escape=SQL_LIKE_ESCAPE))
            elif isinstance(column.type, Text):
                # Policy.action is a CLOB on Oracle, and a CLOB cannot be compared with
                # "=" there (ORA-00932). LIKE works on every dialect, and escaping the
                # wildcards keeps the comparison exact.
                stmt = stmt.filter(column.like(escape_sql_like(value), escape=SQL_LIKE_ESCAPE))
            else:
                stmt = stmt.filter(column == value)

    # Other data types
    if active is not None:
        # ``== active`` rather than ``.is_(active)``: Oracle has no boolean type and
        # "IS 1" is not valid SQL there (ORA-00908).
        stmt = stmt.filter(Policy.active == active)

    if priority is not None:
        stmt = stmt.filter(Policy.priority == priority)

    # Get policies as dict
    policies_db = db.session.scalars(stmt).unique().all()
    for policy in policies_db:
        policies.append(policy.get())

    return policies


@log_with(log)
def set_policy(name: str | None = None, scope: str | None = None, action: str | list | None = None,
               realm: str | list | None = None, resolver: str | list | None = None,
               user: str | list | None = None, time: str | None = None, client: str | None = None,
               active: bool | None = None, adminrealm: str | list | None = None, adminuser: str | list | None = None,
               priority: int | str | None = None, check_all_resolvers: bool | None = None,
               conditions: list | None = None, pinode: str | list | None = None,
               description: str | None = None, user_case_insensitive: bool | None = None,
               user_agents: str | list[str] | None = None) -> int:
    """
    Function to set a policy.

    If the policy with this name already exists, it updates the policy. Parameters that are None keep their
    stored value.
    It expects a dict of with the following keys:

    :param name: The name of the policy
    :param scope: The scope of the policy. Something like "admin" or "authentication"
    :param action: A scope specific action or a comma separated list of actions
    :param realm: A realm, for which this policy is valid
    :param resolver: A resolver, for which this policy is valid
    :param user: A username or a list of usernames
    :param time: N/A    if type()
    :param client: A client IP with optionally a subnet like 172.16.0.0/16
    :param active: If the policy is active or not
    :type active: bool
    :param adminrealm: The name of the realm of administrators
    :type adminrealm: str
    :param adminuser: A comma separated list of administrators
    :type adminuser: str
    :param priority: the priority of the policy (smaller values having higher priority)
    :type priority: int
    :param check_all_resolvers: If all the resolvers of a user should be
        checked with this policy
    :type check_all_resolvers: bool
    :param user_case_insensitive: The username should be case-insensitive.
    :type user_case_insensitive: bool
    :param conditions: A list of 5- or 6-tuples (section, key, comparator, value, active, handle_missing_data) of
        policy conditions
    :param pinode: A privacyIDEA node or a list of privacyIDEA nodes.
    :param description: A description for the policy
    :type description: str
    :param user_agents: A list of user agents for which this policy is valid.
    :return: The database ID of the policy
    """
    # TODO: Create update_policy function and restrict set_policy to only create new policies
    # validate name
    if name and " " in name:
        raise ParameterError("Policy name must not contain white spaces!")

    # validate scope
    if scope and scope not in SCOPE.get_all_scopes():
        log.error(f"Invalid scope '{scope}' in policy '{name}'. Valid scopes are: {SCOPE.get_all_scopes()}")
        raise ParameterError(f"Invalid scope '{scope}' in policy '{name}'!")

    # validate priority
    if isinstance(priority, str):
        priority = int(priority)
    if priority is not None and priority <= 0:
        raise ParameterError("Priority must be at least 1")

    # check for valid realms
    valid_realms = list(get_realms().keys())
    validate_values(realm, valid_realms, "User-Realms")

    # check for valid resolvers
    valid_resolvers = list(get_resolver_list().keys())
    validate_values(resolver, valid_resolvers, "Resolvers")

    # check for valid nodes
    if pinode is not None:
        nodes = _split_values(pinode, "privacyIDEA Nodes")
        valid_nodes = [node["name"] for node in get_privacyidea_nodes()]
        # The node match compares the node names exactly, so a wildcard or a negation would apply on no node
        unsupported_nodes = [node for node in nodes if "*" in node or node[0] in ("!", "-")]
        if unsupported_nodes:
            raise ParameterError(f"Wildcards and negations are not supported for privacyIDEA Nodes: "
                                 f"{unsupported_nodes}! Select the nodes on which the policy applies.")
        validate_values(nodes, valid_nodes, "privacyIDEA Nodes")
        # Store the cleaned values, which also drops empty entries and None from a list
        pinode = ", ".join(nodes)

    # check for valid user agents. The user agent match compares the name of the user agent of the request.
    if user_agents is not None:
        # Store the cleaned values, which also drops empty entries and None from a list
        user_agents = ", ".join(validate_user_agents(user_agents))

    # check for valid time
    if time is not None and len(time) > 0:
        try:
            check_time_in_range(time)
        except (ValueError, ParameterError):
            raise ParameterError(f"Invalid time format '{time}'!")

    if active is not None:
        active = is_true(active)
    if check_all_resolvers is not None:
        check_all_resolvers = is_true(check_all_resolvers)
    if user_case_insensitive is not None:
        user_case_insensitive = is_true(user_case_insensitive)

    if isinstance(action, list):
        action = ", ".join(action)
    if isinstance(realm, list):
        realm = ", ".join(realm)
    if isinstance(adminrealm, list):
        adminrealm = ", ".join(adminrealm)
    if isinstance(user, list):
        user = ", ".join(user)
    if isinstance(adminuser, list):
        adminuser = ", ".join(adminuser)
    if isinstance(resolver, list):
        resolver = ", ".join(resolver)
    if isinstance(client, list):
        client = ", ".join(client)
    if client is not None:
        try:
            check_ip_in_policy("127.0.0.1", [c.strip() for c in client.split(",")])
        except AddrFormatError:
            raise PrivacyIDEAError(_("Invalid client definition!"), id=302)
    # Evaluate condition parameter and convert tuple into PolicyConditionClass object
    conditions_data = []
    if conditions is not None:
        for condition_tuple in conditions:
            condition = PolicyClass.get_policy_condition_from_tuple(condition_tuple, name)
            conditions_data.append(condition)
    stmt = select(Policy).where(Policy.name == name)
    policy = db.session.scalars(stmt).first()

    # validate action values
    if action is not None:
        if scope is not None:
            action_scope = scope
        elif policy:
            action_scope = policy.scope
        else:
            raise ParameterError("Scope is required to set action values!")
        validate_actions(action_scope, action)
        action = negate_disabled_bool_actions(action_scope, action)
    if isinstance(action, dict):
        action_list = []
        for k, v in action.items():
            if v is not True:
                # value key
                action_list.append(f"{k!s}={v!s}")
            else:
                # simple boolean value
                action_list.append(k)
        action = ", ".join(action_list)

    if policy:
        # The policy already exist, we need to update
        if action is not None:
            policy.action = action
        if scope is not None:
            policy.scope = scope
        if realm is not None:
            policy.realm = realm
        if adminrealm is not None:
            policy.adminrealm = adminrealm
        if resolver is not None:
            policy.resolver = resolver
        if user is not None:
            policy.user = user
        if adminuser is not None:
            policy.adminuser = adminuser
        if client is not None:
            policy.client = client
        if time is not None:
            policy.time = time
        if priority is not None:
            policy.priority = priority
        if pinode is not None:
            policy.pinode = pinode
        if user_agents is not None:
            policy.user_agents = user_agents
        if active is not None:
            policy.active = active
        if check_all_resolvers is not None:
            policy.check_all_resolvers = check_all_resolvers
        if user_case_insensitive is not None:
            policy.user_case_insensitive = user_case_insensitive
        if conditions is not None:
            # only update the conditions if there are any
            set_policy_conditions(conditions_data, policy)
        ret = policy.id
    else:
        # Create a new policy
        policy = Policy(name, action=action, scope=scope, realm=realm, user=user, time=time, client=client,
                        active=active, resolver=resolver, adminrealm=adminrealm, adminuser=adminuser,
                        priority=priority, check_all_resolvers=check_all_resolvers, pinode=pinode,
                        user_case_insensitive=user_case_insensitive, user_agents=user_agents)
        db.session.add(policy)
        db.session.flush()
        ret = policy.id
        # Since we create a new policy we always set the conditions, even if the list is empty
        set_policy_conditions(conditions_data, policy)

    description_stmt = select(PolicyDescription).where(PolicyDescription.object_id == ret,
                                                       PolicyDescription.object_type == "policy")
    description_db = db.session.scalars(description_stmt).first()
    if description_db:
        if description is not None:
            description_db.description = description
    elif description:
        new_description = PolicyDescription(object_id=ret, object_type="policy", description=description)
        db.session.add(new_description)
    save_config_timestamp()
    db.session.commit()
    return ret


@log_with(log)
def enable_policy(name, enable=True):
    """
    Enable or disable the policy with the given name.

    :param name: Name of the policy
    :type name: str
    :param enable: Set to True to enable the policy
    :type enable: bool
    :return: ID of the policy
    :rtype: int
    """
    stmt = select(Policy).where(Policy.name == name)
    policy = db.session.scalars(stmt).first()
    if not policy:
        raise ResourceNotFoundError(f"The policy with name '{name!s}' does not exist")

    # Update the policy
    policy.active = enable
    save_config_timestamp()
    db.session.commit()
    return policy.id


@log_with(log)
def delete_policy(name):
    """
    Function to delete one named policy.
    Raise ResourceNotFoundError if there is no such policy.

    :param name: the name of the policy to be deleted
    :return: the ID of the deleted policy
    :rtype: int
    """
    return fetch_one_resource(Policy, name=name).delete()


@log_with(log)
def delete_policies(names):
    """
    Delete multiple policies. ResourceNotFoundErrors are suppressed.

    :param names: the names of the policies to be deleted
    :return: the IDs of the deleted policies
    :rtype: list[int]
    """
    ids = []
    for name in names:
        try:
            policy = fetch_one_resource(Policy, name=name)
            db.session.delete(policy)
            ids.append(policy.id)
        except ResourceNotFoundError:
            log.warning(f"Policy with name '{name}' does not exist and therefore can not be deleted.")
            pass
    save_config_timestamp()
    db.session.commit()
    return ids


@log_with(log)
def delete_all_policies():
    stmt = select(Policy)
    policies = db.session.scalars(stmt).unique().all()
    for p in policies:
        db.session.delete(p)
    save_config_timestamp()
    db.session.commit()


@log_with(log)
def export_policies(policies):
    """
    This function takes a policy list and creates an export file from it

    :param policies: a policy definition
    :type policies: list of policy dictionaries
    :return: the contents of the file
    :rtype: string
    """
    file_contents = ""
    if policies:
        for policy in policies:
            file_contents += "[{!s}]\n".format(policy.get("name"))
            for key, value in policy.items():
                file_contents += f"{key!s} = {_quote_policy_file_value(str(value), policy.get('name'), key)}\n"
            file_contents += "\n"

    return file_contents


def _quote_policy_file_value(value: str, policy_name: str, key: str) -> str:
    """
    Puts a value of the policy file in triple quotes if it contains a "#" or a line break. Without the quotes,
    ConfigObj reads a "#" as the start of a comment and cuts the value there, and a line break ends the value.
    Other values are written as they are, as in the files of older versions.

    :param value: The value as it is written to the file
    :param policy_name: The name of the policy, used for a log message
    :param key: The key of the value, used for a log message
    :return: The value for the policy file
    """
    if "#" not in value and "\n" not in value:
        return value
    for quote in ('"""', "'''"):
        if quote not in value:
            return f"{quote}{value}{quote}"
    log.warning(f"The value of '{key}' in the policy '{policy_name}' contains both kinds of triple quotes and can "
                f"not be quoted. The import of the policy file will fail for this policy.")
    return value


@log_with(log)
def import_policies(file_contents):
    """
    This function imports policies from a file.

    The file has a ``config_object`` format, i.e. the text file has a header::

        [<policy_name>]
        key = value

    and key value pairs.

    Each policy is imported on its own. If a policy can not be imported, the other policies are still imported.

    :param file_contents: The contents of the file
    :type file_contents: basestring
    :return: number of imported policies
    :rtype: int
    :raises ParameterError: if at least one policy could not be imported. The message names the failed and the
        imported policies.
    """
    # The values are Python literals like "['realm1', 'realm2']" for ast.literal_eval. Without list_values=False,
    # ConfigObj splits a value with a comma into a list and fails on these literals. A value with a "#" or a line
    # break is in triple quotes (see export_policies), which ConfigObj removes.
    policies = ConfigObj(file_contents.split('\n'), encoding="UTF-8", list_values=False)

    def import_policy_entry(policy_name: str, policy: dict) -> int:
        return set_policy(name=policy_name,
                          action=ast.literal_eval(policy.get("action")),
                          scope=policy.get("scope"),
                          realm=ast.literal_eval(policy.get("realm", "[]")),
                          user=ast.literal_eval(policy.get("user", "[]")),
                          resolver=ast.literal_eval(policy.get("resolver", "[]")),
                          client=ast.literal_eval(policy.get("client", "[]")),
                          pinode=ast.literal_eval(policy.get("pinode", "[]")),
                          time=policy.get("time", ""),
                          priority=policy.get("priority", "1"),
                          user_agents=ast.literal_eval(policy.get("user_agents", "[]")))

    # ParameterError keeps the HTTP status 400 of POST /policy/import for a policy that can not be imported
    imported_policies = import_entries(policies.items(), import_policy_entry, "policies",
                                       error_class=ParameterError)
    return len(imported_policies)


@log_with(log)
def get_static_policy_definitions(scope=None):
    """
    These are the static hard coded policy definitions.
    They can be enhanced by token based policy definitions, that can be found
    in lib.token.get_dynamic_policy_definitions.

    :param scope: Optional the scope of the policies
    :type scope: basestring
    :return: allowed scopes with allowed actions, the type of action and a
        description.
    :rtype: dict
    """
    from privacyidea.lib.tokenrolloutstate import RolloutState
    from .container import get_container_token_types, get_all_templates_with_type, get_templates_by_query
    resolvers = list(get_resolver_list())
    realms = list(get_realms())
    smtpconfigs = [server.config.identifier for server in get_smtpservers()]
    radiusconfigs = [radius.config.identifier for radius in
                     get_radiusservers()]
    radiusconfigs.insert(0, "userstore")
    # "type": allowed values str, bool, int
    # "desc": description of this action
    # "value": list of allowed values of this action, works with int and str. A
    #          dropdown box will be displayed
    # "group": ment to be used for grouping actions for better finding
    # "mainmenu": list of enabled Menus. If this action is set, this menu
    #                 is visible in the WebUI
    # "permissive": False marks a bool action that restricts something, like <type>_force_server_generate.
    #               It is not a right when the scope has no active policies. Default is True. An action with
    #               a value is never a right without active policies, so it does not need this key.

    pol = {
        SCOPE.REGISTER: {
            PolicyAction.RESOLVER: {'type': 'str',
                                    'value': resolvers,
                                    'desc': _('Define in which resolver the user '
                                              'should be registered.')},
            PolicyAction.REALM: {'type': 'str',
                                 'value': realms,
                                 'desc': _('Define in which realm the user should '
                                           'be registered.')},
            PolicyAction.EMAILCONFIG: {'type': 'str',
                                       'value': smtpconfigs,
                                       'desc': _('The SMTP server configuration, '
                                                 'that should be used to send the '
                                                 'registration email.')},
            PolicyAction.REQUIREDEMAIL: {'type': 'str',
                                         'desc': _('Only users with this email '
                                                   'address are allowed to '
                                                   'register. This is a regular '
                                                   'expression.')},
            PolicyAction.REGISTERBODY: {'type': 'text',
                                        'desc': _("The body of the registration "
                                                  "email. Use '{regkey}' as tag "
                                                  "for the registration key.")},
            PolicyAction.HIDE_SPECIFIC_ERROR_MESSAGE: {'type': 'bool',
                                                       'desc': _('Enable to return an unspecific '
                                                                 'error message for failed '
                                                                 'registrations.')}
        },
        SCOPE.ADMIN: {
            PolicyAction.ENABLE: {'type': 'bool',
                                  'desc': _('Admin is allowed to enable tokens.'),
                                  'mainmenu': [MAIN_MENU.TOKENS],
                                  'group': GROUP.TOKEN},
            PolicyAction.DISABLE: {'type': 'bool',
                                   'desc': _('Admin is allowed to disable tokens.'),
                                   'mainmenu': [MAIN_MENU.TOKENS],
                                   'group': GROUP.TOKEN},
            PolicyAction.SET: {'type': 'bool',
                               'desc': _(
                                   'Admin is allowed to set token properties.'),
                               'mainmenu': [MAIN_MENU.TOKENS],
                               'group': GROUP.TOKEN},
            PolicyAction.SETDESCRIPTION: {'type': 'bool',
                                          'desc': _('The admin is allowed to set the token description.'),
                                          'mainmenu': [MAIN_MENU.TOKENS],
                                          'group': GROUP.TOKEN},
            PolicyAction.SETPIN: {'type': 'bool',
                                  'desc': _(
                                      'Admin is allowed to set the OTP PIN of '
                                      'tokens.'),
                                  'mainmenu': [MAIN_MENU.TOKENS],
                                  'group': GROUP.TOKEN},
            PolicyAction.SETRANDOMPIN: {'type': 'bool',
                                        'desc': _('Admin is allowed to set a random OTP PIN of tokens.'),
                                        'mainmenu': [MAIN_MENU.TOKENS],
                                        'group': GROUP.TOKEN},
            PolicyAction.SETTOKENINFO: {'type': 'bool',
                                        'desc': _('Admin is allowed to manually set and delete token info.'),
                                        'mainmenu': [MAIN_MENU.TOKENS],
                                        'group': GROUP.TOKEN},
            PolicyAction.TOKENROLLOVER: {'type': 'bool',
                                         'desc': _('Admin is allowed to roll over a token that is already '
                                                   'enrolled, which gives it a new secret. Enrolling a new token '
                                                   'only needs the enrollment action of its token type.'),
                                         'mainmenu': [MAIN_MENU.TOKENS],
                                         'group': GROUP.TOKEN},
            PolicyAction.ENROLLPIN: {'type': 'bool',
                                     "desc": _("Admin is allowed to set the OTP "
                                               "PIN during enrollment."),
                                     'mainmenu': [MAIN_MENU.TOKENS],
                                     'group': GROUP.ENROLLMENT},
            PolicyAction.RESYNC: {'type': 'bool',
                                  'desc': _('Admin is allowed to resync tokens.'),
                                  'mainmenu': [MAIN_MENU.TOKENS],
                                  'group': GROUP.TOKEN},
            PolicyAction.RESET: {'type': 'bool',
                                 'desc': _(
                                     'Admin is allowed to reset the Failcounter of '
                                     'a token.'),
                                 'mainmenu': [MAIN_MENU.TOKENS],
                                 'group': GROUP.TOKEN},
            PolicyAction.REVOKE: {'type': 'bool',
                                  'desc': _("Admin is allowed to revoke a token"),
                                  'mainmenu': [MAIN_MENU.TOKENS],
                                  'group': GROUP.TOKEN},
            PolicyAction.ASSIGN: {'type': 'bool',
                                  'desc': _(
                                      'Admin is allowed to assign a token to a '
                                      'user.'),
                                  'mainmenu': [MAIN_MENU.TOKENS, MAIN_MENU.USERS],
                                  'group': GROUP.TOKEN},
            PolicyAction.UNASSIGN: {'type': 'bool',
                                    'desc': _(
                                        'Admin is allowed to remove the token from '
                                        'a user, i.e. unassign a token.'),
                                    'mainmenu': [MAIN_MENU.TOKENS],
                                    'group': GROUP.TOKEN},
            PolicyAction.IMPORT: {'type': 'bool',
                                  'desc': _(
                                      'Admin is allowed to import token files.'),
                                  'mainmenu': [MAIN_MENU.TOKENS],
                                  'group': GROUP.SYSTEM},
            PolicyAction.DELETE: {'type': 'bool',
                                  'desc': _(
                                      'Admin is allowed to remove tokens from the '
                                      'database.'),
                                  'mainmenu': [MAIN_MENU.TOKENS],
                                  'group': GROUP.TOKEN},
            PolicyAction.USERLIST: {'type': 'bool',
                                    'desc': _(
                                        'Admin is allowed to view the list of the '
                                        'users.'),
                                    'mainmenu': [MAIN_MENU.USERS],
                                    'group': GROUP.GENERAL},
            PolicyAction.GET_USER_INTERNAL_ATTRIBUTES: {
                'type': 'bool',
                'desc': _('Admin is allowed to read the privacyIDEA-internal '
                          'attributes of a user (e.g. fido2_user_id).'),
                'mainmenu': [MAIN_MENU.USERS],
                'group': GROUP.USER},
            PolicyAction.MACHINELIST: {'type': 'bool',
                                       'desc': _('The Admin is allowed to list '
                                                 'the machines.'),
                                       'mainmenu': [MAIN_MENU.MACHINES],
                                       'group': GROUP.MACHINE},
            PolicyAction.MACHINETOKENS: {'type': 'bool',
                                         'desc': _('The Admin is allowed to attach '
                                                   'and detach tokens to '
                                                   'machines.'),
                                         'mainmenu': [MAIN_MENU.TOKENS,
                                                      MAIN_MENU.MACHINES],
                                         'group': GROUP.MACHINE},
            PolicyAction.AUTHITEMS: {'type': 'bool',
                                     'desc': _('The Admin is allowed to fetch '
                                               'authentication items of tokens '
                                               'assigned to machines.'),
                                     'group': GROUP.GENERAL},
            PolicyAction.TOKENREALMS: {'type': 'bool',
                                       'desc': _('Admin is allowed to manage the '
                                                 'realms of a token.'),
                                       'mainmenu': [MAIN_MENU.TOKENS],
                                       'group': GROUP.TOKEN},
            PolicyAction.TOKENLIST: {'type': 'bool',
                                     'desc': _('Admin is allowed to list tokens.'),
                                     'mainmenu': [MAIN_MENU.TOKENS],
                                     'group': GROUP.TOKEN},
            PolicyAction.GETSERIAL: {'type': 'bool',
                                     'desc': _('Admin is allowed to retrieve a serial'
                                               ' for a given OTP value.'),
                                     'mainmenu': [MAIN_MENU.TOKENS],
                                     "group": GROUP.TOOLS},
            PolicyAction.SSHKEY_READ: {'type': 'bool',
                                       'desc': _('Admin is allowed to read the public SSH key '
                                                 'of an SSH key token.'),
                                       'mainmenu': [MAIN_MENU.TOKENS],
                                       'group': GROUP.TOKEN},
            PolicyAction.GETRANDOM: {'type': 'bool',
                                     'desc': _('Admin is allowed to retrieve '
                                               'random keys from privacyIDEA.'),
                                     'group': GROUP.TOOLS},
            PolicyAction.COPYTOKENPIN: {'type': 'bool',
                                        'desc': _(
                                            'Admin is allowed to copy the PIN of '
                                            'one token to another token.'),
                                        "group": GROUP.TOOLS},
            PolicyAction.COPYTOKENUSER: {'type': 'bool',
                                         'desc': _(
                                             'Admin is allowed to copy the assigned '
                                             'user to another token, i.e. assign a user to '
                                             'another token.'),
                                         "group": GROUP.TOOLS},
            PolicyAction.LOSTTOKEN: {'type': 'bool',
                                     'desc': _('Admin is allowed to trigger the '
                                               'lost token workflow.'),
                                     'mainmenu': [MAIN_MENU.TOKENS],
                                     'group': GROUP.TOOLS},

            PolicyAction.SYSTEMWRITE: {'type': 'bool',
                                       "desc": _("Admin is allowed to write and "
                                                 "modify the system configuration."),
                                       "group": GROUP.SYSTEM,
                                       'mainmenu': [MAIN_MENU.CONFIG]},
            PolicyAction.SYSTEMDELETE: {'type': 'bool',
                                        "desc": _("Admin is allowed to delete "
                                                  "keys in the system "
                                                  "configuration."),
                                        "group": GROUP.SYSTEM,
                                        'mainmenu': [MAIN_MENU.CONFIG]},
            PolicyAction.SYSTEMREAD: {'type': 'bool',
                                      "desc": _("Admin is allowed to read "
                                                "basic system configuration."),
                                      "group": GROUP.SYSTEM,
                                      'mainmenu': [MAIN_MENU.CONFIG]},
            PolicyAction.CONFIGDOCUMENTATION: {'type': 'bool',
                                               'desc': _('Admin is allowed to '
                                                         'export a documentation '
                                                         'of the complete '
                                                         'configuration including '
                                                         'resolvers and realm.'),
                                               'group': GROUP.SYSTEM,
                                               'mainmenu': [MAIN_MENU.CONFIG]},
            PolicyAction.POLICYWRITE: {'type': 'bool',
                                       "desc": _("Admin is allowed to write and "
                                                 "modify the policies."),
                                       "group": GROUP.SYSTEM,
                                       'mainmenu': [MAIN_MENU.CONFIG]},
            PolicyAction.POLICYDELETE: {'type': 'bool',
                                        "desc": _("Admin is allowed to delete "
                                                  "policies."),
                                        "group": GROUP.SYSTEM,
                                        'mainmenu': [MAIN_MENU.CONFIG]},
            PolicyAction.POLICYREAD: {'type': 'bool',
                                      'desc': _("Admin is allowed to read policies."),
                                      'group': GROUP.SYSTEM,
                                      'mainmenu': [MAIN_MENU.CONFIG]},
            PolicyAction.RESOLVERWRITE: {'type': 'bool',
                                         "desc": _("Admin is allowed to write and "
                                                   "modify the "
                                                   "resolver and realm "
                                                   "configuration."),
                                         "group": GROUP.SYSTEM,
                                         'mainmenu': [MAIN_MENU.CONFIG]},
            PolicyAction.RESOLVERDELETE: {'type': 'bool',
                                          "desc": _("Admin is allowed to delete "
                                                    "resolvers and realms."),
                                          "group": GROUP.SYSTEM,
                                          'mainmenu': [MAIN_MENU.CONFIG]},
            PolicyAction.RESOLVERREAD: {'type': 'bool',
                                        'desc': _("Admin is allowed to read resolvers."),
                                        'group': GROUP.SYSTEM,
                                        '   mainmenu': [MAIN_MENU.CONFIG]},
            PolicyAction.CACONNECTORWRITE: {'type': 'bool',
                                            "desc": _("Admin is allowed to create new"
                                                      " CA Connector definitions "
                                                      "and modify existing ones."),
                                            "group": GROUP.SYSTEM,
                                            'mainmenu': [MAIN_MENU.CONFIG]},
            PolicyAction.CACONNECTORDELETE: {'type': 'bool',
                                             "desc": _("Admin is allowed to delete "
                                                       "CA Connector definitions."),
                                             "group": GROUP.SYSTEM,
                                             'mainmenu': [MAIN_MENU.CONFIG]},
            PolicyAction.CACONNECTORREAD: {'type': 'bool',
                                           "desc": _("Admin is allowed to read CA Connector "
                                                     "definitions."),
                                           "group": GROUP.SYSTEM,
                                           'mainmenu': [MAIN_MENU.CONFIG]},
            PolicyAction.MACHINERESOLVERWRITE: {'type': 'bool',
                                                'desc': _("Admin is allowed to "
                                                          "write and modify the "
                                                          "machine resolvers."),
                                                'group': GROUP.SYSTEM,
                                                'mainmenu': [MAIN_MENU.CONFIG]},
            PolicyAction.MACHINERESOLVERDELETE: {'type': 'bool',
                                                 'desc': _("Admin is allowed to "
                                                           "delete "
                                                           "machine resolvers."),
                                                 'group': GROUP.SYSTEM,
                                                 'mainmenu': [MAIN_MENU.CONFIG]},
            PolicyAction.MACHINERESOLVERREAD: {'type': 'bool',
                                               'desc': _("Admin is allowed to "
                                                         "read "
                                                         "machine resolvers."),
                                               'group': GROUP.SYSTEM,
                                               'mainmenu': [MAIN_MENU.CONFIG]},
            PolicyAction.OTPPINMAXLEN: {'type': 'int',
                                        'value': list(range(0, 32)),
                                        "desc": _("Set the maximum allowed length "
                                                  "of the OTP PIN."),
                                        'group': GROUP.PIN},
            PolicyAction.OTPPINMINLEN: {'type': 'int',
                                        'value': list(range(0, 32)),
                                        "desc": _("Set the minimum required length "
                                                  "of the OTP PIN."),
                                        'group': GROUP.PIN},
            PolicyAction.OTPPINCONTENTS: {'type': 'str',
                                          "desc": _("Specify the required "
                                                    "contents of the OTP PIN. "
                                                    "(c)haracters, (n)umeric, "
                                                    "(s)pecial. Use modifiers +/- or a list "
                                                    "of allowed characters [1234567890]"),
                                          'group': GROUP.PIN},
            PolicyAction.OTPPINSETRANDOM: {
                'type': 'int',
                'value': list(range(1, 32)),
                'desc': _("The length of a random PIN set by the administrator."),
                'group': GROUP.PIN},
            PolicyAction.AUDIT: {'type': 'bool',
                                 "desc": _("Admin is allowed to view the Audit log."),
                                 "group": GROUP.SYSTEM,
                                 'mainmenu': [MAIN_MENU.AUDIT]},
            PolicyAction.AUTHENTICATION_LOG_READ: {'type': 'bool',
                                                   "desc": _("Admin is allowed to read the authentication log. If the "
                                                             "policy is scoped to realms, resolvers or users, the "
                                                             "admin only sees entries matching that scope."),
                                                   "group": GROUP.SYSTEM},
            PolicyAction.CONDITIONAL_ACCESS_POLICY_READ: {
                'type': 'bool',
                "desc": _("Admin is allowed to read the conditional-access policies."),
                "group": GROUP.SYSTEM},
            PolicyAction.CONDITIONAL_ACCESS_POLICY_WRITE: {
                'type': 'bool',
                "desc": _("Admin is allowed to create, edit and delete the conditional-access policies."),
                "group": GROUP.SYSTEM},
            PolicyAction.USER_LOCK_READ: {
                'type': 'bool',
                "desc": _("Admin is allowed to read the conditional-access user lock state: view a user's "
                          "lock and list the locked users."),
                "group": GROUP.SYSTEM},
            PolicyAction.USER_LOCK_RESET: {
                'type': 'bool',
                "desc": _("Admin is allowed to reset (unlock) a conditional-access user lock."),
                "group": GROUP.SYSTEM},
            PolicyAction.USER_LOCK_SET: {
                'type': 'bool',
                "desc": _("Admin is allowed to lock a user manually, independently of the conditional-access "
                          "policies."),
                "group": GROUP.SYSTEM},
            PolicyAction.BLOCKLIST_READ: {'type': 'bool',
                                          "desc": _("Admin is allowed to read the blocklist."),
                                          "group": GROUP.SYSTEM},
            PolicyAction.BLOCKLIST_RESET: {'type': 'bool',
                                           "desc": _("Admin is allowed to remove entries from the blocklist."),
                                           "group": GROUP.SYSTEM},
            PolicyAction.BLOCKLIST_SET: {'type': 'bool',
                                         "desc": _("Admin is allowed to add an IP address to the blocklist manually."),
                                         "group": GROUP.SYSTEM},
            PolicyAction.AUDIT_AGE: {'type': 'str',
                                     "desc": _("The admin will only see audit "
                                               "entries of the last 10d, 3m or 2y."),
                                     "group": GROUP.SYSTEM,
                                     'mainmenu': [MAIN_MENU.AUDIT]},
            PolicyAction.HIDE_AUDIT_COLUMNS: {'type': 'str',
                                              "desc": _("The admin will not see the specified columns "
                                                        "in the audit."),
                                              "group": GROUP.SYSTEM,
                                              'mainmenu': [MAIN_MENU.AUDIT]},
            PolicyAction.AUDIT_DOWNLOAD: {'type': 'bool',
                                          "desc": _("The admin is allowed to download the audit log entries "
                                                    "that their auditlog policies let them see."),
                                          "group": GROUP.SYSTEM,
                                          'mainmenu': [MAIN_MENU.AUDIT]},
            PolicyAction.ADDUSER: {'type': 'bool',
                                   "desc": _("Admin is allowed to add users in a "
                                             "userstore/UserIdResolver."),
                                   "group": GROUP.USER,
                                   'mainmenu': [MAIN_MENU.USERS]},
            PolicyAction.UPDATEUSER: {'type': 'bool',
                                      "desc": _("Admin is allowed to update the "
                                                "users data in a userstore."),
                                      "group": GROUP.USER,
                                      'mainmenu': [MAIN_MENU.USERS]},
            PolicyAction.DELETEUSER: {'type': 'bool',
                                      "desc": _("Admin is allowed to delete a user "
                                                "object in a userstore."),
                                      'mainmenu': [MAIN_MENU.USERS],
                                      'group': GROUP.USER},
            PolicyAction.SETHSM: {'type': 'bool',
                                  'desc': _("Admin is allowed to set the password "
                                            "of the HSM/Security Module."),
                                  'group': GROUP.SYSTEM},
            PolicyAction.GETCHALLENGES: {'type': 'bool',
                                         'desc': _("Admin is allowed to retrieve "
                                                   "the list of active "
                                                   "challenges."),
                                         'mainmenu': [MAIN_MENU.TOKENS],
                                         'group': GROUP.GENERAL},
            PolicyAction.CANCELCHALLENGE: {'type': 'bool',
                                           'desc': _("Admin is allowed to cancel "
                                                     "(delete) active challenges."),
                                           'mainmenu': [MAIN_MENU.TOKENS],
                                           'group': GROUP.GENERAL},
            PolicyAction.SMTPSERVERWRITE: {'type': 'bool',
                                           'desc': _("Admin is allowed to write new "
                                                     "SMTP server definitions."),
                                           'mainmenu': [MAIN_MENU.CONFIG],
                                           'group': GROUP.SYSTEM},
            PolicyAction.SMTPSERVERREAD: {'type': 'bool',
                                          'desc': _("Admin is allowed to read "
                                                    "SMTP server definitions."),
                                          'mainmenu': [MAIN_MENU.CONFIG],
                                          'group': GROUP.SYSTEM},
            PolicyAction.RADIUSSERVERWRITE: {'type': 'bool',
                                             'desc': _("Admin is allowed to write "
                                                       "new RADIUS server "
                                                       "definitions."),
                                             'mainmenu': [MAIN_MENU.CONFIG],
                                             'group': GROUP.SYSTEM},
            PolicyAction.RADIUSSERVERREAD: {'type': 'bool',
                                            'desc': _("Admin is allowed to read "
                                                      "RADIUS server definitions."),
                                            'mainmenu': [MAIN_MENU.CONFIG],
                                            'group': GROUP.SYSTEM},
            PolicyAction.PRIVACYIDEASERVERWRITE: {'type': 'bool',
                                                  'desc': _("Admin is allowed to "
                                                            "write remote "
                                                            "privacyIDEA server "
                                                            "definitions."),
                                                  'mainmenu': [MAIN_MENU.CONFIG],
                                                  'group': GROUP.SYSTEM},
            PolicyAction.PRIVACYIDEASERVERREAD: {'type': 'bool',
                                                 'desc': _("Admin is allowed to "
                                                           "read remote "
                                                           "privacyIDEA server "
                                                           "definitions."),
                                                 'mainmenu': [MAIN_MENU.CONFIG],
                                                 'group': GROUP.SYSTEM},
            PolicyAction.PERIODICTASKWRITE: {'type': 'bool',
                                             'desc': _("Admin is allowed to write "
                                                       "periodic task definitions."),
                                             'mainmenu': [MAIN_MENU.CONFIG],
                                             'group': GROUP.SYSTEM},
            PolicyAction.PERIODICTASKREAD: {'type': 'bool',
                                            'desc': _("Admin is allowed to read "
                                                      "periodic task definitions."),
                                            'mainmenu': [MAIN_MENU.CONFIG],
                                            'group': GROUP.SYSTEM},
            PolicyAction.STATISTICSREAD: {'type': 'bool',
                                          'desc': _("Admin is allowed to read statistics data."),
                                          'group': GROUP.SYSTEM},
            PolicyAction.STATISTICSDELETE: {'type': 'bool',
                                            'desc': _("Admin is allowed to delete statistics data."),
                                            'group': GROUP.SYSTEM},
            PolicyAction.EVENTHANDLINGWRITE: {'type': 'bool',
                                              'desc': _("Admin is allowed to write "
                                                        "and modify the event "
                                                        "handling configuration."),
                                              'mainmenu': [MAIN_MENU.CONFIG],
                                              'group': GROUP.SYSTEM},
            PolicyAction.EVENTHANDLINGREAD: {'type': 'bool',
                                             'desc': _("Admin is allowed to read event "
                                                       "handling configuration."),
                                             'mainmenu': [MAIN_MENU.CONFIG],
                                             'group': GROUP.SYSTEM},
            PolicyAction.SMSGATEWAYWRITE: {'type': 'bool',
                                           'desc': _("Admin is allowed to write "
                                                     "and modify SMS gateway "
                                                     "definitions."),
                                           'mainmenu': [MAIN_MENU.CONFIG],
                                           'group': GROUP.SYSTEM},
            PolicyAction.SMSGATEWAYREAD: {'type': 'bool',
                                          'desc': _("Admin is allowed to read "
                                                    "SMS gateway definitions."),
                                          'mainmenu': [MAIN_MENU.CONFIG],
                                          'group': GROUP.SYSTEM},
            PolicyAction.WEBHOOKWRITE: {'type': 'bool',
                                        'desc': _("Admin is allowed to write "
                                                  "and modify webhook "
                                                  "definitions. Note that a "
                                                  "webhook can point at any "
                                                  "URL the privacyIDEA server "
                                                  "can reach."),
                                        'mainmenu': [MAIN_MENU.CONFIG],
                                        'group': GROUP.SYSTEM},
            PolicyAction.WEBHOOKREAD: {'type': 'bool',
                                       'desc': _("Admin is allowed to read "
                                                 "webhook definitions."),
                                       'mainmenu': [MAIN_MENU.CONFIG],
                                       'group': GROUP.SYSTEM},
            PolicyAction.CLIENTTYPE: {'type': 'bool',
                                      'desc': _("Admin is allowed to get the list "
                                                "of authenticated clients and their "
                                                "types."),
                                      'mainmenu': [MAIN_MENU.COMPONENTS],
                                      'group': GROUP.SYSTEM},
            PolicyAction.MANAGESUBSCRIPTION: {
                'type': 'bool',
                'desc': _("Admin is allowed to add and delete component "
                          "subscriptions."),
                'mainmenu': [MAIN_MENU.COMPONENTS],
                'group': GROUP.SYSTEM},
            PolicyAction.TRIGGERCHALLENGE: {
                'type': 'bool',
                'desc': _("The Admin is allowed to trigger a challenge for "
                          "e.g. SMS OTP token."),
                'mainmenu': [],
                'group': GROUP.GENERAL},
            PolicyAction.SET_USER_ATTRIBUTES: {
                'type': TYPE.STRING,
                'desc': _("The Admin is allowed to set certain custom user "
                          "attributes. If the Admin should be allowed to set any "
                          "attribute, set this to '*:*'. For more details, check "
                          "the documentation."),
                'mainmenu': [],
                'group': GROUP.USER},
            PolicyAction.DELETE_USER_ATTRIBUTES: {
                'type': TYPE.STRING,
                'desc': _("The Admin is allowed to delete certain custom user "
                          "attributes. If the Admin should be allowed to delete any "
                          "attribute, set this to '*'. For more details, check "
                          "the documentation."),
                'mainmenu': [],
                'group': GROUP.USER},
            PolicyAction.HIDE_TOKENINFO: {
                'type': TYPE.STRING,
                'desc': _('A whitespace-separated list of tokeninfo fields '
                          'which are not displayed to the admin.'),
                'group': GROUP.TOKEN},
            PolicyAction.TOKENGROUP_LIST: {
                'type': 'bool',
                'desc': _("The Admin is allowed list the available tokengroups."),
                'mainmenu': [MAIN_MENU.CONFIG],
                'group': GROUP.TOKENGROUP},
            PolicyAction.TOKENGROUP_ADD: {
                'type': 'bool',
                'desc': _("The Admin is allowed to add a new tokengroup."),
                'mainmenu': [MAIN_MENU.CONFIG],
                'group': GROUP.TOKENGROUP},
            PolicyAction.TOKENGROUP_DELETE: {
                'type': 'bool',
                'desc': _("The Admin is allowed delete a tokengroup."),
                'mainmenu': [MAIN_MENU.CONFIG],
                'group': GROUP.TOKENGROUP},
            PolicyAction.SERVICEID_LIST: {
                'type': 'bool',
                'desc': _("The Admin is allowed list the available service ID definitions."),
                'mainmenu': [MAIN_MENU.CONFIG],
                'group': GROUP.SERVICEID},
            PolicyAction.SERVICEID_ADD: {
                'type': 'bool',
                'desc': _("The Admin is allowed to add a new service ID definition."),
                'mainmenu': [MAIN_MENU.CONFIG],
                'group': GROUP.SERVICEID},
            PolicyAction.SERVICEID_DELETE: {
                'type': 'bool',
                'desc': _("The Admin is allowed delete a service ID definition."),
                'mainmenu': [MAIN_MENU.CONFIG],
                'group': GROUP.SERVICEID},
            PolicyAction.API_CLIENT_LIST: {
                'type': 'bool',
                'desc': _("The Admin is allowed to list API clients."),
                'mainmenu': [MAIN_MENU.CONFIG],
                'group': GROUP.CLIENTS},
            PolicyAction.API_CLIENT_ADD: {
                'type': 'bool',
                'desc': _("The Admin is allowed to create API clients."),
                'mainmenu': [MAIN_MENU.CONFIG],
                'group': GROUP.CLIENTS},
            PolicyAction.API_CLIENT_EDIT: {
                'type': 'bool',
                'desc': _("The Admin is allowed to modify API clients (display name, status, config)."),
                'mainmenu': [MAIN_MENU.CONFIG],
                'group': GROUP.CLIENTS},
            PolicyAction.API_CLIENT_ROTATE: {
                'type': 'bool',
                'desc': _("The Admin is allowed to rotate the API key of a client."),
                'mainmenu': [MAIN_MENU.CONFIG],
                'group': GROUP.CLIENTS},
            PolicyAction.API_CLIENT_DELETE: {
                'type': 'bool',
                'desc': _("The Admin is allowed to delete API clients."),
                'mainmenu': [MAIN_MENU.CONFIG],
                'group': GROUP.CLIENTS},
            PolicyAction.REMEMBERED_DEVICE_LIST: {
                'type': 'bool',
                'desc': _("The Admin is allowed to list the remembered devices of API clients."),
                'mainmenu': [MAIN_MENU.CONFIG],
                'group': GROUP.CLIENTS},
            PolicyAction.REMEMBERED_DEVICE_REVOKE: {
                'type': 'bool',
                'desc': _("The Admin is allowed to revoke remembered devices (of a client, "
                          "or realm-wide / per user across all clients)."),
                'mainmenu': [MAIN_MENU.CONFIG],
                'group': GROUP.CLIENTS},
            PolicyAction.TOKENGROUPS: {
                'type': 'bool',
                'desc': _("The Admin is allowed to manage the tokengroups of a token."),
                'group': GROUP.TOKEN},
            # CONTAINER
            PolicyAction.CONTAINER_INFO: {'type': 'bool',
                                          'desc': _('Admin is allowed to edit the container info.'),
                                          'mainmenu': [MAIN_MENU.TOKENS],
                                          'group': GROUP.CONTAINER},
            PolicyAction.CONTAINER_STATE: {'type': 'bool',
                                           'desc': _('Admin is allowed to edit the container state.'),
                                           'mainmenu': [MAIN_MENU.TOKENS],
                                           'group': GROUP.CONTAINER},
            PolicyAction.CONTAINER_DESCRIPTION: {'type': 'bool',
                                                 'desc': _('Admin is allowed to edit the container description.'),
                                                 'mainmenu': [MAIN_MENU.TOKENS],
                                                 'group': GROUP.CONTAINER},
            PolicyAction.CONTAINER_CREATE: {'type': 'bool',
                                            'desc': _('Admin is allowed to create containers.'),
                                            'mainmenu': [MAIN_MENU.TOKENS],
                                            'group': GROUP.CONTAINER},
            PolicyAction.CONTAINER_DELETE: {'type': 'bool',
                                            'desc': _('Admin is allowed to delete containers.'),
                                            'mainmenu': [MAIN_MENU.TOKENS],
                                            'group': GROUP.CONTAINER},
            PolicyAction.CONTAINER_ADD_TOKEN: {'type': 'bool',
                                               'desc': _('Admin is allowed to add tokens to containers.'),
                                               'mainmenu': [MAIN_MENU.TOKENS],
                                               'group': GROUP.CONTAINER},
            PolicyAction.CONTAINER_REMOVE_TOKEN: {'type': 'bool',
                                                  'desc': _('Admin is allowed to remove tokens from containers.'),
                                                  'mainmenu': [MAIN_MENU.TOKENS],
                                                  'group': GROUP.CONTAINER},
            PolicyAction.CONTAINER_ASSIGN_USER: {'type': 'bool',
                                                 'desc': _('Admin is allowed to assign users to containers.'),
                                                 'mainmenu': [MAIN_MENU.TOKENS],
                                                 'group': GROUP.CONTAINER},
            PolicyAction.CONTAINER_UNASSIGN_USER: {'type': 'bool',
                                                   'desc': _('Admin is allowed to unassign users from containers.'),
                                                   'mainmenu': [MAIN_MENU.TOKENS],
                                                   'group': GROUP.CONTAINER},
            PolicyAction.CONTAINER_REALMS: {'type': 'bool',
                                            'desc': _('Admin is allowed to set the realm of containers.'),
                                            'mainmenu': [MAIN_MENU.TOKENS],
                                            'group': GROUP.CONTAINER},
            PolicyAction.CONTAINER_LIST: {'type': 'bool',
                                          'desc': _('Admin is allowed to list containers.'),
                                          'mainmenu': [MAIN_MENU.TOKENS],
                                          'group': GROUP.CONTAINER},
            PolicyAction.CONTAINER_REGISTER: {'type': 'bool',
                                              'desc': _('Admin is allowed to register containers.'),
                                              'mainmenu': [MAIN_MENU.TOKENS],
                                              'group': GROUP.CONTAINER},
            PolicyAction.CONTAINER_UNREGISTER: {'type': 'bool',
                                                'desc': _('Admin is allowed to unregister containers.'),
                                                'mainmenu': [MAIN_MENU.TOKENS],
                                                'group': GROUP.CONTAINER},
            PolicyAction.CONTAINER_ROLLOVER: {'type': 'bool',
                                              'desc': _('Admin is allowed to perform a container rollover including a '
                                                        'rollover of all contained tokens.'),
                                              'mainmenu': [MAIN_MENU.TOKENS],
                                              'group': GROUP.CONTAINER},
            PolicyAction.CONTAINER_TEMPLATE_CREATE: {'type': 'bool',
                                                     'desc': _(
                                                         'Admin is allowed to create and edit container templates.'),
                                                     'mainmenu': [MAIN_MENU.TOKENS],
                                                     'group': GROUP.CONTAINER},
            PolicyAction.CONTAINER_TEMPLATE_DELETE: {'type': 'bool',
                                                     'desc': _('Admin is allowed to delete templates.'),
                                                     'mainmenu': [MAIN_MENU.TOKENS],
                                                     'group': GROUP.CONTAINER},
            PolicyAction.CONTAINER_TEMPLATE_LIST: {'type': 'bool',
                                                   'desc': _(
                                                       'Admin is allowed to list templates and view their details.'),
                                                   'mainmenu': [MAIN_MENU.TOKENS],
                                                   'group': GROUP.CONTAINER},
            PolicyAction.HIDE_CONTAINER_INFO: {'type': TYPE.STRING,
                                               'desc': _(
                                                   'A whitespace-separated list of container info keys that shall '
                                                   'not be displayed to the admin.'),
                                               'group': GROUP.CONTAINER}
        },
        SCOPE.USER: {
            PolicyAction.ASSIGN: {
                'type': 'bool',
                'desc': _("The user is allowed to assign an existing token"
                          " that is not yet assigned"
                          " using the token serial number."),
                'mainmenu': [MAIN_MENU.TOKENS],
                'group': GROUP.TOKEN},
            PolicyAction.AUTHENTICATION_LOG_READ: {
                'type': 'bool',
                'desc': _("The user is allowed to read their own entries from the authentication log."),
                'group': GROUP.SYSTEM},
            PolicyAction.DISABLE: {'type': 'bool',
                                   'desc': _('The user is allowed to disable his own tokens.'),
                                   'mainmenu': [MAIN_MENU.TOKENS],
                                   'group': GROUP.TOKEN},
            PolicyAction.ENABLE: {'type': 'bool',
                                  'desc': _('The user is allowed to enable his own tokens.'),
                                  'mainmenu': [MAIN_MENU.TOKENS],
                                  'group': GROUP.TOKEN},
            PolicyAction.DELETE: {'type': 'bool',
                                  "desc": _('The user is allowed to delete his own tokens.'),
                                  'mainmenu': [MAIN_MENU.TOKENS],
                                  'group': GROUP.TOKEN},
            PolicyAction.TOKENROLLOVER: {'type': 'bool',
                                         'desc': _('The user is allowed to roll over one of his own tokens that '
                                                   'is already enrolled, which gives it a new secret. Enrolling '
                                                   'a new token only needs the enrollment action of its token '
                                                   'type.'),
                                         'mainmenu': [MAIN_MENU.TOKENS],
                                         'group': GROUP.TOKEN},
            PolicyAction.SSHKEY_READ: {'type': 'bool',
                                       'desc': _('The user is allowed to read the public SSH key '
                                                 'of his own SSH key token.'),
                                       'mainmenu': [MAIN_MENU.TOKENS],
                                       'group': GROUP.TOKEN},
            PolicyAction.SERVICEID_LIST: {'type': 'bool',
                                          'desc': _('The user is allowed to list the available service ID '
                                                    'definitions, which is required to enroll an application '
                                                    'specific password token.'),
                                          'mainmenu': [MAIN_MENU.TOKENS],
                                          'group': GROUP.TOKEN},
            PolicyAction.UNASSIGN: {'type': 'bool',
                                    'desc': _('The user is allowed to unassign his own tokens.'),
                                    'mainmenu': [MAIN_MENU.TOKENS],
                                    'group': GROUP.TOKEN},
            PolicyAction.RESYNC: {'type': 'bool',
                                  "desc": _('The user is allowed to resynchronize his tokens.'),
                                  'mainmenu': [MAIN_MENU.TOKENS],
                                  'group': GROUP.TOKEN},
            PolicyAction.REVOKE: {'type': 'bool',
                                  'desc': _('The user is allowed to revoke a token'),
                                  'mainmenu': [MAIN_MENU.TOKENS],
                                  'group': GROUP.TOKEN},
            PolicyAction.RESET: {'type': 'bool',
                                 'desc': _('The user is allowed to reset the failcounter of his tokens.'),
                                 'mainmenu': [MAIN_MENU.TOKENS],
                                 'group': GROUP.TOKEN},
            PolicyAction.SETPIN: {'type': 'bool',
                                  'desc': _('The user is allowed to set the OTP PIN of his tokens.'),
                                  'mainmenu': [MAIN_MENU.TOKENS],
                                  'group': GROUP.PIN},
            PolicyAction.SETRANDOMPIN: {'type': 'bool',
                                        'desc': _('The user is allowed to set a random OTP PIN of his tokens.'),
                                        'mainmenu': [MAIN_MENU.TOKENS],
                                        'group': GROUP.PIN},
            PolicyAction.OTPPINSETRANDOM: {'type': 'int',
                                           'value': list(range(1, 32)),
                                           'desc': _('The length of a random PIN set by the user.'),
                                           'group': GROUP.PIN},
            PolicyAction.SETDESCRIPTION: {'type': 'bool',
                                          'desc': _('The user is allowed to set the token description.'),
                                          'mainmenu': [MAIN_MENU.TOKENS],
                                          'group': GROUP.TOKEN},
            PolicyAction.ENROLLPIN: {'type': 'bool',
                                     'desc': _('The user is allowed to set the OTP PIN during enrollment.'),
                                     'group': GROUP.PIN},
            PolicyAction.OTPPINMAXLEN: {'type': 'int',
                                        'value': list(range(0, 32)),
                                        'desc': _('Set the maximum allowed length of the OTP PIN.'),
                                        'group': GROUP.PIN},
            PolicyAction.OTPPINMINLEN: {'type': 'int',
                                        'value': list(range(0, 32)),
                                        'desc': _('Set the minimum required length of the OTP PIN.'),
                                        'group': GROUP.PIN},
            PolicyAction.OTPPINCONTENTS: {'type': 'str',
                                          'desc': _(
                                              'Specify the required contents of the OTP PIN. (c)haracters, (n)umeric, '
                                              '(s)pecial. Use modifiers +/- or a list of allowed '
                                              'characters [1234567890]'),
                                          'group': GROUP.PIN},
            PolicyAction.AUDIT: {
                'type': 'bool',
                'desc': _('Allow the user to view his own token history.'),
                'mainmenu': [MAIN_MENU.AUDIT]},
            PolicyAction.AUDIT_AGE: {'type': 'str',
                                     'desc': _('The user will only see audit entries of the last 10d, 3m or 2y.'),
                                     'mainmenu': [MAIN_MENU.AUDIT]},
            PolicyAction.HIDE_AUDIT_COLUMNS: {'type': 'str',
                                              'desc': _('The user will not see the specified columns in the audit.'),
                                              'group': GROUP.SYSTEM,
                                              'mainmenu': [MAIN_MENU.AUDIT]},
            PolicyAction.USERLIST: {'type': 'bool',
                                    'desc': _('The user is allowed to view his own user information.'),
                                    'mainmenu': [MAIN_MENU.USERS]},
            PolicyAction.UPDATEUSER: {'type': 'bool',
                                      'desc': _('The user is allowed to update his own user information, like changing '
                                                'his password.'),
                                      'mainmenu': [MAIN_MENU.USERS]},
            PolicyAction.PASSWORDRESET: {'type': 'bool',
                                         'desc': _('The user is allowed to do a password reset in an '
                                                   'editable UserIdResolver.'),
                                         'mainmenu': []},
            PolicyAction.SET_USER_ATTRIBUTES: {
                'type': TYPE.STRING,
                'desc': _(
                    "The user is allowed to set certain custom user attributes. If the user should be allowed to set "
                    "any attribute, set this to '*:*'. Use '*' with CAUTION! For more details, check the "
                    "documentation."),
                'mainmenu': [],
                'group': GROUP.USER},
            PolicyAction.DELETE_USER_ATTRIBUTES: {
                'type': TYPE.STRING,
                'desc': _("The user is allowed to delete certain custom user "
                          "attributes. If the user should be allowed to delete any "
                          "attribute, set this to '*'. Use '*' with CAUTION! "
                          "For more details, check the documentation."),
                'mainmenu': [],
                'group': GROUP.USER},
            PolicyAction.HIDE_TOKENINFO: {
                'type': TYPE.STRING,
                'desc': _('A whitespace-separated list of tokeninfo fields '
                          'which are not displayed to the user.'),
                'group': GROUP.TOKEN
            },
            # CONTAINER
            PolicyAction.CONTAINER_STATE: {'type': 'bool',
                                           'desc': _('Users are allowed to edit the state of their own containers.'),
                                           'mainmenu': [MAIN_MENU.TOKENS],
                                           'group': GROUP.CONTAINER},
            PolicyAction.CONTAINER_DESCRIPTION: {'type': 'bool',
                                                 'desc': _('Users are allowed to edit the description of '
                                                           'their own containers.'),
                                                 'mainmenu': [MAIN_MENU.TOKENS],
                                                 'group': GROUP.CONTAINER},
            PolicyAction.CONTAINER_CREATE: {'type': 'bool',
                                            'desc': _('Users are allowed to create containers.'),
                                            'mainmenu': [MAIN_MENU.TOKENS],
                                            'group': GROUP.CONTAINER},
            PolicyAction.CONTAINER_DELETE: {'type': 'bool',
                                            'desc': _('Users are allowed to delete their own containers.'),
                                            'mainmenu': [MAIN_MENU.TOKENS],
                                            'group': GROUP.CONTAINER},
            PolicyAction.CONTAINER_ADD_TOKEN: {'type': 'bool',
                                               'desc': _('Users are allowed to add their own tokens to '
                                                         'their own containers.'),
                                               'mainmenu': [MAIN_MENU.TOKENS],
                                               'group': GROUP.CONTAINER},
            PolicyAction.CONTAINER_REMOVE_TOKEN: {'type': 'bool',
                                                  'desc': _(
                                                      'Users are allowed to remove their own tokens from their own '
                                                      'containers.'),
                                                  'mainmenu': [MAIN_MENU.TOKENS],
                                                  'group': GROUP.CONTAINER},
            PolicyAction.CONTAINER_ASSIGN_USER: {'type': 'bool',
                                                 'desc': _(
                                                     'Users are allowed to assign themselves to containers without an '
                                                     'owner.'),
                                                 'mainmenu': [MAIN_MENU.TOKENS],
                                                 'group': GROUP.CONTAINER},
            PolicyAction.CONTAINER_UNASSIGN_USER: {'type': 'bool',
                                                   'desc': _(
                                                       'Users are allowed to unassign themselves from containers.'),
                                                   'mainmenu': [MAIN_MENU.TOKENS],
                                                   'group': GROUP.CONTAINER},
            PolicyAction.CONTAINER_LIST: {'type': 'bool',
                                          'desc': _('Users are allowed to list their own containers.'),
                                          'mainmenu': [MAIN_MENU.TOKENS],
                                          'group': GROUP.CONTAINER},
            PolicyAction.CONTAINER_REGISTER: {'type': 'bool',
                                              'desc': _(
                                                  'Users are allowed to register their own containers.'),
                                              'mainmenu': [MAIN_MENU.TOKENS],
                                              'group': GROUP.CONTAINER},
            PolicyAction.CONTAINER_UNREGISTER: {'type': 'bool',
                                                'desc': _('Users are allowed to unregister containers.'),
                                                'mainmenu': [MAIN_MENU.TOKENS],
                                                'group': GROUP.CONTAINER},
            PolicyAction.CONTAINER_ROLLOVER: {'type': 'bool',
                                              'desc': _(
                                                  'Users are allowed to perform a container rollover of their own '
                                                  'containers. This includes a rollover of all contained tokens even '
                                                  'if the user is not the owner of a contained token.'),
                                              'mainmenu': [MAIN_MENU.TOKENS],
                                              'group': GROUP.CONTAINER},
            PolicyAction.CONTAINER_TEMPLATE_CREATE: {'type': 'bool',
                                                     'desc': _(
                                                         'Users are allowed to create and edit container templates.'),
                                                     'mainmenu': [MAIN_MENU.TOKENS],
                                                     'group': GROUP.CONTAINER},
            PolicyAction.CONTAINER_TEMPLATE_DELETE: {'type': 'bool',
                                                     'desc': _('Users are allowed to delete templates.'),
                                                     'mainmenu': [MAIN_MENU.TOKENS],
                                                     'group': GROUP.CONTAINER},
            PolicyAction.CONTAINER_TEMPLATE_LIST: {'type': 'bool',
                                                   'desc': _(
                                                       'Users are allowed to list templates and view their details.'),
                                                   'mainmenu': [MAIN_MENU.TOKENS],
                                                   'group': GROUP.CONTAINER},
            PolicyAction.HIDE_CONTAINER_INFO: {'type': TYPE.STRING,
                                               'desc': _(
                                                   'A whitespace-separated list of container info keys that shall '
                                                   'not be displayed to the users.'),
                                               'group': GROUP.CONTAINER}
        },
        SCOPE.ENROLL: {
            PolicyAction.MAXTOKENREALM: {
                'type': 'int',
                'desc': _('Limit the number of allowed tokens in a realm.'),
                'group': GROUP.TOKEN},
            PolicyAction.REQUIRE_DESCRIPTION: {
                'type': 'str',
                'desc': _('During the rollout process, this policy makes the '
                          'description required for all selected tokentypes.'),
                'group': GROUP.ENROLLMENT,
                'multiple': True,
                'value': get_token_types()},

            PolicyAction.MAXTOKENUSER: {
                'type': 'int',
                'desc': _('Limit the number of tokens a user may have '
                          'assigned.'),
                'group': GROUP.TOKEN},
            PolicyAction.MAXACTIVETOKENUSER: {
                'type': 'int',
                'desc': _('Limit the number of active tokens a user may have assigned.'),
                'group': GROUP.TOKEN},
            PolicyAction.OTPPINRANDOM: {
                'type': 'int',
                'value': list(range(1, 32)),
                "desc": _("Set a random OTP PIN with this length for a "
                          "token during the enrollment process."),
                'group': GROUP.PIN},
            PolicyAction.PINHANDLING: {
                'type': 'str',
                'desc': _('In case of a random OTP PIN use this python '
                          'module to process the PIN.'),
                'group': GROUP.PIN},
            PolicyAction.CHANGE_PIN_FIRST_USE: {
                'type': 'bool',
                'desc': _("If the administrator sets the OTP PIN during "
                          "enrollment or later, the user will have to change "
                          "the PIN during first use."),
                'group': GROUP.PIN
            },
            PolicyAction.CHANGE_PIN_EVERY: {
                'type': 'str',
                'desc': _("The user needs to change his PIN on a regular "
                          "basis. To change the PIN every 180 days, "
                          "enter '180d'."),
                'group': GROUP.PIN
            },
            PolicyAction.ENCRYPTPIN: {
                'type': 'bool',
                "desc": _("The OTP PIN can be hashed or encrypted. Hashing "
                          "the PIN is the default behaviour."),
                'group': GROUP.PIN},
            PolicyAction.TOKENLABEL: {
                'type': 'str',
                'desc': _("The label for a new enrolled Smartphone token. "
                          "Possible tags are <code>{user}</code>, <code>{realm}</code>, "
                          "<code>{serial}</code>, <code>{givenname}</code> and <code>{surname}</code>."),
                'group': GROUP.TOKEN},
            PolicyAction.TOKENISSUER: {
                'type': 'str',
                'desc': _("The issuer label for new enrolled Smartphone token."
                          "Possible tags are <code>{user}</code>, <code>{realm}</code>, "
                          "<code>{serial}</code>, <code>{givenname}</code> and <code>{surname}</code>."),
                'group': GROUP.TOKEN
            },
            PolicyAction.APPIMAGEURL: {
                'type': 'str',
                'desc': _("This is the URL to the token image for the privacyIDEA Authenticator "
                          "and some other apps like FreeOTP (supported file formats: PNG, JPG and GIF)."),
                'group': GROUP.TOKEN
            },
            PolicyAction.AUTOASSIGN: {
                'type': 'str',
                'value': [AUTOASSIGNVALUE.NONE, AUTOASSIGNVALUE.USERSTORE],
                'desc': _("Users can assign a token just by using the "
                          "unassigned token to authenticate."),
                'group': GROUP.TOKEN},
            PolicyAction.LOSTTOKENPWLEN: {
                'type': 'int',
                'value': list(range(1, 32)),
                'desc': _('The length of the password in case of '
                          'temporary token (lost token).')},
            PolicyAction.LOSTTOKENPWCONTENTS: {
                'type': 'str',
                'desc': _('The contents of the temporary password, '
                          'described by the characters C, c, n, s, 8.')},
            PolicyAction.LOSTTOKENVALID: {
                'type': 'int',
                'value': list(range(1, 61)),
                'desc': _('The length of the validity for the temporary '
                          'token (in days).')},
            PolicyAction.EMAILVALIDATION: {
                'type': 'str',
                'desc': _("Specify the email validator that should be used to validate "
                          "email addresses during enrollment."),
                'group': GROUP.TOKEN,
                'value': list(get_email_validators().keys())},
            PolicyAction.VERIFY_ENROLLMENT: {
                'type': 'str',
                'desc': _("Specify the list of token types, "
                          "that must be verified during enrollment."),
                'group': GROUP.TOKEN,
                'multiple': True,
                'value': [token_obj.get_class_type() for token_obj in get_token_classes() if
                          token_obj.can_verify_enrollment]
            }
        },
        SCOPE.AUTH: {
            PolicyAction.REMEMBER_DEVICE: {
                'type': 'bool',
                'desc': _("Allow an API client to obtain a persistent 'remember this device' "
                          "cookie on successful authentication. Requires the request to be made "
                          "by an identified API client (the X-API-Key header): without one, no "
                          "cookie is issued and the recognition endpoint returns 401.")},
            PolicyAction.REMEMBER_DEVICE_VALIDITY: {
                'type': 'str',
                'desc': _("How long a 'remember this device' cookie stays valid after it is issued, "
                          "like 30d, 8h or 90m. A number without a unit counts as days. The default "
                          "is 30d. Recognizing the device does not extend it. Scope it with a "
                          "realm/user condition to give different lifetimes, e.g. a shorter one for "
                          "admins than for users.")},
            PolicyAction.REMEMBER_DEVICE_IDLE_TIMEOUT: {
                'type': 'str',
                'desc': _("A remembered device that is not recognized for this long, like 7d or 4h, "
                          "is no longer recognized and needs a new login with the second factor. "
                          "Each recognition starts it again, but the device never stays longer than "
                          "its remember_device_validity. A number without a unit counts as days. If "
                          "unset, a device stays recognized until its remember_device_validity ends.")},
            PolicyAction.REMEMBER_DEVICE_MAX_DEVICES: {
                'type': 'int',
                'desc': _("Maximum number of remembered devices a single user may have per API "
                          "client. Once the user has this many live devices for the client, "
                          "further opt-ins on that client issue no new cookie (the existing "
                          "devices keep working). Unset or 0 means unlimited.")},
            PolicyAction.OTPPIN: {
                'type': 'str',
                'value': [ACTIONVALUE.TOKENPIN, ACTIONVALUE.USERSTORE,
                          ACTIONVALUE.NONE],
                'desc': _('Either use the Token PIN , use the Userstore '
                          'Password or use no fixed password '
                          'component.')},
            PolicyAction.CHALLENGERESPONSE: {
                'type': 'str',
                'desc': _('Specify the list of token types, '
                          'that must be used with challenge response.'),
                'multiple': True,
                'value': [token_obj.get_class_type() for token_obj in get_token_classes() if
                          "challenge" in token_obj.mode and len(token_obj.mode) > 1]
            },
            PolicyAction.CHALLENGETEXT: {
                'type': 'str',
                'desc': _('Use an alternative challenge text for telling the '
                          'user to enter an OTP value. You can also use '
                          'tags for automated replacement. Check out the '
                          'documentation for more details.') + " " + comma_escape_text
            },
            PolicyAction.CHALLENGETEXT_HEADER: {
                'type': 'str',
                'desc': _("If there are several different challenges, this text precedes the list"
                          " of the challenge texts.")
            },
            PolicyAction.CHALLENGETEXT_FOOTER: {
                'type': 'str',
                'desc': _("If there are several different challenges, this text follows the list"
                          " of the challenge texts.")
            },
            PolicyAction.CHANGE_PIN_VIA_VALIDATE: {
                'type': 'bool',
                'desc': _("If the PIN of a token is to be changed, this will allow the user to change the "
                          "PIN during a validate/check request via challenge / response."),
            },
            PolicyAction.DISABLED_TOKEN_TYPES: {
                'type': 'str',
                'desc': _('Specify the list of token types, '
                          'that can not be used for authentication.'),
                'multiple': True,
                'value': [token_obj.get_class_type() for token_obj in get_token_classes()]
            },
            PolicyAction.RESYNC_VIA_MULTICHALLENGE: {
                'type': 'bool',
                'desc': _("The autoresync of a token can be done via a challenge response message."
                          "You need to activate 'Automatic resync' in the general settings!"),
            },
            PolicyAction.ENROLL_VIA_MULTICHALLENGE: {
                'type': 'str',
                'desc': _("In case of a successful authentication the following token or container type is enrolled. "
                          "The maximum number of tokens for a user is checked."),
                'value': [t.upper() for t in get_multichallenge_enrollable_types()]
            },
            PolicyAction.ENROLL_VIA_MULTICHALLENGE_TEXT: {
                'type': 'str',
                'desc': _("Change the default text that is shown during enrolling a token.")
            },
            PolicyAction.ENROLL_VIA_MULTICHALLENGE_TEMPLATE: {
                'type': 'str',
                'desc': _(
                    "Select the template to use for the enrollment of a smartphone container via multichallenge."),
                'value': [template.get("name") for template in
                          get_templates_by_query(container_type="smartphone").get("templates")]
            },
            PolicyAction.ENROLL_VIA_MULTICHALLENGE_OPTIONAL: {
                'type': 'bool',
                'desc': _('If enabled, the user can choose to skip enrollment of the token during authentication. '
                          'If disabled, the user must enroll a token. This is also the default behavior.'),
            },
            PolicyAction.ENROLL_VIA_MULTICHALLENGE_PASSKEY_OFFLINE: {
                'type': 'bool',
                'desc': _('If enabled, a successful registration with the enroll_via_multichallenge action for '
                          'passkeys will directly mark the token for offline use and send the offline data.')
            },
            PolicyAction.PASSTHRU: {
                'type': 'str',
                'value': radiusconfigs,
                'desc': _('If set, the user in this realm will be '
                          'authenticated against the userstore or against the '
                          'given RADIUS config,'
                          ' if the user has no tokens assigned.')
            },
            PolicyAction.PASSTHRU_IGNORE_ROLLOUT_STATE: {
                'type': 'str',
                'multiple': True,
                'desc': _(
                    'Ignore tokens in the given rollout state. This will only work if the passthru policy is active.'),
                'value': RolloutState.all_states()
            },
            PolicyAction.PASSTHRU_ASSIGN: {
                'type': 'str',
                'desc': _('This allows to automatically assign a Token within privacyIDEA, if the '
                          'user was authenticated via passthru against a RADIUS server. The OTP value '
                          'is used to find the unassigned token in privacyIDEA. Enter the length of the OTP value '
                          'and where the PIN is set like 8:pin or pin:6.')
            },
            PolicyAction.PASSONNOTOKEN: {
                'type': 'bool',
                'desc': _('If the user has no token, the authentication '
                          'request for this user will always be true.')
            },
            PolicyAction.PASSONNOTOKEN_IGNORE_ROLLOUT_STATE: {
                'type': 'str',
                'multiple': True,
                'desc': _(
                    'Ignore tokens in the given rollout state. This will only work if passOnNoToken policy is active.'),
                'value': RolloutState.all_states()
            },
            PolicyAction.PASSONNOUSER: {
                'type': 'bool',
                'desc': _('If the user user does not exist, '
                          'the authentication request for this '
                          'non-existing user will always be true.')
            },
            PolicyAction.MANGLE: {
                'type': 'str',
                'desc': _('Can be used to modify the parameters pass, '
                          'user and realm in an authentication request. See '
                          'the documentation for an example.')
            },
            PolicyAction.SET_REALM: {
                'type': 'str',
                'value': realms,
                'desc': _('In authentication requests, sets or overwrites the realm parameter. It takes precedence '
                          'over the mangle and setrealm policies.')
            },
            PolicyAction.RESETALLTOKENS: {
                'type': 'bool',
                'desc': _('If a user authenticates successfully reset the '
                          'failcounter of all of his tokens.')
            },
            PolicyAction.INCREASE_FAILCOUNTER_ON_CHALLENGE: {
                'type': 'bool',
                'desc': _('Increase the failcounter for all the tokens, for which a challenge has been triggered.')
            },
            PolicyAction.AUTH_CACHE: {
                'type': 'str',
                'desc': _('Cache the password used for authentication and '
                          'allow authentication with the same credentials for a '
                          'certain amount of time. '
                          'Specify timeout like 4h or 4h/5m.')
            },
            PolicyAction.PREFERREDCLIENTMODE: {
                'type': 'str',
                'desc': _('You can set the client modes in the order that you prefer. '
                          'For example: "interactive webauthn poll". Accepted '
                          'values are: <code>interactive webauthn poll</code>')
            },
            PolicyAction.FORCE_CHALLENGE_RESPONSE: {
                'type': 'bool',
                'desc': _('When enabled, authentication attempts will be interpreted as either the PIN or '
                          'the answer to a challenge. PIN concatenated with OTP can not be used anymore! '
                          'Does only work when authenticating with a username.'),
            },
            PolicyAction.CLIENT_MODE_PER_USER: {
                'type': 'bool',
                'desc': _('Store the last used token type per user and application in the custom user attributes. '
                          'For the next authentication the last used token type is used to identify the preferred '
                          'client mode.'),
            },
            PolicyAction.HIDE_SPECIFIC_ERROR_MESSAGE: {
                'type': 'bool',
                'desc': _('Enable to return an unspecific error message for failed authentications.')
            }
        },
        SCOPE.AUTHZ: {
            PolicyAction.AUTHORIZED: {
                'type': 'str',
                'desc': _("Allow the user to authenticate (default). If set to '{0!s}', "
                          "the authentication of the user will be denied.").format(AUTHORIZED.DENY),
                'value': [AUTHORIZED.ALLOW, AUTHORIZED.DENY],
                'group': GROUP.MODIFYING_RESPONSE,
            },
            PolicyAction.APPLICATION_TOKENTYPE: {
                'type': 'bool',
                'desc': _("Allow the application to choose which token types should be used "
                          "for authentication. Application may set the parameter 'type' in "
                          "the request. Works with validate/check and "
                          "validate/triggerchallenge.")
            },
            PolicyAction.AUTHMAXSUCCESS: {
                'type': 'str',
                'desc': _("You can specify how many successful authentication "
                          "requests a user is allowed to do in a given time. "
                          "Specify like 1/5s, 2/10m, 10/1h - s, m, h being "
                          "second, minute and hour."),
                'group': GROUP.CONDITIONS,
            },
            PolicyAction.AUTHMAXFAIL: {
                'type': 'str',
                'desc': _("You can specify how many failed authentication "
                          "requests a user is allowed to do in a given time. "
                          "Specify like 1/5s, 2/10m, 10/1h - s, m, h being "
                          "second, minute and hour."),
                'group': GROUP.CONDITIONS,
            },
            PolicyAction.LASTAUTH: {
                'type': 'str',
                'desc': _("You can specify in which time frame the user needs "
                          "to authenticate again with this token. If the user "
                          "authenticates later, authentication will fail. "
                          "Specify like 30h, 7d or 1y."),
                'group': GROUP.CONDITIONS,
            },
            PolicyAction.TOKENTYPE: {
                'type': 'str',
                'desc': _('The user will only be authenticated with this '
                          'very tokentype.'),
                'group': GROUP.CONDITIONS,
            },

            PolicyAction.SERIAL: {
                'type': 'str',
                'desc': _('The user will only be authenticated if the serial '
                          'number of the token matches this regexp.'),
                'group': GROUP.CONDITIONS,
            },
            PolicyAction.TOKENINFO: {
                'type': 'str',
                'desc': _("The user will only be authenticated if the tokeninfo "
                          "field matches the regexp (key/&lt;regexp&gt;/)."),
                'group': GROUP.CONDITIONS,
            },
            PolicyAction.SETREALM: {
                'type': 'str',
                'value': realms,
                'desc': _('The Realm of the user is set to this very realm. '
                          'This is important if the user is not contained in '
                          'the default realm and can not pass his realm.'),
                'group': GROUP.SETTING_ACTIONS,
            },
            PolicyAction.NODETAILSUCCESS: {
                'type': 'bool',
                'desc': _('In case of successful authentication additional '
                          'no detail information will be returned.')
                        + " <em>Deprecated since v3.11</em>",
                'group': GROUP.SETTING_ACTIONS,
            },
            PolicyAction.NODETAILFAIL: {
                'type': 'bool',
                'desc': _('In case of failed authentication additional '
                          'no detail information will be returned.')
                        + " <em>Deprecated since v3.11</em>",
                'group': GROUP.SETTING_ACTIONS,
            },
            PolicyAction.ADDUSERINRESPONSE: {
                'type': 'bool',
                'desc': _('In case of successful authentication user data '
                          'will be added in the detail branch of the '
                          'authentication response.'),
                'group': GROUP.SETTING_ACTIONS,
            },
            PolicyAction.ADDRESOLVERINRESPONSE: {
                'type': 'bool',
                'desc': _('In case of successful authentication the user resolver and '
                          'realm will be added in the detail branch of the '
                          'authentication response.'),
                'group': GROUP.SETTING_ACTIONS,
            },
            PolicyAction.APIKEY: {
                'type': 'bool',
                'desc': _('DEPRECATED (planned for removal in a future release; the X-API-Key '
                          'API clients feature is intended to replace it): '
                          'The sending of an API Auth Key is required during '
                          'authentication. This avoids rogue authenticate '
                          'requests against the /validate/check interface.'),
                'group': GROUP.SETTING_ACTIONS,
            },
            PolicyAction.REQUIRE_AUTH_FOR_RESOLVER_DETAILS: {
                'type': 'bool',
                'desc': _('If set, the /healthz/resolversz endpoint requires a '
                          'valid admin authentication token to include the status '
                          'of each resolver individually.'),
            }
        },
        SCOPE.WEBUI: {
            PolicyAction.ADMIN_DASHBOARD: {
                'type': 'bool',
                'desc': _('If set, administrators will see a dashboard as start screen '
                          'when logging in to privacyIDEA WebUI.')
            },
            PolicyAction.LOGINMODE: {
                'type': 'str',
                'desc': _(
                    'If set to "privacyIDEA" the users and admins need to '
                    'authenticate against privacyIDEA when they log in '
                    'to the Web UI. Defaults to "userstore".'),
                'value': [LOGINMODE.USERSTORE, LOGINMODE.PRIVACYIDEA,
                          LOGINMODE.DISABLE],
            },
            PolicyAction.LOGIN_TEXT: {
                'type': 'str',
                'desc': _('An alternative text to display on the WebUI login dialog instead of "Please sign in".')
            },
            PolicyAction.SEARCH_ON_ENTER: {
                'type': 'bool',
                'desc': _('When searching in the user list, the search will '
                          'only performed when pressing enter.')
            },
            PolicyAction.TIMEOUT_ACTION: {
                'type': 'str',
                'desc': _('The action taken when a user is idle '
                          'beyond the logout_time limit. '
                          'Defaults to "lockscreen".'),
                'value': [TIMEOUT_ACTION.LOGOUT, TIMEOUT_ACTION.LOCKSCREEN],
            },
            PolicyAction.REMOTE_USER: {
                'type': 'str',
                'value': [REMOTE_USER.ACTIVE, REMOTE_USER.DISABLE, REMOTE_USER.FORCE],
                'desc': _('The REMOTE_USER set by the webserver can be used '
                          'to login to privacyIDEA or it will be ignored. '
                          'Defaults to "disable".')
            },
            PolicyAction.LOGOUTTIME: {
                'type': 'int',
                'desc': _("Set the time in seconds after which the user will "
                          "be logged out from the WebUI. Default: 120")
            },
            PolicyAction.SESSION_PERSISTENCE: {
                'type': 'str',
                'value': [SESSION_PERSISTENCE.TAB, SESSION_PERSISTENCE.BROWSER],
                'desc': _("Where the WebUI keeps the session of the logged-in user. With "
                          '"tab" the session belongs to the browser tab it was opened in and '
                          'ends when that tab is closed. With "browser" the session is shared '
                          "by all tabs of the browser and survives closing it, until the JWT "
                          'expires. Defaults to "tab".')
            },
            PolicyAction.JWTVALIDITY: {
                'type': 'int',
                'desc': _("privacyIDEA issues a JWT when the user or admins logs in to the WebUI. "
                          "The default validity is 1 hour. You can specify different validity times in seconds.")
            },
            PolicyAction.TOKENPAGESIZE: {
                'type': 'int',
                'desc': _("Set how many tokens should be displayed in the "
                          "token view on one page.")
            },
            PolicyAction.USERPAGESIZE: {
                'type': 'int',
                'desc': _("Set how many users should be displayed in the user "
                          "view on one page.")
            },
            PolicyAction.AUDITPAGESIZE: {
                'type': 'int',
                'desc': _("Set how many audit entries should be displayed in the audit "
                          "view on one page.")
            },
            PolicyAction.CUSTOM_MENU: {
                'type': 'str',
                'desc': _("Use your own html template for the web UI menu.")
            },
            PolicyAction.CUSTOM_BASELINE: {
                'type': 'str',
                'desc': _("Use your own html template for the web UI baseline/footer.")
            },
            PolicyAction.GDPR_LINK: {
                'type': 'str',
                'desc': _("Link your privacy statement to be displayed in the baseline/footer.")
            },
            PolicyAction.USERDETAILS: {
                'type': 'bool',
                'desc': _("Whether the user ID and the resolver should be "
                          "displayed in the token list.")
            },
            PolicyAction.POLICYTEMPLATEURL: {
                'type': 'str',
                'desc': _("The URL of a repository, where the policy "
                          "templates can be found.  (Default "
                          "/static/policy-templates/")
            },
            PolicyAction.LOGOUT_REDIRECT: {
                'type': 'str',
                'desc': _("The URL of an SSO provider for redirect at logout."
                          "(The URL must start with http:// or https://)")
            },
            PolicyAction.TOKENWIZARD: {
                'type': 'bool',
                'desc': _("As long as a user has no token, he will only see"
                          " a token wizard in the UI."),
                'group': GROUP.WIZARD
            },
            PolicyAction.TOKENWIZARD2ND: {
                'type': 'bool',
                'desc': _("The tokenwizard will be displayed in the token "
                          "menu, even if the user already has a token."),
                'group': GROUP.WIZARD
            },
            PolicyAction.TOKENROLLOVER: {
                'type': 'str',
                'desc': _('This is a whitespace separated list of tokentypes, '
                          'for which a rollover button is displayed in the token '
                          'details.'),
                'group': GROUP.TOKEN
            },
            PolicyAction.DIALOG_NO_TOKEN: {
                'type': 'bool',
                'desc': _("The welcome dialog will be displayed if the user has no tokens assigned.")
            },
            PolicyAction.DEFAULT_TOKENTYPE: {
                'type': 'str',
                'desc': _("This is the default token type in the token "
                          "enrollment dialog."),
                'value': get_token_types()
            },
            PolicyAction.DEFAULT_CONTAINER_TYPE: {
                'type': 'str',
                'desc': _("This is the default container type in the container create dialog."),
                'value': list(get_container_token_types().keys())
            },
            PolicyAction.REALMDROPDOWN: {
                'type': 'str',
                'desc': _("A list of realm names, which are "
                          "displayed in a drop down menu in the WebUI login "
                          "screen. Realms are separated by white spaces. "
                          "The order of the realms in the policy is preserved "
                          "in the drop down. Include '-' as an entry to add "
                          "an empty option. The first option specified here will be preselected.")
            },
            PolicyAction.HIDE_WELCOME: {
                'type': 'bool',
                'desc': _("If this is checked, the administrator will not see "
                          "the welcome dialog anymore.")
            },
            PolicyAction.HIDE_BUTTONS: {
                'type': 'bool',
                'desc': _("Per default disabled actions result in disabled buttons. When"
                          " checking this action, buttons of disabled actions are hidden.")
            },
            PolicyAction.DELETION_CONFIRMATION: {
                'type': 'bool',
                'desc': _("If this is checked, there will be a confirmation prompt when "
                          "deleting policies, events, mresolver, resolver or periodic tasks!")
            },
            PolicyAction.SHOW_SEED: {
                'type': 'bool',
                'desc': _("If this is checked, the seed "
                          "will be displayed as text during enrollment.")
            },
            PolicyAction.SHOW_NODE: {
                'type': 'bool',
                'desc': _("If this is checked, the privacyIDEA Node name will be displayed "
                          "in the menu bar.")
            },
            PolicyAction.SHOW_ANDROID_AUTHENTICATOR: {
                'type': 'bool',
                'desc': _("If this is checked, the enrollment page for HOTP, "
                          "TOTP and Push tokens will contain a QR code that leads "
                          "to the privacyIDEA Authenticator in the Google Play Store."),
                'group': 'QR Codes'
            },
            PolicyAction.SHOW_IOS_AUTHENTICATOR: {
                'type': 'bool',
                'desc': _("If this is checked, the enrollment page for HOTP, "
                          "TOTP and Push tokens will contain a QR code that leads "
                          "to the privacyIDEA Authenticator in the iOS App Store."),
                'group': 'QR Codes'
            },
            PolicyAction.SHOW_CUSTOM_AUTHENTICATOR: {
                'type': 'str',
                'desc': _("This action adds a QR code in the enrollment page for "
                          "HOTP, TOTP and Push tokens, that lead to this given URL."),
                'group': 'QR Codes'
            },
            PolicyAction.RSS_FEEDS: {'type': 'str',
                                     'desc': _("The RSS feeds fetched for the user defined in the format: "
                                               "<code>'Title':'URL'-'Title':'URL'</code> ")},
            PolicyAction.RSS_AGE: {'type': 'int',
                                   'desc': _(
                                       'The age of the RSS feed entries in days. Use <code>0</code> to hide the news '
                                       'feed. For admins the default is 180 days and for users 0 days.')},
            PolicyAction.CONTAINER_WIZARD_TYPE: {'type': 'str',
                                                 'value': list(get_container_token_types().keys()),
                                                 'desc': _(
                                                     'Container type to be created with the container wizard. It is '
                                                     'required to set at least this option to enable the container '
                                                     'wizard. As long as the user has no container assigned he will '
                                                     'only see the container wizard in the UI.'),
                                                 'group': GROUP.WIZARD},
            PolicyAction.CONTAINER_WIZARD_TEMPLATE: {'type': 'str',
                                                     'value': get_all_templates_with_type(),
                                                     'desc': _('Name of the container template to be used to '
                                                               'create a container in the container wizard '
                                                               '(optional). Note that the template must be of '
                                                               'the same type as selected in the '
                                                               'container_wizard_type.'),
                                                     'group': GROUP.WIZARD},
            PolicyAction.CONTAINER_WIZARD_REGISTRATION: {'type': 'bool',
                                                         'desc': _(
                                                             'In the container wizard, a QR code will be generated '
                                                             'to register the new container on the smartphone. '
                                                             '(Only applicable for smartphone containers)'),
                                                         'group': GROUP.WIZARD},
            PolicyAction.PASSKEY_LOGIN: {'type': 'str',
                                         'value': [PasskeyLoginButtonOptions.SHOW, PasskeyLoginButtonOptions.HIDE],
                                         'desc': _('Show or hide the passkey login button on the login screen.')
                                         }
        },
        SCOPE.CONTAINER: {
            PolicyAction.CONTAINER_SERVER_URL: {
                'type': 'str',
                'desc': _('The URL of your privacyIDEA server, e.g. <code>https://pi/</code>. '
                          'It is used to build URLs the container can contact for registration and synchronization.'),
                'group': GROUP.REGISTRATION
            },
            PolicyAction.CONTAINER_REGISTRATION_TTL: {
                'type': 'int',
                'desc': _('The time in minutes the client has to do the second step of the registration. '
                          'The default is ten minutes.'),
                'group': GROUP.REGISTRATION
            },
            PolicyAction.CONTAINER_CHALLENGE_TTL: {
                'type': 'int',
                'desc': _('After the client (a registered container) has challenged an action such as synchronization '
                          'or unregistration, this defines the time in minutes the client has to complete the '
                          'action. '
                          'The default is two minutes.'),
                'group': GROUP.REGISTRATION
            },
            PolicyAction.CONTAINER_SSL_VERIFY: {
                'type': 'str',
                'desc': _(
                    'The container needs to verify the SSL certificate of the privacyIDEA server during registration '
                    'and synchronization. (default True)'),
                'group': GROUP.REGISTRATION,
                'value': ['True', 'False']
            },
            PolicyAction.CONTAINER_CLIENT_ROLLOVER: {
                'type': 'bool',
                'desc': _('The client is allowed to perform a rollover of the container and the included tokens.'),
                'group': GROUP.SMARTPHONE
            },
            PolicyAction.INITIALLY_ADD_TOKENS_TO_CONTAINER: {
                'type': 'bool',
                'desc': _('During the first synchronization, the server automatically adds the clients tokens existing '
                          'in privacyIDEA to the container. This allows to register devices with existing tokens as '
                          'container without having to manually add the tokens on the device to the container.'),
                'group': GROUP.SMARTPHONE
            },
            PolicyAction.DISABLE_CLIENT_TOKEN_DELETION: {
                'type': 'bool',
                'desc': _('The user is not allowed to delete tokens locally on the smartphone.'),
                'group': GROUP.SMARTPHONE
            },
            PolicyAction.DISABLE_CLIENT_CONTAINER_UNREGISTER: {
                'type': 'bool',
                'desc': _('The client is not allowed to unregister the container. The user can not delete the '
                          'container locally on the smartphone.'),
                'group': GROUP.SMARTPHONE
            },
            PolicyAction.HIDE_SPECIFIC_ERROR_MESSAGE: {
                'type': 'bool',
                'desc': _('Enable to return an unspecific error message for failures in the '
                          'authentication-free container endpoints.')
            }
        },
        SCOPE.TOKEN: {
            PolicyAction.REQUIRE_DESCRIPTION_ON_EDIT: {
                'type': 'str',
                'desc': _('This action makes the description required for all '
                          'selected tokentypes, during the editing process.'),
                'group': GROUP.TOKEN,
                'multiple': True,
                'value': get_token_types()
            },
            PolicyAction.HIDE_SPECIFIC_ERROR_MESSAGE_FOR_TTYPE: {
                'type': 'bool',
                'desc': _('Enable to return an unspecific error message for failures in the special '
                          'token endpoints /ttype/*.')
            },
            PolicyAction.HIDE_SPECIFIC_ERROR_MESSAGE_FOR_OFFLINE_REFILL: {
                'type': 'bool',
                'desc': _('Enable to return an unspecific error message for failed offline token refills.')
            }
        },
        SCOPE.HARDENING: {
            PolicyAction.HIDE_VERSION: {
                'type': 'bool',
                'desc': _('If enabled, the version number will only be shown after login. '
                          'This can help to harden the system by not exposing version information. '
                          'Note: This policy is evaluated without user/realm/resolver/time conditions '
                          '(client IP and user agent matching still apply).'),
                'group': GROUP.SYSTEM,
            },
            PolicyAction.HIDE_AUTH_ERROR_STATUS: {
                'type': 'bool',
                'desc': _('Return a uniform 401 HTTP status code for failed authentications, so the status code '
                          'cannot be used to distinguish the reason a request failed. Combine with '
                          '"hide_specific_error_message" (in the authentication scope) to also mask the error '
                          'message. WARNING: This changes the HTTP status codes returned by the /auth and '
                          '/validate endpoints (e.g. 400/403/404 all become 401). Clients, proxies or monitoring '
                          'that rely on the specific status codes may break. Only enable this if you understand '
                          'the impact on your integrations. This policy is evaluated without '
                          'user/realm/resolver/time conditions (client IP and user agent matching still apply).'),
                'group': GROUP.SYSTEM,
            }
        },
        SCOPE.CONDITIONAL_ACCESS: {
            PolicyAction.SHOW_DEFAULT_CA_ERROR_MESSAGE: {
                'type': 'bool',
                'desc': _('Tell the user why conditional access turned their request away, using the default '
                          'wording for the action that did it. Without this, a rejection says only what a stage '
                          'was given its own error message to say, and the generic "Authentication failed." '
                          'where none was written. A stage\'s own error message always takes precedence over '
                          'this. Note: this is independent of "hide_specific_error_message" (in the '
                          'authentication scope), which never applies to conditional-access wording.'),
                'group': GROUP.GENERAL,
            }
        }

    }
    if scope:
        if scope not in pol:
            log.debug(f"Scope '{scope}' is not defined in the static policy definitions.")
        ret = pol.get(scope, {})
    else:
        ret = pol
    return ret


@functools.lru_cache(maxsize=2)
def get_policy_action_menus(scope: str) -> MappingProxyType:
    """
    Return the WebUI main menus of every policy action in the scope, in the order of the policy definitions.

    The action names and their menus come from the code, the token classes and the token types that pi.cfg allows to
    enroll (PI_ENABLE_TOKEN_TYPE_ENROLLMENT). These change only when the process restarts, so the menus are built once
    per scope and process. The full policy definitions are not cached: they also hold database entries like the SMTP
    servers, and descriptions in the language of the request.

    :param scope: SCOPE.ADMIN or SCOPE.USER
    :return: A read-only mapping from the action name to a tuple of main menus
    """
    return MappingProxyType({action: tuple(definition.get("mainmenu", []))
                             for action, definition in _action_definitions_for_scope(scope).items()})


@functools.lru_cache(maxsize=2)
def get_rights_without_policies(scope: str) -> tuple[str, ...]:
    """
    Return the actions of a scope that are rights without any active policy, in the order of the policy
    definitions. These are the bool actions without "permissive": False (see get_static_policy_definitions).
    An action with a value is left out, because only a policy gives it a value.

    :param scope: SCOPE.ADMIN or SCOPE.USER
    :return: The action names
    """
    return tuple(action for action, definition in _action_definitions_for_scope(scope).items()
                 if definition.get("type") == TYPE.BOOL and definition.get("permissive", True))


def get_action_values_from_options(scope, action, options):
    """
    This function is used in the library level to fetch policy action values
    from a given option dictionary.

    The matched policies are *not* written to the audit log.

    :return: A scalar, string or None
    """
    value = None
    g = options.get("g")
    if g:
        user_object = options.get("user")
        value = Match.user(g, scope=scope, action=action,
                           user_object=user_object).action_values(unique=True, allow_white_space_in_action=True,
                                                                  write_to_audit_log=False)
        if len(value) >= 1:
            return list(value)[0]
        else:
            return None

    return value


def get_policy_condition_sections():
    """
    :return: a dictionary mapping condition sections to dictionaries with the following keys:
      * ``"description"``, a human-readable description of the section
    """
    return {
        ConditionSection.USERINFO: {
            "description": _("The policy only matches if certain conditions on the user info are fulfilled.")
        },
        ConditionSection.TOKEN: {
            "description": _("The policy only matches if certain conditions of the token attributes are fulfilled.")
        },
        ConditionSection.TOKENINFO: {
            "description": _("The policy only matches if certain conditions on the token info are fulfilled.")
        },
        ConditionSection.HTTP_REQUEST_HEADER: {
            "description": _("The policy only matches if certain conditions on the HTTP Request header are fulfilled.")
        },
        ConditionSection.HTTP_ENVIRONMENT: {
            "description": _("The policy only matches if certain conditions on the HTTP Environment are fulfilled.")
        },
        ConditionSection.CONTAINER: {
            "description": _("The policy only matches if certain conditions on the container attributes are fulfilled.")
        },
        ConditionSection.CONTAINER_INFO: {
            "description": _("The policy only matches if certain conditions on the container info are fulfilled.")
        },
        ConditionSection.REQUEST_DATA: {
            "description": _("The policy only matches if certain conditions on the request data are fulfilled.")
        }
    }


def get_policy_condition_comparators():
    """
    :return: a dictionary mapping comparators to dictionaries with the following keys:
     * ``"description"``, a human-readable description of the comparator
    """
    return {comparator: {"description": description}
            for comparator, description in COMPARATOR_DESCRIPTIONS.items()}


def convert_action_dict_to_python_dict(action: str) -> dict[str, str]:
    """
    Policy actions can not contain commas. Hence, the format 'key1':'value2'-'key2':'value2' is used.
    This function takes such a string as input and converts it into a dictionary.

    :param action: Action value of a policy
    :return: Action value formatted as python dictionary
    """
    action_list = action.split("'-'")
    action_dict = {}
    for key_value_pair in action_list:
        dict_components = key_value_pair.split("':'")
        if len(dict_components) == 2:
            # the first character of the key and the last character of the value could be single quotes which needs to
            # be removed
            key = dict_components[0][1:] if dict_components[0].startswith("'") else dict_components[0]
            value = dict_components[1][:-1] if dict_components[1].endswith("'") else dict_components[1]
            action_dict[key] = value
        else:
            log.debug(f"Invalid action format. The key-value pair is not separated by ':': {key_value_pair}")

    return action_dict


class MatchingError(ServerError):
    pass


class Match:
    """
    This class provides a high-level API for policy matching.

    It should not be instantiated directly. Instead, code should use one of the
    provided classmethods to construct a ``Match`` object. See the respective
    classmethods for details.

    A ``Match`` object encapsulates a policy matching operation, i.e. a call to
    :py:func:`privacyidea.lib.policy.PolicyClass.match_policies`.
    In order to retrieve the matching policies, one should use one of
    ``policies()``, ``action_values()`` and ``any()``.
    By default, these functions write the matched policies to the audit log.
    This behavior can be explicitly disabled.

    Every classmethod expects a so-called "context object" as its first argument.
    The context object implements the following attributes:

     * ``audit_object``: an ``Audit`` object which is used to write the used
                         policies to the audit log. In case False is passed for
                         ``write_to_audit_log``, the audit object may be None.
     * ``policy_object``: a ``PolicyClass`` object that is used to retrieve the
                          matching policies.
     * ``client_ip``: the IP of the current client, as a string
     * ``logged_in_user``: a dictionary with keys "username", "realm", "role"
                           that describes the currently logged-in (managing) user

    In our case, this context object is usually the ``flask.g`` object.
    """

    def __init__(self, g, **kwargs):
        self._g = g
        # In a policy-matching context the user_agent must always be a string
        # so that list_policies applies the user-agent filter.  The classmethods
        # pass g.get("user_agent") which may be None when the attribute was
        # never set (e.g. outside a request context).  Coerce None to "" so
        # that only generic (no-UA) policies match in that case; callers that
        # truly want *no* filtering (e.g. config export) invoke list_policies
        # directly with user_agent=None.
        if kwargs.get("user_agent") is None:
            kwargs["user_agent"] = ""
        self._match_kwargs = kwargs
        self.pinode = get_privacyidea_node()

    def policies(self, write_to_audit_log=True):
        """
        Return a list of policies.
        The list is sorted by priority, which means that prioritized policies
        appear first.

        :param write_to_audit_log: If True, write the list of matching policies
            to the audit log
        :return: a list of policy dictionaries
        :rtype: list
        """
        if write_to_audit_log:
            audit_data = self._g.audit_object.audit_data
        else:
            audit_data = None
        request_headers = self._g.get("request_headers")
        request_data = self._g.get("request_data")
        if request_data and ("pass" in request_data or "password" in request_data):
            request_data = copy.deepcopy(self._g.get("request_data"))  # Do not modify the original request_data
            # Do not pass the password in the request data to the policy matching.
            if "pass" in request_data:
                del request_data["pass"]
            if "password" in request_data:
                del request_data["password"]
        return self._g.policy_object.match_policies(audit_data=audit_data, request_headers=request_headers,
                                                    pinode=self.pinode, request_data=request_data,
                                                    **self._match_kwargs)

    def any(self, write_to_audit_log=True):
        """
        Return True if at least one policy matches.

        :param write_to_audit_log: If True, write the list of matching policies
            to the audit log
        :return: True or False
        """
        return bool(self.policies(write_to_audit_log=write_to_audit_log))

    def enforced(self, write_to_audit_log: bool = True) -> bool:
        """
        Return True if at least one policy matches, i.e. the matched action is
        actively configured.

        This is an intention-revealing alias for :py:meth:`any` meant for
        *opt-in* enforcement/feature toggles: a feature is only enforced if a
        policy explicitly turns it on. Use this instead of :py:meth:`allowed`
        whenever the result is stored as a feature flag rather than used as a
        permission gate, because :py:meth:`allowed` is fail-open (it returns
        True when the whole scope is unconfigured) and would enable the feature
        by default.

        :param write_to_audit_log: If True, write the list of matching policies
            to the audit log
        :return: True or False
        """
        return self.any(write_to_audit_log=write_to_audit_log)

    def action_values(self, unique, allow_white_space_in_action=False, write_to_audit_log=True):
        """
        Return a dictionary of action values extracted from the matching policies.

        The dictionary maps each action value to a list of policies which define
        this action value.

        :param unique: If True, return only the prioritized action value.
            See :py:func:`privacyidea.lib.policy.PolicyClass.get_action_values` for details.
        :param allow_white_space_in_action: If True, allow whitespace in action values.
            See :py:func:`privacyidea.lib.policy.PolicyClass.get_action_values` for details.
        :param write_to_audit_log: If True, augment the audit log with the names of all
                       policies whose action values are returned
        :rtype: dict
        """
        policies = self.policies(write_to_audit_log=False)
        action_values = self._g.policy_object.extract_action_values(policies,
                                                                    self._match_kwargs['action'],
                                                                    unique=unique,
                                                                    allow_white_space_in_action=
                                                                    allow_white_space_in_action)
        if write_to_audit_log:
            audit_policies = set()
            for action_value, policy_names in action_values.items():
                for p_name in policy_names:
                    audit_policies.add(p_name)
            self._g.audit_object.add_policy(audit_policies)
        return action_values

    def allowed(self, write_to_audit_log=True):
        """
        Determine if the matched action is allowed in the scope ``admin`` or ``user``.

        This is the case
         * *either* if there are no active policies defined in the matched scope
         * *or* the action is explicitly allowed by a policy in the matched scope

        Whether the scope is configured is decided by the scope alone: every
        active policy of the scope counts, including one that is restricted to a
        realm, a client or a user agent which does not match this request. So a
        scope whose only policy is restricted to one user agent is a configured
        scope, and a request from a different user agent is denied unless a
        policy grants the action to it.

        This method is **fail-open**: it returns True when the whole scope is
        unconfigured. It is therefore only correct for *permission gates* -
        checks whose result is immediately used to deny an action (typically
        ``if not match.allowed(): raise PolicyError(...)``).

        Do **not** capture the result into a feature flag or enforcement toggle.
        For an *opt-in* toggle (a feature that should stay off unless a policy
        turns it on) use :py:meth:`enforced` / :py:meth:`any` instead, otherwise
        the feature would be enabled by default on any system without policies
        in the matched scope.

        Example usage::

            is_allowed = Match.user(g, scope=SCOPE.USER, action=ACTION.ENROLLPIN, user=user_object).allowed()
            # is_allowed is now true
            #  either if there is no active policy defined with scope=SCOPE.USER at all
            #  or if there is a policy matching the given scope, action, user and client IP.

        :param write_to_audit_log: If True, write the list of matching policies to the audit log
        :return: True or False
        """
        policies_defined = self.any(write_to_audit_log=write_to_audit_log)
        # Whether the scope is configured at all is asked without any of the filters of the request:
        # no realm, no user, no client IP and, by passing no user_agent, no user agent either. A
        # policy that is restricted to a user agent still configures its scope, so it has to be
        # counted here even when it does not match this request - otherwise defining nothing but
        # user-agent-restricted policies in a scope would leave that scope wide open for every
        # other user agent.
        policies_at_all = self._g.policy_object.list_policies(scope=self._match_kwargs["scope"], active=True)
        # The action is *allowed* if a matched policy explicitly mentions it (``policies_defined`` is non-empty)
        # or if no policies are defined in the given scope (``policies_at_all`` is empty)
        if policies_defined or not policies_at_all:
            return True
        else:
            return False

    @classmethod
    def action_only(cls, g, scope, action):
        """
        Match active policies solely based on a scope and an action, which may also be None.
        The client IP is matched implicitly.

        :param g: context object
        :param scope: the policy scope. SCOPE.ADMIN cannot be passed, ``admin``
            must be used instead.
        :param action: the policy action, or None
        :rtype: Match
        """
        if scope == SCOPE.ADMIN:
            raise MatchingError("Match.action_only cannot be used for policies with scope ADMIN")
        return cls(g, name=None, scope=scope, realm=None, active=True,
                   resolver=None, user=None, user_object=None,
                   client=g.client_ip, action=action, adminrealm=None, time=None,
                   sort_by_priority=True, user_agent=g.get("user_agent"))

    @classmethod
    def realm(cls, g, scope, action, realm):
        """
        Match active policies with a scope, an action and a user realm.
        The client IP is matched implicitly.

        :param g: context object
        :param scope: the policy scope. SCOPE.ADMIN cannot be passed, ``admin``
            must be used instead.
        :param action: the policy action
        :param realm: the realm to match
        :rtype: Match
        """
        if scope == SCOPE.ADMIN:
            raise MatchingError("Match.realm cannot be used for policies with scope ADMIN")
        return cls(g, name=None, scope=scope, realm=realm, active=True,
                   resolver=None, user=None, user_object=None,
                   client=g.client_ip, action=action, adminrealm=None, time=None,
                   sort_by_priority=True, serial=g.serial, user_agent=g.get("user_agent"))

    @classmethod
    def user(cls, g, scope, action, user_object):
        """
        Match active policies with a scope, an action and a user object (which may be None).
        The client IP is matched implicitly.

        :param g: context object
        :param scope: the policy scope. SCOPE.ADMIN cannot be passed, ``admin``
            must be used instead.
        :param action: the policy action
        :param user_object: the user object to match. Might also be None, which
            means that the policy attributes ``user``, ``realm`` and
            ``resolver`` are ignored.
        :type user_object: User or None
        :rtype: Match
        """
        if scope == SCOPE.ADMIN:
            raise MatchingError("Match.user cannot be used for policies with scope ADMIN")
        if not (user_object is None or isinstance(user_object, User)):
            raise MatchingError("Invalid user")
        # Username, realm and resolver will be extracted from the user_object parameter
        return cls(g, name=None, scope=scope, realm=None, active=True,
                   resolver=None, user=None, user_object=user_object,
                   client=g.client_ip, action=action, adminrealm=None, time=None,
                   sort_by_priority=True, serial=g.serial, user_agent=g.get("user_agent"))

    @classmethod
    def token(cls, g, scope: str, action: str, token) -> "Match":
        """
        Match active policies with a scope, an action and a token object.
        The client IP is matched implicitly.
        From the token object we try to determine the user as the owner, the token realms and the container of the
        token.
        The default is an empty user object and an empty realm list to avoid matching policies with any user and realm
        condition.

        :param g: context object
        :param scope: the policy scope. SCOPE.ADMIN cannot be passed, ``admin`` must be used instead.
        :param action: the policy action
        :param token: The token where the user object, the realm or the container should match.
        :rtype: Match
        """
        if token:
            owner = token.user or User()
            realms = token.get_realms()
            # serial is required for the extended condition checks (TODO: allow passing the token object)
            serial = token.get_serial()
            containers = token.token.container
            container_serial = containers[0].serial if containers else None
        else:
            log.debug("No token available. Matching policies without user and realm.")
            owner = User()
            realms = None
            serial = None
            container_serial = None
        return cls.generic(g, scope=scope, action=action, user_object=owner, additional_realms=realms, serial=serial,
                           container_serial=container_serial)

    @classmethod
    def admin(cls, g, action: str, user_obj: User = None, serial: str = None, container_serial: str = None) -> "Match":
        """
        Match admin policies with an action and, optionally, a realm.
        Assumes that the currently logged-in user is an admin, and throws an error otherwise.
        Policies will be matched against the admin's username and adminrealm,
        and optionally also the provided user_obj on which the admin is acting
        The client IP is matched implicitly.

        :param g: context object
        :param action: the policy action
        :param user_obj: the user against which policies should be matched. Can be None.
        :type user_obj: User or None
        :param serial: The serial of a token from the request
        :param container_serial: The serial of a container from the request data.
        :rtype: Match
        """
        adminuser = g.logged_in_user["username"]
        adminrealm = g.logged_in_user["realm"]
        from privacyidea.lib.auth import ROLE
        if g.logged_in_user["role"] != ROLE.ADMIN:
            raise MatchingError("Policies with scope ADMIN can only be retrieved by admins")
        if not serial:
            serial = g.serial
        return cls(g, name=None, scope=SCOPE.ADMIN, user_object=user_obj, active=True,
                   resolver=None, client=g.client_ip, action=action,
                   adminuser=adminuser, adminrealm=adminrealm, time=None,
                   sort_by_priority=True, serial=serial, container_serial=container_serial,
                   user_agent=g.get("user_agent"))

    @classmethod
    def admin_or_user(cls, g, action, user_obj, additional_realms=None, container_serial: str = None):
        """
        Depending on the role of the currently logged-in user, match either scope=ADMIN or scope=USER policies.
        If the currently logged-in user is an admin, match policies against the username, adminrealm, the allowed
        user realms (if any) for the admin and the given user_obj on which the admin is acting.
        If the currently logged-in user is a user, match policies against the username and the given realm.
        The client IP is matched implicitly.

        :param g: context object
        :param action: the policy action
        :param user_obj: the user_obj on which the administrator is acting
        :param additional_realms: list of realms where at least one has to match the policy condition to be applied
        :param container_serial: The serial of a container from the request data (used to check extended policy
            conditions).
        :rtype: Match
        """
        from privacyidea.lib.auth import ROLE
        adminrealm = adminuser = username = userrealm = None
        scope = g.logged_in_user["role"]
        if scope == ROLE.ADMIN:
            adminuser = g.logged_in_user["username"]
            adminrealm = g.logged_in_user["realm"]
        elif scope == ROLE.USER:
            if not user_obj:
                # If we have a user object (including resolver) in a request, we use this on.
                # Otherwise, we take the user from the logged-in user.
                username = g.logged_in_user["username"]
                userrealm = g.logged_in_user["realm"]
        else:
            raise MatchingError("Unknown role")
        return cls(g, name=None, scope=scope, realm=userrealm, active=True,
                   resolver=None, user=username, user_object=user_obj,
                   client=g.client_ip, action=action, adminrealm=adminrealm, adminuser=adminuser,
                   time=None, sort_by_priority=True, serial=g.serial, additional_realms=additional_realms,
                   container_serial=container_serial, user_agent=g.get("user_agent"))

    @classmethod
    def generic(cls, g, scope: str = None, realm: str = None, resolver: str = None, user: str = None,
                user_object: User = None, client: str = None, action: str = None, adminrealm: str = None,
                adminuser: str = None, time: datetime = None, active: bool = True, sort_by_priority: bool = True,
                serial: str = None, extended_condition_check: list[str] | int | None = None,
                additional_realms: list = None, container_serial: str = None) -> "Match":
        """
        Low-level legacy policy matching interface: Search for active policies and return
        them sorted by priority. All parameters that should be used for matching have to
        be passed explicitly.
        The client IP has to be passed explicitly.
        See :py:func:`privacyidea.lib.policy.PolicyClass.match_policies` for details.

        :rtype: Match
        """
        if client is None:
            client = g.client_ip if hasattr(g, "client_ip") else None
        if serial is None:
            serial = g.serial if hasattr(g, "serial") else None
        return cls(g, name=None, scope=scope, realm=realm, active=active,
                   resolver=resolver, user=user, user_object=user_object,
                   client=client, action=action, adminrealm=adminrealm,
                   adminuser=adminuser, time=time, serial=serial,
                   sort_by_priority=sort_by_priority, extended_condition_check=extended_condition_check,
                   additional_realms=additional_realms, container_serial=container_serial,
                   user_agent=g.get("user_agent"))


def get_allowed_custom_attributes(g, user_obj):
    """
    Return the list off allowed custom user attributes that can be set
    and deleted.
    Returns a dictionary with the two keys "delete" and "set.

    :param g:
    :param user_obj: The User object to check the allowed attributes for
    :return: dict
    """
    deleteables = []
    setables = {}
    del_pol_dict = Match.admin_or_user(g, action=PolicyAction.DELETE_USER_ATTRIBUTES,
                                       user_obj=user_obj).action_values(unique=False,
                                                                        allow_white_space_in_action=True)
    for keys in del_pol_dict:
        deleteables.extend([k.strip() for k in keys.strip().split()])
    deleteables = list(set(deleteables))
    set_pol_dict = Match.admin_or_user(g, action=PolicyAction.SET_USER_ATTRIBUTES,
                                       user_obj=user_obj).action_values(unique=False,
                                                                        allow_white_space_in_action=True)
    for keys in set_pol_dict:
        # parse through each policy
        d = parse_string_to_dict(keys)
        for k, vals in d.items():
            setables.setdefault(k, []).extend(vals)
            # If there are double entries in vals, we reduce them to one
            setables[k] = list(set(setables[k]))

    return {"delete": deleteables, "set": setables}


def check_pin(g, pin, tokentype, user_obj):
    """
    get the policies for minimum length, maximum length and PIN contents
    first try to get a token specific policy - otherwise fall back to
    default policy.

    Raises an exception, if the PIN does not comply to the policies.

    :param g:
    :param pin:
    :param tokentype:
    :param user_obj:
    """
    pol_minlen = Match.admin_or_user(g, action=f"{tokentype!s}_{PolicyAction.OTPPINMINLEN!s}",
                                     user_obj=user_obj).action_values(unique=True)
    if not pol_minlen:
        pol_minlen = Match.admin_or_user(g, action=PolicyAction.OTPPINMINLEN,
                                         user_obj=user_obj).action_values(unique=True)
    pol_maxlen = Match.admin_or_user(g, action=f"{tokentype!s}_{PolicyAction.OTPPINMAXLEN!s}",
                                     user_obj=user_obj).action_values(unique=True)
    if not pol_maxlen:
        pol_maxlen = Match.admin_or_user(g, action=PolicyAction.OTPPINMAXLEN,
                                         user_obj=user_obj).action_values(unique=True)
    pol_contents = Match.admin_or_user(g, action=f"{tokentype!s}_{PolicyAction.OTPPINCONTENTS!s}",
                                       user_obj=user_obj).action_values(unique=True)
    if not pol_contents:
        pol_contents = Match.admin_or_user(g, action=PolicyAction.OTPPINCONTENTS,
                                           user_obj=user_obj).action_values(unique=True)

    if len(pol_minlen) == 1 and len(pin) < int(list(pol_minlen)[0]):
        # check the minimum length requirement
        raise PolicyError(f"The minimum OTP PIN length is {list(pol_minlen)[0]!s}")

    if len(pol_maxlen) == 1 and len(pin) > int(list(pol_maxlen)[0]):
        # check the maximum length requirement
        raise PolicyError(f"The maximum OTP PIN length is {list(pol_maxlen)[0]!s}")

    if len(pol_contents) == 1:
        # check the contents requirement
        r, comment = check_pin_contents(pin, list(pol_contents)[0])
        if r is False:
            raise PolicyError(comment)


@register_export('policy')
def export_policy(name=None):
    """ Export given or all policy configuration """
    pol_cls = PolicyClass()
    return pol_cls.list_policies(name=name)


@register_import('policy')
def import_policy(data, name=None, skip_invalid=False):
    """Import policy configuration

    Each policy is imported independently. If a single policy cannot be
    imported (e.g. because it references an action that is not available in
    this privacyIDEA version), the remaining policies are still imported and a
    ``PolicyError`` summarizing the failures is raised after all policies have
    been processed.

    :param skip_invalid: If True, actions that are not valid for the policy's
        scope (e.g. of a removed token type) are dropped instead of failing the
        whole policy. A policy that has no valid action left after dropping is
        skipped without causing a failure.
    """
    log.debug(f'Import policy config: {get_import_names(data)}')
    entries = []
    skipped = []
    for res_data in data:
        policy_name = res_data.get('name')
        if name and name != policy_name:
            continue
        if skip_invalid:
            cleaned, dropped = filter_invalid_actions(res_data.get('scope'),
                                                      res_data.get('action', {}))
            if dropped:
                log.warning(f'Policy "{policy_name}": dropping actions not valid '
                            f'for this version: {dropped}')
                res_data['action'] = cleaned
            # Only skip when dropping actions emptied the policy. A policy that
            # had no actions to begin with has nothing invalid and must import
            # just like a plain (non-skip_invalid) import would.
            if not cleaned and dropped:
                log.warning(f'Skipping policy "{policy_name}": no valid actions '
                            f'remain after dropping {dropped}.')
                skipped.append(policy_name)
                continue
        if "description" in res_data and res_data["description"] is None:
            # A policy without a description exports None, which set_policy() takes as "keep the stored one"
            res_data["description"] = ""
        entries.append((policy_name, res_data))

    if skipped:
        log.warning(f'Skipped policies with no valid actions: {skipped}')

    # TODO: we have no information if a new policy was created or an
    #  existing policy updated. We would need to enhance "set_policy()"
    #  to either force overwriting or not and also return if the policy
    #  existed before.
    import_entries(entries, lambda policy_name, res_data: set_policy(**res_data), "policies",
                   error_class=PolicyError)
