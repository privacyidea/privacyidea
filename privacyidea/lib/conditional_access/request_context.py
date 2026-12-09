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
__doc__ = """Per-request buffer of the conditional-access work this request will do.

One logical authentication produces its authentication-log row from any of a dozen call sites, and two post-policies
may afterwards *correct* that row. Rather than have each of them write (and re-write) independently, they stage a
:class:`~privacyidea.lib.conditional_access.authentication_log.PendingAuthEvent` here and the rows are written
together - the same shape the audit log uses with ``g.audit_object``.

The buffer lives on ``g``, so it is per app context (and thus per request) exactly like the conditional-access
session it writes on.
"""
import logging
import secrets
from dataclasses import dataclass, field
from collections.abc import Callable, Iterable
from typing import Any, TYPE_CHECKING

from flask import has_request_context

from privacyidea.lib.conditional_access.authentication_event_types import (AuthEventType,
                                                                           CA_ENFORCEMENT_EVENT_TYPES,
                                                                           CLIENT_SIGNAL_EVENT_TYPES,
                                                                           REASON_DETAIL_INFO_KEY)
from privacyidea.lib.conditional_access.authentication_log import (PendingAuthEvent, event_serials, token_types_of,
                                                                   update_authentication_events,
                                                                   write_authentication_events)
from privacyidea.lib.conditional_access.context import CAContext, TokenTypeFilter
from privacyidea.lib.conditional_access.outcome_log import record_outcomes
from privacyidea.lib.framework import get_request_local_store
from privacyidea.lib.user import User
from privacyidea.models import ConditionalAccessOutcome

if TYPE_CHECKING:
    from privacyidea.lib.tokenclass import TokenClass

log = logging.getLogger(__name__)

# Key the context is cached under in the app-context-local store.
_CONTEXT_KEY = "conditional_access_context"

# The key under which a challenge records the attempt it was triggered for, written by
# :func:`~privacyidea.lib.token.auth.create_challenge`, read back by :meth:`ConditionalAccessContext.continue_attempt`.
ATTEMPT_ID_CHALLENGE_KEY = "attempt_id"


@dataclass
class AuthPrincipal:
    """
    Who this request is authenticating, recorded once and used by both the log rows and the policy evaluation.

    *user* alone is not enough to describe every principal, which is why the other two fields exist. A resolved user
    carries ``(resolver, uid, realm, login)``; an **unresolved** one (an unknown login) still carries login and realm
    with resolver empty and uid ``None``, which is exactly what the log stores. A **local database admin**, however,
    has no user object at all - the login is not kept there - so it arrives as *username*, and *internal_admin* marks
    it so the row's ``user_role`` says ``admin-internal`` rather than ``user``.

    *user* defaults to an empty :class:`~privacyidea.lib.user.User` rather than ``None`` so the engine can always
    read ``.resolver`` / ``.uid`` off it; an empty one is simply never "resolved" and so never locked.

    This tracks the **most recently logged** identity, and deliberately does not reach back into events already
    staged. Each event captures the identity it was logged *for*.
    """
    user: User = field(default_factory=User)
    username: str | None = None
    internal_admin: bool = False


@dataclass
class GateCheck:
    """
    The conditional-access gate a request passed, kept so it can be run again when a pre-event handler changes who
    the request is for (see :func:`recheck_conditional_access_gate`).

    :ivar resolve_identity: resolves the identity the gate checks from the request as it stands now
    :ivar check: runs the gate for an identity, returning or raising what the gate does for a refused request
    :ivar identity: the identity the gate last checked
    """
    resolve_identity: Callable[[], User]
    check: Callable[[User], Any]
    identity: User


