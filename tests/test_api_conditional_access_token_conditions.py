# SPDX-FileCopyrightText: 2026 NetKnights GmbH <https://netknights.it>
# SPDX-License-Identifier: AGPL-3.0-or-later
"""
Request-level contract of the token-type conditions: ``TOKEN_TYPE`` scopes what a policy counts to the
authentications made with a token type, ``USER_TOKEN_TYPE`` applies a policy to the users who own one.
"""
from privacyidea.lib.conditional_access.conditions import ConditionOperator, ConditionType
from privacyidea.lib.conditional_access.engine import ConditionalAccessAction, get_user_lock
from privacyidea.lib.conditional_access.policy import create_conditional_access_policy
from privacyidea.lib.token import init_token, remove_token
from privacyidea.lib.user import User
from .conditional_access_base import ConditionalAccessApiTestCase

WRONG_CODE = ["MFA_FAIL", "CHALLENGE_ANSWERED_FAIL", "TOKEN_ONLY_FAIL"]


class TokenTypeConditionApiTestCase(ConditionalAccessApiTestCase):

    def setUp(self):
        super().setUp()
        self.wrong = iter(f"{n:06d}" for n in range(100000, 100100))

    def _token(self, token_type, pin, user=None, **params):
        serial = f"TC_{token_type}_{pin}"
        init_token({"type": token_type, "serial": serial, "pin": pin, "otpkey": self.otpkey,
                    "phone": "+4917012345", **params}, user=user or self.user)
        self.addCleanup(remove_token, serial)
        return serial

    def _check(self, password, user=None):
        user = user or self.user
        with self.app.test_request_context("/validate/check", method="POST",
                                           json={"user": user.login, "realm": user.realm, "pass": password}):
            res = self.app.full_dispatch_request()
        self.assertEqual(200, res.status_code, res.json)
        return res.json["result"]["value"]

    def _sms_policy(self, action, threshold=5, **params):
        create_conditional_access_policy(
            "sms", 900, WRONG_CODE, [{"failure_threshold": threshold, "actions": [action]}], "user", 1,
            conditions=[{"condition_type": ConditionType.TOKEN_TYPE, "operator": ConditionOperator.IN,
                         "value": ["sms"]}], **params)

    def _fail(self, pin, times):
        for _ in range(times):
            self.assertIs(False, self._check(pin + next(self.wrong)))

    def test_only_wrong_sms_codes_lock_the_user(self):
        self._token("sms", "smspin")
        self._token("hotp", "hotppin")
        self._sms_policy({"action_type": ConditionalAccessAction.LOCK_USER, "action_value": {"duration_seconds": 600}})
        self._fail("hotppin", 5)
        self.assertIsNone(get_user_lock(self.user))
        self._fail("smspin", 5)
        self.assertIsNotNone(get_user_lock(self.user))

    def test_wrong_sms_codes_leave_sms_out_and_the_other_tokens_working(self):
        self._token("sms", "smspin")
        self._token("hotp", "hotppin")
        self._sms_policy({"action_type": ConditionalAccessAction.RESTRICT_TOKEN_TYPES,
                          "action_value": {"mode": "exclude", "token_types": ["sms"]}})
        self._fail("smspin", 5)
        self.assertIs(False, self._check("smspin" + self.valid_otp_values[0]))
        self.assertIs(True, self._check("hotppin" + self.valid_otp_values[0]))
        self.assertIsNone(get_user_lock(self.user))

    def test_only_a_successful_sms_login_resets_the_count(self):
        self._token("sms", "smspin")
        self._token("hotp", "hotppin")
        self._sms_policy({"action_type": ConditionalAccessAction.LOCK_USER, "action_value": {"duration_seconds": 600}})
        self._fail("smspin", 4)
        # A login with another token type is not the reset this policy counts towards.
        self.assertIs(True, self._check("hotppin" + self.valid_otp_values[0]))
        self._fail("smspin", 1)
        self.assertIsNotNone(get_user_lock(self.user))

    def test_a_successful_sms_login_resets_the_count(self):
        self._token("sms", "smspin")
        self._sms_policy({"action_type": ConditionalAccessAction.LOCK_USER, "action_value": {"duration_seconds": 600}})
        self._fail("smspin", 4)
        self.assertIs(True, self._check("smspin" + self.valid_otp_values[0]))
        self._fail("smspin", 1)
        self.assertIsNone(get_user_lock(self.user))

    def test_a_failure_that_names_several_tokens_counts_for_each(self):
        # Both tokens share the PIN, so a wrong code cannot be told apart: the row names both, and counts as SMS.
        self._token("sms", "pin")
        self._token("hotp", "pin")
        self._sms_policy({"action_type": ConditionalAccessAction.LOCK_USER, "action_value": {"duration_seconds": 600}})
        self._fail("pin", 5)
        self.assertIsNotNone(get_user_lock(self.user))

    def test_user_token_type_applies_only_to_owners(self):
        self.setUp_user_realm2()
        owner, other = self.user, User(self.username, self.realm2)
        self._token("hotp", "ownerpin", user=owner)
        self._token("sms", "smspin", user=owner)
        self._token("totp", "otherpin", user=other)
        # Users who own an SMS token may only use it; everyone else is left alone.
        create_conditional_access_policy(
            "owners", stages=[{"failure_threshold": 0, "actions": [{
                "action_type": ConditionalAccessAction.RESTRICT_TOKEN_TYPES,
                "action_value": {"mode": "allow", "token_types": ["sms"]}}]}],
            target="user", priority=1,
            conditions=[{"condition_type": ConditionType.USER_TOKEN_TYPE, "operator": ConditionOperator.IN,
                         "value": ["sms"]}])
        self.assertIs(False, self._check("ownerpin" + self.valid_otp_values[0], user=owner))
        self.assertIs(True, self._check("smspin" + self.valid_otp_values[1], user=owner))
        self.assertIs(True, self._check("otherpin" + self._totp_now(), user=other))

    def _totp_now(self):
        from privacyidea.lib.token import get_one_token
        token = get_one_token(serial="TC_totp_otherpin")
        return token.get_otp()[2]
