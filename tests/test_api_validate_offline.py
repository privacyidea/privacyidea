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
from passlib.hash import argon2
from testfixtures import Replace, test_datetime
from testfixtures import log_capture

from privacyidea.lib import _
from privacyidea.lib.applications.offline import REFILLTOKEN_LENGTH
from privacyidea.lib.authcache import _hash_password
from privacyidea.lib.challenge import get_challenges
from privacyidea.lib.conditional_access.authentication_event_types import AuthEventType, AuthEventReason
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
from privacyidea.lib.policy import SCOPE, set_policy, delete_policy, AUTHORIZED
from privacyidea.lib.radiusserver import add_radius
from privacyidea.lib.realm import set_realm, set_default_realm, delete_realm
from privacyidea.lib.resolver import save_resolver, get_resolver_list, delete_resolver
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
                                NodeName)
from . import smtpmock, ldap3mock, radiusmock
from .authlog_utils import (assert_authentication_log, assert_authentication_log_entry,
                           clear_authentication_log)
from .base import MyApiTestCase
from .compare_helpers import recorded_compare_digest
from .test_lib_tokencontainer import MockSmartphone

from .api_validate_common import LDAPDirectory, OTPs, HOSTSFILE, DICT_FILE, setup_sms_gateway


REFILL_USER_AGENT = "privacyidea-cp/1.1.1"


