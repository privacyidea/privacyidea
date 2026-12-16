# SPDX-FileCopyrightText: 2024 NetKnights GmbH <https://netknights.it>
# SPDX-License-Identifier: AGPL-3.0-or-later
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
from flask import g
from passlib.hash import argon2
from sqlalchemy import select
from testfixtures import Replace, test_datetime
from testfixtures import log_capture

from privacyidea.lib import _
from privacyidea.lib.applications.offline import REFILLTOKEN_LENGTH
from privacyidea.lib.authcache import _hash_password
from privacyidea.lib.challenge import get_challenges
from privacyidea.lib.conditional_access.authentication_event_types import AuthEventReason, AuthEventType
from privacyidea.lib.conditional_access.authentication_log import get_authentication_logs
from privacyidea.lib.config import (set_privacyidea_config,
                                    get_inc_fail_count_on_false_pin,
                                    delete_privacyidea_config, SYSCONF)
from privacyidea.lib.container import init_container, find_container_by_serial, create_container_template
from privacyidea.lib.error import Error
from privacyidea.lib.event import delete_event
from privacyidea.lib.event import set_event
from privacyidea.lib.machine import attach_token, detach_token
from privacyidea.lib.machineresolver import save_resolver as save_machine_resolver
from privacyidea.lib.policies.actions import PolicyAction
from privacyidea.lib.policy import SCOPE, set_policy, delete_policy, PolicyClass
from privacyidea.lib.radiusserver import add_radius
from privacyidea.lib.realm import set_realm, set_default_realm, delete_realm
from privacyidea.lib.resolver import save_resolver, get_resolver_list, delete_resolver
from privacyidea.lib.smsprovider.SMSProvider import set_smsgateway
from privacyidea.lib.token import (get_tokens, init_token, remove_token,
                                   reset_token, enable_token, revoke_token,
                                   get_one_token, set_realms)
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
from privacyidea.lib.serviceid import delete_serviceid, set_serviceid
from privacyidea.lib.users.internal_user_attributes import InternalUserAttributes
from privacyidea.lib.utils import AUTH_RESPONSE
from privacyidea.lib.utils import to_unicode
from privacyidea.models import (Token, Policy, Challenge, AuthCache, db, TokenOwner, Realm, CustomUserAttribute,
                                NodeName)
from privacyidea.models.utils import utc_now
from . import smtpmock, ldap3mock, radiusmock
from .base import MyApiTestCase, force_expire_challenges
from .test_lib_tokencontainer import MockSmartphone

from .api_validate_common import LDAPDirectory, OTPs, HOSTSFILE, DICT_FILE, setup_sms_gateway
from .authlog_utils import assert_authentication_log, clear_authentication_log


