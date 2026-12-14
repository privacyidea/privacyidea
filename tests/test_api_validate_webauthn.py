import uuid
from datetime import datetime, timedelta, timezone

from mock.mock import patch
from webauthn.helpers import bytes_to_base64url

from privacyidea.lib.conditional_access.authentication_event_types import AuthEventReason, AuthEventType
from privacyidea.lib.crypto import CENSORED
from privacyidea.lib.error import ResourceNotFoundError
from privacyidea.lib.fido2.policy_action import FIDO2PolicyAction
from privacyidea.lib.fido2.util import hash_credential_id
from privacyidea.lib.machine import attach_token, detach_token
from privacyidea.lib.policies.actions import PolicyAction
from privacyidea.lib.policy import SCOPE, set_policy, delete_policy, delete_policies, LOGINMODE
from privacyidea.lib.token import (get_tokens, init_token, remove_token,
                                   get_one_token)
from privacyidea.lib.tokenrolloutstate import RolloutState
from privacyidea.lib.tokens.webauthn import webauthn_b64_decode
from privacyidea.lib.user import User
from privacyidea.lib.utils import hexlify_and_unicode, text_column_equals
from privacyidea.models import TokenCredentialIdHash, TokenInfo
from tests.authlog_utils import assert_authentication_log
from .base import MyApiTestCase


