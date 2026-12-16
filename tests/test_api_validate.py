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

import jwt
import mock
import responses
from cryptography.hazmat.backends import default_backend
from cryptography.hazmat.primitives import serialization, hashes
from cryptography.hazmat.primitives.asymmetric import rsa, padding
from dateutil.tz import tzlocal
from flask import Response
from testfixtures import Replace, test_datetime
from testfixtures import log_capture

from privacyidea.lib import _
from privacyidea.lib.applications.offline import REFILLTOKEN_LENGTH
from privacyidea.lib.auth import ROLE
from privacyidea.lib.crypto import verify_pass_hash
from privacyidea.lib.challenge import get_challenges, delete_challenges
from privacyidea.lib.conditional_access.authentication_event_types import (AuthEventReason, AuthEventType,
                                                                           REASON_DETAIL_INFO_KEY)
from privacyidea.lib.config import (set_privacyidea_config,
                                    get_inc_fail_count_on_false_pin,
                                    delete_privacyidea_config, SYSCONF)
from privacyidea.lib.container import init_container, find_container_by_serial, create_container_template
from privacyidea.lib.error import Error
from privacyidea.lib.event import delete_event
from privacyidea.lib.event import set_event
from privacyidea.lib.framework import get_app_local_store
from privacyidea.lib.machine import attach_token, detach_token
from privacyidea.lib.machineresolver import save_resolver as save_machine_resolver
from privacyidea.lib.policies.actions import PolicyAction
from privacyidea.lib.policies.conditions import ConditionHandleMissingData, ConditionSection
from privacyidea.lib.policy import SCOPE, set_policy, delete_policy, AUTHORIZED, AUTOASSIGNVALUE
from privacyidea.lib.radiusserver import add_radius
from privacyidea.lib.realm import set_realm, set_default_realm, delete_realm
from privacyidea.lib.autoresync import LOG_AUTORESYNC_KEY
from privacyidea.lib.resolver import save_resolver, get_resolver_list, delete_resolver
from privacyidea.lib.smsprovider.SMSProvider import set_smsgateway
from privacyidea.lib.subscriptions import _USER_COUNT_KEY
from privacyidea.lib.token import (get_tokens, init_token, remove_token,
                                   reset_token, enable_token, revoke_token,
                                   set_pin, get_one_token, unassign_token, check_serial_pass)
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
from privacyidea.lib.utils.compare import PrimaryComparators
from privacyidea.lib.utils import to_unicode
from privacyidea.models import (Audit, Token, Policy, Challenge, AuthCache, db, TokenOwner, Realm, CustomUserAttribute,
                                NodeName, AuthenticationLog)
from . import smtpmock, ldap3mock, radiusmock
from .authlog_utils import assert_authentication_log, clear_authentication_log
from .base import MyApiTestCase
from .test_lib_tokencontainer import MockSmartphone

from .api_validate_common import LDAPDirectory, OTPs, HOSTSFILE, DICT_FILE, setup_sms_gateway
from .authlog_utils import assert_authentication_log, assert_authentication_log_entry


