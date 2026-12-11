# SPDX-FileCopyrightText: 2020 NetKnights GmbH <https://netknights.it>
# SPDX-License-Identifier: AGPL-3.0-or-later
import datetime
import json
import logging
import threading
import time
from base64 import b32encode, b64decode
from urllib.parse import parse_qs, parse_qsl, urlsplit

from unittest import mock
from flask import Flask
from cryptography.hazmat.backends import default_backend
from cryptography.hazmat.primitives import serialization, hashes
from cryptography.hazmat.primitives.asymmetric import ec, rsa, padding
from cryptography.hazmat.primitives.asymmetric.rsa import RSAPublicKey
from sqlalchemy.orm.exc import StaleDataError
import rfc8785
from testfixtures import LogCapture

from flask import Response

from privacyidea.lib.cache import ChallengeDTO
from privacyidea.lib.challenge import get_challenges, delete_challenges
from privacyidea.lib.conditional_access.authentication_event_types import AuthEventType, AuthEventReason
from privacyidea.lib.conditional_access.engine import is_user_locked
from privacyidea.lib.config import set_privacyidea_config, delete_privacyidea_config
from privacyidea.lib.policies.actions import PolicyAction
from privacyidea.lib.policy import SCOPE, set_policy, delete_policy, delete_policies
from privacyidea.lib.realm import set_realm, set_default_realm, delete_realm
from privacyidea.lib.resolver import save_resolver, delete_resolver
from privacyidea.lib.smsprovider.FirebaseProvider import FirebaseConfig
from privacyidea.lib.smsprovider.SMSProvider import set_smsgateway, delete_smsgateway
from privacyidea.lib.token import (get_tokens, init_token, remove_token,
                                   get_one_token, enable_token)
from privacyidea.lib.tokenclass import ClientMode, ChallengeSession
from privacyidea.lib.tokenrolloutstate import RolloutState
from privacyidea.lib.tokens.push_types import PushAllowPolling, PushDeclineReason, PushKeyAlgorithm
from privacyidea.lib.tokens.pushtoken import (PushAction, strip_pem_headers, POLL_ONLY,
                                              DEFAULT_CHALLENGE_TEXT, NOT_SENT_CHALLENGE_TEXT, PushMode,
                                              PushTokenClass)
from privacyidea.lib.user import User
from privacyidea.lib.utils import to_bytes, to_unicode, AUTH_RESPONSE
from privacyidea.models import db, Challenge
from privacyidea.models.authentication_log import AuthenticationLog
from privacyidea.models.authentication_log_reason import AuthenticationLogReason
from privacyidea.models.authentication_log_token import AuthenticationLogToken
from privacyidea.models.utils import utc_now
from . import ldap3mock
from .authlog_utils import assert_authentication_log, assert_authentication_log_entry
from .base import MyApiTestCase, force_expire_challenges
from .conditional_access_base import ConditionalAccessApiTestCase, ConditionalAccessFixtureMixin
from .push_key_utils import (SmartphoneKey, sign_data as sign_push_data, load_server_public_key,
                             load_public_key_from_detail, verify_b32_signature)
from .test_api_conditional_access import _GateContract, _PostResponseGateContract, _UserGateContract

PWFILE = "tests/testdata/passwords"
HOSTSFILE = "tests/testdata/hosts"
DICT_FILE = "tests/testdata/dictionary"
FIREBASE_FILE = "tests/testdata/firebase-test.json"
CLIENT_FILE = "tests/testdata/google-services.json"
# What a server of this version can do at enrollment, sent as "capabilities" in every enrollment URL
SERVER_ENROLLMENT_CAPABILITIES_JSON = '{"key_algorithm":{"values":["rsa_4096","secp256r1"]}}'
FB_CONFIG_VALS = {
    FirebaseConfig.JSON_CONFIG: FIREBASE_FILE}
REGISTRATION_URL = "http://test/ttype/push"
TTL = "10"


def clear_log():
    db.session.query(AuthenticationLogToken).delete()
    db.session.query(AuthenticationLogReason).delete()
    db.session.query(AuthenticationLog).delete()
    db.session.commit()


class _PushSmartphoneAnswer(threading.Thread):
    """
    Background thread that simulates the smartphone answering the pending push_wait challenge
    through the real /ttype/push endpoints. /validate/check blocks during push_wait, so the
    answer must arrive from another thread. It polls /ttype/push by serial for the pending nonce
    and posts the signed response. After ``join()``, ``nonce`` holds the captured challenge nonce
    (or ``None`` if no challenge appeared) and ``response`` holds the JSON of the answer POST.

    :param mode: 'accept' (valid signature), 'decline' (valid signature with the decline flag),
        'fail' (invalid signature) or 'capture' (only capture the nonce, do not answer, so the
        push_wait times out)
    """

    def __init__(self, app: Flask, private_key: rsa.RSAPrivateKey | ec.EllipticCurvePrivateKey, serial: str,
                 mode: str = "accept", decline_reason: str | None = None) -> None:
        super().__init__()
        self.app = app
        self.private_key = private_key
        self.serial = serial
        self.mode = mode
        self.decline_reason = decline_reason
        self.nonce = None
        self.transaction_id = None
        self.response = None

    def run(self) -> None:
        nonce = None
        for _ in range(50):
            timestamp = datetime.datetime.now(tz=datetime.UTC).isoformat()
            poll_sig = sign_push_data(self.private_key, f"{self.serial}|{timestamp}".encode())
            with self.app.test_request_context('/ttype/push', method='GET',
                                               query_string={"serial": self.serial,
                                                             "timestamp": timestamp,
                                                             "signature": b32encode(poll_sig)}):
                value = self.app.full_dispatch_request().json["result"]["value"]
            if value:
                nonce = value[0]["nonce"]
                break
            time.sleep(0.2)
        if not nonce:
            return
        self.nonce = nonce
        with self.app.app_context():
            challenges = get_challenges(serial=self.serial)
            if challenges:
                self.transaction_id = challenges[0].transaction_id
        if self.mode == "capture":
            return
        sign_data = f"{nonce}|{self.serial}"
        if self.mode == "decline":
            sign_data += "|decline"
            if self.decline_reason:
                sign_data += f"|{self.decline_reason}"
        elif self.mode == "fail":
            # Sign data the server will not reconstruct, so the signature check fails
            sign_data = f"{nonce}|{self.serial}_wrong"
        answer_sig = sign_push_data(self.private_key, sign_data.encode("utf8"))
        data = {"serial": self.serial, "signature": b32encode(answer_sig)}
        if self.mode == "decline":
            data["decline"] = "1"
            if self.decline_reason:
                data["decline_reason"] = self.decline_reason
        with self.app.test_request_context('/ttype/push', method='POST', data=data):
            self.response = self.app.full_dispatch_request().json


