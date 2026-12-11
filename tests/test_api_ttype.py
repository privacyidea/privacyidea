# SPDX-FileCopyrightText: 2015 NetKnights GmbH <https://netknights.it>
# SPDX-License-Identifier: AGPL-3.0-or-later

import hmac
import urllib
from base64 import b32encode, b64encode, b64decode
from datetime import datetime, UTC
from hashlib import sha1
from zoneinfo import ZoneInfo

from unittest import mock
import responses
from cryptography.hazmat.backends import default_backend
from cryptography.hazmat.primitives import serialization, hashes
from cryptography.hazmat.primitives.asymmetric import padding, rsa

from privacyidea.lib.challenge import get_challenges
from privacyidea.lib.conditional_access.conditions import AUTHENTICATING_ENDPOINTS
from privacyidea.lib.conditional_access.policy import create_conditional_access_policy
from privacyidea.lib.config import delete_privacyidea_config, set_privacyidea_config
from privacyidea.lib.crypto import geturandom
from privacyidea.lib.framework import get_app_local_store
from privacyidea.lib.policies.conditions import ConditionHandleMissingData, ConditionSection
from privacyidea.lib.policy import (SCOPE, PolicyAction, set_policy, delete_policy)
from privacyidea.lib.smsprovider.FirebaseProvider import FirebaseConfig
from privacyidea.lib.smsprovider.SMSProvider import set_smsgateway
from privacyidea.lib.token import (create_challenge, get_tokens, init_token, remove_token)
from privacyidea.lib.tokenclass import ChallengeSession
from privacyidea.lib.tokens.ocra import OCRA
from privacyidea.lib.tokens.pushtoken import (PushAction,
                                              strip_pem_headers,
                                              PUBLIC_KEY_SMARTPHONE, PRIVATE_KEY_SERVER,
                                              PUBLIC_KEY_SERVER,
                                              POLL_ONLY)
from privacyidea.lib.user import (User)
from privacyidea.lib.utils import b32encode_and_unicode, to_bytes, to_unicode
from privacyidea.lib.utils.compare import PrimaryComparators
from .base import MyApiTestCase
from .conditional_access_base import ConditionalAccessApiTestCase
from .test_lib_tokens_push import _check_firebase_params, _create_credential_mock

PWFILE = "tests/testdata/passwords"
HOSTSFILE = "tests/testdata/hosts"
DICT_FILE = "tests/testdata/dictionary"
FIREBASE_FILE = "tests/testdata/firebase-test.json"
CLIENT_FILE = "tests/testdata/google-services.json"
FB_CONFIG_VALS = {
    FirebaseConfig.JSON_CONFIG: FIREBASE_FILE}
REGISTRATION_URL = "http://test/ttype/push"
TTL = "10"


