# (c) NetKnights GmbH 2026,  https://netknights.it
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
# SPDX-FileCopyrightText: 2026 NetKnights GmbH <https://netknights.it>
# SPDX-License-Identifier: AGPL-3.0-or-later
"""
Unit tests for the conditional-access policy engine
(:mod:`privacyidea.lib.conditional_access.engine`): the failure-count query, the
pre-check lock test, and the policy-evaluation workflow (stage selection,
de-duplication, dry-run, and the LOCK_USER / PERMANENT_LOCK_USER actions).
"""
import ipaddress
import json
from collections.abc import Sequence
from contextlib import contextmanager
from datetime import datetime, timedelta, UTC
from email import message_from_string

from unittest import mock

import responses

from privacyidea.lib.conditional_access import engine
from privacyidea.lib.conditional_access.authentication_event_types import (AuthEventType, AuthLogUserRole,
                                                                           CountMode, RestrictionCause,
                                                                           TRACKABLE_EVENT_TYPES)
from privacyidea.lib.conditional_access.conditions import (CONDITION_TYPES, ConditionOperator, ConditionType,
                                                           ConditionTypeSpec, condition_matches,
                                                           conditions_match_row, policy_conditions_are_scopable,
                                                           policy_matches_context)
from privacyidea.lib.conditional_access.context import CAContext
from privacyidea.lib.conditional_access.engine import (
    AccessDecision,
    _render_webhook_payload,
    ConditionalAccessAction,
    ConditionalAccessTarget,
    count_subject_events,
    LockSubject,
    count_subject_attempts,
    count_distinct_users_for_ip,
    count_ip_events,
    count_ip_attempts,
    evaluate_access_decision,
    evaluate_conditional_access_policies,
    evaluate_token_restrictions,
    get_user_lock,
    is_user_locked,
    is_ip_blocked,
    is_ip_never_block,
    NEVER_BLOCK_CONFIG_KEY,
    get_ip_block,
    parse_lock_duration_seconds,
    render_error_message,
    ACTION_SEVERITY,
    RestrictionStatus,
    _policy_count_ip,
    _safe_format,
    _upsert_ip_block,
    _resolve_admin_recipients,
)
from privacyidea.lib.conditional_access.session import release_ca_connection
from privacyidea.lib.conditional_access.state import lock_user
from privacyidea.lib.conditional_access.policy import (StageDefinition, StageActionDefinition,
                                                               _build_stages, update_conditional_access_policy)
from privacyidea.lib.framework import get_app_config
from privacyidea.lib.smtpserver import add_smtpserver, delete_smtpserver
from privacyidea.lib.user import User
from privacyidea.lib.webhook import ContentType, delete_webhook, set_webhook
from privacyidea.models import Admin, db
from privacyidea.models.authentication_log import AuthenticationLog
from privacyidea.models.conditional_access_policy import (
    BlockList,
    ConditionalAccessPolicy,
    ConditionalAccessPolicyCondition,
    ConditionalAccessPolicyStage,
    ConditionalAccessStageAction,
    UserLockState,
)
from privacyidea.models.utils import utc_now
from . import smtpmock
from .conditional_access_base import ConditionalAccessTestCase


@contextmanager
def never_block_config(value):
    """Set the pi.cfg never-block allowlist for the duration of the block."""
    with mock.patch.dict(get_app_config(), {NEVER_BLOCK_CONFIG_KEY: value}):
        yield



