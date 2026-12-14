"""
A PIN or a password with a character that UTF-8 can not encode, for example a lone surrogate that JSON allows, gives no
internal error. An authentication answers like a wrong password, a new PIN fails like a PIN that a policy refuses, and
a new password of a user is refused before anything changes. An offline refill answers like a wrong PIN or a wrong OTP
value, and a test request to a privacyIDEA server is refused before it is sent.
"""
import json
from binascii import hexlify
from unittest import mock

import responses
from flask import Response
from pyrad.client import Timeout

from privacyidea.lib.config import set_privacyidea_config
from privacyidea.lib.machine import attach_token
from privacyidea.lib.machineresolver import delete_resolver as delete_machine_resolver
from privacyidea.lib.machineresolver import save_resolver as save_machine_resolver
from privacyidea.lib.passwordreset import create_recoverycode
from privacyidea.lib.policies.actions import PolicyAction
from privacyidea.lib.policy import SCOPE, delete_policies, set_policy
from privacyidea.lib.privacyideaserver import add_privacyideaserver
from privacyidea.lib.radiusserver import add_radius
from privacyidea.lib.realm import set_realm
from privacyidea.lib.resolver import save_resolver
from privacyidea.lib.smtpserver import add_smtpserver
from privacyidea.lib.token import get_tokens, init_token, remove_token
from privacyidea.lib.tokens.yubicotoken import YUBICO_URL
from privacyidea.lib.user import User, create_user

from . import smtpmock
from .api_validate_common import HOSTSFILE
from .base import MyApiTestCase, PristineSqliteFixtures

# JSON allows a lone surrogate, UTF-8 can not encode it
UNENCODABLE = "\ud800"
SQL_RESOLVER = {"resolver": "unencodable", "type": "sqlresolver", "Driver": "sqlite", "Server": "/tests/testdata/",
                "Database": "testuser.sqlite", "Table": "users", "Encoding": "utf8", "Editable": True,
                "Map": json.dumps({"username": "username", "userid": "id", "email": "email", "surname": "name",
                                   "givenname": "givenname", "password": "password", "phone": "phone",
                                   "mobile": "mobile"})}
REMOTE_URL = "https://remote.privacyidea.example"
YUBICO_TOKEN_ID = "vvccccccccvv"
# The OTP values of the HOTP key self.otpkey for the counters 0, 1 and 2
HOTP_VALUES = ["755224", "287082", "359152"]


