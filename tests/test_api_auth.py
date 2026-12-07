""" Test for the '/auth' API-endpoint """
import datetime
import json
import logging

from unittest import mock
from dateutil.tz import tzlocal
from sqlalchemy.exc import OperationalError
from testfixtures import log_capture, LogCapture

from privacyidea.api.lib.utils import verify_auth_token
from privacyidea.config import TestingConfig, ConfigKey
from privacyidea.lib.auth import create_db_admin
from privacyidea.lib.challenge import get_challenges, delete_challenges
from privacyidea.lib.autoresync import LOG_AUTORESYNC_KEY
from privacyidea.lib.config import set_privacyidea_config, delete_privacyidea_config, SYSCONF, SharedConfigClass
from privacyidea.api.lib.utils import GENERIC_AUTH_FAILURE
from privacyidea.lib.error import ResourceNotFoundError, Error, ResolverError
from privacyidea.lib.resolvers.UserIdResolver import USER_LOOKUP_FAILED
from privacyidea.lib.event import set_event, delete_event
from privacyidea.lib.eventhandler.base import CONDITION
from privacyidea.lib.policies.actions import PolicyAction
from privacyidea.lib.policies.conditions import ConditionHandleMissingData, ConditionSection
from privacyidea.lib.policy import (set_policy, SCOPE, REMOTE_USER, delete_policy, delete_policies,
                                    delete_all_policies)
from privacyidea.lib.realm import (set_realm, set_default_realm, delete_realm,
                                   get_default_realm)
from privacyidea.lib.resolver import save_resolver, delete_resolver
from privacyidea.lib.token import get_tokens, remove_token, init_token, get_one_token
from privacyidea.lib.tokenclass import FAILCOUNTER_EXCEEDED, DATE_FORMAT, FAILCOUNTER_CLEAR_TIMEOUT, AUTH_DATE_FORMAT
from privacyidea.lib.tokenrolloutstate import RolloutState
from privacyidea.lib.tokens.emailtoken import EMAILACTION
from privacyidea.lib.user import User
from privacyidea.lib.utils import to_unicode, AUTH_RESPONSE
from privacyidea.lib.utils.compare import PrimaryComparators
from privacyidea.models import Audit, Realm, NodeName, db
from . import ldap3mock, smtpmock
from .base import MyApiTestCase, OverrideConfigTestCase, PWFILE as PASSWORDS_FILE, PWFILE2 as PASSWD_FILE

PWFILE = "tests/testdata/passwd-duplicate-name"


