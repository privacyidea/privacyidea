# SPDX-FileCopyrightText: 2026 NetKnights GmbH <https://netknights.it>
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Request-level contract of the RESTRICT_TOKEN_TYPES conditional-access action."""
from privacyidea.lib.authcache import delete_from_cache
from privacyidea.lib.challenge import get_challenges
from privacyidea.lib.conditional_access.conditions import ConditionOperator, ConditionType
from privacyidea.lib.conditional_access.engine import ConditionalAccessAction
from privacyidea.models import ConditionalAccessOutcome, db
from privacyidea.lib.error import Error
from privacyidea.lib.policies.actions import PolicyAction
from privacyidea.lib.policy import SCOPE, delete_policy, set_policy
from privacyidea.lib.token import get_one_token, init_token, remove_token
from privacyidea.lib.user import User
from privacyidea.lib.utils import AUTH_RESPONSE
from .conditional_access_base import ConditionalAccessApiTestCase


class ConditionalAccessTokenRestrictionTestCase(ConditionalAccessApiTestCase):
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

    def _rule(self, mode, types, priority=1, threshold=0, target="user",
              tracked=("MFA_FAIL", "PIN_FAIL"), **params):
        action = {"action_type": ConditionalAccessAction.RESTRICT_TOKEN_TYPES,
                  "action_value": {"mode": mode, "token_types": types}}
        self._post("/conditionalaccess/policy", {
            "name": f"restrict_{priority}", "priority": priority, "target": target, "time_window_seconds": 600,
            "counter_types_to_track": list(tracked), "dry_run": False,
            "stages": [{"failure_threshold": threshold, "actions": [action]}], **params,
        }, admin=True)

    def _outcomes(self):
        return db.session.query(ConditionalAccessOutcome).filter_by(
            action_type=ConditionalAccessAction.RESTRICT_TOKEN_TYPES).all()

    def _check(self, password, **params):
        return self._post("/validate/check", {"user": self.username, "pass": password, **params})

    def test_restriction_precedes_otp_verification(self):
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

    def test_restriction_precedes_challenge_creation(self):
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

    def test_excluded_offline_refill_does_not_report_a_missing_token(self):
        serial = self._enroll("hotp", otpkey=self.otpkey)
        self._rule("exclude", ["hotp"])

        for requested_serial, expected_code in ((serial, Error.VALIDATE), ("missing-token", Error.PARAMETER)):
            with self.subTest(serial=requested_serial):
                body = {"serial": requested_serial, "pass": "", "refilltoken": "test-refill"}
                with self.app.test_request_context("/validate/offlinerefill", method="POST", json=body):
                    response = self.app.full_dispatch_request()
                self.assertEqual(400, response.status_code, response.json)
                self.assertEqual(expected_code, response.json["result"]["error"]["code"])
                self.assertNotIn("auth_items", response.json)

    def test_realm_condition_scopes_restriction_to_matching_requests(self):
        self.setUp_user_realm2()
        self._enroll("hotp", otpkey=self.otpkey)
        self._enroll("hotp", user=User(self.username, self.realm2), otpkey=self.otpkey)
        self._rule("exclude", ["hotp"], conditions=[{
            "condition_type": ConditionType.USER_REALM, "operator": ConditionOperator.IN, "value": [self.realm1],
        }])
        password = "pin" + self.valid_otp_values[0]
        self.assertIs(False, self._check(password, realm=self.realm1)["result"]["value"])
        self.assertIs(True, self._check(password, realm=self.realm2)["result"]["value"])

    def test_disabled_and_dry_run_restrictions_do_not_restrict_selection(self):
        self._enroll("hotp", otpkey=self.otpkey)
        self._rule("exclude", ["hotp"], priority=1, enabled=False)
        self._rule("exclude", ["hotp"], priority=2, dry_run=True)
        self.assertIs(True, self._check("pin" + self.valid_otp_values[0])["result"]["value"])
        # The dry-run policy records what enforcing it would have done, the disabled one nothing.
        outcome, = self._outcomes()
        self.assertEqual(("restrict_2", True, 0), (outcome.policy_name, outcome.dry_run, outcome.threshold))

    def test_enforced_restriction_records_an_outcome_on_every_request(self):
        self._enroll("hotp", otpkey=self.otpkey)
        self._rule("exclude", ["hotp"])
        for otp in self.valid_otp_values[:2]:
            self.assertIs(False, self._check("pin" + otp)["result"]["value"])
        outcomes = self._outcomes()
        self.assertEqual(2, len(outcomes))
        self.assertEqual({False}, {outcome.dry_run for outcome in outcomes})

    def test_restriction_applies_from_the_stage_threshold(self):
        # Step-up: after two failed logins only the pw token takes part in the authentication.
        self._enroll("hotp", otpkey=self.otpkey)
        self._enroll("pw", otpkey="secret")
        self._rule("allow", ["pw"], threshold=2)
        self.assertIs(True, self._check("pin" + self.valid_otp_values[0])["result"]["value"])
        for wrong in ("pin000000", "pin111111"):
            self.assertIs(False, self._check(wrong)["result"]["value"])
        self.assertEqual([], self._outcomes())
        self.assertIs(False, self._check("pin" + self.valid_otp_values[1])["result"]["value"])
        self.assertEqual(1, len(self._outcomes()))
        self.assertIs(True, self._check("pinsecret")["result"]["value"])

    def test_source_ip_policy_restricts_every_user_of_the_address(self):
        self._enroll("hotp", otpkey=self.otpkey)
        self._rule("exclude", ["hotp"], target="source_ip")
        with self.app.test_request_context("/validate/check", method="POST", environ_base={"REMOTE_ADDR": "10.0.0.7"},
                                           json={"user": self.username, "pass": "pin" + self.valid_otp_values[0]}):
            res = self.app.full_dispatch_request()
        self.assertIs(False, res.json["result"]["value"], res.json)
        self.assertEqual("The user has no tokens assigned", res.json["detail"]["message"])

    def test_deny_of_another_policy_takes_precedence(self):
        self._enroll("hotp", otpkey=self.otpkey)
        self._rule("allow", ["hotp"], priority=2)
        self._post("/conditionalaccess/policy", {
            "name": "deny", "priority": 1, "target": "user", "time_window_seconds": 600,
            "counter_types_to_track": ["PASSWORD_FAIL"],
            "stages": [{"failure_threshold": 0, "actions": [{"action_type": "DENY"}]}]}, admin=True)
        denied = self._check("pin" + self.valid_otp_values[0])
        self.assertIs(False, denied["result"]["value"], denied)
        self.assertEqual(0, get_one_token(serial=f"CAFILTER_hotp_{self.realm1}").get_otp_count())
        self.assertEqual([], self._outcomes())

    def test_client_cannot_replace_server_restriction(self):
        hotp = self._enroll("hotp", otpkey=self.otpkey)
        self._rule("allow", ["totp"])
        result = self._check("pin" + self.valid_otp_values[0], token_type="hotp",
                             action_value={"mode": "allow", "token_types": ["hotp"]})
        self.assertIs(False, result["result"]["value"], result)
        self.assertEqual(0, get_one_token(serial=hotp).get_otp_count())

    def test_serial_checks_apply_only_matching_endpoint_restrictions(self):
        serial = self._enroll("hotp", otpkey=self.otpkey)
        endpoint = {"condition_type": ConditionType.ENDPOINT, "operator": ConditionOperator.IN}
        self._rule("exclude", ["hotp"], conditions=[{**endpoint, "value": ["/auth"]}])

        def check_serial(otp, otp_only):
            body = {"serial": serial, "pass": otp if otp_only else "pin" + otp}
            if otp_only:
                body["otponly"] = "1"
            return self._post("/validate/check", body, admin=otp_only)["result"]["value"]

        # Both serial paths work with an exclusion that applies only at /auth.
        self.assertIs(True, check_serial(self.valid_otp_values[0], otp_only=False))
        self.assertIs(True, check_serial(self.valid_otp_values[1], otp_only=True))
        self._rule("exclude", ["hotp"], priority=2, conditions=[{**endpoint, "value": ["/validate/check"]}])
        for otp_only in (False, True):
            with self.subTest(otp_only=otp_only):
                self.assertIs(False, check_serial(self.valid_otp_values[2], otp_only))
                token = get_one_token(serial=serial)
                self.assertEqual(2, token.get_otp_count())
                self.assertEqual(0, token.get_failcount())

    def test_cached_authentication_cannot_skip_a_new_restriction(self):
        self.pin_to_database("auth")
        credential = "cache-pin" + self.valid_otp_values[0]
        self._enroll("hotp", pin="cache-pin", otpkey=self.otpkey)
        set_policy("ca_filter_cache", scope=SCOPE.AUTH, action=f"{PolicyAction.AUTH_CACHE}=4m")
        self.addCleanup(delete_policy, "ca_filter_cache")
        self.addCleanup(delete_from_cache, self.username, self.realm1, self.user.resolver, credential)

        self.assertIs(True, self._check(credential)["result"]["value"])
        # A consumed HOTP authenticating again proves the cache can serve this credential.
        self.assertIs(True, self._check(credential)["result"]["value"])
        self._rule("exclude", ["hotp"])
        rejected = self._check(credential)
        self.assertIs(False, rejected["result"]["value"], rejected)
        self.assertEqual("The user has no tokens assigned", rejected["detail"]["message"])

    def test_initialize_without_a_user_ignores_user_scoped_restrictions(self):
        self._rule("exclude", ["passkey"], conditions=[
            {"condition_type": ConditionType.USER_REALM, "operator": ConditionOperator.NOT_IN,
             "value": [self.user.realm]}])

        with self.app.test_request_context("/validate/initialize", method="POST", data={"type": "passkey"}):
            res = self.app.full_dispatch_request()

        self.assertNotIn("The authentication method is not available.", res.get_data(as_text=True))
