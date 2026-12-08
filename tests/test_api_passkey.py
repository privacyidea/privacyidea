# (c) NetKnights GmbH 2024,  https://netknights.it
#
# This code is free software; you can redistribute it and/or
# modify it under the terms of the GNU AFFERO GENERAL PUBLIC LICENSE
# as published by the Free Software Foundation; either
# version 3 of the License, or any later version.
#
# This code is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the
# GNU AFFERO GENERAL PUBLIC LICENSE for more details.
#
# You should have received a copy of the GNU Affero General Public
# License along with this program.  If not, see <http://www.gnu.org/licenses/>.
#
# SPDX-FileCopyrightText: 2024 Nils Behlen <nils.behlen@netknights.it>
# SPDX-License-Identifier: AGPL-3.0-or-later
#
import itertools
from datetime import datetime, timedelta, timezone

import jwt
from dateutil.tz import tzlocal
from unittest.mock import patch

from flask import Response
from webauthn.helpers.structs import AttestationConveyancePreference

from privacyidea.api.lib.utils import GENERIC_AUTH_FAILURE
from privacyidea.config import TestingConfig
from privacyidea.lib.auth import ROLE
from privacyidea.lib.cache import flush_user_cache
from privacyidea.lib.conditional_access.authentication_event_types import AuthEventReason, AuthEventType
from privacyidea.lib.conditional_access.authentication_log import get_authentication_logs
from privacyidea.lib.crypto import CENSORED
from privacyidea.lib.error import ResourceNotFoundError, ResolverError
from privacyidea.lib.resolvers.PasswdIdResolver import IdResolver as PasswdIdResolver
from privacyidea.lib.fido2.policy_action import FIDO2PolicyAction, PasskeyAction
from privacyidea.lib.fido2.token_info import FIDO2TokenInfo
from privacyidea.lib.framework import get_app_config_value
from privacyidea.lib.policies.actions import PolicyAction
from privacyidea.lib.policies.helper import AuthTimeLimitResult
from privacyidea.lib.policy import set_policy, SCOPE, delete_policy, LOGINMODE
from privacyidea.lib.realm import set_realm, delete_realm, get_realms
from privacyidea.lib.resolver import save_resolver, delete_resolver, get_resolver_list
from privacyidea.lib.token import (remove_token, init_token, get_tokens, get_one_token, enable_token,
                                   assign_token, unassign_token)
from privacyidea.lib.challenge import get_challenges
from privacyidea.lib.config import delete_privacyidea_config, set_privacyidea_config
from privacyidea.lib.tokenclass import (DATE_FORMAT, FAILCOUNTER_CLEAR_TIMEOUT,
                                        FAILCOUNTER_EXCEEDED)
from privacyidea.lib.tokenrolloutstate import RolloutState
from privacyidea.lib.tokens.passkeytoken import PasskeyTokenClass
from privacyidea.lib.tokens.webauthn import CoseAlgorithm
from privacyidea.lib.user import User
from privacyidea.lib.utils import AUTH_RESPONSE
from privacyidea.models import db, TokenOwner
from privacyidea.lib.conditional_access.engine import is_user_locked
from privacyidea.lib.conditional_access.policy import create_conditional_access_policy
from privacyidea.lib.conditional_access.policy_template import list_conditional_access_policy_templates
from privacyidea.models import AuthenticationLog, ConditionalAccessPolicy
from privacyidea.models.conditional_access_policy import (ConditionalAccessPolicyCounterType,
                                                          ConditionalAccessPolicyStage,
                                                          ConditionalAccessStageAction, UserLockState)
from privacyidea.models.utils import utc_now
from tests.authlog_utils import assert_authentication_log, assert_authentication_log_entry, clear_authentication_log
from tests.base import MyApiTestCase, OverrideConfigTestCase
from tests.conditional_access_base import ConditionalAccessFixtureMixin
from tests.passkey_base import PasskeyTestBase


class PasskeyAPITestBase(ConditionalAccessFixtureMixin, MyApiTestCase, PasskeyTestBase):

    def setUp(self):
        # Clear session before each test to avoid side effects
        db.session.expunge_all()
        PasskeyTestBase.setUp(self)
        self.setUp_user_realms()
        self.user = User(login="hans", realm=self.realm1,
                         resolver=self.resolvername1)

        self.set_policy_with_cleanup("passkey_rp_id", scope=SCOPE.ENROLL,
                                     action=f"{FIDO2PolicyAction.RELYING_PARTY_ID}={self.rp_id}")
        self.set_policy_with_cleanup("passkey_rp_name", scope=SCOPE.ENROLL,
                                     action=f"{FIDO2PolicyAction.RELYING_PARTY_NAME}={self.rp_id}")
        self.pk_headers = {'ORIGIN': self.expected_origin, 'Authorization': self.at}
        # Delete all token
        tokens = get_tokens(user=self.user)
        for t in tokens:
            remove_token(t.get_serial())

    def tearDown(self):
        clear_authentication_log()
        super().tearDown()

    def safe_delete_policy(self, name):
        try:
            delete_policy(name)
        except ResourceNotFoundError:
            pass

    def set_policy_with_cleanup(self, name, **kwargs):
        set_policy(name, **kwargs)
        self.addCleanup(self.safe_delete_policy, name)

    def _token_init_step_one(self, exclude_credentials_size: int = 0, multi_device: bool = False,
                             user_verification: str = "preferred") -> dict:
        registration_challenge = (self.registration_challenge_multi_device if multi_device
                                  else self.registration_challenge)
        with patch('privacyidea.lib.fido2.challenge.get_fido2_nonce') as get_nonce:
            get_nonce.return_value = registration_challenge

            with self.app.test_request_context('/token/init',
                                               method='POST',
                                               data={"type": "passkey", "user": self.user.login,
                                                     "realm": self.user.realm},
                                               headers=self.pk_headers):
                res = self.app.full_dispatch_request()
                self.assertEqual(200, res.status_code)
                self.assertIn("detail", res.json)
                detail = res.json["detail"]
                self.assertIn("passkey_registration", detail)
                self.validate_default_passkey_registration(detail["passkey_registration"], registration_challenge,
                                                           user_verification)
                self.assertIn("rollout_state", detail)
                self.assertEqual("clientwait", detail["rollout_state"])
                passkey_registration = detail["passkey_registration"]
                # PubKeyCredParams: Via the API, all three key algorithms (from webauthn) are valid by default
                self.assertEqual(len(passkey_registration["pubKeyCredParams"]), 3)
                for param in passkey_registration["pubKeyCredParams"]:
                    self.assertIn(param["type"], ["public-key"])
                    self.assertIn(param["alg"], [-7, -37, -257])

                # ExcludeCredentials should be either empty because no other passkey token is registered for the user
                # or if there are multiple passkeys enrolled for the user for testing purposes, it should have the
                # specified size
                if exclude_credentials_size == 0:
                    self.assertEqual(0, len(passkey_registration["excludeCredentials"]),
                                     "excludeCredentials should be empty")
                else:
                    self.assertEqual(exclude_credentials_size, len(passkey_registration["excludeCredentials"]),
                                     "excludeCredentials should have the specified size")

                return res.json

    def _token_init_step_two(self, transaction_id, serial, multi_device: bool = False):
        if multi_device:
            registration = {
                "attestationObject": self.registration_attestation_multi_device,
                "clientDataJSON": self.registration_client_data_multi_device,
                "credential_id": self.credential_id_multi_device,
                "rawId": self.credential_id_multi_device,
                "authenticatorAttachment": self.authenticator_attachment_multi_device,
            }
        else:
            registration = {
                "attestationObject": self.registration_attestation,
                "clientDataJSON": self.registration_client_data,
                "credential_id": self.credential_id,
                "rawId": self.credential_id,
                "authenticatorAttachment": self.authenticator_attachment,
            }
        data = {
            **registration,
            FIDO2PolicyAction.RELYING_PARTY_ID: self.rp_id,
            "transaction_id": transaction_id,
            "type": "passkey",
            "user": self.user.login,
            "realm": self.user.realm,
            "serial": serial
        }
        with self.app.test_request_context('/token/init', method='POST', data=data, headers=self.pk_headers):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code)
            self._assert_result_value_true(res.json)

    def _enroll_static_passkey(self, exclude_credentials_size: int = 0, multi_device: bool = False) -> str:
        """
        Returns the serial of the enrolled passkey token. With multi_device, the second fixture credential is
        registered, so that a user can have two passkeys at the same time.
        """
        data = self._token_init_step_one(exclude_credentials_size, multi_device)
        detail = data["detail"]
        serial = detail["serial"]
        transaction_id = detail["transaction_id"]
        self._token_init_step_two(transaction_id, serial, multi_device)
        return serial

    def _trigger_passkey_challenge(self, mock_nonce: str) -> dict:
        with patch('privacyidea.lib.fido2.challenge.get_fido2_nonce') as get_nonce:
            get_nonce.return_value = mock_nonce
            with self.app.test_request_context('/validate/initialize', method='POST', data={"type": "passkey"}):
                res = self.app.full_dispatch_request()
                self.assertEqual(200, res.status_code)
                self.assertIn("detail", res.json)
                detail = res.json["detail"]
                self.assertIn("transaction_id", detail)
                self.assertIn("passkey", detail)
                passkey = detail["passkey"]
                self.assertIn("challenge", passkey)
                self.assertEqual(mock_nonce, passkey["challenge"])
                self.assertIn("message", passkey)
                self.assertIn("transaction_id", passkey)
                self.assertIn("rpId", passkey)
                self.assertEqual(self.rp_id, passkey["rpId"])
            # /validate/initialize logs exactly the bootstrapped challenge (no user yet)
            auth_log_entries = assert_authentication_log([AuthEventType.CHALLENGE_TRIGGERED],
                                                         transaction_id=passkey["transaction_id"])
            assert_authentication_log_entry(auth_log_entries[AuthEventType.CHALLENGE_TRIGGERED],
                                            transaction_id=passkey["transaction_id"], endpoint='/validate/initialize')
            return passkey

    def _trigger_passkey_challenge_with_pin(self, mock_nonce: str) -> str:
        """
        Triggers a challenge bound to the passkey with the user and the empty PIN, returns the transaction_id
        """
        self.set_policy_with_cleanup("passkey_trigger_with_pin", scope=SCOPE.AUTH,
                                     action=f"{PasskeyAction.EnableTriggerByPIN}=true")
        with patch('privacyidea.lib.fido2.challenge.get_fido2_nonce') as get_nonce:
            get_nonce.return_value = mock_nonce
            with self.app.test_request_context('/validate/check', method='POST',
                                               data={"user": self.user.login, "pass": ""}):
                res = self.app.full_dispatch_request()
                self.assertEqual(200, res.status_code, res.json)
                self.assertEqual("CHALLENGE", res.json["result"]["authentication"], res.json)
                return res.json["detail"]["transaction_id"]

    def _assert_result_value_true(self, response_json):
        self.assertIn("result", response_json)
        self.assertIn("status", response_json["result"])
        self.assertTrue(response_json["result"]["status"])
        self.assertIn("value", response_json["result"])
        self.assertTrue(response_json["result"]["value"])

    def _verify_auth_fail_with_error(self, res, error_code: int):
        self.assertEqual(401, res.status_code)
        self.assertIn("result", res.json)
        self.assertIn("status", res.json["result"])
        self.assertFalse(res.json["result"]["status"])
        self.assertIn("error", res.json["result"])
        error = res.json["result"]["error"]
        self.assertIn("message", error)
        self.assertTrue(error["message"])
        self.assertIn("code", error)
        self.assertEqual(error_code, error["code"])