class TtypeAPITestCase(MyApiTestCase):
    """
    test the api.ttype endpoints
    """

    def test_00_create_realms(self):
        self.setUp_user_realms()

    def test_01_tiqr(self):
        init_token({"serial": "TIQR1",
                    "type": "tiqr"}, User("cornelius", self.realm1))
        with self.app.test_request_context('/ttype/tiqr',
                                           method='POST',
                                           data={"action": "metadata",
                                                 "serial": "TIQR1",
                                                 "session": "12345"}):
            res = self.app.full_dispatch_request()
            data = res.json
            identity = data.get("identity")
            service = data.get("service")
            self.assertEqual(identity.get("displayName"), "Cornelius ")
            self.assertEqual(service.get("displayName"), "privacyIDEA")

    def test_03_wrong(self):
        # Test the ttype endpoint for wrong ttype, here /ttype/wrong
        init_token({"serial": "TIQR1",
                    "type": "tiqr"}, User("cornelius", self.realm1))
        with self.app.test_request_context('/ttype/wrong',
                                           method='POST',
                                           data={"action": "metadata",
                                                 "serial": "TIQR1",
                                                 "session": "12345"}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 400, res.status_code)

    def test_04_yubikey(self):
        # ---- Verify signature with test vectors from yubico ----
        init_token({"type": "yubikey",
                    "otpkey": "000102030405060708090a0b0c0d0e0f",
                    "otplen": 44,
                    "yubikey.prefix": "vvungrrdhvtklk"})

        # Add API key to the config
        api_1_key = "mG5be6ZJU1qBGz24yPh/ESM3UdU="
        set_privacyidea_config("yubikey.apiid.1", api_1_key)

        # Test the ttype endpoint for yubikey
        parameters = {"id": "1", "otp": "vvungrrdhvtklknvrtvuvbbkeidikkvgglrvdgrfcdft",
                      "nonce": "jrFwbaYFhn0HoxZIsd9LQ6w2ceU",
                      "h": "%2Bja8S3IjbX593%2FLAgTBixwPNGX4%3D"}
        with self.app.test_request_context('/ttype/yubikey',
                                           query_string=parameters,
                                           method='GET'):
            res = self.app.full_dispatch_request()
            self.assertEqual(res.status_code, 200)
            # The signature is valid, but it is not a valid OTP
            self.assertIn(b"status=BAD_OTP", res.data)

        # ---- Verify signature + otp successfully ----
        init_token({"type": "yubikey",
                    "otpkey": "000102030405060708090a0b0c0d0e0f",
                    "otplen": 44,
                    "yubikey.prefix": "vvungrrdhvtk"})

        # Test the ttype endpoint for yubikey
        parameters = {"id": "1", "otp": "vvungrrdhvtkdvgtiblfkbgturecfllberrvkinnctnn",
                      "nonce": "jrFwbaYFhn0HoxZIsd9LQ6w2ceU"}
        # sign parameters
        data_string = f"id={parameters['id']}&nonce={parameters['nonce']}&otp={parameters['otp']}"
        signature = b64encode(to_bytes(hmac.new(b64decode(api_1_key), to_bytes(data_string), sha1).digest()))
        parameters["h"] = urllib.parse.quote_plus(signature.decode("utf-8"))
        with self.app.test_request_context('/ttype/yubikey',
                                           query_string=parameters,
                                           method='GET'):
            res = self.app.full_dispatch_request()
            self.assertEqual(res.status_code, 200)
            # The signature is valid, but it is not a valid OTP
            self.assertIn(b"status=OK", res.data)

        # ---- Check OTP without sending h (signature) ----
        # create yubikey token
        init_token({"type": "yubikey",
                    "otpkey": "cc17a4d77eaed96e9d14b5c87a02e718",
                    "otplen": 48,
                    "yubikey.prefix": "ebedeeefegeheiej"})

        # Add API key to the config
        set_privacyidea_config("yubikey.apiid.2", "1YMEbMZijD3DzL21UfKGnOOI13c=")

        # Test the ttype endpoint for yubikey
        parameters = {"id": "2", "otp": "ebedeeefegeheiejtjtrutblehenfjljrirgdihrfuetljtt",
                      "nonce": "random nonce"}
        with self.app.test_request_context('/ttype/yubikey',
                                           query_string=parameters,
                                           method='GET'):
            res = self.app.full_dispatch_request()
            self.assertEqual(res.status_code, 200)
            self.assertIn(b"status=OK", res.data)


