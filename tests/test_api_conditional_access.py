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
End-to-end tests for the conditional-access engine at the
``/validate/check`` view: the pre-check that rejects an already-locked user
before any token logic runs, and the full loop where repeated failures trip a
policy stage and lock the user.
"""
import binascii
from unittest import mock
from datetime import datetime, timedelta, UTC
from typing import TYPE_CHECKING

from flask import Response

from privacyidea.api.lib import conditional_access as ca_gate
from privacyidea.lib.conditional_access import engine as ca_engine
from privacyidea.api.lib.utils import GENERIC_AUTH_FAILURE
from privacyidea.lib.auth import create_db_admin, delete_db_admin
from privacyidea.lib.counter import read as read_counter
from privacyidea.lib.error import Error
from privacyidea.lib.event import delete_event, set_event
from privacyidea.lib.conditional_access.conditions import ConditionOperator, ConditionType
from privacyidea.lib.conditional_access.authentication_event_types import AuthEventType, AuthLogUserRole, CountMode
from privacyidea.lib.conditional_access.authentication_log import (get_authentication_logs,
                                                                   log_authentication_event, PendingAuthEvent,
                                                                   _row_values)
from privacyidea.lib.conditional_access.engine import is_user_locked, is_ip_blocked
from privacyidea.lib.conditional_access.engine import get_user_lock, get_ip_block
from privacyidea.lib.conditional_access.engine import ConditionalAccessAction, ConditionalAccessTarget
from privacyidea.lib.conditional_access.engine import LockSubject
from privacyidea.lib.conditional_access.policy import create_conditional_access_policy, default_error_message
from privacyidea.lib.conditional_access.policy_template import list_conditional_access_policy_templates
from privacyidea.lib.conditional_access.outcome_log import get_outcomes, record_outcomes
from privacyidea.lib.conditional_access.session import get_ca_session
from privacyidea.lib.conditional_access.state import (lock_internal_admin, lock_user,
                                                      unlock_user_by_username)
from privacyidea.lib.fido2.policy_action import FIDO2PolicyAction
from privacyidea.lib.policies.actions import PolicyAction
from privacyidea.lib.policy import SCOPE, AUTHORIZED, set_policy, delete_policy
from privacyidea.lib.realm import get_default_realm
from privacyidea.lib.smtpserver import add_smtpserver, delete_smtpserver
from privacyidea.lib.challenge import get_challenges, delete_challenges
from privacyidea.lib.clients import create_client, update_client, delete_client
from privacyidea.lib.remembered_device import create_remembered_device, user_identity, PERSISTENT_COOKIE_NAME
from privacyidea.lib.applications.offline import REFILLTOKEN_LENGTH
from privacyidea.lib.machine import attach_token
from privacyidea.lib.machineresolver import save_resolver as save_machine_resolver
from privacyidea.lib.token import init_token, remove_token, get_tokens, get_one_token, revoke_token
from privacyidea.lib.tokens.HMAC import HmacOtp
from privacyidea.lib.user import User
from privacyidea.lib.utils import AUTH_RESPONSE
from privacyidea.models import db, Challenge, ConditionalAccessOutcome
from privacyidea.models.authentication_log import AuthenticationLog
from privacyidea.models.authentication_log_reason import AuthenticationLogReason
from privacyidea.models.authentication_log_token import AuthenticationLogToken
from privacyidea.models.conditional_access_policy import (BlockList, ConditionalAccessPolicy,
                                                          ConditionalAccessPolicyCondition,
                                                          ConditionalAccessPolicyCounterType,
                                                          ConditionalAccessPolicyStage,
                                                          ConditionalAccessStageAction, UserLockState)
from privacyidea.models.utils import utc_now
from . import smtpmock
from .authlog_utils import assert_authentication_log, assert_authentication_log_entry
from .api_validate_common import HOSTSFILE
from .base import MyApiTestCase, skip_unless_admin_lookup_folds_case
from .conditional_access_base import BLOCKED_IP, DENIED_IP, ConditionalAccessApiTestCase


def _rows_since(before: int) -> list[str]:
    """
    The event types of the authentication-log rows written since there were *before* of them, in order.

    A conditional-access rejection classifies the request it turned away (USER_LOCKED / IP_BLOCKED / ACCESS_DENIED),
    which is what these tests assert on: the row is the only place an admin can filter for the reason, since the
    request is refused before anything else logs an outcome for it.

    Used where a test's earlier phases make the *whole* log tedious to restate; where the full log is short and
    knowable, :func:`~tests.authlog_utils.assert_authentication_log` is the better tool - it pins the complete ordered
    list plus attempt_id chaining, and pairs with
    :func:`~tests.authlog_utils.assert_authentication_log_entry`, which asserts every column of a row (so the columns
    a rejection must *not* carry are proven empty).
    """
    return [entry.event_type for entry in get_authentication_logs()[before:]]


def _rewrite_realm_by_request_mangler(event_name: str, named_realm: str, rewritten_realm: str) -> int:
    """
    Configure a RequestMangler pre-handler on *event_name* that rewrites the realm *named_realm* to *rewritten_realm*
    and replaces the user of the request with the one in the rewritten realm (``reset_user``). Returns its id.
    """
    return set_event(f"rewrite_{named_realm}", event=[event_name], handlermodule="RequestMangler", action="set",
                     position="pre", conditions={},
                     options={"parameter": "realm", "value": rewritten_realm, "match_parameter": "realm",
                              "match_pattern": named_realm, "reset_user": "1"})


def _rewrite_serial_by_request_mangler(event_name: str, named_serial: str, rewritten_serial: str) -> int:
    """
    Configure a RequestMangler pre-handler on *event_name* that rewrites the serial *named_serial* to
    *rewritten_serial*, leaving ``request.User`` as it is. Returns its id.
    """
    return set_event(f"rewrite_{named_serial}", event=[event_name], handlermodule="RequestMangler", action="set",
                     position="pre", conditions={},
                     options={"parameter": "serial", "value": rewritten_serial, "match_parameter": "serial",
                              "match_pattern": named_serial})


# The type checker treats _ContractHost as the fixture class, so self.user, self._lock_user_for, self.assertEqual
# and the rest resolve; at runtime the base is plain object, because a TestCase base here would be collected and
# run, raising NotImplementedError from the abstract hooks.
if TYPE_CHECKING:
    _ContractHost = ConditionalAccessApiTestCase
else:
    _ContractHost = object


class _GateContract(_ContractHost):
    """
    The conditional-access gate contract every guarded endpoint has to keep, written once and discovered on each
    concrete subclass below so it runs against all of them.

    The gate's whole design is that every endpoint *decides* identically - :func:`_evaluate_rejection` is the
    decision, wherever it is reached from - and differs only in how a rejection reaches the client. So the decision,
    the wording it carries and the records it leaves are asserted here, and what a refusal *looks like* is the one
    thing a subclass supplies, through :meth:`_assert_refused`. Each endpoint derives that from its own
    :class:`~privacyidea.api.lib.conditional_access.RejectionShape`, which is where the differences are declared:
    the value, the response id (and so whether a ``result.authentication`` verdict exists at all), whether an
    ordinary failure here says anything in words, and the fields every answer carries.

    This half needs no user: it is the source-IP block and the stateless decision, which refuse a request before
    anyone is resolved. :class:`_UserGateContract` adds the half that gates on an identity, and every endpoint but
    ``/validate/initialize`` - which authenticates nobody - mixes in both.

    A plain mixin, not a TestCase, so it is not collected on its own.
    """

    #: The request path the authentication-log row must name.
    endpoint_path: str
    #: The route the audit log names in the action of the request, if it differs from the request path, like
    #: ``/ttype/<ttype>`` for ``/ttype/push``.
    audit_route: str | None = None

    @property
    def audit_action_filter(self) -> str:
        """The filter for the audit entry of a request to this endpoint."""
        return f"*{self.audit_route or self.endpoint_path}*"

    @property
    def log_user(self) -> User | None:
        """The identity the row of a refusal names: the test user, except at ``/validate/initialize``, which asks
        for a challenge before anybody is named and overrides this with ``None``."""
        return self.user

    def _authenticate(self, remote_addr: str | None = None) -> Response:
        """Dispatch a request that succeeds unless conditional access refuses it, from *remote_addr* if given."""
        raise NotImplementedError

    def _assert_succeeded(self, response: Response) -> None:
        """Assert the request was let through and answered on its own merits."""
        raise NotImplementedError

    def _assert_refused(self, response: Response, message: str | None = None) -> None:
        """
        Assert *response* is this endpoint's rejection, saying exactly *message*.

        *message* ``None`` means a silent refusal, which is not the same as a wordless one: on ``/validate/*``
        every failure carries a message, so a silent rejection carries the generic failure to have one too, while
        at ``/ttype/push`` and ``/validate/remember_device`` it says nothing at all.
        """
        raise NotImplementedError

    # --- a blocked source IP ---------------------------------------------------

    def test_a_blocked_source_ip_is_refused(self):
        self._block_ip_for(BLOCKED_IP)
        self._assert_refused(self._authenticate(remote_addr=BLOCKED_IP))

    def test_a_permanently_blocked_source_ip_is_refused(self):
        self._block_ip(BLOCKED_IP, None)
        self._assert_refused(self._authenticate(remote_addr=BLOCKED_IP))

    def test_an_expired_block_does_not_refuse(self):
        self._block_ip(BLOCKED_IP, utc_now() - timedelta(seconds=10))
        self._assert_succeeded(self._authenticate(remote_addr=BLOCKED_IP))
        # The pre-check clears the stale row as it reads it, rather than leaving it for the bulk purge command.
        self.assertIsNone(self._block_state(BLOCKED_IP))

    def test_a_block_on_another_address_does_not_refuse(self):
        # The block is keyed on the address, so the same request from anywhere else is untouched - which is what
        # makes the refusals above provably the block rather than the request.
        self._block_ip_for(BLOCKED_IP)
        self._assert_succeeded(self._authenticate())

    def test_a_blocked_address_is_silent_by_default(self):
        # Nothing is volunteered: with no wording configured a blocked address is refused exactly as an ordinary
        # failure here is answered, down to the fields this endpoint does and does not carry.
        self._block_ip_for(BLOCKED_IP)
        self._assert_refused(self._authenticate(remote_addr=BLOCKED_IP), message=None)

    def test_a_configured_block_message_is_surfaced_with_the_remaining_time(self):
        self._block_ip_for(BLOCKED_IP, error_message="Blocked. Try again in about {duration}.")
        self._assert_refused(self._authenticate(remote_addr=BLOCKED_IP),
                             message="Blocked. Try again in about 10 minute(s).")

    def test_the_policy_describes_a_block_whose_stage_did_not(self):
        # show_default_ca_error_message is the simplified form of writing the standard wording onto every stage,
        # so a restriction carrying none of its own is still described.
        self._block_ip_for(BLOCKED_IP)
        set_policy(name="ca_show", scope=SCOPE.CONDITIONAL_ACCESS,
                   action=f"{PolicyAction.SHOW_DEFAULT_CA_ERROR_MESSAGE}")
        try:
            expected = str(default_error_message(ConditionalAccessAction.BLOCK_IP)).replace(
                "{duration}", "10 minute(s)")
            self._assert_refused(self._authenticate(remote_addr=BLOCKED_IP), message=expected)
        finally:
            delete_policy("ca_show")

    def test_a_refused_address_is_classified_in_the_authentication_log(self):
        # The row is the only place an admin can filter for the reason: the request is turned away before anything
        # else logs an outcome for it.
        self._block_ip_for(BLOCKED_IP)
        self._authenticate(remote_addr=BLOCKED_IP)
        entries = assert_authentication_log([AuthEventType.IP_BLOCKED])
        assert_authentication_log_entry(entries[AuthEventType.IP_BLOCKED], user=self.log_user,
                                        source_ip=BLOCKED_IP, peer_ip=BLOCKED_IP,
                                        source_ip_source="REMOTE_ADDR", endpoint=self.endpoint_path)

    def test_a_refusal_is_audited_as_the_failed_authentication_it_is(self):
        self._block_ip_for(BLOCKED_IP)
        self._authenticate(remote_addr=BLOCKED_IP)
        entry = self.find_most_recent_audit_entry(action=self.audit_action_filter)
        self.assertEqual(0, entry["success"], entry)
        self.assertEqual(AUTH_RESPONSE.REJECT, entry["authentication"], entry)
        # Unlike the response, which says only what an admin configured, the entry names the reason - this is
        # where an admin sees it. Asserted as a prefix because /auth's error handler appends its own note to the
        # reason the gate wrote, which is why the gate does not write it a second time on the way out.
        self.assertTrue(entry["info"].startswith("Rejected: source IP is temporarily blocked"), entry)

    # --- a stateless DENY decision ---------------------------------------------
    # Keyed on the source IP so the decision applies wherever this contract runs, including the endpoint that
    # authenticates nobody. The requests come from DENIED_IP because a never-block address is exempt from an IP
    # DENY exactly as it is from a BLOCK_IP, and the test client is otherwise loopback.

    def test_a_deny_decision_refuses(self):
        # Threshold 0 is the standing decision: it is met by every request, so it refuses without any history.
        self._make_decision_policy(name="ca_deny", counter_type=AuthEventType.PIN_FAIL, threshold=0,
                                   action=ConditionalAccessAction.DENY,
                                   target=ConditionalAccessTarget.SOURCE_IP)
        self._assert_refused(self._authenticate(remote_addr=DENIED_IP))

    def test_a_deny_decision_is_silent_by_default(self):
        self._make_decision_policy(name="ca_deny", counter_type=AuthEventType.PIN_FAIL, threshold=0,
                                   action=ConditionalAccessAction.DENY,
                                   target=ConditionalAccessTarget.SOURCE_IP)
        self._assert_refused(self._authenticate(remote_addr=DENIED_IP), message=None)

    def test_a_configured_deny_message_is_surfaced(self):
        # No {duration} tag: a DENY leaves no restriction behind, so there is no remaining time to substitute.
        self._make_decision_policy(name="ca_deny", counter_type=AuthEventType.PIN_FAIL, threshold=0,
                                   action=ConditionalAccessAction.DENY, error_message="Access has been denied.",
                                   target=ConditionalAccessTarget.SOURCE_IP)
        self._assert_refused(self._authenticate(remote_addr=DENIED_IP), message="Access has been denied.")

    def test_a_deny_decision_is_classified_in_the_authentication_log(self):
        self._make_decision_policy(name="ca_deny", counter_type=AuthEventType.PIN_FAIL, threshold=0,
                                   action=ConditionalAccessAction.DENY,
                                   target=ConditionalAccessTarget.SOURCE_IP)
        self._authenticate(remote_addr=DENIED_IP)
        entries = assert_authentication_log([AuthEventType.ACCESS_DENIED])
        self.assertEqual(self.endpoint_path, entries[AuthEventType.ACCESS_DENIED].endpoint)

    def test_a_deny_decision_persists_nothing_to_lift(self):
        self._make_decision_policy(name="ca_deny", counter_type=AuthEventType.PIN_FAIL, threshold=0,
                                   action=ConditionalAccessAction.DENY,
                                   target=ConditionalAccessTarget.SOURCE_IP)
        self._authenticate(remote_addr=DENIED_IP)
        self.assertEqual(0, db.session.query(UserLockState).count())
        self.assertEqual(0, db.session.query(BlockList).count())

    def test_a_blocked_address_is_checked_before_a_deny_decision(self):
        # The pre-checks run in a fixed order - the persistent restrictions first, then the stateless decision -
        # so the block is what the refusal is about, and the wording says so.
        self._block_ip_for(BLOCKED_IP, error_message="MSG-BLOCK")
        self._make_decision_policy(name="ca_deny", counter_type=AuthEventType.PIN_FAIL, threshold=0,
                                   action=ConditionalAccessAction.DENY, error_message="MSG-DENY",
                                   target=ConditionalAccessTarget.SOURCE_IP)
        self._assert_refused(self._authenticate(remote_addr=BLOCKED_IP), message="MSG-BLOCK")


class _UserGateContract(_ContractHost):
    """
    The half of the gate contract that gates on a resolved identity, mixed in by every endpoint that authenticates
    somebody. ``/validate/initialize`` asks for a challenge before anyone is named, so it keeps only
    :class:`_GateContract`.
    """

    def test_a_locked_user_is_refused(self):
        self._lock_user_for()
        self._assert_refused(self._authenticate())

    def test_a_permanently_locked_user_is_refused(self):
        self._lock_user(None)
        self._assert_refused(self._authenticate())

    def test_an_expired_lock_does_not_refuse(self):
        self._lock_user(utc_now() - timedelta(seconds=10))
        self._assert_succeeded(self._authenticate())
        # Cleared on the way through, as an expired block is.
        self.assertIsNone(self._state())

    def test_a_lock_is_silent_by_default(self):
        self._lock_user_for()
        self._assert_refused(self._authenticate(), message=None)

    def test_a_configured_lock_message_is_surfaced_with_the_remaining_time(self):
        self._lock_user_for(error_message="Locked. Try again in about {duration}.")
        self._assert_refused(self._authenticate(), message="Locked. Try again in about 10 minute(s).")

    def test_a_permanent_lock_is_described_without_a_countdown(self):
        # Wording written for a lock that does not expire: there is no remaining time to offer.
        self._lock_user(None, error_message="Your account is locked. Please contact your administrator.")
        self._assert_refused(self._authenticate(),
                             message="Your account is locked. Please contact your administrator.")

    def test_the_policy_describes_a_lock_whose_stage_did_not(self):
        self._lock_user_for()
        set_policy(name="ca_show", scope=SCOPE.CONDITIONAL_ACCESS,
                   action=f"{PolicyAction.SHOW_DEFAULT_CA_ERROR_MESSAGE}")
        try:
            expected = str(default_error_message(ConditionalAccessAction.LOCK_USER)).replace(
                "{duration}", "10 minute(s)")
            self._assert_refused(self._authenticate(), message=expected)
        finally:
            delete_policy("ca_show")

    def test_a_refused_user_is_audited_with_the_reason(self):
        self._lock_user_for()
        self._authenticate()
        entry = self.find_most_recent_audit_entry(action=self.audit_action_filter)
        self.assertEqual(0, entry["success"], entry)
        self.assertTrue(entry["info"].startswith("Rejected: account is temporarily locked"), entry)

    def test_a_refused_user_is_classified_in_the_authentication_log(self):
        self._lock_user_for()
        self._authenticate()
        entries = assert_authentication_log([AuthEventType.USER_LOCKED])
        assert_authentication_log_entry(entries[AuthEventType.USER_LOCKED], user=self.log_user,
                                        endpoint=self.endpoint_path)

    # --- precedence and the wording when more than one restriction is in force ---

    def test_a_lock_is_checked_before_a_block(self):
        self._lock_user_for(error_message="MSG-LOCK")
        self._block_ip_for(BLOCKED_IP, error_message="MSG-BLOCK")
        self._authenticate(remote_addr=BLOCKED_IP)
        # The lock binds, so that is what the row says - both are reported in words, but one classifies the request.
        assert_authentication_log([AuthEventType.USER_LOCKED])

    def test_a_locked_user_is_checked_before_a_deny_decision(self):
        self._lock_user_for(error_message="MSG-LOCK")
        self._make_decision_policy(name="ca_deny", counter_type=AuthEventType.PIN_FAIL, threshold=0,
                                   action=ConditionalAccessAction.DENY, error_message="MSG-DENY",
                                   target=ConditionalAccessTarget.SOURCE_IP)
        self._assert_refused(self._authenticate(remote_addr=DENIED_IP), message="MSG-LOCK")

    def test_both_restrictions_in_force_are_reported(self):
        # An account lock and an address block are independent facts, resolved differently, so telling the user
        # about one would leave them to discover the other by failing again.
        self._lock_user_for(error_message="MSG-LOCK")
        self._block_ip_for(BLOCKED_IP, error_message="MSG-BLOCK")
        self._assert_refused(self._authenticate(remote_addr=BLOCKED_IP), message="MSG-LOCK MSG-BLOCK")

    def test_the_same_message_on_both_restrictions_is_said_once(self):
        self._lock_user_for(error_message="MSG-SAME")
        self._block_ip_for(BLOCKED_IP, error_message="MSG-SAME")
        self._assert_refused(self._authenticate(remote_addr=BLOCKED_IP), message="MSG-SAME")

    def test_a_permanent_block_is_reported_before_a_timed_lock(self):
        # The one that does not lift leads, since a countdown offered first would be misleading about the other.
        self._lock_user_for(error_message="MSG-LOCK")
        self._block_ip(BLOCKED_IP, None, error_message="MSG-BLOCK")
        self._assert_refused(self._authenticate(remote_addr=BLOCKED_IP), message="MSG-BLOCK MSG-LOCK")

    def test_a_permanent_lock_is_reported_before_a_timed_block(self):
        self._lock_user(None, error_message="MSG-LOCK")
        self._block_ip_for(BLOCKED_IP, error_message="MSG-BLOCK")
        self._assert_refused(self._authenticate(remote_addr=BLOCKED_IP), message="MSG-LOCK MSG-BLOCK")


class _PostResponseGateContract(_ContractHost):
    """
    The other half of the gate, asserted on every endpoint that reaches it: what happens on the request that *trips*
    a restriction rather than the ones refused afterwards.

    Three things each gate has to wire for itself, so an endpoint can silently differ on any of them:

    * the event this endpoint logs reaches the engine at all, and a policy counting it writes a restriction. The
      type differs per endpoint - a wrong OTP at ``/validate/check``, a wrong password at ``/auth``, a replayed
      cookie at ``/validate/remember_device`` - so each declares its own through :attr:`counted_event_type`;
    * the tripping request keeps its own answer. The restriction applies from the *next* request, so a lock written
      at the end of a request says nothing on it - which is what makes a silent lock undetectable at the moment it
      trips, rather than only afterwards;
    * the gate is re-checked when a pre-event handler replaces the user mid-request, so every identity the request
      acts for is one the gate has seen. Wired by setting ``gate_check`` on the context, which only the two decorator
      gates do, so an endpoint that fires no handlers says so with :attr:`event_name` ``None``.
    """

    #: The event a policy here counts, i.e. what :meth:`_trip` makes this endpoint log. Not always a failure: at
    #: ``/validate/triggerchallenge`` and ``/ttype/push`` the counted event is a *successful* request - a challenge
    #: handed out, an answer approved - which is what a rate limit on those endpoints is written against, there
    #: being no wrong credential to count instead.
    counted_event_type: AuthEventType

    #: How many such requests the full-loop test makes. Two, so a threshold can be seen not to fire early - except
    #: where staging a second one is impossible, which a subclass says by lowering this to one.
    requests_to_trip: int = 2

    #: The name this endpoint fires pre-event handlers under, or ``None`` where it has no ``@event`` decorator at
    #: all - ``/validate/initialize`` and ``/validate/remember_device``, where no handler can rewrite the user
    #: mid-request and the question does not arise.
    event_name: str | None = None


    def _trip(self) -> Response:
        """Dispatch a request that logs :attr:`counted_event_type`, i.e. the one a policy here counts."""
        raise NotImplementedError

    def _assert_own_answer(self, response: Response) -> None:
        """Assert *response* is what :meth:`_trip`'s request gets on its own merits, before the restriction it may
        have written applies to anything. A failure on most endpoints, a success on the two whose counted event is
        one - which is exactly what would go unnoticed if the answer were left unasserted."""
        raise NotImplementedError

    def test_the_events_this_endpoint_logs_reach_the_engine(self):
        # The full loop over the real endpoint: its own events are counted, the threshold is met, and the
        # restriction the policy asks for is written.
        self._make_lock_policy(counter_type=self.counted_event_type, threshold=self.requests_to_trip, duration=600)
        for remaining in range(self.requests_to_trip - 1, -1, -1):
            # Asserted every time: a request that stopped doing what it is here to do would otherwise still count,
            # and the loop would pass on the wrong events entirely.
            self._assert_own_answer(self._trip())
            if remaining:
                self.assertFalse(is_user_locked(self.user), "locked below the threshold")
        self.assertTrue(is_user_locked(self.user), f"{self.counted_event_type} did not reach the engine")

    def test_the_request_that_trips_a_lock_still_gets_its_own_answer(self):
        # A restriction applies from the next request, so the one that wrote it is answered as what it was - a
        # success where the counted event is one. With wording configured the point is sharper: that wording is
        # said by the pre-check on the requests after this one, and never on this one.
        self._make_lock_policy(counter_type=self.counted_event_type, threshold=1, duration=600,
                               error_message="Locked. Try again in about {duration}.")
        tripping = self._trip()
        self.assertTrue(is_user_locked(self.user))
        self._assert_own_answer(tripping)
        self._assert_refused(self._authenticate(), message="Locked. Try again in about 10 minute(s).")
        self.assertNotIn("Locked. Try again", str(tripping.get_data(as_text=True)), tripping.data)

    def test_the_gate_is_rechecked_for_a_user_a_pre_event_handler_rewrites_to(self):
        # The gates sit above the pre-policies and the event handlers, so nothing runs for a locked user before the
        # request is refused - but a handler can replace the user afterwards, and every identity the request then
        # acts for has to be one the gate has seen. Each gate wires that re-check itself by setting gate_check, so
        # each endpoint needs its own proof it did.
        if self.event_name is None:
            self.skipTest(f"{self.endpoint_path} fires no pre-event handlers, so no rewrite can reach it")
        self.setUp_user_realm2()
        # Nothing restricts the identity the request names; the handler rewrites it to the locked one.
        self.addCleanup(delete_event,
                        _rewrite_realm_by_request_mangler(self.event_name, self.realm2, self.realm1))
        self._lock_user_for(error_message="MSG-REWRITTEN")
        self._assert_refused(self._authenticate_as_realm2(), message="MSG-REWRITTEN")

    def _authenticate_as_realm2(self) -> Response:
        """The same request, naming realm2 - the identity a RequestMangler rewrites to the restricted one."""
        raise NotImplementedError


class _SerialRewriteGateContract(_ContractHost):
    """
    The gate re-check on an endpoint that resolves the token owner from the serial. A pre-event handler that rewrites
    the serial changes who the request is for without touching ``request.User``, so the re-check has to follow the
    identity the gate resolves rather than the request's user.
    """

    #: The serial of the test user's token, which the handler rewrites the named serial to.
    serial: str
    event_name: str

    def _authenticate_with_serial(self, serial: str) -> Response:
        """The request this endpoint authenticates by serial, naming *serial* and no user."""
        raise NotImplementedError

    def test_the_gate_is_rechecked_for_a_serial_a_pre_event_handler_rewrites_to(self):
        # The named serial belongs to no token, so the gate lets the request through; the handler then points it at
        # the locked user's token.
        self.addCleanup(delete_event,
                        _rewrite_serial_by_request_mangler(self.event_name, "CA_GATE_NAMED", self.serial))
        self._lock_user_for(error_message="MSG-REWRITTEN")
        self._assert_refused(self._authenticate_with_serial("CA_GATE_NAMED"), message="MSG-REWRITTEN")


class ValidateCheckGateTestCase(_GateContract, _UserGateContract, _PostResponseGateContract,
                               _SerialRewriteGateContract, ConditionalAccessApiTestCase):
    """The gate contract over ``/validate/check``, the machine-facing authentication."""

    counted_event_type = AuthEventType.MFA_FAIL
    event_name = "validate_check"

    def _assert_own_answer(self, response: Response) -> None:
        """An ordinary failed authentication: the OTP was wrong, which is the whole reason it counted."""
        self.assertEqual(200, response.status_code, response)
        self.assertIs(False, response.json["result"]["value"], response.json)

    def _trip(self) -> Response:
        """The right PIN with a wrong OTP, which is this endpoint's MFA_FAIL."""
        with self.app.test_request_context('/validate/check', method='POST',
                                           data={"user": self.username, "pass": "pin000000"}):
            return self.app.full_dispatch_request()

    def _authenticate_as_realm2(self) -> Response:
        with self.app.test_request_context('/validate/check', method='POST',
                                           data={"user": self.username, "realm": self.realm2,
                                                 "pass": "pin755224"}):
            return self.app.full_dispatch_request()

    endpoint_path = "/validate/check"
    serial = "CA_HOTP"

    def setUp(self) -> None:
        super().setUp()
        init_token({"serial": self.serial, "type": "hotp", "otpkey": self.otpkey, "pin": "pin"}, user=self.user)

    def tearDown(self) -> None:
        if get_tokens(serial=self.serial):
            remove_token(self.serial)
        super().tearDown()

    def _authenticate(self, remote_addr: str | None = None) -> Response:
        # The OTP is consumed on success, so a test that needs to succeed twice sends the next one itself; every
        # contract test needs at most one.
        kwargs = {"environ_base": {"REMOTE_ADDR": remote_addr}} if remote_addr else {}
        with self.app.test_request_context('/validate/check', method='POST',
                                           data={"user": self.username, "pass": "pin755224"}, **kwargs):
            return self.app.full_dispatch_request()

    def _authenticate_with_serial(self, serial: str) -> Response:
        with self.app.test_request_context('/validate/check', method='POST',
                                           data={"serial": serial, "pass": "pin755224"}):
            return self.app.full_dispatch_request()

    def _assert_succeeded(self, response: Response) -> None:
        self.assertEqual(200, response.status_code, response)
        self.assertTrue(response.json["result"]["value"], response.json)
        # The verdict too, not just the value: it is the field a rejection flips to REJECT, so a test that only
        # read the value would not notice a "success" that still reported itself as refused.
        self.assertEqual(AUTH_RESPONSE.ACCEPT, response.json["result"]["authentication"], response.json)

    def _assert_refused(self, response: Response, message: str | None = None) -> None:
        self.assertEqual(200, response.status_code, response)
        body = response.json
        self.assertTrue(body["result"]["status"], body)
        # `is False`, not falsy: this endpoint answers a refusal with the boolean its callers read.
        self.assertIs(False, body["result"]["value"], body)
        self.assertEqual(AUTH_RESPONSE.REJECT, body["result"]["authentication"], body)
        # Every failure here carries a message, so a silent rejection carries the generic failure to have one too -
        # and nothing beyond it, an emptier detail being a tell in itself.
        self.assertSetEqual({"message", "threadid"}, set(body["detail"]), body)
        self.assertEqual(message or str(GENERIC_AUTH_FAILURE), body["detail"]["message"], body)

    def _check(self, data: dict, remote_addr: str | None = None, headers: dict | None = None) -> dict:
        kwargs = {"environ_base": {"REMOTE_ADDR": remote_addr}} if remote_addr else {}
        if headers:
            kwargs["headers"] = headers
        with self.app.test_request_context('/validate/check', method='POST', data=data, **kwargs):
            response = self.app.full_dispatch_request()
            self.assertEqual(200, response.status_code, response)
            return response.json

    def _failcount(self) -> int:
        return get_tokens(serial=self.serial)[0].token.failcount

    def test_locked_user_rejected_without_token_logic(self):
        # Confirm the credentials are valid before locking, so the rejection below is provably the conditional-access
        # lock and not a bad OTP.
        body = self._check({"user": "cornelius", "pass": "pin755224"})
        self.assertTrue(body["result"]["value"], body)

        # mock a user lock
        self._lock_user(utc_now() + timedelta(seconds=600))
        self.assertEqual(0, self._failcount())

        # The very same request is now rejected while the user is locked.
        body = self._check({"user": "cornelius", "pass": "pin755224"})
        self.assertTrue(body["result"]["status"], body)
        self.assertFalse(body["result"]["value"], body)
        # Generic response: the detail says what any failed authentication says and nothing more. This is the
        # shape a rejection has, and the one a stage tripped mid-request has to match (see
        # test_a_challenge_that_trips_a_lock_is_refused_like_any_other_request).
        self.assertSetEqual({"message", "threadid"}, set(body["detail"]), body)
        self.assertEqual(str(GENERIC_AUTH_FAILURE), body["detail"]["message"], body)
        # No token logic ran: the fail counter did not move and no valid OTP was consumed.
        self.assertEqual(0, self._failcount())
        # The rejection is what classifies this request: no token logic ran, so nothing else would log an outcome.
        entries = assert_authentication_log([AuthEventType.LOGIN_SUCCESS, AuthEventType.USER_LOCKED],
                                            same_attempt=False)
        # Every other column is asserted empty - no serial, no client label, no other_info - since a rejection row
        # carries nothing else and the lock's own outcome already records the expiry.
        assert_authentication_log_entry(entries[AuthEventType.USER_LOCKED], user=self.user, endpoint='/validate/check')

    def test_the_audit_entry_reads_as_the_failed_authentication_it_is(self):
        # The audit log is where an admin sees the whole reason, so a rejection has to be findable there by the
        # filters every other failed authentication answers to - "authentication" above all, whose value is normally
        # read off the response the endpoint built, and a rejected request never reaches its endpoint.
        self._lock_user(utc_now() + timedelta(seconds=600))
        self._check({"user": "cornelius", "pass": "pin755224"})
        entry = self.find_most_recent_audit_entry(action="*/validate/check")
        self.assertEqual(AUTH_RESPONSE.REJECT, entry["authentication"], entry)
        self.assertEqual(0, entry["success"], entry)
        # Unlike the response, which says only what an admin configured, the entry names the reason - and both
        # restrictions in force, not just the binding one.
        self.assertTrue(entry["info"].startswith("Rejected: account is temporarily locked"), entry)
        self.assertEqual("cornelius", entry["user"], entry)
        self.assertEqual(self.realm1, entry["realm"], entry)

    def test_the_audit_entry_names_the_identity_the_gate_decided_on(self):
        # A serial-only request carries no user parameter, so before_request logs nobody; the gate resolves the
        # token owner to decide (see get_request_identity) and the entry has to name the one it refused,
        # or the rejection is unattributable.
        self._lock_user(utc_now() + timedelta(seconds=600))
        with self.app.test_request_context('/validate/check', method='POST',
                                           data={"serial": self.serial, "pass": "pin755224"}):
            self.assertEqual(200, self.app.full_dispatch_request().status_code)
        entry = self.find_most_recent_audit_entry(action="*/validate/check")
        self.assertEqual("cornelius", entry["user"], entry)
        self.assertEqual(self.realm1, entry["realm"], entry)
        self.assertEqual(self.resolvername1, entry["resolver"], entry)

    def test_the_request_that_trips_the_lock_is_answered_as_if_it_had_not(self):
        # The whole rule in one test: the request that writes the lock keeps the answer it had coming, and the
        # lock speaks from the next request onwards. So the wording appears one request later than the write,
        # and a silent lock is undetectable at the moment it trips.
        self._make_lock_policy(counter_type=AuthEventType.PIN_FAIL, threshold=2, duration=600,
                               error_message="Locked. Try again in about {duration}.")
        first = self._check({"user": "cornelius", "pass": "wrongpin123456"})
        self.assertFalse(first["result"]["value"], first)
        # Below the threshold nothing has happened yet, so the ordinary token failure stands.
        self.assertEqual("wrong otp pin", first["detail"]["message"], first)

        tripping = self._check({"user": "cornelius", "pass": "wrongpin123456"})
        self.assertTrue(is_user_locked(self.user))
        # Indistinguishable from the request before it, though it just locked the account.
        self.assertFalse(tripping["result"]["value"], tripping)
        self.assertEqual("wrong otp pin", tripping["detail"]["message"], tripping)
        self.assertEqual(AUTH_RESPONSE.REJECT, first["result"]["authentication"], first)

        # Only now is the lock in force for the pre-check, and only now is it reported.
        refused = self._check({"user": "cornelius", "pass": "wrongpin123456"})
        self.assertFalse(refused["result"]["value"], refused)
        self.assertEqual("Locked. Try again in about 10 minute(s).", refused["detail"]["message"], refused)

    def test_the_challenge_row_is_left_alone_by_the_rejection(self):
        # Withdrawing the challenge from the response is not invalidating it: conditional access does not reach
        # into the challenge itself, it simply never tells the client about it, and the row expires unanswered.
        set_policy(name="ca_chalresp", scope=SCOPE.AUTH,
                   action=f"{PolicyAction.CHALLENGERESPONSE}=hotp")
        self._make_lock_policy(counter_type=AuthEventType.CHALLENGE_TRIGGERED, threshold=1, duration=600,
                               error_message="Locked.")
        try:
            self._check({"user": "cornelius", "pass": "pin"})
        finally:
            delete_policy("ca_chalresp")
        # get_challenges(serial=...), not a count on the Challenge table: with PI_REDIS_CACHE_CHALLENGES the
        # challenge lives in Redis and the table is empty, so a table count would "prove" the row was deleted on
        # every run. Keyed by serial because the cache cannot enumerate.
        self.assertEqual(1, len(get_challenges(serial=self.serial)))

    def test_a_challenge_from_before_the_lock_is_refused_when_it_is_answered(self):
        # A challenge handed out below the threshold stays answerable, and the answer is what meets the lock:
        # the pre-check refuses it with the same wording, so nothing is lost by not repeating it earlier.
        set_policy(name="ca_chalresp", scope=SCOPE.AUTH,
                   action=f"{PolicyAction.CHALLENGERESPONSE}=hotp")
        self._make_lock_policy(counter_type=AuthEventType.CHALLENGE_TRIGGERED, threshold=2, duration=600,
                               error_message="Locked. Try again in about {duration}.")
        try:
            # Below the threshold: an ordinary challenge, untouched.
            triggered = self._check({"user": "cornelius", "pass": "pin"})
            transaction_id = triggered["detail"]["transaction_id"]
            self.assertEqual(AUTH_RESPONSE.CHALLENGE, triggered["result"]["authentication"], triggered)
            self.assertFalse(is_user_locked(self.user))
            # A second trigger reaches it and writes the lock.
            self._check({"user": "cornelius", "pass": "pin"})
            self.assertTrue(is_user_locked(self.user))
            answered = self._check({"user": "cornelius", "pass": "755224", "transaction_id": transaction_id})
        finally:
            delete_policy("ca_chalresp")
        self.assertFalse(answered["result"]["value"], answered)
        self.assertEqual("Locked. Try again in about 10 minute(s).", answered["detail"]["message"], answered)

    def test_the_other_restriction_is_recorded_on_the_row(self):
        # The log records one event_type per request, so a request refused by both is filed under the binding
        # one and the other is listed in other_info as additional_event_types: not queryable the way
        # event_type is, but visible to an admin reading the entry.
        self._lock_user(utc_now() + timedelta(seconds=600))
        self._block_ip("203.0.113.7", None)
        self._check({"user": "cornelius", "pass": "pin755224"}, remote_addr="203.0.113.7")
        entries = get_authentication_logs()
        self.assertEqual(1, len(entries), entries)
        # The permanent block binds, so that is the classification; the lock is the one recorded alongside.
        self.assertEqual(str(AuthEventType.IP_BLOCKED), entries[0].event_type, entries[0])
        self.assertListEqual([str(AuthEventType.USER_LOCKED)], entries[0].other_info["additional_event_types"],
                             entries[0])

    def test_a_single_restriction_records_nothing_extra(self):
        # Only one in force, so the event type says it all and the row carries no redundant note.
        self._lock_user(utc_now() + timedelta(seconds=600))
        self._check({"user": "cornelius", "pass": "pin755224"})
        entries = get_authentication_logs()
        self.assertEqual(str(AuthEventType.USER_LOCKED), entries[0].event_type, entries[0])
        self.assertNotIn("additional_event_types", entries[0].other_info or {}, entries[0])

    def test_a_raising_request_without_a_restriction_keeps_its_own_error(self):
        # The counterpart: conditional access only overtakes a response it actually refused. With nothing
        # restricted the endpoint's error stands exactly as it did, code and all.
        remove_token(self.serial)
        init_token({"serial": self.serial, "type": "hotp", "otpkey": self.otpkey, "pin": "pin"}, user=self.user)
        revoke_token(self.serial)
        with self.app.test_request_context("/validate/check", method="POST",
                                           data={"user": "cornelius", "pass": "pin755224"}):
            res = self.app.full_dispatch_request()
        self.assertEqual(400, res.status_code, res.json)
        self.assertEqual(Error.TOKEN_LOCKED, res.json["result"]["error"]["code"], res.json)

    def test_hide_specific_error_message_leaves_the_message_alone_on_validate_check(self):
        # The /validate mirror: the postpolicy replaces the whole detail, but not this error message.
        from privacyidea.lib.policy import set_policy, delete_policy, SCOPE
        from privacyidea.lib.policies.actions import PolicyAction
        self._lock_user(utc_now() + timedelta(seconds=600), error_message="Locked. Try again later.")
        set_policy(name="ca_hide", scope=SCOPE.AUTH, action=f"{PolicyAction.HIDE_SPECIFIC_ERROR_MESSAGE}")
        try:
            body = self._check({"user": "cornelius", "pass": "pin755224"})
            self.assertFalse(body["result"]["value"], body)
            self.assertEqual("Locked. Try again later.", body["detail"]["message"], body)
        finally:
            delete_policy("ca_hide")

    def test_hide_specific_error_message_still_masks_an_ordinary_token_failure(self):
        # The policy keeps doing its job on everything that is not conditional access's: a wrong PIN is still
        # generic, so keeping the lock error message does not widen what else the endpoint discloses.
        from privacyidea.lib.policy import set_policy, delete_policy, SCOPE
        from privacyidea.lib.policies.actions import PolicyAction
        set_policy(name="ca_hide", scope=SCOPE.AUTH, action=f"{PolicyAction.HIDE_SPECIFIC_ERROR_MESSAGE}")
        try:
            body = self._check({"user": "cornelius", "pass": "wrongpin123456"})
            self.assertFalse(body["result"]["value"], body)
            self.assertEqual("Authentication failed.", body["detail"]["message"], body)
        finally:
            delete_policy("ca_hide")

    def test_no_detail_on_fail_keeps_the_configured_message(self):
        # Same rule as hide_specific_error_message: the action strips what privacyIDEA volunteers about the attempt,
        # not wording an admin opted into. Without this the pre-check answered with no detail at all while the
        # request that *wrote* the lock answered with the message - one lock, worded two ways.
        from privacyidea.lib.policy import set_policy, delete_policy, SCOPE
        from privacyidea.lib.policies.actions import PolicyAction
        self._lock_user(utc_now() + timedelta(seconds=600), error_message="Locked. Try again in about {duration}.")
        set_policy(name="ca_nodetail", scope=SCOPE.AUTHZ, action=f"{PolicyAction.NODETAILFAIL}")
        try:
            body = self._check({"user": "cornelius", "pass": "pin755224"})
            self.assertFalse(body["result"]["value"], body)
            # The message and nothing else: the rejection has nothing else to put there anyway.
            self.assertSetEqual({"message"}, set(body["detail"]), body)
            self.assertEqual("Locked. Try again in about 10 minute(s).", body["detail"]["message"], body)
        finally:
            delete_policy("ca_nodetail")

    def test_no_detail_on_fail_still_strips_an_ordinary_failure(self):
        # The action keeps doing its job on everything that is not conditional access's, and on a silent lock:
        # keeping a configured message does not widen what else the endpoint discloses.
        from privacyidea.lib.policy import set_policy, delete_policy, SCOPE
        from privacyidea.lib.policies.actions import PolicyAction
        set_policy(name="ca_nodetail", scope=SCOPE.AUTHZ, action=f"{PolicyAction.NODETAILFAIL}")
        try:
            ordinary = self._check({"user": "cornelius", "pass": "wrongpin123456"})
            self.assertFalse(ordinary["result"]["value"], ordinary)
            self.assertNotIn("detail", ordinary, ordinary)

            # A lock carrying no error message is not conditional access's to keep either, so it strips like any
            # other failure - which is what keeps a silent lock indistinguishable from a wrong PIN.
            self._lock_user(utc_now() + timedelta(seconds=600))
            silent = self._check({"user": "cornelius", "pass": "pin755224"})
            self.assertNotIn("detail", silent, silent)
        finally:
            delete_policy("ca_nodetail")

    @smtpmock.activate
    def test_a_notification_leaves_the_response_untouched(self):
        # A notify-only stage refuses nothing and leaves no row behind, so there is no request it could ever
        # speak on - not even the one that triggered the mail. The failure keeps its own reason, unchanged.
        smtpmock.setdata(response={})
        add_smtpserver(identifier="lockoutmail", server="1.2.3.4", tls=False)
        try:
            create_conditional_access_policy(
                name="ca_mail", time_window_seconds=3600,
                counter_types_to_track=self._counter_types(AuthEventType.PIN_FAIL),
                stages=[{"failure_threshold": 1, "error_message": "Your administrator has been notified.",
                         "actions": [{"action_type": str(ConditionalAccessAction.EMAIL_ADMIN),
                                      "action_value": {"smtp_identifier": "lockoutmail",
                                                       "recipient_group": "soc@example.com",
                                                       "subject": "s", "body": "b"}}]}],
                target=ConditionalAccessTarget.USER, priority=1)

            body = self._check({"user": "cornelius", "pass": "wrongpin123456"})
            self.assertEqual("wrong otp pin", body["detail"]["message"], body)
            # The mail did go out; it is simply not something the response mentions.
            self.assertIn("soc@example.com", smtpmock.get_sent_recipient())
        finally:
            delete_smtpserver("lockoutmail")

    def test_a_stage_of_its_own_still_wins_over_the_policy(self):
        # The policy never overrides an error message an admin wrote: it only stands in where none was.
        from privacyidea.lib.policy import set_policy, delete_policy, SCOPE
        from privacyidea.lib.policies.actions import PolicyAction
        self._lock_user(utc_now() + timedelta(seconds=600), error_message="MSG-OWN")
        set_policy(name="ca_show", scope=SCOPE.CONDITIONAL_ACCESS,
                   action=f"{PolicyAction.SHOW_DEFAULT_CA_ERROR_MESSAGE}")
        try:
            body = self._check({"user": "cornelius", "pass": "pin755224"})
            self.assertEqual("MSG-OWN", body["detail"]["message"], body)
        finally:
            delete_policy("ca_show")

    def test_the_policy_applies_to_a_request_that_resolves_no_user(self):
        # An unassigned token authenticating by serial: nothing resolves a user, so the policy is matched with
        # an empty one. That is not a gap - Match.user passes the client IP itself, so a policy scoped to a
        # client still applies. Only conditions naming a user, realm or resolver drop out, which is right for a
        # request that belongs to none of them.
        from privacyidea.lib.policy import set_policy, delete_policy, SCOPE
        from privacyidea.lib.policies.actions import PolicyAction
        init_token({"serial": "CA_ORPHAN", "type": "hotp", "otpkey": self.otpkey, "pin": "pin"})
        self._block_ip_for("203.0.113.7")
        set_policy(name="ca_show", scope=SCOPE.CONDITIONAL_ACCESS,
                   action=f"{PolicyAction.SHOW_DEFAULT_CA_ERROR_MESSAGE}")
        try:
            body = self._check({"serial": "CA_ORPHAN", "pass": "pin755224"}, remote_addr="203.0.113.7")
            self.assertFalse(body["result"]["value"], body)
            self.assertEqual(str(default_error_message(ConditionalAccessAction.BLOCK_IP)).replace(
                "{duration}", "10 minute(s)"), body["detail"]["message"], body)
            # The rejection really did belong to nobody: the row it wrote names no user to match against.
            entries = get_authentication_logs()
            self.assertEqual(str(AuthEventType.IP_BLOCKED), entries[0].event_type, entries[0])
            self.assertFalse(entries[0].username, entries[0])
            self.assertFalse(entries[0].realm, entries[0])
        finally:
            delete_policy("ca_show")
            remove_token("CA_ORPHAN")

    def test_blocked_ip_rejected_without_token_logic(self):
        self._block_ip_for("203.0.113.7")
        self.assertEqual(0, self._failcount())

        # Even valid credentials must be rejected while the source IP is blocked.
        body = self._check({"user": "cornelius", "pass": "pin755224"}, remote_addr="203.0.113.7")
        self.assertTrue(body["result"]["status"], body)
        self.assertFalse(body["result"]["value"], body)
        # Generic response: the detail says what any failed authentication says and nothing more. This is the
        # shape a rejection has, and the one a stage tripped mid-request has to match (see
        # test_a_challenge_that_trips_a_lock_is_refused_like_any_other_request).
        self.assertSetEqual({"message", "threadid"}, set(body["detail"]), body)
        self.assertEqual(str(GENERIC_AUTH_FAILURE), body["detail"]["message"], body)
        # No token logic ran; the rejection itself is what the log records, with the blocked IP on the row.
        self.assertEqual(0, self._failcount())
        entries = assert_authentication_log([AuthEventType.IP_BLOCKED])
        assert_authentication_log_entry(entries[AuthEventType.IP_BLOCKED], user=self.user,
                                        source_ip="203.0.113.7", peer_ip="203.0.113.7",
                                        source_ip_source="REMOTE_ADDR", endpoint='/validate/check')

        # The block is per-IP: the same user from a clean IP still authenticates, since the valid OTP was never consumed
        # by the rejected request above.
        body = self._check({"user": "cornelius", "pass": "pin755224"}, remote_addr="198.51.100.9")
        self.assertTrue(body["result"]["value"], body)

    def test_locked_user_rejected_via_serial(self):
        # A serial-only request (no user= parameter) is gated on the token owner, resolved from the serial before the
        # pre-check, so a locked user is rejected even without a user parameter. Confirm the credentials are valid
        # first, so the rejection is provably the lock.
        body = self._check({"serial": self.serial, "pass": "pin755224"})
        self.assertTrue(body["result"]["value"], body)
        logs_after_success = len(get_authentication_logs())

        self._lock_user(utc_now() + timedelta(seconds=600))
        body = self._check({"serial": self.serial, "pass": "pin755224"})
        self.assertFalse(body["result"]["value"], body)
        self.assertEqual(str(GENERIC_AUTH_FAILURE), body["detail"]["message"], body)
        # Rejected before any token work: the fail counter is unmoved and the rejection classifies the request.
        self.assertListEqual([AuthEventType.USER_LOCKED], _rows_since(logs_after_success))
        self.assertEqual(0, self._failcount())