class MultiChallenge(MyApiTestCase):
    serial = "hotp1"

    """
    for test 3
    """

    server_private_key = rsa.generate_private_key(public_exponent=65537,
                                                  key_size=4096,
                                                  backend=default_backend())
    server_private_key_pem = to_unicode(server_private_key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.TraditionalOpenSSL,
        encryption_algorithm=serialization.NoEncryption()))
    server_public_key_pem = to_unicode(server_private_key.public_key().public_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PublicFormat.SubjectPublicKeyInfo))

    # We now allow white spaces in the firebase config name
    firebase_config_name = "my firebase config"

    smartphone_private_key = rsa.generate_private_key(public_exponent=65537,
                                                      key_size=4096,
                                                      backend=default_backend())
    smartphone_public_key = smartphone_private_key.public_key()
    smartphone_public_key_pem = to_unicode(smartphone_public_key.public_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PublicFormat.SubjectPublicKeyInfo))
    # The smartphone sends the public key in URLsafe and without the ----BEGIN header
    smartphone_public_key_pem_urlsafe = strip_pem_headers(smartphone_public_key_pem).replace("+", "-").replace("/", "_")
    serial_push = "PIPU001"

    def setUp(self):
        self.setUp_user_realms()

    def test_00_pin_change_via_validate_chalresp(self):
        # Test PIN change after challenge response authentication
        # Create policy change pin on first use
        set_policy("first_use", scope=SCOPE.ENROLL, action=PolicyAction.CHANGE_PIN_FIRST_USE)
        set_policy("via_validate", scope=SCOPE.AUTH, action=PolicyAction.CHANGE_PIN_VIA_VALIDATE)
        set_policy("hotp_chalresp", scope=SCOPE.AUTH, action="{0!s}=hotp".format(PolicyAction.CHALLENGERESPONSE))
        set_policy("enroll", scope=SCOPE.ADMIN, action=["enrollHOTP", PolicyAction.ENROLLPIN])

        with self.app.test_request_context('/token/init', method='POST',
                                           data={"user": "cornelius", "pin": "test",
                                                 "serial": self.serial, "otpkey": self.otpkey},
                                           headers={"Authorization": self.at}):
            res = self.app.full_dispatch_request()
            self.assertEqual(res.status_code, 200)
            result = res.json['result']
            self.assertTrue(result.get("value"))

        # 1st authentication creates a PIN change challenge via challenge response
        with self.app.test_request_context('/validate/check', method='POST',
                                           data={"user": "cornelius",
                                                 "pass": "test"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(res.status_code, 200)
            result = res.json['result']
            self.assertFalse(result.get("value"))
            details = res.json['detail']
            transaction_id = details.get("transaction_id")

        with self.app.test_request_context('/validate/check', method='POST',
                                           data={"user": "cornelius",
                                                 "pass": self.valid_otp_values[1],
                                                 "transaction_id": transaction_id}):
            res = self.app.full_dispatch_request()
            self.assertEqual(res.status_code, 200)
            result = res.json['result']
            details = res.json['detail']
            self.assertFalse(result.get("value"))
            transaction_id = details.get("transaction_id")
            self.assertEqual("Please enter a new PIN", details.get("message"))

        with self.app.test_request_context('/validate/check', method='POST',
                                           data={"user": "cornelius",
                                                 "pass": "newpin",
                                                 "transaction_id": transaction_id}):
            res = self.app.full_dispatch_request()
            self.assertEqual(res.status_code, 200)
            result = res.json['result']
            self.assertFalse(result.get("value"))
            details = res.json['detail']
            transaction_id = details.get("transaction_id")
            self.assertEqual("Please enter the new PIN again", details.get("message"))

        with self.app.test_request_context('/validate/check', method='POST',
                                           data={"user": "cornelius",
                                                 "pass": "newpin",
                                                 "transaction_id": transaction_id}):
            res = self.app.full_dispatch_request()
            self.assertEqual(res.status_code, 200)
            result = res.json['result']
            self.assertTrue(result.get("value"))
            details = res.json['detail']
            self.assertEqual("PIN successfully set.", details.get("message"))
            self.assertTrue(result.get("value"))

        # Now try to authenticate with the "newpin"
        with self.app.test_request_context('/validate/check', method='POST',
                                           data={"user": "cornelius",
                                                 "pass": "newpin{0!s}".format(self.valid_otp_values[2])}):
            res = self.app.full_dispatch_request()
            self.assertEqual(res.status_code, 200)
            result = res.json['result']
            self.assertTrue(result.get("value"))

        remove_token(self.serial)
        delete_policy("first_use")
        delete_policy("via_validate")
        delete_policy("hotp_chalresp")
        delete_policy("enroll")

    def test_01_pin_change_via_validate_single_shot(self):
        # Test PIN change after authentication with a single shot authentication
        # Create policy change pin on first use
        set_policy("first_use", scope=SCOPE.ENROLL, action=PolicyAction.CHANGE_PIN_FIRST_USE)
        set_policy("via_validate", scope=SCOPE.AUTH, action=PolicyAction.CHANGE_PIN_VIA_VALIDATE)
        set_policy("hotp_chalresp", scope=SCOPE.AUTH, action="{0!s}=hotp".format(PolicyAction.CHALLENGERESPONSE))
        set_policy("enroll", scope=SCOPE.ADMIN, action=["enrollHOTP", PolicyAction.ENROLLPIN])

        with self.app.test_request_context('/token/init', method='POST',
                                           data={"user": "cornelius", "pin": "test",
                                                 "serial": self.serial, "otpkey": self.otpkey},
                                           headers={"Authorization": self.at}):
            res = self.app.full_dispatch_request()
            self.assertEqual(res.status_code, 200)
            result = res.json['result']
            self.assertTrue(result.get("value"))

        # 1st authentication creates a PIN change challenge via challenge response
        with self.app.test_request_context('/validate/check', method='POST',
                                           data={"user": "cornelius",
                                                 "pass": "test{0!s}".format(self.valid_otp_values[1])}):
            res = self.app.full_dispatch_request()
            self.assertEqual(res.status_code, 200)
            result = res.json['result']
            self.assertFalse(result.get("value"))
            details = res.json['detail']
            transaction_id = details.get("transaction_id")
            self.assertEqual("Please enter a new PIN", details.get("message"))

        with self.app.test_request_context('/validate/check', method='POST',
                                           data={"user": "cornelius",
                                                 "pass": "newpin",
                                                 "transaction_id": transaction_id}):
            res = self.app.full_dispatch_request()
            self.assertEqual(res.status_code, 200)
            result = res.json['result']
            self.assertFalse(result.get("value"))
            details = res.json['detail']
            transaction_id = details.get("transaction_id")
            self.assertEqual("Please enter the new PIN again", details.get("message"))

        with self.app.test_request_context('/validate/check', method='POST',
                                           data={"user": "cornelius",
                                                 "pass": "newpin",
                                                 "transaction_id": transaction_id}):
            res = self.app.full_dispatch_request()
            self.assertEqual(res.status_code, 200)
            result = res.json['result']
            self.assertTrue(result.get("value"))
            details = res.json['detail']
            self.assertEqual("PIN successfully set.", details.get("message"))
            self.assertTrue(result.get("value"))

        # Now try to authenticate with the "newpin"
        with self.app.test_request_context('/validate/check', method='POST',
                                           data={"user": "cornelius",
                                                 "pass": "newpin{0!s}".format(self.valid_otp_values[2])}):
            res = self.app.full_dispatch_request()
            self.assertEqual(res.status_code, 200)
            result = res.json['result']
            self.assertTrue(result.get("value"))

        remove_token(self.serial)
        delete_policy("first_use")
        delete_policy("via_validate")
        delete_policy("hotp_chalresp")
        delete_policy("enroll")

    def test_01b_pin_change_repeat_mismatch_rejects(self):
        """
        During the PIN-change-via-validate flow, entering a different PIN
        at the confirmation step is rejected with "PINs do not match" and
        the token's PIN is left unchanged.
        """
        set_policy("first_use", scope=SCOPE.ENROLL, action=PolicyAction.CHANGE_PIN_FIRST_USE)
        set_policy("via_validate", scope=SCOPE.AUTH, action=PolicyAction.CHANGE_PIN_VIA_VALIDATE)
        set_policy("hotp_chalresp", scope=SCOPE.AUTH,
                   action=f"{PolicyAction.CHALLENGERESPONSE}=hotp")
        set_policy("enroll", scope=SCOPE.ADMIN,
                   action=["enrollHOTP", PolicyAction.ENROLLPIN])

        with self.app.test_request_context('/token/init', method='POST',
                                           data={"user": "cornelius", "pin": "test",
                                                 "serial": self.serial, "otpkey": self.otpkey},
                                           headers={"Authorization": self.at}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code)
            self.assertTrue(res.json['result'].get("value"))

        # PIN-only -> OTP challenge.
        with self.app.test_request_context('/validate/check', method='POST',
                                           data={"user": "cornelius", "pass": "test"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code)
            transaction_id = res.json['detail'].get("transaction_id")

        # Answer OTP -> "Please enter a new PIN".
        with self.app.test_request_context('/validate/check', method='POST',
                                           data={"user": "cornelius",
                                                 "pass": self.valid_otp_values[1],
                                                 "transaction_id": transaction_id}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code)
            self.assertEqual("Please enter a new PIN",
                             res.json['detail'].get("message"))
            transaction_id = res.json['detail'].get("transaction_id")

        # Submit first candidate PIN -> "Please enter the new PIN again".
        with self.app.test_request_context('/validate/check', method='POST',
                                           data={"user": "cornelius",
                                                 "pass": "newpin",
                                                 "transaction_id": transaction_id}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code)
            self.assertEqual("Please enter the new PIN again",
                             res.json['detail'].get("message"))
            transaction_id = res.json['detail'].get("transaction_id")

        # Submit a DIFFERENT second PIN -> mismatch rejection.
        with self.app.test_request_context('/validate/check', method='POST',
                                           data={"user": "cornelius",
                                                 "pass": "differentpin",
                                                 "transaction_id": transaction_id}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res.json)
            self.assertFalse(res.json['result'].get("value"), res.json)
            self.assertEqual("PINs do not match",
                             res.json['detail'].get("message"), res.json)

        # The new PIN was NOT applied: the token still has the original PIN.
        # Auth with "newpin" must NOT succeed.
        with self.app.test_request_context('/validate/check', method='POST',
                                           data={"user": "cornelius",
                                                 "pass": f"newpin{self.valid_otp_values[2]}"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res.json)
            self.assertFalse(res.json['result'].get("value"), res.json)

        remove_token(self.serial)
        delete_policy("first_use")
        delete_policy("via_validate")
        delete_policy("hotp_chalresp")
        delete_policy("enroll")

    def test_02_challenge_text_header(self):
        # Test PIN change after authentication with a single shot authentication
        # Create policy change pin on first use
        set_policy("first_use", scope=SCOPE.ENROLL, action=PolicyAction.CHANGE_PIN_FIRST_USE)
        set_policy("via_validate", scope=SCOPE.AUTH, action=PolicyAction.CHANGE_PIN_VIA_VALIDATE)
        set_policy("hotp_chalresp", scope=SCOPE.AUTH, action="{0!s}=hotp".format(PolicyAction.CHALLENGERESPONSE))
        challenge_header = "Choose one: <ul>"
        set_policy("challenge_header", scope=SCOPE.AUTH,
                   action="{0!s}={1!s}".format(PolicyAction.CHALLENGETEXT_HEADER, challenge_header))
        set_policy("enroll", scope=SCOPE.ADMIN, action=["enrollHOTP", PolicyAction.ENROLLPIN])

        with self.app.test_request_context('/token/init', method='POST',
                                           data={"user": "cornelius", "pin": "test",
                                                 "serial": self.serial, "otpkey": self.otpkey},
                                           headers={"Authorization": self.at}):
            res = self.app.full_dispatch_request()
            self.assertEqual(res.status_code, 200)
            result = res.json['result']
            self.assertTrue(result.get("value"))

        # 1st authentication creates a PIN change challenge via challenge response
        with self.app.test_request_context('/validate/check', method='POST',
                                           data={"user": "cornelius",
                                                 "pass": "test{0!s}".format(self.valid_otp_values[1])}):
            res = self.app.full_dispatch_request()
            self.assertEqual(res.status_code, 200)
            result = res.json['result']
            self.assertFalse(result.get("value"))
            details = res.json['detail']
            # check that the challenge header is contained in the message
            self.assertEqual("{0!s}<li>Please enter a new PIN</li>\n".format(challenge_header),
                             details.get("message"))

        remove_token(self.serial)
        delete_policy("first_use")
        delete_policy("via_validate")
        delete_policy("hotp_chalresp")
        delete_policy("challenge_header")
        delete_policy("enroll")

    def test_03_preferred_client_mode(self):
        REGISTRATION_URL = "http://test/ttype/push"
        TTL = "10"

        # set policy
        from privacyidea.lib.tokens.pushtoken import POLL_ONLY
        set_policy("push2", scope=SCOPE.ENROLL,
                   action="{0!s}={1!s},{2!s}={3!s},{4!s}={5!s}".format(
                       PushAction.FIREBASE_CONFIG, POLL_ONLY,
                       PushAction.REGISTRATION_URL, REGISTRATION_URL,
                       PushAction.TTL, TTL))

        pin = "otppin"
        # create push token for user with PIN
        # 1st step
        with self.app.test_request_context('/token/init',
                                           method='POST',
                                           data={"type": "push",
                                                 "pin": pin,
                                                 "user": "selfservice",
                                                 "realm": self.realm1,
                                                 "serial": self.serial_push,
                                                 "genkey": 1},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertEqual(res.status_code, 200)
            detail = res.json.get("detail")
            serial = detail.get("serial")
            enrollment_credential = detail.get("enrollment_credential")

        # 2nd step: as performed by the smartphone
        with self.app.test_request_context('/ttype/push',
                                           method='POST',
                                           data={"enrollment_credential": enrollment_credential,
                                                 "serial": serial,
                                                 "pubkey": self.smartphone_public_key_pem_urlsafe,
                                                 "fbtoken": "firebaseT"}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)

        # create hotp token for the user with same PIN
        init_token({"serial": "CR2A",
                    "type": "hotp",
                    "otpkey": "31323334353637383930313233343536373839AA",
                    "pin": pin}, user=User("selfservice", self.realm1))
        set_policy("test49", scope=SCOPE.AUTH,
                   action="{0!s}=hotp totp, {1!s}=  poll   webauthn ".format(
                       PolicyAction.CHALLENGERESPONSE, PolicyAction.PREFERREDCLIENTMODE))

        # authenticate with PIN to trigger challenge-response
        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"user": "selfservice",
                                                 "realm": self.realm1,
                                                 "pass": pin}):
            res = self.app.full_dispatch_request()
            self.assertEqual(res.status_code, 200)
            detail = res.json.get("detail")
            self.assertEqual(detail.get("preferred_client_mode"), 'poll', detail)

        delete_policy("test49")
        delete_policy("push2")
        remove_token(serial)
        remove_token("CR2A")

    def test_04_preferred_client_mode_default(self):
        OTPKEY2 = "31323334353637383930313233343536373839"
        user = User("multichal", self.realm1)
        pin = "test49"
        init_token({"serial": "CR2AAA",
                    "type": "hotp",
                    "otpkey": OTPKEY2,
                    "pin": pin}, user)
        init_token({"serial": "CR2B",
                    "type": "hotp",
                    "otpkey": self.otpkey,
                    "pin": pin}, user)
        set_policy("test49", scope=SCOPE.AUTH, action="{0!s}=hotp".format(
            PolicyAction.CHALLENGERESPONSE))

        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"user": "multichal",
                                                 "realm": self.realm1,
                                                 "pass": pin}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            self.assertEqual(result.get("value"), False)
            detail = res.json.get("detail")
            self.assertEqual(detail.get("preferred_client_mode"), 'interactive')

        delete_policy("test49")
        remove_token("CR2AAA")
        remove_token("CR2B")

    def test_05_preferred_client_mode_no_accepted_values(self):
        self.setUp_user_realms()
        OTPKEY2 = "31323334353637383930313233343536373839"
        user = User("multichal", self.realm1)
        pin = "test49"
        init_token({"serial": "CR2AAA",
                    "type": "hotp",
                    "otpkey": OTPKEY2,
                    "pin": pin}, user)
        init_token({"serial": "CR2B",
                    "type": "hotp",
                    "otpkey": self.otpkey,
                    "pin": pin}, user)
        set_policy("test49", scope=SCOPE.AUTH, action=f"{PolicyAction.CHALLENGERESPONSE}=hotp")
        # both tokens will be a valid challenge response token!
        set_policy("test", scope=SCOPE.AUTH, action=f"{PolicyAction.PREFERREDCLIENTMODE}=wrong falsch Chigau sbagliato")

        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"user": "multichal",
                                                 "realm": self.realm1,
                                                 "pass": pin}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            detail = res.json.get("detail")
            self.assertEqual(detail.get("preferred_client_mode"), 'interactive')

        delete_policy("test49")
        delete_policy("test")
        remove_token("CR2AAA")
        remove_token("CR2B")

    def test_06_preferred_client_mode_for_user(self):
        """
        Test that the preferred token type is set for the user in validate check after a successful authentication.
        In second authentication the preferred token type is used to set the preferred client mode.
        """
        REGISTRATION_URL = "http://test/ttype/push"
        TTL = "10"
        user = User("selfservice", self.realm1)

        # set policy
        set_policy("push", scope=SCOPE.ENROLL, action=f"{PushAction.FIREBASE_CONFIG}={POLL_ONLY},"
                                                      f"{PushAction.REGISTRATION_URL}={REGISTRATION_URL},"
                                                      f"{PushAction.TTL}={TTL}")

        pin = "otppin"
        # create push token for user with PIN
        # 1st step
        with self.app.test_request_context('/token/init',
                                           method='POST',
                                           data={"type": "push", "pin": pin, "user": "selfservice",
                                                 "realm": self.realm1, "serial": self.serial_push, "genkey": True},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertEqual(res.status_code, 200)
            detail = res.json.get("detail")
            serial = detail.get("serial")
            enrollment_credential = detail.get("enrollment_credential")
        # 2nd step: as performed by the smartphone
        with self.app.test_request_context('/ttype/push',
                                           method='POST',
                                           data={"enrollment_credential": enrollment_credential, "serial": serial,
                                                 "pubkey": self.smartphone_public_key_pem_urlsafe,
                                                 "fbtoken": "firebaseT"}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)

        # create hotp token for the user with same PIN
        hotp = init_token({"type": "hotp", "genkey": True, "pin": pin}, user=user)

        # set policy for challenge response and client mode per user
        set_policy("auth", scope=SCOPE.AUTH,
                   action=f"{PolicyAction.CHALLENGERESPONSE}=hotp totp, {PolicyAction.CLIENT_MODE_PER_USER}")

        # ---- auth with PUSH ----
        # authenticate with PIN to trigger challenge-response: first auth, custom user attribute not set
        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"user": "selfservice", "realm": self.realm1, "pass": pin}):
            res = self.app.full_dispatch_request()
            self.assertEqual(res.status_code, 200)
            detail = res.json.get("detail")
            transaction_id = detail.get("transaction_id")
            # custom user attribute not set yet: use default
            self.assertEqual("interactive", detail.get("preferred_client_mode"))

        # answer challenge: custom user attribute shall be set
        # We do poll only, so we need to poll
        timestamp = datetime.datetime.now(timezone.utc).isoformat()
        sign_string = f"{serial}|{timestamp}"
        sig = self.smartphone_private_key.sign(sign_string.encode('utf8'), padding.PKCS1v15(), hashes.SHA256())
        # now check that we receive the challenge when polling
        with self.app.test_request_context('/ttype/push',
                                           method='GET',
                                           query_string={"serial": serial,
                                                         "timestamp": timestamp,
                                                         "signature": b32encode(sig)}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            nonce = result.get("value")[0].get("nonce")
        # Answer challenge
        sign_string = f"{nonce}|{serial}"
        sig = self.smartphone_private_key.sign(sign_string.encode('utf8'), padding.PKCS1v15(), hashes.SHA256())
        with self.app.test_request_context('/ttype/push',
                                           method='POST',
                                           query_string={"serial": serial,
                                                         "timestamp": timestamp,
                                                         "signature": b32encode(sig)}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
        # finalize authentication: custom user attribute shall be set here for the next authentication
        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"user": "selfservice", "realm": self.realm1,
                                                 "pass": "", "transaction_id": transaction_id},
                                           headers={"user_agent": "privacyidea-cp/2.0"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(res.status_code, 200)
            preferred_token_types = user.internal_attributes.get(
                InternalUserAttributes.LAST_USED_TOKEN, {}).get("privacyidea-cp")
            self.assertEqual("push", preferred_token_types)

        # authenticate with PIN to trigger challenge-response: second auth, custom user attribute set
        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"user": "selfservice", "realm": self.realm1, "pass": pin},
                                           headers={"user_agent": "privacyidea-cp/2.0"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(res.status_code, 200)
            detail = res.json.get("detail")
            # custom user attribute set from last auth to poll
            self.assertEqual("poll", detail.get("preferred_client_mode"))

        # ---- Auth from another application ----
        # authenticate from another application: custom user attribute not set, use default
        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"user": "selfservice", "realm": self.realm1, "pass": pin},
                                           headers={"user_agent": "privacyIDEA-Keycloak"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(res.status_code, 200)
            detail = res.json.get("detail")
            # custom user attribute not set for this application: use default
            self.assertEqual("interactive", detail.get("preferred_client_mode"))

        # ---- Auth with HOTP ----
        # authenticate with another token (hotp): trigger challenge
        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"user": "selfservice", "realm": self.realm1, "pass": pin},
                                           headers={"user_agent": "privacyidea-cp/2.0"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(res.status_code, 200)
            detail = res.json.get("detail")
            transaction_id = detail.get("transaction_id")
            # custom user attribute set from last auth to poll
            self.assertEqual("poll", detail.get("preferred_client_mode"))
        # finish authentication with hotp token
        _, _, otp, _ = hotp.get_otp()
        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"user": "selfservice", "realm": self.realm1, "pass": otp,
                                                 "transaction_id": transaction_id},
                                           headers={"user_agent": "privacyidea-cp/2.0"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(res.status_code, 200)
            # custom user attribute changed to interactive
            preferred_token_types = user.internal_attributes.get(
                InternalUserAttributes.LAST_USED_TOKEN, {}).get("privacyidea-cp")
            self.assertEqual("hotp", preferred_token_types)
        # authenticate with PIN to trigger challenge-response: second auth, custom user attribute set
        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"user": "selfservice", "realm": self.realm1, "pass": pin},
                                           headers={"user_agent": "privacyidea-cp/2.0"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(res.status_code, 200)
            detail = res.json.get("detail")
            # custom user attribute set from last auth to poll
            self.assertEqual("interactive", detail.get("preferred_client_mode"))

        delete_policy("auth")
        delete_policy("push")
        remove_token(serial)
        hotp.delete_token()

    def test_07_preferred_client_mode_for_user_sms(self):
        """
        Test that the preferred token type is set for the user in validate check after a successful authentication with
        sms token.
        """
        user = User("selfservice", self.realm1)
        pin = "1234"

        # create sms and totp token for the user with same PIN
        sms = init_token({"type": "sms", "genkey": True, "phone": "123456", "pin": pin}, user=user)
        totp = init_token({"type": "totp", "genkey": True, "pin": pin}, user=user)

        # set policy for challenge response and client mode per user
        set_policy("auth", scope=SCOPE.AUTH,
                   action=f"{PolicyAction.CHALLENGERESPONSE}=hotp totp sms, {PolicyAction.CLIENT_MODE_PER_USER}")

        # authenticate with PIN to trigger challenge-response: first auth, custom user attribute not set
        with mock.patch.object(SmsTokenClass, '_send_sms', return_value=(True, "SMS sent successfully")):
            with self.app.test_request_context('/validate/check',
                                               method='POST',
                                               data={"user": "selfservice", "realm": self.realm1, "pass": pin}):
                res = self.app.full_dispatch_request()
                self.assertEqual(res.status_code, 200)
                detail = res.json.get("detail")
                transaction_id = detail.get("transaction_id")
                # custom user attribute not set yet: use default
                self.assertEqual("interactive", detail.get("preferred_client_mode"))

            # answer challenge with sms otp: custom user attribute shall be set
            with self.app.test_request_context('/validate/check',
                                               method='POST',
                                               data={"user": "selfservice", "realm": self.realm1,
                                                     "pass": sms.get_otp()[2], "transaction_id": transaction_id},
                                               headers={"user_agent": "privacyidea-cp/2.0"}):
                res = self.app.full_dispatch_request()
                self.assertEqual(res.status_code, 200)
                preferred_token_types = user.internal_attributes.get(
                    InternalUserAttributes.LAST_USED_TOKEN, {}).get("privacyidea-cp")
                self.assertEqual("sms", preferred_token_types)

            # authenticate with PIN to trigger challenge-response: second auth, custom user attribute set
            with self.app.test_request_context('/validate/check',
                                               method='POST',
                                               data={"user": "selfservice", "realm": self.realm1, "pass": pin},
                                               headers={"user_agent": "privacyidea-cp/2.0"}):
                res = self.app.full_dispatch_request()
                self.assertEqual(res.status_code, 200)
                detail = res.json.get("detail")
                # custom user attribute set from last auth to interactive
                self.assertEqual("interactive", detail.get("preferred_client_mode"))

        delete_policy("auth")
        sms.delete_token()
        totp.delete_token()


class PinChangeViaValidateTestCase(MyApiTestCase):
    """
    The PIN change via /validate/check: after an authentication with a due PIN change, the new PIN is entered in
    answer to a first challenge and confirmed in answer to a second one.
    """
    serial = "PINCHANGE1"
    other_serial = "PINCHANGE2"

    def setUp(self) -> None:
        super().setUp()
        self.setUp_user_realms()
        token = init_token({"type": "hotp", "serial": self.serial, "otpkey": self.otpkey, "pin": "test"},
                           user=User("cornelius", self.realm1))
        token.set_next_pin_change(diff="-1d")
        set_policy("via_validate", scope=SCOPE.AUTH, action=PolicyAction.CHANGE_PIN_VIA_VALIDATE)
        clear_authentication_log()

    def tearDown(self) -> None:
        delete_policy("via_validate")
        for serial in (self.serial, self.other_serial):
            if get_tokens(serial=serial):
                remove_token(serial)
        clear_authentication_log()
        super().tearDown()

    def _check(self, password: str, transaction_id: str | None = None, user: str = "cornelius",
               service_id: str | None = None, serial: str | None = None, status_code: int = 200) -> dict:
        """Send /validate/check with the user, or with the serial if one is given."""
        data = {"serial": serial} if serial else {"user": user, "realm": self.realm1}
        data["pass"] = password
        if transaction_id:
            data["transaction_id"] = transaction_id
        if service_id:
            data["service_id"] = service_id
        with self.app.test_request_context("/validate/check", method="POST", data=data):
            # The tests share one app context, and /validate/check comes without a logged in user
            g.pop("logged_in_user", None)
            response = self.app.full_dispatch_request()
        self.assertEqual(status_code, response.status_code, response.json)
        return response.json

    def _enter_new_pin(self, new_pin: str = "newpin1", otp_index: int = 0,
                       serial: str | None = None) -> tuple[str, str]:
        """Authenticate and enter the new PIN. Returns the transaction IDs of both challenges."""
        result = self._check("test" + self.valid_otp_values[otp_index], serial=serial)
        self.assertEqual("Please enter a new PIN", result["detail"]["message"], result)
        first = result["detail"]["transaction_id"]
        result = self._check(new_pin, first, serial=serial)
        self.assertEqual("Please enter the new PIN again", result["detail"]["message"], result)
        return first, result["detail"]["transaction_id"]

    def _pin_is(self, pin: str) -> bool:
        return get_one_token(serial=self.serial).token.check_pin(pin)

    def _restart_pin_change(self) -> None:
        """Set the PIN back to "test" and make the PIN change due again."""
        token = get_one_token(serial=self.serial)
        token.set_pin("test")
        token.set_next_pin_change(diff="-1d")

    def _assert_last_log_entry(self, event_type: AuthEventType, reason: AuthEventReason | None,
                               serial: str | None) -> None:
        entry = get_authentication_logs()[-1]
        self.assertEqual(str(event_type), entry.event_type)
        self.assertEqual([str(reason)] if reason else [], [row.reason for row in entry.reasons])
        self.assertEqual(serial, entry.serial)

    def test_01_each_challenge_is_answered_once(self):
        first, second = self._enter_new_pin()
        result = self._check("newpin1", second)
        self.assertTrue(result["result"]["value"], result)
        self.assertEqual("ACCEPT", result["result"]["authentication"], result)
        self.assertTrue(self._pin_is("newpin1"))

        # Neither challenge can be answered again
        for transaction_id in (first, second):
            for pin in ("otherpin", "newpin1"):
                result = self._check(pin, transaction_id)
                self.assertFalse(result["result"]["value"], result)
                self._assert_last_log_entry(AuthEventType.CHALLENGE_ANSWERED_FAIL,
                                            AuthEventReason.CHALLENGE_UNKNOWN_TRANSACTION, self.serial)
        self.assertTrue(self._pin_is("newpin1"))

    def test_02_an_expired_challenge_is_refused(self):
        _first, second = self._enter_new_pin()
        force_expire_challenges(second)

        result = self._check("newpin1", second)
        self.assertFalse(result["result"]["value"], result)
        self.assertEqual("Response did not match the challenge.", result["detail"]["message"], result)
        self.assertTrue(self._pin_is("test"))
        self._assert_last_log_entry(AuthEventType.CHALLENGE_ANSWERED_FAIL, AuthEventReason.CHALLENGE_EXPIRED,
                                    self.serial)

    def test_03_a_disabled_token_is_refused(self):
        _first, second = self._enter_new_pin()
        enable_token(self.serial, enable=False)

        result = self._check("newpin1", second)
        self.assertFalse(result["result"]["value"], result)
        self.assertEqual("Token is disabled", result["detail"]["message"], result)
        self.assertTrue(self._pin_is("test"))
        self._assert_last_log_entry(AuthEventType.NO_USABLE_TOKEN, AuthEventReason.TOKEN_DISABLED, self.serial)

    def test_04_a_wrong_confirmation_counts_as_a_failed_attempt_and_ends_the_change(self):
        _first, second = self._enter_new_pin()

        result = self._check("otherpin", second)
        self.assertFalse(result["result"]["value"], result)
        self.assertEqual("PINs do not match", result["detail"]["message"], result)
        self.assertEqual(1, get_one_token(serial=self.serial).token.failcount)
        self._assert_last_log_entry(AuthEventType.CHALLENGE_ANSWERED_FAIL, AuthEventReason.CHALLENGE_WRONG_RESPONSE,
                                    self.serial)

        # The confirmation can not be given again, the PIN change starts over with the next authentication
        result = self._check("newpin1", second)
        self.assertFalse(result["result"]["value"], result)
        self.assertTrue(self._pin_is("test"))
        self._assert_last_log_entry(AuthEventType.CHALLENGE_ANSWERED_FAIL,
                                    AuthEventReason.CHALLENGE_UNKNOWN_TRANSACTION, self.serial)

    def test_05_a_challenge_of_another_users_token_is_refused(self):
        init_token({"type": "hotp", "serial": self.other_serial, "otpkey": self.otpkey, "pin": "other"},
                   user=User("selfservice", self.realm1))
        result = self._check("test" + self.valid_otp_values[0])
        first = result["detail"]["transaction_id"]

        result = self._check("whatever", first, user="selfservice")
        self.assertFalse(result["result"]["value"], result)
        self.assertEqual("Response did not match the challenge.", result["detail"]["message"], result)
        self._assert_last_log_entry(AuthEventType.CHALLENGE_ANSWERED_FAIL,
                                    AuthEventReason.CHALLENGE_UNKNOWN_TRANSACTION, None)

        # The challenge stays open for the owner of the token
        result = self._check("newpin1", first)
        self.assertEqual("Please enter the new PIN again", result["detail"]["message"], result)
        self._assert_last_log_entry(AuthEventType.CHALLENGE_CONTINUED, reason=None, serial=self.serial)

    def test_06_a_disabled_token_type_is_refused(self):
        _first, second = self._enter_new_pin()
        set_policy("disabled_hotp", scope=SCOPE.AUTH, action=f"{PolicyAction.DISABLED_TOKEN_TYPES}=hotp")
        self.addCleanup(delete_policy, "disabled_hotp")

        result = self._check("newpin1", second)
        self.assertFalse(result["result"]["value"], result)
        self.assertEqual("No suitable token found for authentication.", result["detail"]["message"], result)
        self.assertTrue(self._pin_is("test"))
        self._assert_last_log_entry(AuthEventType.NO_USABLE_TOKEN, AuthEventReason.TOKEN_TYPE_DISABLED, self.serial)

    def test_07_an_application_specific_password_is_refused_for_another_service(self):
        for service_id in ("thunderbird", "evolution"):
            set_serviceid(service_id)
            self.addCleanup(delete_serviceid, service_id)
        token = init_token({"type": "applspec", "serial": self.other_serial, "service_id": "thunderbird",
                            "otpkey": "apppassword", "pin": "apppin"}, user=User("cornelius", self.realm1))
        token.set_next_pin_change(diff="-1d")
        result = self._check("apppinapppassword", service_id="thunderbird")
        self.assertEqual("Please enter a new PIN", result["detail"]["message"], result)
        first = result["detail"]["transaction_id"]

        result = self._check("newpin1", first, service_id="evolution")
        self.assertFalse(result["result"]["value"], result)
        self.assertEqual("No suitable token found for authentication.", result["detail"]["message"], result)
        self._assert_last_log_entry(AuthEventType.NO_USABLE_TOKEN, AuthEventReason.TOKEN_NOT_APPLICABLE,
                                    self.other_serial)

        # The challenge stays open for the service of the token
        result = self._check("newpin1", first, service_id="thunderbird")
        self.assertEqual("Please enter the new PIN again", result["detail"]["message"], result)

    def test_08_an_exceeded_fail_counter_past_its_clear_timeout_is_reset(self):
        _first, second = self._enter_new_pin()
        set_privacyidea_config(FAILCOUNTER_CLEAR_TIMEOUT, 5)
        self.addCleanup(delete_privacyidea_config, FAILCOUNTER_CLEAR_TIMEOUT)
        token = get_one_token(serial=self.serial)
        token.set_failcount(token.get_max_failcount())
        exceeded = (datetime.datetime.now(tzlocal()) - datetime.timedelta(minutes=10)).strftime(DATE_FORMAT)
        token.write_tokeninfo(FAILCOUNTER_EXCEEDED, exceeded)

        result = self._check("newpin1", second)
        self.assertTrue(result["result"]["value"], result)
        self.assertTrue(self._pin_is("newpin1"))
        self._assert_last_log_entry(AuthEventType.LOGIN_SUCCESS, reason=None, serial=self.serial)

    def test_09_a_wrong_confirmation_of_an_answered_challenge_does_not_count(self):
        _first, second = self._enter_new_pin()
        # Another request removes the challenge after this request read it
        with mock.patch("privacyidea.lib.challengeresponsedecorators.consume_challenge", return_value=False):
            result = self._check("otherpin", second)
        self.assertFalse(result["result"]["value"], result)
        self.assertEqual("Response did not match the challenge.", result["detail"]["message"], result)
        self.assertEqual(0, get_one_token(serial=self.serial).token.failcount)
        self._assert_last_log_entry(AuthEventType.CHALLENGE_ANSWERED_FAIL,
                                    AuthEventReason.CHALLENGE_UNKNOWN_TRANSACTION, self.serial)

    def test_10_a_revoked_token_is_refused(self):
        _first, second = self._enter_new_pin()
        # A fail counter past its clear timeout is reset before the other checks, but not on a revoked token
        set_privacyidea_config(FAILCOUNTER_CLEAR_TIMEOUT, 5)
        self.addCleanup(delete_privacyidea_config, FAILCOUNTER_CLEAR_TIMEOUT)
        token = get_one_token(serial=self.serial)
        token.set_failcount(token.get_max_failcount())
        exceeded = (datetime.datetime.now(tzlocal()) - datetime.timedelta(minutes=10)).strftime(DATE_FORMAT)
        token.write_tokeninfo(FAILCOUNTER_EXCEEDED, exceeded)
        revoke_token(self.serial)

        result = self._check("newpin1", second)
        self.assertFalse(result["result"]["value"], result)
        self.assertEqual("Token is revoked", result["detail"]["message"], result)
        self.assertTrue(self._pin_is("test"))
        self._assert_last_log_entry(AuthEventType.NO_USABLE_TOKEN, AuthEventReason.TOKEN_REVOKED, self.serial)

    def test_11_the_answers_keep_the_version_hidden(self):
        set_policy("hide_version", scope=SCOPE.HARDENING, action=PolicyAction.HIDE_VERSION)
        self.addCleanup(delete_policy, "hide_version")
        result = self._check("test" + self.valid_otp_values[0])
        first = result["detail"]["transaction_id"]

        result = self._check("newpin1", first)
        self.assertEqual("Please enter the new PIN again", result["detail"]["message"], result)
        self.assertNotIn("version", result)
        self.assertNotIn("versionnumber", result)

    def test_12_each_step_of_the_pin_change_is_logged(self):
        for otp_index, serial in enumerate((None, self.serial)):
            with self.subTest(serial=serial):
                self._restart_pin_change()
                clear_authentication_log()
                first, second = self._enter_new_pin(otp_index=otp_index, serial=serial)
                result = self._check("newpin1", second, serial=serial)
                self.assertEqual("ACCEPT", result["result"]["authentication"], result)

                # The login and the first answer each trigger a challenge, the confirmation completes the
                # authentication. The three requests are one attempt.
                entries = assert_authentication_log([AuthEventType.CHALLENGE_TRIGGERED,
                                                     AuthEventType.CHALLENGE_CONTINUED,
                                                     AuthEventType.LOGIN_SUCCESS])
                self.assertEqual([self.serial] * 3, [entry.serial for entry in entries.all])
                self.assertEqual([[]] * 3, [[row.reason for row in entry.reasons] for entry in entries.all])

    def test_13_the_authentication_counts_when_the_new_pin_is_confirmed(self):
        # The last authentication that the maximum allows starts a PIN change. A PIN change that is not finished
        # does not count, the confirmation of the new PIN counts the authentication.
        for otp_index, counter in enumerate(("count_auth", "count_auth_success")):
            with self.subTest(counter=counter):
                self._restart_pin_change()
                token = get_one_token(serial=self.serial)
                for name in ("count_auth", "count_auth_success"):
                    getattr(token, f"set_{name}")(0)
                    getattr(token, f"set_{name}_max")(0)
                getattr(token, f"set_{counter}")(9)
                getattr(token, f"set_{counter}_max")(10)

                _first, second = self._enter_new_pin(otp_index=otp_index)
                self.assertEqual(9, getattr(get_one_token(serial=self.serial), f"get_{counter}")())

                result = self._check("newpin1", second)
                self.assertEqual("ACCEPT", result["result"]["authentication"], result)
                self.assertTrue(self._pin_is("newpin1"))
                self.assertEqual(10, getattr(get_one_token(serial=self.serial), f"get_{counter}")())

    def test_14_a_pin_change_follows_the_answer_to_a_challenge(self):
        set_policy("challenge_hotp", scope=SCOPE.AUTH, action=f"{PolicyAction.CHALLENGERESPONSE}=hotp")
        self.addCleanup(delete_policy, "challenge_hotp")
        result = self._check("test")
        self.assertEqual("CHALLENGE", result["result"]["authentication"], result)

        result = self._check(self.valid_otp_values[0], result["detail"]["transaction_id"])
        self.assertEqual("Please enter a new PIN", result["detail"]["message"], result)
        self.assertEqual(0, get_one_token(serial=self.serial).get_count_auth_success())
        result = self._check("newpin1", result["detail"]["transaction_id"])
        self.assertEqual("Please enter the new PIN again", result["detail"]["message"], result)
        result = self._check("newpin1", result["detail"]["transaction_id"])
        self.assertEqual("ACCEPT", result["result"]["authentication"], result)
        self.assertEqual(1, get_one_token(serial=self.serial).get_count_auth_success())

        # The correct answer to the challenge continues with the challenge for the new PIN
        assert_authentication_log([AuthEventType.CHALLENGE_TRIGGERED, AuthEventType.CHALLENGE_CONTINUED,
                                   AuthEventType.CHALLENGE_CONTINUED, AuthEventType.LOGIN_SUCCESS])

    def test_15_a_registration_token_does_not_start_a_pin_change(self):
        # A registration token deletes itself after the successful authentication, so a new PIN is never used.
        # Digits only: the test client sends no user agent, so the API percent-decodes the values it receives.
        token = init_token({"type": "registration", "serial": self.other_serial, "pin": "reg",
                            "registration.contents": "-cs"},
                           user=User("cornelius", self.realm1))
        registration_code = token.get_init_detail()["registrationcode"]
        token.set_next_pin_change(diff="-1d")

        result = self._check("reg" + registration_code)
        self.assertEqual("ACCEPT", result["result"]["authentication"], result)
        self.assertNotIn("transaction_id", result["detail"])
        self.assertEqual([], get_tokens(serial=self.other_serial))
        self._assert_last_log_entry(AuthEventType.LOGIN_SUCCESS, None, self.other_serial)

    def test_16_the_authz_tokentype_policy_applies_to_each_step(self):
        first = self._check("test" + self.valid_otp_values[0])["detail"]["transaction_id"]
        set_policy("only_totp", scope=SCOPE.AUTHZ, action=f"{PolicyAction.TOKENTYPE}=totp")
        self.addCleanup(delete_policy, "only_totp")

        # The login and each answer are refused for a token type that the policy does not allow
        result = self._check("test" + self.valid_otp_values[1], status_code=403)
        self.assertEqual("Tokentype not allowed for authentication!", result["result"]["error"]["message"], result)
        result = self._check("newpin1", first, status_code=403)
        self.assertEqual("Tokentype not allowed for authentication!", result["result"]["error"]["message"], result)

        delete_policy("only_totp")
        self._restart_pin_change()
        _first, second = self._enter_new_pin(otp_index=2)
        set_policy("only_totp", scope=SCOPE.AUTHZ, action=f"{PolicyAction.TOKENTYPE}=totp")
        result = self._check("newpin1", second, status_code=403)
        self.assertEqual("Tokentype not allowed for authentication!", result["result"]["error"]["message"], result)

    def test_17_each_step_names_the_token_type(self):
        result = self._check("test" + self.valid_otp_values[0])
        self.assertEqual("hotp", result["detail"]["type"], result)
        self.assertEqual("hotp", self.find_most_recent_audit_entry(action="POST /validate/check")["token_type"])
        result = self._check("newpin1", result["detail"]["transaction_id"])
        self.assertEqual("hotp", result["detail"]["type"], result)
        self.assertEqual("hotp", self.find_most_recent_audit_entry(action="POST /validate/check")["token_type"])
        result = self._check("newpin1", result["detail"]["transaction_id"])
        self.assertEqual("ACCEPT", result["result"]["authentication"], result)
        self.assertEqual("hotp", result["detail"]["type"], result)
        self.assertEqual("hotp", self.find_most_recent_audit_entry(action="POST /validate/check")["token_type"])

        self._restart_pin_change()
        result = self._check("otherpin", self._enter_new_pin(otp_index=1)[1])
        self.assertEqual("PINs do not match", result["detail"]["message"], result)
        self.assertEqual("hotp", result["detail"]["type"], result)

    def _change_pin_of_other_token(self, new_pin: str, otp_index: int) -> str:
        """
        Log in with the other token and enter the new PIN, and confirm it if the server accepts it. Returns "ACCEPT",
        or the error message for the new PIN.
        """
        result = self._check("test" + self.valid_otp_values[otp_index], serial=self.other_serial)
        if result["detail"]["message"] != "Please enter a new PIN":
            return f"login: {result['detail']['message']}"
        with self.app.test_request_context("/validate/check", method="POST",
                                           data={"serial": self.other_serial, "pass": new_pin,
                                                 "transaction_id": result["detail"]["transaction_id"]}):
            g.pop("logged_in_user", None)
            response = self.app.full_dispatch_request()
        if response.status_code != 200:
            return response.json["result"]["error"]["message"]
        result = self._check(new_pin, response.json["detail"]["transaction_id"], serial=self.other_serial)
        return result["result"]["authentication"]

    def test_18_new_pin_follows_the_pin_policies_of_the_token(self) -> None:
        # The PIN policies of the owner apply. For a token without owner, the PIN policies of each realm of the token
        # apply. A token in no realm gets the policies without a user and a realm. These policies also apply to the
        # other tokens.
        self.setUp_user_realm3()
        set_policy("pin_length_realm1", scope=SCOPE.USER, action=f"{PolicyAction.OTPPINMINLEN}=10",
                   realm=self.realm1, priority=2)
        self.addCleanup(delete_policy, "pin_length_realm1")
        set_policy("pin_contents_realm1", scope=SCOPE.USER, action=f"{PolicyAction.OTPPINCONTENTS}=-s",
                   realm=self.realm1)
        self.addCleanup(delete_policy, "pin_contents_realm1")
        set_policy("pin_length_realm3", scope=SCOPE.USER, action=f"{PolicyAction.OTPPINMINLEN}=12",
                   realm=self.realm3)
        self.addCleanup(delete_policy, "pin_length_realm3")
        # A policy for the owner with a higher priority replaces the minimum length of realm1
        set_policy("pin_length_owner", scope=SCOPE.USER, action=f"{PolicyAction.OTPPINMINLEN}=11",
                   realm=self.realm1, user="cornelius", priority=1)
        self.addCleanup(delete_policy, "pin_length_owner")
        set_policy("pin_length_everywhere", scope=SCOPE.USER, action=f"{PolicyAction.OTPPINMAXLEN}=14")
        self.addCleanup(delete_policy, "pin_length_everywhere")
        too_short = "The minimum OTP PIN length is {}"
        too_long = "The maximum OTP PIN length is 14"
        special_character = "Not allowed character in PIN!"
        # owner, realms of a token without owner, the refused new PINs with their error messages, the accepted new PIN
        rows = {"owner in realm1": (User("cornelius", self.realm1), [],
                                    {"pin1234567": too_short.format(11), "pin123456789012": too_long,
                                     "pin12345678!": special_character}, "pin12345678"),
                "no owner, realm1": (None, [self.realm1],
                                     {"pin123456": too_short.format(10), "pin123456789012": too_long,
                                      "pin1234567!": special_character}, "pin1234567"),
                "no owner, realm1 and realm3": (None, [self.realm1, self.realm3],
                                                {"pin12345678": too_short.format(12), "pin123456789012": too_long,
                                                 "pin123456789!": special_character}, "pin1234567890"),
                "no owner, no realm": (None, [], {"pin123456789012": too_long}, "pin12!")}
        for row, (owner, realms, refused_pins, accepted_pin) in rows.items():
            with self.subTest(row):
                token = init_token({"type": "hotp", "serial": self.other_serial, "otpkey": self.otpkey,
                                    "pin": "test"}, user=owner)
                if realms:
                    set_realms(self.other_serial, realms)
                token.set_next_pin_change(diff="-1d")
                outcomes = {}
                for otp_index, refused_pin in enumerate(refused_pins):
                    outcomes[refused_pin] = self._change_pin_of_other_token(refused_pin, otp_index=otp_index)
                outcomes[accepted_pin] = self._change_pin_of_other_token(accepted_pin, otp_index=len(refused_pins))
                pin_set = get_one_token(serial=self.other_serial).token.check_pin(accepted_pin)
                remove_token(self.other_serial)
                self.assertEqual({**refused_pins, accepted_pin: "ACCEPT"}, outcomes)
                self.assertTrue(pin_set)


class LastUsedTokenTypeWriteTestCase(MyApiTestCase):
    """The last used token type of a user is only stored when client_mode_per_user is set."""
    serial = "SPASS_LAST_USED"

    def setUp(self) -> None:
        super().setUp()
        self.setUp_user_realms()
        # The tests start on a system without any policy, so also without any authentication policy
        for policy in PolicyClass().list_policies():
            delete_policy(policy["name"])
        self.user = User("cornelius", self.realm1)
        remove_token(user=self.user)
        self.user.delete_internal_attribute(InternalUserAttributes.LAST_USED_TOKEN)
        init_token({"type": "spass", "serial": self.serial, "pin": "pin20"}, user=self.user)

    def tearDown(self) -> None:
        remove_token(self.serial)
        self.user.delete_internal_attribute(InternalUserAttributes.LAST_USED_TOKEN)
        super().tearDown()

    def _login_and_read_last_used(self, headers: dict | None = None) -> dict | None:
        with self.app.test_request_context("/validate/check", method="POST",
                                           data={"user": "cornelius", "realm": self.realm1, "pass": "pin20"},
                                           headers=headers or {"User-Agent": "privacyidea-cp/2.0"}):
            response = self.app.full_dispatch_request()
            self.assertTrue(response.json["result"]["value"], response.json)
        return User("cornelius", self.realm1).internal_attributes.get(InternalUserAttributes.LAST_USED_TOKEN)

    def test_01_not_stored_without_any_policy(self):
        self.assertEqual([], PolicyClass().list_policies(active=True))
        self.assertFalse(self._login_and_read_last_used())

    def test_02_stored_with_client_mode_per_user(self):
        set_policy("client_mode_per_user", scope=SCOPE.AUTH, action=PolicyAction.CLIENT_MODE_PER_USER)
        self.addCleanup(delete_policy, "client_mode_per_user")
        self.assertEqual({"privacyidea-cp": "spass"}, self._login_and_read_last_used())

    def test_03_stored_under_client_header_name(self):
        set_policy("client_mode_per_user", scope=SCOPE.AUTH, action=PolicyAction.CLIENT_MODE_PER_USER)
        self.addCleanup(delete_policy, "client_mode_per_user")
        chrome = ("Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) "
                  "Chrome/142.0.0.0 Safari/537.36")
        self.assertEqual({"privacyIDEA-WebUI": "spass"},
                         self._login_and_read_last_used({"User-Agent": chrome, "X-PI-Client": "privacyIDEA-WebUI"}))