class ConditionalAccessContext:
    """
    The conditional-access work of one request: who is authenticating, and the authentication-log rows it will write.

    Rows are held as a list rather than a single row because one request can legitimately produce several: a
    ``push_wait`` login logs the challenge trigger and then the terminal outcome within the same blocking request.
    They are written in staging order, so the log reconstructs the sequence.
    """

    def __init__(self) -> None:
        self.pending: list[PendingAuthEvent] = []
        self.principal = AuthPrincipal()
        self.source_ip: str | None = None
        # The attempt this request belongs to, once it is known (see attempt_id).
        self._attempt_id: str | None = None
        # The attempt a transaction *claims* to continue, and the transaction it was read from. Kept
        # apart from _attempt_id until something shows the request really is continuing it; see
        # continue_attempt and confirm_attempt.
        self._claimed_attempt_id: str | None = None
        self._claimed_transaction_id: str | None = None
        self._claimed_serial: str | None = None
        # Outcomes produced before any event was staged (the pre-auth decision), taken over by the first event
        # staged afterward (see stage), because that is the row they belong to.
        self.pending_outcomes: list[ConditionalAccessOutcome] = []
        # The classification the engine has already been run for, so a repeated call is skipped but a *corrected*
        # outcome is not (see run_post_eval).
        self._evaluated_as = None
        # The wording conditional access claims for this response, so the masking actions show it (see claim_message).
        self.own_message: str | None = None
        # Whether a rejection with no error message of its own falls back to the default wording for what it did
        # (the show_default_ca_error_message policy). Resolved once by the gate, where policies can be matched, and
        # read back there: a restriction is only ever described on the requests it refuses.
        self.use_default_error_message = False
        # The audit entry of a request the pre-check turned away, or None for one it let through. Re-applied on the
        # way out, because the gate does not have the last word on it: /ttype/push runs a view afterwards that logs
        # success and the identity itself (see _audit_rejection).
        self.rejection_audit: dict | None = None
        # Whether a post-policy refused the request and classified the staged event itself, so the error response is
        # the very refusal the event records (see _reject_not_authorized in api/lib/postpolicy.py).
        self.rejected_by_post_policy = False
        # Whether the view answered the request with a response of its own instead of raising, so an error response
        # after it came from a later step (see record_post_authentication_failure in api/before_after.py).
        self.answered_by_view = False
        # The gate this request passed, kept so it can be run again when a pre-event handler changes who the request
        # is for (see recheck_conditional_access_gate).
        self.gate_check: GateCheck | None = None
        self.token_filters: tuple[TokenTypeFilter, ...] = ()
        # The type of every token this request selected candidates from, by serial, so the authentication log records
        # a token's type even when the request deleted the token (a registration token is removed by its own check).
        self.token_types_by_serial: dict[str, str] = {}

    def claim_message(self, message: str) -> None:
        """
        Claim *message* as conditional access's own wording for this response, so ``hide_specific_error_message``
        and ``no_detail_on_fail`` show it instead of their own generic text (see :func:`claimed_ca_message`).

        Only the gates claim, they being the only place a conditional-access message is ever said: their responses
        are built inside the decorator stack, where those two actions can still reach them.
        """
        self.own_message = message

    @property
    def has_data(self) -> bool:
        """Whether anything has been staged at all (written or not). Mirrors ``audit_object.has_data``."""
        return bool(self.pending)

    @property
    def unwritten(self) -> list[PendingAuthEvent]:
        """The staged events that have no row yet, in staging order."""
        return [event for event in self.pending if not event.written]

    @property
    def amended(self) -> list[PendingAuthEvent]:
        """The staged events whose row exists but no longer matches the event, in staging order."""
        return [event for event in self.pending if event.changed]

    @property
    def latest(self) -> PendingAuthEvent | None:
        """
        The most recently staged event, or ``None`` if nothing was staged.

        This is the event a later request stage amends: it classifies the request's outcome, and where a request
        stages several (``push_wait``: the challenge trigger, then the terminal outcome) the last one is the terminal
        one.
        """
        return self.pending[-1] if self.pending else None

    @property
    def classifying(self) -> PendingAuthEvent | None:
        """
        The staged event that classifies what this request *authenticated*, or ``None`` if nothing was staged.

        :attr:`latest`, except that a
        :data:`~privacyidea.lib.conditional_access.authentication_event_types.CLIENT_SIGNAL_EVENT_TYPES` event is
        passed over while any other staged event remains. Such an event describes the client a request arrived with,
        not an outcome the request reached, and it is staged on the way out - after the view has staged the real
        outcome - so as ``latest`` it would stand in for that outcome and decide which policies are evaluated
        (:meth:`run_post_eval` asks the engine about one event type). A caller able to produce one at will could then
        keep every policy tracking its actual failures from ever being asked about them, which is the same hazard
        :data:`~privacyidea.lib.conditional_access.authentication_event_types.NON_REPRESENTATIVE_EVENT_TYPES`
        already keeps off the counting side.

        A client signal is still returned when it is all there is - a request that authenticated nothing has no
        classification for it to stand in for, so a policy tracking it can fire there and nowhere is it hiding
        anything.
        """
        for event in reversed(self.pending):
            if event.event_type not in CLIENT_SIGNAL_EVENT_TYPES:
                return event
        return self.latest

    @property
    def amendable(self) -> PendingAuthEvent | None:
        """
        The staged event a later request stage may correct, or ``None`` if there is none.

        That is :attr:`latest`, with two exceptions - both events that record something other than the outcome the
        request's token logic reached, and that a later stage must therefore not overwrite. A caller that finds
        nothing amendable stages its own event instead.

        An ``immediate`` event records something that *happened* at that point - the ``push_wait`` challenge trigger,
        which a concurrent ``/ttype/push`` has to be able to read. It matters where the terminal event is suppressed
        (a ``push_wait`` timeout): the trigger is then the only staged event, and reclassifying it would destroy the
        trigger record instead of logging the corrected outcome.

        A :data:`~privacyidea.lib.conditional_access.authentication_event_types.CA_ENFORCEMENT_EVENT_TYPES` event
        records that conditional access turned the request away before any token logic ran - the one place an admin
        can see *why* it was refused. The post-policies still run on the gate's rejection response (the gate is the
        innermost decorator), so without this they would relabel that row: the reason would be lost, and the
        relabelled event would pass the matching guard in :meth:`run_post_eval` and let the lock feed itself.
        """
        event = self.latest
        if event is None or event.immediate or event.event_type in CA_ENFORCEMENT_EVENT_TYPES:
            return None
        return event

    @property
    def rejected_by_conditional_access(self) -> bool:
        """
        Whether conditional access itself turned this request away (see :data:`CA_ENFORCEMENT_EVENT_TYPES`).

        The gate is the innermost decorator, so the post-policies still run on its rejection response and would
        otherwise classify a request that never reached any token logic. There is nothing for them to say about it:
        the request was refused for a reason already recorded, and logging their own outcome on top would both bury
        that reason and hand the conditional-access counters an attempt the lock itself produced.
        """
        event = self.latest
        return event is not None and event.event_type in CA_ENFORCEMENT_EVENT_TYPES

    @property
    def attempt_id(self) -> str:
        """
        The id correlating everything this request contributes to one logical authentication attempt.

        An attempt spans as many requests as the flow needs - a challenge trigger, a wrong answer, the retry that
        succeeds - and every authentication-log row of those requests carries this id, so a policy can count
        *attempts* rather than rows. It is minted on first use and then fixed for the rest of the request, so the
        challenge the request triggers and the rows it logs cannot disagree about which attempt they belong to.

        A request continuing an earlier attempt takes that attempt's id over first (:meth:`continue_attempt`); one
        that continues nothing starts a new attempt here.
        """
        if self._attempt_id is None:
            # 128 bit, so ids do not collide silently across the retained authentication log.
            self._attempt_id = secrets.token_hex(16)
        return self._attempt_id

    @property
    def attempt_resolved(self) -> bool:
        """
        Whether this request has settled on an attempt yet, without settling on one by asking.

        Reading :attr:`attempt_id` mints an id as a side effect, so this is the only way to tell "we joined a known
        attempt" from "we are about to start a new one" - the difference between a correctly correlated row and a
        silently orphaned one.
        """
        return self._attempt_id is not None

    def continue_attempt(self, transaction_id: str | None) -> None:
        """
        Note the attempt the challenge *transaction_id* was triggered for, so this request's rows can be grouped with
        it instead of starting an attempt of their own.

        **Claimed, not joined.** Naming a transaction is not the same as continuing it: a request may carry a
        ``transaction_id`` it never uses - ``/auth`` reads it only on the passkey branch, and echoes it onto the row
        either way - so anyone holding any live transaction id could otherwise have an unlimited number of failures
        counted as one attempt, which is what a PER_ATTEMPT threshold counts. The claim is therefore held aside until
        :meth:`confirm_attempt` is told the request actually engaged with that challenge, and dropped otherwise.

        The attempt id is stored in the challenge's own data when the challenge is created
        (:func:`~privacyidea.lib.token.auth.create_challenge`), which is why this reads the challenge rather than the
        authentication log: the grouping travels with the very thing the client hands back, so no row has to be
        committed - nor the log indexed by ``transaction_id`` - for an attempt to be recovered.

        Because a *successfully* answered challenge is deleted by the token logic, this has to run before that logic:
        the endpoints that answer a challenge do it in ``before_request``. A caller that only learns the transaction
        afterwards calls it itself - the out-of-band ``/ttype/push`` answer, which identifies its challenge by
        signature and leaves it in place, and any request whose own row is the first to name the transaction.

        A no-op once this request has settled on an attempt, so the earliest (and therefore most specific) caller
        wins. Also a no-op when the transaction has no challenge left - expired, cleaned up, or never existed - in
        which case :attr:`attempt_id` mints a fresh id and the row is at worst grouped as its own attempt rather than
        left ungrouped.
        """
        if self._attempt_id is not None or self._claimed_attempt_id is not None or not transaction_id:
            return
        # Deferred import: lib.challenge pulls in the ORM models and the challenge cache, so importing it at module
        # level would risk an import-order cycle during app startup.
        from privacyidea.lib.challenge import get_challenges
        try:
            for challenge in get_challenges(transaction_id=transaction_id):
                attempt_id = challenge.get_data().get(ATTEMPT_ID_CHALLENGE_KEY)
                if attempt_id:
                    self._claimed_attempt_id = attempt_id
                    self._claimed_transaction_id = transaction_id
                    self._claimed_serial = challenge.serial or None
                    return
        except Exception as ex:
            # Correlating an attempt must never break the authentication it is describing.
            log.debug(f"Could not read the attempt id of transaction {transaction_id}: {ex!r}")

    def confirm_attempt(self, transaction_id: str | None = None) -> None:
        """
        Settle on the attempt claimed by :meth:`continue_attempt`, because this request has been shown to be
        continuing that challenge rather than merely naming it.

        Called from the places that consume a challenge: the challenge-response branch of the token layer, which only
        reaches it for a token that actually holds a challenge for the presented transaction, the passkey branch of
        ``/auth``, and the out-of-band push answer. Answering wrongly still counts as continuing - a fumbled step of a
        chain belongs to the attempt it is a step of - so this deliberately does not wait for success.

        A no-op once the attempt is settled, and when there is nothing claimed. *transaction_id*, when given, has to
        be the transaction the claim was read from, so a request that consumes one challenge cannot settle on an
        attempt it borrowed from another.
        """
        if self._attempt_id is not None or self._claimed_attempt_id is None:
            return
        if transaction_id and transaction_id != self._claimed_transaction_id:
            return
        self._attempt_id = self._claimed_attempt_id

    def join_attempt(self, transaction_id: str | None) -> None:
        """
        Join the attempt of the challenge *transaction_id* outright, for a caller that resolved that challenge
        itself rather than being handed its id by the client.

        :meth:`continue_attempt` withholds the claim because a transaction id arriving in the request proves
        nothing: anyone can name a live transaction. That reasoning does not apply where the server found the
        challenge on its own - the out-of-band push answer matches one by verifying a signature over its nonce,
        the client having sent no transaction id at all - and there the engagement with the challenge *is* the
        thing that produced the id. Nothing further can confirm it, either: such a caller only learns the
        transaction while logging the row, at which point a claim left unsettled would already have been minted
        into an attempt of its own.

        A no-op once this request has settled on an attempt, so a challenge created and answered inside one
        request keeps the attempt it started with.
        """
        self.continue_attempt(transaction_id)
        self.confirm_attempt(transaction_id)

    def confirm_attempt_for_serials(self, serials: Iterable[str]) -> None:
        """
        Settle on the claimed attempt when its challenge belongs to one of *serials* - the tokens this request is
        authenticating against.

        The link the claim was missing. A request that is answering a challenge is a request about the token that
        challenge was issued for, whatever becomes of the answer: the token may be disabled, out of its validity
        period or otherwise unusable, and the row still belongs to the attempt it is a step of. A request that merely
        carries someone's transaction id is about no such token, and keeps an attempt of its own.
        """
        if self._attempt_id is not None or not self._claimed_serial:
            return
        if self._claimed_serial in set(serials):
            self._attempt_id = self._claimed_attempt_id

    def add_outcomes(self, outcomes: list[ConditionalAccessOutcome]) -> None:
        """
        Buffer what conditional access decided *before* this request logged anything - the pre-auth DENY decision,
        enforced or dry-run.

        There is no row to record them against yet, and for a rejected request there will not be one until the
        pre-check stages its own event. So they wait here and the next staged event takes them over (:meth:`stage`).
        A request that never stages an event drops them, which is correct: with no authentication event there is
        nothing the outcome could belong to, and the decision will be re-derived on the next request that does log one.
        """
        self.pending_outcomes.extend(outcomes)

    def stage(self, event: PendingAuthEvent) -> PendingAuthEvent:
        """
        Add *event* to this request's buffer and return it, so the caller can keep the handle - a later stage can
        still amend the event, and its ``row_id`` becomes available once it is written.

        Any outcomes buffered by :meth:`add_outcomes` are handed to this event, so they are written as soon as its row
        id is known.
        """
        if self.pending_outcomes:
            event.outcomes.extend(self.pending_outcomes)
            self.pending_outcomes.clear()
        self.pending.append(event)
        return event

    def flush(self) -> bool:
        """
        Bring the database in line with everything staged: insert the events that have no row yet, oldest first,
        re-write the rows of events amended since they were written, and record the conditional-access outcomes waiting
        on a row id.

        Idempotent, so it is safe to call at any point and again at request teardown: an event that is already stored
        and unchanged is skipped, and outcomes already recorded are dropped from the event. Guarded internally - a
        failure is logged and swallowed, and the affected events keep their "needs writing" state so a later flush
        retries them.

        :return: whether everything staged is now stored as the events describe it
        """
        inserted = write_authentication_events(self.unwritten, self.token_types_by_serial)
        updated = update_authentication_events(self.amended, self.token_types_by_serial)
        recorded = self._record_outcomes()
        return inserted and updated and recorded

    def _record_outcomes(self) -> bool:
        """
        Write the outcomes carried by staged events whose row now exists, and clear them so a later flush does not
        record them twice.

        An outcome is only meaningful next to the request it belongs to, so one whose event has no row (the write
        failed) stays on the event and is retried by the next flush. The list is emptied in place: assigning to the
        event would mark it "changed" and provoke a pointless UPDATE of columns that did not move.
        """
        recorded = True
        for event in self.pending:
            if not event.outcomes or event.row_id is None:
                continue
            if record_outcomes(event.outcomes, event.row_id):
                event.outcomes.clear()
            else:
                recorded = False
        return recorded

    def reclassify(self, event_type: AuthEventType, reason_detail: dict | None = None, **fields: Any) -> None:
        """
        Correct the outcome of this request: assign *event_type* (and any other *fields*) to the staged event.

        Nothing else has to be updated - the policy evaluation reads the classification straight off the event (see
        :meth:`run_post_eval`), so correcting the event is all there is to it. *fields* are applied only when given, so
        a post-policy that has no serial of its own does not clear the logged one.

        *reason_detail* is **merged** into the event's existing detail rather than assigned, which is why it is a
        parameter of its own instead of one more field: the detail is a namespace several layers write into (the token
        layer records why each of the user's tokens failed, a post-policy the rule that overrode them), and assigning
        it - as passing ``other_info`` would - drops what the layer below recorded. The ``reasons`` list, in contrast,
        is an ordinary field and is *replaced* like any other: a caller correcting the outcome is saying the reasons
        it passes are the ones that now hold.

        With nothing :attr:`amendable` this is a no-op: a caller with no event of its own must stage one instead.
        """
        event = self.amendable
        if event is None:
            return
        event.event_type = event_type
        if reason_detail:
            other_info = dict(event.other_info or {})
            other_info[REASON_DETAIL_INFO_KEY] = {**other_info.get(REASON_DETAIL_INFO_KEY, {}), **reason_detail}
            event.other_info = other_info
        for name, value in fields.items():
            setattr(event, name, value)

    def run_post_eval(self) -> None:
        """
        Let the conditional-access engine react to what this request logged.

        Nothing is reported back, because nothing is reported to the client: a restriction this request writes
        applies from the *next* request, which the pre-check refuses (see
        :func:`~privacyidea.api.lib.conditional_access.conditional_access_precheck`). The response in flight keeps
        whatever it had coming.

        Nothing has to be scheduled: staging an authentication event *is* the signal, and everything the engine needs
        is already recorded - the classification comes from the request's :attr:`classifying` event, the principal and
        source IP from the request's :class:`AuthPrincipal` and :attr:`source_ip`. That removes the second copy of
        those values that a separate "schedule" step would keep, and with it any chance of the two disagreeing after a
        :meth:`reclassify`.

        Only the classifying event is evaluated, which is one evaluation per request. Where a request stages several
        (``push_wait``: the challenge trigger, then the terminal outcome) the earlier ones are still counted - counts
        are taken over the stored rows - they just do not each provoke their own evaluation.

        Idempotent **per classification**, not merely once: once the engine has returned for one, a repeated call
        is skipped, while a post-policy that corrects the outcome in between is evaluated again - the engine would
        otherwise be left having judged a classification that no longer holds. Request teardown is the only caller,
        so nothing reaches that guard today; it is what keeps the evaluation safe to drive from anywhere else.

        The evaluation counts events over the authentication log, so it must run **after** :meth:`flush` - otherwise
        the count would miss the very event that triggered it. That ordering also keeps the counts from reading a stale
        snapshot: under MySQL/MariaDB's REPEATABLE READ an open read transaction hides rows a concurrent request
        committed since it began, and the flush commits, so the counts start from a fresh view on every backend. The
        pre-check leaves none open either, having released its connection
        (:func:`~privacyidea.lib.conditional_access.session.release_ca_connection`). Should a caller ever reach here
        *without* a preceding commit, that no longer holds and the read view has to be ended explicitly first.

        Every error is swallowed: this only writes state that the *next* request consults and must never affect the
        response that already completed.

        What the engine decided comes back as outcomes, and they are recorded here against the row of the event it
        judged - a dry-run policy's included, since that records what it *would* have done. The row id is available
        because :meth:`flush` ran first; had the row not been written, the outcomes are dropped with a log message
        rather than stored without the request they belong to.

        The :class:`~privacyidea.lib.conditional_access.context.CAContext` a policy's conditions are matched against is
        assembled here rather than by :func:`~privacyidea.api.lib.utils.build_ca_context`: everything it needs is
        already recorded, so this stays Flask-free and - more importantly - the conditions are evaluated against
        exactly the identity the row states. ``user_role`` is taken off the event for that reason: it was determined
        when the event was staged, from the ``internal_admin`` flag the caller verified, which a local database admin
        cannot be classified without. ``username`` comes off it for the same reason, and is the other half of that
        identity: a local admin has no user object, so the pair is all a policy can count and lock them by (see
        :func:`~privacyidea.lib.conditional_access.engine.lock_subject`).

        The event types conditional access writes for its own rejections are skipped: evaluating them would let a lock
        feed itself, since a locked user's rejected requests would keep the count above the threshold forever. They are
        also absent from the trackable vocabulary, so no policy could match one anyway - this saves the query and keeps
        the guarantee readable where the evaluation happens
        (:data:`~privacyidea.lib.conditional_access.authentication_event_types.CA_ENFORCEMENT_EVENT_TYPES`).

        What is evaluated is the request's :attr:`classifying` event rather than simply the last one staged, because
        the engine is asked about a single event type and a client signal staged on the way out would otherwise be
        it - see there.
        """
        event = self.classifying
        if event is None or event.event_type == self._evaluated_as:
            return
        if event.event_type in CA_ENFORCEMENT_EVENT_TYPES:
            log.debug(f"Not evaluating conditional-access policies for {event.event_type}: this request was rejected "
                      f"by conditional access itself.")
            return
        # Deferred import: the engine pulls in the ORM models, so importing it at module level would risk an
        # import-order cycle during app startup.
        from privacyidea.lib.conditional_access.engine import evaluate_conditional_access_policies
        # Every field the engine evaluates comes off the staged event or this context, so a field left out here is
        # not "unknown" to a condition - it reads as *absent*, which an IN condition treats as no match and a NOT_IN
        # as a match. Omitting the endpoint silently inverted every ENDPOINT condition on this path.
        # own_row_ids is every row *this* request wrote (self.pending is per app context, i.e. per request - see
        # the module docstring), not the attempt_id: an attempt can span several requests (continue_attempt joins
        # an earlier one's), so attempt_id alone would also name rows an earlier request already contributed and
        # a previous evaluation already counted.
        own_row_ids = tuple(staged.row_id for staged in self.pending if staged.row_id is not None)
        try:
            # The token types of the row being judged, read like its token rows were written.
            token_types = frozenset(token_types_of(event_serials(event.serial), self.token_types_by_serial).values())
            context = CAContext(user=self.principal.user or None, username=event.username, source_ip=self.source_ip,
                                user_role=event.user_role, endpoint=event.endpoint,
                                own_row_ids=own_row_ids or None, token_types=token_types)
            outcomes = evaluate_conditional_access_policies(context, event.event_type)
        except Exception as ex:
            log.warning(f"Conditional-access policy evaluation failed: {ex!r}")
            return
        # Marked evaluated only now, so a failure above leaves the classification unevaluated: a later call for it
        # evaluates rather than skipping a second attempt.
        self._evaluated_as = event.event_type
        record_outcomes(outcomes, event.row_id)

    def finalize(self) -> None:
        """
        Write everything staged and then evaluate the policies against it. Called from request teardown; both halves
        are guarded, so this never raises.
        """
        self.flush()
        self.run_post_eval()