class RadiusCheckGateTestCase(_GateContract, _UserGateContract, _PostResponseGateContract,
                             _SerialRewriteGateContract, ConditionalAccessApiTestCase):
    """
    The same gate over ``/validate/radiuscheck``, which shares ``/validate/check``'s view and renders the result as
    a bare status code: 204 authenticated, 400 anything else, with no body at all to carry wording.
    """

    counted_event_type = AuthEventType.MFA_FAIL
    event_name = "validate_check"

    def _assert_own_answer(self, response: Response) -> None:
        """The 400 every other failure here gets, body and all."""
        self.assertEqual(400, response.status_code, response.data)
        self.assertEqual(b"", response.data, response.data)

    def _trip(self) -> Response:
        with self.app.test_request_context('/validate/radiuscheck', method='POST',
                                           data={"user": self.username, "pass": "pin000000"}):
            return self.app.full_dispatch_request()

    def _authenticate_as_realm2(self) -> Response:
        with self.app.test_request_context('/validate/radiuscheck', method='POST',
                                           data={"user": self.username, "realm": self.realm2,
                                                 "pass": "pin755224"}):
            return self.app.full_dispatch_request()

    endpoint_path = "/validate/radiuscheck"
    serial = "CA_HOTP"

    def setUp(self) -> None:
        super().setUp()
        init_token({"serial": self.serial, "type": "hotp", "otpkey": self.otpkey, "pin": "pin"}, user=self.user)

    def tearDown(self) -> None:
        if get_tokens(serial=self.serial):
            remove_token(self.serial)
        super().tearDown()

    def _authenticate(self, remote_addr: str | None = None) -> Response:
        kwargs = {"environ_base": {"REMOTE_ADDR": remote_addr}} if remote_addr else {}
        with self.app.test_request_context('/validate/radiuscheck', method='POST',
                                           data={"user": self.username, "pass": "pin755224"}, **kwargs):
            return self.app.full_dispatch_request()

    def _authenticate_with_serial(self, serial: str) -> Response:
        with self.app.test_request_context('/validate/radiuscheck', method='POST',
                                           data={"serial": serial, "pass": "pin755224"}):
            return self.app.full_dispatch_request()

    def _assert_succeeded(self, response: Response) -> None:
        self.assertEqual(204, response.status_code, response.data)

    def _assert_refused(self, response: Response, message: str | None = None) -> None:
        # The status code is the whole answer: a refusal is the 400 every other failure gets, and the wording an
        # admin configured has nowhere to go. That it is dropped rather than leaked is the assertion.
        self.assertEqual(400, response.status_code, response.data)
        self.assertEqual(b"", response.data, response.data)

    def _radiuscheck(self, data: dict) -> int:
        """The status code is the whole answer at /validate/radiuscheck: 204 authenticated, 400 anything else."""
        with self.app.test_request_context('/validate/radiuscheck', method='POST', data=data):
            response = self.app.full_dispatch_request()
            self.assertEqual(b"", response.data, response.data)
            return response.status_code

    def test_a_restriction_is_refused_at_radiuscheck_from_the_next_request(self):
        # /validate/radiuscheck answers with a status code and an empty body, so a rejection there is the 400 every
        # other failure gets. The request that writes the lock is still authenticated - it succeeded, and the
        # evaluation does not revisit that - so the refusal begins with the request after it.
        #
        # A rate limit is the reachable shape of "authenticates and trips in one breath": LOGIN_SUCCESS is trackable
        # and reset_on_success=False keeps the success from clearing the counter it just fed.
        self._make_lock_policy(counter_type=AuthEventType.LOGIN_SUCCESS, threshold=2, duration=600,
                               reset_on_success=False)
        # First success: one event, below the threshold, so nothing is refused and the adapter is told "authenticated".
        self.assertEqual(204, self._radiuscheck({"user": "cornelius", "pass": "pin755224"}))
        self.assertFalse(is_user_locked(self.user))

        # The second success reaches the threshold and locks - and is still answered as the success it was.
        self.assertEqual(204, self._radiuscheck({"user": "cornelius", "pass": "pin287082"}))
        self.assertTrue(is_user_locked(self.user))

        # From here the lock is in force, and the RADIUS client is told the same "not authenticated" it gets for
        # any other failure.
        self.assertEqual(400, self._radiuscheck({"user": "cornelius", "pass": "pin359152"}))


