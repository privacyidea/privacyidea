# SPDX-FileCopyrightText: (C) 2025 Paul Lettich <paul.lettich@netknights.it>
#
# SPDX-License-Identifier: AGPL-3.0-or-later
#
# Info: https://privacyidea.org
#
# This code is free software: you can redistribute it and/or
# modify it under the terms of the GNU Affero General Public License
# as published by the Free Software Foundation, either
# version 3 of the License, or any later version.
#
# This code is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the
# GNU Affero General Public License for more details.
#
# You should have received a copy of the GNU Affero General Public
# License along with this program. If not, see <http://www.gnu.org/licenses/>.

import codecs
import datetime
import json
from collections.abc import Callable
from io import BytesIO
import string
import unittest
from types import SimpleNamespace
from urllib.parse import quote, urlencode

import pytest
import requests
from dateutil.tz import tzlocal
from flask import Response
from mock import mock

from privacyidea.api.lib.prepolicy import refuse_unencodable_pins
from privacyidea.api.token import WRITTEN_SET_FIELDS
from privacyidea.lib import _
from privacyidea.lib.cache import redis_feature_enabled
from privacyidea.lib.caconnector import save_caconnector
from privacyidea.lib.caconnectors.baseca import AvailableCAConnectors
from privacyidea.lib.caconnectors.msca import ATTR as MS_ATTR
from privacyidea.lib.caconnectors.msca import MSCAConnector
from privacyidea.lib.config import delete_privacyidea_config, set_privacyidea_config
from privacyidea.lib.container import (
    add_token_to_container,
    delete_container_by_serial,
    find_container_by_serial,
    find_container_for_token,
    init_container,
    set_container_realms,
)
from privacyidea.lib.error import ParameterError, PolicyError, ResolverError, ResourceNotFoundError, TokenAdminError
from privacyidea.lib.event import EventConfiguration, delete_event, set_event
from privacyidea.lib.eventhandler.logginghandler import LoggingEventHandler
from privacyidea.lib.policies.actions import PolicyAction
from privacyidea.lib.policies.conditions import ConditionSection
from privacyidea.lib.policy import (SCOPE, PolicyClass, delete_policies, delete_policy, enable_policy,
                                   get_policies, set_policy)
from privacyidea.lib.realm import delete_realm, set_realm
from privacyidea.lib.resolver import delete_resolver, save_resolver
from privacyidea.lib.resolvers.PasswdIdResolver import IdResolver as PasswdIdResolver
from privacyidea.lib.serviceid import delete_serviceid, set_serviceid
from privacyidea.lib.smsprovider.SMSProvider import delete_smsgateway, set_smsgateway
from privacyidea.lib.token import (
    add_tokeninfo,
    assign_token,
    check_serial_pass,
    enable_token,
    get_one_token,
    get_realms_of_token,
    get_tokens,
    get_tokens_from_serial_or_user,
    init_token,
    remove_token,
    reset_token,
    revoke_token,
    set_realms,
    token_exist,
    unassign_token,
)
from privacyidea.lib.token.const import LOST_TOKEN_FOR
from privacyidea.lib.token.lifecycle import lost_token
from privacyidea.lib.tokenclass import DATE_FORMAT, TokenClass
from privacyidea.lib.tokenrolloutstate import RolloutState
from privacyidea.lib.tokens.applicationspecificpasswordtoken import ApplicationSpecificPasswordTokenClass
from privacyidea.lib.tokens.hotptoken import VERIFY_ENROLLMENT_MESSAGE
from privacyidea.lib.tokens.smstoken import SMSAction
from privacyidea.lib.user import User
from privacyidea.lib.utils.compare import PrimaryComparators
from privacyidea.models import NodeName, Token, db
from privacyidea.models.token import TokenOwner

from .base import PWFILE2, MyApiTestCase, clock_moved_forward
from .mscamock import CAServiceMock
from .test_lib_tokens_certificate import CERTIFICATE, REQUEST

# Mock for certificate from MSCA
MY_CA_NAME = "192.168.47.11"

MOCK_AVAILABLE_CAS = ['WIN-GG7JP259HMQ.nilsca.com\\nilsca-WIN-GG7JP259HMQ-CA',
                      'CA03.nilsca.com\\nilsca-CA03-CA']
MOCK_CA_TEMPLATES = ["User", "SmartcardLogon", "ApprovalRequired"]

CONF = {MS_ATTR.HOSTNAME: MY_CA_NAME,
        MS_ATTR.PORT: 50061,
        MS_ATTR.HTTP_PROXY: "0",
        MS_ATTR.CA: "CA03.nilsca.com\\nilsca-CA03-CA"}

IMPORTFILE = "tests/testdata/import.oath"
IMPORTFILE_GPG = "tests/testdata/import.oath.asc"
IMPORTFILE2 = "tests/testdata/empty.oath"
IMPORTPSKC = "tests/testdata/pskc-aes.xml"
IMPORTPSKC_PASS = "tests/testdata/pskc-password.xml"
PSK_HEX = "12345678901234567890123456789012"
YUBICOFILE = "tests/testdata/yubico-oath.csv"
YUBICOFILE_LONG = "tests/testdata/yubico-oath-long.csv"
OTPKEY = "3132333435363738393031323334353637383930"
OTPKEY2 = "010fe88d31948c0c2e3258a4b0f7b11956a258ef"


def test_pack_serials():
    from privacyidea.api.token import _pack_serials
    # Everything fits: no drop, no marker.
    assert _pack_serials(["TOK00001", "TOK00002"], 40) == ("TOK00001,TOK00002", 0)
    # Only whole serials are packed - the third would overflow, so it and the
    # rest are reported as dropped rather than chopped mid-serial.
    packed, dropped = _pack_serials(["AAAA", "BBBB", "CCCC"], 9)
    assert packed == "AAAA,BBBB"
    assert dropped == 1
    # A single serial longer than the limit fits nothing.
    assert _pack_serials(["WAYTOOLONG"], 4) == ("", 1)
    # Empty input.
    assert _pack_serials([], 40) == ("", 0)