def get_ca_context() -> ConditionalAccessContext:
    """
    Return this app context's :class:`ConditionalAccessContext`, creating it on first use.
    """
    store = get_request_local_store()
    context = store.get(_CONTEXT_KEY)
    if context is None:
        context = ConditionalAccessContext()
        store[_CONTEXT_KEY] = context
    return context


def _request_token_filters() -> tuple[TokenTypeFilter, ...]:
    context = peek_ca_context() if has_request_context() else None
    return context.token_filters if context else ()


def authentication_token_filter_active() -> bool:
    """Whether a credential shortcut would bypass a matching token restriction."""
    return bool(_request_token_filters())


def authentication_token_type_permitted(token_type: str) -> bool:
    """Check a challenge type when there is no individual token to select yet."""
    return all(rule.permits(token_type) for rule in _request_token_filters())


def filter_authentication_tokens(tokens: list["TokenClass"]) -> list["TokenClass"]:
    """
    Apply the gate's server-side filters, preserving the candidate order.

    Every candidate's type is remembered for the authentication log, which records the tokens a request names with
    their type (see :attr:`ConditionalAccessContext.token_types_by_serial`).
    """
    if has_request_context() and tokens:
        known = get_ca_context().token_types_by_serial
        for token in tokens:
            known.setdefault(token.get_serial(), token.get_tokentype().lower())
    filters = _request_token_filters()
    if not filters:
        return tokens
    return [token for token in tokens if all(rule.permits(token.get_type()) for rule in filters)]