class TriggerChallengeGateTestCase(_GateContract, _UserGateContract, _PostResponseGateContract,
                                  _SerialRewriteGateContract, ConditionalAccessApiTestCase):
    """
    The gate over ``/validate/triggerchallenge``, where ``result.value`` is the number of challenges triggered
    rather than a boolean - so its rejection answers with this endpoint's own kind of nothing, ``0``.
    """

    counted_event_type = AuthEventType.CHALLENGE_TRIGGERED
    event_name = "validate_triggerchallenge"

    def _assert_own_answer(self, response: Response) -> None:
        """A challenge handed out, verdict and all: the counted event here is a success, so the request that trips
        the policy has to be seen to be one."""
        self._assert_succeeded(response)

    def _trip(self) -> Response:
        """Triggering is this endpoint's only outcome, so a rate limit on CHALLENGE_TRIGGERED is what a policy here
        counts - there is no wrong credential to get wrong. The request that trips it therefore *succeeds*."""
        return self._authenticate()

    def _authenticate_as_realm2(self) -> Response:
        self.challenges_before = db.session.query(Challenge).count()
        with self.app.test_request_context('/validate/triggerchallenge', method='POST',
                                           data={"user": self.username, "realm": self.realm2},
                                           headers={"Authorization": self.at}):
            return self.app.full_dispatch_request()

    endpoint_path = "/validate/triggerchallenge"
    serial = "CA_GATE_HOTP"

    #: What stood before the request under assertion, so a refusal is "created none" rather than "none exist".
    challenges_before = 0

    def setUp(self) -> None:
        super().setUp()
        init_token({"serial": self.serial, "type": "hotp", "otpkey": self.otpkey, "pin": "pin"}, user=self.user)

    def tearDown(self) -> None:
        if get_tokens(serial=self.serial):
            remove_token(self.serial)
        super().tearDown()

    def _authenticate(self, remote_addr: str | None = None) -> Response:
        kwargs = {"environ_base": {"REMOTE_ADDR": remote_addr}} if remote_addr else {}
        self.challenges_before = db.session.query(Challenge).count()
        with self.app.test_request_context('/validate/triggerchallenge', method='POST',
                                           data={"user": self.username}, headers={"Authorization": self.at},
                                           **kwargs):
            return self.app.full_dispatch_request()

    def _authenticate_with_serial(self, serial: str) -> Response:
        self.challenges_before = db.session.query(Challenge).count()
        with self.app.test_request_context('/validate/triggerchallenge', method='POST',
                                           data={"serial": serial}, headers={"Authorization": self.at}):
            return self.app.full_dispatch_request()

    def _check(self, data: dict) -> dict:
        """Answer a challenge this endpoint handed out, which is where "triggered but unanswerable" is observed."""
        with self.app.test_request_context('/validate/check', method='POST', data=data):
            response = self.app.full_dispatch_request()
            self.assertEqual(200, response.status_code, response)
            return response.json

    def _assert_succeeded(self, response: Response) -> None:
        self.assertEqual(200, response.status_code, response)
        self.assertEqual(1, response.json["result"]["value"], response.json)
        # A triggered challenge is this endpoint's success, so the verdict is CHALLENGE rather than ACCEPT - and
        # pinning it is what tells a challenge handed out apart from a rejection reported as one.
        self.assertEqual(AUTH_RESPONSE.CHALLENGE, response.json["result"]["authentication"], response.json)

    def _assert_refused(self, response: Response, message: str | None = None) -> None:
        self.assertEqual(200, response.status_code, response)
        body = response.json
        # 0, not False: a boolean would change the type of a field this endpoint's callers may read as a number.
        self.assertIs(0, body["result"]["value"], body)
        self.assertEqual(message or str(GENERIC_AUTH_FAILURE), body["detail"]["message"], body)
        # Refused before any token work, so this request created no challenge despite returning no transaction id -
        # counted against what stood before it, since an earlier request in the same test may have left one.
        self.assertEqual(self.challenges_before, db.session.query(Challenge).count())

    def _trigger_challenge(self, remote_addr: str | None = None, data: dict | None = None) -> dict:
        if not getattr(self, "at", None):
            self.authenticate()
        kwargs = {"environ_base": {"REMOTE_ADDR": remote_addr}} if remote_addr else {}
        with self.app.test_request_context('/validate/triggerchallenge', method='POST',
                                           data=data if data is not None else {"user": "cornelius"},
                                           headers={"Authorization": self.at}, **kwargs):
            response = self.app.full_dispatch_request()
            self.assertEqual(200, response.status_code, response)
            return response.json

    def test_the_request_that_trips_a_lock_on_triggerchallenge_keeps_its_own_answer(self):
        # /validate/triggerchallenge has the gate, so it is refused like any other endpoint - but only from the
        # request after the one that wrote the lock. A user with no challenge-capable token logs NO_TOKEN, which
        # a policy may count like any failure.
        self._make_lock_policy(counter_type=AuthEventType.NO_TOKEN, threshold=1, duration=600,
                               error_message="Locked. Try again in about {duration}.")
        locked_user = User("selfservice", self.realm1)
        tripping = self._trigger_challenge(data={"user": "selfservice", "realm": self.realm1})
        self.assertTrue(is_user_locked(locked_user))
        # No token to challenge, so nothing was triggered - and that, not the lock, is what this request says.
        self.assertEqual(0, tripping["result"]["value"], tripping)
        self.assertNotIn("Locked", tripping.get("detail", {}).get("message", ""), tripping)

        refused = self._trigger_challenge(data={"user": "selfservice", "realm": self.realm1})
        self.assertEqual(0, refused["result"]["value"], refused)
        self.assertSetEqual({"message", "threadid"}, set(refused["detail"]), refused)
        self.assertEqual("Locked. Try again in about 10 minute(s).", refused["detail"]["message"], refused)

    def test_triggering_a_challenge_without_a_restriction_is_untouched(self):
        # The other half of the count-as-value shape, and what the rewritten test above must not cost: with a
        # policy in place but nothing tripped, a triggered challenge is reported exactly as it would be with no
        # policy at all - a truthy count still reads as "worked".
        self._make_lock_policy(counter_type=AuthEventType.CHALLENGE_TRIGGERED, threshold=99, duration=600,
                               error_message="Should not be shown.")
        with self.app.test_request_context("/validate/triggerchallenge", method="POST",
                                           data={"user": "cornelius", "realm": self.realm1},
                                           headers={"PI-Authorization": self.at}):
            res = self.app.full_dispatch_request()
            self.assertEqual(200, res.status_code, res.json)
            body = res.json
        self.assertFalse(is_user_locked(self.user))
        self.assertEqual(1, body["result"]["value"], body)
        self.assertNotIn("Should not be shown.", str(body["detail"]), body)
        self.assertTrue(body["detail"]["transaction_ids"], body)
        self.assertEqual([self.serial], [entry["serial"] for entry in body["detail"]["multi_challenge"]], body)

    def test_triggerchallenge_locked_user_rejected_via_serial(self):
        # A serial-only trigger carries no user= parameter, so it is gated on the token owner - the same resolution
        # /validate/check uses. Without it an admin naming the token instead of its owner would push a prompt to a
        # locked user's phone, and the lock would only be discovered when they answered it.
        # The serial is confirmed to trigger first, so the rejection is provably the lock.
        body = self._trigger_challenge(data={"serial": self.serial})
        self.assertEqual(1, body["result"]["value"], body)
        self.assertEqual(1, len(get_challenges(serial=self.serial)))
        delete_challenges(serial=self.serial)
        rows = len(get_authentication_logs())

        self._lock_user(utc_now() + timedelta(seconds=600))
        body = self._trigger_challenge(data={"serial": self.serial})
        self.assertEqual(0, body["result"]["value"], body)
        self.assertEqual(str(GENERIC_AUTH_FAILURE), body["detail"]["message"], body)
        # Refused before any token work: the rejection classifies the request and no challenge is created.
        self.assertListEqual([AuthEventType.USER_LOCKED], _rows_since(rows))
        self.assertListEqual([], get_challenges(serial=self.serial))

    def test_triggerchallenge_no_token_event_feeds_engine(self):
        # With no challenge-capable token, triggering classifies NO_TOKEN, and a policy tracking NO_TOKEN locks the user
        # via the post-eval seam.
        remove_token(self.serial)
        self._make_lock_policy(counter_type=AuthEventType.NO_TOKEN, threshold=1, duration=600)
        self.assertFalse(is_user_locked(self.user))
        body = self._trigger_challenge()
        self.assertEqual(0, body["result"]["value"], body)
        self.assertListEqual([AuthEventType.NO_TOKEN],
                             [entry.event_type for entry in get_authentication_logs()])
        self.assertTrue(is_user_locked(self.user))

    def test_a_challenge_that_succeeds_and_trips_a_lock_is_handed_out_but_unanswerable(self):
        # The sharpest case for the rule, because result.value here is the *number of challenges triggered*: a
        # request that both triggers one and trips a lock reads as a success, and it is answered as one. The
        # challenge is real and the client gets its transaction_id - it simply cannot be answered, because the
        # lock refuses the request that would answer it.
        self._make_lock_policy(counter_type=AuthEventType.CHALLENGE_TRIGGERED, threshold=1, duration=600,
                               error_message="Locked. Try again in about {duration}.")
        body = self._trigger_challenge(data={"user": "cornelius", "realm": self.realm1})
        self.assertTrue(is_user_locked(self.user))
        # A count, and a truthy one: the challenge was triggered and is reported as such.
        self.assertEqual(1, body["result"]["value"], body)
        self.assertNotIsInstance(body["result"]["value"], bool, body)
        transaction_id = body["detail"]["transaction_id"]
        self.assertTrue(get_challenges(serial=self.serial))

        # Answering it meets the lock in the pre-check, before the challenge is ever looked up.
        answered = self._check({"user": "cornelius", "pass": "287082",
                                "transaction_id": transaction_id})
        self.assertFalse(answered["result"]["value"], answered)
        self.assertEqual("Locked. Try again in about 10 minute(s).", answered["detail"]["message"], answered)


class OfflineRefillGateTestCase(_GateContract, _UserGateContract, _PostResponseGateContract,
                                _SerialRewriteGateContract, ConditionalAccessApiTestCase):
    """
    The gate over ``/validate/offlinerefill``. Every failed refill is an error response rather than a ``result.value``
    false, so a rejection is one too, and the identity gated on is the owner of the token the serial names.
    """

    counted_event_type = AuthEventType.OFFLINE_REFILL_FAIL
    event_name = "validate_offlinerefill"
    endpoint_path = "/validate/offlinerefill"
    serial = "CA_GATE_OFFLINE"
    refill_failure = "Failed offline token refill"

    #: The stored refilltoken and token counter before the request under assertion, so a refusal is "changed nothing".
    before: tuple[str, int] = ("", 0)

    def setUp(self) -> None:
        super().setUp()
        save_machine_resolver({"name": "ca_hosts", "type": "hosts", "filename": HOSTSFILE,
                               "type.filename": "string"})
        init_token({"serial": self.serial, "type": "hotp", "otpkey": self.otpkey, "pin": "pin"}, user=self.user)
        attach_token(self.serial, "offline", hostname="pippin", resolver_name="ca_hosts", options={"count": 10})
        # The offline bag, and the first refilltoken with it, are handed out only to the machine the token is
        # attached to, which the hosts file resolves to this address.
        with self.app.test_request_context('/validate/check', method='POST',
                                           data={"serial": self.serial, "pass": "pin755224"},
                                           environ_base={"REMOTE_ADDR": "192.168.0.2"}):
            self.assertIn("auth_items", self.app.full_dispatch_request().json)
        self._clear()

    def tearDown(self) -> None:
        if get_tokens(serial=self.serial):
            remove_token(self.serial)
        super().tearDown()

    def _refill(self, refilltoken: str | None = None, remote_addr: str | None = None,
                data: dict | None = None) -> Response:
        """A refill with the last offline OTP the server issued, which is always in the window it checks."""
        token = get_one_token(serial=self.serial)
        self.before = (token.get_tokeninfo("refilltoken"), token.token.count)
        otp = HmacOtp(digits=6).generate(counter=token.token.count - 1, key=binascii.unhexlify(self.otpkey),
                                         inc_counter=False)
        kwargs = {"environ_base": {"REMOTE_ADDR": remote_addr}} if remote_addr else {}
        with self.app.test_request_context('/validate/offlinerefill', method='POST',
                                           data={"serial": self.serial, "pass": f"pin{otp}",
                                                 "refilltoken": refilltoken or self.before[0], **(data or {})},
                                           **kwargs):
            return self.app.full_dispatch_request()

    def _authenticate(self, remote_addr: str | None = None) -> Response:
        return self._refill(remote_addr=remote_addr)

    def _authenticate_with_serial(self, serial: str) -> Response:
        return self._refill(data={"serial": serial})

    def _trip(self) -> Response:
        """A refilltoken that does not match the stored one, which is this endpoint's OFFLINE_REFILL_FAIL."""
        return self._refill(refilltoken="a" * 2 * REFILLTOKEN_LENGTH)

    def _assert_own_answer(self, response: Response) -> None:
        """An ordinary failed refill: the refilltoken was wrong, which is the whole reason it counted. ERR905 and
        its own wording, not the ERR401 a rejection is dressed as."""
        self.assertEqual(400, response.status_code, response.json)
        error = response.json["result"]["error"]
        self.assertEqual(Error.PARAMETER, error["code"], response.json)
        self.assertEqual("ERR905: Token is not an offline token or refill token is incorrect", error["message"],
                         response.json)
        self.assertNotIn("auth_items", response.json)

    def _assert_succeeded(self, response: Response) -> None:
        self.assertEqual(200, response.status_code, response.json)
        self.assertTrue(response.json["result"]["value"], response.json)
        self.assertEqual(self.serial, response.json["auth_items"]["offline"][0]["serial"], response.json)

    def _assert_refused(self, response: Response, message: str | None = None) -> None:
        self.assertEqual(400, response.status_code, response.json)
        error = response.json["result"]["error"]
        # The code a wrong OTP is answered with. Never 905, which the Credential Provider reads as "no longer an
        # offline token" and deletes the WebAuthn/Passkey offline data for.
        self.assertEqual(Error.VALIDATE, error["code"], response.json)
        self.assertEqual(f"ERR401: {message or self.refill_failure}", error["message"], response.json)
        self.assertNotIn("auth_items", response.json)
        # Refused before any token work: nothing was handed out, so nothing rotated and the counter did not move.
        token = get_one_token(serial=self.serial)
        self.assertEqual(self.before, (token.get_tokeninfo("refilltoken"), token.token.count))

    def test_the_gate_is_rechecked_for_a_user_a_pre_event_handler_rewrites_to(self):
        self.skipTest("the refill gates on the owner of the serial's token, which rewriting the user does not change; "
                      "test_the_gate_is_rechecked_for_a_serial_a_pre_event_handler_rewrites_to covers its re-check")

    def test_a_user_parameter_naming_somebody_else_does_not_lift_the_lock(self):
        # The refill hands out the material of whatever token the serial names, so the user that token belongs to
        # is the one gated on - not one the request chose to name.
        self._lock_user_for()
        self._assert_refused(self._refill(data={"user": "root"}))

    def test_an_unknown_serial_is_still_refused_from_a_blocked_address(self):
        self._block_ip_for(BLOCKED_IP)
        with self.app.test_request_context('/validate/offlinerefill', method='POST',
                                           data={"serial": "CA_GATE_UNKNOWN", "pass": "pin123456",
                                                 "refilltoken": "a" * 2 * REFILLTOKEN_LENGTH},
                                           environ_base={"REMOTE_ADDR": BLOCKED_IP}):
            response = self.app.full_dispatch_request()
        self.assertEqual(f"ERR401: {self.refill_failure}", response.json["result"]["error"]["message"])
        assert_authentication_log([AuthEventType.IP_BLOCKED])

    def test_a_silent_refusal_is_masked_like_any_failed_refill(self):
        self._lock_user_for()
        set_policy(name="hide_refill_error", scope=SCOPE.TOKEN,
                   action=f"{PolicyAction.HIDE_SPECIFIC_ERROR_MESSAGE_FOR_OFFLINE_REFILL}=true")
        self.addCleanup(delete_policy, "hide_refill_error")
        response = self._refill()
        self.assertEqual(400, response.status_code, response.json)
        error = response.json["result"]["error"]
        self.assertEqual(Error.VALIDATE, error["code"], response.json)
        self.assertEqual("Failed offline token refill", error["message"], response.json)

    def test_a_configured_message_is_shown_past_the_mask(self):
        # As on the other endpoints, where a claimed message is what hide_specific_error_message shows.
        self._lock_user_for(error_message="MSG-LOCK")
        set_policy(name="hide_refill_error", scope=SCOPE.TOKEN,
                   action=f"{PolicyAction.HIDE_SPECIFIC_ERROR_MESSAGE_FOR_OFFLINE_REFILL}=true")
        self.addCleanup(delete_policy, "hide_refill_error")
        self._assert_refused(self._refill(), message="MSG-LOCK")