class API000TokenAdminRealmList(MyApiTestCase):

    def setUp(self):
        super(API000TokenAdminRealmList, self).setUp()
        self.setUp_user_realms()
        self.setUp_user_realm2()

        # create tokens
        init_token({"otpkey": self.otpkey}, tokenrealms=[self.realm1])

        init_token({"otpkey": self.otpkey}, tokenrealms=[self.realm2])

    def request_denied_assert_403(self, url, data: dict, auth_token, method='POST'):
        with self.app.test_request_context(url,
                                           method=method,
                                           data=data if method == 'POST' else None,
                                           query_string=data if method == 'GET' else None,
                                           headers={'Authorization': auth_token}):
            res = self.app.full_dispatch_request()
            self.assertEqual(403, res.status_code, res.json)
            self.assertEqual(res.json["result"]["error"]["code"], 303)
            return res.json

    def request_assert_200(self, url, data: dict, auth_token, method='POST'):
        with self.app.test_request_context(url,
                                           method=method,
                                           data=data if method == 'POST' else None,
                                           query_string=data if method == 'GET' else None,
                                           headers={'Authorization': auth_token}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res.json)
            self.assertTrue(res.json["result"]["status"])
            return res.json

    def test_01_test_two_tokens(self):
        with self.app.test_request_context('/token/',
                                           method='GET',
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            # we have two tokens
            self.assertEqual(2, result.get("value").get("count"))

        # admin is allowed to see realm1
        set_policy(name="pol-realm1", scope=SCOPE.ADMIN, action=PolicyAction.TOKENLIST, adminuser=self.testadmin,
                   realm=self.realm1)

        # admin is allowed to list all realms
        set_policy(name="pol-all-realms", scope=SCOPE.ADMIN, action=PolicyAction.TOKENLIST, adminuser=self.testadmin)

        # admin is allowed to only init, not list
        set_policy(name="pol-only-init", scope=SCOPE.ADMIN, action="enrollHOTP")

        with self.app.test_request_context('/token/',
                                           method='GET',
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            # we have two tokens
            self.assertEqual(2, result.get("value").get("count"))

        # Disable to be allowed to list all realms
        enable_policy("pol-all-realms", False)

        with self.app.test_request_context('/token/',
                                           method='GET',
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            # we have one token
            self.assertEqual(1, result.get("value").get("count"))
            # The token is in realm1
            self.assertEqual(self.realm1,
                             result.get("value").get("tokens")[0].get("realms")[0])

        # Disable to be allowed to list realm1
        enable_policy("pol-realm1", False)

        with self.app.test_request_context('/token/',
                                           method='GET',
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            # we have no tokens
            self.assertEqual(0, result.get("value").get("count"))

        delete_policy("pol-realm1")
        delete_policy("pol-all-realms")
        delete_policy("pol-only-init")

    def test_02_two_resolver_in_realm_policy_condition(self):
        self.setUp_user_realms()
        self.setUp_user_realm2()
        # add a second resolver to the realm
        save_resolver({"resolver": self.resolvername2,
                       "type": "passwdresolver",
                       "fileName": PWFILE2})
        added, failed = set_realm(self.realm1,
                                  [
                                      {'name': self.resolvername1},
                                      {'name': self.resolvername2}])
        self.assertEqual(len(failed), 0)
        self.assertEqual(len(added), 2)

        # create token delete policy for "testadmin" on resolver1
        set_policy(name="pol-reso1",
                   scope=SCOPE.ADMIN,
                   action=','.join([PolicyAction.DELETE, PolicyAction.ASSIGN, PolicyAction.UNASSIGN,
                                    PolicyAction.DISABLE, PolicyAction.ENABLE, PolicyAction.AUDIT]),
                   adminuser=self.testadmin,
                   realm=self.realm1,
                   resolver=self.resolvername1)

        # create tokens for users in resolver 1 and 2
        t1 = init_token({'type': 'spass'}, user=User(login='franzi',
                                                     resolver=self.resolvername2,
                                                     realm=self.realm1))
        t2 = init_token({'type': 'spass'})
        token_no_user = init_token({'type': 'spass'})
        token_only_realm = init_token({'type': 'spass', 'realm': self.realm2})

        # assigning a token to a user from resolver2 should fail
        with self.app.test_request_context('/token/assign',
                                           method='POST',
                                           data={"serial": t2.token.serial,
                                                 "user": "franzi",
                                                 "realm": self.realm1},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertEqual(403, res.status_code, res.data)
            result = res.json.get("result")
            self.assertEqual(303, result.get('error').get('code'), result)
            self.assertIsNone(t2.token.first_owner, t2.token.first_owner)
        # check the audit log for a failed entry
        entry = self.find_most_recent_audit_entry(action='*/token/assign')
        self.assertFalse(entry['success'], entry)
        self.assertIn('Admin actions are defined, but the action assign', entry['info'], entry)

        # assigning the same token to a user from resolver1 should work
        with self.app.test_request_context('/token/assign',
                                           method='POST',
                                           data={"serial": t2.token.serial,
                                                 "user": "nönäscii",
                                                 "realm": self.realm1},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res.data)
            result = res.json.get("result")
            self.assertTrue(result.get("value"), result)
            self.assertIsNotNone(t2.token.first_owner)
        # check the audit log for a  successful entry
        entry = self.find_most_recent_audit_entry(action='*/token/assign')
        self.assertTrue(entry['success'], entry)
        self.assertIn('pol-reso1', entry['policies'], entry)

        remove_token(t2.token.serial)

        # assigning a token from another realm to a user from my resolver should fail
        with self.app.test_request_context('/token/assign',
                                           method='POST',
                                           data={"serial": token_only_realm.get_serial(),
                                                 "user": "nönäscii",
                                                 "realm": self.realm1},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertEqual(403, res.status_code, res.data)
            result = res.json.get("result")
            self.assertEqual(303, result.get('error').get('code'), result)
            self.assertIsNone(token_only_realm.token.first_owner, token_only_realm.token.first_owner)
        # check the audit log for a failed entry
        entry = self.find_most_recent_audit_entry(action='*/token/assign')
        self.assertFalse(entry['success'], entry)
        self.assertIn('Admin actions are defined, but the action assign', entry['info'], entry)

        # unassign a token from a user in resolver2 should fail
        with self.app.test_request_context('/token/unassign',
                                           method='POST',
                                           data={"serial": t1.token.serial},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertEqual(res.status_code, 403, res)
            result = res.json.get("result")
            self.assertEqual(result.get('error').get('code'), 303, result)

        t2 = init_token({'type': 'spass'}, user=User(login='nönäscii',
                                                     resolver=self.resolvername1,
                                                     realm=self.realm1))
        # unassign a token from a user in resolver1 should work
        with self.app.test_request_context('/token/unassign',
                                           method='POST',
                                           data={"serial": t2.token.serial},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertEqual(res.status_code, 200, res)
            result = res.json.get("result")
            self.assertTrue(result.get("value"), result)
            self.assertIsNone(t2.token.first_owner)

        remove_token(t2.token.serial)

        # disabling an active token from a user from resolver2 should fail
        with self.app.test_request_context('/token/disable/{0!s}'.format(t1.token.serial),
                                           method='POST',
                                           data={},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertEqual(res.status_code, 403, res)
            result = res.json.get("result")
            self.assertEqual(result.get('error').get('code'), 303, result)

        # disabling an active token from a user from resolver1 should work
        t2 = init_token({'type': 'spass'}, user=User(login='nönäscii',
                                                     resolver=self.resolvername1,
                                                     realm=self.realm1))
        with self.app.test_request_context('/token/disable/{0!s}'.format(t2.token.serial),
                                           method='POST',
                                           data={},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertEqual(res.status_code, 200, res)
            result = res.json.get("result")
            self.assertTrue(result.get('value'), result)
            self.assertFalse(t2.is_active())

        remove_token(t2.token.serial)

        # disabling an active token from no user should fail
        with self.app.test_request_context('/token/disable/{0!s}'.format(token_no_user.token.serial),
                                           method='POST',
                                           data={},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertEqual(res.status_code, 403, res)
            result = res.json.get("result")
            self.assertEqual(result.get('error').get('code'), 303, result)

        # enable an inactive token from a user from resolver2 should fail
        t1.enable(enable=False)
        with self.app.test_request_context('/token/enable/{0!s}'.format(t1.token.serial),
                                           method='POST',
                                           data={},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertEqual(res.status_code, 403, res)
            result = res.json.get("result")
            self.assertEqual(result.get('error').get('code'), 303, result)

        # enable an inactive token from a user from resolver1 should work
        t2 = init_token({'type': 'spass'}, user=User(login='nönäscii',
                                                     resolver=self.resolvername1,
                                                     realm=self.realm1))
        t2.enable(enable=False)
        with self.app.test_request_context('/token/enable/{0!s}'.format(t2.token.serial),
                                           method='POST',
                                           data={},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertEqual(res.status_code, 200, res)
            result = res.json.get("result")
            self.assertTrue(result.get('value'), result)
            self.assertTrue(t2.is_active())

        # enable an inactive token from no user should fail
        token_no_user.enable(enable=False)
        with self.app.test_request_context('/token/enable/{0!s}'.format(token_no_user.token.serial),
                                           method='POST',
                                           data={},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertEqual(res.status_code, 403, res)
            result = res.json.get("result")
            self.assertEqual(result.get('error').get('code'), 303, result)

        # token delete should fail for a token assigned to a user from resolver2
        with self.app.test_request_context('/token/{0!s}'.format(t1.token.serial),
                                           method='DELETE',
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertEqual(res.status_code, 403, res)
            result = res.json.get("result")
            self.assertEqual(result.get('error').get('code'), 303, result)

        # token delete should work for a token assigned to a user from resolver1
        with self.app.test_request_context('/token/{0!s}'.format(t2.token.serial),
                                           method='DELETE',
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertEqual(res.status_code, 200, res)
            result = res.json.get("result")
            self.assertTrue(result.get('value'), result)
            self.assertFalse(token_exist(t2.token.serial))

        # token delete should fail for a token assigned to no user
        with self.app.test_request_context('/token/{0!s}'.format(token_no_user.token.serial),
                                           method='DELETE',
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertEqual(res.status_code, 403, res)
            result = res.json.get("result")
            self.assertEqual(result.get('error').get('code'), 303, result)

        # cleanup
        remove_token(t1.token.serial)
        delete_policy("pol-reso1")

    def test_03_helpdesk_realm_condition(self):
        self.setUp_user_realms()
        self.setUp_user_realm2()
        self.setUp_user_realm3()

        # create token policy for "testadmin" on realm1 and realm3
        set_policy(name="pol-reso1",
                   scope=SCOPE.ADMIN,
                   action=','.join([PolicyAction.DELETE, PolicyAction.ASSIGN, PolicyAction.UNASSIGN,
                                    PolicyAction.DISABLE, PolicyAction.ENABLE, PolicyAction.TOKENREALMS]),
                   adminuser=self.testadmin,
                   realm=[self.realm1, self.realm3])

        # create tokens
        t1 = init_token({'type': 'spass'}, user=User(login='nönäscii',
                                                     realm=self.realm1))
        t2 = init_token({'type': 'spass'}, user=User(login='hans',
                                                     realm=self.realm2))
        t3 = init_token({'type': 'spass'})

        # disable token from realm1 should work
        self.request_assert_200(f"/token/disable/{t1.get_serial()}", {}, self.at, 'POST')

        # disable token from realm2 should fail
        self.request_denied_assert_403(f"/token/disable/{t2.get_serial()}", {}, self.at, 'POST')

        # assign user from realm1 should work
        data = {"serial": t3.get_serial(), "user": "nönäscii", "realm": self.realm1}
        self.request_assert_200("/token/assign", data, self.at, 'POST')
        # unassign user from realm1 should work
        self.request_assert_200("/token/unassign", {"serial": t3.get_serial()}, self.at, 'POST')
        t3.set_realms([], add=False)

        # assign / unassign user from realm2 should fail
        self.request_denied_assert_403("/token/unassign", {"serial": t2.get_serial()}, self.at, 'POST')
        # unassign user from t2
        unassign_token(t2.get_serial())
        data = {"serial": t2.get_serial(), "user": "hans", "realm": self.realm2}
        self.request_denied_assert_403("/token/assign", data, self.at, 'POST')
        # assign user again
        assign_token(t2.get_serial(), user=User(login='hans', realm=self.realm2))

        # set realm1 to token in another realm shall fail (no exception)
        self.request_denied_assert_403(f"/token/realm/{t2.get_serial()}", {"realms": self.realm1}, self.at, 'POST')
        t2_realms = t2.get_realms()
        self.assertNotIn(self.realm1, t2_realms)
        self.assertIn(self.realm2, t2_realms)

        # set realm2 to a token in no realm shall not work
        self.request_denied_assert_403(f"/token/realm/{t3.get_serial()}", {"realms": self.realm2}, self.at,
                                       'POST')
        # check realm is not set
        t3_realms = t3.get_realms()
        self.assertEqual(0, len(t3_realms))
        self.assertNotIn(self.realm2, t3_realms)

        # set realm1 to token without realm shall not work
        self.request_denied_assert_403(f"/token/realm/{t3.get_serial()}", {"realms": f"{self.realm1},{self.realm3}"},
                                       self.at, 'POST')
        t3_realms = t3.get_realms()
        self.assertEqual(0, len(t3_realms))

        # set realm3 to a token in realm1 shall work
        self.request_assert_200(f"/token/realm/{t1.get_serial()}", {"realms": f"{self.realm3},{self.realm1}"}, self.at,
                                'POST')

        # set realm2 to a token in realm 1 shall fail: realm2 is not set, realm1 is kept due to user and realm3 is removed
        self.request_assert_200(f"/token/realm/{t1.get_serial()}", {"realms": self.realm2}, self.at, 'POST')
        # check realm is not set
        t1_realms = t1.get_realms()
        self.assertIn(self.realm1, t1_realms)
        self.assertNotIn(self.realm2, t1_realms)
        self.assertNotIn(self.realm3, t1_realms)

        delete_policy("pol-reso1")

    def test_3a_admin_with_two_realms(self):
        # Testing that an admin can see tokens of two realms, if the policy allows him to see token of one realm
        self.setUp_user_realm4_with_2_resolvers()
        self.setUp_user_realm3()
        set_policy("policy", scope=SCOPE.ADMIN, action=PolicyAction.TOKENLIST, realm=self.realm4,
                   resolver=self.resolvername1)
        user1 = User("cornelius", self.realm4, self.resolvername1)
        user3 = User("cornelius", self.realm3)

        # create some tokens
        # token in realm4 and no user
        init_token(param={'serial': 'SPAS01', 'type': 'spass', 'realm': self.realm4})
        # user in realm4, token in default realm
        init_token(param={'serial': 'SPAS02', 'type': 'spass'})
        # user in realm3, token in default realm
        init_token(param={'serial': 'SPAS03', 'type': 'spass'})
        # user in realm3, token in realm 4
        init_token(param={'serial': 'SPAS04', 'type': 'spass', 'realm': self.realm4})
        assign_token(user=user1, serial="SPAS02")
        assign_token(user=user3, serial="SPAS03")
        assign_token(user=user3, serial="SPAS04")
        with self.app.test_request_context('/token/',
                                           method='GET',
                                           data={"genkey": 1},
                                           headers={
                                               'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            data = json.loads(res.data.decode("utf-8"))
            self.assertTrue(res.status_code == 200, res)
            self.assertEqual(3, len(data['result']['value']['tokens']), data)
            # The admin is allowed to see the tokens in realm4
            self.assertIn("SPAS01", [t['serial'] for t in data['result']['value']['tokens']], data)
            self.assertIn("SPAS02", [t['serial'] for t in data['result']['value']['tokens']], data)
            self.assertIn("SPAS04", [t['serial'] for t in data['result']['value']['tokens']], data)
            self.assertNotIn("SPAS03", [t['serial'] for t in data['result']['value']['tokens']], data)

        remove_token("SPAS01")
        remove_token("SPAS02")
        remove_token("SPAS03")
        remove_token("SPAS04")
        delete_policy("policy")

    def test_04_init_token_with_container(self):
        self.setUp_user_realms()
        self.setUp_user_realm3()
        container_serial = init_container({"type": "generic", "user": "hans", "realm": self.realm1})["container_serial"]
        container = find_container_by_serial(container_serial)

        set_policy("policy", scope=SCOPE.ADMIN, action="enrollHOTP", realm=self.realm1)

        # token owner = container owner
        self.request_assert_200("/token/init", {"type": "hotp", "genkey": True, "user": "hans",
                                                "realm": self.realm1, "container_serial": container_serial},
                                self.at, "POST")

        # Token owner != container owner
        # Allowed: both in realm1
        self.request_assert_200("/token/init", {"type": "hotp", "genkey": True, "user": "selfservice",
                                                "realm": self.realm1, "container_serial": container_serial},
                                self.at, "POST")
        # Denied: token in different realm
        self.request_denied_assert_403("/token/init", {"type": "hotp", "genkey": True, "user": "corny",
                                                       "realm": self.realm3, "container_serial": container_serial},
                                       self.at, "POST")

        # no token owner, but container owner
        self.request_denied_assert_403("/token/init", {"type": "hotp", "genkey": True,
                                                       "container_serial": container_serial},
                                       self.at, "POST")

        # Init token allowed, but can not add container from different realm
        container.remove_user(User(login="hans", realm=self.realm1))
        container.add_user(User(login="corny", realm=self.realm3))
        result = self.request_assert_200("/token/init", {"type": "hotp", "genkey": True, "user": "hans",
                                                         "realm": self.realm1, "container_serial": container_serial},
                                         self.at, "POST")
        self.assertIsNone(find_container_for_token(result["detail"]["serial"]))

        # no container owner but token_owner
        container.remove_user(User(login="corny", realm=self.realm3))
        result = self.request_assert_200("/token/init", {"type": "hotp", "genkey": True, "user": "hans",
                                                         "realm": self.realm1, "container_serial": container_serial},
                                         self.at, "POST")
        self.assertIsNone(find_container_for_token(result["detail"]["serial"]))

        delete_policy("policy")

    def test_05_helpdesk_bulk_delete(self):
        # helpdesk is allowed to manage realm1
        set_policy(name="policy", scope=SCOPE.ADMIN, action=PolicyAction.DELETE, realm=self.realm1)

        # create tokens
        token1 = init_token({"type": "hotp", "genkey": True, "realm": self.realm1})
        token2 = init_token({"type": "hotp", "genkey": True, "realm": self.realm2})
        token3 = init_token({"type": "hotp", "genkey": True, "realm": self.realm1})
        token_serials = [token1.get_serial(), token2.get_serial(), token3.get_serial()]

        csv_serials = ",".join(token_serials)
        result = self.request_assert_200(f"/token/?serial={csv_serials}", {}, self.at, "DELETE")
        result = result.get("result").get("value")
        count_deleted = result.get("count_success")
        self.assertEqual(2, count_deleted)
        failed = result.get("failed")
        self.assertFalse(failed)
        unauthorized = result.get("unauthorized")
        self.assertEqual(1, len(unauthorized))
        self.assertEqual(token2.get_serial(), unauthorized[0])
        self.assertRaises(ResourceNotFoundError, get_tokens_from_serial_or_user, token1.get_serial(), None)
        self.assertEqual(1, len(get_tokens_from_serial_or_user(token2.get_serial(), None)))
        self.assertRaises(ResourceNotFoundError, get_tokens_from_serial_or_user, token3.get_serial(), None)

        delete_policy("policy")

    def test_06_helpdesk_bulk_unassign(self):
        set_policy(name="policy", scope=SCOPE.ADMIN, action=PolicyAction.UNASSIGN, realm=self.realm1)

        token1 = init_token({"type": "hotp"}, user=User("cornelius", self.realm1))
        token2 = init_token({"type": "hotp"}, user=User("hans", self.realm2))
        token_serials = [token1.get_serial(), token2.get_serial()]

        self.assertIsNotNone(token1.user)
        self.assertIsNotNone(token2.user)
        with self.app.test_request_context('/token/unassign',
                                           method='POST',
                                           data=json.dumps({"serials": token_serials}),
                                           headers={'Authorization': self.at,
                                                    'Content-Type': 'application/json'}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res.json)
            result = res.json.get("result").get("value")
            count_unassigned = result.get("count_success")
            self.assertEqual(1, count_unassigned, res.json)
            failed = result.get("failed")
            self.assertEqual(0, len(failed), failed)
            # One token is in a realm that is not allowed for the user
            unauthorized = result.get("unauthorized")
            self.assertEqual(1, len(unauthorized))
            self.assertIn(token2.get_serial(), unauthorized)
        self.assertIsNone(token1.user)
        self.assertIsNotNone(token2.user)

        delete_policy("policy")
        remove_token(token1.get_serial())
        remove_token(token2.get_serial())

    def test_07_unassign_edge_cases(self):
        """
        Merging the two inputs serial (csv or single serial) and serials (list or str) should
        work as content-type json and with the default.
        """
        set_policy(name="policy", scope=SCOPE.ADMIN, action=PolicyAction.UNASSIGN, realm=self.realm1)
        user = User("cornelius", self.realm1)
        token1 = init_token({"type": "hotp"}, user=user)
        self.assertIsNotNone(token1.user)
        wrong_serial1 = "FANTASYSERIAL"
        token_serials = [token1.get_serial(), wrong_serial1]
        # JSON
        csv_list: str = "DOESNOTEXIST, THISNEITHER"
        data = json.dumps({"serials": token_serials, "serial": csv_list})
        with self.app.test_request_context('/token/unassign',
                                           method='POST',
                                           data=data,
                                           headers={'Authorization': self.at,
                                                    'Content-Type': 'application/json'}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res.json)
            result = res.json.get("result").get("value")
            # The only real, processable serial is the one of token1
            count_unassigned = result.get("count_success")
            self.assertEqual(1, count_unassigned, result)
            failed = result.get("failed")
            self.assertEqual(3, len(failed), failed)
            self.assertIn("DOESNOTEXIST", failed)
            self.assertIn("THISNEITHER", failed)
            self.assertIn("FANTASYSERIAL", failed)
            # The other 3 are unauthorized because they are not in realm1
            unauthorized = result.get("unauthorized")
            self.assertEqual(0, len(unauthorized))
            self.assertIsNone(token1.user)

        # No JSON
        assign_token(token1.get_serial(), user)
        token_serials = f"{token1.get_serial()}, {wrong_serial1}"
        data = {"serials": token_serials, "serial": csv_list}
        with self.app.test_request_context('/token/unassign',
                                           method='POST',
                                           data=data,
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res.json)
            result = res.json.get("result").get("value")
            # The only real, processable serial is the one of token1
            count_unassigned = result.get("count_success")
            self.assertEqual(1, count_unassigned, result)
            failed = result.get("failed")
            self.assertEqual(3, len(failed), failed)
            self.assertIn("DOESNOTEXIST", failed)
            self.assertIn("THISNEITHER", failed)
            self.assertIn("FANTASYSERIAL", failed)
            # The other 3 are unauthorized because they are not in realm1
            unauthorized = result.get("unauthorized")
            self.assertEqual(0, len(unauthorized))
            self.assertIsNone(token1.user)

        delete_policy("policy")
        remove_token(token1.get_serial())

    def test_08_helpdesk_copy_token_realm_scope(self):
        """
        A helpdesk admin restricted to realm1 can only copy between tokens of realm1. Both the
        source and the destination token have to be in an allowed realm.
        """
        set_policy(name="policy", scope=SCOPE.ADMIN,
                   action=f"{PolicyAction.COPYTOKENUSER},{PolicyAction.COPYTOKENPIN}", realm=self.realm1)

        own_realm_source = init_token({"type": "hotp"}, user=User("cornelius", self.realm1))
        own_realm_target = init_token({"type": "hotp"}, tokenrealms=[self.realm1])
        other_realm = init_token({"type": "hotp"}, user=User("hans", self.realm2))

        # Reading the owner of a token in realm2 is not allowed
        self.request_denied_assert_403("/token/copyuser", {"from": other_realm.get_serial(),
                                                           "to": own_realm_target.get_serial()}, self.at)
        self.assertIsNone(own_realm_target.user)

        # Writing the owner onto a token in realm2 is not allowed either
        self.request_denied_assert_403("/token/copyuser", {"from": own_realm_source.get_serial(),
                                                           "to": other_realm.get_serial()}, self.at)
        self.assertEqual("hans", other_realm.user.login)

        # The same applies to the PIN
        self.request_denied_assert_403("/token/copypin", {"from": other_realm.get_serial(),
                                                          "to": own_realm_target.get_serial()}, self.at)
        self.request_denied_assert_403("/token/copypin", {"from": own_realm_source.get_serial(),
                                                          "to": other_realm.get_serial()}, self.at)

        # Both tokens in realm1 are copied
        self.request_assert_200("/token/copypin", {"from": own_realm_source.get_serial(),
                                                   "to": own_realm_target.get_serial()}, self.at)
        self.request_assert_200("/token/copyuser", {"from": own_realm_source.get_serial(),
                                                    "to": own_realm_target.get_serial()}, self.at)
        self.assertEqual("cornelius", get_one_token(serial=own_realm_target.get_serial()).user.login)

        delete_policy("policy")
        for token in (own_realm_source, own_realm_target, other_realm):
            remove_token(token.get_serial())

    def test_08b_copy_onto_a_token_of_the_unassigned_pool(self):
        """
        A token without an owner and without realms belongs to no realm yet, so a realm
        restricted admin may copy onto it, just as they may assign a user to it.
        """
        set_policy(name="policy", scope=SCOPE.ADMIN, realm=self.realm1,
                   action=f"{PolicyAction.COPYTOKENUSER},{PolicyAction.COPYTOKENPIN}")

        source = init_token({"type": "hotp"}, user=User("cornelius", self.realm1))
        for action in ["copypin", "copyuser"]:
            unassigned = init_token({"type": "hotp"})
            self.request_assert_200(f"/token/{action}", {"from": source.get_serial(),
                                                         "to": unassigned.get_serial()}, self.at)
            remove_token(unassigned.get_serial())

        # A token that carries a realm of its own is still checked against it
        other_realm = init_token({"type": "hotp"}, tokenrealms=[self.realm2])
        self.request_denied_assert_403("/token/copyuser", {"from": source.get_serial(),
                                                           "to": other_realm.get_serial()}, self.at)

        delete_policy("policy")
        remove_token(source.get_serial())
        remove_token(other_realm.get_serial())

    def test_08c_copy_user_of_a_token_without_owner(self):
        """
        A source token without an owner has nothing to copy and is rejected instead of
        failing while the owner is read.
        """
        source = init_token({"type": "hotp"})
        target = init_token({"type": "hotp"})
        with self.app.test_request_context("/token/copyuser", method="POST",
                                           data={"from": source.get_serial(),
                                                 "to": target.get_serial()},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertEqual(400, res.status_code, res.json)
            self.assertIn("no owner", res.json["result"]["error"]["message"])
        remove_token(source.get_serial())
        remove_token(target.get_serial())

    def test_09_copy_token_unknown_serial_keeps_token_error(self):
        """
        A serial that does not resolve to exactly one token is reported by the copy function
        itself, not by the policy check.
        """
        source = init_token({"type": "hotp"}, user=User("cornelius", self.realm1))

        for url, data, error_code in [("/token/copypin", {"from": "DOESNOTEXIST", "to": source.get_serial()}, 1016),
                                      ("/token/copypin", {"from": source.get_serial(), "to": "DOESNOTEXIST"}, 1017),
                                      ("/token/copyuser", {"from": "DOESNOTEXIST", "to": source.get_serial()}, 1016),
                                      ("/token/copyuser", {"from": source.get_serial(), "to": "DOESNOTEXIST"}, 1017)]:
            with self.app.test_request_context(url, method="POST", data=data,
                                               headers={'Authorization': self.at}):
                res = self.app.full_dispatch_request()
                self.assertEqual(400, res.status_code, res.json)
                self.assertEqual(error_code, res.json["result"]["error"]["code"], res.json)

        # A missing serial parameter is rejected before the copy is attempted
        for url in ["/token/copypin", "/token/copyuser"]:
            with self.app.test_request_context(url, method="POST", data={"from": source.get_serial()},
                                               headers={'Authorization': self.at}):
                res = self.app.full_dispatch_request()
                self.assertEqual(400, res.status_code, res.json)
                self.assertIn("'to'", res.json["result"]["error"]["message"])

        remove_token(source.get_serial())

    def test_10_lost_token_realm_scope(self):
        """
        The losttoken right is checked against the realms of the lost token, so a helpdesk
        admin restricted to realm1 can not start the process for a token of realm2.
        """
        set_policy(name="policy", scope=SCOPE.ADMIN, action=PolicyAction.LOSTTOKEN, realm=self.realm1)

        own_realm = init_token({"type": "hotp"}, user=User("cornelius", self.realm1))
        other_realm = init_token({"type": "hotp"}, user=User("hans", self.realm2))

        self.request_denied_assert_403(f"/token/lost/{other_realm.get_serial()}", {}, self.at)
        self.assertFalse(token_exist(f"lost{other_realm.get_serial()}"))

        self.request_assert_200(f"/token/lost/{own_realm.get_serial()}", {}, self.at)
        self.assertTrue(token_exist(f"lost{own_realm.get_serial()}"))

        delete_policy("policy")
        for serial in [own_realm.get_serial(), other_realm.get_serial(),
                       f"lost{own_realm.get_serial()}"]:
            remove_token(serial)

    def test_11_lost_token_never_adopts_an_existing_token(self):
        """
        The replacement is always a newly created token. A token that already occupies the
        derived serial keeps its owner, its realms and its type.
        """
        lost = init_token({"type": "hotp"}, user=User("hans", self.realm2))
        bystander = init_token({"type": "pw", "otpkey": "bystandersecret",
                                "serial": f"lost{lost.get_serial()}"},
                               user=User("cornelius", self.realm1))

        result = self.request_assert_200(f"/token/lost/{lost.get_serial()}", {}, self.at)
        replacement_serial = result.get("result").get("value").get("serial")
        self.assertNotEqual(bystander.get_serial(), replacement_serial)

        # The bystander token is untouched
        bystander = get_one_token(serial=bystander.get_serial())
        self.assertEqual("cornelius", bystander.user.login)
        self.assertEqual([self.realm1], bystander.token.get_realms())

        # The replacement belongs to the owner of the lost token
        replacement = get_one_token(serial=replacement_serial)
        self.assertEqual("hans", replacement.user.login)
        self.assertEqual("pw", replacement.type)

        for serial in [lost.get_serial(), bystander.get_serial(), replacement_serial]:
            remove_token(serial)

    def test_12_lost_token_twice_disables_the_earlier_replacement(self):
        """
        Running the process again issues a new replacement and disables the one before it, so
        that a password which was handed out earlier can no longer be used.
        """
        lost = init_token({"type": "hotp"}, user=User("cornelius", self.realm1))

        first = self.request_assert_200(f"/token/lost/{lost.get_serial()}", {}, self.at)
        second = self.request_assert_200(f"/token/lost/{lost.get_serial()}", {}, self.at)
        first_serial = first.get("result").get("value").get("serial")
        second_serial = second.get("result").get("value").get("serial")

        # Each run creates its own token, so neither password overwrites the other
        self.assertEqual(f"lost{lost.get_serial()}", first_serial)
        self.assertEqual(f"lost{lost.get_serial()}_2", second_serial)
        self.assertNotEqual(first.get("result").get("value").get("password"),
                            second.get("result").get("value").get("password"))

        # Only the latest replacement can be used
        self.assertFalse(get_one_token(serial=first_serial).token.active)
        self.assertTrue(get_one_token(serial=second_serial).token.active)
        self.assertEqual(lost.get_serial(),
                         get_one_token(serial=second_serial).get_tokeninfo(LOST_TOKEN_FOR))

        for serial in [lost.get_serial(), first_serial, second_serial]:
            remove_token(serial)

    def test_12c_lost_token_leaves_a_foreign_replacement_alone(self):
        """
        Only the replacements of the same lost token are disabled, not those issued for another
        token of the same user.
        """
        first_lost = init_token({"type": "hotp"}, user=User("cornelius", self.realm1))
        second_lost = init_token({"type": "hotp"}, user=User("cornelius", self.realm1))

        first = self.request_assert_200(f"/token/lost/{first_lost.get_serial()}", {}, self.at)
        second = self.request_assert_200(f"/token/lost/{second_lost.get_serial()}", {}, self.at)
        first_serial = first.get("result").get("value").get("serial")
        second_serial = second.get("result").get("value").get("serial")

        self.assertTrue(get_one_token(serial=first_serial).token.active)
        self.assertTrue(get_one_token(serial=second_serial).token.active)

        for serial in [first_lost.get_serial(), second_lost.get_serial(),
                       first_serial, second_serial]:
            remove_token(serial)

    def test_12b_lost_token_serial_fits_the_database_column(self):
        """
        The derived serial stays within the length of the serial column, also when a suffix
        is added for an already taken one.
        """
        max_length = Token.__table__.c.serial.type.length
        long_serial = "L" * (max_length - len("lost"))
        lost = init_token({"type": "hotp", "serial": long_serial},
                          user=User("cornelius", self.realm1))

        serials = []
        for _run in range(2):
            result = self.request_assert_200(f"/token/lost/{lost.get_serial()}", {}, self.at)
            serial = result.get("result").get("value").get("serial")
            self.assertLessEqual(len(serial), max_length, serial)
            self.assertTrue(token_exist(serial), serial)
            serials.append(serial)
        self.assertNotEqual(serials[0], serials[1])

        remove_token(lost.get_serial())
        for serial in serials:
            remove_token(serial)

    def test_12d_lost_token_with_an_explicitly_requested_serial(self):
        """
        A serial that is passed to the lib function has to be free as well, because the
        replacement is always a new token, and it is linked and activated like any other.
        """
        lost = init_token({"type": "hotp"}, user=User("cornelius", self.realm1))
        occupied = init_token({"type": "pw", "otpkey": "occupied", "serial": "REPLACEMENT01"},
                              user=User("hans", self.realm2))

        # The occupied serial is rejected instead of being taken over
        self.assertRaises(TokenAdminError, lost_token, lost.get_serial(),
                          new_serial=occupied.get_serial())
        occupied = get_one_token(serial=occupied.get_serial())
        self.assertEqual("hans", occupied.user.login)

        # A free serial is used and linked to the lost token
        lost_token(lost.get_serial(), new_serial="REPLACEMENT02")
        replacement = get_one_token(serial="REPLACEMENT02")
        self.assertTrue(replacement.token.active)
        self.assertEqual(lost.get_serial(), replacement.get_tokeninfo(LOST_TOKEN_FOR))

        for serial in [lost.get_serial(), occupied.get_serial(), "REPLACEMENT02"]:
            remove_token(serial)

    def test_13_lost_token_with_occupied_serial_of_other_type(self):
        """
        A token of a different type at the derived serial does not break the process, because
        no attempt is made to initialize that token.
        """
        lost = init_token({"type": "hotp"}, user=User("cornelius", self.realm1))
        blocker = init_token({"type": "hotp", "serial": f"lost{lost.get_serial()}"})

        result = self.request_assert_200(f"/token/lost/{lost.get_serial()}", {}, self.at)
        replacement_serial = result.get("result").get("value").get("serial")
        self.assertEqual(f"lost{lost.get_serial()}_2", replacement_serial)
        self.assertEqual("hotp", get_one_token(serial=blocker.get_serial()).type)

        for serial in [lost.get_serial(), blocker.get_serial(), replacement_serial]:
            remove_token(serial)


class APIEnrollmentCacheHeaderTestCase(MyApiTestCase):
    """
    The response of an enrollment carries the token seed, so it is marked "no-store" rather
    than the "no-cache" every other response gets.
    """

    def test_01_token_init_is_no_store(self):
        with self.app.test_request_context('/token/init',
                                           method='POST',
                                           data={"type": "hotp", "genkey": 1,
                                                 "serial": "NOSTORE01"},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res.data)
            # The seed really is in this response, which is what the header is about
            self.assertIn("googleurl", res.json.get("detail"), res.json.get("detail"))
            self.assertEqual("no-store", res.headers.get("Cache-Control"), res.headers)

    def test_02_other_endpoints_stay_no_cache(self):
        with self.app.test_request_context('/token/',
                                           method='GET',
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res.data)
            self.assertEqual("no-cache", res.headers.get("Cache-Control"), res.headers)


class APIAttestationTestCase(MyApiTestCase):
    @pytest.mark.usefixtures("setup_local_ca")
    def test_01_enroll_certificate(self):
        self.setUp_user_realms()
        # Enroll a certificate without a policy
        from .test_lib_tokens_certificate import BOGUS_ATTESTATION, YUBIKEY_ATTEST, YUBIKEY_CSR

        # A bogus attestation certificate will fail!
        with self.app.test_request_context('/token/init',
                                           method='POST',
                                           data={"type": "certificate",
                                                 "request": YUBIKEY_CSR,
                                                 "attestation": BOGUS_ATTESTATION,
                                                 "ca": "localCA"},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            result = res.json.get("result")
            self.assertEqual(400, res.status_code)
            self.assertEqual(10, result.get("error").get("code"))
            self.assertEqual('ERR10: certificate request does not match attestation certificate.',
                             result.get("error").get("message"))

        # If a valid attestation certificate can not be verified due to missing CA path, we will fail.
        from privacyidea.lib.tokens.certificatetoken import ACTION, REQUIRE_ACTIONS
        set_policy(name="pol_verify",
                   scope=SCOPE.ENROLL,
                   action="{0!s}={1!s}".format(ACTION.REQUIRE_ATTESTATION, REQUIRE_ACTIONS.REQUIRE_AND_VERIFY))
        with self.app.test_request_context('/token/init',
                                           method='POST',
                                           data={"type": "certificate",
                                                 "request": YUBIKEY_CSR,
                                                 "attestation": YUBIKEY_ATTEST,
                                                 "ca": "localCA"},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            result = res.json.get("result")
            self.assertEqual(400, res.status_code)
            self.assertEqual(10, result.get("error").get("code"))
            self.assertEqual('ERR10: Failed to verify certificate chain of attestation certificate.',
                             result.get("error").get("message"))

        # The admin enrolls the certificate, so we need an admin policy
        set_policy("pol1", scope=SCOPE.ADMIN,
                   action="{0!s}=tests/testdata/attestation/".format(ACTION.TRUSTED_CA_PATH))
        set_policy("pol2", scope=SCOPE.ADMIN,
                   action="enrollCERTIFICATE")

        # If the attestation certificate matches, and it is trusted, then we succeed.
        with self.app.test_request_context('/token/init',
                                           method='POST',
                                           data={"type": "certificate",
                                                 "request": YUBIKEY_CSR,
                                                 "attestation": YUBIKEY_ATTEST,
                                                 "ca": "localCA"},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            result = res.json.get("result")
            self.assertEqual(200, res.status_code)
            self.assertTrue(result.get("value"))

        delete_policy("pol1")
        delete_policy("pol2")
        delete_policy("pol_verify")


class APITokenTestCase(MyApiTestCase):

    def setUp(self):
        super(APITokenTestCase, self).setUp()
        self.setUp_user_realms()
        self.setUp_user_realm2()

    def _create_temp_token(self, serial):
        with self.app.test_request_context('/token/init',
                                           method='POST',
                                           data={"serial": serial,
                                                 "genkey": 1},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)

    def test_00_init_token(self):
        # hmac is now hotp.
        with self.app.test_request_context('/token/init',
                                           method='POST',
                                           data={"type": "hmac"},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertEqual(400, res.status_code, res)

        with self.app.test_request_context('/token/init',
                                           method='POST',
                                           data={"type": "hotp",
                                                 "otpkey": self.otpkey},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            detail = res.json.get("detail")
            serial = detail.get("serial")
            self.assertTrue(result.get("status"), result)
            self.assertTrue(result.get("value"), result)
            self.assertTrue("value" in detail.get("googleurl"), detail)
            self.assertTrue("OATH" in serial, detail)
            token = get_one_token(serial=serial)
            self.assertIn("creation_date", token.get_tokeninfo(), token)
            remove_token(serial)

        with self.app.test_request_context('/token/init',
                                           method='POST',
                                           data={"type": "hotp",
                                                 "otpkey": self.otpkey,
                                                 "genkey": 0},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            data = res.json
            self.assertTrue(res.status_code == 200, res)
            result = data.get("result")
            detail = data.get("detail")
            self.assertTrue(result.get("status"), result)
            self.assertTrue(result.get("value"), result)
            self.assertTrue("value" in detail.get("googleurl"), detail)
            serial = detail.get("serial")
            self.assertTrue("OATH" in serial, detail)
            remove_token(serial)

        # Init only with realm
        with self.app.test_request_context('/token/init',
                                           method='POST',
                                           data={"type": "hotp",
                                                 "genkey": True,
                                                 "realm": self.realm1},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            data = res.json
            self.assertEqual(200, res.status_code, res)
            result = data.get("result")
            detail = data.get("detail")
            self.assertTrue(result.get("status"), result)
            self.assertTrue(result.get("value"), result)
            self.assertIn("googleurl", detail, detail)
            self.assertIn("value", detail.get("googleurl"), detail)
            serial = detail.get("serial")
            token = get_one_token(serial=serial)
            self.assertIn(self.realm1, token.get_realms())
            self.assertIsNone(token.user)
            token.delete_token()

        container_serial = init_container({"type": "generic"})["container_serial"]
        with self.app.test_request_context('/token/init',
                                           method='POST',
                                           data={"type": "HOTP",
                                                 "otpkey": self.otpkey,
                                                 "pin": "1234",
                                                 "user": "cornelius",
                                                 "realm": self.realm1,
                                                 "container_serial": container_serial},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            data = res.json
            self.assertTrue(res.status_code == 200, res)
            result = data.get("result")
            detail = data.get("detail")
            self.assertTrue(result.get("status"), result)
            self.assertTrue(result.get("value"), result)
            self.assertTrue("value" in detail.get("googleurl"), detail)
            serial = detail.get("serial")
            self.assertTrue("OATH" in serial, detail)
            remove_token(serial)

    def test_01_list_tokens(self):
        init_token({"otpkey": self.otpkey}, tokenkind="hotp")

        # Get all tokens
        with self.app.test_request_context('/token/',
                                           method='GET',
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            tokenlist = result.get("value").get("tokens")
            count = result.get("value").get("count")
            next_tokens = result.get("value").get("next")
            prev = result.get("value").get("prev")
            self.assertTrue(result.get("status"), result)
            self.assertGreaterEqual(len(tokenlist), 1, tokenlist)
            self.assertGreaterEqual(count, 1, result)
            self.assertIsNone(next_tokens, next_tokens)
            self.assertIsNone(prev, prev)
            token0 = tokenlist[0]
            self.assertEqual("", token0.get("username"), token0)
            self.assertEqual(0, token0.get("count"), token0)
            self.assertEqual("hotp", token0.get("tokentype"), token0)
            self.assertEqual(10, token0.get("count_window"), token0)
            self.assertEqual([], token0.get("realms"), token0)
            self.assertEqual("", token0.get("user_realm"), token0)
            self.assertIn("creation_date", token0.get("info"), token0)
            self.assertGreaterEqual(datetime.datetime.now(tz=datetime.timezone.utc),
                                    datetime.datetime.fromisoformat(token0.get("info").get("creation_date")),
                                    token0)

        # get assigned tokens
        with self.app.test_request_context('/token/',
                                           method='GET',
                                           query_string=urlencode({
                                               "assigned": True}),
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            tokenlist = result.get("value").get("tokens")
            # NO token assigned, yet
            self.assertEqual(0, len(tokenlist), tokenlist)

        # get unassigned tokens
        with self.app.test_request_context('/token/',
                                           method='GET',
                                           query_string=urlencode({
                                               "assigned": False}),
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            tokenlist = result.get("value").get("tokens")
            self.assertTrue(len(tokenlist) == 1, len(tokenlist))

        # prepare active tests
        init_token({"serial": "totp1", "genkey": 1}, tokenkind="totp")
        enable_token("totp1", enable=False)
        # get active tokens
        with self.app.test_request_context('/token/',
                                           method='GET',
                                           query_string=urlencode({
                                               "active": True}),
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            tokenlist = result.get("value").get("tokens")
            # NO token assigned, yet
            self.assertTrue(len(tokenlist) == 1, "{0!s}".format(tokenlist))

        # get inactive tokens
        with self.app.test_request_context('/token/',
                                           method='GET',
                                           query_string=urlencode({
                                               "active": False}),
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            tokenlist = result.get("value").get("tokens")
            self.assertTrue(len(tokenlist) == 1, len(tokenlist))
            token0 = tokenlist[0]
            self.assertTrue(token0.get("serial") == "totp1", token0)

        # get all tokens
        with self.app.test_request_context('/token/',
                                           method='GET',
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            tokenlist = result.get("value").get("tokens")
            self.assertTrue(len(tokenlist) == 2, len(tokenlist))

        remove_token(serial="totp1")
        db.session.expunge_all()

        # get tokens with a specific tokeninfo
        with self.app.test_request_context('/token/',
                                           method='GET',
                                           query_string=urlencode({
                                               "assigned": False,
                                               "infokey": "tokenkind",
                                               "infovalue": "hardware"}),
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertEqual(res.status_code, 200)
            result = res.json.get("result")
            tokenlist = result.get("value").get("tokens")
            self.assertEqual(len(tokenlist), 0)

        init_token({"serial": "hw001", "genkey": 1}, tokenkind="hardware")
        # get tokens with a specific tokeninfo
        with self.app.test_request_context('/token/',
                                           method='GET',
                                           query_string=urlencode({
                                               "assigned": False,
                                               "infokey": "tokenkind",
                                               "infovalue": "hardware"}),
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertEqual(res.status_code, 200)
            result = res.json.get("result")
            tokenlist = result.get("value").get("tokens")
            self.assertEqual(len(tokenlist), 1)
        remove_token("hw001")
        db.session.expunge_all()

        # get tokens with specific serials
        hotp_token = init_token({"otpkey": self.otpkey}, tokenkind="hotp")
        totp_token = init_token({"otpkey": self.otpkey}, tokenkind="totp")
        token_serials = ",".join([hotp_token.get_serial(), totp_token.get_serial()])
        with self.app.test_request_context('/token/',
                                           method='GET',
                                           query_string={
                                               "serial": token_serials},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertEqual(res.status_code, 200)
            result = res.json.get("result")
            self.assertEqual(2, result.get("value").get("count"))

        # get tokens of specific types
        spass_token = init_token({"type": "spass"})
        with self.app.test_request_context('/token/',
                                           method='GET',
                                           query_string={"type_list": "hotp,totp"},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertEqual(res.status_code, 200)
            result = res.json.get("result")
            serials = {token["serial"] for token in result.get("value").get("tokens")}
            self.assertTrue({hotp_token.get_serial(), totp_token.get_serial()} <= serials, serials)
            self.assertNotIn(spass_token.get_serial(), serials)
        remove_token(hotp_token.get_serial())
        remove_token(totp_token.get_serial())
        remove_token(spass_token.get_serial())
        db.session.expunge_all()

        # create token in container
        container_serial = init_container({"type": "generic", "user": "hans", "realm": self.realm1})["container_serial"]
        token_in_container = init_token({"otpkey": self.otpkey}, tokenkind="hotp")
        container = find_container_by_serial(container_serial)
        container.add_token(token_in_container)
        # get tokens for container
        with self.app.test_request_context('/token/',
                                           method='GET',
                                           query_string={"container_serial": container.serial},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertEqual(res.status_code, 200)
            result = res.json.get("result")
            tokens = result.get("value").get("tokens")
            self.assertEqual(1, len(tokens))
            self.assertEqual(token_in_container.get_serial(), tokens[0]["serial"])
            self.assertEqual(container.serial, tokens[0]["container_serial"])
        remove_token(token_in_container.get_serial())
        container.delete()

    def test_02_list_tokens_csv(self):
        with self.app.test_request_context('/token/',
                                           method='GET',
                                           query_string=urlencode({"outform": "csv"}),
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            self.assertEqual(res.mimetype, 'text/csv', res)
            self.assertTrue(b"info" in res.data, res.data)
            self.assertTrue(b"username" in res.data, res.data)
            self.assertTrue(b"user_realm" in res.data, res.data)

    def test_03_list_tokens_in_one_realm(self):
        for serial in ["S1", "S2", "S3", "S4"]:
            with self.app.test_request_context('/token/init',
                                               method='POST',
                                               data={"type": "hotp",
                                                     "otpkey": self.otpkey,
                                                     "serial": serial},
                                               headers={'Authorization': self.at}):
                res = self.app.full_dispatch_request()
                self.assertTrue(res.status_code == 200, res)

        # tokens with realm
        for serial in ["R1", "R2"]:
            with self.app.test_request_context('/token/init', method='POST',
                                               data={"type": "hotp",
                                                     "otpkey": self.otpkey,
                                                     "serial": serial,
                                                     "realm": self.realm1},
                                               headers={'Authorization': self.at}):
                res = self.app.full_dispatch_request()
                self.assertTrue(res.status_code == 200, res)

        # list tokens of realm1
        with self.app.test_request_context('/token/',
                                           method='GET',
                                           query_string=urlencode({
                                               "tokenrealm": self.realm1}),
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertEqual(res.status_code, 200, res)
            result = res.json.get("result")
            tokenlist = result.get("value").get("tokens")
            count = result.get("value").get("count")
            self.assertEqual(len(tokenlist), 2, result)
            self.assertEqual(count, 2, result)

        # list tokens, that look a bit like realm1
        search_realm = self.realm1[:-1] + "*"
        with self.app.test_request_context('/token/',
                                           method='GET',
                                           query_string=urlencode({
                                               "tokenrealm": search_realm}),
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            tokenlist = result.get("value").get("tokens")
            count = result.get("value").get("count")
            self.assertTrue(len(tokenlist) == 2, res.data)
            self.assertTrue(count == 2, count)

    def test_04_assign_unassign_token(self):
        # Create a new token instead of using tokens from previous tests, otherwise this test fails
        token = init_token({"type": "hotp", "genkey": True})
        serial = token.get_serial()

        with self.app.test_request_context('/token/assign',
                                           method='POST',
                                           data={"user": "cornelius",
                                                 "realm": self.realm1,
                                                 "serial": serial,
                                                 "pin": "test"},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            self.assertTrue(result.get("value") is True, result)

        # Assign the same token to another user will fail
        with self.app.test_request_context('/token/assign',
                                           method='POST',
                                           data={"user": "shadow",
                                                 "realm": self.realm1,
                                                 "serial": serial},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 400, res)
            result = res.json.get("result")
            error = result.get("error")
            #            self.assertEqual(error.get("message"),
            #                             "ERR1103: Token already assigned to user "
            #                             "User(login='cornelius', realm='realm1', "
            #                             "resolver='resolver1')")
            self.assertRegex(error.get('message'),
                             r"ERR1103: Token already assigned to user "
                             r"User\(login=u?'cornelius', "
                             r"realm=u?'realm1', resolver=u?'resolver1'\)")

        # Now the user tries to assign a foreign token
        with self.app.test_request_context('/auth',
                                           method='POST',
                                           data={"username": "selfservice@realm1",
                                                 "password": "test"}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            self.assertTrue(result.get("status"), res.data)
            # In self.at_user we store the user token
            self.at_user = result.get("value").get("token")

        with self.app.test_request_context('/token/assign',
                                           method='POST',
                                           data={"serial": serial},
                                           headers={'Authorization': self.at_user}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 400, res)
            result = res.json.get("result")
            error = result.get("error")
            self.assertEqual(error.get("message"), "ERR1103: Token already assigned to another user.")

        # Now unassign the token
        with self.app.test_request_context('/token/unassign',
                                           method='POST',
                                           data={"user": "cornelius",
                                                 "realm": self.realm1},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            self.assertTrue(result.get("value") == 1, result)

        # Assign the same token to another user will success
        with self.app.test_request_context('/token/assign',
                                           method='POST',
                                           data={"user": "shadow",
                                                 "realm": self.realm1,
                                                 "serial": serial},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            self.assertTrue(result.get("value") is True, result)

        # Unassign without any arguments will raise a ParameterError
        with self.app.test_request_context('/token/unassign',
                                           method='POST',
                                           data={},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 400, res)

        # assign S3 and S4 to cornelius
        for serial in ("S3", "S4"):
            with self.app.test_request_context('/token/assign',
                                               method='POST',
                                               data={"user": "cornelius",
                                                     "realm": self.realm1,
                                                     "serial": serial,
                                                     "pin": "test"},
                                               headers={'Authorization': self.at}):
                res = self.app.full_dispatch_request()
                self.assertEqual(res.status_code, 200)

        # Check that it worked
        user = User('cornelius', self.realm1)
        tokens = get_tokens_from_serial_or_user(None, user)
        self.assertEqual({t.token.serial for t in tokens}, {"S3", "S4"})

        # unassign all
        with self.app.test_request_context('/token/unassign',
                                           method='POST',
                                           data={"user": "cornelius",
                                                 "realm": self.realm1},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertEqual(res.status_code, 200)
            result = res.json.get("result")
            self.assertDictEqual({"count_success": 2, "failed": [], "unauthorized": []}, result["value"])

        # Check that it worked
        tokens = get_tokens_from_serial_or_user(None, user)
        self.assertEqual(tokens, [])

    def test_05_delete_token(self):
        self._create_temp_token("DToken")

        with self.app.test_request_context('/token/DToken',
                                           method='DELETE',
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            self.assertTrue(result.get("value") == 1, result)

        # Try to remove token, that does not exist raises a 404
        with self.app.test_request_context('/token/DToken',
                                           method='DELETE',
                                           data={},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            result = res.json.get("result")
            self.assertEqual(res.status_code, 404)
            self.assertFalse(result.get("status"))

    def test_05b_bulk_deletion(self):
        self._create_temp_token("Token1")
        self._create_temp_token("Token2")
        serial_comma_list = "Token1,Token2"
        with self.app.test_request_context("/token/",
                                           method="DELETE",
                                           data={"serial": serial_comma_list},
                                           headers={"Authorization": self.at}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            value = result.get("value")
            self.assertEqual(2, value.get("count_success"))
            self.assertFalse(value.get("failed"))
            self.assertFalse(value.get("unauthorized"))
        self.assertRaises(ResourceNotFoundError, get_tokens_from_serial_or_user, "Token1", None)
        self.assertRaises(ResourceNotFoundError, get_tokens_from_serial_or_user, "Token2", None)

        # Try to remove token that does not exist with other token that exist, will return a result
        # with the non-existing serial as failed
        self._create_temp_token("Token1")
        self._create_temp_token("Token2")
        serial_list = ["Token1", "Token1234", "Token2"]
        with self.app.test_request_context("/token/",
                                           method="DELETE",
                                           json={"serials": serial_list},
                                           headers={"Authorization": self.at}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            value = res.json.get("result").get("value")
            self.assertEqual(2, value.get("count_success"))
            self.assertIn("Token1234", value.get("failed"))
            self.assertFalse(value.get("unauthorized"))
        self.assertRaises(ResourceNotFoundError, get_tokens_from_serial_or_user, "Token1", None)
        self.assertRaises(ResourceNotFoundError, get_tokens_from_serial_or_user, "Token2", None)

    def test_06_disable_enable_token(self):
        self._create_temp_token("EToken")

        # try to disable a token with no parameters
        with self.app.test_request_context('/token/disable',
                                           method='POST',
                                           data={},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 400, res)

        # disable an assigned token
        r = assign_token("EToken", User("hans", self.realm1))
        container_serial = init_container({"type": "generic"})["container_serial"]
        add_token_to_container(container_serial, "EToken")
        self.assertTrue(r)
        with self.app.test_request_context('/token/disable/EToken',
                                           method='POST',
                                           data={},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            self.assertTrue(result.get("value") == 1, result)

        # Check for the disabled token in the audit log, that also the user object and container are added
        with self.app.test_request_context('/audit/',
                                           method='GET',
                                           query_string={'action': "*disable*", "serial": "EToken"},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertEqual(res.status_code, 200, res)
            audit_data = res.json['result']['value']['auditdata'][0]
            self.assertEqual(audit_data['user'], "hans")
            self.assertEqual(audit_data['container_serial'], container_serial)
            self.assertEqual(audit_data['container_type'], 'generic')

        # disable a disabled token will not count, so the value will be 0
        with self.app.test_request_context('/token/disable',
                                           method='POST',
                                           data={"serial": "EToken"},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            self.assertTrue(result.get("value") == 0, result)

        # enable the token again
        with self.app.test_request_context('/token/enable/EToken',
                                           method='POST',
                                           data={},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            self.assertTrue(result.get("value") == 1, result)

        # try to enable an already enabled token returns value=0
        with self.app.test_request_context('/token/enable',
                                           method='POST',
                                           data={"serial": "EToken"},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            self.assertTrue(result.get("value") == 0, result)

    def test_07_reset_failcounter(self):
        serial = "RToken"
        self._create_temp_token(serial)

        # Set the failcounter to 12
        tokenobject_list = get_tokens(serial=serial)
        tokenobject_list[0].token.failcount = 12
        tokenobject_list[0].save()

        # reset the failcounter
        with self.app.test_request_context('/token/reset/RToken',
                                           method='POST',
                                           data={},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            self.assertTrue(result.get("value") == 1, result)

        # test the failcount
        with self.app.test_request_context('/token/',
                                           method='GET',
                                           query_string=urlencode({"serial": serial}),
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            value = result.get("value")
            token = value.get("tokens")[0]
            self.assertTrue(value.get("count") == 1, value)
            self.assertTrue(token.get("failcount") == 0, token)

        # reset failcount again, will again return value=1
        with self.app.test_request_context('/token/reset',
                                           method='POST',
                                           data={"serial": serial},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            self.assertTrue(result.get("value") == 1, result)

    def test_07_resync(self):
        set_policy("enroll", scope=SCOPE.ADMIN,
                   action=["enrollHOTP", PolicyAction.RESYNC, PolicyAction.AUDIT, PolicyAction.TOKENLIST,
                           PolicyAction.ASSIGN])

        with self.app.test_request_context('/token/init', method="POST",
                                           data={"serial": "Resync01",
                                                 "otpkey": self.otpkey},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            self.assertTrue(result.get("value") == 1, result)

            """
                                             Truncated
               Count    Hexadecimal    Decimal        HOTP
               0        4c93cf18       1284755224     755224
               1        41397eea       1094287082     287082
               2         82fef30        137359152     359152
               3        66ef7655       1726969429     969429
               4        61c5938a       1640338314     338314
               5        33c083d4        868254676     254676
               6        7256c032       1918287922     287922
               7         4e5b397         82162583     162583
               8        2823443f        673399871     399871
               9        2679dc69        645520489     520489
            """

        # Resync does not work with NON-consecutive values
        with self.app.test_request_context('/token/resync/Resync01',
                                           method="POST",
                                           data={"otp1": 287082,
                                                 "otp2": 969429},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            self.assertTrue(result.get("value") is False, result)

        # check that we have a failed request in the audit log
        with self.app.test_request_context('/audit/',
                                           method='GET',
                                           query_string={'action': "POST /token/resync/<serial>",
                                                         'serial': 'Resync01',
                                                         'success': '0'},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertEqual(res.status_code, 200, res)
            self.assertEqual(len(res.json['result']['value']['auditdata']), 1, res.json)
            self.assertEqual(res.json['result']['value']['auditdata'][0]['success'], 0, res.json)

        # Successful resync with consecutive values
        with self.app.test_request_context('/token/resync',
                                           method="POST",
                                           data={"serial": "Resync01",
                                                 "otp1": 359152,
                                                 "otp2": 969429},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            self.assertTrue(result.get("value") is True, result)

        # Check for a successful request in the audit log
        with self.app.test_request_context('/audit/',
                                           method='GET',
                                           query_string={'action': "POST /token/resync",
                                                         'serial': 'Resync01',
                                                         'success': '1'},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertEqual(res.status_code, 200, res)
            self.assertEqual(len(res.json['result']['value']['auditdata']), 1, res.json)
            self.assertEqual(res.json['result']['value']['auditdata'][0]['success'], 1, res.json)

        # Get the OTP token and inspect the counter
        with self.app.test_request_context('/token/',
                                           method="GET",
                                           query_string=urlencode({"serial": "Resync01"}),
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            value = result.get("value")
            token = value.get("tokens")[0]
            self.assertTrue(token.get("count") == 4, result)

        # Authenticate a user
        with self.app.test_request_context('/auth',
                                           method='POST',
                                           data={"username": "selfservice@realm1",
                                                 "password": "test"}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            self.assertTrue(result.get("status"), res.data)
            # In self.at_user we store the user token
            self.at_user = result.get("value").get("token")

        # The user fails to resync the token, since it does not belong to him
        with self.app.test_request_context('/token/resync',
                                           method="POST",
                                           data={"serial": "Resync01",
                                                 "otp1": 254676,
                                                 "otp2": 287922},
                                           headers={'Authorization': self.at_user}):
            res = self.app.full_dispatch_request()
            self.assertEqual(res.status_code, 404)
            result = res.json.get("result")
            self.assertFalse(result["status"])

        # assign the token to the user selfservice@realm1.
        with self.app.test_request_context('/token/assign',
                                           method="POST",
                                           data={"serial": "Resync01",
                                                 "user": "selfservice@realm1"},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            self.assertEqual(result.get("value"), True)

        # let the user resync the token
        with self.app.test_request_context('/token/resync',
                                           method="POST",
                                           data={"serial": "Resync01",
                                                 "otp1": 254676,
                                                 "otp2": 287922},
                                           headers={'Authorization': self.at_user}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            self.assertTrue(result.get("value") is True, result)

        delete_policy("enroll")

    def test_08_setpin(self):
        self._create_temp_token("PToken")
        # Set one PIN of the token
        with self.app.test_request_context('/token/setpin',
                                           method="POST",
                                           data={"serial": "PToken",
                                                 "userpin": "test"},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            self.assertTrue(result.get("value") == 1, result)

        # Set both PINs of the token
        with self.app.test_request_context('/token/setpin/PToken',
                                           method="POST",
                                           data={"userpin": "test",
                                                 "sopin": "topsecret"},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            self.assertTrue(result.get("value") == 2, result)

        # set a pin
        with self.app.test_request_context('/token/setpin/PToken',
                                           method="POST",
                                           data={"otppin": "test"},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            self.assertTrue(result.get("value") == 1, result)

        # set an empty pin
        with self.app.test_request_context('/token/setpin/PToken',
                                           method="POST",
                                           data={"otppin": ""},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            self.assertTrue(result.get("value") == 1, result)

    def test_09_set_token_attributes(self):
        self._create_temp_token("SET001")
        # Set some things
        with self.app.test_request_context('/token/setpin',
                                           method="POST",
                                           data={"serial": "SET001",
                                                 "otppin": "test"},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            self.assertTrue(result.get("value") == 1, result)

        # Set all other values
        with self.app.test_request_context('/token/set/SET001',
                                           method="POST",
                                           data={"count_auth_max": 17,
                                                 "count_auth_success_max": 8,
                                                 "hashlib": "sha2",
                                                 "count_window": 11,
                                                 "sync_window": 999,
                                                 "max_failcount": 15,
                                                 "description": "Some Token",
                                                 "validity_period_start":
                                                     "2014-05-22T22:00+0200",
                                                 "validity_period_end":
                                                     "2014-05-22T23:00+0200"},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            self.assertTrue(result.get("value") == 9, result)

        # check the values
        with self.app.test_request_context('/token/',
                                           method="GET",
                                           query_string=urlencode(
                                               {"serial": "SET001"}),
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            value = result.get("value")
            token = value.get("tokens")[0]
            self.assertTrue(value.get("count") == 1, result)

            self.assertTrue(token.get("count_window") == 11, token)
            self.assertTrue(token.get("sync_window") == 999, token)
            self.assertTrue(token.get("maxfail") == 15, token)
            self.assertTrue(token.get("description") == "Some Token", token)
            tokeninfo = token.get("info")
            self.assertTrue(tokeninfo.get("hashlib") == "sha2", tokeninfo)
            self.assertTrue(tokeninfo.get("count_auth_max") == "17",
                            tokeninfo)
            self.assertTrue(tokeninfo.get("count_auth_success_max") == "8",
                            tokeninfo)
            self.assertEqual(tokeninfo.get("validity_period_start"),
                             "2014-05-22T22:00+0200")
            self.assertEqual(tokeninfo.get("validity_period_end"),
                             "2014-05-22T23:00+0200")

        # check for broken validity dates
        with self.app.test_request_context('/token/set/SET001',
                                           method="POST",
                                           data={"validity_period_start": "unknown"},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertEqual(res.status_code, 400, res)
            result = res.json.get("result")
            self.assertEqual(result['error']['code'], 301, result)
            self.assertEqual(result['error']['message'],
                             "ERR301: Could not parse validity period start date!",
                             result)

    def test_10_set_token_realms(self):
        self._create_temp_token("REALM001")

        with self.app.test_request_context('/token/realm/REALM001',
                                           method="POST",
                                           data={"realms": f"{self.realm1}, non-existin-realm"},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            value = result.get("value")
            self.assertTrue(value is True, result)

        # The realm list written to the token is recorded in the audit log.
        audit_entry = self.find_most_recent_audit_entry(action='POST /token/realm/<serial>')
        self.assertIn(self.realm1, audit_entry.get('action_detail', ''), audit_entry)

        with self.app.test_request_context('/token/',
                                           method="GET",
                                           query_string=urlencode({"serial": "REALM001"}),
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            value = result.get("value")
            token = value.get("tokens")[0]
            self.assertTrue(token.get("realms") == [self.realm1], token)

    def test_11_load_tokens(self):
        # Set dummy policy to check if token upload still works (see #2209)
        set_policy("dumm01", scope=SCOPE.USER, action=PolicyAction.DISABLE)
        # Load OATH CSV
        with self.app.test_request_context('/token/load/import.oath',
                                           method="POST",
                                           data={"type": "oathcsv",
                                                 "tokenrealms": self.realm1,
                                                 "file": (IMPORTFILE,
                                                          "import.oath")},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            value = result.get("value")['n_imported']
            self.assertTrue(value == 3, result)
        # check for a successful audit entry
        entry = self.find_most_recent_audit_entry(action='*/token/load/*')
        self.assertEqual(entry['success'], 1, entry)
        delete_policy("dumm01")

        # Load GPG encrypted OATH CSV
        # Skip if the gpg-binary isn't installed
        try:
            import gnupg
            gnupg.GPG()
        except OSError as _e:
            pytest.skip("No gpg binary found.")
        with self.app.test_request_context('/token/load/import.oath.asc',
                                           method="POST",
                                           data={"type": "oathcsv",
                                                 "file": (IMPORTFILE_GPG,
                                                          "import.oath.asc")},
                                           headers={
                                               'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            value = result.get("value")['n_imported']
            self.assertTrue(value == 3, result)

        # Load yubico.csv
        with self.app.test_request_context('/token/load/yubico.csv',
                                           method="POST",
                                           data={"type": "yubikeycsv",
                                                 "tokenrealms": self.realm1,
                                                 "file": (YUBICOFILE,
                                                          "yubico.csv")},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            value = result.get("value")['n_imported']
            self.assertTrue(value == 3, result)

        # check if the token was put into self.realm1
        tokenobject_list = get_tokens(serial="UBOM508327_X")
        self.assertEqual(len(tokenobject_list), 1)
        token = tokenobject_list[0]
        self.assertEqual(token.token.realm_list[0].realm.name, self.realm1)

        # Try to load empty file
        with self.app.test_request_context('/token/load/empty.oath',
                                           method="POST",
                                           data={"type": "oathcsv",
                                                 "file": (IMPORTFILE2,
                                                          "empty.oath")},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 400, res)
            self.assertEqual(res.json["result"]["error"]["message"],
                             "ERR905: Error loading token file. File empty!",
                             res.json)
        # check for a failed audit entry
        entry = self.find_most_recent_audit_entry(action='*/token/load/*')
        self.assertEqual(entry['success'], 0, entry)

        # Try to load unknown file type
        with self.app.test_request_context('/token/load/import.oath',
                                           method="POST",
                                           data={"type": "unknown",
                                                 "file": (IMPORTFILE,
                                                          "import.oath")},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertEqual(res.status_code, 400, res)
            self.assertTrue(res.json["result"]["error"]["message"].startswith("ERR301: Unknown file type: 'unknown'"),
                            res.json)

        # Load PSKC file, encrypted PSK
        with self.app.test_request_context('/token/load/pskc-aes.xml',
                                           method="POST",
                                           data={"type": "pskc",
                                                 "psk": PSK_HEX,
                                                 "file": (IMPORTPSKC,
                                                          "pskc-aes.xml")},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            value = result.get("value")['n_imported']
            self.assertTrue(value == 1, result)

        # Load PSKC file, encrypted Password
        with self.app.test_request_context('/token/load/pskc-password.xml',
                                           method="POST",
                                           data={"type": "pskc",
                                                 "password": "qwerty",
                                                 "file": (IMPORTPSKC_PASS,
                                                          "pskc-password.xml")},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            value = result.get("value")['n_imported']
            self.assertTrue(value == 1, result)

    def test_11_load_tokens_tokenhandler(self):

        # create a new event to disable tokens after import
        set_event("token_disable", ["token_load"], "Token",
                  "disable", position="post")
        events = EventConfiguration()
        event_id = [event['id'] for event in events.events if event['name'] == 'token_disable'][0]

        # Load yubico.csv
        with self.app.test_request_context('/token/load/yubico.csv',
                                           method="POST",
                                           data={"type": "yubikeycsv",
                                                 "tokenrealms": self.realm1,
                                                 "file": (YUBICOFILE_LONG,
                                                          "yubico.csv")},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            value = result.get("value")['n_imported']
            self.assertTrue(value == 100, result)

        # check if imported tokens were disabled by event handler
        tokenobject_list = get_tokens(serial_wildcard="UBOM*", active=False)
        self.assertEqual(len(tokenobject_list), 100)

        # remove tokens
        for tok in tokenobject_list:
            remove_token(serial=tok.token.serial)
        # remove event
        delete_event(event_id)

    def test_11_load_tokens_only_to_specific_realm(self):

        # Load token to a realm
        def _clean_up_tokens():
            remove_token("token01")
            remove_token("token02")
            remove_token("token03")

        _clean_up_tokens()
        with self.app.test_request_context('/token/load/import.oath',
                                           method="POST",
                                           data={"type": "oathcsv",
                                                 "tokenrealms": self.realm1,
                                                 "file": (IMPORTFILE,
                                                          "import.oath")},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            value = result.get("value")['n_imported']
            self.assertTrue(value == 3, result)
        # Now check, if the tokens are in the realm
        from privacyidea.lib.token import get_realms_of_token
        r = get_realms_of_token("token01")
        self.assertIn(self.realm1, r)

        # Now set a policy, that allows the admin to upload the tokens into this realm
        set_policy(name="tokupload", scope=SCOPE.ADMIN, action=PolicyAction.IMPORT, realm=self.realm1,
                   adminuser="testadmin")
        _clean_up_tokens()
        with self.app.test_request_context('/token/load/import.oath',
                                           method="POST",
                                           data={"type": "oathcsv",
                                                 "tokenrealms": self.realm1,
                                                 "file": (IMPORTFILE,
                                                          "import.oath")},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            value = result.get("value")['n_imported']
            self.assertTrue(value == 3, result)
        # Now check, if the tokens are in the realm
        r = get_realms_of_token("token01")
        self.assertIn(self.realm1, r)

        # Now define a policy, that allows the user to upload tokens to some other realm
        set_policy(name="tokupload", scope=SCOPE.ADMIN, action=PolicyAction.IMPORT, realm=self.realm2,
                   adminuser="testadmin")
        _clean_up_tokens()
        with self.app.test_request_context('/token/load/import.oath',
                                           method="POST",
                                           data={"type": "oathcsv",
                                                 "tokenrealms": self.realm1,
                                                 "file": (IMPORTFILE,
                                                          "import.oath")},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 403, res)
            result = res.json.get("result")
            self.assertFalse(result.get("status"))
            self.assertEqual("Admin actions are defined, but you are not allowed to upload token files.",
                             result.get("error").get("message"))

        delete_policy("tokupload")

    def test_12_copy_token(self):
        self._create_temp_token("FROM001")
        self._create_temp_token("TO001")
        with self.app.test_request_context('/token/assign',
                                           method="POST",
                                           data={"serial": "FROM001",
                                                 "user": "cornelius",
                                                 "realm": self.realm1},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            value = result.get("value")
            self.assertTrue(value is True, result)

        with self.app.test_request_context('/token/setpin',
                                           method="POST",
                                           data={"serial": "FROM001",
                                                 "otppin": "test"},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            value = result.get("value")
            self.assertTrue(value == 1, result)

        # copy the PIN
        with self.app.test_request_context('/token/copypin',
                                           method="POST",
                                           data={"from": "FROM001",
                                                 "to": "TO001"},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            value = result.get("value")
            self.assertTrue(value is True, result)

        # copy the user
        with self.app.test_request_context('/token/copyuser',
                                           method="POST",
                                           data={"from": "FROM001",
                                                 "to": "TO001"},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            value = result.get("value")
            self.assertTrue(value is True, result)

        # check in the database
        tokenobject_list = get_tokens(serial="TO001")
        token = tokenobject_list[0]
        # check the user
        self.assertEqual(token.token.first_owner.user_id, "1000")
        # check if the TO001 has a pin
        self.assertTrue(token.token.pin_hash.startswith("$argon2"))

    def test_13_lost_token(self):
        self._create_temp_token("LOST001")

        # call lost token for a token, that is not assigned.
        # THis will create an exception
        with self.app.test_request_context('/token/lost/LOST001',
                                           method="POST",
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 400, res)

        # assign the token
        with self.app.test_request_context('/token/assign',
                                           method="POST",
                                           data={"serial": "LOST001",
                                                 "user": "cornelius",
                                                 "realm": self.realm1},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            value = result.get("value")
            self.assertTrue(value is True, result)

        with self.app.test_request_context('/token/lost/LOST001',
                                           method="POST",
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            value = result.get("value")
            self.assertTrue("end_date" in value, value)
            self.assertTrue(value.get("serial") == "lostLOST001", value)

        # check if the user cornelius now owns the token lostLOST001
        tokenobject_list = get_tokens(user=User("cornelius",
                                                realm=self.realm1),
                                      serial="lostLOST001")
        self.assertTrue(len(tokenobject_list) == 1, tokenobject_list)

    def test_14_get_serial_by_otp(self):
        self._create_temp_token("T1")
        self._create_temp_token("T2")
        self._create_temp_token("T3")
        init_token({"serial": "GETSERIAL",
                    "otpkey": OTPKEY})

        # Only get the number of tokens, which would be searched: 28
        with self.app.test_request_context('/token/getserial/162583?count=1',
                                           method="GET",
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            value = result.get("value")
            # Up to this test we have at least 21 tokens
            self.assertGreater(value.get("count"), 20)
            self.assertEqual(value.get("serial"), None)

        # multiple tokens are matching!
        with self.app.test_request_context('/token/getserial/162583',
                                           method="GET",
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 400, res)

        init_token({"serial": "GETSERIAL2",
                    "otpkey": OTPKEY2})

        with self.app.test_request_context('/token/getserial/316522',
                                           method="GET",
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            value = result.get("value")
            self.assertEqual(value.get("serial"), "GETSERIAL2")

        # If one OTP values was found, it can not be used again
        with self.app.test_request_context('/token/getserial/316522',
                                           method="GET",
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            value = result.get("value")
            self.assertEqual(value.get("serial"), None)

        # Will not find an assigned token
        with self.app.test_request_context('/token/getserial/413789'
                                           '?assigned=1',
                                           method="GET",
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            value = result.get("value")
            self.assertNotEqual(value.get("serial"), "GETSERIAL2")

        # Will find a substr
        with self.app.test_request_context('/token/getserial/413789'
                                           '?unassigned=1&string=SERIAL',
                                           method="GET",
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            value = result.get("value")
            self.assertEqual(value.get("serial"), "GETSERIAL2")

    def test_15_registration_code(self):
        # Test the registration code token
        # create the registration code token
        with self.app.test_request_context('/token/init',
                                           data={"type": "registration",
                                                 "serial": "reg1",
                                                 "user": "cornelius"},
                                           method="POST",
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            self.assertTrue(result.get("value"))
            detail = res.json.get("detail")
            registrationcode = detail.get("registrationcode")

        # check password
        with self.app.test_request_context('/validate/check',
                                           data={"user": "cornelius",
                                                 "pass": quote(registrationcode)},
                                           method="POST"):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            self.assertTrue(result.get("value"), (result, registrationcode))

        # check password again. THe second time it will fail, since the token
        # does not exist anymore.
        with self.app.test_request_context('/validate/check',
                                           data={"user": "cornelius",
                                                 "pass": quote(registrationcode)},
                                           method="POST"):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            self.assertFalse(result.get("value"))

    def test_16_totp_timestep(self):
        # Test the timestep of the token
        for timestep in ["30", "60"]:
            with self.app.test_request_context('/token/init',
                                               data={"type": "totp",
                                                     "serial": "totp{0!s}".format(
                                                         timestep),
                                                     "timeStep": timestep,
                                                     "genkey": "1"},
                                               method="POST",
                                               headers={'Authorization': self.at}):
                res = self.app.full_dispatch_request()
                self.assertTrue(res.status_code == 200, res)
                result = res.json.get("result")
                self.assertTrue(result.get("value"))

            token = get_tokens(serial="totp{0!s}".format(timestep))[0]
            self.assertEqual(token.timestep, int(timestep))

    @pytest.mark.usefixtures("setup_local_ca")
    def test_17_enroll_certificate(self):
        self.setUp_user_realms()
        # Enroll a certificate token with a CSR
        with self.app.test_request_context('/token/init',
                                           data={"type": "certificate",
                                                 "request": REQUEST,
                                                 "ca": "localCA"},
                                           method="POST",
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            self.assertTrue(result.get("value"))
            detail = res.json.get("detail")
            certificate = detail.get("certificate")
            self.assertTrue("-----BEGIN CERTIFICATE-----" in certificate)

        # Enroll a certificate token, also generating a private key
        with self.app.test_request_context('/token/init',
                                           data={"type": "certificate",
                                                 "genkey": "1",
                                                 "user": "cornelius",
                                                 "realm": self.realm1,
                                                 "ca": "localCA"},
                                           method="POST",
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = json.loads(res.data.decode('utf8')).get("result")
            self.assertTrue(result.get("value"))
            detail = json.loads(res.data.decode('utf8')).get("detail")
            self.assertIn("pkcs12", detail, detail)
            self.assertIn("pkcs12_password", detail, detail)
        # Check the data stored in tokeninfo
        serial = detail.get("serial")
        token = get_one_token(serial=serial)
        token_info = token.get_tokeninfo()
        self.assertIn("pkcs12", token_info, token_info)
        # Make sure we do not store the pkcs12 password
        self.assertNotIn("pkcs12_password", token_info, token_info)
        # Make sure the private key is not stored in the tokeninfo
        self.assertNotIn("privatekey", token_info, token_info)

        # List tokens
        with self.app.test_request_context('/token/?type=certificate',
                                           method="GET",
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = json.loads(res.data.decode('utf8')).get("result")
            self.assertEqual(len(result["value"]["tokens"]), 2)

        # Finally we try to enroll a certificate with an attestation certificate required:
        from privacyidea.lib.tokens.certificatetoken import ACTION, REQUIRE_ACTIONS
        set_policy(name="pol1",
                   scope=SCOPE.ENROLL,
                   action="{0!s}={1!s}".format(ACTION.REQUIRE_ATTESTATION, REQUIRE_ACTIONS.REQUIRE_AND_VERIFY))
        with self.app.test_request_context('/token/init',
                                           data={"type": "certificate",
                                                 "request": REQUEST,
                                                 "ca": "localCA"},
                                           method="POST",
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 403, res)
            result = res.json.get("result")
            self.assertFalse(result.get("status"))
            self.assertEqual(result.get("error").get("message"),
                             "A policy requires that you provide an attestation certificate.")

        delete_policy("pol1")

    def test_18_revoke_token(self):
        self._create_temp_token("RevToken")

        # revoke token
        with self.app.test_request_context('/token/revoke/RevToken',
                                           method='POST',
                                           data={},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            self.assertTrue(result.get("value") == 1, result)

        # Try to enable the revoked token
        with self.app.test_request_context('/token/enable/RevToken',
                                           method='POST',
                                           data={},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 400, res)

    def test_19_get_challenges(self):
        set_policy("chalresp", scope=SCOPE.AUTH, action=f"{PolicyAction.CHALLENGERESPONSE}=hotp")
        token = init_token({"genkey": 1, "serial": "CHAL1", "pin": "pin"})
        serial = token.token.serial
        r = check_serial_pass(serial, "pin")
        # The OTP PIN is correct
        self.assertEqual(r[0], False)
        self.assertEqual(r[1].get("message"), _("please enter otp: "))
        transaction_id = r[1].get("transaction_id")
        redis_on = redis_feature_enabled("challenges")

        # There is one challenge for token CHAL1. The per-serial listing is
        # served from the cache when Redis is on, so it works on both backends.
        with self.app.test_request_context('/token/challenges/CHAL1',
                                           method='GET',
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            value = result.get("value")
            self.assertEqual(value.get("count"), 1)
            challenges = value.get("challenges")
            self.assertEqual(challenges[0].get("transaction_id"),
                             transaction_id)

        # The aggregate (no-serial) listing is served from the DB. With Redis
        # enabled the challenges live only in the cache, so the aggregate view
        # is intentionally empty and flags redis_cache_enabled (the WebUI shows
        # a banner pointing the admin to the per-token Active Challenges view).
        with self.app.test_request_context('/token/challenges/',
                                           method='GET',
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            value = result.get("value")
            if redis_on:
                self.assertEqual(value.get("count"), 0)
                self.assertTrue(value.get("redis_cache_enabled"))
            else:
                self.assertEqual(value.get("count"), 1)
                self.assertEqual(value.get("challenges")[0].get("transaction_id"),
                                 transaction_id)

        # A nonexistent serial - the realm-scope helper resolves the token
        # for its owner, so it raises ResourceNotFoundError -> 404.
        with self.app.test_request_context('/token/challenges/CHAL2',
                                           method='GET',
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertEqual(res.status_code, 404, res.data)

        # create a second challenge and a third challenge
        check_serial_pass(serial, "pin")
        check_serial_pass(serial, "pin")
        transaction_ids = []
        # Per-serial listing (works on both backends) - all three challenges
        # for CHAL1.
        with self.app.test_request_context('/token/challenges/CHAL1',
                                           method='GET',
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            value = result.get("value")
            self.assertEqual(value.get("count"), 3)
            challenges = value.get("challenges")
            for challenge in challenges:
                # Fill the list with all transaction_ids
                transaction_ids.append(challenge.get("transaction_id"))

        # Now we only ask for the first transation id. This should return only ONE challenge
        with self.app.test_request_context('/token/challenges/',
                                           query_string={"transaction_id": transaction_ids[0]},
                                           method='GET',
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            value = result.get("value")
            self.assertEqual(value.get("count"), 1)
            challenges = value.get("challenges")
            self.assertEqual(challenges[0].get("transaction_id"), transaction_ids[0])

        delete_policy("chalresp")

    def test_19a_get_challenges_user_filter_requires_non_empty(self):
        """GET /token/challenges/?user= rejects an empty user. Sending the
        empty string (alone or together with ?realm=) would otherwise
        construct an empty User that flows through get_tokens unfiltered,
        dumping every token's challenges to the caller."""
        # Explicit empty string user -> rejected by the is_empty() check.
        with self.app.test_request_context('/token/challenges/',
                                           query_string={"user": ""},
                                           method='GET',
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertEqual(res.status_code, 400, res.data)
            self.assertFalse(res.json.get("result", {}).get("status", True))

        # Empty user with a realm - same rejection.
        with self.app.test_request_context('/token/challenges/',
                                           query_string={"user": "", "realm": self.realm1},
                                           method='GET',
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertEqual(res.status_code, 400, res.data)

    def test_19c_get_challenges_rejects_serial_and_user_combination(self):
        """GET /token/challenges/<serial>?user=... rejects the ambiguous
        combination of a path serial and the user filter. The three filter
        modes are documented as mutually exclusive; silently dropping the
        path serial (the previous behavior) hid the conflict and the
        downstream realm-scope check became dependent on which one was
        picked."""
        with self.app.test_request_context('/token/challenges/SERIAL_X',
                                           query_string={"user": "cornelius"},
                                           method='GET',
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertEqual(res.status_code, 400, res.data)
            self.assertFalse(res.json.get("result", {}).get("status", True))

    def test_19b_challenge_endpoints_work_without_admin_policies(self):
        """When no admin-scope policies are defined, the realm-scoped
        challenge endpoints honor the default-allow semantic - GET per
        serial, DELETE per transaction, and GET per user all return 200
        for an admin acting on a user-owned token."""
        set_policy("chalresp_19b", scope=SCOPE.AUTH,
                   action=f"{PolicyAction.CHALLENGERESPONSE}=hotp")
        from privacyidea.lib.user import User
        token = init_token({"genkey": 1, "serial": "CHAL19B", "pin": "pin"})
        # Owner-less tokens make _enforce_challenge_action_for_serial
        # early-exit before the policy match. Assign a user so the
        # realm-scoped check actually runs.
        token.add_user(User(login="cornelius", realm=self.realm1))
        r = check_serial_pass(token.token.serial, "pin")
        self.assertFalse(r[0])
        transaction_id = r[1].get("transaction_id")

        # GET per-serial - must succeed because no admin policy is defined.
        with self.app.test_request_context('/token/challenges/CHAL19B',
                                           method='GET',
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res.data)
            self.assertEqual(1, res.json["result"]["value"]["count"])

        # DELETE per-transaction - same: default-allow must apply.
        with self.app.test_request_context(
                f'/token/challenges/transaction/{transaction_id}',
                method='DELETE',
                headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res.data)
            self.assertTrue(res.json["result"]["value"]["status"])

        # GET per-user - same idiom in the user endpoint must also default-allow.
        r = check_serial_pass(token.token.serial, "pin")
        self.assertFalse(r[0])
        with self.app.test_request_context('/token/challenges/',
                                           query_string={"user": "cornelius",
                                                         "realm": self.realm1},
                                           method='GET',
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res.data)

        delete_policy("chalresp_19b")
        remove_token("CHAL19B")

    def test_20_init_yubikey(self):
        # save yubikey.prefix
        with self.app.test_request_context('/token/init',
                                           method='POST',
                                           data={
                                               "type": "yubikey",
                                               "serial": "yk1",
                                               "otpkey": "31323334353637383930313233343536",
                                               "yubikey.prefix": "vv123456"},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            self.assertTrue(result.get("status"), result)
            self.assertTrue(result.get("value"), result)

        tokens = get_tokens(serial="yk1")
        self.assertEqual(tokens[0].get_tokeninfo("yubikey.prefix"), "vv123456")

    def test_20b_init_yubikey_with_wrong_otp_length(self):
        # save yubikey.prefix
        with self.app.test_request_context('/token/init',
                                           method='POST',
                                           data={
                                               "type": "yubikey",
                                               "serial": "yk1",
                                               "otpkey": "31323334353637383930313233343565436",
                                               "yubikey.prefix": "vv123456"},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertEqual(res.status_code, 400, res)
            result = res.json.get("result")
            self.assertEqual(result['error']['code'], 404, result)
            self.assertEqual(result['error']['message'],
                             "ERR404: The otpkey must be 32 characters long for yubikey token in AES mode",
                             result)

    def test_21_time_policies(self):
        # Here we test, if an admin policy does not match in time,
        # it still used to evaluate, that admin policies are defined at all
        set_policy(name="admin_time", scope=SCOPE.ADMIN,
                   action="enrollSPASS",
                   time="Sun: 0-23:59")
        tn = datetime.datetime.now()
        dow = tn.isoweekday()
        P = PolicyClass()
        all_admin_policies = P.list_policies()
        self.assertEqual(len(all_admin_policies), 1)
        self.assertEqual(len(P.policies), 1)

        if dow in [7]:
            # Only on sunday the admin is allowed to enroll a SPASS token. On
            # all other days this will raise an exception
            with self.app.test_request_context(
                    '/token/init',
                    method='POST',
                    data={"type": "spass"},
                    headers={'Authorization': self.at}):
                res = self.app.full_dispatch_request()
                self.assertTrue(res.status_code == 200, res)
        else:
            # On other days enrolling a spass token will trigger an error,
            # since the admin has no rights at all. Only on sunday.
            with self.app.test_request_context(
                    '/token/init',
                    method='POST',
                    data={"type": "spass"},
                    headers={'Authorization': self.at}):
                res = self.app.full_dispatch_request()
                self.assertTrue(res.status_code == 403, res)

        delete_policy("admin_time")

    def test_22_delete_token_in_foreign_realm(self):
        # Check if a realm admin can not delete a token in another realm
        # Admin is only allowed to delete tokens in "testrealm"
        set_policy("deleteToken", scope=SCOPE.ADMIN,
                   action=PolicyAction.DELETE,
                   user="testadmin",
                   realm=self.realm1)
        init_token({"type": "SPASS", "serial": "SP001"},
                   user=User("cornelius", self.realm2))

        # Now testadmin tries to delete a token from realm1, which he can not
        #  access.
        with self.app.test_request_context('/token/SP001',
                                           method='DELETE',
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 403, res)

        remove_token("SP001")
        delete_policy("deleteToken")

    def test_23_change_pin_on_first_use(self):
        set_policy("firstuse", scope=SCOPE.ENROLL, action=PolicyAction.CHANGE_PIN_FIRST_USE)

        current_time = datetime.datetime.now(tzlocal())
        with mock.patch('privacyidea.lib.tokenclass.datetime') as mock_dt:
            mock_dt.now.return_value = current_time
            with self.app.test_request_context('/token/init',
                                               method='POST',
                                               data={"genkey": 1,
                                                     "pin": "123456"},
                                               headers={'Authorization': self.at}):
                res = self.app.full_dispatch_request()
                self.assertTrue(res.status_code == 200, res)
                detail = res.json.get("detail")

                serial = detail.get("serial")
                token = get_tokens(serial=serial)[0]
                ti = token.get_tokeninfo("next_pin_change")
                self.assertEqual(ti, current_time.strftime(DATE_FORMAT))
                token.delete_token()

        # If the administrator sets a PIN of the user, the next_pin_change
        # must also be created!

        token = init_token({"serial": "SP001", "type": "spass", "pin": "123456"})
        ti = token.get_tokeninfo("next_pin_change")
        self.assertEqual(ti, None)
        # Now we set the PIN
        current_time = datetime.datetime.now(tzlocal())
        with mock.patch('privacyidea.lib.tokenclass.datetime') as mock_dt:
            mock_dt.now.return_value = current_time
            with self.app.test_request_context('/token/setpin/SP001',
                                               method='POST',
                                               data={"otppin": "1234"},
                                               headers={'Authorization': self.at}):
                res = self.app.full_dispatch_request()
                self.assertTrue(res.status_code == 200, res)

                serial = "SP001"
                token = get_tokens(serial=serial)[0]
                ti = token.get_tokeninfo("next_pin_change")
                self.assertEqual(ti, current_time.strftime(DATE_FORMAT))
                token.delete_token()

        # Restrict policy to a resolver
        self.setUp_user_realm4_with_2_resolvers()
        set_policy("firstuse", scope=SCOPE.ENROLL, action=PolicyAction.CHANGE_PIN_FIRST_USE, realm=self.realm4,
                   resolver=self.resolvername1)

        # Create token of resolver 1 sets next_pin_change
        current_time = datetime.datetime.now(tzlocal())
        with mock.patch('privacyidea.lib.tokenclass.datetime') as mock_dt:
            mock_dt.now.return_value = current_time
            with self.app.test_request_context('/token/init',
                                               method='POST',
                                               data={"type": "spass", "pin": "123456", "user": "hans",
                                                     "realm": self.realm4},
                                               headers={'Authorization': self.at}):
                res = self.app.full_dispatch_request()
                self.assertEqual(200, res.status_code)
                detail = res.json.get("detail")
                token = get_tokens(serial=detail.get("serial"))[0]
                text_pin_change = token.get_tokeninfo("next_pin_change")
                self.assertEqual(current_time.strftime(DATE_FORMAT), text_pin_change)

        with self.app.test_request_context("/validate/check", method="POST",
                                           data={"user": "hans", "realm": self.realm4, "pass": "123456"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code)
            detail = res.json.get("detail")
            self.assertTrue(detail.get("pin_change"))
        token.delete_token()

        # Create token of resolver 3 does not set next_pin_change
        with mock.patch('privacyidea.lib.tokenclass.datetime') as mock_dt:
            mock_dt.now.return_value = current_time
            with self.app.test_request_context('/token/init',
                                               method='POST',
                                               data={"type": "spass", "pin": "123456", "user": "corny",
                                                     "realm": self.realm4},
                                               headers={'Authorization': self.at}):
                res = self.app.full_dispatch_request()
                self.assertEqual(200, res.status_code)
                detail = res.json.get("detail")
                token = get_tokens(serial=detail.get("serial"))[0]
                self.assertIsNone(token.get_tokeninfo("next_pin_change"))

        with self.app.test_request_context("/validate/check", method="POST",
                                           data={"user": "corny", "realm": self.realm4, "pass": "123456"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code)
            detail = res.json.get("detail")
            self.assertFalse(detail.get("pin_change"))
        token.delete_token()

        # Creates token without user does not contain the next_pin_change info
        with mock.patch('privacyidea.lib.tokenclass.datetime') as mock_dt:
            mock_dt.now.return_value = current_time
            with self.app.test_request_context('/token/init',
                                               method='POST',
                                               data={"pin": "123456"},
                                               headers={'Authorization': self.at}):
                res = self.app.full_dispatch_request()
                self.assertEqual(200, res.status_code)
                detail = res.json.get("detail")
                token = get_tokens(serial=detail.get("serial"))[0]
                self.assertIsNone(token.get_tokeninfo("next_pin_change"))

        # Even if we now assign user from resolver 1 to the token, it does not trigger a pin change
        token.add_user(User("hans", self.realm4))
        with self.app.test_request_context("/validate/check", method="POST",
                                           data={"user": "hans", "realm": self.realm4, "pass": "123456"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code)
            detail = res.json.get("detail")
            self.assertFalse(detail.get("pin_change"))
        token.delete_token()

        delete_policy("firstuse")

    def test_24_modify_tokeninfo(self):
        self._create_temp_token("INF001")
        # Set two tokeninfo values
        with self.app.test_request_context('/token/info/INF001/key1',
                                           method="POST",
                                           data={"value": "value 1"},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            self.assertTrue(result.get("value"), result)
        with self.app.test_request_context('/token/info/INF001/key2',
                                           method="POST",
                                           data={"value": "value 2"},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            self.assertTrue(result.get("value"), result)

        with self.app.test_request_context('/token/',
                                           method="GET",
                                           query_string=urlencode(
                                               {"serial": "INF001"}),
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            value = result.get("value")
            token = value.get("tokens")[0]
            self.assertTrue(value.get("count") == 1, result)

            tokeninfo = token.get("info")
            test_dict = {'key1': 'value 1', 'key2': 'value 2'}
            self.assertLessEqual(test_dict.items(), tokeninfo.items())

        # Overwrite an existing tokeninfo value
        with self.app.test_request_context('/token/info/INF001/key1',
                                           method="POST",
                                           data={"value": 'value 1 new'},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            self.assertTrue(result.get("value"), result)

        with self.app.test_request_context('/token/',
                                           method="GET",
                                           query_string=urlencode(
                                               {"serial": "INF001"}),
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            value = result.get("value")
            token = value.get("tokens")[0]
            self.assertTrue(value.get("count") == 1, result)

            tokeninfo = token.get("info")
            test_dict = {'key1': 'value 1 new', 'key2': 'value 2'}
            self.assertLessEqual(test_dict.items(), tokeninfo.items())

        # Delete an existing tokeninfo value
        with self.app.test_request_context('/token/info/INF001/key1',
                                           method="DELETE",
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            self.assertTrue(result.get("value"), result)

        # Delete a non-existing tokeninfo value
        with self.app.test_request_context('/token/info/INF001/key1',
                                           method="DELETE",
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            self.assertTrue(result.get("value"), result)

        # Try to delete with an unknown serial
        with self.app.test_request_context('/token/info/UNKNOWN/key1',
                                           method="DELETE",
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertEqual(res.status_code, 404)
            result = res.json.get("result")
            self.assertFalse(result.get("status"))

        # Check that the tokeninfo is correct
        with self.app.test_request_context('/token/',
                                           method="GET",
                                           query_string=urlencode(
                                               {"serial": "INF001"}),
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            value = result.get("value")
            token = value.get("tokens")[0]
            self.assertTrue(value.get("count") == 1, result)

            tokeninfo = token.get("info")
            self.assertLessEqual({'key2': 'value 2'}.items(), tokeninfo.items())
            self.assertNotIn('key1', tokeninfo)

    def test_25_user_init_defaults(self):
        """
        Test the token init endpoint without passing the required enrollment parameters for TOTP tokens.
        Test that the correct system defaults are used for the token and in the enroll url.
        There are three possibilities for the hashlib and time step: Use the system default (sha1, 30 seconds), set the
        defaults in the configurations, or use a user/admin policy to enforce a specific hashlib and time step. The
        policies take precedence over the system defaults.
        """
        self.authenticate_selfservice_user()
        set_policy("user_enroll", SCOPE.USER, "enrollTOTP")
        set_policy("admin_enroll", SCOPE.ADMIN, "enrollTOTP")

        def check_token_init(hashlib, time_step, otp_len=6, auth_header=self.at_user):
            with self.app.test_request_context('/token/init',
                                               method='POST',
                                               data={"type": "totp",
                                                     "genkey": True,
                                                     "user": "selfservice",
                                                     "realm": self.realm1},
                                               headers={'Authorization': auth_header}):
                res = self.app.full_dispatch_request()
                data = res.json
                self.assertTrue(res.status_code == 200, res)
                result = data.get("result")
                detail = data.get("detail")
                self.assertTrue(result.get("status"), result)
                self.assertTrue(result.get("value"), result)

                # check enroll url
                enroll_url = detail.get("googleurl", {}).get("value")
                if hashlib == "sha1":
                    self.assertNotIn("&algorithm", enroll_url)
                else:
                    self.assertIn(f"&algorithm={hashlib.upper()}", enroll_url)
                self.assertIn(f"&period={time_step}", enroll_url)

                # check token info
                serial = detail.get("serial")
                token = get_tokens(serial=serial)[0]
                self.assertEqual(hashlib, token.hashlib)
                self.assertEqual(time_step, token.timestep)
                self.assertEqual(otp_len, token.token.otplen)

        # ---- hashlib and time step ----
        # System default
        check_token_init("sha1", 30)

        # Set system default to sha256 and 60 seconds
        set_privacyidea_config("totp.hashlib", "sha256", "public", "")
        set_privacyidea_config("totp.timeStep", "60", "public", "")
        check_token_init("sha256", 60)

        # Set user policy
        set_policy("user_policy", SCOPE.USER, {"totp_hashlib": "sha512", "totp_timestep": "30"})
        check_token_init("sha512", 30)
        delete_policy("user_policy")

        # Set admin policy
        set_policy("admin_policy", SCOPE.ADMIN, {"totp_hashlib": "sha512", "totp_timestep": "30"})
        check_token_init("sha512", 30, auth_header=self.at)
        delete_policy("admin_policy")

        # ---- OTP len ----
        # Set OTP len using the system wide default
        set_privacyidea_config("DefaultOtpLen", 8)
        check_token_init("sha256", 60, 8)

        # override the DefaultOtpLen
        with self.app.test_request_context('/token/init',
                                           method='POST',
                                           data={
                                               "type": "totp",
                                               "otplen": 6,
                                               "totp.hashlib": "sha1",
                                               "hashlib": "sha1",
                                               "genkey": 1,
                                               "user": "selfservice",
                                               "realm": "realm1"},
                                           headers={'Authorization': self.at_user}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            self.assertTrue(result.get("value"))
            detail = res.json.get("detail")
            serial = detail.get("serial")
            token = get_tokens(serial=serial)[0]
            self.assertEqual(token.token.otplen, 6)

        remove_token(serial)
        delete_privacyidea_config("DefaultOtpLen")
        delete_policy("user_enroll")
        delete_policy("admin_enroll")

    def test_26_supply_key_size(self):
        with self.app.test_request_context('/token/init',
                                           method='POST',
                                           data={"type": "HOTP",
                                                 "genkey": '1',
                                                 "pin": "1234",
                                                 "user": "cornelius",
                                                 "keysize": "42",
                                                 "realm": self.realm1},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            data = res.json
            self.assertTrue(res.status_code == 200, res)
            result = data.get("result")
            detail = data.get("detail")
            self.assertTrue(result.get("status"), result)
            self.assertTrue(result.get("value"), result)
            self.assertTrue("value" in detail.get("googleurl"), detail)
            serial = detail.get("serial")
            self.assertTrue("OATH" in serial, detail)
            seed_url = detail.get("otpkey").get("value")
            self.assertEqual(seed_url[:len('seed://')], 'seed://')
            seed = seed_url[len('seed://'):]
            self.assertEqual(len(codecs.decode(seed, 'hex')), 42)
        remove_token(serial)

    def test_27_fail_to_assign_empty_serial(self):
        with self.app.test_request_context('/token/assign',
                                           method='POST',
                                           data={"user": "cornelius",
                                                 "realm": self.realm1,
                                                 "serial": "",
                                                 "pin": "test"},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 400, res)
            result = res.json.get("result")
            self.assertEqual(result.get("status"), False)
            self.assertEqual(result.get("error").get("code"), 905)

    def test_28_enroll_app_with_image_url(self):
        set_policy("imgurl", scope=SCOPE.ENROLL,
                   action="{0!s}=https://example.com/img.png".format(PolicyAction.APPIMAGEURL))
        with self.app.test_request_context('/token/init',
                                           method='POST',
                                           data={"user": "cornelius",
                                                 "genkey": "1",
                                                 "realm": self.realm1,
                                                 "serial": "goog1",
                                                 "pin": "test"},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            detail = res.json.get("detail")
            self.assertTrue(result.get("status"))
            self.assertTrue(result.get("value"))
            self.assertTrue('image=https%3A//example.com/img.png' in detail.get("googleurl").get("value"),
                            detail.get("googleurl"))

        remove_token("goog1")
        delete_policy("imgurl")

    def test_29_user_set_description(self):
        self.authenticate_selfservice_user()
        # create a token for the user
        r = init_token({"serial": "SETDESC01",
                        "otpkey": self.otpkey},
                       user=User("selfservice", "realm1"))
        self.assertTrue(r)

        # create a token, that does not belong to the user
        r = init_token({"serial": "SETDESC02",
                        "otpkey": self.otpkey})
        self.assertTrue(r)

        # policy: allow user to set description
        set_policy(name="SETDESCPOL", scope=SCOPE.USER,
                   action=PolicyAction.SETDESCRIPTION)

        # successful set description on own token
        with self.app.test_request_context('/token/description/SETDESC01',
                                           method='POST',
                                           data={"description": "New Token"},
                                           headers={'Authorization': self.at_user}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            self.assertTrue(result.get("status"))
            self.assertEqual(result.get("value"), 1)

        # check the description of the token
        with self.app.test_request_context('/token/',
                                           method='GET',
                                           query_string={"serial": "SETDESC01"},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            self.assertTrue(result.get("status"))
            self.assertEqual(result.get("value").get("tokens")[0].get("description"),
                             "New Token")

        # fail to set description on foreign token
        with self.app.test_request_context('/token/description',
                                           method='POST',
                                           data={"serial": "SETDESC02",
                                                 "description": "new token"},
                                           headers={'Authorization': self.at_user}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 404, res)
            result = res.json.get("result")
            self.assertFalse(result.get("status"))
            self.assertEqual(result.get("error").get("message"),
                             "The requested token could not be found.")

        # cleanup
        delete_policy("SETDESCPOL")
        remove_token("SETDESC01")
        remove_token("SETDESC02")

    def test_30_force_app_pin(self):
        set_policy("app_pin", scope=SCOPE.ENROLL,
                   action={"hotp_" + PolicyAction.FORCE_APP_PIN: True,
                           "totp_" + PolicyAction.FORCE_APP_PIN: True})
        with self.app.test_request_context('/token/init',
                                           method='POST',
                                           data={"user": "cornelius",
                                                 "genkey": "1",
                                                 "realm": self.realm1,
                                                 "serial": "goog2",
                                                 "type": 'TOTP',
                                                 "pin": "test"},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json["result"]
            detail = res.json["detail"]
            self.assertTrue(result.get("status"))
            self.assertTrue(result.get("value"))
            self.assertTrue("app_force_unlock=pin" in detail.get("googleurl").get("value"),
                            detail.get("googleurl"))
            self.assertTrue("pin=True" in detail.get("googleurl").get("value"),
                            detail.get("googleurl"))

        remove_token("goog2")
        delete_policy('app_pin')

    def test_30a_app_force_unlock(self):
        set_policy("app_force", scope=SCOPE.ENROLL,
                   action={"hotp_" + PolicyAction.APP_FORCE_UNLOCK: 'biometric'})
        with self.app.test_request_context('/token/init',
                                           method='POST',
                                           data={"user": "cornelius",
                                                 "genkey": "1",
                                                 "realm": self.realm1,
                                                 "serial": "goog2",
                                                 "type": 'HOTP',
                                                 "pin": "test"},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json["result"]
            detail = res.json["detail"]
            self.assertTrue(result.get("status"))
            self.assertTrue(result.get("value"))
            self.assertTrue("app_force_unlock=biometric" in detail.get("googleurl").get("value"),
                            detail.get("googleurl"))

        remove_token("goog2")
        delete_policy('app_force')

    def test_31_invalid_serial(self):
        # Run a test with an invalid serial
        with self.app.test_request_context('/token/init',
                                           method='POST',
                                           data={"serial": "invalid/character",
                                                 "genkey": 1},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 400, res)
            result = res.json.get("result")
            self.assertTrue("Invalid serial number" in result.get("error").get("message"))

    def test_32_set_random_pin(self):
        t = init_token({"genkey": 1})
        self.assertEqual(t.token.tokentype, "hotp")

        # We get an error, if there is no policy
        with self.app.test_request_context('/token/setrandompin',
                                           method='POST',
                                           data={"serial": t.token.serial},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 400, res)
            result = res.json.get("result")
            self.assertIn("You need to specify a policy 'otp_pin_set_random' in scope admin.",
                          result.get("error").get("message"))

        # Admin policy: admin is allowed to set random pin
        set_policy("allowed_to_set_pin", scope=SCOPE.ADMIN, action="{0!s}".format(PolicyAction.SETRANDOMPIN))
        # at least we need a otppinrandom policy (but not with length 0
        set_policy("pinpolrandom", scope=SCOPE.ADMIN, action="{0!s}=0".format(PolicyAction.OTPPINSETRANDOM))

        with self.app.test_request_context('/token/setrandompin',
                                           method='POST',
                                           data={"serial": t.token.serial},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 400, res)
            result = res.json.get("result")
            self.assertIn("We have an empty PIN. Please check your policy 'otp_pin_set_random'.",
                          result.get("error").get("message"))

        # at least we need a otppinrandom policy
        set_policy("pinpolrandom", scope=SCOPE.ADMIN, action="{0!s}=10".format(PolicyAction.OTPPINSETRANDOM))

        with self.app.test_request_context('/token/setrandompin',
                                           method='POST',
                                           data={"serial": t.token.serial},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            detail = res.json.get("detail")
            self.assertEqual(10, len(detail.get("pin")))

        # The audit ``action_detail`` distinguishes a generated PIN from a
        # PIN set explicitly via /token/setpin.
        set_policy("allowed_to_set_pin", scope=SCOPE.ADMIN,
                   action=f"{PolicyAction.SETRANDOMPIN}, {PolicyAction.AUDIT}")
        audit_entry = self.find_most_recent_audit_entry(action='POST /token/setrandompin')
        self.assertIn("random", audit_entry.get('action_detail', ''), audit_entry)
        set_policy("allowed_to_set_pin", scope=SCOPE.ADMIN, action=PolicyAction.SETRANDOMPIN)

        # What happens, if we have two contradicting policies:
        set_policy("pinpolrandom2", scope=SCOPE.ADMIN, action="{0!s}=9".format(PolicyAction.OTPPINSETRANDOM))

        with self.app.test_request_context('/token/setrandompin',
                                           method='POST',
                                           data={"serial": t.token.serial},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 403, res)
            result = res.json.get("result")
            # contradicting values
            self.assertEqual(303, result.get("error").get("code"))

        # Now we adapt the priority of the policies:
        set_policy("pinpolrandom2", scope=SCOPE.ADMIN, action="{0!s}=9".format(PolicyAction.OTPPINSETRANDOM),
                   priority=1)
        set_policy("pinpolrandom", scope=SCOPE.ADMIN, action="{0!s}=10".format(PolicyAction.OTPPINSETRANDOM),
                   priority=2)

        with self.app.test_request_context('/token/setrandompin',
                                           method='POST',
                                           data={"serial": t.token.serial},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            detail = res.json.get("detail")
            self.assertEqual(9, len(detail.get("pin")))

        delete_policy("allowed_to_set_pin")
        delete_policy("pinpolrandom")
        delete_policy("pinpolrandom2")

    def test_33_hide_tokeninfo_user(self):
        set_policy(name="hide_tokeninfo_user",
                   scope=SCOPE.USER,
                   action="{0!s}=tokenkind unknown".format(PolicyAction.HIDE_TOKENINFO))
        t = init_token({"genkey": 1}, tokenkind='testing',
                       user=User('cornelius', realm=self.realm1))
        add_tokeninfo(t.token.serial, 'blabla', value='SomeValue')
        for i in ['blabla', 'tokenkind']:
            self.assertIn(i, t.get_tokeninfo(), t.get_tokeninfo())

        # check that the admin user can see all tokeninfo
        with self.app.test_request_context('/token/',
                                           method='GET',
                                           query_string={'serial': t.token.serial},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res)
            result = res.json.get("result")
            self.assertTrue(result.get('status'), result)
            toks = result.get('value').get('tokens')
            self.assertEqual(1, len(toks), toks)
            tok = toks[0]
            self.assertEqual('testing', tok.get('info').get('tokenkind'), tok)
            self.assertEqual('SomeValue', tok.get('info').get('blabla'), tok)

        # check that the "tokenkind" tokeninfo is hidden when calling as user
        with self.app.test_request_context('/auth',
                                           data={"username": 'cornelius',
                                                 "password": 'test'},
                                           method='POST'):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res)
            result = res.json.get("result")
            self.assertTrue(result.get("status"), result)
            user_token = result.get("value").get("token")
        with self.app.test_request_context('/token/',
                                           method='GET',
                                           query_string={'serial': t.token.serial},
                                           headers={'Authorization': user_token}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res)
            result = res.json.get("result")
            self.assertTrue(result.get('status'), result)
            toks = result.get('value').get('tokens')
            self.assertEqual(1, len(toks), toks)
            tok = toks[0]
            self.assertEqual('SomeValue', tok.get('info').get('blabla'), tok)
            self.assertNotIn('tokenkind', tok.get('info'), tok)

        delete_policy('hide_tokeninfo_user')

    def test_34_hide_tokeninfo_admin(self):
        set_policy(name="hide_tokeninfo_admin",
                   scope=SCOPE.ADMIN,
                   action="{0!s}=tokenkind unknown, {1!s}".format(PolicyAction.HIDE_TOKENINFO,
                                                                  PolicyAction.TOKENLIST))
        t = init_token({"genkey": 1}, tokenkind='testing')
        add_tokeninfo(t.token.serial, 'blabla', value='SomeValue')
        for i in ['blabla', 'tokenkind']:
            self.assertIn(i, t.get_tokeninfo(), t.get_tokeninfo())

        # check that the admin user can't see the tokenkind info
        with self.app.test_request_context('/token/',
                                           method='GET',
                                           query_string={'serial': t.token.serial},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res)
            result = res.json.get("result")
            self.assertTrue(result.get('status'), result)
            toks = result.get('value').get('tokens')
            self.assertEqual(1, len(toks), toks)
            tok = toks[0]
            self.assertEqual('SomeValue', tok.get('info').get('blabla'), tok)
            self.assertNotIn('tokenkind', tok.get('info'), tok)

        delete_policy('hide_tokeninfo_admin')

    def test_35_delete_expired_challenge_endpoint(self):
        from privacyidea.models import Challenge

        # Add two expired challenges and one valid challenge to the DB
        Challenge.query.delete()
        Challenge(serial='0', validitytime=0).save()
        Challenge(serial='1', validitytime=0).save()
        Challenge(serial='2', validitytime=300).save()

        start_cnt = Challenge.query.count()
        self.assertEqual(
            start_cnt, 3,
            f"expected three challenges before deletion, found {start_cnt}")

        # delete the expired challenges
        with self.app.test_request_context(
                '/token/challenges/expired',
                method='DELETE',
                headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertEqual(res.status_code, 200, res.data)

            result = res.json.get("result")
            self.assertTrue(result["status"], result)
            self.assertTrue(result["value"]["status"], result)

        # verify that the table is empty
        remaining = Challenge.query.count()
        self.assertEqual(
            remaining, 1,
            f"challenge-cache contains {remaining} rows")

    def test_40_init_verify_hotp_token(self):
        set_policy("verify_toks1", scope=SCOPE.ENROLL, action="{0!s}=hotp top".format(PolicyAction.VERIFY_ENROLLMENT))
        set_policy("verify_toks2", scope=SCOPE.ENROLL, action="{0!s}=HOTP email".format(PolicyAction.VERIFY_ENROLLMENT))
        set_policy("require_description", scope=SCOPE.ENROLL,
                   action="{0!s}=hotp".format(PolicyAction.REQUIRE_DESCRIPTION))
        set_policy("enroll", scope=SCOPE.ADMIN, action=["enrollHOTP"])
        # Enroll an HOTP token
        with self.app.test_request_context('/token/init',
                                           method='POST',
                                           data={"otpkey": self.otpkey},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertEqual(403, res.status_code)
            result = res.json.get("result")
            self.assertFalse(result.get("status"))
            self.assertEqual("Description required for hotp token.", result.get("error").get("message"))

        with self.app.test_request_context('/token/init',
                                           method='POST',
                                           data={"otpkey": self.otpkey,
                                                 "description": "something"},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            detail = res.json.get("detail")
            result = res.json.get("result")
            self.assertTrue(result.get("status"))
            self.assertTrue(result.get("value"))
            self.assertEqual(detail.get("rollout_state"), RolloutState.VERIFY_PENDING, detail)
            self.assertEqual(detail.get("verify").get("message"), VERIFY_ENROLLMENT_MESSAGE, detail)
            serial = detail.get("serial")
            tokenobj_list = get_tokens(serial=serial)
            # Check the token rollout state
            self.assertEqual(tokenobj_list[0].token.rollout_state, RolloutState.VERIFY_PENDING)

        # Try to authenticate with this not readily enrolled token and fail
        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={'serial': serial,
                                                 'pass': self.valid_otp_values[0]}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            # we fail to authenticate with a token, that is in state verify_pending
            result = res.json.get("result")
            detail = res.json.get("detail")
            self.assertFalse(result.get("value"))
            self.assertEqual("Token is not yet enrolled", detail.get("message"))

        # Now run the second step: verify enrollment, but fail with a wrong OTP value
        with self.app.test_request_context('/token/init',
                                           method='POST',
                                           data={"serial": serial,
                                                 "verify": "111111"},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertEqual(400, res.status_code)
            result = res.json.get("result")
            self.assertFalse(result.get("status"))
            self.assertEqual(result.get("error").get("code"), 905)
            self.assertEqual(result.get("error").get("message"), "ERR905: Verification of the new token failed.")

        # Now run the second step: verify enrollment and test again
        with self.app.test_request_context('/token/init',
                                           method='POST',
                                           data={"serial": serial,
                                                 "verify": self.valid_otp_values[1]},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            self.assertTrue(result.get("status"))
            self.assertTrue(result.get("value"))
            tokenobj_list = get_tokens(serial=serial)
            # Check the token rollout state, it is empty now.
            self.assertEqual(RolloutState.ENROLLED, tokenobj_list[0].token.rollout_state)

        delete_policy("verify_toks1")
        delete_policy("verify_toks2")
        delete_policy("require_description")
        delete_policy("enroll")

    @mock.patch('privacyidea.lib.smtpserver.smtplib.SMTP', autospec=True)
    def test_41_init_verify_email_token(self, smtp_mock):
        smtp_inst = smtp_mock.return_value
        smtp_inst.sendmail.return_value = {"user@example.com": (200, 'OK')}

        set_policy("verify_toks1", scope=SCOPE.ENROLL, action="{0!s}=email".format(PolicyAction.VERIFY_ENROLLMENT))
        # The verification is not bound to the validity time of the sent value
        set_privacyidea_config("email.validtime", 1)
        set_policy("email_challenge_text", scope=SCOPE.AUTH,
                   action=f"email_{PolicyAction.CHALLENGETEXT}=ENTER EMAIL TOKEN")
        set_policy("enroll", scope=SCOPE.ADMIN, action=["enrollEMAIL"])
        # Enroll an email token
        # TODO: Check mock mailserver for correct email subject and text
        with self.app.test_request_context('/token/init',
                                           method='POST',
                                           data={"otpkey": self.otpkey,
                                                 "type": "email",
                                                 "email": "user@example.com"},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            detail = res.json.get("detail")
            result = res.json.get("result")
            self.assertTrue(result.get("status"))
            self.assertTrue(result.get("value"))
            self.assertEqual(detail.get("rollout_state"), RolloutState.VERIFY_PENDING)
            self.assertEqual(detail.get("verify").get("message"), "ENTER EMAIL TOKEN", detail)
            serial = detail.get("serial")
            tokenobj_list = get_tokens(serial=serial)
            # Check the token rollout state
            self.assertEqual(tokenobj_list[0].token.rollout_state, RolloutState.VERIFY_PENDING)

        # Now run the second step after the validity time: verify enrollment and test again
        with (clock_moved_forward(2),
              self.app.test_request_context('/token/init',
                                            method='POST',
                                            data={"serial": serial,
                                                  "type": "email",
                                                  "verify": self.valid_otp_values[1]},
                                            headers={'Authorization': self.at})):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            self.assertTrue(result.get("status"))
            self.assertTrue(result.get("value"))
            tokenobj_list = get_tokens(serial=serial)
            # Check the token rollout state, it is empty now.
            self.assertEqual(RolloutState.ENROLLED, tokenobj_list[0].token.rollout_state)

        delete_policy("verify_toks1")
        delete_policy("email_challenge_text")
        remove_token(serial=serial)
        delete_privacyidea_config("email.validtime")
        delete_policy("enroll")

    @mock.patch("privacyidea.lib.smsprovider.HttpSMSProvider.requests",
                autospec=True)
    def test_42_init_verify_sms_token(self, req_mock):
        resp_mock = mock.MagicMock(spec=requests.Response)
        resp_mock.status_code = 200
        req_mock.post.return_value = resp_mock

        smsgw_id = "mySMSGW"
        set_smsgateway(
            smsgw_id,
            "privacyidea.lib.smsprovider.HttpSMSProvider.HttpSMSProvider",
            description="test",
            options={"HTTP_METHOD": "POST",
                     "URL": "sms.example.com",
                     "text": "{otp}",
                     "phone": "{phone}"})

        set_privacyidea_config("sms.identifier", smsgw_id)
        # The verification is not bound to the validity time of the sent value
        set_privacyidea_config("sms.providerTimeout", 1)
        set_policy("verify_toks1", scope=SCOPE.ENROLL,
                   action="{0!s}=sms".format(PolicyAction.VERIFY_ENROLLMENT))
        sms_text = "YOUR SMS TOKEN: {otp}"
        set_policy(name="smstext", scope=SCOPE.AUTH,
                   action=f"{SMSAction.SMSTEXT}={sms_text}")
        set_policy("enroll", scope=SCOPE.ADMIN, action=["enrollSMS"])

        # Enroll an SMS token
        with self.app.test_request_context('/token/init',
                                           method='POST',
                                           data={"otpkey": self.otpkey,
                                                 "type": "sms",
                                                 "phone": "+123456"},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            detail = res.json.get("detail")
            result = res.json.get("result")
            self.assertTrue(result.get("status"))
            self.assertTrue(result.get("value"))
            self.assertEqual(detail.get("rollout_state"), RolloutState.VERIFY_PENDING)
            # Without a challenge-text policy we get the default challenge message for SMS tokens
            self.assertEqual("Enter the OTP from the SMS:", detail.get("verify").get("message"), detail)
            calls = req_mock.post.mock_calls
            self.assertEqual("sms.example.com", calls[0][1][0], calls)
            # check that we sent the correct SMS text (via policy)
            self.assertIn("YOUR SMS TOKEN:", calls[0][2]['data']['text'], calls[0][2])
            serial = detail.get("serial")
            tokenobj_list = get_tokens(serial=serial)
            # Check the token rollout state
            self.assertEqual(tokenobj_list[0].token.rollout_state, RolloutState.VERIFY_PENDING)

        # Now run the second step after the validity time: verify enrollment and test again
        with (clock_moved_forward(2),
              self.app.test_request_context('/token/init',
                                            method='POST',
                                            data={"serial": serial,
                                                  "type": "sms",
                                                  "verify": self.valid_otp_values[1]},
                                            headers={'Authorization': self.at})):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            self.assertTrue(result.get("status"))
            self.assertTrue(result.get("value"))
            tokenobj_list = get_tokens(serial=serial)
            # Check the token rollout state, it is empty now.
            self.assertEqual(RolloutState.ENROLLED, tokenobj_list[0].token.rollout_state)

        delete_policy("verify_toks1")
        delete_policy("smstext")
        delete_smsgateway(smsgw_id)
        delete_privacyidea_config("sms.providerTimeout")
        delete_policy("enroll")

    def test_43_init_verify_index_token(self):
        set_policy("verify_toks1", scope=SCOPE.ENROLL,
                   action="{0!s}=indexedsecret".format(PolicyAction.VERIFY_ENROLLMENT))
        # Enroll an indexed secret token
        SECRET = "ABCDEFGHIJHK"
        with self.app.test_request_context('/token/init',
                                           method='POST',
                                           data={"otpkey": SECRET,
                                                 "type": "indexedsecret"},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            detail = res.json.get("detail")
            secret = detail.get("otpkey").get("value").split("/")[2]
            result = res.json.get("result")
            self.assertTrue(result.get("status"))
            self.assertTrue(result.get("value"))
            self.assertEqual(SECRET, secret)
            self.assertEqual(RolloutState.VERIFY_PENDING, detail.get("rollout_state"))
            message = detail.get("verify").get("message")
            self.assertTrue(message.startswith("Please enter the positions"))
            serial = detail.get("serial")
            tokenobj_list = get_tokens(serial=serial)
            # Check the token rollout state
            self.assertEqual(RolloutState.VERIFY_PENDING, tokenobj_list[0].token.rollout_state)
            # Check the default otplen
            self.assertEqual(6, tokenobj_list[0].token.otplen)
            s_pos = message.strip("Please enter the positions ").strip(" from your secret.")
            positions = [int(x) for x in s_pos.split(",")]

        # Now run the second step: verify enrollment and test again
        otp = ""
        for x in positions:
            otp += secret[x - 1]
        with self.app.test_request_context('/token/init',
                                           method='POST',
                                           data={"serial": serial,
                                                 "type": "indexedsecret",
                                                 "verify": otp},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            self.assertTrue(result.get("status"))
            self.assertTrue(result.get("value"))
            tokenobj_list = get_tokens(serial=serial)
            # Check the token rollout state, it is empty now.
            self.assertEqual(RolloutState.ENROLLED, tokenobj_list[0].token.rollout_state)
            # Check the default otplen of the token
            self.assertEqual(6, tokenobj_list[0].token.otplen)

        delete_policy("verify_toks1")

    def test_44_init_verify_paper_token(self):
        set_policy("verify_paper_toks", scope=SCOPE.ENROLL,
                   action="{0!s}=paper".format(PolicyAction.VERIFY_ENROLLMENT))
        # Enroll a PAPER token
        with self.app.test_request_context('/token/init',
                                           method='POST',
                                           data={
                                               "otpkey": self.otpkey,
                                               "type": "paper"},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res)
            detail = res.json.get("detail")
            result = res.json.get("result")
            self.assertTrue(result.get("status"), result)
            self.assertTrue(result.get("value"), result)
            self.assertEqual(detail.get("rollout_state"), RolloutState.VERIFY_PENDING, detail)
            self.assertEqual(detail.get("verify").get("message"), VERIFY_ENROLLMENT_MESSAGE, detail)
            otps = detail.get("otps")
            serial = detail.get("serial")
            tokenobj_list = get_tokens(serial=serial)
            # Check the token rollout state
            self.assertEqual(tokenobj_list[0].token.rollout_state, RolloutState.VERIFY_PENDING)

        # Try to authenticate with this not readily enrolled token and fail
        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={'serial': serial,
                                                 'pass': otps['0']}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            # we fail to authenticate with a token, that is in state verify_pending
            result = res.json.get("result")
            detail = res.json.get("detail")
            self.assertFalse(result.get("value"), result)
            self.assertEqual("Token is not yet enrolled", detail.get("message"), detail)

        # Now run the second step: verify enrollment, but fail with a wrong OTP value
        with self.app.test_request_context('/token/init',
                                           method='POST',
                                           data={"serial": serial,
                                                 "verify": "111111"},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertEqual(400, res.status_code)
            result = res.json.get("result")
            self.assertFalse(result.get("status"), result)
            self.assertEqual(result.get("error").get("code"), 905, result)
            self.assertEqual(result.get("error").get("message"),
                             "ERR905: Verification of the new token failed.", result)

        # Now run the second step: verify enrollment and test again
        with self.app.test_request_context('/token/init',
                                           method='POST',
                                           data={"serial": serial,
                                                 "verify": otps['1']},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            self.assertTrue(result.get("status"), result)
            self.assertTrue(result.get("value"), result)
            tokenobj_list = get_tokens(serial=serial)
            # Check the token rollout state, it is empty now.
            self.assertEqual(RolloutState.ENROLLED, tokenobj_list[0].token.rollout_state)

        delete_policy("verify_paper_toks")

    def test_45_init_verify_tan_token(self):
        set_policy("verify_tan_toks", scope=SCOPE.ENROLL,
                   action="{0!s}=tan".format(PolicyAction.VERIFY_ENROLLMENT))
        # Enroll a PAPER token
        with self.app.test_request_context('/token/init',
                                           method='POST',
                                           data={
                                               "otpkey": self.otpkey,
                                               "type": "tan"},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            detail = res.json.get("detail")
            result = res.json.get("result")
            self.assertTrue(result.get("status"), result)
            self.assertTrue(result.get("value"), result)
            self.assertEqual(detail.get("rollout_state"), RolloutState.VERIFY_PENDING, detail)
            self.assertEqual(detail.get("verify").get("message"), VERIFY_ENROLLMENT_MESSAGE, detail)
            otps = detail.get("otps")
            serial = detail.get("serial")
            tokenobj_list = get_tokens(serial=serial)
            # Check the token rollout state
            self.assertEqual(tokenobj_list[0].token.rollout_state, RolloutState.VERIFY_PENDING)

        # Try to authenticate with this not readily enrolled token and fail
        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={'serial': serial,
                                                 'pass': otps['0']}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            # we fail to authenticate with a token, that is in state verify_pending
            result = res.json.get("result")
            detail = res.json.get("detail")
            self.assertFalse(result.get("value"), result)
            self.assertEqual("Token is not yet enrolled", detail.get("message"), detail)

        # Now run the second step: verify enrollment, but fail with a wrong OTP value
        with self.app.test_request_context('/token/init',
                                           method='POST',
                                           data={"serial": serial,
                                                 "verify": "111111"},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertEqual(400, res.status_code)
            result = res.json.get("result")
            self.assertFalse(result.get("status"), result)
            self.assertEqual(result.get("error").get("code"), 905, result)
            self.assertEqual(result.get("error").get("message"),
                             "ERR905: Verification of the new token failed.", result)

        # Now run the second step: verify enrollment and test again
        with self.app.test_request_context('/token/init',
                                           method='POST',
                                           data={"serial": serial,
                                                 "verify": otps['1']},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            self.assertTrue(result.get("status"), result)
            self.assertTrue(result.get("value"), result)
            tokenobj_list = get_tokens(serial=serial)
            # Check the token rollout state, it is empty now.
            self.assertEqual(RolloutState.ENROLLED, tokenobj_list[0].token.rollout_state)

        delete_policy("verify_tan_toks")

    # TODO: Add verify enrollment tests for DayPassword, TOTP and Daplug Token

    def test_50_init_token_with_required_description(self):
        # set require_description policy with value = 'hotp'
        set_policy(name="require_description",
                   scope=SCOPE.ENROLL,
                   action=["{0!s}=hotp".format(PolicyAction.REQUIRE_DESCRIPTION)])
        with self.app.test_request_context('/token/init',
                                           method='POST',
                                           data={
                                               "otpkey": self.otpkey,
                                               "type": "hotp"},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            result = res.json.get("result")
            # a policyerror should be raised because hotp needs a description
            self.assertEqual(result.get("error").get("message"),
                             "Description required for hotp token.")

        with self.app.test_request_context('/token/init',
                                           method='POST',
                                           data={
                                               "otpkey": self.otpkey,
                                               "type": "hotp",
                                               "description": "test"},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            # description is set, token should be rolled out
            self.assertTrue(res.status_code == 200, res)

        with self.app.test_request_context('/token/init',
                                           method='POST',
                                           data={
                                               "otpkey": self.otpkey,
                                               "type": "totp"},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            # check if rollout work as expected, if the token-type is not specified in require_description_pol
            self.assertTrue(res.status_code == 200, res)

        with self.app.test_request_context('/token/init',
                                           method='POST',
                                           data={
                                               "otpkey": self.otpkey,
                                               "description": "test"},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            # check if rollout work as expected with no type set.
            self.assertTrue(res.status_code == 200, res)

        delete_policy("require_description")

    def test_60_list_tokens_for_user(self):
        self.setUp_user_realms()
        tok = init_token({"genkey": 1},
                         user=User(
                             login="usernotoken", realm=self.realm1,
                             resolver=self.resolvername1))
        # List tokens of user
        with self.app.test_request_context("/token/",
                                           method="GET",
                                           query_string=urlencode({
                                               "user": "usernotoken",
                                               "realm": self.realm1}),
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res)
            result = res.json.get("result")
            self.assertTrue(result.get("status"), result)
            self.assertEqual(1, result.get("value").get("count"), result)
            token = result.get("value").get("tokens")[0]
            self.assertEqual(tok.get_serial(), token.get("serial"), token)
        remove_token(tok.get_serial())

    def test_61_list_tokens_realm(self):
        self.setUp_user_realm2()

        # create token for a user and an additional token realm
        token = init_token({"type": "hotp", "genkey": True}, user=User(login="hans", realm=self.realm2))
        token.set_realms([self.realm1, self.realm2])

        # set policy for helpdesk admin
        set_policy("helpdesk", scope=SCOPE.ADMIN, action=PolicyAction.TOKENLIST, realm=self.realm1)

        # List tokens for serial (before request will also add user as parameter)
        with self.app.test_request_context("/token/",
                                           method="GET",
                                           query_string={"serial": token.get_serial()},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res)
            result = res.json.get("result")
            self.assertTrue(result.get("status"), result)
            self.assertEqual(1, len(result.get("value").get("tokens")))
            self.assertEqual(token.get_serial(), result.get("value").get("tokens")[0].get("serial"))

        remove_token(token.get_serial())
        delete_policy("helpdesk")

    def test_62_list_tokens_realm_only_filter(self):
        """GET /token/?realm=X without a user param must return tokens assigned
        to users in that realm and must not raise ERR904."""
        self.setUp_user_realms()
        self.setUp_user_realm2()

        tok_realm1 = init_token({"genkey": 1},
                                user=User(login="cornelius", realm=self.realm1,
                                          resolver=self.resolvername1))
        tok_realm2 = init_token({"genkey": 1},
                                user=User(login="hans", realm=self.realm2,
                                          resolver=self.resolvername1))

        # realm filter without user param - must succeed and only return realm1 tokens
        with self.app.test_request_context("/token/",
                                           method="GET",
                                           query_string=urlencode({"realm": self.realm1}),
                                           headers={"Authorization": self.at}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res.json)
            value = res.json["result"]["value"]
            serials = [t["serial"] for t in value["tokens"]]
            self.assertIn(tok_realm1.get_serial(), serials)
            self.assertNotIn(tok_realm2.get_serial(), serials)

        remove_token(tok_realm1.get_serial())
        remove_token(tok_realm2.get_serial())

    def test_62a_list_tokens_comma_separated_tokenrealm(self):
        """GET /token/?tokenrealm=realm1,realm2 must return tokens from both
        realms in a single request."""
        self.setUp_user_realms()
        self.setUp_user_realm2()

        tok_r1 = init_token({"genkey": 1}, tokenrealms=[self.realm1])
        tok_r2 = init_token({"genkey": 1}, tokenrealms=[self.realm2])

        # Comma-separated tokenrealm returns tokens from both realms
        with self.app.test_request_context("/token/",
                                           method="GET",
                                           query_string=urlencode({"tokenrealm": f"{self.realm1},{self.realm2}"}),
                                           headers={"Authorization": self.at}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res.json)
            value = res.json["result"]["value"]
            serials = [t["serial"] for t in value["tokens"]]
            self.assertIn(tok_r1.get_serial(), serials)
            self.assertIn(tok_r2.get_serial(), serials)

        # Single tokenrealm still works - only realm1
        with self.app.test_request_context("/token/",
                                           method="GET",
                                           query_string=urlencode({"tokenrealm": self.realm1}),
                                           headers={"Authorization": self.at}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res.json)
            value = res.json["result"]["value"]
            serials = [t["serial"] for t in value["tokens"]]
            self.assertIn(tok_r1.get_serial(), serials)
            self.assertNotIn(tok_r2.get_serial(), serials)

        remove_token(tok_r1.get_serial())
        remove_token(tok_r2.get_serial())

    def test_63_list_tokens_user_role_cannot_escalate(self):
        """A caller with role 'user' must not be able to list tokens of other
        users by passing user= or realm= query parameters."""
        self.setUp_user_realms()
        # authenticate as 'selfservice' (user role)
        self.authenticate_selfservice_user()

        # token assigned to a different user
        other_token = init_token({"genkey": 1},
                                 user=User(login="cornelius", realm=self.realm1,
                                           resolver=self.resolvername1))
        # token assigned to selfservice (the logged-in user)
        own_token = init_token({"genkey": 1},
                               user=User(login="selfservice", realm=self.realm1,
                                         resolver=self.resolvername1))

        try:
            # Attempt 1: user role tries ?user=cornelius - must only see own tokens
            with self.app.test_request_context("/token/",
                                               method="GET",
                                               query_string=urlencode({
                                                   "user": "cornelius",
                                                   "realm": self.realm1}),
                                               headers={"Authorization": self.at_user}):
                res = self.app.full_dispatch_request()
                self.assertEqual(200, res.status_code, res.json)
                value = res.json["result"]["value"]
                serials = [t["serial"] for t in value["tokens"]]
                # must not see cornelius' token
                self.assertNotIn(other_token.get_serial(), serials,
                                 "user role must not see another user's token via user= param")
                # must only see own token
                self.assertIn(own_token.get_serial(), serials,
                              "user role must still see their own token")

            # Attempt 2: user role tries ?realm=realm1 without user - must only see own tokens
            with self.app.test_request_context("/token/",
                                               method="GET",
                                               query_string=urlencode({"realm": self.realm1}),
                                               headers={"Authorization": self.at_user}):
                res = self.app.full_dispatch_request()
                self.assertEqual(200, res.status_code, res.json)
                value = res.json["result"]["value"]
                serials = [t["serial"] for t in value["tokens"]]
                self.assertNotIn(other_token.get_serial(), serials,
                                 "user role must not see another user's token via realm= param")
                self.assertIn(own_token.get_serial(), serials,
                              "user role must still see their own token")
        finally:
            remove_token(other_token.get_serial())
            remove_token(own_token.get_serial())

    def test_64_list_tokens_unresolvable_user_raises_err904(self):
        """GET /token/?user=nonexistent&realm=X must return ERR904 when the
        user does not exist in any resolver of that realm.
        that behavior is not great, but it is what it is."""
        self.setUp_user_realms()

        with self.app.test_request_context("/token/",
                                           method="GET",
                                           query_string=urlencode({
                                               "user": "no_such_user_xyz",
                                               "realm": self.realm1}),
                                           headers={"Authorization": self.at}):
            res = self.app.full_dispatch_request()
            self.assertEqual(400, res.status_code, res.json)
            self.assertEqual(904, res.json["result"]["error"]["code"])
        set_policy("enroll", scope=SCOPE.ADMIN, action="enrollHOTP, enrollTOTP, enrollMOTP, enrollAPPLSPEC")
        # No policy set: but if genkey and otpkey are not provided, genkey is also set to true
        with self.app.test_request_context('/token/init',
                                           method='POST',
                                           data={"type": "hotp"},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res)
            serial = res.json["detail"].get("serial")
            remove_token(serial)

        # Set policy to enforce genkey
        set_policy("hotp_genkey", scope=SCOPE.ADMIN, action=f"hotp_{PolicyAction.FORCE_SERVER_GENERATE}")
        with self.app.test_request_context('/token/init',
                                           method='POST',
                                           data={"type": "hotp"},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res)
            serial = res.json["detail"].get("serial")
            remove_token(serial)

        # passing key will be ignored
        otpkey = "3132333435363738393031323334353637383930"
        with self.app.test_request_context('/token/init',
                                           method='POST',
                                           data={"type": "hotp", "otpkey": otpkey},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res)
            result = res.json.get("detail")
            used_key = result.get("otpkey").get("value")
            self.assertNotIn(otpkey, used_key)
            serial = res.json["detail"].get("serial")
            remove_token(serial)
        delete_policy("hotp_genkey")

        # TOTP
        set_policy("totp_genkey", scope=SCOPE.ADMIN, action=f"totp_{PolicyAction.FORCE_SERVER_GENERATE}")
        otpkey = "3132333435363738393031323334353637383930"
        with self.app.test_request_context('/token/init',
                                           method='POST',
                                           data={"type": "totp", "otpkey": otpkey},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res)
            result = res.json.get("detail")
            used_key = result.get("otpkey").get("value")
            self.assertNotIn(otpkey, used_key)
            serial = res.json["detail"].get("serial")
            remove_token(serial)
        delete_policy("totp_genkey")

        # MOTP
        set_policy("motp_genkey", scope=SCOPE.ADMIN, action=f"motp_{PolicyAction.FORCE_SERVER_GENERATE}")
        otpkey = "3132333435363738393031323334353637383930"
        with self.app.test_request_context('/token/init',
                                           method='POST',
                                           data={"type": "motp", "otpkey": otpkey, "motppin": "123"},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res)
            result = res.json.get("detail")
            used_key = result.get("otpkey").get("value")
            self.assertNotIn(otpkey, used_key)
            serial = res.json["detail"].get("serial")
            remove_token(serial)
        delete_policy("motp_genkey")

        # applspec, which only enrolls with a defined service ID
        set_serviceid("123", "the service of the token below")
        set_policy("applspec_genkey", scope=SCOPE.ADMIN, action=f"applspec_{PolicyAction.FORCE_SERVER_GENERATE}")
        otpkey = "3132333435363738393031323334353637383930"
        with self.app.test_request_context('/token/init',
                                           method='POST',
                                           data={"type": "applspec", "otpkey": otpkey, "service_id": "123"},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res)
            result = res.json.get("detail")
            used_key = result.get("otpkey").get("value")
            self.assertNotIn(otpkey, used_key)
            serial = res.json["detail"].get("serial")
            remove_token(serial)
        delete_policy("applspec_genkey")
        delete_policy("enroll")

    def test_64a_list_tokens_resolver_filter(self):
        """The resolver filter returns the tokens of the users of that resolver, with and without a
        realm parameter, case-insensitive and with '*' as wildcard."""
        self.setUp_user_realms()
        save_resolver({"resolver": self.resolvername3, "type": "passwdresolver", "fileName": PWFILE2})
        set_realm(self.realm1, [{"name": self.resolvername1}, {"name": self.resolvername3}])

        token_resolver1 = init_token({"genkey": 1}, user=User("cornelius", self.realm1, self.resolvername1))
        token_resolver3 = init_token({"genkey": 1}, user=User("daemon", self.realm1, self.resolvername3))
        token_unassigned = init_token({"genkey": 1}, tokenrealms=[self.realm1])

        def list_serials(query):
            with self.app.test_request_context("/token/", method="GET", query_string=urlencode(query),
                                               headers={"Authorization": self.at}):
                res = self.app.full_dispatch_request()
                self.assertEqual(200, res.status_code, res.json)
                return [t["serial"] for t in res.json["result"]["value"]["tokens"]]

        try:
            serials = list_serials({"resolver": self.resolvername3, "pagesize": 100})
            self.assertListEqual([token_resolver3.get_serial()], serials)

            # The resolver is also applied in combination with the realm
            serials = list_serials({"realm": self.realm1, "resolver": self.resolvername3, "pagesize": 100})
            self.assertListEqual([token_resolver3.get_serial()], serials)

            # The name is matched case-insensitively
            serials = list_serials({"resolver": self.resolvername3.upper(), "pagesize": 100})
            self.assertListEqual([token_resolver3.get_serial()], serials)

            # A wildcard matches both resolvers, but never a token without an owner
            serials = list_serials({"resolver": "res*", "pagesize": 100})
            self.assertIn(token_resolver1.get_serial(), serials)
            self.assertIn(token_resolver3.get_serial(), serials)
            self.assertNotIn(token_unassigned.get_serial(), serials)

            # A resolver that does not exist matches nothing
            self.assertListEqual([], list_serials({"resolver": "no_such_resolver", "pagesize": 100}))

            # A resolver of only wildcards is no filter at all
            serials = list_serials({"resolver": "*", "pagesize": 100})
            self.assertIn(token_unassigned.get_serial(), serials)
        finally:
            remove_token(token_resolver1.get_serial())
            remove_token(token_resolver3.get_serial())
            remove_token(token_unassigned.get_serial())
            set_realm(self.realm1, [{"name": self.resolvername1}])

    def test_64b_list_tokens_userid_filter(self):
        """The userid filter returns the tokens of the owner with that user id."""
        self.setUp_user_realms()
        cornelius = User("cornelius", self.realm1, self.resolvername1)
        selfservice = User("selfservice", self.realm1, self.resolvername1)
        token_cornelius = init_token({"genkey": 1}, user=cornelius)
        token_selfservice = init_token({"genkey": 1}, user=selfservice)
        token_unassigned = init_token({"genkey": 1}, tokenrealms=[self.realm1])

        def list_serials(query):
            with self.app.test_request_context("/token/", method="GET", query_string=urlencode(query),
                                               headers={"Authorization": self.at}):
                res = self.app.full_dispatch_request()
                self.assertEqual(200, res.status_code, res.json)
                return [t["serial"] for t in res.json["result"]["value"]["tokens"]]

        try:
            serials = list_serials({"userid": cornelius.uid, "pagesize": 100})
            self.assertIn(token_cornelius.get_serial(), serials)
            self.assertNotIn(token_selfservice.get_serial(), serials)
            self.assertNotIn(token_unassigned.get_serial(), serials)

            serials = list_serials({"userid": selfservice.uid, "pagesize": 100})
            self.assertIn(token_selfservice.get_serial(), serials)
            self.assertNotIn(token_cornelius.get_serial(), serials)

            # A wildcard matches several user ids, but never a token without an owner
            serials = list_serials({"userid": "100*", "pagesize": 100})
            self.assertIn(token_cornelius.get_serial(), serials)
            self.assertIn(token_selfservice.get_serial(), serials)
            self.assertNotIn(token_unassigned.get_serial(), serials)

            # A user id that does not exist matches nothing
            self.assertListEqual([], list_serials({"userid": "999999", "pagesize": 100}))
        finally:
            remove_token(token_cornelius.get_serial())
            remove_token(token_selfservice.get_serial())
            remove_token(token_unassigned.get_serial())

    def test_64c_list_tokens_unknown_realm_returns_empty_list(self):
        """Both realm filters of the endpoint return an empty list for a realm that does not exist."""
        self.setUp_user_realms()
        token = init_token({"genkey": 1}, user=User("cornelius", self.realm1, self.resolvername1))

        try:
            for query in ({"realm": "no_such_realm"}, {"tokenrealm": "no_such_realm"}):
                with self.app.test_request_context("/token/", method="GET", query_string=urlencode(query),
                                                   headers={"Authorization": self.at}):
                    res = self.app.full_dispatch_request()
                    self.assertEqual(200, res.status_code, res.json)
                    self.assertListEqual([], res.json["result"]["value"]["tokens"], query)
                    self.assertEqual(0, res.json["result"]["value"]["count"], query)
        finally:
            remove_token(token.get_serial())

    def test_64d_user_role_is_limited_to_own_tokens(self):
        """A caller with role 'user' only ever sees and modifies the tokens of the user they are
        logged in as, also when a resolver or a userid of another user is passed."""
        self.setUp_user_realms()
        save_resolver({"resolver": self.resolvername3, "type": "passwdresolver", "fileName": PWFILE2})
        set_realm(self.realm1, [{"name": self.resolvername1}, {"name": self.resolvername3}])
        self.authenticate_selfservice_user()

        other_user = User("daemon", self.realm1, self.resolvername3)
        other_token = init_token({"genkey": 1}, user=other_user)
        own_token = init_token({"genkey": 1}, user=User("selfservice", self.realm1, self.resolvername1))
        set_policy("userpol", scope=SCOPE.USER,
                   action=f"{PolicyAction.DELETE},{PolicyAction.DISABLE},{PolicyAction.SETDESCRIPTION}")

        try:
            # Neither a foreign resolver nor a foreign userid widens the list beyond the own token
            for widen in ({"resolver": self.resolvername3}, {"userid": other_user.uid}):
                with self.app.test_request_context("/token/", method="GET",
                                                   query_string=urlencode({**widen, "pagesize": 100}),
                                                   headers={"Authorization": self.at_user}):
                    res = self.app.full_dispatch_request()
                    self.assertEqual(200, res.status_code, res.json)
                    serials = [t["serial"] for t in res.json["result"]["value"]["tokens"]]
                    self.assertIn(own_token.get_serial(), serials, widen)
                    self.assertNotIn(other_token.get_serial(), serials, widen)

            # The token of the other user can not be modified or deleted
            for url, method, data in (("/token/description", "POST",
                                       {"serial": other_token.get_serial(), "description": "changed",
                                        "resolver": self.resolvername3}),
                                      ("/token/disable", "POST",
                                       {"serial": other_token.get_serial(), "resolver": self.resolvername3}),
                                      (f"/token/{other_token.get_serial()}", "DELETE",
                                       {"resolver": self.resolvername3})):
                with self.app.test_request_context(url, method=method, data=data,
                                                   headers={"Authorization": self.at_user}):
                    res = self.app.full_dispatch_request()
                    self.assertEqual(404, res.status_code, res.json)
                    self.assertEqual(601, res.json["result"]["error"]["code"], res.json)

            self.assert_empty_string(other_token.token.description)
            self.assertTrue(other_token.token.active)
            self.assertTrue(token_exist(other_token.get_serial()))

            # The own token can be modified
            with self.app.test_request_context("/token/description", method="POST",
                                               data={"serial": own_token.get_serial(),
                                                     "description": "changed"},
                                               headers={"Authorization": self.at_user}):
                res = self.app.full_dispatch_request()
                self.assertEqual(200, res.status_code, res.json)
        finally:
            delete_policy("userpol")
            remove_token(other_token.get_serial())
            remove_token(own_token.get_serial())
            set_realm(self.realm1, [{"name": self.resolvername1}])

    def test_64e_applspec_generated_password_follows_policies(self):
        """The password of an application specific password token is generated according to the policies
        applspec.length and applspec.contents. Request parameters with these names are ignored, so neither an
        administrator nor a user can choose the password when the server is forced to generate it."""
        self.setUp_user_realms()
        self.authenticate_selfservice_user()
        set_serviceid("mail", "the service of the tokens below")
        set_policy("admin_enroll", scope=SCOPE.ADMIN,
                   action=f"enrollAPPLSPEC, applspec_{PolicyAction.FORCE_SERVER_GENERATE}")
        set_policy("user_enroll", scope=SCOPE.USER,
                   action=f"enrollAPPLSPEC, applspec_{PolicyAction.FORCE_SERVER_GENERATE}")
        manipulated = {"applspec.length": "4", "applspec.contents": "[0]", "otpkey": "0000"}

        def enroll(auth, data):
            with self.app.test_request_context('/token/init', method='POST',
                                               data={"type": "applspec", "service_id": "mail", **data},
                                               headers={'Authorization': auth}):
                res = self.app.full_dispatch_request()
                self.assertEqual(200, res.status_code, res.json)
                return res.json["detail"]["password"]

        try:
            # Without a policy the default length is used, also when the request asks for something else
            for auth, data in ((self.at, {"user": "selfservice", "realm": self.realm1, **manipulated}),
                               (self.at_user, manipulated)):
                password = enroll(auth, data)
                self.assertEqual(ApplicationSpecificPasswordTokenClass.default_length, len(password), password)
                self.assertNotEqual("0000", password)
                self.assertTrue(set(password) - {"0"}, password)

            # The policies define the length and the contents
            set_policy("applspec_password", scope=SCOPE.ENROLL, action="applspec.length=16, applspec.contents=-s")
            allowed_characters = set(string.ascii_letters + string.digits)
            for auth, data in ((self.at, {"user": "selfservice", "realm": self.realm1}),
                               (self.at_user, {}),
                               (self.at_user, manipulated)):
                password = enroll(auth, data)
                self.assertEqual(16, len(password), password)
                self.assertTrue(set(password) <= allowed_characters, password)
        finally:
            # Also remove the tokens of a test run that failed after the enrollment
            for token in get_tokens(tokentype="applspec"):
                token.delete_token()
            for name in ("admin_enroll", "user_enroll", "applspec_password"):
                if get_policies(name=name):
                    delete_policy(name)
            delete_serviceid("mail")

    def test_65_bulk_unassign(self):
        set_policy(name="policy", scope=SCOPE.ADMIN, action=PolicyAction.UNASSIGN, realm=self.realm1)

        # create tokens
        token1 = init_token({"type": "hotp"},
                            user=User("cornelius", self.realm1))
        token2 = init_token({"type": "hotp"})

        token_serials = [token1.get_serial(), token2.get_serial(), 'INVALID_SERIAL']

        self.assertIsNotNone(token1.user)
        self.assertIsNone(token2.user)
        # Try to unassign all tokens will only unassign token1 from realm1
        with self.app.test_request_context('/token/unassign',
                                           method='POST',
                                           json={"serials": token_serials},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res)
            value = res.json.get("result").get("value")
            self.assertEqual(1, value.get("count_success"))
            failed = value.get("failed")
            self.assertEqual(1, len(failed))
            self.assertIn("INVALID_SERIAL", failed)
            unauthorized = value.get("unauthorized")
            self.assertEqual(1, len(unauthorized))
            self.assertIn(token2.get_serial(), unauthorized)
        self.assertIsNone(token1.user)
        self.assertIsNone(token2.user)

        delete_policy("policy")

    def test_66_change_pin_every(self):
        self.setUp_user_realms()
        self.authenticate_selfservice_user()
        set_policy("change_pin", scope=SCOPE.ENROLL, action=f"{PolicyAction.CHANGE_PIN_EVERY}=1d")

        # user enrolls a token
        current_time = datetime.datetime.now(tzlocal())
        with mock.patch('privacyidea.lib.tokenclass.datetime') as mock_dt:
            mock_dt.now.return_value = current_time
            with self.app.test_request_context('/token/init',
                                               method='POST',
                                               data={"type": "spass", "pin": "123456"},
                                               headers={'Authorization': self.at_user}):
                res = self.app.full_dispatch_request()
                self.assertEqual(200, res.status_code)
                detail = res.json.get("detail")

                serial = detail.get("serial")
                token = get_tokens(serial=serial)[0]
                next_pin_change = token.get_tokeninfo("next_pin_change")
                tomorrow = current_time + datetime.timedelta(days=1)
                self.assertEqual(tomorrow.strftime(DATE_FORMAT), next_pin_change)
                token.delete_token()

        # user sets pin of existing token
        token = init_token({"serial": "SP001", "type": "spass", "pin": "123456"}, user=User("selfservice", self.realm1))
        next_pin_change = token.get_tokeninfo("next_pin_change")
        self.assertIsNone(next_pin_change)
        # Now we set the PIN
        current_time = datetime.datetime.now(tzlocal())
        with mock.patch('privacyidea.lib.tokenclass.datetime') as mock_dt:
            mock_dt.now.return_value = current_time
            with self.app.test_request_context('/token/setpin/SP001',
                                               method='POST',
                                               data={"otppin": "1234"},
                                               headers={'Authorization': self.at_user}):
                res = self.app.full_dispatch_request()
                self.assertEqual(200, res.status_code)

                serial = "SP001"
                token = get_tokens(serial=serial)[0]
                next_pin_change = token.get_tokeninfo("next_pin_change")
                tomorrow = current_time + datetime.timedelta(days=1)
                self.assertEqual(tomorrow.strftime(DATE_FORMAT), next_pin_change)
        token.delete_token()

        # Restrict policy to a resolver
        self.setUp_user_realm4_with_2_resolvers()
        set_policy("change_pin", scope=SCOPE.ENROLL, action=f"{PolicyAction.CHANGE_PIN_EVERY}=1d",
                   realm=self.realm4, resolver=self.resolvername1)
        set_policy("loginmode", scope=SCOPE.WEBUI, action=f"{PolicyAction.LOGINMODE}=privacyIDEA")

        token_hans = init_token({"type": "spass", "pin": "123456"}, user=User("hans", self.realm4))
        with self.app.test_request_context('/auth',
                                           method='POST',
                                           data={"username": "hans", "realm": self.realm4, "password": "123456"}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            at_hans = result.get("value").get("token")

        # user from resolver 1 sets pin sets next_pin_change
        current_time = datetime.datetime.now(tzlocal())
        with mock.patch('privacyidea.lib.tokenclass.datetime') as mock_dt:
            mock_dt.now.return_value = current_time
            with self.app.test_request_context('/token/setpin/' + token_hans.get_serial(),
                                               method='POST',
                                               data={"otppin": "new_pin"},
                                               headers={'Authorization': at_hans}):
                res = self.app.full_dispatch_request()
                self.assertEqual(200, res.status_code)

                next_pin_change = token_hans.get_tokeninfo("next_pin_change")
                tomorrow = current_time + datetime.timedelta(days=1)
                self.assertEqual(tomorrow.strftime(DATE_FORMAT), next_pin_change)

        # authenticating immediately does not trigger pin change
        with self.app.test_request_context("/validate/check", method="POST",
                                           data={"user": "hans", "realm": self.realm4, "pass": "new_pin"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code)
            self.assertEqual("ACCEPT", res.json.get("result").get("authentication"))
            detail = res.json.get("detail")
            self.assertFalse(detail.get("pin_change"))

        # authenticating after a day triggers pin change
        with mock.patch('privacyidea.lib.tokenclass.datetime') as mock_dt:
            mock_dt.now.return_value = current_time + datetime.timedelta(days=1, hours=1)
            with self.app.test_request_context("/validate/check", method="POST",
                                               data={"user": "hans", "realm": self.realm4, "pass": "new_pin"}):
                res = self.app.full_dispatch_request()
                self.assertEqual(200, res.status_code)
                self.assertEqual("ACCEPT", res.json.get("result").get("authentication"))
                detail = res.json.get("detail")
                self.assertTrue(detail.get("pin_change"))

        # Create token of resolver 3 does not set next_pin_change
        token_corny = init_token({"type": "spass", "pin": "123456"}, user=User("corny", self.realm4))
        with self.app.test_request_context('/auth',
                                           method='POST',
                                           data={"username": "corny", "realm": self.realm4, "password": "123456"}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            at_corny = result.get("value").get("token")

        with mock.patch('privacyidea.lib.tokenclass.datetime') as mock_dt:
            mock_dt.now.return_value = current_time
            with self.app.test_request_context('/token/setpin/' + token_corny.get_serial(),
                                               method='POST',
                                               data={"otppin": "new_pin"},
                                               headers={'Authorization': at_corny}):
                res = self.app.full_dispatch_request()
                self.assertEqual(200, res.status_code)
                self.assertIsNone(token_corny.get_tokeninfo("next_pin_change"))

        # authentication does not contain pin_change request
        with mock.patch('privacyidea.lib.tokenclass.datetime') as mock_dt:
            mock_dt.now.return_value = current_time + datetime.timedelta(days=1, hours=1)
            with self.app.test_request_context("/validate/check", method="POST",
                                               data={"user": "corny", "realm": self.realm4, "pass": "new_pin"}):
                res = self.app.full_dispatch_request()
                self.assertEqual(200, res.status_code)
                self.assertEqual("ACCEPT", res.json.get("result").get("authentication"))
                detail = res.json.get("detail")
                self.assertIsNone(detail.get("pin_change"))

        token_corny.delete_token()
        token_hans.delete_token()
        delete_policy("change_pin")
        delete_policy("loginmode")

    def test_67_enroll_pin_not_allowed(self):
        # We need to set a policy in the admin scope so that policies_at_all is not empty.
        # We allow enrollment of SPASS tokens, but we do NOT allow setting a PIN (enrollpin).
        set_policy(name="admin_policy", scope=SCOPE.ADMIN, action="enrollSPASS")

        # Now try to enroll a token with a PIN
        with self.app.test_request_context('/token/init',
                                           method='POST',
                                           data={"type": "spass", "pin": "123456"},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertEqual(403, res.status_code)
            result = res.json.get("result")
            self.assertFalse(result.get("status"))
            # Avoid brittle exact string comparison; ensure the message indicates missing 'enrollpin' right.
            self.assertIn("missing 'enrollpin' right", result.get("error", {}).get("message", ""))

        delete_policy("admin_policy")

    def test_68_enroll_pin_allowed(self):
        # We allow enrollment of SPASS tokens AND setting a PIN (enrollpin).
        set_policy(name="admin_policy", scope=SCOPE.ADMIN,
                   action=["enrollSPASS", PolicyAction.ENROLLPIN])

        # Now try to enroll a token with a PIN
        with self.app.test_request_context('/token/init',
                                           method='POST',
                                           data={"type": "spass", "pin": "123456"},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code)
            result = res.json.get("result")
            self.assertTrue(result.get("status"))
            self.assertTrue(result.get("value"))

            # Verify that the token has a PIN set
            serial = res.json.get("detail").get("serial")
            token = get_tokens(serial=serial)[0]
            self.assertTrue(token.token.pin_hash)

        delete_policy("admin_policy")


class API00TokenPerformance(MyApiTestCase):
    token_count = 21

    def test_00_create_some_tokens(self):
        for i in range(0, self.token_count):
            init_token({"genkey": 1, "serial": "perf{0!s:0>3}".format(i)})
        tokens = get_tokens(serial_wildcard="perf*")
        self.assertEqual(len(tokens), self.token_count)

        for i in range(0, 10):
            init_token({"genkey": 1, "serial": "TOK{0!s:0>3}".format(i)})
        tokens = get_tokens(serial_wildcard="TOK*")
        self.assertEqual(len(tokens), 10)

        self.setUp_user_realms()

    def test_01_number_of_tokens(self):
        # The GET /token returns a wildcard 21 tokens
        with self.app.test_request_context('/token/',
                                           method='GET',
                                           query_string={"serial": "perf*"},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            self.assertEqual(self.token_count, result.get("value").get("count"))

        init_token({"genkey": 1, "serial": "realmtoken"}, tokenrealms=[self.realm1])
        tokens = get_tokens(realm="*realm1*")
        self.assertEqual(len(tokens), 1)

        # Request tokens in tokenrealm
        with self.app.test_request_context('/token/',
                                           method='GET',
                                           query_string={"tokenrealm": "**"},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            # Even if we fetch tokenrealm=** we also get all the tokens without a tokenrealm
            self.assertEqual(self.token_count + 10 + 1, result.get("value").get("count"))

        with self.app.test_request_context('/token/',
                                           method='GET',
                                           query_string={"tokenrealm": "*alm1*"},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            self.assertEqual(1, result.get("value").get("count"))

        remove_token(serial="realmtoken")

    def test_02_several_requests(self):
        # Run GET challenges
        with self.app.test_request_context('/token/challenges/*',
                                           method='GET',
                                           query_string={"serial": "perf*"},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            self.assertEqual(0, result.get("value").get("count"))

        # Run POST assign with a wildcard. This shall not assign.
        with self.app.test_request_context('/token/assign',
                                           method='POST',
                                           data={"user": "cornelius",
                                                 "realm": self.realm1,
                                                 "serial": "perf*",
                                                 "pin": "test"},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertEqual(res.status_code, 404)
            result = res.json.get("result")
            # Of course there is no exact token "perf*"
            self.assertFalse(result["status"])

        # run POST unassign with a wildcard. This shall not unassign
        assign_token("perf001", User("cornelius", self.realm1))
        with self.app.test_request_context('/token/unassign',
                                           method='POST',
                                           data={"serial": "perf*",
                                                 "pin": "test"},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertEqual(res.status_code, 404)
            result = res.json.get("result")
            # Of course there is no exact token "perf*", it does not match perf001
            self.assertFalse(result["status"])

        # Now we unassign the token anyway
        unassign_token("perf001")

        # run POST revoke with a wildcard
        with self.app.test_request_context('/token/revoke',
                                           method='POST',
                                           data={"serial": "perf*",
                                                 "pin": "test"},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertEqual(res.status_code, 404)
            result = res.json.get("result")
            # Of course there is no exact token "perf*", it does not match perf001
            self.assertFalse(result["status"])

        # run POST enable and disable with a wildcard
        with self.app.test_request_context('/token/disable',
                                           method='POST',
                                           data={"serial": "perf*"},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertEqual(res.status_code, 404)
            result = res.json.get("result")
            # Of course there is no exact token "perf*", it does not match perf001
            self.assertFalse(result["status"])

        with self.app.test_request_context('/token/enable',
                                           method='POST',
                                           data={"serial": "perf*"},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertEqual(res.status_code, 404)
            result = res.json.get("result")
            # Of course there is no exact token "perf*", it does not match perf001
            self.assertFalse(result["status"])

        # run DELETE /token with a wildcard
        with self.app.test_request_context('/token/perf*',
                                           method='DELETE',
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertEqual(res.status_code, 404)
            result = res.json.get("result")
            # Of course there is no exact token "perf*", it does not match perf001
            self.assertFalse(result["status"])

        # run reset failcounter
        with self.app.test_request_context('/token/reset/perf*',
                                           method='POST',
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertEqual(res.status_code, 404)
            result = res.json.get("result")
            # Of course there is no exact token "perf*", it does not match perf001
            self.assertFalse(result["status"])

        # run reset failcounter
        with self.app.test_request_context('/token/resync/perf*',
                                           method='POST', data={"otp1": "123454",
                                                                "otp2": "123454"},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertEqual(404, res.status_code)
            result = res.json.get("result")
            # Of course there is no exact token "perf*", it does not match perf001
            self.assertFalse(result["status"])

        # Try to set pin
        with self.app.test_request_context('/token/setpin/perf*',
                                           method='POST', data={"otppin": "123454"},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertEqual(res.status_code, 404)
            result = res.json.get("result")
            # Of course there is no exact token "perf*", it does not match perf001
            self.assertFalse(result["status"])

        # Try to set description
        with self.app.test_request_context('/token/set/perf*',
                                           method='POST', data={"description": "general token"},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertEqual(res.status_code, 404)
            result = res.json.get("result")
            # Of course there is no exact token "perf*", it does not match perf001
            self.assertFalse(result["status"])

        # Try to set realm
        with self.app.test_request_context('/token/realm/perf*',
                                           method='POST', data={"realms": self.realm1},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertEqual(res.status_code, 404)
            result = res.json.get("result")
            # Of course there is no exact token "perf*", it does not match perf001
            self.assertFalse(result["status"])

        # Try to copy the pin
        with self.app.test_request_context('/token/copypin',
                                           method='POST',
                                           data={"from": "perf*",
                                                 "to": "perf*"},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 400, res)
            result = res.json.get("result")
            # Of course there is no exact token "perf*", it does not match perf001
            self.assertEqual(result.get("error").get("code"), 1016)
            self.assertEqual(result.get("error").get("message"), "ERR1016: No unique token to copy from found")

        with self.app.test_request_context('/token/copypin',
                                           method='POST',
                                           data={"from": "perf001",
                                                 "to": "perf*"},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 400, res)
            result = res.json.get("result")
            # Of course there is no exact token "perf*", it does not match perf001
            self.assertEqual(result.get("error").get("code"), 1017)
            self.assertEqual(result.get("error").get("message"), "ERR1017: No unique token to copy to found")

        # Try to copy the user
        with self.app.test_request_context('/token/copyuser',
                                           method='POST',
                                           data={"from": "perf*",
                                                 "to": "perf*"},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 400, res)
            result = res.json.get("result")
            # Of course there is no exact token "perf*", it does not match perf001
            self.assertEqual(result.get("error").get("code"), 1016)
            self.assertEqual(result.get("error").get("message"), "ERR1016: No unique token to copy from found")

        # Try to copy the user
        with self.app.test_request_context('/token/copyuser',
                                           method='POST',
                                           data={"from": "perf001",
                                                 "to": "perf*"},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 400, res)
            result = res.json.get("result")
            # Of course there is no exact token "perf*", it does not match perf001
            self.assertEqual(result.get("error").get("code"), 1017)
            self.assertEqual(result.get("error").get("message"), "ERR1017: No unique token to copy to found")

        # Try to mark wildcard token as lost
        # Just to be clear, all tokens are assigned to the user cornelius
        for i in range(0, self.token_count):
            assign_token("perf{0!s:0>3}".format(i), User("cornelius", self.realm1))

        with self.app.test_request_context('/token/lost/perf*',
                                           method='POST',
                                           data={},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertEqual(res.status_code, 404)
            result = res.json.get("result")
            # Of course there is no exact token "perf*", it does not match perf001
            self.assertFalse(result["status"])

        # unassign tokens again
        for i in range(0, self.token_count):
            unassign_token("perf{0!s:0>3}".format(i))

        # Try to set tokeninfo
        with self.app.test_request_context('/token/info/perf*/newkey',
                                           method='POST',
                                           data={"value": "newvalue"},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertEqual(res.status_code, 404)
            result = res.json.get("result")
            # Of course there is no exact token "perf*", it does not match perf001
            self.assertFalse(result["status"])

            toks = get_tokens(tokeninfo={"newkey": "newvalue"})
            # No token reveived this value!
            self.assertEqual(len(toks), 0)

        # Try to delete tokeninfo
        with self.app.test_request_context('/token/info/perf*/newkey',
                                           method='DELETE',
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertEqual(res.status_code, 404)
            result = res.json.get("result")
            # Of course there is no exact token "perf*", it does not match perf001
            self.assertFalse(result["status"])


class APIDetermineUserFromSerialForPolicies(MyApiTestCase):
    """
    This Testclass verifies if a request, that only contains a serial will also
    honour policies, that are configured for users, if the serial is assigned to such a user.
    """

    def test_00_setup(self):
        self.setUp_user_realms()
        self.setUp_user_realm2()

    def test_01_disabling_token(self):
        serial = "SPASS001"
        polname = "disabletokens"

        init_token({"type": "spass", "serial": serial}, user=User("cornelius", self.realm1))

        # We are using the "testadmin"
        with self.app.test_request_context('/token/disable',
                                           method='POST',
                                           data={"serial": serial},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertEqual(res.status_code, 200)
            result = res.json.get("result")
            # One token disabled
            self.assertEqual(1, result.get("value"))

        enable_token(serial)
        # create a policy for realm1, the admin is allowed to disable the token
        set_policy(polname, scope=SCOPE.ADMIN, action=PolicyAction.DISABLE, realm=self.realm1, adminuser="testadmin")

        with self.app.test_request_context('/token/disable',
                                           method='POST',
                                           data={"serial": serial},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertEqual(res.status_code, 200)
            result = res.json.get("result")
            # One token disabled
            self.assertEqual(1, result.get("value"))

        enable_token(serial)
        # change the policy for realm2, the admin is NOT allowed to disable the token
        set_policy(polname, scope=SCOPE.ADMIN, action=PolicyAction.DISABLE, realm=self.realm2, adminuser="testadmin")

        with self.app.test_request_context('/token/disable',
                                           method='POST',
                                           data={"serial": serial},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertEqual(res.status_code, 403)
            result = res.json.get("result")
            # One token disabled
            self.assertFalse(result.get("status"))
            self.assertEqual(303, result.get("error").get("code"))
            self.assertEqual("Admin actions are defined, but the action disable is not allowed!",
                             result.get("error").get("message"))

        remove_token(serial)
        delete_policy(polname)

    def test_02_disabling_token_check_all_resolvers(self):
        # realm4: resolver1 (prio 1) contains selfservice and cornelius, reso3 (prio 2) contains cornelius and root.
        # A policy with check_all_resolvers only applies to owners who are contained in one of its resolvers.
        self.setUp_user_realm4_with_2_resolvers()
        set_policy("helpdesk_reso3", scope=SCOPE.ADMIN, action=PolicyAction.DISABLE, realm=self.realm4,
                   resolver=self.resolvername3, check_all_resolvers=True)
        try:
            expected_status = {"selfservice": 403, "cornelius": 200, "root": 200}
            for login, expected in expected_status.items():
                with self.subTest(login=login):
                    serial = f"SPASS_{login}"
                    init_token({"type": "spass", "serial": serial}, user=User(login, self.realm4))
                    try:
                        with self.app.test_request_context("/token/disable", method="POST", data={"serial": serial},
                                                           headers={"Authorization": self.at}):
                            res = self.app.full_dispatch_request()
                        self.assertEqual(expected, res.status_code, res.json)
                    finally:
                        remove_token(serial)
        finally:
            delete_policy("helpdesk_reso3")


class APIRolloutState(MyApiTestCase):

    def setUp(self):
        super(APIRolloutState, self).setUp()
        self.setUp_user_realms()

    def test_01_enroll_two_tokens(self):
        r = init_token({"2stepinit": 1,
                        "genkey": 1})
        self.assertEqual(r.rollout_state, RolloutState.CLIENTWAIT)
        serial1 = r.token.serial

        r = init_token({"genkey": 1})
        self.assertEqual(r.rollout_state, RolloutState.ENROLLED)

        # There are two tokens enrolled
        with self.app.test_request_context('/token/',
                                           method='GET',
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            # we have two tokens
            self.assertEqual(2, result.get("value").get("count"))

        # Only one token in the rollout state client_wait
        with self.app.test_request_context('/token/',
                                           method='GET',
                                           query_string={"rollout_state": RolloutState.CLIENTWAIT},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            # we have one token
            self.assertEqual(1, result.get("value").get("count"))
            tok = result.get("value").get("tokens")[0]
            self.assertEqual(RolloutState.CLIENTWAIT, tok.get("rollout_state"))
            self.assertEqual(serial1, tok.get("serial"))

        # Test wildcard rollout_state filter
        r = init_token({"genkey": 1})
        self.assertEqual(r.rollout_state, RolloutState.ENROLLED)
        serial3 = r.token.serial
        # Set a dummy rollout state
        r.token.rollout_state = "special"
        r.token.save()

        # Find rollout state "cliEntwait" and "spEcial"
        with self.app.test_request_context('/token/',
                                           method='GET',
                                           query_string={"rollout_state": "*e*"},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            # we have two tokens
            self.assertEqual(3, result.get("value").get("count"))

    def _remove_token_on_cleanup(self, serial: str) -> None:
        def _remove():
            if token_exist(serial):
                remove_token(serial)

        self.addCleanup(_remove)

    def _delete_policy_on_cleanup(self, name: str) -> None:
        def _delete():
            try:
                delete_policy(name)
            except ResourceNotFoundError:
                pass

        self.addCleanup(_delete)

    def _set_enroll_postpolicies(self, raise_error: bool) -> None:
        conditions = None
        if raise_error:
            # The key is missing in the request data and the condition demands an error in this case
            conditions = [(ConditionSection.REQUEST_DATA, "nonexistent", PrimaryComparators.EQUALS, "x", True,
                           "raise_error")]
        set_policy("verify_hotp", scope=SCOPE.ENROLL, action=f"{PolicyAction.VERIFY_ENROLLMENT}=hotp",
                   conditions=conditions)
        self._delete_policy_on_cleanup("verify_hotp")
        set_policy("pin_first_use", scope=SCOPE.ENROLL, action=PolicyAction.CHANGE_PIN_FIRST_USE)
        self._delete_policy_on_cleanup("pin_first_use")

    def _init_request(self, data: dict) -> Response:
        if data.get("serial"):
            self._remove_token_on_cleanup(data["serial"])
        with self.app.test_request_context('/token/init', method='POST', data=data,
                                           headers={'Authorization': self.at}):
            return self.app.full_dispatch_request()

    def test_02_enroll_applies_verify_enrollment_and_pin_change(self):
        self._set_enroll_postpolicies(raise_error=False)

        res = self._init_request({"type": "hotp", "genkey": 1, "serial": "ROLLOUT_POST01"})
        self.assertEqual(200, res.status_code, res.json)
        token = get_one_token(serial="ROLLOUT_POST01")
        self.assertEqual(RolloutState.VERIFY_PENDING, token.token.rollout_state)
        self.assertIsNotNone(token.get_tokeninfo("next_pin_change"))

    def test_03_enroll_removes_new_token_on_postpolicy_error(self):
        self._set_enroll_postpolicies(raise_error=True)

        res = self._init_request({"type": "hotp", "genkey": 1, "serial": "ROLLOUT_POST02"})
        self.assertEqual(403, res.status_code, res.json)
        self.assertEqual(303, res.json["result"]["error"]["code"], res.json)
        # A token the request created must not stay active without the enrollment policies applied
        self.assertFalse(token_exist("ROLLOUT_POST02"))

    def test_04_reinit_disables_existing_token_on_postpolicy_error(self):
        serial = "ROLLOUT_POST03"
        old_key = "6162636465666768696a6b6c6d6e6f7071727374"
        # RFC 4226 test key, the OTP at counter 0 is 755224 and at counter 1 is 287082
        new_key = "3132333435363738393031323334353637383930"
        new_key_otp = "755224"
        next_otp = "287082"
        self._remove_token_on_cleanup(serial)
        init_token({"serial": serial, "type": "hotp", "otpkey": old_key})
        self._set_enroll_postpolicies(raise_error=True)

        # A rollover of an existing token runs into the same post-policy error
        res = self._init_request({"type": "hotp", "otpkey": new_key, "serial": serial})
        self.assertEqual(403, res.status_code, res.json)
        self.assertEqual(303, res.json["result"]["error"]["code"], res.json)
        # The token existed before the request and must not be deleted
        self.assertTrue(token_exist(serial))
        token = get_one_token(serial=serial)
        # The new key was already written, so the OTP of the new key is valid for the token
        self.assertGreaterEqual(token.check_otp(new_key_otp), 0)
        # The token must not stay active with the new key and without the enrollment policies applied
        self.assertFalse(token.token.active)
        # check_otp moved the counter, so the next OTP of the new key is used for the authentication
        r, _reply = check_serial_pass(serial, next_otp)
        self.assertFalse(r)

    def test_05_enroll_removes_new_token_on_pin_change_policy_error(self):
        serial = "ROLLOUT_PIN05"
        # Only the change_pin_on_first_use policy fails, verify_enrollment is applied to the token before
        set_policy("verify_hotp_plain", scope=SCOPE.ENROLL, action=f"{PolicyAction.VERIFY_ENROLLMENT}=hotp")
        self._delete_policy_on_cleanup("verify_hotp_plain")
        set_policy("pin_first_use_failing", scope=SCOPE.ENROLL, action=PolicyAction.CHANGE_PIN_FIRST_USE,
                   conditions=[(ConditionSection.REQUEST_DATA, "absentpinkey", PrimaryComparators.EQUALS, "y", True,
                                "raise_error")])
        self._delete_policy_on_cleanup("pin_first_use_failing")

        res = self._init_request({"type": "hotp", "genkey": 1, "serial": serial})
        self.assertEqual(403, res.status_code, res.json)
        self.assertEqual(303, res.json["result"]["error"]["code"], res.json)
        # The token neither stays active nor waits for the verification of the enrollment
        self.assertFalse(token_exist(serial))
        self.assertEqual(0, len(get_tokens(serial=serial, rollout_state=RolloutState.VERIFY_PENDING)))

    def test_06_enroll_without_serial_removes_generated_token_on_postpolicy_error(self):
        existing = {tok.get_serial() for tok in get_tokens(tokentype="hotp")}

        def _remove_new_tokens():
            for tok in get_tokens(tokentype="hotp"):
                if tok.get_serial() not in existing:
                    remove_token(tok.get_serial())

        self.addCleanup(_remove_new_tokens)
        self._set_enroll_postpolicies(raise_error=True)

        # The serial is generated by the server
        res = self._init_request({"type": "hotp", "genkey": 1})
        self.assertEqual(403, res.status_code, res.json)
        self.assertEqual(303, res.json["result"]["error"]["code"], res.json)
        self.assertEqual(len(existing), len(get_tokens(tokentype="hotp")))

    def test_07_enroll_returns_policy_error_if_removing_new_token_fails(self):
        serial = "ROLLOUT_RMV07"
        self._set_enroll_postpolicies(raise_error=True)

        with mock.patch("privacyidea.api.lib.postpolicy.remove_token",
                        side_effect=Exception("removing the token failed")):
            res = self._init_request({"type": "hotp", "genkey": 1, "serial": serial})
        # The original policy error is returned, not the error of the failed removal
        self.assertEqual(403, res.status_code, res.json)
        self.assertEqual(303, res.json["result"]["error"]["code"], res.json)
        self.assertNotIn("removing the token failed", res.json["result"]["error"]["message"])

    def test_08_token_init_event_skipped_only_if_verify_enrollment_fails(self):
        error_condition = [(ConditionSection.REQUEST_DATA, "absentkey", PrimaryComparators.EQUALS, "z", True,
                            "raise_error")]
        serials = ["ROLLOUT_EVT08A", "ROLLOUT_EVT08B", "ROLLOUT_EVT08C"]

        def set_postpolicies(verify_fails: bool, pin_change_fails: bool):
            set_policy("verify_hotp_event", scope=SCOPE.ENROLL, action=f"{PolicyAction.VERIFY_ENROLLMENT}=hotp",
                       conditions=error_condition if verify_fails else [])
            set_policy("pin_first_use_event", scope=SCOPE.ENROLL, action=PolicyAction.CHANGE_PIN_FIRST_USE,
                       conditions=error_condition if pin_change_fails else [])

        event_id = set_event("log_token_init", ["token_init"], "Logging", "logging", position="post")
        self.addCleanup(delete_event, event_id)
        self._delete_policy_on_cleanup("verify_hotp_event")
        self._delete_policy_on_cleanup("pin_first_use_event")
        with mock.patch.object(LoggingEventHandler, "do", return_value=True) as mock_do:
            # Both post-policies succeed: the handler runs as before
            set_postpolicies(verify_fails=False, pin_change_fails=False)
            res = self._init_request({"type": "hotp", "genkey": 1, "serial": serials[0]})
            self.assertEqual(200, res.status_code, res.json)
            mock_do.assert_called_once()
            self.assertEqual("logging", mock_do.call_args[0][0])
            mock_do.reset_mock()

            # check_verify_enrollment fails
            set_postpolicies(verify_fails=True, pin_change_fails=False)
            res = self._init_request({"type": "hotp", "genkey": 1, "serial": serials[1]})
            self.assertEqual(403, res.status_code, res.json)
            mock_do.assert_not_called()

            # save_pin_change fails: it runs after the handler, the new token is still removed
            set_postpolicies(verify_fails=False, pin_change_fails=True)
            res = self._init_request({"type": "hotp", "genkey": 1, "serial": serials[2]})
            self.assertEqual(403, res.status_code, res.json)
            mock_do.assert_called_once()
            self.assertFalse(token_exist(serials[2]))

    def test_09_pin_change_policy_matches_realm_set_by_token_init_event(self):
        serial = "ROLLOUT_EVT09"
        self._remove_token_on_cleanup(serial)
        event_id = set_event("token_init_set_realm", ["token_init"], "Token", "set tokenrealm",
                             options={"realm": self.realm1}, position="post")
        self.addCleanup(delete_event, event_id)
        set_policy("pin_first_use_realm", scope=SCOPE.ENROLL, action=PolicyAction.CHANGE_PIN_FIRST_USE,
                   realm=self.realm1)
        self._delete_policy_on_cleanup("pin_first_use_realm")

        res = self._init_request({"type": "hotp", "genkey": 1, "serial": serial})
        self.assertEqual(200, res.status_code, res.json)
        self.assertIn(self.realm1, get_realms_of_token(serial))
        self.assertTrue(get_one_token(serial=serial).get_tokeninfo("next_pin_change"))

    def test_10_reinit_through_pre_event_serial_keeps_existing_token_on_postpolicy_error(self):
        serial = "ROLLOUT_EVT10"
        self._remove_token_on_cleanup(serial)
        init_token({"serial": serial, "type": "hotp", "genkey": 1})
        # The request names no serial, a pre handler sets it to the serial of the existing token
        event_id = set_event("token_init_set_serial", ["token_init"], "RequestMangler", "set", conditions={},
                             options={"parameter": "serial", "value": serial}, position="pre")
        self.addCleanup(delete_event, event_id)
        self._set_enroll_postpolicies(raise_error=True)

        res = self._init_request({"type": "hotp", "genkey": 1})
        self.assertEqual(403, res.status_code, res.json)
        self.assertEqual(303, res.json["result"]["error"]["code"], res.json)
        # The request rolled over the existing token, so the token must not be deleted
        self.assertTrue(token_exist(serial))
        # The token must not stay active without the enrollment policies applied
        self.assertFalse(get_one_token(serial=serial).token.active)


@unittest.skipUnless("privacyidea.lib.caconnectors.msca.MSCAConnector" in AvailableCAConnectors,
                     "Can not test MSCA. grpc module seems not available.")
class APIMSCACertTestCase(MyApiTestCase):

    def setUp(self):
        self.setUp_user_realms()
        # setup ca connector
        CONF["type"] = "microsoft"
        CONF["caconnector"] = "billCA"
        r = save_caconnector(CONF)
        self.assertEqual(r, 1)

    def test_01_msca_certificate_pending_and_enrolled(self):
        with mock.patch.object(MSCAConnector, "_connect_to_worker") as mock_conncect_worker:
            # Mock the CA to simulate a Pending Request - disposition 5
            mock_conncect_worker.return_value = CAServiceMock(CONF,
                                                              {"available_cas": MOCK_AVAILABLE_CAS,
                                                               "ca_templates": MOCK_CA_TEMPLATES,
                                                               "csr_disposition": 5,
                                                               "certificate": CERTIFICATE})
            # Issue a cert request to billCA for a ApprovalRequired Token.
            cert_tok = init_token({"type": "certificate",
                                   "ca": "billCA",
                                   "template": "ApprovalRequired",
                                   "genkey": 1,
                                   "user": "cornelius",
                                   "realm": self.realm1
                                   }, User("cornelius", self.realm1))
            self.assertEqual("certificate", cert_tok.type)
            self.assertEqual(RolloutState.PENDING, cert_tok.rollout_state)
            # Check, that there is no pkcs12 container in the tokeninfo and init details
            self.assertIsNotNone(cert_tok.get_tokeninfo("pkcs12"), cert_tok.get_tokeninfo())
            init_details = cert_tok.get_init_details()
            self.assertIn("pkcs12", init_details, init_details)
            self.assertIn("pkcs12_password", init_details, init_details)

            # Fetch the rolloutstate by fetching the token
            with self.app.test_request_context('/token/?serial={0!s}'.format(cert_tok.token.serial),
                                               method='GET',
                                               headers={'Authorization': self.at}):
                res = self.app.full_dispatch_request()
                self.assertTrue(res.status_code == 200, res)
                result = res.json.get("result")
                token = result.get("value").get("tokens")[0]
                # certificate is still pending
                self.assertEqual(RolloutState.PENDING, token.get("rollout_state"))

            # Enroll the certificated
            mock_conncect_worker.return_value.disposition = 3

            # Fetch the rolloutstate again, now the token is enrolled
            with self.app.test_request_context('/token/?serial={0!s}'.format(cert_tok.token.serial),
                                               method='GET',
                                               headers={'Authorization': self.at}):
                res = self.app.full_dispatch_request()
                self.assertTrue(res.status_code == 200, res)
                result = res.json.get("result")
                token = result.get("value").get("tokens")[0]
                # certificate is still pending
                self.assertEqual(RolloutState.ENROLLED, token.get("rollout_state"))

    def test_02_msca_certificate_pending_and_denied(self):
        with mock.patch.object(MSCAConnector, "_connect_to_worker") as mock_conncect_worker:
            # Mock the CA to simulate a Pending Request - disposition 5
            mock_conncect_worker.return_value = CAServiceMock(CONF,
                                                              {"available_cas": MOCK_AVAILABLE_CAS,
                                                               "ca_templates": MOCK_CA_TEMPLATES,
                                                               "csr_disposition": 5,
                                                               "certificate": CERTIFICATE})
            # Issue a cert request to billCA for a ApprovalRequired Token.
            cert_tok = init_token({"type": "certificate",
                                   "ca": "billCA",
                                   "template": "ApprovalRequired",
                                   "genkey": 1,
                                   "user": "cornelius",
                                   "realm": self.realm1
                                   }, User("cornelius", self.realm1))
            self.assertEqual("certificate", cert_tok.type)
            self.assertEqual(RolloutState.PENDING, cert_tok.rollout_state)

            # Fetch the rolloutstate by fetching the token
            with self.app.test_request_context('/token/?serial={0!s}'.format(cert_tok.token.serial),
                                               method='GET',
                                               headers={'Authorization': self.at}):
                res = self.app.full_dispatch_request()
                self.assertTrue(res.status_code == 200, res)
                result = res.json.get("result")
                token = result.get("value").get("tokens")[0]
                # certificate is still pending
                self.assertEqual(RolloutState.PENDING, token.get("rollout_state"))

            # Enroll the certificated
            mock_conncect_worker.return_value.disposition = 2

            # Fetch the rolloutstate again, now the token is enrolled
            with self.app.test_request_context('/token/?serial={0!s}'.format(cert_tok.token.serial),
                                               method='GET',
                                               headers={'Authorization': self.at}):
                res = self.app.full_dispatch_request()
                self.assertTrue(res.status_code == 200, res)
                result = res.json.get("result")
                token = result.get("value").get("tokens")[0]
                # certificate is still pending
                self.assertEqual(RolloutState.DENIED, token.get("rollout_state"))


class APITokengroupTestCase(MyApiTestCase):

    def setUp(self):
        super(APITokengroupTestCase, self).setUp()
        self.setUp_user_realms()

    def test_01_add_tokengroups(self):
        serial = "testtok1"
        with self.app.test_request_context('/tokengroup/gruppe1',
                                           data={"description": "My Cool first group"},
                                           method='POST',
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            value = res.json['result']['value']
            self.assertGreaterEqual(value, 1)

        # Add a 2nd group
        with self.app.test_request_context('/tokengroup/gruppe2',
                                           data={"description": "My Cool first group"},
                                           method='POST',
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            value = res.json['result']['value']
            self.assertGreaterEqual(value, 1)

        init_token({"serial": serial, "type": "spass"})

        # Assign token to tokengroup
        with self.app.test_request_context('/token/group/{0!s}/gruppe1'.format(serial),
                                           method='POST',
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            value = res.json['result']['value']
            self.assertGreaterEqual(value, 1)

        # Check token, there is the tokengroup "gruppe1"
        with self.app.test_request_context('/token/?serial={0!s}'.format(serial),
                                           method='GET',
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            value = res.json['result']['value']
            tok = value["tokens"][0]
            self.assertEqual(tok.get("tokengroup"), ["gruppe1"])

        # Delete the tokengroup from the token
        with self.app.test_request_context('/token/group/{0!s}/gruppe1'.format(serial),
                                           method='DELETE',
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            value = res.json['result']['value']
            self.assertEqual(value, 1)

        # Check token, there is no tokengroup
        with self.app.test_request_context('/token/?serial={0!s}'.format(serial),
                                           method='GET',
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            value = res.json['result']['value']
            tok = value["tokens"][0]
            self.assertEqual(tok.get("tokengroup"), [])

        # Now assign the tokengroup grupp1 again.
        db.session.expunge_all()  # Clear session before re-adding the token group db entry
        with self.app.test_request_context('/token/group/{0!s}/gruppe1'.format(serial),
                                           method='POST',
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            value = res.json['result']['value']
            self.assertGreaterEqual(value, 1)

        # Now use the generic endpoint to SET tokengroups. We set "gruppe2", this will also remove "gruppe1"
        with self.app.test_request_context('/token/group/{0!s}'.format(serial),
                                           method='POST',
                                           data={"groups": ["gruppe2"]},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            value = res.json['result']['value']
            self.assertGreaterEqual(value, 1)
        # Check that the token has gruppe2 assigned and not gruppe1
        with self.app.test_request_context('/token/?serial={0!s}'.format(serial),
                                           method='GET',
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            value = res.json['result']['value']
            tok = value["tokens"][0]
            self.assertEqual(tok.get("tokengroup"), ["gruppe2"])

        remove_token(serial)

    def test_02_non_existing_groups(self):
        serial = "testtok2"
        init_token({"serial": serial, "type": "spass"})

        # Assign token to non-existing tokengroup
        with self.app.test_request_context('/token/group/{0!s}/gaga'.format(serial),
                                           method='POST',
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 404, res)
            result = res.json['result']
            self.assertFalse(result.get("status"))
            self.assertEqual(result.get("error").get("code"), 601)
            self.assertEqual('The tokengroup does not exist.', result.get("error").get("message"))

        # Delete a non-existing tokengroup from the token
        with self.app.test_request_context('/token/group/{0!s}/gaga'.format(serial),
                                           method='DELETE',
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 404, res)
            result = res.json['result']
            self.assertFalse(result.get("status"))
            self.assertEqual(result.get("error").get("code"), 601)
            self.assertEqual('Tokengroup gaga does not exist.', result.get("error").get("message"))

        remove_token(serial)


class APISSHKeyReadTestCase(MyApiTestCase):
    """Tests for the GET /token/sshkey/<serial> endpoint and the masking of
    encrypted token info in the token list."""
    sshkey = ("ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIC38dIb3tM6nPrT"
              "3j1UfsQxOCBbf3JogwsKeVPM893Pi cornelius@puck")

    def _init_sshkey_token(self, serial, user=None):
        param = {"type": "sshkey", "serial": serial, "sshkey": self.sshkey}
        if user:
            param.update({"user": user.login, "realm": user.realm})
        return init_token(param, user=user)

    def test_01_admin_reads_sshkey(self):
        serial = "SSHREAD1"
        self._init_sshkey_token(serial)
        with self.app.test_request_context(f'/token/sshkey/{serial}',
                                           method="GET",
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res)
            value = res.json["result"]["value"]
            self.assertEqual(self.sshkey, value.get("sshkey"))
        remove_token(serial)

    def test_02_token_list_returns_encrypted_tokeninfo(self):
        serial = "SSHREAD2"
        self._init_sshkey_token(serial)
        with self.app.test_request_context('/token/',
                                           method="GET",
                                           data={"serial": serial},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res)
            tokens = res.json["result"]["value"]["tokens"]
            self.assertEqual(1, len(tokens), tokens)
            info = tokens[0]["info"]
            # The ssh_key is returned as its encrypted value, marked as a password
            self.assertEqual("password", info.get("ssh_key.type"))
            # It is stored/returned encrypted, so it must not equal the clear text key
            key_part = self.sshkey.split()[1]
            self.assertNotEqual(key_part, info.get("ssh_key"))
            self.assertIsNotNone(info.get("ssh_key"))
            # The plaintext type and comment are still visible
            self.assertEqual("ssh-ed25519", info.get("ssh_type"))
        remove_token(serial)

    def test_03_non_existing_token(self):
        with self.app.test_request_context('/token/sshkey/DOESNOTEXIST',
                                           method="GET",
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertEqual(404, res.status_code, res)

    def test_04_wrong_token_type(self):
        serial = "SSHREAD_HOTP"
        init_token({"type": "hotp", "serial": serial, "otpkey": OTPKEY})
        with self.app.test_request_context(f'/token/sshkey/{serial}',
                                           method="GET",
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            # Not an sshkey token -> not found
            self.assertEqual(404, res.status_code, res)
        remove_token(serial)

    def test_05_admin_policy_denies(self):
        serial = "SSHREAD5"
        self._init_sshkey_token(serial)
        # An admin policy that only grants a different action -> sshkey_read denied
        set_policy("adminX", scope=SCOPE.ADMIN, action=PolicyAction.TOKENLIST)
        with self.app.test_request_context(f'/token/sshkey/{serial}',
                                           method="GET",
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertEqual(403, res.status_code, res)
        # Granting the action allows access again
        set_policy("adminX", scope=SCOPE.ADMIN,
                   action=f"{PolicyAction.TOKENLIST},{PolicyAction.SSHKEY_READ}")
        with self.app.test_request_context(f'/token/sshkey/{serial}',
                                           method="GET",
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res)
            self.assertEqual(self.sshkey, res.json["result"]["value"]["sshkey"])
        delete_policy("adminX")
        remove_token(serial)

    def test_06_user_reads_own_sshkey(self):
        self.setUp_user_realms()
        self.authenticate_selfservice_user()
        user = User("selfservice", self.realm1)
        serial = "SSHREAD_USER"
        self._init_sshkey_token(serial, user=user)
        # Without a user policy the user is not allowed to read the key
        set_policy("userX", scope=SCOPE.USER, action=PolicyAction.DELETE)
        with self.app.test_request_context(f'/token/sshkey/{serial}',
                                           method="GET",
                                           headers={'Authorization': self.at_user}):
            res = self.app.full_dispatch_request()
            self.assertEqual(403, res.status_code, res)
        # With the policy the user can read the key
        set_policy("userX", scope=SCOPE.USER,
                   action=f"{PolicyAction.DELETE},{PolicyAction.SSHKEY_READ}")
        with self.app.test_request_context(f'/token/sshkey/{serial}',
                                           method="GET",
                                           headers={'Authorization': self.at_user}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res)
            self.assertEqual(self.sshkey, res.json["result"]["value"]["sshkey"])
        delete_policy("userX")
        remove_token(serial)

    def test_07_integrity_failure_is_reported(self):
        from privacyidea.models import TokenInfo
        serial = "SSHREAD7"
        token = self._init_sshkey_token(serial)
        # Simulate a database admin tampering with the plaintext key type by
        # writing directly to the tokeninfo table, bypassing the token class
        # (which would otherwise recompute the integrity checksum).
        info = TokenInfo.query.filter_by(token_id=token.token.id, Key="ssh_type").first()
        info.Value = "ssh-rsa"
        db.session.commit()
        with self.app.test_request_context(f'/token/sshkey/{serial}',
                                           method="GET",
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertFalse(res.json["result"]["status"])
            self.assertIn("integrity", res.json["result"]["error"]["message"].lower())
        remove_token(serial)

    def test_08_tokeninfo_change_keeps_integrity(self):
        serial = "SSHREAD8"
        token = self._init_sshkey_token(serial)
        # The SSH key data is covered by the integrity checksum and is owned by the token class, so it cannot be
        # changed through the generic token info endpoint.
        with self.app.test_request_context(f'/token/info/{serial}/ssh_comment',
                                           method="POST",
                                           data={"value": "new-comment"},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertEqual(403, res.status_code, res)
            self.assertFalse(res.json["result"]["status"])

        # A server side change goes through the writer, which keeps the checksum in sync, so the key can still
        # be read afterwards
        token.write_tokeninfo("ssh_comment", "new-comment")
        with self.app.test_request_context(f'/token/sshkey/{serial}',
                                           method="GET",
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res)
            self.assertTrue(res.json["result"]["status"])
            self.assertTrue(res.json["result"]["value"]["sshkey"].endswith("new-comment"))
        remove_token(serial)

    def test_09_settokeninfo_cannot_replace_the_key(self):
        serial = "SSHREAD9"
        token = self._init_sshkey_token(serial)
        key_part = self.sshkey.split()[1]
        other_key_part = key_part[:-4] + "AAAA"
        # The public key is what the token authenticates with, so it is owned by the token class and the generic
        # token info endpoint cannot replace it with a different key.
        with self.app.test_request_context(f'/token/info/{serial}/ssh_key',
                                           method="POST",
                                           data={"value": other_key_part},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertEqual(403, res.status_code, res)
            self.assertFalse(res.json["result"]["status"])

        # Deleting it is refused for the same reason
        with self.app.test_request_context(f'/token/info/{serial}/ssh_key',
                                           method="DELETE",
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertEqual(403, res.status_code, res)
            self.assertFalse(res.json["result"]["status"])

        # The original key is untouched and still readable
        info = token.get_tokeninfo()
        self.assertEqual("password", info.get("ssh_key.type"))
        with self.app.test_request_context(f'/token/sshkey/{serial}',
                                           method="GET",
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res)
            self.assertEqual(self.sshkey, res.json["result"]["value"]["sshkey"])
        remove_token(serial)

    def test_10_disabled_token_does_not_hand_out_the_key(self):
        serial = "SSHREAD10"
        self._init_sshkey_token(serial)
        enable_token(serial, enable=False)
        with self.app.test_request_context(f'/token/sshkey/{serial}',
                                           method="GET",
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertEqual(404, res.status_code, res)
        # Enabling the token makes the key readable again
        enable_token(serial)
        with self.app.test_request_context(f'/token/sshkey/{serial}',
                                           method="GET",
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res)
            self.assertEqual(self.sshkey, res.json["result"]["value"]["sshkey"])
        remove_token(serial)


class APITokenRolloverRightTestCase(MyApiTestCase):
    """
    POST /token/init updates a token when it is called with a serial that already exists. While the enrollment
    of that token is under way that is part of the enrollment, but once the token is in use the same request
    gives it a new secret, which needs the token_rollover action on top of the enrollment action.
    """
    serial = "ROLLOVER001"
    original_key = "31323334353637383930313233343536373839dd"
    chosen_key = "dddddddddddddddddddddddddddddddddddddddd"

    def _init_owned_token(self, serial: str = None) -> TokenClass:
        return init_token({"serial": serial or self.serial, "type": "hotp", "otpkey": self.original_key,
                           "pin": "ownerpin"}, user=User("cornelius", self.realm1))

    def _init_request(self, data: dict) -> Response:
        with self.app.test_request_context('/token/init',
                                           method="POST",
                                           data=data,
                                           headers={'Authorization': self.at}):
            return self.app.full_dispatch_request()

    def test_01_the_enrollment_action_alone_cannot_rekey_a_token(self):
        self.setUp_user_realms()
        self._init_owned_token()
        set_policy("rollover_enroll_only", scope=SCOPE.ADMIN, action="enrollHOTP")

        # Neither with a chosen key, nor by asking for a new one, nor by naming it a rollover
        for data in [{"serial": self.serial, "type": "hotp", "otpkey": self.chosen_key},
                     {"serial": self.serial, "type": "hotp", "genkey": 1},
                     {"serial": self.serial, "type": "hotp", "rollover": 1, "otpkey": self.chosen_key},
                     {"serial": self.serial, "type": "hotp", "pin": "adminpin"}]:
            res = self._init_request(data)
            self.assertEqual(403, res.status_code, f"{data} -> {res.json}")

        # The secret and the PIN of the owner are untouched
        token = get_one_token(serial=self.serial)
        self.assertEqual(self.original_key, token.token.get_otpkey().getKey().decode("utf-8"))
        self.assertTrue(token.check_pin("ownerpin"))

        delete_policy("rollover_enroll_only")
        remove_token(self.serial)

    def test_02_enrolling_a_new_token_only_needs_the_enrollment_action(self):
        self.setUp_user_realms()
        set_policy("rollover_enroll_only", scope=SCOPE.ADMIN, action="enrollHOTP")

        res = self._init_request({"serial": "ROLLOVER002", "type": "hotp", "genkey": 1})
        self.assertEqual(200, res.status_code, res.json)
        self.assertTrue(token_exist("ROLLOVER002"))

        delete_policy("rollover_enroll_only")
        remove_token("ROLLOVER002")

    def test_03_the_rollover_action_allows_the_rekey(self):
        self.setUp_user_realms()
        self._init_owned_token()
        set_policy("rollover_allowed", scope=SCOPE.ADMIN, action="enrollHOTP, token_rollover")

        res = self._init_request({"serial": self.serial, "type": "hotp", "otpkey": self.chosen_key})
        self.assertEqual(200, res.status_code, res.json)
        token = get_one_token(serial=self.serial)
        self.assertEqual(self.chosen_key, token.token.get_otpkey().getKey().decode("utf-8"))

        delete_policy("rollover_allowed")
        remove_token(self.serial)

    def test_04_an_enrollment_still_being_finished_is_not_a_rollover(self):
        self.setUp_user_realms()
        set_policy("rollover_two_step", scope=SCOPE.ADMIN, action="enrollHOTP, hotp_2step=allow")
        serial = "ROLLOVER004"

        # The first request leaves the token waiting for the client
        res = self._init_request({"serial": serial, "type": "hotp", "2stepinit": 1, "genkey": 1})
        self.assertEqual(200, res.status_code, res.json)
        self.assertEqual(RolloutState.CLIENTWAIT, get_one_token(serial=serial).token.rollout_state)

        # The second request comes back to the same serial and completes the enrollment, with no rollover action
        res = self._init_request({"serial": serial, "type": "hotp", "otpkey": "aaaaaaaaaaaaaaaa"})
        self.assertEqual(200, res.status_code, res.json)
        self.assertEqual(RolloutState.ENROLLED, get_one_token(serial=serial).token.rollout_state)

        delete_policy("rollover_two_step")
        remove_token(serial)

    def test_05_the_rollover_is_matched_against_the_realm_of_the_token(self):
        self.setUp_user_realms()
        self.setUp_user_realm2()
        self._init_owned_token()

        # The admin may roll over tokens of realm2, the token belongs to realm1
        set_policy("rollover_realm2", scope=SCOPE.ADMIN, action="enrollHOTP, token_rollover", realm=self.realm2)
        res = self._init_request({"serial": self.serial, "type": "hotp", "otpkey": self.chosen_key})
        self.assertEqual(403, res.status_code, res.json)
        self.assertEqual(self.original_key,
                         get_one_token(serial=self.serial).token.get_otpkey().getKey().decode("utf-8"))

        # The realm of the token is what counts, not a realm passed in the request
        res = self._init_request({"serial": self.serial, "type": "hotp", "otpkey": self.chosen_key,
                                  "realm": self.realm2})
        self.assertEqual(403, res.status_code, res.json)

        delete_policy("rollover_realm2")
        remove_token(self.serial)


class APITokenInitTypeTestCase(MyApiTestCase):
    """
    POST /token/init checks the enrollment right of the type of an existing token, not the type the request names.
    """
    serial = "TYPE6351"
    original_key = "3132333435363738393031323334353637383930"
    chosen_key = "4142434445464748494a4142434445464748494a"
    user_enroll_error = "User actions are defined, you are not allowed to enroll this token type!"
    admin_enroll_error = "Admin actions are defined, but you are not allowed to enroll this token type!"

    def setUp(self):
        super().setUp()
        self.setUp_user_realms()
        self.authenticate_selfservice_user()
        self.addCleanup(delete_policies, ["type_user", "type_admin", "type_admin_rollover", "type_description"])
        self.addCleanup(self._remove_token, self.serial)

    @staticmethod
    def _remove_token(serial: str):
        if token_exist(serial):
            remove_token(serial)

    def _init_token(self, rollout_state: str, owner: str = "selfservice", token_type: str = "totp") -> TokenClass:
        token = init_token({"serial": self.serial, "type": token_type, "otpkey": self.original_key},
                           user=User(owner, self.realm1))
        token.token.rollout_state = rollout_state
        token.token.save()
        return token

    def _init_request(self, data: dict, auth_token: str | None = None) -> Response:
        with self.app.test_request_context('/token/init',
                                           method="POST",
                                           data=data,
                                           headers={'Authorization': auth_token or self.at_user}):
            return self.app.full_dispatch_request()

    def _assert_refused(self, res: Response, message: str):
        self.assertEqual(403, res.status_code, res.json)
        self.assertEqual(message, res.json["result"]["error"]["message"])

    def _stored_key(self) -> str:
        return get_one_token(serial=self.serial).token.get_otpkey().getKey().decode("utf-8")

    def _assert_refused_for_every_type(self, rollout_state: str, message: str, auth_token: str | None = None):
        """
        Asserts that a request for a token of another user is refused with the same message for an HOTP and a TOTP
        token, and that the token is not changed.

        :param rollout_state: The rollout state of the token
        :param message: The expected error message
        :param auth_token: The authorization of the caller, the selfservice user by default
        """
        for token_type in ["hotp", "totp"]:
            with self.subTest(rollout_state=rollout_state, token_type=token_type):
                self._remove_token(self.serial)
                self._init_token(rollout_state, owner="cornelius", token_type=token_type)
                res = self._init_request({"serial": self.serial, "otpkey": self.chosen_key}, auth_token=auth_token)
                self._assert_refused(res, message)
                self.assertEqual(self.original_key, self._stored_key())
                self.assertEqual(rollout_state, get_one_token(serial=self.serial).rollout_state)

    def test_a_new_token_without_type_is_checked_as_hotp(self):
        set_policy("type_user", scope=SCOPE.USER, action="enrollTOTP")
        self._assert_refused(self._init_request({"genkey": 1}), self.user_enroll_error)

        set_policy("type_user", scope=SCOPE.USER, action="enrollHOTP")
        res = self._init_request({"genkey": 1})
        self.assertEqual(200, res.status_code, res.json)
        serial = res.json["detail"]["serial"]
        self.addCleanup(self._remove_token, serial)
        self.assertEqual("hotp", get_one_token(serial=serial).get_tokentype())

    def test_a_new_token_with_a_chosen_serial_uses_the_requested_type(self):
        set_policy("type_user", scope=SCOPE.USER, action="enrollTOTP")
        res = self._init_request({"serial": self.serial, "type": "TOTP", "genkey": 1})
        self.assertEqual(200, res.status_code, res.json)
        self.assertEqual("totp", get_one_token(serial=self.serial).get_tokentype())

    def test_the_verification_is_checked_against_the_type_of_the_token(self):
        set_policy("type_user", scope=SCOPE.USER, action="enrollTOTP")
        token = self._init_token(RolloutState.VERIFY_PENDING)
        res = self._init_request({"serial": self.serial, "verify": token.get_otp()[2]})
        self.assertEqual(200, res.status_code, res.json)
        self.assertEqual(RolloutState.ENROLLED, get_one_token(serial=self.serial).rollout_state)
        remove_token(self.serial)

        # The right to enroll another type does not allow to verify the token
        set_policy("type_user", scope=SCOPE.USER, action="enrollHOTP")
        token = self._init_token(RolloutState.VERIFY_PENDING)
        res = self._init_request({"serial": self.serial, "verify": token.get_otp()[2]})
        self._assert_refused(res, self.user_enroll_error)
        self.assertEqual(RolloutState.VERIFY_PENDING, get_one_token(serial=self.serial).rollout_state)

    def test_a_type_different_from_the_existing_token_is_rejected(self):
        set_policy("type_user", scope=SCOPE.USER, action="enrollHOTP, enrollTOTP, token_rollover")
        for rollout_state, data in [(RolloutState.VERIFY_PENDING, {"verify": "123456"}),
                                    (RolloutState.ENROLLED, {"otpkey": self.chosen_key})]:
            self._init_token(rollout_state)
            res = self._init_request({"serial": self.serial, "type": "hotp", **data})
            self.assertEqual(400, res.status_code, f"{rollout_state} -> {res.json}")
            self.assertEqual(f"ERR905: Token {self.serial} already exists with type totp. Can not initialize it "
                             f"with type hotp.", res.json["result"]["error"]["message"])
            self.assertEqual(rollout_state, get_one_token(serial=self.serial).rollout_state)
            self.assertEqual(self.original_key, self._stored_key())
            remove_token(self.serial)

    def test_the_type_is_not_revealed_to_a_caller_without_rights_on_the_token(self):
        self.setUp_user_realm2()
        rollover_error = "You are not allowed to roll over this token!"

        # A user who does not own the token gets the same error for every type and every rollout state
        for enroll_action in ["enrollHOTP", "enrollTOTP"]:
            set_policy("type_user", scope=SCOPE.USER, action=f"{enroll_action}, token_rollover")
            for rollout_state in [RolloutState.CLIENTWAIT, RolloutState.VERIFY_PENDING, RolloutState.ENROLLED]:
                self._assert_refused_for_every_type(rollout_state, self.user_enroll_error)
        delete_policy("type_user")

        # An admin with rights only in another realm than the one of the token
        set_policy("type_admin", scope=SCOPE.ADMIN, realm=self.realm2, action="enrollHOTP, token_rollover")
        self._assert_refused_for_every_type(RolloutState.VERIFY_PENDING, self.admin_enroll_error, self.at)
        self._assert_refused_for_every_type(RolloutState.ENROLLED, rollover_error, self.at)

        set_policy("type_admin", scope=SCOPE.ADMIN, realm=self.realm2, action="enrollTOTP, token_rollover")
        self._assert_refused_for_every_type(RolloutState.VERIFY_PENDING, self.admin_enroll_error, self.at)
        self._assert_refused_for_every_type(RolloutState.ENROLLED, rollover_error, self.at)
        delete_policy("type_admin")

        # An admin who enrolls in all realms, but rolls over only in another realm than the one of the token. The
        # enroll right in the realm of a token in a pending enrollment is a right on that token, so only the enrolled
        # token is refused.
        set_policy("type_admin_rollover", scope=SCOPE.ADMIN, realm=self.realm2, action="token_rollover")
        set_policy("type_admin", scope=SCOPE.ADMIN, action="enrollHOTP")
        self._assert_refused_for_every_type(RolloutState.ENROLLED, rollover_error, self.at)

        set_policy("type_admin", scope=SCOPE.ADMIN, action="enrollTOTP")
        self._assert_refused_for_every_type(RolloutState.ENROLLED, rollover_error, self.at)

    def test_the_rollover_is_checked_against_the_type_of_the_token(self):
        self._init_token(RolloutState.ENROLLED)
        set_policy("type_user", scope=SCOPE.USER, action="enrollHOTP, token_rollover")
        res = self._init_request({"serial": self.serial, "otpkey": self.chosen_key})
        self._assert_refused(res, self.user_enroll_error)
        self.assertEqual(self.original_key, self._stored_key())

        set_policy("type_user", scope=SCOPE.USER, action="enrollTOTP, token_rollover")
        res = self._init_request({"serial": self.serial, "otpkey": self.chosen_key})
        self.assertEqual(200, res.status_code, res.json)
        self.assertEqual(self.chosen_key, self._stored_key())

    def test_the_following_pre_policies_use_the_type_of_the_token(self):
        self._init_token(RolloutState.ENROLLED)
        set_policy("type_user", scope=SCOPE.USER, action="enrollTOTP, token_rollover")
        set_policy("type_description", scope=SCOPE.ENROLL, action=f"{PolicyAction.REQUIRE_DESCRIPTION}=totp")

        res = self._init_request({"serial": self.serial, "otpkey": self.chosen_key})
        self._assert_refused(res, "Description required for totp token.")
        self.assertEqual(self.original_key, self._stored_key())

        res = self._init_request({"serial": self.serial, "otpkey": self.chosen_key, "description": "rolled over"})
        self.assertEqual(200, res.status_code, res.json)
        self.assertEqual(self.chosen_key, self._stored_key())

    def test_request_data_conditions_see_the_type_of_the_token(self):
        set_policy("type_user", scope=SCOPE.USER, action="enrollTOTP",
                   conditions=[(ConditionSection.REQUEST_DATA, "type", PrimaryComparators.EQUALS, "totp", True,
                                "raise_error")])
        token = self._init_token(RolloutState.VERIFY_PENDING)

        res = self._init_request({"serial": self.serial, "verify": token.get_otp()[2]})
        self.assertEqual(200, res.status_code, res.json)
        self.assertEqual(RolloutState.ENROLLED, get_one_token(serial=self.serial).rollout_state)

    def test_the_second_step_of_a_two_step_enrollment_needs_no_type(self):
        set_policy("type_user", scope=SCOPE.USER, action="enrollTOTP, totp_2step=allow")
        res = self._init_request({"serial": self.serial, "type": "totp", "2stepinit": 1, "genkey": 1})
        self.assertEqual(200, res.status_code, res.json)
        self.assertEqual(RolloutState.CLIENTWAIT, get_one_token(serial=self.serial).rollout_state)

        res = self._init_request({"serial": self.serial, "otpkey": "aaaaaaaaaaaaaaaa"})
        self.assertEqual(200, res.status_code, res.json)
        self.assertEqual(RolloutState.ENROLLED, get_one_token(serial=self.serial).rollout_state)

    def test_an_admin_verification_is_checked_against_the_type_of_the_token(self):
        set_policy("type_admin", scope=SCOPE.ADMIN, action="enrollHOTP")
        token = self._init_token(RolloutState.VERIFY_PENDING)
        res = self._init_request({"serial": self.serial, "verify": token.get_otp()[2]}, auth_token=self.at)
        self._assert_refused(res, self.admin_enroll_error)
        self.assertEqual(RolloutState.VERIFY_PENDING, get_one_token(serial=self.serial).rollout_state)

        set_policy("type_admin", scope=SCOPE.ADMIN, action="enrollTOTP")
        res = self._init_request({"serial": self.serial, "verify": token.get_otp()[2]}, auth_token=self.at)
        self.assertEqual(200, res.status_code, res.json)
        self.assertEqual(RolloutState.ENROLLED, get_one_token(serial=self.serial).rollout_state)


class APITokenInfoWriteTestCase(MyApiTestCase):
    """
    The generic token info endpoints let an administrator write and delete arbitrary token info keys. Callers of
    those endpoints do not know the value type of a key, so a write must not change how the stored value is
    interpreted.
    """

    def test_01_overwriting_an_encrypted_value_keeps_it_encrypted(self):
        serial = "TINFO001"
        init_token({"serial": serial, "type": "hotp", "genkey": 1})
        add_tokeninfo(serial, "radius.secret", "firstSecret", value_type="password")
        token = get_one_token(serial=serial)
        self.assertEqual("password", token.get_tokeninfo().get("radius.secret.type"))

        with self.app.test_request_context(f'/token/info/{serial}/radius.secret',
                                           method="POST",
                                           data={"value": "secondSecret"},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res)
            self.assertTrue(res.json["result"]["value"])

        token = get_one_token(serial=serial)
        raw_info = token.get_tokeninfo()
        self.assertEqual("password", raw_info.get("radius.secret.type"), raw_info)
        self.assertNotEqual("secondSecret", raw_info.get("radius.secret"), raw_info)
        self.assertEqual("secondSecret", token.get_tokeninfo("radius.secret"))
        remove_token(serial)

    def test_02_the_type_suffix_is_reserved(self):
        serial = "TINFO002"
        init_token({"serial": serial, "type": "hotp", "genkey": 1})
        add_tokeninfo(serial, "radius.secret", "theSecret", value_type="password")

        # A stored key with the ".type" suffix would shadow the synthetic entry that carries the value type of
        # "radius.secret", so writing it is refused.
        with self.app.test_request_context(f'/token/info/{serial}/radius.secret.type',
                                           method="POST",
                                           data={"value": "text"},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertEqual(400, res.status_code, res)
            self.assertFalse(res.json["result"]["status"])

        token = get_one_token(serial=serial)
        self.assertEqual("password", token.get_tokeninfo().get("radius.secret.type"))
        self.assertEqual("theSecret", token.get_tokeninfo("radius.secret"))
        remove_token(serial)

    def test_02b_a_key_owned_by_the_token_class_is_refused(self):
        serial = "TINFO002B"
        init_token({"serial": serial, "type": "hotp", "genkey": 1})

        # "hashlib" decides how the OTP values of the token are calculated, so it is owned by the token class
        # and has its own endpoint (POST /token/set) instead
        for method in ("POST", "DELETE"):
            with self.app.test_request_context(f'/token/info/{serial}/hashlib',
                                               method=method,
                                               data={"value": "sha512"},
                                               headers={'Authorization': self.at}):
                res = self.app.full_dispatch_request()
                self.assertEqual(403, res.status_code, res)
                self.assertFalse(res.json["result"]["status"])
        self.assertEqual("sha1", get_one_token(serial=serial).get_tokeninfo("hashlib"))

        # The dedicated endpoint still writes it
        with self.app.test_request_context('/token/set',
                                           method="POST",
                                           data={"serial": serial, "hashlib": "sha512"},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res)
        self.assertEqual("sha512", get_one_token(serial=serial).get_tokeninfo("hashlib"))
        remove_token(serial)

    def test_02c_a_refill_token_can_be_deleted_but_not_changed(self):
        serial = "TINFO002C"
        token = init_token({"serial": serial, "type": "hotp", "genkey": 1})
        token.write_tokeninfo("refilltoken", "theRefillToken")

        # Choosing the value of a refill token would allow refilling offline OTP material with it
        with self.app.test_request_context(f'/token/info/{serial}/refilltoken',
                                           method="POST",
                                           data={"value": "chosenValue"},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertEqual(403, res.status_code, res)
        self.assertEqual("theRefillToken", get_one_token(serial=serial).get_tokeninfo("refilltoken"))

        # Deleting it only revokes the ability to refill, so an administrator may do it
        with self.app.test_request_context(f'/token/info/{serial}/refilltoken',
                                           method="DELETE",
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res)
        self.assertIsNone(get_one_token(serial=serial).get_tokeninfo("refilltoken"))
        remove_token(serial)

    def test_02d_the_token_list_marks_the_restricted_info_keys(self):
        serial = "TINFO002D"
        token = init_token({"serial": serial, "type": "hotp", "genkey": 1})
        token.write_tokeninfo("refilltoken", "theRefillToken")
        token.write_tokeninfo("radius.secret", "theSecret", value_type="password")
        token.add_tokeninfo("a note", "some text")

        with self.app.test_request_context('/token/',
                                           method="GET",
                                           data={"serial": serial},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res)
            token_data = res.json["result"]["value"]["tokens"][0]

        readonly = token_data["readonly_info_keys"]
        undeletable = token_data["undeletable_info_keys"]
        settable = token_data["settable_info_keys"]

        # A key the token class maintains cannot be changed
        self.assertIn("hashlib", readonly, readonly)
        self.assertIn("tokenkind", readonly, readonly)
        self.assertIn("hashlib", undeletable, undeletable)
        # A refill token cannot be changed, but revoking it by deleting it is allowed
        self.assertIn("refilltoken", readonly, readonly)
        self.assertNotIn("refilltoken", undeletable, undeletable)
        # The value type of an entry is synthesized from the entry, not stored on its own
        self.assertIn("radius.secret.type", readonly, readonly)
        self.assertIn("radius.secret.type", undeletable, undeletable)
        # Free-form metadata is unrestricted. On a HOTP token "radius.secret" is free-form as well, only the
        # radius token class owns that namespace.
        self.assertNotIn("a note", readonly, readonly)
        self.assertNotIn("a note", undeletable, undeletable)
        self.assertNotIn("radius.secret", readonly, readonly)

        # An entry with its own endpoint is read-only for the token info endpoint but still settable
        self.assertIn("hashlib", settable, settable)
        self.assertNotIn("refilltoken", settable, settable)
        self.assertNotIn("tokenkind", settable, settable)

        # Every listed key is really part of the returned token info
        for key in readonly + undeletable + settable:
            self.assertIn(key, token_data["info"], key)
        # The two subsets are subsets of the read-only entries
        for key in undeletable + settable:
            self.assertIn(key, readonly, key)
        remove_token(serial)

    def test_02e_token_type_entries_are_written_through_token_set(self):
        serial = "TINFO002E"
        init_token({"serial": serial, "type": "remote", "remote.server": "https://first",
                    "remote.user": "firstuser"})

        # The token info endpoint refuses the namespace of the token type
        with self.app.test_request_context(f'/token/info/{serial}/remote.user',
                                           method="POST",
                                           data={"value": "seconduser"},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertEqual(403, res.status_code, res)
        self.assertEqual("firstuser", get_one_token(serial=serial).get_tokeninfo("remote.user"))

        # /token/set writes it, gated by its own action and audited per field. The response counts one per
        # entry written, the way the other fields of the endpoint count.
        with self.app.test_request_context('/token/set',
                                           method="POST",
                                           data={"serial": serial, "remote.user": "seconduser",
                                                 "remote.path": "/path"},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res)
            self.assertEqual(2, res.json["result"]["value"])
        token = get_one_token(serial=serial)
        self.assertEqual("seconduser", token.get_tokeninfo("remote.user"))
        self.assertEqual("/path", token.get_tokeninfo("remote.path"))
        # The other entries of the namespace are untouched
        self.assertEqual("https://first", token.get_tokeninfo("remote.server"))
        # Every written entry is named in the audit log, by key only, the value can be a secret
        audit_entry = self.find_most_recent_audit_entry(action='POST /token/set')
        action_detail = audit_entry.get('action_detail', '')
        self.assertIn("remote.user set", action_detail, audit_entry)
        self.assertIn("remote.path set", action_detail, audit_entry)
        self.assertNotIn("seconduser", action_detail, audit_entry)

        # A key another token type declares settable is not written to this token
        with self.app.test_request_context('/token/set',
                                           method="POST",
                                           data={"serial": serial, "radius.user": "someuser"},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res)
            self.assertEqual(0, res.json["result"]["value"])
        self.assertIsNone(get_one_token(serial=serial).get_tokeninfo("radius.user"))
        # The audit names the entries that were written, so an entry dropped for this token is not in it
        audit_entry = self.find_most_recent_audit_entry(action='POST /token/set')
        self.assertNotIn("radius.user", audit_entry.get('action_detail') or '', audit_entry)

        # A key no token type declares settable is not a token info parameter at all: the endpoint
        # can not tell it apart from an unrelated parameter, so it is ignored rather than refused
        with self.app.test_request_context('/token/set',
                                           method="POST",
                                           data={"serial": serial, "remotee.user": "someuser"},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res)
        self.assertIsNone(get_one_token(serial=serial).get_tokeninfo("remotee.user"))
        remove_token(serial)

    def test_02e2_the_secret_of_a_token_is_not_settable(self):
        # A TAN is stored in the "tan." namespace of a TAN token and is what the token authenticates with, so
        # it is not among the entries POST /token/set may write
        tan_serial = "TINFO002E2"
        init_token({"serial": tan_serial, "type": "tan", "genkey": 1})
        tan_token = get_one_token(serial=tan_serial)
        stored_tan = [key for key in tan_token.get_tokeninfo() if key.startswith("tan.tan")][0]

        with self.app.test_request_context('/token/set',
                                           method="POST",
                                           data={"serial": tan_serial, stored_tan: "somesalt:somehash"},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res)
            self.assertEqual(0, res.json["result"]["value"])
        self.assertNotEqual("somesalt:somehash", get_one_token(serial=tan_serial).get_tokeninfo(stored_tan))
        remove_token(tan_serial)

        # The same for the public id a yubikey is recognized by
        yubi_serial = "TINFO002E3"
        init_token({"serial": yubi_serial, "type": "yubikey", "otpkey": "31323334353637383930313233343536",
                    "otplen": 44})
        yubi_token = get_one_token(serial=yubi_serial)
        yubi_token.write_tokeninfo("yubikey.prefix", "ccccccorigin")

        with self.app.test_request_context('/token/set',
                                           method="POST",
                                           data={"serial": yubi_serial, "yubikey.prefix": "ccccccattacker"},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res)
            self.assertEqual(0, res.json["result"]["value"])
        self.assertEqual("ccccccorigin", get_one_token(serial=yubi_serial).get_tokeninfo("yubikey.prefix"))
        remove_token(yubi_serial)

    def test_02e3_an_operator_switch_stays_free_form(self):
        # Nothing in the server writes these, they are switches an administrator sets on a single token, so
        # they stay writable through the token info endpoint
        for token_type, key, value in [("indexedsecret", "multichallenge", "1"),
                                       ("push", "polling_allowed", "False")]:
            serial = f"TINFO_FREE_{token_type}"
            init_token({"serial": serial, "type": token_type, "genkey": 1})
            with self.app.test_request_context(f'/token/info/{serial}/{key}',
                                               method="POST",
                                               data={"value": value},
                                               headers={'Authorization': self.at}):
                res = self.app.full_dispatch_request()
                self.assertEqual(200, res.status_code, f"{token_type}/{key}: {res.json}")
            self.assertEqual(value, get_one_token(serial=serial).get_tokeninfo(key))
            remove_token(serial)

    def test_02e4_an_entry_the_token_needs_can_not_be_emptied(self):
        # The enrollment requires the RADIUS user, so POST /token/set refuses an empty one. The request changes
        # nothing, also not the other fields it carries.
        serial = "TINFO002E4"
        init_token({"serial": serial, "type": "radius", "radius.server": "1.2.3.4",
                    "radius.secret": "testing123", "radius.user": "olduser", "description": "old description"})

        with self.app.test_request_context('/token/set',
                                           method="POST",
                                           data={"serial": serial, "radius.user": "",
                                                 "description": "new description"},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertEqual(400, res.status_code, res.json)
            self.assertEqual(905, res.json["result"]["error"]["code"], res.json)
        token = get_one_token(serial=serial)
        self.assertEqual("olduser", token.get_tokeninfo("radius.user"))
        self.assertEqual("old description", token.token.description)

        # A RADIUS user that is not empty is written
        with self.app.test_request_context('/token/set',
                                           method="POST",
                                           data={"serial": serial, "radius.user": "newuser"},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res.json)
            self.assertEqual(1, res.json["result"]["value"])
        self.assertEqual("newuser", get_one_token(serial=serial).get_tokeninfo("radius.user"))

        # Other entries of the RADIUS token can still be emptied
        with self.app.test_request_context('/token/set',
                                           method="POST",
                                           data={"serial": serial, "radius.local_checkpin": ""},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res.json)
        remove_token(serial)

    def test_02f_a_type_entry_is_only_set_while_the_token_is_enrolled(self):
        serial = "TINFO002F"
        init_token({"serial": serial, "type": "remote", "remote.server": "https://first"})
        self.assertEqual(RolloutState.ENROLLED, get_one_token(serial=serial).token.rollout_state)

        # The entries of the type's namespace belong to the enrollment, so calling init again for a token that
        # is already enrolled leaves them alone. A later change goes through POST /token/set.
        with self.app.test_request_context('/token/init',
                                           method="POST",
                                           data={"serial": serial, "type": "remote",
                                                 "remote.server": "https://second"},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res)
        token = get_one_token(serial=serial)
        self.assertEqual("https://first", token.get_tokeninfo("remote.server"))
        # The kind of the token is not changed to the default of the parent class either
        self.assertEqual("virtual", token.get_tokeninfo("tokenkind"))
        remove_token(serial)

    def test_03_a_free_form_key_can_still_be_written_and_deleted(self):
        serial = "TINFO003"
        init_token({"serial": serial, "type": "hotp", "genkey": 1})

        with self.app.test_request_context(f'/token/info/{serial}/mynote',
                                           method="POST",
                                           data={"value": "some note"},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res)
        self.assertEqual("some note", get_one_token(serial=serial).get_tokeninfo("mynote"))

        with self.app.test_request_context(f'/token/info/{serial}/mynote',
                                           method="DELETE",
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res)
        self.assertIsNone(get_one_token(serial=serial).get_tokeninfo("mynote"))
        remove_token(serial)


class APITokenListRealmPolicyTestCase(MyApiTestCase):
    """The tokens a tokenlist policy shows, with its realm field read the way the policy engine matches it."""

    def _listed(self) -> set[str]:
        with self.app.test_request_context('/token/', method='GET', headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
        self.assertEqual(200, res.status_code, res.json)
        return {token["serial"] for token in res.json["result"]["value"]["tokens"]}

    def test_01_wildcard_and_exclusions(self):
        self.setUp_user_realms()
        self.setUp_user_realm3()
        in_realm1 = init_token({"type": "spass"}, user=User("cornelius", self.realm1)).get_serial()
        in_realm3 = init_token({"type": "spass"}, user=User("root", self.realm3)).get_serial()
        in_no_realm = init_token({"type": "spass"}).get_serial()
        try:
            # "*" is a wildcard like no realm at all, and also shows the tokens that are in no realm.
            set_policy("tokenlist_realms", scope=SCOPE.ADMIN, action=PolicyAction.TOKENLIST, realm="*")
            self.assertEqual({in_realm1, in_realm3, in_no_realm}, self._listed())

            # Every realm but one names the other realms, and a token in no realm is not in any of them.
            set_policy("tokenlist_realms", scope=SCOPE.ADMIN, action=PolicyAction.TOKENLIST,
                       realm=f"*,!{self.realm3}")
            self.assertEqual({in_realm1}, self._listed())

            set_policy("tokenlist_realms", scope=SCOPE.ADMIN, action=PolicyAction.TOKENLIST, realm=self.realm1)
            self.assertEqual({in_realm1}, self._listed())

            # A realm field that matches no realm shows no token.
            set_policy("tokenlist_realms", scope=SCOPE.ADMIN, action=PolicyAction.TOKENLIST,
                       realm=f"!{self.realm3}")
            self.assertEqual(set(), self._listed())
        finally:
            delete_policy("tokenlist_realms")
            for serial in (in_realm1, in_realm3, in_no_realm):
                remove_token(serial)


class APITokenListNodeTestCase(MyApiTestCase):
    """The tokens a node lists: those of owners another node serves are left out, those that belong to no node not."""

    OTHER_NODE = "11111111-2222-3333-4444-555555555555"
    THIS_NODE = "00000000-0000-0000-0000-000000000000"

    def _listed(self) -> set[str]:
        with self.app.test_request_context('/token/', method='GET', headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
        self.assertEqual(200, res.status_code, res.json)
        return {token["serial"] for token in res.json["result"]["value"]["tokens"]}

    def _owned(self, serial: str, resolver: str, realm: str) -> str:
        # A token with an owner row as it stays behind in the database, whatever became of the resolver since
        token = init_token({"type": "spass", "serial": serial})
        TokenOwner(token_id=token.token.id, user_id="1000", resolver=resolver, realmname=realm).save()
        return serial

    def test_01_tokens_of_no_node_and_of_another_node(self):
        self.setUp_user_realms()
        original_node = self.app.config.get("PI_NODE_UUID")
        other_node = NodeName(id=self.OTHER_NODE, name="OtherNode")
        db.session.add(other_node)
        db.session.commit()
        save_resolver({"resolver": "spareresolver", "type": "passwdresolver", "fileName": PWFILE2})
        save_resolver({"resolver": "noderesolver", "type": "passwdresolver", "fileName": PWFILE2})
        set_realm("noderealm", [{"name": "noderesolver", "node": self.OTHER_NODE}])
        self.app.config["PI_NODE_UUID"] = self.THIS_NODE
        try:
            served = init_token({"type": "spass"}, user=User("cornelius", self.realm1)).get_serial()
            resolver_deleted = self._owned("DELETEDRESOLVER", "deletedresolver", self.realm1)
            resolver_in_no_realm = self._owned("SPARERESOLVER", "spareresolver", self.realm1)
            other_node_token = self._owned("OTHERNODE", "noderesolver", "noderealm")

            # The tokens whose owner no node serves are listed, the token of the other node is not
            self.assertEqual({served, resolver_deleted, resolver_in_no_realm}, self._listed())

            # A token of no node can be deleted
            with self.app.test_request_context(f'/token/{resolver_deleted}', method='DELETE',
                                               headers={'Authorization': self.at}):
                res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res.json)
            self.assertEqual({served, resolver_in_no_realm}, self._listed())

            # On the other node its own token is listed
            self.app.config["PI_NODE_UUID"] = self.OTHER_NODE
            self.assertIn(other_node_token, self._listed())
        finally:
            # The token of the other node is only found on that node
            self.app.config["PI_NODE_UUID"] = self.OTHER_NODE
            try:
                remove_token("OTHERNODE")
            except ResourceNotFoundError:
                pass
            if original_node is None:
                self.app.config.pop("PI_NODE_UUID", None)
            else:
                self.app.config["PI_NODE_UUID"] = original_node
            for serial in ("DELETEDRESOLVER", "SPARERESOLVER"):
                try:
                    remove_token(serial)
                except ResourceNotFoundError:
                    pass
            remove_token(served)
            delete_realm("noderealm")
            delete_resolver("noderesolver")
            delete_resolver("spareresolver")
            db.session.delete(other_node)
            db.session.commit()

    def test_02_realm_of_an_owner_that_can_not_be_looked_up_still_scopes_the_policies(self):
        # The owner of the token can not be looked up, as its resolver was deleted. The realm of the owner is still
        # what the admin policies are matched against.
        self.setUp_user_realms()
        self.setUp_user_realm3()
        serial = self._owned("STRANDEDREALM1", "deletedresolver", self.realm1)
        try:
            set_policy("delete_realm3", scope=SCOPE.ADMIN, action=PolicyAction.DELETE, realm=self.realm3)
            with self.app.test_request_context(f'/token/{serial}', method='DELETE',
                                               headers={'Authorization': self.at}):
                res = self.app.full_dispatch_request()
            self.assertEqual(403, res.status_code, res.json)

            # Without the login name it can not be checked whether a policy excludes the owner
            set_policy("delete_realm1", scope=SCOPE.ADMIN, action=PolicyAction.DELETE, realm=self.realm1,
                       user="*,!cornelius")
            with self.app.test_request_context(f'/token/{serial}', method='DELETE',
                                               headers={'Authorization': self.at}):
                res = self.app.full_dispatch_request()
            self.assertEqual(403, res.status_code, res.json)

            set_policy("delete_realm1", scope=SCOPE.ADMIN, action=PolicyAction.DELETE, realm=self.realm1, user="")
            with self.app.test_request_context(f'/token/{serial}', method='DELETE',
                                               headers={'Authorization': self.at}):
                res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res.json)
        finally:
            delete_policy("delete_realm3")
            delete_policy("delete_realm1")
            try:
                remove_token(serial)
            except ResourceNotFoundError:
                pass

    def test_03_owner_behind_an_unreachable_resolver(self):
        # The resolver of the owner can not be reached. As for a deleted resolver, the realm of the owner still
        # scopes the policies, while a policy naming users can not be checked without the login name, not even one
        # that excludes the owner.
        self.setUp_user_realms()
        self.setUp_user_realm3()
        # A single serial is looked up by before_request and the policy check, a list of serials by the policy
        # check only
        single = init_token({"type": "spass"}, user=User("cornelius", self.realm1)).get_serial()
        bulk = init_token({"type": "spass"}, user=User("cornelius", self.realm1)).get_serial()
        unreachable = ResolverError("Error performing bind operation: unreachable")

        def delete_single() -> Response:
            with self.app.test_request_context(f'/token/{single}', method='DELETE',
                                               headers={'Authorization': self.at}):
                return self.app.full_dispatch_request()

        def delete_bulk() -> Response:
            with self.app.test_request_context('/token/', method='DELETE', json={"serials": [bulk]},
                                               headers={'Authorization': self.at}):
                return self.app.full_dispatch_request()

        try:
            with (mock.patch.object(PasswdIdResolver, "getUsername", side_effect=unreachable),
                  mock.patch.object(PasswdIdResolver, "getUserId", side_effect=unreachable),
                  mock.patch.object(PasswdIdResolver, "get_user_info", side_effect=unreachable)):
                set_policy("delete", scope=SCOPE.ADMIN, action=PolicyAction.DELETE, realm=self.realm3)
                self.assertEqual(403, delete_single().status_code)
                with self.assertLogs("privacyidea.api.lib.utils", level="WARNING") as captured:
                    self.assertEqual(403, delete_bulk().status_code)
                self.assertIn(f"The owner of the token {bulk} can not be looked up", captured.output[0])

                for user in ("cornelius", "*,!cornelius"):
                    set_policy("delete", scope=SCOPE.ADMIN, action=PolicyAction.DELETE, realm=self.realm1, user=user)
                    self.assertEqual(403, delete_single().status_code, user)
                    self.assertEqual(403, delete_bulk().status_code, user)

                set_policy("delete", scope=SCOPE.ADMIN, action=PolicyAction.DELETE, realm=self.realm1, user="*")
                res = delete_single()
                self.assertEqual(200, res.status_code, res.json)
                self.assertEqual(1, res.json["result"]["value"], res.json)

                set_policy("delete", scope=SCOPE.ADMIN, action=PolicyAction.DELETE, realm=self.realm1, user="")
                res = delete_bulk()
                self.assertEqual(200, res.status_code, res.json)
                self.assertEqual(1, res.json["result"]["value"], res.json)
        finally:
            delete_policy("delete")
            for serial in (single, bulk):
                try:
                    remove_token(serial)
                except ResourceNotFoundError:
                    pass

    def test_04_owner_removed_from_a_reachable_resolver(self):
        # The resolver of the owner is reachable, but no longer knows the owner, so the login name stays empty. A
        # policy naming users can not be checked then, as for an unreachable resolver.
        self.setUp_user_realms()
        single = init_token({"type": "spass"}, user=User("cornelius", self.realm1)).get_serial()
        bulk = init_token({"type": "spass"}, user=User("cornelius", self.realm1)).get_serial()

        def delete_single() -> Response:
            with self.app.test_request_context(f'/token/{single}', method='DELETE',
                                               headers={'Authorization': self.at}):
                return self.app.full_dispatch_request()

        def delete_bulk() -> Response:
            with self.app.test_request_context('/token/', method='DELETE', json={"serials": [bulk]},
                                               headers={'Authorization': self.at}):
                return self.app.full_dispatch_request()

        try:
            with mock.patch.object(PasswdIdResolver, "getUsername", return_value=""):
                set_policy("delete", scope=SCOPE.ADMIN, action=PolicyAction.DELETE, realm=self.realm1,
                           user="*,!cornelius")
                self.assertEqual(403, delete_single().status_code)
                self.assertEqual(403, delete_bulk().status_code)

                set_policy("delete", scope=SCOPE.ADMIN, action=PolicyAction.DELETE, realm=self.realm1, user="*")
                res = delete_single()
                self.assertEqual(200, res.status_code, res.json)
                self.assertEqual(1, res.json["result"]["value"], res.json)
                res = delete_bulk()
                self.assertEqual(200, res.status_code, res.json)
                self.assertEqual(1, res.json["result"]["value"], res.json)
        finally:
            delete_policy("delete")
            for serial in (single, bulk):
                try:
                    remove_token(serial)
                except ResourceNotFoundError:
                    pass

    def test_05_owner_with_unknown_login_outside_the_token_action_check(self):
        # Policies that are not matched through check_token_action treat an owner whose login is unknown the same
        # way: a policy naming users can not be checked against them, not even one that excludes them.
        self.setUp_user_realms()
        token = init_token({"type": "spass"}, user=User("cornelius", self.realm1))
        serial = token.get_serial()
        add_tokeninfo(serial, "blabla", value="SomeValue")

        def rollover() -> Response:
            with self.app.test_request_context('/token/init', method='POST',
                                               data={"type": "spass", "serial": serial},
                                               headers={'Authorization': self.at}):
                return self.app.full_dispatch_request()

        def listed_tokeninfo() -> dict:
            with self.app.test_request_context('/token/', method='GET', query_string={"serial": serial},
                                               headers={'Authorization': self.at}):
                res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res.json)
            return res.json["result"]["value"]["tokens"][0]["info"]

        try:
            # Enrolling and listing stay allowed throughout, so that only the rollover and the hidden token info
            # depend on the policies naming the owner
            set_policy("enroll", scope=SCOPE.ADMIN, action=f"enrollSPASS,{PolicyAction.TOKENLIST}")
            with mock.patch.object(PasswdIdResolver, "getUsername", return_value=""):
                for user in ("cornelius", "*,!cornelius"):
                    set_policy("rollover", scope=SCOPE.ADMIN, realm=self.realm1, user=user,
                               action=PolicyAction.TOKENROLLOVER)
                    set_policy("hide", scope=SCOPE.ADMIN, realm=self.realm1, user=user,
                               action=f"{PolicyAction.HIDE_TOKENINFO}=blabla")
                    self.assertEqual(403, rollover().status_code, user)
                    self.assertIn("blabla", listed_tokeninfo(), user)

                set_policy("rollover", scope=SCOPE.ADMIN, realm=self.realm1, user="*",
                           action=PolicyAction.TOKENROLLOVER)
                set_policy("hide", scope=SCOPE.ADMIN, realm=self.realm1, user="*",
                           action=f"{PolicyAction.HIDE_TOKENINFO}=blabla")
                res = rollover()
                self.assertEqual(200, res.status_code, res.json)
                self.assertNotIn("blabla", listed_tokeninfo())
        finally:
            for name in ("enroll", "rollover", "hide"):
                delete_policy(name)
            try:
                remove_token(serial)
            except ResourceNotFoundError:
                pass

    def test_06_owner_lookup_error_is_audited(self):
        # The request is recorded with an empty user name next to the realm and the resolver of the owner, which
        # looks like a token without an owner. The audit entry has to say why the owner is missing. The owner is
        # looked up by the request hook and by the policy check, but the error is reported once.
        self.setUp_user_realms()
        single = init_token({"type": "spass"}, user=User("cornelius", self.realm1)).get_serial()
        bulk = init_token({"type": "spass"}, user=User("cornelius", self.realm1)).get_serial()
        unreachable = ResolverError("Error performing bind operation: unreachable")

        def assert_audited(action: str, serial: str):
            with self.app.test_request_context('/audit/', method='GET',
                                               query_string={"action": action, "serial": serial,
                                                             "sortorder": "desc"},
                                               headers={"Authorization": self.at}):
                res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res.json)
            entries = res.json["result"]["value"]["auditdata"]
            self.assertEqual(1, len(entries), entries)
            entry = entries[0]
            self.assert_empty_string(entry["user"], entry)
            info = entry["info"]
            self.assertIn(f"The owner of the token {serial} can not be looked up", info, info)
            self.assertIn("Error performing bind operation: unreachable", info, info)
            self.assertEqual(1, info.count("can not be looked up"), info)

        try:
            set_policy("delete", scope=SCOPE.ADMIN, action=PolicyAction.DELETE, realm=self.realm1, user="*")
            # Reading the audit log is an admin action of its own once admin policies are defined
            set_policy("audit", scope=SCOPE.ADMIN, action=PolicyAction.AUDIT)
            with (mock.patch.object(PasswdIdResolver, "getUsername", side_effect=unreachable),
                  mock.patch.object(PasswdIdResolver, "getUserId", side_effect=unreachable),
                  mock.patch.object(PasswdIdResolver, "get_user_info", side_effect=unreachable)):
                with self.app.test_request_context(f'/token/{single}', method='DELETE',
                                                   headers={'Authorization': self.at}):
                    res = self.app.full_dispatch_request()
                self.assertEqual(200, res.status_code, res.json)
                # A list of serials is not looked up by the request hook, only by the policy check
                with self.app.test_request_context('/token/', method='DELETE', json={"serials": [bulk]},
                                                   headers={'Authorization': self.at}):
                    res = self.app.full_dispatch_request()
                self.assertEqual(200, res.status_code, res.json)

            assert_audited("DELETE /token/<serial>", single)
            assert_audited("DELETE /token/", bulk)
        finally:
            for name in ("delete", "audit"):
                delete_policy(name)
            for serial in (single, bulk):
                try:
                    remove_token(serial)
                except ResourceNotFoundError:
                    pass

    def test_07_owner_is_looked_up_once_per_request(self):
        # Looking an owner up waits out the timeout of an unreachable resolver, so the request hook and the policy
        # check share one lookup instead of paying it twice. A resolver that was deleted leaves the token orphaned
        # for good and is logged as an information, an unreachable one as a warning.
        self.setUp_user_realms()
        single = init_token({"type": "spass"}, user=User("cornelius", self.realm1)).get_serial()
        bulk = init_token({"type": "spass"}, user=User("cornelius", self.realm1)).get_serial()
        deleted_resolver = init_token({"type": "spass"}, user=User("cornelius", self.realm1)).get_serial()
        lookups = []

        def unreachable(*args, **kwargs):
            lookups.append(args)
            raise ResolverError("Error performing bind operation: unreachable")

        def delete(serial: str) -> tuple[Response, list[str]]:
            lookups.clear()
            with self.app.test_request_context(f'/token/{serial}', method='DELETE',
                                               headers={'Authorization': self.at}):
                with self.assertLogs("privacyidea.api.lib.utils", level="INFO") as captured:
                    res = self.app.full_dispatch_request()
            return res, [line for line in captured.output if "can not be looked up" in line]

        try:
            set_policy("delete", scope=SCOPE.ADMIN, action=PolicyAction.DELETE, realm=self.realm1, user="*")
            with (mock.patch.object(PasswdIdResolver, "getUsername", side_effect=unreachable),
                  mock.patch.object(PasswdIdResolver, "getUserId", side_effect=unreachable),
                  mock.patch.object(PasswdIdResolver, "get_user_info", side_effect=unreachable)):
                res, logged = delete(single)
                self.assertEqual(200, res.status_code, res.json)
                self.assertEqual(1, len(lookups), lookups)
                self.assertEqual(1, len(logged), logged)
                self.assertTrue(logged[0].startswith("WARNING"), logged)

                # A list of serials is not looked up by the request hook, only by the policy check
                lookups.clear()
                with self.app.test_request_context('/token/', method='DELETE', json={"serials": [bulk]},
                                                   headers={'Authorization': self.at}):
                    res = self.app.full_dispatch_request()
                self.assertEqual(200, res.status_code, res.json)
                self.assertEqual(1, len(lookups), lookups)

            with mock.patch("privacyidea.lib.user.get_resolver_object", return_value=None):
                res, logged = delete(deleted_resolver)
                self.assertEqual(200, res.status_code, res.json)
                self.assertEqual(1, len(logged), logged)
                self.assertTrue(logged[0].startswith("INFO"), logged)
        finally:
            delete_policy("delete")
            for serial in (single, bulk, deleted_resolver):
                try:
                    remove_token(serial)
                except ResourceNotFoundError:
                    pass


class APIEmptyParameterValuesTestCase(MyApiTestCase):

    def test_01_empty_values_clear(self):
        # An empty value is accepted where it has a meaning: no realms and no token groups remove the token from
        # all of them, and a token info entry can be set to the empty string
        from privacyidea.lib.token import assign_tokengroup, get_realms_of_token
        from privacyidea.lib.tokengroup import set_tokengroup, delete_tokengroup
        self.setUp_user_realms()
        set_tokengroup("emptygroup")
        token = init_token({"serial": "EMPTY01", "type": "spass", "realm": self.realm1})
        assign_tokengroup("EMPTY01", "emptygroup")
        token.add_tokeninfo("note", "some text")
        self.assertEqual([self.realm1], get_realms_of_token("EMPTY01"))

        for url, data in [("/token/realm/EMPTY01", {"realms": ""}),
                          ("/token/group/EMPTY01", {"groups": ""}),
                          ("/token/info/EMPTY01/note", {"value": ""})]:
            with self.app.test_request_context(url, method='POST', data=data, headers={'Authorization': self.at}):
                res = self.app.full_dispatch_request()
                self.assertEqual(200, res.status_code, (url, res.json))

        token = get_one_token(serial="EMPTY01")
        self.assertEqual([], get_realms_of_token("EMPTY01"))
        self.assertEqual([], token.token.tokengroup_list)
        self.assert_empty_string(token.get_tokeninfo("note"))

        remove_token("EMPTY01")
        delete_tokengroup("emptygroup")


class InitExistingTokenRealmTestCase(MyApiTestCase):
    """
    POST /token/init with the serial of an existing token is authorized against that token: its owner or its realms.
    """
    original_key = "31323334353637383930313233343536373839dd"
    chosen_key = "dddddddddddddddddddddddddddddddddddddddd"

    def setUp(self) -> None:
        super().setUp()
        self.keys = {}
        self.setUp_user_realms()
        self.setUp_user_realm2()

    def tearDown(self) -> None:
        for token in get_tokens():
            remove_token(token.token.serial)
        super().tearDown()

    def _ownerless_token(self, serial: str, realm: str, pending: bool = False) -> TokenClass:
        if pending:
            # The first request of a two-step enrollment leaves the token waiting for the client part
            token = init_token({"serial": serial, "type": "hotp", "genkey": 1, "2stepinit": 1})
            self.assertEqual(RolloutState.CLIENTWAIT, token.token.rollout_state)
        else:
            token = init_token({"serial": serial, "type": "hotp", "otpkey": self.original_key})
        token.set_realms([realm])
        self.keys[serial] = token.token.get_otpkey().getKey()
        return token

    def _init_request(self, data: dict, auth_token: str):
        with self.app.test_request_context("/token/init", method="POST", data=data,
                                           headers={"Authorization": auth_token}):
            return self.app.full_dispatch_request()

    def _assert_unchanged(self, serial: str, realm: str) -> None:
        token = get_one_token(serial=serial)
        self.assertEqual(self.keys[serial], token.token.get_otpkey().getKey())
        self.assertEqual([realm], token.get_realms())
        self.assertFalse(token.user)

    def test_01_admin_rollover_of_a_token_without_owner_is_matched_against_its_realms(self):
        set_policy("realm1_enroll", scope=SCOPE.ADMIN, realm=self.realm1, action="enrollHOTP, token_rollover")
        for serial, data in [("POOL2A", {"user": "cornelius", "realm": self.realm1}),
                             ("POOL2B", {"realm": self.realm1})]:
            with self.subTest(data=data):
                self._ownerless_token(serial, self.realm2)
                res = self._init_request(dict(data, serial=serial, type="hotp", otpkey=self.chosen_key), self.at)
                self.assertEqual(403, res.status_code, res.json)
                self._assert_unchanged(serial, self.realm2)

        # A token without owner in the realm of the admin can still be rolled over
        self._ownerless_token("POOL1", self.realm1)
        res = self._init_request({"serial": "POOL1", "type": "hotp", "otpkey": self.chosen_key,
                                  "realm": self.realm1}, self.at)
        self.assertEqual(200, res.status_code, res.json)
        self.assertEqual(self.chosen_key,
                         get_one_token(serial="POOL1").token.get_otpkey().getKey().decode("utf-8"))
        delete_policy("realm1_enroll")

    def test_02_admin_continuing_an_enrollment_is_matched_against_the_token(self):
        set_policy("realm1_enroll", scope=SCOPE.ADMIN, realm=self.realm1, action="enrollHOTP, hotp_2step=allow")
        self._ownerless_token("PEND2", self.realm2, pending=True)
        res = self._init_request({"serial": "PEND2", "type": "hotp", "otpkey": "aaaaaaaaaaaaaaaa",
                                  "user": "cornelius", "realm": self.realm1}, self.at)
        self.assertEqual(403, res.status_code, res.json)
        self._assert_unchanged("PEND2", self.realm2)

        # The admin finishes a two-step enrollment in their realm
        res = self._init_request({"serial": "PEND1", "type": "hotp", "2stepinit": 1, "genkey": 1,
                                  "user": "cornelius", "realm": self.realm1}, self.at)
        self.assertEqual(200, res.status_code, res.json)
        self.assertEqual(RolloutState.CLIENTWAIT, get_one_token(serial="PEND1").token.rollout_state)
        res = self._init_request({"serial": "PEND1", "type": "hotp", "otpkey": "aaaaaaaaaaaaaaaa",
                                  "user": "cornelius", "realm": self.realm1}, self.at)
        self.assertEqual(200, res.status_code, res.json)
        self.assertEqual(RolloutState.ENROLLED, get_one_token(serial="PEND1").token.rollout_state)
        delete_policy("realm1_enroll")

    def test_02b_realm_admin_enrolls_a_token_without_owner_into_their_realm(self):
        set_policy("realm1_enroll", scope=SCOPE.ADMIN, realm=self.realm1, action="enrollHOTP, hotp_2step=allow")
        # Without user and realm the token would belong to no realm the admin is granted
        res = self._init_request({"serial": "PEND0", "type": "hotp", "2stepinit": 1, "genkey": 1}, self.at)
        self.assertEqual(403, res.status_code, res.json)
        self.assertEqual([], get_tokens(serial="PEND0"))
        # With the realm, the token belongs to it, and the second request is matched against it
        res = self._init_request({"serial": "PEND0", "type": "hotp", "2stepinit": 1, "genkey": 1,
                                  "realm": self.realm1}, self.at)
        self.assertEqual(200, res.status_code, res.json)
        self.assertEqual([self.realm1], get_one_token(serial="PEND0").get_realms())
        res = self._init_request({"serial": "PEND0", "type": "hotp", "otpkey": "aaaaaaaaaaaaaaaa",
                                  "realm": self.realm1}, self.at)
        self.assertEqual(200, res.status_code, res.json)
        self.assertEqual(RolloutState.ENROLLED, get_one_token(serial="PEND0").token.rollout_state)
        delete_policy("realm1_enroll")

    def test_03_a_user_only_enrolls_onto_a_token_they_own(self):
        self.authenticate_selfservice_user()
        set_policy("user_enroll", scope=SCOPE.USER, realm=self.realm1, action="enrollHOTP, token_rollover")
        for serial, realm, pending in [("POOL2", self.realm2, False), ("POOL1", self.realm1, False),
                                       ("PEND2", self.realm2, True)]:
            with self.subTest(serial=serial):
                self._ownerless_token(serial, realm, pending)
                otpkey = "aaaaaaaaaaaaaaaa" if pending else self.chosen_key
                res = self._init_request({"serial": serial, "type": "hotp", "otpkey": otpkey}, self.at_user)
                self.assertEqual(403, res.status_code, res.json)
                self._assert_unchanged(serial, realm)
        delete_policy("user_enroll")

    def test_04_admin_of_a_second_token_realm_rolls_over_an_owned_token(self):
        # Like disable, setpin or lost: an owned token is matched against its owner or one of its realms
        set_policy("realm2_enroll", scope=SCOPE.ADMIN, realm=self.realm2, action="enrollHOTP, token_rollover, disable")
        token = init_token({"serial": "OWNED12", "type": "hotp", "otpkey": self.original_key},
                           user=User("cornelius", self.realm1))
        token.set_realms([self.realm2], add=True)
        init_token({"serial": "OWNED1", "type": "hotp", "otpkey": self.original_key},
                   user=User("cornelius", self.realm1))

        res = self._init_request({"serial": "OWNED12", "type": "hotp", "otpkey": self.chosen_key,
                                  "realm": self.realm2}, self.at)
        token = get_one_token(serial="OWNED12")
        self.assertEqual(200, res.status_code, res.json)
        self.assertEqual(self.chosen_key, token.token.get_otpkey().getKey().decode("utf-8"))
        self.assertEqual([self.realm1, self.realm2], sorted(token.get_realms()))
        self.assertEqual(User("cornelius", self.realm1), token.user)

        # A token owned in realm1 and in no realm of the admin stays refused
        res = self._init_request({"serial": "OWNED1", "type": "hotp", "otpkey": self.chosen_key,
                                  "realm": self.realm2}, self.at)
        self.assertEqual(403, res.status_code, res.json)
        delete_policy("realm2_enroll")


class TokenActionPathSerialTestCase(MyApiTestCase):
    """
    A token action on /token/<action>/<serial> acts on the token of the path, so that token has to be authorized. A
    single-token action without any authorized serial is refused instead of falling back to every token.
    """
    own_serial = "PATHOWN"
    other_serial = "PATHOTHER"

    def setUp(self) -> None:
        super().setUp()
        self.setUp_user_realms()
        self.setUp_user_realm2()
        set_policy("realm1_helpdesk", scope=SCOPE.ADMIN, realm=self.realm1,
                   action="disable, revoke, setpin, settokeninfo, tokenrealms, losttoken, delete")

    def tearDown(self) -> None:
        delete_policy("realm1_helpdesk")
        self._remove_tokens()
        super().tearDown()

    @staticmethod
    def _remove_tokens() -> None:
        for token in get_tokens():
            remove_token(token.token.serial)

    def _create_tokens(self) -> None:
        self._remove_tokens()
        init_token({"serial": self.own_serial, "type": "hotp", "genkey": 1, "pin": "ownpin"},
                   user=User("cornelius", self.realm1))
        init_token({"serial": self.other_serial, "type": "hotp", "genkey": 1, "pin": "otherpin"},
                   user=User("cornelius", self.realm2))

    def _request(self, url: str, method: str = "POST", json: dict | None = None):
        with self.app.test_request_context(url, method=method, json=json or {}, headers={"Authorization": self.at}):
            return self.app.full_dispatch_request()

    def _assert_other_token_unchanged(self) -> None:
        token = get_one_token(serial=self.other_serial)
        self.assertTrue(token.is_active())
        self.assertFalse(token.is_revoked())
        self.assertTrue(token.check_pin("otherpin"))
        self.assertNotIn("k1", token.get_tokeninfo())
        self.assertEqual([self.realm2], token.get_realms())
        self.assertEqual([], get_tokens(serial=f"lost{self.other_serial}"))

    def test_01_path_serial_outside_the_allowed_realms_is_refused_next_to_an_allowed_serial(self):
        other = self.other_serial
        for url, body in [(f"/token/disable/{other}", {}),
                          (f"/token/revoke/{other}", {}),
                          (f"/token/setpin/{other}", {"otppin": "1234"}),
                          (f"/token/info/{other}/k1", {"value": "v"}),
                          (f"/token/realm/{other}", {"realms": self.realm1}),
                          (f"/token/lost/{other}", {})]:
            with self.subTest(url=url):
                self._create_tokens()
                # Only the token of the path: refused
                res = self._request(url, json=body)
                self.assertEqual(403, res.status_code, res.json)
                # An allowed serial next to it does not change which token the request is about
                res = self._request(url, json=dict(body, serials=[self.own_serial]))
                self.assertEqual(403, res.status_code, res.json)
                self._assert_other_token_unchanged()

    def test_02_path_serial_outside_the_allowed_realms_is_refused_next_to_an_unknown_serial(self):
        self._create_tokens()
        res = self._request(f"/token/disable/{self.other_serial}", json={"serials": ["DOESNOTEXIST"]})
        self.assertEqual(403, res.status_code, res.json)
        self._assert_other_token_unchanged()

    def test_03_serial_list_without_an_allowed_token_is_refused(self):
        for url, body in [("/token/disable", {"serial": f"{self.other_serial},DOESNOTEXIST"}),
                          ("/token/disable", {"serials": [self.other_serial, "DOESNOTEXIST"]}),
                          ("/token/revoke", {"serial": f"{self.other_serial},DOESNOTEXIST"})]:
            with self.subTest(url=url, body=body):
                self._create_tokens()
                res = self._request(url, json=body)
                state = {t.token.serial: (t.is_active(), t.is_revoked()) for t in get_tokens()}
                self.assertEqual(403, res.status_code, res.json)
                self.assertEqual({self.own_serial: (True, False), self.other_serial: (True, False)}, state)

    def test_04_allowed_path_serial_and_bulk_requests_keep_working(self):
        self._create_tokens()
        res = self._request(f"/token/disable/{self.own_serial}")
        self.assertEqual(200, res.status_code, res.json)
        self.assertFalse(get_one_token(serial=self.own_serial).is_active())

        # The bulk delete keeps skipping the tokens outside the allowed realms
        res = self._request("/token/", method="DELETE", json={"serials": [self.own_serial, self.other_serial]})
        self.assertEqual(200, res.status_code, res.json)
        self.assertEqual([self.other_serial], res.json["result"]["value"]["unauthorized"])
        self.assertEqual([], get_tokens(serial=self.own_serial))
        self._assert_other_token_unchanged()

    def test_05_an_empty_serial_without_a_user_names_no_token(self):
        self._create_tokens()
        for function, kwargs in [(enable_token, {"enable": False}), (revoke_token, {}), (reset_token, {})]:
            with self.subTest(function=function.__name__):
                self.assertRaises(ParameterError, function, "", user=User(), **kwargs)
                self.assertRaises(ParameterError, function, "", user=None, **kwargs)
        state = {t.token.serial: (t.is_active(), t.is_revoked()) for t in get_tokens()}
        self.assertEqual({self.own_serial: (True, False), self.other_serial: (True, False)}, state)


class UserAssignRealmTestCase(MyApiTestCase):
    """
    A user assigns only tokens and containers that are in their realm or in no realm.
    """

    def setUp(self) -> None:
        super().setUp()
        self.setUp_user_realms()
        self.setUp_user_realm3()
        set_policy("user_assign", scope=SCOPE.USER, realm=self.realm1,
                   action=f"{PolicyAction.ASSIGN}, {PolicyAction.CONTAINER_ASSIGN_USER}")
        self.authenticate_selfservice_user()

    def tearDown(self) -> None:
        delete_policy("user_assign")
        super().tearDown()

    def _post(self, url: str, data: dict):
        with self.app.test_request_context(url, method="POST", json=data, headers={"Authorization": self.at_user}):
            return self.app.full_dispatch_request()

    def test_01_token(self):
        cases = [("ASSIGN_R3", [self.realm3], 403), ("ASSIGN_NONE", [], 200), ("ASSIGN_R1", [self.realm1], 200),
                 ("ASSIGN_R1R3", [self.realm1, self.realm3], 200)]
        for serial, realms, expected in cases:
            with self.subTest(serial=serial):
                init_token({"type": "hotp", "genkey": True, "serial": serial})
                set_realms(serial, realms)
                res = self._post("/token/assign", {"serial": serial})
                remove_token(serial)
                self.assertEqual(expected, res.status_code, res.json)

    def test_02_container(self):
        cases = [([self.realm3], 403), ([], 200), ([self.realm1], 200)]
        for realms, expected in cases:
            with self.subTest(realms=realms):
                serial = init_container({"type": "generic"})["container_serial"]
                set_container_realms(serial, realms)
                res = self._post(f"/container/{serial}/assign", {})
                delete_container_by_serial(serial)
                self.assertEqual(expected, res.status_code, res.json)


class TokenImportRealmTestCase(MyApiTestCase):
    """
    POST /token/load checks the import policy against every token of the file: the realms (or owner) of a token that
    already exists with that serial, and the user a version 2 file assigns it to. Nothing of the file is written when
    one of its tokens is not allowed.
    """
    original_key = "31323334353637383930313233343536373839dd"
    file_key = "dddddddddddddddddddddddddddddddddddddddd"

    def setUp(self) -> None:
        super().setUp()
        self.setUp_user_realms()
        self.setUp_user_realm2()
        set_policy("realm1_import", scope=SCOPE.ADMIN, realm=self.realm1, action="importtokens")

    def tearDown(self) -> None:
        delete_policy("realm1_import")
        for token in get_tokens():
            remove_token(token.token.serial)
        super().tearDown()

    def _load(self, csv: str, tokenrealms: str | None = None):
        data = {"type": "oathcsv", "file": (BytesIO(csv.encode("utf-8")), "import.csv")}
        if tokenrealms:
            data["tokenrealms"] = tokenrealms
        with self.app.test_request_context("/token/load/import.csv", method="POST", data=data,
                                           headers={"Authorization": self.at}):
            return self.app.full_dispatch_request()

    @staticmethod
    def _key(serial: str) -> str:
        return get_one_token(serial=serial).token.get_otpkey().getKey().decode("utf-8")

    def test_01_existing_token_outside_the_allowed_realms_is_not_overwritten(self):
        init_token({"serial": "IMPPOOL2A", "type": "hotp", "otpkey": self.original_key}).set_realms([self.realm2])
        init_token({"serial": "IMPPOOL2B", "type": "hotp", "otpkey": self.original_key}).set_realms([self.realm2])
        init_token({"serial": "IMPOWNED2", "type": "hotp", "otpkey": self.original_key},
                   user=User("cornelius", self.realm2))
        for serial, tokenrealms in [("IMPPOOL2A", self.realm1), ("IMPPOOL2B", None), ("IMPOWNED2", None)]:
            with self.subTest(serial=serial, tokenrealms=tokenrealms):
                res = self._load(f"{serial}, {self.file_key}, hotp, 6\n", tokenrealms)
                self.assertEqual(403, res.status_code, res.json)
                self.assertEqual(self.original_key, self._key(serial))
                self.assertEqual([self.realm2], get_one_token(serial=serial).get_realms())

    def test_02_version_2_user_outside_the_allowed_realms_is_refused(self):
        for serial, user_columns, tokenrealms in [
                ("IMPNEWA", f"cornelius, {self.resolvername1}, {self.realm2}", self.realm1),
                ("IMPNEWB", f"cornelius, {self.resolvername1}, {self.realm2}", None),
                ("IMPNEWC", f", , {self.realm2}", self.realm1)]:
            with self.subTest(user_columns=user_columns, tokenrealms=tokenrealms):
                res = self._load(f"# version: 2\n{user_columns}, {serial}, {self.file_key}, hotp, 6\n", tokenrealms)
                self.assertEqual(403, res.status_code, res.json)
                self.assertEqual([], get_tokens(serial=serial))

    def test_03_nothing_of_the_file_is_imported_when_one_token_is_refused(self):
        res = self._load(f"# version: 2\n"
                         f"cornelius, {self.resolvername1}, {self.realm1}, IMPOK, {self.file_key}, hotp, 6\n"
                         f"cornelius, {self.resolvername1}, {self.realm2}, IMPREFUSED, {self.file_key}, hotp, 6\n",
                         self.realm1)
        self.assertEqual(403, res.status_code, res.json)
        self.assertEqual([], get_tokens(serial="IMPOK"))
        self.assertEqual([], get_tokens(serial="IMPREFUSED"))

    def test_03b_version_2_user_with_a_resolver_outside_its_realm_is_refused(self):
        self.setUp_user_realm3()
        res = self._load(f"# version: 2\ncornelius, {self.resolvername3}, {self.realm1}, IMPFOREIGN, {self.file_key}, "
                         f"hotp, 6\n", self.realm1)
        self.assertEqual(403, res.status_code, res.json)
        self.assertEqual([], get_tokens(serial="IMPFOREIGN"))

    def test_04_tokens_and_users_of_the_allowed_realm_are_imported(self):
        init_token({"serial": "IMPPOOL1", "type": "hotp", "otpkey": self.original_key}).set_realms([self.realm1])
        res = self._load(f"# version: 2\n"
                         f"cornelius, {self.resolvername1}, {self.realm1}, IMPNEW1, {self.file_key}, hotp, 6\n"
                         f", , , IMPPOOL1, {self.file_key}, hotp, 6\n", self.realm1)
        self.assertEqual(200, res.status_code, res.json)
        self.assertEqual(2, res.json["result"]["value"]["n_imported"])
        self.assertEqual(User("cornelius", self.realm1), get_one_token(serial="IMPNEW1").user)
        self.assertEqual(self.file_key, self._key("IMPPOOL1"))


class HideTokeninfoPerTokenTestCase(MyApiTestCase):
    """
    hide_tokeninfo restricted to a realm also applies in the lists that are not filtered by a user or realm: per token
    by its owner and its realms.
    """
    serials = ("HIDEOWN", "HIDEUNASSIGNED", "HIDEREALM3")

    def setUp(self) -> None:
        super().setUp()
        self.setUp_user_realms()
        self.setUp_user_realm3()
        init_token({"type": "hotp", "genkey": True, "serial": "HIDEOWN"}, user=User("cornelius", self.realm1))
        init_token({"type": "hotp", "genkey": True, "serial": "HIDEUNASSIGNED"})
        set_realms("HIDEUNASSIGNED", [self.realm1])
        init_token({"type": "hotp", "genkey": True, "serial": "HIDEREALM3"}, user=User("root", self.realm3))
        for serial in self.serials:
            add_tokeninfo(serial, "secretinfo", "x")
        self.container_serial = init_container({"type": "generic"})["container_serial"]
        add_token_to_container(self.container_serial, "HIDEOWN")
        set_policy("admin_list", scope=SCOPE.ADMIN, action=f"{PolicyAction.TOKENLIST}, {PolicyAction.CONTAINER_LIST}")
        set_policy("admin_hide", scope=SCOPE.ADMIN, realm=self.realm1,
                   action=f"{PolicyAction.HIDE_TOKENINFO}=secretinfo")

    def tearDown(self) -> None:
        delete_container_by_serial(self.container_serial)
        for serial in self.serials:
            remove_token(serial)
        delete_policy("admin_list")
        delete_policy("admin_hide")
        super().tearDown()

    def get_value(self, path: str) -> dict:
        with self.app.test_request_context(path, method="GET", headers={"Authorization": self.at}):
            res = self.app.full_dispatch_request()
        self.assertEqual(200, res.status_code, res.json)
        return res.json["result"]["value"]

    def secretinfo_shown(self, path: str) -> dict[str, bool]:
        return {token["serial"]: "secretinfo" in token["info"] for token in self.get_value(path)["tokens"]
                if token["serial"] in self.serials}

    def test_01_token_list(self):
        expected = {"HIDEOWN": False, "HIDEUNASSIGNED": False, "HIDEREALM3": True}
        with mock.patch("privacyidea.api.lib.policyhelper.resolve_token_owner") as resolve_owner:
            self.assertDictEqual(expected, self.secretinfo_shown("/token/"))
        # The owners are matched by what the token list contains, without asking the user store again
        resolve_owner.assert_not_called()
        shown_in_realm1 = self.secretinfo_shown(f"/token/?realm={self.realm1}")
        self.assertIn("HIDEOWN", shown_in_realm1)
        self.assertDictEqual(dict.fromkeys(shown_in_realm1, False), shown_in_realm1)
        self.assertDictEqual({"HIDEOWN": False}, self.secretinfo_shown("/token/?serial=HIDEOWN"))
        self.assertDictEqual({"HIDEREALM3": True}, self.secretinfo_shown("/token/?serial=HIDEREALM3"))

    def test_02_container_list(self):
        containers = self.get_value("/container/")["containers"]
        tokens = [token for container in containers if container["serial"] == self.container_serial
                  for token in container["tokens"]]
        self.assertListEqual(["HIDEOWN"], [token["serial"] for token in tokens])
        self.assertNotIn("secretinfo", tokens[0]["info"])

    def test_03_condition_on_the_user_attributes_of_the_owner(self):
        for email, expected in (("user@localhost.localdomain",
                                 {"HIDEOWN": False, "HIDEUNASSIGNED": False, "HIDEREALM3": True}),
                                ("someone@else.example",
                                 {"HIDEOWN": True, "HIDEUNASSIGNED": False, "HIDEREALM3": True})):
            with self.subTest(email=email):
                set_policy("admin_hide", scope=SCOPE.ADMIN, realm=self.realm1,
                           action=f"{PolicyAction.HIDE_TOKENINFO}=secretinfo",
                           conditions=[(ConditionSection.USERINFO, "email", PrimaryComparators.EQUALS, email, True)])
                # The condition is evaluated for the owner; a token without owner has no user attributes, and the
                # policy applies to it by its realm
                self.assertDictEqual(expected, self.secretinfo_shown("/token/"))

    def test_04_policy_for_the_owner_of_a_token_in_more_than_one_realm(self):
        set_realms("HIDEOWN", [self.realm1, self.realm3])
        # A policy for cornelius without a realm applies to the token of cornelius in every realm of the token. A
        # policy for cornelius of realm3 does not apply to the token of cornelius of realm1, although the token is in
        # realm3 as well.
        for policy_realm, expected in (("", {"HIDEOWN": False, "HIDEUNASSIGNED": True, "HIDEREALM3": True}),
                                       (self.realm3, {"HIDEOWN": True, "HIDEUNASSIGNED": True, "HIDEREALM3": True})):
            with self.subTest(policy_realm=policy_realm):
                set_policy("admin_hide", scope=SCOPE.ADMIN, realm=policy_realm, user="cornelius",
                           action=f"{PolicyAction.HIDE_TOKENINFO}=secretinfo")
                self.assertDictEqual(expected, self.secretinfo_shown("/token/"))


def pskc_key(serial: str, token_type: str, data: str) -> str:
    """A KeyPackage with a plain secret and the given elements in Data."""
    return (f'<KeyPackage><Key Id="{serial}" Algorithm="urn:ietf:params:xml:ns:keyprov:pskc:{token_type}">'
            '<AlgorithmParameters><ResponseFormat Length="6" Encoding="DECIMAL"/></AlgorithmParameters>'
            f'<Data><Secret><PlainValue>MTIzNDU2Nzg5MDEyMzQ1Njc4OTA=</PlainValue></Secret>{data}</Data></Key>'
            '</KeyPackage>')


def pskc_container(packages: str) -> str:
    return ('<?xml version="1.0" encoding="UTF-8"?>'
            f'<KeyContainer Version="1.0" xmlns="urn:ietf:params:xml:ns:keyprov:pskc">{packages}</KeyContainer>')


# A good HOTP Key, a HOTP Key whose counter is not a number, and a TOTP Key with a time step and a time drift that
# the token import does not check
PSKC_GOOD_BAD_AND_TOTP_KEYS = pskc_container(
    pskc_key("GOOD1", "hotp", "<Counter><PlainValue>3</PlainValue></Counter>")
    + pskc_key("BAD1", "hotp", "<Counter><PlainValue>ten</PlainValue></Counter>")
    + pskc_key("TOTP1", "totp", "<TimeInterval><PlainValue>1m</PlainValue></TimeInterval>"
                                "<TimeDrift><PlainValue>None</PlainValue></TimeDrift>"))
# Two Keys with the same serial: the first one has a counter that is not a number
PSKC_DUPLICATE_SERIAL = pskc_container(pskc_key("DUP1", "hotp", "<Counter><PlainValue>ten</PlainValue></Counter>")
                                       + pskc_key("DUP1", "hotp", "<Counter><PlainValue>4</PlainValue></Counter>"))


class APITokenInvalidInputTestCase(MyApiTestCase):
    """
    Invalid input to the token endpoints gives an error message, not an internal error.
    """
    serial = "INVALID01"
    # JSON allows a lone surrogate, UTF-8 can not encode it
    lone_surrogate_pin = "\ud800"

    def setUp(self) -> None:
        super().setUp()
        self.setUp_user_realms()
        self.addCleanup(self._remove_tokens)

    @staticmethod
    def _remove_tokens() -> None:
        for token in get_tokens():
            remove_token(token.get_serial())

    def _request(self, endpoint: str, data: dict, auth_token: str | None = None) -> Response:
        with self.app.test_request_context(endpoint, method="POST", json=data,
                                           headers={"Authorization": auth_token or self.at}):
            return self.app.full_dispatch_request()

    @staticmethod
    def _token_state(serial: str) -> tuple | None:
        if not token_exist(serial):
            return None
        token = get_one_token(serial=serial)
        return (token.token.key_enc, token.token.pin_hash, token.token.user_pin, token.token.so_pin,
                [(owner.user_id, owner.resolver, owner.realm_id) for owner in token.token.all_owners],
                token.token.rollout_state)

    def test_01_a_pin_that_utf8_can_not_encode_is_refused_before_anything_changes(self):
        # JSON allows the lone surrogate, UTF-8 can not encode it. Every request that sets a PIN fails like a PIN
        # that a policy refuses, and the token stays as it was.
        unencodable = self.lone_surrogate_pin * 6
        new_key = "3132333435363738393031323334353637383931"
        self.authenticate_selfservice_user()
        self.addCleanup(delete_policies, ["user_rights", "pin_length", "autoassign"])

        def owned_by(login: str) -> Callable[[], None]:
            return lambda: init_token({"serial": self.serial, "type": "hotp", "otpkey": self.otpkey, "pin": "oldpin"},
                                      user=User(login, self.realm1))

        def unassigned() -> None:
            init_token({"serial": self.serial, "type": "hotp", "otpkey": self.otpkey, "pin": "oldpin"},
                       tokenrealms=[self.realm1])

        def unassigned_motp() -> None:
            init_token({"serial": self.serial, "type": "motp", "otpkey": self.otpkey, "motppin": "1234"},
                       tokenrealms=[self.realm1])

        def user_rights() -> None:
            owned_by("selfservice")()
            set_policy("user_rights", scope=SCOPE.USER,
                       action=f"enrollHOTP, {PolicyAction.TOKENROLLOVER}, {PolicyAction.ENROLLPIN}")

        def pin_length() -> None:
            unassigned()
            set_policy("pin_length", scope=SCOPE.ADMIN, action=f"{PolicyAction.OTPPINMINLEN}=6, assign")

        rows = {
            "init new admin": (lambda: None, "/token/init", {"serial": self.serial, "type": "hotp", "genkey": 1,
                                                             "pin": unencodable}, self.at),
            "init new user": (lambda: None, "/token/init", {"serial": self.serial, "type": "hotp", "genkey": 1,
                                                            "pin": unencodable}, self.at_user),
            "init rollover admin": (owned_by("cornelius"), "/token/init",
                                    {"serial": self.serial, "type": "hotp", "otpkey": new_key, "pin": unencodable,
                                     "user": "cornelius", "realm": self.realm1}, self.at),
            "init rollover user": (user_rights, "/token/init", {"serial": self.serial, "type": "hotp",
                                                                "otpkey": new_key, "pin": unencodable}, self.at_user),
            # The mOTP token stores the parameter motppin as its user PIN
            "init rollover motp admin": (unassigned_motp, "/token/init",
                                         {"serial": self.serial, "type": "motp", "otpkey": new_key,
                                          "motppin": unencodable, "user": "cornelius", "realm": self.realm1},
                                         self.at),
            "assign": (pin_length, "/token/assign", {"serial": self.serial, "user": "cornelius",
                                                     "realm": self.realm1, "pin": unencodable}, self.at),
            "setpin otppin": (owned_by("cornelius"), "/token/setpin", {"serial": self.serial, "otppin": unencodable},
                              self.at),
            "setpin userpin": (owned_by("cornelius"), "/token/setpin", {"serial": self.serial,
                                                                        "userpin": unencodable}, self.at),
            "setpin sopin": (owned_by("cornelius"), "/token/setpin", {"serial": self.serial, "sopin": unencodable},
                             self.at),
            "setpin userpin before otppin": (owned_by("cornelius"), "/token/setpin",
                                             {"serial": self.serial, "userpin": "1234", "sopin": "5678",
                                              "otppin": unencodable}, self.at),
        }
        for name, (prepare, endpoint, data, auth_token) in rows.items():
            with self.subTest(path=name):
                try:
                    prepare()
                    before = self._token_state(self.serial)
                    res = self._request(endpoint, data, auth_token=auth_token)
                    self.assertEqual(403, res.status_code, res.json)
                    self.assertEqual("Not allowed character in PIN!", res.json["result"]["error"]["message"])
                    self.assertEqual(before, self._token_state(self.serial))
                finally:
                    self._remove_tokens()
                    delete_policies(["user_rights", "pin_length"])

    def test_02_pin_parameters_that_the_endpoint_does_not_use_are_not_checked(self):
        # Each endpoint checks only the PIN parameters that it stores. Another parameter gives the same answer with an
        # unencodable value as with a normal one.
        unencodable = self.lone_surrogate_pin * 6

        def unassigned() -> None:
            init_token({"serial": self.serial, "type": "hotp", "otpkey": self.otpkey}, tokenrealms=[self.realm1])

        def owned() -> None:
            init_token({"serial": self.serial, "type": "hotp", "otpkey": self.otpkey}, user=User("cornelius",
                                                                                                   self.realm1))

        init_data = {"serial": self.serial, "type": "hotp", "otpkey": self.otpkey, "pin": "123456"}
        assign_data = {"serial": self.serial, "user": "cornelius", "realm": self.realm1, "pin": "123456"}
        setpin_data = {"serial": self.serial, "otppin": "123456"}
        rows = {}
        for unused in ("otppin", "userpin", "sopin", "motppin"):
            # motppin is used only for an mOTP token
            rows[f"init {unused}"] = (lambda: None, "/token/init", init_data, unused)
            rows[f"assign {unused}"] = (unassigned, "/token/assign", assign_data, unused)
        for unused in ("pin", "motppin"):
            rows[f"setpin {unused}"] = (owned, "/token/setpin", setpin_data, unused)
        # A new token without a type is a HOTP token
        rows["init motppin without type"] = (lambda: None, "/token/init",
                                             {key: value for key, value in init_data.items() if key != "type"},
                                             "motppin")
        for name, (prepare, endpoint, data, unused) in rows.items():
            with self.subTest(path=name):
                answers = []
                for value in ("abcdef", unencodable):
                    try:
                        prepare()
                        res = self._request(endpoint, {**data, unused: value})
                        answers.append((res.status_code, res.json["result"]["status"], res.json["result"]["value"]))
                    finally:
                        self._remove_tokens()
                self.assertEqual(200, answers[0][0], answers[0])
                self.assertEqual(answers[0], answers[1])

    def test_02a_a_type_that_the_endpoint_does_not_use_is_not_read(self):
        # The PIN check on /token/assign and /token/setpin does not depend on a type, so it does not read a type of the
        # request. A type value of any kind gives the same answer as no type, and the exceptions for the PIN of a
        # passkey and an mOTP token do not apply.
        unencodable = self.lone_surrogate_pin * 6
        type_values = (42, True, {"type": "hotp"}, ["hotp"], "passkey", "motp")

        def owned() -> None:
            init_token({"serial": self.serial, "type": "hotp", "otpkey": self.otpkey}, user=User("cornelius",
                                                                                                   self.realm1))

        for type_value in type_values:
            with self.subTest(endpoint="setpin", type=type_value):
                answers = []
                for request_data in ({"serial": self.serial, "otppin": "123456"},
                                     {"serial": self.serial, "otppin": "123456", "type": type_value}):
                    try:
                        owned()
                        res = self._request("/token/setpin", request_data)
                        answers.append((res.status_code, res.json["result"]["status"], res.json["result"]["value"]))
                    finally:
                        self._remove_tokens()
                self.assertEqual(200, answers[0][0], answers[0])
                self.assertEqual(answers[0], answers[1])

                try:
                    owned()
                    res = self._request("/token/setpin", {"serial": self.serial, "otppin": unencodable,
                                                          "type": type_value})
                    self.assertEqual(403, res.status_code, res.json)
                    self.assertEqual("Not allowed character in PIN!", res.json["result"]["error"]["message"])
                finally:
                    self._remove_tokens()

        # On /token/assign, the token limit of the user also reads the type of the request. So the PIN check is called
        # directly here.
        for type_value in type_values:
            with self.subTest(endpoint="assign", type=type_value):
                self.assertTrue(refuse_unencodable_pins(SimpleNamespace(all_data={"pin": "123456", "type": type_value,
                                                                                  "motppin": unencodable}),
                                                        action="assign"))
                with self.assertRaisesRegex(PolicyError, "Not allowed character in PIN!"):
                    refuse_unencodable_pins(SimpleNamespace(all_data={"pin": unencodable, "type": type_value}),
                                            action="assign")

    def test_02b_a_pin_that_the_token_does_not_get_is_not_checked(self):
        # The policy otp_pin_random replaces the PIN of the request with a random PIN, and the passkey token ignores
        # the PIN at enrollment. Such a request gives the same answer with an unencodable PIN as with a normal one.
        unencodable = self.lone_surrogate_pin * 6
        set_policy("random_pin", scope=SCOPE.ENROLL, action=f"{PolicyAction.OTPPINRANDOM}=8")
        self.addCleanup(delete_policies, ["random_pin"])
        answers = []
        for value in ("abcdef", unencodable):
            try:
                res = self._request("/token/init", {"serial": self.serial, "type": "hotp", "otpkey": self.otpkey,
                                                    "user": "cornelius", "realm": self.realm1, "pin": value})
                answers.append((res.status_code, res.json["result"]["value"]))
                # The token has the random PIN
                self.assertFalse(get_one_token(serial=self.serial).check_pin(value))
            finally:
                self._remove_tokens()
        self.assertEqual([(200, True), (200, True)], answers)

        # The check of the endpoint and the library function leave the PIN of a passkey alone. The enrollment of a
        # passkey needs the relying party.
        set_policy("relying_party", scope=SCOPE.ENROLL,
                   action="webauthn_relying_party_id=example.com, webauthn_relying_party_name=example")
        self.addCleanup(delete_policies, ["relying_party"])
        passkey_answers = []
        for value in ("abcdef", unencodable):
            try:
                res = self._request("/token/init", {"type": "passkey", "pin": value, "user": "cornelius",
                                                    "realm": self.realm1})
                passkey_answers.append((res.status_code, res.json["result"]["status"],
                                        res.json["result"].get("error", {}).get("message")))
            finally:
                self._remove_tokens()
        self.assertEqual([(200, True, None), (200, True, None)], passkey_answers)
        self.assertTrue(refuse_unencodable_pins(SimpleNamespace(all_data={"type": "passkey", "pin": unencodable}),
                                                action="init"))
        token = init_token({"serial": "PASSKEY01", "type": "passkey", "pin": unencodable})
        self.assertEqual("", token.token.pin_hash or "")

    def test_09_rollover_of_an_motp_token_without_type(self):
        # The type of the existing token makes motppin a PIN. The request is refused before the pre event handlers
        # run. A caller without rights on the token gets the error about the rights, so the answer does not tell the
        # type of the token.
        unencodable = self.lone_surrogate_pin * 6
        token = init_token({"serial": self.serial, "type": "motp", "otpkey": self.otpkey, "motppin": "1234"},
                           user=User("cornelius", self.realm1))
        token.set_description("old")
        token.save()
        event_id = set_event("pre_set_description", ["token_init"], "Token", "set description", conditions={},
                             options={"description": "changed"}, position="pre")
        self.addCleanup(delete_event, event_id)
        rollover = {"serial": self.serial, "otpkey": "3132333435363738393031323334353637383931"}

        res = self._request("/token/init", {**rollover, "motppin": unencodable})
        self.assertEqual(403, res.status_code, res.json)
        self.assertEqual("Not allowed character in PIN!", res.json["result"]["error"]["message"])
        token = get_one_token(serial=self.serial)
        self.assertEqual("old", token.token.description)
        self.assertEqual(User("cornelius", self.realm1), token.user)

        self.authenticate_selfservice_user()
        answers = []
        for motppin in ("1234", unencodable):
            res = self._request("/token/init", {**rollover, "motppin": motppin}, auth_token=self.at_user)
            answers.append((res.status_code, res.json["result"]["error"]["message"]))
        self.assertEqual(403, answers[0][0], answers[0])
        self.assertEqual(answers[0], answers[1])
        self.assertEqual("old", get_one_token(serial=self.serial).token.description)

    def test_08_autoassignment_with_a_pin_that_utf8_can_not_encode(self):
        # The answer is the one for a wrong OTP value, and the OTP value stays valid: the counter does not move
        init_token({"serial": self.serial, "type": "hotp", "otpkey": self.otpkey}, tokenrealms=[self.realm1])
        set_policy("autoassign", scope=SCOPE.ENROLL, action=f"{PolicyAction.AUTOASSIGN}=any_pin")
        self.addCleanup(delete_policy, "autoassign")

        def summary(password: str) -> tuple:
            res = self._validate_check({"user": "usernotoken", "realm": self.realm1, "pass": password})
            result = res.json["result"]
            return (res.status_code, result["status"], result.get("value"), (res.json.get("detail") or {}).get(
                "message"), (result.get("error") or {}).get("message"))

        unencodable_answer = summary(self.lone_surrogate_pin * 4 + self.valid_otp_values[0])
        self.assertEqual(0, get_one_token(serial=self.serial).token.count)
        self.assertEqual(summary("1234" + "000000"), unencodable_answer)
        self.assertIsNone(get_one_token(serial=self.serial).user)
        # The same OTP value with a PIN that can be stored assigns the token
        self.assertTrue(summary("1234" + self.valid_otp_values[0])[2])
        self.assertEqual(User("usernotoken", self.realm1), get_one_token(serial=self.serial).user)

    def test_03_init_refuses_an_unknown_token_type(self):
        res = self._request("/token/init", {"serial": self.serial, "type": "nosuchtype", "genkey": 1})
        self.assertEqual(400, res.status_code, res.json)
        self.assertEqual("ERR905: Unknown token type: nosuchtype", res.json["result"]["error"]["message"])
        self.assertFalse(token_exist(self.serial))

    def test_04_change_pin_every_that_is_not_a_number_of_days(self):
        # The PIN is set and the request completes. There is no date for the next change.
        self.authenticate_selfservice_user()
        set_policy("change_pin", scope=SCOPE.ENROLL, action=f"{PolicyAction.CHANGE_PIN_EVERY}=3m")
        self.addCleanup(delete_policy, "change_pin")

        res = self._request("/token/init", {"serial": self.serial, "type": "spass", "pin": "123456"},
                            auth_token=self.at_user)
        self.assertEqual(200, res.status_code, res.json)
        token = get_one_token(serial=self.serial)
        self.assertTrue(token.check_pin("123456"))
        self.assertIsNone(token.get_tokeninfo("next_pin_change"))

        res = self._request(f"/token/setpin/{self.serial}", {"otppin": "654321"}, auth_token=self.at_user)
        self.assertEqual(200, res.status_code, res.json)
        token = get_one_token(serial=self.serial)
        self.assertTrue(token.check_pin("654321"))
        self.assertIsNone(token.get_tokeninfo("next_pin_change"))

    def _validate_check(self, data: dict) -> Response:
        with self.app.test_request_context("/validate/check", method="POST", json=data):
            return self.app.full_dispatch_request()

    def _change_pin_via_validate(self, new_pin: str) -> Response:
        res = self._validate_check({"serial": self.serial, "pass": "123456"})
        self.assertEqual("Please enter a new PIN", res.json["detail"]["message"], res.json)
        transaction_id = res.json["detail"]["transaction_id"]
        res = self._validate_check({"serial": self.serial, "pass": new_pin, "transaction_id": transaction_id})
        self.assertEqual("Please enter the new PIN again", res.json["detail"]["message"], res.json)
        transaction_id = res.json["detail"]["transaction_id"]
        return self._validate_check({"serial": self.serial, "pass": new_pin, "transaction_id": transaction_id})

    def test_05_setting_a_pin_never_keeps_an_old_change_date(self):
        # After the user sets a PIN with setpin, setrandompin, an init rollover or the change via validate, the next
        # change date is the one of the new interval. If change_pin_every is not a number of days, there is none.
        # None of these paths keeps an old due date.
        self.authenticate_selfservice_user()
        set_policy("user_rights", scope=SCOPE.USER,
                   action=f"enrollSPASS, {PolicyAction.TOKENROLLOVER}, {PolicyAction.ENROLLPIN}, "
                          f"{PolicyAction.SETPIN}, {PolicyAction.SETRANDOMPIN}, {PolicyAction.OTPPINSETRANDOM}=8")
        set_policy("via_validate", scope=SCOPE.AUTH, action=PolicyAction.CHANGE_PIN_VIA_VALIDATE)
        self.addCleanup(delete_policies, ["user_rights", "via_validate", "change_pin"])
        paths = {
            "setpin": lambda: self._request(f"/token/setpin/{self.serial}", {"otppin": "654321"},
                                            auth_token=self.at_user),
            "setrandompin": lambda: self._request(f"/token/setrandompin/{self.serial}", {},
                                                  auth_token=self.at_user),
            "init rollover": lambda: self._request("/token/init", {"serial": self.serial, "type": "spass",
                                                                   "pin": "654321"}, auth_token=self.at_user),
            "change via validate": lambda: self._change_pin_via_validate("654321"),
        }
        for interval, expected_days in (("3m", None), ("2d", 2)):
            set_policy("change_pin", scope=SCOPE.ENROLL, action=f"{PolicyAction.CHANGE_PIN_EVERY}={interval}")
            for path, send in paths.items():
                with self.subTest(interval=interval, path=path):
                    token = init_token({"serial": self.serial, "type": "spass", "pin": "123456"},
                                       user=User("selfservice", self.realm1))
                    token.set_next_pin_change(diff="-1d")
                    old_date = token.get_tokeninfo("next_pin_change")
                    # The stored date has minutes, and the request runs between these two points in time
                    before = datetime.datetime.now(tzlocal()).replace(second=0, microsecond=0)
                    res = send()
                    after = datetime.datetime.now(tzlocal())
                    self.assertEqual(200, res.status_code, res.json)
                    self.assertTrue(res.json["result"]["status"], res.json)
                    next_change = get_one_token(serial=self.serial).get_tokeninfo("next_pin_change")
                    if expected_days is None:
                        self.assertIsNone(next_change, path)
                    else:
                        self.assertNotEqual(old_date, next_change)
                        interval = datetime.timedelta(days=expected_days)
                        self.assertTrue(before + interval <= datetime.datetime.strptime(next_change, DATE_FORMAT)
                                        <= after + interval, next_change)
                    remove_token(self.serial)

    def test_07_load_a_broken_import_file(self):
        # The error answers HTTP 400. Neither the answer nor the audit entry repeats the key of the file.
        key = "3132333435363738393031323334353637383930"
        for import_type, content, message in (
                ("oathcsv", f"tok1, {key}, totp, 6, x{key}\n",
                 "ERR304: Line 1 contains a value that is not valid."),
                ("oathcsv", f"tok1, {key}, hotp, x{key}\n", "ERR304: Line 1 contains a value that is not valid."),
                # A line without a serial has the key in the first column
                ("oathcsv", f"{key}, hotp, 6\n", "ERR304: Unknown token type in line 1."),
                ("yubikeycsv", f"Yubico OTP,12/11/2013 11:10,1,{key},ab86c04de6a3,{key},,,0,0,0,0\n",
                 "ERR304: The public ID in line 1 is not modhex.")):
            with self.subTest(content=content):
                with self.app.test_request_context("/token/load/import.csv", method="POST",
                                                   data={"type": import_type,
                                                         "file": (BytesIO(content.encode()), "import.csv")},
                                                   headers={"Authorization": self.at}):
                    res = self.app.full_dispatch_request()
                self.assertEqual(400, res.status_code, res.json)
                self.assertEqual(message, res.json["result"]["error"]["message"])
                entry = self.find_most_recent_audit_entry(action="*/token/load/*")
                self.assertEqual(0, entry["success"], entry)
                self.assertNotIn(key, entry["info"])
                self.assertFalse(token_exist("tok1"))

    def test_07b_load_files_whose_good_tokens_import(self):
        # A password token takes its OTP length from the password, so the fourth column of its line is not read. A
        # PSKC Key with a counter that is not a number is not imported, the other Keys are. The TOTP time step and
        # the time drift are not checked.
        key = "3132333435363738393031323334353637383930"
        for import_type, content, imported, not_imported in (
                ("oathcsv", f"OK1, {key}, hotp, 6\nPW1, mypassword, pw, \n", ["OK1", "PW1"], 0),
                ("pskc", PSKC_GOOD_BAD_AND_TOTP_KEYS, ["GOOD1", "TOTP1"], 1),
                # The later Key with the same serial is imported, so the serial is not reported as not imported
                ("pskc", PSKC_DUPLICATE_SERIAL, ["DUP1"], 0)):
            with self.subTest(import_type=import_type, imported=imported):
                with self.app.test_request_context("/token/load/import.txt", method="POST",
                                                   data={"type": import_type,
                                                         "file": (BytesIO(content.encode()), "import.txt")},
                                                   headers={"Authorization": self.at}):
                    res = self.app.full_dispatch_request()
                self.assertEqual(200, res.status_code, res.json)
                self.assertEqual({"n_imported": len(imported), "n_not_imported": not_imported},
                                 res.json["result"]["value"])
                self.assertEqual(imported, sorted(token.get_serial() for token in get_tokens()))
                self._remove_tokens()

    def test_06_change_pin_on_first_use_replaces_an_old_change_date(self):
        set_policy("first_use", scope=SCOPE.ENROLL, action=PolicyAction.CHANGE_PIN_FIRST_USE)
        self.addCleanup(delete_policy, "first_use")
        token = init_token({"serial": self.serial, "type": "spass", "pin": "123456"},
                           user=User("cornelius", self.realm1))
        token.set_next_pin_change(diff="30d")
        res = self._request(f"/token/setpin/{self.serial}", {"otppin": "654321"})
        self.assertEqual(200, res.status_code, res.json)
        next_change = datetime.datetime.strptime(get_one_token(serial=self.serial).get_tokeninfo("next_pin_change"),
                                                 DATE_FORMAT)
        self.assertLessEqual(next_change, datetime.datetime.now(tzlocal()))


class RealmTokenLimitEnrollmentStepTestCase(MyApiTestCase):
    """The realm token limit does not count the token that the second step of an enrollment names"""

    key = "3132333435363738393031323334353637383930"
    # The first HOTP value of the RFC 4226 test key
    first_otp = "755224"

    def setUp(self) -> None:
        self.setUp_user_realms()
        set_policy("verify_hotp", scope=SCOPE.ENROLL, action=f"{PolicyAction.VERIFY_ENROLLMENT}=hotp")
        self.addCleanup(delete_policy, "verify_hotp")
        set_policy("realm_limit", scope=SCOPE.ENROLL, action=f"{PolicyAction.MAXTOKENREALM}=2", realm=self.realm1)
        self.addCleanup(delete_policy, "realm_limit")
        for serial in ("LIMIT_EXISTING", "LIMIT_NEW", "LIMIT_THIRD"):
            self.addCleanup(lambda token_serial=serial: token_exist(token_serial) and remove_token(token_serial))
        init_token({"type": "hotp", "serial": "LIMIT_EXISTING", "otpkey": self.key},
                   user=User("cornelius", self.realm1))

    def _init(self, data: dict) -> Response:
        data.update({"user": "cornelius", "realm": self.realm1})
        with self.app.test_request_context("/token/init", method="POST", data=data,
                                           headers={"Authorization": self.at}):
            return self.app.full_dispatch_request()

    def test_01_verification_completes_at_the_limit(self):
        res = self._init({"type": "hotp", "serial": "LIMIT_NEW", "otpkey": self.key})
        self.assertEqual(200, res.status_code, res.json)
        self.assertEqual(RolloutState.VERIFY_PENDING, res.json["detail"]["rollout_state"])

        # The new token fills the realm up to the limit, and its verification completes the enrollment
        res = self._init({"type": "hotp", "serial": "LIMIT_NEW", "verify": self.first_otp})
        self.assertEqual(200, res.status_code, res.json)
        self.assertEqual(RolloutState.ENROLLED, get_one_token(serial="LIMIT_NEW").token.rollout_state)

        # A third token still exceeds the limit
        res = self._init({"type": "hotp", "serial": "LIMIT_THIRD", "otpkey": self.key})
        self.assertEqual(403, res.status_code, res.json)
        self.assertEqual("The number of tokens in this realm is limited!", res.json["result"]["error"]["message"])


class TokenActionForUserWithoutSerialTestCase(MyApiTestCase):
    """
    disable, enable, reset, set and revoke with a user and without a serial act on the one token of the user that
    the caller may act on
    """

    def setUp(self) -> None:
        self.setUp_user_realms()
        for serial in ("ACTION_ONE", "ACTION_TWO"):
            self.addCleanup(lambda token_serial=serial: token_exist(token_serial) and remove_token(token_serial))
        init_token({"type": "hotp", "serial": "ACTION_ONE", "genkey": 1}, user=User("cornelius", self.realm1))

    def _post(self, endpoint: str, data: dict | None = None) -> Response:
        with self.app.test_request_context(f"/token/{endpoint}", method="POST",
                                           data={"user": "cornelius", "realm": self.realm1, **(data or {})},
                                           headers={"Authorization": self.at}):
            return self.app.full_dispatch_request()

    def test_01_one_token(self) -> None:
        token = get_one_token(serial="ACTION_ONE")
        token.token.failcount = 3
        token.token.save()
        # revoke comes last, because a revoked token can not be changed anymore
        for endpoint, data, token_state in (
                ("disable", {}, lambda token: not token.token.active),
                ("enable", {}, lambda token: token.token.active),
                ("reset", {}, lambda token: token.token.failcount == 0),
                ("set", {"description": "set for the user"},
                 lambda token: token.token.description == "set for the user"),
                ("revoke", {}, lambda token: token.is_revoked())):
            with self.subTest(endpoint=endpoint):
                res = self._post(endpoint, data)
                self.assertEqual(200, res.status_code, res.json)
                self.assertTrue(token_state(get_one_token(serial="ACTION_ONE")), endpoint)

    def test_02_more_than_one_token_asks_for_the_serial(self) -> None:
        # The second token is a remote token, so that the request for remote.user names a token that takes it
        init_token({"type": "remote", "serial": "ACTION_TWO", "remote.server": "https://remote.example.com",
                    "remote.user": "unchanged"}, user=User("cornelius", self.realm1))
        # A fail counter above 0 shows a reset
        for serial in ("ACTION_ONE", "ACTION_TWO"):
            token = get_one_token(serial=serial)
            token.token.failcount = 3
            token.token.save()
        written_field_values = {"description": "changed", "count_window": "20", "sync_window": "2000",
                                "hashlib": "sha256", "max_failcount": "20", "count_auth_max": "20",
                                "count_auth_success_max": "20", "validity_period_start": "2030-01-01T10:00+0200",
                                "validity_period_end": "2031-01-01T10:00+0200"}
        # Every field that POST /token/set writes is in the table
        self.assertEqual(WRITTEN_SET_FIELDS, set(written_field_values))
        set_rows = [("set", {field: value}) for field, value in sorted(written_field_values.items())]
        tokens_before = {serial: get_one_token(serial=serial).get_as_dict() for serial in ("ACTION_ONE", "ACTION_TWO")}
        for endpoint, data in (("disable", {}), ("enable", {}), ("reset", {}), *set_rows,
                               ("set", {"remote.user": "changed"}), ("revoke", {})):
            with self.subTest(endpoint=endpoint, data=data):
                res = self._post(endpoint, data)
                self.assertEqual(400, res.status_code, res.json)
                self.assertIn("Give the serial of the token", res.json["result"]["error"]["message"])
                # No token was changed. The check after each request also finds a change that a later request undoes.
                for serial, token_before in tokens_before.items():
                    self.assertEqual(token_before, get_one_token(serial=serial).get_as_dict(), serial)

    def test_03_policy_condition_leaves_one_token(self) -> None:
        # The user has two tokens, but the admin policy allows the action only for the HOTP token
        init_token({"type": "totp", "serial": "ACTION_TWO", "genkey": 1}, user=User("cornelius", self.realm1))
        set_policy("disable_hotp", scope=SCOPE.ADMIN, action=PolicyAction.DISABLE,
                   conditions=[(ConditionSection.TOKEN, "tokentype", PrimaryComparators.EQUALS, "hotp", True)])
        self.addCleanup(delete_policy, "disable_hotp")
        res = self._post("disable")
        self.assertEqual(200, res.status_code, res.json)
        self.assertFalse(get_one_token(serial="ACTION_ONE").token.active)
        self.assertTrue(get_one_token(serial="ACTION_TWO").token.active)

    def test_04_set_without_a_field_changes_nothing(self) -> None:
        # A set request without a field changes no token, also for a user with more than one token
        for token_count in (1, 2):
            with self.subTest(tokens=token_count):
                if token_count == 2:
                    init_token({"type": "hotp", "serial": "ACTION_TWO", "genkey": 1},
                               user=User("cornelius", self.realm1))
                res = self._post("set")
                self.assertEqual(200, res.status_code, res.json)
                self.assertEqual(0, res.json["result"]["value"], res.json)


class TokenListSerialListConditionTestCase(MyApiTestCase):
    """A list of serials gives a token condition no single token, so the missing-data handling decides"""

    def setUp(self) -> None:
        self.setUp_user_realms()
        for serial in ("LISTA", "LISTB"):
            init_token({"type": "hotp", "serial": serial, "genkey": 1})
            self.addCleanup(remove_token, serial)

    def _list(self, serial: str) -> Response:
        with self.app.test_request_context("/token/", method="GET", query_string={"serial": serial},
                                           headers={"Authorization": self.at}):
            return self.app.full_dispatch_request()

    def test_01_serial_list(self):
        self.addCleanup(delete_policy, "tokenlist_condition")
        for handle_missing_data, expected_status, expected_count in (("condition_is_true", 200, 2),
                                                                     ("raise_error", 403, None)):
            with self.subTest(handle_missing_data=handle_missing_data):
                set_policy("tokenlist_condition", scope=SCOPE.ADMIN, action=PolicyAction.TOKENLIST,
                           conditions=[(ConditionSection.TOKEN, "tokentype", PrimaryComparators.EQUALS, "hotp",
                                        True, handle_missing_data)])
                # One serial gives the condition its token
                res = self._list("LISTA")
                self.assertEqual(200, res.status_code, res.json)
                self.assertEqual(1, res.json["result"]["value"]["count"])

                res = self._list("LISTA,LISTB")
                self.assertEqual(expected_status, res.status_code, res.json)
                if expected_count is not None:
                    self.assertEqual(expected_count, res.json["result"]["value"]["count"])
                else:
                    # The error of the missing-data handling, not "More than one matching token was found."
                    self.assertEqual(303, res.json["result"]["error"]["code"], res.json)
