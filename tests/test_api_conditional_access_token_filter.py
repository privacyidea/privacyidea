# SPDX-FileCopyrightText: 2026 NetKnights GmbH <https://netknights.it>
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Request-level contract for conditional-access token selection."""
from privacyidea.lib.challenge import get_challenges
from privacyidea.lib.conditional_access.conditions import ConditionOperator, ConditionType
from privacyidea.lib.policies.actions import PolicyAction
from privacyidea.lib.policy import SCOPE, delete_policy, set_policy
from privacyidea.lib.token import get_one_token, init_token, remove_token
from privacyidea.lib.user import User
from privacyidea.lib.utils import AUTH_RESPONSE
from .conditional_access_base import ConditionalAccessApiTestCase


class ConditionalAccessTokenFilterTestCase(ConditionalAccessApiTestCase):
    def setUp(self):
        super().setUp()
        self.authenticate()

    def _enroll(self, kind, user=None, **params):
        user = user or self.user
        serial = f"CAFILTER_{kind}_{user.realm}"
        init_token({"type": kind, "serial": serial, "pin": "pin", **params}, user=user)
        self.addCleanup(remove_token, serial)
        return serial

    def _post(self, path, body, admin=False):
        headers = {"Authorization": self.at} if admin else {}
        with self.app.test_request_context(path, method="POST", json=body, headers=headers):
            res = self.app.full_dispatch_request()
        self.assertEqual(200, res.status_code, res.json)
        self.assertTrue(res.json["result"]["status"], res.json)
        return res.json

    def _rule(self, mode, types, priority=1, **params):
        self._post("/conditionalaccess/policy", {
            "name": f"filter_{priority}", "priority": priority, "target": "token_filter",
            "dry_run": False, "token_filter": {"mode": mode, "token_types": types}, **params,
        }, admin=True)

    def _check(self, password, **params):
        return self._post("/validate/check", {"user": self.username, "pass": password, **params})

    def test_filter_precedes_otp_verification(self):
        hotp = self._enroll("hotp", otpkey=self.otpkey)
        pw = self._enroll("pw", otpkey="secret")
        self._rule("allow", ["pw"])

        rejected = self._check("pin" + self.valid_otp_values[0])
        self.assertIs(False, rejected["result"]["value"], rejected)
        self.assertEqual(0, get_one_token(serial=hotp).get_otp_count())
        self.assertEqual(0, get_one_token(serial=hotp).get_failcount())
        accepted = self._check("pinsecret")
        self.assertIs(True, accepted["result"]["value"], accepted)
        self.assertEqual(pw, accepted["detail"]["serial"])

    def test_filter_precedes_challenge_creation(self):
        hotp = self._enroll("hotp", otpkey=self.otpkey)
        totp = self._enroll("totp", otpkey=self.otpkey)
        set_policy("ca_filter_challenge", scope=SCOPE.AUTH, action=f"{PolicyAction.CHALLENGERESPONSE}=hotp totp")
        self.addCleanup(delete_policy, "ca_filter_challenge")
        self._rule("exclude", ["hotp"])

        for path, body, admin in (("/validate/check", {"user": self.username, "pass": "pin"}, False),
                                  ("/validate/triggerchallenge", {"user": self.username}, True)):
            with self.subTest(path=path):
                result = self._post(path, body, admin=admin)
                self.assertEqual(AUTH_RESPONSE.CHALLENGE, result["result"]["authentication"], result)
                self.assertEqual([totp], [c["serial"] for c in result["detail"]["multi_challenge"]])
                self.assertEqual([], get_challenges(serial=hotp))
                tid = result["detail"]["transaction_id"]
                self.assertEqual(1, len(get_challenges(serial=totp, transaction_id=tid)))

    def test_empty_selection_uses_the_no_token_responses(self):
        hotp = self._enroll("hotp", otpkey=self.otpkey)
        self._rule("exclude", ["hotp"])

        result = self._check("pin" + self.valid_otp_values[0])
        self.assertIs(False, result["result"]["value"], result)
        self.assertEqual(AUTH_RESPONSE.REJECT, result["result"]["authentication"])
        self.assertEqual("The user has no tokens assigned", result["detail"]["message"])
        trigger = self._post("/validate/triggerchallenge", {"user": self.username}, admin=True)
        self.assertEqual(0, trigger["result"]["value"], trigger)
        self.assertEqual([], trigger["detail"]["multi_challenge"])
        self.assertEqual([], get_challenges(serial=hotp))

    def test_allow_lists_intersect_then_exclusions_subtract(self):
        self._enroll("hotp", otpkey=self.otpkey)
        self._enroll("spass", pin="spass-pin")
        self._enroll("pw", otpkey="secret")
        self._rule("allow", ["pw", "hotp"], priority=1)
        self._rule("allow", ["pw", "spass"], priority=2)

        self.assertIs(False, self._check("pin" + self.valid_otp_values[0])["result"]["value"])
        self.assertIs(False, self._check("spass-pin")["result"]["value"])
        self.assertIs(True, self._check("pinsecret")["result"]["value"])
        self._rule("exclude", ["pw"], priority=3)
        self.assertIs(False, self._check("pinsecret")["result"]["value"])

    def test_realm_condition_scopes_filter_to_matching_requests(self):
        self.setUp_user_realm2()
        self._enroll("hotp", otpkey=self.otpkey)
        self._enroll("hotp", user=User(self.username, self.realm2), otpkey=self.otpkey)
        self._rule("exclude", ["hotp"], conditions=[{
            "condition_type": ConditionType.USER_REALM, "operator": ConditionOperator.IN, "value": [self.realm1],
        }])
        password = "pin" + self.valid_otp_values[0]
        self.assertIs(False, self._check(password, realm=self.realm1)["result"]["value"])
        self.assertIs(True, self._check(password, realm=self.realm2)["result"]["value"])

    def test_disabled_and_dry_run_filters_do_not_restrict_selection(self):
        self._enroll("hotp", otpkey=self.otpkey)
        self._rule("exclude", ["hotp"], priority=1, enabled=False)
        self._rule("exclude", ["hotp"], priority=2, dry_run=True)
        self.assertIs(True, self._check("pin" + self.valid_otp_values[0])["result"]["value"])

    def test_client_cannot_replace_server_filter(self):
        hotp = self._enroll("hotp", otpkey=self.otpkey)
        self._rule("allow", ["totp"])
        result = self._check("pin" + self.valid_otp_values[0], token_type="hotp",
                             token_filter={"mode": "allow", "token_types": ["hotp"]})
        self.assertIs(False, result["result"]["value"], result)
        self.assertEqual(0, get_one_token(serial=hotp).get_otp_count())