class AuthGateTestCase(_GateContract, _UserGateContract, _PostResponseGateContract,
                      ConditionalAccessApiTestCase):
    """
    Conditional access over the WebUI JWT login ``/auth``: the shared contract, plus everything only this endpoint
    does.

    The one endpoint that *raises* its rejection - an ``AuthError`` the login screen renders, so a human is told
    what is in force instead of "Wrong credentials" for ten minutes - and the only one where a local database admin
    authenticates, which is why the lock subject, the namesake rules and the break-glass exemption are all asserted
    here and nowhere else.
    """

    counted_event_type = AuthEventType.PASSWORD_FAIL
    event_name = "auth"
    endpoint_path = "/auth"

    # The contract's three hooks are the general dispatcher below with different arguments, this endpoint taking a
    # password rather than anything it has to construct.
    def _authenticate(self, remote_addr: str | None = None) -> Response:
        return self._auth(self.username, "test", remote_addr=remote_addr)

    def _trip(self) -> Response:
        return self._auth(self.username, "wrongpassword")

    def _assert_own_answer(self, response: Response) -> None:
        """The 401 a wrong password gets, which is what counted."""
        self.assertEqual(401, response.status_code, response.json)

    def _authenticate_as_realm2(self) -> Response:
        return self._auth(self.username, "test", realm=self.realm2)

    def _assert_succeeded(self, response: Response) -> None:
        self.assertEqual(200, response.status_code, response)
        self.assertTrue(response.json["result"]["value"]["token"], response.json)

    def _assert_refused(self, response: Response, message: str | None = None) -> None:
        self.assertEqual(401, response.status_code, response.json)
        error = response.json["result"]["error"]
        # An AuthError has to carry some message, which is the one thing this path cannot borrow from /validate,
        # where a silent rejection simply carries no detail - so silence here is the generic failure.
        self.assertEqual(message or str(GENERIC_AUTH_FAILURE), error["message"], response.json)

    @staticmethod
    def _admin_lock(login: str) -> UserLockState | None:
        """The lock row of the local database admin *login*, which is keyed by that name (see LockSubject)."""
        return db.session.get(UserLockState, LockSubject.for_internal_admin(login).state_key)

    def _auth(self, username, password, remote_addr=None, transaction_id=None, realm=None) -> Response:
        kwargs = {"environ_base": {"REMOTE_ADDR": remote_addr}} if remote_addr else {}
        data = {"username": username, "password": password}
        if transaction_id:
            data["transaction_id"] = transaction_id
        if realm:
            data["realm"] = realm
        with self.app.test_request_context('/auth', method='POST', data=data, **kwargs):
            return self.app.full_dispatch_request()

    @classmethod
    def _make_password_policy(cls, **kwargs):
        """A lock policy counting the failure /auth produces, which is a wrong password rather than a wrong OTP."""
        kwargs.setdefault("name", "ca_pw")
        kwargs.setdefault("duration", 600)
        return cls._make_lock_policy(counter_type=AuthEventType.PASSWORD_FAIL, **kwargs)

    @classmethod
    def _make_password_policy_exempting_local_admins(cls, **kwargs):
        return cls._make_password_policy(
            name="ca_pw_no_admins",
            conditions=[{"condition_type": str(ConditionType.USER_ROLE),
                         "operator": str(ConditionOperator.NOT_IN),
                         "value": [str(AuthLogUserRole.ADMIN_INTERNAL)]}],
            **kwargs)

    @classmethod
    def _make_dry_run_password_policy(cls, **kwargs):
        return cls._make_password_policy(name="ca_pw_dry", dry_run=True, **kwargs)

    def test_dry_run_outcome_persisted_on_auth_login(self):
        # /auth evaluates in-view, rather than at request teardown, so it can surface the engine's notices in its own
        # response. It flushes the staged row first because the outcome needs that row to exist, or a dry-run policy
        # tripped by a WebUI login would record nothing.
        self._make_dry_run_password_policy(threshold=2)

        for _ in range(2):
            res = self._auth("cornelius", "wrongpassword")
            self.assertEqual(401, res.status_code, res)

        entries = get_authentication_logs()
        self.assertListEqual([AuthEventType.PASSWORD_FAIL] * 2, [entry.event_type for entry in entries])
        # Dry-run never enforces, so the login stays refused on credentials only.
        self.assertFalse(is_user_locked(self.user))

        # The triggering (second) request's row carries the outcome; since /auth flushes in-view and evaluates right
        # after, this also covers recording against a row written earlier in the same request.
        outcomes = get_outcomes(entries[-1].id)
        self.assertEqual(1, len(outcomes))
        self.assertTrue(outcomes[0].dry_run)
        self.assertEqual("ca_pw_dry", outcomes[0].policy_name)
        self.assertEqual(2, outcomes[0].threshold)
        self.assertEqual(str(ConditionalAccessAction.LOCK_USER), outcomes[0].action_type)

    def test_the_audit_entry_of_a_rejected_login_names_the_whole_identity(self):
        # /auth resolves the user in its view, which a rejected login never reaches, so the gate is the only place
        # that can record who was turned away - the resolver included, or the entry names a login rather than an
        # identity.
        self._lock_user_for()
        self.assertEqual(401, self._auth("cornelius", "test").status_code)
        entry = self.find_most_recent_audit_entry(action="*/auth")
        self.assertEqual(AUTH_RESPONSE.REJECT, entry["authentication"], entry)
        self.assertEqual(0, entry["success"], entry)
        self.assertEqual("cornelius", entry["user"], entry)
        self.assertEqual(self.user.realm, entry["realm"], entry)
        self.assertEqual(self.user.resolver, entry["resolver"], entry)

    def test_a_rejected_admin_login_is_recorded_as_an_admin(self):
        # An admin is refused by a source-IP block (never by a user lock: a local database admin has no
        # (resolver, uid, realm) identity to lock). /auth files an admin under "administrator" rather than under
        # "user", so a rejected admin login has to be found by that same filter.
        self._block_ip_for(BLOCKED_IP)
        self.assertEqual(401, self._auth("testadmin", "testpw", remote_addr=BLOCKED_IP).status_code)
        entry = self.find_most_recent_audit_entry(action="*/auth")
        self.assertEqual("testadmin", entry["administrator"], entry)
        self.assert_empty_string(entry["user"], entry)
        self.assertEqual(AUTH_RESPONSE.REJECT, entry["authentication"], entry)
        # A local database admin lives in no realm, so the entry names none - the same blank the view writes for the
        # login it lets through. The gate logged the realm it had guessed from the login name before it knew this was
        # an admin at all, and the rejection has to undo that rather than leave it standing.
        self.assert_empty_string(entry["realm"], entry)
        self.assert_empty_string(entry["resolver"], entry)

    def test_a_rejected_admin_realm_login_is_named_as_fully_as_an_accepted_one(self):
        # An admin who *is* a user - one in a superuser realm - keeps the identity columns an ordinary login gets,
        # which is what the view logs when it lets such a login in. The resolver is the half the gate never logged,
        # so a rejection that only moved the login name out of "user" would name a realm and no resolver within it.
        self.app.config["SUPERUSER_REALM"] = [self.realm1]
        try:
            self._block_ip_for(BLOCKED_IP)
            self.assertEqual(401, self._auth(f"cornelius@{self.realm1}", "test", remote_addr=BLOCKED_IP).status_code)
        finally:
            self.app.config["SUPERUSER_REALM"] = []
        entry = self.find_most_recent_audit_entry(action="*/auth")
        self.assertEqual("cornelius", entry["administrator"], entry)
        self.assert_empty_string(entry["user"], entry)
        self.assertEqual(self.user.realm, entry["realm"], entry)
        self.assertEqual(self.user.resolver, entry["resolver"], entry)

    def test_the_rejection_joins_the_transaction_it_refused(self):
        # A passkey or push login answers its challenge at /auth carrying the transaction, so a rejection there
        # belongs to that attempt rather than starting one of its own - the same linkage /validate rejections get.
        self._lock_user_for()
        res = self._auth("cornelius", "test", transaction_id="0123456789")
        self.assertEqual(401, res.status_code, res)
        entries = assert_authentication_log([AuthEventType.USER_LOCKED])
        assert_authentication_log_entry(entries[AuthEventType.USER_LOCKED], user=self.user,
                                        transaction_id="0123456789", endpoint='/auth')

    def test_a_silent_lock_says_nothing_a_wrong_password_does_not(self):
        # The silent default: a locked account volunteers nothing a wrong password would not. Compared end to end
        # rather than against a constant, so it holds however many places happen to build the generic failure.
        #
        # Everything a human or a client reads is identical - status, message, detail. The error *id* is
        # deliberately not: a rejection carries AUTHENTICATE because calling it AUTHENTICATE_WRONG_CREDENTIALS
        # would assert something about a credential that was never checked, and is usually false outright (a
        # locked user typing the right password is rejected too). Accepted knowingly: without
        # hide_specific_error_message privacyIDEA volunteers the real reason in detail.message for ordinary
        # failures anyway, so the id is not what a silent rejection is hiding behind - and with that policy on,
        # every failed login here is AUTHENTICATE and the two are identical again (asserted below).
        wrong = self._auth("cornelius", "wrongpassword")
        self.assertEqual(401, wrong.status_code, wrong)
        self._clear_authentication_log()

        self._lock_user_for()
        locked = self._auth("cornelius", "test")

        self.assertEqual(wrong.status_code, locked.status_code, locked.json)
        self.assertEqual(wrong.json["result"]["error"]["message"],
                         locked.json["result"]["error"]["message"], locked.json)
        # The detail too, not just the error: an empty detail against a populated one would give the
        # lock away as surely as the error message would - the severity hint is withheld for that reason.
        self.assertEqual(wrong.json.get("detail"), locked.json.get("detail"), locked.json)
        self.assertEqual(4031, wrong.json["result"]["error"]["code"], wrong.json)
        self.assertEqual(403, locked.json["result"]["error"]["code"], locked.json)

    def test_masking_makes_a_silent_lock_identical_again(self):
        # The id difference above closes under hide_specific_error_message, which maps every failed login here to
        # AUTHENTICATE - so a deployment that wants the two indistinguishable down to the last field has a way.
        from privacyidea.lib.policy import set_policy, delete_policy, SCOPE
        from privacyidea.lib.policies.actions import PolicyAction
        set_policy(name="ca_hide", scope=SCOPE.AUTH, action=f"{PolicyAction.HIDE_SPECIFIC_ERROR_MESSAGE}")
        try:
            wrong = self._auth("cornelius", "wrongpassword")
            self._clear_authentication_log()
            self._lock_user_for()
            locked = self._auth("cornelius", "test")

            self.assertEqual(wrong.status_code, locked.status_code, locked.json)
            self.assertEqual(wrong.json["result"], locked.json["result"], locked.json)
            self.assertEqual(wrong.json.get("detail"), locked.json.get("detail"), locked.json)
            self.assertEqual(403, locked.json["result"]["error"]["code"], locked.json)
        finally:
            delete_policy("ca_hide")

    def test_lock_is_checked_before_the_auth_timelimit_prepolicy(self):
        # The pre-check must run ahead of every other pre-policy, because auth_timelimit writes a trackable
        # NOT_AUTHORIZED row when its limit is hit (prepolicy.auth_timelimit), and any pre-policy running first would
        # let a locked user's rejected logins keep feeding the counters that locked them - the one way a lock could
        # refresh itself from inside the lock.
        set_policy("ca_maxfail", scope=SCOPE.AUTHZ, action=f"{PolicyAction.AUTHMAXFAIL}=2/1m")
        self.addCleanup(delete_policy, "ca_maxfail")
        # Two failed logins put the classic time limit over its threshold (it counts the audit log).
        for _ in range(2):
            self.assertEqual(401, self._auth("cornelius", "wrongpassword").status_code)

        # Positive control: with no lock in force, the time limit is what refuses the next login, proving it is armed -
        # otherwise the assertion below would hold for the wrong reason.
        self._clear_authentication_log()
        self.assertEqual(401, self._auth("cornelius", "test").status_code)
        self.assertListEqual([AuthEventType.NOT_AUTHORIZED], _rows_since(0))

        # With the time limit still tripped and the user now locked, the lock is what refuses the login, and the row
        # records the lock rather than the time limit.
        self._lock_user_for()
        self._clear_authentication_log()
        self.assertEqual(401, self._auth("cornelius", "test").status_code)
        entries = assert_authentication_log([AuthEventType.USER_LOCKED])
        assert_authentication_log_entry(entries[AuthEventType.USER_LOCKED], user=self.user, endpoint='/auth')

    @staticmethod
    def _clear_authentication_log() -> None:
        # Only the authentication log is cleared, never the audit log, since the classic AUTHMAXFAIL counts from the
        # audit log and clearing that would un-trip the very policy under test.
        db.session.query(AuthenticationLogToken).delete()
        db.session.query(AuthenticationLogReason).delete()
        db.session.query(AuthenticationLog).delete()
        db.session.commit()

    def test_blocked_local_admin_is_recorded_as_such(self):
        # The role must survive the pre-check, which runs before /auth decides its admin/user branch, by reading the
        # flag before_request already resolved (g.resolved_user). Otherwise a blocked local admin - the recovery account
        # an operator would hunt for after locking themselves out with an IP policy - would be filed under regular
        # users, since a local admin has no resolver/uid/realm, only a login name.
        self._block_ip_for("203.0.113.7")

        res = self._auth(self.testadmin, self.testadminpw, remote_addr="203.0.113.7")
        self.assertEqual(401, res.status_code, res)

        entries = assert_authentication_log([AuthEventType.IP_BLOCKED])
        assert_authentication_log_entry(entries[AuthEventType.IP_BLOCKED], user=User(self.testadmin),
                                        source_ip="203.0.113.7", peer_ip="203.0.113.7",
                                        source_ip_source="REMOTE_ADDR", user_role=AuthLogUserRole.ADMIN_INTERNAL,
                                        endpoint='/auth')

    def test_hide_specific_error_message_leaves_the_configured_message_alone(self):
        # The two are separate concerns: that policy suppresses what privacyIDEA volunteers by default, while
        # this error message is something an admin wrote. So it is not the policy's to rewrite.
        from privacyidea.lib.policy import set_policy, delete_policy, SCOPE
        from privacyidea.lib.policies.actions import PolicyAction
        self._lock_user(None, error_message="MSG-ALPHA")
        set_policy(name="ca_hide", scope=SCOPE.AUTH, action=f"{PolicyAction.HIDE_SPECIFIC_ERROR_MESSAGE}")
        try:
            res = self._auth("cornelius", "test")
            self.assertEqual(401, res.status_code, res)
            self.assertEqual("MSG-ALPHA", res.json["result"]["error"]["message"], res.json)
        finally:
            delete_policy("ca_hide")

    def test_hide_specific_error_message_still_masks_a_silent_lock(self):
        # Nothing was configured, so there is no conditional-access error message to keep and the rejection is
        # masked with every other failed login.
        from privacyidea.lib.policy import set_policy, delete_policy, SCOPE
        from privacyidea.lib.policies.actions import PolicyAction
        self._lock_user_for()
        set_policy(name="ca_hide", scope=SCOPE.AUTH, action=f"{PolicyAction.HIDE_SPECIFIC_ERROR_MESSAGE}")
        try:
            res = self._auth("cornelius", "test")
            self.assertEqual(401, res.status_code, res)
            self.assertEqual("Authentication failed.", res.json["result"]["error"]["message"], res.json)
        finally:
            delete_policy("ca_hide")

    def test_the_tripping_request_at_auth_keeps_its_own_details(self):
        # The login that writes the lock is still a login that failed on its credential, so it keeps the token
        # layer's own detail and the wrong-credentials id; the lock speaks from the next login. Logging in against
        # privacyIDEA rather than the resolver, so there is a token-layer detail to keep.
        from privacyidea.lib.policy import set_policy, delete_policy, SCOPE
        from privacyidea.lib.policies.actions import PolicyAction
        set_policy("ca_pi_login", scope=SCOPE.WEBUI, action=f"{PolicyAction.LOGINMODE}=privacyIDEA")
        create_conditional_access_policy(
            name="ca_otp_msg", time_window_seconds=3600,
            counter_types_to_track=self._counter_types(AuthEventType.NO_TOKEN),
            stages=[{"failure_threshold": 2, "error_message": "MSG-ALPHA",
                     "actions": [{"action_type": str(ConditionalAccessAction.LOCK_USER), "action_value": 600}]}],
            target=ConditionalAccessTarget.USER, priority=1)
        try:
            first = self._auth("cornelius", "wrongpin123456")
            self.assertEqual(401, first.status_code, first)
            # The ordinary failure says what the token layer made of it.
            self.assertIn("message", first.json.get("detail") or {}, first.json)

            tripping = self._auth("cornelius", "wrongpin123456")
            self.assertTrue(is_user_locked(self.user))
            self.assertEqual(401, tripping.status_code, tripping)
            # Answered exactly as the login before it: its own reason, its own details, no mention of the lock.
            self.assertEqual(first.json["result"]["error"]["code"], tripping.json["result"]["error"]["code"],
                             tripping.json)
            self.assertNotEqual("MSG-ALPHA", tripping.json["result"]["error"]["message"], tripping.json)
            self.assertIn("message", tripping.json.get("detail") or {}, tripping.json)

            # The next login meets the lock in the pre-check, and that one carries the stage's wording alone.
            refused = self._auth("cornelius", "wrongpin123456")
            self.assertEqual(401, refused.status_code, refused)
            self.assertEqual("MSG-ALPHA", refused.json["result"]["error"]["message"], refused.json)
            self.assertFalse(refused.json.get("detail"), refused.json)
        finally:
            delete_policy("ca_pi_login")

    def test_a_challenge_at_auth_that_trips_a_lock_is_still_handed_out(self):
        # /auth hands back a challenge as a 200, and a lock written on that request does not take it away: the
        # login is answered as the challenge request it was, and the lock refuses the answer instead.
        init_token({"serial": "CA_AUTH_HOTP", "type": "hotp", "otpkey": self.otpkey, "pin": "pin"}, user=self.user)
        set_policy("ca_webui_login", scope=SCOPE.WEBUI, action=f"{PolicyAction.LOGINMODE}=privacyIDEA")
        set_policy("ca_cr", scope=SCOPE.AUTH, action=f"{PolicyAction.CHALLENGERESPONSE}=hotp")
        create_conditional_access_policy(
            name="ca_chal", time_window_seconds=3600,
            counter_types_to_track=[str(AuthEventType.CHALLENGE_TRIGGERED)],
            stages=[{"failure_threshold": 1, "error_message": None,
                     "actions": [{"action_type": str(ConditionalAccessAction.LOCK_USER), "action_value": 600}]}],
            target=ConditionalAccessTarget.USER, priority=1)
        try:
            tripping = self._auth("cornelius", "pin")
            self.assertTrue(is_user_locked(self.user))
            # The challenge is handed over: a 200 carrying the transaction to answer, exactly as without a policy.
            self.assertEqual(200, tripping.status_code, tripping.json)
            self.assertIn("transaction_id", tripping.json.get("detail") or {}, tripping.json)

            # Answering it is what meets the lock, and that is the ordinary refused login: a 401 error response.
            refused = self._auth("cornelius", "pin")
            self.assertEqual(401, refused.status_code, refused.json)
            self.assertEqual(Error.AUTHENTICATE, refused.json["result"]["error"]["code"], refused.json)
            self.assertFalse(refused.json.get("detail"), refused.json)
        finally:
            remove_token("CA_AUTH_HOTP")
            delete_policy("ca_webui_login")
            delete_policy("ca_cr")

    def test_user_rewritten_by_a_pre_event_handler_is_gated_at_auth(self):
        # The login names cornelius in realm2, whom nothing restricts, and a RequestMangler pre-handler rewrites it to
        # the locked cornelius in realm1 after the login gate checked the named user. The gate is run again for the
        # new user and refuses the login with the lock's message.
        self.setUp_user_realm2()
        self.addCleanup(delete_event, _rewrite_realm_by_request_mangler("auth", self.realm2, self.realm1))
        data = {"username": "cornelius", "realm": self.realm2, "password": "test"}
        with self.app.test_request_context('/auth', method='POST', data=data):
            res = self.app.full_dispatch_request()
        self.assertEqual(200, res.status_code, res.json)
        self.assertEqual(self.realm1, res.json["result"]["value"]["realm"], res.json)

        self._lock_user_for(error_message="MSG-ALPHA")
        with self.app.test_request_context('/auth', method='POST', data=data):
            res = self.app.full_dispatch_request()
        self.assertEqual(401, res.status_code, res.json)
        self.assertEqual("MSG-ALPHA", res.json["result"]["error"]["message"])

    def test_user_locked_after_password_failures(self):
        self._make_password_policy(threshold=3)
        for _ in range(3):
            res = self._auth("cornelius", "wrongpass")
            self.assertEqual(401, res.status_code, res)
        self.assertTrue(is_user_locked(self.user))

        # The correct password is now also rejected, proving the lock rather than a credential check, and the log
        # records the lock as the reason rather than a password failure.
        logs_before = len(get_authentication_logs())
        res = self._auth("cornelius", "test")
        self.assertEqual(401, res.status_code, res)
        self.assertListEqual([AuthEventType.USER_LOCKED], _rows_since(logs_before))

    def test_the_error_id_follows_what_the_response_is_about(self):
        # AUTHENTICATE_WRONG_CREDENTIALS is a claim about the credential, so it is kept exactly where that claim
        # holds and dropped where it does not. What decides is whether *this* request's credential was checked,
        # which is also what moves the id: a login that writes a lock was checked, a login the lock refuses was not.

        # An ordinary failure: the credential was wrong and nothing else happened.
        ordinary = self._auth("cornelius", "wrongpass")
        self.assertEqual(4031, ordinary.json["result"]["error"]["code"], ordinary.json)
        self._clear()

        # The login that trips the stage had its credential checked and was refused for it, so the claim still
        # holds and the id is unchanged - writing a lock is not a statement about the password.
        self._make_password_policy(threshold=2)
        self._auth("cornelius", "wrongpass")
        tripping = self._auth("cornelius", "wrongpass")
        self.assertTrue(is_user_locked(self.user))
        self.assertEqual(4031, tripping.json["result"]["error"]["code"], tripping.json)

        # From here the pre-check refuses without looking at a credential at all - the case where
        # AUTHENTICATE_WRONG_CREDENTIALS would be false outright. The correct password proves it.
        after = self._auth("cornelius", "test")
        self.assertEqual(403, after.json["result"]["error"]["code"], after.json)
        self.assertEqual(str(GENERIC_AUTH_FAILURE), after.json["result"]["error"]["message"], after.json)

    @smtpmock.activate
    def test_the_policy_says_nothing_for_a_notify_only_stage(self):
        # The fallback describes a restriction in force, and a notify-only stage leaves none - so there is no
        # request for it to speak on and nothing for the policy to fill in. The mail still goes out.
        from privacyidea.lib.policy import set_policy, delete_policy, SCOPE
        from privacyidea.lib.policies.actions import PolicyAction
        smtpmock.setdata(response={})
        add_smtpserver(identifier="lockoutmail", server="1.2.3.4", tls=False)
        set_policy(name="ca_show", scope=SCOPE.CONDITIONAL_ACCESS,
                   action=f"{PolicyAction.SHOW_DEFAULT_CA_ERROR_MESSAGE}")
        try:
            create_conditional_access_policy(
                name="ca_mail_generic", time_window_seconds=3600,
                counter_types_to_track=self._counter_types(AuthEventType.PASSWORD_FAIL),
                # No error_message: the stage says nothing of its own, so the policy speaks for it.
                stages=[{"failure_threshold": 2, "actions": [{"action_type": str(ConditionalAccessAction.EMAIL_ADMIN),
                                      "action_value": {"smtp_identifier": "lockoutmail",
                                                       "recipient_group": "soc@example.com",
                                                       "subject": "alert", "body": "alert"}}]}],
                target=ConditionalAccessTarget.USER, priority=1)

            self._auth("cornelius", "wrongpass")
            res = self._auth("cornelius", "wrongpass")
            self.assertEqual(401, res.status_code, res)
            self.assertEqual(str(GENERIC_AUTH_FAILURE), res.json["result"]["error"]["message"], res.json)
            self.assertListEqual(["soc@example.com"], smtpmock.get_sent_recipient())
            # Still only a notification, so nothing was restricted and the details are the failure's own.
            self.assertFalse(is_user_locked(self.user))
        finally:
            delete_policy("ca_show")
            delete_smtpserver("lockoutmail")

    def test_endpoint_condition_reaches_the_post_response_lockout(self):
        # The pre-auth decision and the post-response lockout build their CAContext in two different places, so an
        # ENDPOINT condition working in one says nothing about the other: a field missing from the post-response
        # context does not read as "unknown" but as *absent*, which makes an IN condition never match. This asserts
        # the lock actually happens, i.e. the endpoint reached the engine.
        create_conditional_access_policy(
            name="ca_lock_endpoint", time_window_seconds=3600,
            counter_types_to_track=self._counter_types(AuthEventType.PASSWORD_FAIL),
            stages=[{"failure_threshold": 2,
                     "actions": [{"action_type": str(ConditionalAccessAction.LOCK_USER), "action_value": 600}]}],
            conditions=[{"condition_type": str(ConditionType.ENDPOINT),
                         "operator": str(ConditionOperator.IN),
                         "value": ["/auth"]}],
            target=ConditionalAccessTarget.USER, priority=1)

        for _ in range(2):
            self._auth("cornelius", "wrongpass")

        self.assertTrue(is_user_locked(self.user))

    def test_endpoint_condition_confines_a_pre_auth_deny_to_one_endpoint(self):
        # An ENDPOINT condition is only worth anything if the endpoint reaches the engine on every way
        # in, so this asserts it end to end: a blanket source-IP DENY conditioned on /auth turns the
        # WebUI login away while the same IP's /validate/check traffic is untouched.
        create_conditional_access_policy(
            name="ca_deny_auth_only", time_window_seconds=3600,
            counter_types_to_track=self._counter_types(AuthEventType.PASSWORD_FAIL),
            stages=[{"failure_threshold": 0,
                     "actions": [{"action_type": str(ConditionalAccessAction.DENY), "action_value": None}]}],
            conditions=[{"condition_type": str(ConditionType.ENDPOINT),
                         "operator": str(ConditionOperator.IN),
                         "value": ["/auth"]}],
            target=ConditionalAccessTarget.SOURCE_IP, priority=1)

        res = self._auth("cornelius", "test", remote_addr="10.0.0.6")
        # A pre-auth DENY answers 401 with the policy error code and, with no message configured, says nothing
        # beyond the generic failure - what identifies it here is that the correct password did not get in.
        self.assertEqual(401, res.status_code, res.json)
        self.assertEqual(403, res.json["result"]["error"]["code"], res.json)
        self.assertEqual(GENERIC_AUTH_FAILURE, res.json["result"]["error"]["message"], res.json)

        with self.app.test_request_context('/validate/check', method='POST',
                                           data={"user": "cornelius", "pass": "test"},
                                           environ_base={"REMOTE_ADDR": "10.0.0.6"}):
            response = self.app.full_dispatch_request()
        # The policy does not apply here, so the request is answered on its own merits (no token, hence
        # a plain failure) rather than turned away by conditional access.
        self.assertEqual(200, response.status_code, response.json)
        self.assertFalse(response.json["result"]["value"], response.json)

    # --- the identities only /auth authenticates: local admins and their namesakes ----------------

    def test_a_local_admin_is_locked_by_a_user_policy(self):
        # A local database admin has no (resolver, uid, realm) - only a login name - so a user-target policy keys
        # them by that login name together with the admin-internal role, the same pair the authentication log
        # records them under.
        self._make_password_policy(threshold=2, duration=600)

        self._auth(self.testadmin, "wrongpass")
        res = self._auth(self.testadmin, "wrongpass")
        self.assertEqual(401, res.status_code, res.json)

        lock = self._admin_lock(self.testadmin)
        self.assertIsNotNone(lock, "the second failure did not lock the local admin")
        # Keyed by the login name, with no resolver or realm to key on, and saying which kind of principal it
        # locks so nothing has to read that off the two columns it leaves empty.
        self.assertEqual(("", self.testadmin, ""), (lock.resolver, lock.uid, lock.realm))
        self.assertEqual(self.testadmin, lock.username)
        self.assertEqual(str(AuthLogUserRole.ADMIN_INTERNAL), lock.user_role)

        # And the lock is enforced: the *correct* password is now refused by the pre-check, before the credential
        # is ever looked at, exactly as it would be for a locked user.
        res = self._auth(self.testadmin, self.testadminpw)
        self.assertEqual(401, res.status_code, res.json)
        entries = get_authentication_logs()
        self.assertEqual(str(AuthEventType.USER_LOCKED), entries[-1].event_type)
        self.assertEqual(str(AuthLogUserRole.ADMIN_INTERNAL), entries[-1].user_role)
        self.assertEqual(self.testadmin, entries[-1].username)

    def test_a_locked_local_admins_refusal_is_logged_under_the_stored_spelling_of_their_login(self):
        # One account typed two ways is one subject: the refusal row has to name it the way the lock and the
        # counting do, or a lock reached under one spelling leaves its rejections filed under the other - invisible
        # to the admin's own log scope and to any filter on the name.
        skip_unless_admin_lookup_folds_case(self)
        lock_internal_admin(self.testadmin)

        # The correct password, refused by the pre-check before it is looked at, under a spelling the admin table
        # treats as the same account.
        res = self._auth(self.testadmin.upper(), self.testadminpw)
        self.assertEqual(401, res.status_code, res.json)

        entry = get_authentication_logs()[-1]
        self.assertEqual(str(AuthEventType.USER_LOCKED), entry.event_type)
        self.assertEqual(str(AuthLogUserRole.ADMIN_INTERNAL), entry.user_role)
        self.assertEqual(self.testadmin, entry.username)

    def test_a_name_that_is_both_a_local_admin_and_a_user_is_refused_on_the_users_lock(self):
        # /auth takes a bare login name and only learns which principal it named by seeing which credential
        # matches: the local admin's password is tried first, and a same-named user in the default realm is the
        # fallback. A lock on the user refuses that fallback - the half of the request that turns out to be
        # theirs - so the bare name is no way in for them while they are locked.
        self.assertEqual(self.realm1, get_default_realm(),
                         "the collision needs the user's realm to be the one a bare login name resolves to")
        create_db_admin(self.user.login, password="adminpw")
        try:
            lock_user(self.user)

            res = self._auth(self.user.login, "test")

            self.assertEqual(401, res.status_code, res.json)
            entries = get_authentication_logs()
            self.assertEqual(str(AuthEventType.USER_LOCKED), entries[-1].event_type)
            self.assertEqual(str(AuthLogUserRole.USER), entries[-1].user_role)
        finally:
            delete_db_admin(self.user.login)

    def test_a_locked_user_does_not_lock_out_the_local_admin_of_the_same_name(self):
        # The other half of the collision: the two accounts are separate principals, and the one an operator
        # recovers a deployment with is not locked by a row written for somebody who merely shares its name.
        create_db_admin(self.user.login, password="adminpw")
        try:
            lock_user(self.user)

            res = self._auth(self.user.login, "adminpw")

            self.assertEqual(200, res.status_code, res.json)
            self.assertTrue(res.json["result"]["value"]["token"], res.json)
        finally:
            delete_db_admin(self.user.login)

    def test_a_namesakes_lock_refuses_a_local_admin_a_lock_policy_covers(self):
        # Where a policy does lock local admins, the name stays ambiguous until a credential matches, and the
        # failures of such a name land on the user's row: looking only under the admin's own key would let the
        # name be locked over and over while every request went through. So the user's row refuses them too.
        self._make_password_policy(threshold=1)
        create_db_admin(self.user.login, password="adminpw")
        try:
            self.assertEqual(401, self._auth(self.user.login, "wrongpass").status_code)
            self.assertTrue(is_user_locked(self.user))

            res = self._auth(self.user.login, "adminpw")

            self.assertEqual(401, res.status_code, res.json)
            self.assertEqual(str(AuthEventType.USER_LOCKED), get_authentication_logs()[-1].event_type)
        finally:
            delete_db_admin(self.user.login)

    def test_a_namesakes_lock_lets_through_a_local_admin_every_lock_policy_exempts(self):
        # A USER_ROLE exemption says this account is not to be locked, and a namesake's row cannot lock it after
        # all: the name a local admin carries is often one a directory holds a user of as well, and that user's
        # failures are driven by whoever can reach the login screen.
        self._make_password_policy_exempting_local_admins(threshold=1)
        create_db_admin(self.user.login, password="adminpw")
        try:
            self.assertEqual(401, self._auth(self.user.login, "wrongpass").status_code)
            self.assertTrue(is_user_locked(self.user), "the namesake user is not exempt and should be locked")
            self.assertIsNone(self._admin_lock(self.user.login))

            res = self._auth(self.user.login, "adminpw")

            self.assertEqual(200, res.status_code, res.json)
            self.assertTrue(res.json["result"]["value"]["token"], res.json)
        finally:
            delete_db_admin(self.user.login)

    def test_a_namesake_in_another_realm_does_not_lock_out_an_exempt_local_admin(self):
        # A lock is looked for under the bare name in every realm, so scoping the policy away from the default
        # realm does not settle it either: the exemption has to hold wherever the namesake lives.
        self.setUp_user_realm2()
        self._make_password_policy_exempting_local_admins(threshold=1)
        create_db_admin(self.user.login, password="adminpw")
        try:
            self.assertEqual(401, self._auth(f"{self.user.login}@{self.realm2}", "wrongpass").status_code)
            self.assertTrue(is_user_locked(User(self.user.login, self.realm2)))

            res = self._auth(self.user.login, "adminpw")

            self.assertEqual(200, res.status_code, res.json)
        finally:
            delete_db_admin(self.user.login)

    def test_a_locked_local_admin_gets_back_in_once_the_lock_expires(self):
        # The recovery path, and the reason no separate never-lock list is needed: the lock is timed like any
        # other, so the account an operator would hunt for comes back on its own.
        self._make_password_policy(threshold=1, duration=600)
        self.assertEqual(401, self._auth(self.testadmin, "wrongpass").status_code)
        self.assertEqual(401, self._auth(self.testadmin, self.testadminpw).status_code)

        lock = self._admin_lock(self.testadmin)
        lock.lock_expires_at = utc_now() - timedelta(seconds=1)
        db.session.commit()

        res = self._auth(self.testadmin, self.testadminpw)
        self.assertEqual(200, res.status_code, res.json)
        self.assertTrue(res.json["result"]["value"]["token"], res.json)

    def test_a_user_policy_condition_exempts_the_local_admin(self):
        # Break glass for a user-target policy, which reaches local admins too: the same USER_ROLE condition
        # that exempts them from a source-IP DENY keeps the emergency account out of a lock policy.
        self._make_password_policy_exempting_local_admins(threshold=1)

        self.assertEqual(401, self._auth(self.testadmin, "wrongpass").status_code)
        self.assertIsNone(self._admin_lock(self.testadmin))
        res = self._auth(self.testadmin, self.testadminpw)
        self.assertEqual(200, res.status_code, res.json)

        # A regular user under the same policy is not exempt.
        self.assertEqual(401, self._auth("cornelius", "wrongpass").status_code)
        self.assertTrue(is_user_locked(self.user))

    def test_break_glass_local_admin_is_exempt_from_pre_auth_deny(self):
        # A blanket source-IP DENY exempts local admins by the same USER_ROLE condition a user-target policy uses
        # (see test_a_user_policy_condition_exempts_the_local_admin); this is the source-IP half, where the policy
        # applies to whoever is behind the address. Loopback is on the never-block list, hence 10.0.0.5.
        create_conditional_access_policy(
            name="ca_deny_ip", time_window_seconds=3600,
            counter_types_to_track=self._counter_types(AuthEventType.PASSWORD_FAIL),
            stages=[{"failure_threshold": 0, "error_message": "MSG-DELTA",
                     "actions": [{"action_type": str(ConditionalAccessAction.DENY), "action_value": None}]}],
            conditions=[{"condition_type": str(ConditionType.USER_ROLE),
                         "operator": str(ConditionOperator.NOT_IN),
                         "value": [str(AuthLogUserRole.ADMIN_INTERNAL)]}],
            target=ConditionalAccessTarget.SOURCE_IP, priority=1)

        # The local DB admin gets in: pre-auth the role is admin-internal, taken from g.resolved_user (before_request
        # already looked the name up), so the NOT_IN condition does not match and the policy does not apply.
        res = self._auth(self.testadmin, self.testadminpw, remote_addr="10.0.0.5")
        self.assertEqual(200, res.status_code, res.json)
        self.assertTrue(res.json["result"]["value"]["token"], res.json)

        # A regular user from the same IP is not exempt and is denied.
        res = self._auth("cornelius", "test", remote_addr="10.0.0.5")
        self.assertEqual(401, res.status_code, res.json)
        self.assertEqual("MSG-DELTA", res.json["result"]["error"]["message"])