class WebAuthn(MyApiTestCase):
    username = "selfservice"
    pin = "webauthnpin"
    serial = "WAN0001D434"

    def setUp(self):
        # Set up the WebAuthn Token from the lib test case
        super(MyApiTestCase, self).setUp()
        self.setUp_user_realms()

        set_policy("wan1", scope=SCOPE.ENROLL, action="webauthn_relying_party_id=example.com")
        set_policy("wan2", scope=SCOPE.ENROLL, action="webauthn_relying_party_name=example")

    def test_01_enroll_token_custom_description(self):
        client_data = "eyJ0eXBlIjoid2ViYXV0aG4uY3JlYXRlIiwiY2hhbGxlbmdlIjoibmgwaUJ6MFNNbmRsVnNQUkdM" \
                      "dk9DUWMtUHByUHhPSmYzMEtlWm1UWFk5NCIsIm9yaWdpbiI6Imh0dHBzOi8vcGkuZXhhbXBsZS5jb" \
                      "20iLCJjcm9zc09yaWdpbiI6ZmFsc2V9"
        regdata = """o2NmbXRmcGFja2VkZ2F0dFN0bXSjY2FsZyZjc2lnWEgwRgIhANAt-cBR3mZglj13PZPXA3srJYxX
↵J6v-LzxAhmxZM7AsAiEAxu4gi8AiKOfyhU68HcIBHuIwgjBWJUlt4cIETWFYdetjeDVjgVkCwDCC
↵ArwwggGkoAMCAQICBAOt8BIwDQYJKoZIhvcNAQELBQAwLjEsMCoGA1UEAxMjWXViaWNvIFUyRiBS
↵b290IENBIFNlcmlhbCA0NTcyMDA2MzEwIBcNMTQwODAxMDAwMDAwWhgPMjA1MDA5MDQwMDAwMDBa
↵MG0xCzAJBgNVBAYTAlNFMRIwEAYDVQQKDAlZdWJpY28gQUIxIjAgBgNVBAsMGUF1dGhlbnRpY2F0
↵b3IgQXR0ZXN0YXRpb24xJjAkBgNVBAMMHVl1YmljbyBVMkYgRUUgU2VyaWFsIDYxNzMwODM0MFkw
↵EwYHKoZIzj0CAQYIKoZIzj0DAQcDQgAEGZ6HnBYtt9w57kpCoEYWpbMJ_soJL3a-CUj5bW6VyuTM
↵Zc1UoFnPvcfJsxsrHWwYRHnCwGH0GKqVS1lqLBz6F6NsMGowIgYJKwYBBAGCxAoCBBUxLjMuNi4x
↵LjQuMS40MTQ4Mi4xLjcwEwYLKwYBBAGC5RwCAQEEBAMCBDAwIQYLKwYBBAGC5RwBAQQEEgQQ-iuZ
↵3J45QlePkkow0jxBGDAMBgNVHRMBAf8EAjAAMA0GCSqGSIb3DQEBCwUAA4IBAQAo67Nn_tHY8OKJ
↵68qf9tgHV8YOmuV8sXKMmxw4yru9hNkjfagxrCGUnw8t_Awxa_2xdbNuY6Iru1gOrcpSgNB5hA5a
↵HiVyYlo7-4dgM9v7IqlpyTi4nOFxNZQAoSUtlwKpEpPVRRnpYN0izoon6wXrfnm3UMAC_tkBa3Ee
↵ya10UBvZFMu-jtlXEoG3T0TrB3zmHssGq4WpclUmfujjmCv0PwyyGjgtI1655M5tspjEBUJQQCMr
↵K2HhDNcMYhW8A7fpQHG3DhLRxH-WZVou-Z1M5Vp_G0sf-RTuE22eYSBHFIhkaYiARDEWZTiJuGSG
↵2cnJ_7yThUU1abNFdEuMoLQ3aGF1dGhEYXRhWMSjeab27q-5pV43jBGANOJ1Hmgvq58tMKsT0hJV
↵hs4ZR0EAAAD4-iuZ3J45QlePkkow0jxBGABAkNhnmLSbmlUebUHbpXxU-zMfqtnIqT5y2E3sfQgW
↵wE1FlUGvPg_c4zNcIucBnQAN8qTHJ8clzq7v5oQnnJz7T6UBAgMmIAEhWCBARZY9ak9nT6EI-dwL
↵uj0TB5-XjlmAvivyWLi9WSI7pCJYIEJicw0LtP_hdy8yh6ANEUXBJsWtkGDci9DcN1rDG1tE"""
        # First enrollment step
        with self.app.test_request_context('/token/init',
                                           method='POST',
                                           data={"user": self.username,
                                                 "pin": self.pin,
                                                 "serial": self.serial,
                                                 "type": "webauthn",
                                                 "description": "my description",
                                                 "genkey": 1},
                                           headers={"authorization": self.at,
                                                    "Host": "pi.example.com",
                                                    "Origin": "https://pi.example.com"}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            data = res.json
            webauthn_request = data.get("detail").get("webAuthnRegisterRequest")
            self.assertEqual("Please confirm with your WebAuthn token", webauthn_request.get("message"))
            self.assertEqual(self.serial, webauthn_request.get("serialNumber"))
            transaction_id = data.get("detail").get("transaction_id")
            self.assertTrue(transaction_id)

        # We need to change the nonce in the challenge database to use our recorded WebAuthN enrollment data
        recorded_nonce = "nh0iBz0SMndlVsPRGLvOCQc-PprPxOJf30KeZmTXY94"
        recorded_nonce_hex = hexlify_and_unicode(webauthn_b64_decode(recorded_nonce))
        # Update the nonce in the challenge database.
        from privacyidea.lib.challenge import get_challenges
        chal = get_challenges(serial=self.serial, transaction_id=transaction_id)[0]
        chal.challenge = recorded_nonce_hex
        chal.save()

        # 2nd enrollment step
        with self.app.test_request_context('/token/init',
                                           method='POST',
                                           data={"user": self.username,
                                                 "pin": self.pin,
                                                 "serial": self.serial,
                                                 "type": "webauthn",
                                                 "transaction_id": transaction_id,
                                                 "clientdata": client_data,
                                                 "regdata": regdata},
                                           headers={"authorization": self.at,
                                                    "Host": "pi.example.com",
                                                    "Origin": "https://pi.example.com"}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            data = res.json
            self.assertEqual('my description',
                             data.get("detail").get("webAuthnRegisterResponse").get("subject"))

        # Test, if the token received the automatic description
        self.assertEqual(get_tokens(serial=self.serial)[0].token.description, "my description")
        remove_token(self.serial)

    def test_02_enroll_token(self):
        client_data = "eyJ0eXBlIjoid2ViYXV0aG4uY3JlYXRlIiwiY2hhbGxlbmdlIjoibmgwaUJ6MFNNbmRsVnNQUkdM" \
                      "dk9DUWMtUHByUHhPSmYzMEtlWm1UWFk5NCIsIm9yaWdpbiI6Imh0dHBzOi8vcGkuZXhhbXBsZS5jb" \
                      "20iLCJjcm9zc09yaWdpbiI6ZmFsc2V9"
        regdata = """o2NmbXRmcGFja2VkZ2F0dFN0bXSjY2FsZyZjc2lnWEgwRgIhANAt-cBR3mZglj13PZPXA3srJYxX
↵J6v-LzxAhmxZM7AsAiEAxu4gi8AiKOfyhU68HcIBHuIwgjBWJUlt4cIETWFYdetjeDVjgVkCwDCC
↵ArwwggGkoAMCAQICBAOt8BIwDQYJKoZIhvcNAQELBQAwLjEsMCoGA1UEAxMjWXViaWNvIFUyRiBS
↵b290IENBIFNlcmlhbCA0NTcyMDA2MzEwIBcNMTQwODAxMDAwMDAwWhgPMjA1MDA5MDQwMDAwMDBa
↵MG0xCzAJBgNVBAYTAlNFMRIwEAYDVQQKDAlZdWJpY28gQUIxIjAgBgNVBAsMGUF1dGhlbnRpY2F0
↵b3IgQXR0ZXN0YXRpb24xJjAkBgNVBAMMHVl1YmljbyBVMkYgRUUgU2VyaWFsIDYxNzMwODM0MFkw
↵EwYHKoZIzj0CAQYIKoZIzj0DAQcDQgAEGZ6HnBYtt9w57kpCoEYWpbMJ_soJL3a-CUj5bW6VyuTM
↵Zc1UoFnPvcfJsxsrHWwYRHnCwGH0GKqVS1lqLBz6F6NsMGowIgYJKwYBBAGCxAoCBBUxLjMuNi4x
↵LjQuMS40MTQ4Mi4xLjcwEwYLKwYBBAGC5RwCAQEEBAMCBDAwIQYLKwYBBAGC5RwBAQQEEgQQ-iuZ
↵3J45QlePkkow0jxBGDAMBgNVHRMBAf8EAjAAMA0GCSqGSIb3DQEBCwUAA4IBAQAo67Nn_tHY8OKJ
↵68qf9tgHV8YOmuV8sXKMmxw4yru9hNkjfagxrCGUnw8t_Awxa_2xdbNuY6Iru1gOrcpSgNB5hA5a
↵HiVyYlo7-4dgM9v7IqlpyTi4nOFxNZQAoSUtlwKpEpPVRRnpYN0izoon6wXrfnm3UMAC_tkBa3Ee
↵ya10UBvZFMu-jtlXEoG3T0TrB3zmHssGq4WpclUmfujjmCv0PwyyGjgtI1655M5tspjEBUJQQCMr
↵K2HhDNcMYhW8A7fpQHG3DhLRxH-WZVou-Z1M5Vp_G0sf-RTuE22eYSBHFIhkaYiARDEWZTiJuGSG
↵2cnJ_7yThUU1abNFdEuMoLQ3aGF1dGhEYXRhWMSjeab27q-5pV43jBGANOJ1Hmgvq58tMKsT0hJV
↵hs4ZR0EAAAD4-iuZ3J45QlePkkow0jxBGABAkNhnmLSbmlUebUHbpXxU-zMfqtnIqT5y2E3sfQgW
↵wE1FlUGvPg_c4zNcIucBnQAN8qTHJ8clzq7v5oQnnJz7T6UBAgMmIAEhWCBARZY9ak9nT6EI-dwL
↵uj0TB5-XjlmAvivyWLi9WSI7pCJYIEJicw0LtP_hdy8yh6ANEUXBJsWtkGDci9DcN1rDG1tE"""
        # First enrollment step
        with self.app.test_request_context('/token/init',
                                           method='POST',
                                           data={"user": self.username,
                                                 "pin": self.pin,
                                                 "serial": self.serial,
                                                 "type": "webauthn",
                                                 "genkey": 1},
                                           headers={"authorization": self.at,
                                                    "Host": "pi.example.com",
                                                    "Origin": "https://pi.example.com"}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            data = res.json
            webauthn_request = data.get("detail").get("webAuthnRegisterRequest")
            self.assertEqual("Please confirm with your WebAuthn token", webauthn_request.get("message"))
            transaction_id = webauthn_request.get("transaction_id")

        # We need to change the nonce in the challenge database to use our recorded WebAuthN enrollment data
        recorded_nonce = "nh0iBz0SMndlVsPRGLvOCQc-PprPxOJf30KeZmTXY94"
        recorded_nonce_hex = hexlify_and_unicode(webauthn_b64_decode(recorded_nonce))
        # Update the nonce in the challenge database.
        from privacyidea.lib.challenge import get_challenges
        chal = get_challenges(serial=self.serial, transaction_id=transaction_id)[0]
        chal.challenge = recorded_nonce_hex
        chal.save()

        # 2nd enrollment step
        with self.app.test_request_context('/token/init',
                                           method='POST',
                                           data={"user": self.username,
                                                 "pin": self.pin,
                                                 "serial": self.serial,
                                                 "type": "webauthn",
                                                 "transaction_id": transaction_id,
                                                 "clientdata": client_data,
                                                 "regdata": regdata},
                                           headers={"authorization": self.at,
                                                    "Host": "pi.example.com",
                                                    "Origin": "https://pi.example.com"}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            data = res.json
            self.assertEqual('Yubico U2F EE Serial 61730834',
                             data.get("detail").get("webAuthnRegisterResponse").get("subject"))

        # Test, if the token received the automatic description
        self.assertEqual(get_tokens(serial=self.serial)[0].token.description, "Yubico U2F EE Serial 61730834")

    def test_10_validate_check(self):
        # Run challenge request against /validate/check
        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"user": self.username,
                                                 "pass": self.pin},
                                           headers={"Host": "pi.example.com",
                                                    "Origin": "https://pi.example.com"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code)
            data = res.json
            self.assertTrue("transaction_id" in data.get("detail"))
            self.assertEqual(self.serial, data.get("detail").get("serial"))
            self.assertEqual("Please confirm with your WebAuthn token (Yubico U2F EE Serial 61730834)",
                             data.get("detail").get("message"))

    def test_11_trigger_challenge(self):
        # Run challenge request against /validate/triggerchallenge
        with self.app.test_request_context('/validate/triggerchallenge',
                                           method='POST',
                                           data={"user": self.username},
                                           headers={"Host": "pi.example.com",
                                                    "authorization": self.at,
                                                    "Origin": "https://pi.example.com"}):
            res = self.app.full_dispatch_request()
            data = res.json
            self.assertEqual(200, res.status_code)
            self.assertTrue("transaction_id" in data.get("detail"))
            self.assertEqual(self.serial, data.get("detail").get("serial"))
            self.assertEqual("Please confirm with your WebAuthn token (Yubico U2F EE Serial 61730834)",
                             data.get("detail").get("message"))
            self.assertEqual("CHALLENGE", data.get("result").get("authentication"))
        remove_token(self.serial)

    def test_12_authenticate_multiple_tokens(self):
        delete_policy("wan1")
        delete_policy("wan2")

        set_policy("wan1", scope=SCOPE.ENROLL, action="webauthn_relying_party_id=fritz.box")
        set_policy("wan2", scope=SCOPE.ENROLL, action="webauthn_relying_party_name=fritz.box")
        set_policy("challenge_response", scope=SCOPE.AUTH, action=f"{PolicyAction.CHALLENGERESPONSE}=totp hotp")

        pin = "12"
        user = User("hans", self.realm1)
        hotp = init_token({"type": "hotp", "pin": pin, "genkey": "1"}, user=user)
        totp = init_token({"type": "totp", "pin": pin, "genkey": "1"}, user=user)
        headers = {"authorization": self.at,
                   "Host": "pi.fritz.box:5000",
                   "Origin": "https://pi.fritz.box:5000"}

        # Enroll WebAuthn via the API
        data = {
            "2stepinit": False,
            "genkey": True,
            "realm": self.realm1,
            "timeStep": 30,
            "type": "webauthn",
            "user": "hans",
            "pin": "12"
        }
        with patch('privacyidea.lib.tokens.webauthntoken.WebAuthnTokenClass._get_nonce') as mock_nonce:
            mock_nonce.return_value = webauthn_b64_decode("RjCK6QlzmOpWN4BwE6xD5tx5P0czKCFemfqMBnAhch0")
            with self.app.test_request_context('/token/init',
                                               method='POST',
                                               data=data,
                                               headers=headers):
                res = self.app.full_dispatch_request()
                self.assertEqual(200, res.status_code, res)
                data = res.json
                webauthn_request = data.get("detail").get("webAuthnRegisterRequest")
                transaction_id = webauthn_request.get("transaction_id")
                webauthn_serial = data.get("detail").get("serial")

        # 2nd enrollment step
        data = {"user": "hans",
                "realm": self.realm1,
                "serial": webauthn_serial,
                "type": "webauthn",
                "transaction_id": transaction_id,
                "clientdata": "eyJ0eXBlIjoid2ViYXV0aG4uY3JlYXRlIiwiY2hhbGxlbmdlIjoiUmpDSzZRbHptT3BXTjRCd0U2eEQ1dHg1UDBj"
                              "ektDRmVtZnFNQm5BaGNoMCIsIm9yaWdpbiI6Imh0dHBzOi8vcGkuZnJpdHouYm94OjUwMDAifQ",
                "regdata": "o2NmbXRmcGFja2VkZ2F0dFN0bXSjY2FsZyZjc2lnWEcwRQIga75EjPA16t5Tck2dwpAE-PoalJVtpqVCauYvZz_FU3c"
                           "CIQCrR-KSlaLQhuuAVkmx0KYkoQIgHDYeZX4Dxi98BW4itGN4NWOBWQLdMIIC2TCCAcGgAwIBAgIJAPDqu31oBEyKMA"
                           "0GCSqGSIb3DQEBCwUAMC4xLDAqBgNVBAMTI1l1YmljbyBVMkYgUm9vdCBDQSBTZXJpYWwgNDU3MjAwNjMxMCAXDTE0M"
                           "DgwMTAwMDAwMFoYDzIwNTAwOTA0MDAwMDAwWjBvMQswCQYDVQQGEwJTRTESMBAGA1UECgwJWXViaWNvIEFCMSIwIAYD"
                           "VQQLDBlBdXRoZW50aWNhdG9yIEF0dGVzdGF0aW9uMSgwJgYDVQQDDB9ZdWJpY28gVTJGIEVFIFNlcmlhbCAyMTA5ND"
                           "Y3Mzc2MFkwEwYHKoZIzj0CAQYIKoZIzj0DAQcDQgAE5mfTO7qcRZuAnvzLaguuLFz8S9eB1XNIPZb96SUfZCzN5sIGV"
                           "RTzM4JGrJlSgAAq0jivvANxttf6w7_LnnnSMKOBgTB_MBMGCisGAQQBgsQKDQEEBQQDBQQDMCIGCSsGAQQBgsQKAgQV"
                           "MS4zLjYuMS40LjEuNDE0ODIuMS43MBMGCysGAQQBguUcAgEBBAQDAgQwMCEGCysGAQQBguUcAQEEBBIEEC_AV5-BE0f"
                           "qsRa7Wo25ICowDAYDVR0TAQH_BAIwADANBgkqhkiG9w0BAQsFAAOCAQEAtjGoKNeTOK0pAIoNf3mjoD3PLgybH2L6z7"
                           "SKnlWVd6dRbJWbZCsY8AxMdyKNGfnUQiJcEmi9IxigjGoXcwZPApnJm7JDike7Z7HQ2yUrlJZ-EgFamivp5C3UVCaIk"
                           "GH-HyJW_vh23XOZMkaDcRqwbeq8b0Voavnu4YF5bCM7PtnsPcCsvfL5DahPGSfpc9YyANG49OQBOZolNF3MBKKrspOA"
                           "I7RfW0JSQY0NUnWFYx9hxFbNuYsKFN4NblJ_Zz9tMk1YYSkTJ6VfxHTo5tfIcaLfZ1dIrMeY12-WevjMufFW_qB4Er"
                           "Y5Gjft3cbiZBELmbQ9QLUyLX78lHiLC9pJImhhdXRoRGF0YVjE1kwVsywYDmugu2qhEi7LiS8tgyaE5XqILRqvKXkZ-"
                           "1pFAAAABC_AV5-BE0fqsRa7Wo25ICoAQIwkrRnq993po4HbKnUzQuq90bg6wFf8w0ulx8kSxw_5osFUpDm5Ct4B4JeL"
                           "F1B4rpd3Cy4iAZT0msTxhwXVrAalAQIDJiABIVggwD4LMXnu6jGwvc-PwbT46HLfUFAp6flASQh4CuEsACIiWCDKyZP"
                           "LKFfXGZa--6Gjbp0dmq_fDIYWYVapphWk6WodBA"}
        with self.app.test_request_context('/token/init',
                                           method='POST',
                                           data=data,
                                           headers=headers):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res)

        # Trigger all 3 token
        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"user": "hans", "pass": pin},
                                           headers=headers), patch(
            'privacyidea.lib.tokens.webauthntoken.WebAuthnTokenClass._get_nonce') as mock_nonce:
            mock_nonce.return_value = webauthn_b64_decode("Z1osHXV_kbmE0Jg5S2zkBWUKI3ZO6UYO-hkzBv-YypA")
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res)
            j = res.json
            detail = j.get("detail")
            multichallenge = detail.get("multi_challenge")
            self.assertEqual(3, len(multichallenge))
            transaction_id = detail.get("transaction_id")
            self.assertEqual("CHALLENGE", j.get("result").get("authentication"))

        # Remove the TokenCredentialIdHash and TokenInfo entries so the token has to be found via the transaction_id
        # This simulates the case of webauthn token that are present pre 3.11. When they are used in 3.11, they will
        # create these entries.
        credential_id = "jCStGer33emjgdsqdTNC6r3RuDrAV_zDS6XHyRLHD_miwVSkObkK3gHgl4sXUHiul3cLLiIBlPSaxPGHBdWsBg"
        credential_id_hash = hash_credential_id(credential_id)
        tcih = TokenCredentialIdHash.query.filter_by(credential_id_hash=credential_id_hash).one()
        self.assertTrue(tcih)
        tcih.delete()
        token_info_entry = (TokenInfo.query.filter(TokenInfo.Key == "credential_id_hash")
                            .filter(text_column_equals(TokenInfo.Value, credential_id_hash)).first())
        self.assertTrue(token_info_entry)
        token_info_entry.delete()

        # For WebAuthn token, the userHandle is the serial
        user_handle = bytes_to_base64url(webauthn_serial.encode())
        data = {
            "authenticatordata": "1kwVsywYDmugu2qhEi7LiS8tgyaE5XqILRqvKXkZ-1oBAAAACA",
            "clientdata": "eyJ0eXBlIjoid2ViYXV0aG4uZ2V0IiwiY2hhbGxlbmdlIjoiWjFvc0hYVl9rYm1FMEpnNVMyemtCV1VLSTNaTzZVWU8t"
                          "aGt6QnYtWXlwQSIsIm9yaWdpbiI6Imh0dHBzOi8vcGkuZnJpdHouYm94OjUwMDAifQ",
            "credentialid": credential_id,
            "signaturedata": "MEYCIQDl9geJO2uBLoedFxpGLhOyxKIhp9CJXdFO0gAp56HgcQIhAO5MRvXN_ZOEl-M_fhIsVJCq4xeVrbME-Mw2C"
                             "AVK_1kh",
            "transaction_id": transaction_id,
            "userHandle": user_handle,
            "username": "hans"
        }
        with self.app.test_request_context('/validate/check', method='POST', data=data, headers=headers):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res)
            j = res.json
            self.assertTrue(j.get("result").get("status"))
            self.assertTrue(j.get("result").get("value"))
            self.assertEqual("ACCEPT", j.get("result").get("authentication"))

        delete_policy("challenge_response")
        remove_token(hotp.get_serial())
        remove_token(totp.get_serial())
        remove_token(webauthn_serial)

    def test_13_reset_all_user_tokens(self):
        """
        A successful WebAuthn authentication goes through _handle_fido2_auth and not
        through check_token_list. The reset_all_user_tokens policy must still reset
        the failcounter of all the user's other tokens.
        """
        delete_policy("wan1")
        delete_policy("wan2")

        set_policy("wan1", scope=SCOPE.ENROLL, action="webauthn_relying_party_id=fritz.box")
        set_policy("wan2", scope=SCOPE.ENROLL, action="webauthn_relying_party_name=fritz.box")
        set_policy("challenge_response", scope=SCOPE.AUTH, action=f"{PolicyAction.CHALLENGERESPONSE}=totp hotp")

        pin = "12"
        user = User("hans", self.realm1)
        hotp = init_token({"type": "hotp", "pin": pin, "genkey": "1"}, user=user)
        totp = init_token({"type": "totp", "pin": pin, "genkey": "1"}, user=user)
        headers = {"authorization": self.at,
                   "Host": "pi.fritz.box:5000",
                   "Origin": "https://pi.fritz.box:5000"}

        # Enroll WebAuthn via the API
        data = {
            "2stepinit": False,
            "genkey": True,
            "realm": self.realm1,
            "timeStep": 30,
            "type": "webauthn",
            "user": "hans",
            "pin": "12"
        }
        with patch('privacyidea.lib.tokens.webauthntoken.WebAuthnTokenClass._get_nonce') as mock_nonce:
            mock_nonce.return_value = webauthn_b64_decode("RjCK6QlzmOpWN4BwE6xD5tx5P0czKCFemfqMBnAhch0")
            with self.app.test_request_context('/token/init',
                                               method='POST',
                                               data=data,
                                               headers=headers):
                res = self.app.full_dispatch_request()
                self.assertEqual(200, res.status_code, res)
                data = res.json
                webauthn_request = data.get("detail").get("webAuthnRegisterRequest")
                transaction_id = webauthn_request.get("transaction_id")
                webauthn_serial = data.get("detail").get("serial")

        # 2nd enrollment step
        data = {"user": "hans",
                "realm": self.realm1,
                "serial": webauthn_serial,
                "type": "webauthn",
                "transaction_id": transaction_id,
                "clientdata": "eyJ0eXBlIjoid2ViYXV0aG4uY3JlYXRlIiwiY2hhbGxlbmdlIjoiUmpDSzZRbHptT3BXTjRCd0U2eEQ1dHg1UDBj"
                              "ektDRmVtZnFNQm5BaGNoMCIsIm9yaWdpbiI6Imh0dHBzOi8vcGkuZnJpdHouYm94OjUwMDAifQ",
                "regdata": "o2NmbXRmcGFja2VkZ2F0dFN0bXSjY2FsZyZjc2lnWEcwRQIga75EjPA16t5Tck2dwpAE-PoalJVtpqVCauYvZz_FU3c"
                           "CIQCrR-KSlaLQhuuAVkmx0KYkoQIgHDYeZX4Dxi98BW4itGN4NWOBWQLdMIIC2TCCAcGgAwIBAgIJAPDqu31oBEyKMA"
                           "0GCSqGSIb3DQEBCwUAMC4xLDAqBgNVBAMTI1l1YmljbyBVMkYgUm9vdCBDQSBTZXJpYWwgNDU3MjAwNjMxMCAXDTE0M"
                           "DgwMTAwMDAwMFoYDzIwNTAwOTA0MDAwMDAwWjBvMQswCQYDVQQGEwJTRTESMBAGA1UECgwJWXViaWNvIEFCMSIwIAYD"
                           "VQQLDBlBdXRoZW50aWNhdG9yIEF0dGVzdGF0aW9uMSgwJgYDVQQDDB9ZdWJpY28gVTJGIEVFIFNlcmlhbCAyMTA5ND"
                           "Y3Mzc2MFkwEwYHKoZIzj0CAQYIKoZIzj0DAQcDQgAE5mfTO7qcRZuAnvzLaguuLFz8S9eB1XNIPZb96SUfZCzN5sIGV"
                           "RTzM4JGrJlSgAAq0jivvANxttf6w7_LnnnSMKOBgTB_MBMGCisGAQQBgsQKDQEEBQQDBQQDMCIGCSsGAQQBgsQKAgQV"
                           "MS4zLjYuMS40LjEuNDE0ODIuMS43MBMGCysGAQQBguUcAgEBBAQDAgQwMCEGCysGAQQBguUcAQEEBBIEEC_AV5-BE0f"
                           "qsRa7Wo25ICowDAYDVR0TAQH_BAIwADANBgkqhkiG9w0BAQsFAAOCAQEAtjGoKNeTOK0pAIoNf3mjoD3PLgybH2L6z7"
                           "SKnlWVd6dRbJWbZCsY8AxMdyKNGfnUQiJcEmi9IxigjGoXcwZPApnJm7JDike7Z7HQ2yUrlJZ-EgFamivp5C3UVCaIk"
                           "GH-HyJW_vh23XOZMkaDcRqwbeq8b0Voavnu4YF5bCM7PtnsPcCsvfL5DahPGSfpc9YyANG49OQBOZolNF3MBKKrspOA"
                           "I7RfW0JSQY0NUnWFYx9hxFbNuYsKFN4NblJ_Zz9tMk1YYSkTJ6VfxHTo5tfIcaLfZ1dIrMeY12-WevjMufFW_qB4Er"
                           "Y5Gjft3cbiZBELmbQ9QLUyLX78lHiLC9pJImhhdXRoRGF0YVjE1kwVsywYDmugu2qhEi7LiS8tgyaE5XqILRqvKXkZ-"
                           "1pFAAAABC_AV5-BE0fqsRa7Wo25ICoAQIwkrRnq993po4HbKnUzQuq90bg6wFf8w0ulx8kSxw_5osFUpDm5Ct4B4JeL"
                           "F1B4rpd3Cy4iAZT0msTxhwXVrAalAQIDJiABIVggwD4LMXnu6jGwvc-PwbT46HLfUFAp6flASQh4CuEsACIiWCDKyZP"
                           "LKFfXGZa--6Gjbp0dmq_fDIYWYVapphWk6WodBA"}
        with self.app.test_request_context('/token/init',
                                           method='POST',
                                           data=data,
                                           headers=headers):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res)

        # Trigger all 3 token
        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"user": "hans", "pass": pin},
                                           headers=headers), patch(
            'privacyidea.lib.tokens.webauthntoken.WebAuthnTokenClass._get_nonce') as mock_nonce:
            mock_nonce.return_value = webauthn_b64_decode("Z1osHXV_kbmE0Jg5S2zkBWUKI3ZO6UYO-hkzBv-YypA")
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res)
            transaction_id = res.json.get("detail").get("transaction_id")

        # Raise the failcounter of the other tokens and enable the reset policy
        hotp.set_failcount(3)
        totp.set_failcount(2)
        set_policy("reset_all", scope=SCOPE.AUTH, action=PolicyAction.RESETALLTOKENS)

        # Answer the WebAuthn challenge. The userHandle is the serial.
        user_handle = bytes_to_base64url(webauthn_serial.encode())
        data = {
            "authenticatordata": "1kwVsywYDmugu2qhEi7LiS8tgyaE5XqILRqvKXkZ-1oBAAAACA",
            "clientdata": "eyJ0eXBlIjoid2ViYXV0aG4uZ2V0IiwiY2hhbGxlbmdlIjoiWjFvc0hYVl9rYm1FMEpnNVMyemtCV1VLSTNaTzZVWU8t"
                          "aGt6QnYtWXlwQSIsIm9yaWdpbiI6Imh0dHBzOi8vcGkuZnJpdHouYm94OjUwMDAifQ",
            "credentialid": "jCStGer33emjgdsqdTNC6r3RuDrAV_zDS6XHyRLHD_miwVSkObkK3gHgl4sXUHiul3cLLiIBlPSaxPGHBdWsBg",
            "signaturedata": "MEYCIQDl9geJO2uBLoedFxpGLhOyxKIhp9CJXdFO0gAp56HgcQIhAO5MRvXN_ZOEl-M_fhIsVJCq4xeVrbME-Mw2C"
                             "AVK_1kh",
            "transaction_id": transaction_id,
            "userHandle": user_handle,
            "username": "hans"
        }
        with self.app.test_request_context('/validate/check', method='POST', data=data, headers=headers):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res)
            self.assertTrue(res.json.get("result").get("value"))
            self.assertEqual("ACCEPT", res.json.get("result").get("authentication"))

        # The failcounter of all the user's tokens must have been reset
        self.assertEqual(0, get_one_token(serial=hotp.get_serial()).get_failcount())
        self.assertEqual(0, get_one_token(serial=totp.get_serial()).get_failcount())

        delete_policy("challenge_response")
        delete_policy("reset_all")
        remove_token(hotp.get_serial())
        remove_token(totp.get_serial())
        remove_token(webauthn_serial)

    def test_20_authenticate_other_token(self):
        set_policy("enroll", scope=SCOPE.ADMIN, action=["enrollWEBAUTHN", "enrollHOTP", PolicyAction.ENROLLPIN,
                                                        PolicyAction.TRIGGERCHALLENGE])
        # Ensure that a not readily enrolled WebAuthn token does not disturb the usage
        # of an HOTP token with challenge response.
        # First enrollment step
        with self.app.test_request_context('/token/init',
                                           method='POST',
                                           data={"user": self.username,
                                                 "pin": self.pin,
                                                 "serial": self.serial,
                                                 "type": "webauthn",
                                                 "genkey": 1},
                                           headers={"authorization": self.at,
                                                    "Host": "pi.example.com",
                                                    "Origin": "https://pi.example.com"}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            data = res.json
            webauthn_request = data.get("detail").get("webAuthnRegisterRequest")
            self.assertEqual("Please confirm with your WebAuthn token", webauthn_request.get("message"))

        # The token is now in the client_wait rollout state. We do not do the 2nd enrollment step
        tokens = get_tokens(serial=self.serial)
        self.assertEqual(RolloutState.CLIENTWAIT, tokens[0].rollout_state)

        # Now we create the 2nd token of the user, an HOTP token
        with self.app.test_request_context('/token/init',
                                           method='POST',
                                           data={"user": self.username,
                                                 "pin": self.pin,
                                                 "otpkey": self.otpkey,
                                                 "type": "hotp",
                                                 "serial": "hotpX1"},
                                           headers={"authorization": self.at,
                                                    "Host": "pi.example.com",
                                                    "Origin": "https://pi.example.com"}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            data = res.json
            self.assertTrue(data.get("result").get("status"))
            self.assertTrue(data.get("result").get("value"))
        # We need a policy for HOTP trigger challenge
        set_policy(name="trigpol", scope=SCOPE.AUTH, action="{0!s}=hotp".format(PolicyAction.CHALLENGERESPONSE))
        # Check if the challenge is triggered for the HOTP token
        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"user": self.username,
                                                 "pass": self.pin},
                                           headers={"Host": "pi.example.com",
                                                    "Origin": "https://pi.example.com"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code)
            data = res.json
            transaction_id = data.get("detail").get("transaction_id")
            # The WebAuthn token is disabled because it is not enrolled completely, so there is no data of it
            # But there is a challenge-response message for the HOTP token
            messages = data.get("detail").get("messages")
            self.assertEqual(1, len(messages))
            self.assertIn("please enter otp: ", messages)
            self.assertEqual(1, len(data.get("detail").get("multi_challenge")))

        # Authenticate with HOTP
        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"user": self.username,
                                                 "transaction_id": transaction_id,
                                                 "pass": self.valid_otp_values[0]},
                                           headers={"Host": "pi.example.com",
                                                    "Origin": "https://pi.example.com"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code)
            result = res.json.get("result")
            self.assertTrue(result.get("status"))
            self.assertTrue(result.get("value"))

        # check if the challenge is triggered for the HOTP token via triggerchallenge
        with self.app.test_request_context('/validate/triggerchallenge',
                                           method='POST',
                                           data={"user": self.username},
                                           headers={"authorization": self.at,
                                                    "Host": "pi.example.com",
                                                    "Origin": "https://pi.example.com"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code)
            data = res.json
            transaction_id = data.get("detail").get("transaction_id")

        # Authenticate with HOTP
        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"user": self.username,
                                                 "transaction_id": transaction_id,
                                                 "pass": self.valid_otp_values[1]},
                                           headers={"Host": "pi.example.com",
                                                    "Origin": "https://pi.example.com"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code)
            result = res.json.get("result")
            self.assertTrue(result.get("status"))
            self.assertTrue(result.get("value"))

        delete_policy("trigpol")
        delete_policy("enroll")
        remove_token("hotpX1")
        remove_token(self.serial)

    def _enroll_webauthn(self, serial, client_data, reg_data, mock_nonce):
        # First enrollment step
        with self.app.test_request_context('/token/init',
                                           method='POST',
                                           data={"user": self.username,
                                                 "pin": self.pin,
                                                 "serial": serial,
                                                 "type": "webauthn",
                                                 "genkey": 1},
                                           headers={"authorization": self.at,
                                                    "Origin": "https://pi.fritz.box:5000"}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            data = res.json
            webauthn_request = data.get("detail").get("webAuthnRegisterRequest")
            self.assertEqual("Please confirm with your WebAuthn token", webauthn_request.get("message"))
            transaction_id = webauthn_request.get("transaction_id")

            self._change_challenge_nonce(transaction_id, mock_nonce, serial)

            # Second enrollment step
            with self.app.test_request_context('/token/init',
                                               method='POST',
                                               data={"user": self.username,
                                                     "serial": serial,
                                                     "type": "webauthn",
                                                     "transaction_id": transaction_id,
                                                     "clientdata": client_data,
                                                     "regdata": reg_data},
                                               headers={"authorization": self.at,
                                                        "Origin": "https://pi.fritz.box:5000"}):
                res = self.app.full_dispatch_request()
                self.assertTrue(res.status_code == 200, res)

    def _authenticate_webauthn(self, data):
        with self.app.test_request_context('/validate/check', method='POST', data=data,
                                           headers={"Origin": "https://kc.fritz.box:8443"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res)
            self.assertTrue(res.json.get("result").get("status"))
            self.assertTrue(res.json.get("result").get("value"))
            self.assertEqual("ACCEPT", res.json.get("result").get("authentication"))

    def _change_challenge_nonce(self, transaction_id, new_nonce, serial=None):
        from privacyidea.lib.challenge import get_challenges
        challenge = get_challenges(serial=serial, transaction_id=transaction_id)[0]
        if not challenge:
            self.fail("No challenge found")
        challenge.challenge = new_nonce
        challenge.save()

    def test_30_sign_count_zero(self):
        """
        Some authenticators do not return a real sign count, but instead 0. This is allowed by the spec and should not
        cause any problems. https://w3c.github.io/webauthn/#sctn-sign-counter
        This test uses data recorded from using a passkey on a Macbook.
        """
        delete_policies(["wan1", "wan2"])
        set_policy("wan1", scope=SCOPE.ENROLL, action="webauthn_relying_party_id=fritz.box")
        set_policy("wan2", scope=SCOPE.ENROLL, action="webauthn_relying_party_name=fritz box")
        # Required for Macbook passkey to work because of no or unsupported attestation format
        set_policy("wan3", scope=SCOPE.ENROLL,
                   action="webauthn_authenticator_attestation_level=none, webauthn_authenticator_attestation_form=none")
        serial = "WAN00023620"

        mock_nonce = hexlify_and_unicode(webauthn_b64_decode("q6RYoDdiC8YUCqBas4MMx2663kKdZdYV1q8PJTzmNkE"))
        client_data = ("eyJ0eXBlIjoid2ViYXV0aG4uY3JlYXRlIiwiY2hhbGxlbmdlIjoicTZSWW9EZGlDOFlVQ3FCYXM0TU14MjY2M2tLZFp"
                       "kWVYxcThQSlR6bU5rRSIsIm9yaWdpbiI6Imh0dHBzOi8vcGkuZnJpdHouYm94OjUwMDAiLCJjcm9zc09yaWdpbiI6Zm"
                       "Fsc2V9")
        reg_data = (
            "o2NmbXRkbm9uZWdhdHRTdG10oGhhdXRoRGF0YViY1kwVsywYDmugu2qhEi7LiS8tgyaE5XqILRqvKXkZ-1pdAAAAAAAAAAA"
            "AAAAAAAAAAAAAAAAAFKv96-pAxzqutsqg657wFMw3JxY5pQECAyYgASFYIPsVTkUsjPCSLoBk2Yj1zEp8626I-_LobjfOI"
            "aOdrTlfIlggSXIdmqO_aLKz71Qr-Xg3zMYabPYmUWtT3RsKyjZpTww")
        self._enroll_webauthn(serial, client_data, reg_data, mock_nonce)

        # Trigger the authentication
        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"user": self.username,
                                                 "pass": self.pin},
                                           headers={"Origin": "https://kc.fritz.box:8443"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code)
            data = res.json
            self.assertTrue("transaction_id" in data.get("detail"))
            transaction_id = data.get("detail").get("transaction_id")
            self.assertEqual(serial, data.get("detail").get("serial"))
            self.assertEqual("CHALLENGE", data.get("result").get("authentication"))

        # Update the nonce in the challenge database. The nonce is converted to hex.
        mock_nonce = hexlify_and_unicode(webauthn_b64_decode("V9nbUxzEAyXkt1KzMHYQv6Wky78FNE9911xCo3akjUQ"))
        self._change_challenge_nonce(transaction_id, mock_nonce, serial)

        user_handle = bytes_to_base64url(serial.encode())
        data = {
            "authenticatordata": "1kwVsywYDmugu2qhEi7LiS8tgyaE5XqILRqvKXkZ+1odAAAAAA",
            "clientdata": "eyJ0eXBlIjoid2ViYXV0aG4uZ2V0IiwiY2hhbGxlbmdlIjoiVjluYlV4ekVBeVhrdDFLek1IWVF2NldreTc4Rk5F"
                          "OTkxMXhDbzNha2pVUSIsIm9yaWdpbiI6Imh0dHBzOi8va2MuZnJpdHouYm94Ojg0NDMiLCJjcm9zc09yaWdpbiI6"
                          "ZmFsc2V9",
            "credentialid": "q_3r6kDHOq62yqDrnvAUzDcnFjk",
            "signaturedata": "MEUCIDeFbUlK_Clq2q2gUy1RqDRciMTpx2Ww7AEUwXysZaWfAiEAkvMWut17A5IiEWCO7CAOKMFZ44zIMNdBy"
                             "bGXfhujL_0",
            "transaction_id": transaction_id,
            "userHandle": user_handle,
            "username": self.username
        }
        self._authenticate_webauthn(data)

        delete_policies(["wan1", "wan2", "wan3"])
        remove_token(serial=serial)

    def test_31_webauthn_passkey_login(self):
        """
        If a WebAuthn token is enrolled as a passkey, because the authenticator just always creates passkeys,
        the WebAuthn token can be used with the passkey login. The difference is the encoding of the challenge, which is
        base64url for passkey and hex for WebAuthn.
        This test makes sure the WebAuthnTokenClass can validate challenges that were encoded in base64url.
        """
        delete_policies(["wan1", "wan2"])
        set_policy("wan1", scope=SCOPE.ENROLL, action="webauthn_relying_party_id=fritz.box")
        set_policy("wan2", scope=SCOPE.ENROLL, action="webauthn_relying_party_name=fritz box")
        # Required for Macbook passkey to work because of no or unsupported attestation format
        set_policy("wan3", scope=SCOPE.ENROLL,
                   action="webauthn_authenticator_attestation_level=none, webauthn_authenticator_attestation_form=none")
        serial = "WAN00037300"
        mock_nonce = hexlify_and_unicode(webauthn_b64_decode("u2UUrVcqwF4tlKaZH7nfLM2V0wWZ-1-RPCF1rwsmhEo"))
        reg_data = ("o2NmbXRkbm9uZWdhdHRTdG10oGhhdXRoRGF0YViY1kwVsywYDmugu2qhEi7LiS8tgyaE5XqILRqvKXkZ-1pdAAAAAAAAAAAAAA"
                    "AAAAAAAAAAAAAAFKyhLhHxRLvrqQY8OFUfwMDp5x5rpQECAyYgASFYIJohLFYLJp3Gk7h8oy5M9rjaGsyiffu1HU9plGWySuv-"
                    "Ilgg4bJtPzLqiwWEZWIKIrNFkIoYT8SRwa4bCxUB2OFlba4")
        client_data = ("eyJ0eXBlIjoid2ViYXV0aG4uY3JlYXRlIiwiY2hhbGxlbmdlIjoidTJVVXJWY3F3RjR0bEthWkg3bmZMTTJWMHdXWi0xLVJ"
                       "QQ0YxcndzbWhFbyIsIm9yaWdpbiI6Imh0dHBzOi8vcGkuZnJpdHouYm94OjUwMDAiLCJjcm9zc09yaWdpbiI6ZmFsc2V9")
        self._enroll_webauthn(serial, client_data, reg_data, mock_nonce)

        # Trigger
        with self.app.test_request_context('/validate/initialize',
                                           method='POST',
                                           data={"type": "passkey"},
                                           headers={"Origin": "https://kc.fritz.box:8443"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code)
            data = res.json
            self.assertTrue("transaction_id" in data.get("detail"))
            transaction_id = data.get("detail").get("transaction_id")
            self.assertEqual("CHALLENGE", data.get("result").get("authentication"))

        # Update the nonce in the challenge database. The nonce is base64url encoded for passkey challenges.
        self._change_challenge_nonce(transaction_id, "0Bw6Kfs-i5-rqYvgykgQFpVD8jXYshoDeqKjOn_4x1c")
        data = {
            "userHandle": "V0FOMDAwMzczMDA=",
            "transaction_id": transaction_id,
            "credential_id": "rKEuEfFEu-upBjw4VR_AwOnnHms",
            "clientDataJSON": "eyJ0eXBlIjoid2ViYXV0aG4uZ2V0IiwiY2hhbGxlbmdlIjoiTUVKM05rdG1jeTFwTlMxeWNWbDJaM2xyWjFGR2NG"
                              "WkVPR3BZV1hOb2IwUmxjVXRxVDI1Zk5IZ3hZdyIsIm9yaWdpbiI6Imh0dHBzOi8va2MuZnJpdHouYm94Ojg0NDMi"
                              "LCJjcm9zc09yaWdpbiI6ZmFsc2V9",
            "signature": "MEYCIQCxSkkSc0wMwUdyfZq2sRnBQa2AuBbgz8I/B51wN0TiNQIhAIZplnq87VrRfHcJZBZvk0xuR5nVfg2YGVKoabiuH"
                         "Vcm",
            "authenticatorData": "1kwVsywYDmugu2qhEi7LiS8tgyaE5XqILRqvKXkZ+1odAAAAAA=="
        }

        # Authenticate
        self._authenticate_webauthn(data)

        delete_policies(["wan1", "wan2", "wan3"])
        remove_token(serial=serial)

    def test_31a_webauthn_passkey_login_outside_validity_period(self):
        """
        A WebAuthn token answering with credential_id is subject to its validity period, like every other token.
        """
        delete_policies(["wan1", "wan2"])
        set_policy("wan1", scope=SCOPE.ENROLL, action="webauthn_relying_party_id=fritz.box")
        set_policy("wan2", scope=SCOPE.ENROLL, action="webauthn_relying_party_name=fritz box")
        set_policy("wan3", scope=SCOPE.ENROLL,
                   action="webauthn_authenticator_attestation_level=none, webauthn_authenticator_attestation_form=none")
        serial = "WAN00037300"
        mock_nonce = hexlify_and_unicode(webauthn_b64_decode("u2UUrVcqwF4tlKaZH7nfLM2V0wWZ-1-RPCF1rwsmhEo"))
        reg_data = ("o2NmbXRkbm9uZWdhdHRTdG10oGhhdXRoRGF0YViY1kwVsywYDmugu2qhEi7LiS8tgyaE5XqILRqvKXkZ-1pdAAAAAAAAAAAAAA"
                    "AAAAAAAAAAAAAAFKyhLhHxRLvrqQY8OFUfwMDp5x5rpQECAyYgASFYIJohLFYLJp3Gk7h8oy5M9rjaGsyiffu1HU9plGWySuv-"
                    "Ilgg4bJtPzLqiwWEZWIKIrNFkIoYT8SRwa4bCxUB2OFlba4")
        client_data = ("eyJ0eXBlIjoid2ViYXV0aG4uY3JlYXRlIiwiY2hhbGxlbmdlIjoidTJVVXJWY3F3RjR0bEthWkg3bmZMTTJWMHdXWi0xLVJ"
                       "QQ0YxcndzbWhFbyIsIm9yaWdpbiI6Imh0dHBzOi8vcGkuZnJpdHouYm94OjUwMDAiLCJjcm9zc09yaWdpbiI6ZmFsc2V9")
        self._enroll_webauthn(serial, client_data, reg_data, mock_nonce)

        token = get_one_token(serial=serial)
        token.set_validity_period_end((datetime.now(timezone.utc) - timedelta(days=1)).isoformat())
        token.save()

        with self.app.test_request_context('/validate/initialize', method='POST', data={"type": "passkey"},
                                           headers={"Origin": "https://kc.fritz.box:8443"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code)
            transaction_id = res.json["detail"]["transaction_id"]

        self._change_challenge_nonce(transaction_id, "0Bw6Kfs-i5-rqYvgykgQFpVD8jXYshoDeqKjOn_4x1c")
        data = {
            "userHandle": "V0FOMDAwMzczMDA=",
            "transaction_id": transaction_id,
            "credential_id": "rKEuEfFEu-upBjw4VR_AwOnnHms",
            "clientDataJSON": "eyJ0eXBlIjoid2ViYXV0aG4uZ2V0IiwiY2hhbGxlbmdlIjoiTUVKM05rdG1jeTFwTlMxeWNWbDJaM2xyWjFGR2NG"
                              "WkVPR3BZV1hOb2IwUmxjVXRxVDI1Zk5IZ3hZdyIsIm9yaWdpbiI6Imh0dHBzOi8va2MuZnJpdHouYm94Ojg0NDMi"
                              "LCJjcm9zc09yaWdpbiI6ZmFsc2V9",
            "signature": "MEYCIQCxSkkSc0wMwUdyfZq2sRnBQa2AuBbgz8I/B51wN0TiNQIhAIZplnq87VrRfHcJZBZvk0xuR5nVfg2YGVKoabiuH"
                         "Vcm",
            "authenticatorData": "1kwVsywYDmugu2qhEi7LiS8tgyaE5XqILRqvKXkZ+1odAAAAAA=="
        }
        with self.app.test_request_context('/validate/check', method='POST', data=data,
                                           headers={"Origin": "https://kc.fritz.box:8443"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res)
            self.assertFalse(res.json["result"]["value"], res.json)
            self.assertEqual("REJECT", res.json["result"]["authentication"])

        delete_policies(["wan1", "wan2", "wan3"])
        remove_token(serial=serial)

    def test_34_authz_policy_of_owner_realm_on_usernameless_login(self):
        """
        A WebAuthn token that answers a passkey challenge names no user in the request. An AUTHZ webauthn_req policy
        for the realm of the token owner still applies, and the token has no attestation certificate to match it.
        """
        delete_policies(["wan1", "wan2"])
        set_policy("wan1", scope=SCOPE.ENROLL, action="webauthn_relying_party_id=fritz.box")
        set_policy("wan2", scope=SCOPE.ENROLL, action="webauthn_relying_party_name=fritz box")
        set_policy("wan3", scope=SCOPE.ENROLL,
                   action="webauthn_authenticator_attestation_level=none, webauthn_authenticator_attestation_form=none")
        serial = "WAN00037300"
        mock_nonce = hexlify_and_unicode(webauthn_b64_decode("u2UUrVcqwF4tlKaZH7nfLM2V0wWZ-1-RPCF1rwsmhEo"))
        reg_data = ("o2NmbXRkbm9uZWdhdHRTdG10oGhhdXRoRGF0YViY1kwVsywYDmugu2qhEi7LiS8tgyaE5XqILRqvKXkZ-1pdAAAAAAAAAAAAAA"
                    "AAAAAAAAAAAAAAFKyhLhHxRLvrqQY8OFUfwMDp5x5rpQECAyYgASFYIJohLFYLJp3Gk7h8oy5M9rjaGsyiffu1HU9plGWySuv-"
                    "Ilgg4bJtPzLqiwWEZWIKIrNFkIoYT8SRwa4bCxUB2OFlba4")
        client_data = ("eyJ0eXBlIjoid2ViYXV0aG4uY3JlYXRlIiwiY2hhbGxlbmdlIjoidTJVVXJWY3F3RjR0bEthWkg3bmZMTTJWMHdXWi0xLVJ"
                       "QQ0YxcndzbWhFbyIsIm9yaWdpbiI6Imh0dHBzOi8vcGkuZnJpdHouYm94OjUwMDAiLCJjcm9zc09yaWdpbiI6ZmFsc2V9")
        self.addCleanup(delete_policies, ["wan1", "wan2", "wan3", "authz_req"])
        self._enroll_webauthn(serial, client_data, reg_data, mock_nonce)
        self.addCleanup(remove_token, serial=serial)
        set_policy("authz_req", scope=SCOPE.AUTHZ, realm=self.realm1,
                   action=f"{FIDO2PolicyAction.REQ}=issuer/.*Yubico.*/")

        with self.app.test_request_context('/validate/initialize', method='POST', data={"type": "passkey"},
                                           headers={"Origin": "https://kc.fritz.box:8443"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res.json)
            transaction_id = res.json["detail"]["transaction_id"]
        self._change_challenge_nonce(transaction_id, "0Bw6Kfs-i5-rqYvgykgQFpVD8jXYshoDeqKjOn_4x1c")
        data = {
            "userHandle": "V0FOMDAwMzczMDA=",
            "transaction_id": transaction_id,
            "credential_id": "rKEuEfFEu-upBjw4VR_AwOnnHms",
            "clientDataJSON": "eyJ0eXBlIjoid2ViYXV0aG4uZ2V0IiwiY2hhbGxlbmdlIjoiTUVKM05rdG1jeTFwTlMxeWNWbDJaM2xyWjFGR2NG"
                              "WkVPR3BZV1hOb2IwUmxjVXRxVDI1Zk5IZ3hZdyIsIm9yaWdpbiI6Imh0dHBzOi8va2MuZnJpdHouYm94Ojg0NDMi"
                              "LCJjcm9zc09yaWdpbiI6ZmFsc2V9",
            "signature": "MEYCIQCxSkkSc0wMwUdyfZq2sRnBQa2AuBbgz8I/B51wN0TiNQIhAIZplnq87VrRfHcJZBZvk0xuR5nVfg2YGVKoabiuH"
                         "Vcm",
            "authenticatorData": "1kwVsywYDmugu2qhEi7LiS8tgyaE5XqILRqvKXkZ+1odAAAAAA=="
        }
        self.assertNotIn("user", data)
        with self.app.test_request_context('/validate/check', method='POST', data=data,
                                           headers={"Origin": "https://kc.fritz.box:8443"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(403, res.status_code, res.json)

        delete_policy("authz_req")
        self._authenticate_webauthn(data)

    # Shared enrollment data used across policy tests
    _policy_test_client_data = (
        "eyJ0eXBlIjoid2ViYXV0aG4uY3JlYXRlIiwiY2hhbGxlbmdlIjoibmgwaUJ6MFNNbmRsVnNQUkdM"
        "dk9DUWMtUHByUHhPSmYzMEtlWm1UWFk5NCIsIm9yaWdpbiI6Imh0dHBzOi8vcGkuZXhhbXBsZS5jb"
        "20iLCJjcm9zc09yaWdpbiI6ZmFsc2V9"
    )
    _policy_test_regdata = (
        "o2NmbXRmcGFja2VkZ2F0dFN0bXSjY2FsZyZjc2lnWEgwRgIhANAt-cBR3mZglj13PZPXA3srJYxX"
        "J6v-LzxAhmxZM7AsAiEAxu4gi8AiKOfyhU68HcIBHuIwgjBWJUlt4cIETWFYdetjeDVjgVkCwDCC"
        "ArwwggGkoAMCAQICBAOt8BIwDQYJKoZIhvcNAQELBQAwLjEsMCoGA1UEAxMjWXViaWNvIFUyRiBS"
        "b290IENBIFNlcmlhbCA0NTcyMDA2MzEwIBcNMTQwODAxMDAwMDAwWhgPMjA1MDA5MDQwMDAwMDBa"
        "MG0xCzAJBgNVBAYTAlNFMRIwEAYDVQQKDAlZdWJpY28gQUIxIjAgBgNVBAsMGUF1dGhlbnRpY2F0"
        "b3IgQXR0ZXN0YXRpb24xJjAkBgNVBAMMHVl1YmljbyBVMkYgRUUgU2VyaWFsIDYxNzMwODM0MFkw"
        "EwYHKoZIzj0CAQYIKoZIzj0DAQcDQgAEGZ6HnBYtt9w57kpCoEYWpbMJ_soJL3a-CUj5bW6VyuTM"
        "Zc1UoFnPvcfJsxsrHWwYRHnCwGH0GKqVS1lqLBz6F6NsMGowIgYJKwYBBAGCxAoCBBUxLjMuNi4x"
        "LjQuMS40MTQ4Mi4xLjcwEwYLKwYBBAGC5RwCAQEEBAMCBDAwIQYLKwYBBAGC5RwBAQQEEgQQ-iuZ"
        "3J45QlePkkow0jxBGDAMBgNVHRMBAf8EAjAAMA0GCSqGSIb3DQEBCwUAA4IBAQAo67Nn_tHY8OKJ"
        "68qf9tgHV8YOmuV8sXKMmxw4yru9hNkjfagxrCGUnw8t_Awxa_2xdbNuY6Iru1gOrcpSgNB5hA5a"
        "HiVyYlo7-4dgM9v7IqlpyTi4nOFxNZQAoSUtlwKpEpPVRRnpYN0izoon6wXrfnm3UMAC_tkBa3Ee"
        "ya10UBvZFMu-jtlXEoG3T0TrB3zmHssGq4WpclUmfujjmCv0PwyyGjgtI1655M5tspjEBUJQQCMr"
        "K2HhDNcMYhW8A7fpQHG3DhLRxH-WZVou-Z1M5Vp_G0sf-RTuE22eYSBHFIhkaYiARDEWZTiJuGSG"
        "2cnJ_7yThUU1abNFdEuMoLQ3aGF1dGhEYXRhWMSjeab27q-5pV43jBGANOJ1Hmgvq58tMKsT0hJV"
        "hs4ZR0EAAAD4-iuZ3J45QlePkkow0jxBGABAkNhnmLSbmlUebUHbpXxU-zMfqtnIqT5y2E3sfQgW"
        "wE1FlUGvPg_c4zNcIucBnQAN8qTHJ8clzq7v5oQnnJz7T6UBAgMmIAEhWCBARZY9ak9nT6EI-dwL"
        "uj0TB5-XjlmAvivyWLi9WSI7pCJYIEJicw0LtP_hdy8yh6ANEUXBJsWtkGDci9DcN1rDG1tE"
    )
    # AAGUID extracted from the regdata above: fa2b99dc-9e39-4257-8f92-4a30d23c4118
    _yubikey_aaguid = "fa2b99dc-9e39-4257-8f92-4a30d23c4118"

    def _do_first_enrollment_step(self, serial):
        """Helper: perform first enrollment step, patch nonce, return transaction_id."""
        with self.app.test_request_context('/token/init',
                                           method='POST',
                                           data={"user": self.username,
                                                 "pin": self.pin,
                                                 "serial": serial,
                                                 "type": "webauthn",
                                                 "genkey": 1},
                                           headers={"authorization": self.at,
                                                    "Host": "pi.example.com",
                                                    "Origin": "https://pi.example.com"}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res)
            data = res.json
            webauthn_request = data.get("detail").get("webAuthnRegisterRequest")
            transaction_id = webauthn_request.get("transaction_id")

        # Patch the nonce to match the recorded client_data / regdata
        recorded_nonce = "nh0iBz0SMndlVsPRGLvOCQc-PprPxOJf30KeZmTXY94"
        recorded_nonce_hex = hexlify_and_unicode(webauthn_b64_decode(recorded_nonce))
        from privacyidea.lib.challenge import get_challenges
        chal = get_challenges(serial=serial, transaction_id=transaction_id)[0]
        chal.challenge = recorded_nonce_hex
        chal.save()
        return transaction_id

    def _do_second_enrollment_step(self, serial, transaction_id):
        """Helper: perform second enrollment step, return (status_code, response_json)."""
        with self.app.test_request_context('/token/init',
                                           method='POST',
                                           data={"user": self.username,
                                                 "pin": self.pin,
                                                 "serial": serial,
                                                 "type": "webauthn",
                                                 "transaction_id": transaction_id,
                                                 "clientdata": self._policy_test_client_data,
                                                 "regdata": self._policy_test_regdata},
                                           headers={"authorization": self.at,
                                                    "Host": "pi.example.com",
                                                    "Origin": "https://pi.example.com"}):
            res = self.app.full_dispatch_request()
            return res.status_code, res.json

    def test_40_webauthn_req_policy_allowed(self):
        """
        Test that enrollment succeeds when the WEBAUTHNACTION.REQ policy matches
        the attestation certificate of the token being enrolled.
        The Yubikey attestation cert issuer is CN=Yubico U2F Root CA Serial 457200631.
        """
        serial = "WAN_REQ_ALLOW"
        set_policy("wan_req_allow",
                   scope=SCOPE.ENROLL,
                   action="{0!s}=issuer/.*Yubico.*/".format(FIDO2PolicyAction.REQ))
        try:
            transaction_id = self._do_first_enrollment_step(serial)
            status_code, data = self._do_second_enrollment_step(serial, transaction_id)
            self.assertEqual(200, status_code, data)
            self.assertTrue(data.get("result").get("status"))
            self.assertTrue(data.get("result").get("value"))
            tokens = get_tokens(serial=serial)
            self.assertEqual(1, len(tokens))
        finally:
            delete_policy("wan_req_allow")
            remove_token(serial)

    def test_41_webauthn_req_policy_blocked(self):
        """
        Test that enrollment is blocked when the WEBAUTHNACTION.REQ policy does NOT match
        the attestation certificate of the token being enrolled.
        """
        serial = "WAN_REQ_BLOCK"
        set_policy("wan_req_block",
                   scope=SCOPE.ENROLL,
                   action="{0!s}=issuer/.*NonExistentVendor.*/".format(FIDO2PolicyAction.REQ))
        try:
            transaction_id = self._do_first_enrollment_step(serial)
            status_code, data = self._do_second_enrollment_step(serial, transaction_id)
            self.assertEqual(403, status_code, data)
            self.assertFalse(data.get("result").get("status"))
            tokens = get_tokens(serial=serial)
            for tok in tokens:
                self.assertNotEqual(RolloutState.ENROLLED, tok.rollout_state)
        finally:
            delete_policy("wan_req_block")
            remove_token(serial)

    def test_42_webauthn_authenticator_selection_list_allowed(self):
        """
        Test that enrollment succeeds when the WEBAUTHNACTION.AUTHENTICATOR_SELECTION_LIST
        policy contains the AAGUID of the token being enrolled.
        The AAGUID in the test regdata is fa2b99dc-9e39-4257-8f92-4a30d23c4118.
        """
        serial = "WAN_AAGUID_ALLOW"
        set_policy("wan_aaguid_allow",
                   scope=SCOPE.ENROLL,
                   action="{0!s}={1!s}".format(FIDO2PolicyAction.AUTHENTICATOR_SELECTION_LIST,
                                               self._yubikey_aaguid))
        try:
            transaction_id = self._do_first_enrollment_step(serial)
            status_code, data = self._do_second_enrollment_step(serial, transaction_id)
            self.assertEqual(200, status_code, data)
            self.assertTrue(data.get("result").get("status"))
            self.assertTrue(data.get("result").get("value"))
            tokens = get_tokens(serial=serial)
            self.assertEqual(1, len(tokens))
        finally:
            delete_policy("wan_aaguid_allow")
            remove_token(serial)

    def test_43_webauthn_authenticator_selection_list_blocked(self):
        """
        Test that enrollment is blocked when the WEBAUTHNACTION.AUTHENTICATOR_SELECTION_LIST
        policy does NOT contain the AAGUID of the token being enrolled.
        """
        serial = "WAN_AAGUID_BLOCK"
        set_policy("wan_aaguid_block",
                   scope=SCOPE.ENROLL,
                   action="{0!s}=00000000-0000-0000-0000-000000000000".format(
                       FIDO2PolicyAction.AUTHENTICATOR_SELECTION_LIST))
        try:
            transaction_id = self._do_first_enrollment_step(serial)
            status_code, data = self._do_second_enrollment_step(serial, transaction_id)
            self.assertEqual(403, status_code, data)
            self.assertFalse(data.get("result").get("status"))
            tokens = get_tokens(serial=serial)
            for tok in tokens:
                self.assertNotEqual(RolloutState.ENROLLED, tok.rollout_state)
        finally:
            delete_policy("wan_aaguid_block")
            remove_token(serial)

    def test_44_challenge_listing_censors_registration_nonce(self):
        """
        The challenge listing censors the nonce of a WebAuthn token that waits for its registration.
        """
        serial = "WAN_LISTING_NONCE"
        try:
            transaction_id = self._do_first_enrollment_step(serial)
            with self.app.test_request_context(f'/token/challenges/{serial}', method='GET',
                                               headers={"Authorization": self.at}):
                res = self.app.full_dispatch_request()
                self.assertEqual(200, res.status_code, res.json)
                challenges = res.json["result"]["value"]["challenges"]
            self.assertEqual([transaction_id], [challenge["transaction_id"] for challenge in challenges])
            self.assertEqual(CENSORED, challenges[0]["challenge"], challenges)
        finally:
            remove_token(serial)

    def _enroll_uv_token(self) -> tuple[str, dict]:
        """
        Enroll the WebAuthn token of the user verification tests for hans with the PIN 12. Returns its serial and the
        request headers.
        """
        headers = {"authorization": self.at,
                   "Host": "pi.fritz.box:5000",
                   "Origin": "https://pi.fritz.box:5000"}

        # Enroll WebAuthn via the API
        data = {
            "2stepinit": False,
            "genkey": True,
            "realm": self.realm1,
            "timeStep": 30,
            "type": "webauthn",
            "user": "hans",
            "pin": "12"
        }
        with patch('privacyidea.lib.tokens.webauthntoken.WebAuthnTokenClass._get_nonce') as mock_nonce:
            mock_nonce.return_value = webauthn_b64_decode("RjCK6QlzmOpWN4BwE6xD5tx5P0czKCFemfqMBnAhch0")
            with self.app.test_request_context('/token/init',
                                               method='POST',
                                               data=data,
                                               headers=headers):
                res = self.app.full_dispatch_request()
                self.assertEqual(200, res.status_code, res)
                data = res.json
                webauthn_request = data.get("detail").get("webAuthnRegisterRequest")
                transaction_id = webauthn_request.get("transaction_id")
                webauthn_serial = data.get("detail").get("serial")

        # 2nd enrollment step
        data = {"user": "hans",
                "realm": self.realm1,
                "serial": webauthn_serial,
                "type": "webauthn",
                "transaction_id": transaction_id,
                "clientdata": "eyJ0eXBlIjoid2ViYXV0aG4uY3JlYXRlIiwiY2hhbGxlbmdlIjoiUmpDSzZRbHptT3BXTjRCd0U2eEQ1dHg1UDBj"
                              "ektDRmVtZnFNQm5BaGNoMCIsIm9yaWdpbiI6Imh0dHBzOi8vcGkuZnJpdHouYm94OjUwMDAifQ",
                "regdata": "o2NmbXRmcGFja2VkZ2F0dFN0bXSjY2FsZyZjc2lnWEcwRQIga75EjPA16t5Tck2dwpAE-PoalJVtpqVCauYvZz_FU3c"
                           "CIQCrR-KSlaLQhuuAVkmx0KYkoQIgHDYeZX4Dxi98BW4itGN4NWOBWQLdMIIC2TCCAcGgAwIBAgIJAPDqu31oBEyKMA"
                           "0GCSqGSIb3DQEBCwUAMC4xLDAqBgNVBAMTI1l1YmljbyBVMkYgUm9vdCBDQSBTZXJpYWwgNDU3MjAwNjMxMCAXDTE0M"
                           "DgwMTAwMDAwMFoYDzIwNTAwOTA0MDAwMDAwWjBvMQswCQYDVQQGEwJTRTESMBAGA1UECgwJWXViaWNvIEFCMSIwIAYD"
                           "VQQLDBlBdXRoZW50aWNhdG9yIEF0dGVzdGF0aW9uMSgwJgYDVQQDDB9ZdWJpY28gVTJGIEVFIFNlcmlhbCAyMTA5ND"
                           "Y3Mzc2MFkwEwYHKoZIzj0CAQYIKoZIzj0DAQcDQgAE5mfTO7qcRZuAnvzLaguuLFz8S9eB1XNIPZb96SUfZCzN5sIGV"
                           "RTzM4JGrJlSgAAq0jivvANxttf6w7_LnnnSMKOBgTB_MBMGCisGAQQBgsQKDQEEBQQDBQQDMCIGCSsGAQQBgsQKAgQV"
                           "MS4zLjYuMS40LjEuNDE0ODIuMS43MBMGCysGAQQBguUcAgEBBAQDAgQwMCEGCysGAQQBguUcAQEEBBIEEC_AV5-BE0f"
                           "qsRa7Wo25ICowDAYDVR0TAQH_BAIwADANBgkqhkiG9w0BAQsFAAOCAQEAtjGoKNeTOK0pAIoNf3mjoD3PLgybH2L6z7"
                           "SKnlWVd6dRbJWbZCsY8AxMdyKNGfnUQiJcEmi9IxigjGoXcwZPApnJm7JDike7Z7HQ2yUrlJZ-EgFamivp5C3UVCaIk"
                           "GH-HyJW_vh23XOZMkaDcRqwbeq8b0Voavnu4YF5bCM7PtnsPcCsvfL5DahPGSfpc9YyANG49OQBOZolNF3MBKKrspOA"
                           "I7RfW0JSQY0NUnWFYx9hxFbNuYsKFN4NblJ_Zz9tMk1YYSkTJ6VfxHTo5tfIcaLfZ1dIrMeY12-WevjMufFW_qB4Er"
                           "Y5Gjft3cbiZBELmbQ9QLUyLX78lHiLC9pJImhhdXRoRGF0YVjE1kwVsywYDmugu2qhEi7LiS8tgyaE5XqILRqvKXkZ-"
                           "1pFAAAABC_AV5-BE0fqsRa7Wo25ICoAQIwkrRnq993po4HbKnUzQuq90bg6wFf8w0ulx8kSxw_5osFUpDm5Ct4B4JeL"
                           "F1B4rpd3Cy4iAZT0msTxhwXVrAalAQIDJiABIVggwD4LMXnu6jGwvc-PwbT46HLfUFAp6flASQh4CuEsACIiWCDKyZP"
                           "LKFfXGZa--6Gjbp0dmq_fDIYWYVapphWk6WodBA"}
        with self.app.test_request_context('/token/init',
                                           method='POST',
                                           data=data,
                                           headers=headers):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res)

        return webauthn_serial, headers

    @staticmethod
    def _uv_answer(webauthn_serial: str, transaction_id: str) -> dict:
        """
        The answer of the token enrolled by _enroll_uv_token to the challenge with the nonce
        Z1osHXV_kbmE0Jg5S2zkBWUKI3ZO6UYO-hkzBv-YypA, without user verification.
        """
        user_handle = bytes_to_base64url(webauthn_serial.encode())
        credential_id = "jCStGer33emjgdsqdTNC6r3RuDrAV_zDS6XHyRLHD_miwVSkObkK3gHgl4sXUHiul3cLLiIBlPSaxPGHBdWsBg"
        return {
            "authenticatordata": "1kwVsywYDmugu2qhEi7LiS8tgyaE5XqILRqvKXkZ-1oBAAAACA",
            "clientdata": "eyJ0eXBlIjoid2ViYXV0aG4uZ2V0IiwiY2hhbGxlbmdlIjoiWjFvc0hYVl9rYm1FMEpnNVMyemtCV1VLSTNaTzZVWU8t"
                          "aGt6QnYtWXlwQSIsIm9yaWdpbiI6Imh0dHBzOi8vcGkuZnJpdHouYm94OjUwMDAifQ",
            "credentialid": credential_id,
            "signaturedata": "MEYCIQDl9geJO2uBLoedFxpGLhOyxKIhp9CJXdFO0gAp56HgcQIhAO5MRvXN_ZOEl-M_fhIsVJCq4xeVrbME-Mw2C"
                             "AVK_1kh",
            "transaction_id": transaction_id,
            "userHandle": user_handle,
            "username": "hans"
        }

    def _assert_failed_answer_reasons(self, transaction_id: str, webauthn_serial: str,
                                      expected_reasons: list[AuthEventReason]) -> None:
        """
        The challenge has one failed answer for each expected reason, in this order. The event type of each answer is
        CHALLENGE_ANSWERED_FAIL, also when the user verification is missing.
        """
        entries = assert_authentication_log(
            [AuthEventType.CHALLENGE_TRIGGERED] + [AuthEventType.CHALLENGE_ANSWERED_FAIL] * len(expected_reasons),
            transaction_id=transaction_id, same_attempt=False)
        for failed_answer, expected_reason in zip(entries.all[1:], expected_reasons):
            self.assertEqual([str(expected_reason)], [row.reason for row in failed_answer.reasons])
            self.assertEqual({webauthn_serial: str(expected_reason)},
                             failed_answer.other_info["reason_detail"]["reasons"])

    def test_32_authenticate_wrong_uv(self):
        """
        Test that authentication fails if UV is required but not provided in authenticator data.
        """
        delete_policies(["wan1", "wan2", "wan3", "uv_req"])
        set_policy("wan1", scope=SCOPE.ENROLL, action="webauthn_relying_party_id=fritz.box")
        set_policy("wan2", scope=SCOPE.ENROLL, action="webauthn_relying_party_name=fritz box")
        set_policy("uv_req", scope=SCOPE.AUTH, action="webauthn_user_verification_requirement=required")

        webauthn_serial, headers = self._enroll_uv_token()

        # Trigger auth
        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"user": "hans", "pass": "12"},
                                           headers=headers), patch(
            'privacyidea.lib.tokens.webauthntoken.WebAuthnTokenClass._get_nonce') as mock_nonce:
            mock_nonce.return_value = webauthn_b64_decode("Z1osHXV_kbmE0Jg5S2zkBWUKI3ZO6UYO-hkzBv-YypA")
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res)
            j = res.json
            detail = j.get("detail")
            transaction_id = detail.get("transaction_id")

            # Check that userVerification is set to required in the challenge data
            sign_req = detail.get("attributes", {}).get("webAuthnSignRequest", {})
            self.assertEqual("required", sign_req.get("userVerification"))

        # A forged answer without user verification is a wrong answer. The signature is checked first.
        forged_data = {**self._uv_answer(webauthn_serial, transaction_id), "signaturedata": "wrong_signature"}
        with self.app.test_request_context('/validate/check', method='POST', data=forged_data, headers=headers):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res.json)
            self.assertEqual("REJECT", res.json.get("result").get("authentication"), res.json)

        data = self._uv_answer(webauthn_serial, transaction_id)
        with self.app.test_request_context('/validate/check', method='POST', data=data, headers=headers):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res)
            j = res.json
            self.assertTrue(j.get("result").get("status"))
            self.assertFalse(j.get("result").get("value"))
            self.assertEqual("REJECT", j.get("result").get("authentication"))
        self._assert_failed_answer_reasons(transaction_id, webauthn_serial,
                                           [AuthEventReason.CHALLENGE_WRONG_RESPONSE,
                                            AuthEventReason.USER_VERIFICATION_MISSING])

        delete_policies(["wan1", "wan2", "uv_req"])
        remove_token(webauthn_serial)

    def test_32a_authenticate_wrong_uv_triggered_by_serial(self):
        """
        A challenge triggered with the serial of the token requires the user verification of the owner's realm.
        """
        delete_policies(["wan1", "wan2", "wan3", "uv_req"])
        set_policy("wan1", scope=SCOPE.ENROLL, action="webauthn_relying_party_id=fritz.box")
        set_policy("wan2", scope=SCOPE.ENROLL, action="webauthn_relying_party_name=fritz box")
        set_policy("uv_req", scope=SCOPE.AUTH, action="webauthn_user_verification_requirement=required",
                   realm=self.realm1)
        webauthn_serial, headers = self._enroll_uv_token()

        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           data={"serial": webauthn_serial, "pass": "12"},
                                           headers=headers), patch(
            'privacyidea.lib.tokens.webauthntoken.WebAuthnTokenClass._get_nonce') as mock_nonce:
            mock_nonce.return_value = webauthn_b64_decode("Z1osHXV_kbmE0Jg5S2zkBWUKI3ZO6UYO-hkzBv-YypA")
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res.json)
            detail = res.json.get("detail")
            transaction_id = detail.get("transaction_id")
            sign_req = detail.get("attributes", {}).get("webAuthnSignRequest", {})
            self.assertEqual("required", sign_req.get("userVerification"), res.json)

        data = self._uv_answer(webauthn_serial, transaction_id)
        with self.app.test_request_context('/validate/check', method='POST', data=data, headers=headers):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res.json)
            self.assertEqual("REJECT", res.json.get("result").get("authentication"), res.json)
        self._assert_failed_answer_reasons(transaction_id, webauthn_serial,
                                           [AuthEventReason.USER_VERIFICATION_MISSING])

        delete_policies(["wan1", "wan2", "uv_req"])
        remove_token(webauthn_serial)

    def test_32b_auth_reason_of_a_missing_user_verification(self):
        """
        At /auth, a valid WebAuthn answer without the required user verification gets the reason
        USER_VERIFICATION_MISSING. A forged answer without the user verification keeps CHALLENGE_WRONG_RESPONSE. The
        current WebUI sends the answer with credential_id, the old WebUI with credentialid and the username, which
        /auth checks like a password.
        """
        delete_policies(["wan1", "wan2", "wan3", "uv_req"])
        set_policy("wan1", scope=SCOPE.ENROLL, action="webauthn_relying_party_id=fritz.box")
        set_policy("wan2", scope=SCOPE.ENROLL, action="webauthn_relying_party_name=fritz box")
        set_policy("uv_req", scope=SCOPE.AUTH, action="webauthn_user_verification_requirement=required")
        set_policy("webui_login", scope=SCOPE.WEBUI, action=f"{PolicyAction.LOGINMODE}={LOGINMODE.PRIVACYIDEA}")
        webauthn_serial, headers = self._enroll_uv_token()
        self.addCleanup(remove_token, webauthn_serial)
        self.addCleanup(delete_policies, ["wan1", "wan2", "uv_req", "webui_login"])

        def current_webui_answer(answer: dict) -> dict:
            return {"authenticatorData": answer["authenticatordata"], "clientDataJSON": answer["clientdata"],
                    "credential_id": answer["credentialid"], "signature": answer["signaturedata"],
                    "userHandle": answer["userHandle"], "transaction_id": answer["transaction_id"]}

        def old_webui_answer(answer: dict) -> dict:
            return {**answer, "password": ""}

        # The WebUI, its answer format, a forged signature, the expected reason
        cases = [
            ("current", current_webui_answer, False, AuthEventReason.USER_VERIFICATION_MISSING),
            ("current", current_webui_answer, True, AuthEventReason.CHALLENGE_WRONG_RESPONSE),
            ("old", old_webui_answer, False, AuthEventReason.USER_VERIFICATION_MISSING),
            ("old", old_webui_answer, True, AuthEventReason.CHALLENGE_WRONG_RESPONSE),
        ]
        for webui, build_answer, forged, expected_reason in cases:
            with self.subTest(webui=webui, forged=forged):
                with self.app.test_request_context('/validate/check', method='POST',
                                                   data={"user": "hans", "pass": "12"}, headers=headers), patch(
                        'privacyidea.lib.tokens.webauthntoken.WebAuthnTokenClass._get_nonce') as mock_nonce:
                    mock_nonce.return_value = webauthn_b64_decode("Z1osHXV_kbmE0Jg5S2zkBWUKI3ZO6UYO-hkzBv-YypA")
                    res = self.app.full_dispatch_request()
                    self.assertEqual("CHALLENGE", res.json["result"]["authentication"], res.json)
                    transaction_id = res.json["detail"]["transaction_id"]

                answer = self._uv_answer(webauthn_serial, transaction_id)
                if forged:
                    answer["signaturedata"] = "wrong_signature"
                with self.app.test_request_context('/auth', method='POST', data=build_answer(answer),
                                                   headers={key: value for key, value in headers.items()
                                                            if key != "authorization"}):
                    res = self.app.full_dispatch_request()
                    self.assertEqual(401, res.status_code, res.json)
                self._assert_failed_answer_reasons(transaction_id, webauthn_serial, [expected_reason])

    def test_33_enroll_wrong_uv(self):
        """
        Test that enrollment fails if UV is required but not provided in authenticator data.
        This tests the same attack vector as test_32 but during the enrollment phase.
        """
        delete_policies(["wan1", "wan2", "wan3", "uv_req"])
        set_policy("wan1", scope=SCOPE.ENROLL, action="webauthn_relying_party_id=fritz.box")
        set_policy("wan2", scope=SCOPE.ENROLL, action="webauthn_relying_party_name=fritz box")
        set_policy("uv_req", scope=SCOPE.ENROLL, action="webauthn_user_verification_requirement=required")

        headers = {"authorization": self.at,
                   "Host": "pi.fritz.box:5000",
                   "Origin": "https://pi.fritz.box:5000"}

        # Enroll WebAuthn via the API - First step
        data = {
            "2stepinit": False,
            "genkey": True,
            "realm": self.realm1,
            "timeStep": 30,
            "type": "webauthn",
            "user": "hans",
            "pin": "12"
        }
        with patch('privacyidea.lib.tokens.webauthntoken.WebAuthnTokenClass._get_nonce') as mock_nonce:
            mock_nonce.return_value = webauthn_b64_decode("RjCK6QlzmOpWN4BwE6xD5tx5P0czKCFemfqMBnAhch0")
            with self.app.test_request_context('/token/init',
                                               method='POST',
                                               data=data,
                                               headers=headers):
                res = self.app.full_dispatch_request()
                self.assertEqual(200, res.status_code, res)
                data = res.json
                webauthn_request = data.get("detail").get("webAuthnRegisterRequest")
                transaction_id = webauthn_request.get("transaction_id")
                webauthn_serial = data.get("detail").get("serial")

                # Check that userVerification is set to "required" in the registration request
                self.assertEqual("required", webauthn_request.get("authenticatorSelection", {}).get("userVerification"))

        # 2nd enrollment step - Submit regdata WITHOUT UV flag set in authenticator data
        data = {"user": "hans",
                "realm": self.realm1,
                "serial": webauthn_serial,
                "type": "webauthn",
                "transaction_id": transaction_id,
                "clientdata": "eyJ0eXBlIjoid2ViYXV0aG4uY3JlYXRlIiwiY2hhbGxlbmdlIjoiUmpDSzZRbHptT3BXTjRCd0U2eEQ1dHg1UDBj"
                              "ektDRmVtZnFNQm5BaGNoMCIsIm9yaWdpbiI6Imh0dHBzOi8vcGkuZnJpdHouYm94OjUwMDAifQ",
                # Modified regdata with UV flag cleared (0x45 -> 0x41 in the flags byte)
                "regdata": "o2NmbXRmcGFja2VkZ2F0dFN0bXSjY2FsZyZjc2lnWEcwRQIga75EjPA16t5Tck2dwpAE-PoalJVtpqVCauYvZz_FU3c"
                           "CIQCrR-KSlaLQhuuAVkmx0KYkoQIgHDYeZX4Dxi98BW4itGN4NWOBWQLdMIIC2TCCAcGgAwIBAgIJAPDqu31oBEyKMA"
                           "0GCSqGSIb3DQEBCwUAMC4xLDAqBgNVBAMTI1l1YmljbyBVMkYgUm9vdCBDQSBTZXJpYWwgNDU3MjAwNjMxMCAXDTE0M"
                           "DgwMTAwMDAwMFoYDzIwNTAwOTA0MDAwMDAwWjBvMQswCQYDVQQGEwJTRTESMBAGA1UECgwJWXViaWNvIEFCMSIwIAYD"
                           "VQQLDBlBdXRoZW50aWNhdG9yIEF0dGVzdGF0aW9uMSgwJgYDVQQDDB9ZdWJpY28gVTJGIEVFIFNlcmlhbCAyMTA5ND"
                           "Y3Mzc2MFkwEwYHKoZIzj0CAQYIKoZIzj0DAQcDQgAE5mfTO7qcRZuAnvzLaguuLFz8S9eB1XNIPZb96SUfZCzN5sIGV"
                           "RTzM4JGrJlSgAAq0jivvANxttf6w7_LnnnSMKOBgTB_MBMGCisGAQQBgsQKDQEEBQQDBQQDMCIGCSsGAQQBgsQKAgQV"
                           "MS4zLjYuMS40LjEuNDE0ODIuMS43MBMGCysGAQQBguUcAgEBBAQDAgQwMCEGCysGAQQBguUcAQEEBBIEEC_AV5-BE0f"
                           "qsRa7Wo25ICowDAYDVR0TAQH_BAIwADANBgkqhkiG9w0BAQsFAAOCAQEAtjGoKNeTOK0pAIoNf3mjoD3PLgybH2L6z7"
                           "SKnlWVd6dRbJWbZCsY8AxMdyKNGfnUQiJcEmi9IxigjGoXcwZPApnJm7JDike7Z7HQ2yUrlJZ-EgFamivp5C3UVCaIk"
                           "GH-HyJW_vh23XOZMkaDcRqwbeq8b0Voavnu4YF5bCM7PtnsPcCsvfL5DahPGSfpc9YyANG49OQBOZolNF3MBKKrspOA"
                           "I7RfW0JSQY0NUnWFYx9hxFbNuYsKFN4NblJ_Zz9tMk1YYSkTJ6VfxHTo5tfIcaLfZ1dIrMeY12-WevjMufFW_qB4Er"
                           "Y5Gjft3cbiZBELmbQ9QLUyLX78lHiLC9pJImhhdXRoRGF0YVjE1kwVsywYDmugu2qhEi7LiS8tgyaE5XqILRqvKXkZ-"
                           "1pBAAAABC_AV5-BE0fqsRa7Wo25ICoAQIwkrRnq993po4HbKnUzQuq90bg6wFf8w0ulx8kSxw_5osFUpDm5Ct4B4JeL"
                           "F1B4rpd3Cy4iAZT0msTxhwXVrAalAQIDJiABIVggwD4LMXnu6jGwvc-PwbT46HLfUFAp6flASQh4CuEsACIiWCDKyZP"
                           "LKFfXGZa--6Gjbp0dmq_fDIYWYVapphWk6WodBA"}
        with self.app.test_request_context('/token/init',
                                           method='POST',
                                           data=data,
                                           headers=headers):
            res = self.app.full_dispatch_request()
            # Enrollment should fail because UV flag is not set but policy requires it
            self.assertEqual(400, res.status_code, res)
            j = res.json
            # The error should indicate enrollment failure
            self.assertIn("Could not enroll", j.get("result").get("error").get("message"))

        delete_policies(["wan1", "wan2", "uv_req"])
        try:
            remove_token(webauthn_serial)
        except:
            pass