class TtypeTokenRestrictionTestCase(ConditionalAccessApiTestCase):
    def _exclude(self, ttype):
        path = f"/ttype/{ttype}"
        self.assertNotIn(path, AUTHENTICATING_ENDPOINTS)  # Not an authentication-log filter choice.
        create_conditional_access_policy(
            name="exclude", priority=1, target="user", time_window_seconds=600, counter_types_to_track=["MFA_FAIL"],
            stages=[{"failure_threshold": 0, "actions": [{"action_type": "RESTRICT_TOKEN_TYPES",
                                                          "action_value": {"mode": "exclude",
                                                                           "token_types": [ttype]}}]}],
            conditions=[{"condition_type": "ENDPOINT", "operator": "IN", "value": [path]},
                        {"condition_type": "USER_REALM", "operator": "IN", "value": [self.realm1]}])

    def _request(self, path, **data):
        with self.app.test_request_context(path, method="POST", data=data):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res.data)
            return res

    def _token(self, user, **params):
        token = init_token(params, user)
        self.addCleanup(remove_token, token.get_serial())
        return token

    def test_yubikey_filters_each_prefix_candidate_before_consuming_otp(self):
        self._exclude("yubikey")
        self.setUp_user_realm2()
        params = {"type": "yubikey", "otpkey": "000102030405060708090a0b0c0d0e0f",
                  "otplen": 44, "yubikey.prefix": "vvungrrdhvtk"}
        denied = self._token(self.user, **params)
        set_privacyidea_config("yubikey.apiid.filter", b64encode(b"filter-test").decode())
        self.addCleanup(delete_privacyidea_config, "yubikey.apiid.filter")
        data = {"id": "filter", "otp": "vvungrrdhvtkdvgtiblfkbgturecfllberrvkinnctnn",
                "nonce": "filter-test-nonce", "realm": self.realm2}
        self.assertIn(b"status=BAD_OTP", self._request("/ttype/YubiKey", **data).data)

        other = User(self.username, self.realm2)
        allowed = self._token(other, **params)
        self._lock_user_for(user=other)  # This protocol does not apply CA lock gates.
        self.assertIn(b"status=OK", self._request("/ttype/yubikey", **data).data)
        self.assertGreater(allowed.get_otp_count(), 0)
        self.assertEqual(0, denied.get_otp_count())
        self.assertEqual(0, denied.get_failcount())

    def test_tiqr_filters_only_live_answers_by_challenge_owner(self):
        self._exclude("tiqr")
        self.setUp_user_realm2()
        token = self._token(self.user, type="tiqr")
        token.get_init_detail()
        enroll = {"serial": token.get_serial(), "session": token.get_tokeninfo("session")}
        key = b"12345678901234567890"
        self.assertIn("identity", self._request("/ttype/tiqr", action="metadata", **enroll).json)
        self.assertEqual(b"OK", self._request("/ttype/tiqr", action="enrollment", secret=key.hex(), **enroll).data)

        _, _, tid, _ = token.create_challenge()
        challenge = get_challenges(serial=token.get_serial(), transaction_id=tid)[0]
        ocra = OCRA(token.get_tokeninfo("ocrasuite"), key=key)
        answer = {"operation": "login", "userId": f"{self.username}_{self.realm2}", "sessionKey": tid}
        self.assertEqual(b"INVALID_CHALLENGE", self._request(
            "/ttype/tiqr", response=ocra.get_response(challenge.challenge), **answer).data)

        other = self._token(User(self.username, self.realm2), type="tiqr", otpkey=key.hex())
        other.create_challenge(transactionid=tid)
        allowed = get_challenges(serial=other.get_serial(), transaction_id=tid)[0]
        self.assertEqual(b"OK", self._request(
            "/ttype/tiqr", response=ocra.get_response(allowed.challenge), **answer).data)
        self.assertFalse(challenge.otp_valid)
        self.assertTrue(allowed.otp_valid)
        self.assertEqual(0, token.get_failcount())