def continue_attempt(transaction_id: str | None) -> None:
    """
    Let this request join the attempt the challenge *transaction_id* was triggered for
    (:meth:`ConditionalAccessContext.continue_attempt`).

    For ``before_request``, which has to do this ahead of the token logic. A request that carries no transaction
    continues nothing, and is not given a buffer just to establish that.
    """
    if transaction_id:
        get_ca_context().continue_attempt(transaction_id)


def join_attempt(transaction_id: str | None) -> None:
    """
    Join the attempt of a challenge this caller resolved itself
    (:meth:`ConditionalAccessContext.join_attempt`).
    """
    if not has_request_context() or not transaction_id:
        return
    get_ca_context().join_attempt(transaction_id)


def confirm_attempt_for_serials(serials: Iterable[str]) -> None:
    """
    Settle on the claimed attempt when its challenge belongs to one of *serials*
    (:meth:`ConditionalAccessContext.confirm_attempt_for_serials`).
    """
    if not has_request_context():
        return
    get_ca_context().confirm_attempt_for_serials(serials)


def confirm_attempt(transaction_id: str | None = None) -> None:
    """
    Settle on the attempt this request claimed, because it has been shown to be continuing that challenge
    (:meth:`ConditionalAccessContext.confirm_attempt`).

    Safe to call outside a request: there is then no attempt to speak of, and none is created here - a request that
    claimed nothing has nothing to settle, and giving it a buffer to establish that would be pointless.
    """
    if not has_request_context():
        return
    get_ca_context().confirm_attempt(transaction_id)