class WebAuthnAuthorizationTestCase(MyApiTestCase):
    """
    Authentication with a WebAuthn token, answered with the credential id the way current clients do. The AUTHZ
    policies webauthn_req and webauthn_authenticator_selection_list apply on /validate/check and on /auth, and the
    answer is only accepted for the token owner.
    """
    pin = "12"
    headers = {"Host": "pi.fritz.box:5000", "Origin": "https://pi.fritz.box:5000"}
    credential_id = "jCStGer33emjgdsqdTNC6r3RuDrAV_zDS6XHyRLHD_miwVSkObkK3gHgl4sXUHiul3cLLiIBlPSaxPGHBdWsBg"
    # Yubico U2F EE Serial 2109467376, issued by the Yubico U2F Root CA Serial 457200631
    registration_client_data = ("eyJ0eXBlIjoid2ViYXV0aG4uY3JlYXRlIiwiY2hhbGxlbmdlIjoiUmpDSzZRbHptT3BXTjRCd0U2eEQ1dHg1"
                                "UDBjektDRmVtZnFNQm5BaGNoMCIsIm9yaWdpbiI6Imh0dHBzOi8vcGkuZnJpdHouYm94OjUwMDAifQ")
    registration_data = (
        "o2NmbXRmcGFja2VkZ2F0dFN0bXSjY2FsZyZjc2lnWEcwRQIga75EjPA16t5Tck2dwpAE-PoalJVtpqVCauYvZz_FU3cCIQCrR-KSlaLQhuuA"
        "Vkmx0KYkoQIgHDYeZX4Dxi98BW4itGN4NWOBWQLdMIIC2TCCAcGgAwIBAgIJAPDqu31oBEyKMA0GCSqGSIb3DQEBCwUAMC4xLDAqBgNVBAMT"
        "I1l1YmljbyBVMkYgUm9vdCBDQSBTZXJpYWwgNDU3MjAwNjMxMCAXDTE0MDgwMTAwMDAwMFoYDzIwNTAwOTA0MDAwMDAwWjBvMQswCQYDVQQG"
        "EwJTRTESMBAGA1UECgwJWXViaWNvIEFCMSIwIAYDVQQLDBlBdXRoZW50aWNhdG9yIEF0dGVzdGF0aW9uMSgwJgYDVQQDDB9ZdWJpY28gVTJG"
        "IEVFIFNlcmlhbCAyMTA5NDY3Mzc2MFkwEwYHKoZIzj0CAQYIKoZIzj0DAQcDQgAE5mfTO7qcRZuAnvzLaguuLFz8S9eB1XNIPZb96SUfZCzN"
        "5sIGVRTzM4JGrJlSgAAq0jivvANxttf6w7_LnnnSMKOBgTB_MBMGCisGAQQBgsQKDQEEBQQDBQQDMCIGCSsGAQQBgsQKAgQVMS4zLjYuMS40"
        "LjEuNDE0ODIuMS43MBMGCysGAQQBguUcAgEBBAQDAgQwMCEGCysGAQQBguUcAQEEBBIEEC_AV5-BE0fqsRa7Wo25ICowDAYDVR0TAQH_BAIw"
        "ADANBgkqhkiG9w0BAQsFAAOCAQEAtjGoKNeTOK0pAIoNf3mjoD3PLgybH2L6z7SKnlWVd6dRbJWbZCsY8AxMdyKNGfnUQiJcEmi9IxigjGoX"
        "cwZPApnJm7JDike7Z7HQ2yUrlJZ-EgFamivp5C3UVCaIkGH-HyJW_vh23XOZMkaDcRqwbeq8b0Voavnu4YF5bCM7PtnsPcCsvfL5DahPGSfp"
        "c9YyANG49OQBOZolNF3MBKKrspOAI7RfW0JSQY0NUnWFYx9hxFbNuYsKFN4NblJ_Zz9tMk1YYSkTJ6VfxHTo5tfIcaLfZ1dIrMeY12-WevjM"
        "ufFW_qB4ErY5Gjft3cbiZBELmbQ9QLUyLX78lHiLC9pJImhhdXRoRGF0YVjE1kwVsywYDmugu2qhEi7LiS8tgyaE5XqILRqvKXkZ-1pFAAAA"
        "BC_AV5-BE0fqsRa7Wo25ICoAQIwkrRnq993po4HbKnUzQuq90bg6wFf8w0ulx8kSxw_5osFUpDm5Ct4B4JeLF1B4rpd3Cy4iAZT0msTxhwXV"
        "rAalAQIDJiABIVggwD4LMXnu6jGwvc-PwbT46HLfUFAp6flASQh4CuEsACIiWCDKyZPLKFfXGZa--6Gjbp0dmq_fDIYWYVapphWk6WodBA")
    # The assertion does not have the user verification flag set
    authenticator_data = "1kwVsywYDmugu2qhEi7LiS8tgyaE5XqILRqvKXkZ-1oBAAAACA"
    client_data = ("eyJ0eXBlIjoid2ViYXV0aG4uZ2V0IiwiY2hhbGxlbmdlIjoiWjFvc0hYVl9rYm1FMEpnNVMyemtCV1VLSTNaTzZVWU8taGt6QnY"
                   "tWXlwQSIsIm9yaWdpbiI6Imh0dHBzOi8vcGkuZnJpdHouYm94OjUwMDAifQ")
    signature = "MEYCIQDl9geJO2uBLoedFxpGLhOyxKIhp9CJXdFO0gAp56HgcQIhAO5MRvXN_ZOEl-M_fhIsVJCq4xeVrbME-Mw2CAVK_1kh"

    def setUp(self):
        super().setUp()
        self.setUp_user_realms()
        self.user = User("hans", self.realm1)
        self._set_policy("wan1", scope=SCOPE.ENROLL, action="webauthn_relying_party_id=fritz.box")
        self._set_policy("wan2", scope=SCOPE.ENROLL, action="webauthn_relying_party_name=fritz.box")
        self.serial = self._enroll()
        self.addCleanup(remove_token, self.serial)

    def _set_policy(self, name, **kwargs):
        set_policy(name, **kwargs)
        self.addCleanup(self._delete_policy, name)

    @staticmethod
    def _delete_policy(name):
        try:
            delete_policy(name)
        except ResourceNotFoundError:
            pass

    def _enroll(self) -> str:
        data = {"genkey": True, "type": "webauthn", "user": self.user.login, "realm": self.realm1, "pin": self.pin}
        headers = dict(self.headers, authorization=self.at)
        with patch("privacyidea.lib.tokens.webauthntoken.WebAuthnTokenClass._get_nonce") as mock_nonce:
            mock_nonce.return_value = webauthn_b64_decode("RjCK6QlzmOpWN4BwE6xD5tx5P0czKCFemfqMBnAhch0")
            with self.app.test_request_context("/token/init", method="POST", data=data, headers=headers):
                res = self.app.full_dispatch_request()
                self.assertEqual(200, res.status_code, res.json)
                serial = res.json["detail"]["serial"]
                transaction_id = res.json["detail"]["webAuthnRegisterRequest"]["transaction_id"]
        data = {"user": self.user.login, "realm": self.realm1, "serial": serial, "type": "webauthn",
                "transaction_id": transaction_id, "clientdata": self.registration_client_data,
                "regdata": self.registration_data}
        with self.app.test_request_context("/token/init", method="POST", data=data, headers=headers):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res.json)
        return serial

    def _trigger_challenge(self) -> str:
        with patch("privacyidea.lib.tokens.webauthntoken.WebAuthnTokenClass._get_nonce") as mock_nonce:
            mock_nonce.return_value = webauthn_b64_decode("Z1osHXV_kbmE0Jg5S2zkBWUKI3ZO6UYO-hkzBv-YypA")
            with self.app.test_request_context("/validate/check", method="POST", headers=self.headers,
                                               data={"user": self.user.login, "pass": self.pin}):
                res = self.app.full_dispatch_request()
                self.assertEqual(200, res.status_code, res.json)
                self.assertEqual("CHALLENGE", res.json["result"]["authentication"], res.json)
                return res.json["detail"]["transaction_id"]

    def _validate_check(self, transaction_id: str, **extra_data):
        data = {"authenticatordata": self.authenticator_data, "clientdata": self.client_data,
                "credentialid": self.credential_id, "signaturedata": self.signature,
                "transaction_id": transaction_id, "user": self.user.login}
        data.update(extra_data)
        with self.app.test_request_context("/validate/check", method="POST", data=data, headers=self.headers):
            return self.app.full_dispatch_request()

    def _auth(self, transaction_id: str, username: str, **extra_data):
        # The parameter names of the WebUI
        data = {"authenticatorData": self.authenticator_data, "clientDataJSON": self.client_data,
                "credential_id": self.credential_id, "signature": self.signature,
                "transaction_id": transaction_id, "username": username}
        data.update(extra_data)
        with self.app.test_request_context("/auth", method="POST", data=data, headers=self.headers):
            return self.app.full_dispatch_request()

    def _aaguid(self) -> str:
        return str(uuid.UUID(hex=get_one_token(serial=self.serial).get_tokeninfo("aaguid")))

    def test_01_attestation_certificate_requirement(self):
        transaction_id = self._trigger_challenge()
        self._set_policy("authz_req", scope=SCOPE.AUTHZ,
                         action=f"{FIDO2PolicyAction.REQ}=issuer/.*NonExistentVendor.*/")
        res = self._validate_check(transaction_id)
        self.assertEqual(403, res.status_code, res.json)
        self.assertEqual(303, res.json["result"]["error"]["code"], res.json)
        entries = assert_authentication_log([AuthEventType.CHALLENGE_TRIGGERED, AuthEventType.NOT_AUTHORIZED],
                                            transaction_id=transaction_id)
        # The refusal is the response itself, so the entry does not repeat its message
        self.assertNotIn("error", entries[AuthEventType.NOT_AUTHORIZED].other_info or {})

        set_policy("authz_req", scope=SCOPE.AUTHZ, action=f"{FIDO2PolicyAction.REQ}=issuer/.*Yubico.*/")
        res = self._validate_check(transaction_id)
        self.assertEqual(200, res.status_code, res.json)
        self.assertEqual("ACCEPT", res.json["result"]["authentication"], res.json)

    def test_02_authenticator_selection_list(self):
        transaction_id = self._trigger_challenge()
        self._set_policy("authz_aaguid", scope=SCOPE.AUTHZ,
                         action=f"{FIDO2PolicyAction.AUTHENTICATOR_SELECTION_LIST}=00000000-0000-0000-0000-000000000000")
        res = self._validate_check(transaction_id)
        self.assertEqual(403, res.status_code, res.json)

        # The AAGUID is accepted in the form with dashes, as the enrollment policy uses it
        set_policy("authz_aaguid", scope=SCOPE.AUTHZ,
                   action=f"{FIDO2PolicyAction.AUTHENTICATOR_SELECTION_LIST}=00000000-0000-0000-0000-000000000000 "
                          f"{self._aaguid()}")
        res = self._validate_check(transaction_id)
        self.assertEqual(200, res.status_code, res.json)
        self.assertEqual("ACCEPT", res.json["result"]["authentication"], res.json)

    def test_03_authorization_policies_on_auth(self):
        """
        The WebUI sends the WebAuthn second factor with its own parameter names to /auth. The challenge was
        triggered with the PIN, so the policy value for user verification applies, and an assertion without user
        verification is accepted.
        """
        transaction_id = self._trigger_challenge()
        self._set_policy("authz_req", scope=SCOPE.AUTHZ,
                         action=f"{FIDO2PolicyAction.REQ}=issuer/.*NonExistentVendor.*/")
        res = self._auth(transaction_id, self.user.login)
        self.assertEqual(403, res.status_code, res.json)
        self.assertEqual("REJECT", self.find_most_recent_audit_entry(action="POST /auth").get("authentication"))

        delete_policy("authz_req")
        self._set_policy("authz_aaguid", scope=SCOPE.AUTHZ,
                         action=f"{FIDO2PolicyAction.AUTHENTICATOR_SELECTION_LIST}=00000000-0000-0000-0000-000000000000")
        res = self._auth(transaction_id, self.user.login)
        self.assertEqual(403, res.status_code, res.json)

        delete_policy("authz_aaguid")
        res = self._auth(transaction_id, self.user.login)
        self.assertEqual(200, res.status_code, res.json)
        self.assertEqual(self.user.login, res.json["result"]["value"]["username"], res.json)

    def test_04_answer_for_other_user(self):
        transaction_id = self._trigger_challenge()
        res = self._validate_check(transaction_id, user="cornelius")
        self.assertEqual(200, res.status_code, res.json)
        self.assertEqual("REJECT", res.json["result"]["authentication"], res.json)

        res = self._auth(transaction_id, "cornelius")
        self.assertEqual(401, res.status_code, res.json)

        res = self._validate_check(transaction_id)
        self.assertEqual("ACCEPT", res.json["result"]["authentication"], res.json)

    def test_05_credential_id_of_other_token(self):
        """
        An answer that names a credential id other than the one of the token is rejected, and that credential id is
        not recorded for the token.
        """
        transaction_id = self._trigger_challenge()
        other_credential_id = bytes_to_base64url(b"the credential of another token")
        res = self._validate_check(transaction_id, serial=self.serial, credentialid=other_credential_id)
        self.assertEqual(200, res.status_code, res.json)
        self.assertEqual("REJECT", res.json["result"]["authentication"], res.json)
        self.assertIsNone(TokenCredentialIdHash.query.filter_by(
            credential_id_hash=hash_credential_id(other_credential_id)).first())

        res = self._validate_check(transaction_id, serial=self.serial)
        self.assertEqual("ACCEPT", res.json["result"]["authentication"], res.json)

    def test_06_invalid_signature_with_authorization_policy(self):
        """
        The authorization policies are checked for a valid assertion only. An invalid signature is a failed
        authentication, whatever the policies say.
        """
        transaction_id = self._trigger_challenge()
        self._set_policy("authz_req", scope=SCOPE.AUTHZ,
                         action=f"{FIDO2PolicyAction.REQ}=issuer/.*NonExistentVendor.*/")
        invalid_signature = self.signature[:-4] + ("AAAA" if not self.signature.endswith("AAAA") else "BBBB")
        res = self._validate_check(transaction_id, signaturedata=invalid_signature)
        self.assertEqual(200, res.status_code, res.json)
        self.assertEqual("REJECT", res.json["result"]["authentication"], res.json)

        res = self._validate_check(transaction_id)
        self.assertEqual(403, res.status_code, res.json)

    def test_07_authenticator_selection_list_from_request(self):
        """
        Only a policy restricts the authenticators; a request parameter of the same name has no effect.
        """
        transaction_id = self._trigger_challenge()
        res = self._auth(transaction_id, self.user.login, **{
            FIDO2PolicyAction.AUTHENTICATOR_SELECTION_LIST: "00000000-0000-0000-0000-000000000000"})
        self.assertEqual(200, res.status_code, res.json)


