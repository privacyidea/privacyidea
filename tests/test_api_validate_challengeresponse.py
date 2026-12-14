# SPDX-FileCopyrightText: 2024 NetKnights GmbH <https://netknights.it>
# SPDX-License-Identifier: AGPL-3.0-or-later
import binascii
import datetime
import json
import logging
import re
import time
from base64 import b32encode
from collections.abc import Callable
from datetime import timezone
from urllib.parse import parse_qs

import mock
import responses
from cryptography.hazmat.backends import default_backend
from cryptography.hazmat.primitives import serialization, hashes
from cryptography.hazmat.primitives.asymmetric import rsa, padding
from dateutil.tz import tzlocal
from passlib.hash import argon2
from testfixtures import Replace, test_datetime
from testfixtures import log_capture

from privacyidea.lib import _
from privacyidea.lib.applications.offline import REFILLTOKEN_LENGTH
from privacyidea.lib.authcache import _hash_password
from privacyidea.lib.challenge import get_challenges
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
from privacyidea.lib.policy import SCOPE, set_policy, delete_policy, get_policies
from privacyidea.lib.privacyideaserver import add_privacyideaserver, delete_privacyideaserver
from privacyidea.lib.serviceid import delete_serviceid, set_serviceid
from privacyidea.lib.radiusserver import add_radius, delete_radius
from privacyidea.lib.realm import set_realm, set_default_realm, delete_realm
from privacyidea.lib.resolver import save_resolver, get_resolver_list, delete_resolver
from privacyidea.lib.smsprovider.SMSProvider import set_smsgateway
from privacyidea.lib.token import (get_tokens, init_token, remove_token,
                                   reset_token, enable_token, revoke_token,
                                   set_pin, get_one_token, unassign_token)
from privacyidea.lib.tokenclass import (ChallengeSession, ClientMode, FAILCOUNTER_EXCEEDED,
                                        FAILCOUNTER_CLEAR_TIMEOUT, DATE_FORMAT,
                                        AUTH_DATE_FORMAT)
from privacyidea.lib.tokenclass import TokenClass
from privacyidea.lib.tokens.passwordtoken import DEFAULT_LENGTH as DEFAULT_LENGTH_PW
from privacyidea.lib.tokenrolloutstate import RolloutState
from privacyidea.lib.tokens.HMAC import HmacOtp
from privacyidea.lib.tokens.emailtoken import EmailTokenClass
from privacyidea.lib.tokens.pushtoken import (PRIVATE_KEY_SERVER, PUBLIC_KEY_SERVER, PUBLIC_KEY_SMARTPHONE,
                                             PushAction, POLL_ONLY, strip_pem_headers)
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
                                NodeName)
from . import smtpmock, ldap3mock, radiusmock
from .base import MyApiTestCase, force_expire_challenges
from .test_lib_tokencontainer import MockSmartphone

from .api_validate_common import LDAPDirectory, OTPs, HOSTSFILE, DICT_FILE, setup_sms_gateway


