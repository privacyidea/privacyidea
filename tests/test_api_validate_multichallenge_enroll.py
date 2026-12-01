# SPDX-FileCopyrightText: 2024 NetKnights GmbH <https://netknights.it>
# SPDX-License-Identifier: AGPL-3.0-or-later
import contextlib
import datetime
import json
import logging
import re
import time
from base64 import b32encode
from datetime import timezone
from urllib.parse import quote

import mock
import responses
from cryptography.hazmat.backends import default_backend
from cryptography.hazmat.primitives import serialization, hashes
from cryptography.hazmat.primitives.asymmetric import rsa, padding
from dateutil.tz import tzlocal
from flask import Response
from passlib.hash import argon2
from testfixtures import Replace, test_datetime
from testfixtures import log_capture

from privacyidea.lib import _
from privacyidea.lib.applications.offline import REFILLTOKEN_LENGTH
from privacyidea.lib.authcache import _hash_password
from privacyidea.lib.cache import flush_user_cache
from privacyidea.lib.challenge import get_challenges
from privacyidea.lib.config import (set_privacyidea_config,
                                    get_inc_fail_count_on_false_pin,
                                    delete_privacyidea_config, SYSCONF)
from privacyidea.lib.conditional_access.authentication_event_types import AuthEventReason, AuthEventType
from privacyidea.lib.conditional_access.authentication_log import get_authentication_logs
from privacyidea.lib.conditional_access.state import lock_user, unlock_user_by_username
from privacyidea.lib.container import (init_container, find_container_by_serial, create_container_template,
                                       delete_container_by_serial, delete_container_template, get_all_containers,
                                       get_container_challenge_user)
from privacyidea.lib.crypto import get_rand_digit_str
from privacyidea.lib.error import Error, ResolverError, UserError
from privacyidea.lib.event import delete_event
from privacyidea.lib.event import set_event
from privacyidea.lib.machine import attach_token, detach_token
from privacyidea.lib.machineresolver import save_resolver as save_machine_resolver
from privacyidea.lib.policies.actions import PolicyAction
from privacyidea.lib.policies.helper import AuthTimeLimitResult
from privacyidea.lib.policy import SCOPE, set_policy, delete_policy, AUTHORIZED
from privacyidea.lib.radiusserver import add_radius
from privacyidea.lib.realm import set_realm, set_default_realm, delete_realm
from privacyidea.lib.resolver import save_resolver, get_resolver_list, delete_resolver
from privacyidea.lib.resolvers.PasswdIdResolver import IdResolver as PasswdIdResolver
from privacyidea.lib.smsprovider.SMSProvider import set_smsgateway
from privacyidea.lib.token import (get_tokens, init_token, remove_token,
                                   reset_token, enable_token, revoke_token,
                                   set_pin, get_one_token, unassign_token)
from privacyidea.lib.tokenclass import (ClientMode, FAILCOUNTER_EXCEEDED,
                                        FAILCOUNTER_CLEAR_TIMEOUT, DATE_FORMAT,
                                        AUTH_DATE_FORMAT)
from privacyidea.lib.tokens.passwordtoken import DEFAULT_LENGTH as DEFAULT_LENGTH_PW
from privacyidea.lib.tokens.pushtoken import PushAction, POLL_ONLY, strip_pem_headers
from privacyidea.lib.tokens.registrationtoken import DEFAULT_LENGTH as DEFAULT_LENGTH_REG
from privacyidea.lib.tokens.registrationtoken import RegistrationTokenClass
from privacyidea.lib.tokens.smstoken import SmsTokenClass
from privacyidea.lib.tokens.totptoken import HotpTokenClass
from privacyidea.lib.tokens.yubikeytoken import YubikeyTokenClass
from privacyidea.lib.user import (User)
from privacyidea.lib.users.internal_user_attributes import InternalUserAttributes
from privacyidea.lib.utils import AUTH_RESPONSE
from privacyidea.lib.utils import to_unicode
from privacyidea.models import (Token, Policy, Challenge, AuthCache, db, TokenOwner, Realm, CustomUserAttribute,
                                NodeName, TokenContainerOwner)
from . import smtpmock, ldap3mock, radiusmock
from .base import MyApiTestCase, force_expire_challenges, PWFILE2
from .test_lib_tokencontainer import MockSmartphone

from .authlog_utils import assert_authentication_log, assert_authentication_log_entry
from .api_validate_common import LDAPDirectory, OTPs, HOSTSFILE, DICT_FILE, setup_sms_gateway