def current_attempt_id() -> str | None:
    """
    The attempt id of the request in progress, or ``None`` when there is no request to attribute anything to.

    For :func:`~privacyidea.lib.token.auth.create_challenge`, which stamps it into every challenge so a later request
    answering that challenge can rejoin the attempt.

    An attempt is a property of one HTTP request, so this deliberately tests for a **request** context rather than
    merely an app context. A ``pi-manage`` command or a periodic task runs inside an app context and would otherwise be
    handed an attempt id - and since the buffer lives on ``g``, which such a task holds for its whole run, every
    challenge it created would be stamped with the *same* id and read back as one authentication attempt. Outside a
    request there is no attempt to speak of, so the challenge carries none and a request answering it starts its own.
    """
    if not has_request_context():
        return None
    return get_ca_context().attempt_id


def claimed_ca_message() -> str | None:
    """
    The error message conditional access claims for this response (or ``AuthError``), or ``None`` when it wrote none.

    ``hide_specific_error_message`` and ``no_detail_on_fail`` exist to suppress what privacyIDEA volunteers *by
    default* - which factor failed, why the token refused. A conditional-access message is the opposite: an admin
    either wrote it on the stage or turned it on by policy. The two are separate concerns, so both actions show
    this wording rather than their own generic text, and suppress everything else as usual - which costs a
    rejection nothing, since it has nothing else to say.

    Read with :func:`peek_ca_context`, so asking the question on a request that never touched conditional access
    does not bring a buffer into existence.
    """
    context = peek_ca_context()
    return context.own_message if context else None