class InitializeGateTestCase(_GateContract, ConditionalAccessApiTestCase):
    """
    The gate over ``/validate/initialize``, which hands out a passkey challenge before anybody is named. It carries
    no identity at all, so only the half of the contract that refuses a request without one applies - the source-IP
    block and the stateless decision. That is also what makes it worth gating: an endpoint that mints challenges
    for free is the one an attacker can use without an account.
    """

    endpoint_path = "/validate/initialize"
    log_user = None

    def setUp(self) -> None:
        super().setUp()
        # Without the relying-party id the endpoint fails before creating a challenge, which would let a gate test
        # pass for the wrong reason.
        set_policy("ca_rp_id", scope=SCOPE.ENROLL, action=f"{FIDO2PolicyAction.RELYING_PARTY_ID}=example.com")
        self.addCleanup(delete_policy, "ca_rp_id")

    def _authenticate(self, remote_addr: str | None = None) -> Response:
        kwargs = {"environ_base": {"REMOTE_ADDR": remote_addr}} if remote_addr else {}
        with self.app.test_request_context('/validate/initialize', method='POST',
                                           data={"type": "passkey"}, **kwargs):
            return self.app.full_dispatch_request()

    def _assert_succeeded(self, response: Response) -> None:
        self.assertEqual(200, response.status_code, response)
        self.assertTrue(response.json["detail"]["passkey"]["challenge"], response.json)
        self.assertEqual(AUTH_RESPONSE.CHALLENGE, response.json["result"]["authentication"], response.json)

    def _assert_refused(self, response: Response, message: str | None = None) -> None:
        self.assertEqual(200, response.status_code, response)
        body = response.json
        self.assertIs(False, body["result"]["value"], body)
        self.assertEqual(AUTH_RESPONSE.REJECT, body["result"]["authentication"], body)
        # The challenge is the whole point of the endpoint, so a refusal that still handed one out would refuse
        # nothing at all.
        self.assertNotIn("passkey", body.get("detail") or {}, body)
        self.assertEqual(message or str(GENERIC_AUTH_FAILURE), body["detail"]["message"], body)

    def _initialize(self, remote_addr: str | None = None) -> dict:
        kwargs = {"environ_base": {"REMOTE_ADDR": remote_addr}} if remote_addr else {}
        with self.app.test_request_context('/validate/initialize', method='POST',
                                           data={"type": "passkey"}, **kwargs):
            response = self.app.full_dispatch_request()
            self.assertEqual(200, response.status_code, response)
            return response.json

    def test_initialize_that_trips_a_block_still_hands_out_its_challenge(self):
        # /validate/initialize says result.value: false even on success, so nothing about the verdict distinguishes
        # the request that trips a stage here - what would have distinguished it is the payload, and that is handed
        # over unchanged. A source-IP policy, because the passkey flow resolves nobody - there is no user to lock.
        create_conditional_access_policy(
            name="ca_initialize_block", time_window_seconds=3600,
            counter_types_to_track=self._counter_types(AuthEventType.CHALLENGE_TRIGGERED),
            stages=[{"failure_threshold": 1, "error_message": "Blocked. Try again in about {duration}.",
                     "actions": [{"action_type": str(ConditionalAccessAction.BLOCK_IP), "action_value": 600}]}],
            target=ConditionalAccessTarget.SOURCE_IP, count_mode=str(CountMode.PER_REQUEST), priority=1)

        body = self._initialize(remote_addr="203.0.113.7")
        self.assertTrue(is_ip_blocked("203.0.113.7"))
        # The challenge it was about to return is returned, and the block is not mentioned.
        self.assertIn("passkey", body["detail"], body)
        self.assertNotIn("Blocked", body["detail"].get("message", ""), body)

        # The next attempt from that address meets the block in the pre-check and gets the reason, nothing else.
        refused = self._initialize(remote_addr="203.0.113.7")
        self.assertEqual("Blocked. Try again in about 10 minute(s).", refused["detail"]["message"], refused)
        self.assertSetEqual({"message", "threadid"}, set(refused["detail"]), refused)

    def test_initialize_cannot_feed_the_counter_that_blocked_it(self):
        # /validate/initialize writes a trackable CHALLENGE_TRIGGERED row.
        create_conditional_access_policy(
            name="ca_initialize_rate", time_window_seconds=3600,
            counter_types_to_track=self._counter_types(AuthEventType.CHALLENGE_TRIGGERED),
            stages=[{"failure_threshold": 2,
                     "actions": [{"action_type": str(ConditionalAccessAction.BLOCK_IP), "action_value": 600}]}],
            target=ConditionalAccessTarget.SOURCE_IP, count_mode=str(CountMode.PER_REQUEST), priority=1)

        # The first call is counted: one trackable CHALLENGE_TRIGGERED row, below the threshold.
        body = self._initialize(remote_addr="203.0.113.7")
        first_transaction = body["detail"]["transaction_id"]
        entries = assert_authentication_log([AuthEventType.CHALLENGE_TRIGGERED])
        assert_authentication_log_entry(entries[AuthEventType.CHALLENGE_TRIGGERED], user=None,
                                        source_ip="203.0.113.7", peer_ip="203.0.113.7",
                                        source_ip_source="REMOTE_ADDR",
                                        transaction_id=first_transaction,
                                        endpoint='/validate/initialize')
        self.assertFalse(is_ip_blocked("203.0.113.7"))

        # The second reaches the threshold, so its post-eval writes the block; two separate requests count as two
        # attempts (same_attempt=False).
        body = self._initialize(remote_addr="203.0.113.7")
        entries = assert_authentication_log([AuthEventType.CHALLENGE_TRIGGERED] * 2, same_attempt=False)
        self.assertTrue(is_ip_blocked("203.0.113.7"))
        # This call both triggered a challenge and tripped the block, and it is answered as the challenge request
        # it was: the payload is handed over exactly as on the call before it.
        self.assertIn("transaction_id", body["detail"], body)
        self.assertIn("passkey", body["detail"], body)
        # Taken from the row rather than the response only so the two are cross-checked: a transaction of its own,
        # not the first call's, naming a challenge that really was created.
        tripping_transaction = entries.all[1].transaction_id
        self.assertEqual(tripping_transaction, body["detail"]["transaction_id"], body)
        self.assertNotEqual(first_transaction, tripping_transaction, entries.all[1])
        self.assertTrue(get_challenges(transaction_id=tripping_transaction))
        assert_authentication_log_entry(entries.all[1], user=None, source_ip="203.0.113.7", peer_ip="203.0.113.7",
                                        source_ip_source="REMOTE_ADDR",
                                        transaction_id=tripping_transaction, endpoint='/validate/initialize')

        for _ in range(3):
            self._initialize(remote_addr="203.0.113.7")
        # Every further call is turned away and classified IP_BLOCKED, which is untrackable by construction, so no third
        # CHALLENGE_TRIGGERED row ever joins the two that produced the block and the count cannot be refreshed by the
        # block's own traffic.
        assert_authentication_log([AuthEventType.CHALLENGE_TRIGGERED] * 2 + [AuthEventType.IP_BLOCKED] * 3,
                                  same_attempt=False)


class RememberDeviceGateTestCase(_GateContract, _UserGateContract, _PostResponseGateContract,
                                ConditionalAccessApiTestCase):
    """
    The gate over ``/validate/remember_device``, which is not an authentication: it answers whether a device is
    recognised, through ``detail.remembered_device`` alone. So it renders with ``rid`` 1 and reports no
    ``result.authentication`` verdict, and an ordinary "not recognised" answer carries no wording - which a silent
    refusal has to match, the generic message being exactly the tell that including it on /validate/check avoids.
    """

    counted_event_type = AuthEventType.DEVICE_TOKEN_REUSED
    # One: the theft escalation revokes every device the user had, so a second reuse cannot be staged against the
    # same cookie - the first presentation after it is simply unrecognised rather than stolen again.
    requests_to_trip = 1

    def _assert_own_answer(self, response: Response) -> None:
        """Not recognised: the replay is refused as the theft it is, through the one field this endpoint answers
        through."""
        self.assertEqual(200, response.status_code, response)
        self.assertIs(False, response.json["result"]["value"], response.json)

    def _trip(self) -> Response:
        """A replayed cookie: recognition has no credential to get wrong, and a stolen one is the event a policy
        here counts. The first use rotates the cookie, so the second presentation of the same one is the theft."""
        self._recognise_device(self.api_key, self.cookie)
        return self._recognise_device(self.api_key, self.cookie)

    endpoint_path = "/validate/remember_device"

    def setUp(self) -> None:
        super().setUp()
        set_policy(name="ca_remember", scope=SCOPE.AUTH, action=PolicyAction.REMEMBER_DEVICE)
        # Strict: with no tolerated one-behind replay, a cookie a refused request had spent would come back as
        # theft rather than as a recognition, which is what these tests assert it does not do.
        self.app.config["PI_REMEMBER_DEVICE_GRACE_SECONDS"] = 0
        self.addCleanup(self.app.config.pop, "PI_REMEMBER_DEVICE_GRACE_SECONDS", None)
        self.addCleanup(delete_policy, "ca_remember")
        client, self.api_key = create_client("ca gate client", "privacyidea-cp")
        _device, self.cookie = create_remembered_device(user_identity(self.user), client.id)
        # A device is only recognised while the user has a usable token
        init_token({"type": "spass", "pin": "test", "serial": "SPASS_CA_REMEMBER"}, user=self.user)
        self.addCleanup(remove_token, "SPASS_CA_REMEMBER")

    def _authenticate(self, remote_addr: str | None = None) -> Response:
        kwargs = {"environ_base": {"REMOTE_ADDR": remote_addr}} if remote_addr else {}
        with self.app.test_request_context('/validate/remember_device', method='POST',
                                           data={"user": self.username, "realm": self.realm1},
                                           headers={"X-API-Key": self.api_key,
                                                    "Cookie": f"{PERSISTENT_COOKIE_NAME}={self.cookie}"},
                                           **kwargs):
            return self.app.full_dispatch_request()

    def _assert_succeeded(self, response: Response) -> None:
        self.assertEqual(200, response.status_code, response)
        self.assertTrue(response.json["result"]["value"], response.json)

    def _assert_refused(self, response: Response, message: str | None = None) -> None:
        self.assertEqual(200, response.status_code, response)
        body = response.json
        self.assertIs(False, body["result"]["value"], body)
        # rid 1, so no authentication verdict may appear on an endpoint that never carries one.
        self.assertNotIn("authentication", body["result"], body)
        # The one field this endpoint's clients read is answered through, or a refusal is the one answer they cannot
        # make sense of.
        self.assertIs(False, body["detail"]["remembered_device"], body)
        if message is None:
            self.assertNotIn("message", body["detail"], body)
        else:
            self.assertEqual(message, body["detail"]["message"], body)

    def _recognise_device(self, api_key: str, cookie: str, remote_addr: str | None = None):
        """Present *cookie* at /validate/remember_device as the API client holding *api_key*."""
        kwargs = {"environ_base": {"REMOTE_ADDR": remote_addr}} if remote_addr else {}
        with self.app.test_request_context('/validate/remember_device', method='POST',
                                           data={"user": "cornelius", "realm": self.realm1},
                                           headers={"X-API-Key": api_key,
                                                    "Cookie": f"{PERSISTENT_COOKIE_NAME}={cookie}"},
                                           **kwargs):
            response = self.app.full_dispatch_request()
            self.assertEqual(200, response.status_code, response)
            return response

    def _remembered_client(self):
        """The API client and live remembered device setUp registered, for the tests written against a pair."""
        return self.api_key, self.cookie

    @staticmethod
    def _remember_cookie_headers(response) -> list:
        return [value for key, value in response.headers
                if key == "Set-Cookie" and value.startswith(PERSISTENT_COOKIE_NAME + "=")]

    @staticmethod
    def _body(response) -> dict:
        """The response's answer, without the envelope fields that differ between any two requests."""
        envelope = {"id", "jsonrpc", "signature", "time", "version", "versionnumber"}
        body = {key: value for key, value in response.json.items() if key not in envelope}
        body.get("detail", {}).pop("threadid", None)
        return body

    def test_device_token_reuse_locks_the_user(self):
        # A stolen remember-device cookie is itself a DEVICE_TOKEN_REUSED event a LOCK_USER policy can act on - end
        # to end over the real endpoint and the real engine, not just the log row.
        self._make_lock_policy(counter_type=AuthEventType.DEVICE_TOKEN_REUSED, threshold=1, duration=600)
        self.assertEqual(200, self._recognise_device(self.api_key, self.cookie).status_code)  # rotates to counter 2
        self.assertEqual(200, self._recognise_device(self.api_key, self.cookie).status_code)  # stale replay -> theft

        self.assertEqual([AuthEventType.DEVICE_TOKEN_REUSED],
                         [entry.event_type for entry in get_authentication_logs()])
        self.assertTrue(is_user_locked(self.user))

    def test_a_locked_user_is_not_recognised_and_the_cookie_survives(self):
        # Recognition is what lets a client skip the second factor, so a lock has to reach it: the answer is the
        # same "not recognised" a device that was never remembered gets. The cookie is neither cleared nor spent -
        # a refused request never reads it at all - so the device still works once the lock lifts, which is what
        # distinguishes gating recognition from revoking the device.
        api_key, cookie = self._remembered_client()
        self._lock_user(utc_now() + timedelta(seconds=600))

        refused = self._recognise_device(api_key, cookie)
        self.assertFalse(refused.json["result"]["value"], refused.json)
        self.assertFalse(refused.json["detail"]["remembered_device"], refused.json)
        # Recognition is not an authentication, and a refusal must not become one: no ACCEPT/REJECT verdict, and no
        # Set-Cookie at all (the client keeps exactly the cookie it sent).
        self.assertNotIn("authentication", refused.json["result"], refused.json)
        self.assertEqual([], self._remember_cookie_headers(refused), refused.headers)

        unlock_user_by_username(self.user.login, self.user.realm)
        recognised = self._recognise_device(api_key, cookie)
        self.assertTrue(recognised.json["result"]["value"], recognised.json)

    def test_a_refusal_and_a_dead_cookie_differ_only_in_the_clearing_header(self):
        # A known and accepted limit, pinned here so it is a decision rather than a surprise. The bodies match
        # exactly, which is the property that matters: a caller cannot read a lock out of the answer. The headers
        # do not - a dead cookie is cleared, a refusal leaves the cookie alone - so a caller that already holds a
        # valid API key can distinguish the two by presenting a junk cookie. Closing that would mean clearing the
        # cookie on every refusal, costing the user their device on every temporary lock, against a party already
        # trusted with a key that can learn the same from /validate/check. If this ever changes, change it
        # deliberately.
        api_key, _cookie = self._remembered_client()

        missed = self._recognise_device(api_key, "deadbeef:1")
        self._lock_user(utc_now() + timedelta(seconds=600))
        refused = self._recognise_device(api_key, "deadbeef:1")

        self.assertEqual(self._body(missed), self._body(refused))
        self.assertEqual(1, len(self._remember_cookie_headers(missed)), missed.headers)
        self.assertEqual([], self._remember_cookie_headers(refused), refused.headers)

    def test_an_unidentified_caller_is_refused_before_conditional_access_runs(self):
        # The API-key requirement comes first, so a caller who may not ask at all cannot write a rejection - nor
        # the authentication-log row classifying it - for any username it cares to post. This is the one /validate
        # endpoint that can insist on that, and the reason the pre-check sits in the view rather than above it.
        _api_key, cookie = self._remembered_client()
        self._lock_user(utc_now() + timedelta(seconds=600))

        with self.app.test_request_context('/validate/remember_device', method='POST',
                                           data={"user": "cornelius", "realm": self.realm1},
                                           headers={"Cookie": f"{PERSISTENT_COOKIE_NAME}={cookie}"}):
            self.assertEqual(401, self.app.full_dispatch_request().status_code)

        self.assertEqual([], get_authentication_logs())

    def test_device_token_reuse_locks_the_user_out_of_recognition(self):
        # The two halves of this branch meeting: the stolen cookie is the DEVICE_TOKEN_REUSED event that locks the
        # user, and the lock then refuses recognition for a device registered *after* the theft. The device has to
        # be a fresh one: the theft escalation revokes every device the user had at the time, so recognising one of
        # those would answer false whether or not the lock is enforced, and would prove nothing about the lock.
        self._make_lock_policy(counter_type=AuthEventType.DEVICE_TOKEN_REUSED, threshold=1, duration=600)
        api_key, cookie = self._remembered_client()

        self.assertTrue(self._recognise_device(api_key, cookie).json["result"]["value"])
        self._recognise_device(api_key, cookie)  # stale counter replayed -> theft
        self.assertTrue(is_user_locked(self.user))

        fresh_client, fresh_key = create_client("ca post-theft client", "privacyidea-keycloak")
        _fresh_device, fresh_cookie = create_remembered_device(user_identity(self.user), fresh_client.id)
        refused = self._recognise_device(fresh_key, fresh_cookie)
        self.assertFalse(refused.json["result"]["value"], refused.json)
        # And it is the lock that refused it, not the cookie: the same cookie is recognised once the lock is gone.
        unlock_user_by_username(self.user.login, self.user.realm)
        self.assertTrue(self._recognise_device(fresh_key, fresh_cookie).json["result"]["value"])