class PasskeyAPITest(PasskeyAPITestBase):
    """
    Passkey uses challenges that are not bound to a user.
    A successful authentication with a passkey should return the username.
    Passkeys can be used with cross-device sign-in, similar to how push token work
    """

    def test_01_token_init_with_policies(self):
        # Test if setting the policies alters the registration data correctly
        # Create a passkey token so excludeCredentials is not empty
        serial = self._enroll_static_passkey()

        self.set_policy_with_cleanup("key_algorithm", scope=SCOPE.ENROLL,
                                     action=f"{FIDO2PolicyAction.PUBLIC_KEY_CREDENTIAL_ALGORITHMS}=ecdsa")
        self.set_policy_with_cleanup("attestation", scope=SCOPE.ENROLL,
                                     action=f"{PasskeyAction.AttestationConveyancePreference}="
                                            f"{AttestationConveyancePreference.ENTERPRISE.value}")
        self.set_policy_with_cleanup("user_verification", scope=SCOPE.ENROLL,
                                     action=f"{FIDO2PolicyAction.USER_VERIFICATION_REQUIREMENT}=required")

        with patch('privacyidea.lib.fido2.challenge.get_fido2_nonce') as get_nonce:
            get_nonce.return_value = self.registration_challenge

            with self.app.test_request_context('/token/init',
                                               method='POST',
                                               data={"type": "passkey", "user": self.user.login,
                                                     "realm": self.user.realm},
                                               headers=self.pk_headers):
                res = self.app.full_dispatch_request()
                self.assertEqual(200, res.status_code)
                data = res.json
                self.assertIn("detail", data)
                self.assertIn("serial", data["detail"])
                serial_2 = data["detail"]["serial"]
                self.assertIn("passkey_registration", data["detail"])
                passkey_registration = data["detail"]["passkey_registration"]
                # PubKeyCredParams: Only ecdsa should be allowed
                self.assertEqual(len(passkey_registration["pubKeyCredParams"]), 1)
                self.assertEqual(passkey_registration["pubKeyCredParams"][0]["alg"], CoseAlgorithm.ES256)
                # Attestation should be enterprise
                self.assertEqual(passkey_registration["attestation"], AttestationConveyancePreference.ENTERPRISE)
                # ExcludeCredentials should contain the credential id of the registered token
                self.assertEqual(len(passkey_registration["excludeCredentials"]), 1)
                self.assertEqual(passkey_registration["excludeCredentials"][0]["id"], self.credential_id)

        remove_token(serial)
        remove_token(serial_2)

    def test_01b_token_init_user_name_policy(self):
        # Without the policy, the user name and display name default to the login name
        with patch('privacyidea.lib.fido2.challenge.get_fido2_nonce') as get_nonce:
            get_nonce.return_value = self.registration_challenge
            with self.app.test_request_context('/token/init', method='POST',
                                               data={"type": "passkey", "user": self.user.login,
                                                     "realm": self.user.realm},
                                               headers=self.pk_headers):
                res = self.app.full_dispatch_request()
                self.assertEqual(200, res.status_code)
                serial = res.json["detail"]["serial"]
                passkey_registration = res.json["detail"]["passkey_registration"]
                self.assertEqual(self.user.login, passkey_registration["user"]["name"])
                self.assertEqual(self.user.login, passkey_registration["user"]["displayName"])
        remove_token(serial)

        # With the policy, the tags {user} and {realm} are replaced in both the user name and display name
        self.set_policy_with_cleanup("passkey_user_name", scope=SCOPE.ENROLL,
                                     action=f"{PasskeyAction.UserLabel}={{user}}@{{realm}}")
        with patch('privacyidea.lib.fido2.challenge.get_fido2_nonce') as get_nonce:
            get_nonce.return_value = self.registration_challenge
            with self.app.test_request_context('/token/init', method='POST',
                                               data={"type": "passkey", "user": self.user.login,
                                                     "realm": self.user.realm},
                                               headers=self.pk_headers):
                res = self.app.full_dispatch_request()
                self.assertEqual(200, res.status_code)
                serial = res.json["detail"]["serial"]
                passkey_registration = res.json["detail"]["passkey_registration"]
                self.assertEqual(f"{self.user.login}@{self.user.realm}",
                                 passkey_registration["user"]["name"])
                self.assertEqual(f"{self.user.login}@{self.user.realm}",
                                 passkey_registration["user"]["displayName"])
        remove_token(serial)

    def test_02_authenticate_no_uv(self):
        serial = self._enroll_static_passkey()
        passkey_challenge = self._trigger_passkey_challenge(self.authentication_challenge_no_uv)
        self.assertIn("user_verification", passkey_challenge)
        # By default, user_verification is preferred
        self.assertEqual("preferred", passkey_challenge["user_verification"])

        transaction_id = passkey_challenge["transaction_id"]
        # Answer the challenge
        data = self.authentication_response_no_uv
        data["transaction_id"] = transaction_id
        with self.app.test_request_context('/validate/check', method='POST',
                                           data=data,
                                           headers={"Origin": self.expected_origin}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code)
            self._assert_result_value_true(res.json)
            self.assertNotIn("auth_items", res.json)
        auth_log_entries = assert_authentication_log([AuthEventType.CHALLENGE_TRIGGERED, AuthEventType.LOGIN_SUCCESS],
                                                     transaction_id=transaction_id)
        assert_authentication_log_entry(auth_log_entries[AuthEventType.CHALLENGE_TRIGGERED],
                                        transaction_id=transaction_id, endpoint='/validate/initialize')
        assert_authentication_log_entry(auth_log_entries[AuthEventType.LOGIN_SUCCESS], user=self.user, serials={serial},
                                        transaction_id=transaction_id, endpoint='/validate/check')
        remove_token(serial)

    def test_03_authenticate_wrong_uv(self):
        """
        Wrong UV meaning user verification is required but the authenticator data does not contain the UV flag
        """
        serial = self._enroll_static_passkey()
        self.set_policy_with_cleanup("user_verification", scope=SCOPE.AUTH,
                                     action=f"{FIDO2PolicyAction.USER_VERIFICATION_REQUIREMENT}=required")
        passkey_challenge = self._trigger_passkey_challenge(self.authentication_challenge_no_uv)
        self.assertIn("user_verification", passkey_challenge)
        self.assertEqual("required", passkey_challenge["user_verification"])
        transaction_id = passkey_challenge["transaction_id"]

        data = self.authentication_response_no_uv
        data["transaction_id"] = transaction_id
        with self.app.test_request_context('/validate/check', method='POST',
                                           data=data,
                                           headers={"Origin": self.expected_origin}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code)
            self.assertIn("result", res.json)
            self.assertIn("status", res.json["result"])
            self.assertTrue(res.json["result"]["status"])
            # Value is false and authentication is REJECT
            self.assertIn("value", res.json["result"])
            self.assertFalse(res.json["result"]["value"])
            self.assertIn("authentication", res.json["result"])
            self.assertEqual("REJECT", res.json["result"]["authentication"])
        auth_log_entries = assert_authentication_log(
            [AuthEventType.CHALLENGE_TRIGGERED, AuthEventType.CHALLENGE_ANSWERED_FAIL], transaction_id=transaction_id)
        assert_authentication_log_entry(auth_log_entries[AuthEventType.CHALLENGE_TRIGGERED],
                                        transaction_id=transaction_id, endpoint='/validate/initialize')
        assert_authentication_log_entry(auth_log_entries[AuthEventType.CHALLENGE_ANSWERED_FAIL], user=self.user,
                                        serials={serial}, transaction_id=transaction_id, endpoint='/validate/check',
                                        reason=AuthEventReason.USER_VERIFICATION_MISSING,
                                        reasons={serial: AuthEventReason.USER_VERIFICATION_MISSING})
        remove_token(serial)

    def test_04_authenticate_with_uv(self):
        serial = self._enroll_static_passkey()
        self.set_policy_with_cleanup("user_verification", scope=SCOPE.AUTH,
                                     action=f"{FIDO2PolicyAction.USER_VERIFICATION_REQUIREMENT}=required")
        passkey_challenge = self._trigger_passkey_challenge(self.authentication_challenge_uv)
        self.assertIn("user_verification", passkey_challenge)
        self.assertEqual("required", passkey_challenge["user_verification"])
        transaction_id = passkey_challenge["transaction_id"]

        data = self.authentication_response_uv
        data["transaction_id"] = transaction_id
        with self.app.test_request_context('/validate/check', method='POST',
                                           data=data,
                                           headers={"Origin": self.expected_origin}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code)
            self._assert_result_value_true(res.json)
            detail = res.json["detail"]
            self.assertNotIn(PolicyAction.ENROLL_VIA_MULTICHALLENGE, detail)
            self.assertNotIn(PolicyAction.ENROLL_VIA_MULTICHALLENGE_OPTIONAL, detail)
        auth_log_entries = assert_authentication_log([AuthEventType.CHALLENGE_TRIGGERED, AuthEventType.LOGIN_SUCCESS],
                                                     transaction_id=transaction_id)
        assert_authentication_log_entry(auth_log_entries[AuthEventType.CHALLENGE_TRIGGERED],
                                        transaction_id=transaction_id, endpoint='/validate/initialize')
        assert_authentication_log_entry(auth_log_entries[AuthEventType.LOGIN_SUCCESS], user=self.user, serials={serial},
                                        transaction_id=transaction_id, endpoint='/validate/check')

        remove_token(serial)

    def test_05_trigger_with_pin(self):
        """
        By default, passkeys are not triggered using the PIN, because the flow of authentication is very different
        from our other token types. However, it is possible to enable this behavior with the
        policy passkey_trigger_with_pin.
        """
        # Without the policy, the passkey should not be triggered with the PIN
        serial = self._enroll_static_passkey()
        with self.app.test_request_context('/validate/check', method='POST',
                                           data={"user": self.user.login, "pass": ""}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code)
            self.assertEqual("REJECT", res.json["result"]["authentication"])
            self.assertFalse(res.json["result"]["value"])

        # Set the policy to trigger the passkey with the PIN, UV=discouraged and a challenge text
        self.set_policy_with_cleanup("passkey_trigger_with_pin", scope=SCOPE.AUTH,
                                     action=f"{PasskeyAction.EnableTriggerByPIN}=true")
        self.set_policy_with_cleanup("user_verification", scope=SCOPE.AUTH,
                                     action=f"{FIDO2PolicyAction.USER_VERIFICATION_REQUIREMENT}=discouraged")
        self.set_policy_with_cleanup("challenge_text", scope=SCOPE.AUTH, action=f"passkey_challenge_text=test text")

        # Test with authz policy add_user_in_response
        self.set_policy_with_cleanup("user_in_response", scope=SCOPE.AUTHZ,
                                     action=f"{PolicyAction.ADDUSERINRESPONSE}, {PolicyAction.ADDRESOLVERINRESPONSE}")

        with patch('privacyidea.lib.fido2.challenge.get_fido2_nonce') as get_nonce:
            get_nonce.return_value = self.authentication_challenge_no_uv
            with self.app.test_request_context('/validate/check', method='POST',
                                               data={"user": self.user.login, "pass": ""}):
                res = self.app.full_dispatch_request()
                self.assertEqual(200, res.status_code)
                self.assertIn("detail", res.json)
                detail = res.json["detail"]
                self.assertIn("multi_challenge", detail)

                multi_challenge = detail["multi_challenge"]
                self.assertEqual(len(multi_challenge), 1)

                challenge = multi_challenge[0]
                self.assertIn("transaction_id", challenge)
                transaction_id = challenge["transaction_id"]
                self.assertTrue(transaction_id)

                self.assertIn("challenge", challenge)
                self.assertEqual(self.authentication_challenge_no_uv, challenge["challenge"])

                self.assertEqual("test text", detail["message"])
                self.assertEqual("test text", challenge["message"])

                self.assertIn("serial", challenge)
                self.assertEqual(serial, challenge["serial"])

                self.assertIn("type", challenge)
                self.assertEqual("passkey", challenge["type"])

                self.assertIn("userVerification", challenge)
                self.assertEqual("discouraged", challenge["userVerification"])

                self.assertIn("rpId", challenge)
                self.assertEqual(self.rp_id, challenge["rpId"])

                self.assertIn("message", challenge)
                self.assertTrue(challenge["message"])

                self.assertIn("client_mode", challenge)
                self.assertEqual("webauthn", challenge["client_mode"])
        auth_log_entries = assert_authentication_log([AuthEventType.CHALLENGE_TRIGGERED],
                                                     transaction_id=transaction_id)
        assert_authentication_log_entry(auth_log_entries[AuthEventType.CHALLENGE_TRIGGERED], user=self.user,
                                        serials={serial}, transaction_id=transaction_id, endpoint='/validate/check')

        # Answer the challenge
        data = self.authentication_response_no_uv
        data["transaction_id"] = transaction_id
        with self.app.test_request_context('/validate/check', method='POST',
                                           data=data,
                                           headers={"Origin": self.expected_origin}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code)
            self._assert_result_value_true(res.json)
            self.assertIn("result", res.json)
            self.assertIn("authentication", res.json["result"])
            self.assertEqual("ACCEPT", res.json["result"]["authentication"])
            # Should return the username
            self.assertIn("detail", res.json)
            detail = res.json["detail"]
            self.assertIn("username", detail)
            self.assertEqual(self.user.login, detail["username"])
            self.assertNotIn("auth_items", res.json)
        # Triggered via PIN on /validate/check, then answered successfully
        auth_log_entries = assert_authentication_log([AuthEventType.CHALLENGE_TRIGGERED, AuthEventType.LOGIN_SUCCESS],
                                                     transaction_id=transaction_id)
        assert_authentication_log_entry(auth_log_entries[AuthEventType.CHALLENGE_TRIGGERED], user=self.user,
                                        serials={serial}, transaction_id=transaction_id, endpoint='/validate/check')
        assert_authentication_log_entry(auth_log_entries[AuthEventType.LOGIN_SUCCESS], user=self.user, serials={serial},
                                        transaction_id=transaction_id, endpoint='/validate/check')

        remove_token(serial)

    def test_06_validate_check_wrong_serial(self):
        """
        Challenges triggered via /validate/check should be bound to a specific serial.
        Trying to answer the challenge with a token with a different serial should fail.
        """
        self.set_policy_with_cleanup("passkey_trigger_with_pin", scope=SCOPE.AUTH,
                                     action=f"{PasskeyAction.EnableTriggerByPIN}=true")
        serial = self._enroll_static_passkey()
        with patch('privacyidea.lib.fido2.challenge.get_fido2_nonce') as get_nonce:
            get_nonce.return_value = self.authentication_challenge_no_uv
            with self.app.test_request_context('/validate/check', method='POST',
                                               data={"user": self.user.login, "pass": ""}):
                res = self.app.full_dispatch_request()
                self.assertEqual(200, res.status_code)
                detail = res.json["detail"]
                transaction_id = detail["multi_challenge"][0]["transaction_id"]
        # Change the token serial
        token = get_tokens(serial=serial)[0]
        token.token.serial = "123456"
        token.token.save()
        # Try to answer the challenge, will fail
        data = self.authentication_response_no_uv
        data["transaction_id"] = transaction_id
        with self.app.test_request_context('/validate/check', method='POST', data=data,
                                           headers={"Origin": self.expected_origin}):
            res = self.app.full_dispatch_request()
            self.assertEqual(401, res.status_code)
            result = res.json["result"]
            self.assertIn("error", result)
            error = result["error"]
            self.assertIn("message", error)
            self.assertIn("code", error)
            self.assertEqual(403, error["code"])
            self.assertFalse(result["status"])
        # Answering with a mismatched serial fails verification: the transaction holds no challenge for that token
        auth_log_entries = assert_authentication_log(
            [AuthEventType.CHALLENGE_TRIGGERED, AuthEventType.CHALLENGE_ANSWERED_FAIL], transaction_id=transaction_id)
        # The challenge was triggered via PIN before the serial was renamed
        assert_authentication_log_entry(auth_log_entries[AuthEventType.CHALLENGE_TRIGGERED], user=self.user,
                                        serials={serial}, transaction_id=transaction_id, endpoint='/validate/check')
        assert_authentication_log_entry(auth_log_entries[AuthEventType.CHALLENGE_ANSWERED_FAIL], user=self.user,
                                        serials={"123456"}, transaction_id=transaction_id, endpoint='/validate/check',
                                        reason=AuthEventReason.CHALLENGE_UNKNOWN_TRANSACTION,
                                        reasons={"123456": AuthEventReason.CHALLENGE_UNKNOWN_TRANSACTION})
        remove_token(token.token.serial)

    def test_07_trigger_challenge(self):
        """
        Test if the challenge is returned by /validate/triggerchallenge. The response would be sent to
        /validate/check and that is already tested. Requires the passkey_trigger_with_pin policy to be set.
        This also makes sure that the nonce is the same for each challenge. Usually allowCredentials would be used as
        specified by WebAuthn, but privacyidea has a one challenge per one token model.
        """
        self.set_policy_with_cleanup("passkey_trigger_with_pin", scope=SCOPE.AUTH,
                                     action=f"{PasskeyAction.EnableTriggerByPIN}=true")
        serial1 = self._enroll_static_passkey()
        # Enroll a second passkey, set the expected size of excludeCredentials to 1, because the user already has one
        serial2 = self._enroll_static_passkey(1, multi_device=True)

        with patch('privacyidea.lib.fido2.challenge.get_fido2_nonce') as get_nonce:
            get_nonce.return_value = self.authentication_challenge_no_uv
            with self.app.test_request_context('/validate/triggerchallenge', method='POST',
                                               data={"user": self.user.login}, headers=self.pk_headers):
                res = self.app.full_dispatch_request()
                self.assertEqual(200, res.status_code)
                self.assertIn("detail", res.json)
                detail = res.json["detail"]
                self.assertIn("multi_challenge", detail)

                multi_challenge = detail["multi_challenge"]
                self.assertEqual(len(multi_challenge), 2)

                challenge1 = multi_challenge[0]
                challenge2 = multi_challenge[1]

                self.assertIn("transaction_id", challenge1)
                transaction_id = challenge1["transaction_id"]
                self.assertTrue(transaction_id)
                self.assertEqual(transaction_id, challenge2["transaction_id"])

                self.assertIn("challenge", challenge1)
                self.assertEqual(self.authentication_challenge_no_uv, challenge1["challenge"])
                self.assertEqual(challenge1["challenge"], challenge2["challenge"])

                self.assertIn("serial", challenge1)
                self.assertIn("serial", challenge2)
                serials = [challenge1["serial"], challenge2["serial"]]
                self.assertIn(serial1, serials)
                self.assertIn(serial2, serials)

                self.assertIn("type", challenge1)
                self.assertEqual("passkey", challenge1["type"])

                self.assertIn("userVerification", challenge1)
                self.assertTrue(challenge1["userVerification"])

                self.assertIn("rpId", challenge1)
                self.assertEqual(self.rp_id, challenge1["rpId"])

                self.assertIn("message", challenge1)
                self.assertTrue(challenge1["message"])

                self.assertIn("client_mode", challenge1)
                self.assertEqual("webauthn", challenge1["client_mode"])
        # triggerchallenge writes one CHALLENGE_TRIGGERED row for the shared transaction with one of the serials.
        auth_log_entries = assert_authentication_log([AuthEventType.CHALLENGE_TRIGGERED], transaction_id=transaction_id)
        entry = auth_log_entries[AuthEventType.CHALLENGE_TRIGGERED]
        assert_authentication_log_entry(entry, user=self.user, serials={serial1, serial2},
                                        transaction_id=transaction_id, endpoint='/validate/triggerchallenge')
        remove_token(serial1)
        remove_token(serial2)

    def test_08_offline(self):
        serial = self._enroll_static_passkey()
        data = {"serial": serial, "machineid": 0, "application": "offline", "resolver": ""}
        with self.app.test_request_context('/machine/token', method='POST', data=data, headers=self.pk_headers):
            res = self.app.full_dispatch_request()
            self.assertIn("result", res.json)
            self.assertIn("status", res.json["result"])
            self.assertTrue(res.json["result"]["status"])
            self.assertIn("value", res.json["result"])

        # A successful authentication should return the offline data now
        challenge = self._trigger_passkey_challenge(self.authentication_challenge_no_uv)
        transaction_id = challenge["transaction_id"]
        data = self.authentication_response_no_uv
        data["transaction_id"] = transaction_id
        # A user agent that identifies the machine is required.
        user_agent = "privacyidea-cp/1.1.1 Windows/Laptop-1231312"
        headers = {"Origin": self.expected_origin, "User-Agent": user_agent}
        # IP is needed to get the offline data
        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           environ_base={'REMOTE_ADDR': '10.0.0.17'},
                                           data=data,
                                           headers=headers):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code)
            self._assert_result_value_true(res.json)
            self.assertIn("detail", res.json)
            self.assertIn("auth_items", res.json)
            auth_items = res.json["auth_items"]
            self.assertIn("offline", auth_items)
            # Offline items for 1 token should be returned
            offline = auth_items["offline"]
            self.assertEqual(1, len(offline))
            offline = offline[0]
            # At least for this test user=username
            self.assertIn("user", offline)
            self.assertEqual(self.user.login, offline["user"])
            self.assertIn("refilltoken", offline)
            self.assertTrue(offline["refilltoken"])
            refill_token = offline["refilltoken"]
            self.assertIn("username", offline)
            self.assertEqual(self.user.login, offline["username"])
            self.assertIn("response", offline)
            response = offline["response"]
            self.assertIn("rpId", response)
            self.assertEqual(self.rp_id, response["rpId"])
            self.assertIn("pubKey", response)
            self.assertIn("credentialId", response)
            # Verify that the returned values are correct
            token = get_tokens(serial=serial)[0]
            public_key = token.get_tokeninfo("public_key")
            self.assertEqual(public_key, response["pubKey"])
            credential_id = token.token.get_otpkey().getKey().decode("utf-8")
            self.assertEqual(credential_id, response["credentialId"])
        auth_log_entries = assert_authentication_log([AuthEventType.CHALLENGE_TRIGGERED, AuthEventType.LOGIN_SUCCESS],
                                                     transaction_id=transaction_id)
        # The challenge was triggered via /validate/initialize (no user, no source IP)
        assert_authentication_log_entry(auth_log_entries[AuthEventType.CHALLENGE_TRIGGERED],
                                        transaction_id=transaction_id, endpoint='/validate/initialize')
        assert_authentication_log_entry(auth_log_entries[AuthEventType.LOGIN_SUCCESS], user=self.user, serials={serial},
                                        client_label=user_agent, transaction_id=transaction_id,
                                        source_ip="10.0.0.17", peer_ip="10.0.0.17",
                                        source_ip_source="REMOTE_ADDR", endpoint='/validate/check')

        # Refill without machine name will fail with parameter error 905
        clear_authentication_log()
        data = {"serial": serial, "refilltoken": refill_token, "pass": ""}
        with self.app.test_request_context('/validate/offlinerefill', method='POST', data=data,
                                           headers={"User-Agent": "privacyidea-cp/1.1.1"}):
            res = self.app.full_dispatch_request()
            self.assertIn("result", res.json)
            result = res.json["result"]
            self.assertIn("status", result)
            self.assertFalse(result["status"])
            self.assertIn("error", result)
            self.assertIn("message", result["error"])
            self.assertTrue(result["error"]["message"])
            self.assertIn("code", result["error"])
            self.assertEqual(905, result["error"]["code"])

        # Refill with machine name works
        data = {"serial": serial, "refilltoken": refill_token, "pass": ""}
        with self.app.test_request_context('/validate/offlinerefill', method='POST', data=data,
                                           headers=headers):
            res = self.app.full_dispatch_request()
            self._assert_result_value_true(res.json)
            # For FIDO2 offline, the refill just checks if the token is still marked as offline and returns
            # a new refill token
            self.assertIn("auth_items", res.json)
            auth_items = res.json["auth_items"]
            self.assertIn("offline", auth_items)
            offline = auth_items["offline"]
            self.assertEqual(1, len(offline))
            offline = offline[0]
            self.assertIn("refilltoken", offline)
            self.assertTrue(offline["refilltoken"])
            self.assertNotEqual(refill_token, offline["refilltoken"])
            refill_token = offline["refilltoken"]
            self.assertIn("serial", offline)
            self.assertEqual(serial, offline["serial"])
            self.assertIn("response", offline)
            self.assertFalse(offline["response"])
        auth_log_entries = assert_authentication_log([AuthEventType.OFFLINE_REFILL_FAIL,
                                                      AuthEventType.OFFLINE_REFILL_SUCCESS], same_attempt=False)
        assert_authentication_log_entry(auth_log_entries[AuthEventType.OFFLINE_REFILL_FAIL], user=self.user,
                                        serials={serial}, client_label="privacyidea-cp/1.1.1",
                                        endpoint='/validate/offlinerefill',
                                        reason=AuthEventReason.MACHINE_NOT_IDENTIFIED)
        assert_authentication_log_entry(auth_log_entries[AuthEventType.OFFLINE_REFILL_SUCCESS], user=self.user,
                                        serials={serial}, client_label=user_agent,
                                        endpoint='/validate/offlinerefill')

        # Disable offline for the token
        with self.app.test_request_context(f'/machine/token/{serial}/offline/1',
                                           method='DELETE',
                                           headers=self.pk_headers):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code)
            self.assertIn("result", res.json)
            self.assertIn("status", res.json["result"])
            self.assertTrue(res.json["result"]["status"])
            self.assertIn("value", res.json["result"])
            self.assertEqual(1, res.json["result"]["value"])

        # Try to refill again, should indicate that the token is no longer valid for offline use.
        data.update({"refilltoken": refill_token})
        with self.app.test_request_context('/validate/offlinerefill', method='POST', data=data,
                                           headers=self.pk_headers):
            res = self.app.full_dispatch_request()
            self.assertIn("result", res.json)
            result = res.json["result"]
            self.assertIn("status", result)
            self.assertFalse(result["status"])
            self.assertIn("error", result)
            error = result["error"]
            self.assertIn("message", error)
            self.assertTrue(error["message"])
            self.assertIn("code", error)
            self.assertEqual(905, error["code"])
        remove_token(serial)

    def test_09_enroll_passkey_via_multichallenge(self):
        spass_token = init_token({"type": "spass", "pin": "1"}, self.user)
        action = "enroll_via_multichallenge=PASSKEY, enroll_via_multichallenge_text=enrollVia multichallenge test text"
        self.set_policy_with_cleanup("enroll_passkey", scope=SCOPE.AUTH, action=action)
        self.set_policy_with_cleanup("enroll_passkey_offline", scope=SCOPE.AUTH,
                                     action=f"{PolicyAction.ENROLL_VIA_MULTICHALLENGE_PASSKEY_OFFLINE}=true")
        self.pk_headers.update({"User-Agent": "privacyidea-cp/1.1.1 Windows/Laptop-1231312"})
        # Using the spass token should result in a challenge to enroll a passkey
        with patch('privacyidea.lib.fido2.challenge.get_fido2_nonce') as get_nonce:
            get_nonce.return_value = self.registration_challenge
            with self.app.test_request_context('/validate/check', method='POST',
                                               data={"user": self.user.login, "pass": "1"}):
                res = self.app.full_dispatch_request()
                # Authentication is not successful, instead, it is a challenge
                self.assertIn("result", res.json)
                result = res.json["result"]
                self.assertIn("status", result)
                self.assertTrue(result["status"])
                self.assertIn("value", result)
                self.assertFalse(result["value"], res.json)
                self.assertIn("authentication", result)
                self.assertEqual("CHALLENGE", result["authentication"])
                # Detail
                self.assertIn("detail", res.json)
                detail = res.json["detail"]
                self.assertIn("multi_challenge", detail)
                self.assertIn("client_mode", detail)
                self.assertEqual("webauthn", detail["client_mode"])
                self.assertIn("message", detail)
                self.assertTrue(detail["message"])
                self.assertIn("serial", detail)
                passkey_serial = detail["serial"]
                self.assertTrue(passkey_serial)
                self.assertIn("type", detail)
                self.assertEqual("passkey", detail["type"])
                # Multi challenge
                multi_challenge = detail["multi_challenge"]
                self.assertEqual(1, len(multi_challenge))
                challenge = multi_challenge[0]
                self.assertIn("transaction_id", challenge)
                transaction_id = challenge["transaction_id"]
                self.assertTrue(transaction_id)
                self.assertIn("serial", challenge)
                self.assertTrue(challenge["serial"])
                # Passkey registration
                self.assertIn("passkey_registration", challenge)
                passkey_registration = challenge["passkey_registration"]
                self.assertIn("rp", passkey_registration)
                rp = passkey_registration["rp"]
                self.assertIn("name", rp)
                self.assertEqual(self.rp_id, rp["name"])
                self.assertIn("id", rp)
                self.assertEqual(self.rp_id, rp["id"])
                self.assertIn("user", passkey_registration)
                user = passkey_registration["user"]
                self.assertIn("id", user)
                self.assertIn("name", user)
                self.assertEqual(self.user.login, user["name"])
                self.assertIn("displayName", user)
                self.assertEqual(self.user.login, user["displayName"])
                self.assertIn("challenge", passkey_registration)
                self.assertEqual(self.registration_challenge, passkey_registration["challenge"])
                self.assertIn("pubKeyCredParams", passkey_registration)
                self.assertEqual(3, len(passkey_registration["pubKeyCredParams"]))
                for param in passkey_registration["pubKeyCredParams"]:
                    self.assertIn("type", param)
                    self.assertEqual("public-key", param["type"])
                    self.assertIn("alg", param)
                    self.assertIn(param["alg"], [-7, -37, -257])
                self.assertIn("timeout", passkey_registration)
                self.assertIn("excludeCredentials", passkey_registration)
                self.assertEqual(0, len(passkey_registration["excludeCredentials"]))
                self.assertIn("authenticatorSelection", passkey_registration)
                authenticator_selection = passkey_registration["authenticatorSelection"]
                self.assertIn("residentKey", authenticator_selection)
                self.assertEqual("required", authenticator_selection["residentKey"])
                self.assertIn("requireResidentKey", authenticator_selection)
                self.assertTrue(authenticator_selection["requireResidentKey"])
                self.assertIn("userVerification", authenticator_selection)
                self.assertEqual("preferred", authenticator_selection["userVerification"])
                self.assertIn("attestation", passkey_registration)
                self.assertEqual("none", passkey_registration["attestation"])

        # Answer the challenge
        data = {
            "attestationObject": self.registration_attestation,
            "clientDataJSON": self.registration_client_data,
            "credential_id": self.credential_id,
            "rawId": self.credential_id,
            "authenticatorAttachment": self.authenticator_attachment,
            FIDO2PolicyAction.RELYING_PARTY_ID: self.rp_id,
            "transaction_id": transaction_id,
            "type": "passkey",
            "user": self.user.login,
            "realm": self.user.realm,
            "serial": passkey_serial
        }
        with self.app.test_request_context('/validate/check', method='POST', data=data, headers=self.pk_headers):
            res = self.app.full_dispatch_request()
            self._assert_result_value_true(res.json)
            self.assertIn("detail", res.json)
            detail = res.json["detail"]
            self.assertIn("message", detail)
            self.assertTrue(detail["message"])
            self.assertIn("username", detail)
            self.assertEqual(self.user.login, detail["username"])
            self.assertIn("serial", detail)
            self.assertEqual(passkey_serial, detail["serial"])
            self.assertEqual("ACCEPT", res.json["result"]["authentication"])
            # Since we set enroll_via_multichallenge with passkey offline, this response should also contain the
            # offline data directly
            self.assertIn("auth_items", res.json)
            auth_items = res.json["auth_items"]
            self.assertIn("offline", auth_items)
            # Offline items for 1 token should be returned
            offline = auth_items["offline"]
            self.assertEqual(1, len(offline))
            offline = offline[0]
            # At least for this test user=username
            self.assertIn("user", offline)
            self.assertEqual(self.user.login, offline["user"])
            self.assertIn("refilltoken", offline)
            self.assertTrue(offline["refilltoken"])
            refill_token = offline["refilltoken"]
            self.assertIn("username", offline)
            self.assertEqual(self.user.login, offline["username"])
            self.assertIn("response", offline)
            response = offline["response"]
            self.assertIn("rpId", response)
            self.assertEqual(self.rp_id, response["rpId"])
            self.assertIn("pubKey", response)
            self.assertIn("credentialId", response)
            # Verify that the returned values are correct
            token = get_tokens(serial=passkey_serial)[0]
            public_key = token.get_tokeninfo("public_key")
            self.assertEqual(public_key, response["pubKey"])
            credential_id = token.token.get_otpkey().getKey().decode("utf-8")
            self.assertEqual(credential_id, response["credentialId"])
        # The postpolicy's ENROLLMENT_TRIGGERED and the answering LOGIN_SUCCESS share the enrollment transaction_id.
        # The earlier spass LOGIN_SUCCESS carries none, because it is logged before that challenge is created.
        auth_log_entries = assert_authentication_log([AuthEventType.ENROLLMENT_TRIGGERED, AuthEventType.LOGIN_SUCCESS],
                                                     transaction_id=transaction_id)
        assert_authentication_log_entry(auth_log_entries[AuthEventType.ENROLLMENT_TRIGGERED], user=self.user,
                                        serials={passkey_serial}, transaction_id=transaction_id,
                                        endpoint='/validate/check')
        assert_authentication_log_entry(auth_log_entries[AuthEventType.LOGIN_SUCCESS], user=self.user,
                                        serials={passkey_serial},
                                        client_label="privacyidea-cp/1.1.1 Windows/Laptop-1231312",
                                        transaction_id=transaction_id, endpoint='/validate/check')

        remove_token(spass_token.get_serial())
        remove_token(passkey_serial)

    def test_09b_enroll_passkey_via_multichallenge_owner_not_in_user_store(self):
        """
        The registration of a passkey that an enrollment via multichallenge started completes the login only if the
        token has an owner in a user store. With an owner that the user store does not know, the registration fails,
        and the token stays in the rollout state. The owner is checked before the authentication limits, as for the
        answer by serial, so a reached limit does not change the result.
        """
        spass_token = init_token({"type": "spass", "pin": "1"}, self.user)
        self.addCleanup(remove_token, spass_token.get_serial())
        self.set_policy_with_cleanup("enroll_passkey", scope=SCOPE.AUTH, action="enroll_via_multichallenge=PASSKEY")
        time_limits = {"no authentication limit": AuthTimeLimitResult(True),
                       "authentication limit reached": AuthTimeLimitResult(
                           False, AuthEventReason.AUTH_MAX_FAIL,
                           {"message": "Only 1 failed authentications per 1:00:00 allowed."})}
        for limit_state, time_limit in time_limits.items():
            with self.subTest(limit_state=limit_state):
                with patch('privacyidea.lib.fido2.challenge.get_fido2_nonce') as get_nonce:
                    get_nonce.return_value = self.registration_challenge
                    with self.app.test_request_context('/validate/check', method='POST',
                                                       data={"user": self.user.login, "pass": "1"}):
                        res = self.app.full_dispatch_request()
                        self.assertEqual(AUTH_RESPONSE.CHALLENGE, res.json["result"]["authentication"], res.json)
                        passkey_serial = res.json["detail"]["serial"]
                        transaction_id = res.json["detail"]["multi_challenge"][0]["transaction_id"]
                self.addCleanup(lambda serial=passkey_serial: [remove_token(token.get_serial())
                                                               for token in get_tokens(serial=serial)])

                # The owner of the passkey token is a user id that the user store does not know
                token_id = get_one_token(serial=passkey_serial).token.id
                owner = db.session.query(TokenOwner).filter_by(token_id=token_id).one()
                owner.user_id = "9999"
                owner.save()

                data = {
                    "attestationObject": self.registration_attestation,
                    "clientDataJSON": self.registration_client_data,
                    "credential_id": self.credential_id,
                    "rawId": self.credential_id,
                    "authenticatorAttachment": self.authenticator_attachment,
                    FIDO2PolicyAction.RELYING_PARTY_ID: self.rp_id,
                    "transaction_id": transaction_id,
                    "type": "passkey",
                    "serial": passkey_serial
                }
                with patch("privacyidea.api.validate.check_auth_time_limit", return_value=time_limit):
                    with self.app.test_request_context('/validate/check', method='POST', data=data,
                                                       headers=self.pk_headers):
                        res = self.app.full_dispatch_request()
                        self.assertEqual(200, res.status_code, res.json)
                        self.assertFalse(res.json["result"]["value"], res.json)
                        self.assertEqual(AUTH_RESPONSE.REJECT, res.json["result"]["authentication"], res.json)
                        self.assertEqual("No user found for the token with the given credential ID!",
                                         res.json["detail"]["message"], res.json)
                self.assertEqual(RolloutState.CLIENTWAIT, get_one_token(serial=passkey_serial).rollout_state)
                # The refused registration is a step of the attempt of the enrollment. The entry keeps the resolver of
                # the owner, but names no user id, because the user store does not know the owner.
                auth_log_entries = assert_authentication_log([AuthEventType.ENROLLMENT_TRIGGERED,
                                                              AuthEventType.USER_UNKNOWN],
                                                             transaction_id=transaction_id)
                assert_authentication_log_entry(auth_log_entries[AuthEventType.USER_UNKNOWN],
                                                user=User(resolver=self.resolvername1, realm=self.realm1),
                                                serials={passkey_serial}, transaction_id=transaction_id,
                                                endpoint='/validate/check')
                # The next enrollment via multichallenge needs a user without a passkey token in the rollout state
                remove_token(passkey_serial)

    def test_10_auth_success(self):
        """
        To use a passkey with /auth, the challenge is initiated via /validate/initialize and
        then answered via /validate/check.
        UserVerification is always required for /auth.
        """
        serial = self._enroll_static_passkey()
        passkey_challenge = self._trigger_passkey_challenge(self.authentication_challenge_uv)
        data = self.authentication_response_uv
        transaction_id = passkey_challenge["transaction_id"]
        data["transaction_id"] = transaction_id
        with self.app.test_request_context('/auth', method='POST',
                                           data=data,
                                           headers={"Origin": self.expected_origin}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res.json)
            self.assertIn("result", res.json)
            self.assertIn("status", res.json["result"])
            self.assertTrue(res.json["result"]["status"])
            self.assertIn("value", res.json["result"])
            # Value contains the user data (rights etc.)
            value = res.json["result"]["value"]
            self.assertIn("realm", value)
            self.assertEqual(self.user.realm, value["realm"])
            self.assertIn("log_level", value)
            self.assertIn("menus", value)
            self.assertIn("rights", value)
            self.assertTrue(len(value["rights"]) > 0)
            self.assertIn("role", value)
            self.assertEqual("user", value["role"])
            self.assertIn("token", value)
            self.assertTrue(value["token"])
        # The serial of the passkey used for the login must be in the audit log
        audit_entry = self.find_most_recent_audit_entry(action="POST /auth")
        self.assertEqual(serial, audit_entry.get("serial"), audit_entry)
        self.assertEqual("passkey", audit_entry.get("token_type"), audit_entry)
        # /auth success: the CHALLENGE_TRIGGERED row comes from /validate/initialize (no user/serial yet); the
        # LOGIN_SUCCESS row carries the user and the passkey serial, matching the audit log above.
        auth_log_entries = assert_authentication_log([AuthEventType.CHALLENGE_TRIGGERED, AuthEventType.LOGIN_SUCCESS],
                                                     transaction_id=transaction_id)
        assert_authentication_log_entry(auth_log_entries[AuthEventType.CHALLENGE_TRIGGERED],
                                        transaction_id=transaction_id, endpoint='/validate/initialize')
        assert_authentication_log_entry(auth_log_entries[AuthEventType.LOGIN_SUCCESS], user=self.user, serials={serial},
                                        transaction_id=transaction_id, endpoint='/auth')
        remove_token(serial)

    def test_11_auth_fail_uv(self):
        """
        Test an authentication with a valid response without user verification, while the policy requires it.
        """
        self.set_policy_with_cleanup("user_verification", scope=SCOPE.AUTH,
                                     action=f"{FIDO2PolicyAction.USER_VERIFICATION_REQUIREMENT}=required")
        serial = self._enroll_static_passkey()
        passkey_challenge = self._trigger_passkey_challenge(self.authentication_challenge_no_uv)
        data = self.authentication_response_no_uv
        transaction_id = passkey_challenge["transaction_id"]
        data["transaction_id"] = transaction_id
        with self.app.test_request_context('/auth', method='POST',
                                           data=data,
                                           headers={"Origin": self.expected_origin}):
            res = self.app.full_dispatch_request()
            self._verify_auth_fail_with_error(res, 4031)
        auth_log_entries = assert_authentication_log(
            [AuthEventType.CHALLENGE_TRIGGERED, AuthEventType.CHALLENGE_ANSWERED_FAIL], transaction_id=transaction_id)
        assert_authentication_log_entry(auth_log_entries[AuthEventType.CHALLENGE_TRIGGERED],
                                        transaction_id=transaction_id, endpoint='/validate/initialize')
        assert_authentication_log_entry(auth_log_entries[AuthEventType.CHALLENGE_ANSWERED_FAIL], user=self.user,
                                        serials={serial}, transaction_id=transaction_id, endpoint='/auth',
                                        reason=AuthEventReason.USER_VERIFICATION_MISSING,
                                        reasons={serial: AuthEventReason.USER_VERIFICATION_MISSING})
        remove_token(serial)

    def test_12_auth_fail_signature(self):
        serial = self._enroll_static_passkey()
        passkey_challenge = self._trigger_passkey_challenge(self.authentication_challenge_uv)
        data = self.authentication_response_uv
        transaction_id = passkey_challenge["transaction_id"]
        data["transaction_id"] = transaction_id
        # Change the signature
        data["signature"] = "wrong_signature"
        with self.app.test_request_context('/auth', method='POST',
                                           data=data,
                                           headers={"Origin": self.expected_origin}):
            res = self.app.full_dispatch_request()
            self._verify_auth_fail_with_error(res, 4031)
        auth_log_entries = assert_authentication_log(
            [AuthEventType.CHALLENGE_TRIGGERED, AuthEventType.CHALLENGE_ANSWERED_FAIL], transaction_id=transaction_id)
        assert_authentication_log_entry(auth_log_entries[AuthEventType.CHALLENGE_TRIGGERED],
                                        transaction_id=transaction_id, endpoint='/validate/initialize')
        assert_authentication_log_entry(auth_log_entries[AuthEventType.CHALLENGE_ANSWERED_FAIL], user=self.user,
                                        serials={serial}, transaction_id=transaction_id, endpoint='/auth',
                                        reason=AuthEventReason.CHALLENGE_WRONG_RESPONSE,
                                        reasons={serial: AuthEventReason.CHALLENGE_WRONG_RESPONSE})
        remove_token(serial)

    def test_13_uv_in_challenge_data(self):
        """
        The user_verification requirement is set in the challenge data. When a challenge is triggered, the value of the
        policy at that moment is stored in the challenge data and used for the authentication.
        If the policy value was changed in the meantime, the authentication will still work because the value from the
        challenge data is used and not read from the policy.
        """
        # Trigger a challenge with no uv requirement, then change it to required and answer the challenge
        # That should still work
        serial = self._enroll_static_passkey()
        passkey_challenge = self._trigger_passkey_challenge(self.authentication_challenge_uv)
        data = self.authentication_response_uv
        transaction_id = passkey_challenge["transaction_id"]
        data["transaction_id"] = transaction_id
        self.set_policy_with_cleanup("user_verification", scope=SCOPE.AUTH,
                                     action=f"{FIDO2PolicyAction.USER_VERIFICATION_REQUIREMENT}=required")
        with self.app.test_request_context('/auth', method='POST',
                                           data=data,
                                           headers={"Origin": self.expected_origin}):
            res = self.app.full_dispatch_request()
            self._assert_result_value_true(res.json)
        auth_log_entries = assert_authentication_log([AuthEventType.CHALLENGE_TRIGGERED, AuthEventType.LOGIN_SUCCESS],
                                                     transaction_id=transaction_id)
        assert_authentication_log_entry(auth_log_entries[AuthEventType.CHALLENGE_TRIGGERED],
                                        transaction_id=transaction_id, endpoint='/validate/initialize')
        assert_authentication_log_entry(auth_log_entries[AuthEventType.LOGIN_SUCCESS], user=self.user, serials={serial},
                                        transaction_id=transaction_id, endpoint='/auth')
        remove_token(serial)

    def test_14_enroll_via_multichallenge_after_passkey(self):
        """
        Verify that enroll_via_multichallenge works after a passkey authentication.
        """
        self.set_policy_with_cleanup("evm", scope=SCOPE.AUTH, action=f"{PolicyAction.ENROLL_VIA_MULTICHALLENGE}=hotp")
        serial = self._enroll_static_passkey()
        passkey_challenge = self._trigger_passkey_challenge(self.authentication_challenge_no_uv)
        self.assertIn("user_verification", passkey_challenge)
        # By default, user_verification is preferred
        self.assertEqual("preferred", passkey_challenge["user_verification"])

        transaction_id = passkey_challenge["transaction_id"]
        # Answer the challenge
        data = self.authentication_response_no_uv
        data["transaction_id"] = transaction_id
        with self.app.test_request_context('/validate/check', method='POST',
                                           data=data,
                                           headers={"Origin": self.expected_origin}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code)
            j = res.json
            self.assertFalse(j["result"]["value"])
            self.assertEqual("CHALLENGE", j["result"]["authentication"])
            self.assertNotIn("auth_items", j)
            detail = j["detail"]
            evm_serial = detail["serial"]
            self.assertTrue(evm_serial)
            self.assertTrue(detail.get(PolicyAction.ENROLL_VIA_MULTICHALLENGE))
            self.assertFalse(detail.get(PolicyAction.ENROLL_VIA_MULTICHALLENGE_OPTIONAL))
            self.assertIn("multi_challenge", detail)
            mc = detail["multi_challenge"]
            self.assertEqual(1, len(mc))
            self.assertIn("transaction_id", mc[0])
            self.assertIn("image", mc[0])
            self.assertIn("type", mc[0])
            self.assertEqual("hotp", mc[0]["type"])
            self.assertIn("link", mc[0])
        remove_token(serial)
        remove_token(evm_serial)

    def test_15_cancel_enroll_via_multichallenge_hotp(self):
        """
        Verify that enroll_via_multichallenge_optional=true allows cancellation of the enrollment and is followed by
        a successful authentication.
        """
        self.set_policy_with_cleanup("evm", scope=SCOPE.AUTH, action=f"{PolicyAction.ENROLL_VIA_MULTICHALLENGE}=hotp")
        self.set_policy_with_cleanup("evm_optional", scope=SCOPE.AUTH,
                                     action=f"{PolicyAction.ENROLL_VIA_MULTICHALLENGE_OPTIONAL}=true")
        self.set_policy_with_cleanup("user_in_response", scope=SCOPE.AUTHZ, action=PolicyAction.ADDUSERINRESPONSE)
        serial = self._enroll_static_passkey()
        passkey_challenge = self._trigger_passkey_challenge(self.authentication_challenge_no_uv)
        passkey_transaction_id = passkey_challenge["transaction_id"]
        data = self.authentication_response_no_uv
        data["transaction_id"] = passkey_transaction_id
        with self.app.test_request_context('/validate/check', method='POST',
                                           data=data,
                                           headers={"Origin": self.expected_origin}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code)
            j = res.json
            self.assertFalse(j["result"]["value"])
            self.assertEqual("CHALLENGE", j["result"]["authentication"])
            self.assertNotIn("auth_items", j)
            detail = j["detail"]
            evm_serial = detail["serial"]
            self.assertTrue(evm_serial)
            enroll_transaction_id = detail["transaction_id"]
            self.assertTrue(enroll_transaction_id)

            self.assertTrue(detail.get(PolicyAction.ENROLL_VIA_MULTICHALLENGE))
            self.assertTrue(detail.get(PolicyAction.ENROLL_VIA_MULTICHALLENGE_OPTIONAL))
            self.assertIn("multi_challenge", detail)
            mc = detail["multi_challenge"]
            self.assertEqual(1, len(mc))
            self.assertIn("transaction_id", mc[0])
            self.assertIn("image", mc[0])
            self.assertIn("type", mc[0])
            self.assertEqual("hotp", mc[0]["type"])
            self.assertIn("link", mc[0])
        # The passkey CHALLENGE_TRIGGERED is logged under the passkey transaction.
        auth_log_entries = assert_authentication_log([AuthEventType.CHALLENGE_TRIGGERED],
                                                     transaction_id=passkey_transaction_id)
        assert_authentication_log_entry(auth_log_entries[AuthEventType.CHALLENGE_TRIGGERED],
                                        transaction_id=passkey_transaction_id, endpoint='/validate/initialize')
        # The successful passkey answer turns into an enrollment challenge, reclassifying its row to
        # ENROLLMENT_TRIGGERED and re-pointing it at the enrolled token and enrollment transaction.
        auth_log_entries = assert_authentication_log([AuthEventType.ENROLLMENT_TRIGGERED],
                                                     transaction_id=enroll_transaction_id)
        assert_authentication_log_entry(auth_log_entries[AuthEventType.ENROLLMENT_TRIGGERED], user=self.user,
                                        serials={evm_serial}, transaction_id=enroll_transaction_id,
                                        endpoint='/validate/check')

        # Cancel the enrollment
        with self.app.test_request_context('/validate/check', method='POST',
                                           data={"transaction_id": enroll_transaction_id, "cancel_enrollment": True},
                                           headers={"Origin": self.expected_origin}):
            res = self.app.full_dispatch_request()
            j = res.json
            self._assert_result_value_true(j)
            self.assertIn("Cancelled enrollment via multichallenge", j.get("detail", {}).get("message"), "")
        # Check the authentication log.
        auth_log_entries = assert_authentication_log([AuthEventType.ENROLLMENT_TRIGGERED, AuthEventType.LOGIN_SUCCESS],
                                                     transaction_id=enroll_transaction_id)
        # The entry names the token of the cancelled enrollment
        assert_authentication_log_entry(auth_log_entries[AuthEventType.LOGIN_SUCCESS], user=self.user,
                                        serials={evm_serial}, transaction_id=enroll_transaction_id,
                                        endpoint='/validate/check')
        remove_token(serial)

    def test_16_cancel_enroll_via_multichallenge_smartphone(self):
        """
        Verify that enroll_via_multichallenge_optional=true allows cancellation of the enrollment and is followed by
        a successful authentication.
        """
        self.set_policy_with_cleanup("evm", scope=SCOPE.AUTH,
                                     action=f"{PolicyAction.ENROLL_VIA_MULTICHALLENGE}=smartphone")
        self.set_policy_with_cleanup("container_enroll", scope=SCOPE.CONTAINER,
                                     action=f"{PolicyAction.CONTAINER_SERVER_URL}=https://doesntmatter.com")
        self.set_policy_with_cleanup("evm_optional", scope=SCOPE.AUTH,
                                     action=f"{PolicyAction.ENROLL_VIA_MULTICHALLENGE_OPTIONAL}=true")
        self.set_policy_with_cleanup("user_in_response", scope=SCOPE.AUTHZ, action=PolicyAction.ADDUSERINRESPONSE)
        serial = self._enroll_static_passkey()
        passkey_challenge = self._trigger_passkey_challenge(self.authentication_challenge_no_uv)
        transaction_id = passkey_challenge["transaction_id"]
        data = self.authentication_response_no_uv
        data["transaction_id"] = transaction_id
        with self.app.test_request_context('/validate/check', method='POST',
                                           data=data,
                                           headers={"Origin": self.expected_origin}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code)
            j = res.json
            self.assertFalse(j["result"]["value"])
            self.assertEqual("CHALLENGE", j["result"]["authentication"])
            self.assertNotIn("auth_items", j)
            detail = j["detail"]
            evm_serial = detail["serial"]
            self.assertTrue(evm_serial)
            transaction_id = detail["transaction_id"]
            self.assertTrue(transaction_id)

            self.assertTrue(detail.get(PolicyAction.ENROLL_VIA_MULTICHALLENGE))
            self.assertTrue(detail.get(PolicyAction.ENROLL_VIA_MULTICHALLENGE_OPTIONAL))
            self.assertIn("multi_challenge", detail)
            mc = detail["multi_challenge"]
            self.assertEqual(1, len(mc))
            self.assertIn("transaction_id", mc[0])
            self.assertIn("image", mc[0])
            self.assertIn("type", mc[0])
            self.assertEqual("smartphone", mc[0]["type"])
            self.assertIn("link", mc[0])
        auth_log_entries = assert_authentication_log([AuthEventType.CHALLENGE_TRIGGERED],
                                                     transaction_id=passkey_challenge["transaction_id"])
        assert_authentication_log_entry(auth_log_entries[AuthEventType.CHALLENGE_TRIGGERED],
                                        transaction_id=passkey_challenge["transaction_id"],
                                        endpoint='/validate/initialize')
        auth_log_entries = assert_authentication_log([AuthEventType.ENROLLMENT_TRIGGERED],
                                                     transaction_id=transaction_id)
        assert_authentication_log_entry(auth_log_entries[AuthEventType.ENROLLMENT_TRIGGERED], user=self.user,
                                        serials={evm_serial}, transaction_id=transaction_id, endpoint='/validate/check')

        # Cancel the enrollment, will work and return a successful authentication
        with self.app.test_request_context('/validate/check', method='POST',
                                           data={"transaction_id": transaction_id, "cancel_enrollment": True},
                                           headers={"Origin": self.expected_origin}):
            res = self.app.full_dispatch_request()
            j = res.json
            self._assert_result_value_true(j)
            self.assertIn("Cancelled enrollment via multichallenge", j.get("detail", {}).get("message"), "")
        # Check auth log entries
        auth_log_entries = assert_authentication_log([AuthEventType.ENROLLMENT_TRIGGERED, AuthEventType.LOGIN_SUCCESS],
                                                     transaction_id=transaction_id)
        # The entry names the container of the cancelled enrollment
        assert_authentication_log_entry(auth_log_entries[AuthEventType.LOGIN_SUCCESS], user=self.user,
                                        serials={evm_serial}, transaction_id=transaction_id,
                                        endpoint='/validate/check')

        remove_token(serial)

    def test_17_cancel_enroll_via_multichallenge_not_allowed(self):
        """
        Trying to cancel an enrollment via multichallenge that is not cancellable will result in a REJECT just like
        an authentication with a wrong OTP.
        """
        self.set_policy_with_cleanup("evm", scope=SCOPE.AUTH, action=f"{PolicyAction.ENROLL_VIA_MULTICHALLENGE}=hotp")
        serial = self._enroll_static_passkey()
        passkey_challenge = self._trigger_passkey_challenge(self.authentication_challenge_no_uv)
        transaction_id = passkey_challenge["transaction_id"]
        data = self.authentication_response_no_uv
        data["transaction_id"] = transaction_id
        with self.app.test_request_context('/validate/check', method='POST',
                                           data=data,
                                           headers={"Origin": self.expected_origin}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code)
            j = res.json
            self.assertFalse(j["result"]["value"])
            self.assertEqual("CHALLENGE", j["result"]["authentication"])
            self.assertNotIn("auth_items", j)
            detail = j["detail"]
            evm_serial = detail["serial"]
            self.assertTrue(evm_serial)
            transaction_id = detail["transaction_id"]
            self.assertTrue(transaction_id)

            self.assertTrue(detail.get(PolicyAction.ENROLL_VIA_MULTICHALLENGE))
            self.assertFalse(detail.get(PolicyAction.ENROLL_VIA_MULTICHALLENGE_OPTIONAL))
            self.assertIn("multi_challenge", detail)
            mc = detail["multi_challenge"]
            self.assertEqual(1, len(mc))
            self.assertIn("transaction_id", mc[0])
            self.assertIn("image", mc[0])
            self.assertIn("type", mc[0])
            self.assertEqual("hotp", mc[0]["type"])
            self.assertIn("link", mc[0])
        auth_log_entries = assert_authentication_log([AuthEventType.CHALLENGE_TRIGGERED],
                                                     transaction_id=passkey_challenge["transaction_id"])
        assert_authentication_log_entry(auth_log_entries[AuthEventType.CHALLENGE_TRIGGERED],
                                        transaction_id=passkey_challenge["transaction_id"],
                                        endpoint='/validate/initialize')
        auth_log_entries = assert_authentication_log([AuthEventType.ENROLLMENT_TRIGGERED],
                                                     transaction_id=transaction_id)
        assert_authentication_log_entry(auth_log_entries[AuthEventType.ENROLLMENT_TRIGGERED], user=self.user,
                                        serials={evm_serial}, transaction_id=transaction_id, endpoint='/validate/check')

        # Try to cancel the enrollment, will result in a REJECT
        with self.app.test_request_context('/validate/check', method='POST',
                                           data={"transaction_id": transaction_id, "cancel_enrollment": True},
                                           headers={"Origin": self.expected_origin}):
            res = self.app.full_dispatch_request()
            j = res.json
            result = j["result"]
            self.assertFalse(result["value"])
            self.assertEqual("REJECT", result["authentication"])
            self.assertIn("Failed to cancel enrollment", j["detail"]["message"])
        # Check authentication log
        auth_log_entries = assert_authentication_log(
            [AuthEventType.ENROLLMENT_TRIGGERED, AuthEventType.ENROLLMENT_CANCELED_FAIL], transaction_id=transaction_id)
        assert_authentication_log_entry(auth_log_entries[AuthEventType.ENROLLMENT_CANCELED_FAIL], user=self.user,
                                        serials={evm_serial}, transaction_id=transaction_id,
                                        endpoint='/validate/check')
        remove_token(serial)
        remove_token(evm_serial)  # the token still exists because the enrollment was not cancelled

    def test_18_last_auth_policy(self):
        serial = self._enroll_static_passkey()
        self.set_policy_with_cleanup("last_auth", scope=SCOPE.AUTHZ, action=f"{PolicyAction.LASTAUTH}=1d")
        passkey_challenge = self._trigger_passkey_challenge(self.authentication_challenge_no_uv)
        self.assertIn("user_verification", passkey_challenge)
        # By default, user_verification is preferred
        self.assertEqual("preferred", passkey_challenge["user_verification"])

        transaction_id = passkey_challenge["transaction_id"]
        token = get_tokens(serial=serial)[0]

        # Authentication success as the last_auth is not set yet
        data = self.authentication_response_no_uv
        data["transaction_id"] = transaction_id
        with self.app.test_request_context('/validate/check', method='POST',
                                           data=data,
                                           headers={"Origin": self.expected_origin}):
            res = self.app.full_dispatch_request()
            self._assert_result_value_true(res.json)
            self.assertIn("detail", res.json)
            detail = res.json["detail"]
            self.assertIn("message", detail)
            self.assertTrue(detail["message"])
            self.assertNotIn("auth_items", res.json)

        # Trigger new challenge for auth, which requires user verification
        token.write_tokeninfo("sign_count", 0)
        passkey_challenge = self._trigger_passkey_challenge(self.authentication_challenge_uv)
        data_uv = dict(self.authentication_response_uv)
        data_uv["transaction_id"] = passkey_challenge["transaction_id"]
        with self.app.test_request_context('/auth', method='POST',
                                           data=data_uv,
                                           headers={"Origin": self.expected_origin}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res.json)
            self.assertIn("result", res.json)
            self.assertIn("status", res.json["result"])
            self.assertTrue(res.json["result"]["status"])

        # Set last_auth of 3 days ago to the token info
        last_auth_date = datetime.now(timezone.utc) - timedelta(days=3)
        token.write_tokeninfo(PolicyAction.LASTAUTH, last_auth_date.isoformat(timespec="seconds"))

        # Authentication will fail because the last_auth predates the policy time window
        token.write_tokeninfo("sign_count", 0)
        passkey_challenge = self._trigger_passkey_challenge(self.authentication_challenge_no_uv)
        data["transaction_id"] = passkey_challenge["transaction_id"]
        with self.app.test_request_context('/validate/check', method='POST',
                                           data=data,
                                           headers={"Origin": self.expected_origin}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code)
            j = res.json
            result = j["result"]
            self.assertTrue(result["status"])
            self.assertFalse(result["value"])
            self.assertEqual("REJECT", result["authentication"])
            self.assertIn("detail", j)
            detail = j["detail"]
            self.assertIn("message", detail)
            self.assertIn("Last authentication policy check failed", detail["message"])

        with self.app.test_request_context('/auth', method='POST',
                                           data=data,
                                           headers={"Origin": self.expected_origin}):
            res = self.app.full_dispatch_request()
            self.assertEqual(401, res.status_code)
            error = res.json["result"]["error"]
            self.assertEqual(4306, error.get("code"))
            self.assertEqual(f"Authentication failure. Last authentication policy check failed for token "
                             f"{token.get_serial()}", error.get("message"))

        # Change last_auth to 1 hour ago, authentication will succeed
        last_auth_date = datetime.now(timezone.utc) - timedelta(hours=1)
        token.write_tokeninfo(PolicyAction.LASTAUTH, last_auth_date.isoformat(timespec="seconds"))
        with self.app.test_request_context('/validate/check', method='POST',
                                           data=data,
                                           headers={"Origin": self.expected_origin}):
            res = self.app.full_dispatch_request()
            self._assert_result_value_true(res.json)
            self.assertIn("detail", res.json)
            detail = res.json["detail"]
            self.assertIn("message", detail)
            self.assertTrue(detail["message"])
            self.assertNotIn("auth_items", res.json)

        # Trigger new challenge for auth
        token.write_tokeninfo("sign_count", 0)
        passkey_challenge = self._trigger_passkey_challenge(self.authentication_challenge_uv)
        data_uv["transaction_id"] = passkey_challenge["transaction_id"]
        with self.app.test_request_context('/auth', method='POST',
                                           data=data_uv,
                                           headers={"Origin": self.expected_origin}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res.json)
            self.assertIn("result", res.json)
            self.assertIn("status", res.json["result"])
            self.assertTrue(res.json["result"]["status"])

        remove_token(serial)

    def test_18a_last_auth_policy_of_the_owner_realm(self):
        self.setUp_user_realm2()
        serial = self._enroll_static_passkey()
        self.addCleanup(remove_token, serial)
        token = get_tokens(serial=serial)[0]
        self.set_policy_with_cleanup("last_auth_realm1", scope=SCOPE.AUTHZ, action=f"{PolicyAction.LASTAUTH}=2d",
                                     realm=self.realm1)
        self.set_policy_with_cleanup("last_auth_realm2", scope=SCOPE.AUTHZ, action=f"{PolicyAction.LASTAUTH}=10d",
                                     realm=self.realm2)
        data = dict(self.authentication_response_no_uv)
        data_uv = dict(self.authentication_response_uv)

        # The token owner is in realm1, so its policy decides
        token.write_tokeninfo(PolicyAction.LASTAUTH,
                              (datetime.now(timezone.utc) - timedelta(days=3)).isoformat(timespec="seconds"))
        data["transaction_id"] = self._trigger_passkey_challenge(self.authentication_challenge_no_uv)["transaction_id"]
        with self.app.test_request_context('/validate/check', method='POST', data=data,
                                           headers={"Origin": self.expected_origin}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res.json)
            self.assertEqual("REJECT", res.json["result"]["authentication"], res.json)
            self.assertIn("Last authentication policy check failed", res.json["detail"]["message"], res.json)
        token.write_tokeninfo("sign_count", 0)
        data_uv["transaction_id"] = self._trigger_passkey_challenge(
            self.authentication_challenge_uv)["transaction_id"]
        with self.app.test_request_context('/auth', method='POST', data=data_uv,
                                           headers={"Origin": self.expected_origin}):
            res = self.app.full_dispatch_request()
            self.assertEqual(401, res.status_code, res.json)
            self.assertEqual(4306, res.json["result"]["error"]["code"], res.json)

        token.write_tokeninfo(PolicyAction.LASTAUTH,
                              (datetime.now(timezone.utc) - timedelta(days=1)).isoformat(timespec="seconds"))
        token.write_tokeninfo("sign_count", 0)
        data["transaction_id"] = self._trigger_passkey_challenge(self.authentication_challenge_no_uv)["transaction_id"]
        with self.app.test_request_context('/validate/check', method='POST', data=data,
                                           headers={"Origin": self.expected_origin}):
            res = self.app.full_dispatch_request()
            self._assert_result_value_true(res.json)
        token.write_tokeninfo("sign_count", 0)
        data_uv["transaction_id"] = self._trigger_passkey_challenge(
            self.authentication_challenge_uv)["transaction_id"]
        with self.app.test_request_context('/auth', method='POST', data=data_uv,
                                           headers={"Origin": self.expected_origin}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res.json)

    def test_19_disabled_passkey(self):
        """
        Disabled passkeys should not be usable for authentication
        """
        serial = self._enroll_static_passkey()
        with self.app.test_request_context('/token/disable', method='POST',
                                           data={"serial": serial},
                                           headers={"Authorization": self.at}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res.json)
            self.assertIn("result", res.json)
            self.assertIn("status", res.json["result"])

        passkey_challenge = self._trigger_passkey_challenge(self.authentication_challenge_no_uv)
        self.assertIn("user_verification", passkey_challenge)
        # By default, user_verification is preferred
        self.assertEqual("preferred", passkey_challenge["user_verification"])

        transaction_id = passkey_challenge["transaction_id"]
        # Answer the challenge
        data = self.authentication_response_no_uv
        data["transaction_id"] = transaction_id
        with self.app.test_request_context('/validate/check', method='POST',
                                           data=data,
                                           headers={"Origin": self.expected_origin}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code)
            j = res.json
            detail = j["detail"]
            self.assertIn("message", detail)
            # Failed authentications should not return the username
            self.assertNotIn("username", detail)
            # I also do not need to tell you the serial if the token is disabled
            self.assertNotIn("serial", detail)
            self.assertNotIn("auth_items", res.json)
            result = j["result"]
            self.assertEqual(AUTH_RESPONSE.REJECT, result["authentication"])
            self.assertFalse(result["value"])

        # The user owns this passkey but it is disabled -> NO_USABLE_TOKEN (consistent with check_token_list;
        # NO_TOKEN is reserved for a user who has no token at all).
        auth_log_entries = assert_authentication_log([AuthEventType.CHALLENGE_TRIGGERED, AuthEventType.NO_USABLE_TOKEN],
                                                     transaction_id=transaction_id)
        assert_authentication_log_entry(auth_log_entries[AuthEventType.CHALLENGE_TRIGGERED],
                                        transaction_id=transaction_id, endpoint='/validate/initialize')
        assert_authentication_log_entry(auth_log_entries[AuthEventType.NO_USABLE_TOKEN], user=self.user,
                                        transaction_id=transaction_id, endpoint='/validate/check',
                                        reason=AuthEventReason.TOKEN_DISABLED,
                                        reasons={serial: AuthEventReason.TOKEN_DISABLED})

        # The response does not name the token, but the audit log does
        audit_entry = self.find_most_recent_audit_entry(action='POST /validate/check')
        self.assertEqual(serial, audit_entry.get("serial"), audit_entry)

        remove_token(serial)

    def _expire_token(self, serial: str) -> None:
        token = get_one_token(serial=serial)
        token.set_validity_period_end((datetime.now(timezone.utc) - timedelta(days=1)).isoformat())
        token.save()

    def _answer_passkey_challenge(self, endpoint: str, challenge: str,
                                  response: dict) -> tuple[Response, str]:
        """Trigger a passkey challenge and answer it at the given endpoint. Returns (response, transaction_id)."""
        passkey_challenge = self._trigger_passkey_challenge(challenge)
        transaction_id = passkey_challenge["transaction_id"]
        data = dict(response)
        data["transaction_id"] = transaction_id
        with self.app.test_request_context(endpoint, method="POST", data=data,
                                           headers={"Origin": self.expected_origin}):
            return self.app.full_dispatch_request(), transaction_id

    def _assert_unusable_token_logged(self, transaction_id: str, serial: str, endpoint: str,
                                      reason: AuthEventReason) -> None:
        auth_log_entries = assert_authentication_log([AuthEventType.CHALLENGE_TRIGGERED,
                                                      AuthEventType.NO_USABLE_TOKEN],
                                                     transaction_id=transaction_id)
        assert_authentication_log_entry(auth_log_entries[AuthEventType.NO_USABLE_TOKEN], user=self.user,
                                        transaction_id=transaction_id, endpoint=endpoint,
                                        reason=reason, reasons={serial: reason})

    def test_19a_passkey_outside_validity_period(self):
        """
        A passkey answered with credential_id is subject to its validity period, like every other token.
        """
        serial = self._enroll_static_passkey()
        self._expire_token(serial)

        res, transaction_id = self._answer_passkey_challenge("/validate/check",
                                                             self.authentication_challenge_no_uv,
                                                             self.authentication_response_no_uv)
        self.assertEqual(200, res.status_code)
        self.assertEqual(AUTH_RESPONSE.REJECT, res.json["result"]["authentication"])
        self.assertFalse(res.json["result"]["value"])
        self._assert_unusable_token_logged(transaction_id, serial, "/validate/check",
                                           AuthEventReason.TOKEN_OUTSIDE_VALIDITY_PERIOD)
        remove_token(serial)

    def test_19a2_revoked_passkey_with_an_elapsed_failcounter_timeout(self):
        """
        A revoked token is also locked, and a locked token refuses the timed failcounter reset. The revocation
        has to be reported before that reset is attempted, or the login ends in an error instead of a refusal.
        """
        serial = self._enroll_static_passkey()
        token = get_one_token(serial=serial)
        token.set_maxfail(3)
        token.set_failcount(3)
        set_privacyidea_config(FAILCOUNTER_CLEAR_TIMEOUT, 1)
        token.write_tokeninfo(FAILCOUNTER_EXCEEDED,
                              (datetime.now(tzlocal()) - timedelta(minutes=30)).strftime(DATE_FORMAT))
        token.revoke()

        try:
            res, transaction_id = self._answer_passkey_challenge("/validate/check",
                                                                 self.authentication_challenge_no_uv,
                                                                 self.authentication_response_no_uv)
            self.assertEqual(200, res.status_code, res.json)
            self.assertEqual(AUTH_RESPONSE.REJECT, res.json["result"]["authentication"])
            self.assertFalse(res.json["result"]["value"])
            self._assert_unusable_token_logged(transaction_id, serial, "/validate/check",
                                               AuthEventReason.TOKEN_REVOKED)
        finally:
            set_privacyidea_config(FAILCOUNTER_CLEAR_TIMEOUT, 0)
            remove_token(serial)

    def test_19b_passkey_outside_validity_period_auth(self):
        """
        The same applies to the WebUI login at /auth.
        """
        serial = self._enroll_static_passkey()
        self._expire_token(serial)

        res, transaction_id = self._answer_passkey_challenge("/auth", self.authentication_challenge_uv,
                                                             self.authentication_response_uv)
        self.assertEqual(200, res.status_code)
        self.assertFalse(res.json["result"]["value"])
        self._assert_unusable_token_logged(transaction_id, serial, "/auth",
                                           AuthEventReason.TOKEN_OUTSIDE_VALIDITY_PERIOD)
        remove_token(serial)

    def test_19c_passkey_past_its_authentication_counter(self):
        """
        A passkey that reached count_auth_max does not authenticate.
        """
        serial = self._enroll_static_passkey()
        token = get_one_token(serial=serial)
        token.set_count_auth_max(1)
        token.set_count_auth(1)
        token.save()

        res, transaction_id = self._answer_passkey_challenge("/validate/check",
                                                             self.authentication_challenge_no_uv,
                                                             self.authentication_response_no_uv)
        self.assertEqual(200, res.status_code)
        self.assertEqual(AUTH_RESPONSE.REJECT, res.json["result"]["authentication"])
        self.assertFalse(res.json["result"]["value"])
        self._assert_unusable_token_logged(transaction_id, serial, "/validate/check",
                                           AuthEventReason.TOKEN_AUTH_COUNTER_EXCEEDED)
        remove_token(serial)

    def test_19d_successful_passkey_login_counts(self):
        """
        A successful passkey login counts toward the authentication counters, so count_auth_success_max is
        reached like it is for every other token type.
        """
        serial = self._enroll_static_passkey()
        token = get_one_token(serial=serial)
        token.set_count_auth_success_max(1)
        token.save()

        first, _ = self._answer_passkey_challenge("/validate/check", self.authentication_challenge_no_uv,
                                                  self.authentication_response_no_uv)
        self.assertTrue(first.json["result"]["value"], first.json)
        self.assertEqual(1, get_one_token(serial=serial).get_count_auth_success())

        second, transaction_id = self._answer_passkey_challenge("/validate/check",
                                                                self.authentication_challenge_uv,
                                                                self.authentication_response_uv)
        self.assertFalse(second.json["result"]["value"], second.json)
        self._assert_unusable_token_logged(transaction_id, serial, "/validate/check",
                                           AuthEventReason.TOKEN_AUTH_COUNTER_EXCEEDED)
        remove_token(serial)

    def test_20_disabled_passkey_auth(self):
        """
        Disabled passkeys should not be usable for authentication
        """
        serial = self._enroll_static_passkey()
        with self.app.test_request_context('/token/disable', method='POST',
                                           data={"serial": serial},
                                           headers={"Authorization": self.at}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res.json)
            self.assertIn("result", res.json)
            self.assertIn("status", res.json["result"])

        passkey_challenge = self._trigger_passkey_challenge(self.authentication_challenge_no_uv)
        self.assertIn("user_verification", passkey_challenge)
        # By default, user_verification is preferred
        self.assertEqual("preferred", passkey_challenge["user_verification"])

        transaction_id = passkey_challenge["transaction_id"]
        # Answer the challenge
        data = self.authentication_response_no_uv
        data["transaction_id"] = transaction_id
        with self.app.test_request_context('/auth', method='POST',
                                           data=data,
                                           headers={"Origin": self.expected_origin}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code)
            j = res.json
            detail = j["detail"]
            self.assertIn("message", detail)
            # Failed authentications should not return the username
            self.assertNotIn("username", detail)
            # I also do not need to tell you the serial if the token is disabled
            self.assertNotIn("serial", detail)
            self.assertNotIn("auth_items", res.json)
            result = j["result"]
            self.assertEqual(AUTH_RESPONSE.REJECT, result["authentication"])
            self.assertFalse(result["value"])
        # A disabled token on /auth is an owned-but-unusable token -> NO_USABLE_TOKEN (not NO_TOKEN).
        auth_log_entries = assert_authentication_log([AuthEventType.CHALLENGE_TRIGGERED, AuthEventType.NO_USABLE_TOKEN],
                                                     transaction_id=transaction_id)
        assert_authentication_log_entry(auth_log_entries[AuthEventType.CHALLENGE_TRIGGERED],
                                        transaction_id=transaction_id, endpoint='/validate/initialize')
        assert_authentication_log_entry(auth_log_entries[AuthEventType.NO_USABLE_TOKEN], user=self.user,
                                        transaction_id=transaction_id, endpoint='/auth',
                                        reason=AuthEventReason.TOKEN_DISABLED,
                                        reasons={serial: AuthEventReason.TOKEN_DISABLED})

        remove_token(serial)

    def test_21_disabled_token_type(self):
        """
        The 'disable_token_type' policy will disable passkey, both for initialize and check.
        """
        self.set_policy_with_cleanup("disable_passkey", scope=SCOPE.AUTH,
                                     action=f"{PolicyAction.DISABLED_TOKEN_TYPES}=passkey")
        serial = self._enroll_static_passkey()

        # /validate/initialize will not allow passkey
        with self.app.test_request_context('/validate/initialize', method='POST', data={"type": "passkey"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(403, res.status_code)
            self.assertIn("result", res.json)
            self.assertIn("status", res.json["result"])
            result = res.json["result"]
            self.assertIn("error", result)
            self.assertEqual(303, result["error"]["code"])
            self.assertEqual("The authentication method is not available.", result["error"]["message"])

        # /validate/check will not allow passkey even if a challenge exists
        delete_policy("disable_passkey")  # Temporarily enable to trigger challenge
        passkey_challenge = self._trigger_passkey_challenge(self.authentication_challenge_no_uv)
        self.set_policy_with_cleanup("disable_passkey", scope=SCOPE.AUTH,
                                     action=f"{PolicyAction.DISABLED_TOKEN_TYPES}=passkey")  # Re-enable policy
        transaction_id = passkey_challenge["transaction_id"]
        data = self.authentication_response_no_uv
        data["transaction_id"] = transaction_id
        with self.app.test_request_context('/validate/check', method='POST',
                                           data=data,
                                           headers={"Origin": self.expected_origin}):
            res = self.app.full_dispatch_request()
            self.assertEqual(403, res.status_code)
            self.assertIn("result", res.json)
            self.assertIn("status", res.json["result"])
            result = res.json["result"]
            self.assertIn("error", result)
            self.assertEqual(303, result["error"]["code"])
            self.assertEqual("The authentication method is not available.", result["error"]["message"])
        # The challenge was triggered; the answer is blocked by policy before a token outcome
        auth_log_entries = assert_authentication_log([AuthEventType.CHALLENGE_TRIGGERED, AuthEventType.NO_USABLE_TOKEN],
                                                     transaction_id=transaction_id)
        assert_authentication_log_entry(auth_log_entries[AuthEventType.CHALLENGE_TRIGGERED],
                                        transaction_id=transaction_id, endpoint='/validate/initialize')
        # The policy check now runs after the credential_id resolved the token, so the owner is known
        # and recorded on the row that says why the answer was refused.
        assert_authentication_log_entry(auth_log_entries[AuthEventType.NO_USABLE_TOKEN], user=self.user,
                                        transaction_id=transaction_id, endpoint='/validate/check',
                                        reason=AuthEventReason.TOKEN_TYPE_DISABLED,
                                        reasons={serial: AuthEventReason.TOKEN_TYPE_DISABLED})

        remove_token(serial)

    def test_22_auth_fail_missing_challenge(self):
        """
        On /auth, answering with a transaction_id that has no challenge makes verification
        raise (challenge not found), which propagates as a failure and is logged as a failed challenge answer.
        A request without any transaction_id is malformed and leaves no authentication-log row.
        """
        serial = self._enroll_static_passkey()
        clear_authentication_log()
        transaction_id = "passkey-auth-missing-challenge"
        data = {**self.authentication_response_uv, "transaction_id": transaction_id}
        with self.app.test_request_context('/auth', method='POST', data=data,
                                           headers={"Origin": self.expected_origin}):
            res = self.app.full_dispatch_request()
            self.assertNotEqual(200, res.status_code, res.json)

        with self.app.test_request_context('/auth', method='POST', data=dict(self.authentication_response_uv),
                                           headers={"Origin": self.expected_origin}):
            res = self.app.full_dispatch_request()
            self.assertEqual(400, res.status_code, res.json)

        auth_log_entries = assert_authentication_log([AuthEventType.CHALLENGE_ANSWERED_FAIL])
        assert_authentication_log_entry(auth_log_entries[AuthEventType.CHALLENGE_ANSWERED_FAIL], user=self.user,
                                        serials={serial}, transaction_id=transaction_id, endpoint='/auth',
                                        reason=AuthEventReason.CHALLENGE_UNKNOWN_TRANSACTION,
                                        reasons={serial: AuthEventReason.CHALLENGE_UNKNOWN_TRANSACTION})
        remove_token(serial)

    def test_22_reset_all_user_tokens(self):
        """
        A successful passkey authentication must reset the failcounter of all the
        user's tokens when the reset_all_user_tokens policy is set. Passkey auth
        does not pass through check_token_list, so this is handled explicitly in
        _handle_fido2_auth.
        """
        serial = self._enroll_static_passkey()
        # A second token of the same user with a raised failcounter
        other_token = init_token({"type": "spass", "pin": "test"}, user=self.user)
        other_token.inc_failcount()
        other_token.inc_failcount()
        self.assertEqual(2, other_token.token.failcount)

        self.set_policy_with_cleanup("reset_all", scope=SCOPE.AUTH,
                                     action=PolicyAction.RESETALLTOKENS)

        passkey_challenge = self._trigger_passkey_challenge(self.authentication_challenge_no_uv)
        transaction_id = passkey_challenge["transaction_id"]
        data = self.authentication_response_no_uv
        data["transaction_id"] = transaction_id
        with self.app.test_request_context('/validate/check', method='POST',
                                           data=data,
                                           headers={"Origin": self.expected_origin}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code)
            self._assert_result_value_true(res.json)

        # The failcounter of the other token must have been reset
        self.assertEqual(0, get_one_token(serial=other_token.get_serial()).token.failcount)

        remove_token(serial)
        remove_token(other_token.get_serial())

    def test_23_reset_all_user_tokens_not_set(self):
        """
        Without the reset_all_user_tokens policy, a successful passkey
        authentication must not touch the failcounter of the user's other tokens.
        """
        serial = self._enroll_static_passkey()
        other_token = init_token({"type": "spass", "pin": "test"}, user=self.user)
        other_token.inc_failcount()
        other_token.inc_failcount()
        self.assertEqual(2, other_token.token.failcount)

        passkey_challenge = self._trigger_passkey_challenge(self.authentication_challenge_no_uv)
        transaction_id = passkey_challenge["transaction_id"]
        data = self.authentication_response_no_uv
        data["transaction_id"] = transaction_id
        with self.app.test_request_context('/validate/check', method='POST',
                                           data=data,
                                           headers={"Origin": self.expected_origin}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code)
            self._assert_result_value_true(res.json)

        # The failcounter of the other token must be unchanged
        self.assertEqual(2, get_one_token(serial=other_token.get_serial()).token.failcount)

        remove_token(serial)
        remove_token(other_token.get_serial())

    def test_24_auth_reset_all_user_tokens(self):
        """
        A successful passkey login via /auth must reset the failcounter of all
        the user's tokens when the reset_all_user_tokens policy is set. The /auth
        passkey path uses verify_fido2_challenge directly and does not pass through
        check_token_list, so this is handled explicitly in get_auth_token.
        """
        serial = self._enroll_static_passkey()
        other_token = init_token({"type": "spass", "pin": "test"}, user=self.user)
        other_token.inc_failcount()
        other_token.inc_failcount()
        self.assertEqual(2, other_token.token.failcount)

        self.set_policy_with_cleanup("reset_all", scope=SCOPE.AUTH,
                                     action=PolicyAction.RESETALLTOKENS)

        passkey_challenge = self._trigger_passkey_challenge(self.authentication_challenge_uv)
        transaction_id = passkey_challenge["transaction_id"]
        data = self.authentication_response_uv
        data["transaction_id"] = transaction_id
        with self.app.test_request_context('/auth', method='POST',
                                           data=data,
                                           headers={"Origin": self.expected_origin}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res.json)
            self.assertTrue(res.json["result"]["status"])
            self.assertTrue(res.json["result"]["value"]["token"])

        # The failcounter of the other token must have been reset
        self.assertEqual(0, get_one_token(serial=other_token.get_serial()).token.failcount)

        remove_token(serial)
        remove_token(other_token.get_serial())

    def test_25_auth_reset_all_user_tokens_not_set(self):
        """
        Without the reset_all_user_tokens policy, a successful passkey login via
        /auth must not touch the failcounter of the user's other tokens.
        """
        serial = self._enroll_static_passkey()
        other_token = init_token({"type": "spass", "pin": "test"}, user=self.user)
        other_token.inc_failcount()
        other_token.inc_failcount()
        self.assertEqual(2, other_token.token.failcount)

        passkey_challenge = self._trigger_passkey_challenge(self.authentication_challenge_uv)
        transaction_id = passkey_challenge["transaction_id"]
        data = self.authentication_response_uv
        data["transaction_id"] = transaction_id
        with self.app.test_request_context('/auth', method='POST',
                                           data=data,
                                           headers={"Origin": self.expected_origin}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res.json)
            self.assertTrue(res.json["result"]["status"])

        # The failcounter of the other token must be unchanged
        self.assertEqual(2, get_one_token(serial=other_token.get_serial()).token.failcount)

        remove_token(serial)
        remove_token(other_token.get_serial())

    def test_26_authenticate_restrict_authenticator_device_type_scoped_to_realm(self):
        """
        A SCOPE.AUTH passkey_allowed_authenticator_device_types policy scoped to the token owner's realm must
        still be enforced on the usernameless/discoverable login path, where the request never contains a user
        parameter and the owner is only known once the credential_id resolves to a token.
        """
        self.set_policy_with_cleanup("restrict_device_type", scope=SCOPE.AUTH, realm=self.realm1,
                                     action=f"{PasskeyAction.AllowedAuthenticatorDeviceTypes}=multi_device")
        serial = self._enroll_static_passkey()

        passkey_challenge = self._trigger_passkey_challenge(self.authentication_challenge_no_uv)
        transaction_id = passkey_challenge["transaction_id"]
        data = self.authentication_response_no_uv
        data["transaction_id"] = transaction_id
        self.assertNotIn("user", data)
        with self.app.test_request_context('/validate/check', method='POST',
                                           data=data,
                                           headers={"Origin": self.expected_origin}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code)
            self.assertTrue(res.json["result"]["status"])
            # The enrolled fixture credential is single_device, so the realm-scoped restriction to
            # multi_device must reject it, even though the request never named a user.
            self.assertFalse(res.json["result"]["value"])
            self.assertEqual(AUTH_RESPONSE.REJECT, res.json["result"]["authentication"])

        remove_token(serial)

    def test_27_disabled_token_type_scoped_to_realm(self):
        """
        A SCOPE.AUTH disabled_token_types policy scoped to the token owner's realm must still be enforced on
        the usernameless/discoverable login path, where the request never contains a user parameter and the
        owner is only known once the credential_id resolves to a token.
        """
        self.set_policy_with_cleanup("disable_passkey", scope=SCOPE.AUTH, realm=self.realm1,
                                     action=f"{PolicyAction.DISABLED_TOKEN_TYPES}=passkey")
        serial = self._enroll_static_passkey()

        delete_policy("disable_passkey")  # Temporarily disable to allow triggering a challenge
        passkey_challenge = self._trigger_passkey_challenge(self.authentication_challenge_no_uv)
        self.set_policy_with_cleanup("disable_passkey", scope=SCOPE.AUTH, realm=self.realm1,
                                     action=f"{PolicyAction.DISABLED_TOKEN_TYPES}=passkey")  # Re-enable
        transaction_id = passkey_challenge["transaction_id"]
        data = self.authentication_response_no_uv
        data["transaction_id"] = transaction_id
        self.assertNotIn("user", data)
        with self.app.test_request_context('/validate/check', method='POST',
                                           data=data,
                                           headers={"Origin": self.expected_origin}):
            res = self.app.full_dispatch_request()
            self.assertEqual(403, res.status_code)
            result = res.json["result"]
            self.assertIn("error", result)
            self.assertEqual(303, result["error"]["code"])
            self.assertEqual("The authentication method is not available.", result["error"]["message"])

        remove_token(serial)

    def test_27a_api_key_scoped_to_realm(self):
        """
        An api_key_required policy scoped to the token owner's realm applies to the usernameless login.
        """
        serial = self._enroll_static_passkey()
        self.addCleanup(remove_token, serial)
        self.set_policy_with_cleanup("api_key_realm1", scope=SCOPE.AUTHZ, realm=self.realm1,
                                     action=PolicyAction.APIKEY)
        data = self.authentication_response_no_uv
        data["transaction_id"] = self._trigger_passkey_challenge(self.authentication_challenge_no_uv)["transaction_id"]
        with self.app.test_request_context('/validate/check', method='POST', data=data,
                                           headers={"Origin": self.expected_origin}):
            res = self.app.full_dispatch_request()
            self.assertEqual(403, res.status_code, res.json)
            self.assertEqual("No valid API key was passed.", res.json["result"]["error"]["message"], res.json)

        api_key = jwt.encode({"role": ROLE.VALIDATE, "exp": datetime.now(timezone.utc) + timedelta(hours=1)},
                             self.app.secret_key)
        with self.app.test_request_context('/validate/check', method='POST', data=data,
                                           headers={"Origin": self.expected_origin, "Authorization": api_key}):
            res = self.app.full_dispatch_request()
            self._assert_result_value_true(res.json)

    def _passkey_answer(self, signature: str | None = None) -> tuple[Response, str]:
        """
        A usernameless login with the passkey of self.passkey_serial. Returns the response and the transaction id.
        """
        token = get_one_token(serial=self.passkey_serial)
        token.write_tokeninfo("sign_count", 0)
        data = dict(self.authentication_response_no_uv)
        data["transaction_id"] = self._trigger_passkey_challenge(self.authentication_challenge_no_uv)["transaction_id"]
        if signature:
            data["signature"] = signature
        with self.app.test_request_context('/validate/check', method='POST', data=data,
                                           headers={"Origin": self.expected_origin}):
            return self.app.full_dispatch_request(), data["transaction_id"]

    def test_27b_auth_max_fail_on_usernameless_login(self):
        """
        auth_max_fail applies to the usernameless login, and its failed answers count.
        """
        self.passkey_serial = self._enroll_static_passkey()
        self.addCleanup(remove_token, self.passkey_serial)
        self.set_policy_with_cleanup("max_fail", scope=SCOPE.AUTHZ, action=f"{PolicyAction.AUTHMAXFAIL}=1/1m")
        self.app_context.g.audit_object.clear()

        res, _ = self._passkey_answer(signature="wrong_signature")
        self.assertEqual(200, res.status_code, res.json)
        self.assertFalse(res.json["result"]["value"], res.json)

        res, transaction_id = self._passkey_answer()
        self.assertEqual(200, res.status_code, res.json)
        self.assertEqual("REJECT", res.json["result"]["authentication"], res.json)
        self.assertEqual("Only 1 failed authentications per 0:01:00 allowed.", res.json["detail"]["message"],
                         res.json)
        auth_log_entries = assert_authentication_log([AuthEventType.CHALLENGE_TRIGGERED, AuthEventType.NOT_AUTHORIZED],
                                                     transaction_id=transaction_id)
        assert_authentication_log_entry(auth_log_entries[AuthEventType.NOT_AUTHORIZED], user=self.user,
                                        serials={self.passkey_serial}, transaction_id=transaction_id,
                                        endpoint='/validate/check', reason=AuthEventReason.AUTH_MAX_FAIL)

    def test_27c_auth_max_success_on_usernameless_login(self):
        self.passkey_serial = self._enroll_static_passkey()
        self.addCleanup(remove_token, self.passkey_serial)
        self.set_policy_with_cleanup("max_success", scope=SCOPE.AUTHZ, action=f"{PolicyAction.AUTHMAXSUCCESS}=1/1m")
        self.app_context.g.audit_object.clear()

        self._assert_result_value_true(self._passkey_answer()[0].json)

        res, _ = self._passkey_answer()
        self.assertEqual(200, res.status_code, res.json)
        self.assertEqual("REJECT", res.json["result"]["authentication"], res.json)
        self.assertEqual("Only 1 successful authentications per 0:01:00 allowed.", res.json["detail"]["message"],
                         res.json)

    def test_27d_auth_max_fail_on_enroll_via_multichallenge(self):
        """
        auth_max_fail applies to the registration that completes an enroll_via_multichallenge login.
        """
        spass_token = init_token({"type": "spass", "pin": "1"}, self.user)
        self.addCleanup(remove_token, spass_token.get_serial())
        self.set_policy_with_cleanup("enroll_passkey", scope=SCOPE.AUTH, action="enroll_via_multichallenge=PASSKEY")
        self.set_policy_with_cleanup("max_fail", scope=SCOPE.AUTHZ, action=f"{PolicyAction.AUTHMAXFAIL}=1/1m")
        self.app_context.g.audit_object.clear()
        with patch('privacyidea.lib.fido2.challenge.get_fido2_nonce') as get_nonce:
            get_nonce.return_value = self.registration_challenge
            with self.app.test_request_context('/validate/check', method='POST',
                                               data={"user": self.user.login, "pass": "1"}):
                res = self.app.full_dispatch_request()
                self.assertEqual("CHALLENGE", res.json["result"]["authentication"], res.json)
                passkey_serial = res.json["detail"]["serial"]
                transaction_id = res.json["detail"]["multi_challenge"][0]["transaction_id"]
        self.addCleanup(remove_token, passkey_serial)
        # A failed authentication after the enrollment started
        with self.app.test_request_context('/validate/check', method='POST',
                                           data={"user": self.user.login, "pass": "2"}):
            self.assertFalse(self.app.full_dispatch_request().json["result"]["value"])

        data = {
            "attestationObject": self.registration_attestation,
            "clientDataJSON": self.registration_client_data,
            "credential_id": self.credential_id,
            "rawId": self.credential_id,
            "authenticatorAttachment": self.authenticator_attachment,
            FIDO2PolicyAction.RELYING_PARTY_ID: self.rp_id,
            "transaction_id": transaction_id,
            "type": "passkey",
            "user": self.user.login,
            "realm": self.user.realm,
            "serial": passkey_serial
        }
        with self.app.test_request_context('/validate/check', method='POST', data=data, headers=self.pk_headers):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res.json)
            self.assertEqual("REJECT", res.json["result"]["authentication"], res.json)
            self.assertEqual("Only 1 failed authentications per 0:01:00 allowed.", res.json["detail"]["message"],
                             res.json)

    def test_28_locked_owner_rejected_before_token_work(self):
        """A locked passkey owner is rejected at /validate/check by the
        conditional-access pre-check. The request is username-less, so the owner is
        resolved from the credential_id before any token work runs — closing the
        credential/serial lock-evasion gap. Generic failure to the client, and the log
        records the lock as the reason rather than a passkey outcome."""
        serial = self._enroll_static_passkey()
        self._lock_user_for()
        clear_authentication_log()
        try:
            with self.app.test_request_context('/validate/check', method='POST',
                                               data={"credential_id": self.credential_id,
                                                     "transaction_id": "1" * 20},
                                               headers={"Origin": self.expected_origin}):
                res = self.app.full_dispatch_request()
                self.assertEqual(200, res.status_code, res.json)
                self.assertFalse(res.json["result"]["value"], res.json)
                # Generic reject: the detail says what any failed authentication says and nothing more. Not an
                # empty detail - that would be a tell in itself, since every other failure carries one.
                self.assertEqual(str(GENERIC_AUTH_FAILURE), res.json["detail"]["message"], res.json)
                self.assertNotIn("passkey", res.json["detail"], res.json)
            # The rejection classifies the request: this row is the only place an admin can see why it failed, since
            # no token work ran to log an outcome of its own.
            self.assertListEqual([AuthEventType.USER_LOCKED],
                                 [entry.event_type for entry in get_authentication_logs()])
        finally:
            self._clear()
            remove_token(serial)

    def test_28a_locked_owner_rejected_at_auth_before_token_work(self):
        """
        The /auth half of test_28. The two endpoints resolve a username-less
        passkey request by different code: /validate/check through the gate's own identity resolver, /auth in
        before_request, which has already put the owner on request.User by the time the login gate runs. A lock
        enforced on one therefore proves nothing about the other, and this is the endpoint a browser actually
        logs in through.
        """
        serial = self._enroll_static_passkey()
        passkey_challenge = self._trigger_passkey_challenge(self.authentication_challenge_uv)
        data = dict(self.authentication_response_uv)
        data["transaction_id"] = passkey_challenge["transaction_id"]
        self.assertNotIn("user", data)
        self._lock_user_for()
        clear_authentication_log()
        try:
            with self.app.test_request_context('/auth', method='POST', data=data,
                                               headers={"Origin": self.expected_origin}):
                res = self.app.full_dispatch_request()
                self.assertEqual(401, res.status_code, res.json)
            # The rejection classifies the login, which is the only place an admin can see why a request that
            # never named a user was turned away.
            self.assertListEqual([AuthEventType.USER_LOCKED],
                                 [entry.event_type for entry in get_authentication_logs()])
        finally:
            self._clear()
            remove_token(serial)

    def test_29_restrict_authenticator_device_type_scoped_to_realm_on_auth(self):
        """
        The same realm-scoped SCOPE.AUTH restriction as test_26, but for the WebUI login endpoint. /auth
        resolves the credential_id to its owner in before_request, which runs before the prepolicies, so
        unlike /validate/check it needs no second policy evaluation. If that ordering ever changed, the
        restriction would silently downgrade to matching only unscoped policies.
        """
        self.set_policy_with_cleanup("restrict_device_type", scope=SCOPE.AUTH, realm=self.realm1,
                                     action=f"{PasskeyAction.AllowedAuthenticatorDeviceTypes}=multi_device")
        serial = self._enroll_static_passkey()

        passkey_challenge = self._trigger_passkey_challenge(self.authentication_challenge_uv)
        data = self.authentication_response_uv
        data["transaction_id"] = passkey_challenge["transaction_id"]
        self.assertNotIn("user", data)
        with self.app.test_request_context('/auth', method='POST',
                                           data=data,
                                           headers={"Origin": self.expected_origin}):
            res = self.app.full_dispatch_request()
            # The enrolled fixture credential is single_device, so the realm-scoped restriction to
            # multi_device must refuse the login, even though the request never named a user.
            self._verify_auth_fail_with_error(res, 4031)

        remove_token(serial)

    def test_30_disabled_token_type_on_auth(self):
        """
        The same disabled_token_types policy as test_21, at the WebUI login endpoint. /auth refuses the answer
        before any token work, and the row says which type was turned off - the only place an admin can see why a
        login that never named a user failed.
        """
        serial = self._enroll_static_passkey()
        passkey_challenge = self._trigger_passkey_challenge(self.authentication_challenge_no_uv)
        transaction_id = passkey_challenge["transaction_id"]
        self.set_policy_with_cleanup("disable_passkey_auth", scope=SCOPE.AUTH,
                                     action=f"{PolicyAction.DISABLED_TOKEN_TYPES}=passkey")
        data = self.authentication_response_no_uv
        data["transaction_id"] = transaction_id
        with self.app.test_request_context('/auth', method='POST',
                                           data=data,
                                           headers={"Origin": self.expected_origin}):
            res = self.app.full_dispatch_request()
            self._verify_auth_fail_with_error(res, 4031)

        # No token was usable for this login, and the type is why: NO_TOKEN rather than NO_USABLE_TOKEN, since the
        # type was turned off rather than this particular token.
        auth_log_entries = assert_authentication_log([AuthEventType.CHALLENGE_TRIGGERED, AuthEventType.NO_TOKEN],
                                                     transaction_id=transaction_id)
        assert_authentication_log_entry(auth_log_entries[AuthEventType.CHALLENGE_TRIGGERED],
                                        transaction_id=transaction_id, endpoint='/validate/initialize')
        assert_authentication_log_entry(auth_log_entries[AuthEventType.NO_TOKEN], user=self.user,
                                        transaction_id=transaction_id, endpoint='/auth',
                                        reason=AuthEventReason.TOKEN_TYPE_DISABLED,
                                        reasons={serial: AuthEventReason.TOKEN_TYPE_DISABLED})

        remove_token(serial)


    def test_31_auth_requires_uv_for_initialize_challenge(self):
        """
        A challenge from /validate/initialize is answered with the passkey alone. Without any policy, /auth refuses
        an assertion without user verification, while /validate/check accepts it, because there the policy default
        "preferred" applies.
        """
        serial = self._enroll_static_passkey()
        passkey_challenge = self._trigger_passkey_challenge(self.authentication_challenge_no_uv)
        self.assertEqual("preferred", passkey_challenge["user_verification"])
        transaction_id = passkey_challenge["transaction_id"]
        data = dict(self.authentication_response_no_uv)
        data["transaction_id"] = transaction_id
        with self.app.test_request_context('/auth', method='POST', data=data,
                                           headers={"Origin": self.expected_origin}):
            res = self.app.full_dispatch_request()
            self._verify_auth_fail_with_error(res, 4031)
        auth_log_entries = assert_authentication_log(
            [AuthEventType.CHALLENGE_TRIGGERED, AuthEventType.CHALLENGE_ANSWERED_FAIL], transaction_id=transaction_id)
        assert_authentication_log_entry(auth_log_entries[AuthEventType.CHALLENGE_ANSWERED_FAIL], user=self.user,
                                        serials={serial}, transaction_id=transaction_id, endpoint='/auth',
                                        reason=AuthEventReason.USER_VERIFICATION_MISSING,
                                        reasons={serial: AuthEventReason.USER_VERIFICATION_MISSING})

        # The challenge was not used up, and /validate/check accepts the same assertion
        with self.app.test_request_context('/validate/check', method='POST', data=data,
                                           headers={"Origin": self.expected_origin}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res.json)
            self.assertEqual(AUTH_RESPONSE.ACCEPT, res.json["result"]["authentication"], res.json)
        remove_token(serial)

    def test_32_validate_check_rejects_passkey_of_other_user(self):
        """
        A request that names a user is rejected when the passkey belongs to someone else. The failure is logged for
        the named user. Naming the owner of the passkey succeeds.
        """
        serial = self._enroll_static_passkey()
        other_user = User(login="cornelius", realm=self.realm1)
        passkey_challenge = self._trigger_passkey_challenge(self.authentication_challenge_no_uv)
        transaction_id = passkey_challenge["transaction_id"]
        data = dict(self.authentication_response_no_uv)
        data.update({"transaction_id": transaction_id, "user": other_user.login, "realm": self.realm1})
        with self.app.test_request_context('/validate/check', method='POST', data=data,
                                           headers={"Origin": self.expected_origin}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res.json)
            result = res.json["result"]
            self.assertFalse(result["value"], res.json)
            self.assertEqual(AUTH_RESPONSE.REJECT, result["authentication"], res.json)
            self.assertNotIn("username", res.json["detail"], res.json)
        auth_log_entries = assert_authentication_log([AuthEventType.CHALLENGE_TRIGGERED, AuthEventType.NO_TOKEN],
                                                     transaction_id=transaction_id)
        assert_authentication_log_entry(auth_log_entries[AuthEventType.NO_TOKEN], user=other_user,
                                        serials={serial}, transaction_id=transaction_id,
                                        endpoint='/validate/check')

        # The same serial in the request does not change the result
        data["serial"] = serial
        with self.app.test_request_context('/validate/check', method='POST', data=data,
                                           headers={"Origin": self.expected_origin}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res.json)
            self.assertEqual(AUTH_RESPONSE.REJECT, res.json["result"]["authentication"], res.json)

        data.pop("serial")
        data["user"] = self.user.login
        with self.app.test_request_context('/validate/check', method='POST', data=data,
                                           headers={"Origin": self.expected_origin}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res.json)
            self.assertEqual(AUTH_RESPONSE.ACCEPT, res.json["result"]["authentication"], res.json)
            self.assertEqual(self.user.login, res.json["detail"]["username"], res.json)
        remove_token(serial)

    def test_33_auth_rejects_passkey_of_other_user(self):
        """
        /auth with a username only accepts a passkey of that user; without a username, the owner is logged in.
        """
        serial = self._enroll_static_passkey()
        passkey_challenge = self._trigger_passkey_challenge(self.authentication_challenge_uv)
        transaction_id = passkey_challenge["transaction_id"]
        data = dict(self.authentication_response_uv)
        data.update({"transaction_id": transaction_id, "username": "cornelius"})
        with self.app.test_request_context('/auth', method='POST', data=data,
                                           headers={"Origin": self.expected_origin}):
            res = self.app.full_dispatch_request()
            self._verify_auth_fail_with_error(res, 4031)
        auth_log_entries = assert_authentication_log([AuthEventType.CHALLENGE_TRIGGERED, AuthEventType.NO_TOKEN],
                                                     transaction_id=transaction_id)
        assert_authentication_log_entry(auth_log_entries[AuthEventType.NO_TOKEN],
                                        user=User(login="cornelius", realm=self.realm1), serials={serial},
                                        transaction_id=transaction_id, endpoint='/auth')

        data["username"] = self.user.login
        with self.app.test_request_context('/auth', method='POST', data=data,
                                           headers={"Origin": self.expected_origin}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res.json)
            self.assertEqual(self.user.login, res.json["result"]["value"]["username"], res.json)
        remove_token(serial)

    def test_33b_auth_passkey_of_named_user_with_failing_user_store(self):
        """
        Whether the passkey belongs to the named user can not be told while the user store fails to look the user up.
        The login is refused and logged as a failing user store, not as a token of somebody else.
        """
        serial = self._enroll_static_passkey()
        passkey_challenge = self._trigger_passkey_challenge(self.authentication_challenge_uv)
        transaction_id = passkey_challenge["transaction_id"]
        data = dict(self.authentication_response_uv)
        # A login name the user store does not know, so that the expected row can be built while it answers
        data.update({"transaction_id": transaction_id, "username": "doesnotexist", "realm": self.realm1.upper()})
        with patch("privacyidea.lib.resolvers.PasswdIdResolver.IdResolver.getUserId",
                   side_effect=ResolverError("The user store is not available")):
            with self.app.test_request_context('/auth', method='POST', data=data,
                                               headers={"Origin": self.expected_origin}):
                res = self.app.full_dispatch_request()
                self._verify_auth_fail_with_error(res, 4031)
        auth_log_entries = assert_authentication_log(
            [AuthEventType.CHALLENGE_TRIGGERED, AuthEventType.USER_STORE_UNAVAILABLE], transaction_id=transaction_id)
        assert_authentication_log_entry(auth_log_entries[AuthEventType.USER_STORE_UNAVAILABLE],
                                        user=User(login="doesnotexist", realm=self.realm1),
                                        transaction_id=transaction_id, endpoint='/auth')
        remove_token(serial)

    def test_33c_passkey_without_username_with_failing_user_store(self):
        """
        A passkey login without a username is for the token owner. If the user store fails to look the owner up, the
        login is refused and logged, also if the user store answers again later in the request.
        """
        original_get_username = PasswdIdResolver.getUsername
        for endpoint, mode in itertools.product(["/validate/check", "/auth"], ["always", "once"]):
            serial = self._enroll_static_passkey()
            transaction_id = self._trigger_passkey_challenge(self.authentication_challenge_uv)["transaction_id"]
            data = dict(self.authentication_response_uv)
            data["transaction_id"] = transaction_id
            lookups = []

            def get_username(resolver: PasswdIdResolver, user_id: str) -> str:
                lookups.append(user_id)
                if mode == "always" or len(lookups) == 1:
                    raise ResolverError("The user store is not available")
                return original_get_username(resolver, user_id)

            # The user cache would answer for the user store
            flush_user_cache()
            with patch.object(PasswdIdResolver, "getUsername", get_username):
                with self.app.test_request_context(endpoint, method='POST', data=data,
                                                   headers={"Origin": self.expected_origin}):
                    res = self.app.full_dispatch_request()
            if endpoint == "/auth":
                self._verify_auth_fail_with_error(res, 4031)
            else:
                self.assertEqual(400, res.status_code, res.json)
                self.assertEqual(907, res.json["result"]["error"]["code"], res.json)
            # /validate refuses in the conditional access pre-check, before the answer is shown to continue the
            # challenge, so its row starts an attempt of its own
            auth_log_entries = assert_authentication_log(
                [AuthEventType.CHALLENGE_TRIGGERED, AuthEventType.USER_STORE_UNAVAILABLE],
                transaction_id=transaction_id, same_attempt=endpoint == "/auth")
            # The authentication log looks the owner of the serial up itself, which succeeds once the user store
            # answers again
            assert_authentication_log_entry(auth_log_entries[AuthEventType.USER_STORE_UNAVAILABLE],
                                            user=self.user if mode == "once" else None, serials={serial},
                                            transaction_id=transaction_id, endpoint=endpoint)
            remove_token(serial)

    def test_33d_auth_passkey_without_username_user_store_fails_after_verification(self):
        """
        The owner of the passkey is looked up, the passkey is verified, and the user store fails on the lookup of the
        user the session would act as. The login is refused and logged as a failing user store.
        """
        serial = self._enroll_static_passkey()
        transaction_id = self._trigger_passkey_challenge(self.authentication_challenge_uv)["transaction_id"]
        data = dict(self.authentication_response_uv)
        data["transaction_id"] = transaction_id
        # The owner is looked up by user ID, the session user by login name. The user cache would answer for both.
        flush_user_cache()
        with patch.object(PasswdIdResolver, "getUserId", side_effect=ResolverError("The user store is not available")):
            with self.app.test_request_context('/auth', method='POST', data=data,
                                               headers={"Origin": self.expected_origin}):
                res = self.app.full_dispatch_request()
        self.assertEqual(400, res.status_code, res.json)
        self.assertEqual(907, res.json["result"]["error"]["code"], res.json)
        auth_log_entries = assert_authentication_log(
            [AuthEventType.CHALLENGE_TRIGGERED, AuthEventType.USER_STORE_UNAVAILABLE], transaction_id=transaction_id)
        assert_authentication_log_entry(auth_log_entries[AuthEventType.USER_STORE_UNAVAILABLE], user=self.user,
                                        transaction_id=transaction_id, endpoint='/auth')
        remove_token(serial)

    def test_34_auth_requires_uv_for_challenge_bound_to_passkey(self):
        """
        A passkey answering a challenge that was triggered with the user and PIN also has to verify the user at /auth.
        """
        serial = self._enroll_static_passkey()
        transaction_id = self._trigger_passkey_challenge_with_pin(self.authentication_challenge_no_uv)
        data = dict(self.authentication_response_no_uv)
        data["transaction_id"] = transaction_id
        with self.app.test_request_context('/auth', method='POST', data=data,
                                           headers={"Origin": self.expected_origin}):
            res = self.app.full_dispatch_request()
            self._verify_auth_fail_with_error(res, 4031)

        transaction_id = self._trigger_passkey_challenge_with_pin(self.authentication_challenge_uv)
        data = dict(self.authentication_response_uv)
        data["transaction_id"] = transaction_id
        with self.app.test_request_context('/auth', method='POST', data=data,
                                           headers={"Origin": self.expected_origin}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res.json)
            self.assertEqual(self.user.login, res.json["result"]["value"]["username"], res.json)
        remove_token(serial)

    def test_35_locked_owner_rejected_when_request_has_only_a_realm(self):
        """
        A username-less passkey request that carries a realm is gated on the owner of the passkey, not on a user
        without a login name.
        """
        serial = self._enroll_static_passkey()
        self._lock_user_for()
        clear_authentication_log()
        try:
            with self.app.test_request_context('/validate/check', method='POST',
                                               data={"credential_id": self.credential_id,
                                                     "transaction_id": "1" * 20,
                                                     "realm": self.realm1},
                                               headers={"Origin": self.expected_origin}):
                res = self.app.full_dispatch_request()
                self.assertEqual(200, res.status_code, res.json)
                self.assertFalse(res.json["result"]["value"], res.json)
            self.assertListEqual([AuthEventType.USER_LOCKED],
                                 [entry.event_type for entry in get_authentication_logs()])
        finally:
            self._clear()
            remove_token(serial)

    def test_36_validate_check_rejects_user_that_does_not_resolve(self):
        """
        A request that names a user who cannot be found, for example the user label of the passkey instead of the
        login name, is rejected. The passkey owner is not authenticated in place of the named user.
        """
        serial = self._enroll_static_passkey()
        passkey_challenge = self._trigger_passkey_challenge(self.authentication_challenge_no_uv)
        transaction_id = passkey_challenge["transaction_id"]
        data = dict(self.authentication_response_no_uv)
        data.update({"transaction_id": transaction_id, "user": "Hans Meier", "realm": self.realm1})
        with self.app.test_request_context('/validate/check', method='POST', data=data,
                                           headers={"Origin": self.expected_origin}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res.json)
            self.assertFalse(res.json["result"]["value"], res.json)
            self.assertEqual(AUTH_RESPONSE.REJECT, res.json["result"]["authentication"], res.json)
            self.assertNotIn("username", res.json["detail"], res.json)
        assert_authentication_log([AuthEventType.CHALLENGE_TRIGGERED, AuthEventType.NO_TOKEN],
                                  transaction_id=transaction_id)
        remove_token(serial)

    def test_37_auth_with_username_of_other_realm(self):
        """
        /auth builds the named user from the username and the realm parameter, the way the WebUI sends them. For a user
        outside the default realm, the passkey only belongs to the named user when the realm is given.
        """
        self.setUp_user_realm2()
        self.user = User(login="hans", realm=self.realm2, resolver=self.resolvername1)
        serial = self._enroll_static_passkey()
        passkey_challenge = self._trigger_passkey_challenge(self.authentication_challenge_uv)
        data = dict(self.authentication_response_uv)
        data.update({"transaction_id": passkey_challenge["transaction_id"], "username": self.user.login})
        with self.app.test_request_context('/auth', method='POST', data=data,
                                           headers={"Origin": self.expected_origin}):
            res = self.app.full_dispatch_request()
            self._verify_auth_fail_with_error(res, 4031)

        data["realm"] = self.realm2
        with self.app.test_request_context('/auth', method='POST', data=data,
                                           headers={"Origin": self.expected_origin}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res.json)
            self.assertEqual(self.user.login, res.json["result"]["value"]["username"], res.json)
            self.assertEqual(self.realm2, res.json["result"]["value"]["realm"], res.json)
        remove_token(serial)

    def test_38_auth_login_mode(self):
        """
        login_mode=disable also blocks the passkey login. The other login modes only decide how a password is
        checked, so they do not affect it.
        """
        serial = self._enroll_static_passkey()
        self.set_policy_with_cleanup("login_mode", scope=SCOPE.WEBUI,
                                     action=f"{PolicyAction.LOGINMODE}={LOGINMODE.DISABLE}")
        passkey_challenge = self._trigger_passkey_challenge(self.authentication_challenge_uv)
        transaction_id = passkey_challenge["transaction_id"]
        data = dict(self.authentication_response_uv)
        data["transaction_id"] = transaction_id
        with self.app.test_request_context('/auth', method='POST', data=data,
                                           headers={"Origin": self.expected_origin}):
            res = self.app.full_dispatch_request()
            self.assertEqual(403, res.status_code, res.json)
            self.assertFalse(res.json["result"]["status"], res.json)
            self.assertEqual("The login for this user is disabled.", res.json["result"]["error"]["message"])
        auth_log_entries = assert_authentication_log([AuthEventType.CHALLENGE_TRIGGERED, AuthEventType.NOT_AUTHORIZED],
                                                     transaction_id=transaction_id)
        assert_authentication_log_entry(auth_log_entries[AuthEventType.NOT_AUTHORIZED], user=self.user,
                                        serials={serial}, transaction_id=transaction_id, endpoint='/auth',
                                        reason=AuthEventReason.LOGIN_MODE_DISABLED, policies=["login_mode"])
        audit_entry = self.find_most_recent_audit_entry(action="POST /auth")
        self.assertEqual(self.user.login, audit_entry["user"], audit_entry)
        self.assertEqual(self.user.realm, audit_entry["realm"], audit_entry)
        self.assertEqual(serial, audit_entry["serial"], audit_entry)
        self.assertEqual(PasskeyTokenClass.get_class_type(), audit_entry["token_type"], audit_entry)
        self.assertEqual(AUTH_RESPONSE.REJECT, audit_entry["authentication"], audit_entry)

        for login_mode in [LOGINMODE.USERSTORE, LOGINMODE.PRIVACYIDEA]:
            set_policy("login_mode", scope=SCOPE.WEBUI, action=f"{PolicyAction.LOGINMODE}={login_mode}")
            get_one_token(serial=serial).write_tokeninfo("sign_count", 0)
            passkey_challenge = self._trigger_passkey_challenge(self.authentication_challenge_uv)
            data["transaction_id"] = passkey_challenge["transaction_id"]
            with self.app.test_request_context('/auth', method='POST', data=data,
                                               headers={"Origin": self.expected_origin}):
                res = self.app.full_dispatch_request()
                self.assertEqual(200, res.status_code, res.json)
                self.assertEqual(self.user.login, res.json["result"]["value"]["username"], res.json)
        remove_token(serial)

    def _assert_registration_data_rejected(self, data: dict, serial: str):
        with self.app.test_request_context('/validate/check', method='POST', data=data,
                                           headers={"Origin": self.expected_origin}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res.json)
            self.assertFalse(res.json["result"]["value"], res.json)
            self.assertEqual(AUTH_RESPONSE.REJECT, res.json["result"]["authentication"], res.json)
            self.assertNotIn("username", res.json["detail"], res.json)
        auth_log_entries = assert_authentication_log([AuthEventType.CHALLENGE_ANSWERED_FAIL],
                                                     transaction_id=data["transaction_id"])
        assert_authentication_log_entry(auth_log_entries[AuthEventType.CHALLENGE_ANSWERED_FAIL], user=self.user,
                                        serials={serial}, transaction_id=data["transaction_id"],
                                        endpoint='/validate/check',
                                        reason=AuthEventReason.CHALLENGE_UNKNOWN_TRANSACTION,
                                        reasons={serial: AuthEventReason.CHALLENGE_UNKNOWN_TRANSACTION})

    def _assert_persisted_state(self, serial: str, rollout_state: str, active: bool):
        # Read the state from the database, not from the objects the request changed
        db.session.rollback()
        db.session.expire_all()
        token = get_one_token(serial=serial)
        self.assertEqual(rollout_state, token.token.rollout_state)
        self.assertEqual(active, token.is_active())

    def test_38_registration_for_enrolled_passkey(self):
        """
        An enrolled passkey does not take another registration at /validate/check and stays as it is.
        """
        serial = self._enroll_static_passkey()
        registration = {"attestationObject": self.registration_attestation,
                        "clientDataJSON": self.registration_client_data, "credential_id": self.credential_id,
                        "rawId": self.credential_id, "authenticatorAttachment": self.authenticator_attachment}
        requests = {
            "token by credential id": registration,
            "token by serial, other credential": {**registration, "serial": serial,
                                                  "credential_id": self.credential_id_multi_device,
                                                  "rawId": self.credential_id_multi_device},
        }
        for index, (name, data) in enumerate(requests.items()):
            with self.subTest(name):
                data["transaction_id"] = f"38{index:018d}"
                self._assert_registration_data_rejected(data, serial)
                self._assert_persisted_state(serial, RolloutState.ENROLLED, True)

        # Registration data that is not complete for a registration is refused as a malformed request, before
        # anything can classify it as an answer to a challenge
        with self.subTest("incomplete registration"):
            clear_authentication_log()
            data = {"attestationObject": self.registration_attestation, "credential_id": self.credential_id,
                    "transaction_id": f"38{len(requests):018d}"}
            with self.app.test_request_context('/validate/check', method='POST', data=data,
                                               headers={"Origin": self.expected_origin}):
                res = self.app.full_dispatch_request()
                self.assertEqual(400, res.status_code, res.json)
            assert_authentication_log([])
            self._assert_persisted_state(serial, RolloutState.ENROLLED, True)
        remove_token(serial)

    def test_39_replayed_registration(self):
        """
        Replaying a genuine registration response after the enrollment is completed is rejected: the token is
        enrolled and its enrollment challenge is gone.
        """
        detail = self._token_init_step_one()["detail"]
        serial = detail["serial"]
        transaction_id = detail["transaction_id"]
        self._token_init_step_two(transaction_id, serial)
        data = {"attestationObject": self.registration_attestation, "clientDataJSON": self.registration_client_data,
                "credential_id": self.credential_id, "rawId": self.credential_id,
                "authenticatorAttachment": self.authenticator_attachment, "transaction_id": transaction_id,
                "serial": serial}
        self._assert_registration_data_rejected(data, serial)
        self._assert_persisted_state(serial, RolloutState.ENROLLED, True)
        remove_token(serial)

    def test_40_registration_data_needs_the_challenge_of_the_token(self):
        """
        Registration data is only accepted with the enrollment challenge of the token it names: neither another
        transaction id for a pending passkey nor the pending challenge of another passkey.
        """
        enrolled_serial = self._enroll_static_passkey()
        detail = self._token_init_step_one(exclude_credentials_size=1, multi_device=True)["detail"]
        pending_serial = detail["serial"]
        pending_transaction_id = detail["transaction_id"]
        registration = {"attestationObject": self.registration_attestation_multi_device,
                        "clientDataJSON": self.registration_client_data_multi_device,
                        "credential_id": self.credential_id_multi_device, "rawId": self.credential_id_multi_device,
                        "authenticatorAttachment": self.authenticator_attachment_multi_device}

        self._assert_registration_data_rejected({**registration, "serial": pending_serial,
                                                 "transaction_id": "40" + "0" * 18}, pending_serial)
        self._assert_registration_data_rejected({**registration, "serial": enrolled_serial,
                                                 "transaction_id": pending_transaction_id}, enrolled_serial)
        self._assert_persisted_state(enrolled_serial, RolloutState.ENROLLED, True)
        self._assert_persisted_state(pending_serial, RolloutState.CLIENTWAIT, False)
        # The pending enrollment is untouched and can still be completed
        self._token_init_step_two(pending_transaction_id, pending_serial, multi_device=True)
        remove_token(enrolled_serial)
        remove_token(pending_serial)

    def test_41_enroll_via_multichallenge_needs_enrolled_passkey(self):
        """
        Answering the enroll_via_multichallenge challenge only logs the user in once the passkey is enrolled.
        """
        spass_token = init_token({"type": "spass", "pin": "1"}, self.user)
        self.set_policy_with_cleanup("enroll_passkey", scope=SCOPE.AUTH, action="enroll_via_multichallenge=PASSKEY")
        with patch('privacyidea.lib.fido2.challenge.get_fido2_nonce') as get_nonce:
            get_nonce.return_value = self.registration_challenge
            with self.app.test_request_context('/validate/check', method='POST',
                                               data={"user": self.user.login, "pass": "1"}):
                res = self.app.full_dispatch_request()
                self.assertEqual(AUTH_RESPONSE.CHALLENGE, res.json["result"]["authentication"], res.json)
                serial = res.json["detail"]["serial"]
                transaction_id = res.json["detail"]["transaction_id"]

        data = {"attestationObject": self.registration_attestation, "clientDataJSON": self.registration_client_data,
                "credential_id": self.credential_id, "rawId": self.credential_id,
                "authenticatorAttachment": self.authenticator_attachment, "transaction_id": transaction_id,
                "serial": serial}
        # A registration that leaves the token waiting
        with patch.object(PasskeyTokenClass, "update", return_value={}):
            with self.app.test_request_context('/validate/check', method='POST', data=data, headers=self.pk_headers):
                res = self.app.full_dispatch_request()
                self.assertEqual(200, res.status_code, res.json)
                self.assertFalse(res.json["result"]["value"], res.json)
                self.assertEqual(AUTH_RESPONSE.REJECT, res.json["result"]["authentication"], res.json)
        self._assert_persisted_state(serial, RolloutState.CLIENTWAIT, False)

        with self.app.test_request_context('/validate/check', method='POST', data=data, headers=self.pk_headers):
            res = self.app.full_dispatch_request()
            self.assertEqual(AUTH_RESPONSE.ACCEPT, res.json["result"]["authentication"], res.json)
        self._assert_persisted_state(serial, RolloutState.ENROLLED, True)
        assert_authentication_log([AuthEventType.ENROLLMENT_TRIGGERED, AuthEventType.ENROLLMENT_FAIL,
                                   AuthEventType.LOGIN_SUCCESS], transaction_id=transaction_id)
        remove_token(serial)
        remove_token(spass_token.get_serial())

    def test_42_token_init_enrollment_is_not_completed_by_validate_check(self):
        """
        A passkey enrollment started at /token/init is only completed at /token/init. The registration sent to
        /validate/check with the serial and the transaction id of that enrollment is rejected and does not log the user
        in.
        """
        detail = self._token_init_step_one()["detail"]
        serial = detail["serial"]
        transaction_id = detail["transaction_id"]
        data = {"attestationObject": self.registration_attestation, "clientDataJSON": self.registration_client_data,
                "credential_id": self.credential_id, "rawId": self.credential_id,
                "authenticatorAttachment": self.authenticator_attachment, "transaction_id": transaction_id,
                "serial": serial}
        self._assert_registration_data_rejected(data, serial)
        self._assert_persisted_state(serial, RolloutState.CLIENTWAIT, False)
        # The enrollment can still be completed at /token/init
        self._token_init_step_two(transaction_id, serial)
        self._assert_persisted_state(serial, RolloutState.ENROLLED, True)
        remove_token(serial)

    def test_43_auth_login_mode_of_the_named_user(self):
        """
        login_mode is decided for the user the passkey login is for: the named user, or the token owner if no user is
        named. The named user may be another owner of the token than the first one.
        """
        self.setUp_user_realm2()
        serial = self._enroll_static_passkey()
        user_realm2 = User(login=self.user.login, realm=self.realm2, resolver=self.resolvername1)
        TokenOwner(token_id=get_one_token(serial=serial).token.id, user_id=str(user_realm2.uid),
                   resolver=user_realm2.resolver, realmname=self.realm2).save()
        self.set_policy_with_cleanup("login_mode", scope=SCOPE.WEBUI, realm=self.realm2,
                                     action=f"{PolicyAction.LOGINMODE}={LOGINMODE.DISABLE}")
        data = dict(self.authentication_response_uv)
        requests = {
            "named user in realm2": ({"username": user_realm2.login, "realm": self.realm2}, 403),
            "named user in realm1": ({"username": self.user.login, "realm": self.realm1}, 200),
            "no named user": ({}, 200),
        }
        for name, (user_parameters, status_code) in requests.items():
            with self.subTest(name):
                get_one_token(serial=serial).write_tokeninfo("sign_count", 0)
                passkey_challenge = self._trigger_passkey_challenge(self.authentication_challenge_uv)
                request_data = {**data, **user_parameters, "transaction_id": passkey_challenge["transaction_id"]}
                with self.app.test_request_context('/auth', method='POST', data=request_data,
                                                   headers={"Origin": self.expected_origin}):
                    res = self.app.full_dispatch_request()
                    self.assertEqual(status_code, res.status_code, res.json)
        remove_token(serial)

    def test_44_auth_login_mode_policies_of_same_priority(self):
        """
        Of the login_mode policies of the highest priority, the passkey login only asks whether one of them disables
        the login. Policies that disagree on the other modes do not refuse it.
        """
        serial = self._enroll_static_passkey()
        data = dict(self.authentication_response_uv)
        cases = {
            "userstore and privacyIDEA, same priority": ({LOGINMODE.USERSTORE: 1, LOGINMODE.PRIVACYIDEA: 1}, True),
            "disable and userstore, same priority": ({LOGINMODE.DISABLE: 1, LOGINMODE.USERSTORE: 1}, False),
            "disable with a lower priority than userstore": ({LOGINMODE.DISABLE: 10, LOGINMODE.USERSTORE: 1}, True),
        }
        for name, (priorities, login_allowed) in cases.items():
            with self.subTest(name):
                for login_mode, priority in priorities.items():
                    set_policy(f"login_mode_{login_mode}", scope=SCOPE.WEBUI, priority=priority,
                               action=f"{PolicyAction.LOGINMODE}={login_mode}")
                try:
                    get_one_token(serial=serial).write_tokeninfo("sign_count", 0)
                    passkey_challenge = self._trigger_passkey_challenge(self.authentication_challenge_uv)
                    request_data = {**data, "transaction_id": passkey_challenge["transaction_id"]}
                    with self.app.test_request_context('/auth', method='POST', data=request_data,
                                                       headers={"Origin": self.expected_origin}):
                        res = self.app.full_dispatch_request()
                    if login_allowed:
                        self.assertEqual(200, res.status_code, res.json)
                    else:
                        self.assertEqual(403, res.status_code, res.json)
                        self.assertEqual("The login for this user is disabled.",
                                         res.json["result"]["error"]["message"])
                finally:
                    for login_mode in priorities:
                        delete_policy(f"login_mode_{login_mode}")
        remove_token(serial)

    def _list_challenges(self, path: str, **params: str) -> list[dict]:
        with self.app.test_request_context(path, method='GET', query_string=params,
                                           headers={"Authorization": self.at}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res.json)
            return res.json["result"]["value"]["challenges"]

    def _assert_listed_nonces(self, serial: str, censored: bool, user: User | None = None) -> None:
        listings = {"by serial": self._list_challenges(f"/token/challenges/{serial}")}
        if user:
            listings["by user"] = self._list_challenges("/token/challenges/", user=user.login, realm=user.realm)
        for listing, challenges in listings.items():
            with self.subTest(listing=listing, serial=serial):
                token_challenges = [challenge for challenge in challenges if challenge["serial"] == serial]
                self.assertEqual(1, len(token_challenges), challenges)
                if censored:
                    self.assertEqual(CENSORED, token_challenges[0]["challenge"], token_challenges)
                else:
                    self.assertNotIn(token_challenges[0]["challenge"], (CENSORED, None, ""), token_challenges)

    def test_45_challenge_listing_censors_registration_nonce(self):
        """
        The challenge listing censors the nonce of a passkey that waits for its registration, whether the enrollment
        was started with enroll_via_multichallenge or at /token/init. The nonce of an authentication challenge is
        listed.
        """
        spass_token = init_token({"type": "spass", "pin": "1"}, self.user)
        set_policy("enroll_passkey", scope=SCOPE.AUTH, action="enroll_via_multichallenge=PASSKEY")
        try:
            with patch('privacyidea.lib.fido2.challenge.get_fido2_nonce') as get_nonce:
                get_nonce.return_value = self.registration_challenge
                with self.app.test_request_context('/validate/check', method='POST',
                                                   data={"user": self.user.login, "pass": "1"}):
                    res = self.app.full_dispatch_request()
                    self.assertEqual(AUTH_RESPONSE.CHALLENGE, res.json["result"]["authentication"], res.json)
                    enroll_via_multichallenge_serial = res.json["detail"]["serial"]
        finally:
            delete_policy("enroll_passkey")
        self._assert_listed_nonces(enroll_via_multichallenge_serial, censored=True, user=self.user)
        remove_token(enroll_via_multichallenge_serial)
        remove_token(spass_token.get_serial())

        token_init_serial = self._token_init_step_one()["detail"]["serial"]
        self._assert_listed_nonces(token_init_serial, censored=True, user=self.user)
        remove_token(token_init_serial)

        enrolled_serial = self._enroll_static_passkey()
        self._trigger_passkey_challenge_with_pin(self.authentication_challenge_uv)
        self._assert_listed_nonces(enrolled_serial, censored=False, user=self.user)
        remove_token(enrolled_serial)

    def test_46_validate_check_unknown_serial_is_logged(self):
        serial = self._enroll_static_passkey()
        passkey_challenge = self._trigger_passkey_challenge(self.authentication_challenge_no_uv)
        transaction_id = passkey_challenge["transaction_id"]
        data = dict(self.authentication_response_no_uv)
        data.update({"transaction_id": transaction_id, "serial": "PIPK_UNKNOWN"})
        with self.app.test_request_context('/validate/check', method='POST', data=data,
                                           headers={"Origin": self.expected_origin}):
            res = self.app.full_dispatch_request()
            self.assertEqual(404, res.status_code, res.json)
        auth_log_entries = assert_authentication_log([AuthEventType.CHALLENGE_TRIGGERED, AuthEventType.NO_TOKEN],
                                                     transaction_id=transaction_id)
        assert_authentication_log_entry(auth_log_entries[AuthEventType.NO_TOKEN],
                                        serials={"PIPK_UNKNOWN"}, transaction_id=transaction_id,
                                        endpoint='/validate/check')
        remove_token(serial)

    def test_47_validate_check_missing_transaction_id_is_not_logged(self):
        """
        A passkey request without a transaction_id is malformed. It is rejected without an authentication-log row, so
        it does not count against the user it names.
        """
        serial = self._enroll_static_passkey()
        clear_authentication_log()
        data = {**self.authentication_response_no_uv, "user": self.user.login, "realm": self.user.realm}
        with self.app.test_request_context('/validate/check', method='POST', data=data,
                                           headers={"Origin": self.expected_origin}):
            res = self.app.full_dispatch_request()
            self.assertEqual(400, res.status_code, res.json)
        assert_authentication_log([])
        remove_token(serial)

    def test_48_enroll_via_multichallenge_failure_is_logged(self):
        spass_token = init_token({"type": "spass", "pin": "1"}, self.user)
        self.set_policy_with_cleanup("enroll_passkey", scope=SCOPE.AUTH,
                                     action=f"{PolicyAction.ENROLL_VIA_MULTICHALLENGE}=PASSKEY")
        with patch('privacyidea.lib.fido2.challenge.get_fido2_nonce') as get_nonce:
            get_nonce.return_value = self.registration_challenge
            with self.app.test_request_context('/validate/check', method='POST',
                                               data={"user": self.user.login, "pass": "1"}):
                res = self.app.full_dispatch_request()
                self.assertEqual("CHALLENGE", res.json["result"]["authentication"], res.json)
                passkey_serial = res.json["detail"]["serial"]
                transaction_id = res.json["detail"]["multi_challenge"][0]["transaction_id"]
        data = {
            "attestationObject": self.registration_attestation,
            "clientDataJSON": "invalid",
            "credential_id": self.credential_id,
            "rawId": self.credential_id,
            "authenticatorAttachment": self.authenticator_attachment,
            "transaction_id": transaction_id,
            "user": self.user.login,
            "realm": self.user.realm,
            "serial": passkey_serial
        }
        # The authenticator's registration data is rejected
        with self.app.test_request_context('/validate/check', method='POST', data=data, headers=self.pk_headers):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res.json)
            self.assertFalse(res.json["result"]["value"], res.json)
        # A required enrollment policy is missing
        delete_policy("passkey_rp_name")
        data["clientDataJSON"] = self.registration_client_data
        with self.app.test_request_context('/validate/check', method='POST', data=data, headers=self.pk_headers):
            res = self.app.full_dispatch_request()
            self.assertEqual(403, res.status_code, res.json)
        auth_log_entries = assert_authentication_log([AuthEventType.ENROLLMENT_TRIGGERED, AuthEventType.ENROLLMENT_FAIL,
                                                      AuthEventType.ENROLLMENT_FAIL], transaction_id=transaction_id)
        for entry in auth_log_entries.all[1:]:
            assert_authentication_log_entry(entry, user=self.user, serials={passkey_serial},
                                            transaction_id=transaction_id, endpoint='/validate/check')
        remove_token(spass_token.get_serial())
        remove_token(passkey_serial)

    def _registration_multi_device(self) -> dict:
        return {"attestationObject": self.registration_attestation_multi_device,
                "clientDataJSON": self.registration_client_data_multi_device,
                "credential_id": self.credential_id_multi_device, "rawId": self.credential_id_multi_device,
                "authenticatorAttachment": self.authenticator_attachment_multi_device}

    def test_49_token_init_registration_requires_user_verification(self):
        """
        With the enrollment policy webauthn_user_verification_requirement=required, /token/init requests user
        verification and only completes a registration whose authenticator data has the user verified flag. The
        policy at the first step applies: a policy change before the second step and a requirement in the request do
        not change it. The multi_device fixture credential is registered without user verification, the single_device
        fixture credential with it.
        """
        uv_required_action = f"{FIDO2PolicyAction.USER_VERIFICATION_REQUIREMENT}=required"
        self.set_policy_with_cleanup("passkey_uv_required", scope=SCOPE.ENROLL, action=uv_required_action)
        detail = self._token_init_step_one(multi_device=True, user_verification="required")["detail"]
        serial = detail["serial"]
        delete_policy("passkey_uv_required")
        data = {**self._registration_multi_device(), FIDO2PolicyAction.USER_VERIFICATION_REQUIREMENT: "preferred",
                "transaction_id": detail["transaction_id"], "type": "passkey", "user": self.user.login,
                "realm": self.user.realm, "serial": serial}
        with self.app.test_request_context('/token/init', method='POST', data=data, headers=self.pk_headers):
            res = self.app.full_dispatch_request()
            self.assertEqual(400, res.status_code, res.json)
            self.assertFalse(res.json["result"]["status"], res.json)
            self.assertIn("User verification is required", res.json["result"]["error"]["message"], res.json)
        self._assert_persisted_state(serial, RolloutState.CLIENTWAIT, False)
        remove_token(serial)

        # Without the policy at the first step, a policy set before the second step does not apply
        detail = self._token_init_step_one(multi_device=True)["detail"]
        serial = detail["serial"]
        set_policy("passkey_uv_required", scope=SCOPE.ENROLL, action=uv_required_action)
        self._token_init_step_two(detail["transaction_id"], serial, multi_device=True)
        self._assert_persisted_state(serial, RolloutState.ENROLLED, True)
        remove_token(serial)

        detail = self._token_init_step_one(user_verification="required")["detail"]
        serial = detail["serial"]
        self._token_init_step_two(detail["transaction_id"], serial)
        self._assert_persisted_state(serial, RolloutState.ENROLLED, True)
        remove_token(serial)

    def test_50_enroll_via_multichallenge_requires_user_verification(self):
        """
        enroll_via_multichallenge stores the user verification requirement of the enrollment policy in the enrollment
        challenge. A registration without the user verified flag does not enroll the passkey and does not log the user
        in, also if the policy is removed before the answer.
        """
        spass_token = init_token({"type": "spass", "pin": "1"}, self.user)
        self.addCleanup(remove_token, spass_token.get_serial())
        self.set_policy_with_cleanup("enroll_passkey", scope=SCOPE.AUTH,
                                     action=f"{PolicyAction.ENROLL_VIA_MULTICHALLENGE}=PASSKEY")
        self.set_policy_with_cleanup("passkey_uv_required", scope=SCOPE.ENROLL,
                                     action=f"{FIDO2PolicyAction.USER_VERIFICATION_REQUIREMENT}=required")
        with patch('privacyidea.lib.fido2.challenge.get_fido2_nonce') as get_nonce:
            get_nonce.return_value = self.registration_challenge_multi_device
            with self.app.test_request_context('/validate/check', method='POST',
                                               data={"user": self.user.login, "pass": "1"}):
                res = self.app.full_dispatch_request()
                self.assertEqual(AUTH_RESPONSE.CHALLENGE, res.json["result"]["authentication"], res.json)
                serial = res.json["detail"]["serial"]
                self.addCleanup(remove_token, serial)
                transaction_id = res.json["detail"]["transaction_id"]
                passkey_registration = res.json["detail"]["multi_challenge"][0]["passkey_registration"]
                self.assertEqual("required", passkey_registration["authenticatorSelection"]["userVerification"])

        delete_policy("passkey_uv_required")
        data = {**self._registration_multi_device(), "transaction_id": transaction_id, "serial": serial}
        with self.app.test_request_context('/validate/check', method='POST', data=data, headers=self.pk_headers):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res.json)
            self.assertFalse(res.json["result"]["value"], res.json)
            self.assertEqual(AUTH_RESPONSE.REJECT, res.json["result"]["authentication"], res.json)
            self.assertNotIn("username", res.json["detail"], res.json)
        self._assert_persisted_state(serial, RolloutState.CLIENTWAIT, False)
        assert_authentication_log([AuthEventType.ENROLLMENT_TRIGGERED, AuthEventType.ENROLLMENT_FAIL],
                                  transaction_id=transaction_id)

    def test_51_token_init_saves_client_registration_values(self):
        """
        The WebUI sends the transports of the authenticator and whether the prf extension is enabled as JSON in the
        second enrollment request. The token info contains them together with the registration details.
        """
        detail = self._token_init_step_one()["detail"]
        serial = detail["serial"]
        self.addCleanup(remove_token, serial)
        data = {
            "attestationObject": self.registration_attestation,
            "clientDataJSON": self.registration_client_data,
            "credential_id": self.credential_id,
            "rawId": self.credential_id,
            "authenticatorAttachment": self.authenticator_attachment,
            "transports": ["usb", "nfc"],
            "prf": {"enabled": True},
            "transaction_id": detail["transaction_id"],
            "type": "passkey",
            "user": self.user.login,
            "realm": self.user.realm,
            "serial": serial
        }
        with self.app.test_request_context('/token/init', method='POST', json=data, headers=self.pk_headers):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res.json)
            self._assert_result_value_true(res.json)

        token = get_one_token(serial=serial)
        self.assertEqual(RolloutState.ENROLLED, token.token.rollout_state)
        self.assertEqual("nfc,usb", token.get_tokeninfo(FIDO2TokenInfo.TRANSPORTS))
        self.assertEqual("True", token.get_tokeninfo(FIDO2TokenInfo.PRF_ENABLED))
        self.assertEqual("cross-platform", token.get_tokeninfo(FIDO2TokenInfo.AUTHENTICATOR_ATTACHMENT))
        self.assertEqual("packed", token.get_tokeninfo(FIDO2TokenInfo.ATTESTATION_FORMAT))
        self.assertEqual(self.expected_origin, token.get_tokeninfo(FIDO2TokenInfo.ORIGIN))
        self.assertEqual("True", token.get_tokeninfo(FIDO2TokenInfo.PRF_REQUESTED))

    def _passkey_registration_of_token_init(self, data: dict) -> dict:
        """
        Starts a passkey enrollment with /token/init and returns the registration options. The token is removed at
        the end of the test.
        """
        with self.app.test_request_context('/token/init', method='POST',
                                           data={"type": "passkey", "user": self.user.login,
                                                 "realm": self.user.realm, **data},
                                           headers=self.pk_headers):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res.json)
        self.addCleanup(remove_token, res.json["detail"]["serial"])
        return res.json["detail"]["passkey_registration"]

    def test_52_token_init_policy_disables_prf_request(self):
        """
        The enrollment policy passkey_disable_prf removes the prf extension from the registration options. Only the
        policy decides: a request parameter of the same name has no effect.
        """
        passkey_registration = self._passkey_registration_of_token_init({PasskeyAction.DisablePrf: "1"})
        self.assertEqual({"prf": {}}, passkey_registration["extensions"])

        self.set_policy_with_cleanup("passkey_no_prf", scope=SCOPE.ENROLL, action=PasskeyAction.DisablePrf)
        passkey_registration = self._passkey_registration_of_token_init({PasskeyAction.DisablePrf: "0"})
        self.assertNotIn("extensions", passkey_registration)

    def test_53_enroll_via_multichallenge_policy_disables_prf_request(self):
        """
        The enrollment policy passkey_disable_prf also applies to the passkey enrollment via multichallenge.
        """
        spass_token = init_token({"type": "spass", "pin": "1"}, self.user)
        self.addCleanup(remove_token, spass_token.get_serial())
        self.set_policy_with_cleanup("enroll_passkey", scope=SCOPE.AUTH,
                                     action=f"{PolicyAction.ENROLL_VIA_MULTICHALLENGE}=PASSKEY")
        self.set_policy_with_cleanup("passkey_no_prf", scope=SCOPE.ENROLL, action=PasskeyAction.DisablePrf)
        with self.app.test_request_context('/validate/check', method='POST',
                                           data={"user": self.user.login, "pass": "1"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res.json)
        detail = res.json["detail"]
        self.addCleanup(remove_token, detail["serial"])
        self.assertEqual("passkey", detail["type"], res.json)
        self.assertNotIn("extensions", detail["multi_challenge"][0]["passkey_registration"])


class PasskeyUserVerificationReasonTest(PasskeyAPITestBase):
    """
    A valid answer of a passkey without the required user verification gets the reason USER_VERIFICATION_MISSING in
    the authentication log, on each path that verifies a passkey answer. Any other wrong answer, also a forged answer
    without user verification, keeps CHALLENGE_WRONG_RESPONSE. The event type is CHALLENGE_ANSWERED_FAIL in both cases,
    because conditional access counts the event types.
    """

    def test_01_reason_of_an_answer_without_user_verification(self):
        self.set_policy_with_cleanup("user_verification", scope=SCOPE.AUTH,
                                     action=f"{FIDO2PolicyAction.USER_VERIFICATION_REQUIREMENT}=required")
        serial = self._enroll_static_passkey()
        self.addCleanup(remove_token, serial)

        def initialize_challenge() -> str:
            return self._trigger_passkey_challenge(self.authentication_challenge_no_uv)["transaction_id"]

        def pin_challenge() -> str:
            return self._trigger_passkey_challenge_with_pin(self.authentication_challenge_no_uv)

        user_data = {"user": self.user.login, "realm": self.user.realm}
        # The challenge, the endpoint, more data of the answer, a forged signature, the expected reason
        cases = [
            ("initialize", initialize_challenge, "/auth", {}, False, AuthEventReason.USER_VERIFICATION_MISSING),
            ("initialize", initialize_challenge, "/auth", {}, True, AuthEventReason.CHALLENGE_WRONG_RESPONSE),
            ("initialize", initialize_challenge, "/validate/check", {}, False,
             AuthEventReason.USER_VERIFICATION_MISSING),
            ("initialize", initialize_challenge, "/validate/check", {}, True, AuthEventReason.CHALLENGE_WRONG_RESPONSE),
            ("pin", pin_challenge, "/auth", {}, False, AuthEventReason.USER_VERIFICATION_MISSING),
            ("pin", pin_challenge, "/auth", {}, True, AuthEventReason.CHALLENGE_WRONG_RESPONSE),
            ("pin", pin_challenge, "/validate/check", user_data, False, AuthEventReason.USER_VERIFICATION_MISSING),
            ("pin", pin_challenge, "/validate/check", user_data, True, AuthEventReason.CHALLENGE_WRONG_RESPONSE),
        ]
        for challenge_name, trigger_challenge, endpoint, more_data, forged, expected_reason in cases:
            with self.subTest(challenge=challenge_name, endpoint=endpoint, forged=forged):
                transaction_id = trigger_challenge()
                data = {**self.authentication_response_no_uv, **more_data, "transaction_id": transaction_id}
                if forged:
                    data["signature"] = "wrong_signature"
                with self.app.test_request_context(endpoint, method="POST", data=data,
                                                   headers={"Origin": self.expected_origin}):
                    response = self.app.full_dispatch_request()
                if endpoint == "/auth":
                    self.assertEqual(401, response.status_code, response.json)
                else:
                    self.assertEqual(AUTH_RESPONSE.REJECT, response.json["result"]["authentication"], response.json)
                entries = assert_authentication_log(
                    [AuthEventType.CHALLENGE_TRIGGERED, AuthEventType.CHALLENGE_ANSWERED_FAIL],
                    transaction_id=transaction_id, same_attempt=False)
                failed_answer = entries[AuthEventType.CHALLENGE_ANSWERED_FAIL]
                self.assertEqual([str(expected_reason)], [row.reason for row in failed_answer.reasons])
                self.assertEqual({serial: str(expected_reason)},
                                 failed_answer.other_info["reason_detail"]["reasons"])


class PasskeyInitializeValidityTest(PasskeyAPITestBase):
    """
    The answer of /validate/initialize contains the validity of the passkey challenge. A client that keeps the
    challenge open, as the login page does for the passkeys in the suggestions of the username field, requests a new
    challenge before this time is over.
    """

    def test_01_validity_time_is_the_validity_of_the_stored_challenge(self):
        self.addCleanup(delete_privacyidea_config, "WebauthnChallengeValidityTime")
        self.addCleanup(delete_privacyidea_config, "DefaultChallengeValidityTime")
        # WebauthnChallengeValidityTime, DefaultChallengeValidityTime, the validity of the challenge
        cases = [(None, None, 120), (None, 60, 60), (300, 60, 300)]
        for webauthn_validity, default_validity, expected_validity in cases:
            with self.subTest(webauthn_validity=webauthn_validity, default_validity=default_validity):
                for key, value in [("WebauthnChallengeValidityTime", webauthn_validity),
                                   ("DefaultChallengeValidityTime", default_validity)]:
                    if value is None:
                        delete_privacyidea_config(key)
                    else:
                        set_privacyidea_config(key, value)
                passkey = self._trigger_passkey_challenge(self.authentication_challenge_no_uv)
                self.assertEqual(expected_validity, passkey["validity_time"])
                challenge = get_challenges(transaction_id=passkey["transaction_id"])[0]
                self.assertEqual(timedelta(seconds=expected_validity), challenge.expiration - challenge.timestamp)


class PasskeyAuthAPITest(PasskeyAPITestBase, OverrideConfigTestCase):
    """
    Test if the feature switch for passkey usage with /auth works.
    Successful use has been tested before in PasskeyAPITest.
    """

    class Config(TestingConfig):
        WEBUI_PASSKEY_LOGIN_ENABLED = False

    def test_01_webui_passkey_disabled(self):
        self.assertFalse(get_app_config_value("WEBUI_PASSKEY_LOGIN_ENABLED", True))
        serial = self._enroll_static_passkey()
        passkey_challenge = self._trigger_passkey_challenge(self.authentication_challenge_uv)
        data = self.authentication_response_uv
        transaction_id = passkey_challenge["transaction_id"]
        data["transaction_id"] = transaction_id
        with self.app.test_request_context('/auth', method='POST',
                                           data=data,
                                           headers={"Origin": self.expected_origin}):
            res = self.app.full_dispatch_request()
            self.assertEqual(401, res.status_code, res.json)
            self._verify_auth_fail_with_error(res, 4307)
        # Passkey login is disabled in pi.cfg, so /auth rejects before a token outcome
        auth_log_entries = assert_authentication_log([AuthEventType.CHALLENGE_TRIGGERED,
                                                      AuthEventType.NOT_AUTHORIZED], transaction_id=transaction_id)
        assert_authentication_log_entry(auth_log_entries[AuthEventType.CHALLENGE_TRIGGERED],
                                        transaction_id=transaction_id, endpoint='/validate/initialize')
        assert_authentication_log_entry(auth_log_entries[AuthEventType.NOT_AUTHORIZED], user=self.user,
                                        transaction_id=transaction_id, endpoint='/auth',
                                        reason=AuthEventReason.WEBUI_PASSKEY_LOGIN_DISABLED)
        remove_token(serial)

    def test_02_challenge_bound_to_passkey_not_affected(self):
        """
        The switch covers the login without a username. A passkey answering a challenge that was triggered with the
        user and PIN can still log in.
        """
        serial = self._enroll_static_passkey()
        transaction_id = self._trigger_passkey_challenge_with_pin(self.authentication_challenge_uv)
        data = dict(self.authentication_response_uv)
        data["transaction_id"] = transaction_id
        with self.app.test_request_context('/auth', method='POST', data=data,
                                           headers={"Origin": self.expected_origin}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res.json)
            self.assertEqual(self.user.login, res.json["result"]["value"]["username"], res.json)
        remove_token(serial)


class PasskeyRequestShapeTest(PasskeyAPITestBase):
    """
    A FIDO2 request that is incomplete for the method it selects is malformed, not an authentication attempt: it is
    answered with a 400 and leaves no authentication event, as a request without a transaction_id already does.
    """

    def _complete_assertion(self) -> dict:
        transaction_id = self._trigger_passkey_challenge(self.authentication_challenge_no_uv)["transaction_id"]
        clear_authentication_log()
        return {**self.authentication_response_no_uv, "transaction_id": transaction_id}

    def _post(self, endpoint: str, data: dict, origin: bool = True) -> Response:
        headers = {"Origin": self.expected_origin} if origin else {}
        with self.app.test_request_context(endpoint, method="POST", data=data, headers=headers):
            return self.app.full_dispatch_request()

    def test_01_incomplete_assertion_is_malformed(self):
        serial = self._enroll_static_passkey()
        self.addCleanup(remove_token, serial)
        for endpoint in ("/validate/check", "/auth"):
            for missing in ("authenticatorData", "clientDataJSON", "signature", "Origin"):
                with self.subTest(endpoint=endpoint, missing=missing):
                    data = self._complete_assertion()
                    data.pop(missing, None)
                    res = self._post(endpoint, data, origin=missing != "Origin")
                    self.assertEqual(400, res.status_code, res.json)
                    assert_authentication_log([])

    def test_02_incomplete_assertion_is_malformed_before_the_token_is_judged(self):
        """
        The exits that classified such a request before it reached the verification: an unknown credential, and a
        token that may not authenticate.
        """
        serial = self._enroll_static_passkey()
        self.addCleanup(remove_token, serial)

        for endpoint in ("/validate/check", "/auth"):
            with self.subTest("unknown credential", endpoint=endpoint):
                data = self._complete_assertion()
                res = self._post(endpoint, {"credential_id": "unknown", "transaction_id": data["transaction_id"]})
                self.assertEqual(400, res.status_code, res.json)
                assert_authentication_log([])

        with self.subTest("disabled token"):
            data = self._complete_assertion()
            data.pop("signature")
            enable_token(serial, False)
            res = self._post("/validate/check", data)
            enable_token(serial, True)
            self.assertEqual(400, res.status_code, res.json)
            assert_authentication_log([])

    def test_03_incomplete_registration_is_malformed(self):
        serial = self._enroll_static_passkey()
        self.addCleanup(remove_token, serial)
        registration = {"attestationObject": self.registration_attestation,
                        "clientDataJSON": self.registration_client_data,
                        "credential_id": self.credential_id, "rawId": self.credential_id,
                        "authenticatorAttachment": self.authenticator_attachment}
        for missing in ("clientDataJSON", "rawId", "authenticatorAttachment"):
            with self.subTest(missing=missing):
                data = self._complete_assertion()
                data = {**registration, "transaction_id": data["transaction_id"]}
                data.pop(missing)
                res = self._post("/validate/check", data)
                self.assertEqual(400, res.status_code, res.json)
                assert_authentication_log([])

    def test_03a_a_gate_refuses_an_incomplete_request_like_any_other(self):
        """
        The checks above classify a request the gates let through. A locked owner is refused before anything about
        the request is evaluated, whether it would succeed, fail or is malformed, so an incomplete request is logged
        as the lock like every other request of that user.
        """
        serial = self._enroll_static_passkey()
        self.addCleanup(remove_token, serial)
        self._lock_user_for()
        self.addCleanup(self._clear)
        for endpoint, status in (("/validate/check", 200), ("/auth", 401)):
            for missing in ("signature", "transaction_id", "Origin"):
                with self.subTest(endpoint=endpoint, missing=missing):
                    data = self._complete_assertion()
                    data.pop(missing, None)
                    res = self._post(endpoint, data, origin=missing != "Origin")
                    self.assertEqual(status, res.status_code, res.json)
                    assert_authentication_log([AuthEventType.USER_LOCKED])

    def test_03b_an_exhausted_time_limit_refuses_an_incomplete_request_like_any_other(self):
        """
        The authentication time limit on /auth refuses a user regardless of the request too, so an incomplete
        passkey request of a user over the limit is logged as the limit like every other request of that user.
        """
        serial = self._enroll_static_passkey()
        self.addCleanup(remove_token, serial)
        self.set_policy_with_cleanup("max_fail", scope=SCOPE.AUTHZ, action=f"{PolicyAction.AUTHMAXFAIL}=2/1m")
        # Two failed logins put the time limit over its threshold (it counts the audit log)
        for _ in range(2):
            res = self._post("/auth", {"username": self.user.login, "realm": self.user.realm,
                                       "password": "wrong"})
            self.assertEqual(401, res.status_code, res.json)
        for missing in ("signature", "transaction_id", "Origin"):
            with self.subTest(missing=missing):
                data = self._complete_assertion()
                data.pop(missing, None)
                res = self._post("/auth", data, origin=missing != "Origin")
                self.assertEqual(401, res.status_code, res.json)
                assert_authentication_log([AuthEventType.NOT_AUTHORIZED])

    def test_04_legacy_parameter_names_still_verify(self):
        """
        The shape check accepts the parameter names a legacy WebAuthn client sends.
        """
        serial = self._enroll_static_passkey()
        self.addCleanup(remove_token, serial)
        data = self._complete_assertion()
        legacy = {"authenticatordata": data.pop("authenticatorData"),
                  "clientdata": data.pop("clientDataJSON"),
                  "signaturedata": data.pop("signature")}

        res = self._post("/validate/check", {**data, **legacy})
        self.assertEqual(200, res.status_code, res.json)
        self.assertTrue(res.json["result"]["value"], res.json)

    def test_05_a_password_next_to_an_assertion_is_not_refused(self):
        """
        A legacy WebAuthn client sends an empty pass next to the assertion. Parameters of another method do not
        make the request malformed.
        """
        serial = self._enroll_static_passkey()
        self.addCleanup(remove_token, serial)
        data = self._complete_assertion()

        res = self._post("/validate/check", {**data, "pass": ""})
        self.assertEqual(200, res.status_code, res.json)
        self.assertTrue(res.json["result"]["value"], res.json)


class PasskeySessionUserAPITest(PasskeyAPITestBase):
    """
    A login without a username identifies its user by resolver and user id, while every request of the session
    afterwards resolves the login name through the realm's resolver order. Where the two disagree, the login is
    refused instead of handing out a session for someone else.
    """
    duplicate_resolver = "duplicate_hans"
    suffix_resolver = "suffix_hans"

    def tearDown(self):
        set_realm(self.realm1, [{"name": self.resolvername1}])
        if "corp" in get_realms():
            delete_realm("corp")
        for resolver in (self.duplicate_resolver, self.suffix_resolver):
            if resolver in get_resolver_list():
                delete_resolver(resolver)
        super().tearDown()

    def _add_resolver_to_realm(self, filename: str, priority: int) -> None:
        """Add a second resolver to the realm, after the passkey was enrolled for the owner."""
        save_resolver({"resolver": self.duplicate_resolver, "type": "passwdresolver", "fileName": filename})
        success, failed = set_realm(self.realm1, [{"name": self.duplicate_resolver, "priority": priority},
                                                  {"name": self.resolvername1, "priority": priority + 1}])
        self.assertEqual(2, len(success))
        self.assertEqual(0, len(failed))

    def _login_without_username(self):
        passkey_challenge = self._trigger_passkey_challenge(self.authentication_challenge_uv)
        data = {**self.authentication_response_uv, "transaction_id": passkey_challenge["transaction_id"]}
        with self.app.test_request_context("/auth", method="POST", data=data,
                                           headers={"Origin": self.expected_origin}):
            return self.app.full_dispatch_request(), passkey_challenge["transaction_id"]

    def test_01_login_name_of_the_owner_resolves_to_another_user(self):
        serial = self._enroll_static_passkey()
        self.addCleanup(remove_token, serial)
        # The second resolver is added after the enrollment, so the passkey belongs to the first hans
        self._add_resolver_to_realm("tests/testdata/passwd-duplicate-login", priority=1)
        clear_authentication_log()

        res, transaction_id = self._login_without_username()
        self.assertEqual(401, res.status_code, res.json)
        self.assertNotIn("token", res.json["result"].get("value") or {})

        auth_log_entries = assert_authentication_log([AuthEventType.CHALLENGE_TRIGGERED,
                                                      AuthEventType.LOGIN_NAME_NOT_UNIQUE],
                                                     transaction_id=transaction_id)
        assert_authentication_log_entry(auth_log_entries[AuthEventType.LOGIN_NAME_NOT_UNIQUE], user=self.user,
                                        serials={serial}, transaction_id=transaction_id, endpoint="/auth")
        audit_entry = self.find_most_recent_audit_entry(action="POST /auth")
        self.assertEqual(serial, audit_entry.get("serial"), audit_entry)

    def test_01a_a_refused_login_is_not_the_token_last_authentication(self):
        """The assertion verifies before the login name is checked, but a refused login is not an
        authentication: last_auth must still say what it said before."""
        serial = self._enroll_static_passkey()
        self.addCleanup(remove_token, serial)
        self._add_resolver_to_realm("tests/testdata/passwd-duplicate-login", priority=1)
        last_auth_before = get_one_token(serial=serial).get_tokeninfo(PolicyAction.LASTAUTH)

        res, _ = self._login_without_username()

        self.assertEqual(401, res.status_code, res.json)
        self.assertEqual(last_auth_before, get_one_token(serial=serial).get_tokeninfo(PolicyAction.LASTAUTH))

    def test_02_owner_is_found_first_and_logs_in(self):
        """The same two resolvers, with the owner's resolver first: nothing changes."""
        serial = self._enroll_static_passkey()
        self.addCleanup(remove_token, serial)
        save_resolver({"resolver": self.duplicate_resolver, "type": "passwdresolver",
                       "fileName": "tests/testdata/passwd-duplicate-login"})
        set_realm(self.realm1, [{"name": self.resolvername1, "priority": 1},
                                {"name": self.duplicate_resolver, "priority": 2}])

        res, _ = self._login_without_username()
        self.assertEqual(200, res.status_code, res.json)
        self.assertEqual(self.user.login, res.json["result"]["value"]["username"], res.json)
        token = res.json["result"]["value"]["token"]

        # The session acts as the owner: it lists the owner's passkey
        with self.app.test_request_context("/token/", method="GET", headers={"Authorization": token}):
            listing = self.app.full_dispatch_request()
            self.assertEqual(200, listing.status_code, listing.json)
            self.assertIn(serial, [entry["serial"] for entry in listing.json["result"]["value"]["tokens"]])

    def test_03_login_with_a_username_is_unaffected(self):
        """A login that names the user is refused by the owner comparison, as before."""
        serial = self._enroll_static_passkey()
        self.addCleanup(remove_token, serial)
        self._add_resolver_to_realm("tests/testdata/passwd-duplicate-login", priority=1)

        passkey_challenge = self._trigger_passkey_challenge(self.authentication_challenge_uv)
        data = {**self.authentication_response_uv, "transaction_id": passkey_challenge["transaction_id"],
                "username": self.user.login, "realm": self.realm1}
        with self.app.test_request_context("/auth", method="POST", data=data,
                                           headers={"Origin": self.expected_origin}):
            res = self.app.full_dispatch_request()
        self.assertEqual(401, res.status_code, res.json)
        self.assertEqual(4031, res.json["result"]["error"]["code"], res.json)


    def test_04_login_name_of_the_owner_ends_in_a_realm_name(self):
        """
        With splitAtSign on, a login name ending in the name of a defined realm is resolved as the name without
        the suffix, which is a different user again.
        """
        serial = self._enroll_static_passkey()
        self.addCleanup(remove_token, serial)
        save_resolver({"resolver": self.suffix_resolver, "type": "passwdresolver",
                       "fileName": "tests/testdata/passwd-login-with-realm-suffix"})
        set_realm(self.realm1, [{"name": self.resolvername1}, {"name": self.suffix_resolver}])
        # The owner is a (resolver, user id) pair, so handing the passkey to the user with the suffixed login
        # name is all it takes - the registration data does not name the owner.
        suffixed_owner = User(login="hans@corp", realm=self.realm1, resolver=self.suffix_resolver)
        self.assertEqual("4343", str(suffixed_owner.uid))
        unassign_token(serial)
        assign_token(serial, suffixed_owner)
        # The realm that makes the suffix a realm name is defined only now, as it would be in practice
        set_realm("corp", [{"name": self.resolvername1}])
        clear_authentication_log()

        res, transaction_id = self._login_without_username()
        self.assertEqual(401, res.status_code, res.json)
        auth_log_entries = assert_authentication_log([AuthEventType.CHALLENGE_TRIGGERED,
                                                      AuthEventType.LOGIN_NAME_NOT_UNIQUE],
                                                     transaction_id=transaction_id)
        assert_authentication_log_entry(auth_log_entries[AuthEventType.LOGIN_NAME_NOT_UNIQUE], user=suffixed_owner,
                                        serials={serial}, transaction_id=transaction_id, endpoint="/auth")


class PasskeyFailureClassificationTest(PasskeyAPITestBase):
    """
    A FIDO2 answer that does not verify is a failed challenge answer, not a failed second factor: no first factor was
    checked on that path. The MFA brute-force template therefore does not lock the token owner.
    """

    def setUp(self) -> None:
        super().setUp()
        clear_authentication_log()
        policy = next(entry["policy"] for entry in list_conditional_access_policy_templates()
                      if entry["key"] == "mfa_bruteforce")
        create_conditional_access_policy(**policy, priority=1)

    def tearDown(self) -> None:
        for model in (UserLockState, ConditionalAccessStageAction, ConditionalAccessPolicyStage,
                      ConditionalAccessPolicyCounterType, ConditionalAccessPolicy):
            db.session.query(model).delete()
        db.session.commit()
        super().tearDown()

    def _event_types(self) -> list[str]:
        db.session.expire_all()
        return [row.event_type for row in db.session.query(AuthenticationLog).order_by(AuthenticationLog.id).all()]

    def _post(self, endpoint: str, data: dict) -> None:
        with self.app.test_request_context(endpoint, method="POST", data=data,
                                           headers={"Origin": self.expected_origin}):
            self.app.full_dispatch_request()

    def _assert_owner_not_locked(self, user: User | None = None) -> None:
        self.assertNotIn("MFA_FAIL", self._event_types())
        self.assertFalse(is_user_locked(user or self.user))

    def test_01_known_passkey_serial_made_up_transaction(self):
        serial = self._enroll_static_passkey()
        clear_authentication_log()
        try:
            for attempt in range(3):
                # A complete assertion, so the request is classified rather than refused as malformed
                self._post("/validate/check", {**self.authentication_response_no_uv, "serial": serial,
                                               "credential_id": "garbage",
                                               "transaction_id": f"{attempt}" * 20})
            self._assert_owner_not_locked()
            self.assertEqual(["CHALLENGE_ANSWERED_FAIL"] * 3, self._event_types())
        finally:
            remove_token(serial)

    def test_02_known_passkey_serial_unbound_challenge_wrong_answer(self):
        serial = self._enroll_static_passkey()
        clear_authentication_log()
        try:
            for _ in range(3):
                # A challenge anyone can create, answered with a response signed over another nonce
                transaction_id = self._trigger_passkey_challenge(self.authentication_challenge_uv)["transaction_id"]
                self._post("/validate/check", {**self.authentication_response_no_uv, "serial": serial,
                                               "transaction_id": transaction_id})
            self._assert_owner_not_locked()
        finally:
            remove_token(serial)

    def test_03_known_serial_registration_data_without_pending_enrollment(self):
        serial = self._enroll_static_passkey()
        clear_authentication_log()
        try:
            for attempt in range(3):
                self._post("/validate/check", {"serial": serial, "credential_id": "garbage",
                                               "attestationObject": "garbage", "transaction_id": f"{attempt}" * 20})
            self._assert_owner_not_locked()
        finally:
            remove_token(serial)

    def test_04_known_hotp_serial_on_the_fido2_path(self):
        # Only a FIDO2 token answers on this path, so another token's serial counts as not found
        hotp_user = User("cornelius", self.realm1)
        init_token({"serial": "LOCKOUT_HOTP", "type": "hotp", "otpkey": self.otpkey, "pin": "secretpin"},
                   user=hotp_user)
        clear_authentication_log()
        try:
            for attempt in range(3):
                # A complete assertion, so the request is classified rather than refused as malformed
                self._post("/validate/check", {**self.authentication_response_no_uv, "serial": "LOCKOUT_HOTP",
                                               "credential_id": "garbage",
                                               "transaction_id": f"{attempt}" * 20})
            self._assert_owner_not_locked(hotp_user)
            self.assertEqual(["NO_TOKEN"] * 3, self._event_types())
        finally:
            remove_token("LOCKOUT_HOTP")

    def test_05_bound_challenge_triggered_with_empty_pin_wrong_answer(self):
        # passkey_trigger_with_pin and a passkey without a PIN: the user name alone triggers a bound challenge
        serial = self._enroll_static_passkey()
        clear_authentication_log()
        try:
            for _ in range(3):
                transaction_id = self._trigger_passkey_challenge_with_pin(self.authentication_challenge_uv)
                self._post("/validate/check", {**self.authentication_response_no_uv, "user": "hans",
                                               "realm": self.realm1, "transaction_id": transaction_id})
            self._assert_owner_not_locked()
        finally:
            remove_token(serial)

    def test_06_auth_endpoint_known_credential_id_unbound_challenge_wrong_answer(self):
        serial = self._enroll_static_passkey()
        clear_authentication_log()
        try:
            for _ in range(3):
                transaction_id = self._trigger_passkey_challenge(self.authentication_challenge_uv)["transaction_id"]
                self._post("/auth", {**self.authentication_response_no_uv, "transaction_id": transaction_id})
            self._assert_owner_not_locked()
        finally:
            remove_token(serial)