class AChallengeResponse(MyApiTestCase):
    serial = "hotp1"
    serial_email = "email1"
    serial_sms = "sms1"

    def setUp(self):
        self.setUp_user_realms()

    def test_01_challenge_response_token_deactivate(self):
        # New token for the user "selfservice"
        init_token({"type": "hotp", "serial": "hotp1", "otpkey": self.otpkey},
                   user=User(uid=1004, realm=self.realm1, resolver=self.resolvername1))
        # Define HOTP token to be challenge response
        set_policy(name="pol_cr", scope=SCOPE.AUTH, action="{0!s}=hotp".format(PolicyAction.CHALLENGERESPONSE))
        set_pin(self.serial, "pin")

        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"user": "selfservice",
                                                 "pass": "pin"}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            data = res.json
            self.assertTrue(data.get("result").get("status"))
            self.assertFalse(data.get("result").get("value"))
            self.assertEqual(data.get("result").get("authentication"), "CHALLENGE")
            detail = data.get("detail")
            self.assertTrue("enter otp" in detail.get("message"), detail.get("message"))
            transaction_id = detail.get("transaction_id")

        # Now we try to provide the OTP value
        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"user": "selfservice",
                                                 "pass": self.valid_otp_values[0],
                                                 "transaction_id": transaction_id}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            data = res.json
            self.assertTrue(data.get("result").get("value"))
            self.assertEqual(data.get("result").get("authentication"), "ACCEPT")

        # Now we send the challenge and then we disable the token
        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"user": "selfservice",
                                                 "pass": "pin"}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            data = res.json
            self.assertTrue(data.get("result").get("status"))
            self.assertFalse(data.get("result").get("value"))
            self.assertEqual(data.get("result").get("authentication"), "CHALLENGE")
            detail = data.get("detail")
            self.assertTrue("enter otp" in detail.get("message"), detail.get("message"))
            transaction_id = detail.get("transaction_id")

        # disable the token
        enable_token(self.serial, False)

        # Now we try to provide the OTP value, but authentication must fail, since the token is disabled
        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"user": "selfservice",
                                                 "pass": self.valid_otp_values[1],
                                                 "transaction_id": transaction_id}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            data = res.json
            self.assertFalse(data.get("result").get("value"))
            self.assertEqual(data.get("result").get("authentication"), "REJECT")
            detail = data.get("detail")
            self.assertEqual("Token is disabled", detail.get("message"))

        # The token is still disabled. We are checking, if we can do a challenge response
        # for a disabled token
        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"user": "selfservice",
                                                 "pass": "pin"}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            data = res.json
            self.assertTrue(data.get("result").get("status"))
            self.assertFalse(data.get("result").get("value"))
            self.assertEqual(data.get("result").get("authentication"), "REJECT")
            detail = data.get("detail")
            self.assertEqual("Token is disabled", detail.get("message"), detail.get("message"))

        delete_policy("pol_cr")

    @smtpmock.activate
    def test_02_two_challenge_response_tokens(self):
        smtpmock.setdata(response={"bla@example.com": (200, 'OK')})
        # We test two challenge response tokens. One is active, one is disabled.
        # Enroll an Email-Token to the user
        init_token(user=User("selfservice", self.realm1),
                   param={"serial": self.serial_email,
                          "type": "email",
                          "email": "bla@example.com",
                          "otpkey": self.otpkey})
        set_pin(self.serial_email, "pin")

        # get_tokens() has no defined order, so the tokens are told apart by serial
        toks = {token.get_serial(): token for token in get_tokens(user=User("selfservice", self.realm1))}
        self.assertEqual(len(toks), 2)
        self.assertFalse(toks[self.serial].token.active)
        self.assertTrue(toks[self.serial_email].token.active)

        # Now we create a challenge with two tokens
        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"user": "selfservice",
                                                 "pass": "pin"}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            data = res.json
            self.assertTrue(data.get("result").get("status"))
            self.assertFalse(data.get("result").get("value"))
            self.assertEqual(data.get("result").get("authentication"), "CHALLENGE")
            detail = data.get("detail")
            # Only the email token is active and creates a challenge!
            self.assertEqual("Enter the OTP from the Email", detail.get("message"))

        # Now test with triggerchallenge
        with self.app.test_request_context('/validate/triggerchallenge',
                                           method='POST',
                                           data={"user": "selfservice"},
                                           headers={"Authorization": self.at}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            data = res.json
            self.assertTrue(data.get("result").get("status"))
            # Triggerchallenge returns the numbers of tokens in the "value
            self.assertEqual(data.get("result").get("value"), 1)
            detail = data.get("detail")
            # Only the email token is active and creates a challenge!
            self.assertEqual("Enter the OTP from the Email", detail.get("messages")[0])
        remove_token(self.serial_email)

    @smtpmock.activate
    def test_03_two_challenges_from_one_email_token(self):
        set_privacyidea_config("email.concurrent_challenges", "True")
        smtpmock.setdata(response={"bla@example.com": (200, 'OK')})
        # remove tokens for user cornelius
        remove_token(user=User("cornelius", self.realm1))
        # Enroll an Email-Token to the user
        init_token(user=User("cornelius", self.realm1),
                   param={"serial": self.serial_email,
                          "type": "email",
                          "email": "bla@example.com",
                          "otpkey": self.otpkey})
        set_pin(self.serial_email, "pin")

        toks = get_tokens(user=User("cornelius", self.realm1))
        self.assertEqual(len(toks), 1)

        # Now we create the first challenge
        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"user": "cornelius",
                                                 "pass": "pin"}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            data = res.json
            self.assertTrue(data.get("result").get("status"))
            self.assertFalse(data.get("result").get("value"))
            detail = data.get("detail")
            # Only the email token is active and creates a challenge!
            self.assertEqual("Enter the OTP from the Email", detail.get("message"))
            transaction_id1 = detail.get("transaction_id")

        # Now we create the second challenge
        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"user": "cornelius",
                                                 "pass": "pin"}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            data = res.json
            self.assertTrue(data.get("result").get("status"))
            self.assertFalse(data.get("result").get("value"))
            detail = data.get("detail")
            # Only the email token is active and creates a challenge!
            self.assertEqual("Enter the OTP from the Email", detail.get("message"))
            transaction_id2 = detail.get("transaction_id")

        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"user": "cornelius",
                                                 "transaction_id": transaction_id2,
                                                 "pass": OTPs[2]}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            data = res.json
            self.assertTrue(data.get("result").get("status"))
            self.assertTrue(data.get("result").get("value"))

        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"user": "cornelius",
                                                 "transaction_id": transaction_id1,
                                                 "pass": OTPs[1]}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            data = res.json
            self.assertTrue(data.get("result").get("status"))
            self.assertTrue(data.get("result").get("value"))

        remove_token(self.serial_email)
        delete_privacyidea_config("email.concurrent_challenges")

    @smtpmock.activate
    def test_04_only_last_challenge_from_one_email_token(self):
        set_privacyidea_config("email.concurrent_challenges", "False")
        smtpmock.setdata(response={"bla@example.com": (200, 'OK')})
        # remove tokens for user cornelius
        remove_token(user=User("cornelius", self.realm1))
        # Enroll an Email-Token to the user
        init_token(user=User("cornelius", self.realm1),
                   param={"serial": self.serial_email,
                          "type": "email",
                          "email": "bla@example.com",
                          "otpkey": self.otpkey})
        set_pin(self.serial_email, "pin")

        toks = get_tokens(user=User("cornelius", self.realm1))
        self.assertEqual(len(toks), 1)

        # Now we create the first challenge
        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"user": "cornelius",
                                                 "pass": "pin"}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            data = res.json
            self.assertTrue(data.get("result").get("status"))
            self.assertFalse(data.get("result").get("value"))
            detail = data.get("detail")
            # Only the email token is active and creates a challenge!
            self.assertEqual("Enter the OTP from the Email", detail.get("message"))
            transaction_id1 = detail.get("transaction_id")

        # Now we create the second challenge
        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"user": "cornelius",
                                                 "pass": "pin"}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            data = res.json
            self.assertTrue(data.get("result").get("status"))
            self.assertFalse(data.get("result").get("value"))
            detail = data.get("detail")
            # Only the email token is active and creates a challenge!
            self.assertEqual("Enter the OTP from the Email", detail.get("message"))
            transaction_id2 = detail.get("transaction_id")

        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"user": "cornelius",
                                                 "transaction_id": transaction_id1,
                                                 "pass": OTPs[1]}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            data = res.json
            self.assertTrue(data.get("result").get("status"))
            # The first challenge will not authenticate anymore, since the OTP is not stored in the challenge data
            # and the token counter was increased
            self.assertFalse(data.get("result").get("value"))

        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"user": "cornelius",
                                                 "transaction_id": transaction_id2,
                                                 "pass": OTPs[2]}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            data = res.json
            self.assertTrue(data.get("result").get("status"))
            self.assertTrue(data.get("result").get("value"))

        remove_token(self.serial_email)
        delete_privacyidea_config("email.concurrent_challenges")

    @responses.activate
    def test_05_two_challenges_from_one_sms_token(self):
        # Configure the SMS Gateway
        setup_sms_gateway()

        ### Now do the enrollment and authentication
        set_privacyidea_config("sms.concurrent_challenges", "True")
        # remove tokens for user cornelius
        remove_token(user=User("cornelius", self.realm1))
        # Enroll an SMS-Token to the user
        init_token(user=User("cornelius", self.realm1),
                   param={"serial": self.serial_sms,
                          "type": "sms",
                          "phone": "1234567",
                          "otpkey": self.otpkey})
        set_pin(self.serial_sms, "pin")

        toks = get_tokens(user=User("cornelius", self.realm1))
        self.assertEqual(len(toks), 1)

        # Now we create the first challenge
        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"user": "cornelius",
                                                 "pass": "pin"}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            data = res.json
            self.assertTrue(data.get("result").get("status"))
            self.assertFalse(data.get("result").get("value"))
            detail = data.get("detail")
            self.assertEqual("Enter the OTP from the SMS:", detail.get("message"))
            transaction_id1 = detail.get("transaction_id")

        # Now we create the second challenge
        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"user": "cornelius",
                                                 "pass": "pin"}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            data = res.json
            self.assertTrue(data.get("result").get("status"))
            self.assertFalse(data.get("result").get("value"))
            detail = data.get("detail")
            self.assertEqual("Enter the OTP from the SMS:", detail.get("message"))
            transaction_id2 = detail.get("transaction_id")

        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"user": "cornelius",
                                                 "transaction_id": transaction_id2,
                                                 "pass": OTPs[2]}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            data = res.json
            self.assertTrue(data.get("result").get("status"))
            self.assertTrue(data.get("result").get("value"))

        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"user": "cornelius",
                                                 "transaction_id": transaction_id1,
                                                 "pass": OTPs[1]}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            data = res.json
            self.assertTrue(data.get("result").get("status"))
            self.assertTrue(data.get("result").get("value"))

        remove_token(self.serial_sms)
        delete_privacyidea_config("sms.concurrent_challenges")

    @responses.activate
    def test_06_only_last_challenges_from_one_sms_token(self):
        # Configure the SMS Gateway
        setup_sms_gateway()

        ### Now do the enrollment and authentication
        try:
            delete_privacyidea_config("sms.concurrent_challenges")
        except AttributeError:
            pass

        # remove tokens for user cornelius
        remove_token(user=User("cornelius", self.realm1))
        # Enroll an SMS-Token to the user
        init_token(user=User("cornelius", self.realm1),
                   param={"serial": self.serial_sms,
                          "type": "sms",
                          "phone": "1234567",
                          "otpkey": self.otpkey})
        set_pin(self.serial_sms, "pin")

        toks = get_tokens(user=User("cornelius", self.realm1))
        self.assertEqual(len(toks), 1)

        # Now we create the first challenge
        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"user": "cornelius",
                                                 "pass": "pin"}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            data = res.json
            self.assertTrue(data.get("result").get("status"))
            self.assertFalse(data.get("result").get("value"))
            detail = data.get("detail")
            self.assertEqual("Enter the OTP from the SMS:", detail.get("message"))
            transaction_id1 = detail.get("transaction_id")

        # Now we create the second challenge
        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"user": "cornelius",
                                                 "pass": "pin"}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            data = res.json
            self.assertTrue(data.get("result").get("status"))
            self.assertFalse(data.get("result").get("value"))
            detail = data.get("detail")
            self.assertEqual("Enter the OTP from the SMS:", detail.get("message"))
            transaction_id2 = detail.get("transaction_id")

        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"user": "cornelius",
                                                 "transaction_id": transaction_id1,
                                                 "pass": OTPs[1]}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            data = res.json
            self.assertTrue(data.get("result").get("status"))
            # First OTP fails, since the counter increased
            self.assertFalse(data.get("result").get("value"))

        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"user": "cornelius",
                                                 "transaction_id": transaction_id2,
                                                 "pass": OTPs[2]}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            data = res.json
            self.assertTrue(data.get("result").get("status"))
            # Last value succeeds
            self.assertTrue(data.get("result").get("value"))

        remove_token(self.serial_sms)

    @smtpmock.activate
    def test_06b_email_retry_after_wrong_otp_under_same_tid(self):
        """
        A wrong OTP under a valid email C/R transaction_id bumps the
        challenge's received_count but leaves the transaction alive,
        so a subsequent correct OTP on the same tid still ACCEPTs.
        """
        smtpmock.setdata(response={"bla@example.com": (200, 'OK')})
        remove_token(user=User("cornelius", self.realm1))
        init_token(user=User("cornelius", self.realm1),
                   param={"serial": self.serial_email, "type": "email",
                          "email": "bla@example.com", "otpkey": self.otpkey})
        set_pin(self.serial_email, "pin")

        with self.app.test_request_context('/validate/check', method='POST',
                                           data={"user": "cornelius", "pass": "pin"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res)
            transaction_id = res.json["detail"]["transaction_id"]

        # Wrong OTP keeps the tid alive but bumps received_count.
        with self.app.test_request_context('/validate/check', method='POST',
                                           data={"user": "cornelius",
                                                 "transaction_id": transaction_id,
                                                 "pass": "000000"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res)
            self.assertFalse(res.json["result"]["value"], res.json)

        # Backend-agnostic: get_challenges sees both DB rows and Redis-cached
        # challenges, unlike a raw Challenge.query which misses the cache.
        chal_rows = get_challenges(serial=self.serial_email, transaction_id=transaction_id)
        self.assertEqual(1, len(chal_rows), "tid must still exist after a wrong OTP")
        self.assertEqual(1, chal_rows[0].received_count)
        self.assertFalse(chal_rows[0].otp_valid)

        # Correct OTP on the SAME tid must still ACCEPT.
        with self.app.test_request_context('/validate/check', method='POST',
                                           data={"user": "cornelius",
                                                 "transaction_id": transaction_id,
                                                 "pass": OTPs[1]}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res)
            self.assertTrue(res.json["result"]["value"], res.json)

        remove_token(self.serial_email)

    @responses.activate
    def test_07_disabled_sms_token_will_not_trigger_challenge(self):
        # Configure the SMS Gateway
        setup_sms_gateway()

        # remove tokens for user cornelius
        remove_token(user=User("cornelius", self.realm1))
        # Enroll an SMS-Token to the user
        init_token(user=User("cornelius", self.realm1),
                   param={"serial": self.serial_sms,
                          "type": "sms",
                          "phone": "1234567",
                          "otpkey": self.otpkey})
        set_pin(self.serial_sms, "pin")
        # disable the token
        enable_token(self.serial_sms, False)

        toks = get_tokens(user=User("cornelius", self.realm1))
        self.assertEqual(len(toks), 1)

        # Now we try to create a challenge
        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"user": "cornelius",
                                                 "pass": "pin"}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            data = res.json
            self.assertTrue(data.get("result").get("status"))
            self.assertFalse(data.get("result").get("value"))
            detail = data.get("detail")
            self.assertEqual("Token is disabled", detail.get("message"))

        remove_token(self.serial_sms)

    def test_08_challenge_text(self):
        # We create two HOTP tokens for the user as challenge response and run a
        # challenge response request with both tokens.
        set_policy(name="pol_header",
                   scope=SCOPE.AUTH,
                   action="{0!s}=These are your options:<ul>".format(PolicyAction.CHALLENGETEXT_HEADER))
        # Set a policy for the footer
        set_policy(name="pol_footer",
                   scope=SCOPE.AUTH,
                   action="{0!s}=</ul>.<b>Authenticate Now!</b>".format(PolicyAction.CHALLENGETEXT_FOOTER))
        # make HOTP a challenge response token
        set_policy(name="pol_hotp",
                   scope=SCOPE.AUTH,
                   action="{0!s}=hotp".format(PolicyAction.CHALLENGERESPONSE))

        init_token({"serial": "tok1",
                    "otpkey": self.otpkey,
                    "pin": "pin"}, user=User("cornelius", self.realm1))
        init_token({"serial": "tok2",
                    "otpkey": self.otpkey,
                    "pin": "pin"}, user=User("cornelius", self.realm1))

        # Now we try to create a challenge
        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"user": "cornelius",
                                                 "pass": "pin"}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            data = res.json
            self.assertTrue(data.get("result").get("status"))
            self.assertFalse(data.get("result").get("value"))
            detail = data.get("detail")
            self.assertEqual(detail.get("message"),
                             'These are your options:<ul><li>please enter otp: </li>\n</ul>.<b>Authenticate Now!</b>')

        remove_token("tok1")
        remove_token("tok2")
        delete_policy("pol_header")
        delete_policy("pol_footer")
        delete_policy("pol_hotp")

    def test_09_challenge_response_inc_failcounter(self):
        # make HOTP a challenge response token
        set_policy(name="pol_hotp",
                   scope=SCOPE.AUTH,
                   action="{0!s}=hotp".format(PolicyAction.CHALLENGERESPONSE))
        init_token({"serial": "tok1",
                    "otpkey": self.otpkey,
                    "pin": "pin"}, user=User("cornelius", self.realm1))

        # On token fails to challenge response
        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"user": "cornelius",
                                                 "pass": "pin"}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            data = res.json
            self.assertTrue(data.get("result").get("status"))
            self.assertFalse(data.get("result").get("value"))
            detail = data.get("detail")
            transaction_id = detail.get("transaction_id")

        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"user": "cornelius",
                                                 "pass": "wrongOTP",
                                                 "transaction_id": transaction_id}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            data = res.json
            self.assertTrue(data.get("result").get("status"))
            self.assertFalse(data.get("result").get("value"))
            detail = data.get("detail")
            self.assertEqual("tok1", detail.get("serial"))
            self.assertEqual("hotp", detail.get("type"))
            self.assertEqual("Response did not match the challenge.", detail.get("message"))

        init_token({"serial": "tok2",
                    "otpkey": self.otpkey,
                    "pin": "pin"}, user=User("cornelius", self.realm1))

        # Now, two tokens will not match
        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"user": "cornelius",
                                                 "pass": "pin"}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            data = res.json
            self.assertTrue(data.get("result").get("status"))
            self.assertFalse(data.get("result").get("value"))
            detail = data.get("detail")
            transaction_id = detail.get("transaction_id")

        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"user": "cornelius",
                                                 "pass": "wrongOTP",
                                                 "transaction_id": transaction_id}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            data = res.json
            self.assertTrue(data.get("result").get("status"))
            self.assertFalse(data.get("result").get("value"))
            detail = data.get("detail")
            self.assertTrue("serial" not in detail)
            self.assertEqual("Response did not match for 2 tokens.", detail.get("message"))

        # Now check the fail counters of the tokens
        self.assertEqual(2, get_one_token(serial="tok1").token.failcount)
        self.assertEqual(1, get_one_token(serial="tok2").token.failcount)

        remove_token("tok1")
        remove_token("tok2")
        delete_policy("pol_hotp")

    def test_10_unique_transaction_id(self):
        # Tokens should create a unique transaction id
        # The TiQR token changes the transaction id.

        # Assign token to user:
        r = init_token({"serial": "tok1", "type": "hotp", "otpkey": self.otpkey},
                       user=User("cornelius", self.realm1))
        self.assertTrue(r)
        r = init_token({"serial": "tok2", "type": "tiqr", "otpkey": self.otpkey},
                       user=User("cornelius", self.realm1))
        self.assertTrue(r)

        set_policy("chalresp", scope=SCOPE.ADMIN, action=PolicyAction.TRIGGERCHALLENGE)

        with self.app.test_request_context('/validate/triggerchallenge',
                                           method='POST',
                                           data={"user": "cornelius"},
                                           headers={"authorization": self.at}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            data = res.json
            self.assertTrue(data.get("result").get("status"))
            self.assertEqual(data.get("result").get("value"), 2)
            # The two challenges should be the same
            multichallenge = data.get("detail").get("multi_challenge")
            transaction_id = data.get("detail").get("transaction_id")
            self.assertEqual(multichallenge[0].get("transaction_id"), transaction_id)
            self.assertEqual(multichallenge[1].get("transaction_id"), transaction_id)

        delete_policy("chalresp")
        remove_token("tok1")
        remove_token("tok2")

    def test_10b_hotp_expired_transaction_id(self):
        """
        Answering a HOTP C/R challenge after its expiration timestamp
        has passed is rejected: Challenge.is_valid() returns False so
        the correct OTP under the (now expired) transaction_id never
        reaches check_otp.
        """
        set_policy(name="pol_hotp_exp", scope=SCOPE.AUTH,
                   action=f"{PolicyAction.CHALLENGERESPONSE}=hotp")
        init_token({"serial": "hotpexp", "type": "hotp",
                    "otpkey": self.otpkey, "pin": "pin"},
                   user=User("cornelius", self.realm1))

        with self.app.test_request_context('/validate/check', method='POST',
                                           data={"user": "cornelius", "pass": "pin"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res)
            self.assertEqual("CHALLENGE", res.json["result"]["authentication"])
            transaction_id = res.json["detail"]["transaction_id"]

        # Expire the challenge: set expiration into the past (backend-agnostic;
        # a raw Challenge.query update would miss the Redis-cached challenge).
        force_expire_challenges(transaction_id)

        with self.app.test_request_context('/validate/check', method='POST',
                                           data={"user": "cornelius",
                                                 "pass": self.valid_otp_values[0],
                                                 "transaction_id": transaction_id}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res)
            self.assertFalse(res.json["result"]["value"], res.json)
            self.assertEqual("REJECT", res.json["result"]["authentication"], res.json)

        remove_token("hotpexp")
        delete_policy("pol_hotp_exp")

    def test_10c_hotp_transaction_id_consumed_on_success(self):
        """
        A HOTP C/R transaction_id is single-use: a successful answer
        deletes the Challenge row, and replaying the same tid with the
        next valid OTP must REJECT.
        """
        set_policy(name="pol_hotp_replay", scope=SCOPE.AUTH,
                   action=f"{PolicyAction.CHALLENGERESPONSE}=hotp")
        init_token({"serial": "hotpreplay", "type": "hotp",
                    "otpkey": self.otpkey, "pin": "pin"},
                   user=User("cornelius", self.realm1))

        with self.app.test_request_context('/validate/check', method='POST',
                                           data={"user": "cornelius", "pass": "pin"}):
            res = self.app.full_dispatch_request()
            self.assertEqual("CHALLENGE", res.json["result"]["authentication"])
            transaction_id = res.json["detail"]["transaction_id"]

        with self.app.test_request_context('/validate/check', method='POST',
                                           data={"user": "cornelius",
                                                 "pass": self.valid_otp_values[0],
                                                 "transaction_id": transaction_id}):
            res = self.app.full_dispatch_request()
            self.assertEqual("ACCEPT", res.json["result"]["authentication"])

        # The challenge row must be gone after success.
        remaining = Challenge.query.filter_by(serial="hotpreplay",
                                              transaction_id=transaction_id).count()
        self.assertEqual(0, remaining)

        # Replay the same tid with the next valid OTP — must REJECT, since the
        # transaction is consumed.
        with self.app.test_request_context('/validate/check', method='POST',
                                           data={"user": "cornelius",
                                                 "pass": self.valid_otp_values[1],
                                                 "transaction_id": transaction_id}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res)
            self.assertFalse(res.json["result"]["value"], res.json)
            self.assertEqual("REJECT", res.json["result"]["authentication"], res.json)

        remove_token("hotpreplay")
        delete_policy("pol_hotp_replay")

    @radiusmock.activate
    def test_11_validate_radiustoken(self):
        # A RADIUS token with RADIUS challenge response
        # remove all tokens of user Cornelius
        user_obj = User("cornelius", self.realm1)
        remove_token(user=user_obj)

        # We need the Challenge-Response policy
        set_policy(name="radius_chal_resp", scope=SCOPE.AUTH, action=f"{PolicyAction.CHALLENGERESPONSE}=radius")

        r = add_radius(identifier="myserver", server="1.2.3.4",
                       secret="testing123", dictionary=DICT_FILE)
        self.assertTrue(r > 0)
        init_token({"type": "radius",
                    "serial": "rad1",
                    "radius.identifier": "myserver",
                    "radius.local_checkpin": False,
                    "radius.user": "nönäscii"},
                   user=user_obj)
        radiusmock.setdata(timeout=False, response=radiusmock.AccessChallenge)
        with self.app.test_request_context('/validate/check',
                                           method="POST",
                                           data={"user": "cornelius",
                                                 "pass": "radiuspassword"}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            data = res.json
            self.assertTrue(data.get("result").get("status"))
            self.assertFalse(data.get("result").get("value"))
            self.assertEqual(AUTH_RESPONSE.CHALLENGE, data.get("result").get("authentication"))
            transaction_id = data.get("detail").get("transaction_id")
            self.assertIsNotNone(transaction_id)

        # Now we send the response to this request but the wrong response!
        radiusmock.setdata(timeout=False, response=radiusmock.AccessReject)
        with self.app.test_request_context('/validate/check',
                                           method="POST",
                                           data={"user": "cornelius",
                                                 "pass": "wrongPW",
                                                 "transaction_id": transaction_id}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            data = res.json
            self.assertTrue(data.get("result").get("status"))
            self.assertFalse(data.get("result").get("value"))
            self.assertEqual(AUTH_RESPONSE.REJECT, data.get("result").get("authentication"))
            # No transaction_id
            self.assertNotIn("transaction_id", data.get("detail"))

        # Finally we succeed
        radiusmock.setdata(timeout=False, response=radiusmock.AccessAccept)
        with self.app.test_request_context('/validate/check',
                                           method="POST",
                                           data={"user": "cornelius",
                                                 "pass": "correctPW",
                                                 "transaction_id": transaction_id}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            data = res.json
            self.assertTrue(data.get("result").get("status"))
            self.assertTrue(data.get("result").get("value"))
            self.assertEqual(AUTH_RESPONSE.ACCEPT, data.get("result").get("authentication"))
            # No transaction_id
            self.assertNotIn("transaction_id", data.get("detail"))

        # A second request tries to use the same transaction_id, but the RADIUS server
        # responds with a Reject
        radiusmock.setdata(timeout=False, response=radiusmock.AccessReject)
        with self.app.test_request_context('/validate/check',
                                           method="POST",
                                           data={"user": "cornelius",
                                                 "pass": "correctPW",
                                                 "transaction_id": transaction_id}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            data = res.json
            self.assertTrue(data.get("result").get("status"))
            self.assertFalse(data.get("result").get("value"))
            self.assertEqual(AUTH_RESPONSE.REJECT, data.get("result").get("authentication"))

        # And finally a single shot authentication, no chal resp, no transaction_id
        radiusmock.setdata(timeout=False, response=radiusmock.AccessAccept)
        with self.app.test_request_context('/validate/check',
                                           method="POST",
                                           data={"user": "cornelius",
                                                 "pass": "correctPW"}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            data = res.json
            self.assertTrue(data.get("result").get("status"))
            self.assertTrue(data.get("result").get("value"))
            self.assertEqual(AUTH_RESPONSE.ACCEPT, data.get("result").get("authentication"))
        remove_token("rad1")
        delete_policy("radius_chal_resp")

    @radiusmock.activate
    def test_11b_radius_timeout_returns_reject(self):
        """
        A timeout from the upstream RADIUS server during a RADIUS-token
        C/R request is mapped to AccessReject: the user sees a normal
        REJECT with no transaction_id.
        """
        user_obj = User("cornelius", self.realm1)
        remove_token(user=user_obj)

        set_policy(name="radius_chal_resp_to", scope=SCOPE.AUTH,
                   action=f"{PolicyAction.CHALLENGERESPONSE}=radius")
        r = add_radius(identifier="myserver_to", server="1.2.3.4",
                       secret="testing123", dictionary=DICT_FILE)
        self.assertTrue(r > 0)
        init_token({"type": "radius", "serial": "rad_to",
                    "radius.identifier": "myserver_to",
                    "radius.local_checkpin": False,
                    "radius.user": "cornelius"},
                   user=user_obj)

        radiusmock.setdata(timeout=True, response=radiusmock.AccessChallenge)
        with self.app.test_request_context('/validate/check', method='POST',
                                           data={"user": "cornelius",
                                                 "pass": "anything"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res)
            self.assertFalse(res.json["result"]["value"], res.json)
            self.assertEqual(AUTH_RESPONSE.REJECT, res.json["result"]["authentication"], res.json)
            self.assertNotIn("transaction_id", res.json.get("detail", {}) or {}, res.json)

        remove_token("rad_to")
        delete_policy("radius_chal_resp_to")

    def test_12_polltransaction(self):
        # Assign token to user:
        r = init_token({"serial": "tok1", "type": "hotp", "otpkey": self.otpkey},
                       user=User("cornelius", self.realm1))
        self.assertTrue(r)
        r = init_token({"serial": "tok2", "type": "tiqr", "otpkey": self.otpkey},
                       user=User("cornelius", self.realm1))
        self.assertTrue(r)

        with self.app.test_request_context('/validate/triggerchallenge',
                                           method='POST',
                                           data={"user": "cornelius"},
                                           headers={"authorization": self.at}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            data = res.json
            self.assertTrue(data.get("result").get("status"))
            self.assertEqual(data.get("result").get("value"), 2)
            # The two challenges should be the same
            multichallenge = data.get("detail").get("multi_challenge")
            transaction_id = data.get("detail").get("transaction_id")
            self.assertEqual(transaction_id, multichallenge[0].get("transaction_id"))
            self.assertEqual(transaction_id, multichallenge[1].get("transaction_id"))

        # Check that serials are written to the audit log
        entry = self.find_most_recent_audit_entry(action="*/validate/triggerchallenge*")
        self.assertIn("tok1", entry["serial"])
        self.assertIn("tok2", entry["serial"])

        # add a really old expired challenge for tok1
        old_transaction_id = "1111111111"
        old_challenge = Challenge(serial="tok1", transaction_id=old_transaction_id, challenge="")
        old_challenge_timestamp = datetime.datetime.now() - datetime.timedelta(days=3)
        old_challenge.timestamp = old_challenge_timestamp
        old_challenge.expiration = old_challenge_timestamp + datetime.timedelta(minutes=120)
        old_challenge.save()

        # Check behavior of the polltransaction endpoint
        # POST is not allowed
        with self.app.test_request_context("/validate/polltransaction", method="POST"):
            res = self.app.full_dispatch_request()
            self.assertEqual(405, res.status_code)

        # transaction_id is required
        with self.app.test_request_context("/validate/polltransaction", method="GET"):
            res = self.app.full_dispatch_request()
            self.assertEqual(400, res.status_code)
            self.assertFalse(res.json["result"]["status"])
            self.assertIn("Missing parameter: transaction_id", res.json["result"]["error"]["message"])

        # wildcards do not work
        with self.app.test_request_context("/validate/polltransaction", method="GET",
                                           query_string={"transaction_id": "*"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code)
            self.assertTrue(res.json["result"]["status"])
            self.assertFalse(res.json["result"]["value"])

        # a non-existent transaction_id just returns false
        with self.app.test_request_context("/validate/polltransaction", method="GET",
                                           query_string={"transaction_id": "123456"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code)
            self.assertTrue(res.json["result"]["status"])
            self.assertFalse(res.json["result"]["value"])

        # check audit log
        entry = self.find_most_recent_audit_entry(action="*/validate/polltransaction*")
        self.assertEqual("transaction_id: 123456", entry["action_detail"])
        self.assertEqual("status: pending", entry["info"])
        self.assert_empty_string(entry["serial"])
        # Instead of None the "user" entry is now (v3.11.3) an empty string
        self.assert_empty_string(entry["user"])

        # polling the transaction returns false, because no challenge has been answered
        with self.app.test_request_context("/validate/polltransaction", method="GET",
                                           query_string={"transaction_id": transaction_id}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code)
            self.assertTrue(res.json["result"]["status"])
            self.assertFalse(res.json["result"]["value"])

        # but audit log contains both serials and the user
        entry = self.find_most_recent_audit_entry(action="*/validate/polltransaction*")
        self.assertEqual(f"transaction_id: {transaction_id}", entry["action_detail"])
        self.assertEqual("status: pending", entry["info"])
        self.assertIn("tok1", entry["serial"])
        self.assertIn("tok2", entry["serial"])
        self.assertFalse(entry["success"])
        self.assertEqual("cornelius", entry["user"])
        self.assertEqual("resolver1", entry["resolver"])
        self.assertEqual(self.realm1, entry["realm"])

        # polling the expired transaction returns false
        with self.app.test_request_context("/validate/polltransaction", method="GET",
                                           query_string={"transaction_id": old_transaction_id}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code)
            self.assertTrue(res.json["result"]["status"])
            self.assertFalse(res.json["result"]["value"])

        # and the audit log contains no serials and the user
        entry = self.find_most_recent_audit_entry(action="*/validate/polltransaction*")
        self.assertEqual(f"transaction_id: {old_transaction_id}", entry["action_detail"])
        self.assertEqual("status: pending", entry["info"])
        self.assert_empty_string(entry["serial"])
        self.assertFalse(entry["success"])

        # Mark one challenge as answered (backend-agnostic: set_otp_status +
        # save reach both the DB and the Redis cache)
        answered_challenge = get_challenges(serial="tok1", transaction_id=transaction_id)[0]
        answered_challenge.set_otp_status(True)
        answered_challenge.save()

        # polling the transaction returns true, because the challenge has been answered
        with self.app.test_request_context("/validate/polltransaction", method="GET",
                                           query_string={"transaction_id": transaction_id}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code)
            self.assertTrue(res.json["result"]["status"])
            self.assertTrue(res.json["result"]["value"])

        entry = self.find_most_recent_audit_entry(action="*/validate/polltransaction*")
        self.assertEqual(f"transaction_id: {transaction_id}", entry["action_detail"])
        self.assertEqual("status: accept", entry["info"])
        # tok2 is not written to the audit log
        self.assertEqual("tok1", entry["serial"])
        self.assertTrue(entry["success"])
        self.assertEqual("cornelius", entry["user"])
        self.assertEqual("resolver1", entry["resolver"])
        self.assertEqual(self.realm1, entry["realm"])

        # polling the transaction again gives the same result, even with the more REST-y endpoint
        with self.app.test_request_context(f"/validate/polltransaction/{transaction_id}",
                                           method="GET"):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code)
            self.assertTrue(res.json["result"]["status"])
            self.assertTrue(res.json["result"]["value"])

        remove_token("tok1")
        remove_token("tok2")

        # polling the transaction now gives false
        with self.app.test_request_context(f"/validate/polltransaction/{transaction_id}",
                                           method="GET",
                                           query_string={"transaction_id": transaction_id}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code)
            self.assertTrue(res.json["result"]["status"])
            self.assertFalse(res.json["result"]["value"])

    def test_12b_polltransaction_declined(self):
        """
        polltransaction returns detail.challenge_status="declined" when
        no answered challenge exists for the transaction but at least
        one matching challenge has session=ChallengeSession.DECLINED.
        The audit row records status: declined and success=False.
        """
        init_token({"serial": "tokdecl", "type": "hotp", "otpkey": self.otpkey},
                   user=User("cornelius", self.realm1))

        declined_transaction_id = "9876543210"
        chal = Challenge(serial="tokdecl",
                         transaction_id=declined_transaction_id,
                         challenge="",
                         session=ChallengeSession.DECLINED)
        chal.save()

        try:
            with self.app.test_request_context("/validate/polltransaction", method="GET",
                                               query_string={"transaction_id": declined_transaction_id}):
                res = self.app.full_dispatch_request()
                self.assertEqual(200, res.status_code)
                self.assertTrue(res.json["result"]["status"])
                self.assertFalse(res.json["result"]["value"])
                self.assertEqual("declined", res.json["detail"]["challenge_status"], res.json)

            entry = self.find_most_recent_audit_entry(action="*/validate/polltransaction*")
            self.assertEqual(f"transaction_id: {declined_transaction_id}", entry["action_detail"])
            self.assertEqual("status: declined", entry["info"])
            self.assertEqual("tokdecl", entry["serial"])
            self.assertFalse(entry["success"])
            self.assertEqual("cornelius", entry["user"])
        finally:
            remove_token("tokdecl")

    def test_13_chal_resp_indexed_secret(self):
        my_secret = "HelloMyFriend"
        init_token({"otpkey": my_secret,
                    "pin": "test",
                    "serial": "PIIX01",
                    "type": "indexedsecret"},
                   user=User("cornelius", self.realm1))
        # Trigger a challenge
        with self.app.test_request_context("/validate/check",
                                           method="POST",
                                           data={"user": "cornelius",
                                                 "pass": "test"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(res.status_code, 200)
            response = res.json
            self.assertTrue(response.get("result").get("status"))
            self.assertFalse(response.get("result").get("value"))
            transaction_id = response.get("detail").get("transaction_id")
            random_positions = response.get("detail").get("attributes").get("random_positions")
            password_list = [my_secret[x - 1] for x in random_positions]
            password = "".join(password_list)

        with self.app.test_request_context("/validate/check",
                                           method="POST",
                                           data={"user": "cornelius",
                                                 "transaction_id": transaction_id,
                                                 "pass": password}):
            res = self.app.full_dispatch_request()
            self.assertEqual(res.status_code, 200)
            response = res.json
            # successful authentication
            self.assertTrue(response.get("result").get("value"))

        # ennroll an empty indexedsecret token and check the raised exception
        remove_token("PIIX01")
        # Clear session before adding new entries to avoid conflicts due to re-adding user cache entry which gets the
        # same primary key ID as the deleted one.
        db.session.expunge_all()
        init_token({"otpkey": "",
                    "pin": "test",
                    "serial": "PIIX01",
                    "type": "indexedsecret"},
                   user=User("cornelius", self.realm1))
        with self.app.test_request_context("/validate/check",
                                           method="POST",
                                           data={"user": "cornelius",
                                                 "pass": "test"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(res.status_code, 400)
            response = res.json
            result = response.get("result")
            self.assertFalse(result.get("status"))
            self.assertEqual('ERR401: The indexedsecret token has an empty secret '
                             'and can not be used for authentication.',
                             result.get("error").get("message"))
        remove_token("PIIX01")

    def test_14_indexed_secret_multichallenge(self):
        index_secret = "abcdefghijklmn"
        serial = "indx001"
        tok = init_token({"type": "indexedsecret", "otpkey": index_secret, "pin": "index", "serial": serial},
                         user=User("cornelius", self.realm1))
        tok.write_tokeninfo("multichallenge", 1)

        with self.app.test_request_context('/validate/check', method='POST',
                                           data={"user": "cornelius", "pass": "index"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(res.status_code, 200)
            result = res.json['result']
            self.assertFalse(result.get("value"))
            detail = res.json.get("detail")
            transaction_id = detail.get("transaction_id")
            position = detail.get("attributes").get("random_positions")[0]

        # First response
        with self.app.test_request_context('/validate/check', method='POST',
                                           data={"user": "cornelius", "pass": index_secret[position - 1],
                                                 "transaction_id": transaction_id}):
            res = self.app.full_dispatch_request()
            self.assertEqual(res.status_code, 200)
            result = res.json['result']
            self.assertFalse(result.get("value"))
            detail = res.json.get("detail")
            transaction_id = detail.get("transaction_id")
            position = detail.get("attributes").get("random_positions")[0]

        # Second response
        with self.app.test_request_context('/validate/check', method='POST',
                                           data={"user": "cornelius", "pass": index_secret[position - 1],
                                                 "transaction_id": transaction_id}):
            res = self.app.full_dispatch_request()
            self.assertEqual(res.status_code, 200)
            result = res.json['result']
            # Successful authentication!
            self.assertTrue(result.get("value"))

        remove_token(serial)

    def test_14b_indexedsecret_wrong_intermediate_then_retry(self):
        """
        A wrong character at any indexed-secret multichallenge step
        rejects with "Response did not match the challenge.", increments
        the token failcounter, but keeps the transaction_id alive — the
        user can resubmit the correct character on the same tid and the
        multichallenge proceeds to the next step (and eventually ACCEPTs).
        """
        index_secret = "abcdefghijklmn"
        serial = "indx_retry"
        tok = init_token({"type": "indexedsecret", "otpkey": index_secret,
                          "pin": "index", "serial": serial},
                         user=User("cornelius", self.realm1))
        tok.write_tokeninfo("multichallenge", 1)

        with self.app.test_request_context('/validate/check', method='POST',
                                           data={"user": "cornelius", "pass": "index"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code)
            detail = res.json["detail"]
            transaction_id = detail["transaction_id"]
            position = detail["attributes"]["random_positions"][0]

        # Wrong character: REJECT, failcount += 1, challenge row still alive.
        wrong_char = "Z" if index_secret[position - 1] != "Z" else "Y"
        with self.app.test_request_context('/validate/check', method='POST',
                                           data={"user": "cornelius", "pass": wrong_char,
                                                 "transaction_id": transaction_id}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res.json)
            self.assertFalse(res.json["result"].get("value"), res.json)
            self.assertEqual("Response did not match the challenge.",
                             res.json["detail"].get("message"), res.json)

        self.assertEqual(1, get_one_token(serial=serial).token.failcount)
        self.assertEqual(1,
                         len(get_challenges(serial=serial, transaction_id=transaction_id)),
                         "tid must still exist after a wrong intermediate answer")

        # Correct character on the SAME tid: progresses to the next step.
        with self.app.test_request_context('/validate/check', method='POST',
                                           data={"user": "cornelius",
                                                 "pass": index_secret[position - 1],
                                                 "transaction_id": transaction_id}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code)
            self.assertFalse(res.json["result"].get("value"))
            detail = res.json["detail"]
            transaction_id = detail["transaction_id"]
            position = detail["attributes"]["random_positions"][0]

        # Final correct character → ACCEPT.
        with self.app.test_request_context('/validate/check', method='POST',
                                           data={"user": "cornelius",
                                                 "pass": index_secret[position - 1],
                                                 "transaction_id": transaction_id}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code)
            self.assertTrue(res.json["result"].get("value"), res.json)

        remove_token(serial)

    def test_15_questionnaire_multichallenge(self):
        questionnaire = {"Question1": "Answer1",
                         "Question2": "Answer2",
                         "Question3": "Answer3",
                         "Q4": "A4",
                         "Q5": "A5"}
        serial = "quest001"
        found_questions = []
        init_token({"type": "question", "questions": questionnaire,
                    "pin": "quest", "serial": serial},
                   user=User("cornelius", self.realm1))

        # We want two questions during authentication
        set_policy(name="questpol", scope=SCOPE.AUTH, action="question_number=6")

        with self.app.test_request_context('/validate/check', method='POST',
                                           data={"user": "cornelius", "pass": "quest"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(res.status_code, 200)
            result = res.json['result']
            self.assertFalse(result.get("value"))
            detail = res.json.get("detail")
            transaction_id = detail.get("transaction_id")
            question = detail.get("message")
            found_questions.append(question)

        # Run 5 responses that require more
        for i in range(0, 5):
            with self.app.test_request_context('/validate/check', method='POST',
                                               data={"user": "cornelius", "pass": questionnaire.get(question),
                                                     "transaction_id": transaction_id}):
                res = self.app.full_dispatch_request()
                self.assertEqual(res.status_code, 200)
                result = res.json['result']
                self.assertFalse(result.get("value"))
                detail = res.json.get("detail")
                transaction_id = detail.get("transaction_id")
                question = detail.get("message")
                found_questions.append(question)

        self.assertEqual(len(set(found_questions)), 5)

        # Now we run the last response. It can be any of the 5 original questions again.

        # Sixth and last response will be successful
        with self.app.test_request_context('/validate/check', method='POST',
                                           data={"user": "cornelius", "pass": questionnaire.get(question),
                                                 "transaction_id": transaction_id}):
            res = self.app.full_dispatch_request()
            self.assertEqual(res.status_code, 200)
            result = res.json['result']
            # Successful authentication!
            self.assertTrue(result.get("value"))

        # But we still have 5 distinct questions
        self.assertEqual(len(set(found_questions)), 5)
        remove_token(serial)
        delete_policy("questpol")

    def test_15b_questionnaire_wrong_intermediate_then_retry(self):
        """
        A wrong answer at any questionnaire multichallenge step rejects
        with "Response did not match the challenge.", increments the
        token failcounter, but keeps the transaction_id alive — the
        user can resubmit the correct answer on the same tid and the
        multichallenge proceeds (and eventually ACCEPTs).
        """
        questionnaire = {"Question1": "Answer1",
                         "Question2": "Answer2",
                         "Question3": "Answer3",
                         "Q4": "A4",
                         "Q5": "A5"}
        serial = "quest_retry"
        init_token({"type": "question", "questions": questionnaire,
                    "pin": "quest", "serial": serial},
                   user=User("cornelius", self.realm1))
        # Ask two questions to keep the test short.
        set_policy(name="questpol_retry", scope=SCOPE.AUTH,
                   action="question_number=2")

        with self.app.test_request_context('/validate/check', method='POST',
                                           data={"user": "cornelius", "pass": "quest"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code)
            detail = res.json["detail"]
            transaction_id = detail["transaction_id"]
            question = detail["message"]

        # Wrong answer: REJECT, failcount += 1, challenge row still alive.
        with self.app.test_request_context('/validate/check', method='POST',
                                           data={"user": "cornelius",
                                                 "pass": "definitely-wrong",
                                                 "transaction_id": transaction_id}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res.json)
            self.assertFalse(res.json["result"].get("value"), res.json)
            self.assertEqual("Response did not match the challenge.",
                             res.json["detail"].get("message"), res.json)

        self.assertEqual(1, get_one_token(serial=serial).token.failcount)
        self.assertEqual(1,
                         len(get_challenges(serial=serial, transaction_id=transaction_id)),
                         "tid must still exist after a wrong intermediate answer")

        # Correct answer on the SAME tid: progresses to the next question.
        with self.app.test_request_context('/validate/check', method='POST',
                                           data={"user": "cornelius",
                                                 "pass": questionnaire[question],
                                                 "transaction_id": transaction_id}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code)
            self.assertFalse(res.json["result"].get("value"))
            detail = res.json["detail"]
            transaction_id = detail["transaction_id"]
            question = detail["message"]

        # Final correct answer → ACCEPT.
        with self.app.test_request_context('/validate/check', method='POST',
                                           data={"user": "cornelius",
                                                 "pass": questionnaire[question],
                                                 "transaction_id": transaction_id}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code)
            self.assertTrue(res.json["result"].get("value"), res.json)

        remove_token(serial)
        delete_policy("questpol_retry")

    def test_16_4eyes_multichallenge_with_pin(self):
        # We require 1 token in realm1 and 2 tokens in realm2
        required_tokens = {"realm1": {"selected": True,
                                      "count": 1},
                           "realm3": {"selected": True,
                                      "count": 2}}
        serial = "4eyes001"
        # We want more than one realm
        self.setUp_user_realm3()
        tok = init_token({"type": "4eyes", "4eyes": required_tokens, "pin": "pin", "serial": serial},
                         user=User("root", self.realm3))
        self.assertTrue(tok.get_tokeninfo("4eyes"), "realm1:1,realm3:2")

        # Now we enroll some tokens for the 3 admins.
        # user: cornelius@realm1
        tok = init_token({"type": "hotp", "otpkey": self.otpkey, "pin": "adminpin1", "serial": "admintok1"},
                         user=User("cornelius", self.realm1))
        self.assertTrue(tok.get_tokeninfo("tokenkind"), "software")
        # user: cornelius@realm3
        tok = init_token({"type": "hotp", "otpkey": self.otpkey, "pin": "adminpin2", "serial": "admintok2"},
                         user=User("cornelius", self.realm3))
        self.assertTrue(tok.get_tokeninfo("tokenkind"), "software")
        # user: privacyidea@realm3
        tok = init_token({"type": "hotp", "otpkey": self.otpkey, "pin": "adminpin3", "serial": "admintok3"},
                         user=User("privacyidea", self.realm3))
        self.assertTrue(tok.get_tokeninfo("tokenkind"), "software")

        # Start the authentication with the PIN of the 4eyes token
        with self.app.test_request_context('/validate/check', method='POST',
                                           data={"user": "root", "realm": self.realm3, "pass": "pin"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(res.status_code, 200)
            result = res.json['result']
            detail = res.json.get("detail")
            self.assertFalse(result.get("value"))
            transaction_id = detail.get("transaction_id")
            self.assertTrue(transaction_id)

        # Authenticate with the first admin token
        with self.app.test_request_context('/validate/check', method='POST',
                                           data={"user": "root@realm3",
                                                 "pass": "adminpin1" + self.valid_otp_values[1],
                                                 "transaction_id": transaction_id}):
            res = self.app.full_dispatch_request()
            self.assertEqual(res.status_code, 200)
            result = res.json['result']
            self.assertFalse(result.get("value"))
            detail = res.json.get("detail")
            transaction_id = detail.get("transaction_id")
            self.assertEqual("Please authenticate with another token from either realm: realm3.",
                             detail.get("message"))

        # Authenticate with the second admin token
        with self.app.test_request_context('/validate/check', method='POST',
                                           data={"user": "root@realm3",
                                                 "pass": "adminpin2" + self.valid_otp_values[1],
                                                 "transaction_id": transaction_id}):
            res = self.app.full_dispatch_request()
            self.assertEqual(res.status_code, 200)
            result = res.json['result']
            self.assertFalse(result.get("value"))
            detail = res.json.get("detail")
            transaction_id = detail.get("transaction_id")
            self.assertEqual("Please authenticate with another token from either realm: realm3.",
                             detail.get("message"))

        # If we would use the 2nd token *again*, then the authentication fails
        with self.app.test_request_context('/validate/check', method='POST',
                                           data={"user": "root@realm3",
                                                 "pass": "adminpin2" + self.valid_otp_values[2],
                                                 "transaction_id": transaction_id}):
            res = self.app.full_dispatch_request()
            self.assertEqual(res.status_code, 200)
            result = res.json['result']
            self.assertFalse(result.get("value"))
            detail = res.json.get("detail")
            self.assertNotIn("transaction_id", detail)
            self.assertEqual("Response did not match the challenge.", detail.get("message"))

        # Authenticate with the third admin token
        with self.app.test_request_context('/validate/check', method='POST',
                                           data={"user": "root@realm3",
                                                 "pass": "adminpin3" + self.valid_otp_values[1],
                                                 "transaction_id": transaction_id}):
            res = self.app.full_dispatch_request()
            self.assertEqual(res.status_code, 200)
            result = res.json['result']
            self.assertTrue(result.get("value"))
            detail = res.json.get("detail")

        remove_token(serial)
        remove_token("admintok1")
        remove_token("admintok2")
        remove_token("admintok3")

    def test_17_4eyes_multichallenge(self):
        # We require 1 token in realm1 and 2 tokens in realm2
        required_tokens = {"realm1": {"selected": True,
                                      "count": 1},
                           "realm3": {"selected": True,
                                      "count": 2}}
        serial = "4eyes001"
        # We want more than one realm
        self.setUp_user_realm3()
        # Init 4eyes token without PIN
        tok = init_token({"type": "4eyes", "4eyes": required_tokens, "serial": serial},
                         user=User("root", self.realm3))
        self.assertTrue(tok.get_tokeninfo("4eyes"), "realm1:1,realm3:2")

        # Now we enroll some tokens for the 3 admins.
        # user: cornelius@realm1
        tok = init_token({"type": "hotp", "otpkey": self.otpkey, "pin": "adminpin1", "serial": "admintok1"},
                         user=User("cornelius", self.realm1))
        self.assertTrue(tok.get_tokeninfo("tokenkind"), "software")
        # user: cornelius@realm3
        tok = init_token({"type": "hotp", "otpkey": self.otpkey, "pin": "adminpin2", "serial": "admintok2"},
                         user=User("cornelius", self.realm3))
        self.assertTrue(tok.get_tokeninfo("tokenkind"), "software")
        # user: privacyidea@realm3
        tok = init_token({"type": "hotp", "otpkey": self.otpkey, "pin": "adminpin3", "serial": "admintok3"},
                         user=User("privacyidea", self.realm3))
        self.assertTrue(tok.get_tokeninfo("tokenkind"), "software")

        # Start the authentication with one of the tokens!
        with self.app.test_request_context('/validate/check', method='POST',
                                           data={"user": "root@realm3",
                                                 "pass": "adminpin2" + self.valid_otp_values[1]}):
            res = self.app.full_dispatch_request()
            self.assertEqual(res.status_code, 200)
            result = res.json['result']
            detail = res.json.get("detail")
            self.assertFalse(result.get("value"))
            transaction_id = detail.get("transaction_id")
            self.assertTrue(transaction_id)

        # Authenticate with the 2nd admin token
        with self.app.test_request_context('/validate/check', method='POST',
                                           data={"user": "root@realm3",
                                                 "pass": "adminpin1" + self.valid_otp_values[1],
                                                 "transaction_id": transaction_id}):
            res = self.app.full_dispatch_request()
            self.assertEqual(res.status_code, 200)
            result = res.json['result']
            self.assertFalse(result.get("value"))
            detail = res.json.get("detail")
            transaction_id = detail.get("transaction_id")
            self.assertTrue(transaction_id)

        # Authenticate with the second admin token
        with self.app.test_request_context('/validate/check', method='POST',
                                           data={"user": "root@realm3",
                                                 "pass": "adminpin3" + self.valid_otp_values[1],
                                                 "transaction_id": transaction_id}):
            res = self.app.full_dispatch_request()
            self.assertEqual(res.status_code, 200)
            result = res.json['result']
            self.assertTrue(result.get("value"))

        remove_token(serial)
        remove_token("admintok1")
        remove_token("admintok2")
        remove_token("admintok3")

    def test_17b_4eyes_wrong_pin_no_challenge(self):
        """
        Sending a wrong PIN to a 4eyes C/R token does not open a
        challenge: no transaction_id is returned, the response is
        REJECT, and no Challenge row is created for the 4eyes serial.
        """
        required_tokens = {"realm1": {"selected": True, "count": 1},
                           "realm3": {"selected": True, "count": 2}}
        serial = "4eyes_wpin"
        self.setUp_user_realm3()
        init_token({"type": "4eyes", "4eyes": required_tokens,
                    "pin": "correctpin", "serial": serial},
                   user=User("root", self.realm3))

        with self.app.test_request_context('/validate/check', method='POST',
                                           data={"user": "root", "realm": self.realm3,
                                                 "pass": "wrongpin"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res)
            self.assertFalse(res.json["result"]["value"], res.json)
            self.assertNotIn("transaction_id", res.json.get("detail", {}) or {}, res.json)

        chal_count = Challenge.query.filter_by(serial=serial).count()
        self.assertEqual(0, chal_count,
                         "Wrong-PIN attempt must not create a Challenge row")

        remove_token(serial)

    @smtpmock.activate
    def test_18_email_triggerchallenge_no_pin(self):
        # Test that the HOTP value from an email token without a PIN
        # can not be used in challenge response after the challenge expired.
        smtpmock.setdata(response={"hans@dampf.com": (200, 'OK')})
        self.setUp_user_realms()
        self.setUp_user_realm2()
        serial = "smtp01"
        user = "timelimituser"
        # Create token without PIN
        r = init_token({"type": "email", "serial": serial,
                        "otpkey": self.otpkey,
                        "email": "hans@dampf.com"}, user=User(user, self.realm2))
        self.assertTrue(r)

        # Trigger challenge for the user
        with self.app.test_request_context('/validate/triggerchallenge',
                                           method='POST',
                                           data={"user": user, "realm": self.realm2},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            self.assertEqual(result.get("value"), 1)
            self.assertEqual(result.get("authentication"), AUTH_RESPONSE.CHALLENGE)
            detail = res.json.get("detail")
            self.assertEqual(detail.get("messages")[0],
                             _("Enter the OTP from the Email"))
            transaction_id = detail.get("transaction_id")

        # If we wait long enough, the challenge has expired,
        # while the HOTP value 287082 in itself would still be valid.
        # However, the authentication with the expired transaction_id has to fail
        new_utcnow = datetime.datetime.now(tz=timezone.utc).replace(tzinfo=None) + datetime.timedelta(minutes=12)
        new_now = datetime.datetime.now().replace(tzinfo=None) + datetime.timedelta(minutes=12)
        with mock.patch('privacyidea.models.utils.datetime') as mock_datetime:
            mock_datetime.utcnow.return_value = new_utcnow
            mock_datetime.now.return_value = new_now
            with self.app.test_request_context('/validate/check',
                                               method='POST',
                                               data={"user": user, "realm": self.realm2,
                                                     "transaction_id": transaction_id,
                                                     "pass": self.valid_otp_values[1]}):
                res = self.app.full_dispatch_request()
                self.assertTrue(res.status_code == 200, res)
                result = res.json.get("result")
                self.assertFalse(result.get("value"))
                detail = res.json.get("detail")
                self.assertEqual("Response did not match the challenge.", detail.get("message"))

        remove_token(serial)

    @responses.activate
    def test_19_increase_failcounter_on_challenge(self):
        # Configure the SMS Gateway
        setup_sms_gateway()

        # Create email token
        init_token({
            "type": "email",
            "serial": self.serial_email,
            "email": "hans@dampf.com",
            "pin": "pin"},
            user=User("cornelius", self.realm1))

        # Create SMS token
        init_token({
            "type": "sms",
            "serial": self.serial_sms,
            "phone": "123456",
            "pin": "pin"},
            user=User("cornelius", self.realm1))

        # Create HOTP token
        init_token({
            "type": "hotp",
            "serial": "hotp_serial",
            "otpkey": "abcde12345",
            "pin": "pin"},
            user=User("cornelius", self.realm1))

        # Now check the fail counters of the tokens, all should be 0
        self.assertEqual(0, get_one_token(serial=self.serial_email).token.failcount)
        self.assertEqual(0, get_one_token(serial=self.serial_sms).token.failcount)
        self.assertEqual(0, get_one_token(serial="hotp_serial").token.failcount)

        # Set the increase_failcounter_on_challenge policy
        set_policy(name="increase_failcounter_on_challenge",
                   scope=SCOPE.AUTH,
                   action=PolicyAction.INCREASE_FAILCOUNTER_ON_CHALLENGE)

        # Now we create the challenges via validate/check
        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"user": "cornelius",
                                                 "pass": "pin"}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)

        # The failcounter (email, sms) increased by 1
        self.assertEqual(1, get_one_token(serial=self.serial_email).token.failcount)
        self.assertEqual(1, get_one_token(serial=self.serial_sms).token.failcount)
        self.assertEqual(0, get_one_token(serial="hotp_serial").token.failcount)

        # Trigger a challenge for all token via validate/triggerchallenge
        with self.app.test_request_context('/validate/triggerchallenge',
                                           method='POST',
                                           data={"user": "cornelius"},
                                           headers={"Authorization": self.at}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)

        # All failcounter increased by 1
        self.assertEqual(2, get_one_token(serial=self.serial_email).token.failcount)
        self.assertEqual(2, get_one_token(serial=self.serial_sms).token.failcount)
        self.assertEqual(1, get_one_token(serial="hotp_serial").token.failcount)

        # Clean up
        remove_token(self.serial_email)
        remove_token(self.serial_sms)
        remove_token("hotp_serial")
        delete_policy("increase_failcounter_on_challenge")

    def test_19b_increase_failcounter_no_extra_inc_on_wrong_pin(self):
        """
        The increase_failcounter_on_challenge policy only fires when a
        challenge is actually created. A wrong PIN must therefore not
        bump the failcounter via this policy — the delta from a
        wrong-PIN attempt must be identical with or without the policy
        active (any wrong-PIN inc comes from the orthogonal
        IncFailCountOnFalsePin SYSCONF path).
        """
        init_token({"type": "email", "serial": self.serial_email,
                    "email": "hans@dampf.com", "pin": "pin"},
                   user=User("cornelius", self.realm1))

        def wrong_pin_once():
            with self.app.test_request_context('/validate/check', method='POST',
                                               data={"user": "cornelius", "pass": "wrongpin"}):
                res = self.app.full_dispatch_request()
                self.assertEqual(200, res.status_code, res)
                self.assertFalse(res.json["result"]["value"], res.json)

        wrong_pin_once()
        baseline = get_one_token(serial=self.serial_email).token.failcount

        set_policy(name="inc_fc_nopin", scope=SCOPE.AUTH,
                   action=PolicyAction.INCREASE_FAILCOUNTER_ON_CHALLENGE)
        wrong_pin_once()
        with_policy = get_one_token(serial=self.serial_email).token.failcount

        # The delta from one wrong-PIN attempt with the policy must equal
        # the delta from the same attempt without the policy — i.e. the
        # policy contributed nothing.
        self.assertEqual(2 * baseline, with_policy,
                         f"policy must not inc on wrong PIN (baseline={baseline}, with_policy={with_policy})")

        remove_token(self.serial_email)
        delete_policy("inc_fc_nopin")


class FourEyesTokenHelperCheckTestCase(MyApiTestCase):
    """
    A four-eyes token checks the credentials of other users, the helpers, against the tokens of its realms. The check
    accepts the same helper credentials for every caller and every authentication policy of the helpers. A helper PIN
    alone starts a challenge for each helper token that has a challenge mode, also without a challenge_response
    policy. Push, WebAuthn and passkey tokens of the helpers are left out.
    """

    otp_key = "3132333435363738393031323334353637383930"
    # The first HOTP value of the RFC 4226 test key
    first_otp = "755224"
    server_key = rsa.generate_private_key(public_exponent=65537, key_size=2048, backend=default_backend())
    smartphone_key = rsa.generate_private_key(public_exponent=65537, key_size=2048, backend=default_backend())

    def setUp(self) -> None:
        self.setUp_user_realms()

    def _create_foureyes_token(self, count: int) -> None:
        token = init_token({"type": "4eyes", "4eyes": {self.realm1: {"selected": True, "count": count}},
                            "serial": "FOUREYES_HELPER"}, user=User("hans", self.realm1))
        self.addCleanup(lambda serial=token.get_serial(): get_tokens(serial=serial) and remove_token(serial))

    def _create_helper_token(self, params: dict, user: str = "cornelius", pin: str = "helperpin") -> TokenClass:
        token = init_token(params, user=User(user, self.realm1))
        self.addCleanup(lambda serial=token.get_serial(): get_tokens(serial=serial) and remove_token(serial))
        token.set_pin(pin)
        token.token.rollout_state = RolloutState.ENROLLED
        token.token.active = True
        token.token.save()
        return token

    def _foureyes_check(self, password: str, transaction_id: str | None = None) -> tuple[dict | None, str | None]:
        """Send /validate/check for the owner of the four-eyes token. Returns the answer or the internal error."""
        # The failed checks of the table must not lock the four-eyes token, or later rows would not reach the helpers
        reset_token("FOUREYES_HELPER")
        data = {"user": "hans", "realm": self.realm1, "pass": password}
        if transaction_id:
            data["transaction_id"] = transaction_id
        try:
            with self.app.test_request_context("/validate/check", method="POST", data=data):
                res = self.app.full_dispatch_request()
        except Exception as error:
            return None, f"{type(error).__name__}: {error}"
        if res.status_code != 200:
            return res.json, f"HTTP {res.status_code}: {res.json['result'].get('error')}"
        return res.json, None

    def _create_push_token(self, user: str, pin: str) -> TokenClass:
        """A rolled-out, poll-only push token, so no Firebase call is involved"""
        server_private_pem = to_unicode(self.server_key.private_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PrivateFormat.TraditionalOpenSSL,
            encryption_algorithm=serialization.NoEncryption()))
        server_public_pem = to_unicode(self.server_key.public_key().public_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PublicFormat.SubjectPublicKeyInfo))
        smartphone_public_pem = to_unicode(self.smartphone_key.public_key().public_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PublicFormat.SubjectPublicKeyInfo))
        token = init_token({"type": "push", "genkey": 1})
        # The push token maintains these itself, so the enrollment they stand for is simulated with the writer the
        # server uses and not through the path a request takes, which refuses them
        token.write_tokeninfo(PushAction.FIREBASE_CONFIG, POLL_ONLY)
        token.write_tokeninfo(PUBLIC_KEY_SMARTPHONE,
                              strip_pem_headers(smartphone_public_pem).replace("+", "-").replace("/", "_"))
        token.write_tokeninfo(PUBLIC_KEY_SERVER, server_public_pem)
        token.write_tokeninfo(PRIVATE_KEY_SERVER, server_private_pem, "password")
        token.remove_tokeninfo("enrollment_credential")
        token.token.rollout_state = "enrolled"
        token.token.active = True
        token.set_pin(pin)
        token.add_user(User(user, self.realm1))
        self.addCleanup(lambda serial=token.get_serial(): get_tokens(serial=serial) and remove_token(serial))
        return token

    # No return annotation: radiusmock.activate builds its wrapper from the text of the signature
    @radiusmock.activate
    def test_01_helper_challenges_and_messages_for_every_token_type(self):
        # The RADIUS server rejects the OTP value that a RADIUS token with a local PIN sends to it
        add_radius(identifier="helper_radius", server="1.2.3.4", secret="testing123", dictionary=DICT_FILE)
        self.addCleanup(delete_radius, "helper_radius")
        radiusmock.setdata(timeout=False, response=radiusmock.AccessReject)
        set_serviceid("helper_service")
        self.addCleanup(delete_serviceid, "helper_service")
        remote_server_id = add_privacyideaserver("helper_remote", url="https://remote.example.com")
        self.addCleanup(delete_privacyideaserver, "helper_remote")
        sshkey = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIDmAcNHm+fmZ1pmw5Ylsm2ZSsCAIVLOFCDFyykm1OCT0 helper@example"
        token_parameters = {
            "hotp": {"type": "hotp", "otpkey": self.otp_key},
            "totp": {"type": "totp", "otpkey": self.otp_key},
            "motp": {"type": "motp", "otpkey": "1234567890123456", "motppin": "1234"},
            "daypassword": {"type": "daypassword", "otpkey": self.otp_key},
            "email": {"type": "email", "otpkey": self.otp_key, "email": "helper@example.com"},
            "sms": {"type": "sms", "otpkey": self.otp_key, "phone": "+4912345678"},
            "tiqr": {"type": "tiqr", "genkey": 1},
            "webauthn": {"type": "webauthn"},
            "passkey": {"type": "passkey"},
            "question": {"type": "question",
                         "questions": json.dumps({f"Question {number}": f"Answer {number}" for number in range(5)})},
            "indexedsecret": {"type": "indexedsecret", "otpkey": "abcdefghijklmnop"},
            "radius": {"type": "radius", "radius.identifier": "helper_radius", "radius.user": "helper",
                       "radius.local_checkpin": 1},
            "remote": {"type": "remote", "remote.server_id": remote_server_id, "remote.serial": "REMOTE1",
                       "remote.local_checkpin": 1},
            # The remote server checks the PIN, so every helper credential goes to it
            "remote, PIN on the server": {"type": "remote", "remote.server_id": remote_server_id,
                                          "remote.serial": "REMOTE1", "remote.local_checkpin": 0},
            "spass": {"type": "spass"},
            "paper": {"type": "paper", "otpkey": self.otp_key},
            "tan": {"type": "tan", "otpkey": self.otp_key},
            "pw": {"type": "pw", "otpkey": "helperpassword"},
            "registration": {"type": "registration"},
            "applspec": {"type": "applspec", "service_id": "helper_service", "otpkey": "helperpassword"},
            "yubikey": {"type": "yubikey", "otpkey": self.otp_key[:32], "otplen": 44},
            "ocra": {"type": "ocra", "otpkey": self.otp_key, "ocrasuite": "OCRA-1:HOTP-SHA1-6:QA10"},
            "sshkey": {"type": "sshkey", "sshkey": sshkey},
        }
        self._create_foureyes_token(count=1)
        self.maxDiff = None
        outcomes = {}
        for token_type in sorted(token_parameters) + ["push"]:
            try:
                if token_type == "push":
                    helper = self._create_push_token("cornelius", "helperpin")
                else:
                    helper = self._create_helper_token(token_parameters[token_type])
            except Exception as error:
                self.fail(f"The helper token of type {token_type} can not be created: {error}")
            challenges_before = len(get_challenges(serial=helper.get_serial()))
            errors = []
            # The PIN alone and the PIN with a wrong OTP value
            passwords = ("helperpin", "helperpin000000")
            with (mock.patch.object(EmailTokenClass, "_compose_email", return_value=(True, "sent")) as email_sent,
                  mock.patch.object(SmsTokenClass, "_send_sms", return_value=(True, "sent")) as sms_sent,
                  mock.patch("privacyidea.lib.tokens.pushtoken._submit_push_message") as push_sent,
                  responses.RequestsMock(assert_all_requests_are_fired=False) as remote_server):
                # The remote privacyIDEA server rejects every credential that a remote token sends to it
                remote_server.add(responses.POST, "https://remote.example.com/validate/check",
                                  json={"result": {"status": True, "value": False}, "detail": {}})
                login_results = []
                for password in passwords:
                    answer, error = self._foureyes_check(password)
                    login_results.append(answer["result"].get("value") if answer else None)
                    if error:
                        errors.append(f"{password}: {error.split(':')[0]}")
                forwarded = sorted({parse_qs(call.request.body)["pass"][0] for call in remote_server.calls})
            outcomes[token_type] = {"internal errors": errors,
                                    "login results": login_results,
                                    "challenges created": (len(get_challenges(serial=helper.get_serial()))
                                                           - challenges_before),
                                    "messages sent (email, SMS, push)": [email_sent.call_count, sms_sent.call_count,
                                                                         push_sent.call_count],
                                    "credentials sent to the remote server": forwarded,
                                    "fail counter": get_one_token(serial=helper.get_serial()).token.failcount,
                                    "auth counter": get_one_token(serial=helper.get_serial()).get_count_auth()}
            remove_token(helper.get_serial())

        def outcome(challenges: int, fail_counter: int, auth_counter: int, messages: tuple[int, int, int] = (0, 0, 0),
                    forwarded: tuple[str, ...] = ()) -> dict:
            return {"internal errors": [], "login results": [False, False], "challenges created": challenges,
                    "messages sent (email, SMS, push)": list(messages),
                    "credentials sent to the remote server": list(forwarded), "fail counter": fail_counter,
                    "auth counter": auth_counter}

        # The four-eyes token checks a helper credential twice in one request: as a challenge request and as an
        # authentication. The check has no request context, so no challenge_response policy limits the tokens. The PIN
        # alone starts a challenge for each helper token that has a challenge mode, and an email or SMS token sends its
        # message. The PIN with a wrong value raises the fail counter. OCRA and TiQR tokens get no challenge with the
        # value, so they refuse it like a wrong value.
        expected = {token_type: outcome(challenges=2, fail_counter=2, auth_counter=2)
                    for token_type in ("daypassword", "hotp", "indexedsecret", "motp", "ocra", "paper", "pw",
                                       "question", "radius", "registration", "sshkey", "tan", "tiqr", "totp",
                                       "yubikey")}
        expected.update({
            "applspec": outcome(challenges=0, fail_counter=0, auth_counter=0),
            "email": outcome(challenges=2, fail_counter=2, auth_counter=2, messages=(2, 0, 0)),
            "sms": outcome(challenges=2, fail_counter=2, auth_counter=2, messages=(0, 2, 0)),
            "spass": outcome(challenges=0, fail_counter=2, auth_counter=3),
            # Push, WebAuthn and passkey tokens are left out, so the check does not touch them. A push token needs the
            # request also to check a credential. A WebAuthn token or a passkey can not answer within the four-eyes
            # login, because its answer and its challenge need the request.
            "push": outcome(challenges=0, fail_counter=0, auth_counter=0),
            "webauthn": outcome(challenges=0, fail_counter=0, auth_counter=0),
            "passkey": outcome(challenges=0, fail_counter=0, auth_counter=0),
            # The token checks the PIN itself and sends only the OTP value to the remote server
            "remote": outcome(challenges=2, fail_counter=2, auth_counter=2, forwarded=("000000",)),
            # The remote server checks the PIN, so each helper credential goes to it, and that server can start its
            # own challenge
            "remote, PIN on the server": outcome(challenges=0, fail_counter=4, auth_counter=4,
                                                 forwarded=("helperpin", "helperpin000000")),
        })
        self.assertDictEqual(expected, outcomes)

    def test_02_helper_credential_accepted_for_every_policy_and_caller(self) -> None:
        def no_policy() -> None:
            pass

        def otppin(value: str) -> Callable[[], None]:
            def set_otppin() -> None:
                set_policy("helper_policy", scope=SCOPE.AUTH, action=f"{PolicyAction.OTPPIN}={value}",
                           realm=self.realm1)
            return set_otppin

        def challenge_response() -> None:
            set_policy("helper_policy", scope=SCOPE.AUTH, action=f"{PolicyAction.CHALLENGERESPONSE}=hotp",
                       realm=self.realm1)

        def due_pin_change() -> None:
            set_policy("helper_policy", scope=SCOPE.AUTH, action=PolicyAction.CHANGE_PIN_VIA_VALIDATE,
                       realm=self.realm1)
            for token in get_tokens(user=User("cornelius", self.realm1)):
                token.set_next_pin_change(diff="-1d")

        def resync_via_multichallenge() -> None:
            set_policy("helper_policy", scope=SCOPE.AUTH, action=PolicyAction.RESYNC_VIA_MULTICHALLENGE,
                       realm=self.realm1)
            set_privacyidea_config("AutoResync", True)

        # Each row: the policy, the HOTP counter of the helper value and whether the value is accepted. The value at
        # counter 20 is outside the window: it is not accepted, and with resync_via_multichallenge it must not start
        # a resync challenge for the helper token.
        policies = {"no policy": (no_policy, 0, True),
                    "otppin userstore": (otppin("userstore"), 0, True),
                    "otppin none": (otppin("none"), 0, True),
                    "challenge_response": (challenge_response, 0, True),
                    "due PIN change": (due_pin_change, 0, True),
                    "resync_via_multichallenge": (resync_via_multichallenge, 20, False)}
        self.addCleanup(lambda: get_policies(name="helper_policy") and delete_policy("helper_policy"))
        self.addCleanup(delete_privacyidea_config, "AutoResync")
        # is_challenge_request of the four-eyes token checks one helper credential, authenticate checks a list of
        # them, split by the separator
        for caller, count in (("is_challenge_request", 1), ("authenticate", 2)):
            for policy_name, (set_up_policy, otp_counter, accepted) in policies.items():
                with self.subTest(caller=caller, policy=policy_name):
                    self._create_foureyes_token(count=count)
                    helper = self._create_helper_token({"type": "hotp", "otpkey": self.otp_key})
                    # The same key with another PIN, so that each credential matches one token
                    other_helper = self._create_helper_token({"type": "hotp", "otpkey": self.otp_key},
                                                             user="selfservice", pin="otherpin")
                    set_up_policy()
                    password = "helperpin" + HmacOtp(digits=6).generate(counter=otp_counter,
                                                                         key=binascii.unhexlify(self.otp_key))
                    if count == 2:
                        password += " otherpin" + self.first_otp
                    answer, error = self._foureyes_check(password)
                    # An accepted helper value moves the HOTP counter of the helper token past the value
                    counters = [get_one_token(serial=serial).token.count
                                for serial in (helper.get_serial(), other_helper.get_serial())]
                    helper_challenges = len(get_challenges(serial=helper.get_serial()))
                    for serial in (helper.get_serial(), other_helper.get_serial(), "FOUREYES_HELPER"):
                        remove_token(serial)
                    if get_policies(name="helper_policy"):
                        delete_policy("helper_policy")
                    delete_privacyidea_config("AutoResync")
                    self.assertIsNone(error, error)
                    self.assertEqual([otp_counter + 1 if accepted else 0, count - 1], counters, answer)
                    if count == 2:
                        self.assertEqual(accepted, answer["result"]["value"], answer)
                    self.assertEqual(0, helper_challenges, answer)

    def test_03_email_helper_after_the_foureyes_pin(self) -> None:
        # The PIN of the four-eyes token starts a challenge. With this challenge, the PIN of an email helper sends the
        # helper an OTP value, and the PIN with this value completes the login.
        token = init_token({"type": "4eyes", "4eyes": {self.realm1: {"selected": True, "count": 1}},
                            "serial": "FOUREYES_HELPER", "pin": "foureyespin"}, user=User("hans", self.realm1))
        self.addCleanup(lambda serial=token.get_serial(): get_tokens(serial=serial) and remove_token(serial))
        self._create_helper_token({"type": "email", "otpkey": self.otp_key, "email": "helper@example.com"})
        with mock.patch.object(EmailTokenClass, "_compose_email", return_value=(True, "sent")) as email_sent:
            answer, error = self._foureyes_check("foureyespin")
            self.assertIsNone(error, error)
            self.assertFalse(answer["result"]["value"], answer)
            transaction_id = answer["detail"]["transaction_id"]

            answer, error = self._foureyes_check("helperpin", transaction_id)
            self.assertIsNone(error, error)
            self.assertFalse(answer["result"]["value"], answer)
            self.assertEqual(1, email_sent.call_count, answer)

            answer, error = self._foureyes_check("helperpin" + email_sent.call_args.kwargs["otp"], transaction_id)
            self.assertIsNone(error, error)
            self.assertTrue(answer["result"]["value"], answer)

    def test_04_ocra_or_tiqr_without_pin_and_an_hotp_helper_value(self) -> None:
        # An OCRA or TiQR token without PIN takes every credential of its OTP length as its value, for example the
        # value of an HOTP helper token without PIN. It refuses the value without a challenge, and the HOTP token
        # accepts it: its counter moves past the value.
        for token_type, params in (("ocra", {"otpkey": self.otp_key, "ocrasuite": "OCRA-1:HOTP-SHA1-6:QA10"}),
                                   ("tiqr", {"genkey": 1})):
            with self.subTest(token_type=token_type):
                self._create_foureyes_token(count=1)
                hotp_helper = self._create_helper_token({"type": "hotp", "otpkey": self.otp_key}, pin="")
                other_helper = self._create_helper_token({"type": token_type, **params}, user="selfservice", pin="")
                answer, error = self._foureyes_check(self.first_otp)
                hotp_counter = get_one_token(serial=hotp_helper.get_serial()).token.count
                for serial in (hotp_helper.get_serial(), other_helper.get_serial(), "FOUREYES_HELPER"):
                    remove_token(serial)
                self.assertIsNone(error, error)
                self.assertEqual(1, hotp_counter, answer)


class OcraValueWithoutChallengeTestCase(MyApiTestCase):
    """An OCRA or TiQR token refuses its PIN with a value and without a transaction ID like a wrong value"""

    def test_01_pin_and_value_without_transaction_id(self) -> None:
        self.setUp_user_realms()
        user = User("cornelius", self.realm1)
        for token_type, params in (("ocra", {"otpkey": "3132333435363738393031323334353637383930",
                                             "ocrasuite": "OCRA-1:HOTP-SHA1-6:QA10"}),
                                   ("tiqr", {"genkey": 1})):
            with self.subTest(token_type=token_type):
                token = init_token({"type": token_type, **params}, user=user)
                self.addCleanup(lambda serial=token.get_serial(): get_tokens(serial=serial) and remove_token(serial))
                token.set_pin("ocrapin")
                token.token.rollout_state = RolloutState.ENROLLED
                token.token.active = True
                token.token.save()
                with self.app.test_request_context("/validate/check", method="POST",
                                                   data={"user": "cornelius", "realm": self.realm1,
                                                         "pass": "ocrapin123456"}):
                    res = self.app.full_dispatch_request()
                fail_counter = get_one_token(serial=token.get_serial()).token.failcount
                remove_token(token.get_serial())
                self.assertEqual(200, res.status_code, res.json)
                self.assertFalse(res.json["result"]["value"], res.json)
                self.assertEqual("wrong otp value", res.json["detail"]["message"], res.json)
                self.assertEqual(1, fail_counter, res.json)