class ValidateAPITestCase(MyApiTestCase):
    """
    test the api.validate endpoints
    """

    def setUp(self):
        super().setUp()
        # test_33_auth_cache asserts authcache rows, which stay empty when Redis
        # holds the cached authentications
        self.pin_to_database("auth")

    def test_00_setup(self):
        self.setUp_user_realms()
        self.setUp_user_realm2()

        # create a  token and assign it to the user
        db_token = Token(self.serials[0], tokentype="hotp")
        db_token.update_otpkey(self.otpkey)
        db_token.save()
        token = HotpTokenClass(db_token)
        self.assertTrue(token.token.serial == self.serials[0], token)
        token.add_user(User("cornelius", self.realm1))
        token.set_pin("pin")
        self.assertEqual(token.token.first_owner.user_id, "1000")

    def test_02_validate_check(self):
        # is the token still assigned?
        tokenbject_list = get_tokens(serial=self.serials[0])
        tokenobject = tokenbject_list[0]
        self.assertEqual(tokenobject.token.first_owner.user_id, "1000")

        """                  Truncated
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
        # test for missing parameter user
        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"pass": "pin287082"}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 400, res)

        # test for missing parameter serial
        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"pass": "pin287082"}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 400, res)

        # test for missing parameter "pass"
        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"serial": "123456"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(404, res.status_code)

    def test_client_header_is_stored_as_client_type(self):
        from privacyidea.lib.clientapplication import get_clientapplication
        from privacyidea.models import ClientApplication
        chrome = ("Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) "
                  "Chrome/142.0.0.0 Safari/537.36")
        self.setUp_user_realms()
        serial = "SPASS_CLIENT_HDR"
        init_token({"type": "spass", "serial": serial, "pin": "1234"}, user=User("cornelius", self.realm1))
        ClientApplication.query.delete()
        try:
            with self.app.test_request_context("/validate/check",
                                               method="POST",
                                               data={"user": "cornelius", "realm": self.realm1, "pass": "1234"},
                                               headers={"User-Agent": chrome, "X-PI-Client": "privacyIDEA-WebUI"}):
                res = self.app.full_dispatch_request()
                self.assertEqual(200, res.status_code, res.json)
                self.assertTrue(res.json["result"]["value"], res.json)
            clients = get_clientapplication()
            self.assertIn("privacyIDEA-WebUI", clients)
            self.assertNotIn(chrome, clients)
        finally:
            remove_token(serial)
            ClientApplication.query.delete()

    def test_03_check_user(self):
        # get the original counter
        tokenobject_list = get_tokens(serial=self.serials[0])
        hotp_tokenobject = tokenobject_list[0]
        count_1 = hotp_tokenobject.token.count

        # test successful authentication
        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"user": "cornelius",
                                                 "pass": "pin287082"}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            self.assertTrue(result.get("status") is True, result)
            self.assertTrue(result.get("value") is True, result)
            detail = res.json.get("detail")
            self.assertEqual(detail.get("otplen"), 6)
            # check if serial has been added to g
            self.assertTrue(self.app_context.g.serial, detail["serial"])

        # Check that the counter is increased!
        tokenobject_list = get_tokens(serial=self.serials[0])
        hotp_tokenobject = tokenobject_list[0]
        count_2 = hotp_tokenobject.token.count
        self.assertTrue(count_2 > count_1, (hotp_tokenobject.token.serial,
                                            hotp_tokenobject.token.count,
                                            count_1,
                                            count_2))

        # test authentication fails with the same OTP
        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"user": "cornelius",
                                                 "pass": "pin287082"}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            self.assertTrue(result.get("status") is True, result)
            self.assertTrue(result.get("value") is False, result)
            # This is the same OTP value, so we get the "previous otp value" message
            detail = res.json.get("detail")
            self.assertIn("previous otp used again", detail.get("message"))

    def test_03a_check_user_get(self):
        # Reset the counter!
        count_1 = 0
        tokenobject_list = get_tokens(serial=self.serials[0])
        hotp_tokenobject = tokenobject_list[0]
        hotp_tokenobject.token.count = count_1
        hotp_tokenobject.token.save()

        # test successful authentication
        with self.app.test_request_context('/validate/check',
                                           method='GET',
                                           query_string={"user": "cornelius",
                                                         "pass": "pin287082"}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            self.assertTrue(result.get("status") is True, result)
            self.assertTrue(result.get("value") is True, result)
            detail = res.json.get("detail")
            self.assertEqual(detail.get("otplen"), 6)

        # Check that the counter is increased!
        tokenobject_list = get_tokens(serial=self.serials[0])
        hotp_tokenobject = tokenobject_list[0]
        count_2 = hotp_tokenobject.token.count
        self.assertTrue(count_2 > count_1, (hotp_tokenobject.token.serial,
                                            hotp_tokenobject.token.count,
                                            count_1,
                                            count_2))

        # test authentication fails with the same OTP
        with self.app.test_request_context('/validate/check',
                                           method='GET',
                                           query_string={"user": "cornelius",
                                                         "pass": "pin287082"}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            self.assertTrue(result.get("status") is True, result)
            self.assertTrue(result.get("value") is False, result)

    def test_04_check_serial(self):
        # test authentication successful with serial
        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"serial": self.serials[0],
                                                 "pass": "pin969429"}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            self.assertTrue(result.get("status") is True, result)
            self.assertTrue(result.get("value") is True, result)

        # test authentication fails with serial with same OTP
        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"serial": self.serials[0],
                                                 "pass": "pin969429"}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            details = res.json.get("detail")
            self.assertTrue(result.get("status") is True, result)
            self.assertTrue(result.get("value") is False, result)
            self.assertEqual(details.get("message"), "wrong otp value. "
                                                     "previous otp used again")

    def test_05_check_serial_with_no_user(self):
        # Check a token per serial when the token has no user assigned.
        init_token({"serial": "nouser",
                    "otpkey": self.otpkey,
                    "pin": "pin"})
        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"serial": "nouser",
                                                 "pass": "pin359152"}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            self.assertEqual(result.get("status"), True)
            self.assertEqual(result.get("value"), True)

    def test_05a_check_otp_only(self):
        # Check the OTP of the token without PIN
        init_token({"serial": "otponly",
                    "otpkey": self.otpkey,
                    "pin": "pin"})
        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"serial": "otponly",
                                                 "otponly": "1",
                                                 "pass": "359152"},
                                           headers={"Authorization": self.at}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            self.assertEqual(result.get("status"), True)
            self.assertEqual(result.get("value"), True)

    def test_06_fail_counter(self):
        # test if a user has several tokens that the fail counter is increased
        # reset the failcounter
        reset_token(serial="SE1")
        init_token({"serial": "s2",
                    "genkey": 1,
                    "pin": "test"}, user=User("cornelius", self.realm1))
        init_token({"serial": "s3",
                    "genkey": 1,
                    "pin": "test"}, user=User("cornelius", self.realm1))
        # Now the user cornelius has 3 tokens.
        # SE1 with pin "pin"
        # token s2 with pin "test" and
        # token s3 with pin "test".

        self.assertTrue(get_inc_fail_count_on_false_pin())
        # We give an OTP PIN that does not match any token.
        # The failcounter of all tokens will be increased
        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"user": "cornelius",
                                                 "pass": "XXXX123456"}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            detail = res.json.get("detail")
            self.assertFalse(result.get("value"))
            # if there is NO matching token, g.serial is set to None
            self.assertTrue(self.app_context.g.serial is None)

        tok = get_tokens(serial="SE1")[0]
        self.assertEqual(tok.token.failcount, 1)
        tok = get_tokens(serial="s2")[0]
        self.assertEqual(tok.token.failcount, 1)
        tok = get_tokens(serial="s3")[0]
        self.assertEqual(tok.token.failcount, 1)

        # Now we give the matching OTP PIN of one token.
        # Only one failcounter will be increased
        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"user": "cornelius",
                                                 "pass": "pin123456"}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            detail = res.json.get("detail")
            self.assertEqual(detail.get("serial"), "SE1")
            self.assertEqual(detail.get("message"), "wrong otp value")

        # Only the failcounter of SE1 (the PIN matching token) is increased!
        tok = get_tokens(serial="SE1")[0]
        self.assertEqual(tok.token.failcount, 2)
        tok = get_tokens(serial="s2")[0]
        self.assertEqual(tok.token.failcount, 1)
        tok = get_tokens(serial="s3")[0]
        self.assertEqual(tok.token.failcount, 1)

        set_privacyidea_config(SYSCONF.INCFAILCOUNTER, False)
        self.assertFalse(get_inc_fail_count_on_false_pin())
        reset_token(serial="SE1")
        reset_token(serial="s2")
        reset_token(serial="s3")
        # If we try to authenticate with an OTP PIN that does not match any
        # token NO failcounter is increased!
        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"user": "cornelius",
                                                 "pass": "XXXX123456"}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            detail = res.json.get("detail")
            self.assertFalse(result.get("value"))

        tok = get_tokens(serial="SE1")[0]
        self.assertEqual(tok.token.failcount, 0)
        tok = get_tokens(serial="s2")[0]
        self.assertEqual(tok.token.failcount, 0)
        tok = get_tokens(serial="s3")[0]
        self.assertEqual(tok.token.failcount, 0)

        # Now we give the matching OTP PIN of one token.
        # Only one failcounter will be increased
        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"user": "cornelius",
                                                 "pass": "pin123456"}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            detail = res.json.get("detail")
            self.assertEqual(detail.get("serial"), "SE1")
            self.assertEqual(detail.get("message"), "wrong otp value")

        # Only the failcounter of SE1 (the PIN matching token) is increased!
        tok = get_tokens(serial="SE1")[0]
        self.assertEqual(tok.token.failcount, 1)
        tok = get_tokens(serial="s2")[0]
        self.assertEqual(tok.token.failcount, 0)
        tok = get_tokens(serial="s3")[0]
        self.assertEqual(tok.token.failcount, 0)

        # clean up
        remove_token("s2")
        remove_token("s3")
        set_privacyidea_config(SYSCONF.INCFAILCOUNTER, True)

    def test_07_authentication_counter_exceeded(self):
        token_obj = init_token({"serial": "pass1", "pin": "123456",
                                "type": "spass"})
        token_obj.set_count_auth_max(5)

        for i in range(0, 5):
            with self.app.test_request_context('/validate/check',
                                               method='POST',
                                               data={"serial": "pass1",
                                                     "pass": "123456"}):
                res = self.app.full_dispatch_request()
                self.assertTrue(res.status_code == 200, res)
                result = res.json.get("result")
                self.assertEqual(result.get("value"), True)

        # The 6th authentication will fail
        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"serial": "pass1",
                                                 "pass": "123456"}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            detail = res.json.get("detail")
            self.assertEqual(result.get("value"), False)
            self.assertTrue("Authentication counter exceeded"
                            in detail.get("message"))

    def test_08_failcounter_counter_exceeded(self):
        token = init_token({"serial": "pass2", "pin": "123456", "type": "spass"})
        token.set_maxfail(5)
        token.set_failcount(5)
        past = datetime.datetime.now(tzlocal()) - datetime.timedelta(minutes=10)
        token.write_tokeninfo(FAILCOUNTER_EXCEEDED, past.strftime(DATE_FORMAT))
        # a valid authentication will fail
        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"serial": "pass2",
                                                 "pass": "123456"}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            detail = res.json.get("detail")
            self.assertFalse(result.get("value"))
            self.assertEqual("Failcounter exceeded", detail.get("message"))
        self.assertEqual(5, token.get_failcount())
        # invalid authentication fails with same message
        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"serial": "pass2",
                                                 "pass": "000000"}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            detail = res.json.get("detail")
            self.assertFalse(result.get("value"))
            self.assertEqual("Failcounter exceeded", detail.get("message"))
        self.assertEqual(5, token.get_failcount())

        # set timeout
        set_privacyidea_config(FAILCOUNTER_CLEAR_TIMEOUT, 30)
        # timeout not expired: same behaviour
        # a valid authentication will fail
        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"serial": "pass2",
                                                 "pass": "123456"}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            detail = res.json.get("detail")
            self.assertFalse(result.get("value"))
            self.assertEqual("Failcounter exceeded", detail.get("message"))
        self.assertEqual(5, token.get_failcount())
        # invalid authentication fails with same message
        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"serial": "pass2",
                                                 "pass": "000000"}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            detail = res.json.get("detail")
            self.assertFalse(result.get("value"))
            self.assertEqual("Failcounter exceeded", detail.get("message"))
        self.assertEqual(5, token.get_failcount())

        # timeout expired
        set_privacyidea_config(FAILCOUNTER_CLEAR_TIMEOUT, 5)
        # a valid authentication succeeds and resets failcount to 0
        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"serial": "pass2",
                                                 "pass": "123456"}):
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
        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"serial": "pass2",
                                                 "pass": "000000"}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            detail = res.json.get("detail")
            self.assertFalse(result.get("value"))
            self.assertEqual("wrong otp pin", detail.get("message"))
        token = get_one_token(serial=token.get_serial())
        self.assertEqual(1, token.get_failcount())

        token.delete_token()
        set_privacyidea_config(FAILCOUNTER_CLEAR_TIMEOUT, 0)

    def test_11_challenge_response_hotp(self):
        """
        Verify that HOTP token work with the challenge_response policy. Also verify that the challenge_text policy is
        applied correctly.
        """
        set_privacyidea_config(SYSCONF.INCFAILCOUNTER, False)
        serial = "CHALRESP1"
        pin = "chalresp1"
        # create a token and assign to the user
        db_token = Token(serial, tokentype="hotp")
        db_token.update_otpkey(self.otpkey)
        db_token.save()
        token = HotpTokenClass(db_token)
        token.add_user(User("cornelius", self.realm1))
        token.set_pin(pin)
        token.set_failcount(5)
        db_token.save()

        # try to do challenge response without a policy.
        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"user": "cornelius",
                                                 "pass": pin}):
            res = self.app.full_dispatch_request()
            self.assertEqual(res.status_code, 200, res)
            result = res.json.get("result")
            detail = res.json.get("detail")
            self.assertFalse(result.get("value"))
            self.assertEqual(detail.get("message"), _("wrong otp pin"))
            self.assertNotIn("transaction_id", detail)
            self.assertEqual(5, token.get_failcount())

        # Policy to enable challenge-response and the text
        challenge_text = "custom challenge text"
        set_policy("challengetext", scope=SCOPE.AUTH, action=f"{PolicyAction.CHALLENGETEXT}={challenge_text}")
        set_policy("challenge_response_hotp", scope=SCOPE.AUTH, action=f"{PolicyAction.CHALLENGERESPONSE}=hotp")

        # Create the challenge by authenticating with the OTP PIN. The failcounter will not increase.
        # The challenge message will be taken from the policy action value
        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"user": "cornelius",
                                                 "pass": pin}):
            res = self.app.full_dispatch_request()
            self.assertEqual(res.status_code, 200, res)
            result = res.json.get("result")
            detail = res.json.get("detail")
            self.assertFalse(result.get("value"))
            self.assertEqual("CHALLENGE", result.get("authentication"))
            self.assertEqual(challenge_text, detail.get("message"))
            transaction_id = detail.get("transaction_id")
            self.assertEqual(5, token.get_failcount())

        # OTP value will be accepted and reset the failcounter
        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"user": "cornelius",
                                                 "transaction_id":
                                                     transaction_id,
                                                 "pass": "359152"}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            self.assertTrue(result.get("value"))
            self.assertEqual("ACCEPT", result.get("authentication"))

        self.assertEqual(token.get_failcount(), 0)
        # delete the token and policies
        remove_token(serial=serial)
        delete_policy("challengetext")
        delete_policy("challenge_response_hotp")
        set_privacyidea_config(SYSCONF.INCFAILCOUNTER, True)

    def test_11a_challenge_response_registration(self):
        serial = "CHALRESP1"
        pin = "chalresp1"
        # create a token and assign to the user
        db_token = Token(serial, tokentype="registration", otpkey="regcode")
        db_token.save()
        token = RegistrationTokenClass(db_token)
        token.add_user(User("cornelius", self.realm1))
        token.set_pin(pin)

        # try to do challenge response without a policy. It will fail
        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"user": "cornelius",
                                                 "pass": pin}):
            res = self.app.full_dispatch_request()
            self.assertEqual(res.status_code, 200, res)
            result = res.json.get("result")
            detail = res.json.get("detail")
            self.assertFalse(result.get("value"))
            self.assertEqual(detail.get("message"), _("wrong otp pin"))
            self.assertNotIn("transaction_id", detail)

        # set a chalresp policy for Registration Token
        with self.app.test_request_context('/policy/pol_chal_resp',
                                           data={'action': "challenge_response=registration",
                                                 'scope': "authentication",
                                                 'realm': '',
                                                 'active': True},
                                           method='POST',
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertEqual(res.status_code, 200, res)
            result = res.json.get("result")
            self.assertTrue(result["status"], result)
            self.assertGreaterEqual(result['value']['setPolicy pol_chal_resp'], 1, result)

        # create the challenge by authenticating with the OTP PIN
        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"user": "cornelius",
                                                 "pass": pin}):
            res = self.app.full_dispatch_request()
            self.assertEqual(res.status_code, 200, res)
            result = res.json.get("result")
            detail = res.json.get("detail")
            self.assertFalse(result.get("value"))
            self.assertEqual(detail.get("message"), _("please enter otp: "))
            transaction_id = detail.get("transaction_id")

        # use the regcode to authenticate
        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"user": "cornelius",
                                                 "transaction_id": transaction_id,
                                                 "pass": "regcode"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(res.status_code, 200, res)
            result = res.json.get("result")
            self.assertTrue(result.get("value"))

        # check, that the tokenowner table does not contain a NULL entry
        r = db.session.query(TokenOwner).filter(TokenOwner.token_id == None).first()
        self.assertIsNone(r)

        # delete the policy
        delete_policy("pol_chal_resp")

    def test_11b_challenge_response_multiple_hotp_failcounters(self):
        # Check behavior of Challenge-Response with multiple tokens
        # set a chalresp policy for HOTP
        with self.app.test_request_context('/policy/pol_chal_resp',
                                           data={'action': "challenge_response=hotp",
                                                 'scope': "authentication",
                                                 'realm': '',
                                                 'active': True},
                                           method='POST',
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertEqual(res.status_code, 200, res)
            result = res.json.get("result")
            self.assertTrue(result["status"], result)
            self.assertGreaterEqual(result['value']['setPolicy pol_chal_resp'], 1, result)

        chalresp_serials = ["CHALRESP1", "CHALRESP2"]
        chalresp_pins = ["chalresp1", "chalresp2"]
        tokens = []

        # create two C/R tokens with different PINs for the same user
        for serial, pin in zip(chalresp_serials, chalresp_pins):
            # create a token and assign to the user
            db_token = Token(serial, tokentype="hotp")
            db_token.update_otpkey(self.otpkey)
            db_token.save()
            token = HotpTokenClass(db_token)
            token.add_user(User("cornelius", self.realm1))
            token.set_pin(pin)
            # Set the failcounter
            token.set_failcount(5)
            token.save()
            tokens.append(token)

        # create a challenge for the first token by authenticating with the OTP PIN
        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"user": "cornelius",
                                                 "pass": chalresp_pins[0]}):
            res = self.app.full_dispatch_request()
            self.assertEqual(res.status_code, 200, res)
            result = res.json.get("result")
            detail = res.json.get("detail")
            self.assertFalse(result.get("value"))
            self.assertEqual(detail.get("message"), _("please enter otp: "))
            transaction_id = detail.get("transaction_id")

        # Failcounters are unchanged
        self.assertEqual(tokens[0].get_failcount(), 5)
        self.assertEqual(tokens[1].get_failcount(), 5)

        # send an incorrect OTP value
        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"user": "cornelius",
                                                 "transaction_id":
                                                     transaction_id,
                                                 "pass": "111111"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(res.status_code, 200, res)
            result = res.json.get("result")
            detail = res.json.get("detail")
            self.assertFalse(result.get("value"))

        # Failcounter for the first token is increased
        # Failcounter for the second token is unchanged
        self.assertEqual(tokens[0].get_failcount(), 6)
        self.assertEqual(tokens[1].get_failcount(), 5)

        # send the correct OTP value
        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"user": "cornelius",
                                                 "transaction_id":
                                                     transaction_id,
                                                 "pass": "359152"}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            detail = res.json.get("detail")
            self.assertTrue(result.get("value"))

        # Failcounter for the first token is reset
        # Failcounter for the second token is unchanged
        self.assertEqual(tokens[0].get_failcount(), 0)
        self.assertEqual(tokens[1].get_failcount(), 5)

        # Set the same failcount for both tokens
        tokens[0].set_failcount(5)
        tokens[0].save()

        # trigger a challenge for both tokens
        with self.app.test_request_context('/validate/triggerchallenge',
                                           method='POST',
                                           data={"user": "cornelius"},
                                           headers={"Authorization": self.at}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            detail = res.json.get("detail")
            transaction_id = detail.get("transaction_id")

        # send an incorrect OTP value
        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"user": "cornelius",
                                                 "transaction_id": transaction_id,
                                                 "pass": "111111"}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            detail = res.json.get("detail")
            self.assertFalse(result.get("value"))

        # Failcounter for both tokens are increased
        self.assertEqual(tokens[0].get_failcount(), 6)
        self.assertEqual(tokens[1].get_failcount(), 6)

        # delete the tokens
        for serial in chalresp_serials:
            remove_token(serial=serial)

    def test_11c_challenge_response_timezone(self):
        # Since we write the challenge timestamps in UTC there is no easy way
        # to test servers in different timezones with mocking.
        # We would need to verify some timestamp the server emits in local time.
        self.setUp_user_realms()
        serial = "CHALRESP1"
        pin = "chalresp1"
        # create a token and assign to the user
        init_token({'serial': serial,
                    'type': 'hotp',
                    'otpkey': self.otpkey,
                    'pin': pin},
                   user=User("cornelius", self.realm1))

        # set a chalresp policy for HOTP
        pol = Policy('pol_chal_resp_tz', action='challenge_response=hotp',
                     scope='authentication', realm='', active=True)
        pol.save()

        # create the challenge by authenticating with the OTP PIN
        with Replace('privacyidea.models.utils.datetime',
                     test_datetime(2020, 6, 13, 1, 2, 3,
                                   tzinfo=datetime.timezone(datetime.timedelta(hours=+5)))):
            with self.app.test_request_context('/validate/check',
                                               method='POST',
                                               data={"user": "cornelius",
                                                     "pass": pin}):
                res = self.app.full_dispatch_request()
                self.assertTrue(res.status_code == 200, res)
                result = res.json.get("result")
                detail = res.json.get("detail")
                self.assertFalse(result.get("value"))
                self.assertEqual(detail.get("message"), _("please enter otp: "))
                transaction_id = detail.get("transaction_id")

        # send the OTP value while being an hour too early (timezone +1)
        # This should not happen unless there is a server misconfiguration
        # The transaction should not be removed by the janitor
        with Replace('privacyidea.models.challenge.datetime',
                     test_datetime(2020, 6, 13, 1, 2, 4,
                                   tzinfo=datetime.timezone(datetime.timedelta(hours=+6)))):
            with self.app.test_request_context('/validate/check',
                                               method='POST',
                                               data={"user": "cornelius",
                                                     "transaction_id": transaction_id,
                                                     "pass": "755224"}):
                res = self.app.full_dispatch_request()
                self.assertTrue(res.status_code == 200, res)
                result = res.json.get("result")
                self.assertFalse(result.get("value"))

        # send the OTP value while being an hour too late (timezone -1)
        with Replace('privacyidea.models.challenge.datetime',
                     test_datetime(2020, 6, 13, 1, 2, 4,
                                   tzinfo=datetime.timezone(datetime.timedelta(hours=+1)))):
            with self.app.test_request_context('/validate/check',
                                               method='POST',
                                               data={"user": "cornelius",
                                                     "transaction_id": transaction_id,
                                                     "pass": "755224"}):
                res = self.app.full_dispatch_request()
                self.assertTrue(res.status_code == 200, res)
                result = res.json.get("result")
                self.assertFalse(result.get("value"))

        # check that no usable challenge remains. The DB janitor deletes the
        # expired row; the Redis cache reaps via TTL, so an expired challenge
        # can still be present there briefly - but it is no longer valid, which
        # is what every consumer checks. Assert on validity, not raw presence,
        # so the test is backend-agnostic.
        self.assertFalse([c for c in get_challenges(transaction_id=transaction_id) if c.is_valid()])

        # delete the token
        remove_token(serial=serial)
        pol.delete()

    def test_12_challenge_response_sms(self):
        unassign_token(self.serials[0])
        # set a chalresp policy for SMS
        with self.app.test_request_context('/policy/pol_chal_resp',
                                           data={'action': "challenge_response=sms",
                                                 'scope': "authentication",
                                                 'realm': '',
                                                 'active': True},
                                           method='POST',
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            self.assertTrue(result["status"] is True, result)
            self.assertGreaterEqual(result['value']['setPolicy pol_chal_resp'], 1, result)

        serial = "CHALRESP2"
        pin = "chalresp2"
        # create a token and assign to the user
        init_token({"serial": serial,
                    "type": "sms",
                    "otpkey": self.otpkey,
                    "phone": "123456",
                    "pin": pin}, user=User("cornelius", self.realm1))
        # create the challenge by authenticating with the OTP PIN
        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"user": "cornelius",
                                                 "pass": pin}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            detail = res.json.get("detail")
            self.assertFalse(result.get("value"))
            self.assertIn("The PIN was correct, but the SMS could not be sent", detail.get("message"),
                          detail.get("message"))

        # disable the token. The detail->message should be empty
        r = enable_token(serial=serial, enable=False)
        self.assertEqual(r, True)
        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"user": "cornelius",
                                                 "pass": pin}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            detail = res.json.get("detail")
            self.assertFalse(result.get("value"))
            self.assertEqual("Token is disabled", detail.get("message"))

        # delete the token
        remove_token(serial=serial)

    @smtpmock.activate
    def test_13_challenge_response_email(self):
        smtpmock.setdata(response={"hans@dampf.com": (200, 'OK')})
        # set a chalresp policy for Email
        with self.app.test_request_context('/policy/pol_chal_resp',
                                           data={'action': "challenge_response=email",
                                                 'scope': "authentication",
                                                 'realm': '',
                                                 'active': True},
                                           method='POST',
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            self.assertTrue(result["status"] is True, result)
            self.assertGreaterEqual(result['value']['setPolicy pol_chal_resp'], 1, result)

        serial = "CHALRESP3"
        pin = "chalresp3"
        # create a token and assign to the user
        init_token({"serial": serial,
                    "type": "email",
                    "otpkey": self.otpkey,
                    "email": "hans@dampf.com",
                    "pin": pin}, user=User("cornelius", self.realm1))
        # create the challenge by authenticating with the OTP PIN
        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"user": "cornelius",
                                                 "pass": pin}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            detail = res.json.get("detail")
            self.assertFalse(result.get("value"))
            self.assertEqual(detail.get("message"), _("Enter the OTP from the Email"))
            transaction_id = detail.get("transaction_id")

        # send the OTP value
        # Test with parameter state.
        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"user": "cornelius",
                                                 "state": transaction_id,
                                                 "pass": "359152"}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            self.assertTrue(result.get("value"))

        # delete the token
        remove_token(serial=serial)

    def test_14_check_validity_period(self):
        serial = "VP001"
        password = serial
        init_token({"serial": serial,
                    "type": "spass",
                    "pin": password}, user=User("cornelius", self.realm1))

        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"user": "cornelius",
                                                 "pass": password}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            self.assertTrue(result.get("value"))

        # Set validity period
        token_obj = get_tokens(serial=serial)[0]
        token_obj.set_validity_period_end("2015-01-01T10:00+0200")
        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"user": "cornelius",
                                                 "pass": password}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            self.assertFalse(result.get("value"))
            details = res.json.get("detail")
            self.assertTrue("Outside validity period" in details.get("message"))

        token_obj.set_validity_period_end("1999-01-01T10:00+0200")
        token_obj.set_validity_period_start("1998-01-01T10:00+0200")

        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"user": "cornelius",
                                                 "pass": password}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            self.assertFalse(result.get("value"))
            details = res.json.get("detail")
            self.assertTrue("Outside validity period" in details.get("message"))

        # delete the token
        remove_token(serial="VP001")

    def test_15_validate_at_sign(self):
        serial1 = "Split001"
        serial2 = "Split002"
        init_token({"serial": serial1,
                    "type": "spass",
                    "pin": serial1}, user=User("cornelius", self.realm1))

        init_token({"serial": serial2,
                    "type": "spass",
                    "pin": serial2}, user=User("cornelius", self.realm2))

        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"user": "cornelius",
                                                 "pass": serial1}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            self.assertTrue(result.get("value"))

        set_privacyidea_config("splitAtSign", "0")
        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"user": "cornelius@" + self.realm2,
                                                 "pass": serial2}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 400, res)

        set_privacyidea_config("splitAtSign", "1")
        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"user": "cornelius@" + self.realm2,
                                                 "pass": serial2}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            self.assertTrue(result.get("value"))

        # Also test url-encoded parameters
        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"user": "cornelius%40" + self.realm2,
                                                 "pass": serial2}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            self.assertTrue(result.get("value"))

        # The default behaviour - if the config entry does not exist,
        # is to split the @Sign
        delete_privacyidea_config("splitAtSign")
        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"user": "cornelius@" + self.realm2,
                                                 "pass": serial2}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            self.assertTrue(result.get("value"))

    def test_16_autoresync_hotp(self):
        serial = "autosync1"
        token = init_token({"serial": serial,
                            "otpkey": self.otpkey,
                            "pin": "async"}, User("cornelius", self.realm2))
        set_privacyidea_config("AutoResync", True)
        token.set_sync_window(10)
        token.set_count_window(5)
        # counter = 8, is out of sync
        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"user": "cornelius@" + self.realm2,
                                                 "pass": "async399871"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(res.status_code, 200)
            result = res.json.get("result")
            self.assertEqual(result.get("value"), False)
            # The autoresync is recorded in the audit log only
            self.assertEqual("wrong otp value", res.json.get("detail").get("message"))
            self.assertNotIn(LOG_AUTORESYNC_KEY, res.json.get("detail"))
        audit_entry = self.find_most_recent_audit_entry(action='* /validate/check')
        self.assertEqual("wrong otp value,autoresync started", audit_entry.get("info"))

        # counter = 8 again, is not the next value
        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"user": "cornelius@" + self.realm2,
                                                 "pass": "async399871"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(res.status_code, 200)
            self.assertFalse(res.json.get("result").get("value"))
            self.assertEqual("wrong otp value", res.json.get("detail").get("message"))
        audit_entry = self.find_most_recent_audit_entry(action='* /validate/check')
        self.assertEqual("wrong otp value,autoresync failed", audit_entry.get("info"))

        # The failed autoresync is reset, counter = 8 starts a new one
        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"user": "cornelius@" + self.realm2,
                                                 "pass": "async399871"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(res.status_code, 200)
            self.assertFalse(res.json.get("result").get("value"))

        # counter = 9, will be autosynced.
        # Authentication is successful
        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"user": "cornelius@" + self.realm2,
                                                 "pass": "async520489"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(res.status_code, 200)
            result = res.json.get("result")
            self.assertEqual(result.get("value"), True)
            self.assertEqual("matching 1 tokens", res.json.get("detail").get("message"))
            self.assertNotIn(LOG_AUTORESYNC_KEY, res.json.get("detail"))
        audit_entry = self.find_most_recent_audit_entry(action='* /validate/check')
        self.assertEqual("matching 1 tokens,autoresync successful", audit_entry.get("info"))

        delete_privacyidea_config("AutoResync")
        remove_token(serial)

    def test_16_autoresync_hotp_via_multichallenge(self):
        serial = "autosync1"
        token = init_token({"serial": serial,
                            "otpkey": self.otpkey,
                            "pin": "async"}, User("cornelius", self.realm2))
        set_privacyidea_config("AutoResync", True)
        set_policy(name="mcr_resync", scope=SCOPE.AUTH, action=PolicyAction.RESYNC_VIA_MULTICHALLENGE)
        token.set_sync_window(10)
        token.set_count_window(5)
        # counter = 8, is out of sync
        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"user": "cornelius@" + self.realm2,
                                                 "pass": "async399871"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(res.status_code, 200)
            result = res.json.get("result")
            detail = res.json.get("detail")
            self.assertEqual(detail.get('multi_challenge')[0].get("message"),
                             'To resync your token, please enter the next OTP value')
            self.assertEqual(result.get("value"), False)
            transaction_id = res.json.get("detail").get("transaction_id")
            self.assertTrue(transaction_id)
            self.assertNotIn(LOG_AUTORESYNC_KEY, detail)
        audit_entry = self.find_most_recent_audit_entry(action='* /validate/check')
        self.assertEqual("To resync your token, please enter the next OTP value,autoresync started",
                         audit_entry.get("info"))

        # A false response will fail
        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"user": "cornelius@" + self.realm2,
                                                 "transaction_id": transaction_id,
                                                 "pass": "520111"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(res.status_code, 200)
            result = res.json.get("result")
            self.assertFalse(result.get("value"))

        # counter = 9, will be autosynced.
        # Authentication is successful
        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"user": "cornelius@" + self.realm2,
                                                 "transaction_id": transaction_id,
                                                 "pass": "520489"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(res.status_code, 200)
            result = res.json.get("result")
            self.assertEqual(result.get("value"), True)
            self.assertNotIn(LOG_AUTORESYNC_KEY, res.json.get("detail"))
        audit_entry = self.find_most_recent_audit_entry(action='* /validate/check')
        self.assertEqual("Found matching challenge,autoresync successful", audit_entry.get("info"))

        delete_privacyidea_config("AutoResync")
        remove_token(serial)
        delete_policy("mcr_resync")

    def _setup_resync_challenge_token(self, user: User) -> None:
        hotp = init_token({"serial": "resync_hotp", "otpkey": self.otpkey, "pin": "resync"}, user)
        self.addCleanup(remove_token, "resync_hotp")
        hotp.set_sync_window(10)
        hotp.set_count_window(5)
        hotp.token.save()
        set_privacyidea_config("AutoResync", True)
        self.addCleanup(delete_privacyidea_config, "AutoResync")
        set_policy("mcr_resync", scope=SCOPE.AUTH, action=PolicyAction.RESYNC_VIA_MULTICHALLENGE)
        self.addCleanup(delete_policy, "mcr_resync")
        set_policy("cr_hotp", scope=SCOPE.AUTH, action=f"{PolicyAction.CHALLENGERESPONSE}=hotp totp")
        self.addCleanup(delete_policy, "cr_hotp")

    def _validate_check(self, data: dict) -> dict:
        with self.app.test_request_context('/validate/check', method='POST', data=data):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res.json)
            return res.json

    @smtpmock.activate
    def test_16_autoresync_via_multichallenge_keeps_the_triggered_challenges(self):
        """
        A PIN that triggers several challenges keeps all of them. The challenge of the token that waits for the next
        OTP value asks for it, and answering it with that value resyncs the token.
        """
        smtpmock.setdata(response={"hans@dampf.com": (200, 'OK')})
        user = User("cornelius", self.realm2)
        self._setup_resync_challenge_token(user)
        init_token({"type": "email", "serial": "resync_email", "otpkey": "31323334353637383930313233343536373839AA",
                    "email": "hans@dampf.com", "pin": "resync"}, user)
        self.addCleanup(remove_token, "resync_email")
        login = {"user": user.login, "realm": user.realm}

        # counter = 8, is out of sync. The PIN matches both tokens, so no resync challenge is created.
        res = self._validate_check({**login, "pass": "resync399871"})
        self.assertFalse(res["result"]["value"], res)
        self.assertNotIn("multi_challenge", res["detail"], res)

        clear_authentication_log()
        res = self._validate_check({**login, "pass": "resync"})
        self.assertEqual(AUTH_RESPONSE.CHALLENGE, res["result"]["authentication"], res)
        detail = res["detail"]
        messages = {challenge["serial"]: challenge["message"] for challenge in detail["multi_challenge"]}
        resync_message = "To resync your token, please enter the next OTP value"
        email_message = _("Enter the OTP from the Email")
        self.assertDictEqual({"resync_email": email_message, "resync_hotp": resync_message}, messages)
        self.assertListEqual([email_message, resync_message], detail["messages"])
        # The message joins the set of messages, in no fixed order
        self.assertIn(detail["message"], {f"{email_message}, {resync_message}", f"{resync_message}, {email_message}"})
        self.assertTrue(smtpmock.get_sent_message())
        transaction_id = detail["transaction_id"]
        assert_authentication_log([AuthEventType.CHALLENGE_TRIGGERED], transaction_id=transaction_id)

        # counter = 9, will be autosynced
        res = self._validate_check({**login, "transaction_id": transaction_id, "pass": "520489"})
        self.assertTrue(res["result"]["value"], res)
        audit_entry = self.find_most_recent_audit_entry(action='* /validate/check')
        self.assertEqual("Found matching challenge,autoresync successful", audit_entry.get("info"))

    def test_16_autoresync_via_multichallenge_keeps_the_challenge_of_a_single_token(self):
        """
        The challenge a PIN triggers for a single token waiting for the next OTP value asks for that value, and
        answering it with that value resyncs the token.
        """
        user = User("cornelius", self.realm2)
        self._setup_resync_challenge_token(user)
        login = {"user": user.login, "realm": user.realm}

        # counter = 8, is out of sync. The resync challenge it gets is not answered.
        res = self._validate_check({**login, "pass": "resync399871"})
        self.assertTrue(res["detail"]["transaction_id"], res)

        clear_authentication_log()
        res = self._validate_check({**login, "pass": "resync"})
        self.assertEqual(AUTH_RESPONSE.CHALLENGE, res["result"]["authentication"], res)
        detail = res["detail"]
        self.assertEqual(1, len(detail["multi_challenge"]), res)
        self.assertEqual("To resync your token, please enter the next OTP value",
                         detail["multi_challenge"][0]["message"])
        assert_authentication_log([AuthEventType.CHALLENGE_TRIGGERED], transaction_id=detail["transaction_id"])

        # counter = 9, will be autosynced
        res = self._validate_check({**login, "transaction_id": detail["transaction_id"], "pass": "520489"})
        self.assertTrue(res["result"]["value"], res)
        audit_entry = self.find_most_recent_audit_entry(action='* /validate/check')
        self.assertEqual("Found matching challenge,autoresync successful", audit_entry.get("info"))

    def test_16_autoresync_hotp_value_in_window_drops_the_pending_resync(self):
        """
        A value in the normal window after one that started an autoresync shows that the token is in sync, so the
        next challenge does not ask to resync it.
        """
        user = User("cornelius", self.realm2)
        self._setup_resync_challenge_token(user)
        login = {"user": user.login, "realm": user.realm}

        # counter = 8, is out of sync. The resync challenge it gets is not answered.
        res = self._validate_check({**login, "pass": "resync399871"})
        self.assertEqual("To resync your token, please enter the next OTP value", res["detail"]["message"], res)
        # counter = 0, in the window
        res = self._validate_check({**login, "pass": "resync755224"})
        self.assertTrue(res["result"]["value"], res)
        token_info = get_one_token(serial="resync_hotp").get_tokeninfo()
        self.assertNotIn("otp1c", token_info)
        self.assertNotIn("dueDate", token_info)

        res = self._validate_check({**login, "pass": "resync"})
        self.assertEqual(AUTH_RESPONSE.CHALLENGE, res["result"]["authentication"], res)
        self.assertEqual(_("please enter otp: "), res["detail"]["multi_challenge"][0]["message"], res)

    def test_16_autoresync_totp_value_in_window_drops_the_pending_resync(self):
        """
        A TOTP value of a clock that was off for a moment starts an autoresync. The next value in the normal window
        shows that the token is in sync, so the next challenge does not ask to resync it.
        """
        user = User("cornelius", self.realm2)
        self._setup_resync_challenge_token(user)
        totp = init_token({"type": "totp", "serial": "resync_totp", "otpkey": self.otpkey, "pin": "clock",
                           "timeStep": 30}, user)
        self.addCleanup(remove_token, "resync_totp")
        login = {"user": user.login, "realm": user.realm}
        now = time.time()

        # Ten minutes behind is out of the window, but in the sync window. The resync challenge it gets is not
        # answered.
        res = self._validate_check({**login, "pass": "clock" + totp.get_otp(time_seconds=now - 600)[2]})
        self.assertEqual("To resync your token, please enter the next OTP value", res["detail"]["message"], res)
        res = self._validate_check({**login, "pass": "clock" + totp.get_otp(time_seconds=now)[2]})
        self.assertTrue(res["result"]["value"], res)

        res = self._validate_check({**login, "pass": "clock"})
        self.assertEqual(AUTH_RESPONSE.CHALLENGE, res["result"]["authentication"], res)
        self.assertEqual(_("please enter otp: "), res["detail"]["multi_challenge"][0]["message"], res)

    def test_16_autoresync_expired_is_not_asked_for(self):
        """
        After the AutoResyncTimeout the next OTP value can no longer complete the autoresync, so no challenge asks for
        it.
        """
        user = User("cornelius", self.realm2)
        self._setup_resync_challenge_token(user)
        login = {"user": user.login, "realm": user.realm}

        # counter = 8, is out of sync
        res = self._validate_check({**login, "pass": "resync399871"})
        self.assertEqual("To resync your token, please enter the next OTP value", res["detail"]["message"], res)
        get_one_token(serial="resync_hotp").write_tokeninfo("dueDate", int(time.time()) - 1)

        res = self._validate_check({**login, "pass": "resync"})
        self.assertEqual(AUTH_RESPONSE.CHALLENGE, res["result"]["authentication"], res)
        self.assertEqual(_("please enter otp: "), res["detail"]["multi_challenge"][0]["message"], res)
        res = self._validate_check({**login, "pass": "resync000000"})
        self.assertFalse(res["result"]["value"], res)
        self.assertNotIn("multi_challenge", res["detail"], res)

    def test_16_autoresync_totp_expired_is_not_asked_for(self):
        """
        A TOTP token waits for the next OTP value of an autoresync only until the AutoResyncTimeout is over, so
        afterwards no challenge asks for it.
        """
        user = User("cornelius", self.realm2)
        self._setup_resync_challenge_token(user)
        totp = init_token({"type": "totp", "serial": "resync_totp", "otpkey": self.otpkey, "pin": "clock",
                           "timeStep": 30}, user)
        self.addCleanup(remove_token, "resync_totp")
        login = {"user": user.login, "realm": user.realm}
        resync_message = "To resync your token, please enter the next OTP value"

        # Ten minutes behind is out of the window, but in the sync window
        res = self._validate_check({**login, "pass": "clock" + totp.get_otp(time_seconds=time.time() - 600)[2]})
        self.assertEqual(resync_message, res["detail"]["message"], res)
        res = self._validate_check({**login, "pass": "clock"})
        self.assertEqual(resync_message, res["detail"]["multi_challenge"][0]["message"], res)
        get_one_token(serial="resync_totp").write_tokeninfo("dueDate", int(time.time()) - 1)

        res = self._validate_check({**login, "pass": "clock"})
        self.assertEqual(AUTH_RESPONSE.CHALLENGE, res["result"]["authentication"], res)
        self.assertEqual(_("please enter otp: "), res["detail"]["multi_challenge"][0]["message"], res)

    @smtpmock.activate
    def test_16_autoresync_email_challenge_asks_for_resync(self):
        """
        An email token runs the autoresync of a HOTP token, so its challenge asks for the next OTP value like that of
        any other token waiting for it, and answering with that value resyncs the token.
        """
        smtpmock.setdata(response={"hans@dampf.com": (200, 'OK')})
        user = User("cornelius", self.realm2)
        self._setup_resync_challenge_token(user)
        email = init_token({"type": "email", "serial": "resync_email", "otpkey": self.otpkey,
                            "email": "hans@dampf.com", "pin": "mail"}, user)
        self.addCleanup(remove_token, "resync_email")
        email.set_sync_window(10)
        email.set_count_window(5)
        email.token.save()
        login = {"user": user.login, "realm": user.realm}

        resync_message = "To resync your token, please enter the next OTP value"

        # counter = 8, is out of sync
        res = self._validate_check({**login, "pass": "mail399871"})
        self.assertFalse(res["result"]["value"], res)
        self.assertEqual(resync_message, res["detail"]["message"], res)

        res = self._validate_check({**login, "pass": "mail"})
        self.assertEqual(AUTH_RESPONSE.CHALLENGE, res["result"]["authentication"], res)
        self.assertEqual(resync_message, res["detail"]["multi_challenge"][0]["message"], res)
        self.assertTrue(smtpmock.get_sent_message())

        # counter = 9, will be autosynced
        res = self._validate_check({**login, "transaction_id": res["detail"]["transaction_id"], "pass": "520489"})
        self.assertTrue(res["result"]["value"], res)
        audit_entry = self.find_most_recent_audit_entry(action='* /validate/check')
        self.assertEqual("Found matching challenge,autoresync successful", audit_entry.get("info"))

    def test_16_autoresync_hotp_otponly(self):
        # The audit entry names the requested token, so the audit info does not repeat its serial
        serial = "autosync_otponly"
        token = init_token({"serial": serial, "otpkey": self.otpkey})
        set_privacyidea_config("AutoResync", True)
        token.set_sync_window(10)
        token.set_count_window(5)
        # counter = 8, is out of sync
        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"serial": serial, "otponly": "1", "pass": "399871"},
                                           headers={"Authorization": self.at}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code)
            self.assertFalse(res.json.get("result").get("value"))
            self.assertNotIn(LOG_AUTORESYNC_KEY, res.json.get("detail"))
        audit_entry = self.find_most_recent_audit_entry(action='* /validate/check')
        self.assertEqual(serial, audit_entry.get("serial"))
        self.assertEqual("OTP verification failed.,autoresync started", audit_entry.get("info"))

        # counter = 9, will be autosynced
        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"serial": serial, "otponly": "1", "pass": "520489"},
                                           headers={"Authorization": self.at}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code)
            self.assertTrue(res.json.get("result").get("value"))
        audit_entry = self.find_most_recent_audit_entry(action='* /validate/check')
        self.assertEqual(serial, audit_entry.get("serial"))
        self.assertEqual("autoresync successful", audit_entry.get("info"))

        delete_privacyidea_config("AutoResync")
        remove_token(serial)

    def test_16_autoresync_hotp_several_tokens(self):
        # Two tokens with the same PIN: the response names neither, so the audit info names the resynced token
        token = init_token({"serial": "autosync1", "otpkey": self.otpkey, "pin": "async"},
                           User("cornelius", self.realm2))
        init_token({"serial": "autosync2", "otpkey": "abcdef" * 6, "pin": "async"}, User("cornelius", self.realm2))
        set_privacyidea_config("AutoResync", True)
        token.set_sync_window(10)
        token.set_count_window(5)
        # counter = 8, is out of sync for autosync1 and not a value of autosync2
        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"user": "cornelius@" + self.realm2,
                                                 "pass": "async399871"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code)
            self.assertFalse(res.json.get("result").get("value"))
            self.assertNotIn("serial", res.json.get("detail"))
        audit_entry = self.find_most_recent_audit_entry(action='* /validate/check')
        self.assertEqual("wrong otp value,autoresync started for autosync1", audit_entry.get("info"))

        delete_privacyidea_config("AutoResync")
        remove_token("autosync1")
        remove_token("autosync2")

    def test_17_auth_timelimit_success(self):
        user = User("timelimituser", realm=self.realm2)
        pin = "spass"
        # create a token
        token = init_token({"type": "spass",
                            "pin": pin}, user=user)

        # set policy for timelimit
        set_policy(name="pol_time1",
                   scope=SCOPE.AUTHZ,
                   action="{0!s}=2/20s".format(PolicyAction.AUTHMAXSUCCESS))

        for i in [1, 2]:
            with self.app.test_request_context('/validate/check',
                                               method='POST',
                                               data={"user": "timelimituser",
                                                     "realm": self.realm2,
                                                     "pass": pin}):
                res = self.app.full_dispatch_request()
                self.assertTrue(res.status_code == 200, res)
                result = res.json.get("result")
                self.assertEqual(result.get("value"), True)

        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"user": "timelimituser",
                                                 "realm": self.realm2,
                                                 "pass": pin}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            self.assertEqual(result.get("value"), False)

        delete_policy("pol_time1")
        remove_token(token.token.serial)

    def test_18_auth_timelimit_fail(self):
        user = User("timelimituser", realm=self.realm2)
        pin = "spass"
        # create a token
        token = init_token({"type": "spass", "pin": pin}, user=user)

        # set policy for timelimit
        set_policy(name="pol_time1",
                   scope=SCOPE.AUTHZ,
                   action="{0!s}=2/20s".format(PolicyAction.AUTHMAXFAIL))

        for i in [1, 2]:
            with self.app.test_request_context('/validate/check',
                                               method='POST',
                                               data={"user": "timelimituser",
                                                     "realm": self.realm2,
                                                     "pass": "wrongpin"}):
                res = self.app.full_dispatch_request()
                self.assertTrue(res.status_code == 200, res)
                result = res.json.get("result")
                self.assertEqual(result.get("value"), False)

        # Now we do the correct authentication, but
        # as already two authentications failed, this will fail, too
        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"user": "timelimituser",
                                                 "realm": self.realm2,
                                                 "pass": pin}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            self.assertEqual(result.get("value"), False)
            details = res.json.get("detail")
            self.assertEqual(details.get("message"),
                             "Only 2 failed authentications per 0:00:20 allowed.")

        delete_policy("pol_time1")
        remove_token(token.token.serial)

    def test_19_validate_passthru(self):
        # user passthru, realm: self.realm2, passwd: pthru
        set_policy(name="pthru", scope=SCOPE.AUTH, action=PolicyAction.PASSTHRU)

        # Passthru with GET request
        with self.app.test_request_context(
                '/validate/check',
                method='GET',
                query_string={"user": "passthru",
                              "realm": self.realm2,
                              "pass": "pthru"}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            self.assertEqual(result.get("value"), True)

        # Passthru with POST Request
        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"user": "passthru",
                                                 "realm": self.realm2,
                                                 "pass": "pthru"}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            self.assertEqual(result.get("value"), True)

        # Test if the policies "reset_all_tokens" and "passthru" work out fine at the same time
        set_policy(name="reset_all_tokens", scope=SCOPE.AUTH, action=PolicyAction.RESETALLTOKENS)
        # Passthru with POST Request
        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"user": "passthru",
                                                 "realm": self.realm2,
                                                 "pass": "pthru"}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            self.assertEqual(result.get("value"), True)

        delete_policy("reset_all_tokens")
        delete_policy("pthru")

    def test_20_questionnaire(self):
        pin = "pin"
        serial = "QUST1234"
        questions = {"frage1": "antwort1",
                     "frage2": "antwort2",
                     "frage3": "antwort3"}
        j_questions = json.dumps(questions)

        with self.app.test_request_context('/token/init',
                                           method='POST',
                                           data={"type": "question",
                                                 "pin": pin,
                                                 "serial": serial,
                                                 "questions": j_questions},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 400, res)

        set_privacyidea_config("question.num_answers", 2)
        with self.app.test_request_context('/token/init',
                                           method='POST',
                                           data={"type": "question",
                                                 "pin": pin,
                                                 "serial": serial,
                                                 "questions": j_questions},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            value = result.get("value")
            self.assertEqual(value, True)

        # Start a challenge
        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"serial": serial,
                                                 "pass": pin}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            self.assertFalse(result.get("value"))
            detail = res.json.get("detail")
            transaction_id = detail.get("transaction_id")
            question = detail.get("message")
            self.assertTrue(question in questions)

        # Respond to the challenge
        answer = questions[question]
        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"serial": serial,
                                                 "transaction_id":
                                                     transaction_id,
                                                 "pass": answer}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            self.assertEqual(result.get("value"), True)

    def test_21_validate_disabled(self):
        # test a user with two tokens and otppin=userstore.
        # One token is disabled. But the user must be able to login with the
        # 2nd token
        # user disableduser, realm: self.realm2, passwd: superSecret
        set_policy(name="disabled",
                   scope=SCOPE.AUTH,
                   action="{0!s}={1!s}".format(PolicyAction.OTPPIN, "userstore"))
        # enroll two tokens
        r = init_token({"type": "spass", "serial": "spass1d"},
                       user=User("disableduser", self.realm2))
        r = init_token({"type": "spass", "serial": "spass2d"},
                       user=User("disableduser", self.realm2))
        # disable first token
        r = enable_token("spass1d", False)
        self.assertEqual(r, True)
        # Check that the user still can authenticate with the 2nd token
        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"user": "disableduser",
                                                 "realm": self.realm2,
                                                 "pass": "superSecret"}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            self.assertEqual(result.get("value"), True)

        # disable 2nd token
        r = enable_token("spass2d", False)
        r = enable_token("spass1d")
        self.assertEqual(r, True)
        # Check that the user still can authenticate with the first token
        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"user": "disableduser",
                                                 "realm": self.realm2,
                                                 "pass": "superSecret"}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            self.assertEqual(result.get("value"), True)

        delete_policy("disabled")

    def test_22_validate_locked(self):
        # test a user with two tokens
        # One token is locked/revoked.
        #  But the user must be able to login with the 2nd token
        # user lockeduser, realm: self.realm2
        # enroll two tokens
        user = "lockeduser"
        set_policy(name="locked",
                   scope=SCOPE.AUTH,
                   action="{0!s}={1!s}".format(PolicyAction.OTPPIN, "tokenpin"))
        r = init_token({"type": "spass", "serial": "spass1l",
                        "pin": "locked"},
                       user=User(user, self.realm2))
        r = init_token({"type": "spass", "serial": "spass2l",
                        "pin": "locked"},
                       user=User(user, self.realm2))
        # disable first token
        r = revoke_token("spass1l")
        self.assertEqual(r, True)
        # Check that the user still can authenticate with the 2nd token
        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"user": user,
                                                 "realm": self.realm2,
                                                 "pass": "locked"}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            self.assertEqual(result.get("value"), True)

        remove_token("spass1l")
        remove_token("spass2l")
        delete_policy("locked")

    def test_23_pass_no_user_and_pass_no_token(self):
        # Test with pass_no_user AND with pass_no_token.
        user = "passthru"
        user_no_token = "usernotoken"
        pin = "mypin"
        serial = "t23"
        set_policy(name="pass_no",
                   scope=SCOPE.AUTH,
                   action="{0!s},{1!s}".format(PolicyAction.PASSONNOTOKEN,
                                               PolicyAction.PASSONNOUSER))

        r = init_token({"type": "spass", "serial": serial,
                        "pin": pin}, user=User(user, self.realm2))
        self.assertTrue(r)

        r = get_tokens(user=User(user, self.realm2), count=True)
        self.assertEqual(r, 1)
        # User can authenticate with his SPASS token
        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"user": user,
                                                 "realm": self.realm2,
                                                 "pass": pin}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            self.assertEqual(result.get("value"), True)
            detail = res.json.get("detail")
            self.assertEqual(detail.get("serial"), serial)

        # User that does not exist, can authenticate
        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"user": "doesNotExist",
                                                 "realm": self.realm2,
                                                 "pass": pin}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            self.assertEqual(result.get("value"), True)
            detail = res.json.get("detail")
            self.assertEqual(detail.get("message"),
                             "user does not exist, accepted "
                             "due to 'pass_no'")

        # Creating a notification event. The non-existing user must
        # still be able to pass!
        eid = set_event("notify", event=["validate_check"], action="sendmail",
                        handlermodule="UserNotification", conditions={"token_locked": True})

        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"user": "doesNotExist",
                                                 "realm": self.realm2,
                                                 "pass": pin}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            self.assertEqual(result.get("value"), True)
            detail = res.json.get("detail")
            self.assertEqual(detail.get("message"),
                             "user does not exist, accepted "
                             "due to 'pass_no'")

        delete_event(eid)

        r = get_tokens(user=User(user, self.realm2), count=True)
        self.assertEqual(r, 1)
        # User with no token can authenticate
        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"user": user_no_token,
                                                 "realm": self.realm2,
                                                 "pass": pin}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            self.assertEqual(result.get("value"), True)
            detail = res.json.get("detail")
            self.assertEqual(detail.get("message"),
                             "user has no token, "
                             "accepted due to 'pass_no'")

        r = get_tokens(user=User(user, self.realm2), count=True)
        self.assertEqual(r, 1)

        # user with wrong password fails to authenticate
        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"user": user,
                                                 "realm": self.realm2,
                                                 "pass": "wrongPiN"}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            self.assertEqual(result.get("value"), False)
            detail = res.json.get("detail")
            self.assertEqual(detail.get("message"),
                             "wrong otp pin")

        delete_policy("pass_no")
        remove_token(serial)

        # User that does not exist, can NOT authenticate after removing the
        # policy
        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"user": "doesNotExist",
                                                 "realm": self.realm2,
                                                 "pass": pin}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 400, res)
            detail = res.json.get("detail")
            self.assertEqual(detail, None)

    def test_23a_pass_no_user_resolver(self):
        # Now we set a policy, that a non existing user will authenticate
        set_policy(name="pol1",
                   scope=SCOPE.AUTH,
                   action="{0}, {1}, {2}, {3}=none".format(
                       PolicyAction.RESETALLTOKENS,
                       PolicyAction.PASSONNOUSER,
                       PolicyAction.PASSONNOTOKEN,
                       PolicyAction.OTPPIN
                   ),
                   realm=self.realm1)
        # Check that the non existing user MisterX is allowed to authenticate
        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"user": "MisterX",
                                                 "realm": self.realm1,
                                                 "pass": "secret"}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            detail = res.json.get("detail")
            self.assertEqual(detail.get("message"),
                             'user does not exist, accepted due to \'pol1\'')
        delete_policy("pol1")

    @responses.activate
    def test_24_trigger_challenge(self):
        setup_sms_gateway()

        self.setUp_user_realms()
        self.setUp_user_realm2()
        serial = "sms01"
        pin = "pin"
        user = "passthru"
        r = init_token({"type": "sms", "serial": serial,
                        "otpkey": self.otpkey,
                        "phone": "123456",
                        "pin": pin}, user=User(user, self.realm2))
        self.assertTrue(r)

        # Trigger challenge for serial number
        with self.app.test_request_context('/validate/triggerchallenge',
                                           method='POST',
                                           data={"serial": serial},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            self.assertEqual(result.get("value"), 1)
            self.assertEqual(result.get("authentication"), AUTH_RESPONSE.CHALLENGE)
            detail = res.json.get("detail")
            self.assertEqual(detail.get("messages")[0],
                             _("Enter the OTP from the SMS:"))
            transaction_id = detail.get("transaction_ids")[0]
            # check if serial has been added to g
            self.assertTrue(self.app_context.g.serial, detail["serial"])

        # Check authentication
        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"user": user,
                                                 "realm": self.realm2,
                                                 "transaction_id":
                                                     transaction_id,
                                                 "pass": "287082"}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            self.assertEqual(result.get("value"), True)

        # Trigger challenge for user
        with self.app.test_request_context('/validate/triggerchallenge',
                                           method='POST',
                                           data={"user": user,
                                                 "realm": self.realm2},
                                           headers={
                                               'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            self.assertEqual(result.get("value"), 1)
            self.assertEqual(result.get("authentication"), AUTH_RESPONSE.CHALLENGE)
            detail = res.json.get("detail")
            self.assertEqual(detail.get("messages")[0],
                             _("Enter the OTP from the SMS:"))
            transaction_id = detail.get("transaction_ids")[0]
            # check if serial has been added to g
            self.assertTrue(self.app_context.g.serial, detail["serial"])

        # Check authentication
        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"user": user,
                                                 "realm": self.realm2,
                                                 "transaction_id":
                                                     transaction_id,
                                                 "pass": "969429"}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            self.assertEqual(result.get("value"), True)

        remove_token(serial)

    @smtpmock.activate
    def test_25_trigger_challenge_smtp(self):
        smtpmock.setdata(response={"hans@dampf.com": (200, 'OK')})
        from privacyidea.lib.tokens.emailtoken import EMAILACTION

        self.setUp_user_realms()
        self.setUp_user_realm2()
        serial = "smtp01"
        pin = "pin"
        user = "passthru"
        r = init_token({"type": "email", "serial": serial,
                        "otpkey": self.otpkey,
                        "email": "hans@dampf.com",
                        "pin": pin}, user=User(user, self.realm2))
        self.assertTrue(r)

        set_policy("emailtext", scope=SCOPE.AUTH,
                   action="{0!s}=Dein <otp>".format(EMAILACTION.EMAILTEXT))
        set_policy("emailsubject", scope=SCOPE.AUTH,
                   action="{0!s}=Dein OTP".format(EMAILACTION.EMAILSUBJECT))

        # Trigger challenge for serial number
        with self.app.test_request_context('/validate/triggerchallenge',
                                           method='POST',
                                           data={"serial": serial},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            self.assertEqual(result.get("value"), 1)
            detail = res.json.get("detail")
            self.assertEqual(detail.get("messages")[0], _("Enter the OTP from the Email"))
            # check the send message
            sent_message = smtpmock.get_sent_message()
            self.assertTrue("RGVpbiAyODcwODI=" in sent_message)
            self.assertTrue("Subject: Dein OTP" in sent_message)

        remove_token(serial)
        delete_policy("emailtext")

    def test_26_multiple_challenge_response(self):
        # Test the challenges for multiple active tokens
        self.setUp_user_realms()
        OTPKE2 = "31323334353637383930313233343536373839AA"
        user = User("multichal", self.realm1)
        pin = "test49"
        init_token({"serial": "CR2A",
                    "type": "hotp",
                    "otpkey": OTPKE2,
                    "pin": pin}, user)
        init_token({"serial": "CR2B",
                    "type": "hotp",
                    "otpkey": self.otpkey,
                    "pin": pin}, user)
        set_policy("test49", scope=SCOPE.AUTH, action="{0!s}=hotp".format(
            PolicyAction.CHALLENGERESPONSE))
        # both tokens will be a valid challenge response token!

        transaction_id = None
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
            transaction_id = detail.get("transaction_id")
            multi_challenge = detail.get("multi_challenge")
            self.assertEqual(len(multi_challenge), 2)
            serials = {c.get("serial") for c in multi_challenge}
            self.assertEqual(serials, {"CR2A", "CR2B"})
            for challenge in multi_challenge:
                self.assertEqual(transaction_id, challenge.get("transaction_id"))
                self.assertEqual("interactive", challenge.get("client_mode"))

        # There are two challenges in the database
        r = get_challenges(transaction_id=transaction_id)
        self.assertEqual(len(r), 2)

        # check that both serials appear in the audit log
        ae = self.find_most_recent_audit_entry(action='* /validate/check')
        self.assertEqual({"CR2A", "CR2B"}, set(ae.get('serial').split(',')), ae)

        # Check the second response to the challenge, the second step in
        # challenge response:

        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"user": "multichal",
                                                 "transaction_id":
                                                     transaction_id,
                                                 "realm": self.realm1,
                                                 "pass": "287082"}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            self.assertEqual(result.get("value"), True)
            detail = res.json.get("detail")
            serial = detail.get("serial")
            self.assertEqual(serial, "CR2B")

        # No challenges in the database
        r = get_challenges(transaction_id=transaction_id)
        self.assertEqual(len(r), 0)

        remove_token("CR2A")
        remove_token("CR2B")
        delete_policy("test49")

    def test_26a_audit_serials_of_three_challenges(self):
        # The audit entry of every leg of a challenge response authentication names the
        # tokens that were involved in it
        self.setUp_user_realms()
        OTPKE2 = "31323334353637383930313233343536373839AA"
        user = User("multichal", self.realm1)
        pin = "test26a"
        # The serials are long enough that the comma separated list of all three of them
        # does not fit into a 40 character audit column
        serials = ["CR3A0000000000001", "CR3B0000000000002", "CR3C0000000000003"]
        init_token({"serial": serials[0], "type": "hotp", "otpkey": OTPKE2, "pin": pin}, user)
        init_token({"serial": serials[1], "type": "hotp", "otpkey": self.otpkey, "pin": pin}, user)
        init_token({"serial": serials[2], "type": "hotp", "genkey": 1, "pin": pin}, user)
        set_policy("test26a", scope=SCOPE.AUTH,
                   action=f"{PolicyAction.CHALLENGERESPONSE!s}=hotp")

        # First leg: the PIN triggers a challenge for each of the three tokens
        with self.app.test_request_context('/validate/check', method='POST',
                                           data={"user": "multichal", "realm": self.realm1, "pass": pin}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res)
            self.assertFalse(res.json.get("result").get("value"))
            detail = res.json.get("detail")
            transaction_id = detail.get("transaction_id")
            self.assertEqual(set(serials), {c.get("serial") for c in detail.get("multi_challenge")})

        self.assertEqual(3, len(get_challenges(transaction_id=transaction_id)))

        # All three challenged tokens are named in the audit log
        audit_entry = self.find_most_recent_audit_entry(action='* /validate/check')
        self.assertEqual(set(serials), set(audit_entry.get('serial').split(',')), audit_entry)

        # Second leg with a wrong OTP value: the tokens that were asked are still the
        # tokens the failed attempt was made against
        with self.app.test_request_context('/validate/check', method='POST',
                                           data={"user": "multichal", "realm": self.realm1,
                                                 "transaction_id": transaction_id, "pass": "111111"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res)
            self.assertFalse(res.json.get("result").get("value"))

        audit_entry = self.find_most_recent_audit_entry(action='* /validate/check')
        self.assertEqual(set(serials), set(audit_entry.get('serial').split(',')), audit_entry)

        # Third leg with the OTP value of the second token: only the token that answered
        # is named, not the two tokens that were also challenged
        with self.app.test_request_context('/validate/check', method='POST',
                                           data={"user": "multichal", "realm": self.realm1,
                                                 "transaction_id": transaction_id, "pass": "287082"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res)
            self.assertTrue(res.json.get("result").get("value"))
            self.assertEqual(serials[1], res.json.get("detail").get("serial"))

        audit_entry = self.find_most_recent_audit_entry(action='* /validate/check')
        self.assertEqual(serials[1], audit_entry.get('serial'), audit_entry)

        for serial in serials:
            remove_token(serial)
        delete_policy("test26a")

    def test_26b_event_handler_on_wrong_response_to_several_challenges(self):
        # A wrong response to the challenges of several tokens is attributed to none of them: the audit entry
        # names the challenged tokens, but an event handler does not act on them
        self.setUp_user_realms()
        user = User("multichal", self.realm1)
        pin = "test26b"
        serials = ["CR4A0001", "CR4B0002"]
        init_token({"serial": serials[0], "type": "hotp", "otpkey": self.otpkey, "pin": pin}, user)
        init_token({"serial": serials[1], "type": "hotp", "genkey": 1, "pin": pin}, user)
        set_policy("test26b", scope=SCOPE.AUTH, action=f"{PolicyAction.CHALLENGERESPONSE!s}=hotp")
        event_id = set_event("disable_on_reject", event=["validate_check"], handlermodule="Token",
                             action="disable", conditions={"result_authentication": "REJECT"})

        with self.app.test_request_context('/validate/check', method='POST',
                                           data={"user": "multichal", "realm": self.realm1, "pass": pin}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res)
            transaction_id = res.json.get("detail").get("transaction_id")

        with self.app.test_request_context('/validate/check', method='POST',
                                           data={"user": "multichal", "realm": self.realm1,
                                                 "transaction_id": transaction_id, "pass": "111111"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res)
            self.assertEqual("REJECT", res.json.get("result").get("authentication"))

        audit_entry = self.find_most_recent_audit_entry(action='* /validate/check')
        self.assertEqual(set(serials), set(audit_entry.get('serial').split(',')), audit_entry)
        for token in get_tokens(user=user):
            self.assertTrue(token.is_active(), token.get_serial())

        # A wrong value for the serial of one token is attributed to that token, and the handler acts on it
        with self.app.test_request_context('/validate/check', method='POST',
                                           data={"serial": serials[0], "pass": f"{pin}111111"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res)
            self.assertEqual("REJECT", res.json.get("result").get("authentication"))
        self.assertFalse(get_tokens(serial=serials[0])[0].is_active())
        self.assertTrue(get_tokens(serial=serials[1])[0].is_active())

        delete_event(event_id)
        for serial in serials:
            remove_token(serial)
        delete_policy("test26b")

    def test_26c_logging_handler_on_wrong_response_to_several_challenges(self):
        # A wrong response to the challenges of several tokens is attributed to none of them, so the Logging handler
        # names the tokens of the user, like the UserNotification handler
        self.setUp_user_realms()
        user = User("multichal", self.realm1)
        pin = "test26c"
        challenged_serials = ["CR5A0001", "CR5B0002"]
        init_token({"serial": challenged_serials[0], "type": "hotp", "otpkey": self.otpkey, "pin": pin}, user)
        init_token({"serial": challenged_serials[1], "type": "hotp", "genkey": 1, "pin": pin}, user)
        init_token({"serial": "CR5C0003", "type": "hotp", "genkey": 1, "pin": "other26c"}, user)
        set_policy("test26c", scope=SCOPE.AUTH, action=f"{PolicyAction.CHALLENGERESPONSE!s}=hotp")
        event_id = set_event("log_reject", event=["validate_check"], handlermodule="Logging", action="logging",
                             conditions={"result_authentication": "REJECT"},
                             options={"name": "pi-eventlogger-test26c", "message": "serial={serial}"})

        with self.app.test_request_context('/validate/check', method='POST',
                                           data={"user": "multichal", "realm": self.realm1, "pass": pin}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res)
            transaction_id = res.json.get("detail").get("transaction_id")

        with self.assertLogs("pi-eventlogger-test26c", level="INFO") as captured:
            with self.app.test_request_context('/validate/check', method='POST',
                                               data={"user": "multichal", "realm": self.realm1,
                                                     "transaction_id": transaction_id, "pass": "111111"}):
                res = self.app.full_dispatch_request()
                self.assertEqual(200, res.status_code, res)
                self.assertEqual("REJECT", res.json.get("result").get("authentication"))

        user_serials = {token.get_serial() for token in get_tokens(user=user)}
        self.assertEqual(1, len(captured.records), captured.output)
        logged_serials = set(captured.records[0].getMessage().removeprefix("serial=").split(","))
        self.assertEqual(user_serials, logged_serials)

        delete_event(event_id)
        for serial in user_serials:
            remove_token(serial)
        delete_policy("test26c")

    def test_27_multiple_challenge_response_different_pin(self):
        # Test the challenges for multiple active tokens with different PINs
        # Test issue #649
        self.setUp_user_realms()
        OTPKE2 = "31323334353637383930313233343536373839AA"
        user = User("multichal", self.realm1)
        pinA = "testA"
        pinB = "testB"
        init_token({"serial": "CR2A",
                    "type": "hotp",
                    "otpkey": OTPKE2,
                    "pin": pinA}, user)
        init_token({"serial": "CR2B",
                    "type": "hotp",
                    "otpkey": self.otpkey,
                    "pin": pinB}, user)
        set_policy("test48", scope=SCOPE.AUTH, action="{0!s}=hotp".format(
            PolicyAction.CHALLENGERESPONSE))
        # both tokens will be a valid challenge response token!

        transaction_id = None
        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"user": "multichal",
                                                 "realm": self.realm1,
                                                 "pass": pinB}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            self.assertEqual(result.get("value"), False)
            detail = res.json.get("detail")
            transaction_id = detail.get("transaction_id")
            multi_challenge = detail.get("multi_challenge")
            self.assertEqual(multi_challenge[0].get("serial"), "CR2B")
            self.assertEqual(transaction_id,
                             multi_challenge[0].get("transaction_id"))
            self.assertEqual(len(multi_challenge), 1)

        # There is ONE challenge in the database
        r = get_challenges(transaction_id=transaction_id)
        self.assertEqual(len(r), 1)

        # Check the second response to the challenge, the second step in
        # challenge response:

        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"user": "multichal",
                                                 "transaction_id":
                                                     transaction_id,
                                                 "realm": self.realm1,
                                                 "pass": "287082"}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            self.assertEqual(result.get("value"), True)
            detail = res.json.get("detail")
            serial = detail.get("serial")
            self.assertEqual(serial, "CR2B")

        # No challenges in the database
        r = get_challenges(transaction_id=transaction_id)
        self.assertEqual(len(r), 0)

        remove_token("CR2A")
        remove_token("CR2B")
        delete_policy("test48")

    def test_28_validate_radiuscheck(self):
        # setup a spass token
        init_token({"serial": "pass3", "pin": "123456", "type": "spass"})

        # test successful authentication
        with self.app.test_request_context('/validate/radiuscheck',
                                           method='POST',
                                           data={"serial": "pass3",
                                                 "pass": "123456"}):
            res = self.app.full_dispatch_request()
            # HTTP 204 status code signals a successful authentication
            self.assertEqual(res.status_code, 204)
            self.assertEqual(res.data, b'')

        # test authentication fails with wrong PIN
        with self.app.test_request_context('/validate/radiuscheck',
                                           method='POST',
                                           data={"serial": "pass3",
                                                 "pass": "wrong"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(res.status_code, 400)
            self.assertEqual(res.data, b'')

        # test authentication fails with an unknown user
        # The view raises, but /validate/radiuscheck must still answer with an
        # empty body and a 400 status code (construct_radius_response is
        # re-applied on the error path).
        with self.app.test_request_context('/validate/radiuscheck',
                                           method='POST',
                                           data={"user": "unknown",
                                                 "pass": "123456"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(res.status_code, 400)
            self.assertEqual(res.data, b'')
        # Check that we have a failed attempt with the username in the audit
        ae = self.find_most_recent_audit_entry(action='* /validate/radiuscheck')
        self.assertEqual(0, ae.get("success"), ae)
        self.assertEqual("unknown", ae.get("user"), ae)

    def test_29_several_CR_one_locked(self):
        # A user has several CR tokens. One of the tokens is locked.
        self.setUp_user_realms()
        user = User("multichal", self.realm1)
        pin = "test"
        init_token({"serial": "CR2A",
                    "type": "hotp",
                    "otpkey": self.otpkey,
                    "pin": pin}, user)
        init_token({"serial": "CR2B",
                    "type": "hotp",
                    "otpkey": self.otpkey,
                    "pin": pin}, user)
        set_policy("test48", scope=SCOPE.AUTH, action="{0!s}=hotp".format(
            PolicyAction.CHALLENGERESPONSE))
        # both tokens will be a valid challenge response token!

        # One token is locked
        revoke_token("CR2B")

        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"user": "multichal",
                                                 "realm": self.realm1,
                                                 "pass": pin}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            # This is a challene, the value is False
            self.assertEqual(result.get("value"), False)
            detail = res.json.get("detail")
            serial = detail.get("serial")
            self.assertEqual(serial, "CR2A")
            # Only one challenge, the 2nd token was revoked.
            self.assertEqual(len(detail.get("multi_challenge")), 1)

        delete_policy("test48")
        remove_token("CR2A")
        remove_token("CR2B")

    def test_30_return_different_tokentypes(self):
        """
        Return different tokentypes

        If there are more than one matching tokens, the check_token_list in lib/token.py
        returns a tokentype:
        1. a specific tokentype if all matching tokens are of the same type
        2. an "undetermined" tokentype, if the matching tokens are of
           different type.
        """
        self.setUp_user_realms()
        user = User("cornelius", self.realm1)

        # Authenticate with PW token
        init_token({"serial": "PW1",
                    "type": "pw",
                    "otpkey": "123",
                    "pin": "hallo"}, user)
        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"user": "cornelius",
                                                 "pass": "hallo123"}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            self.assertEqual(result.get("value"), True)
            detail = res.json.get("detail")
            self.assertEqual(detail.get("type"), "pw")
            # check if serial has been added to g
            self.assertEqual(self.app_context.g.serial, 'PW1')

        # two different token types result in "undetermined
        init_token({"serial": "SPASS1",
                    "type": "spass",
                    "pin": "hallo123"}, user)

        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"user": "cornelius",
                                                 "pass": "hallo123"}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            self.assertEqual(result.get("value"), True)
            detail = res.json.get("detail")
            self.assertEqual(detail.get("type"), "undetermined")
            # check if serial has been added to g
            self.assertTrue(self.app_context.g.serial is None)

        # Remove PW token, and authenticate with spass
        remove_token("PW1")
        init_token({"serial": "SPASS2",
                    "type": "spass",
                    "pin": "hallo123"}, user)

        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"user": "cornelius",
                                                 "pass": "hallo123"}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            self.assertEqual(result.get("value"), True)
            detail = res.json.get("detail")
            self.assertEqual(detail.get("type"), "spass")

        # A user has one HOTP token and two spass tokens.
        init_token({"serial": "HOTP1",
                    "type": "hotp",
                    "otpkey": self.otpkey,
                    "pin": "hallo"}, user)
        # Without policy he can authenticate with the spass token
        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"user": "cornelius",
                                                 "pass": "hallo123"}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            self.assertEqual(result.get("value"), True)
            detail = res.json.get("detail")
            self.assertEqual(detail.get("type"), "spass")

        # policy only allows HOTP.
        set_policy("onlyHOTP", scope=SCOPE.AUTHZ,
                   action="{0!s}=hotp".format(PolicyAction.TOKENTYPE))

        # He can not authenticate with the spass token!
        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"user": "cornelius",
                                                 "pass": "hallo123"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(res.status_code, 403)
            result = res.json.get("result")
            self.assertEqual(result.get("status"), False)
            self.assertEqual(result.get("error").get("code"), Error.POLICY)
            detail = res.json.get("detail")
            self.assertEqual(detail, None)

        # Define a passthru policy
        set_policy("passthru", scope=SCOPE.AUTH,
                   action="{0!s}=userstore".format(PolicyAction.PASSTHRU))

        # A user with a passthru policy can authenticate, since he has not tokentype
        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"user": "passthru",
                                                 "pass": "pthru"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(res.status_code, 200)
            result = res.json.get("result")
            self.assertEqual(result.get("value"), True)

        delete_policy("onlyHOTP")
        delete_policy("passthru")
        remove_token("SPASS1")
        remove_token("SPASS2")
        remove_token("HOTP1")

    @responses.activate
    @smtpmock.activate
    def test_30_challenge_text(self):
        """
        Set a policy for a different challengetext and run a C/R for sms and email.
        :return:
        """
        smtpmock.setdata(response={"hallo@example.com": (200, 'OK')})

        # Configure the SMS Gateway
        setup_sms_gateway()

        self.setUp_user_realms()
        user = User("cornelius", self.realm1)

        # two different token types
        init_token({"serial": "CHAL1",
                    "type": "sms",
                    "phone": "123456",
                    "pin": "sms"}, user)
        init_token({"serial": "CHAL2",
                    "type": "email",
                    "email": "hallo@example.com",
                    "pin": "email"}, user)

        set_policy("chalsms", SCOPE.AUTH, "sms_{0!s}=check your sms".format(PolicyAction.CHALLENGETEXT))
        set_policy("chalemail", SCOPE.AUTH, "email_{0!s}=check your email".format(PolicyAction.CHALLENGETEXT))

        # Challenge Response with email
        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"user": "cornelius",
                                                 "pass": "email"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(res.status_code, 200)
            resp = res.json
            self.assertEqual(resp.get("detail").get("message"), "check your email")

        # Challenge Response with SMS
        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"user": "cornelius",
                                                 "pass": "sms"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(res.status_code, 200)
            resp = res.json
            self.assertEqual(resp.get("detail").get("message"), "check your sms")

        # Two different token types that are triggered by the same PIN:
        init_token({"serial": "CHAL3",
                    "type": "sms",
                    "phone": "123456",
                    "pin": "PIN"}, user)
        init_token({"serial": "CHAL4",
                    "type": "email",
                    "email": "hallo@example.com",
                    "pin": "PIN"}, user)

        # Challenge Response with SMS and Email. The challenge message contains both hints
        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"user": "cornelius",
                                                 "pass": "PIN"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(res.status_code, 200)
            resp = res.json
            self.assertIn("check your sms", resp.get("detail").get("message"))
            self.assertIn("check your email", resp.get("detail").get("message"))

        delete_policy("chalsms")
        delete_policy("chalemail")

        # Challenge_text with tags
        set_policy("chalsms", SCOPE.AUTH, "sms_challenge_text=Hello {user}\, please enter "
                                          "the otp sent to {phone},  increase_failcounter_on_challenge")
        set_policy("chalemail", SCOPE.AUTH, "email_challenge_text=Hello {user}\, please enter "
                                            "the otp sent to {email},  increase_failcounter_on_challenge")

        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"user": "cornelius",
                                                 "pass": "PIN"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(res.status_code, 200)
            resp = res.json
            self.assertIn("Hello Cornelius, please enter the otp sent to 123456",
                          resp.get("detail").get("message"))
            self.assertIn("Hello Cornelius, please enter the otp sent to hallo@example.com",
                          resp.get("detail").get("message"))

        with self.app.test_request_context('/policy/chalsms',
                                           method='GET',
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            self.assertTrue(res.json['result']['status'], res.json)
            value = res.json['result']['value']
            sms_policy = value[0]
            self.assertEqual(sms_policy.get("action").get("increase_failcounter_on_challenge"), True, sms_policy)
            self.assertIn("Hello {user}\\, please enter", sms_policy.get("action").get("sms_challenge_text"),
                          sms_policy)

        remove_token("CHAL1")
        remove_token("CHAL2")
        remove_token("CHAL4")
        delete_policy("chalsms")
        delete_policy("chalemail")

        # unknown tag
        set_policy("chalsms", SCOPE.AUTH, "sms_challenge_text=This {tag} should disappear")
        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"user": "cornelius",
                                                 "pass": "PIN"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(res.status_code, 200)
            resp = res.json
            self.assertIn("This  should disappear",
                          resp.get("detail").get("message"))

        remove_token("CHAL3")
        delete_policy("chalsms")

    def test_01_check_invalid_input(self):
        # Empty username
        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"user": " ",
                                                 "pass": ""}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 400, res)
            result = res.json.get("result")
            error_msg = result.get("error").get("message")
            self.assertEqual("ERR905: You need to specify a serial, user or credential_id.", error_msg)

        # A false cancel_enrollment does not make the request a cancellation, so it still needs a user or serial
        for value in ["0", "false"]:
            with self.subTest(cancel_enrollment=value):
                with self.app.test_request_context('/validate/check', method='POST',
                                                   data={"pass": "test", "cancel_enrollment": value}):
                    res = self.app.full_dispatch_request()
                    self.assertEqual(400, res.status_code, res)
                    error_msg = res.json["result"]["error"]["message"]
                    self.assertEqual("ERR905: You need to specify a serial, user or credential_id.", error_msg)

        # wrong username
        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"user": "h%h",
                                                 "pass": ""}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 400, res)
            result = res.json.get("result")
            error_msg = result.get("error").get("message")
            self.assertEqual("ERR905: Invalid user.", error_msg)

        # wrong serial
        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"serial": "*",
                                                 "pass": ""}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 400, res)
            result = res.json.get("result")
            error_msg = result.get("error").get("message")
            self.assertEqual("ERR905: Invalid serial number.", error_msg)

    def test_31_count_auth(self):

        serial = "authcount001"
        tok = init_token({"serial": serial,
                          "type": "spass",
                          "pin": "spass"})
        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"serial": serial,
                                                 "pass": "spass"}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            self.assertTrue(result.get("value"))

        self.assertEqual(int(tok.get_tokeninfo("count_auth")), 1)

        set_privacyidea_config("no_auth_counter", "True")
        # Now an authentication does not increase the counter!
        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"serial": serial,
                                                 "pass": "spass"}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            self.assertTrue(result.get("value"))

        self.assertEqual(int(tok.get_tokeninfo("count_auth")), 1)
        remove_token(serial)
        delete_privacyidea_config("no_auth_counter")

    @ldap3mock.activate
    def test_32_secondary_login_attribute(self):
        ldap3mock.setLDAPDirectory(LDAPDirectory)
        # First we create an LDAP resolver
        rid = save_resolver({"resolver": "myLDAPres",
                             "type": "ldapresolver",
                             'LDAPURI': 'ldap://localhost',
                             'LDAPBASE': 'o=test',
                             'BINDDN': 'cn=manager,ou=example,o=test',
                             'BINDPW': 'ldaptest',
                             'LOGINNAMEATTRIBUTE': 'cn, sn',
                             'LDAPSEARCHFILTER': '(cn=*)',
                             'USERINFO': '{ "username": "cn",'
                                         '"phone" : "telephoneNumber", '
                                         '"mobile" : "mobile"'
                                         ', "email" : "mail", '
                                         '"surname" : "sn", '
                                         '"givenname" : "givenName" }',
                             'UIDTYPE': 'DN',
                             'CACHE_TIMEOUT': 0
                             })
        self.assertTrue(rid)
        added, failed = set_realm("tr", [{'name': "myLDAPres"}])
        self.assertEqual(added, ["myLDAPres"])
        self.assertEqual(failed, [])

        params = {"type": "spass",
                  "pin": "spass"}
        token = init_token(params, User("alice", "tr"))

        # Alice Cooper is in the LDAP directory, but Cooper is the secondary login name
        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"user": "Cooper",
                                                 "realm": "tr",
                                                 "pass": "spass"}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            self.assertTrue(result.get("status"))
            self.assertTrue(result.get("value"))

        # Now check the audit!
        with self.app.test_request_context('/audit/',
                                           method='GET',
                                           query_string={"action": "*check*", "user": "alice"},
                                           headers={"Authorization": self.at}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            json_response = res.json
            self.assertTrue(json_response.get("result").get("status"), res)
            self.assertEqual(json_response.get("result").get("value").get("count"), 1)
            self.assertTrue(
                "logged in as Cooper." in json_response.get("result").get("value").get("auditdata")[0].get("info"),
                json_response.get("result").get("value").get("auditdata"))

        token.delete_token()
        self.assertTrue(delete_realm("tr"))
        self.assertTrue(delete_resolver("myLDAPres"))

    def test_33_auth_cache(self):
        init_token({"otpkey": self.otpkey},
                   user=User("cornelius", self.realm1))
        set_policy(name="authcache", action="{0!s}=4m".format(PolicyAction.AUTH_CACHE), scope=SCOPE.AUTH)
        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"user": "cornelius",
                                                 "realm": self.realm1,
                                                 "pass": OTPs[1]}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            self.assertTrue(result.get("status"))
            self.assertTrue(result.get("value"))

        # Check that there is an entry with this OTP value in the auth_cache
        cached_auths = AuthCache.query.filter(AuthCache.username == "cornelius", AuthCache.realm == self.realm1).all()
        self.assertTrue(any(verify_pass_hash(OTPs[1], cached_auth.authentication)
                            for cached_auth in cached_auths))

        # Authenticate again with the same OTP
        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"user": "cornelius",
                                                 "realm": self.realm1,
                                                 "pass": OTPs[1]}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            self.assertTrue(result.get("status"))
            self.assertTrue(result.get("value"))
            detail = res.json.get("detail")
            self.assertEqual(detail.get("message"), "Authenticated by AuthCache.")

        delete_policy("authcache")

        # If there is no policy authenticating again with the same OTP fails.
        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"user": "cornelius",
                                                 "realm": self.realm1,
                                                 "pass": OTPs[1]}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            self.assertTrue(result.get("status"))
            self.assertFalse(result.get("value"))
            detail = res.json.get("detail")
            self.assertEqual(detail.get("message"), "wrong otp value. previous otp used again")

        # If there is no authcache, the same value must not be used again!
        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"user": "cornelius",
                                                 "realm": self.realm1,
                                                 "pass": OTPs[2]}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            self.assertTrue(result.get("status"))
            self.assertTrue(result.get("value"))

        # Check that there is no entry with this OTP value in the auth_cache. A hash carries a
        # random salt, so a stored entry never equals a freshly computed hash and has to be
        # verified against instead.
        self.assertFalse(any(verify_pass_hash(OTPs[2], entry.authentication)
                             for entry in AuthCache.query.all()))

        # Authenticate again with the same OTP value will fail
        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"user": "cornelius",
                                                 "realm": self.realm1,
                                                 "pass": OTPs[2]}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            self.assertTrue(result.get("status"))
            self.assertFalse(result.get("value"))

    def test_34_validate_user_and_serial(self):
        # create a new token
        db_token = Token(self.serials[1], tokentype="hotp")
        db_token.update_otpkey(self.otpkey)
        db_token.save()
        token = HotpTokenClass(db_token)
        self.assertEqual(token.token.serial, self.serials[1], token)
        # try to authenticate a given user with a given unassigned token serial
        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"user": "cornelius",
                                                 "realm": self.realm1,
                                                 "serial": self.serials[1],
                                                 "pass": OTPs[3]}):
            res = self.app.full_dispatch_request()
            self.assertEqual(res.status_code, 400, res)
            result = res.json['result']
            self.assertEqual(result['error']['message'],
                             "ERR905: Given serial does not belong to given user!",
                             result)

        # try to authenticate with a token assigned to a different user
        token.add_user(User("nönäscii", self.realm2))
        token.set_pin("pin")
        self.assertEqual(token.token.owners.first().user_id, "1116")
        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"user": "cornelius",
                                                 "realm": self.realm1,
                                                 "serial": self.serials[1],
                                                 "pass": OTPs[3]}):
            res = self.app.full_dispatch_request()
            result = res.json['result']
            self.assertEqual(result['error']['message'],
                             "ERR905: Given serial does not belong to given user!",
                             result)
            self.assertEqual(res.status_code, 400, res)

    def test_35_application_tokentype(self):
        # The user has two tokens
        init_token({"type": "hotp",
                    "genkey": 1,
                    "pin": "trigpin",
                    "serial": "tok_hotp"},
                   user=User("cornelius", self.realm1))
        init_token({"type": "totp",
                    "genkey": 1,
                    "pin": "trigpin",
                    "serial": "tok_totp"},
                   user=User("cornelius", self.realm1))
        # Hotp and totp are allowed for trigger challenge
        set_policy(name="pol_chalresp", scope=SCOPE.AUTH,
                   action="{0!s}=hot totp".format(PolicyAction.CHALLENGERESPONSE))

        # trigger a challenge for both tokens
        with self.app.test_request_context('/validate/triggerchallenge',
                                           method='POST',
                                           data={"user": "cornelius", "type": "hotp"},
                                           headers={"Authorization": self.at}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            detail = res.json.get("detail")

        # check, that both challenges were triggered, although
        # the application tried to trigger only hotp
        triggered_serials = [item['serial'] for item in detail.get("multi_challenge")]
        self.assertTrue("tok_hotp" in triggered_serials and "tok_totp" in triggered_serials)

        # check that both serials appear in the audit log
        ae = self.find_most_recent_audit_entry(action='POST /validate/triggerchallenge')
        self.assertTrue({"tok_hotp", "tok_totp"}.issubset(set(ae.get('serial').split(','))), ae)

        # Set a policy, that the application is allowed to specify tokentype
        set_policy(name="pol_application_tokentype",
                   scope=SCOPE.AUTHZ,
                   action=PolicyAction.APPLICATION_TOKENTYPE)

        # Trigger another challenge for HOTP
        with self.app.test_request_context('/validate/triggerchallenge',
                                           method='POST',
                                           data={"user": "cornelius", "type": "hotp"},
                                           headers={"Authorization": self.at}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            detail = res.json.get("detail")

        # check that only HOTP was triggered
        triggered_serials = [item['serial'] for item in detail.get("multi_challenge")]
        self.assertTrue("tok_hotp" in triggered_serials and "tok_totp" not in triggered_serials)

        # Delete tokens and policies
        remove_token("tok_hotp")
        remove_token("tok_totp")
        delete_policy("pol_chalresp")
        delete_policy("pol_application_tokentype")

    def test_36_authorize_by_tokeninfo_condition(self):

        init_token({"type": "spass", "serial": "softwareToken", "pin": "software1"},
                   tokenkind="software", user=User("cornelius", self.realm1))
        init_token({"type": "spass", "serial": "hardwareToken", "pin": "hardware1"},
                   tokenkind="hardware", user=User("cornelius", self.realm1))
        set_policy(name="always_deny_access", action="{0!s}=deny_access".format(PolicyAction.AUTHORIZED),
                   scope=SCOPE.AUTHZ, priority=100)
        # policy to allow tokens, condition is deactivated. All tokens will be authorized
        set_policy(name="allow_hardware_tokens", action="{0!s}=grant_access".format(PolicyAction.AUTHORIZED),
                   scope=SCOPE.AUTHZ, priority=1,
                   conditions=[("tokeninfo", "tokenkind", "equals", "hardware", False)])

        with self.app.test_request_context('/validate/check', method='POST',
                                           data={"user": "cornelius",
                                                 "realm": self.realm1,
                                                 "pass": "software1"}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            self.assertTrue(result.get("status"))
            self.assertTrue(result.get("value"))

        with self.app.test_request_context('/validate/check', method='POST',
                                           data={"user": "cornelius",
                                                 "realm": self.realm1,
                                                 "pass": "hardware1"}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            self.assertTrue(result.get("status"))
            self.assertTrue(result.get("value"))

        # activate condition, only hardware tokens will be authorized
        set_policy(name="allow_hardware_tokens",
                   conditions=[("tokeninfo", "tokenkind", "equals", "hardware", True)])

        # token with tokenkind = software is not authorized
        with self.app.test_request_context('/validate/check', method='POST',
                                           data={"user": "cornelius",
                                                 "realm": self.realm1,
                                                 "pass": "software1"}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 400, res)
            result = res.json.get("result")
            # User is not authorized under these conditions (tokenkind = software)
            self.assertEqual(result.get("error").get("code"), 401)
            self.assertFalse(result.get("status"))

        # token with tokenkind = hardware is authorized
        with self.app.test_request_context('/validate/check', method='POST',
                                           data={"user": "cornelius",
                                                 "realm": self.realm1,
                                                 "pass": "hardware1"}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            self.assertTrue(result.get("status"))
            self.assertTrue(result.get("value"))

        # wrong password raises exception since the tokeninfo policy cannot be checked
        # because there is not token serial in the result
        with self.app.test_request_context('/validate/check', method='POST',
                                           data={"user": "cornelius",
                                                 "realm": self.realm1,
                                                 "pass": "wrongpassword"}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 403, res)
            result = res.json.get("result")
            # Policy has tokeninfo, but no token object available
            self.assertEqual(result.get("error").get("code"), 303)
            self.assertFalse(result.get("status"))

        delete_policy("always_deny_access")
        delete_policy("allow_hardware_tokens")
        remove_token("softwareToken")
        remove_token("hardwareToken")

    def test_03b_check_previous_otp_with_totp(self):
        token = init_token({"type": "totp",
                            "serial": "totp_previous",
                            "otpkey": self.otpkey},
                           user=User("cornelius", self.realm1))
        # get the OTP
        counter = token._time2counter(time.time(), timeStepping=30)
        otp_now = token._calc_otp(counter)

        # test successful authentication
        with self.app.test_request_context('/validate/check',
                                           method='GET',
                                           query_string={"user": "cornelius",
                                                         "pass": otp_now}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            self.assertTrue(result.get("status"))
            self.assertTrue(result.get("value"))

        # check the same OTP value again
        with self.app.test_request_context('/validate/check',
                                           method='GET',
                                           query_string={"user": "cornelius",
                                                         "pass": otp_now}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            self.assertTrue(result.get("status"))
            self.assertFalse(result.get("value"))
            detail = res.json.get("detail")
            self.assertIn("previous otp used again", detail.get("message"))
        # clean up
        remove_token("totp_previous")

    def test_37_challenge_response_hotp_with_container(self):
        serial = "CHALRESP1"
        pin = "chalresp1"
        # create a token and assign to the user
        db_token = Token(serial, tokentype="hotp")
        db_token.update_otpkey(self.otpkey)
        db_token.save()
        token = HotpTokenClass(db_token)
        token.add_user(User("cornelius", self.realm1))
        token.set_pin(pin)
        container_serial = init_container({"type": "smartphone"})["container_serial"]
        container = find_container_by_serial(container_serial)
        container.add_token(token)

        # Set the failcounter
        token.set_failcount(5)
        token.save()

        # set a chalresp policy for HOTP
        set_policy("policy", scope=SCOPE.AUTH, action=f"{PolicyAction.CHALLENGERESPONSE}=hotp")

        # create the challenge by authenticating with the OTP PIN
        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"user": "cornelius",
                                                 "pass": pin}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            detail = res.json.get("detail")
            self.assertFalse(result.get("value"))
            transaction_id = detail.get("transaction_id")

        # Authentication is not yet successfully, hence the last_authentication time stamp shall not be updated yet
        self.assertIsNone(container.last_authentication)

        # send the OTP value
        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"user": "cornelius",
                                                 "transaction_id":
                                                     transaction_id,
                                                 "pass": "359152"}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            self.assertTrue(result.get("value"))

        # check last authentication
        auth_time = datetime.datetime.now(datetime.timezone.utc)
        last_auth = container.last_authentication
        time_diff = abs((auth_time - last_auth).total_seconds())
        self.assertLessEqual(time_diff, 2)

        # delete the token
        remove_token(serial=serial)

    def test_38_disable_token_types_for_auth(self):
        """A spass token is accepted and a HOTP token triggers the challenge response,
        then a policy disables both types."""
        self.setUp_user_realms()
        serial_1 = "SPASS1"
        serial_2 = "HOTP1"

        # Create a working Simple-Pass token and HOTP token
        init_token({"serial": serial_1,
                    "type": "spass",
                    "pin": "1"},
                   user=User("cornelius", self.realm1))

        init_token({"serial": serial_2,
                    "type": "hotp",
                    "pin": "2",
                    "otpkey": self.otpkey},
                   user=User("cornelius", self.realm1))

        # It authenticates successfully before the policy is set
        with self.app.test_request_context(
                "/validate/check",
                method="POST",
                data={"user": "cornelius", "realm": self.realm1, "pass": "1"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(res.status_code, 200, res)
            result = res.json["result"]
            self.assertEqual(result["authentication"], "ACCEPT")

        # Set a policy to trigger challenge response for HOTP
        set_policy(name="challenge_response", scope=SCOPE.AUTH, action=f"{PolicyAction.CHALLENGERESPONSE}=hotp")

        with self.app.test_request_context(
                "/validate/check",
                method="POST",
                data={"user": "cornelius", "realm": self.realm1, "pass": "2"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(res.status_code, 200, res)
            result = res.json["result"]
            self.assertEqual(result["authentication"], "CHALLENGE")

        # Disable the spass and hotp token for authentication
        set_policy(name="disable_some_token", scope=SCOPE.AUTH,
                   action=f"{PolicyAction.DISABLED_TOKEN_TYPES}=spass hotp")

        # The very same auth attempt must now be rejected
        with self.app.test_request_context(
                "/validate/check",
                method="POST",
                data={"user": "cornelius", "realm": self.realm1, "pass": "1"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(res.status_code, 200, res)
            result = res.json["result"]
            self.assertEqual(result["authentication"], "REJECT")

        with self.app.test_request_context(
                "/validate/check",
                method="POST",
                data={"user": "cornelius", "realm": self.realm1, "pass": "2"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(res.status_code, 200, res)
            result = res.json["result"]
            self.assertEqual(result["authentication"], "REJECT")

        # Clean-up
        remove_token(serial=serial_1)
        remove_token(serial=serial_2)
        delete_policy("challenge_response")
        delete_policy("disable_some_token")

    def test_39_invalid_user(self):
        self.setUp_user_realms()
        self.setUp_user_realm3()
        set_default_realm(self.realm3)
        # User exist in realm1 (default realm) and realm3
        user = User("cornelius", self.realm1)
        token = init_token({"type": "spass", "pin": "1234"}, user=user)
        user_realm1 = User("hans", self.realm1)
        token_realm1 = init_token({"type": "spass", "pin": "1234"}, user=user_realm1)

        # successful authentication
        with self.app.test_request_context('/validate/check', method="POST",
                                           data={"user": user.login, "realm": user.realm, "pass": "1234"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res)

        # --- User does not exist in realm ---
        # only pass username uses default realm (username does not exist in default realm)
        with self.app.test_request_context('/validate/check', method="POST",
                                           data={"user": "eve", "pass": "1234"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(400, res.status_code, res)
            error = res.json.get("result").get("error")
            self.assertEqual(904, error.get("code"), error)
            self.assertEqual(f"ERR904: User <eve@{self.realm3}> does not exist.", error.get("message"),
                             error)

        # Pass username and realm
        with self.app.test_request_context('/validate/check', method="POST",
                                           data={"user": "eve", "realm": self.realm1, "pass": "1234"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(400, res.status_code, res)
            error = res.json.get("result").get("error")
            self.assertEqual(904, error.get("code"), error)
            self.assertEqual(f"ERR904: User <eve@{self.realm1}> does not exist.", error.get("message"),
                             error)

        # Pass username and resolver (sets default realm)
        with self.app.test_request_context('/validate/check', method="POST",
                                           data={"user": "eve", "resolver": self.resolvername1, "pass": "1234"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(400, res.status_code, res)
            error = res.json.get("result").get("error")
            self.assertEqual(904, error.get("code"), error)
            self.assertEqual(f"ERR904: User <eve.{self.resolvername1}@{self.realm3}> does not exist.",
                             error.get("message"),
                             error)

        # Pass username, realm, and resolver
        with self.app.test_request_context('/validate/check', method="POST",
                                           data={"user": "eve", "realm": self.realm1, "resolver": self.resolvername1,
                                                 "pass": "1234"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(400, res.status_code, res)
            error = res.json.get("result").get("error")
            self.assertEqual(904, error.get("code"), error)
            self.assertEqual(f"ERR904: User <eve.{self.resolvername1}@{self.realm1}> does not exist.",
                             error.get("message"),
                             error)

        # --- Realm of user was deleted ---
        realm = Realm.query.filter_by(name=self.realm1).first()
        for user_attribute in CustomUserAttribute.query.filter_by(realm_id=realm.id).all():
            user_attribute.delete()
        realm.delete()

        # only pass username uses default realm: same username exist in defrealm
        with self.app.test_request_context('/validate/check', method="POST",
                                           data={"user": user.login, "pass": "1234"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res)
            result = res.json["detail"]
            self.assertEqual("The user has no tokens assigned", result["message"], result)

        # only pass username uses default realm: username does not exist in defrealm
        with self.app.test_request_context('/validate/check', method="POST",
                                           data={"user": user_realm1.login, "pass": "1234"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(400, res.status_code, res)
            error = res.json.get("result").get("error")
            self.assertEqual(904, error.get("code"), error)
            self.assertEqual(f"ERR904: User <{user_realm1.login}@{self.realm3}> does not exist.", error.get("message"),
                             error)

        # pass username and realm
        with self.app.test_request_context('/validate/check', method="POST",
                                           data={"user": user.login, "realm": user.realm, "pass": "1234"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(400, res.status_code, res)
            error = res.json.get("result").get("error")
            self.assertEqual(904, error.get("code"), error)
            self.assertEqual(f"ERR904: User <{user.login}@{user.realm}> does not exist.", error.get("message"), error)

        # pass username, realm, and resolver
        with self.app.test_request_context('/validate/check', method="POST",
                                           data={"user": user.login, "realm": user.realm, "resolver": user.resolver,
                                                 "pass": "1234"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(400, res.status_code, res)
            error = res.json.get("result").get("error")
            self.assertEqual(904, error.get("code"), error)
            self.assertEqual(f"ERR904: User <{user.login}.{user.resolver}@{user.realm}> does not exist.",
                             error.get("message"), error)

        # Pass user and serial
        with self.app.test_request_context('/validate/check', method="POST",
                                           data={"user": user.login, "realm": user.realm, "serial": token.get_serial(),
                                                 "pass": "1234"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(400, res.status_code, res)
            error = res.json.get("result").get("error")
            self.assertEqual(904, error.get("code"), error)
            self.assertIn("ERR904", error.get("message"))
            self.assertIn("user can not be found in any resolver in this realm", error.get("message"))

        # --- Resolver is not in realm ---
        with self.app.test_request_context('/validate/check', method="POST",
                                           data={"user": user.login, "realm": user.realm,
                                                 "resolver": self.resolvername3, "pass": "1234"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(400, res.status_code, res)
            error = res.json.get("result").get("error")
            self.assertEqual(904, error.get("code"), error)
            self.assertEqual(f"ERR904: User <{user.login}.{self.resolvername3}@{user.realm}> does not exist.",
                             error.get("message"), error)

        token.delete_token()
        token_realm1.delete_token()

    def test_40_set_realm(self):
        self.setUp_user_realms()
        set_default_realm(self.realm1)
        self.setUp_user_realm3()

        token = init_token({"type": "spass", "pin": "test"}, user=User("corny", self.realm3))

        # auth without realm fails (as user is not in default realm)
        with self.app.test_request_context("/validate/check",
                                           method="POST",
                                           data={"user": "corny",
                                                 "pass": "test"}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 400, res)

        # set policy for auth realm
        set_policy("realm_auth", scope=SCOPE.AUTH, action=f"{PolicyAction.SET_REALM}={self.realm3}")

        # pass no realm
        self.set_default_g_variables()
        with self.app.test_request_context("/validate/check",
                                           method="POST",
                                           data={"user": "corny",
                                                 "pass": "test"}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            self.assertTrue(result.get("status"), result)
            self.assertTrue(result.get("value"), result)
            self.assertEqual("ACCEPT", result.get("authentication"), result)

        # pass a different realm
        self.set_default_g_variables()
        with self.app.test_request_context("/validate/check",
                                           method="POST",
                                           data={"user": "corny",
                                                 "realm": self.realm1,
                                                 "pass": "test"}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            self.assertTrue(result.get("status"), result)
            self.assertTrue(result.get("value"), result)
            self.assertEqual("ACCEPT", result.get("authentication"), result)

        # pass non-existing different realm
        self.set_default_g_variables()
        with self.app.test_request_context("/validate/check",
                                           method="POST",
                                           data={"user": "corny",
                                                 "realm": "random",
                                                 "pass": "test"}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            self.assertTrue(result.get("status"), result)
            self.assertTrue(result.get("value"), result)
            self.assertEqual("ACCEPT", result.get("authentication"), result)

        # set_realm takes precedence over mangle and setrealm policy
        set_policy("mangle", scope=SCOPE.AUTH, action=f"{PolicyAction.MANGLE}=realm/.*/mangledRealm/")
        set_policy("setrealm", scope=SCOPE.AUTHZ, action=f"{PolicyAction.SETREALM}=setrealm")
        self.set_default_g_variables()
        with self.app.test_request_context("/validate/check",
                                           method="POST",
                                           data={"user": "corny",
                                                 "realm": self.realm1,
                                                 "pass": "test"}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            self.assertTrue(result.get("status"), result)
            self.assertTrue(result.get("value"), result)
            self.assertEqual("ACCEPT", result.get("authentication"), result)

        token.delete_token()
        delete_policy("realm_auth")
        delete_policy("mangle")
        delete_policy("setrealm")

    def test_41_set_realm_conditions(self):
        self.setUp_user_realms()
        self.setUp_user_realm3()
        token_corny = init_token({"type": "spass", "pin": "test"}, user=User("corny", self.realm3))
        token_hans = init_token({"type": "spass", "pin": "test1234"}, user=User("hans", self.realm1))

        # set policy for auth realm with condition on IP address
        set_policy("realm_auth", scope=SCOPE.AUTH, action=f"{PolicyAction.SET_REALM}={self.realm3}",
                   client="6.7.8.9")

        # auth with different realm from different IP works
        with self.app.test_request_context("/validate/check",
                                           method="POST",
                                           data={"user": "hans",
                                                 "realm": self.realm1,
                                                 "pass": "test1234"},
                                           environ_base={"REMOTE_ADDR": "1.2.3.4"}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            self.assertTrue(result.get("status"), result)
            self.assertTrue(result.get("value"), result)
            self.assertEqual("ACCEPT", result.get("authentication"), result)
            self.assertEqual(token_hans.get_serial(), res.json.get("detail").get("serial"))

        # auth from matching IP enforces realm3
        with self.app.test_request_context("/validate/check",
                                           method="POST",
                                           data={"user": "corny",
                                                 "pass": "test"},
                                           environ_base={"REMOTE_ADDR": "6.7.8.9"}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            self.assertTrue(result.get("status"), result)
            self.assertTrue(result.get("value"), result)
            self.assertEqual("ACCEPT", result.get("authentication"), result)
            self.assertEqual(token_corny.get_serial(), res.json.get("detail").get("serial"))

        # set policy for auth realm with condition on user agent
        delete_policy("realm_auth")
        set_policy("realm_auth", scope=SCOPE.AUTH, action=f"{PolicyAction.SET_REALM}={self.realm3}",
                   user_agents="privacyIDEA-Keycloak")

        # auth with different realm from different User Agent works
        with self.app.test_request_context("/validate/check",
                                           method="POST",
                                           data={"user": "hans",
                                                 "realm": self.realm1,
                                                 "pass": "test1234"},
                                           headers={"User-Agent": "PAM"}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            self.assertTrue(result.get("status"), result)
            self.assertTrue(result.get("value"), result)
            self.assertEqual("ACCEPT", result.get("authentication"), result)
            self.assertEqual(token_hans.get_serial(), res.json.get("detail").get("serial"))

        # auth from matching User-Agent enforces realm3
        with self.app.test_request_context("/validate/check",
                                           method="POST",
                                           data={"user": "corny",
                                                 "pass": "test"},
                                           headers={"User-Agent": "privacyIDEA-Keycloak"}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            self.assertTrue(result.get("status"), result)
            self.assertTrue(result.get("value"), result)
            self.assertEqual("ACCEPT", result.get("authentication"), result)
            self.assertEqual(token_corny.get_serial(), res.json.get("detail").get("serial"))

        # set policy for auth realm with condition on node
        delete_policy("realm_auth")
        # Use merge() rather than add() because the app's create_app() already
        # inserts Node1 at startup (PI_NODE_UUID in config.py). On Postgres a
        # plain INSERT here aborts the whole transaction; merge() is idempotent.
        # Re-bind the names to the merge() return values — the original transient
        # instances are not added to the session, and later db.session.delete()
        # would fail with "Instance is not persisted".
        node1 = db.session.merge(NodeName(id="8e4272a9-9037-40df-8aa3-976e4a04b5a9", name="Node1"))
        node2 = db.session.merge(NodeName(id="d1d7fde6-330f-4c12-88f3-58a1752594bf", name="Node2"))
        set_policy("realm_auth", scope=SCOPE.AUTH, action=f"{PolicyAction.SET_REALM}={self.realm3}",
                   pinode="Node1")

        # auth with different realm on different node
        with mock.patch("privacyidea.lib.policy.get_privacyidea_node") as mock_node:
            mock_node.return_value = "Node2"
            with self.app.test_request_context("/validate/check",
                                               method="POST",
                                               data={"user": "hans",
                                                     "realm": self.realm1,
                                                     "pass": "test1234"}):
                res = self.app.full_dispatch_request()
                self.assertTrue(res.status_code == 200, res)
                result = res.json.get("result")
                self.assertTrue(result.get("status"), result)
                self.assertTrue(result.get("value"), result)
                self.assertEqual("ACCEPT", result.get("authentication"), result)
                self.assertEqual(token_hans.get_serial(), res.json.get("detail").get("serial"))

        # auth on matching node
        with mock.patch("privacyidea.lib.policy.get_privacyidea_node") as mock_node:
            mock_node.return_value = "Node1"
            with self.app.test_request_context("/validate/check",
                                               method="POST",
                                               data={"user": "corny",
                                                     "pass": "test"}):
                res = self.app.full_dispatch_request()
                self.assertTrue(res.status_code == 200, res)
                result = res.json.get("result")
                self.assertTrue(result.get("status"), result)
                self.assertTrue(result.get("value"), result)
                self.assertEqual("ACCEPT", result.get("authentication"), result)
                self.assertEqual(token_corny.get_serial(), res.json.get("detail").get("serial"))

        # set policy for auth realm with condition on user
        delete_policy("realm_auth")
        set_policy("realm_auth", scope=SCOPE.AUTH,
                   action=f"{PolicyAction.SET_REALM}={self.realm3}",
                   user="corny")

        # auth with different realm from different User Agent works
        with self.app.test_request_context("/validate/check",
                                           method="POST",
                                           data={"user": "hans",
                                                 "realm": self.realm1,
                                                 "pass": "test1234"}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            self.assertTrue(result.get("status"), result)
            self.assertTrue(result.get("value"), result)
            self.assertEqual("ACCEPT", result.get("authentication"), result)
            self.assertEqual(token_hans.get_serial(), res.json.get("detail").get("serial"))

        # auth from matching User-Agent enforces realm3
        with self.app.test_request_context("/validate/check",
                                           method="POST",
                                           data={"user": "corny",
                                                 "pass": "test"}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            self.assertTrue(result.get("status"), result)
            self.assertTrue(result.get("value"), result)
            self.assertEqual("ACCEPT", result.get("authentication"), result)
            self.assertEqual(token_corny.get_serial(), res.json.get("detail").get("serial"))

        # set policy for auth realm with condition on user agent
        delete_policy("realm_auth")
        set_policy("realm_auth", scope=SCOPE.AUTH,
                   action=f"{PolicyAction.SET_REALM}={self.realm3}",
                   user_agents="privacyIDEA-Keycloak")

        token_corny.delete_token()
        token_hans.delete_token()
        delete_policy("realm_auth")
        db.session.delete(node1)
        db.session.delete(node2)

    def test_42_hide_specific_error_message(self):
        """
        Currently, the HTTP Status codes that are returned are mixed 200 and 401.
        # TODO we need to consistently apply 401 for any kind of authentication failure, 403 for authorization failure
        # TODO and 200 only for successful requests

        This test checks that the message is generic, but the status code checks are not worth much currently.
        """
        set_policy(name="hide_error_message", scope=SCOPE.AUTH, action=f"{PolicyAction.HIDE_SPECIFIC_ERROR_MESSAGE}")
        # User does not exist: 401
        with self.app.test_request_context('/validate/check', method="POST",
                                           data={
                                               "user": "cornelius2",
                                               "pass": "1234"
                                           }):
            res = self.app.full_dispatch_request()
            self._assert_unspecific_message_with_401(res)

        # User cornelius is in the realm that will be created
        self.setUp_user_realms()
        # Undo changes from other tests...
        set_default_realm(self.realm1)
        # User has no tokens assigned, currently returns 200 should be 401
        with self.app.test_request_context('/validate/check', method="POST",
                                           data={
                                               "user": "cornelius",
                                               "pass": "1234"
                                           }):
            res = self.app.full_dispatch_request()
            self._assert_unspecific_message_with_200(res)

        token = init_token({"type": "spass", "pin": "21"}, user=User("cornelius", self.realm1))

        # Wrong OTP: currently 200, should be 401
        with self.app.test_request_context('/validate/check', method="POST",
                                           data={
                                               "user": "cornelius",
                                               "pass": "1234"
                                           }):
            res = self.app.full_dispatch_request()
            self._assert_unspecific_message_with_200(res)

        token.set_failcount(10)
        token.save()
        # Failcount exceeded: currently 200, should be 401
        with self.app.test_request_context('/validate/check', method="POST",
                                           data={
                                               "user": "cornelius",
                                               "pass": "21"
                                           }):
            res = self.app.full_dispatch_request()
            self._assert_unspecific_message_with_200(res)

        token.set_failcount(0)
        token.save()

        # lastauth: currently 200, should be 401
        now = datetime.datetime.now(datetime.timezone.utc)
        thirty_days_ago = now - datetime.timedelta(days=30)
        token.write_tokeninfo(PolicyAction.LASTAUTH, thirty_days_ago.strftime(AUTH_DATE_FORMAT))
        set_policy("lastauth", scope=SCOPE.AUTHZ, action=f"{PolicyAction.LASTAUTH}=7d")
        with self.app.test_request_context('/validate/check', method="POST",
                                           data={
                                               "user": "cornelius",
                                               "pass": "21"
                                           }):
            res = self.app.full_dispatch_request()
            self._assert_unspecific_message_with_200(res)
        delete_policy("lastauth")

        # Successful authentication to double-check: currently 200, should be 200
        with self.app.test_request_context('/validate/check', method="POST",
                                           data={
                                               "user": "cornelius",
                                               "pass": "21"
                                           }):
            res = self.app.full_dispatch_request()
            result = res.json.get("result")
            self.assertEqual("ACCEPT", result.get("authentication"))
            self.assertTrue(result.get("value"))

        delete_policy("hide_error_message")

    def test_43_hide_auth_error_status(self):
        """
        hide_auth_error_status returns a uniform 401 HTTP status code for
        failed authentications, so the status code cannot be used to
        distinguish the reason a request failed.
        """
        self.setUp_user_realms()
        set_default_realm(self.realm1)
        init_token({"type": "spass", "serial": "spass_status", "pin": "test43"},
                   user=User("cornelius", self.realm1))
        # authorized=deny makes an otherwise successful authentication fail with HTTP 400
        set_policy(name="deny_all", scope=SCOPE.AUTHZ,
                   action=f"{PolicyAction.AUTHORIZED}={AUTHORIZED.DENY}")

        # Without the policy a denied authorization is HTTP 400 ...
        with self.app.test_request_context('/validate/check', method="POST",
                                           data={"user": "cornelius", "pass": "test43"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(400, res.status_code, res.json)
        # ... and an unknown user is also HTTP 400 (UserError)
        with self.app.test_request_context('/validate/check', method="POST",
                                           data={"user": "unknown", "pass": "test43"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(400, res.status_code, res.json)

        # With the policy active every failure returns a uniform 401
        set_policy(name="hide_status", scope=SCOPE.HARDENING,
                   action=PolicyAction.HIDE_AUTH_ERROR_STATUS)
        with self.app.test_request_context('/validate/check', method="POST",
                                           data={"user": "cornelius", "pass": "test43"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(401, res.status_code, res.json)
        with self.app.test_request_context('/validate/check', method="POST",
                                           data={"user": "unknown", "pass": "test43"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(401, res.status_code, res.json)

        # The policy only affects the authentication endpoints: a
        # ResourceNotFoundError on a non-auth endpoint keeps its 404
        with self.app.test_request_context('/policy/unknown_policy', method="DELETE",
                                           headers={"Authorization": self.at}):
            res = self.app.full_dispatch_request()
            self.assertEqual(404, res.status_code, res.json)

        delete_policy("deny_all")
        delete_policy("hide_status")
        remove_token("spass_status")

    def test_44_hide_auth_error_status_is_defensive(self):
        """
        A failure while evaluating the hardening policy must not turn the error
        response into a 500. get_auth_error_status_code falls back to the mapped
        status code when the policy backend raises.
        """
        from privacyidea.lib.policy import PolicyClass
        self.setUp_user_realms()
        set_default_realm(self.realm1)
        set_policy(name="hide_status", scope=SCOPE.HARDENING,
                   action=PolicyAction.HIDE_AUTH_ERROR_STATUS)

        original_list_policies = PolicyClass.list_policies

        def raise_for_hardening(self, *args, **kwargs):
            if kwargs.get("scope") == SCOPE.HARDENING:
                raise Exception("policy backend unavailable")
            return original_list_policies(self, *args, **kwargs)

        # An unknown user fails with HTTP 400; with the hardening evaluation
        # raising, the response falls back to 400 instead of a 500.
        with mock.patch.object(PolicyClass, "list_policies", raise_for_hardening):
            with self.app.test_request_context('/validate/check', method="POST",
                                               data={"user": "unknown", "pass": "1234"}):
                res = self.app.full_dispatch_request()
                self.assertEqual(400, res.status_code, res.json)

        delete_policy("hide_status")

    def test_45_hide_specific_error_message_matches_the_policy_realm(self):
        """
        The policy is matched against the user of the request, so a policy
        restricted to another realm must leave the specific message intact.
        """
        self.setUp_user_realms()
        self.setUp_user_realm2()
        set_default_realm(self.realm1)
        init_token({"type": "spass", "serial": "spass_realm", "pin": "test45"},
                   user=User("cornelius", self.realm1))

        set_policy(name="hide_error_message", scope=SCOPE.AUTH,
                   action=f"{PolicyAction.HIDE_SPECIFIC_ERROR_MESSAGE}=true", realm=self.realm2)
        with self.app.test_request_context('/validate/check', method="POST",
                                           data={"user": "cornelius", "pass": "wrong"}):
            res = self.app.full_dispatch_request()
            self.assertEqual("wrong otp pin", res.json.get("detail").get("message"))

        set_policy(name="hide_error_message", scope=SCOPE.AUTH,
                   action=f"{PolicyAction.HIDE_SPECIFIC_ERROR_MESSAGE}=true", realm=self.realm1)
        with self.app.test_request_context('/validate/check', method="POST",
                                           data={"user": "cornelius", "pass": "wrong"}):
            res = self.app.full_dispatch_request()
            self._assert_unspecific_message_with_200(res)

        delete_policy("hide_error_message")
        remove_token("spass_realm")

    def test_46_hide_specific_error_message_evaluates_userinfo_conditions(self):
        """
        A userinfo condition is evaluated against the user of the request. The
        user is available, so the outcome must not depend on the configured
        handling of missing data.
        """
        self.setUp_user_realms()
        set_default_realm(self.realm1)
        init_token({"type": "spass", "serial": "spass_condition", "pin": "test46"},
                   user=User("cornelius", self.realm1))

        for handle_missing_data in [ConditionHandleMissingData.RAISE_ERROR.value,
                                    ConditionHandleMissingData.IS_TRUE.value,
                                    ConditionHandleMissingData.IS_FALSE.value]:
            # cornelius has this email, so the condition matches and the message is masked
            set_policy(name="hide_error_message", scope=SCOPE.AUTH,
                       action=f"{PolicyAction.HIDE_SPECIFIC_ERROR_MESSAGE}=true",
                       conditions=[(ConditionSection.USERINFO, "email", PrimaryComparators.EQUALS,
                                    "user@localhost.localdomain", True, handle_missing_data)])
            with self.app.test_request_context('/validate/check', method="POST",
                                               data={"user": "cornelius", "pass": "wrong"}):
                res = self.app.full_dispatch_request()
                self._assert_unspecific_message_with_200(res)

            # The condition does not match, so the specific message is kept
            set_policy(name="hide_error_message", scope=SCOPE.AUTH,
                       action=f"{PolicyAction.HIDE_SPECIFIC_ERROR_MESSAGE}=true",
                       conditions=[(ConditionSection.USERINFO, "email", PrimaryComparators.EQUALS,
                                    "someone.else@localhost.localdomain", True, handle_missing_data)])
            with self.app.test_request_context('/validate/check', method="POST",
                                               data={"user": "cornelius", "pass": "wrong"}):
                res = self.app.full_dispatch_request()
                self.assertEqual("wrong otp pin", res.json.get("detail").get("message"))

        delete_policy("hide_error_message")
        remove_token("spass_condition")

    def test_47_hide_specific_error_message_on_exception_paths(self):
        """
        The @postpolicy chain of /validate/check does not run when the view
        raises: the exception is turned into a response by the error handlers,
        bypassing hide_specific_error_message. These error paths must still be
        masked so the specific failure reason does not leak.

        The following non-exotic errors are covered:
          * unknown serial          -> ResourceNotFoundError
          * serial/user mismatch    -> ParameterError
          * revoked token           -> TokenAdminError
        """
        self.setUp_user_realms()
        set_default_realm(self.realm1)
        init_token({"type": "spass", "serial": "spass_err", "pin": "test47"},
                   user=User("cornelius", self.realm1))

        # request data for each exception path
        unknown_serial = {"serial": "unknown_serial_47", "pass": "test47"}
        # "root" exists in the realm but does not own spass_err -> ParameterError
        serial_user_mismatch = {"serial": "spass_err", "user": "root", "pass": "test47"}

        # Without the policy the specific reason is exposed
        for data in (unknown_serial, serial_user_mismatch):
            with self.app.test_request_context('/validate/check', method="POST", data=data):
                res = self.app.full_dispatch_request()
                error = res.json.get("result").get("error")
                self.assertNotEqual("Authentication failed.", error.get("message"), res.json)

        # A revoked token also raises instead of returning a normal response
        revoke_token("spass_err")
        revoked = {"serial": "spass_err", "pass": "test47"}
        with self.app.test_request_context('/validate/check', method="POST", data=revoked):
            res = self.app.full_dispatch_request()
            error = res.json.get("result").get("error")
            self.assertNotEqual("Authentication failed.", error.get("message"), res.json)

        # With the policy enabled, every one of these error paths is masked
        set_policy(name="hide_error_message", scope=SCOPE.AUTH,
                   action=f"{PolicyAction.HIDE_SPECIFIC_ERROR_MESSAGE}=true")
        for data in (unknown_serial, serial_user_mismatch, revoked):
            with self.app.test_request_context('/validate/check', method="POST", data=data):
                res = self.app.full_dispatch_request()
                result = res.json.get("result")
                error = result.get("error")
                # The generic message replaces the specific reason ...
                self.assertEqual("Authentication failed.", error.get("message"), res.json)
                # ... and the error code is remapped to the generic AUTHENTICATE id
                self.assertEqual(Error.AUTHENTICATE, error.get("code"), res.json)
                # The detail is reset so nothing leaks through it either
                self.assertEqual("Authentication failed.",
                                 res.json.get("detail").get("message"), res.json)

        delete_policy("hide_error_message")
        remove_token("spass_err")

    def test_48_radiuscheck_error_paths_return_empty_body(self):
        """
        /validate/radiuscheck must always answer with an empty body (the
        construct_radius_response post-policy). This must also hold on the
        error path, where the view raises and the @postpolicy chain never runs.
        An error is always the failure case for the RADIUS adapter, so the
        status code is a generic 400.
        """
        self.setUp_user_realms()
        set_default_realm(self.realm1)
        init_token({"type": "spass", "serial": "spass_radius_err", "pin": "test48"},
                   user=User("cornelius", self.realm1))

        cases = [
            # unknown serial -> ResourceNotFoundError
            {"serial": "unknown_serial_48", "pass": "test48"},
            # serial/user mismatch -> ParameterError
            {"serial": "spass_radius_err", "user": "root", "pass": "test48"},
            # unknown user
            {"user": "unknown", "pass": "test48"},
        ]
        for data in cases:
            with self.app.test_request_context('/validate/radiuscheck', method="POST",
                                               data=data):
                res = self.app.full_dispatch_request()
                self.assertEqual(400, res.status_code, res.data)
                self.assertEqual(b'', res.data)
                # The shaped replacement response must still carry the shared
                # after_request caching guarantee.
                self.assertEqual("no-store", res.headers.get("Cache-Control"), res.headers)

        # A revoked token raises TokenAdminError -> still an empty 400
        revoke_token("spass_radius_err")
        with self.app.test_request_context('/validate/radiuscheck', method="POST",
                                           data={"serial": "spass_radius_err", "pass": "test48"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(400, res.status_code, res.data)
            self.assertEqual(b'', res.data)
            self.assertEqual("no-store", res.headers.get("Cache-Control"), res.headers)

        # Malformed application/json makes get_all_params() raise before the
        # view and Flask produces a non-JSON (HTML) 400. /validate/radiuscheck
        # must still collapse it to the documented empty 400, not leak the body.
        with self.app.test_request_context('/validate/radiuscheck', method="POST",
                                           data='{"serial": "spass_radius_err", ',
                                           content_type="application/json"):
            res = self.app.full_dispatch_request()
            self.assertEqual(400, res.status_code, res.data)
            self.assertEqual(b'', res.data)

        remove_token("spass_radius_err")

    def test_49_shape_error_response_only_affects_check_and_radiuscheck(self):
        """
        The shared after_request error shaping must be restricted to the two
        routes served by the check() view (/validate/check and
        /validate/radiuscheck). Other validate endpoints such as
        /validate/offlinerefill deliberately do their own token-scope masking
        with their own error code and must not be rewritten to the generic
        "Authentication failed."/AUTHENTICATE just because an AUTH-scope
        hide_specific_error_message policy is active.
        """
        self.setUp_user_realms()
        set_default_realm(self.realm1)
        # An AUTH-scope hide policy that would mask /validate/check errors
        set_policy(name="hide_error_message", scope=SCOPE.AUTH,
                   action=f"{PolicyAction.HIDE_SPECIFIC_ERROR_MESSAGE}=true")

        # /validate/offlinerefill raises for an unknown token (ParameterError).
        # No offline-refill token-scope policy is set, so it keeps its specific
        # message and its own PARAMETER error code - it must not be rewritten.
        with self.app.test_request_context('/validate/offlinerefill', method="POST",
                                           data={"serial": "unknown_offline_49",
                                                 "refilltoken": "x", "pass": ""}):
            res = self.app.full_dispatch_request()
            error = res.json.get("result").get("error")
            self.assertNotEqual(Error.AUTHENTICATE, error.get("code"), res.json)
            self.assertEqual(Error.PARAMETER, error.get("code"), res.json)
            self.assertNotIn("Authentication failed.", error.get("message"), res.json)

        delete_policy("hide_error_message")

    def test_50_options_request_is_not_shaped(self):
        """
        Flask answers OPTIONS itself without dispatching to the view, but
        after_request still runs. The shaping must not collapse that reply into
        the empty 400 of the RADIUS adapter, or CORS preflight and method
        discovery break for /validate/radiuscheck.
        """
        with self.app.test_request_context('/validate/radiuscheck', method="OPTIONS"):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res.data)
            self.assertEqual(b'', res.data)
            self.assertSetEqual({"GET", "HEAD", "OPTIONS", "POST"}, set(res.allow))

    def _assert_unspecific_message_with_401(self, response):
        self.assertEqual(401, response.status_code, response.json)
        result = response.json.get("result")
        error = result.get("error")
        self.assertEqual(Error.AUTHENTICATE, error.get("code"))
        self.assertEqual("Authentication failed.", error.get("message"))
        self.assertEqual(2, len(error))
        detail = response.json.get("detail")
        self.assertEqual("Authentication failed.", detail.get("message"))
        self.assertIn("threadid", detail)
        self.assertEqual(2, len(detail))

    def _assert_unspecific_message_with_200(self, response):
        """
        Responses with 200 do not contain the error section.
        """
        self.assertEqual(200, response.status_code, response.json)
        detail = response.json.get("detail")
        self.assertEqual("Authentication failed.", detail.get("message"), detail)
        self.assertIn("threadid", detail)
        self.assertEqual(2, len(detail), detail)

        result = response.json.get("result")
        self.assertEqual("REJECT", result.get("authentication"))
        self.assertFalse(result.get("value"))


class RequestManglerResetUserRealmTestCase(MyApiTestCase):
    """
    With reset_user, a request mangler that sets a user@realm login name moves the request to the user in that realm,
    unless the client sent a realm parameter or a request mangler set one.
    """

    def setUp(self) -> None:
        super().setUp()
        self.setUp_user_realms()
        self.setUp_user_realm2()
        set_default_realm(self.realm1)
        init_token({"serial": "MANGLER_R1", "type": "spass", "pin": "pinR1"}, user=User("cornelius", self.realm1))
        init_token({"serial": "MANGLER_R2", "type": "spass", "pin": "pinR2"}, user=User("cornelius", self.realm2))
        self.event_ids = []

    def tearDown(self) -> None:
        self._delete_events()
        for serial in ["MANGLER_R1", "MANGLER_R2"]:
            if get_tokens(serial=serial):
                remove_token(serial)
        super().tearDown()

    def _delete_events(self) -> None:
        for event_id in self.event_ids:
            delete_event(event_id)
        self.event_ids = []

    def _mangle(self, event_name: str, parameter: str, value: str) -> None:
        self.event_ids.append(set_event(f"mangle_{event_name}", event=[event_name], handlermodule="RequestMangler",
                                        action="set", position="pre", conditions={},
                                        options={"parameter": parameter, "value": value, "reset_user": "1"}))

    def _validate(self, data: dict) -> tuple[bool, str | None]:
        with self.app.test_request_context("/validate/check", method="POST", data=data):
            res = self.app.full_dispatch_request()
        self.assertEqual(200, res.status_code, res.json)
        return res.json["result"]["value"], res.json.get("detail", {}).get("serial")

    def test_01_validate_check_uses_the_realm_of_the_new_login_name(self):
        self._mangle("validate_check", "user", f"cornelius@{self.realm2}")
        self.assertEqual((True, "MANGLER_R2"), self._validate({"user": "hans", "pass": "pinR2"}))
        self.assertFalse(self._validate({"user": "hans", "pass": "pinR1"})[0])

    def test_02_auth_uses_the_realm_of_the_new_login_name(self):
        self._mangle("auth", "username", f"cornelius@{self.realm2}")
        with self.app.test_request_context("/auth", method="POST", data={"username": "hans", "password": "test"}):
            res = self.app.full_dispatch_request()
        self.assertEqual(200, res.status_code, res.json)
        value = res.json["result"]["value"]
        self.assertEqual(("cornelius", self.realm2), (value["username"], value["realm"]))

    def test_03_realm_parameter_and_login_without_realm_are_unchanged(self):
        self._mangle("validate_check", "user", f"cornelius@{self.realm2}")
        # A realm parameter sent by the client takes precedence over the realm in the new login name
        self.assertEqual((True, "MANGLER_R1"), self._validate({"user": "hans", "realm": self.realm1, "pass": "pinR1"}))
        self._delete_events()
        # A new login name without a realm stays in the realm of the original request
        self._mangle("validate_check", "user", "cornelius")
        self.assertEqual((True, "MANGLER_R2"), self._validate({"user": "hans", "realm": self.realm2, "pass": "pinR2"}))
        self.assertEqual((True, "MANGLER_R1"), self._validate({"user": "hans", "pass": "pinR1"}))


class OtpOnlyTokenStateTestCase(MyApiTestCase):
    """
    /validate/check with serial and otponly=1 applies the same token checks as every other authentication path: a token
    that may not authenticate (disabled, outside its validity period, fail counter exceeded, revoked) is refused, and a
    wrong value counts as a failed attempt.
    """
    # RFC 4226 test key, counter 0..2
    otp_key = "3132333435363738393031323334353637383930"
    otps = ["755224", "287082", "359152"]

    def setUp(self) -> None:
        super().setUp()
        init_token({"serial": "OTPONLY1", "otpkey": self.otp_key, "pin": "pin"})
        self.addCleanup(remove_token, "OTPONLY1")

    def _check_otp_only(self, otp: str, serial: str = "OTPONLY1"):
        with self.app.test_request_context("/validate/check", method="POST",
                                           data={"serial": serial, "otponly": "1", "pass": otp},
                                           headers={"Authorization": self.at}):
            return self.app.full_dispatch_request()

    def test_01_active_token_is_accepted(self):
        response = self._check_otp_only(self.otps[0])
        self.assertEqual(200, response.status_code, response.json)
        self.assertTrue(response.json["result"]["value"], response.json)

    def test_02_disabled_token_is_refused(self):
        enable_token("OTPONLY1", enable=False)
        response = self._check_otp_only(self.otps[0])
        self.assertFalse(response.json["result"].get("value"), response.json)

    def test_03_token_outside_validity_period_is_refused(self):
        token = get_one_token(serial="OTPONLY1")
        token.set_validity_period_end((datetime.datetime.now(datetime.timezone.utc)
                                       - datetime.timedelta(days=1)).isoformat())
        token.save()
        response = self._check_otp_only(self.otps[0])
        self.assertFalse(response.json["result"].get("value"), response.json)

    def test_04_wrong_value_increases_the_failcounter(self):
        for _attempt in range(3):
            self._check_otp_only("000000")
        self.assertEqual(3, get_one_token(serial="OTPONLY1").token.failcount)

    def test_05_token_past_its_failcounter_is_refused(self):
        token = get_one_token(serial="OTPONLY1")
        token.set_maxfail(3)
        token.set_failcount(3)
        token.save()
        response = self._check_otp_only(self.otps[0])
        self.assertFalse(response.json["result"].get("value"), response.json)

    def test_06_revoked_token_is_refused(self):
        revoke_token("OTPONLY1")
        response = self._check_otp_only(self.otps[0])
        self.assertFalse(response.json["result"].get("value"), response.json)

    def test_07_registration_code_is_consumed(self):
        # Digits only: the test client sends no user agent, so the API percent-decodes the values it receives
        token = init_token({"type": "registration", "serial": "OTPONLYREG", "registration.contents": "-cs"})
        registration_code = token.get_init_detail().get("registrationcode")
        response = self._check_otp_only(registration_code, serial="OTPONLYREG")
        self.assertTrue(response.json["result"]["value"], response.json)
        # The registration token deletes itself after its one successful use
        self.assertIsNone(get_one_token(serial="OTPONLYREG", silent_fail=True))


class OtpOnlySessionTestCase(MyApiTestCase):
    """
    /validate/check accepts otponly=1 only with the session of an administrator who may list the token, or of the
    owner of the token. Every other request is refused before the token is checked.
    """
    # RFC 4226 test key, counter 0
    otp_key = "3132333435363738393031323334353637383930"
    otp = "755224"
    refusal = ("The parameter otponly requires the session of an administrator who may list the token, "
               "or of the owner of the token.")

    def setUp(self) -> None:
        super().setUp()
        self.setUp_user_realms()
        self.setUp_user_realm2()
        init_token({"serial": "OTPSESSION1", "otpkey": self.otp_key, "pin": "pin"},
                   user=User("selfservice", self.realm1))
        self.addCleanup(remove_token, "OTPSESSION1")

    def _check_otp_only(self, headers: dict | None = None, serial: str = "OTPSESSION1") -> Response:
        with self.app.test_request_context("/validate/check", method="POST",
                                           data={"serial": serial, "otponly": "1", "pass": self.otp},
                                           headers=headers or {}):
            return self.app.full_dispatch_request()

    def _assert_refused(self, response: Response, serial: str = "OTPSESSION1") -> None:
        self.assertEqual(403, response.status_code, response.json)
        self.assertEqual(self.refusal, response.json["result"]["error"]["message"], response.json)
        # Refused before the check: the value is not used, and the fail counter does not change
        token = get_one_token(serial=serial)
        self.assertEqual(0, token.token.failcount)
        self.assertEqual(0, token.token.count)

    def _assert_accepted(self, response: Response) -> None:
        self.assertEqual(200, response.status_code, response.json)
        self.assertTrue(response.json["result"]["value"], response.json)

    def _set_admin_tokenlist_policy(self, name: str, realm: str) -> None:
        set_policy(name, scope=SCOPE.ADMIN, action=PolicyAction.TOKENLIST, realm=realm)
        self.addCleanup(delete_policy, name)

    def _init_second_token(self, user: User | None) -> str:
        serial = "OTPSESSION2"
        init_token({"serial": serial, "otpkey": self.otp_key, "pin": "pin"}, user=user)
        self.addCleanup(remove_token, serial)
        return serial

    def test_01_refused_without_session(self):
        self._assert_refused(self._check_otp_only())

    def test_02_refused_with_an_invalid_session(self):
        self._assert_refused(self._check_otp_only({"Authorization": "not a session token"}))

    def test_03_refused_with_an_expired_session(self):
        expired_session = jwt.encode({"username": self.testadmin, "realm": "", "role": ROLE.ADMIN,
                                      "exp": datetime.datetime.now(datetime.timezone.utc)
                                      - datetime.timedelta(minutes=1)},
                                     self.app.secret_key, algorithm="HS256")
        self._assert_refused(self._check_otp_only({"Authorization": expired_session}))

    def test_04_refused_with_an_api_key(self):
        api_key = jwt.encode({"username": "integration", "role": ROLE.VALIDATE,
                              "exp": datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(hours=1)},
                             self.app.secret_key, algorithm="HS256")
        self._assert_refused(self._check_otp_only({"Authorization": api_key}))

    def test_05_accepted_for_an_admin_without_admin_policies(self):
        # The WebUI sends the session in the PI-Authorization header
        self._assert_accepted(self._check_otp_only({"PI-Authorization": self.at}))

    def test_06_admin_needs_tokenlist_for_a_realm_of_the_token(self):
        self._set_admin_tokenlist_policy("tokenlist_realm2", self.realm2)
        self._assert_refused(self._check_otp_only({"Authorization": self.at}))

        self._set_admin_tokenlist_policy("tokenlist_realm1", self.realm1)
        self._assert_accepted(self._check_otp_only({"Authorization": self.at}))

    def test_07_accepted_for_the_owner(self):
        self.authenticate_selfservice_user()
        self._assert_accepted(self._check_otp_only({"Authorization": self.at_user}))

    def test_08_refused_for_a_user_who_does_not_own_the_token(self):
        serial = self._init_second_token(User("cornelius", self.realm1))
        self.authenticate_selfservice_user()
        self._assert_refused(self._check_otp_only({"Authorization": self.at_user}, serial=serial), serial=serial)

    def test_09_refused_for_a_user_on_a_token_without_owner(self):
        serial = self._init_second_token(None)
        self.authenticate_selfservice_user()
        self._assert_refused(self._check_otp_only({"Authorization": self.at_user}, serial=serial), serial=serial)


class SerialTokenOwnerPoliciesTestCase(MyApiTestCase):
    """
    /validate/check with a serial matches the policies for the owner of the token.
    """
    serial = "OWNER1"
    # RFC 4226 test key, counter 0..2
    otp_key = "3132333435363738393031323334353637383930"
    otps = ["755224", "287082", "359152"]

    def setUp(self) -> None:
        super().setUp()
        self.setUp_user_realms()
        self.setUp_user_realm2()
        set_default_realm(self.realm1)
        self.token = init_token({"type": "hotp", "serial": self.serial, "otpkey": self.otp_key, "pin": "pin"},
                                user=User("cornelius", self.realm1))
        self.addCleanup(remove_token, self.serial)

    def _set_policy(self, name: str, **kwargs) -> None:
        set_policy(name, **kwargs)
        self.addCleanup(delete_policy, name)

    def _set_last_auth(self, days: int) -> None:
        last_auth = datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(days=days)
        self.token.write_tokeninfo(PolicyAction.LASTAUTH, last_auth.isoformat(timespec="seconds"))

    def _check_serial(self, password: str, headers: dict | None = None, **data):
        with self.app.test_request_context("/validate/check", method="POST",
                                           data={"serial": self.serial, "pass": password, **data}, headers=headers):
            return self.app.full_dispatch_request()

    def test_01_last_auth_policy_of_the_owner_realm(self):
        self._set_policy("last_auth_realm1", scope=SCOPE.AUTHZ, action=f"{PolicyAction.LASTAUTH}=2d",
                         realm=self.realm1)
        self._set_policy("last_auth_realm2", scope=SCOPE.AUTHZ, action=f"{PolicyAction.LASTAUTH}=10d",
                         realm=self.realm2)
        self._set_last_auth(days=3)
        response = self._check_serial(f"pin{self.otps[0]}")
        self.assertEqual(200, response.status_code, response.json)
        self.assertEqual(AUTH_RESPONSE.REJECT, response.json["result"]["authentication"], response.json)
        self.assertIn("It is too long ago", response.json["detail"]["message"], response.json)

        self._set_last_auth(days=1)
        response = self._check_serial(f"pin{self.otps[1]}")
        self.assertEqual(200, response.status_code, response.json)
        self.assertTrue(response.json["result"]["value"], response.json)

    def test_02_disabled_token_types_of_the_owner_realm(self):
        self._set_policy("disabled_hotp_realm2", scope=SCOPE.AUTH,
                         action=f"{PolicyAction.DISABLED_TOKEN_TYPES}=hotp", realm=self.realm2)
        response = self._check_serial(f"pin{self.otps[0]}")
        self.assertEqual(200, response.status_code, response.json)
        self.assertTrue(response.json["result"]["value"], response.json)

        self._set_policy("disabled_hotp_realm1", scope=SCOPE.AUTH,
                         action=f"{PolicyAction.DISABLED_TOKEN_TYPES}=hotp", realm=self.realm1)
        response = self._check_serial(f"pin{self.otps[1]}")
        self.assertEqual(200, response.status_code, response.json)
        self.assertEqual(AUTH_RESPONSE.REJECT, response.json["result"]["authentication"], response.json)
        # No challenge for a token of a disabled type either
        self._set_policy("challenge_response_hotp", scope=SCOPE.AUTH,
                         action=f"{PolicyAction.CHALLENGERESPONSE}=hotp")
        self.addCleanup(delete_challenges, serial=self.serial)
        response = self._check_serial("pin")
        self.assertEqual(200, response.status_code, response.json)
        self.assertEqual(AUTH_RESPONSE.REJECT, response.json["result"]["authentication"], response.json)
        self.assertListEqual([], get_challenges(serial=self.serial))

    def test_03_increase_failcounter_on_challenge_of_the_owner_realm(self):
        self._set_policy("challenge_response_hotp", scope=SCOPE.AUTH, action=f"{PolicyAction.CHALLENGERESPONSE}=hotp")
        self._set_policy("increase_failcounter_realm1", scope=SCOPE.AUTH,
                         action=PolicyAction.INCREASE_FAILCOUNTER_ON_CHALLENGE, realm=self.realm1)
        self.addCleanup(delete_challenges, serial=self.serial)
        response = self._check_serial("pin")
        self.assertEqual(200, response.status_code, response.json)
        self.assertEqual(AUTH_RESPONSE.CHALLENGE, response.json["result"]["authentication"], response.json)
        self.assertEqual(1, get_one_token(serial=self.serial).get_failcount())

    def test_04_challenge_text_of_the_owner_realm(self):
        self._set_policy("challenge_response_hotp", scope=SCOPE.AUTH, action=f"{PolicyAction.CHALLENGERESPONSE}=hotp")
        self._set_policy("challenge_text_realm1", scope=SCOPE.AUTH,
                         action=f"{PolicyAction.CHALLENGETEXT}=Realm one text", realm=self.realm1)
        self.addCleanup(delete_challenges, serial=self.serial)
        response = self._check_serial("pin")
        self.assertEqual(200, response.status_code, response.json)
        self.assertEqual("Realm one text", response.json["detail"]["message"], response.json)

    def test_05_api_key_of_the_owner_realm(self):
        self._set_policy("api_key_realm1", scope=SCOPE.AUTHZ, action=PolicyAction.APIKEY, realm=self.realm1)
        log_rows = db.session.query(AuthenticationLog).count()
        response = self._check_serial(f"pin{self.otps[0]}")
        self.assertEqual(403, response.status_code, response.json)
        self.assertEqual("No valid API key was passed.", response.json["result"]["error"]["message"], response.json)
        # Refused before the authentication, like a request with a user
        self.assertEqual(log_rows, db.session.query(AuthenticationLog).count())

        api_key = jwt.encode({"role": ROLE.VALIDATE,
                              "exp": datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(hours=1)},
                             self.app.secret_key)
        response = self._check_serial(f"pin{self.otps[0]}", headers={"Authorization": api_key})
        self.assertEqual(200, response.status_code, response.json)
        self.assertTrue(response.json["result"]["value"], response.json)

    def test_06_auth_max_fail_on_the_answer_by_serial(self):
        self._assert_auth_max_fail_on_the_answer(self.serial)

    def test_06b_auth_max_fail_on_the_answer_by_serial_in_other_letter_case(self):
        """
        A database that finds the token for its serial in other letter case refuses the answer in the attempt of the
        challenge, and the log entry names the serial as the token stores it.
        """
        if get_one_token(serial=self.serial.lower(), silent_fail=True) is None:
            self.skipTest("the token lookup matches the serial case-sensitively on this database")
        self._assert_auth_max_fail_on_the_answer(self.serial.lower())

    def test_06c_auth_max_fail_on_the_answer_by_user_and_serial_in_other_letter_case(self):
        """
        The answer names the owner and the serial in other letter case. The log entry names the serial as the token
        stores it.
        """
        if get_one_token(serial=self.serial.lower(), silent_fail=True) is None:
            self.skipTest("the token lookup matches the serial case-sensitively on this database")
        self._assert_auth_max_fail_on_the_answer(self.serial.lower(), user="cornelius", realm=self.realm1)

    def _assert_auth_max_fail_on_the_answer(self, request_serial: str, **request_user: str) -> None:
        self._set_policy("challenge_response_hotp", scope=SCOPE.AUTH, action=f"{PolicyAction.CHALLENGERESPONSE}=hotp")
        self._set_policy("max_fail", scope=SCOPE.AUTHZ, action=f"{PolicyAction.AUTHMAXFAIL}=1/1m")
        self.addCleanup(delete_challenges, serial=self.serial)
        self.app_context.g.audit_object.clear()
        with self.app.test_request_context("/validate/check", method="POST",
                                           data={"user": "cornelius", "realm": self.realm1, "pass": "pin"}):
            response = self.app.full_dispatch_request()
        self.assertEqual(AUTH_RESPONSE.CHALLENGE, response.json["result"]["authentication"], response.json)
        transaction_id = response.json["detail"]["transaction_id"]

        response = self._check_serial("000000", transaction_id=transaction_id, serial=request_serial, **request_user)
        self.assertFalse(response.json["result"]["value"], response.json)
        response = self._check_serial(self.otps[0], transaction_id=transaction_id, serial=request_serial,
                                      **request_user)
        self.assertEqual(200, response.status_code, response.json)
        self.assertEqual(AUTH_RESPONSE.REJECT, response.json["result"]["authentication"], response.json)
        self.assertEqual("Only 1 failed authentications per 0:01:00 allowed.", response.json["detail"]["message"],
                         response.json)
        # The refusal is a step of the attempt of the challenge
        entries = assert_authentication_log([AuthEventType.CHALLENGE_TRIGGERED, AuthEventType.CHALLENGE_ANSWERED_FAIL,
                                             AuthEventType.NOT_AUTHORIZED], transaction_id=transaction_id)
        assert_authentication_log_entry(entries[AuthEventType.NOT_AUTHORIZED], user=User("cornelius", self.realm1),
                                        serials={self.serial}, transaction_id=transaction_id,
                                        endpoint="/validate/check", reason=AuthEventReason.AUTH_MAX_FAIL)

    def test_07_auth_max_success_by_serial(self):
        self._set_policy("max_success", scope=SCOPE.AUTHZ, action=f"{PolicyAction.AUTHMAXSUCCESS}=1/1m")
        self.app_context.g.audit_object.clear()
        response = self._check_serial(f"pin{self.otps[0]}")
        self.assertTrue(response.json["result"]["value"], response.json)
        response = self._check_serial(f"pin{self.otps[1]}")
        self.assertEqual(200, response.status_code, response.json)
        self.assertEqual(AUTH_RESPONSE.REJECT, response.json["result"]["authentication"], response.json)
        self.assertEqual("Only 1 successful authentications per 0:01:00 allowed.",
                         response.json["detail"]["message"], response.json)

    def test_08_auth_max_fail_with_otponly(self):
        self._set_policy("max_fail", scope=SCOPE.AUTHZ, action=f"{PolicyAction.AUTHMAXFAIL}=1/1m")
        self.app_context.g.audit_object.clear()
        response = self._check_serial("000000", headers={"Authorization": self.at}, otponly="1")
        self.assertFalse(response.json["result"]["value"], response.json)
        response = self._check_serial(self.otps[0], headers={"Authorization": self.at}, otponly="1")
        self.assertEqual(200, response.status_code, response.json)
        self.assertEqual(AUTH_RESPONSE.REJECT, response.json["result"]["authentication"], response.json)
        self.assertEqual("Only 1 failed authentications per 0:01:00 allowed.", response.json["detail"]["message"],
                         response.json)

    def test_08b_otponly_by_serial_in_other_letter_case(self):
        """
        With otponly, the log entry, its reason detail and the audit entry name the serial as the token stores it,
        also if the request spells it in other letter case.
        """
        if get_one_token(serial=self.serial.lower(), silent_fail=True) is None:
            self.skipTest("the token lookup matches the serial case-sensitively on this database")
        cases = [("wrong OTP", "000000", AuthEventType.TOKEN_ONLY_FAIL),
                 ("correct OTP", self.otps[0], AuthEventType.LOGIN_SUCCESS),
                 ("disabled token", self.otps[1], AuthEventType.NO_USABLE_TOKEN)]
        for case, password, expected_event_type in cases:
            with self.subTest(case=case):
                if case == "disabled token":
                    enable_token(self.serial, False)
                clear_authentication_log()
                response = self._check_serial(password, headers={"Authorization": self.at}, otponly="1",
                                              serial=self.serial.lower())
                self.assertEqual(200, response.status_code, response.json)
                entry = assert_authentication_log([expected_event_type])[expected_event_type]
                self.assertEqual(self.serial, entry.serial)
                reason_detail = (entry.other_info or {}).get(REASON_DETAIL_INFO_KEY) or {}
                expected_reason_serials = {self.serial} if case == "disabled token" else set()
                self.assertEqual(expected_reason_serials, set(reason_detail.get("reasons", {})))
                self.assertEqual(self.serial, db.session.query(Audit).order_by(Audit.id.desc()).first().serial)

    def test_08c_otponly_autoresync_by_serial_in_other_letter_case(self):
        """
        With otponly, the audit entry names the serial as the token stores it, so its autoresync note does not repeat
        the serial, also if the request spells it in other letter case.
        """
        if get_one_token(serial=self.serial.lower(), silent_fail=True) is None:
            self.skipTest("the token lookup matches the serial case-sensitively on this database")
        set_privacyidea_config("AutoResync", True)
        self.addCleanup(delete_privacyidea_config, "AutoResync")
        self.token.set_sync_window(10)
        self.token.set_count_window(5)
        # The values of the counters 8 and 9 are outside of the count window
        for password, expected_info in [("399871", "OTP verification failed.,autoresync started"),
                                        ("520489", "autoresync successful")]:
            with self.subTest(expected_info=expected_info):
                response = self._check_serial(password, headers={"Authorization": self.at}, otponly="1",
                                              serial=self.serial.lower())
                self.assertEqual(200, response.status_code, response.json)
                audit_entry = self.find_most_recent_audit_entry(action="* /validate/check")
                self.assertEqual((self.serial, expected_info), (audit_entry.get("serial"), audit_entry.get("info")))

    def test_09_push_wait_of_the_owner_realm(self):
        self._set_policy("push_wait_realm2", scope=SCOPE.AUTH, action=f"{PushAction.WAIT}=20", realm=self.realm2)
        with mock.patch("privacyidea.api.validate.check_serial_pass", wraps=check_serial_pass) as check_mock:
            response = self._check_serial(f"pin{self.otps[0]}")
        self.assertTrue(response.json["result"]["value"], response.json)
        self.assertFalse(check_mock.call_args.kwargs["options"][PushAction.WAIT])

        # Different values in two realms are no conflict, only the one of the owner's realm counts
        self._set_policy("push_wait_realm1", scope=SCOPE.AUTH, action=f"{PushAction.WAIT}=10", realm=self.realm1)
        with mock.patch("privacyidea.api.validate.check_serial_pass", wraps=check_serial_pass) as check_mock:
            response = self._check_serial(f"pin{self.otps[1]}")
        self.assertEqual(200, response.status_code, response.json)
        self.assertTrue(response.json["result"]["value"], response.json)
        self.assertEqual(10, check_mock.call_args.kwargs["options"][PushAction.WAIT])

    def test_10_owner_not_in_the_user_store(self):
        """
        The owner of the token has a user id that the user store does not know. The log entries of a failed and of a
        successful authentication keep the resolver of the owner, but name no user id.
        """
        owner = db.session.query(TokenOwner).filter_by(token_id=self.token.token.id).one()
        owner.user_id = "9999"
        owner.save()
        for password, expected_event_type in [("pin000000", AuthEventType.MFA_FAIL),
                                              (f"pin{self.otps[0]}", AuthEventType.LOGIN_SUCCESS)]:
            with self.subTest(event_type=expected_event_type):
                clear_authentication_log()
                response = self._check_serial(password)
                self.assertEqual(200, response.status_code, response.json)
                entries = assert_authentication_log([expected_event_type])
                self.assertEqual((self.resolvername1, None, self.realm1),
                                 (entries[expected_event_type].resolver, entries[expected_event_type].uid,
                                  entries[expected_event_type].realm))

    def test_11_one_token_lookup_before_the_check(self):
        """
        Before the check of the password, the view loads the token of a request by serial one time, also if the
        request names a user or a realm.
        """
        cases = [("user and serial", {"user": "cornelius", "realm": self.realm1}),
                 ("realm and serial", {"realm": self.realm1}),
                 ("serial only", {})]
        for (case, request_user), otp in zip(cases, self.otps):
            with (self.subTest(case=case),
                  mock.patch("privacyidea.api.validate.get_tokens", wraps=get_tokens) as get_tokens_mock,
                  mock.patch("privacyidea.api.validate.get_one_token", wraps=get_one_token) as get_one_token_mock):
                response = self._check_serial(f"pin{otp}", **request_user)
                self.assertTrue(response.json["result"]["value"], response.json)
                lookups = [lookup for lookup in get_tokens_mock.call_args_list + get_one_token_mock.call_args_list
                           if lookup.kwargs.get("serial") == self.serial]
                self.assertEqual(1, len(lookups), lookups)

    def test_12_serial_list_does_not_resolve_the_owner_of_one_token(self):
        """
        A serial with commas names a list of tokens. The request does not take the owner of one listed token, also if
        only this token is in the realm of the request. The check refuses the list.
        """
        unowned_serial = "UNOWNED1"
        init_token({"type": "hotp", "serial": unowned_serial, "otpkey": self.otp_key})
        self.addCleanup(remove_token, unowned_serial)
        self._set_policy("max_success", scope=SCOPE.AUTHZ, action=f"{PolicyAction.AUTHMAXSUCCESS}=1/1m")
        self.app_context.g.audit_object.clear()
        response = self._check_serial(f"pin{self.otps[0]}")
        self.assertTrue(response.json["result"]["value"], response.json)

        # The limit of the owner of OWNER1 does not apply, because the request does not name one token
        response = self._check_serial(f"pin{self.otps[1]}", realm=self.realm1, serial=f"{self.serial},{unowned_serial}")
        self.assertEqual(400, response.status_code, response.json)
        self.assertEqual("ERR905: More than one matching token was found.",
                         response.json["result"]["error"]["message"], response.json)

    def _set_token_type(self, token_type: str) -> None:
        db_token = db.session.query(Token).filter_by(serial=self.serial).one()
        db_token.tokentype = token_type
        db.session.commit()

    def test_13_token_type_without_token_class(self):
        """
        A token whose type has no token class belongs to its owner, but can not be found for the check.
        """
        self._set_token_type("nosuchtype")
        self.addCleanup(self._set_token_type, "hotp")
        cases = [("user and serial", {"user": "cornelius", "realm": self.realm1}),
                 ("realm and serial", {"realm": self.realm1}),
                 ("serial only", {})]
        for case, request_user in cases:
            with self.subTest(case=case):
                response = self._check_serial(f"pin{self.otps[0]}", **request_user)
                self.assertEqual(404, response.status_code, response.json)
                self.assertEqual("The requested token could not be found.",
                                 response.json["result"]["error"]["message"], response.json)



class AuthMaxOperatorLoginTestCase(MyApiTestCase):
    realm = "operatorrealm"
    resolver = "operatorresolver"
    operator_logins = ["!cornelius", "corn*", "*"]

    def setUp(self) -> None:
        super().setUp()
        save_resolver({"resolver": self.resolver, "type": "passwdresolver",
                       "fileName": "tests/testdata/passwd-search-operator-logins"})
        set_realm(self.realm, [{"name": self.resolver}])
        # The policies count the audit entries, which earlier tests leave behind.
        Audit.query.delete()
        db.session.commit()
        for login in ["cornelius", "cornerstone"] + self.operator_logins:
            init_token({"type": "spass", "pin": "spass"}, user=User(login, realm=self.realm))

    def tearDown(self) -> None:
        for token in get_tokens(realm=self.realm):
            remove_token(token.token.serial)
        delete_realm(self.realm)
        delete_resolver(self.resolver)
        super().tearDown()

    def _set_policy(self, action: str) -> None:
        set_policy("max_operator", scope=SCOPE.AUTHZ, action=f"{action}=2/1m", realm=self.realm)
        self.addCleanup(delete_policy, "max_operator")

    def _check(self, login: str, pin: str) -> bool:
        with self.app.test_request_context('/validate/check', method='POST',
                                           data={"user": login, "realm": self.realm, "pass": pin}):
            res = self.app.full_dispatch_request()
        self.assertEqual(200, res.status_code, res.json)
        return res.json["result"]["value"]

    def test_failures_of_another_user_do_not_count(self):
        self._set_policy(PolicyAction.AUTHMAXFAIL)
        for _attempt in range(2):
            self.assertFalse(self._check("cornerstone", "wrongpin"))

        for login in ["cornelius"] + self.operator_logins:
            with self.subTest(login=login):
                self.assertTrue(self._check(login, "spass"))

    def test_own_failures_count(self):
        self._set_policy(PolicyAction.AUTHMAXFAIL)
        for login in self.operator_logins:
            with self.subTest(login=login):
                for _attempt in range(2):
                    self.assertFalse(self._check(login, "wrongpin"))
                self.assertFalse(self._check(login, "spass"))

    def test_successes_of_another_user_do_not_count(self):
        self._set_policy(PolicyAction.AUTHMAXSUCCESS)
        for _attempt in range(2):
            self.assertTrue(self._check("cornerstone", "spass"))

        for login in ["cornelius"] + self.operator_logins:
            with self.subTest(login=login):
                self.assertTrue(self._check(login, "spass"))

    def test_own_successes_count(self):
        self._set_policy(PolicyAction.AUTHMAXSUCCESS)
        for login in self.operator_logins:
            with self.subTest(login=login):
                for _attempt in range(2):
                    self.assertTrue(self._check(login, "spass"))
                self.assertFalse(self._check(login, "spass"))


class FreeRADIUSSubscriptionTestCase(MyApiTestCase):
    """
    FreeRADIUS is shown under the server's subscription, which only has a soft limit: above the free tier the WebUI
    warns, but RADIUS authentications are never refused.
    """

    def setUp(self) -> None:
        super().setUp()
        init_token({"type": "spass", "serial": "FRSUB1", "pin": "test"})
        self.addCleanup(remove_token, "FRSUB1")
        get_app_local_store().pop(_USER_COUNT_KEY, None)
        self.addCleanup(get_app_local_store().pop, _USER_COUNT_KEY, None)
        # Far over every free tier, and any metered check that is exceeded refuses
        patches = [mock.patch("privacyidea.lib.subscriptions.get_users_with_active_tokens", return_value=100_000),
                   mock.patch("privacyidea.lib.subscriptions.get_tokens", return_value=100_000),
                   mock.patch("privacyidea.lib.subscriptions.get_subscription", return_value=[]),
                   mock.patch("random.randrange", return_value=100_000)]
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)

    def _check(self, user_agent: str):
        with self.app.test_request_context("/validate/check", method="POST",
                                           data={"serial": "FRSUB1", "pass": "test"},
                                           headers={"User-Agent": user_agent}):
            return self.app.full_dispatch_request()

    def test_01_freeradius_is_never_refused(self):
        for _attempt in range(20):
            response = self._check("FreeRADIUS/3.2.1")
            self.assertEqual(200, response.status_code, response.json)
            self.assertTrue(response.json["result"]["value"], response.json)

    def test_02_metered_client_is_refused(self):
        # The same setup refuses a metered client, so test_01 did exceed a limit
        response = self._check("privacyidea-cp/1.0")
        self.assertEqual(Error.SUBSCRIPTION, response.json["result"]["error"]["code"], response.json)

    def test_03_admin_login_reports_the_exceeded_free_tier(self):
        with self.app.test_request_context("/auth", method="POST",
                                           data={"username": self.testadmin, "password": self.testadminpw}):
            response = self.app.full_dispatch_request()
        self.assertEqual(200, response.status_code, response.json)
        self.assertEqual(1, response.json["result"]["value"]["subscription_status"], response.json)


class AuthenticationPolicyWithoutActionsTestCase(MyApiTestCase):
    """An authentication policy without actions does not change how /validate/check decides."""

    def test_01_user_without_token_is_rejected(self):
        self.setUp_user_realms()
        set_policy("without_actions", scope=SCOPE.AUTH, action="")
        self.addCleanup(delete_policy, "without_actions")
        with self.app.test_request_context("/validate/check", method="POST",
                                           data={"user": "cornelius", "realm": self.realm1, "pass": "wrong"}):
            response = self.app.full_dispatch_request()
        self.assertEqual(200, response.status_code, response.json)
        self.assertFalse(response.json["result"]["value"], response.json)
        self.assertEqual("The user has no tokens assigned", response.json["detail"]["message"], response.json)


class PinThatUtf8CanNotEncodeTestCase(MyApiTestCase):
    """A PIN with a lone surrogate character, which JSON allows but UTF-8 can not encode, is a wrong PIN."""

    def test_01_validate_check_answers_like_a_wrong_pin(self):
        serial = "SURROGATE1"
        init_token({"serial": serial, "type": "hotp", "otpkey": self.otpkey, "pin": "test"})
        self.addCleanup(remove_token, serial)
        with self.app.test_request_context("/validate/check", method="POST",
                                           json={"serial": serial, "pass": "\ud800" + self.valid_otp_values[0]}):
            response = self.app.full_dispatch_request()
        self.assertEqual(200, response.status_code, response.json)
        self.assertFalse(response.json["result"]["value"], response.json)
        self.assertEqual("wrong otp pin", response.json["detail"]["message"], response.json)
        self.assertEqual(1, get_one_token(serial=serial).token.failcount)

        # The same OTP value with the right PIN still works
        with self.app.test_request_context("/validate/check", method="POST",
                                           json={"serial": serial, "pass": "test" + self.valid_otp_values[0]}):
            response = self.app.full_dispatch_request()
        self.assertTrue(response.json["result"]["value"], response.json)


class ValidateCheckWithoutPassTestCase(MyApiTestCase):
    """A request without pass gets the same answer and audit entry as the same request with an empty pass."""

    serial = "NOPASS1"

    def setUp(self) -> None:
        super().setUp()
        self.setUp_user_realms()
        init_token({"serial": self.serial, "type": "hotp", "otpkey": self.otpkey, "pin": "pin"},
                   user=User("cornelius", self.realm1))
        self.addCleanup(remove_token, self.serial)

    def answer(self, path: str, data: dict, headers: dict | None = None) -> tuple:
        # Each request starts with the fail counter 0, so the answer does not depend on the requests before it
        reset_token(self.serial)
        with self.app.test_request_context(path, method="POST", json=data, headers=headers or {}):
            response = self.app.full_dispatch_request()
        body = response.json if response.is_json else {}
        result = body.get("result", {})
        entry = self.find_most_recent_audit_entry(action=f"POST {path}")
        return (response.status_code, result.get("value"), result.get("authentication"),
                body.get("detail", {}).get("message"), entry.get("success"), entry.get("info"))

    def assert_answer_of_empty_pass(self, path: str, data: dict, headers: dict | None = None) -> tuple:
        without_pass = self.answer(path, data, headers)
        self.assertEqual(self.answer(path, {**data, "pass": ""}, headers), without_pass)
        # null in JSON is the same as no pass
        self.assertEqual(self.answer(path, {**data, "pass": None}, headers), without_pass)
        return without_pass

    def test_01_user_and_serial(self):
        user = {"user": "cornelius", "realm": self.realm1}
        for data, headers in ((user, None),
                              ({"serial": self.serial}, None),
                              ({"serial": self.serial, "otponly": "1"}, {"Authorization": self.at})):
            with self.subTest(data=data):
                status, value, authentication, _message, success, _info = self.assert_answer_of_empty_pass(
                    "/validate/check", data, headers)
                self.assertEqual((200, False, AUTH_RESPONSE.REJECT, 0), (status, value, authentication, success))
        # The RADIUS adapter answers a rejection with an empty 400
        status = self.assert_answer_of_empty_pass("/validate/radiuscheck", user)[0]
        self.assertEqual(400, status)

    def test_02_answer_to_a_challenge(self):
        set_policy("nopass_challenge", scope=SCOPE.AUTH, action=f"{PolicyAction.CHALLENGERESPONSE}=hotp")
        self.addCleanup(delete_policy, "nopass_challenge")
        with self.app.test_request_context("/validate/check", method="POST",
                                           json={"user": "cornelius", "realm": self.realm1, "pass": "pin"}):
            response = self.app.full_dispatch_request()
        self.assertEqual(AUTH_RESPONSE.CHALLENGE, response.json["result"]["authentication"], response.json)
        transaction_id = response.json["detail"]["transaction_id"]
        for data in ({"user": "cornelius", "realm": self.realm1, "transaction_id": transaction_id},
                     {"serial": self.serial, "transaction_id": transaction_id}):
            with self.subTest(data=data):
                status, value, authentication = self.assert_answer_of_empty_pass("/validate/check", data)[:3]
                self.assertEqual((200, False, AUTH_RESPONSE.REJECT), (status, value, authentication))
        # The challenge stays open for the right answer
        with self.app.test_request_context("/validate/check", method="POST",
                                           json={"user": "cornelius", "realm": self.realm1,
                                                 "transaction_id": transaction_id, "pass": self.valid_otp_values[0]}):
            response = self.app.full_dispatch_request()
        self.assertTrue(response.json["result"]["value"], response.json)

    def test_03_passthru(self):
        # The user selfservice has no token, so passthru checks the password in the user store
        set_policy("nopass_passthru", scope=SCOPE.AUTH, action=PolicyAction.PASSTHRU)
        self.addCleanup(delete_policy, "nopass_passthru")
        status, value, authentication = self.assert_answer_of_empty_pass(
            "/validate/check", {"user": "selfservice", "realm": self.realm1})[:3]
        self.assertEqual((200, False, AUTH_RESPONSE.REJECT), (status, value, authentication))

    def test_04_cancellation_with_autoassignment(self):
        # The refused cancellation is a failed request of a user without tokens, so the autoassignment reads pass
        set_policy("nopass_autoassign", scope=SCOPE.ENROLL,
                   action=f"{PolicyAction.AUTOASSIGN}={AUTOASSIGNVALUE.NONE}")
        self.addCleanup(delete_policy, "nopass_autoassign")
        init_token({"serial": "NOPASSFREE", "type": "hotp", "otpkey": self.otpkey}, tokenrealms=[self.realm1])
        self.addCleanup(remove_token, "NOPASSFREE")
        status, value = self.assert_answer_of_empty_pass(
            "/validate/check", {"user": "selfservice", "realm": self.realm1, "cancel_enrollment": "1",
                                "transaction_id": "123456"})[:2]
        self.assertEqual((200, False), (status, value))
        self.assertIsNone(get_one_token(serial="NOPASSFREE").user)