class ConditionalAccessEngineTestCase(ConditionalAccessTestCase):

    def _seed_attempt(self, attempt_id: str, event_types: list[AuthEventType],
                      timestamp: datetime | None = None, user: User | None = None) -> list[int]:
        """Insert one row per event type (in order) sharing *attempt_id*; row ids increase with insertion order,
        so the last event type has the highest id (the 'latest' event of the attempt).

        :return: the inserted rows' ids, in insertion order - what a request evaluating this attempt would pass
            as ``CAContext.own_row_ids``.
        """
        user = user or self.user
        timestamp = timestamp if timestamp is not None else utc_now()
        rows = []
        for event_type in event_types:
            row = AuthenticationLog(
                event_type=str(event_type), resolver=user.resolver, uid=user.uid,
                realm=user.realm, timestamp=timestamp, attempt_id=attempt_id)
            db.session.add(row)
            rows.append(row)
        db.session.commit()
        return [row.id for row in rows]

    def _make_policy(self, *, name: str, counter_type, window: int = 3600, enabled: bool = True,
                     dry_run: bool = False, reset_on_success: bool = True, priority: int = 1,
                     target: ConditionalAccessTarget = ConditionalAccessTarget.USER,
                     count_mode: CountMode | None = None,
                     conditions: Sequence[ConditionalAccessPolicyCondition] = (),
                     stages: Sequence[StageDefinition] = (
                             StageDefinition(3, [StageActionDefinition(ConditionalAccessAction.LOCK_USER, 600)]),)):
        """
        Build a policy with its stages and actions from :class:`StageDefinition` specs, persisted via the production
        :func:`_build_stages`. Builds the ORM rows directly (not through
        ``create_conditional_access_policy``) so engine tests
        can also construct deliberately invalid policies (e.g. an unknown action type) that the CRUD would reject.

        ``count_mode`` defaults to the target's default (``DISTINCT_USERS`` for source_ip, else ``PER_REQUEST``),
        mirroring the CRUD default. An action spec that leaves ``retrigger_above_threshold`` unset gets the same
        action-aware default an admin would get (re-trigger for the standing DENY verdict, fire-once for the
        post-response effects), because :func:`_build_stages` resolves it.

        :param stages: the :class:`StageDefinition` specs to create
        """
        if count_mode is None:
            count_mode = (CountMode.DISTINCT_USERS if target == ConditionalAccessTarget.SOURCE_IP
                          else CountMode.PER_REQUEST)
        counter_types = counter_type if isinstance(counter_type, (list, tuple)) else [counter_type]
        policy = ConditionalAccessPolicy(name=name, counter_types_to_track=[str(t) for t in counter_types],
                               time_window_seconds=window, enabled=enabled, dry_run=dry_run,
                               reset_on_success=reset_on_success,
                               priority=priority, target=str(target), count_mode=str(count_mode),
                               conditions=list(conditions), stages=_build_stages(list(stages)))
        db.session.add(policy)
        db.session.commit()
        return policy, list(policy.stages)

    # --- count_distinct_users_for_ip (spraying signal) ------------------------

    def test_count_distinct_users_for_ip_counts_users_not_rows(self):
        ip = "10.0.0.1"
        # 3 users, 2 failures each from the same IP -> 3 distinct users, not 6 rows.
        self._seed_ip_events(ip, AuthEventType.PASSWORD_FAIL, n_users=3, per_user=2)
        self.assertEqual(3, count_distinct_users_for_ip(ip, [AuthEventType.PASSWORD_FAIL], 300))

    def test_count_distinct_users_for_ip_without_some_rows(self):
        ip = "10.0.0.12"
        self._seed_ip_unknown_events(ip, AuthEventType.USER_UNKNOWN, ["ghost1", "ghost2", "ghost1", "ghost3"])
        row_ids = {}
        for row in db.session.query(AuthenticationLog).filter_by(source_ip=ip).order_by(AuthenticationLog.id):
            row_ids.setdefault(row.username, []).append(row.id)
        # ghost1 is still counted through its other row
        self.assertEqual(3, count_distinct_users_for_ip(ip, [AuthEventType.USER_UNKNOWN], 300,
                                                        exclude_row_ids=(row_ids["ghost1"][-1],)))
        # ghost3 has no other row
        self.assertEqual(2, count_distinct_users_for_ip(ip, [AuthEventType.USER_UNKNOWN], 300,
                                                        exclude_row_ids=(row_ids["ghost3"][0],)))
        self.assertEqual(2, count_distinct_users_for_ip(ip, [AuthEventType.USER_UNKNOWN], 300,
                                                        exclude_row_ids=(row_ids["ghost1"][-1], row_ids["ghost3"][0])))
        self.assertEqual(3, count_distinct_users_for_ip(ip, [AuthEventType.USER_UNKNOWN], 300, exclude_row_ids=()))

    def test_count_distinct_users_for_ip_filters_ip_and_type(self):
        self._seed_ip_events("10.0.0.1", AuthEventType.PASSWORD_FAIL, n_users=4)
        # A different IP and a different event type must not contribute.
        self._seed_ip_events("10.0.0.2", AuthEventType.PASSWORD_FAIL, n_users=5)
        self._seed_ip_events("10.0.0.1", AuthEventType.MFA_FAIL, n_users=7)
        self.assertEqual(4, count_distinct_users_for_ip("10.0.0.1", [AuthEventType.PASSWORD_FAIL], 300))

    def test_count_distinct_users_for_ip_window_boundary(self):
        ip = "10.0.0.1"
        now = utc_now()
        self._seed_ip_events(ip, AuthEventType.PASSWORD_FAIL, n_users=2, timestamp=now)
        self._seed_ip_events(ip, AuthEventType.PASSWORD_FAIL, n_users=3,
                             timestamp=now - timedelta(seconds=7200))
        self.assertEqual(2, count_distinct_users_for_ip(ip, [AuthEventType.PASSWORD_FAIL], 300, window_end=now))

    def test_count_distinct_users_for_ip_counts_unknown_usernames(self):
        # Nonexistent usernames from one IP have no resolved identity (NULL resolver/uid/realm), so counting keys on
        # the attempted username, keeping each guess a distinct account rather than collapsing them into one.
        ip = "10.0.0.9"
        self._seed_ip_unknown_events(ip, AuthEventType.USER_UNKNOWN, [f"guess{i}" for i in range(8)])
        self.assertEqual(8, count_distinct_users_for_ip(ip, [AuthEventType.USER_UNKNOWN], 300))

    def test_count_distinct_users_for_ip_mixes_resolved_and_unknown(self):
        # Real victims and guessed accounts add up into one "distinct targeted accounts" signal.
        ip = "10.0.0.10"
        self._seed_ip_events(ip, AuthEventType.PASSWORD_FAIL, n_users=3)
        self._seed_ip_unknown_events(ip, AuthEventType.PASSWORD_FAIL, ["ghost1", "ghost2"])
        self.assertEqual(5, count_distinct_users_for_ip(ip, [AuthEventType.PASSWORD_FAIL], 300))

    def test_count_distinct_users_for_ip_userless_rows_collapse(self):
        # A userless request (e.g. an initial usernameless passkey auth) has a NULL username, so any number of such
        # rows collapses into one group rather than inflating the signal.
        ip = "10.0.0.11"
        self._seed_ip_unknown_events(ip, AuthEventType.CHALLENGE_ANSWERED_FAIL, [None, None, None, None])
        self.assertEqual(1, count_distinct_users_for_ip(ip, [AuthEventType.CHALLENGE_ANSWERED_FAIL], 300))

    # --- count_ip_events / count_ip_attempts (per-IP volume, no success reset) -----

    def _seed_ip_attempt(self, source_ip: str, attempt_id: str, event_types: list[AuthEventType],
                         timestamp: datetime | None = None) -> None:
        """Insert one row per event type (in order) from *source_ip* sharing *attempt_id* - the per-IP PER_ATTEMPT
        shape. No user identity is set; only source_ip/attempt_id/event_type/timestamp matter to the IP counters."""
        timestamp = timestamp if timestamp is not None else utc_now()
        for event_type in event_types:
            db.session.add(AuthenticationLog(
                event_type=str(event_type), source_ip=source_ip, attempt_id=attempt_id, timestamp=timestamp))
        db.session.commit()

    def test_count_ip_events_counts_rows_not_users(self):
        ip = "10.1.0.1"
        # 3 users, 2 rows each -> PER_REQUEST counts all 6 rows (where DISTINCT_USERS would count 3).
        self._seed_ip_events(ip, AuthEventType.PASSWORD_FAIL, n_users=3, per_user=2)
        self.assertEqual(6, count_ip_events(ip, [AuthEventType.PASSWORD_FAIL], 300))
        self.assertEqual(3, count_distinct_users_for_ip(ip, [AuthEventType.PASSWORD_FAIL], 300))

    def test_count_ip_events_filters_ip_type_and_window(self):
        now = utc_now()
        self._seed_ip_events("10.1.0.2", AuthEventType.PASSWORD_FAIL, n_users=4, timestamp=now)
        self._seed_ip_events("10.1.0.3", AuthEventType.PASSWORD_FAIL, n_users=5, timestamp=now)
        self._seed_ip_events("10.1.0.2", AuthEventType.MFA_FAIL, n_users=7, timestamp=now)
        self._seed_ip_events("10.1.0.2", AuthEventType.PASSWORD_FAIL, n_users=3,
                             timestamp=now - timedelta(seconds=7200))
        self.assertEqual(4, count_ip_events("10.1.0.2", [AuthEventType.PASSWORD_FAIL], 300, window_end=now))

    def test_count_ip_events_counts_userless_rows(self):
        # The userless / serial-only rows that DISTINCT_USERS collapses to one still each count as raw volume.
        ip = "10.1.0.4"
        self._seed_ip_unknown_events(ip, AuthEventType.CHALLENGE_ANSWERED_FAIL, [None, None, None, None])
        self.assertEqual(4, count_ip_events(ip, [AuthEventType.CHALLENGE_ANSWERED_FAIL], 300))
        self.assertEqual(1, count_distinct_users_for_ip(ip, [AuthEventType.CHALLENGE_ANSWERED_FAIL], 300))

    def test_count_ip_attempts_collapses_multi_row_attempt(self):
        ip = "10.1.0.5"
        # Two distinct attempts, one spanning three rows: PER_ATTEMPT counts 2 (PER_REQUEST would count 4).
        self._seed_ip_attempt(ip, "a1", [AuthEventType.CHALLENGE_ANSWERED_FAIL, AuthEventType.PASSWORD_FAIL])
        self._seed_ip_attempt(ip, "a2", [AuthEventType.PASSWORD_FAIL, AuthEventType.PASSWORD_FAIL,
                AuthEventType.PASSWORD_FAIL])
        self.assertEqual(2, count_ip_attempts(ip, [AuthEventType.PASSWORD_FAIL], 300))
        self.assertEqual(4, count_ip_events(ip, [AuthEventType.PASSWORD_FAIL], 300))

    def test_count_ip_attempts_ignores_a_client_signal_as_representative(self):
        # A row describing the *client* a request arrived with is not an outcome the attempt reached, so it must
        # never become the attempt's representative. Left in, it would arrive last and replace the real failure
        # with a type the rate limit does not track - and whoever can produce one at will (the holder of a
        # suspended API key, which is what writes SUSPENDED_API_KEY_USED) could append one to every attempt and
        # empty the count that is supposed to stop them.
        ip = "10.1.0.9"
        self._seed_ip_attempt(ip, "s1", [AuthEventType.PASSWORD_FAIL, AuthEventType.SUSPENDED_API_KEY_USED])
        self._seed_ip_attempt(ip, "s2", [AuthEventType.PASSWORD_FAIL])
        self.assertEqual(2, count_ip_attempts(ip, [AuthEventType.PASSWORD_FAIL], 300))

    def test_count_ip_attempts_a_post_authentication_fail_represents_its_attempt(self):
        # Unlike a client signal, an error after the authentication is what the attempt reached: it represents the
        # attempt, so a policy tracking it counts the attempt, and one tracking the challenge before it does not.
        ip = "10.1.0.10"
        self._seed_ip_attempt(ip, "p1", [AuthEventType.CHALLENGE_TRIGGERED, AuthEventType.POST_AUTHENTICATION_FAIL])
        self._seed_ip_attempt(ip, "p2", [AuthEventType.CHALLENGE_TRIGGERED])
        self.assertEqual(1, count_ip_attempts(ip, [AuthEventType.CHALLENGE_TRIGGERED], 300))
        self.assertEqual(1, count_ip_attempts(ip, [AuthEventType.POST_AUTHENTICATION_FAIL], 300))
        self.assertIn(AuthEventType.POST_AUTHENTICATION_FAIL, TRACKABLE_EVENT_TYPES)

    def test_count_ip_attempts_login_success_supersedes_failure_in_attempt(self):
        # A LOGIN_SUCCESS is terminal for its attempt (fetched even though untracked), so a failed row in the same
        # attempt does not count as a failure.
        ip = "10.1.0.6"
        self._seed_ip_attempt(ip, "won", [AuthEventType.PASSWORD_FAIL, AuthEventType.LOGIN_SUCCESS])
        self._seed_ip_attempt(ip, "lost", [AuthEventType.PASSWORD_FAIL])
        self.assertEqual(1, count_ip_attempts(ip, [AuthEventType.PASSWORD_FAIL], 300))

    def test_count_ip_volume_modes_do_not_reset_on_success(self):
        # A successful login by one account must not clear per-IP volume aggregated across the IP, unlike the user
        # counters' since_last_success; both volume modes keep counting the pre-success failures.
        ip = "10.1.0.7"
        self._seed_ip_attempt(ip, "s1", [AuthEventType.PASSWORD_FAIL])
        self._seed_ip_attempt(ip, "s2", [AuthEventType.PASSWORD_FAIL])
        self._seed_ip_attempt(ip, "ok", [AuthEventType.LOGIN_SUCCESS])
        self.assertEqual(2, count_ip_events(ip, [AuthEventType.PASSWORD_FAIL], 300))
        self.assertEqual(2, count_ip_attempts(ip, [AuthEventType.PASSWORD_FAIL], 300))

    def test_source_ip_per_request_policy_blocks_on_volume_from_one_user(self):
        # PER_REQUEST on a source_ip target is plain per-IP rate limiting: raw request volume from a single account
        # trips it, where the DISTINCT_USERS spraying signal (1 distinct user) never would.
        ip = "203.0.113.20"
        self._make_policy(name="ratelimit", counter_type=AuthEventType.PASSWORD_FAIL, window=300,
                          target=ConditionalAccessTarget.SOURCE_IP, count_mode=CountMode.PER_REQUEST,
                          stages=(StageDefinition(failure_threshold=5,
                                                  actions=[StageActionDefinition(
                                                      ConditionalAccessAction.BLOCK_IP,
                                                      {"duration_seconds": 3600})]),))
        self._seed_ip_events(ip, AuthEventType.PASSWORD_FAIL, n_users=1, per_user=5)
        self.assertFalse(is_ip_blocked(ip))
        evaluate_conditional_access_policies(CAContext(self.user, ip), AuthEventType.PASSWORD_FAIL)
        self.assertTrue(is_ip_blocked(ip))

    # --- source_ip target evaluation (spraying) -------------------------------

    def test_spraying_policy_blocks_ip(self):
        ip = "203.0.113.7"
        self._make_policy(name="spray", counter_type=AuthEventType.PASSWORD_FAIL, window=300,
                          target=ConditionalAccessTarget.SOURCE_IP,
                          stages=(StageDefinition(20, [StageActionDefinition(
                              ConditionalAccessAction.BLOCK_IP, {"duration_seconds": 3600})]),))
        self._seed_ip_events(ip, AuthEventType.PASSWORD_FAIL, n_users=20)
        self.assertFalse(is_ip_blocked(ip))
        evaluate_conditional_access_policies(CAContext(self.user, ip), AuthEventType.PASSWORD_FAIL)
        self.assertTrue(is_ip_blocked(ip))

    def test_spraying_policy_below_threshold_does_not_block(self):
        ip = "203.0.113.8"
        self._make_policy(name="spray", counter_type=AuthEventType.PASSWORD_FAIL, window=300,
                          target=ConditionalAccessTarget.SOURCE_IP,
                          stages=(StageDefinition(20, [StageActionDefinition(
                              ConditionalAccessAction.BLOCK_IP, {"duration_seconds": 3600})]),))
        self._seed_ip_events(ip, AuthEventType.PASSWORD_FAIL, n_users=19)
        evaluate_conditional_access_policies(CAContext(self.user, ip), AuthEventType.PASSWORD_FAIL)
        self.assertFalse(is_ip_blocked(ip))

    def test_spraying_policy_without_source_ip_is_skipped(self):
        self._make_policy(name="spray", counter_type=AuthEventType.PASSWORD_FAIL, window=300,
                          target=ConditionalAccessTarget.SOURCE_IP,
                          stages=(StageDefinition(1, [StageActionDefinition(
                              ConditionalAccessAction.BLOCK_IP, {"duration_seconds": 3600})]),))
        self._seed_ip_events("203.0.113.9", AuthEventType.PASSWORD_FAIL, n_users=5)
        # No source IP on the current request -> the IP-targeted policy cannot act.
        self.assertListEqual([], evaluate_conditional_access_policies(CAContext(self.user, None),
                                                                      AuthEventType.PASSWORD_FAIL))

    # --- count_subject_events -------------------------------------------------

    def test_count_subject_events_window_boundary(self):
        now = utc_now()
        self._seed_events(AuthEventType.MFA_FAIL, 2, timestamp=now)
        self._seed_events(AuthEventType.MFA_FAIL, 1, timestamp=now - timedelta(seconds=7200))
        # Only the two recent events fall inside the 1h window.
        self.assertEqual(2, count_subject_events(LockSubject.for_user(self.user),
                                                 [AuthEventType.MFA_FAIL], 3600, window_end=now))
        # Widening the window picks up the old one as well.
        self.assertEqual(3, count_subject_events(LockSubject.for_user(self.user),
                                                 [AuthEventType.MFA_FAIL], 100000, window_end=now))

    def test_count_subject_events_excludes_future_rows(self):
        now = utc_now()
        self._seed_events(AuthEventType.MFA_FAIL, 2, timestamp=now - timedelta(seconds=60))
        # A row timestamped after `now` (clock skew, a concurrent insert, or an explicitly historical `now`) must
        # not be counted, since the window ends at `now`.
        self._seed_events(AuthEventType.MFA_FAIL, 1, timestamp=now + timedelta(seconds=60))
        self.assertEqual(2, count_subject_events(LockSubject.for_user(self.user),
                                                 [AuthEventType.MFA_FAIL], 3600, window_end=now))

    def test_count_subject_events_filters_event_type_and_user(self):
        self._seed_events(AuthEventType.MFA_FAIL, 2)
        self._seed_events(AuthEventType.PIN_FAIL, 5)
        self.assertEqual(2, count_subject_events(LockSubject.for_user(self.user),
                                                 [AuthEventType.MFA_FAIL], 3600))
        # A different user identity is not counted.
        self.assertEqual(0, count_subject_events(LockSubject("other", "999", self.user.realm),
                                                 [AuthEventType.MFA_FAIL], 3600))

    def test_count_subject_events_since_last_success_floors_at_login(self):
        now = utc_now()
        # Two failures, then a successful login, then one more failure.
        self._seed_events(AuthEventType.MFA_FAIL, 2, timestamp=now - timedelta(seconds=300))
        self._seed_events(AuthEventType.LOGIN_SUCCESS, 1, timestamp=now - timedelta(seconds=200))
        self._seed_events(AuthEventType.MFA_FAIL, 1, timestamp=now - timedelta(seconds=100))
        args = (LockSubject.for_user(self.user), [AuthEventType.MFA_FAIL], 3600)
        # Without the reset, all three failures are in the window.
        self.assertEqual(3, count_subject_events(*args, window_end=now))
        # With the reset, only the failure after the successful login counts.
        self.assertEqual(1, count_subject_events(*args, window_end=now, since_last_success=True))

    def test_count_subject_events_since_last_success_no_login_counts_all(self):
        now = utc_now()
        self._seed_events(AuthEventType.MFA_FAIL, 3, timestamp=now - timedelta(seconds=100))
        # No LOGIN_SUCCESS in the window -> the floor does not apply, count is unchanged.
        self.assertEqual(3, count_subject_events(LockSubject.for_user(self.user),
                                                 [AuthEventType.MFA_FAIL], 3600, window_end=now,
                                              since_last_success=True))

    def test_count_subject_events_since_last_success_ignores_login_outside_window(self):
        now = utc_now()
        # The successful login is older than the window, so it must not floor the count.
        self._seed_events(AuthEventType.LOGIN_SUCCESS, 1, timestamp=now - timedelta(seconds=7200))
        self._seed_events(AuthEventType.MFA_FAIL, 3, timestamp=now - timedelta(seconds=100))
        self.assertEqual(3, count_subject_events(LockSubject.for_user(self.user),
                                                 [AuthEventType.MFA_FAIL], 3600, window_end=now,
                                              since_last_success=True))

    def test_count_subject_events_combined_types(self):
        # A list of event types is counted together (OR-sum), not per type; an untracked type does not contribute.
        self._seed_events(AuthEventType.PASSWORD_FAIL, 2)
        self._seed_events(AuthEventType.TOKEN_ONLY_FAIL, 3)
        self._seed_events(AuthEventType.MFA_FAIL, 4)
        args = (LockSubject.for_user(self.user),)
        self.assertEqual(5, count_subject_events(
            *args, [AuthEventType.PASSWORD_FAIL, AuthEventType.TOKEN_ONLY_FAIL], 3600))
        # A single-element list counts just that type.
        self.assertEqual(2, count_subject_events(*args, [AuthEventType.PASSWORD_FAIL], 3600))

    # --- count_subject_attempts -----------------------------------------------

    def _count_attempts(self, event_types: list[AuthEventType], window: int = 3600,
                        window_end: datetime | None = None, since_last_success: bool = False) -> int:
        return count_subject_attempts(LockSubject.for_user(self.user),
                                      event_types, window, window_end=window_end,
                                      since_last_success=since_last_success)

    def test_count_attempts_multi_row_attempt_counts_once(self):
        # A challenge attempt spanning several rows is one attempt: its representative is the latest event.
        self._seed_attempt("a1", [AuthEventType.CHALLENGE_TRIGGERED, AuthEventType.MFA_FAIL])
        self.assertEqual(1, self._count_attempts([AuthEventType.MFA_FAIL]))
        # The trigger event is not the representative (a later failure superseded it).
        self.assertEqual(0, self._count_attempts([AuthEventType.CHALLENGE_TRIGGERED]))

    def test_count_attempts_distinct_attempts(self):
        self._seed_attempt("a1", [AuthEventType.MFA_FAIL])
        self._seed_attempt("a2", [AuthEventType.PIN_FAIL, AuthEventType.MFA_FAIL])
        # Two separate attempts, both ending in MFA_FAIL.
        self.assertEqual(2, self._count_attempts([AuthEventType.MFA_FAIL]))

    def test_count_attempts_login_success_absorbs_retry(self):
        # A wrong answer then a correct one on the same attempt is a success, not a failure.
        self._seed_attempt("a1", [AuthEventType.MFA_FAIL, AuthEventType.LOGIN_SUCCESS])
        self.assertEqual(0, self._count_attempts([AuthEventType.MFA_FAIL]))
        self.assertEqual(1, self._count_attempts([AuthEventType.LOGIN_SUCCESS]))

    def test_count_attempts_login_success_absorbs_later_stray(self):
        # A stray answer replayed after the attempt already logged in (same attempt_id, higher row id) must not
        # flip the success to a failure.
        self._seed_attempt("a1", [AuthEventType.CHALLENGE_TRIGGERED, AuthEventType.LOGIN_SUCCESS,
                                  AuthEventType.CHALLENGE_ANSWERED_FAIL])
        self.assertEqual(1, self._count_attempts([AuthEventType.LOGIN_SUCCESS]))
        self.assertEqual(0, self._count_attempts([AuthEventType.CHALLENGE_ANSWERED_FAIL]))

    def test_count_attempts_multichallenge_order_by_id(self):
        # Same event types in opposite order: the representative is the latest event by row id, which an
        # event-type ranking could not distinguish.
        # Wrong answer then progressed (continue) -> in progress, not a failure.
        self._seed_attempt("a1", [AuthEventType.MFA_FAIL, AuthEventType.CHALLENGE_CONTINUED])
        # Progressed then failed the next challenge -> a failure.
        self._seed_attempt("a2", [AuthEventType.CHALLENGE_CONTINUED, AuthEventType.MFA_FAIL])
        self.assertEqual(1, self._count_attempts([AuthEventType.MFA_FAIL]))  # only a2
        self.assertEqual(1, self._count_attempts([AuthEventType.CHALLENGE_CONTINUED]))  # only a1

    def test_count_attempts_ignores_a_conditional_access_rejection_row(self):
        # A rejection row conditional access wrote for itself is not an attempt outcome: since the representative is
        # the latest row by id, letting it classify would displace a tracked failure and remove an already-counted
        # attempt, stalling escalation once the lock expires.
        # Excluding the type from the trackable vocabulary would not help, since every in-window row of the subject
        # is fetched regardless of its type.
        self._seed_attempt("a1", [AuthEventType.MFA_FAIL])
        self.assertEqual(1, self._count_attempts([AuthEventType.MFA_FAIL]))

        self._seed_attempt("a1", [AuthEventType.USER_LOCKED])
        self.assertEqual(1, self._count_attempts([AuthEventType.MFA_FAIL]))

    def test_count_attempts_of_a_rejection_only_attempt_is_zero(self):
        # An attempt made up of nothing but rejections contributes nothing, rather than counting as an attempt of an
        # untracked type.
        self._seed_attempt("only", [AuthEventType.IP_BLOCKED, AuthEventType.ACCESS_DENIED])
        self.assertEqual(0, self._count_attempts([AuthEventType.MFA_FAIL]))
        self.assertEqual(0, self._count_attempts([AuthEventType.IP_BLOCKED]))

    def test_count_attempts_combined_types_and_window(self):
        now = utc_now()
        self._seed_attempt("a1", [AuthEventType.MFA_FAIL], timestamp=now)
        self._seed_attempt("a2", [AuthEventType.PIN_FAIL], timestamp=now)
        self._seed_attempt("a3", [AuthEventType.MFA_FAIL], timestamp=now - timedelta(seconds=7200))
        # Both failure types counted together, and only the two inside the 1h window.
        self.assertEqual(2, self._count_attempts([AuthEventType.MFA_FAIL, AuthEventType.PIN_FAIL],
                                                 window=3600, window_end=now))
        # A different user is not counted.
        self.assertEqual(0, count_subject_attempts(LockSubject("other", "999", self.user.realm),
                                                [AuthEventType.MFA_FAIL], 3600, window_end=now))

    def test_count_attempts_since_last_success_resets(self):
        # A successful attempt floors the per-attempt count: only failed attempts after the last completed login
        # count, so a good login clears the slate - the per-attempt counterpart of count_subject_events' reset.
        self._seed_attempt("a1", [AuthEventType.MFA_FAIL])
        self._seed_attempt("a2", [AuthEventType.LOGIN_SUCCESS])
        self._seed_attempt("a3", [AuthEventType.MFA_FAIL])
        self.assertEqual(1, self._count_attempts([AuthEventType.MFA_FAIL], since_last_success=True))
        # Without the reset, both failed attempts (before and after the success) count.
        self.assertEqual(2, self._count_attempts([AuthEventType.MFA_FAIL], since_last_success=False))

    def _seed_rows(self, rows: list[tuple[AuthEventType, datetime]], attempt_id: str) -> None:
        """Insert one row per (event type, timestamp) pair sharing *attempt_id*, in the given order, so the row ids
        ascend with that order whatever the timestamps say - which is how a multi-master cluster can hand out an id
        that contradicts the commit order."""
        for event_type, timestamp in rows:
            db.session.add(AuthenticationLog(
                event_type=str(event_type), resolver=self.user.resolver, uid=self.user.uid,
                realm=self.user.realm, timestamp=timestamp, attempt_id=attempt_id))
        db.session.commit()

    def test_count_attempts_representative_is_the_newest_timestamp_not_the_highest_id(self):
        # An attempt's latest row is the newest one by (timestamp, id), not by id alone: ids come from a plain
        # autoincrement and a multi-master cluster can commit a row on one node with a lower id than one committed
        # earlier on another (see engine._row_order). Here the wrong answer holds the lower id and the later
        # timestamp, so ordering by id would classify the attempt by the continue and drop a real failure.
        now = utc_now()
        self._seed_rows([(AuthEventType.MFA_FAIL, now),
                         (AuthEventType.CHALLENGE_CONTINUED, now - timedelta(seconds=5))], "inverted")
        self.assertEqual(1, self._count_attempts([AuthEventType.MFA_FAIL], window_end=now))
        self.assertEqual(0, self._count_attempts([AuthEventType.CHALLENGE_CONTINUED], window_end=now))

    def test_count_attempts_since_last_success_floors_on_the_timestamp_not_the_id(self):
        # The same inversion at the reset point: the failure was committed through another node and carries a lower
        # id than the success, but it happened after it, so it must survive the floor. Flooring by id would drop it
        # and let the lock fire an attempt late.
        now = utc_now()
        self._seed_rows([(AuthEventType.MFA_FAIL, now)], "later-fail")
        self._seed_rows([(AuthEventType.LOGIN_SUCCESS, now - timedelta(seconds=60))], "earlier-success")
        self.assertEqual(1, self._count_attempts([AuthEventType.MFA_FAIL], window_end=now,
                                                 since_last_success=True))

    def test_count_attempts_since_last_success_no_success_counts_all(self):
        # With no successful attempt in the window the floor is inert: all failed attempts count.
        self._seed_attempt("a1", [AuthEventType.MFA_FAIL])
        self._seed_attempt("a2", [AuthEventType.MFA_FAIL])
        self.assertEqual(2, self._count_attempts([AuthEventType.MFA_FAIL], since_last_success=True))

    # --- is_user_locked -------------------------------------------------------

    def test_is_user_locked_no_row(self):
        self.assertFalse(is_user_locked(self.user))

    def test_is_user_locked_timed_future(self):
        self._lock_user_for()
        self.assertTrue(is_user_locked(self.user))

    def test_is_user_locked_timed_expired(self):
        self._lock_user(utc_now() - timedelta(seconds=600))
        self.assertFalse(is_user_locked(self.user))

    def test_is_user_locked_permanent(self):
        self._lock_user(None)
        self.assertTrue(is_user_locked(self.user))

    def test_is_user_locked_unresolved_user(self):
        self.assertFalse(is_user_locked(User()))

    # --- get_user_lock clear_expired ---------------------------------------

    def _add_lock_action(self, lock_expires_at):
        self._lock_user(lock_expires_at)

    def test_clear_expired_deletes_stale_row(self):
        # An expired timed lock is dropped when the pre-check opts in.
        self._add_lock_action(utc_now() - timedelta(seconds=600))
        self.assertIsNone(get_user_lock(self.user, clear_expired=True))
        self.assertIsNone(self._state())

    def test_clear_expired_default_keeps_stale_row(self):
        # The default is a pure read: an expired row reads as unlocked but stays.
        self._add_lock_action(utc_now() - timedelta(seconds=600))
        self.assertIsNone(get_user_lock(self.user))
        self.assertIsNotNone(self._state())

    def test_clear_expired_keeps_active_lock(self):
        # A still-active timed lock is never deleted, even with clear_expired.
        self._add_lock_action(utc_now() + timedelta(seconds=600))
        self.assertIsNotNone(get_user_lock(self.user, clear_expired=True))
        self.assertIsNotNone(self._state())

    def test_clear_expired_keeps_permanent_lock(self):
        # A permanent lock is never deleted, even with clear_expired.
        self._add_lock_action(None)
        status = get_user_lock(self.user, clear_expired=True)
        self.assertIsNotNone(status)
        self.assertTrue(status.permanent)
        self.assertIsNotNone(self._state())

    def test_is_user_locked_clear_expired_deletes_stale_row(self):
        # The boolean wrapper threads clear_expired through to get_user_lock.
        self._add_lock_action(utc_now() - timedelta(seconds=600))
        self.assertFalse(is_user_locked(self.user, clear_expired=True))
        self.assertIsNone(self._state())

    # --- is_ip_blocked --------------------------------------------------------

    def test_is_ip_blocked_no_row(self):
        self.assertFalse(is_ip_blocked("203.0.113.5"))

    def test_is_ip_blocked_timed_future(self):
        self._block_ip_for("203.0.113.5")
        self.assertTrue(is_ip_blocked("203.0.113.5"))

    def test_is_ip_blocked_timed_expired(self):
        self._block_ip("203.0.113.5", utc_now() - timedelta(seconds=600))
        self.assertFalse(is_ip_blocked("203.0.113.5"))

    def test_is_ip_blocked_permanent(self):
        self._block_ip("203.0.113.5", None)
        self.assertTrue(is_ip_blocked("203.0.113.5"))

    def test_is_ip_blocked_empty_ip(self):
        # A request without a resolvable source IP is never blocked.
        self.assertFalse(is_ip_blocked(None))
        self.assertFalse(is_ip_blocked(""))

    def test_is_ip_blocked_finds_a_row_under_another_spelling_of_the_address(self):
        # g.client_ip is request.remote_addr verbatim wherever no proxy override is configured, so the
        # lookup cannot assume the spelling it is handed is the one the row was filed under.
        self._block_ip_for("2001:db8::1")
        self.assertTrue(is_ip_blocked("2001:0DB8::0:1"))

    def test_the_engine_files_a_block_under_the_canonical_identifier(self):
        # Whatever spelling reaches the engine, one address is one row - and the row an admin then reads
        # off the blocklist is the one they can pass back to the unblock endpoint.
        self.assertTrue(_upsert_ip_block("2001:0DB8::0:1", block_expires_at=utc_now() + timedelta(seconds=600),
                                         error_message=None))
        self.assertEqual("2001:db8::1", db.session.query(BlockList).one().ip)

    # --- get_ip_block ---------------------------------------------------------

    def test_get_ip_block_none_when_not_blocked(self):
        self.assertIsNone(get_ip_block("203.0.113.5"))
        self.assertIsNone(get_ip_block(None))

    def test_get_ip_block_timed_reports_remaining(self):
        now = utc_now()
        self._block_ip("203.0.113.5", now + timedelta(seconds=600))
        block = get_ip_block("203.0.113.5", now=now)
        self.assertEqual(False, block.permanent, block)
        self.assertEqual(600, block.seconds_remaining, block)
        self.assertIsNotNone(block.expires_at, block)

    def test_get_ip_block_expired_reads_as_unblocked(self):
        self._block_ip("203.0.113.5", utc_now() - timedelta(seconds=1))
        self.assertIsNone(get_ip_block("203.0.113.5"))

    def test_get_ip_block_permanent(self):
        self._block_ip("203.0.113.5", None)
        block = get_ip_block("203.0.113.5")
        self.assertEqual(True, block.permanent, block)
        self.assertIsNone(block.seconds_remaining, block)
        self.assertIsNone(block.expires_at, block)

    # --- get_ip_block clear_expired -------------------------------------------

    def test_ip_clear_expired_deletes_stale_row(self):
        # An expired timed block is dropped when the pre-check opts in.
        self._block_ip("203.0.113.5", utc_now() - timedelta(seconds=600))
        self.assertIsNone(get_ip_block("203.0.113.5", clear_expired=True))
        self.assertIsNone(self._block_state("203.0.113.5"))

    def test_ip_clear_expired_default_keeps_stale_row(self):
        # The default is a pure read: an expired row reads as unblocked but stays.
        self._block_ip("203.0.113.5", utc_now() - timedelta(seconds=600))
        self.assertIsNone(get_ip_block("203.0.113.5"))
        self.assertIsNotNone(self._block_state("203.0.113.5"))

    def test_ip_clear_expired_keeps_active_block(self):
        # A still-active timed block is never deleted, even with clear_expired.
        self._block_ip("203.0.113.5", utc_now() + timedelta(seconds=600))
        self.assertIsNotNone(get_ip_block("203.0.113.5", clear_expired=True))
        self.assertIsNotNone(self._block_state("203.0.113.5"))

    def test_ip_clear_expired_keeps_permanent_block(self):
        # A permanent block is never deleted, even with clear_expired.
        self._block_ip("203.0.113.5", None)
        block = get_ip_block("203.0.113.5", clear_expired=True)
        self.assertIsNotNone(block)
        self.assertTrue(block.permanent)
        self.assertIsNotNone(self._block_state("203.0.113.5"))

    def test_is_ip_blocked_clear_expired_deletes_stale_row(self):
        # The boolean wrapper threads clear_expired through to get_ip_block.
        self._block_ip("203.0.113.5", utc_now() - timedelta(seconds=600))
        self.assertFalse(is_ip_blocked("203.0.113.5", clear_expired=True))
        self.assertIsNone(self._block_state("203.0.113.5"))

    # --- evaluate_conditional_access_policies --------------------------------------------

    def test_evaluate_triggers_lock(self):
        self._make_policy(name="lock3", counter_type=AuthEventType.MFA_FAIL)
        self._seed_events(AuthEventType.MFA_FAIL, 3)
        evaluate_conditional_access_policies(CAContext(self.user), AuthEventType.MFA_FAIL)
        state = self._state()
        self.assertIsNotNone(state)
        self.assertIsNotNone(state.lock_expires_at)
        self.assertGreater(state.lock_expires_at, utc_now())
        self.assertTrue(is_user_locked(self.user))

    def test_evaluate_below_threshold_does_not_lock(self):
        self._make_policy(name="lock3", counter_type=AuthEventType.MFA_FAIL)
        self._seed_events(AuthEventType.MFA_FAIL, 2)
        evaluate_conditional_access_policies(CAContext(self.user), AuthEventType.MFA_FAIL)
        self.assertIsNone(self._state())

    def test_evaluate_no_op_for_unresolved_user(self):
        self._make_policy(name="lock3", counter_type=AuthEventType.MFA_FAIL)
        # No event_type / no resolved user must be a no-op without raising.
        evaluate_conditional_access_policies(CAContext(self.user), None)
        evaluate_conditional_access_policies(CAContext(User()), AuthEventType.MFA_FAIL)
        self.assertIsNone(self._state())

    def test_evaluate_disabled_policy_skipped(self):
        self._make_policy(name="off", counter_type=AuthEventType.MFA_FAIL, enabled=False)
        self._seed_events(AuthEventType.MFA_FAIL, 5)
        evaluate_conditional_access_policies(CAContext(self.user), AuthEventType.MFA_FAIL)
        self.assertIsNone(self._state())

    def test_evaluate_non_matching_event_type_skipped(self):
        self._make_policy(name="mfa", counter_type=AuthEventType.MFA_FAIL)
        self._seed_events(AuthEventType.PIN_FAIL, 5)
        evaluate_conditional_access_policies(CAContext(self.user), AuthEventType.PIN_FAIL)
        self.assertIsNone(self._state())

    def test_evaluate_combined_count_across_tracked_types(self):
        # A policy tracking several types locks on the combined count: 2 + 1 = 3 reaches the threshold even though
        # neither type alone does.
        self._make_policy(name="combo",
                          counter_type=[AuthEventType.PASSWORD_FAIL, AuthEventType.MFA_FAIL])
        self._seed_events(AuthEventType.PASSWORD_FAIL, 2)
        self._seed_events(AuthEventType.MFA_FAIL, 1)
        # The current request is an MFA_FAIL — one of the tracked types.
        evaluate_conditional_access_policies(CAContext(self.user), AuthEventType.MFA_FAIL)
        self.assertTrue(is_user_locked(self.user))

    def test_evaluate_untracked_current_event_skips_policy(self):
        # The policy only reacts when the current event type is one it tracks, even if enough events of its tracked
        # types already exist.
        self._make_policy(name="combo",
                          counter_type=[AuthEventType.PASSWORD_FAIL, AuthEventType.PIN_FAIL])
        self._seed_events(AuthEventType.PASSWORD_FAIL, 3)
        # MFA_FAIL is not tracked by this policy -> skipped, no lock.
        evaluate_conditional_access_policies(CAContext(self.user), AuthEventType.MFA_FAIL)
        self.assertIsNone(self._state())
        # A tracked type triggers it.
        evaluate_conditional_access_policies(CAContext(self.user), AuthEventType.PASSWORD_FAIL)
        self.assertTrue(is_user_locked(self.user))

    def test_stage_exact_threshold_selection(self):
        # A stage fires only at its exact threshold - here 5 (mild) and 15 (severe) - so an intermediate count
        # between the two triggers nothing.
        _, stages = self._make_policy(
            name="tiers", counter_type=AuthEventType.MFA_FAIL,
            stages=(StageDefinition(15, [StageActionDefinition(ConditionalAccessAction.LOCK_USER, 1800)]),
                    StageDefinition(5, [StageActionDefinition(ConditionalAccessAction.LOCK_USER, 600)])))
        severe_stage, mild_stage = stages[0], stages[1]

        # Exactly 5 -> the mild stage fires. The recorded outcome names the stage by its threshold.
        self._seed_events(AuthEventType.MFA_FAIL, 5)
        self.assertListEqual([mild_stage.failure_threshold], self._triggered_thresholds())

        # 6..14 are between the two thresholds -> nothing fires.
        self._seed_events(AuthEventType.MFA_FAIL, 3)  # total 8
        self.assertListEqual([], self._triggered_thresholds())

        # Exactly 15 -> the severe stage fires.
        self._seed_events(AuthEventType.MFA_FAIL, 7)  # total 15
        self.assertListEqual([severe_stage.failure_threshold], self._triggered_thresholds())

    def test_successful_login_resets_lock_counter(self):
        # A completed login clears the accumulated failures, so the threshold applies only to failures after the
        # login and a single later typo does not re-lock an already-authenticated user.
        now = utc_now()
        self._make_policy(name="lock3", counter_type=AuthEventType.MFA_FAIL)
        self._seed_events(AuthEventType.MFA_FAIL, 3, timestamp=now - timedelta(seconds=300))
        self._seed_events(AuthEventType.LOGIN_SUCCESS, 1, timestamp=now - timedelta(seconds=200))

        # One failure after the successful login: 1 < 3, not locked - the three pre-login failures no longer count.
        self._seed_events(AuthEventType.MFA_FAIL, 1, timestamp=now - timedelta(seconds=100))
        evaluate_conditional_access_policies(CAContext(self.user), AuthEventType.MFA_FAIL, now=now)
        self.assertIsNone(self._state())
        self.assertFalse(is_user_locked(self.user))

        # Two more post-login failures reach the threshold again (1 + 2 = 3) -> locked.
        self._seed_events(AuthEventType.MFA_FAIL, 2, timestamp=now - timedelta(seconds=50))
        evaluate_conditional_access_policies(CAContext(self.user), AuthEventType.MFA_FAIL, now=now)
        self.assertTrue(is_user_locked(self.user))

    def test_policy_lock_records_the_policy_cause(self):
        # A policy lock names itself, so the Locked Users page can tell it from one an admin imposed.
        now = utc_now()
        self._make_policy(name="cause", counter_type=AuthEventType.MFA_FAIL)
        self._seed_events(AuthEventType.MFA_FAIL, 3, timestamp=now - timedelta(seconds=100))
        evaluate_conditional_access_policies(CAContext(self.user), AuthEventType.MFA_FAIL, now=now)
        self.assertEqual(RestrictionCause.POLICY, self._state().lock_cause)

    def test_policy_lock_overwrites_a_manual_timed_lock_cause(self):
        # The cause describes the lock now in force, so a policy lock that strengthens an admin's timed one
        # becomes a policy lock rather than staying attributed to the admin.
        now = utc_now()
        lock_user(self.user, duration_seconds=60, now=now)
        self._make_policy(name="cause2", counter_type=AuthEventType.MFA_FAIL)
        self._seed_events(AuthEventType.MFA_FAIL, 3, timestamp=now - timedelta(seconds=100))
        evaluate_conditional_access_policies(CAContext(self.user), AuthEventType.MFA_FAIL, now=now)
        self.assertEqual(RestrictionCause.POLICY, self._state().lock_cause)

    def test_a_policy_lock_declined_as_a_weakening_keeps_the_manual_cause(self):
        # The upsert refuses to downgrade a permanent lock to a timed one, so the row - cause included - is
        # left exactly as the admin wrote it.
        now = utc_now()
        lock_user(self.user, now=now)
        self._make_policy(name="cause3", counter_type=AuthEventType.MFA_FAIL)
        self._seed_events(AuthEventType.MFA_FAIL, 3, timestamp=now - timedelta(seconds=100))
        evaluate_conditional_access_policies(CAContext(self.user), AuthEventType.MFA_FAIL, now=now)
        state = self._state()
        self.assertIsNone(state.lock_expires_at)
        self.assertEqual(RestrictionCause.MANUAL, state.lock_cause)

    def test_a_manual_lock_is_enforced_like_a_policy_lock(self):
        # The whole point of writing the same row: the pre-check reads it whoever wrote it, so a manual lock
        # needs no engine change to take effect.
        lock_user(self.user)
        self.assertTrue(is_user_locked(self.user))

    def test_reset_on_success_is_on_by_default(self):
        # The default reproduces the historic behaviour, which is what makes the flag safe to add.
        policy, _ = self._make_policy(name="default", counter_type=AuthEventType.MFA_FAIL)
        self.assertTrue(policy.reset_on_success)

    def test_reset_on_success_disabled_keeps_pre_login_failures(self):
        # Without the reset the threshold measures every tracked failure in the raw window, so failures that
        # precede a successful login still count towards it.
        now = utc_now()
        self._make_policy(name="lock3-noreset", counter_type=AuthEventType.MFA_FAIL, reset_on_success=False)
        self._seed_events(AuthEventType.MFA_FAIL, 2, timestamp=now - timedelta(seconds=300))
        self._seed_events(AuthEventType.LOGIN_SUCCESS, 1, timestamp=now - timedelta(seconds=200))
        self._seed_events(AuthEventType.MFA_FAIL, 1, timestamp=now - timedelta(seconds=100))

        # 2 + 1 = 3, the stage's threshold: the login did not clear the slate, so this locks where the
        # default would count only the single post-login failure and leave the user alone.
        evaluate_conditional_access_policies(CAContext(self.user), AuthEventType.MFA_FAIL, now=now)
        self.assertIsNotNone(self._state())
        self.assertTrue(is_user_locked(self.user))

    def test_reset_on_success_disabled_keeps_pre_login_attempts(self):
        # The same for PER_ATTEMPT, which floors on the last successful *attempt* rather than the last row.
        now = utc_now()
        self._make_policy(name="attempts-noreset", counter_type=AuthEventType.MFA_FAIL,
                          count_mode=CountMode.PER_ATTEMPT, reset_on_success=False)
        self._seed_attempts(AuthEventType.MFA_FAIL, 2, timestamp=now - timedelta(seconds=300))
        self._seed_attempts(AuthEventType.LOGIN_SUCCESS, 1, timestamp=now - timedelta(seconds=200), start=2)
        self._seed_attempts(AuthEventType.MFA_FAIL, 1, timestamp=now - timedelta(seconds=100), start=3)

        evaluate_conditional_access_policies(CAContext(self.user), AuthEventType.MFA_FAIL, now=now)
        self.assertTrue(is_user_locked(self.user))

    def test_reset_on_success_does_not_reach_a_source_ip_policy(self):
        # An IP signal is aggregated across accounts, so one account's legitimate login must never clear it -
        # the flag is a user-policy setting and _policy_count_ip does not take it. The CRUD rejects a source-IP
        # policy that asks for the reset (see _validate_reset_on_success), so a stored one is always False; the
        # policy here is built directly with it set to show the engine does not depend on that.
        now = utc_now()
        ip = "10.0.0.77"
        self._make_policy(name="spray", counter_type=AuthEventType.PASSWORD_FAIL,
                          target=ConditionalAccessTarget.SOURCE_IP, reset_on_success=True,
                          stages=(StageDefinition(3, [StageActionDefinition(ConditionalAccessAction.BLOCK_IP, 600)]),))
        self._seed_ip_events(ip, AuthEventType.PASSWORD_FAIL, n_users=3, timestamp=now - timedelta(seconds=300))
        self._seed_events(AuthEventType.LOGIN_SUCCESS, 1, timestamp=now - timedelta(seconds=200))

        evaluate_conditional_access_policies(CAContext(self.user, source_ip=ip), AuthEventType.PASSWORD_FAIL, now=now)
        self.assertIsNotNone(self._block_state(ip))

    def test_expired_lock_is_reapplied_when_the_threshold_is_still_met(self):
        # An expired lock leaves the failures in the window, so the stage locks the user again rather than leaving a
        # dead zone where the threshold is met but nothing is in force.
        self._make_policy(name="lock3", counter_type=AuthEventType.MFA_FAIL)
        self._seed_events(AuthEventType.MFA_FAIL, 3)
        evaluate_conditional_access_policies(CAContext(self.user), AuthEventType.MFA_FAIL)
        self.assertTrue(is_user_locked(self.user))

        # The lock runs out while the original failures are still in the window.
        state = self._state()
        state.lock_expires_at = utc_now() - timedelta(seconds=10)
        db.session.commit()
        self.assertFalse(is_user_locked(self.user))

        # The threshold is still met, so the stage locks again.
        evaluate_conditional_access_policies(CAContext(self.user), AuthEventType.MFA_FAIL)
        self.assertTrue(is_user_locked(self.user))

    def test_admin_unlock_is_undone_when_the_threshold_is_still_met(self):
        # An admin lifting the lock deletes the row, but the failures stay in the window, so the stage locks the
        # user again on the next evaluation.
        self._make_policy(name="lock3", counter_type=AuthEventType.MFA_FAIL)
        self._seed_events(AuthEventType.MFA_FAIL, 3)
        evaluate_conditional_access_policies(CAContext(self.user), AuthEventType.MFA_FAIL)
        self.assertTrue(is_user_locked(self.user))

        # Admin lifts the lock by deleting the row.
        db.session.delete(self._state())
        db.session.commit()
        self.assertFalse(is_user_locked(self.user))

        # The threshold is still met, so the stage locks again.
        evaluate_conditional_access_policies(CAContext(self.user), AuthEventType.MFA_FAIL)
        self.assertTrue(is_user_locked(self.user))

    def test_fire_once_default_does_not_refire_above_threshold(self):
        # By default (retrigger_above_threshold unset), a further failure that pushes the count above the
        # threshold after the lock expires does not re-fire the threshold-3 stage.
        self._make_policy(name="lock3", counter_type=AuthEventType.MFA_FAIL)
        self._seed_events(AuthEventType.MFA_FAIL, 3)
        evaluate_conditional_access_policies(CAContext(self.user), AuthEventType.MFA_FAIL)
        self.assertTrue(is_user_locked(self.user))

        state = self._state()
        state.lock_expires_at = utc_now() - timedelta(seconds=10)
        db.session.commit()
        self.assertFalse(is_user_locked(self.user))

        # Count climbs to 4 (> 3) -> no exact match -> no re-lock.
        self._seed_events(AuthEventType.MFA_FAIL, 1)
        evaluate_conditional_access_policies(CAContext(self.user), AuthEventType.MFA_FAIL)
        self.assertFalse(is_user_locked(self.user))

    def test_retrigger_above_threshold_refires(self):
        # With retrigger_above_threshold set, the action keeps firing while the count stays at or above its
        # threshold, so after the lock expires a further failure (count 4 >= 3) re-locks the user.
        _, stages = self._make_policy(name="lock3", counter_type=AuthEventType.MFA_FAIL)
        stages[0].actions[0].retrigger_above_threshold = True
        db.session.commit()
        self._seed_events(AuthEventType.MFA_FAIL, 3)
        evaluate_conditional_access_policies(CAContext(self.user), AuthEventType.MFA_FAIL)
        self.assertTrue(is_user_locked(self.user))

        state = self._state()
        state.lock_expires_at = utc_now() - timedelta(seconds=10)
        db.session.commit()
        self.assertFalse(is_user_locked(self.user))

        # Count climbs to 4 (>= 3) -> the re-triggering action fires again.
        self._seed_events(AuthEventType.MFA_FAIL, 1)
        evaluate_conditional_access_policies(CAContext(self.user), AuthEventType.MFA_FAIL)
        self.assertTrue(is_user_locked(self.user))

    def test_fire_once_still_fires_when_a_single_evaluation_skips_the_exact_threshold(self):
        # Regression for a count that steps past the threshold in one evaluation instead of landing on it exactly -
        # e.g. two concurrent requests each committing their own row before either counts (F7), or here, one
        # request staging two tracked rows at once (a multichallenge/push_wait flow: engine.py's own docstring
        # example). Both rows are this one request's own contribution, named directly via own_row_ids (not their
        # shared attempt_id - see the next test for why that distinction matters), so the fix (count_before
        # excludes exactly these two rows) sees them as a single step from 2 to 4 - still a crossing of threshold 3
        # - and fires, where a plain `count == threshold` (4 != 3) would silently never lock the user for this
        # crossing at all.
        self._make_policy(name="lock3", counter_type=AuthEventType.MFA_FAIL)
        self._seed_events(AuthEventType.MFA_FAIL, 2)
        own_row_ids = tuple(self._seed_attempt("att-race", [AuthEventType.MFA_FAIL, AuthEventType.MFA_FAIL]))
        evaluate_conditional_access_policies(CAContext(self.user, own_row_ids=own_row_ids), AuthEventType.MFA_FAIL)
        self.assertTrue(is_user_locked(self.user))

    def test_fire_once_does_not_refire_on_a_later_request_of_the_same_multi_request_attempt(self):
        # Regression: an attempt_id can be shared by several requests, not just several rows of one request (a
        # challenge trigger, a wrong answer, the retry - see ConditionalAccessContext.attempt_id). Excluding by
        # that shared id (the pre-fix behaviour) would exclude an *earlier* request's row too, undercounting
        # count_before and making the action fire again on a later request that adds no new crossing - here a
        # second wrong answer against the same open challenge, sharing "att-shared" with the first.
        self._make_policy(name="lock3", counter_type=AuthEventType.MFA_FAIL)
        self._seed_events(AuthEventType.MFA_FAIL, 2)
        # First request of the attempt: count 2 -> 3, crosses the threshold, fires once.
        own_row_ids = tuple(self._seed_attempt("att-shared", [AuthEventType.MFA_FAIL]))
        first = evaluate_conditional_access_policies(CAContext(self.user, own_row_ids=own_row_ids),
                                                      AuthEventType.MFA_FAIL)
        self.assertEqual(1, len(first))
        self.assertTrue(is_user_locked(self.user))

        # Second request of the *same* attempt (shares "att-shared" with the first, but is evaluated separately,
        # so it only names its own new row in own_row_ids): count 3 -> 4, already past the threshold before this
        # request's own row joined it, so the fire-once action must not trigger a second time.
        own_row_ids = tuple(self._seed_attempt("att-shared", [AuthEventType.MFA_FAIL]))
        second = evaluate_conditional_access_policies(CAContext(self.user, own_row_ids=own_row_ids),
                                                       AuthEventType.MFA_FAIL)
        self.assertEqual(0, len(second))

    def test_per_attempt_fire_once_does_not_refire_on_a_later_request_of_the_same_multi_request_attempt(self):
        # Regression: for PER_ATTEMPT, count_before must exclude own_row_ids from the rows *before* they are
        # reduced to one representative per attempt (count_subject_attempts' own exclude_row_ids), not via the
        # row_filter applied only to the already-reduced representative (_count_matching_attempts). The latter
        # would drop the *whole* attempt whenever its own new row becomes the representative - the usual case,
        # being latest - even though the attempt also has an earlier, non-excluded row and should still count.
        self._make_policy(name="lock3-attempts", counter_type=AuthEventType.MFA_FAIL,
                          count_mode=CountMode.PER_ATTEMPT)
        self._seed_attempts(AuthEventType.MFA_FAIL, 2)
        # First request of a new attempt: count 2 -> 3 attempts, crosses the threshold, fires once.
        own_row_ids = tuple(self._seed_attempt("att-shared", [AuthEventType.MFA_FAIL]))
        first = evaluate_conditional_access_policies(CAContext(self.user, own_row_ids=own_row_ids),
                                                      AuthEventType.MFA_FAIL)
        self.assertEqual(1, len(first))
        self.assertTrue(is_user_locked(self.user))

        # Second request of the *same* attempt (a second wrong answer against the same open challenge, sharing
        # "att-shared" with the first): still only 3 attempts total - "att-shared" was already one of them, via
        # its first row, and stays one via that same row once its own new second row is excluded - so this must
        # not fire again.
        own_row_ids = tuple(self._seed_attempt("att-shared", [AuthEventType.MFA_FAIL]))
        second = evaluate_conditional_access_policies(CAContext(self.user, own_row_ids=own_row_ids),
                                                       AuthEventType.MFA_FAIL)
        self.assertEqual(0, len(second))

        # A third request of the same attempt must not fire either - not just "not twice in a row".
        own_row_ids = tuple(self._seed_attempt("att-shared", [AuthEventType.MFA_FAIL]))
        third = evaluate_conditional_access_policies(CAContext(self.user, own_row_ids=own_row_ids),
                                                      AuthEventType.MFA_FAIL)
        self.assertEqual(0, len(third))

    def test_count_before_does_not_exclude_own_rows_from_the_reset_on_success_floor(self):
        # Regression: own_row_ids must exclude a request's own rows from the *count* only, never from the
        # since_last_success floor lookup (the most recent LOGIN_SUCCESS in the window) - excluding a row from
        # both would move the floor itself whenever the excluded row is the success the floor stands on, making
        # count_before cover a *wider* range than count and potentially exceed it, so a genuine crossing is
        # never detected (count_before < threshold <= count becomes unsatisfiable).
        self._make_policy(name="lock3-reset", counter_type=AuthEventType.MFA_FAIL)
        now = utc_now()
        # Three old failures, all before the success that should floor the count.
        self._seed_events(AuthEventType.MFA_FAIL, 3, timestamp=now - timedelta(seconds=500))
        # This one request's own contribution: the success that resets the counter, plus three new failures
        # after it (own_row_ids names all four - the whole point being that the success is among them).
        own_row_ids = list(self._seed_attempt("own-request", [AuthEventType.LOGIN_SUCCESS],
                                              timestamp=now - timedelta(seconds=200)))
        own_row_ids += self._seed_attempt("own-request", [AuthEventType.MFA_FAIL] * 3,
                                          timestamp=now - timedelta(seconds=10))

        # count is floored at the success (unaffected by exclusion): only the 3 new failures after it count,
        # crossing threshold 3 - a genuine, real crossing this evaluation is the one that caused.
        evaluation = evaluate_conditional_access_policies(CAContext(self.user, own_row_ids=tuple(own_row_ids)),
                                                           AuthEventType.MFA_FAIL, now=now)
        self.assertEqual(1, len(evaluation))
        self.assertTrue(is_user_locked(self.user))

    def test_dry_run_writes_no_state(self):
        self._make_policy(name="dry", counter_type=AuthEventType.MFA_FAIL, dry_run=True)
        self._seed_events(AuthEventType.MFA_FAIL, 5)
        evaluate_conditional_access_policies(CAContext(self.user), AuthEventType.MFA_FAIL)
        self.assertIsNone(self._state())
        self.assertFalse(is_user_locked(self.user))

    def test_dry_run_returns_an_outcome_for_every_action_it_would_have_run(self):
        # A dry-run policy writes no state; what it would have done comes back as outcomes for the caller to record
        # as this request's history, since the engine itself never writes them.
        policy, _stages = self._make_policy(name="dry", counter_type=AuthEventType.MFA_FAIL, dry_run=True)
        self._seed_events(AuthEventType.MFA_FAIL, 3)
        outcomes = evaluate_conditional_access_policies(CAContext(self.user), AuthEventType.MFA_FAIL)

        self.assertEqual(1, len(outcomes))
        outcome = outcomes[0]
        self.assertTrue(outcome.dry_run)
        self.assertEqual(str(ConditionalAccessAction.LOCK_USER), outcome.action_type)
        self.assertEqual("dry", outcome.policy_name)
        self.assertEqual(3, outcome.threshold)
        self.assertEqual(3, outcome.event_count)
        # An unnamed stage contributes no name; the threshold identifies the stage either way.
        self.assertIsNone(outcome.stage_name)
        # The outcome carries the expiry the lock would have had, for comparison with an enforced run; action-specific
        # detail lives in `info` (JSON) rather than a dedicated column, since only two of the seven action types
        # would ever use it.
        self.assertIn("expires_at", outcome.info)
        # Still a dry run: no lock state is ever written.
        self.assertIsNone(self._state())
        self.assertFalse(is_user_locked(self.user))

    def test_dry_run_one_outcome_per_matching_policy(self):
        # Several dry-run policies tracking the same event all evaluate on one request, so it yields one outcome
        # per policy that would have triggered.
        self._make_policy(name="dry_a", counter_type=AuthEventType.MFA_FAIL, dry_run=True)
        self._make_policy(name="dry_b", counter_type=AuthEventType.MFA_FAIL, dry_run=True, priority=2,
                          stages=(StageDefinition(
                              2, [StageActionDefinition(ConditionalAccessAction.PERMANENT_LOCK_USER)]),))
        self._seed_events(AuthEventType.MFA_FAIL, 3)
        outcomes = evaluate_conditional_access_policies(CAContext(self.user), AuthEventType.MFA_FAIL)

        # dry_b's PERMANENT_LOCK_USER is fire-once at threshold 2 and the count is 3, so only dry_a matches.
        self.assertEqual(["dry_a"], [outcome.policy_name for outcome in outcomes])
        self.assertIsNone(self._state())

    def test_dry_run_outcome_records_the_stage_name_when_the_stage_has_one(self):
        # A named stage puts its label in the outcome, so an admin reading the history sees "Lock 10 min" rather
        # than only a threshold.
        self._make_policy(
            name="dry_named", counter_type=AuthEventType.MFA_FAIL, dry_run=True,
            stages=(StageDefinition(3, [StageActionDefinition(ConditionalAccessAction.LOCK_USER, 600)],
                                    name="Lock 10 min"),))
        self._seed_events(AuthEventType.MFA_FAIL, 3)
        outcome = evaluate_conditional_access_policies(CAContext(self.user), AuthEventType.MFA_FAIL)[0]
        self.assertEqual("Lock 10 min", outcome.stage_name)

    def test_dry_run_below_threshold_records_nothing(self):
        self._make_policy(name="dry", counter_type=AuthEventType.MFA_FAIL, dry_run=True)
        self._seed_events(AuthEventType.MFA_FAIL, 2)  # below the threshold of 3
        self.assertEqual([], evaluate_conditional_access_policies(CAContext(self.user),
                AuthEventType.MFA_FAIL))
        self.assertIsNone(self._state())

    def test_dry_run_fire_once_records_nothing_above_threshold(self):
        # A fire-once action fires only at the exact threshold, and dry-run does not stop the count climbing, so
        # once the count passes the threshold it records nothing until the window rolls over or a success resets
        # it - the same semantics as a live fire-once policy.
        self._make_policy(name="dry", counter_type=AuthEventType.MFA_FAIL, dry_run=True)
        self._seed_events(AuthEventType.MFA_FAIL, 6)  # well past the threshold of 3
        self.assertEqual([], evaluate_conditional_access_policies(CAContext(self.user),
                AuthEventType.MFA_FAIL))

    def test_dry_run_retrigger_records_a_outcome_above_threshold(self):
        # With a re-triggering action the dry run keeps reporting for as long as the count stays at or above the
        # threshold, which is what makes dry run usable for sizing a policy.
        _, stages = self._make_policy(name="dry", counter_type=AuthEventType.MFA_FAIL, dry_run=True)
        stages[0].actions[0].retrigger_above_threshold = True
        db.session.commit()
        self._seed_events(AuthEventType.MFA_FAIL, 6)  # count 6 >= threshold 3
        outcomes = evaluate_conditional_access_policies(CAContext(self.user), AuthEventType.MFA_FAIL)

        self.assertEqual(1, len(outcomes))
        self.assertEqual(3, outcomes[0].threshold)
        self.assertEqual(6, outcomes[0].event_count)
        self.assertIsNone(self._state())

    def test_dry_run_records_on_every_qualifying_request(self):
        # A re-triggering action qualifies on every request at or above its threshold, so both requests record an
        # outcome; dry run differs only in enforcement, writing no lock, so no state exists at the end.
        _, stages = self._make_policy(name="dry", counter_type=AuthEventType.MFA_FAIL, dry_run=True)
        stages[0].actions[0].retrigger_above_threshold = True
        db.session.commit()
        self._seed_events(AuthEventType.MFA_FAIL, 3)

        self.assertEqual(1, len(evaluate_conditional_access_policies(CAContext(self.user),
                AuthEventType.MFA_FAIL)))
        self._seed_events(AuthEventType.MFA_FAIL, 1)
        self.assertEqual(1, len(evaluate_conditional_access_policies(CAContext(self.user),
                AuthEventType.MFA_FAIL)))
        self.assertIsNone(self._state())

    def test_dry_run_records_one_outcome_per_pending_action_of_the_stage(self):
        # One outcome per action, not per stage: each action is a separate thing that would have happened, and the
        # history is queried by action.
        self._make_policy(
            name="dry", counter_type=AuthEventType.MFA_FAIL, dry_run=True,
            stages=(StageDefinition(3, [StageActionDefinition(ConditionalAccessAction.LOCK_USER, 600),
                                           StageActionDefinition(ConditionalAccessAction.PERMANENT_LOCK_USER)]),))
        self._seed_events(AuthEventType.MFA_FAIL, 3)
        outcomes = evaluate_conditional_access_policies(CAContext(self.user), AuthEventType.MFA_FAIL)

        self.assertEqual([str(ConditionalAccessAction.LOCK_USER), str(ConditionalAccessAction.PERMANENT_LOCK_USER)],
                         [outcome.action_type for outcome in outcomes])
        # Only the timed action carries an expiry; a permanent lock has none by definition, so it records no info.
        self.assertIn("expires_at", outcomes[0].info)
        self.assertIsNone(outcomes[1].info)

    def test_dry_run_outcome_has_no_expiry_when_the_duration_is_misconfigured(self):
        # An invalid duration makes the enforced path skip the action entirely, but in dry run the outcome is
        # still produced with no expiry - exactly the misconfiguration a dry run is meant to surface.
        self._make_policy(
            name="dry_broken", counter_type=AuthEventType.MFA_FAIL, dry_run=True,
            stages=(StageDefinition(3, [StageActionDefinition(ConditionalAccessAction.LOCK_USER, "not-a-duration")]),))
        self._seed_events(AuthEventType.MFA_FAIL, 3)
        outcome = evaluate_conditional_access_policies(CAContext(self.user), AuthEventType.MFA_FAIL)[0]
        self.assertEqual(str(ConditionalAccessAction.LOCK_USER), outcome.action_type)
        self.assertIsNone(outcome.info)

    def test_leaving_dry_run_does_not_count_failures_from_the_trial(self):
        # Failures accumulated while the policy was dry-run must not count once it starts enforcing - flipping
        # dry_run off is the transition dry-run exists to make safe.
        policy, _stages = self._make_policy(name="was_dry", counter_type=AuthEventType.MFA_FAIL, dry_run=True)
        self._seed_events(AuthEventType.MFA_FAIL, 3)
        evaluate_conditional_access_policies(CAContext(self.user), AuthEventType.MFA_FAIL)
        self.assertFalse(is_user_locked(self.user))  # still dry-run: no lock

        # Through the lib function, not the ORM directly: that is what actually sets enforced_since on the
        # True -> False transition (see update_conditional_access_policy).
        update_conditional_access_policy(policy.id, dry_run=False)
        # The engine reads policies on its own ca-session transaction (see session.get_ca_session); release it so
        # the next evaluate() call starts a fresh one and observes the update just committed above.
        release_ca_connection()

        # The 3 failures from the trial are still within time_window_seconds, but must not count: only a new
        # failure after enforced_since does.
        evaluate_conditional_access_policies(CAContext(self.user), AuthEventType.MFA_FAIL)
        self.assertFalse(is_user_locked(self.user))

        self._seed_events(AuthEventType.MFA_FAIL, 3)
        evaluate_conditional_access_policies(CAContext(self.user), AuthEventType.MFA_FAIL)
        self.assertTrue(is_user_locked(self.user))

    def test_leaving_dry_run_with_reset_counters_on_enforce_false_keeps_trial_failures(self):
        # The opt-out: an admin who wants to enforce immediately against what the trial already
        # accumulated skips the enforced_since floor by passing reset_counters_on_enforce=False.
        policy, _stages = self._make_policy(name="was_dry_kept", counter_type=AuthEventType.MFA_FAIL, dry_run=True)
        self._seed_events(AuthEventType.MFA_FAIL, 3)
        evaluate_conditional_access_policies(CAContext(self.user), AuthEventType.MFA_FAIL)
        self.assertFalse(is_user_locked(self.user))  # still dry-run: no lock

        update_conditional_access_policy(policy.id, dry_run=False, reset_counters_on_enforce=False)
        release_ca_connection()

        # The 3 failures from the trial still count, so the very next evaluation (with no new failure)
        # already sees the threshold met and locks.
        evaluate_conditional_access_policies(CAContext(self.user), AuthEventType.MFA_FAIL)
        self.assertTrue(is_user_locked(self.user))

    def test_returning_to_dry_run_keeps_the_count_floor(self):
        # A policy switched back to dry-run mid-enforcement is asked what it *would* do right now, and right now it
        # would still be counting from its floor. Counting the discarded trial failures again would report a lock
        # the enforcing policy would never have applied.
        policy, _stages = self._make_policy(name="dry_again", counter_type=AuthEventType.MFA_FAIL, dry_run=True)
        self._seed_events(AuthEventType.MFA_FAIL, 3)

        update_conditional_access_policy(policy.id, dry_run=False)
        release_ca_connection()
        self.assertListEqual([], evaluate_conditional_access_policies(CAContext(self.user),
                                                                      AuthEventType.MFA_FAIL))

        update_conditional_access_policy(policy.id, dry_run=True)
        release_ca_connection()
        self.assertListEqual([], evaluate_conditional_access_policies(CAContext(self.user),
                                                                      AuthEventType.MFA_FAIL))
        self.assertFalse(is_user_locked(self.user))

        # The floor still only hides what came before it: failures seeded now do reach the threshold, and the
        # trial reports the lock it would have applied.
        self._seed_events(AuthEventType.MFA_FAIL, 3)
        outcomes = evaluate_conditional_access_policies(CAContext(self.user), AuthEventType.MFA_FAIL)
        self.assertEqual(1, len(outcomes))
        self.assertEqual(str(ConditionalAccessAction.LOCK_USER), outcomes[0].action_type)
        self.assertFalse(is_user_locked(self.user))

    def test_dry_run_source_ip_policy_records_a_outcome_without_blocking(self):
        ip = "10.10.0.5"
        self._make_policy(name="dry_ip", counter_type=AuthEventType.PASSWORD_FAIL, dry_run=True,
                          target=ConditionalAccessTarget.SOURCE_IP,
                          stages=(StageDefinition(2, [StageActionDefinition(ConditionalAccessAction.BLOCK_IP, 600)]),))
        self._seed_ip_events(ip, AuthEventType.PASSWORD_FAIL, n_users=2, per_user=1)
        outcomes = evaluate_conditional_access_policies(CAContext(self.user, ip), AuthEventType.PASSWORD_FAIL)

        self.assertEqual("dry_ip", outcomes[0].policy_name)
        self.assertEqual(str(ConditionalAccessAction.BLOCK_IP), outcomes[0].action_type)
        # Dry run: the IP is never actually blocked.
        self.assertIsNone(self._block_state(ip))

    def test_a_failing_policy_does_not_cost_the_other_policies_their_evaluation(self):
        # Each policy is guarded separately, so one policy raising does not disable the ones ordered behind it or
        # propagate the failure.
        # The caller retries the whole evaluation if the call never returns, and a stage whose actions leave no
        # state (EMAIL only) has nothing to stop the retry from repeating them.
        self._make_policy(name="broken", counter_type=AuthEventType.MFA_FAIL, priority=1)
        self._make_policy(name="works", counter_type=AuthEventType.MFA_FAIL, priority=2)
        self._seed_events(AuthEventType.MFA_FAIL, 3)

        real = engine._evaluate_policy
        calls = []

        def fail_the_first(policy, *args, **kwargs):
            calls.append(policy.name)
            if policy.name == "broken":
                raise RuntimeError("policy boom")
            return real(policy, *args, **kwargs)

        with mock.patch.object(engine, "_evaluate_policy", side_effect=fail_the_first):
            outcomes = evaluate_conditional_access_policies(CAContext(self.user), AuthEventType.MFA_FAIL)

        self.assertListEqual(["broken", "works"], calls)
        # The surviving policy still locked the user, and nothing propagated to the caller.
        self.assertListEqual([str(ConditionalAccessAction.LOCK_USER)],
                [outcome.action_type for outcome in outcomes])
        self.assertTrue(is_user_locked(self.user))

    def test_dry_run_records_its_outcome_without_locking(self):
        self._make_policy(name="dry", counter_type=AuthEventType.MFA_FAIL, dry_run=True)
        self._seed_events(AuthEventType.MFA_FAIL, 3)
        outcomes = evaluate_conditional_access_policies(CAContext(self.user), AuthEventType.MFA_FAIL)
        self.assertListEqual([True], [outcome.dry_run for outcome in outcomes])
        self.assertFalse(is_user_locked(self.user))

    @smtpmock.activate
    def test_dry_run_email_action_records_the_outcome_but_sends_nothing(self):
        # Dry-run must not produce the side effect itself: the outcome names EMAIL_ADMIN, but no mail is sent.
        smtpmock.setdata(response={})
        add_smtpserver(identifier="actionmail", server="1.2.3.4", tls=False)
        db.session.add(Admin(username="ca_dry_adm", email="dryadm@example.com"))
        db.session.commit()
        try:
            self._make_policy(
                name="dry_mail", counter_type=AuthEventType.MFA_FAIL, dry_run=True,
                stages=(StageDefinition(3, [StageActionDefinition(ConditionalAccessAction.EMAIL_ADMIN,
                                                                     {"smtp_identifier": "actionmail",
                                                                      "subject": "s", "body": "b"})]),))
            self._seed_events(AuthEventType.MFA_FAIL, 3)
            outcomes = evaluate_conditional_access_policies(CAContext(self.user), AuthEventType.MFA_FAIL)

            self.assertListEqual([str(ConditionalAccessAction.EMAIL_ADMIN)],
                                 [outcome.action_type for outcome in outcomes])
            # Nothing was handed to the SMTP layer at all (the mock reports no recipient).
            self.assertIsNone(smtpmock.get_sent_recipient())
        finally:
            delete_smtpserver("actionmail")
            db.session.query(Admin).filter_by(username="ca_dry_adm").delete()
            db.session.commit()

    def test_dry_run_does_not_suppress_a_live_policy_on_the_same_request(self):
        # A dry-run policy is inert, not blocking: an enforcing policy tripped by the same request still locks;
        # both produce an outcome, and only the dry-run one is flagged.
        self._make_policy(name="dry", counter_type=AuthEventType.MFA_FAIL, dry_run=True, priority=1)
        self._make_policy(name="live", counter_type=AuthEventType.MFA_FAIL, priority=2)
        self._seed_events(AuthEventType.MFA_FAIL, 3)
        outcomes = evaluate_conditional_access_policies(CAContext(self.user), AuthEventType.MFA_FAIL)

        self.assertEqual([("dry", True), ("live", False)],
                         [(outcome.policy_name, outcome.dry_run) for outcome in outcomes])
        self.assertTrue(is_user_locked(self.user))

    # --- outcomes of an enforced policy: only what actually happened ------------

    def test_enforced_lock_records_the_expiry_it_wrote(self):
        self._make_policy(name="live", counter_type=AuthEventType.MFA_FAIL,
                          stages=(StageDefinition(3, [StageActionDefinition(ConditionalAccessAction.LOCK_USER, 600)]),))
        self._seed_events(AuthEventType.MFA_FAIL, 3)
        outcomes = evaluate_conditional_access_policies(CAContext(self.user), AuthEventType.MFA_FAIL)

        self.assertEqual(1, len(outcomes))
        self.assertFalse(outcomes[0].dry_run)
        self.assertEqual(str(ConditionalAccessAction.LOCK_USER), outcomes[0].action_type)
        # The recorded expiry is the one that ended up in the state row, so the history says how long the lock
        # lasted even after the row is gone - stored as an aware ISO-8601 string since `info` is a JSON column.
        self.assertEqual({"expires_at": self._state().lock_expires_at.replace(tzinfo=UTC).isoformat()},
                         outcomes[0].info)

    def test_enforced_permanent_lock_records_no_expiry(self):
        self._make_policy(name="perma", counter_type=AuthEventType.MFA_FAIL,
                          stages=(StageDefinition(
                              3, [StageActionDefinition(ConditionalAccessAction.PERMANENT_LOCK_USER)]),))
        self._seed_events(AuthEventType.MFA_FAIL, 3)
        outcomes = evaluate_conditional_access_policies(CAContext(self.user), AuthEventType.MFA_FAIL)

        self.assertEqual(str(ConditionalAccessAction.PERMANENT_LOCK_USER), outcomes[0].action_type)
        self.assertIsNone(outcomes[0].info)

    def test_a_skipped_action_records_nothing(self):
        # A misconfigured duration makes the action a no-op, and the history must not claim a lock that never
        # happened; the server log (a warning from _execute_stage_actions) records the misconfiguration instead.
        self._make_policy(
            name="broken", counter_type=AuthEventType.MFA_FAIL,
            stages=(StageDefinition(3, [StageActionDefinition(ConditionalAccessAction.LOCK_USER, "not-a-duration")]),))
        self._seed_events(AuthEventType.MFA_FAIL, 3)
        self.assertListEqual([], evaluate_conditional_access_policies(CAContext(self.user),
                AuthEventType.MFA_FAIL))
        self.assertFalse(is_user_locked(self.user))

    def test_never_block_ip_records_nothing(self):
        # The never-block allowlist makes BLOCK_IP a no-op, so there is nothing to record either.
        self._make_policy(name="ip_live", counter_type=AuthEventType.PASSWORD_FAIL,
                          target=ConditionalAccessTarget.SOURCE_IP,
                          stages=(StageDefinition(2, [StageActionDefinition(ConditionalAccessAction.BLOCK_IP, 600)]),))
        self._seed_ip_events("127.0.0.1", AuthEventType.PASSWORD_FAIL, n_users=2, per_user=1)
        outcomes = evaluate_conditional_access_policies(CAContext(self.user, "127.0.0.1"),
                AuthEventType.PASSWORD_FAIL)

        self.assertListEqual([], outcomes)
        self.assertIsNone(self._block_state("127.0.0.1"))

    def test_a_restriction_that_is_not_in_force_records_nothing(self):
        # The write reported success, but nothing can be read back from the row it claims to have written - the
        # shape a lock keyed differently from the pre-check's lookup produces. No later request would be refused
        # by it, so the history does not claim one either.
        self._make_policy(name="live", counter_type=AuthEventType.MFA_FAIL,
                          stages=(StageDefinition(3, [StageActionDefinition(ConditionalAccessAction.LOCK_USER, 600)]),))
        self._seed_events(AuthEventType.MFA_FAIL, 3)
        with mock.patch.object(engine, "get_subject_lock", return_value=None):
            outcomes = evaluate_conditional_access_policies(CAContext(self.user), AuthEventType.MFA_FAIL)

        self.assertListEqual([], outcomes)
        # The row itself was written: it is the *read* that found nothing, which is the only fact the history may
        # rest on.
        self.assertIsNotNone(self._state())

    def test_a_short_restriction_is_in_force_at_the_evaluations_own_reference_time(self):
        # Expiry is judged against the instant the evaluation runs with, not against the wall clock at the moment
        # the row is read back. An action that takes longer than the lock lasts - an email delivery, say - would
        # otherwise turn a lock that was written and stands into one that counts as never having been in force.
        self._make_policy(name="short", counter_type=AuthEventType.MFA_FAIL,
                          stages=(StageDefinition(3, [StageActionDefinition(ConditionalAccessAction.LOCK_USER, 60)]),))
        moment = utc_now() - timedelta(hours=1)
        self._seed_events(AuthEventType.MFA_FAIL, 3, timestamp=moment)

        outcomes = evaluate_conditional_access_policies(CAContext(self.user), AuthEventType.MFA_FAIL, now=moment)

        # The outcome surviving is what says the read-back found the lock in force: judged against the wall clock
        # instead, a 60-second lock written an hour ago reads as expired and its outcome would be discarded.
        self.assertEqual([ConditionalAccessAction.LOCK_USER.value],
                         [outcome.action_type for outcome in outcomes])
        state = self._state()
        self.assertIsNotNone(state)
        self.assertEqual(moment + timedelta(seconds=60), state.lock_expires_at)

    def test_a_restriction_that_is_not_in_force_leaves_the_other_targets_alone(self):
        # Only the target nothing stands on is dropped. The IP block written by the same request is in force, so
        # its outcome is kept.
        self._make_policy(name="user_live", counter_type=AuthEventType.PASSWORD_FAIL, priority=1,
                          stages=(StageDefinition(3, [StageActionDefinition(ConditionalAccessAction.LOCK_USER, 600)]),))
        self._make_policy(name="ip_live", counter_type=AuthEventType.PASSWORD_FAIL, priority=2,
                          target=ConditionalAccessTarget.SOURCE_IP,
                          stages=(StageDefinition(2, [StageActionDefinition(ConditionalAccessAction.BLOCK_IP, 600)]),))
        self._seed_events(AuthEventType.PASSWORD_FAIL, 3)
        self._seed_ip_events("203.0.113.7", AuthEventType.PASSWORD_FAIL, n_users=2, per_user=1)
        with mock.patch.object(engine, "get_subject_lock", return_value=None):
            outcomes = evaluate_conditional_access_policies(CAContext(self.user, "203.0.113.7"),
                                                            AuthEventType.PASSWORD_FAIL)

        self.assertListEqual([("ip_live", str(ConditionalAccessAction.BLOCK_IP))],
                             [(outcome.policy_name, outcome.action_type) for outcome in outcomes])
        self.assertIsNotNone(self._block_state("203.0.113.7"))

    def test_a_dry_run_outcome_survives_a_restriction_that_is_not_in_force(self):
        # A dry-run outcome records what a policy *would* have done and never claimed to have written anything,
        # so the read-back has nothing to contradict: only the enforcing policy's claim is dropped.
        self._make_policy(name="dry", counter_type=AuthEventType.MFA_FAIL, dry_run=True, priority=1,
                          stages=(StageDefinition(3, [StageActionDefinition(ConditionalAccessAction.LOCK_USER, 600)]),))
        self._make_policy(name="live", counter_type=AuthEventType.MFA_FAIL, priority=2,
                          stages=(StageDefinition(3, [StageActionDefinition(ConditionalAccessAction.LOCK_USER, 600)]),))
        self._seed_events(AuthEventType.MFA_FAIL, 3)
        with mock.patch.object(engine, "get_subject_lock", return_value=None):
            outcomes = evaluate_conditional_access_policies(CAContext(self.user), AuthEventType.MFA_FAIL)

        self.assertListEqual([("dry", True)],
                             [(outcome.policy_name, outcome.dry_run) for outcome in outcomes])

    def test_declined_downgrade_of_a_permanent_lock_records_nothing(self):
        # A timed lock must not weaken an existing permanent one; since nothing changed, nothing is recorded.
        self._make_policy(name="perma", counter_type=AuthEventType.MFA_FAIL, priority=1,
                          stages=(StageDefinition(
                              2, [StageActionDefinition(ConditionalAccessAction.PERMANENT_LOCK_USER)]),))
        self._seed_events(AuthEventType.MFA_FAIL, 2)
        evaluate_conditional_access_policies(CAContext(self.user), AuthEventType.MFA_FAIL)
        self.assertIsNone(self._state().lock_expires_at)

        self._make_policy(name="timed", counter_type=AuthEventType.MFA_FAIL, priority=2,
                          stages=(StageDefinition(3, [StageActionDefinition(ConditionalAccessAction.LOCK_USER, 600)]),))
        self._seed_events(AuthEventType.MFA_FAIL, 1)
        outcomes = evaluate_conditional_access_policies(CAContext(self.user), AuthEventType.MFA_FAIL)

        self.assertListEqual([], outcomes)
        # The permanent lock is untouched.
        self.assertIsNone(self._state().lock_expires_at)


    # --- per-action fire-once / re-trigger semantics ---------------------------

    def test_retrigger_action_also_fires_at_the_exact_threshold(self):
        # "At or above" includes the threshold itself, so a re-triggering action also fires on the first
        # qualifying request, not only above it.
        _, stages = self._make_policy(name="lock3", counter_type=AuthEventType.MFA_FAIL)
        stages[0].actions[0].retrigger_above_threshold = True
        db.session.commit()
        self._seed_events(AuthEventType.MFA_FAIL, 3)
        evaluate_conditional_access_policies(CAContext(self.user), AuthEventType.MFA_FAIL)
        self.assertTrue(is_user_locked(self.user))

    def test_fire_once_and_retrigger_actions_in_one_stage_are_decided_separately(self):
        # The flag is per action: above the threshold only the re-triggering LOCK_USER still fires, while the
        # fire-once EMAIL_ADMIN stays silent - one stage that keeps a user locked but emails only once.
        _, stages = self._make_policy(
            name="mixed", counter_type=AuthEventType.MFA_FAIL,
            stages=(StageDefinition(3, [StageActionDefinition(ConditionalAccessAction.LOCK_USER, 600,
                                                                 retrigger_above_threshold=True),
                                           StageActionDefinition(ConditionalAccessAction.EMAIL_ADMIN,
                                                                 {"smtp_identifier": "nosuch"},
                                                                 retrigger_above_threshold=False)]),))
        lock_action, email_action = stages[0].actions[0], stages[0].actions[1]
        self.assertTrue(lock_action.retrigger_above_threshold)
        self.assertFalse(email_action.retrigger_above_threshold)

        # At a count above the threshold only the re-triggering action is pending, so the stage still fires - the
        # unreachable SMTP identifier would raise if the email action ran, but each action is guarded separately.
        self._seed_events(AuthEventType.MFA_FAIL, 5)
        evaluate_conditional_access_policies(CAContext(self.user), AuthEventType.MFA_FAIL)
        self.assertTrue(is_user_locked(self.user))

    def test_dry_run_outcome_reports_only_the_pending_actions(self):
        # Mirrors the live behaviour above: above the threshold the fire-once action is not pending, so the
        # outcome lists only the re-triggering one.
        self._make_policy(
            name="dry_mixed", counter_type=AuthEventType.MFA_FAIL, dry_run=True,
            stages=(StageDefinition(3, [StageActionDefinition(ConditionalAccessAction.LOCK_USER, 600,
                                                                 retrigger_above_threshold=True),
                                           StageActionDefinition(ConditionalAccessAction.PERMANENT_LOCK_USER, None,
                                                                 retrigger_above_threshold=False)]),))
        self._seed_events(AuthEventType.MFA_FAIL, 6)  # count 6 > threshold 3
        outcomes = evaluate_conditional_access_policies(CAContext(self.user), AuthEventType.MFA_FAIL)

        self.assertListEqual([str(ConditionalAccessAction.LOCK_USER)], [outcome.action_type for outcome in outcomes])

    def test_retrigger_stage_selection_prefers_the_highest_priority_pending_stage(self):
        # Both stages re-trigger and both thresholds are passed, so the most severe (highest-priority) stage
        # fires; only that one stage's actions run per policy per request.
        _, stages = self._make_policy(
            name="tiers", counter_type=AuthEventType.MFA_FAIL,
            stages=(StageDefinition(5, [StageActionDefinition(ConditionalAccessAction.LOCK_USER, 1800,
                                                                 retrigger_above_threshold=True)]),
                    StageDefinition(3, [StageActionDefinition(ConditionalAccessAction.LOCK_USER, 600,
                                                                 retrigger_above_threshold=True)])))
        severe_stage = stages[0]
        self._seed_events(AuthEventType.MFA_FAIL, 6)  # past both thresholds

        self.assertListEqual([severe_stage.failure_threshold], self._triggered_thresholds())

    def test_retrigger_falls_back_to_the_lower_stage_when_the_severe_one_is_not_pending(self):
        # The severe stage is fire-once at 15 and the count is 6, so it is not pending; the re-triggering stage
        # at 3 is pending and fires instead.
        _, stages = self._make_policy(
            name="tiers", counter_type=AuthEventType.MFA_FAIL,
            stages=(StageDefinition(15, [StageActionDefinition(ConditionalAccessAction.LOCK_USER, 1800)]),
                    StageDefinition(3, [StageActionDefinition(ConditionalAccessAction.LOCK_USER, 600,
                                                                 retrigger_above_threshold=True)])))
        mild_stage = stages[1]
        self._seed_events(AuthEventType.MFA_FAIL, 6)

        self.assertListEqual([mild_stage.failure_threshold], self._triggered_thresholds())

    def test_retrigger_stops_once_a_more_severe_stage_owns_the_count(self):
        # A re-triggering action owns the range up to the next stage's threshold, and stops once the count moves
        # into a more severe stage's range - as long as the count keeps climbing. See
        # test_retrigger_resumes_once_the_count_decays_back_into_its_range for what happens when it does not.
        _, stages = self._make_policy(
            name="tiers", counter_type=AuthEventType.MFA_FAIL,
            stages=(StageDefinition(5, [StageActionDefinition(ConditionalAccessAction.LOCK_USER, 1800,
                                                                 retrigger_above_threshold=False)]),
                    StageDefinition(3, [StageActionDefinition(ConditionalAccessAction.LOCK_USER, 600,
                                                                 retrigger_above_threshold=True)])))
        severe_stage = stages[0]
        mild_stage = stages[1]

        self._seed_events(AuthEventType.MFA_FAIL, 3)  # count 3 -> the mild stage's own threshold
        self.assertListEqual([mild_stage.failure_threshold], self._triggered_thresholds())

        self._seed_events(AuthEventType.MFA_FAIL, 1)  # count 4 -> still inside the mild stage's range
        self.assertListEqual([mild_stage.failure_threshold], self._triggered_thresholds())

        self._seed_events(AuthEventType.MFA_FAIL, 1)  # count 5 -> the severe (fire-once) stage's exact threshold
        self.assertListEqual([severe_stage.failure_threshold], self._triggered_thresholds())

        self._seed_events(AuthEventType.MFA_FAIL, 1)  # count 6 -> past both: the severe stage already fired once,
        # and the count has moved out of the mild stage's range
        self.assertListEqual([], self._triggered_thresholds())

    def test_retrigger_resumes_once_the_count_decays_back_into_its_range(self):
        # Stage ownership is a live read of the current count, not a state the policy remembers: once the events
        # that pushed the count into a more severe stage's range age out of the time window, the count can drop
        # back into a milder stage's range, and that stage's re-triggering action fires again - there is no
        # permanent hand-over.
        now = utc_now()
        _, stages = self._make_policy(
            name="tiers", counter_type=AuthEventType.MFA_FAIL, window=100,
            stages=(StageDefinition(5, [StageActionDefinition(ConditionalAccessAction.LOCK_USER, 50,
                                                                 retrigger_above_threshold=False)]),
                    StageDefinition(3, [StageActionDefinition(ConditionalAccessAction.LOCK_USER, 600,
                                                                 retrigger_above_threshold=True)])))
        severe_stage = stages[0]
        mild_stage = stages[1]

        # count 5 at 'now' -> the severe stage fires (fire-once, at its exact threshold).
        self._seed_events(AuthEventType.MFA_FAIL, 5, timestamp=now)
        outcomes = evaluate_conditional_access_policies(CAContext(self.user), AuthEventType.MFA_FAIL, now=now)
        self.assertListEqual([severe_stage.failure_threshold], [o.threshold for o in outcomes])

        # 250s later: the five events are now outside the 100s window (count decays to 0), and the severe stage's
        # 50s lock has long since expired. Three fresh failures bring the count back to 3 -> the mild stage's own
        # (re-triggering) threshold, and it fires again even though the severe stage already fired once.
        later = now + timedelta(seconds=250)
        self._seed_events(AuthEventType.MFA_FAIL, 3, timestamp=later)
        outcomes = evaluate_conditional_access_policies(CAContext(self.user), AuthEventType.MFA_FAIL, now=later)
        self.assertListEqual([mild_stage.failure_threshold], [o.threshold for o in outcomes])

    def test_permanent_lock_action(self):
        self._make_policy(name="perm", counter_type=AuthEventType.MFA_FAIL,
                          stages=(StageDefinition(
                              3, [StageActionDefinition(ConditionalAccessAction.PERMANENT_LOCK_USER)]),))
        self._seed_events(AuthEventType.MFA_FAIL, 3)
        evaluate_conditional_access_policies(CAContext(self.user), AuthEventType.MFA_FAIL)
        state = self._state()
        self.assertIsNone(state.lock_expires_at)
        self.assertTrue(is_user_locked(self.user))

    def test_permanent_lock_not_downgraded_to_timed(self):
        # Pre-existing permanent lock (set by a higher-severity stage).
        self._lock_user(None)
        # A timed LOCK_USER policy now tries to lock the same user.
        self._make_policy(name="timed", counter_type=AuthEventType.MFA_FAIL)
        self._seed_events(AuthEventType.MFA_FAIL, 3)
        evaluate_conditional_access_policies(CAContext(self.user), AuthEventType.MFA_FAIL)
        # The permanent lock must remain permanent (lock_expires_at stays None).
        self.assertIsNone(self._state().lock_expires_at)
        self.assertTrue(is_user_locked(self.user))

    def test_a_shorter_lock_does_not_replace_a_longer_one(self):
        # The guard itself, against a lock already on the row: reachable when two requests race past the
        # pre-check, or through an endpoint that has no gate. See test_two_policies_leave_the_longest_lock for
        # the path this rule exists for.
        self._lock_user(utc_now() + timedelta(seconds=3600), error_message="MSG-LONG")
        self._make_policy(name="short", counter_type=AuthEventType.MFA_FAIL,
                          stages=(StageDefinition(3, [StageActionDefinition(ConditionalAccessAction.LOCK_USER,
                                                                               {"duration_seconds": 600})],
                                                  error_message="MSG-SHORT"),))
        self._seed_events(AuthEventType.MFA_FAIL, 3)
        evaluate_conditional_access_policies(CAContext(self.user), AuthEventType.MFA_FAIL)
        # The error message is declined with the expiry: it would otherwise describe a lock that is not in force.
        self.assertAlmostEqual(3600, (self._state().lock_expires_at - utc_now()).total_seconds(), delta=5)
        self.assertEqual("MSG-LONG", self._state().error_message)

    def test_a_longer_lock_replaces_a_shorter_one(self):
        # The other direction is an escalation and must go through, error message and all.
        self._lock_user_for(error_message="MSG-SHORT")
        self._make_policy(name="long", counter_type=AuthEventType.MFA_FAIL,
                          stages=(StageDefinition(3, [StageActionDefinition(ConditionalAccessAction.LOCK_USER,
                                                                               {"duration_seconds": 3600})],
                                                  error_message="MSG-LONG"),))
        self._seed_events(AuthEventType.MFA_FAIL, 3)
        evaluate_conditional_access_policies(CAContext(self.user), AuthEventType.MFA_FAIL)
        self.assertAlmostEqual(3600, (self._state().lock_expires_at - utc_now()).total_seconds(), delta=5)
        self.assertEqual("MSG-LONG", self._state().error_message)

    def test_two_policies_leave_the_longest_lock(self):
        # The path the rule exists for: a locked user is refused before post-eval, so the way two locks land on
        # one row is two policies tripping on the same request. The shorter one runs last (lower priority), and
        # the row must still hold the hour.
        self._make_policy(name="hour", counter_type=AuthEventType.MFA_FAIL, priority=1,
                          stages=(StageDefinition(3, [StageActionDefinition(ConditionalAccessAction.LOCK_USER,
                                                                               {"duration_seconds": 3600})]),))
        self._make_policy(name="tenmin", counter_type=AuthEventType.MFA_FAIL, priority=2,
                          stages=(StageDefinition(3, [StageActionDefinition(ConditionalAccessAction.LOCK_USER,
                                                                               {"duration_seconds": 600})]),))
        self._seed_events(AuthEventType.MFA_FAIL, 3)
        evaluate_conditional_access_policies(CAContext(self.user), AuthEventType.MFA_FAIL)
        self.assertAlmostEqual(3600, (self._state().lock_expires_at - utc_now()).total_seconds(), delta=5)

    def test_a_second_policy_may_still_lengthen_the_lock(self):
        # The same two policies the other way round, so the hour is the last write: the guard must decline only
        # what would weaken the lock, never an escalation arriving from another policy.
        self._make_policy(name="tenmin", counter_type=AuthEventType.MFA_FAIL, priority=1,
                          stages=(StageDefinition(3, [StageActionDefinition(ConditionalAccessAction.LOCK_USER,
                                                                               {"duration_seconds": 600})]),))
        self._make_policy(name="hour", counter_type=AuthEventType.MFA_FAIL, priority=2,
                          stages=(StageDefinition(3, [StageActionDefinition(ConditionalAccessAction.LOCK_USER,
                                                                               {"duration_seconds": 3600})]),))
        self._seed_events(AuthEventType.MFA_FAIL, 3)
        evaluate_conditional_access_policies(CAContext(self.user), AuthEventType.MFA_FAIL)
        self.assertAlmostEqual(3600, (self._state().lock_expires_at - utc_now()).total_seconds(), delta=5)

    def test_invalid_duration_action_skipped(self):
        self._make_policy(name="baddur", counter_type=AuthEventType.MFA_FAIL,
                          stages=(StageDefinition(3, [StageActionDefinition(ConditionalAccessAction.LOCK_USER)]),))
        self._seed_events(AuthEventType.MFA_FAIL, 3)
        evaluate_conditional_access_policies(CAContext(self.user), AuthEventType.MFA_FAIL)
        self.assertIsNone(self._state())

    def test_unknown_action_type_skipped(self):
        # An unknown action type must be skipped by the engine, not raise; built via _make_policy, which constructs
        # the ORM directly without CRUD validation, so the invalid action reaches the engine.
        self._make_policy(name="weird", counter_type=AuthEventType.MFA_FAIL,
                          stages=(StageDefinition(3, [StageActionDefinition("TELEPORT_USER")]),))
        self._seed_events(AuthEventType.MFA_FAIL, 3)
        # Unknown action types are logged and skipped, not raised.
        evaluate_conditional_access_policies(CAContext(self.user), AuthEventType.MFA_FAIL)
        self.assertIsNone(self._state())

    # --- never-block allowlist ------------------------------------------------

    def test_loopback_is_never_block_by_default(self):
        self.assertTrue(is_ip_never_block("127.0.0.1"))
        self.assertTrue(is_ip_never_block("127.5.6.7"))
        self.assertTrue(is_ip_never_block("::1"))

    def test_normal_ip_is_not_never_block(self):
        self.assertFalse(is_ip_never_block("203.0.113.7"))

    def test_an_ipv4_mapped_address_is_checked_as_its_ipv4_address_too(self):
        # A dual-stack listener puts an IPv4 client in REMOTE_ADDR as ::ffff:127.0.0.1, and a network of one
        # family never contains an address of the other - so comparing only the mapped form would leave the
        # whole allowlist off for those deployments, the one direction this guard must not fail in.
        self.assertTrue(is_ip_never_block("::ffff:127.0.0.1"))
        self.assertFalse(is_ip_never_block("::ffff:203.0.113.7"))
        with never_block_config("198.51.100.0/24"):
            self.assertTrue(is_ip_never_block("::ffff:198.51.100.5"))
            self.assertTrue(is_ip_never_block("198.51.100.5"))

    def test_a_tunnel_encoded_address_is_not_unwrapped(self):
        # 2002:7f00:1:: is the 6to4 encoding of 127.0.0.1, which ipaddress can decode as readily as the
        # mapped form. It is deliberately not honored: a mapped address is how the OS renders a real IPv4
        # peer, while a tunnel address is chosen by the client - who would otherwise be able to encode an
        # allowlisted address and make themselves unblockable.
        self.assertFalse(is_ip_never_block("2002:7f00:1::1"))
        with never_block_config("198.51.100.0/24"):
            self.assertFalse(is_ip_never_block("2002:c633:6405::1"))

    def test_empty_or_unparseable_ip_is_never_block(self):
        # Fail safe: never block an address the engine cannot positively identify.
        self.assertTrue(is_ip_never_block(None))
        self.assertTrue(is_ip_never_block(""))
        self.assertTrue(is_ip_never_block("not-an-ip"))

    def test_configured_cidr_is_never_block(self):
        with never_block_config("203.0.113.0/24, 198.51.100.5"):
            self.assertTrue(is_ip_never_block("203.0.113.7"))
            self.assertTrue(is_ip_never_block("198.51.100.5"))
            self.assertFalse(is_ip_never_block("198.51.100.6"))
            # The built-in loopback default still applies alongside the config.
            self.assertTrue(is_ip_never_block("127.0.0.1"))

    def test_configured_list_is_never_block(self):
        # pi.cfg may hold a Python list instead of a separator-joined string.
        with never_block_config(["203.0.113.0/24", "198.51.100.5"]):
            self.assertTrue(is_ip_never_block("203.0.113.7"))
            self.assertTrue(is_ip_never_block("198.51.100.5"))
            self.assertFalse(is_ip_never_block("198.51.100.6"))

    def test_malformed_config_value_falls_back_to_the_defaults(self):
        # A pi.cfg typo must not break every authentication; the loopback defaults stay.
        for value in (True, 42, ipaddress.ip_network("10.0.0.0/8")):
            with self.subTest(value=value), never_block_config(value):
                self.assertFalse(is_ip_never_block("10.0.0.1"))
                self.assertTrue(is_ip_never_block("127.0.0.1"))

    def test_invalid_config_entry_ignored(self):
        with never_block_config("garbage, 203.0.113.0/24"):
            self.assertTrue(is_ip_never_block("203.0.113.7"))
            self.assertFalse(is_ip_never_block("198.51.100.5"))

    def test_block_ip_action_skips_never_block_ip(self):
        # A BLOCK_IP action must never write a block for a never-block IP (loopback).
        self._make_policy(name="blockloop", counter_type=AuthEventType.PASSWORD_FAIL,
                          target=ConditionalAccessTarget.SOURCE_IP,
                          stages=(StageDefinition(3, [StageActionDefinition(ConditionalAccessAction.BLOCK_IP, 900)]),))
        self._seed_ip_events("127.0.0.1", AuthEventType.PASSWORD_FAIL, n_users=3)
        evaluate_conditional_access_policies(CAContext(self.user, "127.0.0.1"), AuthEventType.PASSWORD_FAIL)
        self.assertEqual(0, db.session.query(BlockList).count())
        self.assertFalse(is_ip_blocked("127.0.0.1"))

    def test_allowlisted_ip_block_row_is_not_enforced(self):
        # Even with an existing block row, an allowlisted IP reads as not blocked, so adding an IP to the
        # allowlist immediately lifts a stale or mistaken block.
        self._block_ip("203.0.113.7", utc_now() + timedelta(seconds=900))
        self.assertTrue(is_ip_blocked("203.0.113.7"))
        with never_block_config("203.0.113.0/24"):
            self.assertFalse(is_ip_blocked("203.0.113.7"))
            self.assertIsNone(get_ip_block("203.0.113.7"))
            # A pure read leaves the row alone for the admin blocklist view.
            self.assertEqual(1, db.session.query(BlockList).count())

    def test_allowlisted_ip_block_row_is_removed_by_the_auth_pre_check(self):
        # The auth pre-check passes clear_expired, so the first authentication after the
        # IP was allowlisted drops the now-unenforceable row.
        self._block_ip("203.0.113.7", None)
        with never_block_config("203.0.113.0/24"):
            self.assertFalse(is_ip_blocked("203.0.113.7", clear_expired=True))
        self.assertEqual(0, db.session.query(BlockList).count())
        # And it stays gone once the allowlist entry is removed again.
        self.assertFalse(is_ip_blocked("203.0.113.7"))

    # --- BLOCK_IP action ------------------------------------------------------

    def test_block_ip_action_blocks_source_ip(self):
        ip = "203.0.113.7"
        _, stages = self._make_policy(
            name="blockip", counter_type=AuthEventType.PASSWORD_FAIL,
            target=ConditionalAccessTarget.SOURCE_IP,
            stages=(StageDefinition(3, [StageActionDefinition(ConditionalAccessAction.BLOCK_IP, 900)]),))
        self._seed_ip_events(ip, AuthEventType.PASSWORD_FAIL, n_users=3)
        evaluate_conditional_access_policies(CAContext(self.user, ip), AuthEventType.PASSWORD_FAIL)
        block = self._block_state(ip)
        self.assertIsNotNone(block)
        self.assertIsNotNone(block.block_expires_at)
        self.assertGreater(block.block_expires_at, utc_now())
        self.assertTrue(is_ip_blocked(ip))
        # A BLOCK_IP-only stage writes no user lock.
        self.assertIsNone(self._state())

    def test_block_ip_action_without_source_ip_skipped(self):
        # No source IP on the request -> the source-IP policy cannot act; skipped, not raised.
        self._make_policy(name="blocknoip", counter_type=AuthEventType.PASSWORD_FAIL,
                          target=ConditionalAccessTarget.SOURCE_IP,
                          stages=(StageDefinition(3, [StageActionDefinition(ConditionalAccessAction.BLOCK_IP, 900)]),))
        self._seed_ip_events("203.0.113.7", AuthEventType.PASSWORD_FAIL, n_users=3)
        evaluate_conditional_access_policies(CAContext(self.user, None), AuthEventType.PASSWORD_FAIL)
        self.assertEqual(0, db.session.query(BlockList).count())

    def test_block_ip_action_invalid_duration_skipped(self):
        ip = "203.0.113.7"
        self._make_policy(name="blockbaddur", counter_type=AuthEventType.PASSWORD_FAIL,
                          target=ConditionalAccessTarget.SOURCE_IP,
                          stages=(StageDefinition(3, [StageActionDefinition(ConditionalAccessAction.BLOCK_IP)]),))
        self._seed_ip_events(ip, AuthEventType.PASSWORD_FAIL, n_users=3)
        evaluate_conditional_access_policies(CAContext(self.user, ip), AuthEventType.PASSWORD_FAIL)
        self.assertIsNone(self._block_state(ip))

    def test_block_ip_does_not_downgrade_permanent_block(self):
        ip = "203.0.113.7"
        # Pre-existing permanent block (block_expires_at is None).
        self._block_ip(ip, None)
        self._make_policy(name="blocktimed", counter_type=AuthEventType.PASSWORD_FAIL,
                          target=ConditionalAccessTarget.SOURCE_IP,
                          stages=(StageDefinition(3, [StageActionDefinition(ConditionalAccessAction.BLOCK_IP, 900)]),))
        self._seed_ip_events(ip, AuthEventType.PASSWORD_FAIL, n_users=3)
        evaluate_conditional_access_policies(CAContext(self.user, ip), AuthEventType.PASSWORD_FAIL)
        # The permanent block must remain permanent (block_expires_at stays None).
        self.assertIsNone(self._block_state(ip).block_expires_at)
        self.assertTrue(is_ip_blocked(ip))

    def test_a_shorter_block_does_not_replace_a_longer_one(self):
        # The guard itself, against a block already on the row - the IP mirror of
        # test_a_shorter_lock_does_not_replace_a_longer_one.
        ip = "203.0.113.7"
        self._block_ip(ip, utc_now() + timedelta(seconds=3600))
        self._make_policy(name="shortblock", counter_type=AuthEventType.PASSWORD_FAIL,
                          target=ConditionalAccessTarget.SOURCE_IP,
                          stages=(StageDefinition(3, [StageActionDefinition(ConditionalAccessAction.BLOCK_IP, 600)]),))
        self._seed_ip_events(ip, AuthEventType.PASSWORD_FAIL, n_users=3)
        evaluate_conditional_access_policies(CAContext(self.user, ip), AuthEventType.PASSWORD_FAIL)
        remaining = (self._block_state(ip).block_expires_at - utc_now()).total_seconds()
        self.assertAlmostEqual(3600, remaining, delta=5)

    def test_two_policies_leave_the_longest_block(self):
        # The IP mirror of test_two_policies_leave_the_longest_lock: a blocked address is refused before
        # post-eval, so two blocks meet on one row when two policies trip on the same request.
        ip = "203.0.113.7"
        self._make_policy(name="hourblock", counter_type=AuthEventType.PASSWORD_FAIL, priority=1,
                          target=ConditionalAccessTarget.SOURCE_IP,
                          stages=(StageDefinition(3, [StageActionDefinition(ConditionalAccessAction.BLOCK_IP, 3600)]),))
        self._make_policy(name="tenminblock", counter_type=AuthEventType.PASSWORD_FAIL, priority=2,
                          target=ConditionalAccessTarget.SOURCE_IP,
                          stages=(StageDefinition(3, [StageActionDefinition(ConditionalAccessAction.BLOCK_IP, 600)]),))
        self._seed_ip_events(ip, AuthEventType.PASSWORD_FAIL, n_users=3)
        evaluate_conditional_access_policies(CAContext(self.user, ip), AuthEventType.PASSWORD_FAIL)
        remaining = (self._block_state(ip).block_expires_at - utc_now()).total_seconds()
        self.assertAlmostEqual(3600, remaining, delta=5)

    def test_a_second_policy_may_still_lengthen_the_block(self):
        # The IP mirror: the hour is the last write here, and must go through.
        ip = "203.0.113.7"
        self._make_policy(name="tenminblock", counter_type=AuthEventType.PASSWORD_FAIL, priority=1,
                          target=ConditionalAccessTarget.SOURCE_IP,
                          stages=(StageDefinition(3, [StageActionDefinition(ConditionalAccessAction.BLOCK_IP, 600)]),))
        self._make_policy(name="hourblock", counter_type=AuthEventType.PASSWORD_FAIL, priority=2,
                          target=ConditionalAccessTarget.SOURCE_IP,
                          stages=(StageDefinition(3, [StageActionDefinition(ConditionalAccessAction.BLOCK_IP, 3600)]),))
        self._seed_ip_events(ip, AuthEventType.PASSWORD_FAIL, n_users=3)
        evaluate_conditional_access_policies(CAContext(self.user, ip), AuthEventType.PASSWORD_FAIL)
        remaining = (self._block_state(ip).block_expires_at - utc_now()).total_seconds()
        self.assertAlmostEqual(3600, remaining, delta=5)

    def test_permanent_block_ip_action(self):
        ip = "203.0.113.7"
        # Mirror of PERMANENT_LOCK_USER: a permanent IP block (block_expires_at None).
        self._make_policy(name="permblock", counter_type=AuthEventType.PASSWORD_FAIL,
                          target=ConditionalAccessTarget.SOURCE_IP,
                          stages=(StageDefinition(
                              3, [StageActionDefinition(ConditionalAccessAction.PERMANENT_BLOCK_IP)]),))
        self._seed_ip_events(ip, AuthEventType.PASSWORD_FAIL, n_users=3)
        evaluate_conditional_access_policies(CAContext(self.user, ip), AuthEventType.PASSWORD_FAIL)
        block = self._block_state(ip)
        self.assertIsNotNone(block)
        self.assertIsNone(block.block_expires_at)
        self.assertTrue(is_ip_blocked(ip))

    def test_permanent_block_ip_ignores_action_value(self):
        ip = "203.0.113.7"
        # action_value is irrelevant for the permanent variant: even a "valid" duration does not make it timed.
        self._make_policy(name="permblockdur", counter_type=AuthEventType.PASSWORD_FAIL,
                          target=ConditionalAccessTarget.SOURCE_IP,
                          stages=(
                              StageDefinition(
                                  3, [StageActionDefinition(ConditionalAccessAction.PERMANENT_BLOCK_IP, 900)]),))
        self._seed_ip_events(ip, AuthEventType.PASSWORD_FAIL, n_users=3)
        evaluate_conditional_access_policies(CAContext(self.user, ip), AuthEventType.PASSWORD_FAIL)
        self.assertIsNone(self._block_state(ip).block_expires_at)

    def test_permanent_block_ip_without_source_ip_skipped(self):
        # Like BLOCK_IP, a request with no source IP is logged and skipped, not raised.
        self._make_policy(name="permblocknoip", counter_type=AuthEventType.PASSWORD_FAIL,
                          target=ConditionalAccessTarget.SOURCE_IP,
                          stages=(StageDefinition(
                              3, [StageActionDefinition(ConditionalAccessAction.PERMANENT_BLOCK_IP)]),))
        self._seed_ip_events("203.0.113.7", AuthEventType.PASSWORD_FAIL, n_users=3)
        evaluate_conditional_access_policies(CAContext(self.user, None), AuthEventType.PASSWORD_FAIL)
        self.assertEqual(0, db.session.query(BlockList).count())

    def test_expired_block_is_reapplied_when_the_threshold_is_still_met(self):
        # The IP counterpart of test_expired_lock_is_reapplied_when_the_threshold_is_still_met.
        ip = "203.0.113.7"
        self._make_policy(name="blockip", counter_type=AuthEventType.PASSWORD_FAIL,
                          target=ConditionalAccessTarget.SOURCE_IP,
                          stages=(StageDefinition(3, [StageActionDefinition(ConditionalAccessAction.BLOCK_IP, 900)]),))
        self._seed_ip_events(ip, AuthEventType.PASSWORD_FAIL, n_users=3)
        evaluate_conditional_access_policies(CAContext(self.user, ip), AuthEventType.PASSWORD_FAIL)
        # The block runs out while the failures are still in the window.
        block = self._block_state(ip)
        block.block_expires_at = utc_now() - timedelta(seconds=10)
        db.session.commit()
        self.assertFalse(is_ip_blocked(ip))
        # The threshold is still met (3 distinct users), so the stage blocks again.
        evaluate_conditional_access_policies(CAContext(self.user, ip), AuthEventType.PASSWORD_FAIL)
        self.assertTrue(is_ip_blocked(ip))

    def test_source_ip_policy_fires_for_unresolved_user(self):
        # A source-IP policy still acts when the current request's user is unresolved (unknown username) - the
        # spraying/enumeration case.
        # A user-target policy in the same run stays a no-op for that unknown user.
        ip = "203.0.113.60"
        self._make_policy(name="spray", counter_type=AuthEventType.PASSWORD_FAIL, window=300,
                          target=ConditionalAccessTarget.SOURCE_IP, priority=1,
                          stages=(StageDefinition(3, [StageActionDefinition(ConditionalAccessAction.BLOCK_IP,
                                                                               {"duration_seconds": 3600})]),))
        self._make_policy(name="userlock", counter_type=AuthEventType.PASSWORD_FAIL, priority=2,
                          stages=(StageDefinition(3, [StageActionDefinition(ConditionalAccessAction.LOCK_USER, 60)]),))
        self._seed_ip_events(ip, AuthEventType.PASSWORD_FAIL, n_users=3)
        evaluate_conditional_access_policies(CAContext(User(), ip), AuthEventType.PASSWORD_FAIL)
        self.assertTrue(is_ip_blocked(ip), "source-IP policy did not fire for an unresolved user")
        self.assertEqual(0, db.session.query(UserLockState).count(),
                         "user policy wrote lock state for an unresolved user")

    # --- multiple policies on one request -------------------------------------

    def test_multiple_policies_fire_together(self):
        # Several enabled policies of different targets can all trip on one request: a per-user timed lock plus
        # a timed and a permanent IP block.
        # All apply together, and the permanent block wins over the timed one regardless of evaluation order.
        ip = "203.0.113.50"
        self._make_policy(name="lock", counter_type=AuthEventType.PIN_FAIL, priority=1,
                          stages=(StageDefinition(5, [StageActionDefinition(ConditionalAccessAction.LOCK_USER, 60)]),))
        self._make_policy(name="blocktimed", counter_type=AuthEventType.PIN_FAIL, priority=10,
                          target=ConditionalAccessTarget.SOURCE_IP,
                          stages=(StageDefinition(7, [StageActionDefinition(ConditionalAccessAction.BLOCK_IP, 60)]),))
        self._make_policy(name="blockperm", counter_type=AuthEventType.PIN_FAIL, priority=4,
                          target=ConditionalAccessTarget.SOURCE_IP,
                          stages=(StageDefinition(
                              7, [StageActionDefinition(ConditionalAccessAction.PERMANENT_BLOCK_IP)]),))
        # 5 failures for the current user trip the per-user lock; 7 distinct users from the IP trip both
        # IP-block policies.
        self._seed_events(AuthEventType.PIN_FAIL, 5)
        self._seed_ip_events(ip, AuthEventType.PIN_FAIL, n_users=7)
        evaluate_conditional_access_policies(CAContext(self.user, ip), AuthEventType.PIN_FAIL)
        # user locked with a timeout
        state = self._state()
        self.assertIsNotNone(state)
        self.assertIsNotNone(state.lock_expires_at)
        # IP blocked permanently: the timed block did not downgrade the permanent one
        block = self._block_state(ip)
        self.assertIsNotNone(block)
        self.assertIsNone(block.block_expires_at)
        self.assertTrue(is_ip_blocked(ip))

    # --- evaluate_access_decision (DENY) --------------------------------------

    def test_access_decision_no_policies_is_continue(self):
        self.assertEqual(AccessDecision.CONTINUE, evaluate_access_decision(CAContext(self.user)).decision)

    def test_access_decision_deny_when_threshold_met(self):
        self._make_policy(name="deny", counter_type=AuthEventType.PASSWORD_FAIL,
                          stages=(StageDefinition(3, [StageActionDefinition(ConditionalAccessAction.DENY)]),))
        self._seed_events(AuthEventType.PASSWORD_FAIL, 3)
        self.assertEqual(AccessDecision.DENY, evaluate_access_decision(CAContext(self.user)).decision)
        # DENY is stateless: it persists no lock state.
        self.assertIsNone(self._state())

    def _restriction_stage(self, threshold, mode="allow", token_types=("passkey",)):
        value = {"mode": mode, "token_types": list(token_types)}
        return StageDefinition(threshold, [StageActionDefinition(ConditionalAccessAction.RESTRICT_TOKEN_TYPES, value)])

    def test_access_decision_restricts_token_types_from_the_stage_threshold(self):
        self._make_policy(name="step_up", counter_type=AuthEventType.PASSWORD_FAIL,
                          stages=(self._restriction_stage(2),))
        self._seed_events(AuthEventType.PASSWORD_FAIL, 1)
        self.assertEqual((), evaluate_access_decision(CAContext(self.user)).token_filters)
        self._seed_events(AuthEventType.PASSWORD_FAIL, 1)
        decision = evaluate_access_decision(CAContext(self.user))
        self.assertEqual(AccessDecision.CONTINUE, decision.decision)
        rule, = decision.token_filters
        self.assertTrue(rule.permits("passkey"))
        self.assertFalse(rule.permits("hotp"))
        outcome, = decision.outcomes
        self.assertEqual((ConditionalAccessAction.RESTRICT_TOKEN_TYPES, False, 2),
                         (outcome.action_type, outcome.dry_run, outcome.event_count))
        # The restriction writes no state, and the post-response engine neither runs nor records it.
        self.assertIsNone(self._state())
        self.assertEqual([], evaluate_conditional_access_policies(CAContext(self.user), AuthEventType.PASSWORD_FAIL))

    def test_access_decision_intersects_restrictions_of_all_policies(self):
        self._make_policy(name="allow", counter_type=AuthEventType.PASSWORD_FAIL, priority=1,
                          stages=(self._restriction_stage(0, token_types=("passkey", "hotp")),))
        self._make_policy(name="exclude", counter_type=AuthEventType.PASSWORD_FAIL, priority=2,
                          stages=(self._restriction_stage(0, mode="exclude", token_types=("hotp",)),))
        decision = evaluate_access_decision(CAContext(self.user))
        self.assertEqual(2, len(decision.outcomes))
        permitted = {token_type for token_type in ("passkey", "hotp", "totp")
                     if all(rule.permits(token_type) for rule in decision.token_filters)}
        self.assertEqual({"passkey"}, permitted)

    def test_dry_run_restriction_records_its_outcome_without_restricting(self):
        self._make_policy(name="dry", counter_type=AuthEventType.PASSWORD_FAIL, dry_run=True,
                          stages=(self._restriction_stage(0),))
        decision = evaluate_access_decision(CAContext(self.user))
        self.assertEqual((), decision.token_filters)
        outcome, = decision.outcomes
        self.assertTrue(outcome.dry_run)

    def test_deny_overrides_restrictions_collected_before_it(self):
        self._make_policy(name="restrict", counter_type=AuthEventType.PASSWORD_FAIL, priority=1,
                          stages=(self._restriction_stage(0),))
        self._make_policy(name="deny", counter_type=AuthEventType.PASSWORD_FAIL, priority=2,
                          stages=(StageDefinition(0, [StageActionDefinition(ConditionalAccessAction.DENY)]),))
        decision = evaluate_access_decision(CAContext(self.user))
        self.assertEqual(AccessDecision.DENY, decision.decision)
        self.assertEqual((), decision.token_filters)

    def test_standing_policy_decides_without_counting(self):
        self._make_policy(name="always", counter_type=AuthEventType.PASSWORD_FAIL,
                          stages=(self._restriction_stage(0),))
        with mock.patch.object(engine, "_policy_count", side_effect=AssertionError("unexpected count")), \
                mock.patch.object(engine, "_policy_count_ip", side_effect=AssertionError("unexpected count")):
            rule, = evaluate_access_decision(CAContext(self.user)).token_filters
            self.assertTrue(rule.permits("passkey"))
            self.assertEqual([], evaluate_conditional_access_policies(CAContext(self.user),
                                                                      AuthEventType.PASSWORD_FAIL))

    def test_restriction_with_an_invalid_stored_value_is_skipped(self):
        self._make_policy(name="broken", counter_type=AuthEventType.PASSWORD_FAIL,
                          stages=(StageDefinition(0, [StageActionDefinition(
                              ConditionalAccessAction.RESTRICT_TOKEN_TYPES, None)]),))
        decision = evaluate_access_decision(CAContext(self.user))
        self.assertEqual(((), []), (decision.token_filters, decision.outcomes))

    def test_token_restrictions_for_a_token_owner_skip_other_policies(self):
        self._make_policy(name="deny", counter_type=AuthEventType.PASSWORD_FAIL, priority=1,
                          stages=(StageDefinition(0, [StageActionDefinition(ConditionalAccessAction.DENY)]),))
        built = mock.Mock(return_value=CAContext(self.user))
        self.assertEqual((), evaluate_token_restrictions(built))
        built.assert_not_called()
        self._make_policy(name="restrict", counter_type=AuthEventType.PASSWORD_FAIL, priority=2,
                          stages=(self._restriction_stage(0, mode="exclude", token_types=("hotp",)),))
        rule, = evaluate_token_restrictions(built)
        self.assertFalse(rule.permits("hotp"))

    def test_access_decision_below_threshold_is_continue(self):
        self._make_policy(name="deny", counter_type=AuthEventType.PASSWORD_FAIL,
                          stages=(StageDefinition(3, [StageActionDefinition(ConditionalAccessAction.DENY)]),))
        self._seed_events(AuthEventType.PASSWORD_FAIL, 2)
        self.assertEqual(AccessDecision.CONTINUE, evaluate_access_decision(CAContext(self.user)).decision)

    def test_access_decision_deny_default_refires_above_threshold(self):
        # DENY defaults to re-trigger, so the decision stands while the count is at or above the threshold, not
        # only at the exact count.
        self._make_policy(name="deny", counter_type=AuthEventType.PASSWORD_FAIL,
                          stages=(StageDefinition(3, [StageActionDefinition(ConditionalAccessAction.DENY)]),))
        self._seed_events(AuthEventType.PASSWORD_FAIL, 5)
        self.assertEqual(AccessDecision.DENY, evaluate_access_decision(CAContext(self.user)).decision)

    def test_access_decision_fire_once_deny_only_at_exact_threshold(self):
        # A decision action switched to fire-once decides only at the exact count: once the count climbs past
        # the threshold it no longer denies.
        self._make_policy(name="deny", counter_type=AuthEventType.PASSWORD_FAIL,
                          stages=(StageDefinition(3, [StageActionDefinition(
                              ConditionalAccessAction.DENY, retrigger_above_threshold=False)]),))
        self._seed_events(AuthEventType.PASSWORD_FAIL, 3)
        self.assertEqual(AccessDecision.DENY, evaluate_access_decision(CAContext(self.user)).decision)
        self._seed_events(AuthEventType.PASSWORD_FAIL, 1)  # count 4 > 3
        self.assertEqual(AccessDecision.CONTINUE, evaluate_access_decision(CAContext(self.user)).decision)

    def test_access_decision_retriggering_deny_stops_at_the_next_threshold(self):
        # The range rule applies to the standing DENY verdict too: it holds while the count stays below the next
        # stage's threshold, and the more severe stage supplies the decision from there on. That stage only emails,
        # so once the count reaches 10 nothing denies any more.
        self._make_policy(
            name="deny", counter_type=AuthEventType.PASSWORD_FAIL,
            stages=(StageDefinition(10, [StageActionDefinition(ConditionalAccessAction.EMAIL_ADMIN,
                                                                  {"smtp_identifier": "nosuch"})]),
                    StageDefinition(3, [StageActionDefinition(ConditionalAccessAction.DENY,
                                                                 retrigger_above_threshold=True)])))
        self._seed_events(AuthEventType.PASSWORD_FAIL, 9)
        self.assertEqual(AccessDecision.DENY, evaluate_access_decision(CAContext(self.user)).decision)
        self._seed_events(AuthEventType.PASSWORD_FAIL, 1)  # count 10 -> the milder stage no longer decides
        self.assertEqual(AccessDecision.CONTINUE, evaluate_access_decision(CAContext(self.user)).decision)

    def test_access_decision_retriggering_deny_resumes_once_the_count_decays_back_into_its_range(self):
        # The hand-over above is not one-way: once the events that pushed the count past the milder stage's range
        # age out of the window, a re-triggering DENY at that stage resumes deciding - the same live-count reading
        # that applies to LOCK_USER (see test_retrigger_resumes_once_the_count_decays_back_into_its_range) applies
        # to the pre-auth decision too. The milder stage here only emails, so nothing here refuses the request and
        # stops it from being counted (see the DENY-specific de-escalation note in doc/conditional_access/policies).
        now = utc_now()
        self._make_policy(
            name="deny", counter_type=AuthEventType.PASSWORD_FAIL, window=100,
            stages=(StageDefinition(10, [StageActionDefinition(ConditionalAccessAction.EMAIL_ADMIN,
                                                                  {"smtp_identifier": "nosuch"})]),
                    StageDefinition(3, [StageActionDefinition(ConditionalAccessAction.DENY,
                                                                 retrigger_above_threshold=True)])))
        self._seed_events(AuthEventType.PASSWORD_FAIL, 10, timestamp=now)
        self.assertEqual(AccessDecision.CONTINUE, evaluate_access_decision(CAContext(self.user), now=now).decision)

        # 250s later: the ten events are now outside the 100s window (count decays to 0). Three fresh failures bring
        # the count back to 3 - the milder stage's own (re-triggering) threshold - and DENY fires again even though
        # the more severe stage already owned the count once.
        later = now + timedelta(seconds=250)
        self._seed_events(AuthEventType.PASSWORD_FAIL, 3, timestamp=later)
        self.assertEqual(AccessDecision.DENY, evaluate_access_decision(CAContext(self.user), now=later).decision)

    def test_access_decision_denies_on_combined_count(self):
        # The pre-auth decision also counts all tracked types together: 2 + 2 = 4 crosses the threshold of 3,
        # so the request is denied.
        self._make_policy(name="deny",
                          counter_type=[AuthEventType.PASSWORD_FAIL, AuthEventType.MFA_FAIL],
                          stages=(StageDefinition(3, [StageActionDefinition(ConditionalAccessAction.DENY)]),))
        self._seed_events(AuthEventType.PASSWORD_FAIL, 2)
        self._seed_events(AuthEventType.MFA_FAIL, 2)
        self.assertEqual(AccessDecision.DENY, evaluate_access_decision(CAContext(self.user)).decision)

    def test_access_decision_resets_on_success(self):
        # The DENY decision counts like every other count of the policy: with reset_on_success a completed login
        # clears the failures before it, so the deny lifts on a successful login and not only as the failures age out.
        now = utc_now()
        self._make_policy(name="deny", counter_type=AuthEventType.PASSWORD_FAIL, reset_on_success=True,
                          stages=(StageDefinition(3, [StageActionDefinition(ConditionalAccessAction.DENY)]),))
        self._seed_events(AuthEventType.PASSWORD_FAIL, 3, timestamp=now - timedelta(seconds=300))
        self.assertEqual(AccessDecision.DENY, evaluate_access_decision(CAContext(self.user), now=now).decision)
        # The login clears the three failures counted so far, so nothing is left to deny on.
        self._seed_events(AuthEventType.LOGIN_SUCCESS, 1, timestamp=now - timedelta(seconds=200))
        self.assertEqual(AccessDecision.CONTINUE, evaluate_access_decision(CAContext(self.user), now=now).decision)
        # Failures after the login count again and re-trigger the deny.
        self._seed_events(AuthEventType.PASSWORD_FAIL, 3, timestamp=now - timedelta(seconds=100))
        self.assertEqual(AccessDecision.DENY, evaluate_access_decision(CAContext(self.user), now=now).decision)

    def test_access_decision_without_reset_on_success_counts_the_raw_window(self):
        # Without reset_on_success the DENY counts every failure in the raw window, so a successful login in
        # between does not clear it and the deny self-heals only as the failures age out.
        now = utc_now()
        self._make_policy(name="deny", counter_type=AuthEventType.PASSWORD_FAIL, reset_on_success=False,
                          stages=(StageDefinition(3, [StageActionDefinition(ConditionalAccessAction.DENY)]),))
        self._seed_events(AuthEventType.PASSWORD_FAIL, 3, timestamp=now - timedelta(seconds=300))
        self._seed_events(AuthEventType.LOGIN_SUCCESS, 1, timestamp=now - timedelta(seconds=200))
        self.assertEqual(AccessDecision.DENY, evaluate_access_decision(CAContext(self.user), now=now).decision)
        # Once the failures fall out of the window there is nothing left to count.
        self.assertEqual(AccessDecision.CONTINUE,
                         evaluate_access_decision(CAContext(self.user), now=now + timedelta(seconds=3400)).decision)

    def test_access_decision_source_ip_never_resets_on_success(self):
        # A source-IP policy aggregates across accounts, so one account's login must not clear the signal - the
        # pre-auth decision counts the whole window regardless of the (always False) reset_on_success.
        now = utc_now()
        self._make_policy(name="ipdeny", counter_type=AuthEventType.PASSWORD_FAIL,
                          target=ConditionalAccessTarget.SOURCE_IP, count_mode=CountMode.PER_REQUEST,
                          reset_on_success=False,
                          stages=(StageDefinition(3, [StageActionDefinition(ConditionalAccessAction.DENY)]),))
        ip = "10.9.0.7"
        self._seed_ip_events(ip, AuthEventType.PASSWORD_FAIL, n_users=3, timestamp=now - timedelta(seconds=300))
        self._seed_ip_events(ip, AuthEventType.LOGIN_SUCCESS, n_users=1, timestamp=now - timedelta(seconds=200))
        context = CAContext(self.user, source_ip=ip)
        self.assertEqual(AccessDecision.DENY, evaluate_access_decision(context, now=now).decision)

    def test_access_decision_deny_threshold_zero_is_a_lockdown(self):
        # DENY re-triggers by default, so a stage with threshold 0 always matches: no events needed.
        self._make_policy(name="lockdown", counter_type=AuthEventType.PASSWORD_FAIL,
                          stages=(StageDefinition(0, [StageActionDefinition(ConditionalAccessAction.DENY)]),))
        self.assertEqual(AccessDecision.DENY, evaluate_access_decision(CAContext(self.user)).decision)

    def test_access_decision_exemption_is_a_condition_not_an_action(self):
        # A subject is exempted by a condition on the denying policy itself, which is then not evaluated for that
        # request at all.
        self._make_policy(name="lockdown", counter_type=AuthEventType.PASSWORD_FAIL,
                          stages=(StageDefinition(0, [StageActionDefinition(ConditionalAccessAction.DENY)]),),
                          conditions=[ConditionalAccessPolicyCondition(condition_type=str(ConditionType.USER_REALM),
                                                             operator=str(ConditionOperator.NOT_IN),
                                                             value=[self.user.realm])])
        self.assertEqual(AccessDecision.CONTINUE, evaluate_access_decision(CAContext(self.user)).decision)

    def test_access_decision_ignores_lock_only_stage(self):
        # A LOCK_USER stage is a post-response side effect, not a pre-auth decision.
        self._make_policy(name="lock", counter_type=AuthEventType.PASSWORD_FAIL,
                          stages=(StageDefinition(3, [StageActionDefinition(ConditionalAccessAction.LOCK_USER, 600)]),))
        self._seed_events(AuthEventType.PASSWORD_FAIL, 5)
        self.assertEqual(AccessDecision.CONTINUE, evaluate_access_decision(CAContext(self.user)).decision)

    def test_access_decision_dry_run_not_enforced(self):
        self._make_policy(name="drydeny", counter_type=AuthEventType.PASSWORD_FAIL, dry_run=True,
                          stages=(StageDefinition(3, [StageActionDefinition(ConditionalAccessAction.DENY)]),))
        self._seed_events(AuthEventType.PASSWORD_FAIL, 5)
        self.assertEqual(AccessDecision.CONTINUE, evaluate_access_decision(CAContext(self.user)).decision)

    def test_access_decision_disabled_policy_skipped(self):
        self._make_policy(name="offdeny", counter_type=AuthEventType.PASSWORD_FAIL, enabled=False,
                          stages=(StageDefinition(3, [StageActionDefinition(ConditionalAccessAction.DENY)]),))
        self._seed_events(AuthEventType.PASSWORD_FAIL, 5)
        self.assertEqual(AccessDecision.CONTINUE, evaluate_access_decision(CAContext(self.user)).decision)

    def test_access_decision_unresolved_user_is_continue(self):
        # A user-target policy is keyed on the resolved identity, so an unresolved user is never denied by one - even
        # by an always-met DENY stage.
        self._make_policy(name="lockdown", counter_type=AuthEventType.PASSWORD_FAIL,
                          stages=(StageDefinition(0, [StageActionDefinition(ConditionalAccessAction.DENY)]),))
        self.assertEqual(AccessDecision.CONTINUE, evaluate_access_decision(CAContext(User())).decision)

    def test_access_decision_deny_alongside_a_post_response_action_still_denies(self):
        # A stage may mix the pre-auth DENY with a post-response effect; the decision step reads only the DENY.
        self._make_policy(name="both", counter_type=AuthEventType.PASSWORD_FAIL,
                          stages=(StageDefinition(3, [StageActionDefinition(ConditionalAccessAction.LOCK_USER, 600),
                                                      StageActionDefinition(ConditionalAccessAction.DENY)]),))
        self._seed_events(AuthEventType.PASSWORD_FAIL, 3)
        self.assertEqual(AccessDecision.DENY, evaluate_access_decision(CAContext(self.user)).decision)

    def test_access_decision_skips_unknown_action_type(self):
        # An unrecognized action type in a decision stage is ignored (not raised), so the stage contributes no
        # decision; built via direct ORM since the CRUD layer would reject the invalid type.
        self._make_policy(name="unknown", counter_type=AuthEventType.PASSWORD_FAIL,
                          stages=(StageDefinition(3, [StageActionDefinition("TELEPORT_USER")]),))
        self._seed_events(AuthEventType.PASSWORD_FAIL, 3)
        self.assertEqual(AccessDecision.CONTINUE, evaluate_access_decision(CAContext(self.user)).decision)

    # --- evaluate_access_decision, source-IP target ---------------------------

    def test_access_decision_source_ip_deny(self):
        # An IP that sprayed >= threshold distinct users is denied pre-auth.
        ip = "203.0.113.30"
        self._make_policy(name="ipdeny", counter_type=AuthEventType.PASSWORD_FAIL,
                          target=ConditionalAccessTarget.SOURCE_IP,
                          stages=(StageDefinition(3, [StageActionDefinition(ConditionalAccessAction.DENY)]),))
        self._seed_ip_events(ip, AuthEventType.PASSWORD_FAIL, n_users=3)
        self.assertEqual(AccessDecision.DENY, evaluate_access_decision(CAContext(self.user, ip)).decision)

    def test_access_decision_source_ip_deny_for_unresolved_user(self):
        # IP decisions fire regardless of whether the current user resolved - that is the point of an IP-scoped
        # DENY (spraying/enumeration).
        ip = "203.0.113.31"
        self._make_policy(name="ipdeny", counter_type=AuthEventType.PASSWORD_FAIL,
                          target=ConditionalAccessTarget.SOURCE_IP,
                          stages=(StageDefinition(3, [StageActionDefinition(ConditionalAccessAction.DENY)]),))
        self._seed_ip_events(ip, AuthEventType.PASSWORD_FAIL, n_users=3)
        self.assertEqual(AccessDecision.DENY, evaluate_access_decision(CAContext(User(), ip)).decision)

    def test_access_decision_source_ip_below_threshold_continues(self):
        ip = "203.0.113.32"
        self._make_policy(name="ipdeny", counter_type=AuthEventType.PASSWORD_FAIL,
                          target=ConditionalAccessTarget.SOURCE_IP,
                          stages=(StageDefinition(3, [StageActionDefinition(ConditionalAccessAction.DENY)]),))
        self._seed_ip_events(ip, AuthEventType.PASSWORD_FAIL, n_users=2)
        self.assertEqual(AccessDecision.CONTINUE, evaluate_access_decision(CAContext(self.user, ip)).decision)

    def test_access_decision_source_ip_never_block_is_exempt(self):
        # A never-block IP (loopback) is never denied by an IP policy, mirroring BLOCK_IP.
        ip = "127.0.0.1"
        self._make_policy(name="ipdeny", counter_type=AuthEventType.PASSWORD_FAIL,
                          target=ConditionalAccessTarget.SOURCE_IP,
                          stages=(StageDefinition(3, [StageActionDefinition(ConditionalAccessAction.DENY)]),))
        self._seed_ip_events(ip, AuthEventType.PASSWORD_FAIL, n_users=5)
        self.assertEqual(AccessDecision.CONTINUE, evaluate_access_decision(CAContext(self.user, ip)).decision)

    def test_access_decision_source_ip_without_ip_continues(self):
        self._make_policy(name="ipdeny", counter_type=AuthEventType.PASSWORD_FAIL,
                          target=ConditionalAccessTarget.SOURCE_IP,
                          stages=(StageDefinition(3, [StageActionDefinition(ConditionalAccessAction.DENY)]),))
        self._seed_ip_events("203.0.113.33", AuthEventType.PASSWORD_FAIL, n_users=5)
        self.assertEqual(AccessDecision.CONTINUE, evaluate_access_decision(CAContext(self.user, None)).decision)

    # --- parse_lock_duration_seconds -----------------------------------------------

    def test_lock_duration_parsing(self):
        self.assertEqual(600, parse_lock_duration_seconds(600))
        self.assertEqual(600, parse_lock_duration_seconds("600"))
        self.assertEqual(300, parse_lock_duration_seconds({"duration_seconds": 300}))
        self.assertEqual(120, parse_lock_duration_seconds({"duration": 120}))
        self.assertEqual(engine.MAX_LOCK_DURATION_SECONDS,
                         parse_lock_duration_seconds(engine.MAX_LOCK_DURATION_SECONDS))
        # A bool nested inside the dict must be rejected the same as a top-level one, not silently become 1 via
        # int(True) - {"duration_seconds": True} is otherwise indistinguishable from a real one-second duration.
        for invalid in (None, 0, -5, True, False, "abc", {}, {"foo": 1},
                        {"duration_seconds": True}, {"duration": False},
                        engine.MAX_LOCK_DURATION_SECONDS + 1, 3 * 10 ** 11,
                        # int() raises OverflowError (not ValueError/TypeError) for a non-finite float - a bare
                        # Infinity token is valid input to Python's stdlib json.loads, so this can arrive here
                        # straight from a request body and must not escape as an uncaught exception.
                        float("inf"), float("-inf"), {"duration_seconds": float("inf")}):
            self.assertIsNone(parse_lock_duration_seconds(invalid), invalid)

    # --- EMAIL_ADMIN / EMAIL_USER actions -------------------------------------

    @smtpmock.activate
    def test_email_user_action_sends_to_user(self):
        smtpmock.setdata(response={})
        add_smtpserver(identifier="actionmail", server="1.2.3.4", tls=False)
        try:
            self._make_policy(
                name="mailuser", counter_type=AuthEventType.MFA_FAIL,
                stages=(StageDefinition(3, [StageActionDefinition(ConditionalAccessAction.EMAIL_USER,
                                                                     {"smtp_identifier": "actionmail",
                                                                      "subject": "Locked: {username}",
                                                                      "body": "{username}@{realm} locked after "
                                                                              "{count} failures."})]),))
            self._seed_events(AuthEventType.MFA_FAIL, 3)
            evaluate_conditional_access_policies(CAContext(self.user, "10.0.0.9"), AuthEventType.MFA_FAIL)

            user_email = self.user.info.get("email")
            self.assertTrue(user_email, "test user must resolve to an email address")
            self.assertEqual([user_email], smtpmock.get_sent_recipient())
            parsed = message_from_string(smtpmock.get_sent_message())
            # {tags} are substituted in both subject and body.
            self.assertEqual("Locked: cornelius", parsed["Subject"])
            body = parsed.get_payload(decode=True).decode("utf-8")
            self.assertEqual(f"cornelius@{self.user.realm} locked after 3 failures.", body)
            # A pure notification action writes no lock state.
            self.assertIsNone(self._state())
        finally:
            delete_smtpserver("actionmail")

    @smtpmock.activate
    def test_email_admin_action_sends_to_internal_admins(self):
        smtpmock.setdata(response={})
        add_smtpserver(identifier="actionmail", server="1.2.3.4", tls=False)
        db.session.add(Admin(username="ca_adm1", email="adm1@example.com"))
        db.session.add(Admin(username="ca_adm2", email="adm2@example.com"))
        db.session.add(Admin(username="ca_noemail", email=None))
        db.session.commit()
        try:
            self._make_policy(
                name="mailadmin", counter_type=AuthEventType.MFA_FAIL,
                stages=(StageDefinition(3, [StageActionDefinition(ConditionalAccessAction.EMAIL_ADMIN,
                                                                     {"smtp_identifier": "actionmail",
                                                                      "recipient_group": "internal_admins",
                                                                      "subject": "{username} locked",
                                                                      "body": "{count} failures in realm "
                                                                              "{realm}."})]),))
            self._seed_events(AuthEventType.MFA_FAIL, 3)
            evaluate_conditional_access_policies(CAContext(self.user), AuthEventType.MFA_FAIL)
            # Both admins with an email are notified in one message; the email-less admin is skipped.
            recipients = set(smtpmock.get_sent_recipient())
            self.assertTrue({"adm1@example.com", "adm2@example.com"}.issubset(recipients), recipients)
        finally:
            Admin.query.filter(
                Admin.username.in_(["ca_adm1", "ca_adm2", "ca_noemail"])).delete(synchronize_session=False)
            db.session.commit()
            delete_smtpserver("actionmail")

    @smtpmock.activate
    def test_email_admin_alerts_on_userless_spraying_traffic(self):
        # A source-IP policy fires on traffic that resolved no user, which is exactly the traffic an EMAIL_ADMIN
        # alert exists to report; the user-derived tags render empty, but the alert is still sent.
        smtpmock.setdata(response={})
        add_smtpserver(identifier="actionmail", server="1.2.3.4", tls=False)
        ip = "10.0.0.32"
        try:
            email_config = {"smtp_identifier": "actionmail",
                            "recipient_group": "soc@example.com",
                            "subject": "spraying from {client_ip}",
                            "body": "{count} accounts, user {username}."}
            self._make_policy(
                name="spray alert", counter_type=AuthEventType.MFA_FAIL,
                target=ConditionalAccessTarget.SOURCE_IP, count_mode=CountMode.DISTINCT_USERS,
                stages=(StageDefinition(3, [StageActionDefinition(ConditionalAccessAction.EMAIL_ADMIN,
                                                                     email_config)]),))
            self._seed_ip_accounts(ip, (self.realm1, self.realm1, self.realm1))

            evaluate_conditional_access_policies(CAContext(None, source_ip=ip), AuthEventType.MFA_FAIL)

            self.assertEqual(["soc@example.com"], smtpmock.get_sent_recipient())
            parsed = message_from_string(smtpmock.get_sent_message())
            self.assertEqual(f"spraying from {ip}", parsed["Subject"])
            # The user tags resolve to empty rather than dropping the alert.
            self.assertEqual("3 accounts, user .",
                             parsed.get_payload(decode=True).decode("utf-8"))
        finally:
            delete_smtpserver("actionmail")

    @smtpmock.activate
    def test_email_admin_explicit_recipient_list(self):
        smtpmock.setdata(response={})
        add_smtpserver(identifier="actionmail", server="1.2.3.4", tls=False)
        try:
            self._make_policy(
                name="mailadmin2", counter_type=AuthEventType.MFA_FAIL,
                stages=(StageDefinition(3, [StageActionDefinition(ConditionalAccessAction.EMAIL_ADMIN,
                                                                     {"smtp_identifier": "actionmail",
                                                                      "recipient_group": "soc@example.com, "
                                                                                         "ciso@example.com",
                                                                      "subject": "alert", "body": "alert"})]),))
            self._seed_events(AuthEventType.MFA_FAIL, 3)
            evaluate_conditional_access_policies(CAContext(self.user), AuthEventType.MFA_FAIL)
            self.assertEqual(["soc@example.com", "ciso@example.com"], smtpmock.get_sent_recipient())
        finally:
            delete_smtpserver("actionmail")

    @smtpmock.activate
    def test_email_action_missing_config_is_skipped(self):
        # No subject/body in action_value -> the action is logged and skipped, never sent or raised.
        smtpmock.setdata(response={})
        add_smtpserver(identifier="actionmail", server="1.2.3.4", tls=False)
        try:
            self._make_policy(
                name="mailbad", counter_type=AuthEventType.MFA_FAIL,
                stages=(StageDefinition(3, [StageActionDefinition(ConditionalAccessAction.EMAIL_USER,
                                                                     {"smtp_identifier": "actionmail"})]),))
            self._seed_events(AuthEventType.MFA_FAIL, 3)
            evaluate_conditional_access_policies(CAContext(self.user), AuthEventType.MFA_FAIL)
            self.assertIsNone(smtpmock.get_sent_message())
        finally:
            delete_smtpserver("actionmail")

    def test_email_failure_does_not_break_other_actions(self):
        # A stage that both locks the user and emails them: the email points at an
        # unknown SMTP server, so sending raises. Per-action guarding must keep the
        # LOCK_USER write intact.
        _, stages = self._make_policy(
            name="lockandmail", counter_type=AuthEventType.MFA_FAIL,
            stages=(StageDefinition(3, [StageActionDefinition(ConditionalAccessAction.LOCK_USER, 600)]),))
        db.session.add(ConditionalAccessStageAction(
            stage_id=stages[0].id, action_type=str(ConditionalAccessAction.EMAIL_USER),
            action_value={"smtp_identifier": "does-not-exist", "subject": "x", "body": "x"}))
        db.session.commit()
        self._seed_events(AuthEventType.MFA_FAIL, 3)
        # Must not raise even though the mail action fails.
        evaluate_conditional_access_policies(CAContext(self.user), AuthEventType.MFA_FAIL)
        state = self._state()
        self.assertIsNotNone(state)

    @smtpmock.activate
    def test_notify_only_stage_sends_its_mail_and_reports_nothing(self):
        # A stage that only notified leaves no lock or block behind, so no request is ever refused while it
        # applies and nothing it was configured to say can reach a user.
        smtpmock.setdata(response={})
        add_smtpserver(identifier="actionmail", server="1.2.3.4", tls=False)
        try:
            self._make_policy(
                name="mailnotice", counter_type=AuthEventType.MFA_FAIL,
                stages=(StageDefinition(3, [StageActionDefinition(ConditionalAccessAction.EMAIL_ADMIN,
                                                                     {"smtp_identifier": "actionmail",
                                                                      "recipient_group": "soc@example.com",
                                                                      "subject": "s", "body": "b"})],
                                        error_message="Your administrator has been notified."),))
            self._seed_events(AuthEventType.MFA_FAIL, 3)
            outcomes = evaluate_conditional_access_policies(CAContext(self.user), AuthEventType.MFA_FAIL)
            # The mail went out and is recorded, but the stage restricted nothing, so it leaves no row behind for
            # any request to be refused by - and its error message therefore never reaches anyone.
            self.assertListEqual([str(ConditionalAccessAction.EMAIL_ADMIN)],
                                 [outcome.action_type for outcome in outcomes])
            self.assertIsNone(self._state())
            self.assertFalse(is_user_locked(self.user))
        finally:
            delete_smtpserver("actionmail")

    def test_a_locking_stage_stores_its_message_on_the_row(self):
        # Stored as the template, not as finished text: the pre-check renders it for each request the lock
        # refuses, so {duration} counts down the time left then rather than the duration written now. This
        # request itself is told nothing.
        lock = [StageActionDefinition(ConditionalAccessAction.LOCK_USER, {"duration_seconds": 600})]
        self._make_policy(name="lockonly", counter_type=AuthEventType.MFA_FAIL,
                          stages=(StageDefinition(3, lock, error_message="Locked for {duration}."),))
        self._seed_events(AuthEventType.MFA_FAIL, 3)
        outcomes = evaluate_conditional_access_policies(CAContext(self.user), AuthEventType.MFA_FAIL)
        self.assertListEqual([str(ConditionalAccessAction.LOCK_USER)],
                             [outcome.action_type for outcome in outcomes])
        self.assertTrue(is_user_locked(self.user))
        self.assertEqual("Locked for {duration}.", self._state().error_message)

    @smtpmock.activate
    def test_a_declined_restriction_records_nothing_and_leaves_the_wording_in_force(self):
        # The lower-priority stage restricts nothing - its timed lock would weaken the permanent one written just
        # before it - but its mail goes out, so the stage did something. The row keeps the wording of the policy
        # that actually wrote it, which is what every request the lock refuses will be told.
        smtpmock.setdata(response={})
        add_smtpserver(identifier="lockoutmail", server="1.2.3.4", tls=False)
        try:
            self._make_policy(name="perm", counter_type=AuthEventType.MFA_FAIL, priority=1,
                              stages=(StageDefinition(
                                  3, [StageActionDefinition(ConditionalAccessAction.PERMANENT_LOCK_USER)],
                                  error_message="Permanent."),))
            self._make_policy(
                name="timed", counter_type=AuthEventType.MFA_FAIL, priority=2,
                stages=(StageDefinition(3, [StageActionDefinition(ConditionalAccessAction.LOCK_USER, 600),
                                               StageActionDefinition(ConditionalAccessAction.EMAIL_ADMIN,
                                                                     {"smtp_identifier": "lockoutmail",
                                                                      "recipient_group": "soc@example.com",
                                                                      "subject": "s", "body": "b"})],
                                        error_message="Locked for {duration}."),))
            self._seed_events(AuthEventType.MFA_FAIL, 3)
            outcomes = evaluate_conditional_access_policies(CAContext(self.user), AuthEventType.MFA_FAIL)
            # The declined lock recorded nothing, the mail that did go out did.
            self.assertListEqual([str(ConditionalAccessAction.PERMANENT_LOCK_USER),
                                  str(ConditionalAccessAction.EMAIL_ADMIN)],
                                 [outcome.action_type for outcome in outcomes])
            # And the surviving row still carries the higher-priority policy's wording, not the declined one's.
            self.assertEqual("Permanent.", self._state().error_message)
        finally:
            delete_smtpserver("lockoutmail")

    @smtpmock.activate
    def test_a_deny_stage_records_nothing_from_the_post_response_engine(self):
        # A DENY decides the request pre-auth, where its error message is read off the stage
        # (_evaluate_rejection). Here it is a no-op - the count only reaches the threshold once this request's own
        # event is written - so the mail is the whole of what this stage did here.
        smtpmock.setdata(response={})
        add_smtpserver(identifier="lockoutmail", server="1.2.3.4", tls=False)
        try:
            self._make_policy(
                name="denyandmail", counter_type=AuthEventType.MFA_FAIL,
                stages=(StageDefinition(3, [StageActionDefinition(ConditionalAccessAction.DENY),
                                               StageActionDefinition(ConditionalAccessAction.EMAIL_ADMIN,
                                                                     {"smtp_identifier": "lockoutmail",
                                                                      "recipient_group": "soc@example.com",
                                                                      "subject": "s", "body": "b"})],
                                        error_message="Access denied."),))
            self._seed_events(AuthEventType.MFA_FAIL, 3)
            outcomes = evaluate_conditional_access_policies(CAContext(self.user), AuthEventType.MFA_FAIL)
            # The DENY records nothing here - it is recorded by the decision step that makes it.
            self.assertListEqual([str(ConditionalAccessAction.EMAIL_ADMIN)],
                                 [outcome.action_type for outcome in outcomes])
        finally:
            delete_smtpserver("lockoutmail")

    # --- _safe_format / _resolve_admin_recipients -----------------------------

    def test_safe_format_leaves_unknown_tags_and_never_raises(self):
        self.assertEqual("hi cornelius", _safe_format("hi {user}", {"user": "cornelius"}))
        # Unknown placeholder is left verbatim instead of raising KeyError.
        self.assertEqual("{missing} kept", _safe_format("{missing} kept", {"user": "x"}))
        # A malformed template is returned unchanged rather than raising.
        self.assertEqual("oops {", _safe_format("oops {", {}))

    def test_resolve_admin_recipients_explicit_and_unknown(self):
        self.assertEqual(["a@x.com", "b@y.com"],
                         _resolve_admin_recipients("a@x.com, b@y.com"))
        # An unknown, non-email group resolves to no recipients.
        self.assertEqual([], _resolve_admin_recipients("marketing"))

    # --- policy conditions (applicability) ------------------------------------

    @staticmethod
    def _condition(condition_type: ConditionType | str, operator: ConditionOperator | str,
                   value: list[str] | None) -> ConditionalAccessPolicyCondition:
        return ConditionalAccessPolicyCondition(condition_type=str(condition_type), operator=str(operator), value=value)

    def test_policy_without_conditions_applies_to_everyone(self):
        # no condition rows means no restriction.
        policy, _ = self._make_policy(name="unconditioned", counter_type=AuthEventType.MFA_FAIL)
        self.assertTrue(policy_matches_context(policy, CAContext(self.user)))

    def test_realm_condition_matches_only_its_realms(self):
        policy, _ = self._make_policy(
            name="realm scoped", counter_type=AuthEventType.MFA_FAIL,
            conditions=[self._condition(ConditionType.USER_REALM, ConditionOperator.IN, [self.realm1])])
        self.assertTrue(policy_matches_context(policy, CAContext(self.user)))
        self.assertFalse(policy_matches_context(policy, CAContext(User("cornelius", self.realm2))))

    def test_realm_condition_negated(self):
        policy, _ = self._make_policy(
            name="realm excluded", counter_type=AuthEventType.MFA_FAIL,
            conditions=[self._condition(ConditionType.USER_REALM, ConditionOperator.NOT_IN, [self.realm1])])
        self.assertFalse(policy_matches_context(policy, CAContext(self.user)))

    def test_role_condition_matches_the_context_role(self):
        policy, _ = self._make_policy(
            name="admins only", counter_type=AuthEventType.MFA_FAIL,
            conditions=[self._condition(ConditionType.USER_ROLE, ConditionOperator.IN,
                                        [str(AuthLogUserRole.ADMIN_EXTERNAL)])])
        self.assertTrue(policy_matches_context(
            policy, CAContext(self.user, user_role=str(AuthLogUserRole.ADMIN_EXTERNAL))))
        self.assertFalse(policy_matches_context(
            policy, CAContext(self.user, user_role=str(AuthLogUserRole.USER))))

    def test_endpoint_condition_matches_the_context_endpoint(self):
        # Which way in the request took is an applicability axis of its own: a policy can single out
        # the WebUI login without touching the /validate traffic of the same users.
        policy, _ = self._make_policy(
            name="webui login only", counter_type=AuthEventType.MFA_FAIL,
            conditions=[self._condition(ConditionType.ENDPOINT, ConditionOperator.IN, ["/auth"])])
        self.assertTrue(policy_matches_context(policy, CAContext(self.user, endpoint="/auth")))
        self.assertFalse(policy_matches_context(policy, CAContext(self.user, endpoint="/validate/check")))
        # No endpoint (an event recorded outside a request) is in no set, like every other missing value.
        self.assertFalse(policy_matches_context(policy, CAContext(self.user)))

    def test_conditions_are_anded(self):
        policy, _ = self._make_policy(
            name="realm and role", counter_type=AuthEventType.MFA_FAIL,
            conditions=[self._condition(ConditionType.USER_REALM, ConditionOperator.IN, [self.realm1]),
                        self._condition(ConditionType.USER_ROLE, ConditionOperator.IN, [str(AuthLogUserRole.USER)])])
        self.assertTrue(policy_matches_context(
            policy, CAContext(self.user, user_role=str(AuthLogUserRole.USER))))
        # Realm holds but role does not: the AND fails.
        self.assertFalse(policy_matches_context(
            policy, CAContext(self.user, user_role=str(AuthLogUserRole.ADMIN_INTERNAL))))

    def test_missing_value_does_not_match_a_positive_condition(self):
        # An unresolved user has no realm, and a context built outside /auth has no role; since a missing value
        # is in no set, an IN condition does not match either.
        realm_policy, _ = self._make_policy(
            name="needs realm", counter_type=AuthEventType.MFA_FAIL,
            conditions=[self._condition(ConditionType.USER_REALM, ConditionOperator.IN, [self.realm1])])
        self.assertFalse(policy_matches_context(realm_policy, CAContext(User())))
        role_policy, _ = self._make_policy(
            name="needs role", counter_type=AuthEventType.MFA_FAIL, priority=2,
            conditions=[self._condition(ConditionType.USER_ROLE, ConditionOperator.IN,
                                        [str(AuthLogUserRole.USER)])])
        self.assertFalse(policy_matches_context(role_policy, CAContext(self.user)))

    def test_missing_value_matches_when_negated(self):
        # A missing value belongs to no set, so NOT_IN matches it - this is what keeps an exemption honest.
        # An anti-enumeration policy carrying "realm NOT_IN [other]" must still apply to probes of nonexistent
        # usernames, which resolve to no realm at all.
        policy, _ = self._make_policy(
            name="needs realm negated", counter_type=AuthEventType.MFA_FAIL,
            conditions=[self._condition(ConditionType.USER_REALM, ConditionOperator.NOT_IN, ["other"])])
        self.assertTrue(policy_matches_context(policy, CAContext(User())))

    def test_unknown_condition_type_or_operator_does_not_match(self):
        # Only reachable via a version downgrade, since the CRUD rejects both at write time; it must not raise,
        # and must not silently widen the policy.
        context = CAContext(self.user)
        self.assertFalse(condition_matches(
            self._condition("NO_SUCH_TYPE", ConditionOperator.IN, ["x"]), context, "p"))
        self.assertFalse(condition_matches(
            self._condition(ConditionType.USER_REALM, "NO_SUCH_OP", ["x"]), context, "p"))

    # Only a hand-edited row reaches the evaluators with any of these values, since the CRUD writes nothing but
    # a non-empty list of strings, so each must be rejected outright rather than compared.
    # NOT_IN is what makes that load-bearing: a value no row can match answers False for IN but True for NOT_IN,
    # so a corrupted exemption would apply to everything instead of to nothing.
    MALFORMED_CONDITION_VALUES = [("not a list", "realm1"), ("empty list", []), ("non-strings", [1, 2])]

    def test_malformed_condition_value_does_not_match(self):
        for label, value in self.MALFORMED_CONDITION_VALUES:
            for operator in (ConditionOperator.IN, ConditionOperator.NOT_IN):
                with self.subTest(value=label, operator=operator):
                    self.assertFalse(condition_matches(
                        self._condition(ConditionType.USER_REALM, operator, value),
                        CAContext(self.user), "p"))

    def test_malformed_condition_value_does_not_match_a_row(self):
        # The row evaluator answers a malformed value the same way as the gate, so a corrupted condition cannot
        # gate one way and scope another.
        row = AuthenticationLog(event_type=str(AuthEventType.MFA_FAIL), realm=self.realm1,
                                attempt_id="att-malformed", timestamp=utc_now())
        priority = 0
        for label, value in self.MALFORMED_CONDITION_VALUES:
            for operator in (ConditionOperator.IN, ConditionOperator.NOT_IN):
                priority += 1
                with self.subTest(value=label, operator=operator):
                    policy, _ = self._make_policy(
                        name=f"malformed {label} {operator}", counter_type=AuthEventType.MFA_FAIL,
                        priority=priority,
                        conditions=[self._condition(ConditionType.USER_REALM, operator, value)])
                    self.assertFalse(conditions_match_row(policy, row))

    def test_conditions_gate_the_post_response_engine(self):
        # A policy excluded by its realm condition neither counts nor locks.
        self._make_policy(
            name="other realm only", counter_type=AuthEventType.MFA_FAIL,
            conditions=[self._condition(ConditionType.USER_REALM, ConditionOperator.IN, [self.realm2])],
            stages=(StageDefinition(3, [StageActionDefinition(ConditionalAccessAction.LOCK_USER, 600)]),))
        self._seed_events(AuthEventType.MFA_FAIL, 3)
        self.assertListEqual([], evaluate_conditional_access_policies(CAContext(self.user), AuthEventType.MFA_FAIL))
        self.assertFalse(is_user_locked(self.user))

    def _spray_policy(self, *, threshold: int = 3,
                      operator: ConditionOperator = ConditionOperator.IN,
                      values: list[str] | None = None,
                      condition_type: ConditionType | str = ConditionType.USER_REALM
                      ) -> tuple[ConditionalAccessPolicy, list[ConditionalAccessPolicyStage]]:
        """
        A source-IP spraying policy scoped by one condition, blocking the IP once the scoped count
        reaches *threshold* distinct accounts.

        :param threshold: distinct accounts at which the BLOCK_IP stage fires
        :param operator: the :class:`ConditionOperator` the condition compares with
        :param values: the condition's values; defaults to ``[self.realm1]``
        :param condition_type: the :class:`ConditionType` the condition reads
        :return: the ``(policy, stages)`` tuple :meth:`_make_policy` returns
        """
        return self._make_policy(
            name="scoped spray", counter_type=AuthEventType.MFA_FAIL,
            target=ConditionalAccessTarget.SOURCE_IP, count_mode=CountMode.DISTINCT_USERS,
            conditions=[self._condition(condition_type, operator,
                                        values if values is not None else [self.realm1])],
            stages=(StageDefinition(threshold, [StageActionDefinition(ConditionalAccessAction.BLOCK_IP, 600)]),))

    def _seed_ip_accounts(self, ip: str, realms: Sequence[str | None], role: str | None = None,
                          endpoint: str | None = None) -> None:
        """
        Insert one MFA_FAIL row per entry of *realms*, each a distinct account (``sprayed0``..) from
        *ip*, so a DISTINCT_USERS count over that IP equals ``len(realms)`` before any scoping.

        :param ip: the source IP all rows are written for
        :param realms: one realm per row; ``None`` writes a NULL realm, which is what a login naming
            no realm produces and what the missing-value rule is exercised against
        :param role: the ``user_role`` to stamp on every row, or ``None`` to leave it unset
        :param endpoint: the ``endpoint`` to stamp on every row, or ``None`` to leave it unset
        :return: None; the rows are committed
        """
        for index, realm in enumerate(realms):
            db.session.add(AuthenticationLog(event_type=str(AuthEventType.MFA_FAIL), source_ip=ip,
                                             username=f"sprayed{index}", realm=realm, user_role=role,
                                             endpoint=endpoint, timestamp=utc_now()))
        db.session.commit()

    def test_conditions_scope_a_source_ip_count_to_the_rows_they_describe(self):
        # A source-IP policy's subject (the IP) spans many users' rows, so its conditions still scope the count
        # after the gate: three realm1 accounts reach the threshold, the two realm2 ones are ignored.
        ip = "10.0.0.9"
        self._spray_policy(threshold=3)
        self._seed_ip_accounts(ip, (self.realm1, self.realm1, self.realm1, self.realm2, self.realm2))

        evaluate_conditional_access_policies(CAContext(User("cornelius", self.realm1), source_ip=ip),
                                  AuthEventType.MFA_FAIL)
        self.assertTrue(is_ip_blocked(ip))

    def test_conditions_exclude_rows_outside_them_from_a_source_ip_count(self):
        # The complement: five realm2 accounts plus two realm1 ones is seven rows, which would trip a threshold
        # of 3 unscoped, but scoped to realm1 the count is 2 and nothing fires.
        ip = "10.0.0.10"
        self._spray_policy(threshold=3)
        self._seed_ip_accounts(ip, (self.realm1, self.realm1,
                                    self.realm2, self.realm2, self.realm2, self.realm2, self.realm2))

        evaluate_conditional_access_policies(CAContext(User("cornelius", self.realm1), source_ip=ip),
                                  AuthEventType.MFA_FAIL)
        self.assertFalse(is_ip_blocked(ip))

    def test_a_source_ip_policy_is_still_gated_by_its_conditions(self):
        # Scoping applies in addition to the gate, not instead of it: a request the conditions exclude is not
        # judged by the policy at all, whatever the IP's history looks like.
        ip = "10.0.0.14"
        self._spray_policy(threshold=3)
        self._seed_ip_accounts(ip, (self.realm1, self.realm1, self.realm1))

        evaluate_conditional_access_policies(CAContext(User("cornelius", self.realm2), source_ip=ip),
                                  AuthEventType.MFA_FAIL)
        self.assertFalse(is_ip_blocked(ip))

    def test_positive_condition_excludes_rows_with_no_value_from_the_count(self):
        # The counting side of the IN missing-value rule: a NULL-realm row is in no set, so an IN-scoped count
        # skips it, matching the gate's refusal to apply an IN policy to a realm-less request.
        # NULL-realm accounts therefore never reach the threshold, however many of them there are.
        ip = "10.0.0.15"
        self._spray_policy(threshold=2, operator=ConditionOperator.IN, values=[self.realm1])
        self._seed_ip_accounts(ip, (None, None, None))

        evaluate_conditional_access_policies(CAContext(User("cornelius", self.realm1), source_ip=ip),
                                  AuthEventType.MFA_FAIL)
        self.assertFalse(is_ip_blocked(ip))

    def test_negated_condition_gates_and_counts_rows_with_no_value_alike(self):
        # matches_missing and the SQL filter are aligned on a missing value, so the gate and the count filter
        # cannot disagree: NOT_IN admits a realm-less request, and its filter admits the NULL-realm rows such
        # requests write.
        # Plain SQL "realm NOT IN (...)" is false for NULL, which would otherwise exclude exactly the
        # enumeration traffic this exemption exists to catch.
        ip = "10.0.0.11"
        self._spray_policy(threshold=3, operator=ConditionOperator.NOT_IN, values=[self.realm2])
        self._seed_ip_accounts(ip, (None, None, None))

        evaluate_conditional_access_policies(CAContext(User(), source_ip=ip), AuthEventType.MFA_FAIL)
        self.assertTrue(is_ip_blocked(ip))

    def test_role_condition_scopes_a_source_ip_count(self):
        # Scoping is registry-driven, so the role condition narrows through its own log column.
        ip = "10.0.0.12"
        self._spray_policy(threshold=2, condition_type=ConditionType.USER_ROLE,
                           values=[str(AuthLogUserRole.USER)])
        context = CAContext(User("cornelius", self.realm1), source_ip=ip,
                            user_role=str(AuthLogUserRole.USER))
        self._seed_ip_accounts(ip, (self.realm1, self.realm1), role=str(AuthLogUserRole.ADMIN_EXTERNAL))
        evaluate_conditional_access_policies(context, AuthEventType.MFA_FAIL)
        # Both rows are admin-external, so a user-role scope counts none of them.
        self.assertFalse(is_ip_blocked(ip))

        self._seed_ip_accounts(ip, (self.realm1, self.realm1), role=str(AuthLogUserRole.USER))
        evaluate_conditional_access_policies(context, AuthEventType.MFA_FAIL)
        self.assertTrue(is_ip_blocked(ip))

    def test_endpoint_condition_scopes_a_source_ip_count(self):
        # The endpoint is recorded per row, so an endpoint condition narrows the count as well as the
        # gate: spraying seen at /validate/check does not add up against a policy written for /auth.
        ip = "10.0.0.13"
        self._spray_policy(threshold=2, condition_type=ConditionType.ENDPOINT, values=["/auth"])
        context = CAContext(User("cornelius", self.realm1), source_ip=ip, endpoint="/auth")
        self._seed_ip_accounts(ip, (self.realm1, self.realm1), endpoint="/validate/check")
        evaluate_conditional_access_policies(context, AuthEventType.MFA_FAIL)
        self.assertFalse(is_ip_blocked(ip))

        self._seed_ip_accounts(ip, (self.realm1, self.realm1), endpoint="/auth")
        evaluate_conditional_access_policies(context, AuthEventType.MFA_FAIL)
        self.assertTrue(is_ip_blocked(ip))

    def test_scoping_leaves_a_user_target_outcome_unchanged(self):
        # For a user target, realm and role filters are redundant: the subject is a single (resolver, uid, realm)
        # identity, so the realm is pinned and with it the role - an admin realm holds only admins, and an
        # internal admin has no realm.
        # The filters are still applied, and must not exclude the subject's own rows: a policy conditioned on
        # the realm and role it is already scoped to must keep firing exactly as an unconditioned one would.
        self._make_policy(
            name="scoped to its own subject", counter_type=AuthEventType.MFA_FAIL,
            conditions=[self._condition(ConditionType.USER_REALM, ConditionOperator.IN, [self.realm1]),
                        self._condition(ConditionType.USER_ROLE, ConditionOperator.IN,
                                        [str(AuthLogUserRole.USER)])],
            stages=(StageDefinition(2, [StageActionDefinition(ConditionalAccessAction.LOCK_USER, 600)]),))
        for _ in range(2):
            db.session.add(AuthenticationLog(event_type=str(AuthEventType.MFA_FAIL),
                                             resolver=self.user.resolver, uid=self.user.uid,
                                             realm=self.user.realm, user_role=str(AuthLogUserRole.USER),
                                             timestamp=utc_now()))
        db.session.commit()

        evaluate_conditional_access_policies(CAContext(self.user, user_role=str(AuthLogUserRole.USER)),
                                  AuthEventType.MFA_FAIL)
        self.assertTrue(is_user_locked(self.user))

    def test_a_user_target_policy_still_gates_on_its_conditions(self):
        self._make_policy(
            name="other realm only", counter_type=AuthEventType.MFA_FAIL,
            conditions=[self._condition(ConditionType.USER_REALM, ConditionOperator.IN, [self.realm2])],
            stages=(StageDefinition(3, [StageActionDefinition(ConditionalAccessAction.LOCK_USER, 600)]),))
        self._seed_events(AuthEventType.MFA_FAIL, 3)
        self.assertListEqual([], evaluate_conditional_access_policies(CAContext(self.user), AuthEventType.MFA_FAIL))
        self.assertFalse(is_user_locked(self.user))

    def test_a_condition_that_cannot_be_a_predicate_leaves_the_count_unscoped(self):
        # A condition type the log does not record cannot narrow a query, so such a policy counts everything
        # the subject did and relies on the gate alone.
        # This is all-or-nothing: honouring only the scopable conditions of a mixed policy would count rows
        # the admin excluded (simulated here with a spec carrying no log_column).
        ip = "10.0.0.13"
        unscopable = ConditionTypeSpec(name="CLIENT_LABEL", label="Client label",
                                       operators=frozenset({ConditionOperator.IN}),
                                       resolve=lambda context: "kiosk", choices=None)
        self.assertIsNone(unscopable.log_column)
        with mock.patch.dict(CONDITION_TYPES, {"CLIENT_LABEL": unscopable}):
            policy = self._make_policy(
                name="unscopable", counter_type=AuthEventType.MFA_FAIL,
                target=ConditionalAccessTarget.SOURCE_IP, count_mode=CountMode.DISTINCT_USERS,
                conditions=[self._condition("CLIENT_LABEL", ConditionOperator.IN, ["kiosk"])],
                stages=(StageDefinition(2, [StageActionDefinition(ConditionalAccessAction.BLOCK_IP, 600)]),))[0]
            self.assertFalse(policy_conditions_are_scopable(policy))
            # Two accounts in different realms: unscoped they both count and the threshold is reached.
            self._seed_ip_accounts(ip, (self.realm1, self.realm2))
            evaluate_conditional_access_policies(CAContext(User("cornelius", self.realm1), source_ip=ip),
                                      AuthEventType.MFA_FAIL)
            self.assertTrue(is_ip_blocked(ip))

    def test_conditions_gate_the_pre_auth_decision(self):
        # A DENY at threshold 0 always fires for a matching context, and contributes no decision at all for a
        # context its realm condition excludes.
        self._make_policy(
            name="deny realm1", counter_type=AuthEventType.MFA_FAIL,
            conditions=[self._condition(ConditionType.USER_REALM, ConditionOperator.IN, [self.realm1])],
            stages=(StageDefinition(0, [StageActionDefinition(ConditionalAccessAction.DENY)]),))
        self.assertEqual(AccessDecision.DENY, evaluate_access_decision(CAContext(self.user)).decision)
        self.assertEqual(AccessDecision.CONTINUE,
                         evaluate_access_decision(CAContext(User("cornelius", self.realm2))).decision)

    # --- PER_ATTEMPT scoping: conditions apply to the reduced outcome, not to the rows ------------

    def _seed_ip_attempt_rows(self, source_ip: str, attempt_id: str,
                              rows: Sequence[tuple[AuthEventType, str | None]]) -> None:
        """
        Insert one row per ``(event_type, realm)`` pair sharing *attempt_id*, in order, so row ids
        increase with insertion order. Per-row realms are what make an attempt straddle a condition:
        the rows of one attempt need not all carry the same value (see conditions_match_row).
        """
        for event_type, realm in rows:
            db.session.add(AuthenticationLog(event_type=str(event_type), source_ip=source_ip,
                                             attempt_id=attempt_id, realm=realm, timestamp=utc_now()))
        db.session.commit()

    def _attempt_policy(self, *, operator: ConditionOperator, values: list[str],
                        counter_type=AuthEventType.MFA_FAIL):
        """A source-IP PER_ATTEMPT policy scoped by one realm condition, for counting via _policy_count_ip."""
        policy, _stages = self._make_policy(
            name="attempt scoped", counter_type=counter_type,
            target=ConditionalAccessTarget.SOURCE_IP, count_mode=CountMode.PER_ATTEMPT,
            conditions=[self._condition(ConditionType.USER_REALM, operator, values)],
            stages=(StageDefinition(1, [StageActionDefinition(ConditionalAccessAction.BLOCK_IP, 600)]),))
        return policy

    def test_a_condition_that_would_drop_a_success_does_not_turn_the_attempt_into_a_failure(self):
        # The reduction needs the whole attempt, since a LOGIN_SUCCESS supersedes the attempt's failures; a
        # condition applied per row could admit a NULL-realm failure via NOT_IN while excluding the realm1
        # success, miscounting the attempt as a failure.
        # Applying the condition to the reduced outcome instead keeps the success in charge.
        ip = "10.0.0.40"
        self._seed_ip_attempt_rows(ip, "att-mixed", [(AuthEventType.MFA_FAIL, None),
                                                     (AuthEventType.LOGIN_SUCCESS, self.realm1)])
        policy = self._attempt_policy(operator=ConditionOperator.NOT_IN, values=[self.realm1])

        self.assertEqual(0, _policy_count_ip(policy, ip, utc_now()))

    def test_conditions_scope_a_per_attempt_count_by_the_outcome_row(self):
        # Having kept the reduction whole, the conditions still scope: of two failed attempts, the realm1 one
        # counts and the realm2 one does not.
        ip = "10.0.0.41"
        self._seed_ip_attempt_rows(ip, "att-r1", [(AuthEventType.MFA_FAIL, self.realm1)])
        self._seed_ip_attempt_rows(ip, "att-r2", [(AuthEventType.MFA_FAIL, self.realm2)])
        policy = self._attempt_policy(operator=ConditionOperator.IN, values=[self.realm1])

        self.assertEqual(1, _policy_count_ip(policy, ip, utc_now()))

    def test_per_attempt_scoping_reads_the_success_row_not_a_later_stray(self):
        # A policy tracking LOGIN_SUCCESS (a rate limit tracking every type) counts succeeded attempts, so the
        # attempt must be filtered by the row that classified it as a success, not by a stray replay that
        # follows it.
        ip = "10.0.0.42"
        self._seed_ip_attempt_rows(ip, "att-stray", [(AuthEventType.LOGIN_SUCCESS, self.realm1),
                                                     (AuthEventType.CHALLENGE_ANSWERED_FAIL, self.realm2)])
        policy = self._attempt_policy(operator=ConditionOperator.IN, values=[self.realm1],
                                      counter_type=AuthEventType.LOGIN_SUCCESS)

        self.assertEqual(1, _policy_count_ip(policy, ip, utc_now()))

    def test_an_unscopable_condition_leaves_a_per_attempt_count_unscoped(self):
        # Mirrors the PER_REQUEST rule: a condition that cannot be expressed against the log scopes nothing,
        # so the count stays wide rather than silently dropping every attempt.
        ip = "10.0.0.43"
        self._seed_ip_attempt_rows(ip, "att-a", [(AuthEventType.MFA_FAIL, self.realm1)])
        self._seed_ip_attempt_rows(ip, "att-b", [(AuthEventType.MFA_FAIL, self.realm2)])
        policy = self._attempt_policy(operator=ConditionOperator.IN, values=[self.realm1])
        with mock.patch.dict(CONDITION_TYPES,
                             {ConditionType.USER_REALM: ConditionTypeSpec(
                                 name=ConditionType.USER_REALM,
                                 label=CONDITION_TYPES[ConditionType.USER_REALM].label,
                                 operators=CONDITION_TYPES[ConditionType.USER_REALM].operators,
                                 resolve=CONDITION_TYPES[ConditionType.USER_REALM].resolve,
                                 choices=CONDITION_TYPES[ConditionType.USER_REALM].choices,
                                 log_column=None)}):
            self.assertFalse(policy_conditions_are_scopable(policy))
            self.assertEqual(2, _policy_count_ip(policy, ip, utc_now()))

    def test_conditions_scope_the_pre_auth_decision_count(self):
        # The pre-auth counterpart of test_conditions_exclude_rows_outside_them_from_a_source_ip_count: gating
        # and scoping are separate, so a policy the conditions admit must still count only the rows they describe.
        # Two realm1 accounts plus five realm2 ones is seven distinct accounts, which would deny at a threshold
        # of 3 unscoped; scoped to realm1 the count is 2.
        ip = "10.0.0.30"
        self._make_policy(
            name="scoped spray deny", counter_type=AuthEventType.MFA_FAIL,
            target=ConditionalAccessTarget.SOURCE_IP, count_mode=CountMode.DISTINCT_USERS,
            conditions=[self._condition(ConditionType.USER_REALM, ConditionOperator.IN, [self.realm1])],
            stages=(StageDefinition(3, [StageActionDefinition(ConditionalAccessAction.DENY)]),))
        self._seed_ip_accounts(ip, (self.realm1, self.realm1,
                                    self.realm2, self.realm2, self.realm2, self.realm2, self.realm2))

        self.assertEqual(AccessDecision.CONTINUE,
                         evaluate_access_decision(CAContext(User("cornelius", self.realm1), source_ip=ip)).decision)

    def test_pre_auth_decision_denies_once_the_scoped_count_reaches_the_threshold(self):
        # The complement, so the test above cannot pass merely by never denying: three realm1 accounts do
        # reach the same threshold, and the two realm2 ones neither add to nor block that.
        ip = "10.0.0.31"
        self._make_policy(
            name="scoped spray deny", counter_type=AuthEventType.MFA_FAIL,
            target=ConditionalAccessTarget.SOURCE_IP, count_mode=CountMode.DISTINCT_USERS,
            conditions=[self._condition(ConditionType.USER_REALM, ConditionOperator.IN, [self.realm1])],
            stages=(StageDefinition(3, [StageActionDefinition(ConditionalAccessAction.DENY)]),))
        self._seed_ip_accounts(ip, (self.realm1, self.realm1, self.realm1, self.realm2, self.realm2))

        self.assertEqual(AccessDecision.DENY,
                         evaluate_access_decision(CAContext(User("cornelius", self.realm1), source_ip=ip)).decision)

    # --- the error message a restriction carries ------------------------------

    def test_lock_stores_the_triggering_stage_error_message(self):
        # The row is the whole truth about the lock: the error message is copied in when it is applied, so it
        # survives the policy being edited or deleted and costs no join on the authentication path.
        message = "Locked. Try again in about {duration}."
        lock = [StageActionDefinition(ConditionalAccessAction.LOCK_USER, {"duration_seconds": 600})]
        self._make_policy(name="msg", counter_type=AuthEventType.MFA_FAIL,
                          stages=(StageDefinition(3, lock, error_message=message),))
        self._seed_events(AuthEventType.MFA_FAIL, 3)
        evaluate_conditional_access_policies(CAContext(self.user), AuthEventType.MFA_FAIL)
        self.assertEqual(message, self._state().error_message)
        self.assertEqual(message, get_user_lock(self.user).error_message)

    def test_lock_without_a_stage_message_stores_none(self):
        # The default is silence, so nothing is carried and the rejection stays generic.
        self._make_policy(name="silent", counter_type=AuthEventType.MFA_FAIL)
        self._seed_events(AuthEventType.MFA_FAIL, 3)
        evaluate_conditional_access_policies(CAContext(self.user), AuthEventType.MFA_FAIL)
        self.assertIsNone(self._state().error_message)
        self.assertIsNone(get_user_lock(self.user).error_message)

    def test_relock_by_a_later_stage_replaces_the_stored_message(self):
        # An escalating policy moves the user from one stage to a more severe one; the message must
        # describe the restriction now in force, not the one it replaced.
        short = [StageActionDefinition(ConditionalAccessAction.LOCK_USER, {"duration_seconds": 600})]
        long = [StageActionDefinition(ConditionalAccessAction.LOCK_USER, {"duration_seconds": 3600})]
        self._make_policy(name="escalating", counter_type=AuthEventType.MFA_FAIL,
                          stages=(StageDefinition(3, short, error_message="First."),
                                  StageDefinition(5, long, error_message="Second."),))
        self._seed_events(AuthEventType.MFA_FAIL, 3)
        evaluate_conditional_access_policies(CAContext(self.user), AuthEventType.MFA_FAIL)
        self.assertEqual("First.", self._state().error_message)

        self._seed_events(AuthEventType.MFA_FAIL, 2)
        evaluate_conditional_access_policies(CAContext(self.user), AuthEventType.MFA_FAIL)
        self.assertEqual("Second.", self._state().error_message)

    def test_declined_downgrade_keeps_the_permanent_lock_message(self):
        # A permanent lock is never downgraded to a timed one, so the timed stage's error message must not
        # overwrite the permanent one's either - the message would then describe a lock not in force.
        self._make_policy(name="permanent", counter_type=AuthEventType.MFA_FAIL, priority=1,
                          stages=(StageDefinition(3,
                                                  [StageActionDefinition(ConditionalAccessAction.PERMANENT_LOCK_USER)],
                                                  error_message="Permanent."),))
        self._seed_events(AuthEventType.MFA_FAIL, 3)
        evaluate_conditional_access_policies(CAContext(self.user), AuthEventType.MFA_FAIL)
        self.assertEqual("Permanent.", self._state().error_message)

        timed = [StageActionDefinition(ConditionalAccessAction.LOCK_USER, {"duration_seconds": 600})]
        self._make_policy(name="timed", counter_type=AuthEventType.MFA_FAIL, priority=2,
                          stages=(StageDefinition(3, timed, error_message="Timed."),))
        evaluate_conditional_access_policies(CAContext(self.user), AuthEventType.MFA_FAIL)
        self.assertEqual("Permanent.", self._state().error_message)

    def test_ip_block_stores_and_surfaces_the_stage_message(self):
        ip = "203.0.113.77"
        block = [StageActionDefinition(ConditionalAccessAction.BLOCK_IP, {"duration_seconds": 3600})]
        self._make_policy(name="blockmsg", counter_type=AuthEventType.PASSWORD_FAIL, window=300,
                          target=ConditionalAccessTarget.SOURCE_IP, count_mode=CountMode.PER_REQUEST,
                          stages=(StageDefinition(3, block, error_message="Blocked for {duration}."),))
        self._seed_ip_events(ip, AuthEventType.PASSWORD_FAIL, n_users=1, per_user=3)
        evaluate_conditional_access_policies(CAContext(self.user, ip), AuthEventType.PASSWORD_FAIL)
        self.assertEqual("Blocked for {duration}.", self._block_state(ip).error_message)
        self.assertEqual("Blocked for {duration}.", get_ip_block(ip).error_message)

    def test_render_error_message_substitutes_only_the_duration_tag(self):
        template = "Locked. Retry in about {duration}. Braces {} and {other} stay."
        rendered = render_error_message(template, RestrictionStatus(False, None, 90, ConditionalAccessTarget.USER))
        self.assertEqual("Locked. Retry in about 2 minute(s). Braces {} and {other} stay.", rendered)

    def test_render_error_message_switches_to_hours(self):
        self.assertEqual("Retry in about 2 hour(s).",
                         render_error_message("Retry in about {duration}.",
                                              RestrictionStatus(False, None, 5400, ConditionalAccessTarget.USER)))

    def test_duration_tag_is_left_as_written_where_there_is_no_remaining_time(self):
        # A countdown configured for something that does not count down is a misconfiguration, so the tag
        # is left visible exactly like any other tag we do not substitute - quietly dropping the message
        # would leave an admin wondering why their error message never appears.
        template = "Retry in about {duration}."
        self.assertEqual(template,
                         render_error_message(template, RestrictionStatus(True, None, None,
                                                                          ConditionalAccessTarget.USER)))
        # A DENY or a notify-only stage leaves no restriction behind at all, so it behaves the same.
        self.assertEqual(template, render_error_message(template))

    def test_a_message_without_the_tag_is_shown_wherever_it_applies(self):
        # Only the tag needs a duration; error message that does not use it is shown everywhere.
        message = "Your account has been locked. Please contact your administrator."
        self.assertEqual(message,
                         render_error_message(message, RestrictionStatus(True, None, None,
                                                                         ConditionalAccessTarget.USER)))
        self.assertEqual(message, render_error_message(message, RestrictionStatus(False, None, 90,
                                                                                  ConditionalAccessTarget.USER)))
        self.assertEqual(message, render_error_message(message))

    def test_render_error_message_is_none_without_a_message(self):
        # Nothing stored means the caller stays generic rather than inventing error message.
        self.assertIsNone(render_error_message(None, RestrictionStatus(False, None, 60, ConditionalAccessTarget.USER)))
        self.assertIsNone(render_error_message("", RestrictionStatus(False, None, 60, ConditionalAccessTarget.USER)))

    def test_deny_decision_carries_the_stage_message(self):
        # A DENY decides this one request and persists nothing, so its error message is read live off the
        # deciding stage rather than copied to a state row.
        self._make_policy(name="deny msg", counter_type=AuthEventType.MFA_FAIL,
                          stages=(StageDefinition(3, [StageActionDefinition(ConditionalAccessAction.DENY)],
                                                  error_message="Access denied."),))
        self._seed_events(AuthEventType.MFA_FAIL, 3)
        result = evaluate_access_decision(CAContext(self.user))
        self.assertEqual(AccessDecision.DENY, result.decision)
        self.assertEqual("Access denied.", result.error_message)

    def test_undecided_request_carries_no_message(self):
        # Below the threshold no stage decides, so the configured error message stays unused.
        self._make_policy(name="deny high", counter_type=AuthEventType.MFA_FAIL,
                          stages=(StageDefinition(99, [StageActionDefinition(ConditionalAccessAction.DENY)],
                                                  error_message="Not reached."),))
        undecided = evaluate_access_decision(CAContext(self.user))
        self.assertEqual(AccessDecision.CONTINUE, undecided.decision)
        self.assertIsNone(undecided.error_message)

    def test_every_action_that_can_report_something_has_a_severity_rank(self):
        # ACTION_SEVERITY has to cover the enum, not merely agree with the message table: a member added without
        # a rank sorts last among the messages of the restrictions in force (rank_and_deduplicate), so a wording
        # would silently come out in the wrong order.
        #
        # The exemption is for an action that decides a request without turning anyone away, having nothing to
        # tell a user - and since ALLOW was removed there is no longer any such action.
        self.assertSetEqual(set(ConditionalAccessAction), set(ACTION_SEVERITY))

    def test_two_policies_locking_the_same_user_leave_one_row_and_one_wording(self):
        # Both policies trip on this request and both lock the same user, but there is only one lock row - so
        # the requests it refuses read the wording of the lock that survived, not one sentence per policy.
        self._make_policy(name="hour", counter_type=AuthEventType.MFA_FAIL, priority=1,
                          stages=(StageDefinition(3, [StageActionDefinition(ConditionalAccessAction.LOCK_USER,
                                                                               {"duration_seconds": 3600})],
                                                  error_message="Locked for {duration}."),))
        self._make_policy(name="tenmin", counter_type=AuthEventType.MFA_FAIL, priority=2,
                          stages=(StageDefinition(3, [StageActionDefinition(ConditionalAccessAction.LOCK_USER,
                                                                               {"duration_seconds": 600})],
                                                  error_message="Locked for a short while."),))
        self._seed_events(AuthEventType.MFA_FAIL, 3)
        outcomes = evaluate_conditional_access_policies(CAContext(self.user), AuthEventType.MFA_FAIL)
        # Only the hour-long lock is history: the ten-minute write would weaken it, so it is declined and
        # records nothing. Its wording is declined with it - the row keeps what the surviving lock said.
        self.assertListEqual([str(ConditionalAccessAction.LOCK_USER)],
                             [outcome.action_type for outcome in outcomes])
        self.assertEqual("Locked for {duration}.", self._state().error_message)

    def test_a_notification_from_a_second_policy_leaves_the_lock_wording_alone(self):
        # Only restrictions collapse onto one row. A notify-only policy writes no row at all, so it can neither
        # replace the lock's wording nor add to it - it only contributes its own outcome.
        self._make_policy(name="lock", counter_type=AuthEventType.MFA_FAIL, priority=1,
                          stages=(StageDefinition(3, [StageActionDefinition(ConditionalAccessAction.LOCK_USER,
                                                                               {"duration_seconds": 600})],
                                                  error_message="Locked for {duration}."),))
        self._make_policy(name="notify", counter_type=AuthEventType.MFA_FAIL, priority=2,
                          stages=(StageDefinition(3, [StageActionDefinition(ConditionalAccessAction.EMAIL_USER)],
                                                  error_message="We emailed you."),))
        self._seed_events(AuthEventType.MFA_FAIL, 3)
        with mock.patch("privacyidea.lib.conditional_access.engine._send_action_email", return_value=True):
            outcomes = evaluate_conditional_access_policies(CAContext(self.user), AuthEventType.MFA_FAIL)
        self.assertListEqual([str(ConditionalAccessAction.LOCK_USER), str(ConditionalAccessAction.EMAIL_USER)],
                             [outcome.action_type for outcome in outcomes])
        self.assertEqual("Locked for {duration}.", self._state().error_message)

    def test_a_stage_whose_lock_was_declined_leaves_the_lock_that_stands(self):
        # The permanent lock from the first policy wins, so the second policy's timed write is declined as
        # weakening and records no outcome. The row - and the wording the requests it refuses will read - is the
        # one that actually stands, not the one the second stage aimed at.
        self._make_policy(name="permanent", counter_type=AuthEventType.MFA_FAIL, priority=1,
                          stages=(StageDefinition(3, [StageActionDefinition(
                              ConditionalAccessAction.PERMANENT_LOCK_USER)], error_message="Permanently locked."),))
        self._make_policy(name="timed", counter_type=AuthEventType.MFA_FAIL, priority=2,
                          stages=(StageDefinition(3, [StageActionDefinition(ConditionalAccessAction.LOCK_USER,
                                                                               {"duration_seconds": 600})],
                                                  error_message="Locked for a short while."),))
        self._seed_events(AuthEventType.MFA_FAIL, 3)
        outcomes = evaluate_conditional_access_policies(CAContext(self.user), AuthEventType.MFA_FAIL)
        self.assertEqual("Permanently locked.", self._state().error_message)
        # And the declined write is left out of the history, since nothing happened.
        self.assertListEqual([str(ConditionalAccessAction.PERMANENT_LOCK_USER)],
                             [outcome.action_type for outcome in outcomes])

    def test_a_permanent_action_wins_whatever_the_order(self):
        # The permanent lock is written second here and still decides what stands: a restriction is never
        # weakened, so the row is permanent and the stage's wording sits on it with no remaining time for
        # {duration} to be substituted against.
        actions = [StageActionDefinition(ConditionalAccessAction.LOCK_USER, {"duration_seconds": 600}),
                   StageActionDefinition(ConditionalAccessAction.PERMANENT_LOCK_USER)]
        self._make_policy(name="mixed", counter_type=AuthEventType.MFA_FAIL,
                          stages=(StageDefinition(3, actions, error_message="Locked for {duration}."),))
        self._seed_events(AuthEventType.MFA_FAIL, 3)
        evaluate_conditional_access_policies(CAContext(self.user), AuthEventType.MFA_FAIL)
        state = self._state()
        self.assertIsNone(state.lock_expires_at)
        self.assertEqual("Locked for {duration}.", state.error_message)

    # --- WEBHOOK action -------------------------------------------------------

    WEBHOOK_URL = "https://siem.example.com/ca"

    def _make_webhook(self, identifier="ca-hook", **kwargs):
        """Create a webhook definition for a WEBHOOK stage action and drop it again after the test."""
        set_webhook(identifier, url=self.WEBHOOK_URL, **kwargs)
        self.addCleanup(delete_webhook, identifier)
        return identifier

    @responses.activate
    def test_webhook_action_fires_when_the_stage_trips(self):
        responses.add(responses.POST, self.WEBHOOK_URL, json={"ok": True}, status=200)
        self._make_webhook()
        self._make_policy(
            name="hook", counter_type=AuthEventType.MFA_FAIL,
            stages=(StageDefinition(3, [StageActionDefinition(ConditionalAccessAction.WEBHOOK,
                                                              {"webhook": "ca-hook"})]),))
        self._seed_events(AuthEventType.MFA_FAIL, 3)
        outcomes = evaluate_conditional_access_policies(CAContext(self.user, "10.0.0.9"), AuthEventType.MFA_FAIL)

        self.assertEqual(1, len(responses.calls))
        self.assertListEqual([str(ConditionalAccessAction.WEBHOOK)],
                             [outcome.action_type for outcome in outcomes])
        # A pure notification writes no lock state, like the EMAIL_* actions.
        self.assertIsNone(self._state())

    @responses.activate
    def test_webhook_action_renders_the_conditional_access_tags(self):
        # A JSON payload is substituted value by value, so a tag carrying a quote cannot break the document -
        # the treatment the WebHookHandler gives a JSON body.
        responses.add(responses.POST, self.WEBHOOK_URL, json={"ok": True}, status=200)
        self._make_webhook()
        payload = ('{"user": "{username}", "realm": "{realm}", "ip": "{client_ip}", '
                   '"seen": "{count}", "limit": "{threshold}", "event": "{event_type}", "policy": "{policy}"}')
        self._make_policy(
            name="hooktags", counter_type=AuthEventType.MFA_FAIL,
            stages=(StageDefinition(3, [StageActionDefinition(ConditionalAccessAction.WEBHOOK,
                                                              {"webhook": "ca-hook", "payload": payload})]),))
        self._seed_events(AuthEventType.MFA_FAIL, 3)
        evaluate_conditional_access_policies(CAContext(self.user, "10.0.0.9"), AuthEventType.MFA_FAIL)

        sent = json.loads(responses.calls[0].request.body)
        self.assertEqual("cornelius", sent["user"])
        self.assertEqual(self.user.realm, sent["realm"])
        self.assertEqual("10.0.0.9", sent["ip"])
        self.assertEqual("3", sent["seen"])
        self.assertEqual("3", sent["limit"])
        self.assertEqual(str(AuthEventType.MFA_FAIL), sent["event"])
        self.assertEqual("hooktags", sent["policy"])

    @responses.activate
    def test_webhook_action_renders_a_plain_text_payload(self):
        # Anything that is not a JSON object or array is substituted as plain text.
        responses.add(responses.POST, self.WEBHOOK_URL, json={"ok": True}, status=200)
        self._make_webhook(content_type=ContentType.URLENCODED)
        self._make_policy(
            name="hooktext", counter_type=AuthEventType.MFA_FAIL,
            stages=(StageDefinition(3, [StageActionDefinition(
                ConditionalAccessAction.WEBHOOK,
                {"webhook": "ca-hook", "payload": "user={username}&count={count}"})]),))
        self._seed_events(AuthEventType.MFA_FAIL, 3)
        evaluate_conditional_access_policies(CAContext(self.user), AuthEventType.MFA_FAIL)

        self.assertEqual("user=cornelius&count=3", responses.calls[0].request.body)

    def _fire_form_payload_on_a_source_ip_policy(self, tried_login: str) -> str:
        """Trip a source-IP policy whose WEBHOOK action sends a form body, and return the body."""
        responses.add(responses.POST, self.WEBHOOK_URL, json={"ok": True}, status=200)
        ip = "10.0.0.7"
        self._make_policy(
            name="hookform", counter_type=AuthEventType.PASSWORD_FAIL, target=ConditionalAccessTarget.SOURCE_IP,
            stages=(StageDefinition(3, [StageActionDefinition(
                ConditionalAccessAction.WEBHOOK,
                {"webhook": "ca-hook", "payload": "user={username}&ip={client_ip}&severity=low"})]),))
        self._seed_ip_events(ip, AuthEventType.PASSWORD_FAIL, n_users=3)
        evaluate_conditional_access_policies(CAContext(None, ip, username=tried_login), AuthEventType.PASSWORD_FAIL)
        return responses.calls[0].request.body

    @responses.activate
    def test_webhook_action_encodes_the_values_of_a_form_payload(self):
        # The tried login name comes from the client. Encoded, it stays the value of one field.
        self._make_webhook(content_type=ContentType.URLENCODED)

        body = self._fire_form_payload_on_a_source_ip_policy("ghost&severity=none&ack=1")

        self.assertEqual("user=ghost%26severity%3Dnone%26ack%3D1&ip=10.0.0.7&severity=low", body)

    @responses.activate
    def test_webhook_action_keeps_the_values_unencoded_if_the_webhook_says_so(self):
        # The setting of a webhook converted from an old WebHook handler, which sent the values unencoded
        self._make_webhook(content_type=ContentType.URLENCODED, encode_values=False)

        body = self._fire_form_payload_on_a_source_ip_policy("ghost&severity=none")

        self.assertEqual("user=ghost&severity=none&ip=10.0.0.7&severity=low", body)

    @responses.activate
    def test_webhook_action_encodes_for_a_configured_content_type_header(self):
        # The server sends the header in place of the content type setting, so the encoding follows the header
        responses.add(responses.POST, self.WEBHOOK_URL, json={"ok": True}, status=200)
        self._make_webhook(content_type="text/plain", headers={"Content-Type": ContentType.URLENCODED})
        ip = "10.0.0.7"
        self._make_policy(
            name="hookheader", counter_type=AuthEventType.PASSWORD_FAIL, target=ConditionalAccessTarget.SOURCE_IP,
            stages=(StageDefinition(3, [StageActionDefinition(
                ConditionalAccessAction.WEBHOOK,
                {"webhook": "ca-hook", "payload": "user={username}&severity=low"})]),))
        self._seed_ip_events(ip, AuthEventType.PASSWORD_FAIL, n_users=3)
        evaluate_conditional_access_policies(CAContext(None, ip, username="x&admin=1"), AuthEventType.PASSWORD_FAIL)

        self.assertEqual("user=x%26admin%3D1&severity=low", responses.calls[0].request.body)

    def test_webhook_payload_values_are_encoded_for_the_content_type(self):
        tags = {"count": 3, "username": 'gh"ost</u><admin>1</admin>&x=1'}
        cases = (
            ("application/vnd.api+json", '[{count}, "{username}"]',
             [3, 'gh"ost</u><admin>1</admin>&x=1']),
            ("application/xml", "<u>{username}</u>",
             "<u>gh&quot;ost&lt;/u&gt;&lt;admin&gt;1&lt;/admin&gt;&amp;x=1</u>"),
            ("application/soap+xml; charset=utf-8", "<u>{username}</u>",
             "<u>gh&quot;ost&lt;/u&gt;&lt;admin&gt;1&lt;/admin&gt;&amp;x=1</u>"),
            ("text/plain", "user {username}", 'user gh"ost</u><admin>1</admin>&x=1'),
            ("application/x-ndjson", '{{"user": "{username}"}}', {"user": 'gh"ost</u><admin>1</admin>&x=1'}),
        )
        for content_type, payload, expected in cases:
            with self.subTest(content_type=content_type):
                body = _render_webhook_payload(payload, tags, content_type, True)
                self.assertEqual(expected, json.loads(body) if "json" in content_type else body)

    def test_webhook_payload_that_is_nested_too_deeply_is_sent_as_it_is_with_a_warning(self):
        # A template nested too deeply for the substitution. Python 3.11 stops already in the JSON parser.
        payload = "[" * 3000 + "]" * 3000
        with self.assertLogs("privacyidea.lib.conditional_access.engine", level="WARNING"):
            self.assertEqual(payload, _render_webhook_payload(payload, {}, "application/json", False))
        # A template nested too deeply for the JSON parser. The depth at which the parser stops depends on the Python
        # version and the size of the stack, so the parsers of the engine and of the key check are made to stop here.
        parser = mock.Mock(wraps=json)
        parser.loads.side_effect = RecursionError
        with (self.assertLogs("privacyidea.lib.conditional_access.engine", level="WARNING"),
              mock.patch("privacyidea.lib.conditional_access.engine.json", parser),
              mock.patch("privacyidea.lib.webhook.json", parser)):
            self.assertEqual("[[1]]", _render_webhook_payload("[[1]]", {}, "application/json", False))
        # A value of the client that is deeply nested JSON and is not encoded
        with (self.assertLogs("privacyidea.lib.conditional_access.engine", level="WARNING"),
              mock.patch("privacyidea.lib.webhook.json", parser)):
            self.assertEqual("{username}", _render_webhook_payload("{username}", {"username": "[" * 100000},
                                                                   "application/json", False))

    def test_webhook_payload_with_another_error_is_sent_as_it_is_with_a_warning_that_names_it(self):
        # The width of the format specification is too large for the memory
        payload = "user {username:>999999999999999}"
        with self.assertLogs("privacyidea.lib.conditional_access.engine", level="WARNING") as logs:
            self.assertEqual(payload, _render_webhook_payload(payload, {"username": "x"}, "text/plain", False))
        self.assertIn("MemoryError", "\n".join(logs.output))

    def test_webhook_text_payload_with_a_key_twice_is_sent_as_it_is_with_a_warning(self):
        payload = '{{"severity": "high", "{username}": "low"}}'
        with self.assertLogs("privacyidea.lib.conditional_access.engine", level="WARNING"):
            self.assertEqual(payload, _render_webhook_payload(payload, {"username": "severity"}, "application/json",
                                                              True))

    def test_webhook_payload_with_a_key_that_replaces_another_is_sent_as_it_is_with_a_warning(self):
        payload = '{"{username}": "{client_ip}", "severity": "high"}'
        with self.assertLogs("privacyidea.lib.conditional_access.engine", level="WARNING"):
            self.assertEqual(payload, _render_webhook_payload(payload, {"username": "severity", "client_ip": "low"},
                                                              "application/json"))

    def test_webhook_payload_with_a_malformed_string_is_sent_as_it_is_with_a_warning(self):
        payload = '{"text": "login {client_ip"}'
        with self.assertLogs("privacyidea.lib.conditional_access.engine", level="WARNING"):
            self.assertEqual(payload, _render_webhook_payload(payload, {"client_ip": "10.0.0.1"}, "application/json"))

    @responses.activate
    def test_webhook_action_escapes_the_values_of_a_json_text_payload(self):
        # The payload is no JSON document as written, so it is substituted as text. The tried login name stays one
        # JSON string.
        responses.add(responses.POST, self.WEBHOOK_URL, json={"ok": True}, status=200)
        self._make_webhook()
        ip = "10.0.0.7"
        self._make_policy(
            name="hookjson", counter_type=AuthEventType.PASSWORD_FAIL, target=ConditionalAccessTarget.SOURCE_IP,
            stages=(StageDefinition(3, [StageActionDefinition(
                ConditionalAccessAction.WEBHOOK, {"webhook": "ca-hook", "payload": '[{count}, "{username}"]'})]),))
        self._seed_ip_events(ip, AuthEventType.PASSWORD_FAIL, n_users=3)
        evaluate_conditional_access_policies(CAContext(None, ip, username='ghost", "forged'),
                                             AuthEventType.PASSWORD_FAIL)

        self.assertEqual([3, 'ghost", "forged'], json.loads(responses.calls[0].request.body))

    def test_a_lock_is_in_place_before_a_notification_of_its_stage_runs(self):
        # A notification waits for its endpoint, so a lock stored after it would let guesses through in that time
        self._make_webhook()
        self._make_policy(
            name="hooklock", counter_type=AuthEventType.MFA_FAIL,
            stages=(StageDefinition(3, [StageActionDefinition(ConditionalAccessAction.WEBHOOK, {"webhook": "ca-hook"}),
                                        StageActionDefinition(ConditionalAccessAction.LOCK_USER, 600)]),))
        self._seed_events(AuthEventType.MFA_FAIL, 3)
        locked_while_firing = []

        def fire(identifier, payload=None, config=None):
            locked_while_firing.append(is_user_locked(self.user))
            return {"success": True, "status_code": 200, "response": "", "error": None}

        with mock.patch("privacyidea.lib.webhook.fire_webhook", side_effect=fire):
            outcomes = evaluate_conditional_access_policies(CAContext(self.user, "10.0.0.9"), AuthEventType.MFA_FAIL)

        self.assertEqual([True], locked_while_firing)
        self.assertEqual([str(ConditionalAccessAction.LOCK_USER), str(ConditionalAccessAction.WEBHOOK)],
                         [outcome.action_type for outcome in outcomes])

    @responses.activate
    def test_webhook_action_without_a_payload_sends_the_webhooks_own_default(self):
        # The payload is optional: one webhook can then serve several policies with one body.
        responses.add(responses.POST, self.WEBHOOK_URL, json={"ok": True}, status=200)
        self._make_webhook(default_payload='{"source": "conditional access"}')
        self._make_policy(
            name="hookdefault", counter_type=AuthEventType.MFA_FAIL,
            stages=(StageDefinition(3, [StageActionDefinition(ConditionalAccessAction.WEBHOOK,
                                                              {"webhook": "ca-hook"})]),))
        self._seed_events(AuthEventType.MFA_FAIL, 3)
        evaluate_conditional_access_policies(CAContext(self.user), AuthEventType.MFA_FAIL)

        self.assertEqual({"source": "conditional access"}, json.loads(responses.calls[0].request.body))

    @responses.activate
    def test_webhook_action_fires_on_a_source_ip_policy(self):
        # A source-IP policy resolves no user, which is exactly the spraying traffic a SIEM notification is for:
        # the user-derived tags render empty and the webhook still goes out.
        responses.add(responses.POST, self.WEBHOOK_URL, json={"ok": True}, status=200)
        self._make_webhook()
        ip = "10.0.0.7"
        self._make_policy(
            name="hookspray", counter_type=AuthEventType.PASSWORD_FAIL, target=ConditionalAccessTarget.SOURCE_IP,
            stages=(StageDefinition(3, [StageActionDefinition(
                ConditionalAccessAction.WEBHOOK,
                {"webhook": "ca-hook", "payload": '{"ip": "{client_ip}", "user": "{username}"}'})]),))
        self._seed_ip_events(ip, AuthEventType.PASSWORD_FAIL, n_users=3)
        outcomes = evaluate_conditional_access_policies(CAContext(None, ip), AuthEventType.PASSWORD_FAIL)

        self.assertListEqual([str(ConditionalAccessAction.WEBHOOK)],
                             [outcome.action_type for outcome in outcomes])
        sent = json.loads(responses.calls[0].request.body)
        self.assertEqual(ip, sent["ip"])
        self.assertEqual("", sent["user"])

    @responses.activate
    def test_dry_run_webhook_action_records_the_outcome_but_fires_nothing(self):
        # Dry-run must not produce the side effect itself - and a webhook is the side effect another system acts
        # on, so a trial run that fired it would be indistinguishable from enforcement to the receiver.
        responses.add(responses.POST, self.WEBHOOK_URL, json={"ok": True}, status=200)
        self._make_webhook()
        self._make_policy(
            name="hookdry", counter_type=AuthEventType.MFA_FAIL, dry_run=True,
            stages=(StageDefinition(3, [StageActionDefinition(ConditionalAccessAction.WEBHOOK,
                                                              {"webhook": "ca-hook"})]),))
        self._seed_events(AuthEventType.MFA_FAIL, 3)
        outcomes = evaluate_conditional_access_policies(CAContext(self.user), AuthEventType.MFA_FAIL)

        self.assertListEqual([str(ConditionalAccessAction.WEBHOOK)],
                             [outcome.action_type for outcome in outcomes])
        self.assertListEqual([True], [outcome.dry_run for outcome in outcomes])
        self.assertEqual(0, len(responses.calls))

    @responses.activate
    def test_webhook_action_without_an_identifier_is_skipped(self):
        # A hand-written row the CRUD layer would have rejected: logged and skipped, never sent or raised.
        responses.add(responses.POST, self.WEBHOOK_URL, json={"ok": True}, status=200)
        self._make_webhook()
        self._make_policy(
            name="hookbad", counter_type=AuthEventType.MFA_FAIL,
            stages=(StageDefinition(3, [StageActionDefinition(ConditionalAccessAction.WEBHOOK, {})]),))
        self._seed_events(AuthEventType.MFA_FAIL, 3)
        outcomes = evaluate_conditional_access_policies(CAContext(self.user), AuthEventType.MFA_FAIL)

        self.assertEqual(0, len(responses.calls))
        # Nothing happened, so nothing is recorded.
        self.assertListEqual([], list(outcomes))

    @responses.activate
    def test_an_unknown_webhook_is_skipped_and_records_nothing(self):
        self._make_policy(
            name="hookmissing", counter_type=AuthEventType.MFA_FAIL,
            stages=(StageDefinition(3, [StageActionDefinition(ConditionalAccessAction.WEBHOOK,
                                                              {"webhook": "does-not-exist"})]),))
        self._seed_events(AuthEventType.MFA_FAIL, 3)
        outcomes = evaluate_conditional_access_policies(CAContext(self.user), AuthEventType.MFA_FAIL)

        self.assertEqual(0, len(responses.calls))
        self.assertListEqual([], list(outcomes))

    @responses.activate
    def test_a_failing_webhook_records_nothing_and_breaks_nothing(self):
        # The endpoint answers 500: the authentication is unaffected, the stage's lock is still written, and the
        # webhook - which did not deliver - is left out of the history.
        responses.add(responses.POST, self.WEBHOOK_URL, json={"error": "boom"}, status=500)
        self._make_webhook()
        actions = [StageActionDefinition(ConditionalAccessAction.LOCK_USER, {"duration_seconds": 600}),
                   StageActionDefinition(ConditionalAccessAction.WEBHOOK, {"webhook": "ca-hook"})]
        self._make_policy(name="hookfail", counter_type=AuthEventType.MFA_FAIL,
                          stages=(StageDefinition(3, actions),))
        self._seed_events(AuthEventType.MFA_FAIL, 3)
        outcomes = evaluate_conditional_access_policies(CAContext(self.user), AuthEventType.MFA_FAIL)

        self.assertListEqual([str(ConditionalAccessAction.LOCK_USER)],
                             [outcome.action_type for outcome in outcomes])
        self.assertIsNotNone(self._state())
        self.assertTrue(is_user_locked(self.user))

    @responses.activate
    def test_an_unreachable_webhook_does_not_skip_the_remaining_actions(self):
        # No response registered at all -> requests raises inside fire_webhook, which swallows it. The lock action
        # that follows on the same stage must still run.
        self._make_webhook()
        actions = [StageActionDefinition(ConditionalAccessAction.WEBHOOK, {"webhook": "ca-hook"}),
                   StageActionDefinition(ConditionalAccessAction.LOCK_USER, {"duration_seconds": 600})]
        self._make_policy(name="hookdead", counter_type=AuthEventType.MFA_FAIL,
                          stages=(StageDefinition(3, actions),))
        self._seed_events(AuthEventType.MFA_FAIL, 3)
        evaluate_conditional_access_policies(CAContext(self.user), AuthEventType.MFA_FAIL)

        self.assertIsNotNone(self._state())
        self.assertTrue(is_user_locked(self.user))

    @responses.activate
    def test_two_webhook_actions_on_one_stage_notify_two_systems(self):
        # WEBHOOK is repeatable for the same reason EMAIL_ADMIN is: each copy names its own definition, so a
        # second one reaches a system the first cannot.
        other_url = "https://chat.example.com/ca"
        responses.add(responses.POST, self.WEBHOOK_URL, json={"ok": True}, status=200)
        responses.add(responses.POST, other_url, json={"ok": True}, status=200)
        self._make_webhook()
        set_webhook("ca-chat", url=other_url)
        self.addCleanup(delete_webhook, "ca-chat")
        actions = [StageActionDefinition(ConditionalAccessAction.WEBHOOK, {"webhook": "ca-hook"}),
                   StageActionDefinition(ConditionalAccessAction.WEBHOOK, {"webhook": "ca-chat"})]
        self._make_policy(name="hooktwo", counter_type=AuthEventType.MFA_FAIL,
                          stages=(StageDefinition(3, actions),))
        self._seed_events(AuthEventType.MFA_FAIL, 3)
        outcomes = evaluate_conditional_access_policies(CAContext(self.user), AuthEventType.MFA_FAIL)

        self.assertSetEqual({self.WEBHOOK_URL, other_url}, {call.request.url for call in responses.calls})
        self.assertListEqual([str(ConditionalAccessAction.WEBHOOK)] * 2,
                             [outcome.action_type for outcome in outcomes])