class AValidateOfflineTestCase(MyApiTestCase):
    """
    Test api.validate endpoints that are responsible for offline auth.
    """

    def _resend_and_check_unspecific_error(self, status_code: int):
        set_policy(name="hide_specific_error_message", scope=SCOPE.TOKEN,
                   action=f"{PolicyAction.HIDE_SPECIFIC_ERROR_MESSAGE_FOR_OFFLINE_REFILL}=true")
        try:
            res = self.app.full_dispatch_request()
            self.assertEqual(res.status_code, status_code, res)
            data = res.json
            self.assertEqual(Error.VALIDATE, data["result"]["error"]["code"])
            self.assertEqual("Failed offline token refill", data["result"]["error"]["message"])

            # hide_auth_error_status additionally normalizes the masked failure's
            # HTTP status code to a uniform 401
            set_policy(name="hide_auth_error_status", scope=SCOPE.HARDENING,
                       action=PolicyAction.HIDE_AUTH_ERROR_STATUS)
            try:
                res = self.app.full_dispatch_request()
                self.assertEqual(res.status_code, 401, res)
                self.assertEqual(res.json["result"]["error"]["message"], "Failed offline token refill")
            finally:
                delete_policy("hide_auth_error_status")
        finally:
            delete_policy("hide_specific_error_message")

    def _assert_refill_logged(self, event_type: AuthEventType, serial: str, user: User | None,
                              reason: AuthEventReason | None = None, dispatches: int = 1) -> None:
        # A failure checked with _resend_and_check_unspecific_error is dispatched three times, and logged each time.
        entries = assert_authentication_log([event_type] * dispatches, same_attempt=False)
        for entry in entries.all:
            assert_authentication_log_entry(entry, user=user, serials={serial}, client_label=REFILL_USER_AGENT,
                                            endpoint="/validate/offlinerefill", source_ip="192.168.0.2",
                                            peer_ip="192.168.0.2", source_ip_source="REMOTE_ADDR", reason=reason)

    def test_00_create_realms(self):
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

    def test_01_validate_offline(self):
        user = User("cornelius", self.realm1)
        # create offline app
        # tokenobj = get_tokens(self.serials[0])[0]
        mr_obj = save_machine_resolver({"name": "testresolver",
                                        "type": "hosts",
                                        "filename": HOSTSFILE,
                                        "type.filename": "string",
                                        "desc.filename": "the filename with the "
                                                         "hosts",
                                        "pw": "secret",
                                        "type.pw": "password"})
        self.assertTrue(mr_obj > 0)
        # Attach the offline app to pippin
        attach_token(self.serials[0], "offline", hostname="pippin",
                     resolver_name="testresolver", options={"count": 100})

        # first online validation
        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"user": "cornelius",
                                                 "pass": "pin287082"},
                                           environ_base={'REMOTE_ADDR': '192.168.0.2'}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            data = res.json
            result = data.get("result")
            self.assertTrue(result.get("status"), result)
            self.assertTrue(result.get("value"), result)
            detail = res.json.get("detail")
            self.assertEqual(detail.get("otplen"), 6)
            auth_items = res.json.get("auth_items")
            offline = auth_items.get("offline")[0]
            # Check the number of OTP values
            self.assertEqual(len(offline.get("response")), 100)
            self.assertEqual(offline.get("username"), "cornelius")
            refilltoken_1 = offline.get("refilltoken")
            self.assertEqual(len(refilltoken_1), 2 * REFILLTOKEN_LENGTH)
            # check the token counter
            tok = get_tokens(serial=self.serials[0])[0]
            self.assertEqual(tok.token.count, 102)

        # first refill with the 5th value
        clear_authentication_log()
        with self.app.test_request_context('/validate/offlinerefill',
                                           method='POST',
                                           headers={"User-Agent": REFILL_USER_AGENT},
                                           data={"serial": self.serials[0],
                                                 "pass": "pin338314",
                                                 "refilltoken": refilltoken_1},
                                           environ_base={'REMOTE_ADDR': '192.168.0.2'}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            data = res.json
            result = res.json.get("result")
            self.assertTrue(result.get("status") is True, result)
            self.assertTrue(result.get("value") is True, result)
            auth_items = res.json.get("auth_items")
            offline = auth_items.get("offline")[0]
            # Check the number of OTP values
            self.assertEqual(len(offline.get("response")), 3)
            self.assertTrue("102" in offline.get("response"))
            self.assertTrue("103" in offline.get("response"))
            self.assertTrue("104" in offline.get("response"))
            refilltoken_2 = offline.get("refilltoken")
            self.assertEqual(len(refilltoken_2), 2 * REFILLTOKEN_LENGTH)
            # check the token counter
            tok = get_tokens(serial=self.serials[0])[0]
            self.assertEqual(tok.token.count, 105)
            # The refilltoken changes each time
            self.assertNotEqual(refilltoken_1, refilltoken_2)
        self._assert_refill_logged(AuthEventType.OFFLINE_REFILL_SUCCESS, self.serials[0], user)

        # refill with wrong refill token fails
        clear_authentication_log()
        with self.app.test_request_context('/validate/offlinerefill',
                                           method='POST',
                                           headers={"User-Agent": REFILL_USER_AGENT},
                                           data={"serial": self.serials[0],
                                                 "pass": "pin520489",
                                                 "refilltoken": 'a' * 2 * REFILLTOKEN_LENGTH},
                                           environ_base={'REMOTE_ADDR': '192.168.0.2'}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 400, res)
            data = res.json
            self.assertEqual(data.get("result").get("error").get("message"),
                             "ERR905: Token is not an offline token or refill token is incorrect")

            self._resend_and_check_unspecific_error(400)
            # A failed refill must not rotate the stored refilltoken
            self.assertEqual(refilltoken_2, get_tokens(serial=self.serials[0])[0].get_tokeninfo("refilltoken"))
        self._assert_refill_logged(AuthEventType.OFFLINE_REFILL_FAIL, self.serials[0], user,
                                   AuthEventReason.REFILLTOKEN_MISMATCH, dispatches=3)

        # Disable token. Refill should fail.
        enable_token(self.serials[0], False)
        clear_authentication_log()
        with self.app.test_request_context('/validate/offlinerefill',
                                           method='POST',
                                           headers={"User-Agent": REFILL_USER_AGENT},
                                           data={"serial": self.serials[0],
                                                 "pass": "pin520489",
                                                 "refilltoken": refilltoken_2},
                                           environ_base={'REMOTE_ADDR': '192.168.0.2'}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 400, res)
            result = res.json.get("result")
            self.assertFalse(result.get("status"))
            error = result.get("error")
            self.assertEqual(905, error.get("code"))
            self.assertEqual("ERR905: The token is not valid.", error.get("message"))

            self._resend_and_check_unspecific_error(400)
            self.assertEqual(refilltoken_2, get_tokens(serial=self.serials[0])[0].get_tokeninfo("refilltoken"))
        self._assert_refill_logged(AuthEventType.OFFLINE_REFILL_FAIL, self.serials[0], user,
                                   AuthEventReason.TOKEN_DISABLED, dispatches=3)

        # Enable token again
        enable_token(self.serials[0], True)

        # 2nd refill with 10th value
        clear_authentication_log()
        with self.app.test_request_context('/validate/offlinerefill',
                                           method='POST',
                                           headers={"User-Agent": REFILL_USER_AGENT},
                                           data={"serial": self.serials[0],
                                                 "pass": "pin520489",
                                                 "refilltoken": refilltoken_2},
                                           environ_base={'REMOTE_ADDR': '192.168.0.2'}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            data = res.json
            result = res.json.get("result")
            self.assertTrue(result.get("status") is True, result)
            self.assertTrue(result.get("value") is True, result)
            auth_items = res.json.get("auth_items")
            offline = auth_items.get("offline")[0]
            # Check the number of OTP values
            self.assertEqual(len(offline.get("response")), 5)
            self.assertTrue("105" in offline.get("response"))
            self.assertTrue("106" in offline.get("response"))
            self.assertTrue("107" in offline.get("response"))
            self.assertTrue("108" in offline.get("response"))
            self.assertTrue("109" in offline.get("response"))
            refilltoken_3 = offline.get("refilltoken")
            self.assertEqual(len(refilltoken_3), 2 * REFILLTOKEN_LENGTH)
            # check the token counter
            tok = get_tokens(serial=self.serials[0])[0]
            self.assertEqual(tok.token.count, 110)
            # The refilltoken changes each time
            self.assertNotEqual(refilltoken_2, refilltoken_3)
            self.assertNotEqual(refilltoken_1, refilltoken_3)
        self._assert_refill_logged(AuthEventType.OFFLINE_REFILL_SUCCESS, self.serials[0], user)

        # A refill with a totally wrong OTP value fails
        token_obj = get_tokens(serial=self.serials[0])[0]
        old_counter = token_obj.token.count
        clear_authentication_log()
        with self.app.test_request_context('/validate/offlinerefill',
                                           method='POST',
                                           headers={"User-Agent": REFILL_USER_AGENT},
                                           data={"serial": self.serials[0],
                                                 "pass": "pin000000",
                                                 "refilltoken": refilltoken_3},
                                           environ_base={'REMOTE_ADDR': '192.168.0.2'}):
            res = self.app.full_dispatch_request()
            data = res.json
            self.assertTrue(res.status_code == 400, res)
            self.assertEqual(data.get("result").get("error").get("message"),
                             "ERR401: You provided a wrong OTP value.")

            self._resend_and_check_unspecific_error(400)
            self.assertEqual(refilltoken_3, get_tokens(serial=self.serials[0])[0].get_tokeninfo("refilltoken"))
        self._assert_refill_logged(AuthEventType.OFFLINE_REFILL_FAIL, self.serials[0], user,
                                   AuthEventReason.WRONG_OTP, dispatches=3)

        # The failed refill should not modify the token counter!
        self.assertEqual(old_counter, token_obj.token.count)

        # A refill with a wrong serial number fails
        clear_authentication_log()
        with self.app.test_request_context('/validate/offlinerefill',
                                           method='POST',
                                           headers={"User-Agent": REFILL_USER_AGENT},
                                           data={"serial": 'ABCDEF123',
                                                 "pass": "pin000000",
                                                 "refilltoken": refilltoken_3},
                                           environ_base={'REMOTE_ADDR': '192.168.0.2'}):
            res = self.app.full_dispatch_request()
            data = res.json
            self.assertTrue(res.status_code == 400, res)
            self.assertEqual(data.get("result").get("error").get("message"),
                             "ERR905: The token does not exist")

            self._resend_and_check_unspecific_error(400)
            self.assertEqual(refilltoken_3, get_tokens(serial=self.serials[0])[0].get_tokeninfo("refilltoken"))
        self._assert_refill_logged(AuthEventType.OFFLINE_REFILL_FAIL, 'ABCDEF123', None, dispatches=3)

        # Detach the token, refill should then fail
        detach_token(self.serials[0], "offline", "pippin")
        clear_authentication_log()
        with self.app.test_request_context('/validate/offlinerefill',
                                           method='POST',
                                           headers={"User-Agent": REFILL_USER_AGENT},
                                           data={"serial": self.serials[0],
                                                 "pass": "pin520489",
                                                 "refilltoken": refilltoken_3},
                                           environ_base={'REMOTE_ADDR': '192.168.0.2'}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 400, res)
            data = res.json
            self.assertTrue(res.status_code == 400, res)
            self.assertEqual(data.get("result").get("error").get("message"),
                             "ERR905: Token is not an offline token or refill token is incorrect")

            self._resend_and_check_unspecific_error(400)
            self.assertEqual(refilltoken_3, get_tokens(serial=self.serials[0])[0].get_tokeninfo("refilltoken"))
        self._assert_refill_logged(AuthEventType.OFFLINE_REFILL_FAIL, self.serials[0], user,
                                   AuthEventReason.NOT_AN_OFFLINE_TOKEN, dispatches=3)

    def test_02_empty_pass_hotp_refill(self):
        """An HOTP refill with empty ``pass`` cannot be split into PIN+OTP and is rejected."""
        serial = "SE_OFFLINE_EMPTY"
        user = User("cornelius", self.realm1)
        init_token({"serial": serial, "otpkey": self.otpkey, "type": "hotp", "pin": "pin"}, user=user)
        attach_token(serial, "offline", hostname="pippin",
                     resolver_name="testresolver", options={"count": 100})
        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"serial": serial, "pass": "pin755224"},
                                           environ_base={'REMOTE_ADDR': '192.168.0.2'}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res)
            refilltoken = res.json["auth_items"]["offline"][0]["refilltoken"]
        clear_authentication_log()
        with self.app.test_request_context('/validate/offlinerefill',
                                           method='POST',
                                           headers={"User-Agent": REFILL_USER_AGENT},
                                           data={"serial": serial, "pass": "", "refilltoken": refilltoken},
                                           environ_base={'REMOTE_ADDR': '192.168.0.2'}):
            res = self.app.full_dispatch_request()
            self.assertEqual(400, res.status_code, res)
            self.assertEqual("ERR905: Could not split password",
                             res.json["result"]["error"]["message"])
            self.assertEqual(refilltoken, get_tokens(serial=serial)[0].get_tokeninfo("refilltoken"))
        self._assert_refill_logged(AuthEventType.OFFLINE_REFILL_FAIL, serial, user)
        remove_token(serial)

    def test_03_refill_unsupported_token_type(self):
        """A TOTP token with an offline attachment has no offline values to renew: the refill gives the generic error,
        and the authentication log gives the reason NOT_AN_OFFLINE_TOKEN.
        """
        serial = "SE_OFFLINE_TOTP"
        user = User("cornelius", self.realm1)
        init_token({"serial": serial, "otpkey": self.otpkey, "type": "totp", "pin": "pin"}, user=user)
        attach_token(serial, "offline", hostname="pippin",
                     resolver_name="testresolver", options={"count": 100})
        clear_authentication_log()
        with self.app.test_request_context('/validate/offlinerefill',
                                           method='POST',
                                           headers={"User-Agent": REFILL_USER_AGENT},
                                           data={"serial": serial, "pass": "pin123456",
                                                 "refilltoken": "a" * 2 * REFILLTOKEN_LENGTH},
                                           environ_base={'REMOTE_ADDR': '192.168.0.2'}):
            res = self.app.full_dispatch_request()
            self.assertEqual(400, res.status_code, res)
            self.assertEqual("ERR905: Token is not an offline token or refill token is incorrect",
                             res.json["result"]["error"]["message"])
        self._assert_refill_logged(AuthEventType.OFFLINE_REFILL_FAIL, serial, user,
                                   AuthEventReason.NOT_AN_OFFLINE_TOKEN)
        remove_token(serial)

    def test_03a_refilltoken_is_compared_in_constant_time(self):
        """The stored and the given refill token are compared with the constant-time comparison."""
        serial = "SE_OFFLINE_COMPARE"
        init_token({"serial": serial, "otpkey": self.otpkey, "type": "hotp", "pin": "pin"},
                   user=User("cornelius", self.realm1))
        attach_token(serial, "offline", hostname="pippin", resolver_name="testresolver", options={"count": 100})
        stored = "b" * 2 * REFILLTOKEN_LENGTH
        get_tokens(serial=serial)[0].write_tokeninfo("refilltoken", stored)
        given = "a" * 2 * REFILLTOKEN_LENGTH
        with recorded_compare_digest() as spy:
            with self.app.test_request_context('/validate/offlinerefill',
                                               method='POST',
                                               data={"serial": serial, "pass": "pin755224",
                                                     "refilltoken": given},
                                               environ_base={'REMOTE_ADDR': '192.168.0.2'}):
                res = self.app.full_dispatch_request()
        self.assertEqual(400, res.status_code, res)
        self.assertEqual("ERR905: Token is not an offline token or refill token is incorrect",
                         res.json["result"]["error"]["message"])
        self.assertTrue(spy.saw(stored, given))
        remove_token(serial)

    def test_03b_refilltoken_is_not_a_string(self):
        """A refill token that is not a string is answered like any other incorrect refill token."""
        serial = "SE_OFFLINE_NONSTRING"
        init_token({"serial": serial, "otpkey": self.otpkey, "type": "hotp", "pin": "pin"},
                   user=User("cornelius", self.realm1))
        attach_token(serial, "offline", hostname="pippin",
                     resolver_name="testresolver", options={"count": 100})
        get_tokens(serial=serial)[0].write_tokeninfo("refilltoken", "b" * 2 * REFILLTOKEN_LENGTH)
        with self.app.test_request_context('/validate/offlinerefill',
                                           method='POST',
                                           json={"serial": serial, "pass": "pin755224", "refilltoken": 5},
                                           environ_base={'REMOTE_ADDR': '192.168.0.2'}):
            res = self.app.full_dispatch_request()
        self.assertEqual(400, res.status_code, res)
        self.assertEqual("ERR905: Token is not an offline token or refill token is incorrect",
                         res.json["result"]["error"]["message"])
        remove_token(serial)

    def test_03c_refilltoken_with_a_lone_surrogate(self):
        """A refill token that can not be encoded as UTF-8 is answered like any other incorrect refill token."""
        serial = "SE_OFFLINE_SURROGATE"
        init_token({"serial": serial, "otpkey": self.otpkey, "type": "hotp", "pin": "pin"},
                   user=User("cornelius", self.realm1))
        attach_token(serial, "offline", hostname="pippin",
                     resolver_name="testresolver", options={"count": 100})
        get_tokens(serial=serial)[0].write_tokeninfo("refilltoken", "b" * 2 * REFILLTOKEN_LENGTH)
        body = json.dumps({"serial": serial, "pass": "pin755224", "refilltoken": "\ud800"})
        with self.app.test_request_context('/validate/offlinerefill',
                                           method='POST',
                                           data=body, content_type="application/json",
                                           environ_base={'REMOTE_ADDR': '192.168.0.2'}):
            res = self.app.full_dispatch_request()
        self.assertEqual(400, res.status_code, res)
        self.assertEqual("ERR905: Token is not an offline token or refill token is incorrect",
                         res.json["result"]["error"]["message"])
        remove_token(serial)

    def test_04_multiple_offline_attachments_share_one_refilltoken(self):
        """With two offline attachments (HOTP), the response contains one ``auth_items.offline``
        entry per machine, each with a distinct ``refilltoken`` in the JSON — but
        ``generate_new_refilltoken`` is called once per attachment and writes the same
        ``refilltoken`` tokeninfo key, so only the LAST refilltoken is actually stored.
        Earlier entries are silently invalidated. Pins down current (buggy) behavior;
        a proper fix would key the refilltoken per machine or de-duplicate attachments.
        """
        serial = "SE_OFFLINE_MULTI"
        init_token({"serial": serial, "otpkey": self.otpkey, "type": "hotp", "pin": "pin"},
                   user=User("cornelius", self.realm1))
        attach_token(serial, "offline", hostname="pippin",
                     resolver_name="testresolver", options={"count": 100})
        attach_token(serial, "offline", hostname="borodin",
                     resolver_name="testresolver", options={"count": 100})
        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"serial": serial, "pass": "pin755224"},
                                           environ_base={'REMOTE_ADDR': '192.168.0.2'}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res)
            offline_entries = res.json["auth_items"]["offline"]
        self.assertEqual(2, len(offline_entries))
        refilltoken_first = offline_entries[0]["refilltoken"]
        refilltoken_last = offline_entries[-1]["refilltoken"]
        self.assertNotEqual(refilltoken_first, refilltoken_last)
        # Only the LAST issued refilltoken survives in tokeninfo
        self.assertEqual(refilltoken_last, get_tokens(serial=serial)[0].get_tokeninfo("refilltoken"))
        # The earlier refilltoken is therefore already stale — a refill request with it is
        # rejected with the generic 'not an offline token or refill token is incorrect' error
        with self.app.test_request_context('/validate/offlinerefill',
                                           method='POST',
                                           data={"serial": serial, "pass": "pin254676",
                                                 "refilltoken": refilltoken_first},
                                           environ_base={'REMOTE_ADDR': '192.168.0.2'}):
            res = self.app.full_dispatch_request()
            self.assertEqual(400, res.status_code, res)
            self.assertEqual("ERR905: Token is not an offline token or refill token is incorrect",
                             res.json["result"]["error"]["message"])
        remove_token(serial)

