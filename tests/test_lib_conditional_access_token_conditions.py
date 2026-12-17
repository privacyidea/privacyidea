# SPDX-FileCopyrightText: 2026 NetKnights GmbH <https://netknights.it>
# SPDX-License-Identifier: AGPL-3.0-or-later
"""
The tokens an authentication-log row names, and the two conditions that read token types: ``TOKEN_TYPE`` (the
tokens an authentication used) and ``USER_TOKEN_TYPE`` (the tokens a user owns).
"""
from datetime import timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import selectinload

from privacyidea.lib.conditional_access.authentication_event_types import AuthEventType
from privacyidea.lib.conditional_access.authentication_log import (PendingAuthEvent, cleanup_authentication_log,
                                                                   delete_authentication_log_event,
                                                                   log_authentication_event,
                                                                   update_authentication_events,
                                                                   write_authentication_events)
from privacyidea.lib.conditional_access.conditions import (ConditionOperator, ConditionType, condition_matches,
                                                           condition_sql_filters, conditions_match_row,
                                                           policy_conditions_are_scopable, user_token_types)
from privacyidea.lib.conditional_access.context import CAContext
from privacyidea.lib.conditional_access.session import get_ca_session
from privacyidea.lib.token import init_token, remove_token
from privacyidea.lib.tokenrolloutstate import RolloutState
from privacyidea.lib.user import User
from privacyidea.models import (AuthenticationLog, AuthenticationLogToken, ConditionalAccessPolicy,
                                ConditionalAccessPolicyCondition, db)
from privacyidea.models.utils import utc_now

from .base import MyTestCase

OTPKEY = "3132333435363738393031323334353637383930"


def _policy(*conditions: tuple[str, str, list[str]]) -> ConditionalAccessPolicy:
    """A transient policy carrying *conditions* as ``(type, operator, values)``; nothing else is read."""
    return ConditionalAccessPolicy(name="conditions", conditions=[
        ConditionalAccessPolicyCondition(condition_type=condition_type, operator=operator, value=values)
        for condition_type, operator, values in conditions])


class AuthenticationLogTokenTestCase(MyTestCase):

    def setUp(self):
        super().setUp()
        self.setUp_user_realms()
        self.user = User("cornelius", self.realm1)
        for serial, token_type in (("LT_HOTP", "hotp"), ("LT_SMS", "sms")):
            init_token({"type": token_type, "serial": serial, "otpkey": OTPKEY, "phone": "+4917012345"},
                       user=self.user)
            self.addCleanup(remove_token, serial)

    def tearDown(self):
        db.session.query(AuthenticationLogToken).delete()
        db.session.query(AuthenticationLog).delete()
        db.session.commit()
        super().tearDown()

    @staticmethod
    def _tokens(row_id: int) -> list[tuple[str, str]]:
        return [(row.serial, row.token_type) for row in get_ca_session().scalars(
            select(AuthenticationLogToken).where(AuthenticationLogToken.auth_log_id == row_id)
            .order_by(AuthenticationLogToken.id))]

    def _row(self, serial: str | None) -> int:
        return log_authentication_event(event_type=AuthEventType.MFA_FAIL, username="cornelius", realm=self.realm1,
                                        resolver=self.resolvername1, uid="1000", serial=serial)

    def test_each_serial_is_recorded_with_its_type(self):
        self.assertEqual([("LT_SMS", "sms"), ("LT_HOTP", "hotp")], self._tokens(self._row("LT_SMS, LT_HOTP,LT_SMS")))
        self.assertEqual([], self._tokens(self._row(None)))
        # A serial whose type is unknown gets no row: a type-scoped count must not guess one.
        self.assertEqual([("LT_HOTP", "hotp")], self._tokens(self._row("LT_GONE,LT_HOTP")))

    def test_a_token_deleted_by_the_request_keeps_its_type(self):
        # The request saw the token before deleting it, which the known types carry.
        event = PendingAuthEvent(event_type=AuthEventType.LOGIN_SUCCESS, serial="LT_REGISTRATION")
        self.assertTrue(write_authentication_events([event], {"LT_REGISTRATION": "Registration"}))
        self.assertEqual([("LT_REGISTRATION", "registration")], self._tokens(event.row_id))

    def test_an_amended_serial_rewrites_the_token_rows(self):
        event = PendingAuthEvent(event_type=AuthEventType.MFA_FAIL, serial="LT_HOTP")
        write_authentication_events([event])
        event.serial = "LT_SMS"
        self.assertTrue(update_authentication_events([event]))
        self.assertEqual([("LT_SMS", "sms")], self._tokens(event.row_id))

    def test_every_delete_path_removes_the_token_rows(self):
        single = self._row("LT_HOTP")
        delete_authentication_log_event(single)
        self.assertEqual([], self._tokens(single))
        old = self._row("LT_SMS")
        cleanup_authentication_log(utc_now() + timedelta(seconds=1))
        self.assertEqual([], self._tokens(old))
        self.assertEqual(0, get_ca_session().scalar(select(func.count()).select_from(AuthenticationLogToken)))

    def test_sql_and_row_comparison_agree_for_every_token_combination(self):
        # Rows naming no token, one token, or two (an authentication that cannot tell which token failed).
        rows = {name: self._row(serial) for name, serial in
                (("none", None), ("sms", "LT_SMS"), ("hotp", "LT_HOTP"), ("both", "LT_SMS,LT_HOTP"))}
        # Any of a row's tokens decides: naming an exempt token next to another never takes a row out of a count.
        expected = {ConditionOperator.IN: {"sms", "both"}, ConditionOperator.NOT_IN: {"none", "hotp", "both"}}
        loaded = get_ca_session().scalars(select(AuthenticationLog).options(
            selectinload(AuthenticationLog.tokens)).where(AuthenticationLog.id.in_(rows.values()))).all()
        names = {row_id: name for name, row_id in rows.items()}
        for operator, matching in expected.items():
            with self.subTest(operator=operator):
                policy = _policy((ConditionType.TOKEN_TYPE, operator, ["sms"]))
                by_sql = get_ca_session().scalars(select(AuthenticationLog.id).where(
                    AuthenticationLog.id.in_(rows.values()), *condition_sql_filters(policy))).all()
                self.assertEqual(matching, {names[row_id] for row_id in by_sql})
                by_row = {names[row.id] for row in loaded if conditions_match_row(policy, row)}
                self.assertEqual(matching, by_row)