class AuthApiTestCase(MyApiTestCase):
    def test_01_auth_with_split(self):
        # By default, splitAtSign should be true
        set_privacyidea_config(SYSCONF.SPLITATSIGN, True)
        self.setUp_user_realms()
        with self.app.test_request_context('/auth',
                                           method='POST',
                                           data={"username": "cornelius",
                                                 "password": "test"}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            self.assertTrue(result.get("status"), result)
            self.assertIn('token', result.get("value"), result)
            self.assertEqual('realm1', result['value']['realm'], result)
        aentry = self.find_most_recent_audit_entry(action='POST /auth')
        self.assertEqual(aentry['action'], 'POST /auth', aentry)
        self.assertEqual(aentry['success'], 1, aentry)

        # test failed auth
        with self.app.test_request_context('/auth',
                                           method='POST',
                                           data={"username": "cornelius",
                                                 "password": "false"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(401, res.status_code, res)
            result = res.json.get("result")
            self.assertFalse(result.get("status"), result)
            self.assertEqual(4031, result['error']['code'], result)
            self.assertEqual('Authentication failed.',
                             result['error']['message'], result)
        aentry = self.find_most_recent_audit_entry(action='POST /auth')
        self.assertEqual(aentry['action'], 'POST /auth', aentry)
        self.assertEqual(aentry['success'], 0, aentry)

        # test with realm added to user
        with self.app.test_request_context('/auth',
                                           method='POST',
                                           data={"username": "cornelius@realm1",
                                                 "password": "test"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res)
            result = res.json.get("result")
            self.assertTrue(result.get("status"), result)
            self.assertIn('token', result.get("value"), result)
            self.assertEqual('realm1', result['value']['realm'], result)

        # test with realm added to user and unknown realm param
        with self.app.test_request_context('/auth',
                                           method='POST',
                                           data={"username": "cornelius@realm1",
                                                 "realm": "unknown",
                                                 "password": "test"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(401, res.status_code, res)
            result = res.json.get("result")
            self.assertFalse(result.get("status"), result)
            self.assertEqual(4031, result['error']['code'], result)
            self.assertEqual('Authentication failure. Unknown realm: unknown.',
                             result['error']['message'], result)

        # test with realm parameter
        with self.app.test_request_context('/auth',
                                           method='POST',
                                           data={"username": "cornelius",
                                                 "realm": "realm1",
                                                 "password": "test"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res)
            result = res.json.get("result")
            self.assertTrue(result.get("status"), result)
            self.assertIn('token', result.get("value"), result)
            self.assertEqual('realm1', result['value']['realm'], result)

        # test with broken realm parameter
        with self.app.test_request_context('/auth',
                                           method='POST',
                                           data={"username": "cornelius",
                                                 "realm": "unknown",
                                                 "password": "test"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(401, res.status_code, res)
            result = res.json.get("result")
            self.assertFalse(result.get("status"), result)
            self.assertEqual(4031, result['error']['code'], result)
            self.assertEqual('Authentication failure. Unknown realm: unknown.',
                             result['error']['message'], result)

        # test with empty realm parameter
        with self.app.test_request_context('/auth',
                                           method='POST',
                                           data={"username": "cornelius",
                                                 "realm": "",
                                                 "password": "test"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res)
            result = res.json.get("result")
            self.assertTrue(result.get("status"), result)
            self.assertIn('token', result.get("value"), result)
            # realm1 should be the default realm
            self.assertEqual('realm1', result['value']['realm'], result)

        # TODO: Add test with empty realm parameter and user@realm not in default realm

        # test with realm parameter and wrong realm added to user
        with mock.patch("logging.Logger.error") as mock_log:
            with self.app.test_request_context('/auth',
                                               method='POST',
                                               data={"username": "cornelius@unknown",
                                                     "realm": "realm1",
                                                     "password": "test"}):
                res = self.app.full_dispatch_request()
                self.assertEqual(401, res.status_code, res)
                result = res.json.get("result")
                self.assertFalse(result.get("status"), result)
            expected = "The user User(login='cornelius@unknown', " \
                       "realm='realm1', resolver='') exists in NO resolver."
            mock_log.assert_called_once_with(expected)

        # test with wrong realm parameter and wrong realm added to user
        with self.app.test_request_context('/auth',
                                           method='POST',
                                           data={"username": "cornelius@unknown",
                                                 "realm": "anotherunknown",
                                                 "password": "test"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(401, res.status_code, res)
            result = res.json.get("result")
            self.assertFalse(result.get("status"), result)
            self.assertEqual(4031, result['error']['code'], result)
            self.assertEqual('Authentication failure. Unknown realm: anotherunknown.',
                             result['error']['message'], result)

        # Now we take it up one notch and add another resolver
        self.setUp_user_realm3()
        # The selfservice user does not exist in realm3
        with self.app.test_request_context('/auth',
                                           method='POST',
                                           data={"username": "selfservice@realm3",
                                                 "realm": "realm1",
                                                 "password": "test"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res)
            result = res.json.get("result")
            self.assertTrue(result.get("status"), result)
            self.assertIn('token', result.get("value"), result)
            self.assertEqual('realm1', result['value']['realm'], result)

        # and the other way round
        with mock.patch("logging.Logger.error") as mock_log:
            with self.app.test_request_context('/auth',
                                               method='POST',
                                               data={"username": "selfservice@realm1",
                                                     "realm": "realm3",
                                                     "password": "test"}):
                res = self.app.full_dispatch_request()
                self.assertEqual(401, res.status_code, res)
                result = res.json.get("result")
                self.assertFalse(result.get("status"), result)
                self.assertEqual(4031, result['error']['code'], result)
                self.assertEqual('Authentication failed.',
                                 result['error']['message'], result)
            # the realm will be split from the login name
            expected = "The user User(login='selfservice', " \
                       "realm='realm3', resolver='') exists in NO resolver."
            mock_log.assert_called_once_with(expected)

    # And now we do all of the above without the splitAtSign setting
    def test_02_auth_without_split(self):
        set_privacyidea_config(SYSCONF.SPLITATSIGN, False)
        self.setUp_user_realms()
        with self.app.test_request_context('/auth',
                                           method='POST',
                                           data={"username": "cornelius",
                                                 "password": "test"}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            self.assertTrue(result.get("status"), result)
            self.assertIn('token', result.get("value"), result)
            self.assertEqual('realm1', result['value']['realm'], result)

        # test failed auth wrong password
        with self.app.test_request_context('/auth',
                                           method='POST',
                                           data={"username": "cornelius",
                                                 "password": "false"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(401, res.status_code, res)
            result = res.json.get("result")
            self.assertFalse(result.get("status"), result)
            self.assertEqual(4031, result['error']['code'], result)
            self.assertEqual('Authentication failed.',
                             result['error']['message'], result)

        # test failed auth no password
        with self.app.test_request_context('/auth',
                                           method='POST',
                                           data={"username": "cornelius"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(401, res.status_code, res)
            result = res.json.get("result")
            self.assertFalse(result.get("status"), result)
            self.assertEqual(4031, result['error']['code'], result)
            self.assertEqual('Authentication failed.',
                             result['error']['message'], result)

        # test with realm added to user. This fails since we do not split
        with mock.patch("logging.Logger.error") as mock_log:
            with self.app.test_request_context('/auth',
                                               method='POST',
                                               data={"username": "cornelius@realm1",
                                                     "password": "test"}):
                res = self.app.full_dispatch_request()
                self.assertEqual(401, res.status_code, res)
                result = res.json.get("result")
                self.assertFalse(result.get("status"), result)
                self.assertEqual(4031, result['error']['code'], result)
                self.assertEqual('Authentication failed.',
                                 result['error']['message'], result)
            expected = "The user User(login='cornelius@realm1', " \
                       "realm='realm1', resolver='') exists in NO resolver."
            mock_log.assert_called_once_with(expected)

        # test with realm added to user and unknown realm param
        with self.app.test_request_context('/auth',
                                           method='POST',
                                           data={"username": "cornelius@realm1",
                                                 "realm": "unknown",
                                                 "password": "test"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(401, res.status_code, res)
            result = res.json.get("result")
            self.assertFalse(result.get("status"), result)
            self.assertEqual(4031, result['error']['code'], result)
            self.assertEqual('Authentication failure. Unknown realm: unknown.',
                             result['error']['message'], result)

        # test with realm parameter
        with self.app.test_request_context('/auth',
                                           method='POST',
                                           data={"username": "cornelius",
                                                 "realm": "realm1",
                                                 "password": "test"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res)
            result = res.json.get("result")
            self.assertTrue(result.get("status"), result)
            self.assertIn('token', result.get("value"), result)
            self.assertEqual('realm1', result['value']['realm'], result)

        # test with broken realm parameter
        with self.app.test_request_context('/auth',
                                           method='POST',
                                           data={"username": "cornelius",
                                                 "realm": "unknown",
                                                 "password": "test"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(401, res.status_code, res)
            result = res.json.get("result")
            self.assertFalse(result.get("status"), result)
            self.assertEqual(4031, result['error']['code'], result)
            self.assertEqual('Authentication failure. Unknown realm: unknown.',
                             result['error']['message'], result)

        # test with empty realm parameter
        with self.app.test_request_context('/auth',
                                           method='POST',
                                           data={"username": "cornelius",
                                                 "realm": "",
                                                 "password": "test"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res)
            result = res.json.get("result")
            self.assertTrue(result.get("status"), result)
            self.assertIn('token', result.get("value"), result)
            # realm1 should be the default realm
            self.assertEqual('realm1', result['value']['realm'], result)

        # test with realm parameter and wrong realm added to user
        with mock.patch("logging.Logger.error") as mock_log:
            with self.app.test_request_context('/auth',
                                               method='POST',
                                               data={"username": "cornelius@unknown",
                                                     "realm": "realm1",
                                                     "password": "test"}):
                res = self.app.full_dispatch_request()
                self.assertEqual(401, res.status_code, res)
                result = res.json.get("result")
                self.assertFalse(result.get("status"), result)
            expected = "The user User(login='cornelius@unknown', " \
                       "realm='realm1', resolver='') exists in NO resolver."
            mock_log.assert_called_once_with(expected)

        # test with wrong realm parameter and wrong realm added to user
        with self.app.test_request_context('/auth',
                                           method='POST',
                                           data={"username": "cornelius@unknown",
                                                 "realm": "anotherunknown",
                                                 "password": "test"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(401, res.status_code, res)
            result = res.json.get("result")
            self.assertFalse(result.get("status"), result)
            self.assertEqual(4031, result['error']['code'], result)
            self.assertEqual('Authentication failure. Unknown realm: anotherunknown.',
                             result['error']['message'], result)

        # Now we take it up one notch and add another resolver
        self.setUp_user_realm3()
        # The selfservice user does not exist in realm3
        with mock.patch("logging.Logger.error") as mock_log:
            with self.app.test_request_context('/auth',
                                               method='POST',
                                               data={"username": "selfservice@realm3",
                                                     "realm": "realm1",
                                                     "password": "test"}):
                res = self.app.full_dispatch_request()
                self.assertEqual(401, res.status_code, res)
                result = res.json.get("result")
                self.assertFalse(result.get("status"), result)
                self.assertEqual(4031, result['error']['code'], result)
            expected = "The user User(login='selfservice@realm3', " \
                       "realm='realm1', resolver='') exists in NO resolver."
            mock_log.assert_called_once_with(expected)

        # and the other way round
        with mock.patch("logging.Logger.error") as mock_log:
            with self.app.test_request_context('/auth',
                                               method='POST',
                                               data={"username": "selfservice@realm1",
                                                     "realm": "realm3",
                                                     "password": "test"}):
                res = self.app.full_dispatch_request()
                self.assertEqual(401, res.status_code, res)
                result = res.json.get("result")
                self.assertFalse(result.get("status"), result)
                self.assertEqual(4031, result['error']['code'], result)
                self.assertEqual('Authentication failed.',
                                 result['error']['message'], result)
            # the realm will be split from the login name
            expected = "The user User(login='selfservice@realm1', " \
                       "realm='realm3', resolver='') exists in NO resolver."
            mock_log.assert_called_once_with(expected)

        set_privacyidea_config(SYSCONF.SPLITATSIGN, True)

    def test_03a_rights_without_policies_have_no_restrictive_actions(self):
        # Without policies the rights hold the bool actions, but not the restrictive ones and no action with a value
        self.setUp_user_realms()
        delete_all_policies()
        not_rights = ("hotp_force_server_generate", "totp_force_server_generate", "motp_force_server_generate",
                      "daypassword_force_server_generate", "applspec_force_server_generate", "otp_pin_set_random",
                      "set_custom_user_attributes", "delete_custom_user_attributes", "sms_gateways", "hotp_hashlib",
                      "hotp_otplen", "totp_hashlib", "totp_otplen", "totp_timestep", "hide_tokeninfo")
        for data, expected_role in (({"username": "testadmin", "password": "testpw"}, "admin"),
                                    ({"username": "cornelius", "password": "test"}, "user")):
            with self.app.test_request_context('/auth', method='POST', data=data):
                res = self.app.full_dispatch_request()
                self.assertEqual(200, res.status_code, res)
                value = res.json["result"]["value"]
                self.assertEqual(expected_role, value["role"], value)
                rights = value["rights"]
                self.assertIn("enrollHOTP", rights)
                for action in not_rights:
                    self.assertNotIn(action, rights, (expected_role, action))

    def test_03_admin_auth(self):
        set_privacyidea_config(SYSCONF.SPLITATSIGN, True)
        # check that the default admin works
        with self.app.test_request_context('/auth',
                                           method='POST',
                                           data={"username": "testadmin",
                                                 "password": "testpw"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res)
            result = res.json.get("result")
            self.assertTrue(result.get("status"), result)
            self.assertIn('token', result.get("value"), result)
            # role should be 'admin'
            self.assertEqual('admin', result['value']['role'], result)

        # add an admin with an '@' in the login name
        create_db_admin('super@intern', password='testing')
        # as long as the part after the '@' does not resemble an existing realm,
        # this should work with 'spltAtSign' set to True
        with self.app.test_request_context('/auth',
                                           method='POST',
                                           data={"username": "super@intern",
                                                 "password": "testing"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res)
            result = res.json.get("result")
            self.assertTrue(result.get("status"), result)
            self.assertIn('token', result.get("value"), result)
            # role should be 'admin'
            self.assertEqual('admin', result['value']['role'], result)

        # both admin logins should also work with 'splitAtSign' set to False
        set_privacyidea_config(SYSCONF.SPLITATSIGN, False)
        with self.app.test_request_context('/auth',
                                           method='POST',
                                           data={"username": "testadmin",
                                                 "password": "testpw"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res)
            result = res.json.get("result")
            self.assertTrue(result.get("status"), result)
            self.assertIn('token', result.get("value"), result)
            # role should be 'admin'
            self.assertEqual('admin', result['value']['role'], result)

        with self.app.test_request_context('/auth',
                                           method='POST',
                                           data={"username": "super@intern",
                                                 "password": "testing"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res)
            result = res.json.get("result")
            self.assertTrue(result.get("status"), result)
            self.assertIn('token', result.get("value"), result)
            # role should be 'admin'
            self.assertEqual('admin', result['value']['role'], result)

        # reset 'splitAtSign' to default value
        set_privacyidea_config(SYSCONF.SPLITATSIGN, True)

    def test_04_remote_user_auth(self):
        self.setUp_user_realms()
        self.setUp_user_realm2()
        # first check that without a remote_user policy the login fails
        with self.app.test_request_context('/auth',
                                           method='POST',
                                           data={"username": "cornelius"},
                                           environ_base={"REMOTE_USER": "cornelius"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(res.status_code, 401, res)
            result = res.json.get("result")
            self.assertFalse(result.get("status"), result)
            self.assertEqual(result.get("error").get('code'), 4031, result)
            self.assertEqual(result.get("error").get('message'),
                             'Authentication failed.', result)
        aentry = self.find_most_recent_audit_entry(action='POST /auth')
        self.assertEqual(aentry['action'], 'POST /auth', aentry)
        self.assertEqual(aentry['success'], 0, aentry)

        # now check that with a disabled remote_user policy the login fails
        set_policy(name="remote", scope=SCOPE.WEBUI,
                   action=f"{PolicyAction.REMOTE_USER!s}={REMOTE_USER.DISABLE!s}")
        with self.app.test_request_context('/auth',
                                           method='POST',
                                           data={"username": "cornelius"},
                                           environ_base={"REMOTE_USER": "cornelius"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(res.status_code, 401, res)
            result = res.json.get("result")
            self.assertFalse(result.get("status"), result)
            self.assertEqual(result.get("error").get('code'), 4031, result)
            self.assertEqual(result.get("error").get('message'),
                             'Authentication failed.', result)
        aentry = self.find_most_recent_audit_entry(action='POST /auth')
        self.assertEqual(aentry['action'], 'POST /auth', aentry)
        self.assertEqual(aentry['success'], 0, aentry)
        self.assertEqual(aentry['policies'], 'remote', aentry)

        # And now check that with an enabled remote_user policy the login succeeds
        set_policy(name="remote", scope=SCOPE.WEBUI,
                   action=f"{PolicyAction.REMOTE_USER!s}={REMOTE_USER.ACTIVE!s}")
        with self.app.test_request_context('/auth',
                                           method='POST',
                                           data={"username": "cornelius"},
                                           environ_base={"REMOTE_USER": "cornelius"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(res.status_code, 200, res)
            result = res.json.get("result")
            self.assertTrue(result.get("status"), result)
            self.assertEqual(result.get("value").get('role'), 'user', result)
        aentry = self.find_most_recent_audit_entry(action='POST /auth')
        self.assertEqual(aentry['action'], 'POST /auth', aentry)
        self.assertEqual(aentry['success'], 1, aentry)
        self.assertEqual(aentry['policies'], 'remote', aentry)

        # check that a remote user with "@" works as well
        set_policy(name="remote", scope=SCOPE.WEBUI, realm=self.realm1,
                   action=f"{PolicyAction.REMOTE_USER!s}={REMOTE_USER.ACTIVE!s}")
        with self.app.test_request_context('/auth',
                                           method='POST',
                                           data={"username": "cornelius@realm1"},
                                           environ_base={"REMOTE_USER": "cornelius@realm1"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(res.status_code, 200, res)
            result = res.json.get("result")
            self.assertTrue(result.get("status"), result)
            self.assertEqual(result.get("value").get('role'), 'user', result)
        aentry = self.find_most_recent_audit_entry(action='POST /auth')
        self.assertEqual(aentry['action'], 'POST /auth', aentry)
        self.assertEqual(aentry['success'], 1, aentry)
        self.assertEqual(aentry['policies'], 'remote', aentry)

        # check that the policy remote_user=force passes the necessary hidden tag to the
        # login window
        set_policy(name="remote", scope=SCOPE.WEBUI, realm=self.realm1,
                   action=f"{PolicyAction.REMOTE_USER!s}={REMOTE_USER.FORCE!s}")
        with self.app.test_request_context('/',
                                           method='GET',
                                           environ_base={"REMOTE_USER": "cornelius@realm1"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(res.status_code, 200, res)
            # The login page contains the info about force remote_user, which will hide the
            # "login with credentials" button.
            self.assertIn('input type=hidden id=FORCE_REMOTE_USER value="True"', to_unicode(res.data))

        # bind the remote user policy to a different realm
        set_policy(name="remote", scope=SCOPE.WEBUI, realm=self.realm2,
                   action=f"{PolicyAction.REMOTE_USER!s}={REMOTE_USER.ACTIVE!s}")
        with self.app.test_request_context('/auth',
                                           method='POST',
                                           data={"username": "cornelius@realm1"},
                                           environ_base={"REMOTE_USER": "cornelius@realm1"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(res.status_code, 401, res)
            result = res.json.get("result")
            self.assertFalse(result.get("status"), result)
        aentry = self.find_most_recent_audit_entry(action='POST /auth')
        self.assertEqual(aentry['action'], 'POST /auth', aentry)
        self.assertEqual(aentry['success'], 0, aentry)
        self.assert_empty_string(aentry['policies'], aentry)

        # check split@sign is working correctly
        set_policy(name="remote", scope=SCOPE.WEBUI, realm=self.realm1,
                   action=f"{PolicyAction.REMOTE_USER!s}={REMOTE_USER.ACTIVE!s}")
        set_privacyidea_config(SYSCONF.SPLITATSIGN, False)
        with self.app.test_request_context('/auth',
                                           method='POST',
                                           data={"username": "user@test"},
                                           environ_base={"REMOTE_USER": "user@test"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(res.status_code, 200, res)
            result = res.json.get("result")
            self.assertTrue(result.get("status"), result)
            self.assertEqual(result.get("value").get('role'), 'user', result)
        aentry = self.find_most_recent_audit_entry(action='POST /auth')
        self.assertEqual(aentry['action'], 'POST /auth', aentry)
        self.assertEqual(aentry['success'], 1, aentry)
        self.assertEqual(aentry['policies'], 'remote', aentry)

        delete_policy(name='remote')
        set_privacyidea_config(SYSCONF.SPLITATSIGN, True)

    def _enable_remote_user_header(self, proxies: str | list[str]) -> None:
        self.setUp_user_realms()
        set_policy(name="remote", scope=SCOPE.WEBUI,
                   action=f"{PolicyAction.REMOTE_USER!s}={REMOTE_USER.ACTIVE!s}")
        self.app.config[ConfigKey.REMOTE_USER_HEADER] = "X-Forwarded-User"
        self.app.config[ConfigKey.REMOTE_USER_HEADER_PROXIES] = proxies

    def _disable_remote_user_header(self) -> None:
        self.app.config.pop(ConfigKey.REMOTE_USER_HEADER, None)
        self.app.config.pop(ConfigKey.REMOTE_USER_HEADER_PROXIES, None)
        delete_policy(name="remote")
        set_privacyidea_config(SYSCONF.OVERRIDECLIENT, "")

    def test_04a_remote_user_login_via_trusted_proxy_header(self):
        """
        Behind an HTTP reverse proxy (gunicorn, the Docker image), the proxy passes the authenticated user in the
        header from PI_REMOTE_USER_HEADER. The header is only honoured from a peer in PI_REMOTE_USER_HEADER_PROXIES.
        """
        self.setUp_user_realm2()
        self._enable_remote_user_header(["127.0.0.1"])
        try:
            # Login via the header of the trusted proxy succeeds...
            with self.app.test_request_context('/auth',
                                               method='POST',
                                               data={"username": "cornelius"},
                                               environ_base={"REMOTE_ADDR": "127.0.0.1"},
                                               headers={"X-Forwarded-User": "cornelius"}):
                res = self.app.full_dispatch_request()
                self.assertEqual(200, res.status_code, res)
                result = res.json.get("result")
                self.assertTrue(result.get("status"), result)
                self.assertEqual("user", result.get("value").get("role"), result)
                # authtype travels in the JWT: the remote-user login is marked as such.
                verify_result = verify_auth_token(result.get("value").get("token"))
                self.assertEqual("remote_user", verify_result.get("authtype"), verify_result)
            aentry = self.find_most_recent_audit_entry(action='POST /auth')
            self.assertEqual(1, aentry['success'], aentry)
            self.assertEqual('remote', aentry['policies'], aentry)

            # ...while the same header sent by a peer that is not the configured
            # proxy is ignored: the login fails like without any remote user.
            with self.app.test_request_context('/auth',
                                               method='POST',
                                               data={"username": "cornelius"},
                                               environ_base={"REMOTE_ADDR": "203.0.113.9"},
                                               headers={"X-Forwarded-User": "cornelius"}):
                res = self.app.full_dispatch_request()
                self.assertEqual(401, res.status_code, res)
                result = res.json.get("result")
                self.assertFalse(result.get("status"), result)
                self.assertEqual(4031, result.get("error").get('code'), result)
        finally:
            self._disable_remote_user_header()

    def test_04b_remote_user_header_does_not_override_remote_user(self):
        """
        The header never overrides a REMOTE_USER that an upstream web server set.

        The upstream web server (Apache mod_wsgi, nginx with uWSGI) authenticated "cornelius", and the header sent
        along claims the internal admin. The header is ignored, so the login fails. A matching REMOTE_USER still
        logs in while the header is configured.
        """
        self._enable_remote_user_header(["127.0.0.1"])
        try:
            # The header claims the internal admin, but the web server authenticated
            # cornelius. The web server wins: the admin login fails (no password),
            # and the header does not turn it into a remote-user admin login.
            with self.app.test_request_context('/auth',
                                               method='POST',
                                               data={"username": "testadmin"},
                                               environ_base={"REMOTE_ADDR": "127.0.0.1",
                                                             "REMOTE_USER": "cornelius"},
                                               headers={"X-Forwarded-User": "testadmin"}):
                res = self.app.full_dispatch_request()
                self.assertEqual(401, res.status_code, res)
                result = res.json.get("result")
                self.assertFalse(result.get("status"), result)
            aentry = self.find_most_recent_audit_entry(action='POST /auth')
            self.assertEqual(0, aentry['success'], aentry)

            # A REMOTE_USER that matches the requested user still logs in with the
            # header configured: the upstream web server path is unaffected.
            with self.app.test_request_context('/auth',
                                               method='POST',
                                               data={"username": "cornelius"},
                                               environ_base={"REMOTE_ADDR": "127.0.0.1",
                                                             "REMOTE_USER": "cornelius"},
                                               headers={"X-Forwarded-User": "testadmin"}):
                res = self.app.full_dispatch_request()
                self.assertEqual(200, res.status_code, res)
                result = res.json.get("result")
                self.assertTrue(result.get("status"), result)
                self.assertEqual("user", result.get("value").get("role"), result)
        finally:
            self._disable_remote_user_header()

    def test_04c_get_ui_config_with_remote_user(self):
        """GET /config offers the remote login when the header of the trusted proxy carries a user."""
        self._enable_remote_user_header("127.0.0.1")
        try:
            with self.app.test_request_context('/config',
                                               method='GET',
                                               environ_base={"REMOTE_ADDR": "127.0.0.1"},
                                               headers={"X-Forwarded-User": "cornelius"}):
                res = self.app.full_dispatch_request()
                self.assertEqual(200, res.status_code, res)
                result = res.json.get("result")
                self.assertTrue(result.get("status"), result)
                self.assertEqual("cornelius", result.get("value").get("remote_user"), result)
                self.assertFalse(result.get("value").get("force_remote_user"), result)

            # Without the header (and without REMOTE_USER) the WebUI does not offer the login.
            with self.app.test_request_context('/config',
                                               method='GET',
                                               environ_base={"REMOTE_ADDR": "127.0.0.1"}):
                res = self.app.full_dispatch_request()
                self.assertEqual(200, res.status_code, res)
                result = res.json.get("result")
                self.assertEqual("", result.get("value").get("remote_user"), result)
        finally:
            self._disable_remote_user_header()

    def test_04d_override_authorization_client_does_not_trust_the_header(self):
        """
        A host that OverrideAuthorizationClient lists to map client IPs, for example a RADIUS server, cannot log
        in with the header. Only the hosts in PI_REMOTE_USER_HEADER_PROXIES can.
        """
        self._enable_remote_user_header(["127.0.0.1"])
        set_privacyidea_config(SYSCONF.OVERRIDECLIENT, "10.0.0.20 > 192.168.0.0/16, 127.0.0.1")
        try:
            for username in ("testadmin", "cornelius"):
                with self.subTest(username=username):
                    with self.app.test_request_context('/auth',
                                                       method='POST',
                                                       data={"username": username},
                                                       environ_base={"REMOTE_ADDR": "10.0.0.20"},
                                                       headers={"X-Forwarded-User": username}):
                        res = self.app.full_dispatch_request()
                        self.assertEqual(401, res.status_code, res)
                        self.assertFalse(res.json.get("result").get("status"), res.json)
        finally:
            self._disable_remote_user_header()

    def test_04e_remote_user_header_creates_no_config_object(self):
        """
        The header settings come from the app configuration. With a new app context for each request, as in
        production, the blueprints find no config object that the header already created, so they log no warning.
        """
        self._enable_remote_user_header(["127.0.0.1"])
        try:
            with self.app.app_context():
                with self.app.test_request_context('/auth',
                                                   method='POST',
                                                   data={"username": "cornelius"},
                                                   environ_base={"REMOTE_ADDR": "127.0.0.1"},
                                                   headers={"X-Forwarded-User": "cornelius"}):
                    with self.assertNoLogs("privacyidea.lib.config", level="WARNING"):
                        res = self.app.full_dispatch_request()
                    self.assertEqual(200, res.status_code, res)
        finally:
            self._disable_remote_user_header()

    def test_04f_health_probes_answer_with_the_header_while_the_database_is_down(self):
        """The header settings come from the app configuration, so the health probes answer without the database."""
        self._enable_remote_user_header(["127.0.0.1"])
        try:
            database_error = OperationalError("SELECT", {}, Exception("the database is unavailable"))
            with mock.patch.object(SharedConfigClass, "_reload_from_db", side_effect=database_error):
                for path in ("/healthz/livez", "/healthz/readyz", "/healthz/startupz"):
                    for headers in ({}, {"X-Forwarded-User": "cornelius"}):
                        with self.subTest(path=path, headers=headers):
                            with self.app.app_context():
                                with self.app.test_request_context(path,
                                                                   method='GET',
                                                                   environ_base={"REMOTE_ADDR": "127.0.0.1"},
                                                                   headers=headers):
                                    res = self.app.full_dispatch_request()
                                    self.assertEqual(200, res.status_code, res)
        finally:
            self._disable_remote_user_header()

    @ldap3mock.activate
    def test_05_local_admin_with_failing_resolver(self):
        ldap3mock.setLDAPDirectory([])
        # define, that we want to get an exception
        ldap3mock.set_exception()
        # Create an LDAP Realm as default realm
        params = {'LDAPURI': 'ldap://localhost',
                  'LDAPBASE': 'o=test',
                  'BINDDN': 'cn=manager,ou=example,o=test',
                  'BINDPW': 'ldaptest',
                  'LOGINNAMEATTRIBUTE': 'cn',
                  'LDAPSEARCHFILTER': '(cn=*)',
                  'USERINFO': '{ "username": "cn",'
                              '"phone" : "telephoneNumber", '
                              '"mobile" : "mobile"'
                              ', "email" : "mail", '
                              '"surname" : "sn", '
                              '"givenname" : "givenName" }',
                  'UIDTYPE': 'DN',
                  "resolver": "ldap1",
                  "type": "ldapresolver"}
        save_resolver(params)
        set_realm("ldap1", [{'name': "ldap1"}])
        set_default_realm("ldap1")

        # Try to log in as internal admin with a failing LDAP resolver
        with mock.patch("logging.Logger.warning") as mock_log:
            with self.app.test_request_context('/auth',
                                               method='POST',
                                               data={"username": "testadmin",
                                                     "password": "testpw"}):
                res = self.app.full_dispatch_request()
                self.assertEqual(200, res.status_code, res)
                result = res.json.get("result")
                self.assertTrue(result.get("status"), result)
                self.assertIn('token', result.get("value"), result)
                # role should be 'admin'
                self.assertEqual('admin', result['value']['role'], result)
                mock_log.assert_not_called()

        delete_realm("ldap1")
        delete_resolver("ldap1")
        ldap3mock.set_exception(False)

    @ldap3mock.activate
    def test_06_user_with_failing_resolver(self):
        ldap3mock.setLDAPDirectory([])
        # define, that we want to get an exception
        ldap3mock.set_exception()
        # Create an LDAP Realm as default realm
        params = {'LDAPURI': 'ldap://localhost',
                  'LDAPBASE': 'o=test',
                  'BINDDN': 'cn=manager,ou=example,o=test',
                  'BINDPW': 'ldaptest',
                  'LOGINNAMEATTRIBUTE': 'cn',
                  'LDAPSEARCHFILTER': '(cn=*)',
                  'USERINFO': '{ "username": "cn",'
                              '"phone" : "telephoneNumber", '
                              '"mobile" : "mobile"'
                              ', "email" : "mail", '
                              '"surname" : "sn", '
                              '"givenname" : "givenName" }',
                  'UIDTYPE': 'DN',
                  "resolver": "ldap1",
                  "type": "ldapresolver"}
        save_resolver(params)
        set_realm("ldap1", [{'name': "ldap1"}])
        set_default_realm("ldap1")

        # Try to log in as user with a failing LDAP resolver
        with (mock.patch("logging.Logger.warning") as mock_log,
              mock.patch("logging.Logger.error") as mock_error_log):
            with self.app.test_request_context('/auth',
                                               method='POST',
                                               data={"username": "hans",
                                                     "password": "test"}):
                res = self.app.full_dispatch_request()
                self.assertEqual(401, res.status_code, res)
                mock_log.assert_called_once_with(f"Problem resolving user hans in realm ldap1: ERR907: "
                                                 f"{USER_LOOKUP_FAILED}.")
                # The resolver logs what went wrong with the user store
                mock_error_log.assert_any_call("Error performing bind operation: LDAP request failed!")

        delete_realm("ldap1")
        delete_resolver("ldap1")
        ldap3mock.set_exception(False)

    def test_07_auth_user_not_in_defrealm(self):
        self.setUp_user_realms()
        self.setUp_user_realm3()
        set_default_realm(self.realm3)
        # check that realm3 is the default realm
        self.assertEqual(self.realm3, get_default_realm())
        # authentication with "@realm1" works
        with self.app.test_request_context('/auth',
                                           method='POST',
                                           data={"username": "selfservice@realm1",
                                                 "password": "test"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(res.status_code, 200, res)
            result = res.json.get("result")
            self.assertTrue(result.get("status"), result)
            self.assertIn('token', result.get("value"), result)
            self.assertEqual('realm1', result['value']['realm'], result)

        # while authentication without a realm fails (user "selfservice"
        # doesn't exist in default realm "realm3")
        with self.app.test_request_context('/auth',
                                           method='POST',
                                           data={"username": "selfservice",
                                                 "password": "test"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(res.status_code, 401, res)
            result = res.json.get("result")
            self.assertFalse(result.get("status"), result)

        # A given empty realm parameter should not change the realm of the user
        with self.app.test_request_context('/auth',
                                           method='POST',
                                           data={"username": "selfservice@realm1",
                                                 "password": "test",
                                                 "realm": ""}):
            res = self.app.full_dispatch_request()
            self.assertEqual(res.status_code, 200, res)
            result = res.json.get("result")
            self.assertTrue(result.get("status"), result)
            self.assertIn('token', result.get("value"), result)
            self.assertEqual('realm1', result['value']['realm'], result)

    def test_08_user_not_in_userstore(self):
        # If a user can not be found in the userstore we always get the response
        # "Wrong Credentials"
        self.setUp_user_realms()
        set_default_realm(self.realm1)

        # user authenticates against userstore but user does not exist
        with self.app.test_request_context('/auth',
                                           method='POST',
                                           data={"username": "user-really-does-not-exist",
                                                 "password": "test"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(401, res.status_code, res)
            result = res.json.get("result")
            self.assertFalse(result.get("status"), result)
            error = result.get("error")
            self.assertEqual(4031, error.get("code"))
            self.assertEqual("Authentication failed.", error.get("message"))

        # set a policy to authenticate against privacyIDEA
        set_policy("piLogin", scope=SCOPE.WEBUI, action=f"{PolicyAction.LOGINMODE!s}=privacyIDEA")

        # user authenticates against privacyidea but user does not exist
        with self.app.test_request_context('/auth',
                                           method='POST',
                                           data={"username": "user-really-does-not-exist",
                                                 "password": "test"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(401, res.status_code, res)
            result = res.json.get("result")
            self.assertFalse(result.get("status"), result)
            error = result.get("error")
            self.assertEqual(4031, error.get("code"))
            self.assertEqual("Authentication failed.", error.get("message"))

        # cleanup
        delete_policy("piLogin")
        delete_realm(self.realm1)
        delete_realm(self.realm2)
        delete_resolver(self.resolvername1)

    def test_09_auth_disabled_token_types(self):
        self.setUp_user_realms()
        serial = "SPASS1"

        # Create a working Simple-Pass token
        init_token({"serial": serial,
                    "type": "spass",
                    "pin": "1"},
                   user=User("cornelius", self.realm1))

        # Set the policy to use privacyIDEA for authentication
        set_policy("piLogin", scope=SCOPE.WEBUI, action=f"{PolicyAction.LOGINMODE}=privacyIDEA")

        with self.app.test_request_context('/auth',
                                           method='POST',
                                           data={"username": "cornelius",
                                                 "realm": "realm1",
                                                 "password": "1"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res)
            result = res.json.get("result")
            self.assertTrue(result.get("status"), result)
            self.assertIn('token', result.get('value'), result)
            self.assertEqual(result.get("value").get('role'), 'user', result)
        # The token type used to authenticate is recorded in the audit
        audit_entry = self.find_most_recent_audit_entry(action='POST /auth')
        self.assertEqual(1, audit_entry['success'], audit_entry)
        self.assertEqual('spass', audit_entry['token_type'], audit_entry)
        self.assertEqual(serial, audit_entry['serial'], audit_entry)

        # Disable the spass token for authentication
        set_policy(name="disable_spass_token", scope=SCOPE.AUTH, action=f"{PolicyAction.DISABLED_TOKEN_TYPES}=spass")

        # The very same auth must now be rejected
        with self.app.test_request_context('/auth',
                                           method='POST',
                                           data={"username": "cornelius",
                                                 "realm": "realm1",
                                                 "password": "1"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(401, res.status_code, res)
            result = res.json.get("result")
            self.assertFalse(result.get("status"), result)
            self.assertEqual(4031, result['error']['code'], result)
            self.assertEqual('Authentication failed.',
                             result['error']['message'], result)

        # Clean-up
        remove_token(serial=serial)
        delete_policy("disable_spass_token")
        delete_policy("piLogin")

    def test_10_auth_with_deleted_realm(self):
        self.setUp_user_realms()
        self.setUp_user_realm3()
        set_default_realm(self.realm3)
        # User exist in realm1 and realm3 (default realm)
        user = User("cornelius", self.realm1)
        token = init_token({"type": "spass", "pin": "1234"}, user=user)
        user_realm1 = User("hans", self.realm1)
        token_realm1 = init_token({"type": "spass", "pin": "1234"}, user=user_realm1)

        set_policy(name="pi-login", scope=SCOPE.WEBUI, action=f"{PolicyAction.LOGINMODE}=privacyIDEA")

        # successful authentication
        with self.app.test_request_context('/auth', method="POST",
                                           data={"username": user.login, "realm": user.realm, "password": "1234"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res.json)

        # Delete realm of user
        Realm.query.filter_by(name=self.realm1).first().delete()

        with self.app.test_request_context('/auth', method="POST",
                                           data={"username": user.login, "realm": user.realm, "password": "1234"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(401, res.status_code, res.json)
            error = res.json.get("result").get("error")
            self.assertEqual(4031, error.get("code"), error)
            self.assertEqual(f"Authentication failure. Unknown realm: {user.realm}.", error.get("message"), error)

        # only passing username will set the default realm (realm3), in which a user with the same name exist.
        # But credentials for this user are wrong (has no token assigned), hence authentication fails
        with self.app.test_request_context('/auth', method="POST",
                                           data={"username": user.login, "password": "1234"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(401, res.status_code, res.json)
            error = res.json.get("result").get("error")
            self.assertEqual(4031, error.get("code"), error)
            self.assertEqual("Authentication failed.", error.get("message"), error)
            details = res.json.get("detail")
            self.assertEqual("The user has no tokens assigned", details.get("message"), details)

        # Only passing username will set the default realm, but the user does not exist in that realm.
        # Hence, authentication fails.
        with LogCapture() as capture:
            logging.getLogger("privacyidea.lib.auth").setLevel(logging.DEBUG)
            with self.app.test_request_context('/auth', method="POST",
                                               data={"username": user_realm1.login, "password": "1234"}):
                res = self.app.full_dispatch_request()
                self.assertEqual(401, res.status_code, res.json)
                error = res.json.get("result").get("error")
                self.assertEqual(4031, error.get("code"), error)
                self.assertEqual("Authentication failed.", error.get("message"), error)
            log_msg = ("Error authenticating user against privacyIDEA: UserError(description='User <hans@realm3> does "
                       "not exist.', id=904)")
            capture.check_present(("privacyidea.lib.auth", "DEBUG", log_msg))

        token.delete_token()
        token_realm1.delete_token()
        delete_policy("pi-login")
        Realm.query.filter_by(name=self.realm3).first().delete()

    def test_11_failcounter_exceeded(self):
        set_policy("pi-login", scope=SCOPE.WEBUI, action=f"{PolicyAction.LOGINMODE}=privacyIDEA")
        self.setUp_user_realms()
        user = User("hans", self.realm1)
        token = init_token({"pin": "123456", "type": "spass"}, user=user)
        token.set_maxfail(5)
        token.set_failcount(5)
        past = datetime.datetime.now(tzlocal()) - datetime.timedelta(minutes=10)
        token.write_tokeninfo(FAILCOUNTER_EXCEEDED, past.strftime(DATE_FORMAT))
        # a valid authentication will fail
        with self.app.test_request_context('/auth',
                                           method='POST',
                                           data={"username": user.login,
                                                 "password": "123456"}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 401, res)
            result = res.json.get("result")
            detail = res.json.get("detail")
            self.assertFalse(result.get("status"))
            self.assertEqual("Failcounter exceeded", detail.get("message"))
        self.assertEqual(5, token.get_failcount())
        # invalid authentication fails with same message
        with self.app.test_request_context('/auth',
                                           method='POST',
                                           data={"username": user.login,
                                                 "password": "000000"}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 401, res)
            result = res.json.get("result")
            detail = res.json.get("detail")
            self.assertFalse(result.get("status"))
            self.assertEqual("Failcounter exceeded", detail.get("message"))
        self.assertEqual(5, token.get_failcount())

        # set timeout
        set_privacyidea_config(FAILCOUNTER_CLEAR_TIMEOUT, 30)
        # timeout not expired: same behaviour
        # a valid authentication will fail
        with self.app.test_request_context('/auth',
                                           method='POST',
                                           data={"username": user.login,
                                                 "password": "123456"}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 401, res)
            result = res.json.get("result")
            detail = res.json.get("detail")
            self.assertFalse(result.get("status"))
            self.assertEqual("Failcounter exceeded", detail.get("message"))
        self.assertEqual(5, token.get_failcount())
        # invalid authentication fails with same message
        with self.app.test_request_context('/auth',
                                           method='POST',
                                           data={"username": user.login,
                                                 "password": "000000"}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 401, res)
            result = res.json.get("result")
            detail = res.json.get("detail")
            self.assertFalse(result.get("status"))
            self.assertEqual("Failcounter exceeded", detail.get("message"))
        self.assertEqual(5, token.get_failcount())

        # timeout expired
        set_privacyidea_config(FAILCOUNTER_CLEAR_TIMEOUT, 5)
        # a valid authentication succeeds and resets failcount to 0
        with self.app.test_request_context('/auth',
                                           method='POST',
                                           data={"username": user.login,
                                                 "password": "123456"}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            detail = res.json.get("detail")
            self.assertTrue(result.get("value"))
            self.assertEqual("matching 1 tokens", detail.get("message"))
        self.assertEqual(0, token.get_failcount())
        # an invalid auth also resets the failcount and increase it directly to one due to the invalid auth
        token.set_failcount(5)
        token.write_tokeninfo(FAILCOUNTER_EXCEEDED, past.strftime(DATE_FORMAT))
        with self.app.test_request_context('/auth',
                                           method='POST',
                                           data={"username": user.login,
                                                 "password": "000000"}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 401, res)
            result = res.json.get("result")
            detail = res.json.get("detail")
            self.assertFalse(result.get("status"))
            self.assertEqual("wrong otp pin", detail.get("message"))
        self.assertEqual(1, token.get_failcount())

        token.delete_token()
        delete_policy("pi-login")
        set_privacyidea_config(FAILCOUNTER_CLEAR_TIMEOUT, 0)

    def test_12_passthru_token_verify(self):
        """
        In case the passthru and verify_enrollment policies are set, but the user does not verify the enrollment,
        he will not be able to login anymore to complete the enrollment. For this case, an event handler can be used
        to delete a token in the rollout_state verify before the authentication to allow the enrollment of a new token.
        """
        set_policy("passthru", scope=SCOPE.AUTH,
                   action=f"{PolicyAction.PASSTHRU}=userstore,{PolicyAction.OTPPIN}=userstore")
        set_policy("login-mode", scope=SCOPE.WEBUI, action=f"{PolicyAction.LOGINMODE}=privacyIDEA")
        set_policy("verify", scope=SCOPE.ENROLL, action=f"{PolicyAction.VERIFY_ENROLLMENT}=hotp")
        event_id = set_event("delete_verify", event="auth", handlermodule="Token", action="delete",
                             conditions={"rollout_state": RolloutState.VERIFY_PENDING}, position="pre")
        self.setUp_user_realms()

        with self.app.test_request_context('/auth',
                                           method='POST',
                                           data={"username": "cornelius",
                                                 "password": "test"}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            self.assertTrue(result.get("status"), result)
            auth_token = result.get("value").get("token")

        # Enroll Token
        with self.app.test_request_context('/token/init',
                                           method='POST',
                                           headers={"Authorization": auth_token},
                                           data={"type": "hotp"}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            self.assertTrue(result.get("status"), result)
            serial = res.json.get("detail").get("serial")
            self.assertIsNotNone(serial, result)

        first_token = get_one_token(serial=serial)
        self.assertEqual(RolloutState.VERIFY_PENDING, first_token.rollout_state)

        # New authentication succeeds
        with self.app.test_request_context('/auth',
                                           method='POST',
                                           data={"username": "cornelius",
                                                 "password": "test"}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            self.assertTrue(result.get("status"), result)
            auth_token = result.get("value").get("token")

        # enrolled token is deleted
        self.assertRaises(ResourceNotFoundError, get_one_token, serial=serial)

        # Enroll new token
        db.session.expunge_all()  # Clear session for new request
        with self.app.test_request_context('/token/init',
                                           method='POST',
                                           headers={"Authorization": auth_token},
                                           data={"type": "hotp"}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            self.assertTrue(result.get("status"), result)
            serial = res.json.get("detail").get("serial")
            self.assertIsNotNone(serial, result)

        new_token = get_one_token(serial=serial)
        self.assertEqual(RolloutState.VERIFY_PENDING, new_token.rollout_state)

        # verify token
        with self.app.test_request_context('/token/init',
                                           method='POST',
                                           headers={"Authorization": auth_token},
                                           data={"type": "hotp", "serial": serial, "verify": new_token.get_otp()[2]}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            self.assertTrue(result.get("status"), result)

        self.assertEqual(RolloutState.ENROLLED, new_token.rollout_state)

        # auth without token now fails
        with self.app.test_request_context('/auth',
                                           method='POST',
                                           data={"username": "cornelius",
                                                 "password": "test"}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 401, res)

        # token still exists
        self.assertIsNotNone(get_one_token(serial=serial))

        # auth with token succeeds
        with self.app.test_request_context('/auth',
                                           method='POST',
                                           data={"username": "cornelius",
                                                 "password": "test" + new_token.get_otp()[2]}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            self.assertTrue(result.get("status"), result)

        # clean up
        new_token.delete_token()
        delete_policy("passthru")
        delete_policy("login-mode")
        delete_policy("verify")
        delete_event(event_id)

    def test_13_set_realm(self):
        self.setUp_user_realms()
        self.setUp_user_realm3()
        set_policy("login-mode", scope=SCOPE.WEBUI, action=f"{PolicyAction.LOGINMODE}=privacyIDEA")

        token = init_token({"type": "spass", "pin": "test"}, user=User("corny", self.realm3))

        # auth without realm fails (as user is not in default realm)
        with self.app.test_request_context("/auth",
                                           method="POST",
                                           data={"username": "corny",
                                                 "password": "test"}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 401, res)

        # set policy for auth realm
        set_policy("realm_auth", scope=SCOPE.AUTH, action=f"{PolicyAction.SET_REALM}={self.realm3}")

        # pass no realm
        with self.app.test_request_context("/auth",
                                           method="POST",
                                           data={"username": "corny",
                                                 "password": "test"}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            self.assertTrue(result.get("status"), result)
            self.assertEqual(self.realm3, result.get("value").get("realm"))

        # pass a different realm
        with self.app.test_request_context("/auth",
                                           method="POST",
                                           data={"username": "corny",
                                                 "realm": self.realm1,
                                                 "password": "test"}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            self.assertTrue(result.get("status"), result)
            self.assertEqual(self.realm3, result.get("value").get("realm"))

        # pass non-existing realm
        with self.app.test_request_context("/auth",
                                           method="POST",
                                           data={"username": "corny",
                                                 "realm": "random",
                                                 "password": "test"}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            self.assertTrue(result.get("status"), result)
            self.assertEqual(self.realm3, result.get("value").get("realm"))

        token.delete_token()
        delete_policy("realm_auth")
        delete_policy("login-mode")

    def test_14_set_realm_conditions(self):
        self.setUp_user_realms()
        self.setUp_user_realm3()
        set_policy("login-mode", scope=SCOPE.WEBUI, action=f"{PolicyAction.LOGINMODE}=privacyIDEA")
        token_corny = init_token({"type": "spass", "pin": "test"}, user=User("corny", self.realm3))
        token_hans = init_token({"type": "spass", "pin": "test1234"}, user=User("hans", self.realm1))

        # set policy for auth realm with condition on IP address
        set_policy("realm_auth", scope=SCOPE.AUTH, action=f"{PolicyAction.SET_REALM}={self.realm3}",
                   client="6.7.8.9")

        # auth with different realm from different IP works
        with self.app.test_request_context("/auth",
                                           method="POST",
                                           data={"username": "hans",
                                                 "realm": self.realm1,
                                                 "password": "test1234"},
                                           environ_base={"REMOTE_ADDR": "1.2.3.4"}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            self.assertTrue(result.get("status"), result)
            self.assertEqual(self.realm1, result.get("value").get("realm"))

        # auth from matching IP enforces realm3
        with self.app.test_request_context("/auth",
                                           method="POST",
                                           data={"username": "corny",
                                                 "password": "test"},
                                           environ_base={"REMOTE_ADDR": "6.7.8.9"}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            self.assertTrue(result.get("status"), result)
            self.assertEqual(self.realm3, result.get("value").get("realm"))

        # set policy for auth realm with condition on user agent
        delete_policy("realm_auth")
        set_policy("realm_auth", scope=SCOPE.AUTH, action=f"{PolicyAction.SET_REALM}={self.realm3}",
                   user_agents="privacyIDEA-Keycloak")

        # auth with different realm from different User Agent works
        with self.app.test_request_context("/auth",
                                           method="POST",
                                           data={"username": "hans",
                                                 "realm": self.realm1,
                                                 "password": "test1234"},
                                           headers={"User-Agent": "PAM"}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            self.assertTrue(result.get("status"), result)
            self.assertEqual(self.realm1, result.get("value").get("realm"))

        # auth from matching User-Agent enforces realm3
        with self.app.test_request_context("/auth",
                                           method="POST",
                                           data={"username": "corny",
                                                 "password": "test"},
                                           headers={"User-Agent": "privacyIDEA-Keycloak"}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            self.assertTrue(result.get("status"), result)
            self.assertEqual(self.realm3, result.get("value").get("realm"))

        # set policy for auth realm with condition on node
        delete_policy("realm_auth")
        node1 = NodeName(id="8e4272a9-9037-40df-8aa3-976e4a04b5a9", name="Node1")
        node2 = NodeName(id="d1d7fde6-330f-4c12-88f3-58a1752594bf", name="Node2")
        db.session.add_all([node1, node2])
        set_policy("realm_auth", scope=SCOPE.AUTH, action=f"{PolicyAction.SET_REALM}={self.realm3}",
                   pinode="Node1")

        # auth with different realm on different node
        with mock.patch("privacyidea.lib.policy.get_privacyidea_node") as mock_node:
            mock_node.return_value = "Node2"
            with self.app.test_request_context("/auth",
                                               method="POST",
                                               data={"username": "hans",
                                                     "realm": self.realm1,
                                                     "password": "test1234"}):
                res = self.app.full_dispatch_request()
                self.assertTrue(res.status_code == 200, res)
                result = res.json.get("result")
                self.assertTrue(result.get("status"), result)
                self.assertEqual(self.realm1, result.get("value").get("realm"))

        # auth on matching node
        with mock.patch("privacyidea.lib.policy.get_privacyidea_node") as mock_node:
            mock_node.return_value = "Node1"
            with self.app.test_request_context("/auth",
                                               method="POST",
                                               data={"username": "corny",
                                                     "password": "test"}):
                res = self.app.full_dispatch_request()
                self.assertTrue(res.status_code == 200, res)
                result = res.json.get("result")
                self.assertTrue(result.get("status"), result)
                self.assertEqual(self.realm3, result.get("value").get("realm"))

        # set policy for auth realm with condition on user
        delete_policy("realm_auth")
        set_policy("realm_auth", scope=SCOPE.AUTH,
                   action=f"{PolicyAction.SET_REALM}={self.realm3}",
                   user="corny")

        # auth with different realm from different User Agent works
        with self.app.test_request_context("/auth",
                                           method="POST",
                                           data={"username": "hans",
                                                 "realm": self.realm1,
                                                 "password": "test1234"}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            self.assertTrue(result.get("status"), result)
            self.assertEqual(self.realm1, result.get("value").get("realm"))

        # auth from matching User-Agent enforces realm3
        with self.app.test_request_context("/auth",
                                           method="POST",
                                           data={"username": "corny",
                                                 "password": "test"}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            self.assertTrue(result.get("status"), result)
            self.assertEqual(self.realm3, result.get("value").get("realm"))

        # set policy for auth realm with condition on user agent
        delete_policy("realm_auth")
        set_policy("realm_auth", scope=SCOPE.AUTH,
                   action=f"{PolicyAction.SET_REALM}={self.realm3}",
                   user_agents="privacyIDEA-Keycloak")

        token_corny.delete_token()
        token_hans.delete_token()
        delete_policy("realm_auth")
        delete_policy("login-mode")
        db.session.delete(node1)
        db.session.delete(node2)

    def test_15_hide_specific_error_message(self):
        # Wrong password results in 401 with error 4301
        with self.app.test_request_context('/auth',
                                           method='POST',
                                           data={"username": "testadmin",
                                                 "password": "23423"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(401, res.status_code, res)
            result = res.json.get("result")
            error = result.get("error")
            self.assertEqual(4031, error.get("code"))
            self.assertEqual("Authentication failed.", error.get("message"))

        # With the hide_specific_error_message_policy set, the response contains the fields defined
        # in _assert_unspecific_message. It should be the same for every wrong input param
        # Wrong password
        set_policy(name="hide_error_message", scope=SCOPE.AUTH, action=f"{PolicyAction.HIDE_SPECIFIC_ERROR_MESSAGE}")
        with self.app.test_request_context('/auth',
                                           method='POST',
                                           data={"username": "testadmin",
                                                 "password": "4321234"}):
            res = self.app.full_dispatch_request()
            self._assert_unspecific_message(res)

        # Wrong user
        with self.app.test_request_context('/auth',
                                           method='POST',
                                           data={"username": "ttestadmin",
                                                 "password": "1234"}):
            res = self.app.full_dispatch_request()
            self._assert_unspecific_message(res)

        # Enable loginmode=privacyIDEA
        set_policy(name="pi_login", scope=SCOPE.WEBUI, action=f"{PolicyAction.LOGINMODE}=privacyIDEA")
        # Wrong password/OTP/PIN
        with self.app.test_request_context('/auth',
                                           method='POST',
                                           data={"username": "testadmin",
                                                 "password": "4321234"}):
            res = self.app.full_dispatch_request()
            self._assert_unspecific_message(res)
        # Wrong username
        with self.app.test_request_context('/auth',
                                           method='POST',
                                           data={"username": "ttestadmin",
                                                 "password": "1234"}):
            res = self.app.full_dispatch_request()
            self._assert_unspecific_message(res)

        delete_policy("hide_error_message")
        delete_policy("pi_login")

    def _assert_unspecific_message(self, response):
        self.assertEqual(401, response.status_code, response)
        result = response.json.get("result")
        error = result.get("error")
        self.assertEqual(Error.AUTHENTICATE, error.get("code"))
        self.assertEqual("Authentication failed.", error.get("message"))
        self.assertEqual(2, len(error))
        detail = response.json.get("detail")
        self.assertEqual("Authentication failed.", detail.get("message"))
        self.assertIn("threadid", detail)
        self.assertEqual(2, len(detail))

    def test_16_passthru_ignore_rollout_state(self):
        """
        Test that tokens whose rollout_state is listed in the
        PASSTHRU_IGNORE_ROLLOUT_STATE policy are ignored when determining
        whether a user has tokens. The policy value is stored as
        space-separated rollout states, e.g.
        ``passthru_ignore_rollout_state=pending verify broken``.
        """
        self.setUp_user_realms()
        set_policy("pi-login", scope=SCOPE.WEBUI,
                   action=f"{PolicyAction.LOGINMODE}=privacyIDEA")
        set_policy("passthru", scope=SCOPE.AUTH,
                   action=f"{PolicyAction.PASSTHRU}=userstore")

        user = User("cornelius", self.realm1)
        # Make sure the user has no tokens
        remove_token(user=user)

        # Assign a token with rollout_state=clientwait
        tok1 = init_token({"serial": "PTIRS1", "type": "spass", "pin": "pin"},
                          user=user)
        tok1.token.rollout_state = RolloutState.CLIENTWAIT
        tok1.token.save()

        # Without PASSTHRU_IGNORE_ROLLOUT_STATE, the user has a token,
        # so passthru should NOT be used. Auth with userstore password fails.
        with self.app.test_request_context('/auth',
                                           method='POST',
                                           data={"username": "cornelius",
                                                 "password": "test"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(401, res.status_code, res)
            result = res.json.get("result")
            self.assertFalse(result.get("status"), result)

        # Set PASSTHRU_IGNORE_ROLLOUT_STATE with a single value "clientwait"
        set_policy("ignore_rollout", scope=SCOPE.AUTH,
                   action=f"{PolicyAction.PASSTHRU_IGNORE_ROLLOUT_STATE}=clientwait")

        # Token in "clientwait" is ignored -> passthru succeeds
        with self.app.test_request_context('/auth',
                                           method='POST',
                                           data={"username": "cornelius",
                                                 "password": "test"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res)
            result = res.json.get("result")
            self.assertTrue(result.get("status"), result)
            self.assertIn('token', result.get("value"), result)

        # Policy ignores only "verify" -> "clientwait" token is NOT ignored
        set_policy("ignore_rollout", scope=SCOPE.AUTH,
                   action=f"{PolicyAction.PASSTHRU_IGNORE_ROLLOUT_STATE}=verify")

        with self.app.test_request_context('/auth',
                                           method='POST',
                                           data={"username": "cornelius",
                                                 "password": "test"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(401, res.status_code, res)

        # --- Multiple rollout states in one policy (space-separated) ---
        # Add a second token with rollout_state=verify
        tok2 = init_token({"serial": "PTIRS2", "type": "spass", "pin": "pin2"},
                          user=user)
        tok2.token.rollout_state = RolloutState.VERIFY_PENDING
        tok2.token.save()

        # Policy ignores only "clientwait" -> "verify" token is still counted
        set_policy("ignore_rollout", scope=SCOPE.AUTH,
                   action=f"{PolicyAction.PASSTHRU_IGNORE_ROLLOUT_STATE}=clientwait")

        with self.app.test_request_context('/auth',
                                           method='POST',
                                           data={"username": "cornelius",
                                                 "password": "test"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(401, res.status_code, res)

        # Policy ignores "clientwait verify" (space-separated) -> both tokens ignored
        set_policy("ignore_rollout", scope=SCOPE.AUTH,
                   action=f"{PolicyAction.PASSTHRU_IGNORE_ROLLOUT_STATE}=clientwait verify")

        with self.app.test_request_context('/auth',
                                           method='POST',
                                           data={"username": "cornelius",
                                                 "password": "test"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res)
            result = res.json.get("result")
            self.assertTrue(result.get("status"), result)

        # Add a third token with rollout_state=broken
        tok3 = init_token({"serial": "PTIRS3", "type": "spass", "pin": "pin3"},
                          user=user)
        tok3.token.rollout_state = RolloutState.BROKEN
        tok3.token.save()

        # Policy ignores "clientwait verify" but NOT "broken" -> auth fails
        with self.app.test_request_context('/auth',
                                           method='POST',
                                           data={"username": "cornelius",
                                                 "password": "test"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(401, res.status_code, res)

        # Policy ignores all three states: "clientwait verify broken"
        set_policy("ignore_rollout", scope=SCOPE.AUTH,
                   action=f"{PolicyAction.PASSTHRU_IGNORE_ROLLOUT_STATE}=clientwait verify broken")

        with self.app.test_request_context('/auth',
                                           method='POST',
                                           data={"username": "cornelius",
                                                 "password": "test"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res)
            result = res.json.get("result")
            self.assertTrue(result.get("status"), result)

        # Add a fully enrolled token (no rollout_state).
        # Even though all rollout states are ignored, the user still has
        # a real token, so passthru should NOT be used.
        init_token({"serial": "PTIRS4", "type": "spass", "pin": "Hallo"},
                   user=user)

        with self.app.test_request_context('/auth',
                                           method='POST',
                                           data={"username": "cornelius",
                                                 "password": "test"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(401, res.status_code, res)
            result = res.json.get("result")
            self.assertFalse(result.get("status"), result)

        # Clean up
        remove_token("PTIRS1")
        remove_token("PTIRS2")
        remove_token("PTIRS3")
        remove_token("PTIRS4")
        delete_policy("passthru")
        delete_policy("ignore_rollout")
        delete_policy("pi-login")

    def test_17_passnotoken_ignore_rollout_state(self):
        """
        Test that tokens whose rollout_state is listed in the
        PASSNOTOKEN_IGNORE_ROLLOUT_STATE policy are ignored when determining
        whether a user has tokens for the passOnNoToken policy.
        The policy value is stored as space-separated rollout states, e.g.
        ``passnotoken_ignore_rollout_state=clientwait verify broken``.
        """
        self.setUp_user_realms()
        set_policy("pi-login", scope=SCOPE.WEBUI,
                   action=f"{PolicyAction.LOGINMODE}=privacyIDEA")
        set_policy("notoken", scope=SCOPE.AUTH,
                   action=f"{PolicyAction.PASSONNOTOKEN}")

        user = User("cornelius", self.realm1)
        # Make sure the user has no tokens
        remove_token(user=user)

        # Assign a token with rollout_state=clientwait
        tok1 = init_token({"serial": "PNTIRS1", "type": "spass", "pin": "pin"},
                          user=user)
        tok1.token.rollout_state = RolloutState.CLIENTWAIT
        tok1.token.save()

        # Without PASSNOTOKEN_IGNORE_ROLLOUT_STATE, the user has a token,
        # so passOnNoToken should NOT trigger. Auth fails.
        with self.app.test_request_context('/auth',
                                           method='POST',
                                           data={"username": "cornelius",
                                                 "password": "test"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(401, res.status_code, res)

        # Set PASSNOTOKEN_IGNORE_ROLLOUT_STATE to "clientwait"
        set_policy("notoken_ignore", scope=SCOPE.AUTH,
                   action=f"{PolicyAction.PASSONNOTOKEN_IGNORE_ROLLOUT_STATE}=clientwait")

        # Token in "clientwait" is ignored -> passOnNoToken triggers
        with self.app.test_request_context('/auth',
                                           method='POST',
                                           data={"username": "cornelius",
                                                 "password": "test"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res)
            result = res.json.get("result")
            self.assertTrue(result.get("status"), result)

        # Policy ignores only "verify" -> "clientwait" token NOT ignored
        set_policy("notoken_ignore", scope=SCOPE.AUTH,
                   action=f"{PolicyAction.PASSONNOTOKEN_IGNORE_ROLLOUT_STATE}=verify")

        with self.app.test_request_context('/auth',
                                           method='POST',
                                           data={"username": "cornelius",
                                                 "password": "test"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(401, res.status_code, res)

        # --- Multiple rollout states (space-separated) ---
        # Add a second token with rollout_state=verify
        tok2 = init_token({"serial": "PNTIRS2", "type": "spass", "pin": "pin2"},
                          user=user)
        tok2.token.rollout_state = RolloutState.VERIFY_PENDING
        tok2.token.save()

        # Policy "clientwait verify" -> both ignored
        set_policy("notoken_ignore", scope=SCOPE.AUTH,
                   action=f"{PolicyAction.PASSONNOTOKEN_IGNORE_ROLLOUT_STATE}=clientwait verify")

        with self.app.test_request_context('/auth',
                                           method='POST',
                                           data={"username": "cornelius",
                                                 "password": "test"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res)

        # Add a third token with rollout_state=broken
        tok3 = init_token({"serial": "PNTIRS3", "type": "spass", "pin": "pin3"},
                          user=user)
        tok3.token.rollout_state = RolloutState.BROKEN
        tok3.token.save()

        # "clientwait verify" does NOT cover "broken" -> auth fails
        with self.app.test_request_context('/auth',
                                           method='POST',
                                           data={"username": "cornelius",
                                                 "password": "test"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(401, res.status_code, res)

        # "clientwait verify broken" -> all three ignored
        set_policy("notoken_ignore", scope=SCOPE.AUTH,
                   action=f"{PolicyAction.PASSONNOTOKEN_IGNORE_ROLLOUT_STATE}=clientwait verify broken")

        with self.app.test_request_context('/auth',
                                           method='POST',
                                           data={"username": "cornelius",
                                                 "password": "test"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res)

        # Add a fully enrolled token -> user has a real token
        init_token({"serial": "PNTIRS4", "type": "spass", "pin": "Hallo"},
                   user=user)

        with self.app.test_request_context('/auth',
                                           method='POST',
                                           data={"username": "cornelius",
                                                 "password": "test"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(401, res.status_code, res)

        # Clean up
        remove_token("PNTIRS1")
        remove_token("PNTIRS2")
        remove_token("PNTIRS3")
        remove_token("PNTIRS4")
        delete_policy("notoken")
        delete_policy("notoken_ignore")
        delete_policy("pi-login")

    def test_18_max_auth_fail_locks_out_user(self):
        """
        Wrong passwords at /auth are counted by the authmaxfail policy: after the
        configured number of failures, even the correct password is rejected.
        """
        self.setUp_user_realms()
        Audit.query.delete()
        db.session.commit()
        set_policy("max_fail", scope=SCOPE.AUTHZ, action=f"{PolicyAction.AUTHMAXFAIL}=3/1m")
        self.addCleanup(delete_policies, ["max_fail"])

        # Two failed authentications stay below the limit
        for _ in range(2):
            with self.app.test_request_context('/auth',
                                               method='POST',
                                               data={"username": "cornelius",
                                                     "realm": self.realm1,
                                                     "password": "wrong"}):
                res = self.app.full_dispatch_request()
                self.assertEqual(401, res.status_code, res.json)
                # This PR reports the generic failure for every failed login here; see READ_BEFORE_UPDATE.md.
                self.assertEqual(str(GENERIC_AUTH_FAILURE),
                                 res.json.get("result").get("error").get("message"), res.json)

        # ... so the correct password still authenticates
        with self.app.test_request_context('/auth',
                                           method='POST',
                                           data={"username": "cornelius",
                                                 "realm": self.realm1,
                                                 "password": "test"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res.json)

        # The third wrong password reaches the limit
        with self.app.test_request_context('/auth',
                                           method='POST',
                                           data={"username": "cornelius",
                                                 "realm": self.realm1,
                                                 "password": "wrong"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(401, res.status_code, res.json)

        # The failed logins are written with the user and the REJECT marker
        failed_entries = Audit.query.filter(Audit.action == "POST /auth", Audit.success == 0).all()
        self.assertEqual(3, len(failed_entries), failed_entries)
        for entry in failed_entries:
            self.assertEqual(AUTH_RESPONSE.REJECT, entry.authentication, entry.id)
            self.assertEqual("cornelius", entry.user, entry.id)
            self.assertEqual(self.realm1, entry.realm, entry.id)

        # The correct password is now rejected by the policy
        with self.app.test_request_context('/auth',
                                           method='POST',
                                           data={"username": "cornelius",
                                                 "realm": self.realm1,
                                                 "password": "test"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(401, res.status_code, res.json)
            self.assertEqual("Only 3 failed authentications per 0:01:00 allowed.",
                             res.json.get("detail").get("message"), res.json)

        # Without the policy the failed logins do not block the user anymore
        delete_policy("max_fail")
        with self.app.test_request_context('/auth',
                                           method='POST',
                                           data={"username": "cornelius",
                                                 "realm": self.realm1,
                                                 "password": "test"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res.json)

        Audit.query.delete()
        db.session.commit()

    def test_19_max_auth_fail_counts_unmarked_entries(self):
        """
        The lockout must not depend on the REJECT marker: entries written before
        privacyIDEA 3.10 added the "authentication" column have it unset, and the
        "!CHALLENGE" filter of check_max_auth_fail has to count those as failures.
        This applies to both searches of the policy, /auth and /validate/check, and only
        inside its time window.
        """
        self.setUp_user_realms()
        Audit.query.delete()
        db.session.commit()
        set_policy("max_fail", scope=SCOPE.AUTHZ, action=f"{PolicyAction.AUTHMAXFAIL}=3/1m")
        self.addCleanup(delete_policies, ["max_fail"])

        # Reach the limit at /auth and strip the marker from the entries afterwards
        for _ in range(3):
            with self.app.test_request_context('/auth',
                                               method='POST',
                                               data={"username": "cornelius",
                                                     "realm": self.realm1,
                                                     "password": "wrong"}):
                res = self.app.full_dispatch_request()
                self.assertEqual(401, res.status_code, res.json)
        unmarked = Audit.query.filter(Audit.action == "POST /auth").update({Audit.authentication: None})
        self.assertEqual(3, unmarked)
        db.session.commit()

        with self.app.test_request_context('/auth',
                                           method='POST',
                                           data={"username": "cornelius",
                                                 "realm": self.realm1,
                                                 "password": "test"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(401, res.status_code, res.json)
            self.assertEqual("Only 3 failed authentications per 0:01:00 allowed.",
                             res.json.get("detail").get("message"), res.json)

        # check_max_auth_fail counts the failures at /validate/check with a second, separate
        # search that negates the same way. Two unmarked failures at /auth and one at
        # /validate/check have to add up to the limit.
        token = init_token({"type": "spass", "pin": "spass"}, user=User("cornelius", self.realm1))
        self.addCleanup(remove_token, token.get_serial())
        Audit.query.delete()
        db.session.commit()
        for _ in range(2):
            with self.app.test_request_context('/auth',
                                               method='POST',
                                               data={"username": "cornelius",
                                                     "realm": self.realm1,
                                                     "password": "wrong"}):
                res = self.app.full_dispatch_request()
                self.assertEqual(401, res.status_code, res.json)
        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"user": "cornelius",
                                                 "realm": self.realm1,
                                                 "pass": "wrong"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res.json)
            self.assertFalse(res.json.get("result").get("value"), res.json)
        unmarked = Audit.query.filter(Audit.success == 0).update({Audit.authentication: None})
        self.assertEqual(3, unmarked)
        db.session.commit()

        with self.app.test_request_context('/auth',
                                           method='POST',
                                           data={"username": "cornelius",
                                                 "realm": self.realm1,
                                                 "password": "test"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(401, res.status_code, res.json)
            self.assertEqual("Only 3 failed authentications per 0:01:00 allowed.",
                             res.json.get("detail").get("message"), res.json)

        # Unmarked entries outside of the time window of the policy must not count, which is
        # what lets the lockout of an upgraded installation expire again
        Audit.query.delete()
        db.session.commit()
        for _ in range(3):
            with self.app.test_request_context('/auth',
                                               method='POST',
                                               data={"username": "cornelius",
                                                     "realm": self.realm1,
                                                     "password": "wrong"}):
                res = self.app.full_dispatch_request()
                self.assertEqual(401, res.status_code, res.json)
        outdated = Audit.query.filter(Audit.action == "POST /auth").all()
        self.assertEqual(3, len(outdated), outdated)
        for entry in outdated:
            entry.authentication = None
            entry.date = entry.date - datetime.timedelta(minutes=2)
        db.session.commit()

        with self.app.test_request_context('/auth',
                                           method='POST',
                                           data={"username": "cornelius",
                                                 "realm": self.realm1,
                                                 "password": "test"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res.json)

        Audit.query.delete()
        db.session.commit()

    @smtpmock.activate
    def test_20_the_policies_of_the_users_realm_apply_to_the_challenge(self):
        # The WebUI login hands the user to the token, so the email subject comes from the policy of the user's realm,
        # not from the policy of another realm
        smtpmock.setdata(response={"hans@dampf.com": (200, "OK")})
        self.setUp_user_realms()
        self.setUp_user_realm2()
        serial = "AUTHMAIL"
        init_token({"type": "email", "serial": serial, "otpkey": self.otpkey, "email": "hans@dampf.com",
                    "pin": "mailpin"}, user=User("cornelius", self.realm1))
        set_policy("piLogin", scope=SCOPE.WEBUI, action=f"{PolicyAction.LOGINMODE}=privacyIDEA")
        set_policy("subject_realm2", scope=SCOPE.AUTH, realm=self.realm2,
                   action=f"{EMAILACTION.EMAILSUBJECT}=Subject of realm2")
        try:
            for subject_realm1, expected_subject in ((None, "Your OTP"), ("Subject of realm1", "Subject of realm1")):
                with self.subTest(subject_realm1=subject_realm1):
                    if subject_realm1:
                        set_policy("subject_realm1", scope=SCOPE.AUTH, realm=self.realm1,
                                   action=f"{EMAILACTION.EMAILSUBJECT}={subject_realm1}")
                    with self.app.test_request_context('/auth', method='POST',
                                                       data={"username": "cornelius", "realm": self.realm1,
                                                             "password": "mailpin"}):
                        res = self.app.full_dispatch_request()
                    self.assertEqual(200, res.status_code, res.json)
                    self.assertListEqual([serial], [challenge["serial"]
                                                    for challenge in res.json["detail"]["multi_challenge"]])
                    subjects = [line for line in smtpmock.get_sent_message().splitlines()
                                if line.startswith("Subject:")]
                    self.assertListEqual([f"Subject: {expected_subject}"], subjects)
        finally:
            for name in ("piLogin", "subject_realm1", "subject_realm2"):
                try:
                    delete_policy(name)
                except ResourceNotFoundError:
                    pass
            remove_token(serial)

    def test_21_autoresync_in_audit_log(self):
        self.setUp_user_realms()
        set_policy("pi-login", scope=SCOPE.WEBUI, action=f"{PolicyAction.LOGINMODE}=privacyIDEA")
        self.addCleanup(delete_policy, "pi-login")
        set_privacyidea_config("AutoResync", True)
        self.addCleanup(delete_privacyidea_config, "AutoResync")
        token = init_token({"serial": "AUTORESYNC1", "otpkey": self.otpkey, "pin": "pin"},
                           User("cornelius", self.realm1))
        self.addCleanup(remove_token, "AUTORESYNC1")
        token.set_sync_window(10)
        token.set_count_window(5)

        # counter = 8, is out of sync
        with self.app.test_request_context('/auth',
                                           method='POST',
                                           data={"username": "cornelius",
                                                 "realm": self.realm1,
                                                 "password": "pin399871"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(401, res.status_code, res.json)
            self.assertNotIn(LOG_AUTORESYNC_KEY, res.json.get("detail") or {}, res.json)
        audit_entry = self.find_most_recent_audit_entry(action='POST /auth')
        self.assertEqual("loginmode=privacyIDEA,Authentication failed.|wrong otp value,autoresync started",
                         audit_entry.get("info"))

        # counter = 9, will be autosynced
        with self.app.test_request_context('/auth',
                                           method='POST',
                                           data={"username": "cornelius",
                                                 "realm": self.realm1,
                                                 "password": "pin520489"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res.json)
            self.assertNotIn(LOG_AUTORESYNC_KEY, res.json.get("detail") or {}, res.json)
        audit_entry = self.find_most_recent_audit_entry(action='POST /auth')
        self.assertEqual("loginmode=privacyIDEA,autoresync successful", audit_entry.get("info"))

    def test_21_autoresync_before_refused_login(self):
        # The token is resynced, but the last_auth policy refuses the login afterwards
        self.setUp_user_realms()
        set_policy("pi-login", scope=SCOPE.WEBUI, action=f"{PolicyAction.LOGINMODE}=privacyIDEA")
        self.addCleanup(delete_policy, "pi-login")
        set_policy("lastauth", scope=SCOPE.AUTHZ, action=f"{PolicyAction.LASTAUTH}=7d")
        self.addCleanup(delete_policy, "lastauth")
        set_privacyidea_config("AutoResync", True)
        self.addCleanup(delete_privacyidea_config, "AutoResync")
        token = init_token({"serial": "AUTORESYNC2", "otpkey": self.otpkey, "pin": "pin"},
                           User("cornelius", self.realm1))
        self.addCleanup(remove_token, "AUTORESYNC2")
        token.set_sync_window(10)
        token.set_count_window(5)
        last_auth = (datetime.datetime.now(datetime.UTC) - datetime.timedelta(days=30)).strftime(
            AUTH_DATE_FORMAT)
        token.write_tokeninfo(PolicyAction.LASTAUTH, last_auth)

        # counter = 8, is out of sync
        with self.app.test_request_context('/auth',
                                           method='POST',
                                           data={"username": "cornelius",
                                                 "realm": self.realm1,
                                                 "password": "pin399871"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(401, res.status_code, res.json)

        # counter = 9, the token is resynced, but the last authentication is too long ago
        with self.app.test_request_context('/auth',
                                           method='POST',
                                           data={"username": "cornelius",
                                                 "realm": self.realm1,
                                                 "password": "pin520489"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(401, res.status_code, res.json)
            self.assertNotIn(LOG_AUTORESYNC_KEY, res.json.get("detail") or {}, res.json)
        self.assertEqual(10, get_one_token(serial="AUTORESYNC2").token.count)
        audit_entry = self.find_most_recent_audit_entry(action='POST /auth')
        self.assertEqual(f"loginmode=privacyIDEA,Authentication failed.|The last successful authentication was "
                         f"{last_auth}. It is too long ago.,autoresync successful", audit_entry.get("info"))


class AdminFromUserstore(OverrideConfigTestCase):
    class Config(TestingConfig):
        SUPERUSER_REALM = ["realm1"]

    def test_01_admin_from_userstore(self):
        self.setUp_user_realms()
        # login as an admin user from userstore
        with self.app.test_request_context('/auth',
                                           method='POST',
                                           data={"username": "cornelius@realm1",
                                                 "password": "test"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(res.status_code, 200, res)
            result = res.json.get("result")
            self.assertTrue(result.get("status"), result)
            self.assertIn('token', result.get('value'), result)
            self.assertEqual(result.get("value").get('role'), 'admin', result)
            # if no admin policy is set, the user should have all admin rights
            self.assertIn(PolicyAction.DELETE, result.get('value').get('rights'), result)

        # Now test with a helpdesk policy for the admin realm
        set_policy(name='helpdesk', scope=SCOPE.ADMIN, adminrealm=self.realm1,
                   action=PolicyAction.DISABLE)
        with self.app.test_request_context('/auth',
                                           method='POST',
                                           data={"username": "cornelius@Realm1",
                                                 "password": "test"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(res.status_code, 200, res)
            result = res.json.get("result")
            self.assertTrue(result.get("status"), result)
            self.assertIn('token', result.get('value'), result)
            self.assertEqual(result.get("value").get('role'), 'admin', result)
            # check that the appropriate rights are set/unset
            self.assertNotIn(PolicyAction.DELETE, result.get('value').get('rights'), result)
            self.assertIn(PolicyAction.DISABLE, result.get('value').get('rights'), result)
        delete_policy(name='helpdesk')


class DuplicateUserApiTestCase(MyApiTestCase):

    def setUp(self):
        # create a default realm, that contains the used "testadmin"
        rid = save_resolver({"resolver": self.resolvername1,
                             "type": "passwdresolver",
                             "fileName": PWFILE})
        self.assertTrue(rid > 0, rid)

        (added, failed) = set_realm(self.realm1,
                                    [{'name': self.resolvername1}])
        self.assertTrue(len(failed) == 0)
        self.assertTrue(len(added) == 1)

        set_default_realm(self.realm1)

    def test_01_admin_and_user_same_name(self):
        # Test the logging, if admin and user have the same name (testadmin/testpw)

        # If the admin logs in, everything is fine
        with mock.patch("logging.Logger.info") as mock_log:
            with self.app.test_request_context('/auth',
                                               method='POST',
                                               data={"username": "testadmin",
                                                     "password": "testpw"}):
                res = self.app.full_dispatch_request()
                self.assertEqual(200, res.status_code, res)
                result = res.json.get("result")
                self.assertTrue(result.get("status"), result)
                self.assertIn('token', result.get("value"), result)
                # role should be 'admin'
                self.assertEqual('admin', result['value']['role'], result)
            mock_log.assert_any_call("Local admin 'testadmin' successfully logged in.")

        # If a user logs in, with the same name as the admin, this event is logged in warning
        with mock.patch("logging.Logger.warning") as mock_log:
            with self.app.test_request_context('/auth',
                                               method='POST',
                                               data={"username": "testadmin",
                                                     "password": "test"}):
                res = self.app.full_dispatch_request()
                self.assertEqual(200, res.status_code, res)
                result = res.json.get("result")
                self.assertTrue(result.get("status"), result)
                self.assertIn('token', result.get("value"), result)
                # role should be 'user'
                self.assertEqual('user', result['value']['role'], result)
            # check if we have this log entry
            mock_log.assert_called_with("A user 'testadmin' exists as local admin and as user "
                                        "in your default realm!")

        # Check that a wrong/missing password doesn't trigger the warning in the log
        with mock.patch("logging.Logger.warning") as mock_log:
            with self.app.test_request_context('/auth',
                                               method='POST',
                                               data={"username": "testadmin",
                                                     "password": "unknown"}):
                res = self.app.full_dispatch_request()
                self.assertEqual(401, res.status_code, res)
                result = res.json.get("result")
                self.assertFalse(result.get("status"), result)
                self.assertEqual(result.get("error").get('code'), 4031, result)
                self.assertEqual(result.get("error").get('message'),
                                 'Authentication failed.', result)
            # check if we have the correct log entry
            mock_log.assert_called_with("user uid 1004 failed to authenticate")

    def test_02_max_auth_failed(self):
        """
        Test that the prepolicies "auth_max_fail" is applied correctly to a local admin and
        user with the same username in the defrealm
        """
        # Generic policy is applied to both
        set_policy("max_fail", scope=SCOPE.AUTHZ, action=f"{PolicyAction.AUTHMAXFAIL}=2/1m")
        self.app_context.g.audit_object.clear()

        # Admin
        for i in range(2):
            with self.app.test_request_context('/auth',
                                               method='POST',
                                               data={"username": "testadmin",
                                                     "password": "wrong"}):
                res = self.app.full_dispatch_request()
                self.assertEqual(401, res.status_code, res)
        # third successful authentication fails due to policy
        with self.app.test_request_context('/auth',
                                           method='POST',
                                           data={"username": "testadmin",
                                                 "password": "testpw"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(401, res.status_code, res)
            details = res.json.get("detail")
            self.assertEqual(details.get("message"), "Only 2 failed authentications per 0:01:00 allowed.", details)

        # Correct authentication for user also fails, since we can not differentiate between local admin and user
        # before the authentication
        with self.app.test_request_context('/auth',
                                           method='POST',
                                           data={"username": "testadmin",
                                                 "password": "test"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(401, res.status_code, res)
            details = res.json.get("detail")
            self.assertEqual(details.get("message"), "Only 2 failed authentications per 0:01:00 allowed.", details)

        # Even if we explicitly pass the realm, the user can not authenticate since we can not distinguish admins and
        # users in the audit log for failed authentications
        with self.app.test_request_context('/auth',
                                           method='POST',
                                           data={"username": "testadmin",
                                                 "realm": self.realm1,
                                                 "password": "test"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(401, res.status_code, res)
            details = res.json.get("detail")
            self.assertEqual(details.get("message"), "Only 2 failed authentications per 0:01:00 allowed.", details)

        # Realm policy is only applied to user
        set_policy("max_fail", scope=SCOPE.AUTHZ, action=f"{PolicyAction.AUTHMAXFAIL}=2/1m", realm=self.realm1)

        # Failed authentications
        for i in range(2):
            with self.app.test_request_context('/auth',
                                               method='POST',
                                               data={"username": "testadmin",
                                                     "password": "wrong"}):
                res = self.app.full_dispatch_request()
                self.assertEqual(401, res.status_code, res)

        # Admin: third successful authentication is successful
        with self.app.test_request_context('/auth',
                                           method='POST',
                                           data={"username": "testadmin",
                                                 "password": "testpw"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res)

        # User: third successful authentication fails due to policy
        with self.app.test_request_context('/auth',
                                           method='POST',
                                           data={"username": "testadmin",
                                                 "password": "test"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(401, res.status_code, res)
            details = res.json.get("detail")
            self.assertEqual(details.get("message"),
                             "Only 2 failed authentications per 0:01:00 allowed.",
                             details)

        delete_policy("max_fail")

    def test_03_max_auth_success(self):
        """
        Test that the prepolicies "auth_max_success" is applied correctly to a local admin and user with the same
        username in the defrealm
        """
        # Generic policy is applied to both
        set_policy("max_success", scope=SCOPE.AUTHZ, action=f"{PolicyAction.AUTHMAXSUCCESS}=2/1m")
        self.app_context.g.audit_object.clear()

        # Admin
        for i in range(2):
            with self.app.test_request_context('/auth',
                                               method='POST',
                                               data={"username": "testadmin",
                                                     "password": "testpw"}):
                res = self.app.full_dispatch_request()
                self.assertEqual(200, res.status_code, res.json)
        # third successful authentication fails due to policy
        with self.app.test_request_context('/auth',
                                           method='POST',
                                           data={"username": "testadmin",
                                                 "password": "testpw"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(401, res.status_code, res.json)
            details = res.json.get("detail")
            self.assertEqual(details.get("message"),
                             "Only 2 successful authentications per 0:01:00 allowed.", details)

        with self.app.test_request_context('/auth',
                                           method='POST',
                                           data={"username": "testadmin",
                                                 "password": "test"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(401, res.status_code, res)
            details = res.json.get("detail")
            self.assertEqual(details.get("message"),
                             "Only 2 successful authentications per 0:01:00 allowed.", details)

        # But if we explicitly pass the realm, the user can authenticate
        with self.app.test_request_context('/auth',
                                           method='POST',
                                           data={"username": "testadmin",
                                                 "realm": self.realm1,
                                                 "password": "test"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res)

        # Realm policy is only applied to user
        set_policy("max_success", scope=SCOPE.AUTHZ, action=f"{PolicyAction.AUTHMAXSUCCESS}=2/1m", realm=self.realm1)

        # Admin can log in successfully
        with self.app.test_request_context('/auth',
                                           method='POST',
                                           data={"username": "testadmin",
                                                 "password": "testpw"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res.json)

        # User can also authenticate successfully a second time even without the realm
        with self.app.test_request_context('/auth',
                                           method='POST',
                                           data={"username": "testadmin",
                                                 "password": "test"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res.json)
        # but third login still fails
        with self.app.test_request_context('/auth',
                                           method='POST',
                                           data={"username": "testadmin",
                                                 "password": "test"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(401, res.status_code, res.json)
            details = res.json.get("detail")
            self.assertEqual(details.get("message"),
                             "Only 2 successful authentications per 0:01:00 allowed.", details)

        delete_policy("max_success")

    def test_04_increase_failcounter_on_challenge(self):
        set_policy("pi_login", scope=SCOPE.WEBUI, action=f"{PolicyAction.LOGINMODE}=privacyIDEA")
        set_policy("challenge_response", scope=SCOPE.AUTH,
                   action=f"{PolicyAction.CHALLENGERESPONSE}=hotp,{PolicyAction.OTPPIN}=userstore")
        set_policy("failcounter_challenge", scope=SCOPE.AUTH, action=PolicyAction.INCREASE_FAILCOUNTER_ON_CHALLENGE,
                   realm=self.realm1)

        user = User(self.testadmin, self.realm1)
        hotp = init_token({"type": "hotp"}, user)
        serial = hotp.get_serial()

        # Authenticate with admin not triggers a challenge
        with self.app.test_request_context('/auth',
                                           method='POST',
                                           data={"username": "testadmin",
                                                 "password": "testpw"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res)
            self.assertEqual(AUTH_RESPONSE.ACCEPT, res.json.get("result").get("authentication"))
            hotp = get_one_token(serial=serial)
            self.assertEqual(0, hotp.get_failcount())
            self.assertEqual(0, len(get_challenges(serial)))

        # Failed admin authentication also increases the fail counter of the user token
        with self.app.test_request_context('/auth',
                                           method='POST',
                                           data={"username": "testadmin",
                                                 "password": "wrong"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(401, res.status_code, res)
            hotp = get_one_token(serial=serial)
            self.assertEqual(1, hotp.get_failcount())
            self.assertEqual(0, len(get_challenges(serial)))

        # Authenticate with user triggers a challenge and increase the fail counter
        with self.app.test_request_context('/auth',
                                           method='POST',
                                           data={"username": "testadmin",
                                                 "password": "test"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res)
            self.assertEqual(AUTH_RESPONSE.CHALLENGE, res.json.get("result").get("authentication"))
            hotp = get_one_token(serial=serial)
            self.assertEqual(2, hotp.get_failcount())
            self.assertEqual(1, len(get_challenges(serial)))
        # The token types of the multi_challenge are recorded in the audit
        audit_entry = self.find_most_recent_audit_entry(action='POST /auth')
        self.assertEqual('hotp', audit_entry['token_type'], audit_entry)
        self.assertEqual(serial, audit_entry['serial'], audit_entry)

        hotp.delete_token()
        delete_policy("pi_login")
        delete_policy("challenge_response")
        delete_policy("failcounter_challenge")

    def test_05_disabled_token_types(self):
        set_policy("pi_login", scope=SCOPE.WEBUI, action=f"{PolicyAction.LOGINMODE}=privacyIDEA")
        set_policy("otp_pin", scope=SCOPE.AUTH, action=f"{PolicyAction.OTPPIN}=userstore")
        set_policy("disabled_token_types", scope=SCOPE.AUTH, action=f"{PolicyAction.DISABLED_TOKEN_TYPES}=totp",
                   realm=self.realm1)
        user = User(self.testadmin, self.realm1)
        totp = init_token({"type": "totp"}, user=user)
        hotp = init_token({"type": "hotp"}, user=user)

        # Authenticate with admin works without token
        with self.app.test_request_context('/auth',
                                           method='POST',
                                           data={"username": "testadmin",
                                                 "password": "testpw"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res)
            self.assertEqual(AUTH_RESPONSE.ACCEPT, res.json.get("result").get("authentication"))

        # Authenticate user with TOTP token fails
        with self.app.test_request_context('/auth',
                                           method='POST',
                                           data={"username": "testadmin",
                                                 "password": f"test{totp.get_otp()[2]}"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(401, res.status_code, res)

        # Authenticate user with HOTP token works
        with self.app.test_request_context('/auth',
                                           method='POST',
                                           data={"username": "testadmin",
                                                 "password": f"test{hotp.get_otp()[2]}"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res)
            self.assertEqual(AUTH_RESPONSE.ACCEPT, res.json.get("result").get("authentication"))
        # The token type used to authenticate is recorded in the audit
        audit_entry = self.find_most_recent_audit_entry(action='POST /auth')
        self.assertEqual(1, audit_entry['success'], audit_entry)
        self.assertEqual('hotp', audit_entry['token_type'], audit_entry)
        self.assertEqual(hotp.get_serial(), audit_entry['serial'], audit_entry)

        # Clean-up
        totp.delete_token()
        hotp.delete_token()
        delete_policy("pi_login")
        delete_policy("otp_pin")
        delete_policy("disabled_token_types")

    def test_05a_challenge_text(self):
        set_policy("pi_login", scope=SCOPE.WEBUI, action=f"{PolicyAction.LOGINMODE}=privacyIDEA")
        set_policy("challenge_response", scope=SCOPE.AUTH,
                   action=f"{PolicyAction.CHALLENGERESPONSE}=hotp,{PolicyAction.OTPPIN}=userstore")
        set_policy("challenge_text", scope=SCOPE.AUTH, action=f"{PolicyAction.CHALLENGETEXT}=Realm one text",
                   realm=self.realm1)
        _, failed = set_realm(self.realm2, [{"name": self.resolvername1}])
        self.assertListEqual([], failed)
        self.addCleanup(delete_realm, self.realm2)
        set_policy("challenge_text_realm2", scope=SCOPE.AUTH, action=f"{PolicyAction.CHALLENGETEXT}=Realm two text",
                   realm=self.realm2)
        for name in ["pi_login", "challenge_response", "challenge_text", "challenge_text_realm2"]:
            self.addCleanup(delete_policy, name)
        hotp = init_token({"type": "hotp"}, user=User(self.testadmin, self.realm1))
        self.addCleanup(remove_token, hotp.get_serial())
        self.addCleanup(delete_challenges, serial=hotp.get_serial())

        # The user with the name of the local admin gets the challenge text of the user's realm
        with self.app.test_request_context('/auth',
                                           method='POST',
                                           data={"username": "testadmin",
                                                 "password": "test"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res.json)
            self.assertEqual(AUTH_RESPONSE.CHALLENGE, res.json["result"]["authentication"], res.json)
            self.assertEqual("Realm one text", res.json["detail"]["message"], res.json)

    def test_06_jwt_validity(self):
        # generic policy applies to both
        set_policy("jwt_validity", scope=SCOPE.WEBUI, action=f"{PolicyAction.JWTVALIDITY}=1800")

        # Admin
        with self.app.test_request_context('/auth',
                                           method='POST',
                                           data={"username": "testadmin",
                                                 "password": "testpw"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res)
            jwt = res.json.get("result").get("value").get("token")
            verify_result = verify_auth_token(jwt)
            expiration = datetime.datetime.fromtimestamp(verify_result.get("exp"), tz=datetime.UTC)
            expected_expiration = datetime.datetime.now(datetime.UTC) + datetime.timedelta(seconds=1800)
            self.assertAlmostEqual(expected_expiration, expiration, delta=datetime.timedelta(seconds=5))

        # User
        with self.app.test_request_context('/auth',
                                           method='POST',
                                           data={"username": "testadmin",
                                                 "password": "test"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res)
            jwt = res.json.get("result").get("value").get("token")
            verify_result = verify_auth_token(jwt)
            expiration = datetime.datetime.fromtimestamp(verify_result.get("exp"), tz=datetime.UTC)
            expected_expiration = datetime.datetime.now(datetime.UTC) + datetime.timedelta(seconds=1800)
            self.assertAlmostEqual(expected_expiration, expiration, delta=datetime.timedelta(seconds=5))

        # change to realm policy
        set_policy("jwt_validity", scope=SCOPE.WEBUI, action=f"{PolicyAction.JWTVALIDITY}=7200", realm=self.realm1)

        # Admin: Default time 3600 s
        with self.app.test_request_context('/auth',
                                           method='POST',
                                           data={"username": "testadmin",
                                                 "password": "testpw"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res)
            jwt = res.json.get("result").get("value").get("token")
            verify_result = verify_auth_token(jwt)
            expiration = datetime.datetime.fromtimestamp(verify_result.get("exp"), tz=datetime.UTC)
            expected_expiration = datetime.datetime.now(datetime.UTC) + datetime.timedelta(seconds=3600)
            self.assertAlmostEqual(expected_expiration, expiration, delta=datetime.timedelta(seconds=5))

        # User: takes value from policy
        with self.app.test_request_context('/auth',
                                           method='POST',
                                           data={"username": "testadmin",
                                                 "password": "test"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res)
            jwt = res.json.get("result").get("value").get("token")
            verify_result = verify_auth_token(jwt)
            expiration = datetime.datetime.fromtimestamp(verify_result.get("exp"), tz=datetime.UTC)
            expected_expiration = datetime.datetime.now(datetime.UTC) + datetime.timedelta(seconds=7200)
            self.assertAlmostEqual(expected_expiration, expiration, delta=datetime.timedelta(seconds=5))

        delete_policy("jwt_validity")


class EventHandlerTest(MyApiTestCase):

    def test_01_pre_eventhandlers(self):
        # This test create an HOTP token with C/R with a pre-event handler
        # and the user uses this HOTP token to directly login to /auth

        # Setup realm
        rid = save_resolver({"resolver": self.resolvername1,
                             "type": "passwdresolver",
                             "fileName": PWFILE})
        self.assertTrue(rid > 0, rid)

        (added, failed) = set_realm(self.realm1,
                                    [{'name': self.resolvername1}])
        self.assertTrue(len(failed) == 0)
        self.assertTrue(len(added) == 1)

        set_default_realm(self.realm1)

        # set a policy to authenticate against privacyIDEA
        set_policy("piLogin", scope=SCOPE.WEBUI, action=f"{PolicyAction.LOGINMODE!s}=privacyIDEA")
        # set a policy to for otppin=userstore
        set_policy("otppin", scope=SCOPE.AUTH, action=f"{PolicyAction.OTPPIN!s}=userstore")
        # Set a policy to do C/R with HOTP tokens
        set_policy("crhotp", scope=SCOPE.AUTH, action=f"{PolicyAction.CHALLENGERESPONSE!s}=hotp")

        # Create an event handler, that creates HOTP token on /auth with default OTP key
        # TODO: this is probably a bad test case since enrolling an HOTP-Token
        #  during `/auth` does not return the generated secret/QR-code.
        #  For now this is useful to test the `/auth` endpoint with challenge-response.
        eid = set_event("createtoken", event=["auth"], handlermodule="Token",
                        action="enroll", position="pre",
                        conditions={CONDITION.USER_TOKEN_NUMBER: 0},
                        options={"tokentype": "hotp", "user": "1",
                                 "additional_params": {
                                     'otpkey': self.otpkey,
                                     # We need to set genkey=0, otherwise the Tokenhandler will
                                     # generate a random otpkey
                                     'genkey': 0}})
        # cleanup tokens
        remove_token(user=User("someuser", self.realm1))

        # user tries to log in with his userstore password and gets a transaction_id
        with self.app.test_request_context('/auth',
                                           method='POST',
                                           data={"username": "someuser",
                                                 "password": "test"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res)
            result = res.json.get("result")
            self.assertTrue(result.get("status"), result)
            detail = res.json.get("detail")
            self.assertEqual("please enter otp: ", detail.get("message"))
            transaction_id = detail.get("transaction_id")
            # In case of a challenge request, make sure no user data is spilled
            self.assertNotIn("someuser", json.dumps(res.json), res.json)
            self.assertFalse(result.get("value"), result)
            self.assertEqual(result.get("authentication"), AUTH_RESPONSE.CHALLENGE, result)

        # Check if the token was enrolled
        toks = get_tokens(user=User("someuser", self.realm1))
        self.assertEqual(len(toks), 1)
        self.assertEqual(toks[0].token.tokentype, "hotp")
        serial = toks[0].token.serial
        # Check if the correct otpkey was used
        hotptoken = toks[0]
        r = hotptoken.check_otp(self.valid_otp_values[1])
        self.assertTrue(r >= 0)

        # Now the user logs in with the second step of C/R with OTP value of new token
        with self.app.test_request_context('/auth',
                                           method='POST',
                                           data={"username": "someuser",
                                                 "transaction_id": transaction_id,
                                                 "password": self.valid_otp_values[2]}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res)
            result = res.json.get("result")
            self.assertTrue(result.get("status"))
            self.assertEqual(result.get("authentication"), AUTH_RESPONSE.ACCEPT, result)
            self.assertTrue(result.get("value"))

        # Check that there is still only one token
        toks = get_tokens(user=User("someuser", self.realm1))
        self.assertEqual(len(toks), 1)
        self.assertEqual(toks[0].token.tokentype, "hotp")
        self.assertEqual(serial, toks[0].token.serial)

        # cleanup
        delete_policy("piLogin")
        delete_policy("otppin")
        delete_policy("crhotp")
        delete_event(eid)
        remove_token(hotptoken.token.serial)

    @log_capture
    def test_02_post_eventhandler(self, capture):
        self.setUp_user_realms()
        # Create an event handler, that creates HOTP token on /auth with default OTP key
        eid = set_event("post_event_log", event=["auth"], handlermodule="Logging",
                        action="logging", position="post",
                        options={"level": logging.INFO,
                                 "message": "User: {user} Event: {action}"})

        with self.app.test_request_context('/auth',
                                           method='POST',
                                           data={"username": "someuser",
                                                 "password": "test"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res)
            result = res.json.get("result")
            self.assertTrue(result.get("status"), result)

        capture.check_present(
            ('pi-eventlogger', 'INFO',
             'User: someuser Event: /auth')
        )

        delete_event(eid)


class RemoteUserAccountTestCase(MyApiTestCase):
    """
    The remote_user policy decides about the account that REMOTE_USER names: the realm parameter of the request cannot
    move the login to another realm, and the resolver of the policy is evaluated.

    ``mixedrealm`` (the default realm) = resolver1 (``tests/testdata/passwords``, priority 1) + reso3
    (``tests/testdata/passwd``, priority 2). ``adminrealm`` = resolver1 and is the ``SUPERUSER_REALM`` of the
    testing configuration. ``systemrealm`` = reso3. ``cornelius`` exists in both files as different entries,
    ``selfservice`` only in resolver1 and ``daemon`` only in reso3. Only the password logins of test_07 send a
    password.
    """

    def setUp(self) -> None:
        super().setUp()
        save_resolver({"resolver": self.resolvername1, "type": "passwdresolver", "fileName": PASSWORDS_FILE})
        save_resolver({"resolver": self.resolvername3, "type": "passwdresolver", "fileName": PASSWD_FILE})
        set_realm("mixedrealm", [{"name": self.resolvername1, "priority": 1},
                                 {"name": self.resolvername3, "priority": 2}])
        set_realm("adminrealm", [{"name": self.resolvername1}])
        set_realm("systemrealm", [{"name": self.resolvername3}])
        set_default_realm("mixedrealm")

    def tearDown(self) -> None:
        for policy_name in ["remote_mixed", "remote_any", "set_realm_policy"]:
            try:
                delete_policy(policy_name)
            except Exception:  # nosec B110 # the policy was not created by this test
                pass
        for realm in ["mixedrealm", "adminrealm", "systemrealm"]:
            delete_realm(realm)
        super().tearDown()

    def _remote_user_auth(self, remote_user: str, data: dict) -> tuple[int, dict]:
        with self.app.test_request_context("/auth", method="POST", data=data,
                                           environ_base={"REMOTE_USER": remote_user}):
            res = self.app.full_dispatch_request()
        return res.status_code, res.json.get("result", {}).get("value") or {}

    def _config_remote_user(self, remote_user: str) -> str:
        with self.app.test_request_context("/config", method="GET", environ_base={"REMOTE_USER": remote_user}):
            res = self.app.full_dispatch_request()
        return res.json["result"]["value"].get("remote_user")

    def test_01_realm_parameter_does_not_move_the_login(self):
        set_policy("remote_mixed", scope=SCOPE.WEBUI, realm="mixedrealm",
                   action=f"{PolicyAction.REMOTE_USER}={REMOTE_USER.ACTIVE}")
        cases = [
            # The intended login: name and realm from REMOTE_USER (default realm), with or without that realm given
            ("cornelius", {"username": "cornelius"}, 200),
            ("cornelius", {"username": "cornelius", "realm": "mixedrealm"}, 200),
            # REMOTE_USER names a realm the policy does not cover
            ("cornelius@adminrealm", {"username": "cornelius@adminrealm"}, 401),
            # A realm parameter that names another realm than REMOTE_USER does not log the name in there
            ("cornelius", {"username": "cornelius", "realm": "adminrealm"}, 401),
            ("cornelius@mixedrealm", {"username": "cornelius@mixedrealm", "realm": "adminrealm"}, 401),
            ("cornelius", {"username": "cornelius", "realm": "systemrealm"}, 401)]
        for remote_user, data, expected in cases:
            with self.subTest(remote_user=remote_user, data=data):
                status, value = self._remote_user_auth(remote_user, data)
                self.assertEqual(expected, status)
                if expected == 200:
                    self.assertEqual(("user", "mixedrealm"), (value["role"], value["realm"]))

    def test_02_resolver_of_the_policy_is_evaluated(self):
        set_policy("remote_mixed", scope=SCOPE.WEBUI, realm="mixedrealm", resolver=self.resolvername1,
                   action=f"{PolicyAction.REMOTE_USER}={REMOTE_USER.ACTIVE}")
        selfservice_status, selfservice_value = self._remote_user_auth("selfservice", {"username": "selfservice"})
        self.assertEqual(200, selfservice_status)
        self.assertEqual(("user", "mixedrealm"), (selfservice_value["role"], selfservice_value["realm"]))
        self.assertEqual("selfservice", self._config_remote_user("selfservice"))
        # daemon resolves to reso3 in mixedrealm, which the policy does not name
        daemon_status, _ = self._remote_user_auth("daemon", {"username": "daemon"})
        self.assertEqual(401, daemon_status)
        self.assertEqual("", self._config_remote_user("daemon"))

    def test_03_set_realm_rewrite_keeps_working(self):
        # The AUTH set_realm rewrite is server configuration and stays; the policy is matched for the account that
        # REMOTE_USER names, before the rewrite.
        set_policy("remote_mixed", scope=SCOPE.WEBUI, realm="mixedrealm",
                   action=f"{PolicyAction.REMOTE_USER}={REMOTE_USER.ACTIVE}")
        set_policy("set_realm_policy", scope=SCOPE.AUTH, realm="mixedrealm",
                   action=f"{PolicyAction.SET_REALM}=systemrealm")
        status, value = self._remote_user_auth("cornelius", {"username": "cornelius"})
        self.assertEqual(200, status)
        self.assertEqual(("user", "systemrealm"), (value["role"], value["realm"]))

    def test_04_local_admin_session_has_no_realm(self):
        set_policy("remote_any", scope=SCOPE.WEBUI, action=f"{PolicyAction.REMOTE_USER}={REMOTE_USER.ACTIVE}")
        status, value = self._remote_user_auth(self.testadmin, {"username": self.testadmin})
        self.assertEqual(200, status)
        self.assertEqual(("admin", ""), (value["role"], value["realm"]))

    def test_05_unreachable_user_store_falls_back_to_the_name_and_realm(self):
        set_policy("remote_mixed", scope=SCOPE.WEBUI, realm="mixedrealm",
                   action=f"{PolicyAction.REMOTE_USER}={REMOTE_USER.ACTIVE}")
        with mock.patch("privacyidea.api.lib.prepolicy.User", side_effect=ResolverError("The user store is down")):
            self.assertEqual("cornelius", self._config_remote_user("cornelius"))

    def test_06_login_page_without_a_remote_user_policy(self):
        """The WebUI loads for a REMOTE_USER of an existing account, and without a policy it does not use the name."""
        self.assertEqual("", self._config_remote_user("selfservice"))
        with self.app.test_request_context("/", method="GET", environ_base={"REMOTE_USER": "selfservice"}):
            res = self.app.full_dispatch_request()
        self.assertEqual(200, res.status_code)

    def test_07_policy_error_uses_the_password_login(self):
        # The condition of the remote_user policy reads a userinfo key that the user store does not have. The login
        # does not use REMOTE_USER and checks the password, and the log file gets the error.
        set_policy("remote_mixed", scope=SCOPE.WEBUI, realm="mixedrealm",
                   action=f"{PolicyAction.REMOTE_USER}={REMOTE_USER.ACTIVE}",
                   conditions=[(ConditionSection.USERINFO, "no_such_key", PrimaryComparators.EQUALS, "x", True,
                                ConditionHandleMissingData.RAISE_ERROR.value)])
        self.assertEqual("", self._config_remote_user("cornelius"))
        cases = [({"username": "cornelius"}, 401),
                 ({"username": "cornelius", "password": "wrong"}, 401),
                 ({"username": "cornelius", "password": "test"}, 200)]
        for data, expected in cases:
            with self.subTest(data=data):
                with self.assertLogs("privacyidea.api.auth", level="ERROR") as captured_logs:
                    status, value = self._remote_user_auth("cornelius", data)
                self.assertEqual(expected, status)
                self.assertTrue(any(f"'{PolicyAction.REMOTE_USER}'" in line for line in captured_logs.output),
                                captured_logs.output)
                if expected == 200:
                    self.assertEqual(("user", "mixedrealm"), (value["role"], value["realm"]))