class PushTokenTestMixin:
    """
    Shared fixtures for push token API tests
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
    smartphone_key = SmartphoneKey(smartphone_private_key)
    serial_push = "PIPU001"

    def _enroll_push_token(self) -> None:
        """Enroll a push token for "selfservice" (the two smartphone-side steps)."""
        with self.app.test_request_context('/token/init', method='POST',
                                           data={"type": "push", "pin": "push_pin",
                                                 "user": "selfservice", "realm": self.realm1,
                                                 "serial": self.serial_push, "genkey": 1},
                                           headers={'Authorization': self.at}):
            enrollment_credential = self.app.full_dispatch_request().json["detail"]["enrollment_credential"]
        with self.app.test_request_context('/ttype/push', method='POST',
                                           data={"enrollment_credential": enrollment_credential,
                                                 "serial": self.serial_push,
                                                 "pubkey": self.smartphone_public_key_pem_urlsafe,
                                                 "fbtoken": "firebaseT"}):
            self.assertEqual(200, self.app.full_dispatch_request().status_code)


class PushAPITestCase(PushTokenTestMixin, ConditionalAccessFixtureMixin, MyApiTestCase):
    """
    test the api.validate endpoints
    """

    def test_00_create_realms(self):
        self.setUp_user_realms()

    def test_01_push_token_reorder_list(self):
        """
        * Policy push_wait
        * The user has two tokens. SPASS and Push with the same PIN.

        A /validate/check request is sent with this PIN.
        The PIN could trigger a challenge response with the Push, but since the
        token list is reordered and the Spass token already successfully authenticates,
        the push token is not evaluated anymore.
        """
        # set policy
        set_policy("push1", action=f"{PushAction.WAIT}=20", scope=SCOPE.AUTH)
        set_policy("push2", scope=SCOPE.ENROLL,
                   action=f"{PushAction.FIREBASE_CONFIG}={self.firebase_config_name},"
                          f"{PushAction.REGISTRATION_URL}={REGISTRATION_URL},"
                          f"{PushAction.TTL}={TTL}")
        # Create push config
        r = set_smsgateway(self.firebase_config_name,
                           'privacyidea.lib.smsprovider.FirebaseProvider.FirebaseProvider',
                           "myFB", FB_CONFIG_VALS)
        self.assertTrue(r > 0)

        # create push token for user
        # 1st step
        with self.app.test_request_context('/token/init',
                                           method='POST',
                                           data={"type": "push",
                                                 "pin": "otppin",
                                                 "user": "selfservice",
                                                 "realm": self.realm1,
                                                 "serial": self.serial_push,
                                                 "genkey": 1},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertEqual(res.status_code, 200)
            detail = res.json.get("detail")
            serial = detail.get("serial")
            self.assertEqual(detail.get("rollout_state"), RolloutState.CLIENTWAIT)
            self.assertTrue("pushurl" in detail)
            # check that the new URL contains the serial number
            self.assertTrue("&serial=PIPU" in detail.get("pushurl").get("value"))
            self.assertFalse("otpkey" in detail)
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
            detail = res.json.get("detail")
            # still the same serial number
            self.assertEqual(serial, detail.get("serial"))
            self.assertEqual(detail.get("rollout_state"), RolloutState.ENROLLED)
            # Now the smartphone gets a public key from the server
            augmented_pubkey = (f"-----BEGIN RSA PUBLIC KEY-----\n{detail.get('public_key')}\n"
                                "-----END RSA PUBLIC KEY-----\n")
            parsed_server_pubkey = serialization.load_pem_public_key(
                to_bytes(augmented_pubkey),
                default_backend())
            self.assertIsInstance(parsed_server_pubkey, RSAPublicKey)
            pubkey = detail.get("public_key")

            # Now check, what is in the token in the database
            tokens = get_tokens(serial=serial)
            self.assertEqual(len(tokens), 1)
            token_obj = tokens[0]
            self.assertEqual(token_obj.token.rollout_state, RolloutState.ENROLLED)
            self.assertTrue(token_obj.token.active)
            tokeninfo = token_obj.get_tokeninfo()
            self.assertEqual(tokeninfo.get("public_key_smartphone"), self.smartphone_public_key_pem_urlsafe)
            self.assertEqual(tokeninfo.get("firebase_token"), "firebaseT")
            self.assertEqual(tokeninfo.get("public_key_server").strip().strip("-BEGIN END RSA PUBLIC KEY-").strip(),
                             pubkey)
            # The token should also contain the firebase config
            self.assertEqual(tokeninfo.get(PushAction.FIREBASE_CONFIG), self.firebase_config_name)

        # create spass token for user
        init_token({"serial": "spass01", "type": "spass", "pin": "otppin"},
                   user=User("selfservice", self.realm1))

        # check, if the user has two tokens, now
        tokens = get_tokens(user=User("selfservice", self.realm1))
        self.assertEqual(2, len(tokens))
        # get_tokens has no ORDER BY, so the tokens are identified by type rather than by
        # position. PostgreSQL returns them in the order the rows happen to sit in the table.
        self.assertEqual({"push", "spass"}, {token.type for token in tokens})
        # authenticate with spass
        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"user": "selfservice",
                                                 "realm": self.realm1,
                                                 "pass": "otppin"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(res.status_code, 200)
            data = res.json
            self.assertTrue(data.get("result").get("value"))
            # successful auth with spass
            self.assertEqual("spass", data.get("detail").get("type"))

        remove_token(self.serial_push)
        remove_token("spass01")
        delete_policy("push1")
        delete_policy("push2")

    def test_02_push_token_do_not_wait_if_disabled(self):
        """
        * Policy push_wait
        * The user has two tokens. HOTP chal-resp and Push with the same PIN.
        * But in this case, the push token is disabled.
        * The user should get the response immediately.

        A /validate/check request is sent with this PIN.
        The PIN will only trigger the HOTP, push will not wait, since it is disabled.
        """
        # set policy
        set_policy("push1", action=f"{PushAction.WAIT}=20", scope=SCOPE.AUTH)
        set_policy("push2", scope=SCOPE.ENROLL,
                   action=f"{PushAction.FIREBASE_CONFIG}={self.firebase_config_name},"
                          f"{PushAction.REGISTRATION_URL}={REGISTRATION_URL}")
        set_policy("chalresp", action=f"{PolicyAction.CHALLENGERESPONSE}=hotp", scope=SCOPE.AUTH)
        # Create push config
        r = set_smsgateway(self.firebase_config_name,
                           'privacyidea.lib.smsprovider.FirebaseProvider.FirebaseProvider',
                           "myFB", FB_CONFIG_VALS)
        self.assertTrue(r > 0)

        # create push token for user
        # 1st step
        with self.app.test_request_context('/token/init',
                                           method='POST',
                                           data={"type": "push",
                                                 "pin": "otppin",
                                                 "user": "selfservice",
                                                 "realm": self.realm1,
                                                 "serial": self.serial_push,
                                                 "genkey": 1},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertEqual(res.status_code, 200)
            detail = res.json.get("detail")
            serial = detail.get("serial")
            self.assertEqual(detail.get("rollout_state"), RolloutState.CLIENTWAIT)
            self.assertTrue("pushurl" in detail)
            # check that the new URL contains the serial number
            self.assertTrue("&serial=PIPU" in detail.get("pushurl").get("value"))
            self.assertFalse("otpkey" in detail)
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
            detail = res.json.get("detail")
            # still the same serial number
            self.assertEqual(serial, detail.get("serial"))
            self.assertEqual(detail.get("rollout_state"), RolloutState.ENROLLED)
            # Now the smartphone gets a public key from the server
            augmented_pubkey = (f"-----BEGIN RSA PUBLIC KEY-----\n{detail.get('public_key')}\n"
                                "-----END RSA PUBLIC KEY-----\n")
            parsed_server_pubkey = serialization.load_pem_public_key(
                to_bytes(augmented_pubkey),
                default_backend())
            self.assertIsInstance(parsed_server_pubkey, RSAPublicKey)
            pubkey = detail.get("public_key")

            # Now check, what is in the token in the database
            tokens = get_tokens(serial=serial)
            self.assertEqual(len(tokens), 1)
            token_obj = tokens[0]
            self.assertEqual(token_obj.token.rollout_state, RolloutState.ENROLLED)
            self.assertTrue(token_obj.token.active)
            tokeninfo = token_obj.get_tokeninfo()
            self.assertEqual(tokeninfo.get("public_key_smartphone"), self.smartphone_public_key_pem_urlsafe)
            self.assertEqual(tokeninfo.get("firebase_token"), "firebaseT")
            self.assertEqual(tokeninfo.get("public_key_server").strip().strip("-BEGIN END RSA PUBLIC KEY-").strip(),
                             pubkey)
            # The token should also contain the firebase config
            self.assertEqual(tokeninfo.get(PushAction.FIREBASE_CONFIG), self.firebase_config_name)

        # create HOTP token for user
        init_token({"serial": "hotp01", "type": "hotp", "pin": "otppin",
                    "otpkey": self.otpkey},
                   user=User("selfservice", self.realm1))

        # disable the push token
        enable_token(self.serial_push, False)
        # check, if the user has two tokens, now
        tokens = get_tokens(user=User("selfservice", self.realm1))
        self.assertEqual(2, len(tokens))
        # get_tokens has no ORDER BY, so the tokens are identified by type rather than by
        # position. PostgreSQL returns them in the order the rows happen to sit in the table.
        tokens_by_type = {token.type: token for token in tokens}
        self.assertEqual({"push", "hotp"}, set(tokens_by_type))
        self.assertFalse(tokens_by_type["push"].is_active())

        # authenticate with hotp
        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"user": "selfservice",
                                                 "realm": self.realm1,
                                                 "pass": "otppin"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(res.status_code, 200)
            data = res.json
            self.assertFalse(data.get("result").get("value"))
            # This is the auth-request for the HOTP token
            detail = data.get("detail")
            multi_challenge = detail.get("multi_challenge")
            self.assertEqual(multi_challenge[0].get("type"), "hotp")
            self.assertEqual(multi_challenge[0].get("serial"), "hotp01")
            self.assertEqual("interactive", multi_challenge[0].get("client_mode"))

        remove_token(self.serial_push)
        remove_token("hotp01")
        delete_policy("push1")
        delete_policy("push2")
        delete_policy("chalresp")

    def test_03_unfinished_enrolled_push_token(self):
        """
        * The user has a push token where the enrollment process was not completed

        A /validate/check request is sent with this PIN.
        """
        # set policy
        set_policy("push2", scope=SCOPE.ENROLL,
                   action=f"{PushAction.FIREBASE_CONFIG}={self.firebase_config_name},"
                          f"{PushAction.REGISTRATION_URL}={REGISTRATION_URL}")
        # Create push config
        r = set_smsgateway(self.firebase_config_name,
                           'privacyidea.lib.smsprovider.FirebaseProvider.FirebaseProvider',
                           "myFB", FB_CONFIG_VALS)
        self.assertTrue(r > 0)

        # create push token for user
        # 1st step
        with self.app.test_request_context('/token/init',
                                           method='POST',
                                           data={"type": "push",
                                                 "pin": "otppin",
                                                 "user": "selfservice",
                                                 "realm": self.realm1,
                                                 "serial": self.serial_push,
                                                 "genkey": 1},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertEqual(res.status_code, 200)
            detail = res.json.get("detail")
            self.assertEqual(detail.get("rollout_state"), RolloutState.CLIENTWAIT)
            self.assertTrue("pushurl" in detail)
            # check that the new URL contains the serial number
            self.assertTrue("&serial=PIPU" in detail.get("pushurl").get("value"))
            self.assertFalse("otpkey" in detail)

        # We skip the 2nd step of the enrollment!
        # But we activate the token on purpose!
        enable_token(self.serial_push)

        # authenticate with push
        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"user": "selfservice",
                                                 "realm": self.realm1,
                                                 "pass": "otppin"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(res.status_code, 200)
            data = res.json
            self.assertFalse(data.get("result").get("value"))
            detail = data.get("detail")
            self.assertEqual(detail.get("message"), "Token is not yet enrolled")

        remove_token(self.serial_push)
        delete_policy("push2")

    @ldap3mock.activate
    def test_10_enroll_push(self):
        from .test_api_validate import LDAPDirectory

        # Init LDAP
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

        # create realm
        set_realm("ldaprealm", resolvers=[{'name': "catchall"}])
        set_default_realm("ldaprealm")

        # 1. set policies.
        set_policy("pol_passthru", scope=SCOPE.AUTH, action=PolicyAction.PASSTHRU)

        set_policy("pol_tokenlabel", scope=SCOPE.ENROLL, action=f"{PolicyAction.TOKENLABEL}=Pushy")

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

        # Set Policy scope:auth, action:enroll_via_multichallenge=push
        set_policy("pol_multienroll", scope=SCOPE.AUTH,
                   action=f"{PolicyAction.ENROLL_VIA_MULTICHALLENGE}=push")
        # Set Policy scope:enrollment, action:push_config
        set_policy("pol_push2", scope=SCOPE.ENROLL,
                   action=f"{PushAction.FIREBASE_CONFIG}={self.firebase_config_name},"
                          f"{PushAction.REGISTRATION_URL}={REGISTRATION_URL},"
                          f"{PushAction.SSL_VERIFY}=1,"
                          f"{PushAction.TTL}={TTL}")
        # Create push config
        r = set_smsgateway(self.firebase_config_name,
                           'privacyidea.lib.smsprovider.FirebaseProvider.FirebaseProvider',
                           "myFB", FB_CONFIG_VALS)
        self.assertTrue(r > 0)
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
            self.assertTrue("Please scan the QR code!" in detail.get("message"), detail.get("message"))
            self.assertTrue(detail.get(PolicyAction.ENROLL_VIA_MULTICHALLENGE))
            self.assertFalse(detail.get(PolicyAction.ENROLL_VIA_MULTICHALLENGE_OPTIONAL))
            # Get image and client_mode
            self.assertEqual(ClientMode.POLL, detail.get("client_mode"))
            # Check, that multi_challenge is also contained.
            self.assertEqual(ClientMode.POLL, detail.get("multi_challenge")[0].get("client_mode"))
            self.assertIn("image", detail)
            self.assertIn("link", detail)
            link = detail.get("link")
            self.assertTrue(link.startswith("otpauth://pipush"))
            serial = detail.get("serial")

        # The Application starts polling, if the token is enrolled
        with self.app.test_request_context('/validate/polltransaction',
                                           method='GET',
                                           query_string={"transaction_id": transaction_id}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            self.assertTrue(result.get("status"))
            # The token is not yet enrolled.
            self.assertFalse(result.get("value"))

        # The smartphone finalizes the rollout
        tok = get_one_token(serial=serial)
        enrollment_credential = tok.get_tokeninfo("enrollment_credential")
        with self.app.test_request_context('/ttype/push',
                                           method='POST',
                                           data={"enrollment_credential": enrollment_credential,
                                                 "serial": serial,
                                                 "pubkey": self.smartphone_public_key_pem_urlsafe,
                                                 "fbtoken": "firebaseT"}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            detail = res.json.get("detail")
            # still the same serial number
            self.assertEqual(serial, detail.get("serial"))
            self.assertEqual(detail.get("rollout_state"), RolloutState.ENROLLED)
            # Now the smartphone gets a public key from the server
            augmented_pubkey = (f"-----BEGIN RSA PUBLIC KEY-----\n{detail.get('public_key')}\n"
                                "-----END RSA PUBLIC KEY-----\n")
            parsed_server_pubkey = serialization.load_pem_public_key(
                to_bytes(augmented_pubkey),
                default_backend())
            self.assertIsInstance(parsed_server_pubkey, RSAPublicKey)
            pubkey = detail.get("public_key")

            # Now check, what is in the token in the database
            toks = get_tokens(serial=serial)
            self.assertEqual(len(toks), 1)
            token_obj = toks[0]
            self.assertEqual(token_obj.token.rollout_state, RolloutState.ENROLLED)
            self.assertTrue(token_obj.token.active)
            tokeninfo = token_obj.get_tokeninfo()
            self.assertEqual(tokeninfo.get("public_key_smartphone"), self.smartphone_public_key_pem_urlsafe)
            self.assertEqual(tokeninfo.get("firebase_token"), "firebaseT")
            self.assertEqual(tokeninfo.get("public_key_server").strip().strip("-BEGIN END RSA PUBLIC KEY-").strip(),
                             pubkey)
            # The token should also contain the firebase config
            self.assertEqual(tokeninfo.get(PushAction.FIREBASE_CONFIG), self.firebase_config_name)

        # The Application polls, if the token is readily enrolled
        with self.app.test_request_context('/validate/polltransaction',
                                           method='GET',
                                           query_string={"transaction_id": transaction_id}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            self.assertTrue(result.get("status"))
            # Now, the token is enrolled.
            self.assertTrue(result.get("value"))

        # The Application sends /validate/check to finalize the authentication/enrollment
        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"user": "alice",
                                                 "transaction_id": transaction_id,
                                                 "pass": ""}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            self.assertTrue(result.get("status"))
            self.assertTrue(result.get("value"))
            self.assertEqual(result.get("authentication"), "ACCEPT")

        # Cleanup
        delete_policy("pol_passthru")
        delete_policy("pol_multienroll")
        delete_policy("pol_push2")
        remove_token(serial)
        delete_realm("ldaprealm")
        delete_resolver("catchall")

    def _setup_multichallenge_push_enrollment(self):
        """Configure LDAP passthru + ENROLL_VIA_MULTICHALLENGE=push. Returns nothing;
        the caller is responsible for _teardown_multichallenge_push_enrollment()."""
        from .test_api_validate import LDAPDirectory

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
        set_realm("ldaprealm", resolvers=[{'name': "catchall"}])
        set_default_realm("ldaprealm")

        set_policy("pol_passthru", scope=SCOPE.AUTH, action=PolicyAction.PASSTHRU)
        set_policy("pol_tokenlabel", scope=SCOPE.ENROLL, action=f"{PolicyAction.TOKENLABEL}=Pushy")
        set_policy("pol_multienroll", scope=SCOPE.AUTH,
                   action=f"{PolicyAction.ENROLL_VIA_MULTICHALLENGE}=push")
        set_policy("pol_push2", scope=SCOPE.ENROLL,
                   action=f"{PushAction.FIREBASE_CONFIG}={self.firebase_config_name},"
                          f"{PushAction.REGISTRATION_URL}={REGISTRATION_URL},"
                          f"{PushAction.SSL_VERIFY}=1,"
                          f"{PushAction.TTL}={TTL}")
        r = set_smsgateway(self.firebase_config_name,
                           'privacyidea.lib.smsprovider.FirebaseProvider.FirebaseProvider',
                           "myFB", FB_CONFIG_VALS)
        self.assertTrue(r > 0)

    def _teardown_multichallenge_push_enrollment(self, serial=None):
        delete_policy("pol_passthru")
        delete_policy("pol_tokenlabel")
        delete_policy("pol_multienroll")
        delete_policy("pol_push2")
        if serial:
            remove_token(serial)
        delete_realm("ldaprealm")
        delete_resolver("catchall")

    def _enroll_and_answer_push(self):
        """Trigger a multichallenge push enrollment and let the smartphone answer it
        (rollout step 2). Returns (serial, transaction_id) with the enrollment
        challenge marked answered (otp_valid set)."""
        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"user": "alice", "pass": "alicepw"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code)
            detail = res.json.get("detail")
            transaction_id = detail.get("transaction_id")
            serial = detail.get("serial")

        # The smartphone finalizes the rollout, which marks the challenge as answered
        tok = get_one_token(serial=serial)
        enrollment_credential = tok.get_tokeninfo("enrollment_credential")
        with self.app.test_request_context('/ttype/push',
                                           method='POST',
                                           data={"enrollment_credential": enrollment_credential,
                                                 "serial": serial,
                                                 "pubkey": self.smartphone_public_key_pem_urlsafe,
                                                 "fbtoken": "firebaseT"}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
        return serial, transaction_id

    @ldap3mock.activate
    def test_10a_finalize_enroll_push_within_grace(self):
        # An enrollment challenge answered by the smartphone (otp_valid set during the
        # rollout) can be finalized by the application after the original challenge
        # validity has passed: answering extends the expiration by the finalize grace,
        # so the pending /validate/check still succeeds. The user may take longer than
        # the challenge validity to scan the QR and confirm.
        set_privacyidea_config("PushChallengeValidityTime", 120)
        set_privacyidea_config("PushChallengeFinalizeGrace", 300)
        self._setup_multichallenge_push_enrollment()

        serial, transaction_id = self._enroll_and_answer_push()

        # The challenge is answered (otp_valid flipped to 1) and answering pushed the
        # expiration out by the finalize grace, so it is still valid well beyond the
        # 120s answer window - which is what lets the (possibly delayed) finalize succeed.
        chal = get_challenges(serial=serial, transaction_id=transaction_id)[0]
        self.assertTrue(chal.get_otp_status()[1])
        self.assertTrue(chal.is_valid())
        self.assertGreater((chal.expiration - utc_now()).total_seconds(), 200)

        # The application finalizes via /validate/check with empty pass: succeeds
        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"user": "alice",
                                                 "transaction_id": transaction_id,
                                                 "pass": ""}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            result = res.json.get("result")
            self.assertTrue(result.get("value"), res.json)
            self.assertEqual(result.get("authentication"), "ACCEPT", res.json)

        self._teardown_multichallenge_push_enrollment(serial)
        delete_privacyidea_config("PushChallengeValidityTime")
        delete_privacyidea_config("PushChallengeFinalizeGrace")

    @ldap3mock.activate
    def test_10a2_finalize_enroll_push_after_grace_fails(self):
        # Once the finalize window (validity + grace) has elapsed, the answered
        # enrollment challenge can no longer be redeemed: a late /validate/check must
        # not complete the authentication. (The token itself is already enrolled - the
        # smartphone registered in step 2 - but this login is not finalized.)
        # Identical in both backends.
        self._setup_multichallenge_push_enrollment()

        serial, transaction_id = self._enroll_and_answer_push()

        # Simulate a finalize arriving after the whole finalize window elapsed.
        force_expire_challenges(transaction_id)
        self.assertFalse(get_challenges(serial=serial, transaction_id=transaction_id)[0].is_valid())

        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"user": "alice",
                                                 "transaction_id": transaction_id,
                                                 "pass": ""}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            self.assertFalse(res.json.get("result").get("value"), res.json)

        self._teardown_multichallenge_push_enrollment(serial)

    @ldap3mock.activate
    def test_10b_finalize_enroll_push_before_smartphone_confirms(self):
        # Regression test: while the enrollment challenge is still pending (the
        # smartphone has not confirmed the rollout yet, so otp_valid is unset), a
        # /validate/check poll must not authenticate. The pending enrollment
        # challenge must be skipped, not treated as answered.
        from .test_api_validate import LDAPDirectory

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
        set_realm("ldaprealm", resolvers=[{'name': "catchall"}])
        set_default_realm("ldaprealm")

        set_policy("pol_passthru", scope=SCOPE.AUTH, action=PolicyAction.PASSTHRU)
        set_policy("pol_tokenlabel", scope=SCOPE.ENROLL, action=f"{PolicyAction.TOKENLABEL}=Pushy")
        set_policy("pol_multienroll", scope=SCOPE.AUTH,
                   action=f"{PolicyAction.ENROLL_VIA_MULTICHALLENGE}=push")
        set_policy("pol_push2", scope=SCOPE.ENROLL,
                   action=f"{PushAction.FIREBASE_CONFIG}={self.firebase_config_name},"
                          f"{PushAction.REGISTRATION_URL}={REGISTRATION_URL},"
                          f"{PushAction.SSL_VERIFY}=1,"
                          f"{PushAction.TTL}={TTL}")
        r = set_smsgateway(self.firebase_config_name,
                           'privacyidea.lib.smsprovider.FirebaseProvider.FirebaseProvider',
                           "myFB", FB_CONFIG_VALS)
        self.assertTrue(r > 0)

        # Trigger the enrollment challenge
        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"user": "alice", "pass": "alicepw"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code)
            detail = res.json.get("detail")
            transaction_id = detail.get("transaction_id")
            serial = detail.get("serial")

        # The enrollment challenge exists but the smartphone has not finalized the
        # rollout, so it is not answered yet.
        chal = get_challenges(serial=serial, transaction_id=transaction_id)[0]
        self.assertEqual(chal.get_session(), ChallengeSession.ENROLLMENT)
        self.assertFalse(chal.get_otp_status()[1])

        # check_challenge_response must skip the still-unanswered enrollment
        # challenge (rather than treat it as answered) and report no match.
        token = get_one_token(serial=serial)
        otp_counter = token.check_challenge_response(options={"transaction_id": transaction_id})
        self.assertEqual(otp_counter, -1)

        # Cleanup
        delete_policy("pol_passthru")
        delete_policy("pol_tokenlabel")
        delete_policy("pol_multienroll")
        delete_policy("pol_push2")
        remove_token(serial)
        delete_realm("ldaprealm")
        delete_resolver("catchall")

    @ldap3mock.activate
    def test_10c_multichallenge_enrollment_offers_the_allowed_key_algorithm(self):
        # The enrollment via /validate/check reads push_key_algorithms like /token/init does
        self._setup_multichallenge_push_enrollment()
        serial = None
        try:
            set_policy("pol_push_keys", scope=SCOPE.ENROLL,
                       action=f"{PushAction.KEY_ALGORITHMS}={PushKeyAlgorithm.RSA_4096} {PushKeyAlgorithm.SECP256R1}")
            with self.app.test_request_context('/validate/check', method='POST',
                                               data={"user": "alice", "pass": "alicepw"}):
                res = self.app.full_dispatch_request()
                self.assertEqual(200, res.status_code, res.json)
                detail = res.json["detail"]
                serial = detail["serial"]
                transaction_id = detail["transaction_id"]
                # The QR code lists the algorithms in the order of the policy value
                self.assertIn(f"key_algorithm={PushKeyAlgorithm.RSA_4096}%2C{PushKeyAlgorithm.SECP256R1}",
                              detail["link"])
                self.assertEqual([SERVER_ENROLLMENT_CAPABILITIES_JSON],
                                 parse_qs(urlsplit(detail["link"]).query).get("capabilities"))

            token = get_one_token(serial=serial)
            self.assertIn(PushKeyAlgorithm.SECP256R1, token.get_tokeninfo("key_algorithms") or "")

            ec_smartphone_key = SmartphoneKey.ec()
            with self.app.test_request_context('/ttype/push', method='POST',
                                               data={"enrollment_credential": token.get_tokeninfo(
                                                         "enrollment_credential"),
                                                     "serial": serial,
                                                     "pubkey": ec_smartphone_key.public_key_urlsafe,
                                                     "fbtoken": "fbtoken-multichallenge"}):
                res = self.app.full_dispatch_request()
                self.assertEqual(200, res.status_code, res.json)
            self.assertEqual(PushKeyAlgorithm.SECP256R1, get_one_token(serial=serial).get_tokeninfo("key_algorithm"))

            with self.app.test_request_context('/validate/check', method='POST',
                                               data={"user": "alice", "transaction_id": transaction_id,
                                                     "pass": ""}):
                res = self.app.full_dispatch_request()
                self.assertTrue(res.json["result"]["value"], res.json)
        finally:
            delete_policies(["pol_push_keys"])
            self._teardown_multichallenge_push_enrollment(serial)

    def test_15_push_with_require_presence(self):
        self.setUp_user_realms()
        # Setup PUSH policies
        set_policy("push_config", scope=SCOPE.ENROLL,
                   action=f"{PushAction.FIREBASE_CONFIG}={POLL_ONLY},"
                          f"{PushAction.REGISTRATION_URL}={REGISTRATION_URL}")
        # Add the require_presence policy
        set_policy("push_require_presence", scope=SCOPE.AUTH,
                   action=f"{PushAction.REQUIRE_PRESENCE}=1")
        # Create push token for user
        # 1st step
        with self.app.test_request_context('/token/init',
                                           method='POST',
                                           data={"type": "push",
                                                 "pin": "push_pin",
                                                 "user": "selfservice",
                                                 "realm": self.realm1,
                                                 "serial": self.serial_push,
                                                 "genkey": 1},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            detail = res.json.get("detail")
            enrollment_credential = detail.get("enrollment_credential")

        # 2nd step: as performed by the smartphone
        with self.app.test_request_context('/ttype/push',
                                           method='POST',
                                           data={"enrollment_credential": enrollment_credential,
                                                 "serial": self.serial_push,
                                                 "pubkey": self.smartphone_public_key_pem_urlsafe,
                                                 "fbtoken": "firebaseT"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res)
            self.assertTrue(res.json.get("result").get("status"), res.json)
            self.assertTrue(res.json.get("result").get("value"), res.json)
            detail = res.json.get("detail")
            # Now the smartphone gets a public key from the server
            self.assertIn("public_key", detail, detail)
            self.assertEqual(RolloutState.ENROLLED, detail.get("rollout_state"), detail)

        #############################################################

        user = User("selfservice", self.realm1)

        # The PIN trigger creates the challenge -> CHALLENGE_TRIGGERED (carries the user).
        clear_log()
        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"user": "selfservice",
                                                 "pass": "push_pin"}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            detail = res.json.get("detail")
            # Get the challenge data
            transaction_id = detail.get("transaction_id")
            challenge_messages = [m.strip() for m in detail.get("message").split(",")]
            challenge = get_challenges(serial=self.serial_push, transaction_id=transaction_id)[0]
            # The correct answer is always appended to the available options
            # Updated to use JSON structure
            challenge_data = challenge.get_data()
            self.assertIsInstance(challenge_data, dict)
            self.assertEqual(challenge_data.get("type"), "push")
            self.assertEqual(challenge_data.get("mode"), PushMode.REQUIRE_PRESENCE)
            presence_answer = challenge_data.get("correct_answer")
            # Check that we get a presence required message
            challenge_text = DEFAULT_CHALLENGE_TEXT + f" Please press: {presence_answer}"
            self.assertTrue(challenge_text in challenge_messages)
        auth_log_entries = assert_authentication_log([AuthEventType.CHALLENGE_TRIGGERED])
        assert_authentication_log_entry(auth_log_entries.all[0], user=user, serials={self.serial_push},
                                        transaction_id=transaction_id, endpoint='/validate/check')

        # Poll for the challenge; polling by itself does not create an auth-log entry.
        timestamp = datetime.datetime.now(tz=datetime.UTC).isoformat()
        sign_string = f"{self.serial_push}|{timestamp}"
        sig = self.smartphone_private_key.sign(sign_string.encode('utf8'),
                                               padding.PKCS1v15(),
                                               hashes.SHA256())
        # now check that we receive the challenge when polling
        with self.app.test_request_context('/ttype/push',
                                           method='GET',
                                           query_string={"serial": self.serial_push,
                                                         "timestamp": timestamp,
                                                         "signature": b32encode(sig)}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res)
            value = res.json.get("result").get("value")
            self.assertEqual("Do you want to confirm the login?", value[0].get("question"))
            nonce = value[0].get("nonce")

        # Answer the challenge without presence option: the smartphone /ttype confirm fails (missing presence
        # answer) -> CHALLENGE_ANSWERED_FAIL
        clear_log()
        sign_string = f"{nonce}|{self.serial_push}"
        sig = self.smartphone_private_key.sign(sign_string.encode('utf8'),
                                               padding.PKCS1v15(),
                                               hashes.SHA256())
        with LogCapture(level=logging.WARNING) as lc:
            with self.app.test_request_context('/ttype/push',
                                               method='POST',
                                               query_string={"serial": self.serial_push,
                                                             "timestamp": timestamp,
                                                             "signature": b32encode(sig)}):
                res = self.app.full_dispatch_request()
                self.assertEqual(200, res.status_code, res)
                self.assertTrue(res.json.get("result").get("status"), res.json)
                # This fails since no presence_answer was given
                self.assertFalse(res.json.get("result").get("value"), res.json)
                lc.check_present(("privacyidea.lib.tokens.pushtoken", "WARNING",
                                  "'push_require_presence' Policy is set but the presence "
                                  "answer is not present in the smartphone request!"))
        auth_log_entries = assert_authentication_log([AuthEventType.CHALLENGE_ANSWERED_FAIL])
        assert_authentication_log_entry(auth_log_entries.all[0], user=user, serials={self.serial_push},
                                        transaction_id=transaction_id, endpoint='/ttype/push')

        # Finalize fails since the challenge has not been answered -> CHALLENGE_ANSWERED_FAIL
        clear_log()
        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"user": "selfservice", "pass": "",
                                                 "transaction_id": transaction_id},
                                           headers={"user_agent": "privacyidea-cp/2.0"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res)
            self.assertTrue(res.json.get("result").get("status"), res.json)
            self.assertFalse(res.json.get("result").get("value"), res.json)
            self.assertEqual("Response did not match the challenge.",
                             res.json.get("detail").get("message"), res.json)
            self.assertEqual(AUTH_RESPONSE.REJECT,
                             res.json.get("result").get("authentication"), res.json)
        auth_log_entries = assert_authentication_log([AuthEventType.CHALLENGE_ANSWERED_FAIL])
        assert_authentication_log_entry(auth_log_entries.all[0], user=user, serials={self.serial_push},
                                        client_label="privacyidea-cp/2.0", transaction_id=transaction_id,
                                        endpoint='/validate/check', reason=AuthEventReason.CHALLENGE_WRONG_RESPONSE,
                                        reasons={self.serial_push: AuthEventReason.CHALLENGE_WRONG_RESPONSE})

        # Answer with the wrong presence_answer: the smartphone /ttype confirm fails -> CHALLENGE_ANSWERED_FAIL
        clear_log()
        # Shift the presence answer character one to the right
        wrong_answer = chr(((ord(presence_answer) + 1 - 65) % 26) + 65)
        sign_string = f"{nonce}|{self.serial_push}|{wrong_answer}"
        sig = self.smartphone_private_key.sign(sign_string.encode('utf8'),
                                               padding.PKCS1v15(),
                                               hashes.SHA256())
        with self.app.test_request_context('/ttype/push',
                                           method='POST',
                                           query_string={"serial": self.serial_push,
                                                         "timestamp": timestamp,
                                                         "presence_answer": wrong_answer,
                                                         "signature": b32encode(sig)}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res)
            self.assertTrue(res.json.get("result").get("status"), res.json)
            # This fails since the wrong presence_answer was given
            self.assertFalse(res.json.get("result").get("value"), res.json)
        # A rejected answer records no outcome, so the audit entry stays empty
        self.assert_empty_string(self.find_most_recent_audit_entry(action="POST /ttype/<ttype>")["action_detail"])
        auth_log_entries = assert_authentication_log([AuthEventType.CHALLENGE_ANSWERED_FAIL])
        assert_authentication_log_entry(auth_log_entries.all[0], user=user, serials={self.serial_push},
                                        transaction_id=transaction_id, endpoint='/ttype/push')

        # Finalize still fails since the wrong answer was given -> CHALLENGE_ANSWERED_FAIL
        clear_log()
        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"user": "selfservice", "pass": "",
                                                 "transaction_id": transaction_id},
                                           headers={"user_agent": "privacyidea-cp/2.0"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res)
            self.assertTrue(res.json.get("result").get("status"), res.json)
            self.assertFalse(res.json.get("result").get("value"), res.json)
            self.assertEqual("Response did not match the challenge.",
                             res.json.get("detail").get("message"), res.json)
            self.assertEqual(AUTH_RESPONSE.REJECT,
                             res.json.get("result").get("authentication"), res.json)
        auth_log_entries = assert_authentication_log([AuthEventType.CHALLENGE_ANSWERED_FAIL])
        assert_authentication_log_entry(auth_log_entries.all[0], user=user, serials={self.serial_push},
                                        client_label="privacyidea-cp/2.0", transaction_id=transaction_id,
                                        endpoint='/validate/check', reason=AuthEventReason.CHALLENGE_WRONG_RESPONSE,
                                        reasons={self.serial_push: AuthEventReason.CHALLENGE_WRONG_RESPONSE})

        # Answer with the correct presence answer: the smartphone /ttype confirm succeeds -> CHALLENGE_ANSWERED_OK
        clear_log()
        sign_string = f"{nonce}|{self.serial_push}|{presence_answer}"
        sig = self.smartphone_private_key.sign(sign_string.encode('utf8'),
                                               padding.PKCS1v15(),
                                               hashes.SHA256())
        with self.app.test_request_context('/ttype/push',
                                           method='POST',
                                           query_string={"serial": self.serial_push,
                                                         "timestamp": timestamp,
                                                         "presence_answer": presence_answer,
                                                         "signature": b32encode(sig)}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res)
            self.assertTrue(res.json.get("result").get("status"), res.json)
            self.assertTrue(res.json.get("result").get("value"), res.json)
        # A correct presence answer is an accept, not a code_to_phone confirmation
        self.assertEqual(f"transaction_id: {transaction_id}, status: accept",
                         self.find_most_recent_audit_entry(action="POST /ttype/<ttype>")["action_detail"])
        auth_log_entries = assert_authentication_log([AuthEventType.CHALLENGE_ANSWERED_OUT_OF_BAND])
        # The out-of-band answer is recorded against the endpoint the smartphone called, not the one the user waits on.
        assert_authentication_log_entry(auth_log_entries.all[0], user=user, serials={self.serial_push},
                                        transaction_id=transaction_id, endpoint="/ttype/push")

        # Finalize now succeeds -> LOGIN_SUCCESS
        clear_log()
        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"user": "selfservice", "pass": "",
                                                 "transaction_id": transaction_id},
                                           headers={"user_agent": "privacyidea-cp/2.0"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res)
            self.assertTrue(res.json.get("result").get("status"), res.json)
            self.assertTrue(res.json.get("result").get("value"), res.json)
            self.assertEqual(AUTH_RESPONSE.ACCEPT,
                             res.json.get("result").get("authentication"), res.json)
        auth_log_entries = assert_authentication_log([AuthEventType.LOGIN_SUCCESS])
        assert_authentication_log_entry(auth_log_entries.all[0], user=user, serials={self.serial_push},
                                        client_label="privacyidea-cp/2.0", transaction_id=transaction_id,
                                        endpoint='/validate/check')

        remove_token(self.serial_push)
        delete_policy("push_config")
        delete_policy("push_require_presence")

    def test_16_push_require_presence_with_push_wait(self):
        self.setUp_user_realms()
        # Setup PUSH policies
        set_policy("pol_push_config", scope=SCOPE.ENROLL,
                   action=f"{PushAction.FIREBASE_CONFIG}={POLL_ONLY},"
                          f"{PushAction.REGISTRATION_URL}={REGISTRATION_URL}")
        # Add the require_presence policy
        set_policy("pol_push_require_presence", scope=SCOPE.AUTH,
                   action=f"{PushAction.REQUIRE_PRESENCE}=1")
        # Add the push_wait policy (set timeout to 1 second to avoid blocking the tests)
        set_policy("pol_push_wait", scope=SCOPE.AUTH,
                   action=f"{PushAction.WAIT}=1")
        # Create push token for user
        # 1st step
        with self.app.test_request_context('/token/init',
                                           method='POST',
                                           data={"type": "push",
                                                 "pin": "push_pin",
                                                 "user": "selfservice",
                                                 "realm": self.realm1,
                                                 "serial": self.serial_push,
                                                 "genkey": 1},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            detail = res.json.get("detail")
            enrollment_credential = detail.get("enrollment_credential")

        # 2nd step: as performed by the smartphone
        with self.app.test_request_context('/ttype/push',
                                           method='POST',
                                           data={"enrollment_credential": enrollment_credential,
                                                 "serial": self.serial_push,
                                                 "pubkey": self.smartphone_public_key_pem_urlsafe,
                                                 "fbtoken": "firebaseT"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res)
            self.assertTrue(res.json.get("result").get("status"), res.json)
            self.assertTrue(res.json.get("result").get("value"), res.json)
            detail = res.json.get("detail")
            # Now the smartphone gets a public key from the server
            self.assertIn("public_key", detail, detail)
            self.assertEqual(RolloutState.ENROLLED, detail.get("rollout_state"), detail)

        #############################################################
        # Run authentication with push token and with push_wait
        clear_log()
        with LogCapture(level=logging.WARNING) as lc:
            with self.app.test_request_context('/validate/check',
                                               method='POST',
                                               data={"user": "selfservice",
                                                     "pass": "push_pin"}):
                res = self.app.full_dispatch_request()
                self.assertEqual(200, res.status_code, res)
                detail = res.json.get("detail")
                self.assertTrue(res.json.get("result").get("status"), res.json)
                self.assertFalse(res.json.get("result").get("value"), res.json)
                self.assertEqual(AUTH_RESPONSE.REJECT,
                                 res.json.get("result").get("authentication"), res.json)
                self.assertEqual("wrong otp value", detail.get("message"), detail)
                lc.check_present(("privacyidea.lib.tokens.pushtoken", "WARNING",
                                  "Unable to use 'require_presence' policy with 'push_wait'. "
                                  "Disabling 'require_presence' policy!"))

        # The timed-out push_wait challenge is cleaned up, it never outlives the request
        self.assertEqual([], get_challenges(serial=self.serial_push))

        remove_token(self.serial_push)
        delete_policy("pol_push_config")
        delete_policy("pol_push_require_presence")
        delete_policy("pol_push_wait")

    def test_17_push_code_to_phone(self):
        """
        Test the push token in code_to_phone mode.
        This is a 2-step process:
        1. A challenge is created and pushed to the smartphone. The smartphone confirms by signing
           the challenge. After confirmation, a short display_code is generated and returned to the
           smartphone for display.
        2. The user enters the display_code from the smartphone into the client, which sends it via
           /validate/check to complete the authentication.
        """

        self.setUp_user_realms()
        # Setup PUSH policies
        individual_message = "Please confirm on your smartphone and enter the code here."
        set_policy("push_config", scope=SCOPE.ENROLL,
                   action=f"{PushAction.FIREBASE_CONFIG}={POLL_ONLY},"
                          f"{PushAction.REGISTRATION_URL}={REGISTRATION_URL}")
        set_policy("push_mode_code_to_phone", scope=SCOPE.AUTH,
                   action=f"{PushAction.PUSH_CODE_TO_PHONE}=1")
        set_policy("push_challenge_text", scope=SCOPE.AUTH,
                   action=f"{PushAction.CHALLENGE_TEXT}={individual_message}")

        expected_message = 'test message'
        set_policy("code_to_phone_message", scope=SCOPE.AUTH,
                   action=f"{PushAction.PUSH_CODE_TO_PHONE_MESSAGE}={expected_message}")
        # Create push token for user init step 1
        with self.app.test_request_context('/token/init',
                                           method='POST',
                                           data={"type": "push",
                                                 "pin": "push_pin",
                                                 "user": "selfservice",
                                                 "realm": self.realm1,
                                                 "serial": self.serial_push,
                                                 "genkey": 1},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            detail = res.json.get("detail")
            enrollment_credential = detail.get("enrollment_credential")

        # init 2nd step
        with self.app.test_request_context('/ttype/push',
                                           method='POST',
                                           data={"enrollment_credential": enrollment_credential,
                                                 "serial": self.serial_push,
                                                 "pubkey": self.smartphone_public_key_pem_urlsafe,
                                                 "fbtoken": "firebaseT"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res)
            self.assertTrue(res.json.get("result").get("status"), res.json)
            self.assertTrue(res.json.get("result").get("value"), res.json)
            detail = res.json.get("detail")
            self.assertIn("public_key", detail, detail)
            self.assertEqual(RolloutState.ENROLLED, detail.get("rollout_state"), detail)

        user = User("selfservice", self.realm1)

        # trigger challenge -> CHALLENGE_TRIGGERED
        clear_log()
        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"user": "selfservice",
                                                 "pass": "push_pin"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res)
            detail = res.json.get("detail")
            # Check the message
            self.assertEqual(individual_message, detail.get("message"), res.json)
            # Get the challenge data
            transaction_id = detail.get("transaction_id")
            self.assertTrue(transaction_id)
            # The result should be a challenge
            self.assertEqual(AUTH_RESPONSE.CHALLENGE, res.json.get("result").get("authentication"), res.json)
            # The client_mode should be INTERACTIVE so the client shows an input field
            multi_challenge = detail.get("multi_challenge", [{}])
            self.assertEqual(ClientMode.INTERACTIVE, multi_challenge[0].get("client_mode"))

            # Check that the challenge data has the correct structure for 2-step code_to_phone
            challenge = get_challenges(serial=self.serial_push, transaction_id=transaction_id)[0]
            challenge_data = challenge.get_data()
            self.assertIsInstance(challenge_data, dict)
            self.assertEqual("push", challenge_data.get("type"))
            self.assertEqual(PushMode.CODE_TO_PHONE, challenge_data.get("mode"))
            # Smartphone has not responded yet and no display_code has been created yet
            self.assertFalse(challenge_data.get("smartphone_confirmed"))
            self.assertNotIn("display_code", challenge_data)
        auth_log_entries = assert_authentication_log([AuthEventType.CHALLENGE_TRIGGERED])
        assert_authentication_log_entry(auth_log_entries.all[0], user=user, serials={self.serial_push},
                                        transaction_id=transaction_id, endpoint='/validate/check')

        # Step 1b: Smartphone polls for the challenge (polling creates no auth-log entry)
        timestamp = datetime.datetime.now(tz=datetime.UTC).isoformat()
        sign_string = f"{self.serial_push}|{timestamp}"
        sig = self.smartphone_private_key.sign(sign_string.encode('utf8'),
                                               padding.PKCS1v15(),
                                               hashes.SHA256())
        # Poll to get the challenge (should show as standard challenge, no display_code)
        with self.app.test_request_context('/ttype/push',
                                           method='GET',
                                           query_string={"serial": self.serial_push,
                                                         "timestamp": timestamp,
                                                         "signature": b32encode(sig)}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res)
            value = res.json.get("result").get("value")
            self.assertTrue(len(value) > 0)
            # No display_code should be present (smartphone just confirms)
            self.assertNotIn("display_code", value[0])
            # Get the nonce for signing
            challenge_nonce = value[0].get("nonce")

        # Step 1c: Smartphone confirms by signing the challenge -> CHALLENGE_TRIGGERED
        clear_log()
        sign_data = f"{challenge_nonce}|{self.serial_push}"
        sig = self.smartphone_private_key.sign(sign_data.encode('utf8'),
                                               padding.PKCS1v15(),
                                               hashes.SHA256())
        with self.app.test_request_context('/ttype/push',
                                           method='POST',
                                           data={"serial": self.serial_push,
                                                 "signature": b32encode(sig)}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res)
            self.assertTrue(res.json.get("result").get("value"), res.json)
            # The response should contain the display_code for the smartphone to display
            detail = res.json.get("detail")
            display_code = detail.get("display_code")
            self.assertTrue(display_code)
            self.assertEqual(2, len(display_code))
            # Check that there is a second message for showing the code to the user on the phone
            self.assertIn("message", detail)
            self.assertEqual(expected_message, detail["message"])
        auth_log_entries = assert_authentication_log([AuthEventType.CHALLENGE_CONTINUED])
        assert_authentication_log_entry(auth_log_entries.all[0], user=user, serials={self.serial_push},
                                        transaction_id=transaction_id, endpoint='/ttype/push')

        # The confirmation is audited as such: the challenge is not answered yet
        self.assertEqual(f"transaction_id: {transaction_id}, status: confirmed",
                         self.find_most_recent_audit_entry(action="POST /ttype/<ttype>")["action_detail"])

        # Verify challenge data was updated
        challenge = get_challenges(serial=self.serial_push, transaction_id=transaction_id)[0]
        challenge_data = challenge.get_data()
        self.assertTrue(challenge_data.get("smartphone_confirmed"))
        self.assertEqual(display_code, challenge_data.get("display_code"))

        # Step 2: Finalize authentication with the display_code -> CHALLENGE_ANSWERED_OK
        clear_log()
        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"user": "selfservice", "pass": display_code,
                                                 "transaction_id": transaction_id},
                                           headers={"user_agent": "privacyidea-cp/2.0"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res)
            self.assertTrue(res.json.get("result").get("status"), res.json)
            self.assertTrue(res.json.get("result").get("value"), res.json)
            self.assertEqual(AUTH_RESPONSE.ACCEPT,
                             res.json.get("result").get("authentication"), res.json)
        auth_log_entries = assert_authentication_log([AuthEventType.LOGIN_SUCCESS])
        assert_authentication_log_entry(auth_log_entries.all[0], user=user, serials={self.serial_push},
                                        client_label="privacyidea-cp/2.0", transaction_id=transaction_id,
                                        endpoint='/validate/check')

        # Verify backwards-compat fallback: with the push-specific policy removed,
        # the generic challenge_text policy is honored on the next challenge.
        delete_policy("push_challenge_text")
        generic_message = "Generic challenge text fallback."
        set_policy("generic_challenge_text", scope=SCOPE.AUTH,
                   action=f"{PolicyAction.CHALLENGETEXT}={generic_message}")
        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"user": "selfservice",
                                                 "pass": "push_pin"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res)
            self.assertEqual(generic_message, res.json.get("detail").get("message"), res.json)

        # Verify precedence: when both policies are set, push_challenge_text wins.
        set_policy("push_challenge_text", scope=SCOPE.AUTH,
                   action=f"{PushAction.CHALLENGE_TEXT}={individual_message}")
        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"user": "selfservice",
                                                 "pass": "push_pin"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res)
            self.assertEqual(individual_message, res.json.get("detail").get("message"), res.json)

        remove_token(self.serial_push)
        delete_policy("push_config")
        delete_policy("push_mode_code_to_phone")
        delete_policy("code_to_phone_message")
        delete_policy("generic_challenge_text")
        delete_policy("push_challenge_text")

    def test_18_push_code_to_phone_fail(self):
        """
        Test the push token in code_to_phone mode with a wrong display_code.
        """

        self.setUp_user_realms()
        # Setup PUSH policies
        set_policy("push_config", scope=SCOPE.ENROLL,
                   action=f"{PushAction.FIREBASE_CONFIG}={POLL_ONLY},"
                          f"{PushAction.REGISTRATION_URL}={REGISTRATION_URL}")
        set_policy("push_mode_code_to_phone", scope=SCOPE.AUTH,
                   action=f"{PushAction.PUSH_CODE_TO_PHONE}=1")
        # Create push token for user
        # 1st step
        with self.app.test_request_context('/token/init',
                                           method='POST',
                                           data={"type": "push",
                                                 "pin": "push_pin",
                                                 "user": "selfservice",
                                                 "realm": self.realm1,
                                                 "serial": self.serial_push,
                                                 "genkey": 1},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            detail = res.json.get("detail")
            enrollment_credential = detail.get("enrollment_credential")

        # 2nd step: as performed by the smartphone
        with self.app.test_request_context('/ttype/push',
                                           method='POST',
                                           data={"enrollment_credential": enrollment_credential,
                                                 "serial": self.serial_push,
                                                 "pubkey": self.smartphone_public_key_pem_urlsafe,
                                                 "fbtoken": "firebaseT"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res)
            self.assertTrue(res.json.get("result").get("status"), res.json)
            self.assertTrue(res.json.get("result").get("value"), res.json)
            detail = res.json.get("detail")
            # Now the smartphone gets a public key from the server
            self.assertIn("public_key", detail, detail)
            self.assertEqual(RolloutState.ENROLLED, detail.get("rollout_state"), detail)

        # Verify failcount before, should be 0
        token = get_tokens(serial=self.serial_push)[0]
        self.assertEqual(0, token.token.failcount)

        #############################################################

        user = User("selfservice", self.realm1)

        # Step 1: create challenge -> CHALLENGE_TRIGGERED
        clear_log()
        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"user": "selfservice",
                                                 "pass": "push_pin"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res)
            detail = res.json.get("detail")
            # Get the challenge data
            transaction_id = detail.get("transaction_id")
            self.assertTrue(transaction_id)
            # The result should be a challenge
            self.assertEqual(AUTH_RESPONSE.CHALLENGE,
                             res.json.get("result").get("authentication"), res.json)

            # Check that the challenge data has the correct structure
            challenge = get_challenges(serial=self.serial_push, transaction_id=transaction_id)[0]
            challenge_data = challenge.get_data()
            self.assertIsInstance(challenge_data, dict)
            self.assertEqual(challenge_data.get("type"), "push")
            self.assertEqual(challenge_data.get("mode"), PushMode.CODE_TO_PHONE)
            self.assertFalse(challenge_data.get("smartphone_confirmed"))
        auth_log_entries = assert_authentication_log([AuthEventType.CHALLENGE_TRIGGERED])
        assert_authentication_log_entry(auth_log_entries.all[0], user=user, serials={self.serial_push},
                                        transaction_id=transaction_id, endpoint='/validate/check')

        # Step 1b: Smartphone polls for the challenge (polling creates no auth-log entry)
        timestamp = datetime.datetime.now(tz=datetime.UTC).isoformat()
        sign_string = f"{self.serial_push}|{timestamp}"
        sig = self.smartphone_private_key.sign(sign_string.encode('utf8'),
                                               padding.PKCS1v15(),
                                               hashes.SHA256())
        with self.app.test_request_context('/ttype/push',
                                           method='GET',
                                           query_string={"serial": self.serial_push,
                                                         "timestamp": timestamp,
                                                         "signature": b32encode(sig)}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res)
            value = res.json.get("result").get("value")
            challenge_nonce = value[0].get("nonce")

        # Step 1c: Smartphone confirms -> CHALLENGE_TRIGGERED
        clear_log()
        sign_data = f"{challenge_nonce}|{self.serial_push}"
        sig = self.smartphone_private_key.sign(sign_data.encode('utf8'),
                                               padding.PKCS1v15(),
                                               hashes.SHA256())
        with self.app.test_request_context('/ttype/push',
                                           method='POST',
                                           data={"serial": self.serial_push,
                                                 "signature": b32encode(sig)}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res)
            self.assertTrue(res.json.get("result").get("value"), res.json)
            detail = res.json.get("detail")
            display_code = detail.get("display_code")
            self.assertTrue(display_code)
        auth_log_entries = assert_authentication_log([AuthEventType.CHALLENGE_CONTINUED])
        assert_authentication_log_entry(auth_log_entries.all[0], user=user, serials={self.serial_push},
                                        transaction_id=transaction_id, endpoint='/ttype/push')

        # Finalize authentication with the WRONG display_code -> CHALLENGE_ANSWERED_FAIL
        clear_log()
        wrong_code = "00" if display_code != "00" else "01"
        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"user": "selfservice", "pass": wrong_code,
                                                 "transaction_id": transaction_id},
                                           headers={"user_agent": "privacyidea-cp/2.0"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res)
            self.assertTrue(res.json.get("result").get("status"), res.json)
            self.assertFalse(res.json.get("result").get("value"), res.json)
            self.assertEqual(AUTH_RESPONSE.REJECT,
                             res.json.get("result").get("authentication"), res.json)

            # Check failcounter after, has been increased
            token = get_tokens(serial=self.serial_push)[0]
            self.assertEqual(1, token.token.failcount)
        auth_log_entries = assert_authentication_log([AuthEventType.CHALLENGE_ANSWERED_FAIL])
        assert_authentication_log_entry(auth_log_entries.all[0], user=user, serials={self.serial_push},
                                        client_label="privacyidea-cp/2.0", transaction_id=transaction_id,
                                        endpoint='/validate/check', reason=AuthEventReason.CHALLENGE_WRONG_RESPONSE,
                                        reasons={self.serial_push: AuthEventReason.CHALLENGE_WRONG_RESPONSE})

        remove_token(self.serial_push)
        delete_policy("push_config")
        delete_policy("push_mode_code_to_phone")

    def test_18a_push_code_to_phone_before_smartphone_confirms(self):
        """
        Test that entering a display_code before the smartphone has confirmed the challenge
        results in a REJECT.
        """
        self.setUp_user_realms()
        set_policy("push_config", scope=SCOPE.ENROLL,
                   action=f"{PushAction.FIREBASE_CONFIG}={POLL_ONLY},"
                          f"{PushAction.REGISTRATION_URL}={REGISTRATION_URL}")
        set_policy("push_mode_code_to_phone", scope=SCOPE.AUTH,
                   action=f"{PushAction.PUSH_CODE_TO_PHONE}=1")

        # Create and enroll push token
        with self.app.test_request_context('/token/init',
                                           method='POST',
                                           data={"type": "push",
                                                 "pin": "push_pin",
                                                 "user": "selfservice",
                                                 "realm": self.realm1,
                                                 "serial": self.serial_push,
                                                 "genkey": 1},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            enrollment_credential = res.json.get("detail").get("enrollment_credential")

        with self.app.test_request_context('/ttype/push',
                                           method='POST',
                                           data={"enrollment_credential": enrollment_credential,
                                                 "serial": self.serial_push,
                                                 "pubkey": self.smartphone_public_key_pem_urlsafe,
                                                 "fbtoken": "firebaseT"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res)

        # Create challenge
        clear_log()
        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"user": "selfservice",
                                                 "pass": "push_pin"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res)
            detail = res.json.get("detail")
            transaction_id = detail.get("transaction_id")
            self.assertTrue(transaction_id)
            self.assertEqual(AUTH_RESPONSE.CHALLENGE,
                             res.json.get("result").get("authentication"), res.json)

        # Verify smartphone has NOT confirmed yet
        challenge = get_challenges(serial=self.serial_push, transaction_id=transaction_id)[0]
        challenge_data = challenge.get_data()
        self.assertFalse(challenge_data.get("smartphone_confirmed"))

        # check auth log entries
        auth_log_entries = assert_authentication_log([AuthEventType.CHALLENGE_TRIGGERED])
        assert_authentication_log_entry(auth_log_entries.all[0], user=User("selfservice", self.realm1),
                                        serials={self.serial_push}, transaction_id=transaction_id,
                                        endpoint='/validate/check')

        # Try to finalize authentication with a code BEFORE the smartphone confirms
        clear_log()
        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"user": "selfservice", "pass": "42",
                                                 "transaction_id": transaction_id}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res)
            self.assertTrue(res.json.get("result").get("status"), res.json)
            self.assertFalse(res.json.get("result").get("value"), res.json)
            self.assertEqual(AUTH_RESPONSE.REJECT,
                             res.json.get("result").get("authentication"), res.json)

        # check auth log entries
        auth_log_entries = assert_authentication_log([AuthEventType.CHALLENGE_ANSWERED_FAIL])
        assert_authentication_log_entry(auth_log_entries.all[0], user=User("selfservice", self.realm1),
                                        serials={self.serial_push}, transaction_id=transaction_id,
                                        endpoint='/validate/check', reason=AuthEventReason.CHALLENGE_WRONG_RESPONSE,
                                        reasons={self.serial_push: AuthEventReason.CHALLENGE_WRONG_RESPONSE})

        remove_token(self.serial_push)
        delete_policy("push_config")
        delete_policy("push_mode_code_to_phone")

    def test_18b_push_code_to_phone_smartphone_declines(self):
        """
        Test that if the smartphone declines the challenge in code_to_phone mode,
        the authentication is rejected.
        """
        self.setUp_user_realms()
        set_policy("push_config", scope=SCOPE.ENROLL,
                   action=f"{PushAction.FIREBASE_CONFIG}={POLL_ONLY},"
                          f"{PushAction.REGISTRATION_URL}={REGISTRATION_URL}")
        set_policy("push_mode_code_to_phone", scope=SCOPE.AUTH,
                   action=f"{PushAction.PUSH_CODE_TO_PHONE}=1")

        # Create and enroll push token
        with self.app.test_request_context('/token/init',
                                           method='POST',
                                           data={"type": "push",
                                                 "pin": "push_pin",
                                                 "user": "selfservice",
                                                 "realm": self.realm1,
                                                 "serial": self.serial_push,
                                                 "genkey": 1},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            enrollment_credential = res.json.get("detail").get("enrollment_credential")

        with self.app.test_request_context('/ttype/push',
                                           method='POST',
                                           data={"enrollment_credential": enrollment_credential,
                                                 "serial": self.serial_push,
                                                 "pubkey": self.smartphone_public_key_pem_urlsafe,
                                                 "fbtoken": "firebaseT"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res)

        user = User("selfservice", self.realm1)

        # Create challenge -> CHALLENGE_TRIGGERED
        clear_log()
        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"user": "selfservice",
                                                 "pass": "push_pin"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res)
            detail = res.json.get("detail")
            transaction_id = detail.get("transaction_id")
            self.assertTrue(transaction_id)
        auth_log_entries = assert_authentication_log([AuthEventType.CHALLENGE_TRIGGERED])
        assert_authentication_log_entry(auth_log_entries.all[0], user=user, serials={self.serial_push},
                                        transaction_id=transaction_id, endpoint='/validate/check')

        # Smartphone polls for the challenge (polling creates no auth-log entry)
        timestamp = datetime.datetime.now(tz=datetime.UTC).isoformat()
        sign_string = f"{self.serial_push}|{timestamp}"
        sig = self.smartphone_private_key.sign(sign_string.encode('utf8'),
                                               padding.PKCS1v15(),
                                               hashes.SHA256())
        with self.app.test_request_context('/ttype/push',
                                           method='GET',
                                           query_string={"serial": self.serial_push,
                                                         "timestamp": timestamp,
                                                         "signature": b32encode(sig)}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res)
            value = res.json.get("result").get("value")
            challenge_nonce = value[0].get("nonce")

        # Smartphone DECLINES the challenge -> CHALLENGE_DECLINED
        clear_log()
        sign_data = f"{challenge_nonce}|{self.serial_push}|decline"
        sig = self.smartphone_private_key.sign(sign_data.encode('utf8'),
                                               padding.PKCS1v15(),
                                               hashes.SHA256())
        with self.app.test_request_context('/ttype/push',
                                           method='POST',
                                           data={"serial": self.serial_push,
                                                 "signature": b32encode(sig),
                                                 "decline": "1"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res)
            # Decline is accepted
            self.assertTrue(res.json.get("result").get("value"), res.json)
            # No display_code should be returned for a declined challenge
            detail = res.json.get("detail") or {}
            self.assertNotIn("display_code", detail)
        auth_log_entries = assert_authentication_log([AuthEventType.CHALLENGE_DECLINED])
        # The decline is a deliberate act on the phone, and the reason says so rather than leaving the column empty.
        assert_authentication_log_entry(auth_log_entries.all[0], user=user, serials={self.serial_push},
                                        transaction_id=transaction_id,
                                        reason=AuthEventReason.CHALLENGE_DECLINED_ON_DEVICE, endpoint='/ttype/push')

        # Verify challenge was not confirmed
        challenge = get_challenges(serial=self.serial_push, transaction_id=transaction_id)[0]
        challenge_data = challenge.get_data()
        self.assertFalse(challenge_data.get("smartphone_confirmed"))

        # Trying to authenticate with any code fails. The refused challenge is terminal and never reaches
        # the display-code check, so the request is logged as the decline that ended it rather than as a
        # response that did not match - nothing was compared against anything.
        clear_log()
        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"user": "selfservice", "pass": "42",
                                                 "transaction_id": transaction_id}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res)
            self.assertFalse(res.json.get("result").get("value"), res.json)
            self.assertEqual(AUTH_RESPONSE.REJECT,
                             res.json.get("result").get("authentication"), res.json)
        auth_log_entries = assert_authentication_log([AuthEventType.CHALLENGE_DECLINED])
        assert_authentication_log_entry(auth_log_entries.all[0], user=user, serials={self.serial_push},
                                        transaction_id=transaction_id, endpoint='/validate/check',
                                        reason=AuthEventReason.CHALLENGE_DECLINED_ON_DEVICE,
                                        reasons={self.serial_push: AuthEventReason.CHALLENGE_DECLINED_ON_DEVICE})

        remove_token(self.serial_push)
        delete_policy("push_config")
        delete_policy("push_mode_code_to_phone")

    def test_18c_authentication_log_push_states(self):
        """
        Full authentication-log coverage for the push flow. The PIN step at
        /validate/check logs CHALLENGE_TRIGGERED; /ttype/push (the only point
        reached for every smartphone response) logs the answer
        (CHALLENGE_ANSWERED_OK / CHALLENGE_DECLINED / CHALLENGE_ANSWERED_FAIL);
        the finalizing /validate/check collects the answered challenge.

        The smartphone request does not send a transaction_id, but /ttype/push
        recovers it from the answered challenge (or, on a failed signature, from
        the single open challenge) so its rows correlate to the rest of the
        attempt; it also resolves the token owner so the rows carry the user.
        The log is cleared per scenario and the whole ordered event list,
        including the transaction_id, is asserted.
        """
        self.setUp_user_realms()
        user = User("selfservice", self.realm1)
        set_policy("push_config", scope=SCOPE.ENROLL,
                   action=f"{PushAction.FIREBASE_CONFIG}={POLL_ONLY},"
                          f"{PushAction.REGISTRATION_URL}={REGISTRATION_URL}")

        with self.app.test_request_context('/token/init', method='POST',
                                           data={"type": "push", "pin": "push_pin",
                                                 "user": "selfservice", "realm": self.realm1,
                                                 "serial": self.serial_push, "genkey": 1},
                                           headers={'Authorization': self.at}):
            result = self.app.full_dispatch_request()
            enrollment_credential = result.json.get("detail").get("enrollment_credential")
        with self.app.test_request_context('/ttype/push', method='POST',
                                           data={"enrollment_credential": enrollment_credential,
                                                 "serial": self.serial_push,
                                                 "pubkey": self.smartphone_public_key_pem_urlsafe,
                                                 "fbtoken": "firebaseT"}):
            self.assertEqual(200, self.app.full_dispatch_request().status_code)

        def clear_log_and_challenges():
            db.session.query(AuthenticationLogToken).delete()
            db.session.query(AuthenticationLogReason).delete()
            db.session.query(AuthenticationLog).delete()
            db.session.commit()
            # delete_challenges in Redis as well as in the db
            delete_challenges(serial=self.serial_push)

        def trigger_and_poll():
            with self.app.test_request_context('/validate/check', method='POST',
                                               data={"user": "selfservice", "pass": "push_pin"}):
                result = self.app.full_dispatch_request()
                tid = result.json["detail"]["transaction_id"]
            timestamp = datetime.datetime.now(tz=datetime.UTC).isoformat()
            poll_sig = self.smartphone_private_key.sign(f"{self.serial_push}|{timestamp}".encode(),
                                                        padding.PKCS1v15(), hashes.SHA256())
            with self.app.test_request_context('/ttype/push', method='GET',
                                               query_string={"serial": self.serial_push,
                                                             "timestamp": timestamp,
                                                             "signature": b32encode(poll_sig)}):
                result = self.app.full_dispatch_request()
                return tid, result.json["result"]["value"][0]["nonce"]

        def sign_and_post(sign_data, extra_data=None):
            signature = self.smartphone_private_key.sign(sign_data.encode("utf8"),
                                                         padding.PKCS1v15(), hashes.SHA256())
            data = {"serial": self.serial_push, "signature": b32encode(signature)}
            data.update(extra_data or {})
            with self.app.test_request_context('/ttype/push', method='POST', data=data):
                return self.app.full_dispatch_request()

        def finalize(transaction_id):
            with self.app.test_request_context('/validate/check', method='POST',
                                               data={"user": "selfservice", "pass": "",
                                                     "transaction_id": transaction_id}):
                return self.app.full_dispatch_request()

        # Accept: PIN step triggers, the phone confirms, the client collects the result.
        clear_log_and_challenges()
        transaction_id, nonce = trigger_and_poll()
        sign_and_post(f"{nonce}|{self.serial_push}")
        finalize(transaction_id)
        auth_log_entries = assert_authentication_log([AuthEventType.CHALLENGE_TRIGGERED,
                                                  AuthEventType.CHALLENGE_ANSWERED_OUT_OF_BAND,
                                                  AuthEventType.LOGIN_SUCCESS])
        # All three rows share the same transaction_id: the trigger and /validate/check echo the request
        # parameter, while /ttype/push recovers it from the answered challenge.
        assert_authentication_log_entry(auth_log_entries[AuthEventType.CHALLENGE_TRIGGERED], user=user,
                                        serials={self.serial_push}, transaction_id=transaction_id,
                                        endpoint='/validate/check')
        # Each event type here occurs once, so indexing auth_log_entries by type returns that row directly.
        assert_authentication_log_entry(auth_log_entries[AuthEventType.CHALLENGE_ANSWERED_OUT_OF_BAND], user=user,
                                        serials={self.serial_push}, transaction_id=transaction_id,
                                        endpoint='/ttype/push')
        assert_authentication_log_entry(auth_log_entries[AuthEventType.LOGIN_SUCCESS], user=user,
                                        serials={self.serial_push}, transaction_id=transaction_id,
                                        endpoint='/validate/check')

        # Decline: the phone declines -> CHALLENGE_DECLINED at /ttype/push, correlated by transaction_id.
        clear_log_and_challenges()
        transaction_id, nonce = trigger_and_poll()
        sign_and_post(f"{nonce}|{self.serial_push}|decline", extra_data={"decline": "1"})
        auth_log_entries = assert_authentication_log([AuthEventType.CHALLENGE_TRIGGERED,
                                                  AuthEventType.CHALLENGE_DECLINED])
        assert_authentication_log_entry(auth_log_entries[AuthEventType.CHALLENGE_TRIGGERED], user=user,
                                        serials={self.serial_push}, transaction_id=transaction_id,
                                        endpoint='/validate/check')
        assert_authentication_log_entry(auth_log_entries[AuthEventType.CHALLENGE_DECLINED], user=user,
                                        serials={self.serial_push}, transaction_id=transaction_id,
                                        endpoint='/ttype/push', reason=AuthEventReason.CHALLENGE_DECLINED_ON_DEVICE)

        # Bad signature: verification fails -> CHALLENGE_ANSWERED_FAIL at /ttype/push. No challenge matched the
        # signature, so the transaction_id is recovered via the single-open-challenge fallback.
        clear_log_and_challenges()
        transaction_id, _ = trigger_and_poll()
        sign_and_post(f"wrong|{self.serial_push}")
        auth_log_entries = assert_authentication_log([AuthEventType.CHALLENGE_TRIGGERED,
                                                  AuthEventType.CHALLENGE_ANSWERED_FAIL])
        assert_authentication_log_entry(auth_log_entries[AuthEventType.CHALLENGE_TRIGGERED], user=user,
                                        serials={self.serial_push}, transaction_id=transaction_id,
                                        endpoint='/validate/check')
        assert_authentication_log_entry(auth_log_entries[AuthEventType.CHALLENGE_ANSWERED_FAIL], user=user,
                                        serials={self.serial_push}, transaction_id=transaction_id,
                                        endpoint='/ttype/push')
        self.assertEqual(transaction_id, auth_log_entries[AuthEventType.CHALLENGE_ANSWERED_FAIL].transaction_id)

        remove_token(self.serial_push)
        delete_policy("push_config")

    def test_18d_push_bad_signature_written_to_auth_log(self):
        """The push-specific conditional-access seam: a well-formed-but-wrong push
        signature at /ttype/push emits CHALLENGE_ANSWERED_FAIL to the auth log. """
        self.setUp_user_realms()
        user = User("selfservice", self.realm1)
        set_policy("push_config", scope=SCOPE.ENROLL,
                   action=f"{PushAction.FIREBASE_CONFIG}={POLL_ONLY},"
                          f"{PushAction.REGISTRATION_URL}={REGISTRATION_URL}")
        self._enroll_push_for(user)
        self._clear()

        try:
            with self.app.test_request_context('/validate/check', method='POST',
                                               data={"user": "selfservice", "pass": "push_pin"}):
                trigger = self.app.full_dispatch_request()
                transaction_id = trigger.json["detail"]["transaction_id"]
            # Sign the wrong message: a well-formed signature that cannot verify
            # against the expected nonce|serial -> CHALLENGE_ANSWERED_FAIL.
            signature = self.smartphone_private_key.sign(f"wrong|{self.serial_push}".encode(),
                                                         padding.PKCS1v15(), hashes.SHA256())
            with self.app.test_request_context('/ttype/push', method='POST',
                                               data={"serial": self.serial_push,
                                                     "signature": b32encode(signature)}):
                self.assertEqual(200, self.app.full_dispatch_request().status_code)
            # The bad signature is attributed to the resolved owner and fed to the engine.
            entries = assert_authentication_log([AuthEventType.CHALLENGE_TRIGGERED,
                                                 AuthEventType.CHALLENGE_ANSWERED_FAIL])
            assert_authentication_log_entry(entries[AuthEventType.CHALLENGE_ANSWERED_FAIL], user=user,
                                            serials={self.serial_push}, transaction_id=transaction_id,
                                            endpoint='/ttype/push')
        finally:
            self._clear()
            remove_token(self.serial_push)
            delete_policy("push_config")

    def _enroll_push_for(self, user: User) -> None:
        """Enroll ``self.serial_push`` for *user* through the real two-step flow."""
        with self.app.test_request_context('/token/init', method='POST',
                                           data={"type": "push", "pin": "push_pin",
                                                 "user": user.login, "realm": user.realm,
                                                 "serial": self.serial_push, "genkey": 1},
                                           headers={'Authorization': self.at}):
            result = self.app.full_dispatch_request()
            enrollment_credential = result.json.get("detail").get("enrollment_credential")
        with self.app.test_request_context('/ttype/push', method='POST',
                                           data={"enrollment_credential": enrollment_credential,
                                                 "serial": self.serial_push,
                                                 "pubkey": self.smartphone_public_key_pem_urlsafe,
                                                 "fbtoken": "firebaseT"}):
            return self.app.full_dispatch_request()

    def test_18e_push_enrollment_not_gated_by_lock(self):
        """A locked token owner must still be able to complete push enrollment:
        the conditional-access pre-check runs only on the authentication path,
        not on the enrollment step at /ttype/push."""
        self.setUp_user_realms()
        user = User("selfservice", self.realm1)
        set_policy("push_config", scope=SCOPE.ENROLL,
                   action=f"{PushAction.FIREBASE_CONFIG}={POLL_ONLY},"
                          f"{PushAction.REGISTRATION_URL}={REGISTRATION_URL}")
        self._clear()
        # Lock the owner up front.
        self._lock_user_for(user=user)
        try:
            self.assertTrue(is_user_locked(user))
            # The enrollment step2 must succeed despite the lock.
            response = self._enroll_push_for(user)
            self.assertEqual(200, response.status_code, response)
            self.assertTrue(response.json["result"]["value"], response.json)
            # The public key was registered -> enrollment really went through.
            token = get_tokens(serial=self.serial_push)[0]
            self.assertEqual(RolloutState.ENROLLED, token.token.rollout_state)
        finally:
            self._clear()
            remove_token(self.serial_push)
            delete_policy("push_config")

    def test_18f_push_auth_answer_gated_by_lock(self):
        """A locked owner's signed push answer is rejected by the pre-check before
        the signature is verified: the answer is not processed (no
        CHALLENGE_ANSWERED log row) and the challenge stays open."""
        self.setUp_user_realms()
        user = User("selfservice", self.realm1)
        set_policy("push_config", scope=SCOPE.ENROLL,
                   action=f"{PushAction.FIREBASE_CONFIG}={POLL_ONLY},"
                          f"{PushAction.REGISTRATION_URL}={REGISTRATION_URL}")
        self._clear()
        self._enroll_push_for(user)
        try:
            # Trigger a real challenge while unlocked, then read its nonce.
            with self.app.test_request_context('/validate/check', method='POST',
                                               data={"user": "selfservice", "pass": "push_pin"}):
                self.app.full_dispatch_request()
            challenge = get_challenges(serial=self.serial_push)[0]
            nonce = challenge.challenge
            transaction_id = challenge.transaction_id
            # Now lock the owner and answer with a VALID signature.
            self._lock_user_for(user=user)
            self.assertTrue(is_user_locked(user))
            logs_before = db.session.query(AuthenticationLog).count()
            signature = self.smartphone_private_key.sign(f"{nonce}|{self.serial_push}".encode(),
                                                         padding.PKCS1v15(), hashes.SHA256())
            with self.app.test_request_context('/ttype/push', method='POST',
                                               data={"serial": self.serial_push,
                                                     "signature": b32encode(signature)}):
                response = self.app.full_dispatch_request()
            self.assertEqual(200, response.status_code, response)
            # Generic failure, and the answer was never processed.
            self.assertFalse(response.json["result"]["value"], response.json)
            # The out-of-band answer logs its own outcome when it succeeds, so its rejection replaces that row rather
            # than adding one: exactly one new entry, classified USER_LOCKED instead of an approval.
            new_entries = db.session.query(AuthenticationLog).order_by(AuthenticationLog.id).all()[logs_before:]
            self.assertListEqual([str(AuthEventType.USER_LOCKED)], [entry.event_type for entry in new_entries])
            # The challenge is still open (the answer did not consume it).
            self.assertTrue(get_challenges(transaction_id=transaction_id))
            # The audit entry says the same. This endpoint is the one where the gate does not have the last word:
            # the view logs success and the user off the request parameters as soon as the token class returns,
            # and the smartphone's answer carries no user parameter at all - so the rejection is re-applied on the
            # way out, or the refused answer would be audited as a success by nobody.
            entry = self.find_most_recent_audit_entry(action="*/ttype/*")
            self.assertEqual(0, entry["success"], entry)
            self.assertEqual(AUTH_RESPONSE.REJECT, entry["authentication"], entry)
            self.assertEqual("Rejected: account is temporarily locked", entry["info"], entry)
            self.assertEqual(user.login, entry["user"], entry)
            self.assertEqual(user.realm, entry["realm"], entry)
        finally:
            self._clear()
            delete_challenges(serial=self.serial_push)
            remove_token(self.serial_push)
            delete_policy("push_config")

    def test_18g_push_rejection_reports_a_configured_message(self):
        """A rejected push answer is reported the way this endpoint reports any failed answer: an error message an
        admin configured is surfaced, and a silent rejection carries no detail - because an ordinary failed answer
        here carries none either. The opposite of /validate/*, where every failure has a detail and a silent
        rejection therefore needs the generic message to have one too."""
        self.setUp_user_realms()
        user = User("selfservice", self.realm1)
        set_policy("push_config", scope=SCOPE.ENROLL,
                   action=f"{PushAction.FIREBASE_CONFIG}={POLL_ONLY},"
                          f"{PushAction.REGISTRATION_URL}={REGISTRATION_URL}")
        self._clear()
        self._enroll_push_for(user)
        try:
            with self.app.test_request_context('/validate/check', method='POST',
                                               data={"user": "selfservice", "pass": "push_pin"}):
                self.app.full_dispatch_request()
            challenge = get_challenges(serial=self.serial_push)[0]
            signature = self.smartphone_private_key.sign(
                f"{challenge.challenge}|{self.serial_push}".encode(), padding.PKCS1v15(), hashes.SHA256())

            # An ordinary failed answer, for the shape a silent rejection has to match.
            with self.app.test_request_context('/ttype/push', method='POST',
                                               data={"serial": self.serial_push,
                                                     "signature": b32encode(b"not a signature" * 20)}):
                ordinary = self.app.full_dispatch_request()
            self.assertFalse(ordinary.json["result"]["value"], ordinary.json)
            self.assertNotIn("detail", ordinary.json, ordinary.json)

            # A silent lock: the valid answer is refused and says no more than the invalid one did.
            self._lock_user_for(user=user)
            with self.app.test_request_context('/ttype/push', method='POST',
                                               data={"serial": self.serial_push,
                                                     "signature": b32encode(signature)}):
                silent = self.app.full_dispatch_request()
            self.assertFalse(silent.json["result"]["value"], silent.json)
            self.assertNotIn("detail", silent.json, silent.json)

            # With wording configured, the smartphone is told what happened.
            self._lock_user_for(user=user, error_message="Locked. Try again in about {duration}.")
            with self.app.test_request_context('/ttype/push', method='POST',
                                               data={"serial": self.serial_push,
                                                     "signature": b32encode(signature)}):
                worded = self.app.full_dispatch_request()
            self.assertFalse(worded.json["result"]["value"], worded.json)
            self.assertEqual("Locked. Try again in about 10 minute(s).",
                             worded.json["detail"]["message"], worded.json)
            # This endpoint renders with rid 1 and reports no authentication verdict, so neither may a rejection:
            # the field an ordinary failed answer does not have is one more thing to be told apart by.
            for name, body in (("ordinary", ordinary), ("silent", silent), ("worded", worded)):
                self.assertNotIn("authentication", body.json["result"], f"{name}: {body.json}")
            # The answer was never processed, so the challenge is still open through all three attempts.
            self.assertTrue(get_challenges(transaction_id=challenge.transaction_id))
        finally:
            self._clear()
            delete_challenges(serial=self.serial_push)
            remove_token(self.serial_push)
            delete_policy("push_config")

    def test_18h_push_answer_that_trips_a_lock_still_succeeds(self):
        """An answer that locks its own owner is answered as the answer it was - it verified, so it succeeds - and
        the lock refuses the answers after it. Nothing about this response mentions the lock, whether or not the
        stage carried wording, so the moment a lock is written is not observable here at all."""
        from privacyidea.lib.conditional_access.engine import ConditionalAccessAction, ConditionalAccessTarget
        from privacyidea.lib.conditional_access.policy import create_conditional_access_policy

        self.setUp_user_realms()
        user = User("selfservice", self.realm1)
        set_policy("push_config", scope=SCOPE.ENROLL,
                   action=f"{PushAction.FIREBASE_CONFIG}={POLL_ONLY},"
                          f"{PushAction.REGISTRATION_URL}={REGISTRATION_URL}")
        self._enroll_push_for(user)

        def answer_that_locks(error_message):
            """Trigger a challenge, then answer it correctly with a policy that locks on that very answer."""
            self._clear()
            delete_challenges(serial=self.serial_push)
            create_conditional_access_policy(
                name="ca_push_lock", time_window_seconds=3600,
                counter_types_to_track=[str(AuthEventType.CHALLENGE_ANSWERED_OUT_OF_BAND)],
                stages=[{"failure_threshold": 1, "error_message": error_message,
                         "actions": [{"action_type": str(ConditionalAccessAction.LOCK_USER), "action_value": 600}]}],
                target=ConditionalAccessTarget.USER, priority=1)
            with self.app.test_request_context('/validate/check', method='POST',
                                               data={"user": "selfservice", "pass": "push_pin"}):
                self.app.full_dispatch_request()
            challenge = get_challenges(serial=self.serial_push)[0]
            signature = self.smartphone_private_key.sign(
                f"{challenge.challenge}|{self.serial_push}".encode(), padding.PKCS1v15(), hashes.SHA256())
            with self.app.test_request_context('/ttype/push', method='POST',
                                               data={"serial": self.serial_push,
                                                     "signature": b32encode(signature)}):
                return self.app.full_dispatch_request()

        try:
            # Silent: the answer verified, so it is accepted, and the lock it wrote is not mentioned.
            silent = answer_that_locks(None)
            self.assertTrue(silent.json["result"]["value"], silent.json)
            self.assertTrue(is_user_locked(user))

            # Worded changes nothing here: wording is said by the pre-check on the answers that follow, and this
            # response is not a refusal to attach it to.
            worded = answer_that_locks("Locked. Try again in about {duration}.")
            self.assertTrue(worded.json["result"]["value"], worded.json)
            self.assertNotIn("Locked", (worded.json.get("detail") or {}).get("message", ""), worded.json)
            self.assertTrue(is_user_locked(user))
        finally:
            self._clear()
            delete_challenges(serial=self.serial_push)
            remove_token(self.serial_push)
            delete_policy("push_config")

    def test_19_push_code_to_phone_with_require_presence(self):
        """
        Test that if both code_to_phone and require_presence are enabled, require_presence takes
        precedence: challenge mode is REQUIRE_PRESENCE, client_mode is POLL (not INTERACTIVE),
        /polltransaction reports the correct status, and the full auth flow completes successfully.
        """
        self.setUp_user_realms()
        user = User("selfservice", self.realm1)
        # Setup PUSH policies
        set_policy("push_config", scope=SCOPE.ENROLL,
                   action=f"{PushAction.FIREBASE_CONFIG}={POLL_ONLY},"
                          f"{PushAction.REGISTRATION_URL}={REGISTRATION_URL}")
        set_policy("push_mode_code_to_phone", scope=SCOPE.AUTH, action=f"{PushAction.PUSH_CODE_TO_PHONE}=1")
        set_policy("push_require_presence", scope=SCOPE.AUTH, action=f"{PushAction.REQUIRE_PRESENCE}=1")

        # Enrollment step 1
        with self.app.test_request_context('/token/init',
                                           method='POST',
                                           data={"type": "push",
                                                 "pin": "push_pin",
                                                 "user": "selfservice",
                                                 "realm": self.realm1,
                                                 "serial": self.serial_push,
                                                 "genkey": 1},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            detail = res.json.get("detail")
            enrollment_credential = detail.get("enrollment_credential")

        # Enrollment step 2 (smartphone)
        with self.app.test_request_context('/ttype/push',
                                           method='POST',
                                           data={"enrollment_credential": enrollment_credential,
                                                 "serial": self.serial_push,
                                                 "pubkey": self.smartphone_public_key_pem_urlsafe,
                                                 "fbtoken": "firebaseT"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res)

        # Trigger challenge
        clear_log()
        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"user": "selfservice",
                                                 "pass": "push_pin"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res)
            detail = res.json.get("detail")
            transaction_id = detail.get("transaction_id")
            self.assertTrue(transaction_id)
            self.assertEqual(AUTH_RESPONSE.CHALLENGE, res.json.get("result").get("authentication"), res.json)
            # require_presence takes precedence: client_mode must be POLL, not INTERACTIVE
            multi_challenge = detail.get("multi_challenge", [{}])
            self.assertEqual(ClientMode.POLL, multi_challenge[0].get("client_mode"))
            # Challenge data must be in REQUIRE_PRESENCE mode with no display_code
            challenge = get_challenges(serial=self.serial_push, transaction_id=transaction_id)[0]
            challenge_data = challenge.get_data()
            self.assertIsInstance(challenge_data, dict)
            self.assertEqual(challenge_data.get("type"), "push")
            self.assertEqual(challenge_data.get("mode"), PushMode.REQUIRE_PRESENCE)
            self.assertNotIn("display_code", challenge_data)
            presence_answer = challenge_data.get("correct_answer")

        # check auth log
        auth_log_entries = assert_authentication_log([AuthEventType.CHALLENGE_TRIGGERED])
        assert_authentication_log_entry(auth_log_entries[AuthEventType.CHALLENGE_TRIGGERED], user=user,
                                        serials={self.serial_push}, transaction_id=transaction_id,
                                        endpoint='/validate/check')

        # /polltransaction: challenge not yet answered
        with self.app.test_request_context('/validate/polltransaction',
                                           method='GET',
                                           query_string={"transaction_id": transaction_id}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res)
            self.assertFalse(res.json.get("result").get("value"), res.json)
            self.assertEqual("pending", res.json.get("detail").get("challenge_status"), res.json)
        # no new auth log entry
        assert_authentication_log([AuthEventType.CHALLENGE_TRIGGERED])

        # Smartphone polls for the challenge
        timestamp = datetime.datetime.now(tz=datetime.UTC).isoformat()
        sign_string = f"{self.serial_push}|{timestamp}"
        sig = self.smartphone_private_key.sign(sign_string.encode('utf8'),
                                               padding.PKCS1v15(),
                                               hashes.SHA256())
        with self.app.test_request_context('/ttype/push',
                                           method='GET',
                                           query_string={"serial": self.serial_push,
                                                         "timestamp": timestamp,
                                                         "signature": b32encode(sig)}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res)
            value = res.json.get("result").get("value")
            self.assertTrue(len(value) > 0)
            # Presence options must be present; no display_code (not code_to_phone mode)
            self.assertIn("require_presence", value[0])
            self.assertNotIn("display_code", value[0])
            nonce = value[0].get("nonce")
        # no new auth log entry
        assert_authentication_log([AuthEventType.CHALLENGE_TRIGGERED])

        # Smartphone answers with the correct presence_answer
        sign_string = f"{nonce}|{self.serial_push}|{presence_answer}"
        sig = self.smartphone_private_key.sign(sign_string.encode('utf8'),
                                               padding.PKCS1v15(),
                                               hashes.SHA256())
        with self.app.test_request_context('/ttype/push',
                                           method='POST',
                                           query_string={"serial": self.serial_push,
                                                         "timestamp": timestamp,
                                                         "presence_answer": presence_answer,
                                                         "signature": b32encode(sig)}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res)
            self.assertTrue(res.json.get("result").get("value"), res.json)
            # No display_code should be returned — this is require_presence, not code_to_phone
            self.assertNotIn("display_code", res.json.get("detail") or {})
        auth_log_entries = assert_authentication_log(
            [AuthEventType.CHALLENGE_TRIGGERED, AuthEventType.CHALLENGE_ANSWERED_OUT_OF_BAND])
        assert_authentication_log_entry(auth_log_entries[AuthEventType.CHALLENGE_ANSWERED_OUT_OF_BAND], user=user,
                                        serials={self.serial_push}, transaction_id=transaction_id,
                                        endpoint='/ttype/push')

        # /polltransaction: challenge is now answered
        with self.app.test_request_context('/validate/polltransaction',
                                           method='GET',
                                           query_string={"transaction_id": transaction_id}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res)
            self.assertTrue(res.json.get("result").get("value"), res.json)
            self.assertEqual("accept", res.json.get("detail").get("challenge_status"), res.json)
        # polling should not write to the auth log
        assert_authentication_log([AuthEventType.CHALLENGE_TRIGGERED, AuthEventType.CHALLENGE_ANSWERED_OUT_OF_BAND])

        # Finalize authentication
        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"user": "selfservice", "pass": "",
                                                 "transaction_id": transaction_id},
                                           headers={"user_agent": "privacyidea-cp/2.0"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res)
            self.assertTrue(res.json.get("result").get("value"), res.json)
            self.assertEqual(AUTH_RESPONSE.ACCEPT,
                             res.json.get("result").get("authentication"), res.json)
        # Now login is completed
        auth_log_entries = assert_authentication_log(
            [AuthEventType.CHALLENGE_TRIGGERED, AuthEventType.CHALLENGE_ANSWERED_OUT_OF_BAND,
             AuthEventType.LOGIN_SUCCESS])
        assert_authentication_log_entry(auth_log_entries[AuthEventType.LOGIN_SUCCESS], user=user,
                                        serials={self.serial_push}, transaction_id=transaction_id,
                                        client_label="privacyidea-cp/2.0", endpoint='/validate/check')

        remove_token(self.serial_push)
        delete_policy("push_config")
        delete_policy("push_mode_code_to_phone")
        delete_policy("push_require_presence")

    def test_20_push_code_to_phone_with_push_wait(self):
        """
        Test that if both code_to_phone and push_wait are enabled, push_wait takes precedence.
        """
        self.setUp_user_realms()
        push_wait_time_seconds = 5
        set_policy("push_config", scope=SCOPE.ENROLL,
                   action=f"{PushAction.FIREBASE_CONFIG}={POLL_ONLY},"
                          f"{PushAction.REGISTRATION_URL}={REGISTRATION_URL}")
        set_policy("push_mode_code_to_phone", scope=SCOPE.AUTH, action=f"{PushAction.PUSH_CODE_TO_PHONE}=1")
        set_policy("push_wait", scope=SCOPE.AUTH, action=f"{PushAction.WAIT}={push_wait_time_seconds}")

        # Create Token Init
        with self.app.test_request_context('/token/init',
                                           method='POST',
                                           data={"type": "push",
                                                 "pin": "push_pin",
                                                 "user": "selfservice",
                                                 "realm": self.realm1,
                                                 "serial": self.serial_push,
                                                 "genkey": 1},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            detail = res.json.get("detail")
            enrollment_credential = detail.get("enrollment_credential")

        # Complete Creation
        with self.app.test_request_context('/ttype/push',
                                           method='POST',
                                           data={"enrollment_credential": enrollment_credential,
                                                 "serial": self.serial_push,
                                                 "pubkey": self.smartphone_public_key_pem_urlsafe,
                                                 "fbtoken": "firebaseT"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res)

        # The challenge is deleted once the request returns, so its data can only be
        # inspected while /validate/check is still blocking in the push_wait loop. Capture
        # it in parallel to assert that push_wait forced STANDARD mode over code_to_phone.
        captured = {}

        def capture_challenge_data():
            for _ in range(50):
                # A fresh request context per poll gives a fresh DB read, so the challenge
                # created by the blocking request becomes visible.
                with self.app.test_request_context():
                    challenges = get_challenges(serial=self.serial_push)
                    if challenges:
                        captured["data"] = challenges[0].get_data()
                        captured["transaction_id"] = challenges[0].transaction_id
                        return
                time.sleep(0.2)

        inspector = threading.Thread(target=capture_challenge_data)
        inspector.start()

        # Authentication
        clear_log()
        start_time = time.time()
        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"user": "selfservice",
                                                 "pass": "push_pin"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res)
            # Check that we actually waited
            self.assertGreater(time.time() - start_time, push_wait_time_seconds - 1)
            result = res.json.get("result")
            # The challenge was not answered in time, so we get reject.
            self.assertTrue(result.get("status"))
            self.assertFalse(result.get("value"))
            self.assertEqual(AUTH_RESPONSE.REJECT, result.get("authentication"))
        inspector.join()

        # The parallel hook saw the live challenge: STANDARD takes precedence because
        # push_wait disables code_to_phone, hence no display_code is generated.
        self.assertIn("data", captured, "inspector thread never observed the live challenge")
        self.assertEqual("push", captured["data"].get("type"))
        self.assertEqual(PushMode.STANDARD, captured["data"].get("mode"))
        self.assertNotIn("display_code", captured["data"])
        # The timed-out push_wait challenge is cleaned up, it never outlives the request
        self.assertEqual([], get_challenges())

        # check auth log: a timed-out push_wait is recorded only as CHALLENGE_TRIGGERED
        auth_log_entries = assert_authentication_log([AuthEventType.CHALLENGE_TRIGGERED])
        assert_authentication_log_entry(auth_log_entries[AuthEventType.CHALLENGE_TRIGGERED],
                                        user=User("selfservice", self.realm1), serials={self.serial_push},
                                        transaction_id=captured.get("transaction_id"), endpoint='/validate/check')

        remove_token(self.serial_push)
        delete_policy("push_config")
        delete_policy("push_mode_code_to_phone")
        delete_policy("push_wait")

    def _start_smartphone_answer(self, mode: str = "accept",
                                 decline_reason: str | None = None) -> "_PushSmartphoneAnswer":
        """Start and return a :class:`_PushSmartphoneAnswer` thread for the pending push_wait
        challenge. After ``join()`` its ``response`` holds the JSON of the answer POST."""
        thread = _PushSmartphoneAnswer(self.app, self.smartphone_private_key, self.serial_push, mode, decline_reason)
        thread.start()
        return thread

    def test_21_push_wait_success(self):
        """
        Push with push_wait, answered successfully: the smartphone confirms the challenge
        while /validate/check is still blocking in the push_wait loop. Authentication
        succeeds and the answered challenge is cleaned up (it never outlives the request).
        """
        self.setUp_user_realms()
        user = User("selfservice", self.realm1)
        set_policy("push_config", scope=SCOPE.ENROLL,
                   action=f"{PushAction.FIREBASE_CONFIG}={POLL_ONLY},{PushAction.REGISTRATION_URL}={REGISTRATION_URL}")
        set_policy("push_wait", scope=SCOPE.AUTH, action=f"{PushAction.WAIT}=20")
        self._enroll_push_token()

        clear_log()
        smartphone = self._start_smartphone_answer("accept")
        try:
            with self.app.test_request_context('/validate/check', method='POST',
                                               data={"user": "selfservice", "pass": "push_pin"}):
                res = self.app.full_dispatch_request()
                self.assertEqual(200, res.status_code, res)
                result = res.json.get("result")
                self.assertTrue(result.get("value"), res.json)
                self.assertEqual(AUTH_RESPONSE.ACCEPT, result.get("authentication"), res.json)
        finally:
            smartphone.join()

        auth_log_entries = assert_authentication_log([AuthEventType.CHALLENGE_TRIGGERED,
                                                      AuthEventType.CHALLENGE_ANSWERED_OUT_OF_BAND,
                                                      AuthEventType.LOGIN_SUCCESS])
        assert_authentication_log_entry(auth_log_entries[AuthEventType.CHALLENGE_TRIGGERED], user=user,
                                        serials={self.serial_push}, transaction_id=smartphone.transaction_id,
                                        endpoint='/validate/check')
        assert_authentication_log_entry(auth_log_entries[AuthEventType.CHALLENGE_ANSWERED_OUT_OF_BAND], user=user,
                                        serials={self.serial_push}, transaction_id=smartphone.transaction_id,
                                        endpoint='/ttype/push')
        assert_authentication_log_entry(auth_log_entries[AuthEventType.LOGIN_SUCCESS], user=user,
                                        serials={self.serial_push}, transaction_id=smartphone.transaction_id,
                                        endpoint='/validate/check')

        # The answered push_wait challenge is cleaned up, it never outlives the request
        self.assertEqual([], get_challenges(serial=self.serial_push))

        remove_token(self.serial_push)
        delete_policy("push_config")
        delete_policy("push_wait")

    def test_22_push_wait_declined(self):
        """
        Push with push_wait, declined: the smartphone declines while /validate/check is blocking.
        The wait loop short-circuits on the decline (well before the timeout) and reports DECLINED
        with challenge_status "declined"; the challenge is cleaned up.
        """
        self.setUp_user_realms()
        user = User("selfservice", self.realm1)
        set_policy("push_config", scope=SCOPE.ENROLL,
                   action=f"{PushAction.FIREBASE_CONFIG}={POLL_ONLY},"
                          f"{PushAction.REGISTRATION_URL}={REGISTRATION_URL}")
        # A long timeout so that returning quickly proves the loop broke early on the decline.
        set_policy("push_wait", scope=SCOPE.AUTH, action=f"{PushAction.WAIT}=20")
        self._enroll_push_token()

        clear_log()
        smartphone = self._start_smartphone_answer("decline")
        try:
            start_time = time.monotonic()
            with self.app.test_request_context('/validate/check', method='POST',
                                               data={"user": "selfservice", "pass": "push_pin"}):
                res = self.app.full_dispatch_request()
                elapsed_time = time.monotonic() - start_time
                self.assertEqual(200, res.status_code, res)
                result = res.json.get("result")
                self.assertFalse(result.get("value"), res.json)
                # The decline short-circuits the wait: DECLINED, not a timeout REJECT
                self.assertEqual(AUTH_RESPONSE.DECLINED, result.get("authentication"), res.json)
                self.assertEqual("declined", res.json["detail"].get("challenge_status"), res.json)
                # Returned well before the 20s timeout
                self.assertLess(elapsed_time, 15, f"push_wait did not short-circuit on decline ({elapsed_time}s)")
        finally:
            smartphone.join()

        auth_log_entries = assert_authentication_log([AuthEventType.CHALLENGE_TRIGGERED,
                                                      AuthEventType.CHALLENGE_DECLINED])
        assert_authentication_log_entry(auth_log_entries[AuthEventType.CHALLENGE_TRIGGERED], user=user,
                                        serials={self.serial_push}, transaction_id=smartphone.transaction_id,
                                        endpoint='/validate/check')
        assert_authentication_log_entry(auth_log_entries[AuthEventType.CHALLENGE_DECLINED], user=user,
                                        serials={self.serial_push}, transaction_id=smartphone.transaction_id,
                                        endpoint='/ttype/push', reason=AuthEventReason.CHALLENGE_DECLINED_ON_DEVICE)

        # The decline (valid signature) was accepted by the server
        self.assertTrue(smartphone.response["result"]["value"], smartphone.response)
        # The declined push_wait challenge is cleaned up
        self.assertEqual([], get_challenges(serial=self.serial_push))
        self.assertIn("status: declined",
                      self.find_most_recent_audit_entry(action="POST /validate/check")["action_detail"])

        remove_token(self.serial_push)
        delete_policy("push_config")
        delete_policy("push_wait")

    def test_22a_push_wait_cancelled(self):
        """
        Push with push_wait, cancelled (user aborted their own request): the smartphone sends
        decline_reason=cancelled.
        The wait loop short-circuits and reports DECLINED with challenge_status "cancelled" so the
        two events can be told apart downstream.
        """
        self.setUp_user_realms()
        set_policy("push_config", scope=SCOPE.ENROLL,
                   action=f"{PushAction.FIREBASE_CONFIG}={POLL_ONLY},{PushAction.REGISTRATION_URL}={REGISTRATION_URL}")
        set_policy("push_wait", scope=SCOPE.AUTH, action=f"{PushAction.WAIT}=20")
        self._enroll_push_token()

        smartphone = self._start_smartphone_answer("decline", decline_reason=PushDeclineReason.CANCELLED)
        try:
            start_time = time.monotonic()
            with self.app.test_request_context('/validate/check', method='POST',
                                               data={"user": "selfservice", "pass": "push_pin"}):
                res = self.app.full_dispatch_request()
                elapsed_time = time.monotonic() - start_time
                self.assertEqual(200, res.status_code, res)
                self.assertFalse(res.json["result"].get("value"), res.json)
                self.assertEqual(AUTH_RESPONSE.DECLINED, res.json["result"].get("authentication"), res.json)
                self.assertEqual("cancelled", res.json["detail"].get("challenge_status"), res.json)
                self.assertLess(elapsed_time, 15, f"push_wait did not short-circuit on cancel ({elapsed_time}s)")
        finally:
            smartphone.join()

        self.assertTrue(smartphone.response["result"]["value"], smartphone.response)
        self.assertEqual([], get_challenges(serial=self.serial_push))
        self.assertIn("status: cancelled",
                      self.find_most_recent_audit_entry(action="POST /validate/check")["action_detail"])

        remove_token(self.serial_push)
        delete_policy("push_config")
        delete_policy("push_wait")

    def test_23_push_wait_failed(self):
        """
        Push with push_wait, invalid answer: the smartphone posts a bad signature while
        /validate/check is blocking. The answer is rejected, the loop times out and rejects;
        the challenge is cleaned up.
        """
        self.setUp_user_realms()
        user = User("selfservice", self.realm1)
        set_policy("push_config", scope=SCOPE.ENROLL,
                   action=f"{PushAction.FIREBASE_CONFIG}={POLL_ONLY},{PushAction.REGISTRATION_URL}={REGISTRATION_URL}")
        set_policy("push_wait", scope=SCOPE.AUTH, action=f"{PushAction.WAIT}=3")
        self._enroll_push_token()

        clear_log()
        smartphone = self._start_smartphone_answer("fail")
        try:
            with self.app.test_request_context('/validate/check', method='POST',
                                               data={"user": "selfservice", "pass": "push_pin"}):
                res = self.app.full_dispatch_request()
                self.assertEqual(200, res.status_code, res)
                result = res.json.get("result")
                self.assertFalse(result.get("value"), res.json)
                self.assertEqual(AUTH_RESPONSE.REJECT, result.get("authentication"), res.json)
        finally:
            smartphone.join()

        auth_log_entries = assert_authentication_log([AuthEventType.CHALLENGE_TRIGGERED,
                                                      AuthEventType.CHALLENGE_ANSWERED_FAIL])
        assert_authentication_log_entry(auth_log_entries[AuthEventType.CHALLENGE_TRIGGERED], user=user,
                                        serials={self.serial_push}, transaction_id=smartphone.transaction_id,
                                        endpoint='/validate/check')
        assert_authentication_log_entry(auth_log_entries[AuthEventType.CHALLENGE_ANSWERED_FAIL], user=user,
                                        serials={self.serial_push}, transaction_id=smartphone.transaction_id,
                                        endpoint='/ttype/push')

        # The invalid signature was rejected by the server
        self.assertFalse(smartphone.response["result"]["value"], smartphone.response)
        # The push_wait challenge is cleaned up
        self.assertEqual([], get_challenges(serial=self.serial_push))

        remove_token(self.serial_push)
        delete_policy("push_config")
        delete_policy("push_wait")

    def test_24_push_wait_late_answer(self):
        """
        Push with push_wait, answered too late: the smartphone confirms only after the wait has
        already timed out. The challenge has been cleaned up, so the late confirmation finds no
        matching challenge and is rejected - no stray answered challenge is resurrected.
        """
        self.setUp_user_realms()
        user = User("selfservice", self.realm1)
        set_policy("push_config", scope=SCOPE.ENROLL,
                   action=f"{PushAction.FIREBASE_CONFIG}={POLL_ONLY},"
                          f"{PushAction.REGISTRATION_URL}={REGISTRATION_URL}")
        set_policy("push_wait", scope=SCOPE.AUTH, action=f"{PushAction.WAIT}=2")
        self._enroll_push_token()

        # Capture the challenge nonce during the wait but do not answer, so the auth times out.
        clear_log()
        smartphone = self._start_smartphone_answer("capture")
        try:
            with self.app.test_request_context('/validate/check', method='POST',
                                               data={"user": "selfservice", "pass": "push_pin"}):
                res = self.app.full_dispatch_request()
                self.assertEqual(200, res.status_code, res)
                result = res.json.get("result")
                self.assertFalse(result.get("value"), res.json)
                self.assertEqual(AUTH_RESPONSE.REJECT, result.get("authentication"), res.json)
        finally:
            smartphone.join()
        # The timed-out push_wait challenge is cleaned up
        self.assertEqual([], get_challenges(serial=self.serial_push))

        # The smartphone now answers with a valid signature, but the challenge is already gone.
        self.assertIsNotNone(smartphone.nonce, "smartphone never observed the push_wait challenge")
        answer_sig = self.smartphone_private_key.sign(f"{smartphone.nonce}|{self.serial_push}".encode(),
                                                      padding.PKCS1v15(), hashes.SHA256())
        with self.app.test_request_context('/ttype/push', method='POST',
                                           data={"serial": self.serial_push, "signature": b32encode(answer_sig)}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res)
            # No matching challenge -> the late confirmation is rejected
            self.assertFalse(res.json["result"]["value"], res.json)
        # No challenge was resurrected by the late answer
        self.assertEqual([], get_challenges(serial=self.serial_push))

        # Two separate attempts: the timed-out trigger (abandoned), and the orphaned late answer, which found no
        # challenge and so carries no transaction_id to correlate back — it is its own attempt, not the trigger's.
        auth_log_entries = assert_authentication_log([AuthEventType.CHALLENGE_TRIGGERED,
                                                      AuthEventType.CHALLENGE_ANSWERED_FAIL],
                                                     same_attempt=False)
        assert_authentication_log_entry(auth_log_entries[AuthEventType.CHALLENGE_TRIGGERED], user=user,
                                        serials={self.serial_push}, transaction_id=smartphone.transaction_id,
                                        endpoint='/validate/check')
        assert_authentication_log_entry(auth_log_entries[AuthEventType.CHALLENGE_ANSWERED_FAIL], user=user,
                                        serials={self.serial_push}, endpoint='/ttype/push')

        remove_token(self.serial_push)
        delete_policy("push_config")
        delete_policy("push_wait")

    def test_24b_push_wait_no_challenge_keeps_other_challenges(self):
        """
        If create_challenge persists nothing (no firebase_configuration), push_wait gets
        transaction_id=None. The cleanup must NOT delete by serial alone, otherwise it would
        wipe unrelated challenges of the same token.
        """
        self.setUp_user_realms()
        set_policy("push_config", scope=SCOPE.ENROLL,
                   action=f"{PushAction.FIREBASE_CONFIG}={POLL_ONLY},"
                          f"{PushAction.REGISTRATION_URL}={REGISTRATION_URL}")
        set_policy("push_wait", scope=SCOPE.AUTH, action=f"{PushAction.WAIT}=1")
        self._enroll_push_token()
        # Remove the firebase config so create_challenge does not persist a challenge
        # and returns transaction_id=None.
        get_one_token(serial=self.serial_push).remove_tokeninfo(PushAction.FIREBASE_CONFIG)
        # An unrelated, concurrent challenge for the same token that must survive.
        Challenge(self.serial_push, transaction_id="unrelated-tx", challenge="abc").save()

        with self.app.test_request_context('/validate/check', method='POST',
                                           data={"user": "selfservice", "pass": "push_pin"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res)
            self.assertFalse(res.json["result"]["value"], res.json)

        # The unrelated challenge was not wiped by the push_wait cleanup
        survivors = get_challenges(serial=self.serial_push, transaction_id="unrelated-tx")
        self.assertEqual(1, len(survivors), survivors)

        remove_token(self.serial_push)
        delete_policy("push_config")
        delete_policy("push_wait")

    def test_24c_push_without_challenge_is_not_offered(self):
        """
        A push token that creates no challenge (no firebase_configuration) is neither offered to the client nor
        logged as challenged; only the tokens that got a challenge are. The reply says that the push notification was
        not sent, and does not ask the user to confirm it.
        """
        self.setUp_user_realms()
        user = User("selfservice", self.realm1)
        set_policy("push_config", scope=SCOPE.ENROLL,
                   action=f"{PushAction.FIREBASE_CONFIG}={POLL_ONLY},"
                          f"{PushAction.REGISTRATION_URL}={REGISTRATION_URL}")
        set_policy("challenge_response", scope=SCOPE.AUTH, action=f"{PolicyAction.CHALLENGERESPONSE}=hotp")
        clear_log()
        self._enroll_push_token()
        assert_authentication_log([])
        get_one_token(serial=self.serial_push).remove_tokeninfo(PushAction.FIREBASE_CONFIG)
        hotp = init_token({"type": "hotp", "genkey": 1, "pin": "push_pin"}, user=user)
        hotp_serial = hotp.get_serial()

        clear_log()
        with self.app.test_request_context('/validate/check', method='POST',
                                           data={"user": "selfservice", "pass": "push_pin"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res.json)
        self.assertEqual(AUTH_RESPONSE.CHALLENGE, res.json["result"]["authentication"], res.json)
        detail = res.json["detail"]
        self.assertListEqual([hotp_serial], [challenge["serial"] for challenge in detail["multi_challenge"]])
        self.assertCountEqual(["please enter otp: ", str(NOT_SENT_CHALLENGE_TEXT)], detail["messages"])
        self.assertNotIn(str(DEFAULT_CHALLENGE_TEXT), detail["message"])
        self.assertListEqual([], get_challenges(serial=self.serial_push))
        self.assertEqual(hotp_serial, self.find_most_recent_audit_entry(action="POST /validate/check")["serial"])
        auth_log_entries = assert_authentication_log([AuthEventType.CHALLENGE_TRIGGERED])
        assert_authentication_log_entry(auth_log_entries.all[0], user=user, serials={hotp_serial},
                                        transaction_id=detail["transaction_id"], endpoint='/validate/check')

        clear_log()
        with self.app.test_request_context('/validate/triggerchallenge', method='POST',
                                           data={"user": "selfservice"}, headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res.json)
        detail = res.json["detail"]
        self.assertListEqual([hotp_serial], [challenge["serial"] for challenge in detail["multi_challenge"]])
        self.assertCountEqual(["please enter otp: ", str(NOT_SENT_CHALLENGE_TEXT)], detail["messages"])
        self.assertListEqual([], get_challenges(serial=self.serial_push))
        self.assertEqual(hotp_serial,
                         self.find_most_recent_audit_entry(action="POST /validate/triggerchallenge")["serial"])
        auth_log_entries = assert_authentication_log([AuthEventType.CHALLENGE_TRIGGERED])
        assert_authentication_log_entry(auth_log_entries.all[0], user=user, serials={hotp_serial},
                                        transaction_id=detail["transaction_id"],
                                        endpoint='/validate/triggerchallenge')

        # Without another challenge token, the trigger is rejected instead of naming a challenge that does not exist
        remove_token(hotp_serial)
        clear_log()
        with self.app.test_request_context('/validate/check', method='POST',
                                           data={"user": "selfservice", "pass": "push_pin"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res.json)
        self.assertEqual(AUTH_RESPONSE.REJECT, res.json["result"]["authentication"], res.json)
        self.assertListEqual([], res.json["detail"]["multi_challenge"])
        self.assertEqual(str(NOT_SENT_CHALLENGE_TEXT), res.json["detail"]["message"])
        auth_log_entries = assert_authentication_log([AuthEventType.CHALLENGE_TRIGGER_FAIL])
        assert_authentication_log_entry(auth_log_entries.all[0], user=user, serials={self.serial_push},
                                        reason=AuthEventReason.CHALLENGE_NOT_DELIVERED,
                                        reasons={self.serial_push: AuthEventReason.CHALLENGE_NOT_DELIVERED},
                                        endpoint='/validate/check')

        remove_token(self.serial_push)
        delete_policy("push_config")
        delete_policy("challenge_response")

    def test_24d_push_wait_without_challenge_fails_at_once(self):
        """
        With push_wait, a push token whose push gateway fails while polling is not allowed creates no challenge. The
        request fails at once as CHALLENGE_TRIGGER_FAIL, and an answered challenge of another transaction of the token
        does not answer it. The failcounter only increases with increase_failcounter_on_challenge.
        """
        self.setUp_user_realms()
        user = User("selfservice", self.realm1)
        set_smsgateway(self.firebase_config_name, 'privacyidea.lib.smsprovider.FirebaseProvider.FirebaseProvider',
                       "myFB", FB_CONFIG_VALS)
        self.addCleanup(delete_smsgateway, self.firebase_config_name)
        set_policy("push_config", scope=SCOPE.ENROLL,
                   action=f"{PushAction.FIREBASE_CONFIG}={self.firebase_config_name},"
                          f"{PushAction.REGISTRATION_URL}={REGISTRATION_URL}")
        self.addCleanup(delete_policy, "push_config")
        self._enroll_push_token()
        self.addCleanup(remove_token, self.serial_push)
        # A wait that is long enough for the test to time out if the request waited
        set_policy("push_wait", scope=SCOPE.AUTH,
                   action=f"{PushAction.WAIT}=600,{PushAction.ALLOW_POLLING}={PushAllowPolling.DENY}")
        self.addCleanup(delete_policy, "push_wait")
        other_transaction_id = "44440000444400004444"
        answered = Challenge(self.serial_push, transaction_id=other_transaction_id, data={"type": "push"})
        answered.set_otp_status(True)
        answered.save()

        def check() -> Response:
            with mock.patch("privacyidea.lib.tokens.pushtoken._submit_push_message", return_value=False):
                with self.app.test_request_context('/validate/check', method='POST',
                                                   data={"user": "selfservice", "pass": "push_pin"}):
                    response = self.app.full_dispatch_request()
            self.assertEqual(200, response.status_code, response.json)
            return response

        clear_log()
        res = check()
        self.assertEqual(AUTH_RESPONSE.REJECT, res.json["result"]["authentication"], res.json)
        self.assertEqual("The PIN was correct, but the push notification was not sent.",
                         res.json["detail"]["message"])
        self.assertEqual(0, get_one_token(serial=self.serial_push).token.failcount)
        self.assertListEqual([other_transaction_id],
                             [challenge.transaction_id for challenge in get_challenges(serial=self.serial_push)])
        # push_wait logs CHALLENGE_TRIGGERED before it waits, so the single row also shows that it did not wait
        auth_log_entries = assert_authentication_log([AuthEventType.CHALLENGE_TRIGGER_FAIL])
        assert_authentication_log_entry(auth_log_entries.all[0], user=user, serials={self.serial_push},
                                        reason=AuthEventReason.CHALLENGE_NOT_DELIVERED,
                                        reasons={self.serial_push: AuthEventReason.CHALLENGE_NOT_DELIVERED},
                                        endpoint='/validate/check')

        set_policy("increase_failcounter", scope=SCOPE.AUTH, action=PolicyAction.INCREASE_FAILCOUNTER_ON_CHALLENGE)
        self.addCleanup(delete_policy, "increase_failcounter")
        res = check()
        self.assertEqual(AUTH_RESPONSE.REJECT, res.json["result"]["authentication"], res.json)
        self.assertEqual(1, get_one_token(serial=self.serial_push).token.failcount)

    def test_25_push_answer_challenge_deleted_concurrently(self):
        """
        If the challenge row is deleted concurrently while the smartphone answer is being
        committed (e.g. a push_wait timeout firing at the same instant), the /ttype/push handler
        must not raise (HTTP 500) but report a clean negative result.
        """
        self.setUp_user_realms()
        user = User("selfservice", self.realm1)
        set_policy("push_config", scope=SCOPE.ENROLL,
                   action=f"{PushAction.FIREBASE_CONFIG}={POLL_ONLY},"
                          f"{PushAction.REGISTRATION_URL}={REGISTRATION_URL}")
        self._enroll_push_token()

        # Trigger a challenge and read its nonce
        clear_log()
        with self.app.test_request_context('/validate/check', method='POST',
                                           data={"user": "selfservice", "pass": "push_pin"}):
            self.assertEqual(200, self.app.full_dispatch_request().status_code)
        challenges = get_challenges(serial=self.serial_push)
        self.assertEqual(1, len(challenges))
        nonce = challenges[0].challenge
        transaction_id = challenges[0].transaction_id

        answer_sig = self.smartphone_private_key.sign(f"{nonce}|{self.serial_push}".encode(),
                                                      padding.PKCS1v15(), hashes.SHA256())
        # Simulate the challenge row vanishing during the answer commit. The handler may hold
        # either a DB-backed Challenge or a cached ChallengeDTO (when PI_REDIS_CACHE_CHALLENGES
        # is enabled), so patch save() on both backends to exercise the StaleDataError path
        # regardless of which one get_challenges() returns.
        with (mock.patch.object(Challenge, "save", side_effect=StaleDataError("row gone")),
              mock.patch.object(ChallengeDTO, "save", side_effect=StaleDataError("row gone"))):
            with self.app.test_request_context('/ttype/push', method='POST',
                                               data={"serial": self.serial_push,
                                                     "signature": b32encode(answer_sig)}):
                res = self.app.full_dispatch_request()
                self.assertEqual(200, res.status_code, res)
                self.assertFalse(res.json["result"]["value"], res.json)

        # The answer was rolled back, so the audit log must not claim an outcome
        self.assert_empty_string(self.find_most_recent_audit_entry(action="POST /ttype/<ttype>")["action_detail"])
        auth_log_entries = assert_authentication_log([AuthEventType.CHALLENGE_TRIGGERED,
                                                      AuthEventType.CHALLENGE_ANSWERED_FAIL])
        assert_authentication_log_entry(auth_log_entries[AuthEventType.CHALLENGE_TRIGGERED], user=user,
                                        serials={self.serial_push}, transaction_id=transaction_id,
                                        endpoint='/validate/check')
        assert_authentication_log_entry(auth_log_entries[AuthEventType.CHALLENGE_ANSWERED_FAIL], user=user,
                                        serials={self.serial_push}, transaction_id=transaction_id,
                                        endpoint='/ttype/push')

        remove_token(self.serial_push)
        delete_policy("push_config")

    def test_26_push_token_owner_fallbacks(self):
        """The conditional-access owner lookup for the push answer falls back to
        an empty user when the serial is missing or does not resolve to a token,
        so the pre-check never refuses an answer over identity resolution."""
        resolve = PushTokenClass._resolve_token_owner
        with self.app.test_request_context():
            # Missing serial -> empty user, no DB lookup.
            self.assertFalse(resolve(None))
            self.assertFalse(resolve(""))
            # Unresolvable serial -> get_one_token raises -> empty user.
            self.assertFalse(resolve("NO_SUCH_SERIAL_XYZ"))


    def test_26_polled_notification_names_the_triggering_client(self):
        """
        The tags of the triggering client have to survive until the smartphone polls.

        This goes through the real stack on both ends: /validate/check carries the client,
        GET /ttype/push carries the smartphone. The ttype blueprint does not set
        g.request_headers, so a notification rendered at poll time could not name the
        client - it has to come from the challenge.
        """
        self.setUp_user_realms()
        set_policy("push_26_enroll", scope=SCOPE.ENROLL,
                   action=f"{PushAction.FIREBASE_CONFIG}={POLL_ONLY},"
                          f"{PushAction.REGISTRATION_URL}={REGISTRATION_URL}")
        set_policy("push_26_text", scope=SCOPE.AUTH,
                   action=f"{PushAction.MOBILE_TEXT}=login from {{client_ip}} via {{ua_browser}} at {{action}}")
        self._enroll_push_token()

        with self.app.test_request_context('/validate/check', method='POST',
                                           data={"user": "selfservice", "realm": self.realm1,
                                                 "pass": "push_pin"},
                                           headers={"User-Agent": "TestPlugin/9.9"},
                                           environ_base={"REMOTE_ADDR": "10.1.2.3"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code)
            self.assertFalse(res.json["result"]["value"])

        timestamp = datetime.datetime.now(tz=datetime.UTC).isoformat()
        poll_sig = self.smartphone_private_key.sign(f"{self.serial_push}|{timestamp}".encode(),
                                                    padding.PKCS1v15(), hashes.SHA256())
        with self.app.test_request_context('/ttype/push', method='GET',
                                           query_string={"serial": self.serial_push,
                                                         "timestamp": timestamp,
                                                         "signature": b32encode(poll_sig)}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code)
            challenges = res.json["result"]["value"]

        self.assertEqual(1, len(challenges), challenges)
        self.assertEqual("login from 10.1.2.3 via TestPlugin at /validate/check",
                         challenges[0]["question"])

        remove_token(self.serial_push)
        delete_policy("push_26_text")
        delete_policy("push_26_enroll")


class PushDeclineReasonTestCase(PushTokenTestMixin, MyApiTestCase):
    """
    Tests for the push decline_reason feature (cancelled vs unknown_trigger) and
    the open-challenge guard in _handle_auth_response. The push_wait reaction to
    a decline lives with the push_wait tests in PushAPITestCase.
    """

    def _setup_standard_push(self) -> None:
        """Enroll a standard (poll-only) push token for "selfservice"."""
        set_policy("push_config", scope=SCOPE.ENROLL,
                   action=f"{PushAction.FIREBASE_CONFIG}={POLL_ONLY},"
                          f"{PushAction.REGISTRATION_URL}={REGISTRATION_URL}")
        self._enroll_push_token()

    def _trigger_challenge(self) -> tuple[str, str]:
        """Trigger a standard push challenge and return (transaction_id, nonce)."""
        with self.app.test_request_context('/validate/check', method='POST',
                                           data={"user": "selfservice", "pass": "push_pin"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res)
            transaction_id = res.json["detail"]["transaction_id"]
        challenge = get_challenges(serial=self.serial_push, transaction_id=transaction_id)[0]
        return transaction_id, challenge.challenge

    def _sign(self, data: str) -> bytes:
        """Sign ``data`` with the smartphone key and return the b32-encoded signature."""
        return b32encode(self.smartphone_key.sign(data))

    def _post_decline(self, nonce: str, sign_suffix: str, request_data: dict) -> dict:
        """POST a decline to /ttype/push. ``sign_suffix`` is appended to the signed
        payload; ``request_data`` is merged into the POST body (serial + signature added)."""
        signature = self._sign(f"{nonce}|{self.serial_push}|decline{sign_suffix}")
        data = {"serial": self.serial_push, "signature": signature, "decline": "1"}
        data.update(request_data)
        with self.app.test_request_context('/ttype/push', method='POST', data=data):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res)
            return res.json

    def _audit_action_detail(self, action: str) -> str:
        """Return the action_detail of the most recent audit entry for ``action``."""
        return self.find_most_recent_audit_entry(action=action)["action_detail"]

    def _poll_status(self, transaction_id: str) -> str:
        """Return the challenge_status reported by /validate/polltransaction."""
        with self.app.test_request_context('/validate/polltransaction', method='GET',
                                           query_string={"transaction_id": transaction_id}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res)
            return res.json["detail"]["challenge_status"]

    def test_01_decline_reason_cancelled(self):
        """A signed decline with decline_reason=cancelled sets the CANCELLED session,
        polltransaction reports 'cancelled', the challenge stays (reportable, not deleted)
        and the pending /validate/check is rejected."""
        self.setUp_user_realms()
        self._setup_standard_push()
        transaction_id, nonce = self._trigger_challenge()

        result = self._post_decline(nonce, f"|{PushDeclineReason.CANCELLED}",
                                    {"decline_reason": PushDeclineReason.CANCELLED})
        self.assertTrue(result["result"]["value"], result)

        challenge = get_challenges(serial=self.serial_push, transaction_id=transaction_id)[0]
        self.assertEqual(ChallengeSession.CANCELLED, challenge.get_session(), challenge)
        # The row is kept so the outcome stays reportable
        self.assertEqual("cancelled", self._poll_status(transaction_id))

        # The pending /validate/check is rejected
        with self.app.test_request_context('/validate/check', method='POST',
                                           data={"user": "selfservice", "pass": "x",
                                                 "transaction_id": transaction_id}):
            res = self.app.full_dispatch_request()
            self.assertFalse(res.json["result"]["value"], res.json)
            self.assertEqual(AUTH_RESPONSE.REJECT, res.json["result"]["authentication"], res.json)

        remove_token(self.serial_push)
        delete_policy("push_config")

    def test_02_decline_reason_unknown_trigger(self):
        """
        A signed decline with decline_reason=unknown_trigger keeps the DECLINED session,
        polltransaction reports 'declined' and the pending /validate/check is rejected.
        """
        self.setUp_user_realms()
        self._setup_standard_push()
        transaction_id, nonce = self._trigger_challenge()

        result = self._post_decline(nonce, f"|{PushDeclineReason.UNKNOWN_TRIGGER}",
                                    {"decline_reason": PushDeclineReason.UNKNOWN_TRIGGER})
        self.assertTrue(result["result"]["value"], result)

        challenge = get_challenges(serial=self.serial_push, transaction_id=transaction_id)[0]
        self.assertEqual(ChallengeSession.DECLINED, challenge.get_session(), challenge)
        self.assertEqual("declined", self._poll_status(transaction_id))

        # The pending /validate/check is rejected
        with self.app.test_request_context('/validate/check', method='POST',
                                           data={"user": "selfservice", "pass": "x",
                                                 "transaction_id": transaction_id}):
            res = self.app.full_dispatch_request()
            self.assertFalse(res.json["result"]["value"], res.json)
            self.assertEqual(AUTH_RESPONSE.REJECT, res.json["result"]["authentication"], res.json)

        remove_token(self.serial_push)
        delete_policy("push_config")

    def test_03_decline_no_reason(self):
        """
        An earlier app version declines with a signature over '...|decline' and no decline_reason.
        The signature still verifies and the decline maps to the DECLINED session.
        """
        self.setUp_user_realms()
        self._setup_standard_push()
        transaction_id, nonce = self._trigger_challenge()

        # No reason: signed payload is exactly "{nonce}|{serial}|decline"
        result = self._post_decline(nonce, "", {})
        self.assertTrue(result["result"]["value"], result)

        challenge = get_challenges(serial=self.serial_push, transaction_id=transaction_id)[0]
        self.assertEqual(ChallengeSession.DECLINED, challenge.get_session(), challenge)
        self.assertEqual("declined", self._poll_status(transaction_id))

        remove_token(self.serial_push)
        delete_policy("push_config")

    def test_04_decline_reason_downgrade_rejected(self):
        """
        A MITM cannot downgrade the reason: because the reason is part of the signed
        payload, a signature computed without it (or with a different one) fails when the
        request carries a mismatching decline_reason. The challenge stays open.
        """
        self.setUp_user_realms()
        self._setup_standard_push()
        transaction_id, nonce = self._trigger_challenge()

        # Signature over "...|decline" (no reason), but request claims cancelled -> mismatch
        result = self._post_decline(nonce, "", {"decline_reason": PushDeclineReason.CANCELLED})
        self.assertFalse(result["result"]["value"], result)

        # Signature over "...|decline|unknown_trigger", but request claims cancelled -> mismatch
        result = self._post_decline(nonce, f"|{PushDeclineReason.UNKNOWN_TRIGGER}",
                                    {"decline_reason": PushDeclineReason.CANCELLED})
        self.assertFalse(result["result"]["value"], result)

        # The challenge was neither declined nor cancelled: still open
        challenge = get_challenges(serial=self.serial_push, transaction_id=transaction_id)[0]
        self.assertNotIn(challenge.get_session(),
                         (ChallengeSession.DECLINED, ChallengeSession.CANCELLED), challenge)
        self.assertTrue(challenge.is_open(), challenge)
        self.assertEqual("pending", self._poll_status(transaction_id))

        remove_token(self.serial_push)
        delete_policy("push_config")

    def test_05_polling_get_skips_cancelled(self):
        """After a cancel, the smartphone polling GET no longer offers the challenge."""
        self.setUp_user_realms()
        self._setup_standard_push()
        transaction_id, nonce = self._trigger_challenge()
        self._post_decline(nonce, f"|{PushDeclineReason.CANCELLED}", {"decline_reason": PushDeclineReason.CANCELLED})

        timestamp = datetime.datetime.now(tz=datetime.UTC).isoformat()
        poll_signature = self._sign(f"{self.serial_push}|{timestamp}")
        with self.app.test_request_context('/ttype/push', method='GET',
                                           query_string={"serial": self.serial_push,
                                                         "timestamp": timestamp,
                                                         "signature": poll_signature}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res)
            # The cancelled challenge is not returned to the smartphone
            self.assertListEqual([], res.json["result"]["value"], res.json)

        remove_token(self.serial_push)
        delete_policy("push_config")

    def test_06_is_open_guard_no_reanswer(self):
        """
        The open-challenge guard makes _handle_auth_response idempotent: replaying an
        approve signature on an already-answered challenge, and answering an already-refused
        challenge, are both no-ops.
        """
        self.setUp_user_realms()
        self._setup_standard_push()

        # (a) Answer once, then replay the same approve signature.
        transaction_id, nonce = self._trigger_challenge()
        approve_signature = self._sign(f"{nonce}|{self.serial_push}")
        with self.app.test_request_context('/ttype/push', method='POST',
                                           data={"serial": self.serial_push, "signature": approve_signature}):
            self.assertTrue(self.app.full_dispatch_request().json["result"]["value"])
        challenge = get_challenges(serial=self.serial_push, transaction_id=transaction_id)[0]
        self.assertTrue(challenge.otp_valid, challenge)
        received_after_first = challenge.get_otp_status()[0]
        # Replay: the challenge is already answered -> guard skips it -> no match
        with self.app.test_request_context('/ttype/push', method='POST',
                                           data={"serial": self.serial_push, "signature": approve_signature}):
            self.assertFalse(self.app.full_dispatch_request().json["result"]["value"])
        challenge = get_challenges(serial=self.serial_push, transaction_id=transaction_id)[0]
        self.assertEqual(received_after_first, challenge.get_otp_status()[0], challenge)

        # (b) A refused challenge cannot be flipped to answered by a valid approve signature.
        transaction_id, nonce = self._trigger_challenge()
        self._post_decline(nonce, f"|{PushDeclineReason.UNKNOWN_TRIGGER}",
                           {"decline_reason": PushDeclineReason.UNKNOWN_TRIGGER})
        approve_signature = self._sign(f"{nonce}|{self.serial_push}")
        with self.app.test_request_context('/ttype/push', method='POST',
                                           data={"serial": self.serial_push, "signature": approve_signature}):
            self.assertFalse(self.app.full_dispatch_request().json["result"]["value"])
        challenge = get_challenges(serial=self.serial_push, transaction_id=transaction_id)[0]
        self.assertEqual(ChallengeSession.DECLINED, challenge.get_session(), challenge)
        self.assertFalse(challenge.otp_valid, challenge)

        remove_token(self.serial_push)
        delete_policy("push_config")

    def test_07_is_open_guard_expired(self):
        """An expired challenge is not answerable at the /ttype/push endpoint either."""
        self.setUp_user_realms()
        self._setup_standard_push()
        transaction_id, nonce = self._trigger_challenge()
        force_expire_challenges(transaction_id)

        approve_signature = self._sign(f"{nonce}|{self.serial_push}")
        with self.app.test_request_context('/ttype/push', method='POST',
                                           data={"serial": self.serial_push, "signature": approve_signature}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res)
            self.assertFalse(res.json["result"]["value"], res.json)

        challenge = get_challenges(serial=self.serial_push, transaction_id=transaction_id)[0]
        self.assertFalse(challenge.otp_valid, challenge)

        remove_token(self.serial_push)
        delete_policy("push_config")

    def test_08_code_to_phone_no_regeneration_on_replay(self):
        """Replaying the confirm signature on an already-confirmed code_to_phone challenge
        must not regenerate (and leak) a fresh display_code."""
        self.setUp_user_realms()
        set_policy("push_config", scope=SCOPE.ENROLL,
                   action=f"{PushAction.FIREBASE_CONFIG}={POLL_ONLY},{PushAction.REGISTRATION_URL}={REGISTRATION_URL}")
        set_policy("push_mode_code_to_phone", scope=SCOPE.AUTH,
                   action=f"{PushAction.PUSH_CODE_TO_PHONE}=1")
        self._enroll_push_token()
        transaction_id, nonce = self._trigger_challenge()

        confirm_signature = self._sign(f"{nonce}|{self.serial_push}")
        with self.app.test_request_context('/ttype/push', method='POST',
                                           data={"serial": self.serial_push, "signature": confirm_signature}):
            res = self.app.full_dispatch_request()
            first_code = res.json["detail"]["display_code"]
            self.assertTrue(first_code)

        # Replay the exact same confirm signature
        with self.app.test_request_context('/ttype/push', method='POST',
                                           data={"serial": self.serial_push, "signature": confirm_signature}):
            res = self.app.full_dispatch_request()
            # The already-confirmed challenge is skipped: no new code is generated or leaked
            self.assertFalse(res.json["result"]["value"], res.json)
            self.assertNotIn("display_code", res.json.get("detail") or {})

        # The stored display_code is unchanged
        challenge = get_challenges(serial=self.serial_push, transaction_id=transaction_id)[0]
        self.assertEqual(first_code, challenge.get_data().get("display_code"), challenge)

        remove_token(self.serial_push)
        delete_policy("push_config")
        delete_policy("push_mode_code_to_phone")

    def test_09_decline_reason_unknown_logs_and_declines(self):
        """
        A signed but unrecognized decline_reason still declines (the refusal always takes
        effect) and is logged as app/server vocabulary drift.
        """
        self.setUp_user_realms()
        self._setup_standard_push()
        transaction_id, nonce = self._trigger_challenge()

        with LogCapture(level=logging.INFO) as log_capture:
            result = self._post_decline(nonce, "|totally_unknown", {"decline_reason": "totally_unknown"})
            self.assertTrue(result["result"]["value"], result)
            log_capture.check_present(("privacyidea.lib.tokens.pushtoken", "INFO",
                              "Unknown push decline_reason 'totally_unknown' for token "
                              f"{self.serial_push}; recording as a plain decline."))

        # Falls back to a plain decline
        challenge = get_challenges(serial=self.serial_push, transaction_id=transaction_id)[0]
        self.assertEqual(ChallengeSession.DECLINED, challenge.get_session(), challenge)
        self.assertEqual("declined", self._poll_status(transaction_id))

        remove_token(self.serial_push)
        delete_policy("push_config")

    def test_10_audit_logs_the_refusal_and_its_reason(self):
        """
        The audit entry of the smartphone's answer names the transaction, the resulting status
        and the raw reason the app sent - an unknown reason included, which is what makes the
        app/server drift visible. A legacy decline without a reason logs the status only.
        """
        self.setUp_user_realms()
        self._setup_standard_push()

        for reason, expected in [
                (PushDeclineReason.UNKNOWN_TRIGGER, f"status: declined, reason: {PushDeclineReason.UNKNOWN_TRIGGER}"),
                (PushDeclineReason.CANCELLED, f"status: cancelled, reason: {PushDeclineReason.CANCELLED}"),
                ("from_a_newer_app", "status: declined, reason: from_a_newer_app"),
                (None, "status: declined")]:
            with self.subTest(decline_reason=reason):
                transaction_id, nonce = self._trigger_challenge()
                result = self._post_decline(nonce, f"|{reason}" if reason else "",
                                            {"decline_reason": reason} if reason else {})
                self.assertTrue(result["result"]["value"], result)
                self.assertEqual(f"transaction_id: {transaction_id}, {expected}",
                                 self._audit_action_detail("POST /ttype/<ttype>"))

        remove_token(self.serial_push)
        delete_policy("push_config")

    def test_11_audit_logs_the_accepted_answer(self):
        """
        An accepted answer is logged as well, so the entry tells an approval from a refusal
        instead of leaving the reader to infer it from an empty column.
        """
        self.setUp_user_realms()
        self._setup_standard_push()
        transaction_id, nonce = self._trigger_challenge()

        with self.app.test_request_context('/ttype/push', method='POST',
                                           data={"serial": self.serial_push,
                                                 "signature": self._sign(f"{nonce}|{self.serial_push}")}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res)
            self.assertTrue(res.json["result"]["value"], res.json)

        self.assertEqual(f"transaction_id: {transaction_id}, status: accept",
                         self._audit_action_detail("POST /ttype/<ttype>"))

        remove_token(self.serial_push)
        delete_policy("push_config")

    def test_12_audit_logs_the_refusal_on_validate_check(self):
        """
        The /validate/check that fails because of the refusal names transaction and status,
        instead of only reporting a response that did not match the challenge.
        """
        self.setUp_user_realms()
        self._setup_standard_push()
        transaction_id, nonce = self._trigger_challenge()
        self._post_decline(nonce, f"|{PushDeclineReason.UNKNOWN_TRIGGER}",
                           {"decline_reason": PushDeclineReason.UNKNOWN_TRIGGER})

        with self.app.test_request_context('/validate/check', method='POST',
                                           data={"user": "selfservice", "pass": "x",
                                                 "transaction_id": transaction_id}):
            res = self.app.full_dispatch_request()
            self.assertFalse(res.json["result"]["value"], res.json)

        self.assertEqual(f"transaction_id: {transaction_id}, status: declined",
                         self._audit_action_detail("POST /validate/check"))

        remove_token(self.serial_push)
        delete_policy("push_config")

    def test_13_authentication_log_separates_the_decline_variants(self):
        """
        Each decline reason classifies the answer as its own authentication event, so a
        conditional-access policy can count "I did not trigger this" without counting the
        logins users abandoned themselves. A reason this server does not know - and a legacy
        decline that carries none - stays the unspecified decline: a newer app could invent a
        reason of any weight, so an unrecognized one must never pass for the repudiation.
        """
        self.setUp_user_realms()
        self._setup_standard_push()
        user = User("selfservice", self.realm1)

        for reason, expected_event in [
                (PushDeclineReason.UNKNOWN_TRIGGER, AuthEventType.CHALLENGE_DECLINED_UNKNOWN_TRIGGER),
                (PushDeclineReason.CANCELLED, AuthEventType.CHALLENGE_CANCELLED),
                ("from_a_newer_app", AuthEventType.CHALLENGE_DECLINED),
                (None, AuthEventType.CHALLENGE_DECLINED)]:
            with self.subTest(decline_reason=reason):
                clear_log()
                transaction_id, nonce = self._trigger_challenge()
                result = self._post_decline(nonce, f"|{reason}" if reason else "",
                                            {"decline_reason": reason} if reason else {})
                self.assertTrue(result["result"]["value"], result)

                auth_log_entries = assert_authentication_log([AuthEventType.CHALLENGE_TRIGGERED, expected_event])
                # The refusal came from the device whichever variant it is; the event type carries which one.
                assert_authentication_log_entry(auth_log_entries[expected_event], user=user,
                                                serials={self.serial_push}, transaction_id=transaction_id,
                                                endpoint="/ttype/push",
                                                reason=AuthEventReason.CHALLENGE_DECLINED_ON_DEVICE)
                delete_challenges(serial=self.serial_push)

        remove_token(self.serial_push)
        delete_policy("push_config")

    def test_14_finalizing_after_a_refusal_is_logged_as_the_refusal(self):
        """
        A client that polls and then finalizes runs into the challenge the phone already refused.
        That request is classified as the refusal rather than as an answer that did not match:
        nothing was answered at it, since a refused challenge never reaches the response check.
        Without it, finalizing after a cancel would record the CHALLENGE_ANSWERED_FAIL that keeping
        CHALLENGE_CANCELLED out of the failure rate limits exists to avoid.

        The challenge keeps only "declined" or "cancelled", not the reason behind it, so a
        repudiation reads here as the plain decline - its own event stays on the /ttype/push row,
        which is what keeps it counted once instead of once per request that reports it.
        """
        self.setUp_user_realms()
        self._setup_standard_push()
        user = User("selfservice", self.realm1)

        for reason, answer_event, finalize_event in [
                (PushDeclineReason.CANCELLED,
                 AuthEventType.CHALLENGE_CANCELLED, AuthEventType.CHALLENGE_CANCELLED),
                (PushDeclineReason.UNKNOWN_TRIGGER,
                 AuthEventType.CHALLENGE_DECLINED_UNKNOWN_TRIGGER, AuthEventType.CHALLENGE_DECLINED)]:
            with self.subTest(decline_reason=reason):
                clear_log()
                transaction_id, nonce = self._trigger_challenge()
                self._post_decline(nonce, f"|{reason}", {"decline_reason": reason})

                with self.app.test_request_context('/validate/check', method='POST',
                                                   data={"user": "selfservice", "pass": "",
                                                         "transaction_id": transaction_id}):
                    res = self.app.full_dispatch_request()
                    self.assertFalse(res.json["result"]["value"], res.json)

                auth_log_entries = assert_authentication_log([AuthEventType.CHALLENGE_TRIGGERED,
                                                              answer_event, finalize_event])
                self.assertEqual("/ttype/push", auth_log_entries.all[1].endpoint)
                finalize_entry = auth_log_entries.all[2]
                self.assertEqual("/validate/check", finalize_entry.endpoint)
                assert_authentication_log_entry(finalize_entry, user=user, serials={self.serial_push},
                                                transaction_id=transaction_id, endpoint="/validate/check",
                                                reason=AuthEventReason.CHALLENGE_DECLINED_ON_DEVICE,
                                                reasons={self.serial_push:
                                                         AuthEventReason.CHALLENGE_DECLINED_ON_DEVICE})
                delete_challenges(serial=self.serial_push)

        remove_token(self.serial_push)
        delete_policy("push_config")


class PushKeyAlgorithmTestCase(PushTokenTestMixin, MyApiTestCase):
    """
    The enrollment policy push_key_algorithms decides whether a push token may use an
    ECDSA P-256 key pair instead of RSA 4096. The server key follows the type of the
    smartphone key, signatures in both directions use the same algorithm.
    """
    ec_smartphone_key = SmartphoneKey.ec()
    serial_push = "PIPU7K3Q"

    def setUp(self) -> None:
        super().setUp()
        self.setUp_user_realms()

    def _set_push_policy(self, key_algorithms: str | None = None) -> None:
        action = (f"{PushAction.FIREBASE_CONFIG}={POLL_ONLY},"
                  f"{PushAction.REGISTRATION_URL}={REGISTRATION_URL},"
                  f"{PushAction.TTL}={TTL}")
        if key_algorithms is not None:
            action += f",{PushAction.KEY_ALGORITHMS}={key_algorithms}"
        set_policy("push_key_config", scope=SCOPE.ENROLL, action=action)

    def tearDown(self) -> None:
        if get_tokens(serial=self.serial_push):
            remove_token(self.serial_push)
        delete_policies(["push_key_config"])
        super().tearDown()

    def _init_push_token(self) -> dict:
        """Enrollment step 1: return the detail with the QR URL and the enrollment credential."""
        with self.app.test_request_context('/token/init', method='POST',
                                           data={"type": "push", "pin": "push_pin",
                                                 "user": "selfservice", "realm": self.realm1,
                                                 "serial": self.serial_push, "genkey": 1},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res.json)
            return res.json["detail"]

    def _finish_enrollment(self, enrollment_credential: str, smartphone_key: SmartphoneKey,
                           extra_fields: dict | None = None):
        """
        Enrollment step 2 as the smartphone performs it, returns the response.
        The extra fields (for example the capabilities of the app) are sent along.
        """
        data = {"enrollment_credential": enrollment_credential,
                "serial": self.serial_push,
                "pubkey": smartphone_key.public_key_urlsafe,
                "fbtoken": "fbtoken-initial"}
        data.update(extra_fields or {})
        with self.app.test_request_context('/ttype/push', method='POST', data=data):
            return self.app.full_dispatch_request()

    def _enroll(self, smartphone_key: SmartphoneKey) -> dict:
        detail = self._init_push_token()
        res = self._finish_enrollment(detail["enrollment_credential"], smartphone_key)
        self.assertEqual(200, res.status_code, res.json)
        return res.json["detail"]

    def _trigger_challenge(self) -> str:
        with self.app.test_request_context('/validate/check', method='POST',
                                           data={"user": "selfservice", "pass": "push_pin"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res.json)
            return res.json["detail"]["transaction_id"]

    def _poll(self, smartphone_key: SmartphoneKey) -> list:
        timestamp = datetime.datetime.now(tz=datetime.UTC).isoformat()
        signature = smartphone_key.sign_b32(f"{self.serial_push}|{timestamp}")
        with self.app.test_request_context('/ttype/push', method='GET',
                                           query_string={"serial": self.serial_push,
                                                         "timestamp": timestamp,
                                                         "signature": signature}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res.json)
            return res.json["result"]["value"]

    def _answer(self, nonce: str, smartphone_key: SmartphoneKey, decline: bool = False) -> dict:
        sign_string = f"{nonce}|{self.serial_push}"
        data = {"serial": self.serial_push, "nonce": nonce}
        if decline:
            sign_string += "|decline"
            data["decline"] = "1"
        data["signature"] = smartphone_key.sign_b32(sign_string)
        with self.app.test_request_context('/ttype/push', method='POST', data=data):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res.json)
            return res.json

    def _finalize(self, transaction_id: str) -> dict:
        with self.app.test_request_context('/validate/check', method='POST',
                                           data={"user": "selfservice", "pass": "",
                                                 "transaction_id": transaction_id}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res.json)
            return res.json

    def _assert_server_signatures(self, smartphone_data: dict) -> None:
        """Verify the challenge and the capabilities signature with the token's server key."""
        public_key = load_server_public_key(get_one_token(serial=self.serial_push).get_tokeninfo("public_key_server"))
        sign_string = "{nonce}|{url}|{serial}|{question}|{title}|{sslverify}".format(**smartphone_data)
        verify_b32_signature(public_key, smartphone_data["signature"], sign_string)
        capabilities_input = rfc8785.dumps({"capabilities": json.loads(smartphone_data["capabilities"]),
                                            "nonce": smartphone_data["nonce"]})
        verify_b32_signature(public_key, smartphone_data["capabilities_signature"], capabilities_input)

    def _authenticate(self, smartphone_key: SmartphoneKey) -> None:
        """Trigger a challenge, poll it, check the server signatures, accept it and finalize."""
        transaction_id = self._trigger_challenge()
        challenges = self._poll(smartphone_key)
        self.assertEqual(1, len(challenges), challenges)
        self._assert_server_signatures(challenges[0])
        self.assertTrue(self._answer(challenges[0]["nonce"], smartphone_key)["result"]["value"])
        result = self._finalize(transaction_id)["result"]
        self.assertTrue(result["value"], result)
        self.assertEqual(AUTH_RESPONSE.ACCEPT, result["authentication"])

    @staticmethod
    def _query(url: str) -> dict:
        """The query parameters of the enrollment URL, each with the list of its values."""
        return parse_qs(urlsplit(url).query)

    def test_01_default_policy_url_is_the_old_url_plus_capabilities(self) -> None:
        self._set_push_policy()
        detail = self._init_push_token()
        url = detail["pushurl"]["value"]
        query = self._query(url)
        self.assertNotIn("key_algorithm", query)
        self.assertEqual(["1"], query["v"])
        self.assertEqual([SERVER_ENROLLMENT_CAPABILITIES_JSON], query["capabilities"])

        # Without the capabilities the URL has the parameters of an older server in the same order
        parameter_names = [name for name, _ in parse_qsl(urlsplit(url).query) if name != "capabilities"]
        self.assertEqual(["url", "ttl", "issuer", "enrollment_credential", "v", "serial", "sslverify", "poll_only"],
                         parameter_names)

        res = self._finish_enrollment(detail["enrollment_credential"], self.smartphone_key)
        self.assertEqual(200, res.status_code, res.json)
        self.assertIsInstance(load_public_key_from_detail(res.json["detail"]["public_key"]), RSAPublicKey)
        token = get_one_token(serial=self.serial_push)
        self.assertIsInstance(load_server_public_key(token.get_tokeninfo("public_key_server")), RSAPublicKey)
        self.assertEqual(PushKeyAlgorithm.RSA_4096, token.get_tokeninfo("key_algorithm"))

    def test_02_ec_policy_and_ec_smartphone_key_create_an_ecdsa_token(self) -> None:
        self._set_push_policy(PushKeyAlgorithm.SECP256R1)
        detail = self._init_push_token()
        url = detail["pushurl"]["value"]
        self.assertIn(f"key_algorithm={PushKeyAlgorithm.SECP256R1}", url)
        self.assertIn("v=1", url)

        res = self._finish_enrollment(detail["enrollment_credential"], self.ec_smartphone_key)
        self.assertEqual(200, res.status_code, res.json)
        self.assertEqual(RolloutState.ENROLLED, res.json["detail"]["rollout_state"])

        # The smartphone gets the server key as base64 SubjectPublicKeyInfo without PEM headers
        public_key_b64 = res.json["detail"]["public_key"]
        self.assertNotIn("-----", public_key_b64)
        self.assertNotIn("\n", public_key_b64)
        detail_public_key = load_public_key_from_detail(public_key_b64)
        self.assertIsInstance(detail_public_key, ec.EllipticCurvePublicKey)
        self.assertEqual("secp256r1", detail_public_key.curve.name)
        self.assertEqual(b64decode(public_key_b64),
                         detail_public_key.public_bytes(serialization.Encoding.DER,
                                                        serialization.PublicFormat.SubjectPublicKeyInfo))

        token = get_one_token(serial=self.serial_push)
        server_public_key = load_server_public_key(token.get_tokeninfo("public_key_server"))
        self.assertIsInstance(server_public_key, ec.EllipticCurvePublicKey)
        self.assertEqual("secp256r1", server_public_key.curve.name)
        self.assertEqual(detail_public_key.public_numbers(), server_public_key.public_numbers())
        self.assertEqual(PushKeyAlgorithm.SECP256R1, token.get_tokeninfo("key_algorithm"))

        # Authenticate: the server signs with ECDSA and accepts the ECDSA answer
        self._authenticate(self.ec_smartphone_key)

        # Decline a second challenge
        transaction_id = self._trigger_challenge()
        challenges = self._poll(self.ec_smartphone_key)
        self.assertEqual(1, len(challenges), challenges)
        self.assertTrue(self._answer(challenges[0]["nonce"], self.ec_smartphone_key, decline=True)["result"]["value"])
        with self.app.test_request_context('/validate/polltransaction', method='GET',
                                           query_string={"transaction_id": transaction_id}):
            res = self.app.full_dispatch_request()
            self.assertEqual("declined", res.json["detail"]["challenge_status"], res.json)

        # Update the firebase token with an ECDSA signature
        timestamp = datetime.datetime.now(tz=datetime.UTC).isoformat()
        signature = self.ec_smartphone_key.sign_b32(f"fbtoken-rotated|{self.serial_push}|{timestamp}")
        with self.app.test_request_context('/ttype/push', method='POST',
                                           data={"new_fb_token": "fbtoken-rotated", "serial": self.serial_push,
                                                 "timestamp": timestamp, "signature": signature}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res.json)
            self.assertTrue(res.json["result"]["value"], res.json)
        self.assertEqual("fbtoken-rotated", get_one_token(serial=self.serial_push).get_tokeninfo("firebase_token"))

    def test_03_existing_rsa_token_keeps_working_after_the_policy_switches_to_ec(self) -> None:
        self._set_push_policy()
        self._enroll(self.smartphone_key)
        # A token enrolled before the policy existed has no allowed key algorithms stored
        token = get_one_token(serial=self.serial_push)
        token.remove_tokeninfo("key_algorithms")
        token.remove_tokeninfo("key_algorithm")

        self._set_push_policy(PushKeyAlgorithm.SECP256R1)
        self._authenticate(self.smartphone_key)
        token = get_one_token(serial=self.serial_push)
        self.assertIsInstance(load_server_public_key(token.get_tokeninfo("public_key_server")), RSAPublicKey)

    def test_04_policy_with_both_algorithms_accepts_an_rsa_smartphone_key(self) -> None:
        self._set_push_policy(f"{PushKeyAlgorithm.RSA_4096} {PushKeyAlgorithm.SECP256R1}")
        detail = self._init_push_token()
        # The QR code lists the algorithms in the order of the policy value
        self.assertEqual([f"{PushKeyAlgorithm.RSA_4096},{PushKeyAlgorithm.SECP256R1}"],
                         self._query(detail["pushurl"]["value"]).get("key_algorithm"))

        # An app that cannot create an EC key falls back to RSA
        res = self._finish_enrollment(detail["enrollment_credential"], self.smartphone_key)
        self.assertEqual(200, res.status_code, res.json)
        self.assertIsInstance(load_public_key_from_detail(res.json["detail"]["public_key"]), RSAPublicKey)
        token = get_one_token(serial=self.serial_push)
        self.assertIsInstance(load_server_public_key(token.get_tokeninfo("public_key_server")), RSAPublicKey)
        self._authenticate(self.smartphone_key)

    def test_05_ec_only_policy_rejects_an_rsa_smartphone_key_with_an_update_hint(self) -> None:
        self._set_push_policy(PushKeyAlgorithm.SECP256R1)
        detail = self._init_push_token()

        res = self._finish_enrollment(detail["enrollment_credential"], self.smartphone_key)
        self.assertEqual(400, res.status_code, res.json)
        message = res.json["result"]["error"]["message"]
        self.assertIn("privacyIDEA Authenticator", message)
        self.assertIn("update", message.lower())
        self.assertIn("scan the qr code again", message.lower())

        # The token can still be finished by an updated app
        token = get_one_token(serial=self.serial_push)
        self.assertEqual(RolloutState.CLIENTWAIT, token.token.rollout_state)
        self.assertEqual(detail["enrollment_credential"], token.get_tokeninfo("enrollment_credential"))

    def test_06_ec_key_on_another_curve_is_rejected(self) -> None:
        self._set_push_policy(f"{PushKeyAlgorithm.RSA_4096} {PushKeyAlgorithm.SECP256R1}")
        detail = self._init_push_token()

        res = self._finish_enrollment(detail["enrollment_credential"], SmartphoneKey.ec(ec.SECP384R1()))
        self.assertEqual(400, res.status_code, res.json)
        token = get_one_token(serial=self.serial_push)
        self.assertEqual(RolloutState.CLIENTWAIT, token.token.rollout_state)
        self.assertEqual(detail["enrollment_credential"], token.get_tokeninfo("enrollment_credential"))

    def test_07_policy_definitions_contain_the_key_algorithms(self) -> None:
        with self.app.test_request_context(f'/policy/defs/{SCOPE.ENROLL}', method='GET',
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res.json)
            definitions = res.json["result"]["value"]
        self.assertTrue(PushAction.KEY_ALGORITHMS in definitions, f"{PushAction.KEY_ALGORITHMS} is not defined")
        # A multi-select that keeps the order in which the admin selects the values
        definition = definitions[PushAction.KEY_ALGORITHMS]
        self.assertEqual("str", definition["type"])
        self.assertTrue(definition.get("multiple"), definition)
        self.assertTrue(definition.get("ordered"), definition)
        self.assertEqual([PushKeyAlgorithm.SECP256R1, PushKeyAlgorithm.RSA_4096], definition.get("value"))
        self.assertIn("selected order", definition["desc"])

    def test_08_enrollment_url_announces_what_the_server_can(self) -> None:
        # The capabilities say what the server can, independent of what the policy wants
        self._set_push_policy(PushKeyAlgorithm.SECP256R1)
        query = self._query(self._init_push_token()["pushurl"]["value"])
        self.assertEqual([SERVER_ENROLLMENT_CAPABILITIES_JSON], query["capabilities"])
        self.assertEqual([PushKeyAlgorithm.SECP256R1], query["key_algorithm"])
        self.assertEqual(["1"], query["v"])

    def test_09_disallowed_key_names_the_algorithms_of_the_app(self) -> None:
        self._set_push_policy(PushKeyAlgorithm.SECP256R1)
        detail = self._init_push_token()

        # A new app answers a QR code with capabilities with the object form of its own capabilities
        app_capabilities = '{"decline_reason":true,"key_algorithm":{"values":["rsa_4096"]}}'
        res = self._finish_enrollment(detail["enrollment_credential"], self.smartphone_key,
                                      {"capabilities": app_capabilities})
        self.assertEqual(400, res.status_code, res.json)
        message = res.json["result"]["error"]["message"]
        self.assertIn(PushKeyAlgorithm.SECP256R1, message)
        self.assertIn(PushKeyAlgorithm.RSA_4096, message)

        # No server key is created, the token can still be finished
        token = get_one_token(serial=self.serial_push)
        self.assertEqual(RolloutState.CLIENTWAIT, token.token.rollout_state)
        self.assertEqual(detail["enrollment_credential"], token.get_tokeninfo("enrollment_credential"))
        self.assertFalse(token.get_tokeninfo("public_key_server"))

    def test_10_step2_capabilities_of_all_app_generations_are_accepted(self) -> None:
        # The server reads the capabilities of the app defensively, nothing in them leads to an error
        self._set_push_policy(f"{PushKeyAlgorithm.RSA_4096} {PushKeyAlgorithm.SECP256R1}")
        for app, extra_fields in [("4.7.x without capabilities", {}),
                                  ("4.8.x with the name array", {"capabilities": '["decline_reason"]'}),
                                  ("unreadable", {"capabilities": "not json"}),
                                  ("array of other types", {"capabilities": "[1, {}]"}),
                                  ("object with unknown entries",
                                   {"capabilities": '{"foo":{"values":[1]},"key_algorithm":"x"}'})]:
            with self.subTest(app=app):
                try:
                    detail = self._init_push_token()
                    res = self._finish_enrollment(detail["enrollment_credential"], self.smartphone_key,
                                                  extra_fields)
                    self.assertEqual(200, res.status_code, res.json)
                    token = get_one_token(serial=self.serial_push)
                    self.assertEqual(RolloutState.ENROLLED, token.token.rollout_state)
                    self.assertEqual(PushKeyAlgorithm.RSA_4096, token.get_tokeninfo("key_algorithm"))
                finally:
                    remove_token(self.serial_push)

    def test_11_new_app_fulfils_the_wish(self) -> None:
        self._set_push_policy(f"{PushKeyAlgorithm.SECP256R1} {PushKeyAlgorithm.RSA_4096}")
        detail = self._init_push_token()

        app_capabilities = '{"decline_reason":true,"key_algorithm":{"values":["rsa_4096","secp256r1"]}}'
        res = self._finish_enrollment(detail["enrollment_credential"], self.ec_smartphone_key,
                                      {"capabilities": app_capabilities})
        self.assertEqual(200, res.status_code, res.json)
        self.assertIsInstance(load_public_key_from_detail(res.json["detail"]["public_key"]),
                              ec.EllipticCurvePublicKey)
        token = get_one_token(serial=self.serial_push)
        server_public_key = load_server_public_key(token.get_tokeninfo("public_key_server"))
        self.assertIsInstance(server_public_key, ec.EllipticCurvePublicKey)
        self.assertEqual("secp256r1", server_public_key.curve.name)
        self.assertEqual(PushKeyAlgorithm.SECP256R1, token.get_tokeninfo("key_algorithm"))

    def test_12_qr_lists_the_key_algorithms_in_the_policy_order(self) -> None:
        rsa_key = PushKeyAlgorithm.RSA_4096.value
        ec_key = PushKeyAlgorithm.SECP256R1.value
        for policy_value, expected in [(f"{ec_key} {rsa_key}", [f"{ec_key},{rsa_key}"]),
                                       (f"{rsa_key} {ec_key}", [f"{rsa_key},{ec_key}"]),
                                       (ec_key, [ec_key]),
                                       (None, None)]:
            with self.subTest(policy=policy_value):
                self._set_push_policy(policy_value)
                try:
                    url = self._init_push_token()["pushurl"]["value"]
                    self.assertEqual(expected, self._query(url).get("key_algorithm"), url)
                finally:
                    remove_token(self.serial_push)

    def test_13_step2_rejects_a_pubkey_that_is_not_a_string(self) -> None:
        self._set_push_policy()
        detail = self._init_push_token()
        enrollment_credential = detail["enrollment_credential"]
        for pubkey in (None, 12345):
            with self.subTest(pubkey=pubkey):
                with self.app.test_request_context('/ttype/push', method='POST',
                                                   json={"enrollment_credential": enrollment_credential,
                                                         "serial": self.serial_push,
                                                         "pubkey": pubkey,
                                                         "fbtoken": "fbtoken-initial"}):
                    res = self.app.full_dispatch_request()
                self.assertEqual(400, res.status_code, res.json)
                token = get_one_token(serial=self.serial_push)
                self.assertEqual(RolloutState.CLIENTWAIT, token.token.rollout_state)
                self.assertEqual(enrollment_credential, token.get_tokeninfo("enrollment_credential"))

    def test_14_step2_rejects_an_rsa_pubkey_that_does_not_have_exactly_4096_bits(self) -> None:
        self._set_push_policy()
        detail = self._init_push_token()
        enrollment_credential = detail["enrollment_credential"]
        for key_size in (2048, 4104):
            with self.subTest(key_size=key_size):
                res = self._finish_enrollment(enrollment_credential, SmartphoneKey.rsa(key_size=key_size))
                self.assertEqual(400, res.status_code, res.json)
                self.assertIn("RSA keys must have exactly 4096 bits.", res.json["result"]["error"]["message"])
                token = get_one_token(serial=self.serial_push)
                self.assertEqual(RolloutState.CLIENTWAIT, token.token.rollout_state)
                self.assertEqual(enrollment_credential, token.get_tokeninfo("enrollment_credential"))

    def test_15_disallowed_key_from_an_app_that_reports_an_allowed_algorithm(self) -> None:
        self._set_push_policy(PushKeyAlgorithm.SECP256R1)
        detail = self._init_push_token()
        res = self._finish_enrollment(detail["enrollment_credential"], SmartphoneKey.rsa(),
                                      {"capabilities": '{"key_algorithm":{"values":["rsa_4096","secp256r1"]}}'})
        self.assertEqual(400, res.status_code, res.json)
        message = res.json["result"]["error"]["message"]
        self.assertNotIn("supports only", message)
        self.assertIn("sent a key of the algorithm rsa_4096", message)
        token = get_one_token(serial=self.serial_push)
        self.assertEqual(RolloutState.CLIENTWAIT, token.token.rollout_state)

    def test_16_ec_key_without_ec_policy_is_rejected(self) -> None:
        self._set_push_policy()
        detail = self._init_push_token()
        enrollment_credential = detail["enrollment_credential"]
        res = self._finish_enrollment(enrollment_credential, self.ec_smartphone_key)
        self.assertEqual(400, res.status_code, res.json)
        self.assertEqual("ERR905: The key algorithm secp256r1 is not allowed for this enrollment.",
                         res.json["result"]["error"]["message"])
        token = get_one_token(serial=self.serial_push)
        self.assertEqual(RolloutState.CLIENTWAIT, token.token.rollout_state)
        self.assertEqual(enrollment_credential, token.get_tokeninfo("enrollment_credential"))


class PushGateTestCase(PushTokenTestMixin, _GateContract, _UserGateContract, _PostResponseGateContract,
                       ConditionalAccessApiTestCase):
    """
    The gate contract over ``/ttype/push``, where a smartphone answers a challenge out of band.

    The endpoint that can neither return a rejection response nor raise: the push token hands its result back as a
    ``(bool, dict)`` pair that ``prepare_result`` renders with ``rid`` 1, so there is no ``result.authentication``
    verdict - and an ordinary failed answer carries no ``detail`` at all, so a silent refusal carries none either.
    The opposite of ``/validate/*``, where every failure has a detail and a silent rejection therefore needs the
    generic message to have one too.

    The answer carries no user parameter, so the owner the gate decides on is resolved from the serial; that is
    what makes the user half of the contract apply here at all.
    """

    endpoint_path = "/ttype/push"
    audit_route = "/ttype/<ttype>"
    username = "selfservice"
    counted_event_type = AuthEventType.CHALLENGE_ANSWERED_OUT_OF_BAND
    # One: the answer consumes the challenge, and staging a second one would need a second trigger that the
    # restriction written by the first is already in force for.
    requests_to_trip = 1
    # Left at None although /ttype does fire handlers: the smartphone's answer carries no user parameter for one to
    # rewrite, the owner being resolved from the serial. Worth knowing that the gate here could not re-check a
    # rewrite anyway - the pre-check runs inside the token class, so nothing sets gate_check for the event
    # decorator to call back into.
    event_name = None

    def _assert_own_answer(self, response: Response) -> None:
        """The answer verified, so it is accepted: the counted event here is a success, and the request that trips
        the policy has to be seen to be one rather than merely to have been sent."""
        self._assert_succeeded(response)

    def _trip(self) -> Response:
        """The verified answer is what a policy counts here: an out-of-band approval, not a wrong credential -
        there is no wrong signature a rate limit would be written against. The request that trips it therefore
        *succeeds*, and is answered as the approval it was."""
        return self._authenticate()


    def setUp(self) -> None:
        super().setUp()
        set_policy("push_config", scope=SCOPE.ENROLL,
                   action=f"{PushAction.FIREBASE_CONFIG}={POLL_ONLY},"
                          f"{PushAction.REGISTRATION_URL}={REGISTRATION_URL}")
        self.addCleanup(delete_policy, "push_config")
        self.addCleanup(remove_token, self.serial_push)
        self._enroll_push_token()
        # The challenge is triggered here, before any restriction is in force: triggering it afterwards would be
        # refused by the very gate under test, and the contract needs an answer that would otherwise verify.
        with self.app.test_request_context('/validate/check', method='POST',
                                           data={"user": self.username, "pass": "push_pin"}):
            self.app.full_dispatch_request()
        challenge = get_challenges(serial=self.serial_push)[0]
        self.addCleanup(delete_challenges, serial=self.serial_push)
        self.signature = b32encode(self.smartphone_private_key.sign(
            f"{challenge.challenge}|{self.serial_push}".encode(), padding.PKCS1v15(), hashes.SHA256()))
        self.transaction_id = challenge.transaction_id
        # Setting the scene wrote the CHALLENGE_TRIGGERED row; the contract asserts the whole log, and what it is
        # about is the row the answer produces.
        db.session.query(AuthenticationLogToken).delete()
        db.session.query(AuthenticationLogReason).delete()
        db.session.query(AuthenticationLog).delete()
        db.session.commit()

    def _authenticate(self, remote_addr: str | None = None) -> Response:
        kwargs = {"environ_base": {"REMOTE_ADDR": remote_addr}} if remote_addr else {}
        with self.app.test_request_context('/ttype/push', method='POST',
                                           data={"serial": self.serial_push, "signature": self.signature},
                                           **kwargs):
            return self.app.full_dispatch_request()

    def _assert_succeeded(self, response: Response) -> None:
        self.assertEqual(200, response.status_code, response)
        self.assertTrue(response.json["result"]["value"], response.json)

    def _assert_refused(self, response: Response, message: str | None = None) -> None:
        self.assertEqual(200, response.status_code, response)
        body = response.json
        self.assertIs(False, body["result"]["value"], body)
        # rid 1: a rejection must not grow a verdict field the endpoint never carries.
        self.assertNotIn("authentication", body["result"], body)
        if message is None:
            # An ordinary failed answer here carries no detail at all, so neither may a silent refusal - the
            # generic message would be exactly the tell.
            self.assertNotIn("detail", body, body)
        else:
            self.assertEqual(message, body["detail"]["message"], body)
        # Refused before the signature was checked, so the challenge is still open.
        self.assertTrue(get_challenges(transaction_id=self.transaction_id))