def recheck_conditional_access_gate() -> Any:
    """
    Run the conditional-access gate this request passed again if the identity it checks has changed since.

    The gates sit above the pre-policies and the event handlers, so nothing runs for a locked user before the request
    is refused. A pre-event handler can change who the request is for after that: the RequestMangler replaces
    ``request.User`` with ``reset_user``, and can rewrite the ``serial`` or ``credential_id`` an endpoint resolves
    the token owner from without touching ``request.User`` at all. The event decorator therefore calls this after
    every pre-event handler, and the identity is resolved again the way the gate resolved it, so a change to either
    is noticed before any later handler or the view acts for it. Every identity the request acts for is thereby one
    the gate has checked.

    The decision the first check buffered is dropped: it was about an identity this request no longer acts for, and
    the row it would be recorded on is the new one's.

    :return: what the gate returns for a refused request - the rejection response on ``/validate/*``, while ``/auth``
        raises instead - or ``None`` when the request may continue, passed no gate, or still acts for the identity
        the gate checked
    """
    context = peek_ca_context()
    if context is None or context.gate_check is None:
        return None
    gate = context.gate_check
    identity = gate.resolve_identity()
    if identity == gate.identity:
        return None
    gate.identity = identity
    context.pending_outcomes.clear()
    return gate.check(identity)


def peek_ca_context() -> ConditionalAccessContext | None:
    """
    Return this app context's buffer if one was created, else ``None`` - without creating one.

    For request teardown, which has to flush whatever a request staged but should not bring a buffer into existence
    for the many requests that never log an authentication event.
    """
    return get_request_local_store().get(_CONTEXT_KEY)


def reset_ca_context() -> None:
    """
    Discard this app context's buffer, staged events and all, so the next :func:`get_ca_context` starts empty.

    A real request gets a fresh ``g`` and therefore a fresh buffer; this exists for the test suite, which pushes one
    app context per test class and would otherwise carry one test's staged events into the next. Deliberately
    *discards* rather than flushes: leftovers from a test body are not rows anybody asked to persist.
    """
    get_request_local_store().pop(_CONTEXT_KEY, None)