class TtypePushAPITestCase(MyApiTestCase):
    """
    test /ttype/push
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

    def _resend_and_check_unspecific_error(self, status_code: int):
        set_policy(name="hide_ttype_error_details", scope=SCOPE.TOKEN,
                   action=f"{PolicyAction.HIDE_SPECIFIC_ERROR_MESSAGE_FOR_TTYPE}=true")
        try:
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == status_code, res)
            data = res.json
            self.assertEqual(data["result"]["error"]["message"], "Failed special token function")
        finally:
            delete_policy("hide_ttype_error_details")

    def _create_push_token(self):
        tparams = {'type': 'push', 'genkey': 1}
        tparams.update(FB_CONFIG_VALS)
        tok = init_token(param=tparams)
        tok.write_tokeninfo(PushAction.FIREBASE_CONFIG, self.firebase_config_name)
        tok.write_tokeninfo(PUBLIC_KEY_SMARTPHONE, self.smartphone_public_key_pem_urlsafe)
        tok.write_tokeninfo('firebase_token', 'firebaseT')
        tok.write_tokeninfo(PUBLIC_KEY_SERVER, self.server_public_key_pem)
        tok.write_tokeninfo(PRIVATE_KEY_SERVER, self.server_private_key_pem, 'password')
        tok.remove_tokeninfo("enrollment_credential")
        tok.token.rollout_state = "enrolled"
        tok.token.active = True
        return tok

    def test_00_create_realms(self):
        self.setUp_user_realms()

    def test_01_api_enroll_push(self):
        self.authenticate()

        # Failed enrollment due to missing policy
        with self.app.test_request_context('/token/init',
                                           method='POST',
                                           data={"type": "push",
                                                 "genkey": 1},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertNotEqual(res.status_code, 200)
            error = res.json.get("result").get("error")
            self.assertEqual(error.get("message"),
                             "Missing enrollment policy for push token: push_firebase_configuration")
            self.assertEqual(error.get("code"), 303)

        r = set_smsgateway(self.firebase_config_name,
                           'privacyidea.lib.smsprovider.FirebaseProvider.FirebaseProvider',
                           "myFB", FB_CONFIG_VALS)
        self.assertTrue(r > 0)
        set_policy("push1", scope=SCOPE.ENROLL,
                   action=f"{PushAction.FIREBASE_CONFIG!s}={self.firebase_config_name!s},"
                          f"{PushAction.REGISTRATION_URL!s}={REGISTRATION_URL!s},{PushAction.TTL!s}={TTL!s}")

        # 1st step
        with self.app.test_request_context('/token/init',
                                           method='POST',
                                           data={"type": "push",
                                                 "genkey": 1},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertEqual(res.status_code, 200)
            detail = res.json.get("detail")
            serial = detail.get("serial")
            self.assertEqual(detail.get("rollout_state"), "clientwait")
            self.assertTrue("pushurl" in detail)
            # check that the new URL contains the serial number
            self.assertTrue("&serial=PIPU" in detail.get("pushurl").get("value"))
            self.assertFalse("otpkey" in detail)
            enrollment_credential = detail.get("enrollment_credential")

        # 2nd step. Failing with wrong serial number
        with self.app.test_request_context('/ttype/push',
                                           method='POST',
                                           data={"serial": "wrongserial",
                                                 "pubkey": self.smartphone_public_key_pem_urlsafe,
                                                 "fbtoken": "firebaseT"}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 404, res)
            status = res.json.get("result").get("status")
            self.assertFalse(status)
            error = res.json.get("result").get("error")
            self.assertEqual(error.get("message"),
                             "No token with this serial number in the rollout state 'clientwait'.")

            self._resend_and_check_unspecific_error(404)

        # 2nd step. Fails with missing enrollment credential
        with self.app.test_request_context('/ttype/push',
                                           method='POST',
                                           data={"serial": serial,
                                                 "pubkey": self.smartphone_public_key_pem_urlsafe,
                                                 "fbtoken": "firebaseT",
                                                 "enrollment_credential": "WRonG"}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 400, res)
            status = res.json.get("result").get("status")
            self.assertFalse(status)
            error = res.json.get("result").get("error")
            self.assertEqual(error.get("message"),
                             "ERR905: Invalid enrollment credential. You are not authorized to finalize this token.")

            self._resend_and_check_unspecific_error(400)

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
            self.assertEqual(detail.get("rollout_state"), "enrolled")
            # Now the smartphone gets a public key from the server
            augmented_pubkey = "-----BEGIN RSA PUBLIC KEY-----\n{}\n-----END RSA PUBLIC KEY-----\n".format(
                detail.get("public_key"))
            parsed_server_pubkey = serialization.load_pem_public_key(
                to_bytes(augmented_pubkey),
                default_backend())
            self.assertIsInstance(parsed_server_pubkey, rsa.RSAPublicKey)
            pubkey = detail.get("public_key")

            # Now check, what is in the token in the database
            toks = get_tokens(serial=serial)
            self.assertEqual(len(toks), 1)
            token_obj = toks[0]
            self.assertEqual(token_obj.token.rollout_state, "enrolled")
            self.assertTrue(token_obj.token.active)
            tokeninfo = token_obj.get_tokeninfo()
            self.assertEqual(tokeninfo.get("public_key_smartphone"), self.smartphone_public_key_pem_urlsafe)
            self.assertEqual(tokeninfo.get("firebase_token"), "firebaseT")
            self.assertEqual(tokeninfo.get("public_key_server").strip().strip("-BEGIN END RSA PUBLIC KEY-").strip(),
                             pubkey)
            # The token should also contain the firebase config
            self.assertEqual(tokeninfo.get(PushAction.FIREBASE_CONFIG), self.firebase_config_name)
            # remove the token
            remove_token(serial)

    def test_02_api_push_poll(self):
        r = set_smsgateway(self.firebase_config_name,
                           'privacyidea.lib.smsprovider.FirebaseProvider.FirebaseProvider',
                           "myFB", FB_CONFIG_VALS)
        self.assertGreater(r, 0)

        # create a new push token
        tokenobj = self._create_push_token()
        serial = tokenobj.get_serial()

        # set PIN
        tokenobj.set_pin("pushpin")
        tokenobj.add_user(User("cornelius", self.realm1))

        # We mock the ServiceAccountCredentials, since we can not directly contact the Google API
        with mock.patch('privacyidea.lib.smsprovider.FirebaseProvider.service_account.Credentials'
                        '.from_service_account_file') as mySA:
            # alternative: side_effect instead of return_value
            mySA.return_value = _create_credential_mock()

            # add responses, to simulate the communication to firebase
            responses.add(responses.POST, 'https://fcm.googleapis.com/v1/projects/test-123456/messages:send',
                          body="""{}""",
                          content_type="application/json")

            # Send the first authentication request to trigger the challenge.
            # No push notification is submitted to firebase, but a challenge is created anyway
            with mock.patch("logging.Logger.warning") as mock_log:
                with self.app.test_request_context('/validate/check',
                                                   method='POST',
                                                   data={"user": "cornelius",
                                                         "realm": self.realm1,
                                                         "pass": "pushpin"}):
                    res = self.app.full_dispatch_request()
                    self.assertTrue(res.status_code == 200, res)
                    result = res.json.get("result")
                    self.assertTrue(result.get("status"))
                    self.assertFalse(result.get("value"))
                    self.assertEqual("CHALLENGE", result.get("authentication"))
                    # Check that the warning was written to the log file.
                    mock_log.assert_called_with(f"Failed to submit message to push gateway for token {serial!s}."
                                                )

        # first create a signature
        ts = datetime.utcnow().isoformat()
        sign_string = f"{serial}|{ts}"
        sig = self.smartphone_private_key.sign(sign_string.encode('utf8'),
                                               padding.PKCS1v15(),
                                               hashes.SHA256())
        # now check that we receive the challenge when polling
        with self.app.test_request_context('/ttype/push',
                                           method='GET',
                                           query_string={"serial": serial,
                                                         "timestamp": ts,
                                                         "signature": b32encode(sig)}):
            res = self.app.full_dispatch_request()

            # check that the serial was set in flask g (via before_request in ttype.py)
            self.assertTrue(self.app_context.g.serial, serial)
            self.assertTrue(res.status_code == 200, res)
            self.assertTrue(res.json['result']['status'])
            chall = res.json['result']['value'][0]
            self.assertTrue(chall)

            challenge = chall["nonce"]
            # This is what the smartphone answers.
            # create the signature:
            sign_data = f"{challenge!s}|{serial!s}"
            signature = b32encode_and_unicode(
                self.smartphone_private_key.sign(sign_data.encode("utf-8"),
                                                 padding.PKCS1v15(),
                                                 hashes.SHA256()))

            # Answer the challenge
            with self.app.test_request_context('/ttype/push',
                                               method='POST',
                                               data={"serial": serial,
                                                     "nonce": challenge,
                                                     "signature": signature}):
                res = self.app.full_dispatch_request()
                self.assertTrue(res.status_code == 200, res)
                self.assertTrue(res.json['result']['status'])
                self.assertTrue(res.json['result']['value'])

    def test_03_api_enroll_push_poll_only(self):
        """Enroll a poll-only push token"""
        self.authenticate()
        # Set policy for poll only
        set_policy("push1", scope=SCOPE.ENROLL,
                   action=f"{PushAction.FIREBASE_CONFIG!s}={POLL_ONLY!s},{PushAction.REGISTRATION_URL!s}="
                          f"{REGISTRATION_URL!s},{PushAction.TTL!s}={TTL!s}")

        # 1st step
        with self.app.test_request_context('/token/init',
                                           method='POST',
                                           data={"type": "push",
                                                 "genkey": 1},
                                           headers={'Authorization': self.at}):
            res = self.app.full_dispatch_request()
            self.assertEqual(res.status_code, 200)
            detail = res.json.get("detail")
            serial = detail.get("serial")
            self.assertEqual(detail.get("rollout_state"), "clientwait")
            self.assertIn("pushurl", detail)
            # check that the new URL contains the serial number
            self.assertIn("&serial=PIPU", detail.get("pushurl").get("value"))
            # The firebase settings are NOT contained in the QR Code, since we do poll_only
            # poll_only
            self.assertNotIn("appid=", detail.get("pushurl").get("value"))
            self.assertNotIn("appidios=", detail.get("pushurl").get("value"))
            self.assertNotIn("apikeyios=", detail.get("pushurl").get("value"))
            self.assertNotIn("otpkey", detail)
            enrollment_credential = detail.get("enrollment_credential")

        # 2nd step: as performed by the smartphone. Also in POLL_ONLY the smartphone needs to send
        #           an empty "fbtoken"
        with self.app.test_request_context('/ttype/push',
                                           method='POST',
                                           data={"enrollment_credential": enrollment_credential,
                                                 "serial": serial,
                                                 "pubkey": self.smartphone_public_key_pem_urlsafe,
                                                 "fbtoken": ""}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            detail = res.json.get("detail")
            # still the same serial number
            self.assertEqual(serial, detail.get("serial"))
            self.assertEqual(detail.get("rollout_state"), "enrolled")
            # Now the smartphone gets a public key from the server
            augmented_pubkey = "-----BEGIN RSA PUBLIC KEY-----\n{}\n-----END RSA PUBLIC KEY-----\n".format(
                detail.get("public_key"))
            parsed_server_pubkey = serialization.load_pem_public_key(
                to_bytes(augmented_pubkey),
                default_backend())
            self.assertIsInstance(parsed_server_pubkey, rsa.RSAPublicKey)
            pubkey = detail.get("public_key")

            # Now check, what is in the token in the database
            toks = get_tokens(serial=serial)
            self.assertEqual(len(toks), 1)
            token_obj = toks[0]
            self.assertEqual(token_obj.token.rollout_state, "enrolled")
            self.assertTrue(token_obj.token.active)
            tokeninfo = token_obj.get_tokeninfo()
            self.assertEqual(tokeninfo.get("public_key_smartphone"), self.smartphone_public_key_pem_urlsafe)
            self.assert_empty_string(tokeninfo.get("firebase_token"))
            self.assertEqual(tokeninfo.get("public_key_server").strip().strip("-BEGIN END RSA PUBLIC KEY-").strip(),
                             pubkey)
            # The token should also contain the firebase config
            self.assertEqual(tokeninfo.get(PushAction.FIREBASE_CONFIG), POLL_ONLY)

        # remove the token
        remove_token(serial)
        # remove the policy
        delete_policy("push1")

    def test_05_ttype_post_records_clientapplication(self):
        from privacyidea.lib.clientapplication import get_clientapplication
        from privacyidea.models import ClientApplication
        ClientApplication.query.delete()

        # A POST to /ttype/push records the client application (its user-agent),
        # so e.g. the privacyIDEA Authenticator App shows up in the clienttype
        # overview. The recording happens in before_request, regardless of the
        # request outcome.
        with self.app.test_request_context('/ttype/push',
                                           method='POST',
                                           data={"serial": "PIPU-unknown"},
                                           headers={"User-Agent": "privacyIDEA-App/1.2.3"}):
            self.app.full_dispatch_request()
        self.assertIn("privacyIDEA-App/1.2.3", get_clientapplication())

        # A GET (polling) must NOT record anything, so the frequent polls do
        # not cause a DB write on every request.
        ClientApplication.query.delete()
        with self.app.test_request_context('/ttype/push',
                                           method='GET',
                                           query_string={"serial": "PIPU-unknown",
                                                         "timestamp": "2026-01-01T00:00:00",
                                                         "signature": "AA"},
                                           headers={"User-Agent": "privacyIDEA-App/1.2.3"}):
            self.app.full_dispatch_request()
        self.assertEqual(0, len(get_clientapplication()))

    def test_poll_policy_condition_on_request_header(self):
        set_policy("deny_polling_header", scope=SCOPE.AUTH, action=f"{PushAction.ALLOW_POLLING}=deny",
                   conditions=[(ConditionSection.HTTP_REQUEST_HEADER, "User-Agent", PrimaryComparators.STRING_CONTAINS,
                                "blocked-app", True, ConditionHandleMissingData.RAISE_ERROR.value)])
        self.addCleanup(delete_policy, "deny_polling_header")
        query = {"serial": "PIPU-unknown", "timestamp": datetime.now(UTC).isoformat(), "signature": "AA"}
        with self.app.test_request_context('/ttype/push', method='GET', query_string=query,
                                           headers={"User-Agent": "blocked-app/1.0"}):
            res = self.app.full_dispatch_request()
        self.assertEqual(403, res.status_code, res.json)
        self.assertEqual("Polling not allowed!", res.json["result"]["error"]["message"])

        with self.app.test_request_context('/ttype/push', method='GET', query_string=query,
                                           headers={"User-Agent": "privacyIDEA-App/1.2.3"}):
            res = self.app.full_dispatch_request()
        self.assertEqual("ERR10: Could not verify signature!", res.json["result"]["error"]["message"], res.json)

    def test_poll_policy_condition_on_http_environment(self):
        set_policy("deny_polling_environment", scope=SCOPE.AUTH, action=f"{PushAction.ALLOW_POLLING}=deny",
                   conditions=[(ConditionSection.HTTP_ENVIRONMENT, "REMOTE_ADDR", PrimaryComparators.EQUALS,
                                "10.0.0.1", True, ConditionHandleMissingData.RAISE_ERROR.value)])
        self.addCleanup(delete_policy, "deny_polling_environment")
        query = {"serial": "PIPU-unknown", "timestamp": datetime.now(UTC).isoformat(), "signature": "AA"}
        with self.app.test_request_context('/ttype/push', method='GET', query_string=query,
                                           environ_overrides={"REMOTE_ADDR": "10.0.0.1"}):
            res = self.app.full_dispatch_request()
        self.assertEqual(403, res.status_code, res.json)
        self.assertEqual("Polling not allowed!", res.json["result"]["error"]["message"])

        with self.app.test_request_context('/ttype/push', method='GET', query_string=query,
                                           environ_overrides={"REMOTE_ADDR": "10.0.0.2"}):
            res = self.app.full_dispatch_request()
        self.assertEqual("ERR10: Could not verify signature!", res.json["result"]["error"]["message"], res.json)

    def test_poll_challenge_without_stored_notification(self):
        self.setUp_user_realms()
        set_policy("push_poll_enroll", scope=SCOPE.ENROLL, action=f"{PushAction.REGISTRATION_URL}={REGISTRATION_URL}")
        self.addCleanup(delete_policy, "push_poll_enroll")
        set_policy("push_poll_text", scope=SCOPE.AUTH,
                   action=f"{PushAction.MOBILE_TEXT}=login from {{client_ip}} via {{ua_browser}} at {{action}}")
        self.addCleanup(delete_policy, "push_poll_text")
        token = self._create_push_token()
        serial = token.get_serial()
        self.addCleanup(remove_token, serial)
        token.write_tokeninfo(PushAction.FIREBASE_CONFIG, POLL_ONLY)
        token.add_user(User("cornelius", self.realm1))
        # A challenge created before the notification was stored with it
        create_challenge(serial, challenge=b32encode_and_unicode(geturandom()))
        self.assertEqual({}, get_challenges(serial=serial)[0].get_data())

        timestamp = datetime.now(UTC).isoformat()
        signature = self.smartphone_private_key.sign(f"{serial}|{timestamp}".encode(), padding.PKCS1v15(),
                                                     hashes.SHA256())
        with self.app.test_request_context('/ttype/push', method='GET',
                                           query_string={"serial": serial, "timestamp": timestamp,
                                                         "signature": b32encode(signature)},
                                           headers={"User-Agent": "privacyIDEA-App/1.2.3"}):
            res = self.app.full_dispatch_request()
        self.assertEqual(200, res.status_code, res.json)
        self.assertEqual("login from  via  at ", res.json["result"]["value"][0]["question"])

    def test_04_api_poll_declined_chal(self):
        self.setUp_user_realms()
        # create FireBase Service and policies
        set_smsgateway(self.firebase_config_name,
                       'privacyidea.lib.smsprovider.FirebaseProvider.FirebaseProvider',
                       "myFB", FB_CONFIG_VALS)
        set_policy("push_config", scope=SCOPE.ENROLL,
                   action=f"{PushAction.FIREBASE_CONFIG}={self.firebase_config_name}")
        set_policy("PUSH_ACTION.REGISTRATION_URL", scope=SCOPE.ENROLL,
                   action=f"{PushAction.REGISTRATION_URL}={REGISTRATION_URL}")
        # create push token
        tokenobj = self._create_push_token()
        serial = tokenobj.get_serial()

        # set PIN
        tokenobj.set_pin("pushpin")
        tokenobj.add_user(User("cornelius", self.realm1))

        # We mock the ServiceAccountCredentials, since we can not directly contact the Google API
        with mock.patch('privacyidea.lib.smsprovider.FirebaseProvider.service_account.Credentials'
                        '.from_service_account_file') as mySA:
            # alternative: side_effect instead of return_value
            mySA.from_json_keyfile_name.return_value = _create_credential_mock()

            # add responses, to simulate the communication to firebase
            responses.add_callback(responses.POST, 'https://fcm.googleapis.com/v1/projects/test-123456/messages:send',
                                   callback=_check_firebase_params,
                                   content_type="application/json")

            # Send the first authentication request to trigger the challenge
            with self.app.test_request_context('/validate/check',
                                               method='POST',
                                               data={"user": "cornelius",
                                                     "realm": self.realm1,
                                                     "pass": "pushpin"}):
                res = self.app.full_dispatch_request()
                self.assertTrue(res.status_code == 200, res)
                jsonresp = res.json
                self.assertFalse(jsonresp.get("result").get("value"))
                self.assertTrue(jsonresp.get("result").get("status"))
                self.assertEqual(jsonresp.get("detail").get("serial"), tokenobj.token.serial)
                self.assertTrue("transaction_id" in jsonresp.get("detail"))
                transaction_id = jsonresp.get("detail").get("transaction_id")

            # Our ServiceAccountCredentials mock has not been called because we use a cached token
            self.assertEqual(len(mySA.from_json_keyfile_name.mock_calls), 0)
            self.assertIn(FIREBASE_FILE, get_app_local_store()["firebase_token"])

        # Check if the challenge is sent to the smartphone
        # So when we check later, if the challenge is still sent, we can be sure, that the
        # challenge was not answered.
        # First we check with a naive timestamp in UTC
        timestamp = datetime.now(tz=UTC).replace(tzinfo=None).isoformat()
        sign_string = f"{tokenobj.token.serial}|{timestamp}"
        sig = self.smartphone_private_key.sign(sign_string.encode('utf8'),
                                               padding.PKCS1v15(),
                                               hashes.SHA256())
        with self.app.test_request_context('/ttype/push',
                                           method='GET',
                                           query_string={"serial": tokenobj.token.serial,
                                                         "timestamp": timestamp,
                                                         "signature": b32encode(sig)}):
            res = self.app.full_dispatch_request()
            self.assertEqual(res.status_code, 200, res)
            result = res.json.get("result")
            self.assertTrue(result.get("status"), result)
            value = result.get("value")
            self.assertEqual(len(value), 1, value)
            self.assertEqual("Do you want to confirm the login?", value[0].get("question"))

        # Check the challenge again, this time with a timezone-aware timestamp (still UTC)
        timestamp = datetime.now(tz=UTC).isoformat()
        sign_string = f"{tokenobj.token.serial}|{timestamp}"
        sig = self.smartphone_private_key.sign(sign_string.encode('utf8'),
                                               padding.PKCS1v15(),
                                               hashes.SHA256())
        with self.app.test_request_context('/ttype/push',
                                           method='GET',
                                           query_string={"serial": tokenobj.token.serial,
                                                         "timestamp": timestamp,
                                                         "signature": b32encode(sig)}):
            res = self.app.full_dispatch_request()
            self.assertEqual(res.status_code, 200, res)
            result = res.json.get("result")
            self.assertTrue(result.get("status"), result)
            value = result.get("value")
            self.assertEqual(len(value), 1, value)
            self.assertEqual("Do you want to confirm the login?", value[0].get("question"))

        # Check the challenge again, this time with a timestamp in a different timezone
        timestamp = datetime.now(tz=ZoneInfo("America/Los_Angeles")).isoformat()
        sign_string = f"{tokenobj.token.serial}|{timestamp}"
        sig = self.smartphone_private_key.sign(sign_string.encode('utf8'),
                                               padding.PKCS1v15(),
                                               hashes.SHA256())
        with self.app.test_request_context('/ttype/push',
                                           method='GET',
                                           query_string={"serial": tokenobj.token.serial,
                                                         "timestamp": timestamp,
                                                         "signature": b32encode(sig)}):
            res = self.app.full_dispatch_request()
            self.assertEqual(res.status_code, 200, res)
            result = res.json.get("result")
            self.assertTrue(result.get("status"), result)
            value = result.get("value")
            self.assertEqual(len(value), 1, value)
            self.assertEqual("Do you want to confirm the login?", value[0].get("question"))

        # Decline the challenge
        challengeobject_list = get_challenges(serial=tokenobj.token.serial,
                                              transaction_id=transaction_id)
        challenge = challengeobject_list[0]
        challenge.set_session(ChallengeSession.DECLINED)
        challenge.save()

        # If the challenge is successfully declined, the /ttype/push endpoint
        # will not send the challenge again.
        timestamp = datetime.utcnow().isoformat()
        sign_string = f"{tokenobj.token.serial}|{timestamp}"
        sig = self.smartphone_private_key.sign(sign_string.encode('utf8'),
                                               padding.PKCS1v15(),
                                               hashes.SHA256())
        with self.app.test_request_context('/ttype/push',
                                           method='GET',
                                           query_string={"serial": tokenobj.token.serial,
                                                         "timestamp": timestamp,
                                                         "signature": b32encode(sig)}):
            res = self.app.full_dispatch_request()
            self.assertEqual(res.status_code, 200, res)
            result = res.json.get("result")
            value = result.get("value")
            self.assertEqual(len(value), 0, value)
        remove_token(serial=serial)