class UnencodablePasswordTestCase(PristineSqliteFixtures, MyApiTestCase):
    pristine_fixtures = ["tests/testdata/testuser.sqlite"]

    def setUp(self) -> None:
        super().setUp()
        self.setUp_user_realms()
        self.addCleanup(self._remove_tokens)
        self.addCleanup(delete_policies, ["userstore", "passthru", "authcache", "via_validate", "pin_contents",
                                          "password_reset", "register"])

    @staticmethod
    def _remove_tokens() -> None:
        for token in get_tokens():
            remove_token(token.get_serial())

    def _send(self, endpoint: str, data: dict, method: str = "POST", auth: bool = False) -> Response:
        headers = {"Authorization": self.at} if auth else {}
        with self.app.test_request_context(endpoint, method=method, json=data, headers=headers):
            return self.app.full_dispatch_request()

    @staticmethod
    def _summary(res: Response) -> tuple:
        body = res.json or {}
        result = body.get("result") or {}
        return (res.status_code, result.get("status"), result.get("value"),
                (body.get("detail") or {}).get("message"), (result.get("error") or {}).get("message"))

    def _cornelius_hotp(self) -> None:
        init_token({"serial": "HOTP1", "type": "hotp", "otpkey": self.otpkey, "pin": "pin"},
                   user=User("cornelius", self.realm1))

    @smtpmock.activate
    @responses.activate
    def test_01_authentication_answers_like_a_wrong_password(self):
        smtpmock.setdata(response={"r@example.com": (200, "OK")})
        # Each row prepares the setup, then sends the unencodable value and a wrong value of the same shape
        def otppin_userstore() -> None:
            self._cornelius_hotp()
            set_policy("userstore", scope=SCOPE.AUTH, action=f"{PolicyAction.OTPPIN}=userstore")

        def passthru_userstore() -> None:
            set_policy("passthru", scope=SCOPE.AUTH, action=PolicyAction.PASSTHRU)

        def passthru_radius() -> None:
            # The RADIUS server does not answer. The password reaches the client only for an encodable value.
            add_radius("unreachable", server="127.0.0.1", secret="testing123", port=18129, timeout=1, retries=1,
                       dictionary="tests/testdata/dictionary")
            set_policy("passthru", scope=SCOPE.AUTH, action=f"{PolicyAction.PASSTHRU}=unreachable")
            patcher = mock.patch("privacyidea.lib.radiusserver.Client.SendPacket", side_effect=Timeout)
            patcher.start()
            self.addCleanup(patcher.stop)

        def auth_cache() -> None:
            self._cornelius_hotp()
            set_policy("authcache", scope=SCOPE.AUTH, action=f"{PolicyAction.AUTH_CACHE}=4m")
            res = self._send("/validate/check", {"user": "cornelius", "pass": "pin755224"})
            self.assertTrue(res.json["result"]["value"], res.json)

        def tan_token() -> None:
            init_token({"serial": "TAN1", "type": "tan", "tans": "111111 222222", "pin": "pin"},
                       user=User("cornelius", self.realm1))

        def remote_token() -> None:
            responses.add(responses.POST, f"{REMOTE_URL}/validate/check",
                          body=json.dumps({"result": {"status": True, "value": False}}),
                          content_type="application/json")
            server_id = add_privacyideaserver("remote", url=REMOTE_URL)
            init_token({"serial": "REMOTE1", "type": "remote", "remote.server_id": server_id,
                        "remote.serial": "X1", "remote.local_checkpin": 0, "pin": "pin"},
                       user=User("cornelius", self.realm1))

        def yubico_token() -> None:
            # The Yubico cloud refuses the wrong value. The unencodable value must not reach it.
            responses.add(responses.GET, YUBICO_URL, body="status=BAD_OTP")
            init_token({"serial": "YUBICO1", "type": "yubico", "yubico.tokenid": YUBICO_TOKEN_ID, "pin": "pin"},
                       user=User("cornelius", self.realm1))

        def vasco_token() -> None:
            # The VASCO library refuses the wrong value. The unencodable value must not reach it.
            init_token({"serial": "VASCO1", "type": "vasco", "otpkey": hexlify(b"X" * 248).decode(), "pin": "pin"},
                       user=User("cornelius", self.realm1))
            patcher = mock.patch("privacyidea.lib.tokens.vasco.vasco_dll")
            patcher.start().AAL2VerifyPassword.return_value = 1
            self.addCleanup(patcher.stop)

        def recovery_code() -> None:
            save_resolver(SQL_RESOLVER)
            set_realm("unencodable", [{"name": "unencodable"}])
            set_policy("password_reset", scope=SCOPE.USER, action=PolicyAction.PASSWORDRESET)
            add_smtpserver("recover_smtp", server="1.2.3.4")
            set_privacyidea_config("recovery.identifier", "recover_smtp")
            create_user("unencodable", {"username": "codeuser", "email": "r@example.com"}, password="old")
            create_recoverycode(User("codeuser", "unencodable"), recoverycode="reccode")

        rows = {
            "otppin userstore": (otppin_userstore, "/validate/check",
                                 lambda value: {"user": "cornelius", "pass": value + "755224"}, "wrong"),
            "passthru userstore": (passthru_userstore, "/validate/check",
                                   lambda value: {"user": "usernotoken", "pass": value}, "wrong"),
            "passthru radius": (passthru_radius, "/validate/check",
                                lambda value: {"user": "usernotoken", "pass": value}, "wrong"),
            "auth user": (lambda: None, "/auth",
                          lambda value: {"username": "cornelius", "realm": self.realm1, "password": value}, "wrong"),
            "auth local admin": (lambda: None, "/auth",
                                 lambda value: {"username": self.testadmin, "password": value}, "wrong"),
            "auth cache": (auth_cache, "/validate/check", lambda value: {"user": "cornelius", "pass": value},
                           "wrong"),
            "tan token": (tan_token, "/validate/check", lambda value: {"serial": "TAN1", "pass": "pin" + value * 6},
                          "9"),
            "remote token": (remote_token, "/validate/check",
                             lambda value: {"serial": "REMOTE1", "pass": "pin" + value}, "wrong"),
            "yubico token": (yubico_token, "/validate/check",
                             lambda value: {"serial": "YUBICO1", "pass": "pin" + YUBICO_TOKEN_ID + value * 32}, "c"),
            "vasco token": (vasco_token, "/validate/check",
                            lambda value: {"serial": "VASCO1", "pass": "pin" + value * 6}, "1"),
            "recovery code": (recovery_code, "/recover/reset",
                              lambda value: {"user": "codeuser", "realm": "unencodable", "recoverycode": value,
                                             "password": "new"}, "wrongcode"),
        }
        for name, (prepare, endpoint, data, wrong_value) in rows.items():
            with self.subTest(path=name):
                try:
                    prepare()
                    unencodable_answer = self._summary(self._send(endpoint, data(UNENCODABLE)))
                    wrong_answer = self._summary(self._send(endpoint, data(wrong_value)))
                    self.assertNotEqual(500, unencodable_answer[0], unencodable_answer)
                    self.assertEqual(wrong_answer, unencodable_answer)
                finally:
                    self._remove_tokens()
                    delete_policies(["userstore", "passthru", "authcache", "password_reset"])

    def _start_pin_change(self) -> str:
        token = init_token({"serial": "CHPIN", "type": "spass", "pin": "pin"}, user=User("cornelius", self.realm1))
        token.set_next_pin_change(diff="-1d")
        res = self._send("/validate/check", {"serial": "CHPIN", "pass": "pin"})
        self.assertEqual("Please enter a new PIN", res.json["detail"]["message"], res.json)
        return res.json["detail"]["transaction_id"]

    def _answer_pin_change(self, transaction_id: str, new_pin: str) -> Response:
        return self._send("/validate/check", {"serial": "CHPIN", "pass": new_pin, "transaction_id": transaction_id})

    def test_02_pin_change_via_validate(self):
        set_policy("via_validate", scope=SCOPE.AUTH, action=PolicyAction.CHANGE_PIN_VIA_VALIDATE)

        # A new PIN with an unencodable character fails like a PIN that a contents policy refuses
        set_policy("pin_contents", scope=SCOPE.USER, action=f"{PolicyAction.OTPPINCONTENTS}=-c")
        refused_by_policy = self._summary(self._answer_pin_change(self._start_pin_change(), "abc"))
        remove_token("CHPIN")
        delete_policies(["pin_contents"])
        transaction_id = self._start_pin_change()
        unencodable_answer = self._summary(self._answer_pin_change(transaction_id, UNENCODABLE + "abc"))
        self.assertEqual(refused_by_policy, unencodable_answer)
        # The challenge is still open, as after a refusal by the policy
        res = self._answer_pin_change(transaction_id, "newpin")
        self.assertEqual("Please enter the new PIN again", res.json["detail"]["message"], res.json)
        remove_token("CHPIN")

        # The confirmation with an unencodable character fails like a confirmation that does not match
        answers = []
        for confirmation in (UNENCODABLE + "abc", "otherpin"):
            transaction_id = self._start_pin_change()
            res = self._answer_pin_change(transaction_id, "newpin")
            res = self._answer_pin_change(res.json["detail"]["transaction_id"], confirmation)
            answers.append(self._summary(res))
            remove_token("CHPIN")
        self.assertNotEqual(500, answers[0][0], answers[0])
        self.assertEqual(answers[1], answers[0])

    @smtpmock.activate
    def test_03_new_password_of_a_user_is_refused(self):
        smtpmock.setdata(response={"r@example.com": (200, "OK")})
        save_resolver(SQL_RESOLVER)
        set_realm("unencodable", [{"name": "unencodable"}])
        create_user("unencodable", {"username": "recoveruser", "email": "r@example.com"}, password="old")
        set_policy("password_reset", scope=SCOPE.USER, action=PolicyAction.PASSWORDRESET)
        add_smtpserver("recover_smtp", server="1.2.3.4", sender="pi@localhost")
        set_privacyidea_config("recovery.identifier", "recover_smtp")
        create_recoverycode(User("recoveruser", "unencodable"), recoverycode="reccode")
        set_policy("register", scope=SCOPE.REGISTER,
                   action=f"{PolicyAction.REALM}=unencodable, {PolicyAction.RESOLVER}=unencodable, "
                          f"{PolicyAction.EMAILCONFIG}=recover_smtp")
        message = "ERR905: The password contains characters that are not valid Unicode."
        rows = {
            "create user": ("/user/", {"user": "newuser", "resolver": "unencodable", "password": UNENCODABLE},
                            "POST", True),
            "update user": ("/user/", {"user": "recoveruser", "resolver": "unencodable", "password": UNENCODABLE},
                            "PUT", True),
            "register": ("/register", {"username": "newuser", "surname": "S", "givenname": "G",
                                       "email": "r@example.com", "password": UNENCODABLE}, "POST", False),
            "password reset": ("/recover/reset", {"user": "recoveruser", "realm": "unencodable",
                                                  "recoverycode": "reccode", "password": UNENCODABLE}, "POST", False),
        }
        for name, (endpoint, data, method, auth) in rows.items():
            with self.subTest(path=name):
                res = self._send(endpoint, data, method=method, auth=auth)
                self.assertEqual(400, res.status_code, res.json)
                self.assertEqual(message, res.json["result"]["error"]["message"])
        # Nothing changed: no new user, the old password, and the recovery code is still valid
        self.assertFalse(User("newuser", "unencodable").exist())
        self.assertEqual([], get_tokens(user=User("recoveruser", "unencodable")))
        self.assertTrue(User("recoveruser", "unencodable").check_password("old"))
        res = self._send("/recover/reset", {"user": "recoveruser", "realm": "unencodable", "recoverycode": "reccode",
                                            "password": "newpassword"})
        self.assertTrue(res.json["result"]["value"], res.json)

    def _offline_hotp(self) -> None:
        """A HOTP token of cornelius with the PIN "pin", attached offline to pippin (192.168.0.2) with 2 values."""
        self._cornelius_hotp()
        save_machine_resolver({"name": "unencodable_hosts", "type": "hosts", "filename": HOSTSFILE})
        self.addCleanup(delete_machine_resolver, "unencodable_hosts")
        attach_token("HOTP1", "offline", hostname="pippin", resolver_name="unencodable_hosts", options={"count": 2})

    def _from_pippin(self, endpoint: str, data: dict) -> Response:
        with self.app.test_request_context(endpoint, method="POST", json=data,
                                           environ_base={"REMOTE_ADDR": "192.168.0.2"}):
            return self.app.full_dispatch_request()

    @staticmethod
    def _offline_summary(res: Response) -> tuple:
        """The status, the result and the number of offline values. The values differ in each answer."""
        offline = ((res.json or {}).get("auth_items") or {}).get("offline") or [{}]
        return UnencodablePasswordTestCase._summary(res) + (len(offline[0].get("response") or {}),)

    def test_04_offline_values_tell_no_more_than_for_a_wrong_pin(self):
        # The online login gives the offline values for the counters 1 and 2
        self._offline_hotp()
        res = self._from_pippin("/validate/check", {"user": "cornelius", "pass": "pin" + HOTP_VALUES[0]})
        refilltoken = res.json["auth_items"]["offline"][0]["refilltoken"]

        # A refill with a wrong PIN gives new values that the client can not use. A PIN with an unencodable
        # character gives the same answer.
        answers = {}
        for pin, otp in (("wrongpin", HOTP_VALUES[1]), (UNENCODABLE, HOTP_VALUES[2])):
            res = self._from_pippin("/validate/offlinerefill",
                                    {"serial": "HOTP1", "pass": pin + otp, "refilltoken": refilltoken})
            answers[pin] = self._offline_summary(res)
            refilltoken = ((res.json or {}).get("auth_items") or {}).get("offline", [{}])[0].get("refilltoken")
        # Each refill replaces the one value that the client used
        self.assertEqual((200, True, True, 1), answers["wrongpin"][:3] + answers["wrongpin"][-1:])
        self.assertEqual(answers["wrongpin"], answers[UNENCODABLE])

        # An unencodable OTP value fails like a wrong OTP value
        answers = []
        for otp in (UNENCODABLE * 6, "000000"):
            res = self._from_pippin("/validate/offlinerefill",
                                    {"serial": "HOTP1", "pass": "pin" + otp, "refilltoken": refilltoken})
            answers.append(self._offline_summary(res))
        self.assertEqual(400, answers[1][0], answers[1])
        self.assertEqual(answers[1], answers[0])

    def test_05_test_request_to_a_privacyidea_server_is_refused(self):
        rows = {
            "password": ({"username": "cornelius", "password": UNENCODABLE},
                         "ERR905: The password contains characters that are not valid Unicode."),
            "user name": ({"username": UNENCODABLE, "password": "test"},
                          "ERR905: The user name contains characters that are not valid Unicode."),
        }
        for name, (data, message) in rows.items():
            with self.subTest(value=name):
                # No request is registered: a request to the server fails the test
                with responses.RequestsMock():
                    res = self._send("/privacyideaserver/test_request",
                                     {"identifier": "remote", "url": REMOTE_URL, **data}, auth=True)
                self.assertEqual(400, res.status_code, res.json)
                self.assertEqual(message, res.json["result"]["error"]["message"])