class WebAuthnOfflineTestCase(MyApiTestCase):
    """
    This Testcase simulates the enrollment and full authentication with a WebAuthn token.
    """

    username = "cornelius"
    pin = "webauthnpin"
    serial = "WAN0001D434"
    clientdata = "eyJ0eXBlIjoid2ViYXV0aG4uY3JlYXRlIiwiY2hhbGxlbmdlIjoiMGZueEhXNVIybWFPclZydUxK\r\nR3JFR0ZwRm1KSF" \
                 "I0alBFbWVkSjlQdDNoayIsIm9yaWdpbiI6Imh0dHBzOi8vcHVjay5vZmZpY2Uu\r\nbmV0a25pZ2h0cy5pdCIsImNyb3NzT" \
                 "3JpZ2luIjpmYWxzZX0"
    regdata = "o2NmbXRmcGFja2VkZ2F0dFN0bXSjY2FsZyZjc2lnWEcwRQIhAMjdckoGnrQ7mI4afrFD9Gf1eYKX\r\n1nij_v7PsyGb1RXBAiB" \
              "1XH98HGptKlcdtZtPxbL4WZKVOa5Enb09ZZQxycsCOGN4NWOBWQLAMIIC\r\nvDCCAaSgAwIBAgIEA63wEjANBgkqhkiG9w0BAQ" \
              "sFADAuMSwwKgYDVQQDEyNZdWJpY28gVTJGIFJv\r\nb3QgQ0EgU2VyaWFsIDQ1NzIwMDYzMTAgFw0xNDA4MDEwMDAwMDBaGA8yM" \
              "DUwMDkwNDAwMDAwMFow\r\nbTELMAkGA1UEBhMCU0UxEjAQBgNVBAoMCVl1YmljbyBBQjEiMCAGA1UECwwZQXV0aGVudGljYXRv" \
              "\r\nciBBdHRlc3RhdGlvbjEmMCQGA1UEAwwdWXViaWNvIFUyRiBFRSBTZXJpYWwgNjE3MzA4MzQwWTAT\r\nBgcqhkjOPQIBBgg" \
              "qhkjOPQMBBwNCAAQZnoecFi233DnuSkKgRhalswn-ygkvdr4JSPltbpXK5Mxl\r\nzVSgWc-9x8mzGysdbBhEecLAYfQYqpVLWW" \
              "osHPoXo2wwajAiBgkrBgEEAYLECgIEFTEuMy42LjEu\r\nNC4xLjQxNDgyLjEuNzATBgsrBgEEAYLlHAIBAQQEAwIEMDAhBgsrB" \
              "gEEAYLlHAEBBAQSBBD6K5nc\r\nnjlCV4-SSjDSPEEYMAwGA1UdEwEB_wQCMAAwDQYJKoZIhvcNAQELBQADggEBACjrs2f-0djw" \
              "4onr\r\nyp_22AdXxg6a5XyxcoybHDjKu72E2SN9qDGsIZSfDy38DDFr_bF1s25joiu7WA6tylKA0HmEDloe\r\nJXJiWjv7h2A" \
              "z2_siqWnJOLic4XE1lAChJS2XAqkSk9VFGelg3SLOiifrBet-ebdQwAL-2QFrcR7J\r\nrXRQG9kUy76O2VcSgbdPROsHfOYeyw" \
              "arhalyVSZ-6OOYK_Q_DLIaOC0jXrnkzm2ymMQFQlBAIysr\r\nYeEM1wxiFbwDt-lAcbcOEtHEf5ZlWi75nUzlWn8bSx_5FO4Tb" \
              "Z5hIEcUiGRpiIBEMRZlOIm4ZIbZ\r\nycn_vJOFRTVps0V0S4ygtDdoYXV0aERhdGFYxFLyPscdaSzo-TkwLG7jxyp-Etk6ein0" \
              "C_VjHUvB\r\nUOENQQAAAWP6K5ncnjlCV4-SSjDSPEEYAEBG4GUQidTvJywgtJPu7oChPut2o1iNJ_iOXPfzHXTf\r\njjEzZIe" \
              "W3Bu0HACkVidtBc7yDluCtviQWHU0SufOxPrEpQECAyYgASFYID-YUA3c7cOqFtNK6bfB\r\nL3H6BNN7ivKOfFnU5zOIA3X7Il" \
              "ggaKqMkh_8X6Vim6wj6GSq9_zeCvDUgJKeTuo-Nxk_jz0"

    rp_id = "netknights.it"

    recorded_allow_credentials = "RuBlEInU7ycsILST7u6AoT7rdqNYjSf4jlz38x10344xM2SHl" \
                                 "twbtBwApFYnbQXO8g5bgrb4kFh1NErnzsT6xA"

    recorded_challenge = "zphA4XzB8ZHkiGnsQAcqDRn8j8e4h9HcSAQ2mlt0o94"

    refilltokens = []
    user_agents = ["privacyidea-cp/1.1.1 Windows/Laptop-1231312", "privacyidea-cp/2.2.2 ComputerName/PC-ASDASDS"]

    def setUp(self):
        # Set up the WebAuthn Token from the lib test case
        super(MyApiTestCase, self).setUp()
        self.setUp_user_realms()

        set_policy("wan1", scope=SCOPE.ENROLL,
                   action=("webauthn_relying_party_id={0!s}".format(self.rp_id)))
        set_policy("wan2", scope=SCOPE.ENROLL,
                   action="webauthn_relying_party_name=privacyIDEA")

    def test_01_token_init(self):
        payload = {"genkey": 1,
                   "type": "webauthn",
                   "pin": self.pin,
                   "description": "my description",
                   "serial": self.serial,
                   "user": self.username}

        with self.app.test_request_context('/token/init',
                                           method='POST',
                                           data=payload,
                                           headers={"authorization": self.at,
                                                    "Host": "puck.office.netknights.it",
                                                    "Origin": "https://puck.office.netknights.it"}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            data = res.json
            result = data.get("result")
            self.assertTrue(result.get("status"))
            self.assertTrue(result.get("value"))
            detail = data.get("detail")
            self.assertEqual(self.serial, detail.get("serial"))
            web_authn_request = data.get("detail").get("webAuthnRegisterRequest")
            self.assertEqual("Please confirm with your WebAuthn token", web_authn_request.get("message"))
            transaction_id = web_authn_request.get("transaction_id")
            self.assertEqual(web_authn_request.get("attestation"), "direct")

        # We need to change the nonce in the challenge database to use our recorded WebAuthN enrollment data
        recorded_nonce = "0fnxHW5R2maOrVruLJGrEGFpFmJHR4jPEmedJ9Pt3hk"
        recorded_nonce_hex = hexlify_and_unicode(webauthn_b64_decode(recorded_nonce))
        # Update the nonce in the challenge database.
        from privacyidea.lib.challenge import get_challenges
        chal = get_challenges(serial=self.serial, transaction_id=transaction_id)[0]
        chal.challenge = recorded_nonce_hex
        chal.save()

        # 2nd enrollment step
        with self.app.test_request_context('/token/init',
                                           method='POST',
                                           data={"user": self.username,
                                                 "pin": self.pin,
                                                 "serial": self.serial,
                                                 "type": "webauthn",
                                                 "transaction_id": transaction_id,
                                                 "clientdata": self.clientdata,
                                                 "regdata": self.regdata},
                                           headers={"authorization": self.at,
                                                    "Host": "puck.office.netknights.it",
                                                    "Origin": "https://puck.office.netknights.it"}):
            res = self.app.full_dispatch_request()
            self.assertTrue(res.status_code == 200, res)
            data = res.json
            self.assertEqual('my description',
                             data.get("detail").get("webAuthnRegisterResponse").get("subject"))

        # Test, if the token received the automatic description
        tok = get_one_token(serial=self.serial)
        self.assertEqual(tok.token.description, "my description")

        # Attach offline to WebAuthn
        mt = attach_token(self.serial, "offline")
        self.assertEqual("offline", mt.application)
        self.assertEqual(1, mt.id)

    def _trigger_and_modify_challenge(self, headers):
        payload = {"user": self.username,
                   "pass": self.pin}

        with self.app.test_request_context('/validate/check',
                                           method='POST',
                                           environ_base={'REMOTE_ADDR': '10.0.0.17'},
                                           data=payload,
                                           headers=headers):
            res = self.app.full_dispatch_request()

            self.assertEqual(200, res.status_code)
            data = res.json
            self.assertTrue("transaction_id" in data.get("detail"))
            self.assertEqual(self.serial, data.get("detail").get("serial"))
            self.assertEqual("Please confirm with your WebAuthn token (my description)",
                             data.get("detail").get("message"))
            detail = data.get("detail")
            self.assertEqual("webauthn", detail.get("client_mode"))
            web_authn_sign_request = detail.get("attributes").get("webAuthnSignRequest")
            self.assertEqual("netknights.it", web_authn_sign_request.get("rpId"))
            allow_credentials = web_authn_sign_request.get("allowCredentials")
            self.assertEqual(1, len(allow_credentials))
            self.assertEqual(self.recorded_allow_credentials, allow_credentials[0].get("id"))
            transaction_id = detail.get("transaction_id")

            # Update the recorded challenge in the DB
            recorded_challenge_hex = hexlify_and_unicode(webauthn_b64_decode(self.recorded_challenge))
            # Update the nonce in the challenge database.
            from privacyidea.lib.challenge import get_challenges
            chal = get_challenges(serial=self.serial, transaction_id=transaction_id)[0]
            chal.challenge = recorded_challenge_hex
            chal.save()
            return transaction_id

    def _validate_check(self, headers, transaction_id):
        # 2nd authentication step
        payload = {
            "credentialid": "RuBlEInU7ycsILST7u6AoT7rdqNYjSf4jlz38x10344xM2SHltwbtBwApFYnbQXO8g5bgrb4kFh1NErnzsT6xA",
            "clientdata": "eyJ0eXBlIjoid2ViYXV0aG4uZ2V0IiwiY2hhbGxlbmdlIjoienBoQTRYekI4WkhraUduc1FBY3FE\r\nUm44ajhl"
                          "NGg5SGNTQVEybWx0MG85NCIsIm9yaWdpbiI6Imh0dHBzOi8vcHVjay5vZmZpY2UubmV0\r\na25pZ2h0cy5pdCIs"
                          "ImNyb3NzT3JpZ2luIjpmYWxzZX0",
            "signaturedata": "MEYCIQCo7auEWVB0QitS6Hr2GnM9QU3R3ZFdnjVhSKgrbD52lAIhANmt2evYe9JP3MLMeIc1WXpG\r\n2NlUT"
                             "2MHQTQATDoyMdM3",
            "authenticatordata": "UvI-xx1pLOj5OTAsbuPHKn4S2Tp6KfQL9WMdS8FQ4Q0BAAABZQ",
            "user": self.username,
            "pass": "",
            "transaction_id": transaction_id
        }

        # We need the client IP (REMOTE_ADDR) to set the authitems in postpolicy.py:offline_info()
        with self.app.test_request_context('/validate/check',
                                           environ_base={'REMOTE_ADDR': '10.0.0.17'},
                                           method='POST',
                                           data=payload,
                                           headers=headers):
            return self.app.full_dispatch_request()

    def test_02_authenticate(self):
        headers = {"Host": "puck.office.netknights.it",
                   "Origin": "https://puck.office.netknights.it",
                   "User-Agent": self.user_agents[0]}

        for i in range(len(self.user_agents)):
            headers.update({"User-Agent": self.user_agents[i]})
            transaction_id = self._trigger_and_modify_challenge(headers)
            res = self._validate_check(headers, transaction_id)
            self.assertEqual(200, res.status_code)
            data = res.json
            detail = data.get("detail")
            result = data.get("result")
            self.assertTrue(result.get("status"))
            self.assertTrue(result.get("value"))
            self.assertEqual("Found matching challenge", detail.get("message"))
            self.assertIn("serial", detail)
            self.assertIn("auth_items", data)
            auth_items = data.get("auth_items")
            """
            auth_items looks like this:

            {'offline': [
                {'user': 'cornelius',
                 'username': 'cornelius',
                 'refilltoken': '79906cc20567c6ca1e4b452500bb0662e107ce0fa14742c95b7e5c6a1417a519f829318622c1d569',
                 'response': {
                     'pubKey': 'a50102032620012158203f98500ddcedc3aa16d34ae9b7c12...ea3e37193f8f3d',
                     'credentialId': 'RuBlEInU7ycsILST7u6AoT7rdqN...4xM2SHltwbtBwApFYnbQXO8g5bgrb4kFh1NErnzsT6xA',
                     'rpId': 'netknights.it'},
                 'serial': 'WAN0001D434'}]}
            """
            response = auth_items.get("offline")[0].get("response")
            _refill_token = auth_items.get("offline")[0].get("refilltoken")
            # Offline returns the credential ID and the pub key
            self.assertEqual(self.recorded_allow_credentials, response.get("credentialId"))
            self.assertIn("pubKey", response)
            self.assertEqual(self.rp_id, response.get("rpId"))
            self.refilltokens.append(auth_items.get("offline")[0].get("refilltoken"))

            # Set the sign count back to be able to use the same data for authentication again
            token = get_one_token(serial=self.serial)
            if not token:
                self.fail(f"No token found for serial {self.serial}")
            token.set_otp_count(0)

        # Check that the refilltokens are NOT the same
        self.assertEqual(len(set(self.refilltokens)), len(self.user_agents))

    def test_03_authenticate_no_machine_name(self):
        token = get_one_token(serial=self.serial)
        if not token:
            self.fail("No token found for serial {0!s}".format(self.serial))
        # Set the sign count back to be able to use the same data for authentication again
        token.set_otp_count(0)

        headers = {"Host": "puck.office.netknights.it",
                   "Origin": "https://puck.office.netknights.it",
                   "User-Agent": "privacyidea-cp/1.1.1"}

        transaction_id = self._trigger_and_modify_challenge(headers)
        res = self._validate_check(headers, transaction_id)
        self.assertEqual(200, res.status_code)
        data = res.json
        detail = data.get("detail")
        result = data.get("result")
        self.assertTrue(result.get("status"))
        self.assertTrue(result.get("value"))
        self.assertEqual("Found matching challenge", detail.get("message"))
        # There should be no offline auth_items because the computer name is missing
        # but there is no error "blocking" the real result of the authentication
        self.assertIsNone(data.get("auth_items"))

    def _assert_err_905(self, res):
        self.assertEqual(400, res.status_code)
        data = res.json
        self.assertEqual(905, data.get("result").get("error").get("code"))
        self.assertFalse(data.get("result").get("status"))

    def test_04_refill_no_machine_name(self):
        headers = {"Host": "puck.office.netknights.it",
                   "Origin": "https://puck.office.netknights.it"}
        self.assertTrue(len(self.refilltokens) > 0)
        payload = {"refilltoken": self.refilltokens[0], "serial": self.serial, "pass": ""}
        with self.app.test_request_context('/validate/offlinerefill',
                                           environ_base={'REMOTE_ADDR': '10.0.0.17'},
                                           method='POST',
                                           data=payload,
                                           headers=headers):
            res = self.app.full_dispatch_request()
            # In case of offlinerefill, the response should be 400, because the requested operation did not succeed,
            # in contrast to the test above
            self._assert_err_905(res)

    def test_05_refill_per_machine(self):
        headers = {"Host": "puck.office.netknights.it",
                   "Origin": "https://puck.office.netknights.it",
                   "User-Agent": self.user_agents[0]}

        for i in range(len(self.user_agents)):
            payload = {"refilltoken": self.refilltokens[i], "serial": self.serial, "pass": ""}
            headers.update({"User-Agent": self.user_agents[i]})
            with self.app.test_request_context('/validate/offlinerefill',
                                               environ_base={'REMOTE_ADDR': '10.0.0.17'},
                                               method='POST',
                                               data=payload,
                                               headers=headers):
                res = self.app.full_dispatch_request()
                data = res.json
                self.assertEqual(200, res.status_code)
                self.assertTrue(data.get("result").get("status"))
                self.assertIsNotNone(data.get("auth_items"))
                self.assertEqual(self.serial, data.get("auth_items").get("offline")[0].get("serial"))
                self.refilltokens[i] = data.get("auth_items").get("offline")[0].get("refilltoken")

    def test_06_remove_machine(self):
        deleted_count = detach_token(self.serial, "offline")
        self.assertEqual(1, deleted_count)

        # An attempted refill for a detached token should result in an error
        headers = {"Host": "puck.office.netknights.it",
                   "Origin": "https://puck.office.netknights.it",
                   "User-Agent": self.user_agents[0]}

        for i in range(len(self.user_agents)):
            payload = {"refilltoken": self.refilltokens[i], "serial": self.serial, "pass": ""}
            headers.update({"User-Agent": self.user_agents[i]})
            with self.app.test_request_context('/validate/offlinerefill',
                                               environ_base={'REMOTE_ADDR': '10.0.0.17'},
                                               method='POST',
                                               data=payload,
                                               headers=headers):
                res = self.app.full_dispatch_request()
                self._assert_err_905(res)