class MultiChallengeEnrollTest(MyApiTestCase):

    # Note: Testing the enrollment of the push token is done in test_api_push_validate.py,
    # passkey in test_api_passkey_validate.py
    # container in the container tests

    def setUp(self):
        super(MultiChallengeEnrollTest, self).setUp()
        # The requests in this class must not rely on request-local data another request left behind: every
        # blueprint's before_request has to initialize its own. Hence, g is reset here and after each request.
        self.reset_flask_g()

        ldap3mock.setLDAPDirectory(LDAPDirectory)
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
                  "resolver": "catchall",
                  "type": "ldapresolver"}

        r = save_resolver(params)
        self.assertTrue(r > 0)

    @ldap3mock.activate
    @log_capture(level=logging.DEBUG)
    def test_01_enroll_HOTP(self, capture):
        # Init LDAP
        ldap3mock.setLDAPDirectory(LDAPDirectory)
        logging.getLogger('privacyidea').setLevel(logging.DEBUG)
        # create realm
        set_realm("ldaprealm", resolvers=[{'name': "catchall"}])
        set_default_realm("ldaprealm")

        # 1. set policies.
        # Policy scope:auth, action:enroll_via_multichallenge=hotp
        set_policy("pol_passthru", scope=SCOPE.AUTH, action=PolicyAction.PASSTHRU)

        # 2. authenticate user via passthru
        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"user": "alice",
                                                 "pass": "alicepw"}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            self.assertTrue(result.get("status"))
            self.assertTrue(result.get("value"))
            self.assertEqual(result.get("authentication"), "ACCEPT")
        self.reset_flask_g()

        # Set enroll policy
        set_policy("pol_multienroll", scope=SCOPE.AUTH,
                   action="{0!s}=hotp".format(PolicyAction.ENROLL_VIA_MULTICHALLENGE))

        # Set force_app_pin
        set_policy("pol_forcepin", scope=SCOPE.ENROLL,
                   action="hotp_{0!s}=True".format(PolicyAction.FORCE_APP_PIN))
        # Set token default
        set_privacyidea_config("hotp.hashlib", "sha256")
        # Now we should get an authentication Challenge
        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"user": "alice",
                                                 "pass": "alicepw"}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            self.assertTrue(result.get("status"))
            self.assertFalse(result.get("value"))
            self.assertEqual(result.get("authentication"), "CHALLENGE")
            detail = res.json.get("detail")
            transaction_id = detail.get("transaction_id")
            self.assertTrue("Please scan the QR code and enter the OTP value!" in detail.get("message"),
                            detail.get("message"))
            self.assertTrue(detail.get(PolicyAction.ENROLL_VIA_MULTICHALLENGE))
            self.assertFalse(detail.get(PolicyAction.ENROLL_VIA_MULTICHALLENGE_OPTIONAL))
            # Get image and client_mode
            self.assertEqual(ClientMode.INTERACTIVE, detail.get("client_mode"), detail)
            # Check, that multi_challenge is also contained.
            chal = detail.get("multi_challenge")[0]
            self.assertEqual(ClientMode.INTERACTIVE, chal.get("client_mode"), detail)
            self.assertIn("image", detail, detail)
            self.assertIn("link", detail)
            link = detail.get("link")
            self.assertTrue(link.startswith("otpauth://hotp"), link)
            self.assertEqual(1, len(detail.get("messages")))
            self.assertEqual("Please scan the QR code and enter the OTP value!", detail.get("messages")[0])
            serial = detail.get("serial")
        self.reset_flask_g()
        # The enrollment challenge is logged as a challenge step, not as the completed login
        audit_entry = self.find_most_recent_audit_entry(action='POST /validate/check')
        self.assertEqual(AUTH_RESPONSE.CHALLENGE, audit_entry["authentication"], audit_entry)
        self.assertEqual(0, audit_entry["success"], audit_entry)

        # 3. scan the qrcode / Get the OTP value
        token_obj = get_tokens(serial=serial)[0]
        otp = token_obj._calc_otp(1)

        # 4. run the 2nd authentication with the OTP value and the transaction_id
        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"user": "alice",
                                                 "transaction_id": transaction_id,
                                                 "pass": otp}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            self.assertTrue(result.get("status"))
            self.assertTrue(result.get("value"))
            self.assertEqual(result.get("authentication"), "ACCEPT")
        self.reset_flask_g()

        log_msg = str(capture)
        self.assertNotIn('alicepw', log_msg, log_msg)
        self.assertNotIn('ldappw', log_msg, log_msg)
        self.assertIn('HIDDEN', log_msg, log_msg)
        # Verify that the force_pin enrollment policy worked for validate-check-enrollment
        self.assertIn(
            'Exiting get_init_tokenlabel_parameters with result {\'force_app_pin\': True, \'app_force_unlock\': \'pin\'}',
            log_msg, log_msg)
        logging.getLogger('privacyidea').setLevel(logging.INFO)
        """
        Verify that the QR code was generated with SHA256, this is in the log file.
        It will be indicated by this text:
        Entering create_google_authenticator_url with arguments () and keywords ... 'hash_algo': 'sha256'
        """
        sha256regexp = re.compile(r"Entering create_google_authenticator_url with arguments.*'hash_algo': 'sha256'")
        self.assertTrue(sha256regexp.search(log_msg), log_msg)

        # Check SHA256 of the token.
        self.assertEqual("sha256", token_obj.get_tokeninfo("hashlib"))

        # Cleanup
        delete_policy("pol_passthru")
        delete_policy("pol_multienroll")
        delete_policy("pol_forcepin")
        set_privacyidea_config("hotp.hashlib", "sha1")
        remove_token(serial)

    @ldap3mock.activate
    @log_capture(level=logging.DEBUG)
    def test_02_enroll_TOTP(self, capture):
        # Init LDAP
        ldap3mock.setLDAPDirectory(LDAPDirectory)
        logging.getLogger('privacyidea.lib.tokens.totptoken').setLevel(logging.DEBUG)
        logging.getLogger('privacyidea.lib.apps').setLevel(logging.DEBUG)
        # create realm
        set_realm("ldaprealm", resolvers=[{'name': "catchall"}])
        set_default_realm("ldaprealm")

        # 1. set policies.
        # Policy scope:auth, action:enroll_via_multichallenge=totp
        set_policy("pol_passthru", scope=SCOPE.AUTH, action=PolicyAction.PASSTHRU)

        # 2. authenticate user via passthru
        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"user": "alice",
                                                 "pass": "alicepw"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code)
            result = res.json.get("result")
            self.assertTrue(result.get("status"))
            self.assertTrue(result.get("value"))
            self.assertEqual(result.get("authentication"), "ACCEPT")
        self.reset_flask_g()

        # Set enroll policy
        set_policy("pol_multienroll", scope=SCOPE.AUTH,
                   action="{0!s}=totp".format(PolicyAction.ENROLL_VIA_MULTICHALLENGE))

        # Set totp_hashlib=sha256 user policy
        set_policy("pol_sha256", scope=SCOPE.USER,
                   action="totp_hashlib=sha256")

        # Now we should get an authentication Challenge
        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"user": "alice",
                                                 "pass": "alicepw"}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            self.assertTrue(result.get("status"))
            self.assertFalse(result.get("value"))
            self.assertEqual(result.get("authentication"), "CHALLENGE")
            detail = res.json.get("detail")
            transaction_id = detail.get("transaction_id")
            self.assertTrue("Please scan the QR code and enter the OTP value!" in detail.get("message"),
                            detail.get("message"))
            # Get image and client_mode
            self.assertEqual(ClientMode.INTERACTIVE, detail.get("client_mode"))
            # Check, that multi_challenge is also contained.
            self.assertEqual(ClientMode.INTERACTIVE, detail.get("multi_challenge")[0].get("client_mode"))
            self.assertIn("image", detail)
            self.assertIn("link", detail)
            link = detail.get("link")
            self.assertTrue(link.startswith("otpauth://totp"), link)
            serial = detail.get("serial")
        self.reset_flask_g()

        # 3. scan the qrcode / Get the OTP value
        token_obj = get_tokens(serial=serial)[0]
        counter = int(time.time() / 30)
        otp = token_obj._calc_otp(counter)
        # Capture the log for later hash validation
        log_msg = str(capture)

        # 4a. fail to authenticate with a wrong OTP value
        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"user": "alice",
                                                 "transaction_id": transaction_id,
                                                 "pass": "123"}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            self.assertTrue(result.get("status"))
            self.assertFalse(result.get("value"))
            self.assertEqual(result.get("authentication"), "REJECT")
        self.reset_flask_g()

        # 4. run the 2nd authentication with the OTP value and the transaction_id
        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"user": "alice",
                                                 "transaction_id": transaction_id,
                                                 "pass": otp}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            self.assertTrue(result.get("status"))
            self.assertTrue(result.get("value"))
            self.assertEqual(result.get("authentication"), "ACCEPT")
        self.reset_flask_g()

        sha256regexp = re.compile(r"Entering create_google_authenticator_url with arguments.*'hash_algo': 'sha256'")
        self.assertTrue(sha256regexp.search(log_msg), log_msg)
        # Check SHA256 of the token.
        self.assertEqual("sha256", token_obj.get_tokeninfo("hashlib"))
        # Cleanup
        delete_policy("pol_passthru")
        delete_policy("pol_multienroll")
        delete_policy("pol_sha256")
        remove_token(serial)

    @ldap3mock.activate
    @smtpmock.activate
    def test_03_enroll_EMail(self):
        # Init LDAP
        ldap3mock.setLDAPDirectory(LDAPDirectory)
        # mock email sending
        smtpmock.setdata(response={"alice@example.com": (200, 'OK')})
        # create realm
        set_realm("ldaprealm", resolvers=[{'name': "catchall"}])
        set_default_realm("ldaprealm")

        # 1. set policies.
        set_policy("pol_passthru", scope=SCOPE.AUTH, action=PolicyAction.PASSTHRU)

        # 2. authenticate user via passthru
        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"user": "alice",
                                                 "pass": "alicepw"}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            self.assertTrue(result.get("status"))
            self.assertTrue(result.get("value"))
            self.assertEqual(result.get("authentication"), "ACCEPT")
        self.reset_flask_g()

        # Set Policy scope:auth, action:enroll_via_multichallenge=email
        set_policy("pol_multienroll", scope=SCOPE.AUTH,
                   action="{0!s}=email".format(PolicyAction.ENROLL_VIA_MULTICHALLENGE))
        # Challenge header and footer should not disturb the enrollment text
        set_policy("pol_challengetext_head", scope=SCOPE.AUTH,
                   action="{0!s}=challenge-head".format(PolicyAction.CHALLENGETEXT_HEADER))
        set_policy("pol_challengetext_foot", scope=SCOPE.AUTH,
                   action="{0!s}=challenge-foot".format(PolicyAction.CHALLENGETEXT_FOOTER))
        # Now we should get an authentication Challenge
        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"user": "alice",
                                                 "pass": "alicepw"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code)
            result = res.json.get("result")
            self.assertTrue(result.get("status"))
            self.assertFalse(result.get("value"))
            self.assertEqual(result.get("authentication"), "CHALLENGE")
            detail = res.json.get("detail")
            transaction_id = detail.get("transaction_id")
            self.assertTrue("Please enter your new email address!" in detail.get("message"), detail.get("message"))
            # Get image and client_mode
            self.assertEqual(ClientMode.INTERACTIVE, detail.get("client_mode"))
            # Check, that multi_challenge is also contained.
            self.assertEqual(ClientMode.INTERACTIVE, detail.get("multi_challenge")[0].get("client_mode"))
            self.assertIn("image", detail)
            serial = detail.get("serial")
        self.reset_flask_g()

        # 3. Enter a correct email address and finalize the token
        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"user": "alice",
                                                 "transaction_id": transaction_id,
                                                 "pass": "alice@example.com"}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            detail = res.json.get("detail")
            self.assertTrue(result.get("status"))
            self.assertFalse(result.get("value"))
            self.assertEqual(result.get("authentication"), "CHALLENGE")
            transaction_id = detail.get("transaction_id")
        self.reset_flask_g()

        # The email was sent, with the OTP value
        token_obj = get_tokens(serial=serial)[0]
        otp = token_obj._calc_otp(1)

        # 4. run the 2nd authentication with the OTP value and the transaction_id
        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"user": "alice",
                                                 "transaction_id": transaction_id,
                                                 "pass": otp}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            self.assertTrue(result.get("status"))
            self.assertTrue(result.get("value"))
            self.assertEqual(result.get("authentication"), "ACCEPT")
        self.reset_flask_g()

        # Cleanup
        delete_policy("pol_passthru")
        delete_policy("pol_multienroll")
        remove_token(serial)

    @ldap3mock.activate
    @smtpmock.activate
    def test_03_fail_to_enroll_EMail(self):
        # Init LDAP
        ldap3mock.setLDAPDirectory(LDAPDirectory)
        # mock email sending
        smtpmock.setdata(response={"alice@example.com": (200, 'OK')})
        # create realm
        set_realm("ldaprealm", resolvers=[{'name': "catchall"}])
        set_default_realm("ldaprealm")

        # 1. set policies.
        set_policy("pol_passthru", scope=SCOPE.AUTH, action=PolicyAction.PASSTHRU)

        # 2. authenticate user via passthru
        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"user": "alice",
                                                 "pass": "alicepw"}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            self.assertTrue(result.get("status"))
            self.assertTrue(result.get("value"))
            self.assertEqual(result.get("authentication"), "ACCEPT")
        self.reset_flask_g()

        # Set Policy scope:auth, action:enroll_via_multichallenge=email
        set_policy("pol_multienroll", scope=SCOPE.AUTH,
                   action="{0!s}=email".format(PolicyAction.ENROLL_VIA_MULTICHALLENGE))
        # Now we should get an authentication Challenge
        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"user": "alice",
                                                 "pass": "alicepw"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code)
            result = res.json.get("result")
            self.assertTrue(result.get("status"))
            self.assertFalse(result.get("value"))
            self.assertEqual(result.get("authentication"), "CHALLENGE")
            detail = res.json.get("detail")
            transaction_id = detail.get("transaction_id")
            self.assertTrue("Please enter your new email address!" in detail.get("message"), detail.get("message"))
            # Get image and client_mode
            self.assertEqual(ClientMode.INTERACTIVE, detail.get("client_mode"))
            # Check, that multi_challenge is also contained.
            self.assertEqual(ClientMode.INTERACTIVE, detail.get("multi_challenge")[0].get("client_mode"))
            self.assertIn("image", detail)
        self.reset_flask_g()

        # 3. Enter an invalid email address and finalize the token
        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"user": "alice",
                                                 "transaction_id": transaction_id,
                                                 "pass": "alice@example.c"}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 400, res)
            result = res.json.get("result")
            detail = res.json.get("detail")
            self.assertFalse(result.get("status"))
            self.assertFalse(result.get("value"))
            self.assertEqual(result.get("error").get("message"), "ERR401: The email address is not valid!")
        self.reset_flask_g()

        # Cleanup
        delete_policy("pol_passthru")
        delete_policy("pol_multienroll")
        # Check that the user has no token
        toks = get_tokens(user=User("alice", "ldaprealm"), tokentype="email")
        self.assertEqual(0, len(toks))

    @ldap3mock.activate
    @responses.activate
    def test_04_enroll_SMS(self):
        # Init LDAP
        ldap3mock.setLDAPDirectory(LDAPDirectory)
        # mock http response
        setup_sms_gateway()

        # create realm
        set_realm("ldaprealm", resolvers=[{'name': "catchall"}])
        set_default_realm("ldaprealm")

        # 1. set policies.
        set_policy("pol_passthru", scope=SCOPE.AUTH, action=PolicyAction.PASSTHRU)

        # 2. authenticate user via passthru
        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"user": "alice",
                                                 "pass": "alicepw"}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            self.assertTrue(result.get("status"))
            self.assertTrue(result.get("value"))
            self.assertEqual(result.get("authentication"), "ACCEPT")
        self.reset_flask_g()

        # Set Policy scope:auth, action:enroll_via_multichallenge=email
        set_policy("pol_multienroll", scope=SCOPE.AUTH,
                   action="{0!s}=sms".format(PolicyAction.ENROLL_VIA_MULTICHALLENGE))
        # Set an individual text
        set_policy("pol_multienroll_text", scope=SCOPE.AUTH,
                   action="{0!s}='Phone number enter you must!'".format(PolicyAction.ENROLL_VIA_MULTICHALLENGE_TEXT))
        # Now we should get an authentication Challenge
        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"user": "alice",
                                                 "pass": "alicepw"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code)
            result = res.json.get("result")
            self.assertTrue(result.get("status"))
            self.assertFalse(result.get("value"))
            self.assertEqual(result.get("authentication"), "CHALLENGE")
            detail = res.json.get("detail")
            transaction_id = detail.get("transaction_id")
            self.assertTrue("Phone number enter you must!" in detail.get("message"), detail.get("message"))
            # Get image and client_mode
            self.assertEqual(ClientMode.INTERACTIVE, detail.get("client_mode"))
            # Check, that multi_challenge is also contained.
            self.assertEqual(ClientMode.INTERACTIVE, detail.get("multi_challenge")[0].get("client_mode"))
            self.assertIn("image", detail)
            serial = detail.get("serial")
        self.reset_flask_g()

        # 3. Enter the phone number and finalize the token
        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"user": "alice",
                                                 "transaction_id": transaction_id,
                                                 "pass": "99555555"}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            detail = res.json.get("detail")
            self.assertTrue(result.get("status"))
            self.assertFalse(result.get("value"))
            self.assertEqual(result.get("authentication"), "CHALLENGE")
            transaction_id = detail.get("transaction_id")
        self.reset_flask_g()

        # The SMS was sent, with the OTP value
        token_obj = get_tokens(serial=serial)[0]
        otp = token_obj._calc_otp(1)

        # 4. run the 2nd authentication with the OTP value and the transaction_id
        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"user": "alice",
                                                 "transaction_id": transaction_id,
                                                 "pass": otp}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            self.assertTrue(result.get("status"))
            self.assertTrue(result.get("value"))
            self.assertEqual(result.get("authentication"), "ACCEPT")
        self.reset_flask_g()

        # Cleanup
        delete_policy("pol_passthru")
        delete_policy("pol_multienroll")
        delete_policy("pol_multienroll_text")
        remove_token(serial)

    @ldap3mock.activate
    @smtpmock.activate
    def test_05_enroll_EMail_3rdparty_validator(self):
        # Init LDAP
        ldap3mock.setLDAPDirectory(LDAPDirectory)
        # mock email sending
        smtpmock.setdata(response={"alice@example.com": (200, 'OK')})
        # create realm
        set_realm("ldaprealm", resolvers=[{'name': "catchall"}])
        set_default_realm("ldaprealm")

        # 1. set policies.
        set_policy("pol_passthru", scope=SCOPE.AUTH, action=PolicyAction.PASSTHRU)
        set_policy("pol_validator", scope=SCOPE.ENROLL,
                   action="{0!s}=tests.testdata.gmailvalidator".format(PolicyAction.EMAILVALIDATION))

        # 2. authenticate user via passthru
        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"user": "alice",
                                                 "pass": "alicepw"}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            self.assertTrue(result.get("status"))
            self.assertTrue(result.get("value"))
            self.assertEqual(result.get("authentication"), "ACCEPT")
        self.reset_flask_g()

        # Set Policy scope:auth, action:enroll_via_multichallenge=email
        set_policy("pol_multienroll", scope=SCOPE.AUTH,
                   action="{0!s}=email".format(PolicyAction.ENROLL_VIA_MULTICHALLENGE))
        # Now we should get an authentication Challenge
        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"user": "alice",
                                                 "pass": "alicepw"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code)
            result = res.json.get("result")
            self.assertTrue(result.get("status"))
            self.assertFalse(result.get("value"))
            self.assertEqual(result.get("authentication"), "CHALLENGE")
            detail = res.json.get("detail")
            transaction_id = detail.get("transaction_id")
            self.assertTrue("Please enter your new email address!" in detail.get("message"), detail.get("message"))
            # Get image and client_mode
            self.assertEqual(ClientMode.INTERACTIVE, detail.get("client_mode"))
            # Check, that multi_challenge is also contained.
            self.assertEqual(ClientMode.INTERACTIVE, detail.get("multi_challenge")[0].get("client_mode"))
            self.assertIn("image", detail)
        self.reset_flask_g()

        # 3. Enter an inncorrect email address and finalize the token
        # The validator expects a gmail email address and the enrollment will fail.
        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"user": "alice",
                                                 "transaction_id": transaction_id,
                                                 "pass": "alice@example.com"}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 400, res)
            result = res.json.get("result")
            detail = res.json.get("detail")
            self.assertFalse(result.get("status"))
            self.assertFalse(result.get("value"))
            self.assertEqual(result.get("error").get("message"), "ERR401: The email address is not valid!")
        self.reset_flask_g()

            # Cleanup
        delete_policy("pol_passthru")
        delete_policy("pol_multienroll")
        delete_policy("pol_validator")
        # Check that the user has no token
        toks = get_tokens(user=User("alice", "ldaprealm"), tokentype="email")
        self.assertEqual(0, len(toks))

    def test_06_max_token_policy(self):
        """
        There are 5 policies that can limit the number of tokens a user can have, which will deny
        enroll_via_multichallenge. 4 policies are checked via check_max_token_user:
        - max_token_per_user
        - max_active_token_per_user
        - {type}_max_token_per_user
        - {type_max_active_token_per_user
        And 1 via check_max_token_realm:
        - max_token_per_realm
        Test that each of these functions correctly deny the enrollment of a token.
        """
        self.setUp_user_realms()
        user = User("hans", "realm1")
        spass = "12"
        token1 = init_token({"type": "spass", "pin": spass}, user)
        self.assertTrue(token1.get_serial().startswith("PISP"))
        # Check that we do not have a failed audit entry if the policy is set
        set_policy("max_token_per_user", scope=SCOPE.ENROLL, action=f"{PolicyAction.MAXTOKENUSER}=1")
        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"user": user.login, "realm": user.realm, "pass": spass}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res)
            self.assertTrue(res.json.get("result").get("status"))
            self.assertTrue(res.json.get("result").get("value"))
            self.assertEqual(res.json.get("result").get("authentication"), "ACCEPT")
            self.assertNotIn("transaction_id", res.json.get("detail"))
            self.assertNotIn("multi_challenge", res.json.get("detail"))
        self.reset_flask_g()
        # Check that we have the proper log message (action_detail) in the audit
        audit_entry = self.find_most_recent_audit_entry(action='POST /validate/check')
        self.assertIsNotNone(audit_entry)
        self.assertFalse(audit_entry["action_detail"], audit_entry)
        self.assertEqual(audit_entry["authentication"], AUTH_RESPONSE.ACCEPT, audit_entry)
        self.assertEqual(audit_entry["success"], 1, audit_entry)
        delete_policy("max_token_per_user")

        set_policy("enroll_via_multichallenge", scope=SCOPE.AUTH,
                   action=f"{PolicyAction.ENROLL_VIA_MULTICHALLENGE}=hotp")

        set_policy("max_token_per_user", scope=SCOPE.ENROLL, action=f"{PolicyAction.MAXTOKENUSER}=1")
        self._authenticate_no_token_enrolled(user, spass)
        delete_policy("max_token_per_user")

        set_policy("max_active_token_per_user", scope=SCOPE.ENROLL, action=f"{PolicyAction.MAXACTIVETOKENUSER}=1")
        self._authenticate_no_token_enrolled(user, spass)
        delete_policy("max_active_token_per_user")

        set_policy("hotp_max_token_per_user", scope=SCOPE.ENROLL, action=f"{PolicyAction.MAXTOKENUSER}=0")
        self._authenticate_no_token_enrolled(user, spass)
        delete_policy("hotp_max_token_per_user")

        set_policy("max_token_per_realm", scope=SCOPE.ENROLL, action=f"{PolicyAction.MAXTOKENREALM}=1")
        self._authenticate_no_token_enrolled(user, spass)
        delete_policy("max_token_per_realm")

        # Test that the max token policies are not checked if there is no need to enroll a new token
        token2 = init_token({"type": "hotp", "genkey": True}, user)
        with mock.patch("privacyidea.api.lib.prepolicy.check_max_token_user") as mock_check_max_token_user, mock.patch(
                "privacyidea.api.lib.prepolicy.check_max_token_realm") as mock_check_max_token_realm:
            self._authenticate_no_token_enrolled(user, spass, check_audit=False)
            self.assertEqual(0, mock_check_max_token_user.call_count)
            self.assertEqual(0, mock_check_max_token_realm.call_count)
        # Check that we do not have a log message (action_detail) regarding the max tokens in the audit
        audit_entry = self.find_most_recent_audit_entry(action='POST /validate/check')
        self.assertIsNotNone(audit_entry)
        # An empty action_detail is None on Oracle
        self.assertFalse((audit_entry["action_detail"] or "").startswith("ERR303: The number of "), audit_entry)
        self.assertEqual(audit_entry["authentication"], AUTH_RESPONSE.ACCEPT, audit_entry)
        self.assertEqual(audit_entry["success"], 1, audit_entry)

        delete_policy("enroll_via_multichallenge")
        remove_token(token1.get_serial())
        remove_token(token2.get_serial())

    @ldap3mock.activate
    def test_07_enroll_TOTP_default_params(self):
        """
        Test that the correct system defaults are used for the token and in the enroll url.
        There are three possibilities: Use the system default (sha1, 30 seconds), set the defaults in the
        configurations, or use a user policy to enforce a specific hashlib and time step. The policy take
        precedence over the system defaults.
        """
        # Init LDAP
        ldap3mock.setLDAPDirectory(LDAPDirectory)
        # create realm
        set_realm("ldaprealm", resolvers=[{'name': "catchall"}])
        set_default_realm("ldaprealm")

        # set policies: passthru and enroll_via_multichallenge
        set_policy("policy", scope=SCOPE.AUTH,
                   action=f"{PolicyAction.PASSTHRU}=userstore,{PolicyAction.ENROLL_VIA_MULTICHALLENGE}=totp")

        def check_token_init(hashlib, time_step):
            # authenticate user via passthru triggers enrollment
            with self.app.test_request_context("/validate/check",
                                               method="POST",
                                               data={"user": "alice",
                                                     "pass": "alicepw"}):
                res = self.app.full_dispatch_request()
                self.assertTrue(res.status_code == 200, res)
                result = res.json.get("result")
                self.assertTrue(result.get("status"))
                self.assertFalse(result.get("value"))
                self.assertEqual(result.get("authentication"), "CHALLENGE")

                detail = res.json.get("detail")
                self.assertIn("image", detail)
                self.assertIn("link", detail)

                # check enroll url
                enroll_url = detail.get("link")
                if hashlib == "sha1":
                    self.assertNotIn("&algorithm", enroll_url)
                else:
                    self.assertIn(f"&algorithm={hashlib.upper()}", enroll_url)
                self.assertIn(f"&period={time_step}", enroll_url)

                # check token info
                serial = detail.get("serial")
                token = get_one_token(serial=serial)
                self.assertEqual(hashlib, token.get_tokeninfo(key="hashlib"))
                self.assertEqual(time_step, token.get_tokeninfo(key="timeStep"))

                token.delete_token()
            self.reset_flask_g()

        # System default
        check_token_init("sha1", "30")

        # Set system default to sha256 and 60 seconds
        set_privacyidea_config("totp.hashlib", "sha256", "public", "")
        set_privacyidea_config("totp.timeStep", "60", "public", "")
        check_token_init("sha256", "60")

        # Set user policy
        set_policy("user_policy", SCOPE.USER, {"totp_hashlib": "sha512", "totp_timestep": "30"})
        check_token_init("sha512", "30")
        delete_policy("user_policy")

        delete_policy("policy")

    def _authenticate_no_token_enrolled(self, user: User, otp, check_audit=True):
        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"user": user.login, "realm": user.realm, "pass": otp}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            data = res.json
            self.assertIn("result", data)
            self.assertTrue(data.get("result").get("status"))
            self.assertTrue(data.get("result").get("value"))
            self.assertEqual(data.get("result").get("authentication"), "ACCEPT")
            self.assertIn("detail", data)
            detail = data.get("detail")
            self.assertNotIn("transaction_id", detail)
            self.assertNotIn("multi_challenge", detail)
        self.reset_flask_g()
        if check_audit:
            # Check that we have the proper log message (action_detail) in the audit
            audit_entry = self.find_most_recent_audit_entry(action='POST /validate/check')
            self.assertIsNotNone(audit_entry)
            self.assertTrue(audit_entry["action_detail"].startswith("ERR303: The number of "), audit_entry)
            self.assertEqual(audit_entry["authentication"], AUTH_RESPONSE.ACCEPT, audit_entry)
            self.assertEqual(audit_entry["success"], 1, audit_entry)

    @ldap3mock.activate
    def test_08_enroll_smartphone_success(self):
        """
        Test one full authentication flow with the enrollment of a smartphone container using a template with the
        passthru policy.
            1. validate/check with username and password
                -> authentication accepted due to passthru policy
                -> container is created and registration data is contained in the response as multi challenge
                   the authentication is changed to challenge
            2. validate/polltransaction/{transaction_id}
                -> challenge status is still pending
            3. Finalize registration for the smartphone (mock)
            4. validate/polltransaction/{transaction_id}
                -> challenge status is now accept
            5. validate/check with username, empty password and transaction_id
                -> authentication accepted due to answered challenge for smartphone container
        """
        template_options = {"tokens": [{"type": "hotp", "genkey": True}, {"type": "totp", "genkey": True}]}
        create_container_template(container_type="smartphone", template_name="test", options=template_options)
        set_policy("enroll_via_multichallenge", scope=SCOPE.AUTH,
                   action={PolicyAction.ENROLL_VIA_MULTICHALLENGE: "smartphone",
                           PolicyAction.ENROLL_VIA_MULTICHALLENGE_TEMPLATE: "test",
                           PolicyAction.PASSTHRU: True})
        set_policy("registration", scope=SCOPE.CONTAINER, action={PolicyAction.CONTAINER_SERVER_URL: "https://pi.net/"})

        # Init LDAP
        ldap3mock.setLDAPDirectory(LDAPDirectory)
        logging.getLogger('privacyidea').setLevel(logging.DEBUG)
        # create realm
        set_realm("ldaprealm", resolvers=[{'name': "catchall"}])
        set_default_realm("ldaprealm")

        # Authenticate user via passthru
        with self.app.test_request_context('/validate/check', method='POST', data={"user": "alice", "pass": "alicepw"}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            self.assertTrue(result.get("status"))
            self.assertFalse(result.get("value"))
            self.assertEqual("CHALLENGE", result.get("authentication"))
            detail = res.json.get("detail")
            transaction_id = detail.get("transaction_id")
            self.assertIn("Please scan the QR code to register the container", detail.get("message"))
            # Get image and client_mode
            self.assertEqual(ClientMode.POLL, detail.get("client_mode"))
            # Check, that multi_challenge is also contained.
            challenge = detail.get("multi_challenge")[0]
            self.assertEqual(ClientMode.POLL, challenge.get("client_mode"))
            self.assertIn("image", detail)
            self.assertIn("link", detail)
            link = detail.get("link")
            self.assertTrue(link.startswith("pia://container"))
            # used default message
            self.assertIn("message", detail)
            self.assertIn("Please scan the QR code to register the container", detail.get("message"))
            serial = detail.get("serial")
            container = find_container_by_serial(serial)
            self.assertEqual("smartphone", container.type)
            self.assertEqual("poll", detail.get("client_mode"))
            # check that tokens for container are created
            tokens = container.tokens
            self.assertSetEqual({"totp", "hotp"}, {token.type for token in tokens})
        self.reset_flask_g()

        # Poll transaction
        with self.app.test_request_context(f"/validate/polltransaction/{transaction_id}", method='GET',
                                           data={"user": "alice"}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            self.assertTrue(result["status"])
            self.assertFalse(result["value"])
            self.assertEqual("pending", res.json["detail"].get("challenge_status"))
        self.reset_flask_g()

        # Mock smartphone finalizing the registration
        mock_smph = MockSmartphone()
        scope = "https://pi.net/container/register/finalize"
        # these are invalid values, but we mock the signature verification to evaluate to true anyway
        params = mock_smph.register_finalize("123456", datetime.datetime.now(), scope, container.serial)
        with mock.patch('privacyidea.lib.containerclass.verify_ecc',
                        return_value={"valid": True, "hash_algorithm": "SHA256"}):
            container.finalize_registration(params)

        # Poll transaction
        with self.app.test_request_context(f"/validate/polltransaction/{transaction_id}", method='GET',
                                           data={"user": "alice"}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            self.assertTrue(result["status"])
            self.assertTrue(result["value"])
            self.assertEqual("accept", res.json["detail"].get("challenge_status"))
        self.reset_flask_g()

        # Validate Check
        with self.app.test_request_context('/validate/check', method='POST', data={"user": "alice", "pass": "",
                                                                                   "transaction_id": transaction_id}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            self.assertTrue(result.get("status"))
            self.assertTrue(result.get("value"))
            self.assertEqual(AUTH_RESPONSE.ACCEPT, result.get("authentication"))
        self.reset_flask_g()

        # Cleanup
        delete_policy("enroll_via_multichallenge")
        delete_policy("registration")
        for token in container.tokens:
            remove_token(token.get_serial())
        delete_container_by_serial(serial)
        delete_container_template("test")

    @ldap3mock.activate
    def test_08b_enroll_smartphone_challenge_bound_to_owner(self):
        """
        The answered registration challenge only completes the authentication of the container owner.
        """
        create_container_template(container_type="smartphone", template_name="test",
                                  options={"tokens": [{"type": "hotp", "genkey": True}]})
        self.addCleanup(delete_container_template, "test")
        set_policy("enroll_via_multichallenge", scope=SCOPE.AUTH, user="alice",
                   action={PolicyAction.ENROLL_VIA_MULTICHALLENGE: "smartphone",
                           PolicyAction.ENROLL_VIA_MULTICHALLENGE_TEMPLATE: "test",
                           PolicyAction.PASSTHRU: True})
        self.addCleanup(delete_policy, "enroll_via_multichallenge")
        set_policy("registration", scope=SCOPE.CONTAINER, action={PolicyAction.CONTAINER_SERVER_URL: "https://pi.net/"})
        self.addCleanup(delete_policy, "registration")
        ldap3mock.setLDAPDirectory(LDAPDirectory)
        set_realm("ldaprealm", resolvers=[{'name': "catchall"}])
        set_realm("ldaprealm2", resolvers=[{'name': "catchall"}])
        self.addCleanup(delete_realm, "ldaprealm2")
        set_default_realm("ldaprealm")

        with self.app.test_request_context('/validate/check', method='POST', data={"user": "alice", "pass": "alicepw"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res.json)
            self.assertEqual(AUTH_RESPONSE.CHALLENGE, res.json["result"]["authentication"])
            transaction_id = res.json["detail"]["transaction_id"]
            serial = res.json["detail"]["serial"]
        self.reset_flask_g()
        container = find_container_by_serial(serial)
        self.addCleanup(self._delete_container_with_tokens, serial)

        mock_smph = MockSmartphone()
        params = mock_smph.register_finalize("123456", datetime.datetime.now(),
                                             "https://pi.net/container/register/finalize", serial)
        with mock.patch('privacyidea.lib.containerclass.verify_ecc',
                        return_value={"valid": True, "hash_algorithm": "SHA256"}):
            container.finalize_registration(params)

        for data in [{"user": "bob"}, {"user": "alice", "realm": "ldaprealm2"}]:
            with self.subTest(data=data):
                with self.app.test_request_context('/validate/check', method='POST',
                                                   data={**data, "pass": "", "transaction_id": transaction_id}):
                    res = self.app.full_dispatch_request()
                    self.assertFalse(res.json["result"]["value"], res.json)
                    self.assertEqual(AUTH_RESPONSE.REJECT, res.json["result"]["authentication"])
                self.reset_flask_g()
        self.assertEqual(1, len(get_challenges(serial=serial, transaction_id=transaction_id)))

        with self.app.test_request_context('/validate/check', method='POST', data={"user": "alice", "pass": "",
                                                                                   "transaction_id": transaction_id}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.json["result"]["value"], res.json)
            self.assertEqual(AUTH_RESPONSE.ACCEPT, res.json["result"]["authentication"])
            self.assertEqual(serial, res.json["detail"]["serial"])
        self.reset_flask_g()
        self.assertListEqual([], get_challenges(serial=serial, transaction_id=transaction_id))

        # The challenge can only be used once
        with self.app.test_request_context('/validate/check', method='POST', data={"user": "alice", "pass": "",
                                                                                   "transaction_id": transaction_id}):
            res = self.app.full_dispatch_request()
            self.assertFalse(res.json["result"]["value"], res.json)
        self.reset_flask_g()

    @ldap3mock.activate
    def test_08c_enroll_smartphone_template_change_pin_on_first_use(self):
        create_container_template(container_type="smartphone", template_name="test",
                                  options={"tokens": [{"type": "hotp", "genkey": True,
                                                       "change_pin_on_first_use": True},
                                                      {"type": "totp", "genkey": True}]})
        self.addCleanup(delete_container_template, "test")
        set_policy("enroll_via_multichallenge", scope=SCOPE.AUTH,
                   action={PolicyAction.ENROLL_VIA_MULTICHALLENGE: "smartphone",
                           PolicyAction.ENROLL_VIA_MULTICHALLENGE_TEMPLATE: "test",
                           PolicyAction.PASSTHRU: True})
        self.addCleanup(delete_policy, "enroll_via_multichallenge")
        set_policy("registration", scope=SCOPE.CONTAINER, action={PolicyAction.CONTAINER_SERVER_URL: "https://pi.net/"})
        self.addCleanup(delete_policy, "registration")
        ldap3mock.setLDAPDirectory(LDAPDirectory)
        set_realm("ldaprealm", resolvers=[{'name': "catchall"}])
        set_default_realm("ldaprealm")

        with self.app.test_request_context('/validate/check', method='POST', data={"user": "alice", "pass": "alicepw"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(AUTH_RESPONSE.CHALLENGE, res.json["result"]["authentication"], res.json)
            serial = res.json["detail"]["serial"]
        self.reset_flask_g()
        self.addCleanup(self._delete_container_with_tokens, serial)

        tokens = {token.get_tokentype(): token for token in find_container_by_serial(serial).get_tokens()}
        self.assertSetEqual({"hotp", "totp"}, set(tokens))
        self.assertTrue(tokens["hotp"].is_pin_change())
        self.assertIsNone(tokens["totp"].get_tokeninfo("next_pin_change"))

    @staticmethod
    def _delete_container_with_tokens(container_serial: str):
        for token in find_container_by_serial(container_serial).tokens:
            remove_token(token.get_serial())
        delete_container_by_serial(container_serial)

    @ldap3mock.activate
    def test_09_cancel_enroll_HOTP(self):
        # Init LDAP
        ldap3mock.setLDAPDirectory(LDAPDirectory)
        # create realm
        set_realm("ldaprealm", resolvers=[{'name': "catchall"}])
        set_default_realm("ldaprealm")

        # passthru + enroll a HOTP token via multichallenge, but make the enrollment optional so it can be cancelled
        set_policy("pol_passthru", scope=SCOPE.AUTH, action=PolicyAction.PASSTHRU)
        set_policy("pol_multienroll", scope=SCOPE.AUTH,
                   action="{0!s}=hotp".format(PolicyAction.ENROLL_VIA_MULTICHALLENGE))
        set_policy("pol_multienroll_optional", scope=SCOPE.AUTH,
                   action="{0!s}=true".format(PolicyAction.ENROLL_VIA_MULTICHALLENGE_OPTIONAL))

        # Authenticate via passthru, which triggers the enrollment challenge
        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"user": "alice",
                                                 "pass": "alicepw"}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            self.assertTrue(result.get("status"))
            self.assertFalse(result.get("value"))
            self.assertEqual("CHALLENGE", result.get("authentication"))
            detail = res.json.get("detail")
            transaction_id = detail.get("transaction_id")
            self.assertTrue(detail.get(PolicyAction.ENROLL_VIA_MULTICHALLENGE))
            self.assertTrue(detail.get(PolicyAction.ENROLL_VIA_MULTICHALLENGE_OPTIONAL))
            serial = detail.get("serial")
            self.assertTrue(serial)
        self.reset_flask_g()

        # The rollout token and the challenge exist before the cancellation
        self.assertEqual(1, len(get_tokens(serial=serial)))
        self.assertEqual(1, len(get_challenges(transaction_id=transaction_id)))

        # Cancel the enrollment instead of answering the challenge
        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"transaction_id": transaction_id,
                                                 "cancel_enrollment": True}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            self.assertTrue(result.get("status"))
            self.assertTrue(result.get("value"))
            self.assertIn("Cancelled enrollment via multichallenge", res.json.get("detail").get("message"))
        self.reset_flask_g()

        # The rollout token and the challenge have been removed
        self.assertEqual(0, len(get_tokens(serial=serial)))
        self.assertEqual(0, len(get_challenges(transaction_id=transaction_id)))

        # Cleanup
        delete_policy("pol_passthru")
        delete_policy("pol_multienroll")
        delete_policy("pol_multienroll_optional")

    @ldap3mock.activate
    def test_10_cancel_enroll_HOTP_not_allowed(self):
        # Init LDAP
        ldap3mock.setLDAPDirectory(LDAPDirectory)
        # create realm
        set_realm("ldaprealm", resolvers=[{'name': "catchall"}])
        set_default_realm("ldaprealm")

        # passthru + enroll a HOTP token via multichallenge, but without the optional flag the enrollment is mandatory
        set_policy("pol_passthru", scope=SCOPE.AUTH, action=PolicyAction.PASSTHRU)
        set_policy("pol_multienroll", scope=SCOPE.AUTH,
                   action="{0!s}=hotp".format(PolicyAction.ENROLL_VIA_MULTICHALLENGE))

        # Authenticate via passthru, which triggers the enrollment challenge
        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"user": "alice",
                                                 "pass": "alicepw"}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            self.assertEqual("CHALLENGE", result.get("authentication"))
            detail = res.json.get("detail")
            transaction_id = detail.get("transaction_id")
            self.assertTrue(detail.get(PolicyAction.ENROLL_VIA_MULTICHALLENGE))
            self.assertFalse(detail.get(PolicyAction.ENROLL_VIA_MULTICHALLENGE_OPTIONAL))
            serial = detail.get("serial")
        self.reset_flask_g()

        # Trying to cancel a mandatory enrollment is treated like a wrong OTP: REJECT, token and challenge stay
        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"transaction_id": transaction_id,
                                                 "cancel_enrollment": True}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            self.assertFalse(result.get("value"))
            self.assertEqual("REJECT", result.get("authentication"))
            self.assertIn("Failed to cancel enrollment", res.json.get("detail").get("message"))
        self.reset_flask_g()

        # The rollout token still exists because the enrollment was not cancelled
        self.assertEqual(1, len(get_tokens(serial=serial)))

        # Cleanup
        delete_policy("pol_passthru")
        delete_policy("pol_multienroll")
        remove_token(serial)

    @ldap3mock.activate
    def test_11_cancel_enroll_HOTP_rejects_other_user(self):
        ldap3mock.setLDAPDirectory(LDAPDirectory)
        set_realm("ldaprealm", resolvers=[{'name': "catchall"}])
        set_default_realm("ldaprealm")

        set_policy("pol_passthru", scope=SCOPE.AUTH, action=PolicyAction.PASSTHRU)
        set_policy("pol_multienroll", scope=SCOPE.AUTH,
                   action="{0!s}=hotp".format(PolicyAction.ENROLL_VIA_MULTICHALLENGE))
        set_policy("pol_multienroll_optional", scope=SCOPE.AUTH,
                   action="{0!s}=true".format(PolicyAction.ENROLL_VIA_MULTICHALLENGE_OPTIONAL))

        # alice starts her own optional enrollment and receives the transaction
        with self.app.test_request_context('/validate/check', method='POST',
                                           data={"user": "alice", "pass": "alicepw"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res)
            detail = res.json.get("detail")
            transaction_id = detail.get("transaction_id")
            serial = detail.get("serial")
        self.reset_flask_g()
        self.assertEqual(1, len(get_tokens(serial=serial)))

        # A cancellation that names a different user does not act on the enrollment: it is refused, the rollout
        # token stays, and no token is enrolled for the named user.
        with self.app.test_request_context('/validate/check', method='POST',
                                           data={"user": "bob", "transaction_id": transaction_id,
                                                 "cancel_enrollment": True}):
            res = self.app.full_dispatch_request()
            result = res.json.get("result")
            self.assertFalse(result.get("status"), res.json)
            self.assertNotEqual(AUTH_RESPONSE.ACCEPT, result.get("authentication"), res.json)
        self.reset_flask_g()
        self.assertEqual(1, len(get_tokens(serial=serial)))
        self.assertEqual(0, len(get_tokens(user=User("bob", "ldaprealm"))))
        auth_log_entries = assert_authentication_log(
            [AuthEventType.ENROLLMENT_TRIGGERED, AuthEventType.ENROLLMENT_CANCELED_FAIL], transaction_id=transaction_id,
            same_attempt=False)
        assert_authentication_log_entry(auth_log_entries[AuthEventType.ENROLLMENT_CANCELED_FAIL],
                                        user=User("bob", "ldaprealm"), transaction_id=transaction_id,
                                        endpoint='/validate/check')

        # The user the enrollment was created for can still cancel it
        with self.app.test_request_context('/validate/check', method='POST',
                                           data={"transaction_id": transaction_id, "cancel_enrollment": True}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res)
            self.assertTrue(res.json.get("result").get("value"), res.json)
        self.reset_flask_g()
        self.assertEqual(0, len(get_tokens(serial=serial)))

        delete_policy("pol_passthru")
        delete_policy("pol_multienroll")
        delete_policy("pol_multienroll_optional")

    @staticmethod
    def _remove_enrollments(user: User) -> None:
        for token in get_tokens(user=user):
            remove_token(token.get_serial())
        for container in get_all_containers(user=user)["containers"]:
            delete_container_by_serial(container.serial)

    def _cancel_enroll_with_user(self, enroll_type: str) -> None:
        """
        A cancellation that also names the user the enrollment was created for ends the login like one without the
        user: the authentication succeeds, and no new enrollment starts in the same response.
        """
        ldap3mock.setLDAPDirectory(LDAPDirectory)
        set_realm("ldaprealm", resolvers=[{'name': "catchall"}])
        set_default_realm("ldaprealm")
        alice = User("alice", "ldaprealm")
        self.addCleanup(self._remove_enrollments, alice)

        set_policy("pol_multienroll", scope=SCOPE.AUTH,
                   action={PolicyAction.PASSTHRU: True,
                           PolicyAction.ENROLL_VIA_MULTICHALLENGE: enroll_type,
                           PolicyAction.ENROLL_VIA_MULTICHALLENGE_OPTIONAL: True})
        self.addCleanup(delete_policy, "pol_multienroll")
        set_policy("registration", scope=SCOPE.CONTAINER, action={PolicyAction.CONTAINER_SERVER_URL: "https://pi.net/"})
        self.addCleanup(delete_policy, "registration")

        with self.app.test_request_context('/validate/check', method='POST', data={"user": "alice", "pass": "alicepw"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res)
            self.assertEqual(AUTH_RESPONSE.CHALLENGE, res.json["result"]["authentication"], res.json)
            detail = res.json["detail"]
            self.assertTrue(detail[PolicyAction.ENROLL_VIA_MULTICHALLENGE_OPTIONAL], detail)
            transaction_id = detail["transaction_id"]
            enrolled_serial = detail["serial"]
        self.reset_flask_g()

        with self.app.test_request_context('/validate/check', method='POST',
                                           data={"user": "alice", "transaction_id": transaction_id,
                                                 "cancel_enrollment": True}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res)
            result = res.json["result"]
            self.assertTrue(result["value"], res.json)
            self.assertEqual(AUTH_RESPONSE.ACCEPT, result["authentication"], res.json)
            detail = res.json["detail"]
            self.assertIn("Cancelled enrollment via multichallenge", detail["message"])
            self.assertNotIn("transaction_id", detail)
            self.assertNotIn(PolicyAction.ENROLL_VIA_MULTICHALLENGE, detail)
        self.reset_flask_g()

        # The cancelled enrollment is removed, and alice has no other token or container
        self.assertEqual(0, len(get_tokens(user=alice)))
        self.assertEqual(0, len(get_all_containers(user=alice)["containers"]))
        auth_log_entries = assert_authentication_log([AuthEventType.ENROLLMENT_TRIGGERED, AuthEventType.LOGIN_SUCCESS],
                                                     transaction_id=transaction_id)
        # The entry names the cancelled token or container
        assert_authentication_log_entry(auth_log_entries[AuthEventType.LOGIN_SUCCESS], user=alice,
                                        serials={enrolled_serial}, transaction_id=transaction_id,
                                        endpoint='/validate/check')

    @ldap3mock.activate
    def test_12_cancel_enroll_HOTP_with_user(self):
        self._cancel_enroll_with_user("hotp")

    @ldap3mock.activate
    def test_13_cancel_enroll_smartphone_with_user(self):
        self._cancel_enroll_with_user("smartphone")

    @ldap3mock.activate
    def test_14_false_cancel_enrollment_starts_enrollment(self):
        """
        Only a true value of cancel_enrollment makes a request a cancellation. A login with a false value starts the
        enrollment that the policy requires, like a login without the parameter.
        """
        ldap3mock.setLDAPDirectory(LDAPDirectory)
        set_realm("ldaprealm", resolvers=[{'name': "catchall"}])
        set_default_realm("ldaprealm")
        alice = User("alice", "ldaprealm")
        self.addCleanup(self._remove_enrollments, alice)
        set_policy("pol_multienroll", scope=SCOPE.AUTH,
                   action={PolicyAction.PASSTHRU: True, PolicyAction.ENROLL_VIA_MULTICHALLENGE: "hotp"})
        self.addCleanup(delete_policy, "pol_multienroll")

        for value in ["0", "false"]:
            with self.subTest(cancel_enrollment=value):
                with self.app.test_request_context('/validate/check', method='POST',
                                                   data={"user": "alice", "pass": "alicepw",
                                                         "cancel_enrollment": value}):
                    res = self.app.full_dispatch_request()
                    self.assertEqual(200, res.status_code, res)
                    result = res.json["result"]
                    self.assertFalse(result["value"], res.json)
                    self.assertEqual(AUTH_RESPONSE.CHALLENGE, result["authentication"], res.json)
                    detail = res.json["detail"]
                    self.assertEqual("hotp", detail["type"], detail)
                self.reset_flask_g()
                tokens = get_tokens(user=alice)
                self.assertEqual(1, len(tokens))
                self.assertEqual(detail["serial"], tokens[0].get_serial())
                self._remove_enrollments(alice)

    @ldap3mock.activate
    def test_15_cancel_expired_enrollment(self):
        """
        The cancellation of an enrollment whose challenge expired fails: the login is over, and the token stays, as
        after the cleanup of the challenge.
        """
        ldap3mock.setLDAPDirectory(LDAPDirectory)
        set_realm("ldaprealm", resolvers=[{'name': "catchall"}])
        set_default_realm("ldaprealm")
        alice = User("alice", "ldaprealm")
        self.addCleanup(self._remove_enrollments, alice)
        set_policy("pol_multienroll", scope=SCOPE.AUTH,
                   action={PolicyAction.PASSTHRU: True,
                           PolicyAction.ENROLL_VIA_MULTICHALLENGE: "hotp",
                           PolicyAction.ENROLL_VIA_MULTICHALLENGE_OPTIONAL: True})
        self.addCleanup(delete_policy, "pol_multienroll")

        with self.app.test_request_context('/validate/check', method='POST', data={"user": "alice", "pass": "alicepw"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res)
            self.assertEqual(AUTH_RESPONSE.CHALLENGE, res.json["result"]["authentication"], res.json)
            detail = res.json["detail"]
            transaction_id = detail["transaction_id"]
            serial = detail["serial"]
        self.reset_flask_g()
        force_expire_challenges(transaction_id)

        with self.app.test_request_context('/validate/check', method='POST',
                                           data={"transaction_id": transaction_id, "cancel_enrollment": 1}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res)
            result = res.json["result"]
            self.assertFalse(result["value"], res.json)
            self.assertEqual(AUTH_RESPONSE.REJECT, result["authentication"], res.json)
            self.assertIn("Failed to cancel enrollment via multichallenge", res.json["detail"]["message"])
        self.reset_flask_g()

        tokens = get_tokens(user=alice)
        self.assertEqual(1, len(tokens))
        self.assertEqual(serial, tokens[0].get_serial())
        auth_log_entries = assert_authentication_log([AuthEventType.ENROLLMENT_TRIGGERED,
                                                      AuthEventType.ENROLLMENT_CANCELED_FAIL],
                                                     transaction_id=transaction_id)
        assert_authentication_log_entry(auth_log_entries[AuthEventType.ENROLLMENT_CANCELED_FAIL], user=alice,
                                        serials={serial}, transaction_id=transaction_id, endpoint='/validate/check')

    @ldap3mock.activate
    def test_16_no_enrollment_for_unknown_user(self):
        """
        A user that the user store does not know and that passOnNoUser accepts gets no enrollment: the
        authentication succeeds, no token or container is created, and the response has no challenge. This holds
        for each enrollable type, in a realm that exists and in one that does not.
        """
        ldap3mock.setLDAPDirectory(LDAPDirectory)
        set_realm("ldaprealm", resolvers=[{'name': "catchall"}])
        set_default_realm("ldaprealm")
        set_policy("registration", scope=SCOPE.CONTAINER, action={PolicyAction.CONTAINER_SERVER_URL: "https://pi.net/"})
        self.addCleanup(delete_policy, "registration")
        self.addCleanup(delete_policy, "pol_multienroll")

        for enroll_type in ["hotp", "totp", "daypassword", "email", "sms", "push", "passkey", "smartphone"]:
            for realm in ["ldaprealm", "unknownrealm"]:
                with self.subTest(enroll_type=enroll_type, realm=realm):
                    set_policy("pol_multienroll", scope=SCOPE.AUTH,
                               action={PolicyAction.PASSONNOUSER: True,
                                       PolicyAction.ENROLL_VIA_MULTICHALLENGE: enroll_type,
                                       PolicyAction.ENROLL_VIA_MULTICHALLENGE_OPTIONAL: True})
                    token_count = len(get_tokens())
                    container_count = len(get_all_containers()["containers"])

                    with self.app.test_request_context('/validate/check', method='POST',
                                                       data={"user": "unknownuser", "realm": realm, "pass": "test"}):
                        res = self.app.full_dispatch_request()
                        self.assertEqual(200, res.status_code, res.json)
                        result = res.json["result"]
                        self.assertTrue(result["value"], res.json)
                        self.assertEqual(AUTH_RESPONSE.ACCEPT, result["authentication"], res.json)
                        detail = res.json.get("detail", {})
                        self.assertNotIn("transaction_id", detail)
                        self.assertNotIn("multi_challenge", detail)
                        self.assertNotIn(PolicyAction.ENROLL_VIA_MULTICHALLENGE, detail)
                    self.reset_flask_g()

                    self.assertEqual(token_count, len(get_tokens()))
                    self.assertEqual(container_count, len(get_all_containers()["containers"]))

    def _enrollment_challenge(self, kind: str, enrollment: bool = True) -> tuple[str, str, str]:
        """
        Create a challenge for a token or a container, and return the serial, the transaction id and the attempt id
        that the challenge data carries.

        :param kind: The owner of the token or container:

            - "token" and "container": no owner
            - "orphaned token": an owner whose user id the user store does not know
            - "token of a deleted resolver" and "container of a deleted resolver": an owner in a resolver that does
              not exist
            - "token of a user" and "container of a user": the user cornelius in realm1
            - "container started by another user": the user cornelius in realm1, but the challenge stores the user
              selfservice as the user who started the enrollment
        :param enrollment: True for the challenge of an optional enrollment via multichallenge, False for a challenge
            without enrollment data
        """
        realm_id = db.session.query(Realm).filter(Realm.name == self.realm1).one().id
        challenge_user = None
        if kind.startswith("container"):
            owner_parameters = {}
            if kind in ["container of a user", "container started by another user"]:
                owner_parameters = {"user": "cornelius", "realm": self.realm1}
                challenge_user = get_container_challenge_user(
                    User("selfservice" if kind == "container started by another user" else "cornelius", self.realm1))
            serial = init_container({"type": "smartphone", **owner_parameters})["container_serial"]
            self.addCleanup(lambda: [delete_container_by_serial(container.serial)
                                     for container in get_all_containers(serial=serial)["containers"]])
            if kind == "container of a deleted resolver":
                TokenContainerOwner(container_serial=serial, user_id="1000", resolver="deletedresolver",
                                    realm_id=realm_id).save()
            challenge_type = "container"
        else:
            owner = User("cornelius", self.realm1) if kind == "token of a user" else None
            token = init_token({"type": "hotp", "genkey": 1}, user=owner)
            serial = token.get_serial()
            self.addCleanup(lambda: [remove_token(remaining.get_serial()) for remaining in get_tokens(serial=serial)])
            owner_resolver = {"orphaned token": self.resolvername1,
                              "token of a deleted resolver": "deletedresolver"}.get(kind)
            if owner_resolver:
                TokenOwner(token_id=token.token.id, user_id="9999", resolver=owner_resolver,
                           realm_id=realm_id).save()
            challenge_type = "hotp"
        transaction_id = get_rand_digit_str(20)
        attempt_id = get_rand_digit_str(32)
        data = {"type": challenge_type, "attempt_id": attempt_id}
        if challenge_user:
            data["user"] = challenge_user
        if enrollment:
            data.update({PolicyAction.ENROLL_VIA_MULTICHALLENGE: True,
                         PolicyAction.ENROLL_VIA_MULTICHALLENGE_OPTIONAL: True})
        Challenge(serial=serial, transaction_id=transaction_id, data=data).save()
        return serial, transaction_id, attempt_id

    def _cancel_enrollment(self, transaction_id: str, user_parameters: dict) -> Response:
        """
        Send the cancellation of the enrollment with the given transaction id and return the response.
        """
        with self.app.test_request_context('/validate/check', method='POST',
                                           data={**user_parameters, "transaction_id": transaction_id,
                                                 "cancel_enrollment": "1"}):
            res = self.app.full_dispatch_request()
        self.reset_flask_g()
        return res

    def test_17_cancel_enrollment_without_owner(self):
        """
        The cancellation of an optional enrollment whose token or container has no owner in a user store fails,
        whether the request names a user or not. An owner that can not be resolved counts as no owner, and so does
        a container owner who is not the user that the container challenge stores. The token or container stays,
        and the response is a REJECT. The refused cancellation is logged as an attempt of its own.
        """
        self.setUp_user_realms()
        named_user = {"user": "cornelius", "realm": self.realm1}
        for kind in ["token", "container", "orphaned token", "token of a deleted resolver",
                     "container of a deleted resolver", "container started by another user"]:
            for user_parameters in [{}, named_user]:
                with self.subTest(kind=kind, user_parameters=user_parameters):
                    serial, transaction_id, attempt_id = self._enrollment_challenge(kind)

                    res = self._cancel_enrollment(transaction_id, user_parameters)
                    self.assertEqual(200, res.status_code, res.json)
                    result = res.json["result"]
                    self.assertFalse(result["value"], res.json)
                    self.assertEqual(AUTH_RESPONSE.REJECT, result["authentication"], res.json)
                    self.assertIn("Failed to cancel enrollment via multichallenge", res.json["detail"]["message"])

                    if kind.startswith("container"):
                        self.assertEqual(1, len(get_all_containers(serial=serial)["containers"]))
                    else:
                        self.assertEqual(1, len(get_tokens(serial=serial)))
                    entries = assert_authentication_log([AuthEventType.ENROLLMENT_CANCELED_FAIL],
                                                        transaction_id=transaction_id)
                    self.assertNotEqual(attempt_id, entries[AuthEventType.ENROLLMENT_CANCELED_FAIL].attempt_id)
                    # The entry is for the user the request names, not for an owner the request does not act for, so
                    # it names no serial either
                    assert_authentication_log_entry(entries[AuthEventType.ENROLLMENT_CANCELED_FAIL],
                                                    user=User("cornelius", self.realm1) if user_parameters else None,
                                                    transaction_id=transaction_id, endpoint='/validate/check')

    def test_18_cancel_enrollment_log_reason(self):
        """
        A refused cancellation logs a warning with its reason: the transaction has no challenge, or the token or
        container of the challenge has no owner in a user store. The warning for a missing owner is the same for a
        challenge of an enrollment and for a challenge without enrollment data.
        """
        self.setUp_user_realms()
        for case in ["unknown transaction", "enrollment without owner", "challenge without owner"]:
            with self.subTest(case=case):
                if case == "unknown transaction":
                    transaction_id = get_rand_digit_str(20)
                    expected_warning = (f"No challenge found for transaction_id {transaction_id}. The cancellation "
                                        f"is refused.")
                else:
                    _, transaction_id, _ = self._enrollment_challenge("token",
                                                                      enrollment=case == "enrollment without owner")
                    expected_warning = (f"The token or container of transaction_id {transaction_id} has no owner "
                                        f"that can be resolved in a user store. The cancellation is refused.")

                with self.assertLogs("privacyidea.api.validate", level=logging.WARNING) as captured:
                    res = self._cancel_enrollment(transaction_id, {})
                self.assertEqual(200, res.status_code, res.json)
                self.assertFalse(res.json["result"]["value"], res.json)
                self.assertIn(expected_warning, [record.getMessage() for record in captured.records])

    def test_19_cancel_enrollment_user_store_failure(self):
        """
        A user store that does not answer while the owner of the enrollment is resolved fails the cancellation with
        the error of the user store, as it fails every other request. This also applies to a user store that answers
        an empty login name for a failed request, as the HTTP resolver does. The authentication log records
        USER_STORE_UNAVAILABLE, which conditional access does not count, and the enrollment stays.
        """
        self.setUp_user_realms()
        user_store_error = ResolverError("The user store does not answer.")
        for kind, failure in [("token of a user", "error for the owner"),
                              ("container of a user", "error for the owner"),
                              ("token of a user", "empty login name"),
                              ("container of a user", "empty login name")]:
            for user_parameters in [{}, {"user": "cornelius", "realm": self.realm1}]:
                with self.subTest(kind=kind, failure=failure, user_parameters=user_parameters):
                    serial, transaction_id, _attempt_id = self._enrollment_challenge(kind)
                    with contextlib.ExitStack() as patches:
                        if failure == "empty login name":
                            # The user cache would answer the login name without asking the user store
                            flush_user_cache()
                            patches.enter_context(mock.patch.object(PasswdIdResolver, "getUsername", return_value=""))
                            patches.enter_context(mock.patch.object(PasswdIdResolver, "lookup_username",
                                                                    side_effect=user_store_error))
                        elif kind.startswith("token"):
                            patches.enter_context(mock.patch("privacyidea.lib.tokenclass.TokenClass.user",
                                                             new_callable=mock.PropertyMock,
                                                             side_effect=user_store_error))
                        else:
                            patches.enter_context(mock.patch("privacyidea.lib.container.User",
                                                             side_effect=user_store_error))
                        res = self._cancel_enrollment(transaction_id, user_parameters)
                    self.assertEqual(400, res.status_code, res.json)
                    self.assertEqual(907, res.json["result"]["error"]["code"], res.json)

                    if kind.startswith("container"):
                        self.assertEqual(1, len(get_all_containers(serial=serial)["containers"]))
                    else:
                        self.assertEqual(1, len(get_tokens(serial=serial)))
                    assert_authentication_log([AuthEventType.USER_STORE_UNAVAILABLE], transaction_id=transaction_id)

    def test_20_cancel_enrollment_owner_policies(self):
        """
        A cancellation ends the login of the owner of the enrollment, also when the request names no user. The
        conditional access gate and the policies authorized, api_key_required and auth_max_fail of the owner apply
        before the enrollment is removed: each restriction keeps the enrollment, and the request gets the error or
        the log entry of that restriction. Without such a restriction, the cancellation succeeds and is logged for
        the owner with the serial of the token. A refusal by the authorization policy is logged with the transaction
        of the request. A request without the API key that the owner needs gets no log entry, as every request.
        """
        self.setUp_user_realms()
        owner = User("cornelius", self.realm1)
        restriction_policies = {
            "authorization denied": (SCOPE.AUTHZ, {PolicyAction.AUTHORIZED: AUTHORIZED.DENY}),
            "API key required": (SCOPE.AUTHZ, {PolicyAction.APIKEY: True}),
            "authentication limit": (SCOPE.AUTHZ, {PolicyAction.AUTHMAXFAIL: "1/1h"})}
        # The status code, the error code, the message, and the event type and reasons of the log entry
        expected_refusals = {
            "owner locked": (200, None, "Authentication failed.", AuthEventType.USER_LOCKED, []),
            "authorization denied": (400, 401, "ERR401: User is not authorized to authenticate under these "
                                               "conditions.",
                                     AuthEventType.NOT_AUTHORIZED, [AuthEventReason.AUTHORIZATION_DENIED]),
            "API key required": (403, 303, "No valid API key was passed.", None, None),
            "authentication limit": (200, None, "Only 1 failed authentications per 1:00:00 allowed.",
                                     AuthEventType.NOT_AUTHORIZED, [AuthEventReason.AUTH_MAX_FAIL])}
        for restriction in ["none", "owner locked", "authorization denied", "API key required",
                            "authentication limit"]:
            for user_parameters in [{}, {"user": "cornelius", "realm": self.realm1}]:
                with self.subTest(restriction=restriction, user_parameters=user_parameters):
                    serial, transaction_id, _attempt_id = self._enrollment_challenge("token of a user")
                    if restriction == "owner locked":
                        lock_user(owner, 600)
                    elif restriction in restriction_policies:
                        scope, action = restriction_policies[restriction]
                        set_policy("pol_restriction", scope=scope, action=action, realm=self.realm1)
                    if restriction == "authentication limit":
                        # A failed authentication of the owner within the limit of the policy
                        with self.app.test_request_context('/validate/check', method='POST',
                                                           data={"user": "cornelius", "realm": self.realm1,
                                                                 "pass": "wrong"}):
                            self.assertFalse(self.app.full_dispatch_request().json["result"]["value"])
                        self.reset_flask_g()
                    try:
                        res = self._cancel_enrollment(transaction_id, user_parameters)
                    finally:
                        if restriction == "owner locked":
                            unlock_user_by_username("cornelius", self.realm1)
                        elif restriction in restriction_policies:
                            delete_policy("pol_restriction")

                    result = res.json["result"]
                    if restriction == "none":
                        self.assertEqual(200, res.status_code, res.json)
                        self.assertTrue(result["value"], res.json)
                        self.assertEqual(AUTH_RESPONSE.ACCEPT, result["authentication"], res.json)
                        self.assertEqual(0, len(get_tokens(serial=serial)))
                        entries = assert_authentication_log([AuthEventType.LOGIN_SUCCESS],
                                                            transaction_id=transaction_id)
                        assert_authentication_log_entry(entries[AuthEventType.LOGIN_SUCCESS], user=owner,
                                                        serials={serial}, transaction_id=transaction_id,
                                                        endpoint='/validate/check')
                        continue
                    status_code, error_code, message, event_type, reasons = expected_refusals[restriction]
                    self.assertEqual(status_code, res.status_code, res.json)
                    if error_code:
                        self.assertEqual((error_code, message), (result["error"]["code"], result["error"]["message"]),
                                         res.json)
                    else:
                        # The response keeps the message of the refusal, as for an authentication
                        self.assertEqual(AUTH_RESPONSE.REJECT, result["authentication"], res.json)
                        self.assertEqual(message, res.json["detail"]["message"], res.json)
                    self.assertEqual(1, len(get_tokens(serial=serial)))
                    entries = get_authentication_logs(transaction_ids=transaction_id)
                    if event_type is None:
                        self.assertEqual([], entries)
                    else:
                        self.assertEqual([(event_type, [str(reason) for reason in reasons], owner.uid)],
                                         [(entry.event_type, [row.reason for row in entry.reasons], entry.uid)
                                          for entry in entries])
                    if event_type is not None:
                        # The refusals of the cancellation by a policy name the token. The entry of the conditional
                        # access gate names no token on any endpoint.
                        self.assertEqual(None if restriction == "owner locked" else serial, entries[0].serial)

    def test_21_cancel_enrollment_serial_of_challenge_only(self):
        """
        A cancellation that names a serial acts only on the token or container of its challenge. Another serial is
        refused before the event handlers run, so neither the enrollment nor the named token changes. The serial of
        the challenge is accepted. A cancellation without a transaction id gets the error of the missing parameter,
        with or without a serial.
        """
        self.setUp_user_realms()
        other_token = init_token({"type": "spass", "pin": "test"}, user=User("selfservice", self.realm1))
        other_serial = other_token.get_serial()
        self.addCleanup(remove_token, other_serial)
        event_id = set_event("tokeninfo_on_check", event=["validate_check"], handlermodule="Token",
                             action="set tokeninfo", position="pre", options={"key": "touched", "value": "yes"})
        self.addCleanup(delete_event, event_id)

        for named_serial in ["other token", "unknown serial", "serial of the challenge"]:
            with self.subTest(named_serial=named_serial):
                serial, transaction_id, _attempt_id = self._enrollment_challenge("token of a user")
                request_serial = {"other token": other_serial, "unknown serial": "UNKNOWN0001",
                                  "serial of the challenge": serial}[named_serial]

                res = self._cancel_enrollment(transaction_id, {"serial": request_serial})
                if named_serial == "serial of the challenge":
                    self.assertEqual(200, res.status_code, res.json)
                    self.assertTrue(res.json["result"]["value"], res.json)
                    self.assertEqual(0, len(get_tokens(serial=serial)))
                else:
                    self.assertEqual(400, res.status_code, res.json)
                    self.assertEqual("ERR905: The serial does not match the enrollment.",
                                     res.json["result"]["error"]["message"], res.json)
                    self.assertEqual(1, len(get_tokens(serial=serial)))
                self.assertIsNone(get_one_token(serial=other_serial).get_tokeninfo("touched"))

        serial, _transaction_id, _attempt_id = self._enrollment_challenge("token of a user")
        for parameters in [{"serial": serial}, {}]:
            with self.subTest(without_transaction_id=parameters):
                with self.app.test_request_context('/validate/check', method='POST',
                                                   data={**parameters, "cancel_enrollment": "1"}):
                    res = self.app.full_dispatch_request()
                self.reset_flask_g()
                self.assertEqual(400, res.status_code, res.json)
                self.assertEqual("ERR905: Missing parameter: transaction_id", res.json["result"]["error"]["message"],
                                 res.json)
                self.assertEqual(1, len(get_tokens(serial=serial)))

    def test_22_container_owner_is_the_authenticated_user(self):
        """
        The smartphone container of an enrollment via multichallenge belongs to the user who passed the first step,
        with the same resolver. A cancellation that names the same login in another resolver of the realm is refused.
        If the user can not be assigned, no container is enrolled, and the authentication succeeds without an
        enrollment.
        """
        self.setUp_user_realms()
        save_resolver({"resolver": "resolver_second", "type": "passwdresolver", "fileName": PWFILE2})
        self.addCleanup(delete_resolver, "resolver_second")
        set_realm("realm_two_resolvers", [{"name": self.resolvername1, "priority": 1},
                                          {"name": "resolver_second", "priority": 2}])
        self.addCleanup(delete_realm, "realm_two_resolvers")
        second_user = User("cornelius", "realm_two_resolvers", "resolver_second")
        spass_token = init_token({"type": "spass", "pin": "secondpin"}, user=second_user)
        self.addCleanup(remove_token, spass_token.get_serial())
        set_policy("pol_multienroll", scope=SCOPE.AUTH,
                   action={PolicyAction.ENROLL_VIA_MULTICHALLENGE: "smartphone",
                           PolicyAction.ENROLL_VIA_MULTICHALLENGE_OPTIONAL: True})
        self.addCleanup(delete_policy, "pol_multienroll")
        set_policy("registration", scope=SCOPE.CONTAINER, action={PolicyAction.CONTAINER_SERVER_URL: "https://pi.net/"})
        self.addCleanup(delete_policy, "registration")
        first_step = {"user": "cornelius", "realm": "realm_two_resolvers", "resolver": "resolver_second",
                      "pass": "secondpin"}

        with self.app.test_request_context('/validate/check', method='POST', data=first_step):
            res = self.app.full_dispatch_request()
            self.assertEqual(AUTH_RESPONSE.CHALLENGE, res.json["result"]["authentication"], res.json)
            container_serial = res.json["detail"]["serial"]
            transaction_id = res.json["detail"]["transaction_id"]
        self.reset_flask_g()
        self.addCleanup(lambda: [delete_container_by_serial(container.serial)
                                 for container in get_all_containers(serial=container_serial)["containers"]])
        owners = find_container_by_serial(container_serial).get_users()
        self.assertEqual([("cornelius", "resolver_second")], [(owner.login, owner.resolver) for owner in owners])

        # The login without a resolver resolves to the first resolver of the realm, which is a different user
        res = self._cancel_enrollment(transaction_id, {"user": "cornelius", "realm": "realm_two_resolvers"})
        self.assertEqual(403, res.status_code, res.json)
        self.assertEqual(1, len(get_all_containers(serial=container_serial)["containers"]))
        res = self._cancel_enrollment(transaction_id, {})
        self.assertTrue(res.json["result"]["value"], res.json)
        self.assertEqual(0, len(get_all_containers(serial=container_serial)["containers"]))

        container_count = len(get_all_containers(ctype="smartphone")["containers"])
        with mock.patch("privacyidea.lib.containerclass.TokenContainerClass.add_user",
                        side_effect=UserError("The user can not be assigned.")):
            with self.app.test_request_context('/validate/check', method='POST', data=first_step):
                res = self.app.full_dispatch_request()
                self.assertTrue(res.json["result"]["value"], res.json)
                self.assertEqual(AUTH_RESPONSE.ACCEPT, res.json["result"]["authentication"], res.json)
                self.assertNotIn("multi_challenge", res.json.get("detail", {}))
            self.reset_flask_g()
        self.assertEqual(container_count, len(get_all_containers(ctype="smartphone")["containers"]))

    def test_23_complete_enrollment_owner_in_user_store(self):
        """
        The answer to an enrollment challenge completes the login only if the enrolled token has an owner in a user
        store. With an owner that the user store does not know, the answer by serial fails, and the authentication
        log records USER_UNKNOWN. The owner is checked before the authentication limits, so a reached limit does not
        change this result. If the user store answers an empty login name for a failed request, the answer fails with
        the error of the user store. If the user store answers the login name when it is asked again, the answer
        completes the login.
        """
        self.setUp_user_realms()
        cornelius = User("cornelius", self.realm1)
        self._remove_enrollments(cornelius)
        set_policy("pol_multienroll", scope=SCOPE.AUTH,
                   action={PolicyAction.PASSTHRU: True, PolicyAction.ENROLL_VIA_MULTICHALLENGE: "hotp"})
        self.addCleanup(delete_policy, "pol_multienroll")

        for owner_state in ["owner in a user store", "owner not in a user store",
                            "owner not in a user store, authentication limit reached", "user store does not answer",
                            "user store answers the second request"]:
            with self.subTest(owner_state=owner_state):
                with self.app.test_request_context('/validate/check', method='POST',
                                                   data={"user": "cornelius", "realm": self.realm1, "pass": "test"}):
                    res = self.app.full_dispatch_request()
                    self.assertEqual(AUTH_RESPONSE.CHALLENGE, res.json["result"]["authentication"], res.json)
                    serial = res.json["detail"]["serial"]
                    transaction_id = res.json["detail"]["transaction_id"]
                self.reset_flask_g()
                self.addCleanup(lambda s=serial: [remove_token(token.get_serial()) for token in get_tokens(serial=s)])
                token = get_one_token(serial=serial)
                otp = token.get_otp()[2]
                if owner_state.startswith("owner not in a user store"):
                    owner = db.session.query(TokenOwner).filter_by(token_id=token.token.id).one()
                    owner.user_id = "9999"
                    owner.save()

                with contextlib.ExitStack() as patches:
                    if owner_state.startswith("user store"):
                        # The user cache would answer the login name without asking the user store
                        flush_user_cache()
                        patches.enter_context(mock.patch.object(PasswdIdResolver, "getUsername", return_value=""))
                    if owner_state == "user store does not answer":
                        patches.enter_context(mock.patch.object(
                            PasswdIdResolver, "lookup_username",
                            side_effect=ResolverError("The user store does not answer.")))
                    elif owner_state == "user store answers the second request":
                        # As the HTTP resolver does for a failed first request
                        patches.enter_context(mock.patch.object(PasswdIdResolver, "lookup_username",
                                                                return_value="cornelius"))
                    if owner_state.endswith("authentication limit reached"):
                        patches.enter_context(mock.patch(
                            "privacyidea.api.validate.check_auth_time_limit",
                            return_value=AuthTimeLimitResult(False, AuthEventReason.AUTH_MAX_FAIL,
                                                             {"message": "Only 1 failed authentications per 1:00:00 "
                                                                         "allowed."})))
                    with self.app.test_request_context('/validate/check', method='POST',
                                                       data={"serial": serial, "pass": otp,
                                                             "transaction_id": transaction_id}):
                        res = self.app.full_dispatch_request()
                    self.reset_flask_g()
                result = res.json["result"]
                if owner_state in ["owner in a user store", "user store answers the second request"]:
                    self.assertTrue(result["value"], res.json)
                    self.assertEqual(AUTH_RESPONSE.ACCEPT, result["authentication"], res.json)
                elif owner_state == "user store does not answer":
                    self.assertEqual(400, res.status_code, res.json)
                    self.assertEqual(907, result["error"]["code"], res.json)
                    # The failed answer is a step of the attempt of the enrollment
                    assert_authentication_log([AuthEventType.ENROLLMENT_TRIGGERED,
                                               AuthEventType.USER_STORE_UNAVAILABLE], transaction_id=transaction_id)
                else:
                    self.assertFalse(result["value"], res.json)
                    self.assertEqual(AUTH_RESPONSE.REJECT, result["authentication"], res.json)
                    self.assertEqual("No user found for the token.", res.json["detail"]["message"], res.json)
                    # The refused answer is a step of the attempt of the enrollment. The entry keeps the resolver of
                    # the owner, but names no user id, because the user store does not know the owner.
                    entries = assert_authentication_log([AuthEventType.ENROLLMENT_TRIGGERED,
                                                         AuthEventType.USER_UNKNOWN], transaction_id=transaction_id)
                    assert_authentication_log_entry(entries[AuthEventType.USER_UNKNOWN],
                                                    user=User(resolver=self.resolvername1, realm=self.realm1),
                                                    serials={serial}, transaction_id=transaction_id,
                                                    endpoint='/validate/check')
                self._remove_enrollments(cornelius)

    def test_24_trigger_challenge_needs_user_or_serial(self):
        """
        Only /validate/check accepts a cancellation without a user, a serial or a credential id. On
        /validate/triggerchallenge, the parameter cancel_enrollment does not replace them, and no challenge is
        triggered.
        """
        self.setUp_user_realms()
        token = init_token({"type": "hotp", "genkey": 1, "pin": "test"}, user=User("cornelius", self.realm1))
        self.addCleanup(remove_token, token.get_serial())
        with self.app.test_request_context('/validate/triggerchallenge', method='POST',
                                           data={"cancel_enrollment": "1"}, headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertEqual(400, res.status_code, res.json)
            self.assertEqual("ERR905: You need to specify a serial, user or credential_id.",
                             res.json["result"]["error"]["message"], res.json)
        self.reset_flask_g()
        self.assertEqual([], get_challenges(serial=token.get_serial()))

    @smtpmock.activate
    def test_25_complete_email_enrollment_owner_in_user_store(self):
        """
        The last step of an email enrollment via multichallenge answers a further challenge with the OTP from the
        email. This challenge belongs to the same enrollment, so the answer by serial completes the login only if
        the token has an owner in a user store.
        """
        smtpmock.setdata(response={"cornelius@example.com": (200, "OK")})
        self.setUp_user_realms()
        cornelius = User("cornelius", self.realm1)
        self._remove_enrollments(cornelius)
        set_policy("pol_multienroll", scope=SCOPE.AUTH,
                   action={PolicyAction.PASSTHRU: True, PolicyAction.ENROLL_VIA_MULTICHALLENGE: "email"})
        self.addCleanup(delete_policy, "pol_multienroll")

        for owner_state in ["owner in a user store", "owner not in a user store"]:
            with self.subTest(owner_state=owner_state):
                with self.app.test_request_context('/validate/check', method='POST',
                                                   data={"user": "cornelius", "realm": self.realm1, "pass": "test"}):
                    res = self.app.full_dispatch_request()
                    self.assertEqual(AUTH_RESPONSE.CHALLENGE, res.json["result"]["authentication"], res.json)
                    serial = res.json["detail"]["serial"]
                    transaction_id = res.json["detail"]["transaction_id"]
                self.reset_flask_g()
                self.addCleanup(lambda s=serial: [remove_token(token.get_serial()) for token in get_tokens(serial=s)])

                # The email address creates the further challenge with the OTP, which belongs to the enrollment
                with self.app.test_request_context('/validate/check', method='POST',
                                                   data={"user": "cornelius", "realm": self.realm1,
                                                         "transaction_id": transaction_id,
                                                         "pass": "cornelius@example.com"}):
                    res = self.app.full_dispatch_request()
                    self.assertEqual(AUTH_RESPONSE.CHALLENGE, res.json["result"]["authentication"], res.json)
                    otp_transaction_id = res.json["detail"]["transaction_id"]
                self.reset_flask_g()
                otp_challenges = get_challenges(serial=serial, transaction_id=otp_transaction_id)
                self.assertEqual(1, len(otp_challenges))
                self.assertTrue(otp_challenges[0].get_data().get(PolicyAction.ENROLL_VIA_MULTICHALLENGE))

                token = get_one_token(serial=serial)
                otp = token._calc_otp(1)
                if owner_state == "owner not in a user store":
                    owner = db.session.query(TokenOwner).filter_by(token_id=token.token.id).one()
                    owner.user_id = "9999"
                    owner.save()

                with self.app.test_request_context('/validate/check', method='POST',
                                                   data={"serial": serial, "pass": otp,
                                                         "transaction_id": otp_transaction_id}):
                    res = self.app.full_dispatch_request()
                self.reset_flask_g()
                result = res.json["result"]
                if owner_state == "owner in a user store":
                    self.assertTrue(result["value"], res.json)
                    self.assertEqual(AUTH_RESPONSE.ACCEPT, result["authentication"], res.json)
                else:
                    self.assertFalse(result["value"], res.json)
                    self.assertEqual(AUTH_RESPONSE.REJECT, result["authentication"], res.json)
                    self.assertIn(AuthEventType.USER_UNKNOWN,
                                  [entry.event_type for entry in
                                   get_authentication_logs(transaction_ids=otp_transaction_id)])
                self._remove_enrollments(cornelius)