class TokenConditionTestCase(MyTestCase):

    def setUp(self):
        super().setUp()
        self.setUp_user_realms()
        self.user = User("cornelius", self.realm1)

    def _token(self, serial: str, token_type: str, **params) -> None:
        init_token({"type": token_type, "serial": serial, "otpkey": OTPKEY, "phone": "+4917012345", **params},
                   user=self.user)
        self.addCleanup(remove_token, serial)

    def test_used_token_type_decides_only_after_the_authentication(self):
        for operator in ConditionOperator:
            condition = ConditionalAccessPolicyCondition(condition_type=ConditionType.TOKEN_TYPE, operator=operator,
                                                         value=["sms"])
            with self.subTest(operator=operator):
                # Before a token is used the condition is left to the count it scopes.
                self.assertTrue(condition_matches(condition, CAContext(self.user)))
                self.assertEqual(operator == ConditionOperator.IN,
                                 condition_matches(condition, CAContext(self.user, token_types=frozenset({"sms"}))))
                # A row that names no token is missing: IN does not match it, NOT_IN does.
                self.assertEqual(operator == ConditionOperator.NOT_IN,
                                 condition_matches(condition, CAContext(self.user, token_types=frozenset())))

    def test_owned_token_types_are_those_that_can_authenticate(self):
        self._token("UT_HOTP", "hotp")
        self._token("UT_TOTP", "totp")
        self._token("UT_SMS", "sms")
        self._token("UT_SPASS", "spass")
        self._token("UT_PENDING", "pw")
        from privacyidea.lib.token import enable_token, get_one_token, revoke_token
        enable_token("UT_TOTP", enable=False)
        revoke_token("UT_SMS")
        pending = get_one_token(serial="UT_PENDING")
        pending.token.rollout_state = RolloutState.CLIENTWAIT
        pending.token.save()
        self.assertEqual(frozenset({"hotp", "spass"}), user_token_types(self.user))
        # A fail counter does not take a token out: an attacker could exhaust it.
        hotp = get_one_token(serial="UT_HOTP")
        hotp.set_failcount(hotp.get_max_failcount())
        hotp.save()
        self.assertIn("hotp", user_token_types(User("cornelius", self.realm1)))

    def test_user_token_type_compares_ownership(self):
        self._token("UT_HOTP", "hotp")
        owns = {ConditionOperator.IN: True, ConditionOperator.NOT_IN: False}
        for operator, expected in owns.items():
            for values in (["hotp"], ["hotp", "passkey"]):
                condition = ConditionalAccessPolicyCondition(condition_type=ConditionType.USER_TOKEN_TYPE,
                                                             operator=operator, value=values)
                with self.subTest(operator=operator, values=values):
                    self.assertEqual(expected, condition_matches(condition, CAContext(self.user)))
            condition = ConditionalAccessPolicyCondition(condition_type=ConditionType.USER_TOKEN_TYPE,
                                                         operator=operator, value=["passkey"])
            self.assertEqual(not expected, condition_matches(condition, CAContext(self.user)))
        # No resolved user: missing, so IN does not match and NOT_IN does.
        for operator in ConditionOperator:
            condition = ConditionalAccessPolicyCondition(condition_type=ConditionType.USER_TOKEN_TYPE,
                                                         operator=operator, value=["hotp"])
            self.assertEqual(operator == ConditionOperator.NOT_IN, condition_matches(condition, CAContext(None)))

    def test_owned_token_type_does_not_unscope_a_count(self):
        used = (ConditionType.TOKEN_TYPE, ConditionOperator.IN, ["sms"])
        owned = (ConditionType.USER_TOKEN_TYPE, ConditionOperator.IN, ["sms"])
        # A property of the user, not of a row: it neither scopes the count nor stops another condition from doing so.
        self.assertTrue(policy_conditions_are_scopable(_policy(used, owned)))
        self.assertEqual(1, len(condition_sql_filters(_policy(used, owned))))
        self.assertFalse(policy_conditions_are_scopable(_policy(owned)))