class ConditionalAccessOutcomeStatisticsTestCase(ConditionalAccessApiTestCase):
    """
    The admin read side: ``/conditionalaccess/outcomes/statistics``, which reports what conditional access *did*
    rather than gating anything. It is here, and not in the policy or state API suite, because what it counts is
    produced by the engine running over real requests.
    """

    serial = "CA_HOTP"

    def setUp(self) -> None:
        super().setUp()
        init_token({"serial": self.serial, "type": "hotp", "otpkey": self.otpkey, "pin": "pin"}, user=self.user)

    def tearDown(self) -> None:
        if get_tokens(serial=self.serial):
            remove_token(self.serial)
        super().tearDown()

    def _check(self, data: dict, remote_addr: str | None = None, headers: dict | None = None) -> dict:
        kwargs = {"environ_base": {"REMOTE_ADDR": remote_addr}} if remote_addr else {}
        if headers:
            kwargs["headers"] = headers
        with self.app.test_request_context('/validate/check', method='POST', data=data, **kwargs):
            response = self.app.full_dispatch_request()
            self.assertEqual(200, response.status_code, response)
            return response.json

    def _outcome_statistics(self, query_string: dict | None = None, status: int = 200) -> dict:
        """Read the outcome history over a window around now, since the rows written here take the current time."""
        query = {"start_time": (datetime.now(UTC) - timedelta(hours=1)).isoformat(),
                 "end_time": (datetime.now(UTC) + timedelta(hours=1)).isoformat()}
        query.update(query_string or {})
        with self.app.test_request_context("/conditionalaccess/outcomes/statistics", method="GET",
                                           query_string=query, headers={"Authorization": self.at}):
            response = self.app.full_dispatch_request()
            self.assertEqual(status, response.status_code, response.json)
            return response.json

    @staticmethod
    def _lock_outcome_in(realm: str) -> int:
        """Write one request in *realm* that locked its user, i.e. an entry plus its LOCK_USER outcome."""
        event_id = log_authentication_event(event_type=AuthEventType.MFA_FAIL, resolver="res1", uid="u1", realm=realm)
        record_outcomes([ConditionalAccessOutcome(action_type=str(ConditionalAccessAction.LOCK_USER),
                                                  policy_name="p", threshold=3, event_count=3)], event_id)
        db.session.commit()
        return event_id

    @staticmethod
    def _outcome_totals(body: dict) -> dict:
        return {series["action_type"]: series["total"] for series in body["result"]["value"]["outcomes"]}

    def test_outcome_statistics_counts_the_lock_and_not_the_requests_it_turns_away(self):
        # End to end over the real engine: the second failure trips the stage and writes the LOCK_USER outcome, and
        # every request after it is turned away and logged as USER_LOCKED. Counting the event types would report five
        # "locks" for the one lock that was imposed, which is why the histogram reads the outcomes instead.
        self._make_lock_policy(counter_type=AuthEventType.PIN_FAIL, threshold=2, duration=600)
        for _ in range(5):
            self._check({"user": "cornelius", "pass": "wrongpin123456"})
        self.assertTrue(is_user_locked(self.user))

        body = self._outcome_statistics()

        self.assertDictEqual({str(ConditionalAccessAction.LOCK_USER): 1}, self._outcome_totals(body))
        self.assertEqual(1, body["result"]["value"]["window"]["total"])
        # The rejections are in the log all the same - they are simply not what this counts.
        rejections = [entry for entry in get_authentication_logs()
                      if entry.event_type == str(AuthEventType.USER_LOCKED)]
        self.assertEqual(3, len(rejections))

    def test_outcome_statistics_buckets_the_lock_and_offers_the_window_back(self):
        self._make_lock_policy(counter_type=AuthEventType.PIN_FAIL, threshold=1, duration=600)
        self._check({"user": "cornelius", "pass": "wrongpin123456"})

        value = self._outcome_statistics({"bins": 4})["result"]["value"]

        self.assertEqual(4, value["bins"]["count"])
        self.assertEqual(4, len(value["bins"]["starts"]))
        series = value["outcomes"][0]
        self.assertEqual(str(ConditionalAccessAction.LOCK_USER), series["action_type"])
        # One lock, in whichever bucket "now" fell into.
        self.assertEqual(1, sum(series["counts"]))
        self.assertEqual(4, len(series["counts"]))

    def test_outcome_statistics_separates_a_dry_run_from_a_lock_that_happened(self):
        # A dry-run policy records what it *would* have done; charting that alongside the real ones would draw locks
        # that never existed.
        self._make_lock_policy(counter_type=AuthEventType.PIN_FAIL, threshold=1, duration=600, dry_run=True)
        self._check({"user": "cornelius", "pass": "wrongpin123456"})
        self.assertFalse(is_user_locked(self.user))

        self.assertDictEqual({}, self._outcome_totals(self._outcome_statistics({"dry_run": "false"})))
        self.assertDictEqual({str(ConditionalAccessAction.LOCK_USER): 1},
                             self._outcome_totals(self._outcome_statistics({"dry_run": "true"})))

    def test_outcome_statistics_counts_only_the_locks_the_admin_may_read(self):
        # Written directly rather than tripped through /validate/check, because the point is two realms and the test
        # user lives in one. An outcome carries no realm of its own - the request it belongs to does - so this is also
        # what proves the scope is applied to the parent row.
        self._lock_outcome_in(self.realm1)
        self._lock_outcome_in("otherrealm")

        # Unscoped, the admin reads both: without this the assertion below could pass on an empty window.
        self.assertDictEqual({str(ConditionalAccessAction.LOCK_USER): 2},
                             self._outcome_totals(self._outcome_statistics()))

        set_policy("ca_authlog_realm", scope=SCOPE.ADMIN, action=PolicyAction.AUTHENTICATION_LOG_READ,
                   realm=self.realm1)
        try:
            body = self._outcome_statistics()
            self.assertDictEqual({str(ConditionalAccessAction.LOCK_USER): 1}, self._outcome_totals(body))
            self.assertEqual(1, body["result"]["value"]["window"]["total"])
        finally:
            delete_policy("ca_authlog_realm")

    def test_outcome_statistics_is_gated_by_the_log_read_action(self):
        # The same right the log listing needs, which already hands these outcomes out alongside their entries.
        set_policy("ca_other_admin", scope=SCOPE.ADMIN, action=PolicyAction.ENABLE)
        try:
            body = self._outcome_statistics(status=403)
            self.assertFalse(body["result"]["status"], body)
            self.assertIn(f"the action {PolicyAction.AUTHENTICATION_LOG_READ} is not allowed",
                          body["result"]["error"]["message"], body)
        finally:
            delete_policy("ca_other_admin")


class PollTransactionTestCase(ConditionalAccessApiTestCase):
    """
    ``/validate/polltransaction``, the one authentication-adjacent endpoint deliberately **not** gated: polling
    answers nothing and authenticates nobody, so a restriction has nothing to refuse there - and the refusal would
    come on the request that asks whether a challenge was answered rather than on the answer itself.

    Its own class because the gate contract asserts the opposite of what these do.
    """

    serial = "CA_HOTP"

    def setUp(self) -> None:
        super().setUp()
        init_token({"serial": self.serial, "type": "hotp", "otpkey": self.otpkey, "pin": "pin"}, user=self.user)

    def tearDown(self) -> None:
        if get_tokens(serial=self.serial):
            remove_token(self.serial)
        super().tearDown()

    def _check(self, data: dict, remote_addr: str | None = None) -> dict:
        kwargs = {"environ_base": {"REMOTE_ADDR": remote_addr}} if remote_addr else {}
        with self.app.test_request_context('/validate/check', method='POST', data=data, **kwargs):
            response = self.app.full_dispatch_request()
            self.assertEqual(200, response.status_code, response)
            return response.json

    def _poll(self, transaction_id: str, remote_addr: str | None = None) -> dict:
        kwargs = {"environ_base": {"REMOTE_ADDR": remote_addr}} if remote_addr else {}
        with self.app.test_request_context(f'/validate/polltransaction/{transaction_id}',
                                           method='GET', **kwargs):
            response = self.app.full_dispatch_request()
            self.assertEqual(200, response.status_code, response)
            return response.json

    def _create_hotp_challenge(self) -> str:
        """Trigger a real challenge for cornelius' HOTP token (owned by cornelius)
        via /validate/check and return its transaction_id."""
        set_policy(name="ca_cr", scope=SCOPE.AUTH, action=f"{PolicyAction.CHALLENGERESPONSE}=hotp")
        try:
            body = self._check({"user": "cornelius", "pass": "pin"})
            self.assertEqual("CHALLENGE", body["result"]["authentication"], body)
            return body["detail"]["transaction_id"]
        finally:
            delete_policy("ca_cr")

    def test_polltransaction_is_not_gated(self):
        # The one authentication-related endpoint conditional access deliberately does not gate. A poll is a status
        # read: it carries no authentication event, cannot advance a counter, and reveals only the challenge's own
        # status. Gating it replaced detail.challenge_status - the field a client acts on, and the only channel that
        # could tell a poller to stop - with a message no shipped client reads.
        #
        # So a locked owner and a blocked source IP both keep polling normally, and the lock is enforced where it
        # decides something: on the /validate/check that would complete the login (asserted at the end).
        transaction_id = self._create_hotp_challenge()
        self._lock_user(utc_now() + timedelta(seconds=600))
        self._block_ip_for("203.0.113.7")
        logs_before = len(get_authentication_logs())

        for label, kwargs in (("locked owner", {}), ("blocked source IP", {"remote_addr": "203.0.113.7"})):
            body = self._poll(transaction_id, **kwargs)
            # The polling contract holds: the status the client reads, not a rejection message.
            self.assertEqual("pending", body["detail"]["challenge_status"], f"{label}: {body}")
            self.assertNotIn("message", body["detail"], f"{label}: {body}")

        # Still no authentication-log row and no outcome: polling accumulates nothing, gated or not.
        self.assertListEqual([], _rows_since(logs_before))
        self.assertEqual(0, get_ca_session().query(ConditionalAccessOutcome).count())

        # And the lock does bite the moment the request actually authenticates something.
        refused = self._check({"user": "cornelius", "pass": "pin755224"})
        self.assertFalse(refused["result"]["value"], refused)
        self.assertEqual(str(GENERIC_AUTH_FAILURE), refused["detail"]["message"], refused)

    def test_enforced_deny_records_its_outcome_on_the_rejection_row(self):
        # The pre-check writes the ACCESS_DENIED row, and the DENY outcome the engine returned - buffered on the context
        # because no row existed yet at decision time - is recorded against it.
        self._make_decision_policy(name="ca_deny", counter_type=AuthEventType.MFA_FAIL,
                                   threshold=0, action=ConditionalAccessAction.DENY)
        body = self._check({"user": "cornelius", "pass": "pin755224"})
        self.assertFalse(body["result"]["value"], body)

        entries = get_authentication_logs()
        self.assertListEqual([AuthEventType.ACCESS_DENIED], [entry.event_type for entry in entries])
        outcomes = get_outcomes(entries[0].id)
        self.assertEqual(1, len(outcomes))
        self.assertEqual(str(ConditionalAccessAction.DENY), outcomes[0].action_type)
        self.assertEqual("ca_deny", outcomes[0].policy_name)
        self.assertFalse(outcomes[0].dry_run)

    def test_a_rejection_is_not_fed_back_into_the_engine(self):
        # A rejection must not be evaluated, since counting it would let the lock feed itself: the row exists, no policy
        # tracks its type, and the lock is unchanged by the rejected request.
        self._make_lock_policy(counter_type=AuthEventType.MFA_FAIL, threshold=1, duration=600)
        self._check({"user": "cornelius", "pass": "pin000000"})
        self.assertTrue(is_user_locked(self.user))
        locked_until = db.session.get(UserLockState, (self.user.resolver, self.user.uid,
                                                        self.user.realm)).lock_expires_at

        logs_before = len(get_authentication_logs())
        self._check({"user": "cornelius", "pass": "pin000000"})

        self.assertListEqual([AuthEventType.USER_LOCKED], _rows_since(logs_before))
        # The lock was neither refreshed nor escalated by its own rejection.
        self.assertEqual(locked_until, db.session.get(UserLockState, (self.user.resolver, self.user.uid,
                                                                        self.user.realm)).lock_expires_at)

    def test_polltransaction_does_not_write_authentication_log(self):
        # Polling must not write an authentication-log row, since the smartphone's answer is logged at /ttype/push and
        # logging here too would double-count; only the trigger row from creating the challenge should exist.
        transaction_id = self._create_hotp_challenge()
        logs_before = len(get_authentication_logs())
        body = self._poll(transaction_id)
        self.assertEqual("pending", body["detail"]["challenge_status"], body)
        self.assertEqual(logs_before, len(get_authentication_logs()))

    # The /ttype/push authentication-path pre-check (locked owner / blocked IP rejected, enrollment not gated) is
    # covered end-to-end with real signed push answers in tests/test_api_push_validate.py (test_18e / test_18f),
    # since the pre-check lives in the push token's _api_endpoint_post auth branch.


class SuspendedApiKeyTestCase(ConditionalAccessApiTestCase):
    """
    What a suspended API client's header does to conditional access: nothing. The signal is recorded beside the
    request's real outcome and never taken *as* it, or whoever still holds a revoked key could switch the engine
    off for any account by sending the header with every guess.
    """

    serial = "CA_HOTP"

    def setUp(self) -> None:
        super().setUp()
        init_token({"serial": self.serial, "type": "hotp", "otpkey": self.otpkey, "pin": "pin"}, user=self.user)

    def tearDown(self) -> None:
        if get_tokens(serial=self.serial):
            remove_token(self.serial)
        super().tearDown()

    def _check(self, data: dict, remote_addr: str | None = None, headers: dict | None = None) -> dict:
        kwargs = {"environ_base": {"REMOTE_ADDR": remote_addr}} if remote_addr else {}
        if headers:
            kwargs["headers"] = headers
        with self.app.test_request_context('/validate/check', method='POST', data=data, **kwargs):
            response = self.app.full_dispatch_request()
            self.assertEqual(200, response.status_code, response)
            return response.json

    def _suspended_key(self) -> str:
        """An API key whose client an administrator has suspended - real and well-formed, but not identifying."""
        client, api_key = create_client("ca suspended client", "privacyidea-cp")
        update_client(client.id, status="suspended")
        return api_key

    def test_a_suspended_api_key_does_not_suppress_the_policy_on_the_real_outcome(self):
        # A suspended key is reported on the way out of every endpoint, after the view has staged what the request
        # actually was. If that client signal were taken as the request's classification, the engine would be asked
        # about it instead of about the failure - and whoever still holds a disabled key could switch conditional
        # access off for any account by sending the header with every guess. Suspending a key is an administrator's
        # revocation, so it must not hand its holder a capability the active key never had.
        self._make_lock_policy(counter_type=AuthEventType.MFA_FAIL, threshold=3, duration=600)
        headers = {"X-API-Key": self._suspended_key()}

        for _ in range(3):
            self._check({"user": "cornelius", "pass": "pin000000"}, headers=headers)

        self.assertTrue(is_user_locked(self.user))
        # The signal is still recorded beside each failure, which is the point of it - it just does not classify.
        self.assertEqual(3, sum(1 for entry in get_authentication_logs()
                                if entry.event_type == AuthEventType.SUSPENDED_API_KEY_USED))

    def test_a_suspended_api_key_does_not_suppress_a_source_ip_block(self):
        # The same for the per-IP half, which is the only conditional-access control covering password guessing that
        # never names a token. Threshold 1 because a source-IP policy counts DISTINCT_USERS by default and one user
        # guessing is one of them; the point here is that the policy is asked about the failure at all.
        self._make_block_ip_policy(counter_type=AuthEventType.MFA_FAIL, threshold=1, duration=600)
        headers = {"X-API-Key": self._suspended_key()}

        self._check({"user": "cornelius", "pass": "pin000000"}, remote_addr="203.0.113.9", headers=headers)

        self.assertTrue(is_ip_blocked("203.0.113.9"))

    def test_a_suspended_api_key_is_still_recorded_on_a_request_that_authenticated_nothing(self):
        # The signal is written wherever a disabled key is presented, including where the endpoint refuses the
        # request outright - that visibility is what it is for, now that no policy can count it.
        api_key = self._suspended_key()

        with self.app.test_request_context('/validate/capabilities', method='GET',
                                           environ_base={"REMOTE_ADDR": "203.0.113.10"},
                                           headers={"X-API-Key": api_key}):
            self.assertEqual(401, self.app.full_dispatch_request().status_code)

        self.assertEqual([AuthEventType.SUSPENDED_API_KEY_USED],
                         [entry.event_type for entry in get_authentication_logs()])


class ConditionalAccessEngineOverRequestsTestCase(ConditionalAccessApiTestCase):
    """
    What the engine does with the events real requests log: thresholds, windows, escalation, dry run, the wording
    two policies restricting one subject settle on, the identity a rewritten request is decided for, and the single
    row written at teardown.

    None of it is specific to ``/validate/check``, which is only the vehicle - the engine is reached from the same
    place on every endpoint, and the gate contract is where the per-endpoint half is asserted. It runs over requests
    rather than against the engine directly because that is what proves the seam exists at all; the logic itself is
    covered far more thoroughly, and with control over ``now``, in test_lib_conditional_access_engine.py.
    """

    serial = "CA_HOTP"

    def setUp(self) -> None:
        super().setUp()
        init_token({"serial": self.serial, "type": "hotp", "otpkey": self.otpkey, "pin": "pin"}, user=self.user)

    def tearDown(self) -> None:
        if get_tokens(serial=self.serial):
            remove_token(self.serial)
        super().tearDown()

    def _check(self, data: dict, remote_addr: str | None = None, headers: dict | None = None) -> dict:
        kwargs = {"environ_base": {"REMOTE_ADDR": remote_addr}} if remote_addr else {}
        if headers:
            kwargs["headers"] = headers
        with self.app.test_request_context('/validate/check', method='POST', data=data, **kwargs):
            response = self.app.full_dispatch_request()
            self.assertEqual(200, response.status_code, response)
            return response.json

    def _failcount(self) -> int:
        return get_tokens(serial=self.serial)[0].token.failcount



    # --- counting real requests: a threshold met, missed, reset, or declined ----------------------------

    def test_user_locked_after_threshold_failures(self):
        # 3 wrong OTPs (correct PIN) within the window -> MFA_FAIL -> 10-minute lock.
        self._make_lock_policy(counter_type=AuthEventType.MFA_FAIL, threshold=3, duration=600)

        for _ in range(3):
            body = self._check({"user": "cornelius", "pass": "pin000000"})
            self.assertFalse(body["result"]["value"], body)

        # The three MFA_FAIL events tripped the stage and locked the user.
        self.assertEqual(3, len(get_authentication_logs()))
        self.assertEqual([AuthEventType.MFA_FAIL] * 3,
                         [entry.event_type for entry in get_authentication_logs()])
        self.assertTrue(is_user_locked(self.user))

        # The next request is rejected by the pre-check: no further token logic, and the rejection classifies it.
        body = self._check({"user": "cornelius", "pass": "pin755224"})
        self.assertFalse(body["result"]["value"], body)
        entries = assert_authentication_log([AuthEventType.MFA_FAIL] * 3 + [AuthEventType.USER_LOCKED],
                                            same_attempt=False)
        assert_authentication_log_entry(entries.all[-1], user=self.user, endpoint='/validate/check')

    def test_a_lock_that_was_never_written_does_not_refuse_its_own_request(self):
        # A restricting action that did not restrict anything must not turn its own request into a rejection: the
        # response would say what a lock says while no lock exists, and the very next request would authenticate.
        # Here the duration cannot be read (action_value uses a key parse_lock_duration_seconds does not look at),
        # so the write is skipped - the same shape as a BLOCK_IP on a request with no source IP, or a write that
        # fails outright.
        #
        # Written straight through the ORM rather than create_conditional_access_policy: the CRUD layer now
        # validates action_value at write time and would reject this shape outright, so this simulates a row
        # written before that rule existed (or straight to the database) to exercise the engine's own defense.
        policy = ConditionalAccessPolicy(
            name="ca_lock_unusable", time_window_seconds=3600, priority=1,
            target=str(ConditionalAccessTarget.USER),
            counter_types_to_track=self._counter_types(AuthEventType.PIN_FAIL))
        policy.stages = [ConditionalAccessPolicyStage(
            failure_threshold=1,
            actions=[ConditionalAccessStageAction(action_type=str(ConditionalAccessAction.LOCK_USER),
                                                  action_value={"lock_duration_seconds": 600})])]
        db.session.add(policy)
        db.session.commit()

        body = self._check({"user": "cornelius", "pass": "wrongpin"})
        # The token failure is still the reason the request failed, and still says so.
        self.assertEqual("wrong otp pin", body["detail"]["message"], body)
        self.assertEqual(AUTH_RESPONSE.REJECT, body["result"]["authentication"], body)
        self.assertFalse(is_user_locked(self.user))
        # Nothing ran, so nothing is recorded as having happened on the row this request wrote.
        entries = get_authentication_logs()
        self.assertListEqual([], list(get_outcomes(entries[-1].id)))
        # And the next request is not refused, which is the disagreement the rejection would have created.
        body = self._check({"user": "cornelius", "pass": "pin755224"})
        self.assertTrue(body["result"]["value"], body)

    def test_a_lock_that_is_not_in_force_does_not_refuse_its_own_request(self):
        # The other way a restriction can fail to happen: the write reports success, but nothing can be read back
        # from the row it claims to have written - what a lock keyed differently from the pre-check's lookup does.
        # Since no later request would be refused by it, this one must not be answered as a rejection either, and
        # nothing may be recorded as having restricted it. Simulated by making the engine's read miss, which is
        # exactly the disagreement between writer and reader that the check exists to catch.
        create_conditional_access_policy(
            name="ca_lock_unverifiable", time_window_seconds=3600, priority=1,
            counter_types_to_track=self._counter_types(AuthEventType.PIN_FAIL),
            stages=[{"failure_threshold": 1, "error_message": "MSG-UNVERIFIABLE",
                     "actions": [{"action_type": str(ConditionalAccessAction.LOCK_USER), "action_value": 600}]}],
            target=ConditionalAccessTarget.USER)

        with mock.patch.object(ca_engine, "get_subject_lock", return_value=None):
            body = self._check({"user": "cornelius", "pass": "wrongpin"})

        # The token failure is still the reason the request failed, and still says so - the stage's wording is
        # nowhere in the response, because the lock it describes was never established.
        self.assertEqual("wrong otp pin", body["detail"]["message"], body)
        self.assertEqual(AUTH_RESPONSE.REJECT, body["result"]["authentication"], body)
        self.assertNotIn("MSG-UNVERIFIABLE", str(body), body)
        # And nothing is recorded as having happened on the row this request wrote.
        self.assertListEqual([], list(get_outcomes(get_authentication_logs()[-1].id)))

    def test_a_stage_whose_lock_was_skipped_still_says_nothing_about_it(self):
        # The other half of the same rule, and the reason "did it restrict anything" and "may it speak" are two
        # questions: the stage's one error message describes the lock it aimed at, so a stage that only managed to
        # send its mail must not append that sentence - a lock that is not in force, carrying a {duration} there is
        # nothing to substitute against - to a failure it did not cause.
        #
        # Written straight through the ORM: the CRUD layer now validates action_value at write time and would
        # reject the unusable LOCK_USER duration and the incomplete EMAIL_ADMIN value outright, so this simulates
        # rows written before that rule existed.
        policy = ConditionalAccessPolicy(
            name="ca_lock_unusable", time_window_seconds=3600, priority=1,
            target=str(ConditionalAccessTarget.USER),
            counter_types_to_track=self._counter_types(AuthEventType.PIN_FAIL))
        policy.stages = [ConditionalAccessPolicyStage(
            failure_threshold=1, error_message="Your account is locked. Try again in about {duration}.",
            actions=[ConditionalAccessStageAction(action_type=str(ConditionalAccessAction.LOCK_USER),
                                                  action_value={"lock_duration_seconds": 600}),
                    ConditionalAccessStageAction(action_type=str(ConditionalAccessAction.EMAIL_ADMIN),
                                                  action_value={"recipient": "admin@example.com"})])]
        db.session.add(policy)
        db.session.commit()

        with mock.patch("privacyidea.lib.conditional_access.engine._send_action_email", return_value=True):
            body = self._check({"user": "cornelius", "pass": "wrongpin"})
        self.assertEqual("wrong otp pin", body["detail"]["message"], body)
        self.assertFalse(is_user_locked(self.user))
        # The mail did go out, so that much is history; the lock that never happened is not.
        entries = get_authentication_logs()
        self.assertListEqual([str(ConditionalAccessAction.EMAIL_ADMIN)],
                             [outcome.action_type for outcome in get_outcomes(entries[-1].id)])

    def test_dry_run_lock_policy_persists_outcome_but_never_locks(self):
        # A dry-run LOCK_USER policy never locks the user, but the triggering request's own
        # authentication_log row records what the policy would have done.
        self._make_lock_policy(counter_type=AuthEventType.MFA_FAIL, threshold=3, duration=600, dry_run=True)

        for _ in range(3):
            body = self._check({"user": "cornelius", "pass": "pin000000"})
            self.assertFalse(body["result"]["value"], body)

        entries = get_authentication_logs()
        self.assertEqual([AuthEventType.MFA_FAIL] * 3, [entry.event_type for entry in entries])
        # Never actually enforced.
        self.assertFalse(is_user_locked(self.user))

        # The triggering (third) request's row carries the dry-run outcome end to end: the engine returned an outcome
        # and the request context recorded it against the row it judged.
        outcomes = get_outcomes(entries[-1].id)
        self.assertEqual(1, len(outcomes))
        outcome = outcomes[0]
        self.assertTrue(outcome.dry_run)
        self.assertEqual("ca_lock", outcome.policy_name)
        self.assertEqual(3, outcome.threshold)
        self.assertEqual(3, outcome.event_count)
        self.assertEqual(str(ConditionalAccessAction.LOCK_USER), outcome.action_type)
        # The expiry the lock would have had, so a dry run reads like the enforced one.
        self.assertIn("expires_at", outcome.info)
        # The earlier rows, which did not trip the threshold, carry nothing.
        self.assertListEqual([], list(get_outcomes(entries[0].id)))

        # The user can still authenticate normally afterward -- never actually locked.
        body = self._check({"user": "cornelius", "pass": "pin755224"})
        self.assertTrue(body["result"]["value"], body)

    def test_lock_write_does_not_corrupt_transaction(self):
        # The engine writes each action inside its own guarded transaction on the conditional-access session (not the
        # shared request session), so a request that writes more than once never raises a transaction error. Two
        # policies tripping in one request force a second write; this asserts the post-eval helper's logger stays quiet
        # through the full /validate/check flow. A per-user lock (threshold 1) and a source-IP block (threshold 3
        # distinct users) are configured so cornelius's single failing request, as the third distinct user on the
        # pre-sprayed IP, trips both at once.
        ip = "203.0.113.9"
        self._make_lock_policy(counter_type=AuthEventType.MFA_FAIL, threshold=1, duration=600, priority=1)
        self._make_block_ip_policy(counter_type=AuthEventType.MFA_FAIL, threshold=3, duration=900, priority=2)
        self._seed_ip_events(ip, AuthEventType.MFA_FAIL, n_users=2)
        with self.assertNoLogs("privacyidea.api.lib.utils", level="WARNING"):
            body = self._check({"user": "cornelius", "pass": "pin000000"}, remote_addr=ip)
            self.assertFalse(body["result"]["value"], body)
        # Both policies' writes landed and the transaction was never corrupted.
        self.assertTrue(is_user_locked(self.user))
        self.assertTrue(is_ip_blocked(ip))

    def test_lock_fires_once_at_exact_threshold(self):
        # A LOCK action fires once, exactly at its threshold: once expired, failures that push the count above threshold
        # 3 do not re-fire the same stage. A successful login resets the count, so climbing back to exactly 3 re-locks.
        self._make_lock_policy(counter_type=AuthEventType.MFA_FAIL, threshold=3, duration=600)
        for _ in range(3):
            self.assertFalse(is_user_locked(self.user))
            self._check({"user": "cornelius", "pass": "pin000000"})
        self.assertTrue(is_user_locked(self.user))

        # The lock runs out while the original failures are still in the window.
        state = db.session.get(UserLockState,
                               (self.user.resolver, self.user.uid, self.user.realm))
        state.lock_expires_at = utc_now() - timedelta(seconds=10)
        db.session.commit()
        self.assertFalse(is_user_locked(self.user))

        # A further failure pushes the count to 4, past the threshold-3 stage, so it does not re-fire and the user stays
        # unlocked.
        body = self._check({"user": "cornelius", "pass": "pin000000"})
        self.assertFalse(body["result"]["value"], body)
        self.assertFalse(is_user_locked(self.user))

        # A successful login resets the counter; climbing back to exactly 3 re-locks.
        body = self._check({"user": "cornelius", "pass": "pin755224"})
        self.assertTrue(body["result"]["value"], body)
        for _ in range(3):
            self.assertFalse(is_user_locked(self.user))
            self._check({"user": "cornelius", "pass": "pin000000"})
        self.assertTrue(is_user_locked(self.user))

    def test_below_threshold_does_not_lock(self):
        self._make_lock_policy(counter_type=AuthEventType.MFA_FAIL, threshold=3, duration=600)
        for _ in range(2):
            self._check({"user": "cornelius", "pass": "pin000000"})
        self.assertFalse(is_user_locked(self.user))
        # A subsequent valid authentication still succeeds.
        body = self._check({"user": "cornelius", "pass": "pin755224"})
        self.assertTrue(body["result"]["value"], body)

    def test_successful_login_resets_failure_count(self):
        # A completed login clears the accumulated failures, so the lock counts only failures made after the success and
        # a legitimate user who just logged in is not re-locked by a single later typo.
        self._make_lock_policy(counter_type=AuthEventType.MFA_FAIL, threshold=3, duration=600)
        # Two failures (below the threshold), then a valid authentication.
        for _ in range(2):
            self._check({"user": "cornelius", "pass": "pin000000"})
        body = self._check({"user": "cornelius", "pass": "pin755224"})
        self.assertTrue(body["result"]["value"], body)

        # Two more failures: without the reset this would reach 4 >= 3 and lock, but the reset means only these two
        # post-login failures count, so the user stays unlocked.
        for _ in range(2):
            self._check({"user": "cornelius", "pass": "pin000000"})
        self.assertFalse(is_user_locked(self.user))

        # A third post-login failure reaches the threshold and locks.
        self._check({"user": "cornelius", "pass": "pin000000"})
        self.assertTrue(is_user_locked(self.user))

    # --- the per-address count, and escalating across two policies --------------------------------------

    def test_ip_blocked_after_spraying_distinct_users(self):
        # An IP that fails against many DISTINCT users (spraying) trips a BLOCK_IP
        # stage and is blocked - a single user's own repeated failures never would.
        self._make_block_ip_policy(counter_type=AuthEventType.MFA_FAIL, threshold=3, duration=600)
        attacker_ip = "203.0.113.7"
        # Two other users already sprayed from this IP (below the threshold of 3).
        self._seed_ip_events(attacker_ip, AuthEventType.MFA_FAIL, n_users=2)
        # cornelius is the third distinct user: his failing request trips the block.
        body = self._check({"user": "cornelius", "pass": "pin000000"}, remote_addr=attacker_ip)
        self.assertFalse(body["result"]["value"], body)

        self.assertTrue(is_ip_blocked(attacker_ip))
        # The user themselves is not locked - only the IP was blocked.
        self.assertFalse(is_user_locked(self.user))

        # The next request from that IP is rejected by the pre-check, even with valid credentials.
        logs_before = len(get_authentication_logs())
        body = self._check({"user": "cornelius", "pass": "pin755224"}, remote_addr=attacker_ip)
        self.assertFalse(body["result"]["value"], body)
        self.assertListEqual([AuthEventType.IP_BLOCKED], _rows_since(logs_before))

    def test_escalation_to_permanent_lock_after_lock_expiry(self):
        # Escalation across two user policies: a temp lock at threshold 2, then a
        # PERMANENT_LOCK_USER at the higher threshold 3. This pins the INTENTIONAL
        # behaviour (per the chosen design): attempts made WHILE the user is
        # temp-locked are rejected at the pre-check and never counted, so the
        # escalation only happens once the lock expires and the user fails again.
        # A policy's priority does NOT preempt the temp lock - lock/block policies
        # both fire when both thresholds are met, regardless of priority.
        self._make_lock_policy(counter_type=AuthEventType.MFA_FAIL, threshold=2, duration=60)
        create_conditional_access_policy(
            name="ca_permlock", time_window_seconds=3600,
            counter_types_to_track=self._counter_types(AuthEventType.MFA_FAIL),
            stages=[{"failure_threshold": 3,
                     "actions": [{"action_type": str(ConditionalAccessAction.PERMANENT_LOCK_USER),
                             "action_value": None}]}],
            target=ConditionalAccessTarget.USER, priority=99)
        key = (self.user.resolver, self.user.uid, self.user.realm)

        # Two failures -> temp-locked, not yet permanently locked (count 2 < 3).
        for _ in range(2):
            self._check({"user": "cornelius", "pass": "pin000000"})
        self.assertTrue(is_user_locked(self.user))
        self.assertIsNotNone(db.session.get(UserLockState, key).lock_expires_at)  # timed

        # Hammering during the lock is rejected at the pre-check and logged as USER_LOCKED, a type no policy tracks, so
        # the MFA_FAIL count stays frozen at 2 and never escalates to the permanent lock.
        logs_locked = len(get_authentication_logs())
        for _ in range(3):
            body = self._check({"user": "cornelius", "pass": "pin000000"})
            self.assertFalse(body["result"]["value"], body)
        self.assertListEqual([AuthEventType.USER_LOCKED] * 3, _rows_since(logs_locked))
        self.assertEqual(2, len([entry for entry in get_authentication_logs()
                                 if entry.event_type == AuthEventType.MFA_FAIL]))
        self.assertIsNotNone(db.session.get(UserLockState, key).lock_expires_at)  # still timed

        # Expire the lock; the next failure reaches count 3 and escalates, permanently locking the user (lock_expires_at
        # is None).
        state = db.session.get(UserLockState, key)
        state.lock_expires_at = utc_now() - timedelta(seconds=10)
        db.session.commit()
        body = self._check({"user": "cornelius", "pass": "pin000000"})
        self.assertFalse(body["result"]["value"], body)
        state = db.session.get(UserLockState, key)
        self.assertIsNotNone(state)
        self.assertIsNone(state.lock_expires_at)
        self.assertTrue(is_user_locked(self.user))

    # --- DENY -----------------------------------------------------------------

    def test_deny_policy_rejects_after_threshold(self):
        self._make_decision_policy(name="ca_deny", counter_type=AuthEventType.MFA_FAIL,
                                   threshold=3, action=ConditionalAccessAction.DENY)
        for _ in range(3):
            body = self._check({"user": "cornelius", "pass": "pin000000"})
            self.assertFalse(body["result"]["value"], body)
        self.assertEqual(3, len(get_authentication_logs()))

        # The 4th request, even with a valid OTP, is denied pre-auth as a stateless reject classified ACCESS_DENIED that
        # persists no lock.
        logs_before = len(get_authentication_logs())
        body = self._check({"user": "cornelius", "pass": "pin755224"})
        self.assertFalse(body["result"]["value"], body)
        self.assertEqual(str(GENERIC_AUTH_FAILURE), body["detail"]["message"], body)
        self.assertListEqual([AuthEventType.ACCESS_DENIED], _rows_since(logs_before))
        self.assertFalse(is_user_locked(self.user))

    def test_condition_exempts_a_subject_from_a_deny(self):
        # An exemption is a condition on the denying policy itself: an always-met DENY that excludes this user's
        # realm never applies to them, so a valid login still succeeds.
        create_conditional_access_policy(
            name="ca_deny_except_realm", time_window_seconds=3600,
            counter_types_to_track=self._counter_types(AuthEventType.MFA_FAIL),
            stages=[{"failure_threshold": 0,
                     "actions": [{"action_type": str(ConditionalAccessAction.DENY), "action_value": None}]}],
            conditions=[{"condition_type": str(ConditionType.USER_REALM),
                         "operator": str(ConditionOperator.NOT_IN),
                         "value": [self.user.realm]}],
            target=ConditionalAccessTarget.USER, priority=1)
        body = self._check({"user": "cornelius", "pass": "pin755224"})
        self.assertTrue(body["result"]["value"], body)

    # --- one policy's threshold shadowing another's -----------------------------------------------------
    # A DENY whose threshold is lower than a LOCK_USER threshold shadows the lock: a denied request writes no
    # log row, so the failure count freezes below the lock's threshold and the lock is never reached. The
    # pre-check's own order - lock, then block, then decision - is asserted in the gate contract.

    def test_deny_with_lower_threshold_shadows_lock_policy(self):
        # A DENY threshold below a LOCK_USER threshold catches first: once met,
        # every further request is rejected pre-auth without writing a log row,
        # so the failure count freezes at the DENY threshold and the persistent
        # lock never engages. Intentional: the stateless DENY self-heals as the
        # failures age out of its window, whereas the lock would persist.
        self._make_decision_policy(name="ca_deny", counter_type=AuthEventType.MFA_FAIL,
                                   threshold=3, action=ConditionalAccessAction.DENY, priority=1)
        self._make_lock_policy(counter_type=AuthEventType.MFA_FAIL, threshold=5, duration=600, priority=2)

        for _ in range(3):
            body = self._check({"user": "cornelius", "pass": "pin000000"})
            self.assertFalse(body["result"]["value"], body)
        self.assertEqual(3, len(get_authentication_logs()))

        # Further failing attempts are denied by the pre-check. They are logged as ACCESS_DENIED, which no policy
        # may track, so the tracked MFA_FAIL count stays at 3 and the LOCK_USER threshold of 5 is never
        # reached.
        logs_before = len(get_authentication_logs())
        for _ in range(3):
            body = self._check({"user": "cornelius", "pass": "pin000000"})
            self.assertFalse(body["result"]["value"], body)
        self.assertListEqual([AuthEventType.ACCESS_DENIED] * 3, _rows_since(logs_before))
        self.assertEqual(3, len([entry for entry in get_authentication_logs()
                                 if entry.event_type == AuthEventType.MFA_FAIL]))
        self.assertFalse(is_user_locked(self.user))





    # --- two policies restricting the same subject in one request ---------------

    def _lock_policy_named(self, name, priority, message, duration, action=ConditionalAccessAction.LOCK_USER) -> None:
        create_conditional_access_policy(
            name=name, time_window_seconds=3600,
            counter_types_to_track=self._counter_types(AuthEventType.PIN_FAIL),
            stages=[{"failure_threshold": 1, "error_message": message,
                     "actions": [{"action_type": str(action), "action_value": duration}]}],
            target=ConditionalAccessTarget.USER, priority=priority)

    def test_a_policy_restating_the_lock_does_not_replace_its_wording(self):
        # Two policies lock the same user for the same duration in one request, so the second changes nothing about
        # the restriction. Policies run in priority order, so the wording in force is the higher-priority one's -
        # and stays that way, rather than being replaced by a silence the second policy may well have chosen
        # deliberately.
        self._lock_policy_named("ca_worded", 1, "Locked. Try again in about {duration}.", 600)
        self._lock_policy_named("ca_silent", 2, None, 600)

        self._check({"user": "cornelius", "pass": "wrongpin"})
        self.assertEqual("Locked. Try again in about {duration}.", get_user_lock(self.user).error_message)
        # Only the write that took effect is history; the one that changed nothing is not. Read before the next
        # request, whose own row is the rejection and carries no outcome of its own.
        entries = get_authentication_logs()
        self.assertListEqual(["ca_worded"], [outcome.policy_name for outcome in get_outcomes(entries[-1].id)])
        # The wording reaches the user on the request the lock refuses, not on the one that wrote it.
        body = self._check({"user": "cornelius", "pass": "wrongpin"})
        self.assertEqual("Locked. Try again in about 10 minute(s).", body["detail"]["message"], body)

    def test_a_permanent_lock_restated_keeps_the_first_wording(self):
        # The same for two permanent locks, where there is no expiry to compare at all.
        self._lock_policy_named("ca_worded", 1, "Your account is locked.", None,
                                action=ConditionalAccessAction.PERMANENT_LOCK_USER)
        self._lock_policy_named("ca_silent", 2, None, None, action=ConditionalAccessAction.PERMANENT_LOCK_USER)

        self._check({"user": "cornelius", "pass": "wrongpin"})
        body = self._check({"user": "cornelius", "pass": "wrongpin"})
        self.assertEqual("Your account is locked.", body["detail"]["message"], body)

    def test_a_stronger_lock_still_brings_its_own_wording(self):
        # Unchanged by the above: strengthening is not restating, so the policy that lengthens the lock describes
        # the lock it left behind - the message travels with the expiry.
        self._lock_policy_named("ca_short", 1, "Locked. Try again in about {duration}.", 600)
        self._lock_policy_named("ca_long", 2, "Locked for a while.", 3600)

        self._check({"user": "cornelius", "pass": "wrongpin"})
        self.assertAlmostEqual(3600, get_user_lock(self.user).seconds_remaining, delta=10)
        body = self._check({"user": "cornelius", "pass": "wrongpin"})
        self.assertEqual("Locked for a while.", body["detail"]["message"], body)

    def test_a_weaker_lock_is_still_declined_wording_and_all(self):
        # And so is declining: the shorter lock neither shortens the restriction nor gets to describe it.
        self._lock_policy_named("ca_long", 1, "Locked for a while.", 3600)
        self._lock_policy_named("ca_short", 2, "Locked. Try again in about {duration}.", 600)

        self._check({"user": "cornelius", "pass": "wrongpin"})
        self.assertAlmostEqual(3600, get_user_lock(self.user).seconds_remaining, delta=10)
        body = self._check({"user": "cornelius", "pass": "wrongpin"})
        self.assertEqual("Locked for a while.", body["detail"]["message"], body)

    def _block_policy_named(self, name, priority, message, duration,
                            action=ConditionalAccessAction.BLOCK_IP) -> None:
        create_conditional_access_policy(
            name=name, time_window_seconds=3600,
            counter_types_to_track=self._counter_types(AuthEventType.PIN_FAIL),
            stages=[{"failure_threshold": 1, "error_message": message,
                     "actions": [{"action_type": str(action), "action_value": duration}]}],
            target=ConditionalAccessTarget.SOURCE_IP, count_mode=CountMode.PER_REQUEST, priority=priority)

    def test_a_policy_restating_the_block_does_not_replace_its_wording(self):
        # The source-IP counterpart: two policies block the same address for the same duration in one request, so
        # the second changes nothing and the higher-priority policy's wording - or its deliberate silence - stands.
        self._block_policy_named("ca_ip_worded", 1, "Blocked. Try again in about {duration}.", 600)
        self._block_policy_named("ca_ip_silent", 2, None, 600)

        self._check({"user": "cornelius", "pass": "wrongpin"}, remote_addr=BLOCKED_IP)
        self.assertEqual("Blocked. Try again in about {duration}.", get_ip_block(BLOCKED_IP).error_message)
        # Only the write that took effect is history. Read before the next request, whose own row is the rejection.
        entries = get_authentication_logs()
        self.assertListEqual(["ca_ip_worded"], [outcome.policy_name for outcome in get_outcomes(entries[-1].id)])
        body = self._check({"user": "cornelius", "pass": "wrongpin"}, remote_addr=BLOCKED_IP)
        self.assertEqual("Blocked. Try again in about 10 minute(s).", body["detail"]["message"], body)

    def test_a_permanent_block_restated_keeps_the_first_wording(self):
        self._block_policy_named("ca_ip_worded", 1, "Access from your address is blocked.", None,
                                 action=ConditionalAccessAction.PERMANENT_BLOCK_IP)
        self._block_policy_named("ca_ip_silent", 2, None, None, action=ConditionalAccessAction.PERMANENT_BLOCK_IP)

        self._check({"user": "cornelius", "pass": "wrongpin"}, remote_addr=BLOCKED_IP)
        body = self._check({"user": "cornelius", "pass": "wrongpin"}, remote_addr=BLOCKED_IP)
        self.assertEqual("Access from your address is blocked.", body["detail"]["message"], body)

    def test_a_stronger_block_still_brings_its_own_wording(self):
        self._block_policy_named("ca_ip_short", 1, "Blocked. Try again in about {duration}.", 600)
        self._block_policy_named("ca_ip_long", 2, "Blocked for a while.", 3600)

        self._check({"user": "cornelius", "pass": "wrongpin"}, remote_addr=BLOCKED_IP)
        self.assertAlmostEqual(3600, get_ip_block(BLOCKED_IP).seconds_remaining, delta=10)
        body = self._check({"user": "cornelius", "pass": "wrongpin"}, remote_addr=BLOCKED_IP)
        self.assertEqual("Blocked for a while.", body["detail"]["message"], body)

    def test_a_weaker_block_is_still_declined_wording_and_all(self):
        self._block_policy_named("ca_ip_long", 1, "Blocked for a while.", 3600)
        self._block_policy_named("ca_ip_short", 2, "Blocked. Try again in about {duration}.", 600)

        self._check({"user": "cornelius", "pass": "wrongpin"}, remote_addr=BLOCKED_IP)
        self.assertAlmostEqual(3600, get_ip_block(BLOCKED_IP).seconds_remaining, delta=10)
        body = self._check({"user": "cornelius", "pass": "wrongpin"}, remote_addr=BLOCKED_IP)
        self.assertEqual("Blocked for a while.", body["detail"]["message"], body)

    def _mails_after_each_unknown_user(self, count_mode: CountMode, usernames: list[str]) -> list[int]:
        """Send one /validate/check per name in *usernames* from one address under a source-IP mail policy with
        threshold 2 and return how many mails went out after each request. The names do not exist, so every request
        is a USER_UNKNOWN row for that account."""
        create_conditional_access_policy(
            name="ca_spray_mail", time_window_seconds=3600,
            counter_types_to_track=self._counter_types(AuthEventType.USER_UNKNOWN),
            stages=[{"failure_threshold": 2,
                     "actions": [{"action_type": str(ConditionalAccessAction.EMAIL_ADMIN),
                                  "action_value": {"smtp_identifier": "", "subject": "spray", "body": "spray"}}]}],
            target=ConditionalAccessTarget.SOURCE_IP, count_mode=str(count_mode), priority=1)
        mails = []
        with mock.patch("privacyidea.lib.conditional_access.engine._send_action_email",
                        return_value=True) as send_mail:
            for username in usernames:
                with self.app.test_request_context("/validate/check", method="POST",
                                                   data={"user": username, "realm": self.realm1, "pass": "x"},
                                                   environ_base={"REMOTE_ADDR": "192.0.2.50"}):
                    self.app.full_dispatch_request()
                mails.append(send_mail.call_count)
        return mails

    def test_distinct_users_mail_fires_once_when_a_new_account_reaches_the_threshold(self):
        # The second distinct account brings the count to the threshold and sends the mail. Retrying accounts that
        # are already counted leaves the count at the threshold and sends nothing, and the third account takes the
        # count above it.
        mails = self._mails_after_each_unknown_user(CountMode.DISTINCT_USERS,
                                                    ["ghost1", "ghost2", "ghost1", "ghost2", "ghost1", "ghost3"])
        self.assertListEqual([0, 1, 1, 1, 1, 1], mails)

    def test_distinct_users_mail_waits_for_the_second_account(self):
        # Repeated requests for one account stay one distinct account, so the mail waits for the second account.
        mails = self._mails_after_each_unknown_user(CountMode.DISTINCT_USERS, ["ghost1", "ghost1", "ghost1", "ghost2"])
        self.assertListEqual([0, 0, 0, 1], mails)

    def test_per_request_mail_fires_once_at_the_threshold(self):
        mails = self._mails_after_each_unknown_user(CountMode.PER_REQUEST,
                                                    ["ghost1", "ghost2", "ghost1", "ghost2", "ghost1", "ghost3"])
        self.assertListEqual([0, 1, 1, 1, 1, 1], mails)

    # --- identity rewriting (legacy setrealm / mangle, RequestMangler) ----------

    def _setrealm_to_realm2(self) -> User:
        """Rewrite realm1 -> realm2 for cornelius via the legacy AUTHZ setrealm action, and return the identity
        that then actually authenticates."""
        self.setUp_user_realm2()
        set_policy(name="ca_setrealm", scope=SCOPE.AUTHZ,
                   action=f"{PolicyAction.SETREALM}={self.realm2}", realm=self.realm1)
        return User("cornelius", self.realm2)

    def test_a_lock_on_the_rewritten_identity_is_enforced(self):
        # setrealm replaces request.User, and everything downstream - the token lookup, the authentication-log row,
        # and so every count and every lock - uses that new identity. The gate has to check the same one: gating on
        # the realm the client typed would leave the lock the engine writes unenforceable, and a locked user would
        # authenticate for as long as the rewrite is configured.
        rewritten = self._setrealm_to_realm2()
        init_token({"serial": "CA_HOTP2", "type": "hotp", "otpkey": self.otpkey, "pin": "pin"}, user=rewritten)
        try:
            # The credentials are good, so a refusal is provably the lock and nothing else.
            body = self._check({"user": "cornelius", "realm": self.realm1, "pass": "pin755224"})
            self.assertTrue(body["result"]["value"], body)

            self._lock_user(utc_now() + timedelta(seconds=600), user=rewritten)
            rows = len(get_authentication_logs())
            body = self._check({"user": "cornelius", "realm": self.realm1, "pass": "pin287082"})
            self.assertFalse(body["result"]["value"], body)
            self.assertEqual(str(GENERIC_AUTH_FAILURE), body["detail"]["message"], body)
            self.assertListEqual([AuthEventType.USER_LOCKED], _rows_since(rows))
        finally:
            remove_token("CA_HOTP2")
            delete_policy("ca_setrealm")

    def test_a_lock_on_the_typed_identity_does_not_refuse_a_login_that_happens_elsewhere(self):
        # The other direction. The realm the client typed is not the one authenticating, and the engine never
        # writes a lock there - so one that exists was put there by something else, and must not turn away a login
        # it says nothing about.
        rewritten = self._setrealm_to_realm2()
        init_token({"serial": "CA_HOTP2", "type": "hotp", "otpkey": self.otpkey, "pin": "pin"}, user=rewritten)
        try:
            self._lock_user(utc_now() + timedelta(seconds=600))
            self.assertTrue(is_user_locked(self.user))
            self.assertFalse(is_user_locked(rewritten))
            body = self._check({"user": "cornelius", "realm": self.realm1, "pass": "pin755224"})
            self.assertTrue(body["result"]["value"], body)
        finally:
            remove_token("CA_HOTP2")
            delete_policy("ca_setrealm")

    def test_user_rewritten_by_a_pre_event_handler_is_gated(self):
        # The request names cornelius in realm2, whom nothing restricts, and a RequestMangler pre-handler rewrites it to
        # the locked cornelius in realm1 after the gate checked the named user. The gate is run again for the new user,
        # before the handler ordered after the rewrite and before the token logic.
        self.setUp_user_realm2()
        self.addCleanup(delete_event, _rewrite_realm_by_request_mangler("validate_check", self.realm2, self.realm1))
        self.addCleanup(delete_event, set_event("count_checks", event=["validate_check"], handlermodule="Counter",
                                                action="increase_counter", position="pre", ordering=1, conditions={},
                                                options={"counter_name": "rewritten_checks"}))
        counted_before = read_counter("rewritten_checks") or 0
        # The rewritten user can authenticate with the token of cornelius in realm1, so the rejection below is the lock.
        body = self._check({"user": "cornelius", "realm": self.realm2, "pass": "pin755224"})
        self.assertTrue(body["result"]["value"], body)
        self.assertEqual(counted_before + 1, read_counter("rewritten_checks"))

        self._lock_user(utc_now() + timedelta(seconds=600))
        body = self._check({"user": "cornelius", "realm": self.realm2, "pass": "pin287082"})
        self.assertFalse(body["result"]["value"], body)
        self.assertEqual(str(GENERIC_AUTH_FAILURE), body["detail"]["message"], body)
        self.assertEqual(counted_before + 1, read_counter("rewritten_checks"))
        self.assertEqual(0, self._failcount())
        entries = assert_authentication_log([AuthEventType.LOGIN_SUCCESS, AuthEventType.USER_LOCKED],
                                            same_attempt=False)
        assert_authentication_log_entry(entries[AuthEventType.USER_LOCKED], user=self.user, endpoint='/validate/check')

    def test_deny_is_decided_for_the_user_a_pre_event_handler_rewrites_to(self):
        # A DENY scoped to realm1 refuses a request that names realm2 and is rewritten to realm1.
        self.setUp_user_realm2()
        self.addCleanup(delete_event, _rewrite_realm_by_request_mangler("validate_check", self.realm2, self.realm1))
        create_conditional_access_policy(
            name="ca_deny_realm1", time_window_seconds=3600,
            counter_types_to_track=self._counter_types(AuthEventType.MFA_FAIL),
            stages=[{"failure_threshold": 0,
                     "actions": [{"action_type": str(ConditionalAccessAction.DENY), "action_value": None}]}],
            conditions=[{"condition_type": str(ConditionType.USER_REALM),
                         "operator": str(ConditionOperator.IN),
                         "value": [self.realm1]}],
            target=ConditionalAccessTarget.USER, priority=1)
        body = self._check({"user": "cornelius", "realm": self.realm2, "pass": "pin755224"})
        self.assertFalse(body["result"]["value"], body)
        self.assertEqual(0, self._failcount())
        entries = assert_authentication_log([AuthEventType.ACCESS_DENIED])
        self.assertEqual(self.realm1, entries[AuthEventType.ACCESS_DENIED].realm)

    def test_row_of_a_rewritten_user_carries_only_the_decision_for_that_user(self):
        # Two dry-run DENY policies, one for the realm the request names and one for the realm it is rewritten to. The
        # request authenticates the rewritten user, so its row records the decision for realm1 alone.
        self.setUp_user_realm2()
        self.addCleanup(delete_event, _rewrite_realm_by_request_mangler("validate_check", self.realm2, self.realm1))
        for priority, realm in enumerate((self.realm1, self.realm2), start=1):
            create_conditional_access_policy(
                name=f"ca_dry_deny_{realm}", time_window_seconds=3600,
                counter_types_to_track=self._counter_types(AuthEventType.MFA_FAIL),
                stages=[{"failure_threshold": 0,
                         "actions": [{"action_type": str(ConditionalAccessAction.DENY), "action_value": None}]}],
                conditions=[{"condition_type": str(ConditionType.USER_REALM),
                             "operator": str(ConditionOperator.IN),
                             "value": [realm]}],
                target=ConditionalAccessTarget.USER, dry_run=True, priority=priority)
        body = self._check({"user": "cornelius", "realm": self.realm2, "pass": "pin755224"})
        self.assertTrue(body["result"]["value"], body)
        entries = assert_authentication_log([AuthEventType.LOGIN_SUCCESS])
        self.assertListEqual([f"ca_dry_deny_{self.realm1}"],
                             [outcome.policy_name for outcome in get_outcomes(entries[AuthEventType.LOGIN_SUCCESS].id)])

    # --- deferred write: one row per request, written at teardown ---------------

    def test_one_row_per_request_when_a_post_policy_corrects_the_outcome(self):
        # The authorized=deny post-policy runs after check() classifies the request; since the row is written only at
        # teardown, the correction amends the staged event instead of adding or re-writing a row, so exactly one row
        # carries the corrected classification.
        set_policy("authz_deny", scope=SCOPE.AUTHZ, action=f"{PolicyAction.AUTHORIZED}={AUTHORIZED.DENY}")
        try:
            with self.app.test_request_context('/validate/check', method='POST',
                                               data={"user": "cornelius", "pass": "pin755224"}):
                response = self.app.full_dispatch_request()
                # authorized=deny raises ValidateError, which the error handler maps to 400.
                self.assertEqual(400, response.status_code, response)
        finally:
            delete_policy("authz_deny")

        entries = get_authentication_logs()
        self.assertEqual(1, len(entries))
        self.assertEqual(str(AuthEventType.NOT_AUTHORIZED), entries[0].event_type)

    def test_engine_evaluates_the_corrected_outcome_only(self):
        # Two policies track the pre-authz outcome and the corrected one respectively; only the corrected outcome may be
        # evaluated.
        create_conditional_access_policy(
            name="ca_on_success", time_window_seconds=3600,
            counter_types_to_track=self._counter_types(AuthEventType.LOGIN_SUCCESS),
            stages=[{"failure_threshold": 1,
                     "actions": [{"action_type": str(ConditionalAccessAction.PERMANENT_LOCK_USER),
                             "action_value": None}]}],
            target=ConditionalAccessTarget.USER, priority=1)
        set_policy("authz_deny", scope=SCOPE.AUTHZ, action=f"{PolicyAction.AUTHORIZED}={AUTHORIZED.DENY}")
        try:
            with self.app.test_request_context('/validate/check', method='POST',
                                               data={"user": "cornelius", "pass": "pin755224"}):
                self.app.full_dispatch_request()
        finally:
            delete_policy("authz_deny")

        # The row says NOT_AUTHORIZED, so the LOGIN_SUCCESS policy never saw a matching event and did not lock.
        self.assertFalse(is_user_locked(self.user))

    def test_a_conditional_access_rejection_is_not_reclassified_by_authz_deny(self):
        # The gate is the innermost decorator, so authorized=deny still runs on its rejection response; the rejection
        # row is the only record of why the request was refused. Relabelling it to NOT_AUTHORIZED would take the refused
        # request past the CA_ENFORCEMENT_EVENT_TYPES guard and into the conditional-access counters, a lock feeding
        # itself, so the rejection stands and the post-policy logs nothing of its own.
        self._lock_user(utc_now() + timedelta(seconds=600))
        set_policy("authz_deny", scope=SCOPE.AUTHZ, action=f"{PolicyAction.AUTHORIZED}={AUTHORIZED.DENY}")
        try:
            with self.app.test_request_context('/validate/check', method='POST',
                                               data={"user": "cornelius", "pass": "pin755224"}):
                self.app.full_dispatch_request()
        finally:
            delete_policy("authz_deny")

        entries = get_authentication_logs()
        self.assertEqual(1, len(entries))
        self.assertEqual(str(AuthEventType.USER_LOCKED), entries[0].event_type)

    def test_row_is_written_even_when_the_view_raises(self):
        # Teardown runs whether or not the request succeeded, so a request that ends in an error still logs its event.
        body = self._check({"user": "cornelius", "pass": "wrongpin000000"})
        self.assertFalse(body["result"]["value"], body)
        self.assertEqual(1, len(get_authentication_logs()))

    def test_the_gate_hands_its_connection_back_before_the_request_continues(self):
        # The pre-check reads on the conditional-access session, which shares db.session's pool. Holding that
        # connection for the rest of a request it let through would occupy two of the pool per request, so the gate
        # ends its transaction on the way out and the write at teardown opens a fresh one.
        observed = []
        release = ca_gate.release_ca_connection

        def observing_release():
            observed.append(get_ca_session().in_transaction())
            release()
            observed.append(get_ca_session().in_transaction())

        with mock.patch.object(ca_gate, "release_ca_connection", observing_release):
            body = self._check({"user": "cornelius", "pass": "wrongpin000000"})

        self.assertFalse(body["result"]["value"], body)
        self.assertListEqual([True, False], observed)
        # Released, not closed: the row the request stages is still written.
        self.assertEqual(1, len(get_authentication_logs()))

    # --- scenarios that cross an endpoint boundary ------------------------------------------------------

    def test_failures_at_one_endpoint_lock_the_user_at_another(self):
        # The engine counts an account's failures from one shared authentication log, which is the whole reason
        # for counting them centrally rather than per endpoint: an attacker who spreads guesses over /validate/check
        # and /auth has to meet the same threshold as one who does not. Two wrong OTPs here, and the WebUI login is
        # refused without a single password having been tried against it.
        self._make_lock_policy(counter_type=AuthEventType.MFA_FAIL, threshold=2, duration=600)
        for _ in range(2):
            self._check({"user": "cornelius", "pass": "pin000000"})
        self.assertTrue(is_user_locked(self.user))

        logs_before = len(get_authentication_logs())
        res = self._auth("cornelius", "test")
        self.assertEqual(401, res.status_code, res.json)
        # Classified as the lock, not as a password failure - so the refusal at /auth is provably the restriction
        # /validate/check wrote and not a credential the login checked.
        self.assertListEqual([AuthEventType.USER_LOCKED], _rows_since(logs_before))

    def test_failures_at_the_webui_login_lock_the_user_at_validate_check(self):
        # And the other way round, the two endpoints classifying their failures differently: a policy tracking
        # both counts them together.
        self._make_lock_policy(counter_type=[AuthEventType.PASSWORD_FAIL, AuthEventType.MFA_FAIL],
                               threshold=2, duration=600)
        self._auth("cornelius", "wrongpassword")
        self.assertFalse(is_user_locked(self.user), "locked on one failure")
        self._check({"user": "cornelius", "pass": "pin000000"})
        self.assertTrue(is_user_locked(self.user), "the two endpoints' failures were not counted together")

        logs_before = len(get_authentication_logs())
        body = self._check({"user": "cornelius", "pass": "pin755224"})
        self.assertFalse(body["result"]["value"], body)
        self.assertListEqual([AuthEventType.USER_LOCKED], _rows_since(logs_before))

    def test_an_admin_lifting_a_lock_lets_the_user_straight_back_in(self):
        # The remediation an operator actually performs: a locked account, the Locked Users page, and a login that
        # works again. Asserted end to end because the lock is read on the authentication path and cleared on the
        # management one, and nothing else proves those two agree on the row's key.
        self._make_lock_policy(counter_type=AuthEventType.MFA_FAIL, threshold=1, duration=600)
        self._check({"user": "cornelius", "pass": "pin000000"})
        self.assertTrue(is_user_locked(self.user))
        self.assertFalse(self._check({"user": "cornelius", "pass": "pin755224"})["result"]["value"])

        res = self._conditionalaccess("lock/user", "DELETE",
                                      {"user": "cornelius", "realm": self.realm1,
                                       "resolver": self.resolvername1})
        self.assertEqual(200, res.status_code, res.json)
        self.assertTrue(res.json["result"]["value"], res.json)

        self.assertFalse(is_user_locked(self.user))
        # The same credentials that were refused a moment ago now authenticate: the lock is gone, not merely
        # hidden from the listing.
        self.assertTrue(self._check({"user": "cornelius", "pass": "pin287082"})["result"]["value"])

    def test_a_wrong_challenge_answer_feeds_the_engine(self):
        # The second leg of a challenge-response login classifies as CHALLENGE_ANSWERED_FAIL rather than MFA_FAIL,
        # so a policy counting only the latter would never see an attacker who answers challenges. The two legs
        # share an attempt, which is what makes it worth asserting the engine is reached from the answer at all.
        set_policy("ca_cr", scope=SCOPE.AUTH, action=f"{PolicyAction.CHALLENGERESPONSE}=hotp")
        self.addCleanup(delete_policy, "ca_cr")
        self._make_lock_policy(counter_type=AuthEventType.CHALLENGE_ANSWERED_FAIL, threshold=2, duration=600)

        for _ in range(2):
            triggered = self._check({"user": "cornelius", "pass": "pin"})
            transaction_id = triggered["detail"]["transaction_id"]
            self._check({"user": "cornelius", "pass": "000000", "transaction_id": transaction_id})

        self.assertTrue(is_user_locked(self.user), "answering a challenge wrongly did not reach the engine")
        self.assertEqual(2, len([entry for entry in get_authentication_logs()
                                 if entry.event_type == AuthEventType.CHALLENGE_ANSWERED_FAIL]))

    def _auth(self, username: str, password: str, remote_addr: str | None = None) -> Response:
        """The WebUI login, for the scenarios that cross from one endpoint to another."""
        kwargs = {"environ_base": {"REMOTE_ADDR": remote_addr}} if remote_addr else {}
        with self.app.test_request_context('/auth', method='POST',
                                           data={"username": username, "password": password}, **kwargs):
            return self.app.full_dispatch_request()

    def _conditionalaccess(self, path: str, method: str, json_data: dict) -> Response:
        """The admin API an operator lifts a restriction through."""
        with self.app.test_request_context(f"/conditionalaccess/{path}", method=method, json=json_data,
                                           headers={"Authorization": self.at}):
            return self.app.full_dispatch_request()

    # --- the shipped templates, instantiated as an admin would and driven through real requests -----------

    def _from_template(self, key: str, priority: int = 1) -> None:
        """Instantiate the shipped template *key* as a real policy, exactly as a client does after prefilling."""
        policy = next(entry["policy"] for entry in list_conditional_access_policy_templates()
                      if entry["key"] == key)
        create_conditional_access_policy(**policy, priority=priority)

    def test_the_password_bruteforce_template_locks_a_real_attacker_out(self):
        # The template suite replays these against the engine directly, which proves the arithmetic but not that an
        # admin who picks the template off the list gets a locked account out of it. This drives the shipped policy
        # end to end: ten wrong PINs at /validate/check, then the right credentials refused.
        self._from_template("password_bruteforce")
        for _ in range(10):
            self.assertFalse(self._check({"user": "cornelius", "pass": "wrongpin000000"})["result"]["value"])
        self.assertTrue(is_user_locked(self.user), "the shipped password_bruteforce template did not lock")

        logs_before = len(get_authentication_logs())
        self.assertFalse(self._check({"user": "cornelius", "pass": "pin755224"})["result"]["value"])
        self.assertListEqual([AuthEventType.USER_LOCKED], _rows_since(logs_before))
        # 900 seconds, as the template ships it - the admin gets the duration they were shown.
        self.assertAlmostEqual(900, get_user_lock(self.user).seconds_remaining, delta=10)

    def test_the_mfa_bruteforce_template_escalates_over_real_requests(self):
        # The progressive template: a short lock at three failures, and nothing stronger until the lock lifts and
        # the attacker keeps going - because attempts made while locked are refused at the pre-check and never
        # counted. That interaction is only visible over real requests.
        self._from_template("mfa_bruteforce")
        for _ in range(3):
            self.assertFalse(self._check({"user": "cornelius", "pass": "pin000000"})["result"]["value"])
        state = self._state()
        self.assertIsNotNone(state, "the shipped mfa_bruteforce template did not lock at its first stage")
        self.assertIsNotNone(state.lock_expires_at, "locked permanently at the first stage")

        # Hammering while locked feeds nothing: the rejections classify as USER_LOCKED, which no stage tracks.
        for _ in range(10):
            self._check({"user": "cornelius", "pass": "pin000000"})
        self.assertEqual(3, len([entry for entry in get_authentication_logs()
                                 if entry.event_type == AuthEventType.MFA_FAIL]))
        self.assertIsNotNone(self._state().lock_expires_at, "escalated on attempts made while locked")



class AuthenticationLogNulValueTestCase(MyApiTestCase):
    """
    A request value with a NUL character is stored with a replacement character, so the failed attempt is counted on
    every database - PostgreSQL refuses text that contains NUL.
    """
    serial = "CA_NUL"

    def setUp(self) -> None:
        super().setUp()
        self.setUp_user_realms()
        self.user = User("cornelius", self.realm1)
        init_token({"serial": self.serial, "type": "hotp", "otpkey": self.otpkey, "pin": "pin"}, user=self.user)
        self._clear()

    def tearDown(self) -> None:
        remove_token(self.serial)
        self._clear()
        super().tearDown()

    @staticmethod
    def _clear() -> None:
        for model in (ConditionalAccessOutcome, AuthenticationLogReason, AuthenticationLogToken,
                      UserLockState, BlockList,
                      ConditionalAccessStageAction, ConditionalAccessPolicyStage, ConditionalAccessPolicyCondition,
                      ConditionalAccessPolicyCounterType, ConditionalAccessPolicy, AuthenticationLog):
            db.session.query(model).delete()
        db.session.commit()

    def test_01_failed_attempts_with_a_nul_character_are_counted(self):
        create_conditional_access_policy(
            name="lock_after_three", time_window_seconds=3600, counter_types_to_track=[str(AuthEventType.PIN_FAIL)],
            stages=[{"failure_threshold": 3,
                     "actions": [{"action_type": str(ConditionalAccessAction.LOCK_USER), "action_value": 600}]}],
            target=ConditionalAccessTarget.USER, priority=1)

        for attempt in range(5):
            with self.app.test_request_context("/validate/check", method="POST",
                                               data={"user": "cornelius", "realm": self.realm1,
                                                     "pass": "wrongpin123456", "client_id": f"agent\x00{attempt}"}):
                response = self.app.full_dispatch_request()
            self.assertFalse(response.json["result"].get("value"), response.json)

        db.session.rollback()
        self.assertEqual(5, len(get_authentication_logs()))
        self.assertTrue(is_user_locked(self.user))

    def test_02_stored_values_hold_no_nul_character(self):
        event = PendingAuthEvent(event_type=AuthEventType.PIN_FAIL, username="cornelius\x00", client_label="agent\x00",
                                 transaction_id="\x00", serial="S1\x00,S2")
        values = _row_values(event)
        self.assertEqual("cornelius\ufffd", values["username"])
        self.assertEqual([], [column for column, value in values.items() if isinstance(value, str) and "\x00" in value])



class ResetOnSuccessFollowsConditionsTestCase(MyApiTestCase):
    """
    With conditions, only a successful login the conditions cover resets a user policy's count - in both count modes.
    """

    def setUp(self) -> None:
        super().setUp()
        self.setUp_user_realms()
        self.user = User("cornelius", self.realm1)
        init_token({"serial": "RESET_COND", "type": "hotp", "otpkey": self.otpkey, "pin": "pin"}, user=self.user)

    def tearDown(self) -> None:
        remove_token("RESET_COND")
        for model in (ConditionalAccessOutcome, AuthenticationLogReason, AuthenticationLogToken,
                      UserLockState, BlockList,
                      ConditionalAccessStageAction, ConditionalAccessPolicyStage, ConditionalAccessPolicyCondition,
                      ConditionalAccessPolicyCounterType, ConditionalAccessPolicy, AuthenticationLog):
            db.session.query(model).delete()
        db.session.commit()
        super().tearDown()

    def _wrong_pin_at_validate_check(self) -> None:
        with self.app.test_request_context("/validate/check", method="POST",
                                           data={"user": "cornelius", "realm": self.realm1, "pass": "wrongpin"}):
            self.assertEqual(200, self.app.full_dispatch_request().status_code)

    def _webui_login(self) -> None:
        with self.app.test_request_context("/auth", method="POST",
                                           data={"username": f"cornelius@{self.realm1}", "password": "test"}):
            self.assertEqual(200, self.app.full_dispatch_request().status_code)

    def _locked_after_sequence(self, count_mode: str) -> bool:
        create_conditional_access_policy(
            name="ca_lock_validate_only", time_window_seconds=3600,
            counter_types_to_track=[str(AuthEventType.PIN_FAIL)],
            stages=[{"failure_threshold": 3,
                     "actions": [{"action_type": str(ConditionalAccessAction.LOCK_USER), "action_value": 600}]}],
            conditions=[{"condition_type": str(ConditionType.ENDPOINT), "operator": str(ConditionOperator.IN),
                         "value": ["/validate/check"]}],
            target=ConditionalAccessTarget.USER, priority=1, reset_on_success=True, count_mode=count_mode)
        self._wrong_pin_at_validate_check()
        self._wrong_pin_at_validate_check()
        self._webui_login()
        self._wrong_pin_at_validate_check()
        return is_user_locked(self.user)

    def test_01_per_request_ignores_a_login_outside_the_conditions(self):
        self.assertTrue(self._locked_after_sequence(CountMode.PER_REQUEST))

    def test_02_per_attempt_ignores_a_login_outside_the_conditions(self):
        self.assertTrue(self._locked_after_sequence(CountMode.PER_ATTEMPT))


class RememberDeviceEndpointConditionTestCase(MyApiTestCase):
    """
    /validate/remember_device is accepted as the value of an ENDPOINT condition and matched by it.
    """
    endpoint = "/validate/remember_device"

    def setUp(self) -> None:
        super().setUp()
        self.setUp_user_realms()

    def tearDown(self) -> None:
        for model in (ConditionalAccessOutcome, AuthenticationLogReason, AuthenticationLogToken,
                      ConditionalAccessStageAction,
                      ConditionalAccessPolicyStage, ConditionalAccessPolicyCondition,
                      ConditionalAccessPolicyCounterType, ConditionalAccessPolicy, AuthenticationLog):
            db.session.query(model).delete()
        db.session.commit()
        super().tearDown()

    def test_01_endpoint_condition_matches_remember_device_requests(self):
        create_conditional_access_policy(
            name="ca_deny_recognition", time_window_seconds=3600,
            counter_types_to_track=[str(AuthEventType.PASSWORD_FAIL)],
            stages=[{"failure_threshold": 0,
                     "actions": [{"action_type": str(ConditionalAccessAction.DENY), "action_value": None}]}],
            conditions=[{"condition_type": str(ConditionType.ENDPOINT), "operator": str(ConditionOperator.IN),
                         "value": [self.endpoint]}],
            target=ConditionalAccessTarget.SOURCE_IP, priority=1)
        set_policy(name="remember_device_endpoint", scope=SCOPE.AUTH, action=PolicyAction.REMEMBER_DEVICE)
        self.addCleanup(delete_policy, "remember_device_endpoint")
        client, api_key = create_client("remember device client", "privacyidea-cp")
        self.addCleanup(delete_client, client.id)
        _device, cookie = create_remembered_device(user_identity(User("cornelius", self.realm1)), client.id)

        with self.app.test_request_context(self.endpoint, method="POST",
                                           data={"user": "cornelius", "realm": self.realm1},
                                           environ_base={"REMOTE_ADDR": "10.0.0.71"},
                                           headers={"X-API-Key": api_key,
                                                    "Cookie": f"{PERSISTENT_COOKIE_NAME}={cookie}"}):
            res = self.app.full_dispatch_request()
        self.assertFalse(res.json["result"]["value"], res.json)
        self.assertEqual([str(AuthEventType.ACCESS_DENIED)],
                         [row.event_type for row in db.session.query(AuthenticationLog)
                          .filter(AuthenticationLog.endpoint == self.endpoint)])

