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

import ipaddress
import json
import logging
import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from enum import StrEnum
from typing import Any, TYPE_CHECKING

from netaddr import AddrFormatError, IPAddress
from sqlalchemy import false, func, select, true
from sqlalchemy.orm import selectinload
from sqlalchemy.sql import ColumnElement

from privacyidea.lib import _
from privacyidea.lib.conditional_access.authentication_event_types import (AuthEventType,
                                                                           AuthLogUserRole,
                                                                           NON_REPRESENTATIVE_EVENT_TYPES,
                                                                           CountMode,
                                                                           RestrictionCause)
from privacyidea.lib.conditional_access.conditions import (condition_sql_filters,
                                                           conditions_match_row,
                                                           policy_conditions_are_scopable,
                                                           policy_matches_context)
from privacyidea.lib.conditional_access.context import CAContext, TokenTypeFilter
from privacyidea.lib.conditional_access.outcome_log import outcome_for_stage
from privacyidea.lib.conditional_access.session import get_ca_session, guarded_write
from privacyidea.lib.error import ResourceNotFoundError
from privacyidea.lib.utils import format_template
from privacyidea.lib.utils import safe_format as _safe_format
from privacyidea.lib.utils import canonical_client_ip, naive_utc
from privacyidea.models import (AuthenticationLog, BlockList, ConditionalAccessOutcome, ConditionalAccessPolicy,
                                ConditionalAccessPolicyCounterType, ConditionalAccessPolicyStage,
                                ConditionalAccessStageAction, UserLockState)
from privacyidea.models.utils import utc_now

if TYPE_CHECKING:
    from privacyidea.lib.user import User

log = logging.getLogger(__name__)


# --- What this module is ----------------------------------------------------------------------------------------------
# The conditional-access engine: it decides whether a request may proceed, then reacts to how that request turned
# out. Two entry points, one per phase of a request:
#
#   evaluate_access_decision()  - pre-auth, before any credential check. Counts the subject's prior events and
#                                 answers DENY / CONTINUE. A DENY refuses this one request and persists
#                                 nothing, so it lifts by itself as the failures age out of the window.
#   evaluate_conditional_access_policies() - post-response, once this request's authentication_log row exists so the
#                                 count includes it. Runs the actions of the single triggered stage: lock, block, email.
#
# Callers gate in a fixed order - locked user, then blocked source IP, then the DENY decision (see
# api/lib/conditional_access.py). A subject is exempted from a policy by an applicability condition on that policy
# (USER_REALM NOT_IN [...]), which excludes it from evaluation entirely.
#
# What a policy counts: its tracked event types, summed, over its window, for one subject. A `user` policy keys on
# the resolved (resolver, uid, realm); a `source_ip` policy keys on the IP and applies even when nobody resolves,
# which is what catches spraying. CountMode decides what "one" means - a row, a whole challenge-response attempt,
# or a distinct targeted account. Only the lock path forgives failures older than the last successful login; the
# pre-auth decision and every source_ip mode deliberately do not.
#
# What trips: stages, each with a failure threshold. Only the highest matching stage of a policy fires, and each of
# its actions decides for itself - once at the exact threshold by default, or on every request within the range its
# stage owns (at or above its threshold, below the next stage's).
#
# Policies run by ascending priority and the first one to decide wins. A `dry_run` policy still produces outcomes
# but changes nothing, which is how an admin measures a policy before enforcing it.
#
# This module writes no history: it returns ConditionalAccessOutcome objects because it never sees the id of the
# authentication-log row they belong to. Its own state writes go through guarded_write, one row per block.
# ----------------------------------------------------------------------------------------------------------------------


class ConditionalAccessAction(StrEnum):
    """
    Action types a :class:`~privacyidea.models.conditional_access_policy.ConditionalAccessPolicyStage`
    can execute when its failure threshold is met.

    :attr:`LOCK_USER`, :attr:`PERMANENT_LOCK_USER`, :attr:`EMAIL_ADMIN`,
    :attr:`EMAIL_USER`, :attr:`BLOCK_IP`, :attr:`PERMANENT_BLOCK_IP` and
    :attr:`WEBHOOK` are post-response side effects executed by
    :func:`evaluate_conditional_access_policies`.
    :attr:`DENY` decides the *current* request and :attr:`RESTRICT_TOKEN_TYPES`
    narrows the tokens it may use, so both are handled by the pre-auth decision
    step (:func:`evaluate_access_decision`) instead. The action
    table stores the string value, so the enum can grow without a schema change.

    An exemption is expressed as an applicability condition on the policy being
    exempted from (``USER_REALM NOT_IN [...]``), not as an action: conditions are
    the only scoping mechanism, and a policy whose conditions do not match is
    skipped in both phases, so the exemption covers the lock, block and email
    actions as well as the :attr:`DENY`.

    The ``PERMANENT_*`` variants ignore ``action_value`` and never expire (only an
    admin reset clears them); the timed :attr:`LOCK_USER` / :attr:`BLOCK_IP` read
    a duration from ``action_value`` and a missing/invalid one is a skipped
    misconfiguration (never silently permanent).
    """
    LOCK_USER = "LOCK_USER"
    PERMANENT_LOCK_USER = "PERMANENT_LOCK_USER"
    EMAIL_ADMIN = "EMAIL_ADMIN"
    EMAIL_USER = "EMAIL_USER"
    BLOCK_IP = "BLOCK_IP"
    PERMANENT_BLOCK_IP = "PERMANENT_BLOCK_IP"
    DENY = "DENY"
    RESTRICT_TOKEN_TYPES = "RESTRICT_TOKEN_TYPES"
    WEBHOOK = "WEBHOOK"


#: The actions the pre-auth decision step executes (see :func:`evaluate_access_decision`). The post-response engine
#: neither runs nor records them: their outcome is recorded when the decision is made.
PRE_AUTH_ACTIONS = frozenset({ConditionalAccessAction.DENY, ConditionalAccessAction.RESTRICT_TOKEN_TYPES})

#: The two ``mode`` values of a :attr:`ConditionalAccessAction.RESTRICT_TOKEN_TYPES` action.
TOKEN_RESTRICTION_MODES = ("allow", "exclude")


#: Every action, most severe first - the one severity ordering there is, so an action reads the same wherever it
#: is met. It ranks the messages of the restrictions a request is refused by (:func:`rank_and_deduplicate`) and
#: orders the suggestions the policy editor offers
#: (:data:`~privacyidea.lib.conditional_access.policy.DEFAULT_ERROR_MESSAGES`). Both consumers filter it to what
#: they cover - only a restriction in force or a denial has anything to say - so an action that reports nothing
#: to the user still belongs here, ranked, against the day it does.
ACTION_SEVERITY: tuple[ConditionalAccessAction, ...] = (
    ConditionalAccessAction.PERMANENT_LOCK_USER,
    ConditionalAccessAction.PERMANENT_BLOCK_IP,
    ConditionalAccessAction.LOCK_USER,
    ConditionalAccessAction.BLOCK_IP,
    ConditionalAccessAction.DENY,
    ConditionalAccessAction.RESTRICT_TOKEN_TYPES,
    ConditionalAccessAction.EMAIL_USER,
    ConditionalAccessAction.EMAIL_ADMIN,
    ConditionalAccessAction.WEBHOOK,
)

#: Severity rank of each action, mirroring
#: ``_EVENT_RANK`` in :mod:`~privacyidea.lib.conditional_access.authentication_event_types`.
_ACTION_RANK: dict[ConditionalAccessAction, int] = {action: rank for rank, action in enumerate(ACTION_SEVERITY)}


class AccessDecision(StrEnum):
    """
    The verdict of the pre-auth conditional-access decision step
    (:func:`evaluate_access_decision`) for a single request.

    :attr:`DENY` rejects the current request outright (no persistent state is
    written); :attr:`CONTINUE` is the default ("no policy denied this request")
    and lets the normal flow proceed. It maps to the
    :attr:`ConditionalAccessAction.DENY` stage action, which - unlike the
    lock/email/block actions - decides the current request and so is handled
    here, before authentication, rather than in the post-response engine.

    Two states rather than a bool, because "no policy had an opinion" and "a
    policy said yes" are worth telling apart in the logs, and because the enum can
    grow if another standing verdict is ever added.
    """
    DENY = "DENY"
    CONTINUE = "CONTINUE"


class ConditionalAccessTarget(StrEnum):
    """
    The identity a policy counts, thresholds, and enforces against.

    :attr:`USER` (the default) counts one user's failures over the window and
    locks that user. :attr:`SOURCE_IP` counts a single source IP's activity -
    by default the *distinct users* it fails against (spraying), or plain request
    / attempt volume in the other count modes - and blocks that IP. The value
    drives what the threshold keys on and what the action targets (so the allowed
    actions differ by target, enforced in the CRUD layer); the count *mode* within
    a target is a separate axis (see :class:`CountMode`).
    """
    USER = "user"
    SOURCE_IP = "source_ip"


# The ``recipient_group`` values of an EMAIL_ADMIN action that mean "every internal DB admin with an email
# address" (see :func:`_resolve_admin_recipients`). Any other value is read as a comma-separated address list
# when it contains an ``@``, and is otherwise an unknown group the action is skipped for - which is why the
# CRUD layer validates against this same set at write time.
ADMIN_RECIPIENT_GROUPS = frozenset({"internal_admins", "admins", "all"})

#: The action that restricts a given target for a given duration - and so the action a stored restriction is
#: described by. A row remembers its subject and its expiry but not which action wrote it; it does not need to,
#: because those two facts name the action exactly.
RESTRICTION_ACTIONS: dict[tuple[ConditionalAccessTarget, bool], ConditionalAccessAction] = {
    (ConditionalAccessTarget.USER, False): ConditionalAccessAction.LOCK_USER,
    (ConditionalAccessTarget.USER, True): ConditionalAccessAction.PERMANENT_LOCK_USER,
    (ConditionalAccessTarget.SOURCE_IP, False): ConditionalAccessAction.BLOCK_IP,
    (ConditionalAccessTarget.SOURCE_IP, True): ConditionalAccessAction.PERMANENT_BLOCK_IP,
}

#: The target a restricting action writes to, so what a stage claims to have restricted can be checked against
#: the row that ended up in force (see :func:`_restrictions_standing`).
RESTRICTED_TARGET_BY_ACTION: dict[ConditionalAccessAction, ConditionalAccessTarget] = {
    action: target for (target, _permanent), action in RESTRICTION_ACTIONS.items()
}

#: The actions whose effect a request can ever be told about: the ones that restrict a target, plus ``DENY``.
#: A message is said by the pre-check refusing a restricted request - off the row in force - or by the pre-auth
#: decision that denies one, so a stage carrying none of these turns no request away and its wording has nowhere
#: to be shown. What an action *does* is the property here, which is why this is not read off the table of
#: default wording (:data:`~privacyidea.lib.conditional_access.policy.DEFAULT_ERROR_MESSAGES`): that table
#: happens to cover exactly these actions today, but it answers "which actions have a default sentence", and an
#: editing convenience added to or taken from it must not silently change what the editor believes can report.
REPORTING_ACTIONS: frozenset = frozenset(RESTRICTED_TARGET_BY_ACTION) | {ConditionalAccessAction.DENY}


@dataclass(frozen=True)
class RestrictionStatus:
    """
    The state of an active conditional-access restriction on a single identity:
    a user lock (:func:`get_user_lock`) or a source-IP block
    (:func:`get_ip_block`). Both return this same shape so callers (e.g. the
    ``/auth`` rejection messages) can treat them uniformly.

    :ivar permanent: ``True`` for a restriction that only an admin reset clears.
    :ivar expires_at: naive-UTC expiry of a timed restriction, or ``None`` when
        permanent.
    :ivar seconds_remaining: whole seconds until a timed restriction expires
        (``>= 0``), or ``None`` when permanent.
    :ivar target: whose restriction it is. Part of describing one, and what lets a row with no error message of its
        own be described by the default error message for its shape: the row does not record which action wrote it,
        but target and :attr:`permanent` together name that action exactly.
    :ivar error_message: the message template stored on the restriction when it was applied, or
        ``None`` to say nothing. Rendered with :func:`render_error_message`; kept as the template
        rather than finished text so ``{duration}`` reflects the time left *now*, not at lock time.
        A permanent restriction has no time left, so that tag is left as written.
    """
    permanent: bool
    expires_at: "datetime | None"
    seconds_remaining: "int | None"
    target: "ConditionalAccessTarget"
    error_message: "str | None" = None


# The one tag substituted into a stored error message. Everything else - "{}", "{whatever}" - is left
# exactly as written, so an admin can use braces in ordinary prose without escaping them.
DURATION_TAG = "{duration}"


def _render_duration(restriction: "RestrictionStatus") -> str:
    """
    The remaining time of a timed *restriction* as a rough, user-facing phrase.

    Deliberately coarse: a lock is a thing to come back after, not to count down, and a precise figure
    would only tell an attacker exactly when to retry.
    """
    seconds = max(0, restriction.seconds_remaining or 0)
    # Round up, and never below one minute: "in about 0 minutes" would invite an immediate retry.
    minutes = max(1, -(-seconds // 60))
    if minutes < 60:
        return _("{minutes} minute(s)").format(minutes=minutes)
    return _("{hours} hour(s)").format(hours=-(-minutes // 60))


@dataclass(frozen=True)
class StageMessage:
    """
    One user-facing message describing a restriction in force, already rendered (see
    :func:`restriction_messages`).

    :ivar text: what to show; ``{duration}`` is substituted here, against the time the restriction has left now.
    :ivar action: the action this message is about, which ranks it (:data:`ACTION_SEVERITY`) so a caller showing
        several leads with the one the user can do least about. Named by the row's own target and expiry rather
        than by the action that happened to write it (see :data:`RESTRICTION_ACTIONS`).
    """
    text: str
    action: ConditionalAccessAction


def render_error_message(error_message: str | None,
                         restriction: "RestrictionStatus | None" = None) -> str | None:
    """
    The user-facing text for *error_message*, or ``None`` when there is none and the caller should stay
    generic.

    ``{duration}`` only means something where there is a remaining time, so it is substituted only
    against a timed restriction. Everywhere else - a permanent lock or block, a ``DENY``, a stage that
    merely notified - it is left exactly as written, like any other tag we do not substitute. That is a
    misconfiguration rather than a case to handle: a countdown was written for something that does not
    count down.

    A plain string replacement, not :func:`_safe_format`: with a single tag there is nothing to parse,
    a stray brace in the admin's prose cannot make the substitution fail (``format_map`` would raise on
    a bare ``{}`` and return the template untouched, silently dropping the duration), and no attribute
    traversal is reachable from admin-supplied text.

    Call this only when the request is actually being turned away. An expired or absent lock is not a
    rejection at all - there is nothing to tell the user - so passing ``None`` to mean "not locked"
    would log a missing duration for a login that is about to succeed.

    :param error_message: the stored template, or ``None``
    :param restriction: the restriction in force, when there is one; ``None`` for a decision or a
        notification, which turn a request away without leaving anything behind
    """
    if not error_message:
        return None
    if DURATION_TAG not in error_message:
        return error_message
    if restriction is None or restriction.permanent or restriction.seconds_remaining is None:
        # debug: the editor is where this is caught, and the line repeats on every rejected request from
        # a caller we do not control - at any louder level a permanently locked account would let someone
        # else choose our log volume.
        log.debug(f"Leaving {DURATION_TAG} unsubstituted: it was configured for a restriction that has no "
                  f"remaining time.")
        return error_message
    return error_message.replace(DURATION_TAG, _render_duration(restriction))


def rank_and_deduplicate(messages: list["StageMessage"]) -> list["StageMessage"]:
    """
    The messages to show, ordered by :data:`ACTION_SEVERITY` and with each distinct sentence kept once.

    Ranked before de-duplicating, so where the same sentence stands on a user lock and on a source-IP block, the
    copy kept is the one labelled with the severer action - and a reader of the result sees the ranking the
    restriction earned. The sort is stable, so messages of equal severity stay in the order they were collected
    in. A message about an action with no rank sorts last, so an oversight in :data:`ACTION_SEVERITY` costs the
    order rather than the message.
    """
    seen: set[str] = set()
    unique: list[StageMessage] = []
    for message in sorted(messages, key=lambda message: _ACTION_RANK.get(message.action, len(ACTION_SEVERITY))):
        if message.text not in seen:
            seen.add(message.text)
            unique.append(message)
    return unique


def restriction_messages(*restrictions: "RestrictionStatus | None",
                         use_default_error_message: bool = False) -> list["StageMessage"]:
    """
    The error message of each of *restrictions* that carries any, ranked and de-duplicated.

    Silent by default: a restriction carrying no error message produces none, and ``None`` (nothing in force)
    contributes nothing at all. With *use_default_error_message* the wording for the restriction's shape stands
    in for a missing one, which is what the ``show_default_ca_error_message`` policy buys - an admin gets the same
    sentence they would have got by writing the suggestion onto every stage by hand. Silent is not the same as
    generic: producing no message is what leaves a rejection indistinguishable from any other failure, and what
    the response then says instead is the caller's question to answer.

    Called only by the pre-check that refuses a restricted request
    (:func:`~privacyidea.api.lib.conditional_access._evaluate_rejection`): a restriction is described from the row
    in force, on the requests it actually refuses, and never by the evaluation that wrote it.
    """
    # Deferred: policy imports the action/target enums from here, so importing it at module level
    # would close a cycle.
    from privacyidea.lib.conditional_access.policy import default_error_message

    messages = []
    for restriction in restrictions:
        if not restriction:
            continue
        # The row records what is in force, not which action put it there - and those two facts name it exactly.
        action = RESTRICTION_ACTIONS[(restriction.target, restriction.permanent)]
        template = restriction.error_message
        if not template and use_default_error_message:
            template = default_error_message(action)
        text = render_error_message(template, restriction)
        if text:
            messages.append(StageMessage(text, action))
    return rank_and_deduplicate(messages)


@dataclass
class ConditionalAccessEvaluation:
    """
    What one post-response evaluation produced: the outcomes to record as the request's conditional-access history,
    and which targets it actually left a restriction on.

    Engine-internal. :func:`evaluate_conditional_access_policies` hands its caller the outcomes alone, since a
    restriction says nothing on the request that trips it and there is nothing else for the caller to do with the
    targets. They are carried this far because the outcomes are only trustworthy once checked against them - see
    :func:`_restrictions_standing`.

    The engine returns the outcomes instead of writing the history itself. It has no access to the id of the
    authentication-log row (it runs before the row exists on the pre-auth path, and never sees it on the other), and
    keeping the write out of here is what leaves the engine free of Flask and of the request lifecycle - see
    :mod:`privacyidea.lib.conditional_access.outcome_log`.

    Also used as the per-policy result inside :func:`_evaluate_policy`, since "what this produced" is the same shape
    for one policy and for all of them.
    """
    outcomes: list[ConditionalAccessOutcome] = field(default_factory=list)
    #: Which rows this evaluation left a restriction on, as the writes reported it.
    #: :func:`evaluate_conditional_access_policies` checks it against what :func:`_restrictions_standing` reads
    #: back, so a write that claimed a restriction no later request would be refused by records nothing.
    enforced_targets: set[ConditionalAccessTarget] = field(default_factory=set)


@dataclass
class AccessDecisionResult:
    """
    The verdict of the pre-auth decision step plus the outcomes it produced.

    A ``DENY`` yields an outcome (enforced or dry-run). A ``CONTINUE`` yields the outcomes of the token-type
    restrictions that apply, and none when no policy had an opinion.

    One type for a single policy's contribution (:func:`_policy_access_decision`) and for the whole evaluation
    (:func:`evaluate_access_decision`). Hence the default: :attr:`AccessDecision.CONTINUE` reads "this policy has no
    opinion" for the one and "no policy decided" for the other - which is what ``CONTINUE`` already means, so nothing
    needs a separate ``None`` to say it.
    """
    decision: AccessDecision = AccessDecision.CONTINUE
    outcomes: list[ConditionalAccessOutcome] = field(default_factory=list)
    # The error message of the stage that denied, read straight off it: a DENY decides this one request and
    # persists nothing, so unlike a lock there is no state row to copy it to and nothing to go stale.
    # None for CONTINUE, which turns no request away.
    error_message: "str | None" = None
    # The token-type restrictions in force for this request. A token takes part in the authentication only if every
    # one of them permits its type. Empty for DENY, which turns the request away before any token is selected.
    token_filters: tuple[TokenTypeFilter, ...] = ()


def _resolved(user: "User") -> bool:
    """
    Return ``True`` only for a fully resolved user, i.e. one with a complete
    ``(resolver, uid, realm)`` identity tuple. An unresolved user (e.g.
    ``USER_UNKNOWN``, which has ``uid=None``) has no such identity, and a local
    database admin has none either - see :class:`LockSubject`, which is what the
    engine counts and locks by. TODO replace later with #5170
    """
    return bool(user and user.uid and user.resolver and user.realm)


#: The resolver and realm a local database admin's lock row carries. They have neither, and the empty pair is
#: what tells their row apart from a user's, whose three key columns are all set by definition (see
#: :class:`LockSubject`).
_INTERNAL_ADMIN_RESOLVER = ""
_INTERNAL_ADMIN_REALM = ""


@dataclass(frozen=True)
class LockSubject:
    """
    The principal a ``user``-target policy counts the failures of and writes the lock for.

    Two kinds of principal can be locked, and they are identified differently - which is the whole reason this
    type exists, a single ``(resolver, uid, realm)`` tuple being able to name only the first of them:

    * a **resolved user**, identified by that tuple, exactly as the authentication log stores it;
    * a **local database admin**, who has no resolver, no uid and no realm - only a login name. Their log rows are
      identified by ``username`` together with ``user_role='admin-internal'``, the same pair the log's own
      visibility scoping identifies them by (see
      :class:`~privacyidea.lib.conditional_access.authentication_log.AuthenticationLogVisibilityScope`).

    The *state* row keys both shapes on the same three columns (see
    :class:`~privacyidea.models.conditional_access_policy.UserLockState`): a local admin is stored with an empty
    resolver and realm and the login name as the uid. That can never be mistaken for a user, whose row is only
    ever written for a principal with all three set - which is what :func:`_resolved` means, and what the manual
    :func:`~privacyidea.lib.conditional_access.state.lock_user` enforces as well. So only the *log filters* differ
    between the shapes, and they are the one thing this is asked for on the counting path.

    Build one through :meth:`for_user` or :meth:`for_internal_admin` rather than by hand: each answers ``None``
    for a principal it cannot identify, which is how "nobody here to count or lock" reaches the callers.
    """
    resolver: str
    uid: str
    realm: str
    #: The login name: the identity itself for a local admin, and for a user the login the state row denormalizes
    #: so a management view can name them without a live resolver lookup.
    username: str | None = None
    #: Which of the two shapes this is. Not derived from the empty resolver/realm, so what a row means never has
    #: to be inferred from what it lacks.
    internal_admin: bool = False

    @classmethod
    def for_user(cls, user: "User | None") -> "LockSubject | None":
        """
        The subject for *user*, or ``None`` when they are not fully resolved (an unknown login, or a local admin,
        who arrives here as an empty user) and so carry no identity tuple to count or lock by.
        """
        if not _resolved(user):
            return None
        return cls(resolver=user.resolver, uid=user.uid, realm=user.realm, username=user.login)

    @classmethod
    def for_internal_admin(cls, username: str | None) -> "LockSubject | None":
        """
        The subject for the local database admin *username*, or ``None`` with no name to key on.

        *username* has to be the spelling the ``admin`` table stores, which is what
        :func:`~privacyidea.api.lib.utils.log_authentication` records: both the count and the row match it
        case-sensitively, while the lookup that authenticated them need not have.
        """
        if not username:
            return None
        return cls(resolver=_INTERNAL_ADMIN_RESOLVER, uid=username, realm=_INTERNAL_ADMIN_REALM,
                   username=username, internal_admin=True)

    @property
    def state_key(self) -> tuple[str, str, str]:
        """The :class:`~privacyidea.models.conditional_access_policy.UserLockState` primary key of this subject."""
        return self.resolver, self.uid, self.realm

    @property
    def log_filters(self) -> list[ColumnElement[bool]]:
        """
        The ``authentication_log`` predicates that select this principal's rows.

        A user's three are in the column order of ``ix_authlog_user_event_time`` / ``ix_authlog_user_time``, so
        the counts are index range scans. A local admin's pair matches neither index - their rows carry no
        resolver, uid or realm at all - and is served by ``ix_authlog_admin_event_time`` /
        ``ix_authlog_admin_time``, which pair up the same way: the event count uses the one carrying
        ``event_type``, the attempt count the one that ranges on ``timestamp`` directly.
        """
        if self.internal_admin:
            return [AuthenticationLog.username == self.username,
                    AuthenticationLog.user_role == str(AuthLogUserRole.ADMIN_INTERNAL)]
        return [AuthenticationLog.resolver == self.resolver,
                AuthenticationLog.uid == self.uid,
                AuthenticationLog.realm == self.realm]

    def __str__(self) -> str:
        """How the subject reads in a log message."""
        if self.internal_admin:
            return f"local admin {self.username!r}"
        return f"user {self.username!r} ({self.resolver}/{self.realm})"


def lock_subject(context: CAContext) -> "LockSubject | None":
    """
    The principal *context* describes for counting and locking, or ``None`` when it describes none a
    ``user``-target policy could act on.

    The resolved user comes first, and a local admin only where the request says the principal is one: the role,
    which ``/auth`` verified (or, pre-auth, resolved from the name it was given), never the mere presence of a
    login name. Every request carries one of those, the unknown logins that must stay uncountable here included.
    """
    if context is None:
        return None
    subject = LockSubject.for_user(context.user)
    if subject is not None:
        return subject
    if context.user_role == str(AuthLogUserRole.ADMIN_INTERNAL):
        return LockSubject.for_internal_admin(context.username)
    return None


def _types_label(types: "list[str]") -> str:
    """Render a policy's tracked counter types for log messages, e.g.
    ``PASSWORD_FAIL, TOKEN_ONLY_FAIL`` (or ``(none)`` for an empty list)."""
    return ", ".join(types) if types else "(none)"


def _count_events(subject: Sequence[ColumnElement[bool]], event_types: list[str], window_seconds: float,
                  window_end: datetime | None = None, since_last_success: bool = False,
                  exclude_row_ids: "tuple[int, ...] | None" = None) -> int:
    """
    Count the ``authentication_log`` rows matching *subject* and *event_types* within the sliding window
    ``[window_end - window_seconds, window_end]`` (``PER_REQUEST``).

    *subject* is the list of SQLAlchemy WHERE conditions that identify whose rows to count - e.g.
    ``[AuthenticationLog.source_ip == ip]`` or the ``(resolver, uid, realm)`` equality triple; it is spread into every
    ``WHERE`` (including the last-success lookup) so the index the caller documents is used.

    With *since_last_success* the count is floored at the subject's most recent completed login
    (:attr:`AuthEventType.LOGIN_SUCCESS`) inside the window: failures preceding a successful login no longer count, so
    a success clears the slate. ``> last_success`` excludes the success row itself (a different event_type anyway, but
    the strict bound also keeps a same-instant failure from being masked by the success). The forensic log is
    untouched - only the *counted* range is narrowed.

    :param exclude_row_ids: leave these row ids out of the final count, but never out of the last-success lookup -
        unlike *subject* (which deliberately reaches both), excluding a row from *that* lookup too would move the
        reset floor itself, not just the count: if the excluded row happens to be the success the floor would
        otherwise stand on, "before this request's own contribution" would look further back in time than the
        unexcluded count did, and could then count *more* than the unexcluded count - making the two incomparable
        for :func:`_action_fires`'s ``count_before < threshold <= count``, which assumes count_before is the same
        count with strictly fewer rows.
    """
    window_end = naive_utc(window_end) if window_end is not None else utc_now()
    window_start = window_end - timedelta(seconds=window_seconds)
    type_values = [str(t) for t in event_types]
    lower_bound = AuthenticationLog.timestamp >= window_start
    if since_last_success:
        last_success = get_ca_session().scalar(
            select(func.max(AuthenticationLog.timestamp))
            .where(*subject,
                   AuthenticationLog.event_type == str(AuthEventType.LOGIN_SUCCESS),
                   AuthenticationLog.timestamp >= window_start,
                   AuthenticationLog.timestamp <= window_end))
        if last_success is not None:
            lower_bound = AuthenticationLog.timestamp > last_success
    conditions = [*subject, AuthenticationLog.event_type.in_(type_values), lower_bound,
                  AuthenticationLog.timestamp <= window_end]
    if exclude_row_ids:
        conditions.append(AuthenticationLog.id.notin_(exclude_row_ids))
    stmt = select(func.count()).select_from(AuthenticationLog).where(*conditions)
    return get_ca_session().scalar(stmt) or 0


def count_subject_events(subject: LockSubject, event_types: list[str],
                         window_seconds: float, window_end: datetime | None = None,
                         since_last_success: bool = False,
                         extra_filters: "Sequence | None" = None,
                         exclude_row_ids: "tuple[int, ...] | None" = None) -> int:
    """
    Count the ``authentication_log`` rows for one principal and event
    type(s) within a sliding time window ``[window_end - window_seconds, window_end]``.

    *event_types* is a list of :class:`AuthEventType` values; events matching
    **any** of them are counted together (one combined count), so a policy
    tracking ``[PASSWORD_FAIL, TOKEN_ONLY_FAIL]`` trips on the total of both
    rather than on either in isolation.

    The ``WHERE`` column order matches the composite index the subject's shape is served by (see
    :attr:`LockSubject.log_filters`) so this is an index range scan (the ``IN``
    over the event types still uses the same composite index).

    With *since_last_success* the count is floored at the user's most recent
    completed login (:attr:`AuthEventType.LOGIN_SUCCESS`) inside the window:
    failures that precede a successful login no longer count, so a successful
    authentication clears the slate. This makes the lock fire on *consecutive*
    failures since the last login rather than on every failure that happens to
    fall in the raw window (a legitimate user who just logged in is not re-locked
    by stale failures on the next single typo). The forensic log is untouched —
    only the *counted* range is narrowed.

    :param subject: whose rows are counted - a resolved user or a local database admin (see
        :class:`LockSubject`)
    :param event_types: the list of :class:`AuthEventType` values to
        count; rows matching any of them are counted together
    :param window_seconds: width of the look-back window in seconds
    :param window_end: the instant the window ends; defaults to :func:`utc_now`.
        An aware value is normalized to naive UTC to match the stored
        ``timestamp`` column.
    :param since_last_success: only count events after the most recent
        ``LOGIN_SUCCESS`` in the window (a successful login resets the counter)
    :param extra_filters: extra SQLAlchemy predicates ANDed into the ``WHERE``, narrowing which
        rows count to the ones a policy's conditions describe (see
        :func:`~privacyidea.lib.conditional_access.conditions.condition_sql_filters`). ``None`` or
        empty counts every row of the subject. Reaches the last-success lookup too, unlike *exclude_row_ids*
        (see :func:`_count_events`) - a condition scopes *what this policy tracks*, including what counts as
        its own reset event, where an excluded row is specifically "not counted a second time", never "not a
        reset".
    :param exclude_row_ids: leave these row ids out of the count only (see :func:`_count_events`).
    :return: the number of matching events
    """
    return _count_events([*subject.log_filters, *(extra_filters or ())],
                         event_types, window_seconds, window_end, since_last_success,
                         exclude_row_ids=exclude_row_ids)


def count_distinct_users_for_ip(source_ip: str, event_types: list[str], window_seconds: float,
                                window_end: datetime | None = None,
                                extra_filters: "Sequence | None" = None,
                                exclude_row_ids: "tuple[int, ...] | None" = None) -> int:
    """
    Count the number of **distinct accounts** a single *source_ip* targeted with any of *event_types* within the
    sliding window ``[window_end - window_seconds, window_end]``. This is the password-spraying / enumeration signal:
    one source IP hitting many different accounts, where per-user counting never trips because each account only sees a
    failure or two.

    An account is keyed by the ``(username, realm, resolver)`` triple - the **attempted** login, not the internal
    ``uid`` - so it counts the same for a resolved user and for an unresolved one: an attacker guessing thousands of
    *nonexistent* usernames (credential stuffing / user enumeration) is counted as thousands of distinct accounts,
    whereas keying on ``(resolver, uid, realm)`` would collapse every unresolved attempt into the single
    ``(NULL, NULL, NULL)`` identity and never trip. A request that carries no user at all (e.g. an initial
    usernameless passkey authentication) has a ``NULL`` username and collapses into a single group - harmless, since
    those are not an account-targeting signal.

    Known limitation: a serial-only authentication against a token that has *no user assigned* also produces a
    ``NULL``-username row, so brute-forcing many such userless tokens from one IP collapses into that same single
    group and is not seen here. That is deliberate - there is no account being targeted: a single userless token is
    bounded by its own fail counter, and the many-tokens case is raw volume, left to generic rate-limiting rather
    than to this distinct-account signal.

    Unlike :func:`count_subject_events` there is **no** ``since_last_success`` reset: a successful login by one account
    must not clear a spraying signal aggregated across all accounts of the IP.

    A portable ``COUNT(*)`` over a ``SELECT DISTINCT`` subquery is used. The ``WHERE`` matches
    ``ix_authlog_ip_event_time`` (source_ip, event_type, timestamp) so the subquery is an index range scan; the
    ``DISTINCT`` over the three account columns is a cheap sort/hash over that small per-IP result set.

    :param source_ip: the client IP whose distinct targeted accounts are counted
    :param event_types: the list of :class:`AuthEventType` values to
        count; rows matching any of them contribute
    :param window_seconds: width of the look-back window in seconds
    :param window_end: the instant the window ends; defaults to :func:`utc_now`.
        The engine passes the single reference instant captured for the whole
        evaluation so this count shares it with the new block's expiry.
    :param extra_filters: extra SQLAlchemy predicates ANDed into the ``WHERE``, narrowing which
        rows count to the ones a policy's conditions describe (see
        :func:`~privacyidea.lib.conditional_access.conditions.condition_sql_filters`). ``None`` or
        empty counts every row of the subject.
    :param exclude_row_ids: leave these row ids out, so the result is the set of accounts the *other* rows of the
        window name - the count before a request's own rows joined it. An account that request retried is still
        counted through its earlier rows, so the count does not drop for it.
    :return: the number of distinct targeted accounts
    """
    window_end = naive_utc(window_end) if window_end is not None else utc_now()
    window_start = window_end - timedelta(seconds=window_seconds)
    type_values = [str(t) for t in event_types]
    conditions = [AuthenticationLog.source_ip == source_ip,
                  AuthenticationLog.event_type.in_(type_values),
                  AuthenticationLog.timestamp >= window_start,
                  AuthenticationLog.timestamp <= window_end,
                  *(extra_filters or ())]
    if exclude_row_ids:
        conditions.append(AuthenticationLog.id.notin_(exclude_row_ids))
    distinct_accounts = (select(AuthenticationLog.username, AuthenticationLog.realm, AuthenticationLog.resolver)
                         .where(*conditions)
                         .distinct()
                         .subquery())
    return get_ca_session().scalar(select(func.count()).select_from(distinct_accounts)) or 0


# Older than any stored row, so a comparison against it is always "newer": the neutral value for the
# since_last_success floor when no success bounds the count (see _row_order).
_OLDEST_ROW_ORDER = (datetime.min, -1)


def _row_order(row: AuthenticationLog) -> tuple[datetime, int]:
    """
    The position of *row* in the chain of authentication-log rows: what "the latest row" means.

    ``timestamp`` leads and ``id`` only breaks its ties, because ``id`` is a plain autoincrement and therefore the
    insertion order of a *single writer* only. Under multi-master replication (Galera with
    ``wsrep_auto_increment_control``) each node writes from its own offset and applies remote writes asynchronously,
    so a row committed later on one node can carry a lower ``id`` than one committed earlier on another. Ordering the
    reduction by ``id`` there would let a failure that followed a success drop out of the count - the lock then fires
    one attempt late - and, symmetrically, let a success that followed a failure fail to reset the counter, locking
    out a user who did authenticate. ``timestamp`` is generated by the application (microsecond precision, see the
    :class:`~privacyidea.models.AuthenticationLog` model), so it orders across writer nodes.

    ``id`` as the tiebreaker is exact for the rows of one flush - same transaction, same node, ascending ids - and
    arbitrary for two rows that share a microsecond across instances, which is the residual clock-offset window and
    no finer than those events are distinguishable at all.
    """
    return row.timestamp, row.id


def _count_matching_attempts(rows: Sequence[AuthenticationLog], tracked_types: set[str],
                             since_last_success: bool = False,
                             row_filter: "Callable[[AuthenticationLog], bool] | None" = None) -> int:
    """
    Reduce authentication-log rows to one representative event per attempt and count the attempts whose
    representative is in *tracked_types*.

    All rows sharing an ``attempt_id`` are one authentication attempt. Its representative — the event that classifies
    the whole attempt — is the :attr:`AuthEventType.LOGIN_SUCCESS` row if the attempt ever logged in (a completed
    success is terminal: a later stray answer replayed on the same, now-answered challenge maps to the same
    ``attempt_id`` but must not undo the success), otherwise the **latest** row by :func:`_row_order`. That is the
    chronological order, which orders the multichallenge steps correctly independent of event type — e.g. a wrong answer
    *then* a continue reads as in-progress (latest = the continue), while a continue *then* a wrong answer reads as
    failed (latest = the fail), which an event-type ranking could not distinguish.

    The representative is carried as the *row*, not just its event type, because *row_filter* has to be asked of the
    event that classifies the attempt. For a succeeded attempt those are two different rows — the type comes from the
    success while the latest row may be that stray replay — and a policy tracking ``LOGIN_SUCCESS`` (a rate limit
    tracking every type) would otherwise classify by one row and filter by another.

    Comparisons rely on :class:`AuthEventType` being a ``str`` subclass, so the stored ``event_type`` strings match
    the enum members directly — no conversion needed.

    :param rows: the authentication-log rows of the attempts to reduce
    :param tracked_types: the event types a representative must be in to count the attempt
    :param since_last_success: only count attempts whose latest row is newer than the last ``LOGIN_SUCCESS`` row
        that *row_filter* admits - a condition scopes what the policy tracks, including what counts as its own reset
        event, as for the ``PER_REQUEST`` counters (see :func:`count_subject_events`)
    :param row_filter: an optional ``(row) -> bool`` applied to each attempt's representative row; an attempt whose
        representative it rejects does not count. ``None`` counts every reduced attempt. This is where a policy's
        conditions scope a ``PER_ATTEMPT`` count (see
        :func:`~privacyidea.lib.conditional_access.conditions.conditions_match_row`) — they cannot be applied to
        *rows* before this reduction without corrupting it.
    :return: the number of matching attempts
    """
    latest: dict[str, AuthenticationLog] = {}
    success: dict[str, AuthenticationLog] = {}
    last_success_order = _OLDEST_ROW_ORDER
    # First pass: for each row, track its attempt's latest row, its latest success row, and the newest LOGIN_SUCCESS
    # position the policy's conditions cover (the since_last_success reset point).
    for row in rows:
        if row.event_type in NON_REPRESENTATIVE_EVENT_TYPES:
            # A row conditional access wrote for its own rejection, or one describing the client a request arrived
            # with, must never classify the attempt: as the latest row it would replace a real tracked failure with
            # an untracked type and drop an already-counted attempt, stalling an escalation once the lock expires -
            # or, for a client signal, letting whoever can produce one at will hide every failed attempt behind it.
            continue
        order = _row_order(row)
        if row.event_type == AuthEventType.LOGIN_SUCCESS:
            if row_filter is None or row_filter(row):
                last_success_order = max(last_success_order, order)
            won = success.get(row.attempt_id)
            if won is None or order > _row_order(won):
                success[row.attempt_id] = row
        current = latest.get(row.attempt_id)
        if current is None or order > _row_order(current):
            latest[row.attempt_id] = row
    cutoff = last_success_order if since_last_success else _OLDEST_ROW_ORDER
    matches = 0
    # Second pass: for each attempt, count it if its representative's event type matches, it is newer than the last
    # success when flooring, and the row filter admits it.
    for attempt_id, row in latest.items():
        representative = success.get(attempt_id) or row
        if representative.event_type not in tracked_types or _row_order(row) <= cutoff:
            continue
        if row_filter is not None and not row_filter(representative):
            continue
        matches += 1
    return matches


def _count_attempts(subject: Sequence[ColumnElement[bool]], event_types: list[str], window_seconds: float,
                    window_end: datetime | None = None, since_last_success: bool = False,
                    row_filter: "Callable[[AuthenticationLog], bool] | None" = None,
                    exclude_row_ids: "tuple[int, ...] | None" = None) -> int:
    """
    Count whole authentication *attempts* matching *subject* whose representative event is in *event_types*, within the
    sliding window ``[window_end - window_seconds, window_end]`` (``PER_ATTEMPT``).

    Every in-window row of the subject is fetched, **whatever its event type** (a non-tracked ``LOGIN_SUCCESS`` must be
    able to supersede a tracked failure within its attempt), then grouped by ``attempt_id`` and reduced to one
    representative each (see :func:`_count_matching_attempts`). Only the *subject* + *timestamp* predicate hits the
    index, so callers document the matching ``*_time`` index. The rows are the small in-window set for one subject, so
    fetching full :class:`AuthenticationLog` objects (rather than columns) is negligible and keeps the reduction working
    on named attributes.

    The one exception is :data:`NON_REPRESENTATIVE_EVENT_TYPES`: a row conditional access wrote for its own
    rejection, or one describing the client a request arrived with, can never be an attempt's representative (see
    :func:`_count_matching_attempts`), and excluding them here rather than in Python means they cost neither a row
    over the wire nor an ORM object. It is an extra predicate
    on the same index range scan, not a different plan.

    *subject* deliberately carries no condition predicates - unlike the row counters, which take them as
    ``extra_filters``. Narrowing the ``WHERE`` here would hide rows from the reduction rather than from the count, and
    an attempt reduced from a subset of its own rows is misclassified, not narrowed. Conditions arrive as *row_filter*
    instead and are applied to the reduced representative (see :func:`_count_matching_attempts`).

    :param exclude_row_ids: leave these row ids out of the rows fetched, i.e. *before* the reduction to one
        representative per attempt runs - unlike *row_filter*, which only ever reaches the already-reduced
        representative and cannot be used for this. Excluding a row this way can change - or remove entirely -
        which row an attempt's representative is, without dropping the attempt itself when it has other,
        non-excluded rows.
    """
    window_end = naive_utc(window_end) if window_end is not None else utc_now()
    window_start = window_end - timedelta(seconds=window_seconds)
    conditions = [*subject,
                  AuthenticationLog.timestamp >= window_start,
                  AuthenticationLog.timestamp <= window_end,
                  AuthenticationLog.event_type.notin_(sorted(str(event) for event in NON_REPRESENTATIVE_EVENT_TYPES))]
    if exclude_row_ids:
        conditions.append(AuthenticationLog.id.notin_(exclude_row_ids))
    query = select(AuthenticationLog).where(*conditions)
    if row_filter is not None:
        # A policy's conditions may read the tokens a row names, which are not loaded on their own (lazy="raise").
        query = query.options(selectinload(AuthenticationLog.tokens))
    rows = get_ca_session().scalars(query).all()
    return _count_matching_attempts(rows, set(event_types), since_last_success=since_last_success,
                                    row_filter=row_filter)


def count_subject_attempts(subject: LockSubject, event_types: list[str],
                           window_seconds: float, window_end: datetime | None = None,
                           since_last_success: bool = False,
                           row_filter: "Callable[[AuthenticationLog], bool] | None" = None,
                           exclude_row_ids: "tuple[int, ...] | None" = None) -> int:
    """
    Count whole authentication *attempts* (not individual ``authentication_log`` rows) for one principal whose
    representative event matches *event_types*, within a sliding time window ``[window_end - window_seconds,
    window_end]``. This is the
    :attr:`~privacyidea.lib.conditional_access.authentication_event_types.CountMode.PER_ATTEMPT` counterpart of
    :func:`count_subject_events`, so a multi-request challenge / multichallenge login counts once. The ``WHERE``
    is the subject's own columns followed by ``timestamp``, matching ``ix_authlog_user_time`` for a user and
    ``ix_authlog_admin_time`` for a local admin.

    :param subject: whose attempts are counted - a resolved user or a local database admin (see
        :class:`LockSubject`)
    :param event_types: the event types an attempt's representative must match (a list; may hold a single entry)
    :param window_seconds: width of the look-back window in seconds
    :param window_end: the instant the window ends; defaults to :func:`utc_now`. An aware value is normalized to
        naive UTC.
    :param since_last_success: only count attempts after the user's most recent completed login in the window (a
        successful login resets the counter); see :func:`_count_matching_attempts`
    :param row_filter: an optional ``(row) -> bool`` narrowing the count to the attempts a policy's conditions
        describe. It takes a row predicate rather than the ``extra_filters`` SQL predicates the event counters take:
        the conditions must be applied to the *reduced* representative, never to the rows the reduction reads (see
        :func:`_count_attempts`). ``None`` counts every attempt of the subject.
    :param exclude_row_ids: leave these row ids out of the rows fetched before the attempt reduction runs (see
        :func:`_count_attempts`) - used to compute the count as it stood before the current request's own
        contribution, without dropping an attempt that also has other, non-excluded rows.
    :return: the number of matching attempts
    """
    return _count_attempts(subject.log_filters,
                           event_types, window_seconds, window_end, since_last_success,
                           row_filter=row_filter, exclude_row_ids=exclude_row_ids)


def count_ip_events(source_ip: str, event_types: list[str], window_seconds: float,
                    window_end: datetime | None = None, extra_filters: "Sequence | None" = None,
                    exclude_row_ids: "tuple[int, ...] | None" = None) -> int:
    """
    Count the ``authentication_log`` rows a single *source_ip* produced with any of *event_types* within the sliding
    window ``[window_end - window_seconds, window_end]``. This is the
    :attr:`~privacyidea.lib.conditional_access.authentication_event_types.CountMode.PER_REQUEST` counterpart of
    :func:`count_distinct_users_for_ip`: raw per-IP request volume rather than the distinct-accounts signal - the IP
    analogue of :func:`count_subject_events` keyed on the source IP instead of the subject's own columns.

    Unlike the user counter there is **no** ``since_last_success`` reset: a successful login by one account must not
    clear a volume signal aggregated across everything the IP sent (same reasoning as
    :func:`count_distinct_users_for_ip`). Every matching row counts regardless of user, so userless serial attempts -
    the documented blind spot of the distinct-accounts signal - do contribute here.

    The ``WHERE`` matches ``ix_authlog_ip_event_time`` (source_ip, event_type, timestamp) so this is an index range
    scan.

    ``since_last_success`` is intentionally not exposed: the shared core supports it, but enabling it for an IP would
    reset the whole IP's counter on *any* one account's successful login (e.g. one legitimate user behind a NAT
    clearing the volume signal for everyone behind it) - a real semantic decision, not just wiring.

    :param source_ip: the client IP whose events are counted
    :param event_types: the list of :class:`AuthEventType` values to count; rows matching any of them are counted
        together
    :param window_seconds: width of the look-back window in seconds
    :param window_end: the instant the window ends; defaults to :func:`utc_now`. An aware value is normalized to naive
        UTC.
    :param extra_filters: extra SQLAlchemy predicates ANDed into the ``WHERE``, narrowing which
        rows count to the ones a policy's conditions describe (see
        :func:`~privacyidea.lib.conditional_access.conditions.condition_sql_filters`). ``None`` or
        empty counts every row of the subject.
    :param exclude_row_ids: leave these row ids out of the count (see :func:`_count_events`) - moot here since
        this counter never floors on a last success, but kept for the same signature every counter takes.
    :return: the number of matching events
    """
    return _count_events([AuthenticationLog.source_ip == source_ip, *(extra_filters or ())],
                         event_types, window_seconds, window_end, exclude_row_ids=exclude_row_ids)


def count_ip_attempts(source_ip: str, event_types: list[str], window_seconds: float,
                      window_end: datetime | None = None,
                      row_filter: "Callable[[AuthenticationLog], bool] | None" = None,
                      exclude_row_ids: "tuple[int, ...] | None" = None) -> int:
    """
    Count whole authentication *attempts* (not individual ``authentication_log`` rows) a single *source_ip* produced
    whose representative event matches *event_types*, within the sliding window ``[window_end - window_seconds,
    window_end]``. The
    :attr:`~privacyidea.lib.conditional_access.authentication_event_types.CountMode.PER_ATTEMPT` counterpart of
    :func:`count_ip_events`, so a multi-request challenge / multichallenge login counts once - the IP analogue of
    :func:`count_subject_attempts`.

    As with :func:`count_ip_events` there is **no** ``since_last_success`` reset (see that function for why it is not
    exposed for an IP). The ``WHERE`` (source_ip, timestamp) matches the ``ix_authlog_ip_time`` index.

    :param source_ip: the client IP whose attempts are counted
    :param event_types: the event types an attempt's representative must match
    :param window_seconds: width of the look-back window in seconds
    :param window_end: the instant the window ends; defaults to :func:`utc_now`. An aware value is normalized to naive
        UTC.
    :param row_filter: an optional ``(row) -> bool`` narrowing the count to the attempts a policy's conditions
        describe. It takes a row predicate rather than the ``extra_filters`` SQL predicates the event counters take:
        the conditions must be applied to the *reduced* representative, never to the rows the reduction reads (see
        :func:`_count_attempts`). ``None`` counts every attempt of the subject.
    :param exclude_row_ids: leave these row ids out of the rows fetched before the attempt reduction runs (see
        :func:`_count_attempts`) - used to compute the count as it stood before the current request's own
        contribution, without dropping an attempt that also has other, non-excluded rows.
    :return: the number of matching attempts
    """
    return _count_attempts([AuthenticationLog.source_ip == source_ip],
                           event_types, window_seconds, window_end, row_filter=row_filter,
                           exclude_row_ids=exclude_row_ids)


def _count_scoping(policy: ConditionalAccessPolicy) -> "tuple[list | None, Callable[[AuthenticationLog], bool] | None]":
    """
    The policy's conditions as the two things a counter can consume: SQL predicates for the row counters, and a row
    predicate for the attempt counters.

    Both express the same conditions and are gated by the same rule
    (:func:`~privacyidea.lib.conditional_access.conditions.policy_conditions_are_scopable`) - a policy that cannot
    have *all* of its conditions honoured counts unscoped either way, rather than half-scoped. They differ only in
    *where* they can be applied: a row counter narrows its ``WHERE``, while an attempt counter must reduce whole
    attempts first and apply the conditions to the reduced representative (see :func:`_count_attempts` for why
    filtering rows there would misclassify attempts rather than narrow the count).

    :param policy: the policy whose conditions are translated
    :return: ``(sql_filters, row_filter)``, both ``None`` when the policy's conditions cannot scope a count
    """
    if not policy_conditions_are_scopable(policy):
        return None, None
    return condition_sql_filters(policy), lambda row: conditions_match_row(policy, row)


def _effective_window_seconds(policy: ConditionalAccessPolicy, window_end: datetime) -> float:
    """
    The policy's ``time_window_seconds``, floored at :attr:`~privacyidea.models.conditional_access_policy.
    ConditionalAccessPolicy.enforced_since`: a policy that just left dry-run must not be judged against events that
    accumulated during the trial, so its very first enforced look-back window is narrowed to
    ``[enforced_since, window_end]`` instead of the full configured width. Returned as a float (not truncated to
    whole seconds): right after the transition the true window is sub-second wide, and rounding it down to 0 would
    exclude the very events the transition is meant to start counting. Once the configured window has elapsed since
    ``enforced_since`` this returns the configured width unchanged, so a long-past floor stops mattering on its own.
    ``enforced_since`` in the future (a naive clock skew) is clamped to an empty window rather than a negative one.

    Applied while ``dry_run`` is set too, which is what makes a trial faithful: a policy switched back to dry-run
    mid-enforcement is asked what it *would* do right now, and right now it would still be counting from its floor.
    Ignoring the floor there would report more trips than the enforcement it simulates - on the very policy the
    admin already suspects of being too strict.

    :param policy: the policy whose window is computed
    :param window_end: the instant the window ends (already normalized to naive UTC by the caller)
    :return: the window width in seconds to hand to the counters
    """
    window_seconds = policy.time_window_seconds
    if policy.enforced_since is not None:
        elapsed = (window_end - policy.enforced_since).total_seconds()
        if elapsed < 0:
            # An empty window counts nothing, so every stage of this policy stays below its threshold and the
            # policy enforces nothing until the clock passes its floor. The arithmetic is right and the outcome
            # is not what the administrator configured, and the only way it arises is a clock that went backwards
            # or a node whose clock disagrees with the one that wrote the floor - neither of which announces
            # itself anywhere else.
            log.warning(f"Policy {policy.name!r} is enforced from {policy.enforced_since}, which is in the future "
                        f"relative to this node's clock ({window_end}): it counts nothing and so enforces nothing "
                        f"until the clock passes that point. Check the clocks of the nodes writing this table.")
        window_seconds = max(0.0, min(window_seconds, elapsed))
    return window_seconds


def _policy_count(policy: ConditionalAccessPolicy, subject: LockSubject, window_end: datetime,
                  since_last_success: bool = False, exclude_row_ids: "tuple[int, ...] | None" = None) -> int:
    """
    Count a user-target policy's events (``PER_REQUEST``) or attempts (``PER_ATTEMPT``) over its window, per the
    policy's :attr:`~privacyidea.models.conditional_access_policy.ConditionalAccessPolicy.count_mode`, scoped to the
    rows the policy's conditions describe (:func:`_count_scoping`). (Source-IP policies dispatch separately via
    :func:`_policy_count_ip`.)

    :param policy: the policy whose ``time_window_seconds`` and ``counter_types_to_track`` are counted over
    :param subject: the principal to count for (see :class:`LockSubject`)
    :param window_end: the instant the window ends (reference time)
    :param since_last_success: True to floor the count at the subject's last completed login in the window (a successful
        login resets the counter); both callers - the pre-auth decision and the post-response evaluation - pass the
        policy's :attr:`~privacyidea.models.conditional_access_policy.ConditionalAccessPolicy.reset_on_success`.
        Applies to both user modes —
        ``PER_REQUEST`` floors at the last ``LOGIN_SUCCESS`` row, ``PER_ATTEMPT`` at the last successful attempt.
        (Source-IP ``DISTINCT_USERS`` deliberately never resets, which is why it is a separate mode and does not go
        through here.)
    :param exclude_row_ids: leave out these row ids - used to compute the count as it stood before the current
        request's own contribution, so a crossing can be detected even when this request added more than one
        matching row to it. ``PER_ATTEMPT`` excludes them from the rows fetched, before the attempt reduction
        runs (:func:`count_subject_attempts`); ``PER_REQUEST`` excludes them from the row sum only, never from
        the ``reset_on_success`` floor lookup (:func:`count_subject_events`, :func:`_count_events`) - excluding
        a row from that too would move the floor itself whenever the excluded row is the success it would
        otherwise stand on, making count_before no longer simply "the same count with fewer rows".
    :return: the event count (``PER_REQUEST``) or the attempt count (``PER_ATTEMPT``)
    """
    sql_filters, row_filter = _count_scoping(policy)
    window_seconds = _effective_window_seconds(policy, window_end)
    if policy.count_mode == CountMode.PER_ATTEMPT:
        return count_subject_attempts(subject, policy.counter_types_to_track, window_seconds,
                                      window_end=window_end, since_last_success=since_last_success,
                                      row_filter=row_filter, exclude_row_ids=exclude_row_ids)
    return count_subject_events(subject, policy.counter_types_to_track, window_seconds,
                                window_end=window_end, since_last_success=since_last_success,
                                extra_filters=sql_filters, exclude_row_ids=exclude_row_ids)


def _policy_count_ip(policy: ConditionalAccessPolicy, source_ip: str, window_end: datetime,
                     exclude_row_ids: "tuple[int, ...] | None" = None) -> int:
    """
    Count a source-IP-target policy's subject over its window, per the policy's
    :attr:`~privacyidea.models.conditional_access_policy.ConditionalAccessPolicy.count_mode`: distinct targeted accounts
    (``DISTINCT_USERS``, the default and spraying/enumeration signal), individual events (``PER_REQUEST``) or whole
    attempts (``PER_ATTEMPT``, the two volume modes = plain per-IP rate limiting), scoped to what the policy's
    conditions describe (:func:`_count_scoping`). None of the three resets on a successful login - a legit login by
    one account must not clear a signal aggregated across the whole IP - so there is no ``since_last_success``
    parameter, unlike the user path (:func:`_policy_count`).

    :param policy: the policy whose ``time_window_seconds`` and ``counter_types_to_track`` are counted over
    :param source_ip: the client IP to count for
    :param window_end: the instant the window ends (reference time)
    :param exclude_row_ids: leave out these row ids (see :func:`_policy_count` for how ``PER_REQUEST`` and
        ``PER_ATTEMPT`` apply this differently); ``DISTINCT_USERS`` then counts the accounts the remaining rows name
    :return: the distinct-account count (``DISTINCT_USERS``), event count (``PER_REQUEST``) or attempt count
        (``PER_ATTEMPT``)
    """
    sql_filters, row_filter = _count_scoping(policy)
    if policy.count_mode == CountMode.DISTINCT_USERS:
        # Without this request's own rows, the count is the accounts the other rows name: a request that retries an
        # account already counted leaves it unchanged, one for a new account lowers it by one.
        return count_distinct_users_for_ip(source_ip, policy.counter_types_to_track,
                                           _effective_window_seconds(policy, window_end), window_end=window_end,
                                           extra_filters=sql_filters, exclude_row_ids=exclude_row_ids)
    window_seconds = _effective_window_seconds(policy, window_end)
    if policy.count_mode == CountMode.PER_REQUEST:
        return count_ip_events(source_ip, policy.counter_types_to_track,
                               window_seconds, window_end=window_end,
                               extra_filters=sql_filters, exclude_row_ids=exclude_row_ids)
    return count_ip_attempts(source_ip, policy.counter_types_to_track,
                             window_seconds, window_end=window_end,
                             row_filter=row_filter, exclude_row_ids=exclude_row_ids)


def get_subject_lock(subject: "LockSubject | None", now: datetime | None = None, *,
                     clear_expired: bool = False) -> "RestrictionStatus | None":
    """
    Return information about *subject*'s **current** lock, or ``None`` if they
    are not currently locked. Intended for the authentication pre-check hot path.

    By default this is a **pure read**: a stale row whose ``lock_expires_at`` lies
    in the past simply reads as *not locked* and is left in place.

    With *clear_expired* the observed stale row is deleted on the spot. An expired
    timed lock carries no enforced state — it already reads as *not locked* and the
    authentication log is the historical record — so dropping it here, where the
    row is already loaded and known expired, cleans it up on the user's next login
    without a second lookup. The authentication pre-checks opt in; nothing that
    merely inspects a user's status does. Permanent and still-active locks are
    never deleted. The delete is defensive (see :func:`_delete_user_lock_state`).

    A row with ``lock_expires_at IS NULL`` is a permanent lock.

    :param subject: the principal to check; ``None`` (nobody this could be keyed
        on, e.g. an unknown login) is never locked
    :param now: the reference time; defaults to :func:`utc_now`
    :param clear_expired: delete the row if it is a stale (timed, expired) lock;
        off by default to keep this a pure read for non-auth callers
    :return: ``None`` if not locked, else a :class:`RestrictionStatus`
    """
    if subject is None:
        return None
    return _lock_status_of(get_ca_session().get(UserLockState, subject.state_key), now, clear_expired)


def _lock_status_of(state: "UserLockState | None", now: datetime | None,
                    clear_expired: bool) -> "RestrictionStatus | None":
    """
    What *state* means right now, or ``None`` for no row and for a stale one. The expiry, permanent-lock and
    *clear_expired* semantics :func:`get_subject_lock` documents live here, so every way of arriving at a row
    answers them identically.
    """
    if not state:
        return None
    if state.lock_expires_at is None:
        # Permanent lock; only an admin reset clears it.
        return RestrictionStatus(permanent=True, expires_at=None, seconds_remaining=None,
                                 target=ConditionalAccessTarget.USER, error_message=state.error_message)
    now = naive_utc(now) if now is not None else utc_now()
    if state.lock_expires_at <= now:
        if clear_expired:
            _delete_user_lock_state(state)
        return None
    remaining = int((state.lock_expires_at - now).total_seconds())
    return RestrictionStatus(permanent=False, expires_at=state.lock_expires_at,
                             seconds_remaining=remaining, target=ConditionalAccessTarget.USER,
                             error_message=state.error_message)


def get_user_lock_by_login(login: str | None, now: datetime | None = None, *,
                           clear_expired: bool = False) -> "RestrictionStatus | None":
    """
    The lock standing on a **user** whose login name is *login*, in whichever realm, or ``None`` if no such user is
    locked. Keyed on the name alone, deliberately: this answers a question asked before a request has an identity.

    ``/auth`` accepts a bare login name and only finds out which principal it named by seeing which credential
    matches - a local database admin's, or a same-named user's in the default realm (see
    :func:`~privacyidea.api.lib.conditional_access._evaluate_rejection`, the one caller). The pre-check runs before
    that, so it cannot ask "is this principal locked" without guessing which one; it asks "is any principal this
    name could mean locked" instead, and this is the half of that question a user's row answers. Only rows a *user*
    left are matched - a local admin's row is reached by its own key, which is exact.

    Several realms can hold a user of one name, and any of their locks bars a login under the bare name, so the
    first one standing is returned. A row is not narrowed to the default realm because the realm this request would
    have resolved to is not settled at this point (``get_realm_for_authentication`` may rewrite it), and refusing
    too widely here is a refusal, never an admission - as long as the principal being refused is one the operator
    meant to be lockable at all, which is the caller's to establish (see :func:`can_be_locked`).
    """
    if not login:
        return None
    states = get_ca_session().scalars(
        select(UserLockState).where(UserLockState.username == login,
                                    UserLockState.user_role == str(AuthLogUserRole.USER))).all()
    for state in states:
        status = _lock_status_of(state, now, clear_expired)
        if status is not None:
            return status
    return None


def can_be_locked(context: CAContext) -> bool:
    """
    Whether any policy that is able to lock a user applies to the request *context* describes.

    Asked wherever a lock row has to be weighed against a principal it was not written for - the one such place
    being :func:`~privacyidea.api.lib.conditional_access._evaluate_rejection`, which reads a same-named user's
    lock for a login name that is also a local database admin's. A principal every locking policy excludes has
    been declared unlockable by the operator, and a row written for somebody else must not lock them after all:
    an applicability condition is the only way to say "not this principal", so it has to hold on every path that
    can refuse one, not only on the path that writes the row.

    ``dry_run`` policies are left out. They enforce nothing, so a principal they cover is not thereby a principal
    the operator meant to be lockable.

    :param context: what is known about the request under evaluation
    :return: True if some enabled, enforcing policy with a user-locking action applies to this request
    """
    policies = get_ca_session().scalars(
        select(ConditionalAccessPolicy)
        .options(selectinload(ConditionalAccessPolicy.conditions),
                 selectinload(ConditionalAccessPolicy.stages).selectinload(ConditionalAccessPolicyStage.actions))
        # ``== true()`` / ``== false()`` rather than ``.is_()``: Oracle has no boolean type (see
        # evaluate_access_decision)
        .where(ConditionalAccessPolicy.enabled == true(), ConditionalAccessPolicy.dry_run == false())).all()
    return any(_locks_a_user(policy) and policy_matches_context(policy, context) for policy in policies)


def _locks_a_user(policy: ConditionalAccessPolicy) -> bool:
    """Whether any stage of *policy* carries an action that writes a user lock."""
    return any(_restricted_target(action.action_type) is ConditionalAccessTarget.USER
               for stage in policy.stages for action in stage.actions)


def get_user_lock(user: "User", now: datetime | None = None, *,
                  clear_expired: bool = False) -> "RestrictionStatus | None":
    """
    :func:`get_subject_lock` for a caller holding a :class:`~privacyidea.lib.user.User` - the management layer and
    everything that looks a user up by hand. An unresolved user is never locked, which is what
    :meth:`LockSubject.for_user` answers ``None`` for; a local admin is not reachable this way at all, having no
    user object to be passed in (see :func:`lock_subject`).
    """
    return get_subject_lock(LockSubject.for_user(user), now=now, clear_expired=clear_expired)


def is_user_locked(user: "User", now: datetime | None = None, *, clear_expired: bool = False) -> bool:
    """
    Return whether *user* is currently locked. Thin boolean wrapper over
    :func:`get_user_lock` for the authentication pre-check hot path; see
    :func:`get_subject_lock` for the expiry, permanent-lock, and *clear_expired* semantics.

    :param user: the user to check; an unresolved user is never locked
    :param now: the reference time; defaults to :func:`utc_now`
    :param clear_expired: delete the row if it is a stale (timed, expired) lock
    :return: ``True`` if the user is currently locked
    """
    return get_user_lock(user, now=now, clear_expired=clear_expired) is not None


# Built-in never-block networks: with OVERRIDECLIENT unset, every client appears as the same-host reverse proxy, so
# blocking loopback would turn one BLOCK_IP action into a self-inflicted outage. PI_CONDITIONAL_ACCESS_NEVER_BLOCK
# extends this list with admin-configured proxy, load-balancer, NAT, or management CIDRs.
_DEFAULT_NEVER_BLOCK_NETWORKS = ("127.0.0.0/8", "::1/128")

#: App-config key holding the never-block allowlist, set in pi.cfg or through the
#: ``PRIVACYIDEA_``-prefixed environment variable of the same name. This lives in the
#: server configuration and not in the system config on purpose: it is the safety
#: net that keeps an admin from locking themselves out, so it must not be reachable
#: through the very API an attacker (or a mistaken BLOCK_IP policy) could be attacking.
NEVER_BLOCK_CONFIG_KEY = "PI_CONDITIONAL_ACCESS_NEVER_BLOCK"


def _never_block_networks() -> "list[ipaddress._BaseNetwork]":
    """
    The never-block networks: the built-in loopback defaults plus the CIDRs (or
    bare IPs) configured as ``PI_CONDITIONAL_ACCESS_NEVER_BLOCK`` in the server
    configuration (``pi.cfg`` or the environment).
    The setting is either a list of entries or a single comma/whitespace-separated
    string. A malformed setting is logged and ignored rather than breaking the
    engine: this runs on every authentication, so a typo in the configuration must
    degrade to the loopback defaults, not answer 500 to every request.
    """
    # Lazy import: framework pulls in the app context machinery; importing it at
    # module load would risk an import-order cycle.
    from privacyidea.lib.framework import get_app_config_value
    networks = [ipaddress.ip_network(cidr) for cidr in _DEFAULT_NEVER_BLOCK_NETWORKS]
    configured = get_app_config_value(NEVER_BLOCK_CONFIG_KEY) or []
    if isinstance(configured, str):
        configured = re.split(r"[,\s]+", configured.strip())
    elif not isinstance(configured, (list, tuple, set, frozenset)):
        # Anything else is a pi.cfg mistake. Only these types are accepted rather than
        # "any iterable": an ip_network object, for one, iterates over its 16.7M hosts.
        log.warning(f"Ignoring {NEVER_BLOCK_CONFIG_KEY}: expected a list or a string, "
                    f"got {type(configured).__name__}.")
        configured = []
    for entry in configured:
        entry = str(entry).strip()
        if not entry:
            continue
        try:
            networks.append(ipaddress.ip_network(entry, strict=False))
        except ValueError:
            log.warning(f"Ignoring invalid network {entry!r} in {NEVER_BLOCK_CONFIG_KEY}.")
    return networks


def canonical_block_identifier(identifier: str) -> str | None:
    """
    The spelling under which *identifier* is stored in
    :class:`~privacyidea.models.conditional_access_policy.BlockList`, or ``None`` if it is not an IP address
    at all.

    The table is keyed by the identifier itself and the authentication pre-check looks a block up by primary
    key, so a row filed under a second spelling of one address is a block that never matches. One IPv6
    address has many spellings, and the two writers do not agree on one by themselves: the engine writes
    whatever ``g.client_ip`` carries - ``request.remote_addr`` verbatim wherever no proxy override is
    configured - while an administrator types the address by hand. Every path that names a row by its
    identifier goes through here, so only one spelling is ever stored or looked up.

    :func:`~privacyidea.lib.utils.get_client_ip_info` is the reference: both use
    :func:`~privacyidea.lib.utils.canonical_client_ip`, so the blocklist and the authentication log name one
    client the same way. An IPv4-mapped address (``::ffff:192.0.2.1``) is stored as the IPv4 address it stands
    for (``192.0.2.1``), as that is the client IP of such a client.

    ``None`` rather than the value unchanged, so a caller taking an address from an administrator can refuse
    it (:func:`~privacyidea.lib.conditional_access.state.block_ip`) while one reading the table can fall back
    to the raw value and stay able to find - and delete - a row some other path filed under it.
    """
    try:
        return canonical_client_ip(IPAddress(identifier))
    except (AddrFormatError, ValueError):
        return None


def is_ip_never_block(source_ip: str | None) -> bool:
    """
    Return whether *source_ip* must never be blocked by the conditional-access
    engine: it is loopback (built-in) or matches the ``PI_CONDITIONAL_ACCESS_NEVER_BLOCK``
    allowlist from the server configuration. A falsy or unparsable IP is treated as never-block as
    well — fail safe: never block an address the engine cannot positively identify.

    An IPv4-mapped address is checked in **both** forms, because a network of one family never contains an
    address of the other: a dual-stack listener puts an IPv4 client in ``REMOTE_ADDR`` as
    ``::ffff:192.0.2.1``, and comparing only that form matches neither the built-in ``127.0.0.0/8`` nor an
    allowlisted IPv4 proxy or NAT range — the whole allowlist would be off for those deployments, which is
    the one direction this guard must never fail in.

    Only the mapped form is unwrapped, not the 6to4 or Teredo encodings ``ipaddress`` also recognizes: a
    mapped address is how the operating system renders a real IPv4 peer, while a tunnel address is chosen by
    the client, and unwrapping one would let a client encode an allowlisted address to make itself
    unblockable.
    """
    if not source_ip:
        return True
    try:
        ip = ipaddress.ip_address(source_ip)
    except ValueError:
        log.warning(f"Could not parse source IP {source_ip!r}; treating it as never-block.")
        return True
    networks = _never_block_networks()
    # ipv4_mapped exists on an IPv6Address only, and is None unless the address really carries an IPv4 one.
    forms = [form for form in (ip, getattr(ip, "ipv4_mapped", None)) if form is not None]
    return any(form in network for form in forms for network in networks)


def get_ip_block(source_ip: str | None, now: datetime | None = None, *,
                 clear_expired: bool = False) -> "RestrictionStatus | None":
    """
    Return information about *source_ip*'s **current** block by the ``BLOCK_IP``
    action, or ``None`` if the IP is not currently blocked. This is the IP
    counterpart of :func:`get_user_lock` and is meant for the authentication
    pre-check hot path.

    By default this is a **pure read**: a row that is not enforced — its
    ``block_expires_at`` lies in the past, or the IP is on the never-block
    allowlist — simply reads as *not blocked* and is left in place.

    With *clear_expired* the observed stale row is deleted on the spot, an expired
    timed block carries no enforced state (the authentication log is the record),
    so dropping it here — where the row is already loaded and known expired — cleans
    it up the next time that IP is seen, without a second lookup. The authentication
    pre-checks opt in. Permanent and still-active blocks are never deleted. The delete
    is defensive (see :func:`_delete_ip_block`). A row with ``block_expires_at IS NULL`` is a
    permanent block.

    The remaining time is surfaced so the WebUI login (``/auth``) can tell the
    user how long the block lasts, just like the user lock (maskable via the
    ``hide_specific_error_message`` policy); the machine-facing ``/validate``
    endpoints keep the generic failure response.

    :param source_ip: the client IP to check; a falsy value is never blocked
    :param now: the reference time; defaults to :func:`utc_now`
    :param clear_expired: delete the row if it no longer restricts anything - a stale
        (timed, expired) block, or any block on a never-block IP; off by default to keep
        this a pure read for non-auth callers
    :return: ``None`` if not blocked, else a :class:`RestrictionStatus`
    """
    if not source_ip:
        return None
    # Canonicalized before the primary-key lookup, so the spelling g.client_ip happens to carry cannot miss
    # a live row (see canonical_block_identifier); an identifier that is no address falls back to itself.
    state = get_ca_session().get(BlockList, canonical_block_identifier(source_ip) or source_ip)
    if not state:
        return None
    # A block row exists, but the never-block allowlist is honored here too, so adding an IP to it immediately stops
    # enforcing any stale or mistaken block on that IP. With clear_expired the row itself is dropped here — the
    # allowlist can never be outvoted, so the record is dead weight and the auth pre-check is the one caller that
    # reliably sees the IP again.
    if is_ip_never_block(source_ip):
        if clear_expired:
            log.info(f"Removing the block for IP {source_ip!r}: it is on the never-block allowlist.")
            _delete_ip_block(state)
        return None
    if state.block_expires_at is None:
        # Permanent block; only an admin reset clears it.
        return RestrictionStatus(permanent=True, expires_at=None, seconds_remaining=None,
                                 target=ConditionalAccessTarget.SOURCE_IP, error_message=state.error_message)
    now = naive_utc(now) if now is not None else utc_now()
    if state.block_expires_at <= now:
        if clear_expired:
            _delete_ip_block(state)
        return None
    remaining = int((state.block_expires_at - now).total_seconds())
    return RestrictionStatus(permanent=False, expires_at=state.block_expires_at,
                             seconds_remaining=remaining, target=ConditionalAccessTarget.SOURCE_IP,
                             error_message=state.error_message)


def is_ip_blocked(source_ip: str | None, now: datetime | None = None, *, clear_expired: bool = False) -> bool:
    """
    Return whether *source_ip* is currently blocked by the ``BLOCK_IP`` action.
    Thin boolean wrapper over :func:`get_ip_block` for the authentication
    pre-check hot path; see that function for the expiry, permanent-block, and
    *clear_expired* semantics.

    :param source_ip: the client IP to check; a falsy value is never blocked
    :param now: the reference time; defaults to :func:`utc_now`
    :param clear_expired: delete the row if it is a stale (timed, expired) block or a
        block on a never-block IP
    :return: ``True`` if the IP is currently blocked
    """
    return get_ip_block(source_ip, now=now, clear_expired=clear_expired) is not None


def evaluate_access_decision(context: CAContext, now: datetime | None = None) -> "AccessDecisionResult":
    """
    Pre-auth conditional-access decision for the current request: should it be
    denied, or left to the normal flow?

    This runs **before** the credential check, and after the persistent
    :func:`is_user_locked` / :func:`is_ip_blocked` pre-checks. It handles only the
    :attr:`ConditionalAccessAction.DENY` action; the lock/email/block actions are
    post-response side effects handled by :func:`evaluate_conditional_access_policies`.

    Because there is no event for the current request yet, the decision is keyed
    on the user's **prior** event history: for each enabled policy the events of
    its ``counter_types_to_track`` are counted (combined across all tracked
    types) over its window, and the matching stage with the highest threshold
    supplies the decision. A ``DENY`` action therefore rejects this single request
    without persisting any state — a stateless, self-healing reject that lifts on
    its own as the failures age out of the window (contrast the durable
    :attr:`ConditionalAccessAction.LOCK_USER`). With the policy's
    ``reset_on_success`` the count is floored at the user's last completed
    login, so a ``DENY`` also lifts on a successful authentication and not only
    with the passage of time. Because ``DENY`` defaults to re-triggering, a stage
    with ``failure_threshold`` 0 matches every count below the next stage's
    threshold, which is the lockdown idiom - scope it with conditions.

    Policies are evaluated by ascending ``priority`` (a lower number means higher
    precedence, matching privacyIDEA's policy engine) and the first one that denies
    wins, which is what decides *which* policy is named as having refused the
    request. ``dry_run`` policies are logged but never enforced.

    If no policy denies, the ``RESTRICT_TOKEN_TYPES`` actions of every policy whose stage is in range are collected
    into :attr:`AccessDecisionResult.token_filters`. Priority does not matter for them: a token must pass every
    restriction, so another matching policy can only narrow the tokens a request may use.

    A subject is exempted by an applicability condition on this policy
    (``USER_REALM NOT_IN [...]``, ``USER_ROLE NOT_IN [...]``): a policy whose
    conditions do not match is never evaluated for that request.

    Both targets can deny here: a ``user`` policy is keyed on the principal the
    request authenticates (:func:`lock_subject` - a resolved user, or a local
    database admin by login name; an unknown login is neither and is never decided
    by a user policy), while a ``source_ip`` policy is keyed on the context's
    source IP and therefore applies even when nobody is identified at all (the
    spraying/enumeration case). A never-block source IP is exempt from an IP
    ``DENY``, mirroring the ``BLOCK_IP`` allowlist.

    :param context: what is known about the request under evaluation (see
        :class:`~privacyidea.lib.conditional_access.context.CAContext`); a
        ``user`` policy needs a principal it can key on (:func:`lock_subject`),
        a ``source_ip`` policy its source IP
    :param now: the reference time; defaults to :func:`utc_now`
    :return: the :class:`AccessDecisionResult` for this request: the decision, plus the outcomes to record on
        whichever authentication-log row this request ends up writing
    """
    now = naive_utc(now) if now is not None else utc_now()
    policies = get_ca_session().scalars(
        select(ConditionalAccessPolicy)
        .options(selectinload(ConditionalAccessPolicy.conditions))
        # ``== true()`` rather than ``.is_(True)``: Oracle has no boolean type and "IS 1" is not valid SQL there
        .where(ConditionalAccessPolicy.enabled == true())
        .order_by(ConditionalAccessPolicy.priority.asc())
    ).all()
    outcomes: list[ConditionalAccessOutcome] = []
    token_filters: list[TokenTypeFilter] = []
    for policy in policies:
        contribution = _policy_access_decision(policy, context, now)
        outcomes.extend(contribution.outcomes)
        token_filters.extend(contribution.token_filters)
        if contribution.decision != AccessDecision.CONTINUE:
            # The first policy that decides wins, so no lower-priority policy is even consulted - and the outcomes
            # collected so far are exactly those of the policies that had something to say.
            return AccessDecisionResult(contribution.decision, outcomes, contribution.error_message)
    return AccessDecisionResult(outcomes=outcomes, token_filters=tuple(token_filters))


def evaluate_token_restrictions(context: CAContext | Callable[[], CAContext],
                                now: datetime | None = None) -> tuple[TokenTypeFilter, ...]:
    """
    The token-type restrictions in force for *context*, without the ``DENY`` decision and without outcomes.

    For a protocol endpoint that identifies the token before its owner (``/ttype/yubikey``, ``/ttype/tiqr``) and for
    a principal that was resolved after the gate ran. Only policies with a ``RESTRICT_TOKEN_TYPES`` action are
    evaluated, so *context* may be a factory: it is called only when such a policy is enabled.
    """
    now = naive_utc(now) if now is not None else utc_now()
    policies = [policy for policy in get_ca_session().scalars(
        select(ConditionalAccessPolicy)
        .options(selectinload(ConditionalAccessPolicy.conditions))
        .where(ConditionalAccessPolicy.enabled == true(), ConditionalAccessPolicy.dry_run == false())
    ).all() if _restricts_token_types(policy)]
    if not policies:
        return ()
    resolved = context() if callable(context) else context
    return tuple(token_filter for policy in policies
                 for token_filter in _policy_access_decision(policy, resolved, now).token_filters)


def _restricts_token_types(policy: ConditionalAccessPolicy) -> bool:
    return any(action.action_type == ConditionalAccessAction.RESTRICT_TOKEN_TYPES
               for stage in policy.stages for action in stage.actions)


def token_type_filter(action_value: Any) -> TokenTypeFilter | None:
    """
    The :class:`TokenTypeFilter` a ``RESTRICT_TOKEN_TYPES`` action stores, or ``None`` for a value that is not one.
    The CRUD layer validates the value on write, so ``None`` means a row changed outside of it.
    """
    if not isinstance(action_value, dict) or action_value.get("mode") not in TOKEN_RESTRICTION_MODES:
        return None
    token_types = action_value.get("token_types")
    if not isinstance(token_types, list) or not token_types or not all(isinstance(t, str) for t in token_types):
        return None
    return TokenTypeFilter(frozenset(token_types), exclude=action_value["mode"] == "exclude")


def _policy_access_decision(policy: ConditionalAccessPolicy, context: CAContext,
                            now: datetime) -> "AccessDecisionResult":
    """
    What a single policy contributes to the pre-auth decision: whether it denies the request, and the outcome to
    record for it.

    The decision is :attr:`AccessDecision.CONTINUE` when this policy does not deny the request: wrong or absent
    subject, no ``DENY`` action's threshold condition is met, or the policy is in dry run - a dry-run policy is never
    enforced, but it still yields its outcome, which is how an admin measures what enforcing it would do.

    A stage that does not deny contributes its ``RESTRICT_TOKEN_TYPES`` actions instead (see
    :func:`_stage_token_restrictions`). They fire like a ``DENY``: re-triggering by default, over the range their
    stage owns, so a stage at threshold 0 restricts every request the policy covers.

    Each ``DENY`` action decides for itself via :func:`_action_fires`: it
    defaults to re-triggering, so the refusal stands while the count stays within
    the range its stage owns, which is what makes it a self-healing reject. An
    admin can switch it to fire-once, in which case it only refuses the request at
    the exact threshold count. The stage with the highest threshold whose ``DENY``
    action is met supplies the decision.

    A re-triggering ``DENY`` is bounded like any other action: it stops once a
    more severe stage's threshold is reached. That escalation is rarely something
    live traffic reaches on its own, though: once the ``DENY`` is enforced, every
    further request is refused here, pre-auth, and logged as ``ACCESS_DENIED`` -
    one of the :data:`~privacyidea.lib.conditional_access.authentication_event_types.CA_ENFORCEMENT_EVENT_TYPES`
    no policy can count. So the very count that would carry this stage's ``DENY``
    past the next threshold stops advancing while the refusal holds, and only
    resumes moving (in either direction) once something outside this policy's own
    refusal changes it - the window sliding the triggering events out, or a
    successful login where ``reset_on_success`` applies.
    """
    # Applicability is checked first: a policy whose conditions exclude this request contributes no decision and
    # costs no counting query.
    if not policy_matches_context(policy, context):
        return AccessDecisionResult()
    # Counts here are scoped to the policy's conditions via _count_scoping, exactly like the post-response path.
    # Both paths must count the same subject over the same window, or a policy could deny based on one history and
    # act on another.
    # A standing policy owns every count with its threshold-0 stages, so it is decided without a counting query.
    standing = is_standing_policy(policy)
    if policy.target == ConditionalAccessTarget.SOURCE_IP:
        # IP-scoped: decides on the source IP regardless of user resolution; a never-block IP is never denied here
        # either, mirroring the BLOCK_IP allowlist.
        if not context.source_ip or is_ip_never_block(context.source_ip):
            return AccessDecisionResult()
        count = 0 if standing else _policy_count_ip(policy, context.source_ip, now)
        subject_label = f"source IP {context.source_ip}"
    else:
        # User-scoped: keyed on the principal this request authenticates - a resolved user or a local database
        # admin - so a request that identifies neither (an unknown login) is never decided by a user policy. The
        # count honours the policy's reset_on_success, exactly as the post-response path does.
        subject = lock_subject(context)
        if subject is None:
            return AccessDecisionResult()
        count = 0 if standing else _policy_count(policy, subject, now, since_last_success=policy.reset_on_success)
        subject_label = str(subject)

    deciding_stage = _stage_in_range(policy, count)
    if deciding_stage is None:
        return AccessDecisionResult()
    if not _stage_denies(deciding_stage, count):
        return _stage_token_restrictions(policy, deciding_stage, count, subject_label)
    decision = AccessDecision.DENY
    types = _types_label(policy.counter_types_to_track)
    outcomes = [outcome_for_stage(policy, deciding_stage, ConditionalAccessAction.DENY, count, dry_run=policy.dry_run)]
    # A denial is the only decision left and it is what turns the request away, so the wording it carries is
    # always this stage's.
    error_message = deciding_stage.error_message
    if policy.dry_run:
        # A dry-run policy never decides the request, but the pre-auth decision runs before the log row exists, so
        # the caller buffers this outcome and records it once that row is written (see ConditionalAccessContext.stage).
        log.info(f"[dry-run] policy {policy.name!r} would return {decision} for {subject_label}: "
                 f"{count} event(s) of {types} in {policy.time_window_seconds}s.")
        return AccessDecisionResult(outcomes=outcomes)
    log.info(f"Policy {policy.name!r} returns access decision {decision} for {subject_label}: "
             f"{count} event(s) of {types} in {policy.time_window_seconds}s.")
    return AccessDecisionResult(decision, outcomes, error_message)


def _stage_token_restrictions(policy: ConditionalAccessPolicy, stage: ConditionalAccessPolicyStage, count: int,
                              subject_label: str) -> "AccessDecisionResult":
    """
    The ``RESTRICT_TOKEN_TYPES`` actions of *stage* that fire at *count*: one outcome each, and in enforcement the
    filters they impose. A dry-run policy yields the outcomes only. An action whose stored value is not a valid
    restriction is skipped.
    """
    outcomes: list[ConditionalAccessOutcome] = []
    token_filters: list[TokenTypeFilter] = []
    for action in stage.actions:
        if action.action_type != ConditionalAccessAction.RESTRICT_TOKEN_TYPES:
            continue
        if not _action_fires(action, stage.failure_threshold, count, count - 1):
            continue
        token_filter = token_type_filter(action.action_value)
        if token_filter is None:
            log.warning(f"RESTRICT_TOKEN_TYPES action {action.id} on stage {stage.id} has no valid value "
                        f"({action.action_value!r}); skipping.")
            continue
        outcomes.append(outcome_for_stage(policy, stage, ConditionalAccessAction.RESTRICT_TOKEN_TYPES, count,
                                          dry_run=policy.dry_run))
        token_filters.append(token_filter)
    if not outcomes:
        return AccessDecisionResult()
    restriction = ", ".join(f"{'exclude' if f.exclude else 'allow'} {sorted(f.token_types)}" for f in token_filters)
    if policy.dry_run:
        log.info(f"[dry-run] policy {policy.name!r} would restrict the token types of {subject_label} "
                 f"({restriction}) at {count} event(s).")
        return AccessDecisionResult(outcomes=outcomes)
    log.info(f"Policy {policy.name!r} restricts the token types of {subject_label} ({restriction}) "
             f"at {count} event(s).")
    return AccessDecisionResult(outcomes=outcomes, token_filters=tuple(token_filters))


def _stage_denies(stage: ConditionalAccessPolicyStage, count: int) -> bool:
    """
    Whether *stage* refuses the request at *count*: it carries a ``DENY`` action whose per-action condition is met
    (see :func:`_action_fires`), given that *stage* is the one :func:`_stage_in_range` returned for it. An
    unparsable action type is skipped rather than treated as a refusal.

    Pre-auth, *count* is read before this request has logged anything of its own (see
    :func:`_policy_access_decision`), so there is no "this request's own contribution" to exclude the way
    :func:`_evaluate_policy` does post-auth - ``count - 1`` is passed as the *count_before* :func:`_action_fires`
    takes, reproducing the plain ``count == threshold`` a fire-once ``DENY`` has always used here.
    """
    for action in stage.actions:
        try:
            action_type = ConditionalAccessAction(action.action_type)
        except ValueError:
            continue
        if action_type != ConditionalAccessAction.DENY:
            continue
        if _action_fires(action, stage.failure_threshold, count, count - 1):
            return True
    return False


def _restricted_target(action_type: str) -> "ConditionalAccessTarget | None":
    """
    The target *action_type* restricts, or ``None`` for one that restricts nothing.

    :data:`RESTRICTED_TARGET_BY_ACTION` looked up by the stored string, since an outcome carries its action as text
    (:func:`~privacyidea.lib.conditional_access.outcome_log.outcome_for_stage`). An action type this module does
    not know restricts nothing as far as this is concerned.
    """
    try:
        return RESTRICTED_TARGET_BY_ACTION.get(ConditionalAccessAction(action_type))
    except ValueError:
        return None


def _restrictions_standing(context: CAContext, targets: set[ConditionalAccessTarget],
                           now: datetime | None = None) -> set[ConditionalAccessTarget]:
    """
    Which of the targets an evaluation restricted actually carry a restriction now.

    Read back under the key the pre-check will look under, which is the point of asking the context rather than
    reaching for its user: a local admin's lock is on neither. That makes this the authority on what the
    evaluation restricted, because a write reporting success is not the same fact as a row a later request will be
    refused by - only this read establishes the second, and only it can catch a restriction written under a key
    nothing will ever look up.

    A target whose write failed outright is not passed here at all - it restricted nothing, so there is no row to
    read (see :func:`_execute_stage_actions`).

    :param targets: the targets this evaluation restricted, so an untouched row is never read
    :param now: the instant to judge expiry against, which must be the one the writes used: a restriction lasting
        seconds is otherwise read back as already expired whenever a slow action - an email delivery, say - runs
        between the write and here, and would then count as never having been in force
    """
    statuses: dict[ConditionalAccessTarget, RestrictionStatus | None] = {}
    if ConditionalAccessTarget.USER in targets:
        statuses[ConditionalAccessTarget.USER] = get_subject_lock(lock_subject(context), now)
    if ConditionalAccessTarget.SOURCE_IP in targets and context.source_ip:
        statuses[ConditionalAccessTarget.SOURCE_IP] = get_ip_block(context.source_ip, now)
    return {target for target, status in statuses.items() if status is not None}


def evaluate_conditional_access_policies(context: CAContext, event_type: AuthEventType | None,
                                         now: datetime | None = None) -> list[ConditionalAccessOutcome]:
    """
    Evaluate every enabled conditional-access policy that tracks *event_type* and execute
    the actions of the triggered stage, if any. This runs post-response, *after*
    the request's ``authentication_log`` row has been written (so the count
    includes it).

    Each action decides for itself whether it fires. By default an action fires
    once, on the evaluation that carries the failure count to at or above its
    stage's threshold: an action at threshold 8 usually runs on the 8th failure
    and not again on the 9th, and also runs if a single step (concurrent
    requests, or several tracked rows staged by one request) skipped 8 outright -
    see :func:`_action_fires` for the narrower race this still does not close
    (several such requests all committing before any of them is evaluated). An action with
    ``retrigger_above_threshold`` fires on every request while the count stays
    within the range its stage owns - at or above threshold 8, but below the next
    stage's threshold - so a single stage can email once at 8 while keeping the
    user locked for every further failure until the policy escalates past it (see
    :func:`_action_fires` and :func:`_stage_in_range`). The count climbs by one per
    tracked failure and, for a policy with ``reset_on_success``, resets after a
    successful login (see :func:`count_subject_events`), so a fresh burst
    re-triggers the fire-once actions too.

    Nothing is reported to the client from here. The persistent side effects (lock state) are consulted by the
    *next* inbound request via the pre-check, which reads the error message back off the row they wrote, and that
    is the only moment a conditional-access message is ever said. The request being evaluated has already been
    answered. Any error is the caller's to swallow; this function itself only guards individual DB writes (see
    :func:`_upsert_user_lock_state`).

    What the actions restricted is then verified against what the *next* request would meet, by reading the
    restrictions back (:func:`_restrictions_standing`): the outcomes of a target carrying none are discarded with
    a warning, so a restriction that did not end up in force does not enter this request's history. Since the
    request being evaluated is answered either way, that history is the only trace such a stage leaves - it must
    therefore not report a lock nothing is subject to. Only what a write claimed can be wrong that way; a dry-run
    outcome, which claims nothing, is always kept.

    Every action that actually ran (or, in dry run, would have run) is returned as a
    :class:`~privacyidea.models.conditional_access_outcome.ConditionalAccessOutcome` for the caller to record as this
    request's history.
    The engine deliberately does not write them: it never sees the id of the authentication-log row they belong to.

    :param context: what is known about the request under evaluation (see
        :class:`~privacyidea.lib.conditional_access.context.CAContext`);
        ``user``-target policies need its user resolved, ``source_ip``-target
        policies act on its source IP regardless, and the ``BLOCK_IP`` action
        blocks that IP
    :param event_type: the classified outcome of the request
        (:class:`AuthEventType`)
    :param now: the reference time; defaults to :func:`utc_now`
    :return: the outcomes to record, one per action that ran (empty if nothing was triggered)
    """
    if not event_type:
        return []
    now = naive_utc(now) if now is not None else utc_now()
    event_type = str(event_type)
    # Selects only enabled policies tracking the current event type via an indexed equality filter on the normalized
    # conditional_access_policy_counter_types table; (policy_id, counter_type) is unique, so a policy matches at most
    # once. _evaluate_policy then computes the combined count over all of a matched policy's tracked types.
    policies = get_ca_session().scalars(
        select(ConditionalAccessPolicy)
        .options(selectinload(ConditionalAccessPolicy.conditions))
        .join(ConditionalAccessPolicy.counter_types)
        # ``== true()`` rather than ``.is_(True)``: Oracle has no boolean type and "IS 1" is not valid SQL there
        .where(ConditionalAccessPolicy.enabled == true(),
               ConditionalAccessPolicyCounterType.counter_type == event_type)
        .order_by(ConditionalAccessPolicy.priority.asc())
    ).all()
    outcomes: list[ConditionalAccessOutcome] = []
    enforced: set[ConditionalAccessTarget] = set()
    for policy in policies:
        # Each policy is evaluated inside its own guard, so a broken policy cannot disable every policy ordered
        # behind it. The only unguarded step is the policy query above, which runs before any action, so a retry
        # always starts clean.
        try:
            evaluation = _evaluate_policy(policy, context, event_type, now)
        except Exception as ex:
            log.warning(f"Conditional-access policy {policy.name!r} failed to evaluate: {ex!r}; skipping it.")
            continue
        outcomes.extend(evaluation.outcomes)
        enforced |= evaluation.enforced_targets
    # What this evaluation restricted is decided by reading the rows back, because a write reporting success and a
    # row the next request will be refused by are two different facts. A target nothing was read back from
    # restricted nothing after all - a restriction written under a key the pre-check does not look under, or a row
    # something removed between the write and here - so the outcomes claiming it are dropped: the history must not
    # hold a lock that is not in force, and since this request is answered normally either way, that history is the
    # only place such a stage shows up at all. Dry-run outcomes stay whatever happens, having never claimed to
    # write anything.
    unenforced = enforced - _restrictions_standing(context, enforced, now)
    if unenforced:
        log.warning(f"Conditional access restricted {', '.join(sorted(target.value for target in unenforced))} for "
                    f"{context.user!r} / source IP {context.source_ip!r}, but no restriction is in force there; "
                    f"not recording it.")
        outcomes = [outcome for outcome in outcomes
                    if outcome.dry_run or _restricted_target(outcome.action_type) not in unenforced]
    # The outcomes are deliberately not de-duplicated - each is a distinct thing that happened, and two policies
    # locking the same user are two facts worth keeping apart.
    return outcomes


def is_standing_policy(policy: ConditionalAccessPolicy) -> bool:
    """
    Whether every stage of *policy* has threshold 0. Such a stage holds only standing decisions (``DENY``,
    ``RESTRICT_TOKEN_TYPES``) and owns every count, so the policy decides without counting anything.
    """
    return bool(policy.stages) and all(stage.failure_threshold == 0 for stage in policy.stages)


def _stage_in_range(policy: ConditionalAccessPolicy, count: int) -> ConditionalAccessPolicyStage | None:
    """
    The stage that owns *count*: the highest ``failure_threshold`` at or below it, or ``None`` when *count* is
    below every stage's threshold.

    ``policy.stages`` is ordered by descending ``failure_threshold`` and the ``(policy_id, failure_threshold)``
    unique constraint makes that a total order - the stages partition every count into disjoint ranges - so the
    stage that owns *count* is simply the first one in that order whose threshold does not exceed it.
    """
    return next((stage for stage in policy.stages if stage.failure_threshold <= count), None)


def _action_fires(action: ConditionalAccessStageAction, threshold: int, count: int, count_before: int) -> bool:
    """
    Whether *action* fires given *count* and *count_before* (the same count as it stood immediately before the
    current evaluation's own contribution - see :func:`_count_events`/:func:`_count_attempts`'s own
    ``exclude_row_ids``), given that its stage is the one
    :func:`_stage_in_range` returned for *count* - this does not itself check that *count* falls in the stage's
    range.

    Default (``retrigger_above_threshold`` unset): the action fires only when this evaluation is the one that
    carried the count from below the threshold to at or above it - ``count_before < threshold <= count`` - so it
    triggers once as the count climbs into the stage's range, however large a single step that climb was. A step
    of exactly one is the common case, and there ``count_before < threshold <= count`` is exactly
    ``count == threshold``; the wider test additionally catches a step that skips the threshold value itself, e.g.
    two concurrent requests each committing their own row before either counts, so both observe a count one past
    what either alone would have produced, or one request staging more than one tracked row at once (a
    multichallenge flow). Without it such a step would never satisfy the fire-once condition and the action would
    silently never trigger for that crossing at all. Residual case this does not cover: several such requests all
    committing before *any* of them is evaluated leaves every one of them with a count_before already at or past
    the threshold (each excludes only its own rows, and every other one's row is already visible), so none
    detects a crossing either. Resolving that fully would mean serializing count-then-act across concurrent
    requests for the same subject, which no part of this module does - counting stays a plain read against
    whatever is committed at the time, never a lock. With ``retrigger_above_threshold`` the action fires on every
    request for as long as the count stays in that range, so one stage can e.g. email once at its threshold while
    keeping the user locked for every further failure up to the next one.

    This is a live classification of the *current* count, not a state the policy remembers: once a more severe
    stage owns the count, :func:`_stage_in_range` stops returning this stage and its actions stop firing - but
    nothing here stops the count from moving back down again (the time window sliding old events out, or a
    ``reset_on_success`` floor), at which point this stage owns the count once more and a re-triggering action
    fires again. There is no one-way hand-over; escalation and de-escalation follow the count symmetrically.
    """
    return action.retrigger_above_threshold or (count_before < threshold <= count)


def _pending_actions(stage: ConditionalAccessPolicyStage, count: int,
                     count_before: int) -> list[ConditionalAccessStageAction]:
    """
    The actions of *stage* that fire at *count* (see :func:`_action_fires`), given that *stage* is the one
    :func:`_stage_in_range` returned for it.
    """
    return [action for action in stage.actions if _action_fires(action, stage.failure_threshold, count, count_before)]


def _evaluate_policy(policy: ConditionalAccessPolicy, context: CAContext, event_type: str,
                     now: datetime) -> "ConditionalAccessEvaluation":
    """
    Evaluate a single policy: count the user's events over the policy window,
    find the stage that owns the count (see :func:`_stage_in_range`), then execute
    that stage's *pending* actions (or, in dry-run, only log what they would have
    done).

    Each action decides for itself whether it fires (see :func:`_action_fires`):
    by default an action triggers only on the evaluation that carries the count
    from below its stage's ``failure_threshold`` to at or above it - usually the
    exact count equal to the threshold, but also a count that skipped past it in
    one step; an action with ``retrigger_above_threshold`` fires on every request
    for as long as the count stays in that stage's range. So one stage can, for
    example, email once at threshold 8 while keeping the user locked for every
    further failure up to the threshold that supersedes it.

    :return: what this policy produced - the outcomes describing what was done, empty if no stage triggered, and
        the targets it restricted. A dry run still produces outcomes, recording what enforcing the policy would
        have done.
    """
    # Applicability is checked first: a policy whose conditions exclude this request neither counts nor acts, and
    # costs no counting query.
    if not policy_matches_context(policy, context):
        return ConditionalAccessEvaluation()
    # A standing policy holds only pre-auth decisions, which this engine neither runs nor records.
    if is_standing_policy(policy):
        return ConditionalAccessEvaluation()
    # A policy's conditions scope what is counted, not just whether it applies (see _count_scoping); matches_missing
    # and the SQL filter treat a missing value the same way, so the gate and the count never disagree.
    # This matters for a source-IP policy, whose rows span many identities and roles and would otherwise count the
    # whole IP's history; for a user policy the filters add little, since the subject already pins one identity's
    # realm and role.
    # A policy whose conditions cannot all be expressed as predicates counts unscoped.
    window = policy.time_window_seconds
    subject = lock_subject(context)
    source_ip = context.source_ip
    if policy.target == ConditionalAccessTarget.SOURCE_IP:
        if not source_ip:
            # An IP-targeted policy cannot count or act without a source IP.
            log.debug(f"Skipping source-IP policy {policy.name!r}: the request carries no source IP.")
            return ConditionalAccessEvaluation()
        # Counts per the policy's mode: distinct targeted accounts (spraying) or plain per-IP volume; no mode resets
        # on success, since one account's login must not clear a signal aggregated across the whole IP (see
        # _policy_count_ip).
        count = _policy_count_ip(policy, source_ip, now)
        subject_label = f"source IP {source_ip}"
    else:
        if subject is None:
            # A user-target policy is keyed on the principal the request authenticates (see lock_subject), so a
            # request identifying none - an unknown login - is never locked. Source-IP policies above still run
            # for such requests.
            return ConditionalAccessEvaluation()
        # With the policy's reset_on_success (the default) the lock counts consecutive
        # failures since the user's last completed login: a successful authentication
        # clears the slate, so a legitimate user is not re-locked by stale pre-login
        # failures on their next single typo. Without it every tracked event in the raw
        # window counts, which is what an admin wants when the threshold is meant to
        # measure total failures rather than a run of them. The pre-auth DENY decision
        # counts the same way (see _policy_access_decision).
        # The count is the *combined* total over all of the policy's tracked types,
        # not just the current request's event_type, so a policy tracking several
        # failure types trips on their sum.
        count = _policy_count(policy, subject, now, since_last_success=policy.reset_on_success)
        subject_label = str(subject)

    # The stage that owns this count (see _stage_in_range) is the only one whose actions can fire - a stage below
    # it cannot reach its own threshold again (the count has moved past it), and a stage above it has not been
    # reached yet. One stage per policy per request, therefore, with no severity search needed; contrast the
    # pre-auth DENY decision in _policy_access_decision, which asks the same owner a narrower question.
    # By default, an action fires once, on the evaluation that carries the count to at or above the threshold (a
    # threshold-8 email sends on the 8th failure, not again at 9, and also fires if a step skipped 8 outright - see
    # count_before below); retrigger_above_threshold keeps it firing for as long as this stage owns the count.
    # Ownership is recomputed fresh from the current count on every request, not remembered, so a milder
    # stage's re-triggering action stops once a more severe stage takes over and fires again if the count
    # later drops back into its own range (the window sliding old events out, or a reset_on_success floor) -
    # there is no permanent hand-over.
    triggered_stage = _stage_in_range(policy, count)
    if triggered_stage is None:
        return ConditionalAccessEvaluation()
    # count_before is count as it stood immediately before *this request's own* rows joined it, used by
    # _action_fires to tell "this evaluation is the one that crossed the threshold" apart from "a more severe
    # stage already owned an equal-or-higher count on a previous evaluation" - see _count_events/_count_attempts and
    # _action_fires. context.own_row_ids names exactly this request's own rows (however many one request stages) -
    # deliberately not context's attempt_id, since that id can be shared with an *earlier* request of the same
    # multi-request attempt whose rows an earlier evaluation already counted (see CAContext.own_row_ids). Falls
    # back to count - 1, i.e. the plain count == threshold this replaces, when nothing was written (a caller
    # outside a request context), at the cost of not detecting a step that skipped the threshold value there.
    own_row_ids = context.own_row_ids
    if own_row_ids:
        if policy.target == ConditionalAccessTarget.SOURCE_IP:
            count_before = _policy_count_ip(policy, source_ip, now, exclude_row_ids=own_row_ids)
        else:
            count_before = _policy_count(policy, subject, now, since_last_success=policy.reset_on_success,
                                         exclude_row_ids=own_row_ids)
    else:
        count_before = count - 1
    # The pre-auth actions decided this request before it was authenticated and recorded their outcome there.
    pending_actions = [action for action in _pending_actions(triggered_stage, count, count_before)
                       if action.action_type not in PRE_AUTH_ACTIONS]
    if not pending_actions:
        return ConditionalAccessEvaluation()

    if policy.dry_run:
        log.info(f"[dry-run] policy {policy.name!r} would trigger stage {triggered_stage.id} "
                 f"(threshold {triggered_stage.failure_threshold}) for {subject_label}: "
                 f"{count} event(s) of {_types_label(policy.counter_types_to_track)} in {window}s.")
        # One outcome is recorded per action that would have run, carrying the expiry it would have written, so the
        # history shows what enforcing this policy would have done (a misconfigured LOCK_USER/BLOCK_IP duration
        # surfaces as a missing expiry).
        outcomes = [outcome_for_stage(policy, triggered_stage, action.action_type, count, dry_run=True,
                                      expires_at=_action_expiry(action, now))
                    for action in pending_actions]
        return ConditionalAccessEvaluation(outcomes=outcomes)

    log.info(f"Policy {policy.name!r} triggered stage {triggered_stage.id} "
             f"(threshold {triggered_stage.failure_threshold}) for {subject_label}: "
             f"{count} event(s) of {_types_label(policy.counter_types_to_track)} in {window}s.")
    tags = _base_action_tags(policy, triggered_stage, context, event_type, count, now)
    return _execute_stage_actions(policy, triggered_stage, pending_actions, context, subject, now, count, tags)


def _action_expiry(stage_action: ConditionalAccessStageAction, now: datetime) -> datetime | None:
    """
    When the restriction written by *stage_action* ends, or ``None`` when there is nothing to expire.

    ``None`` covers three different cases, which the action type tells apart: a ``PERMANENT_*`` action (never expires),
    an action that creates no restriction at all (``EMAIL_*``, ``DENY``), and a timed action whose configured
    duration is missing or invalid - which is a misconfiguration the enforced path skips and logs, and which a dry-run
    outcome surfaces as "would have locked, but for how long is not configured".
    """
    if stage_action.action_type not in (ConditionalAccessAction.LOCK_USER, ConditionalAccessAction.BLOCK_IP):
        return None
    duration = parse_lock_duration_seconds(stage_action.action_value)
    return now + timedelta(seconds=duration) if duration is not None else None


#: The largest duration (in seconds) a LOCK_USER / BLOCK_IP action may store. Chosen to sit just under where
#: `now + timedelta(seconds=duration)` (engine.py's LOCK_USER/BLOCK_IP execution) starts raising OverflowError -
#: computed exactly as 251_612_956_799 seconds (datetime.max - a 2026 "now"), so this is that value with a large
#: safety margin rather than a rounder, smaller number: a smaller cap would reject a duration that used to parse
#: and execute successfully before this bound existed, which is a behavior change this fix does not need to make
#: to close the actual bug. Without any cap, a policy carrying a duration past the true boundary saves
#: successfully and then never actually locks or blocks anyone - the blanket `except Exception` around action
#: execution swallows the OverflowError and only logs it - silently defeating the very restriction the policy was
#: configured for. Deliberately not equal to policy.py's MAX_COLUMN_INT: that bound exists for actual
#: database-column widths, and action_value (this field's own storage) is JSON, so no column width applies here.
MAX_LOCK_DURATION_SECONDS = 250_000_000_000


def parse_lock_duration_seconds(action_value: Any) -> int | None:
    """
    Parse the ``LOCK_USER`` / ``BLOCK_IP`` restriction duration (in seconds) from
    a stage action's JSON ``action_value``. Accepts a plain integer, a numeric
    string, or a dict carrying ``duration_seconds`` / ``duration``. Returns
    ``None`` for anything that is not a positive integer of at most
    :data:`MAX_LOCK_DURATION_SECONDS` seconds.

    This is also the write path's validator
    (:func:`~privacyidea.lib.conditional_access.policy._validate_duration_action_value`),
    so what can be stored and what the engine can act on are the same set by
    construction rather than by two descriptions agreeing.
    """
    if isinstance(action_value, dict):
        action_value = action_value.get("duration_seconds", action_value.get("duration"))
    if isinstance(action_value, bool):
        # bool is an int subclass; a boolean is never a valid duration - whether given directly or unwrapped
        # from a dict (e.g. {"duration_seconds": true}), since int(True) == 1 would otherwise silently pass as
        # a one-second duration.
        return None
    try:
        seconds = int(action_value)
    except (TypeError, ValueError, OverflowError):
        # OverflowError specifically covers a non-finite float (float('inf')/float('-inf')) - int() raises that
        # rather than ValueError, and a bare Infinity token is valid input to Python's stdlib json.loads, so it
        # can arrive here straight from a request body.
        return None
    return seconds if 0 < seconds <= MAX_LOCK_DURATION_SECONDS else None


def _base_action_tags(policy: ConditionalAccessPolicy, stage: ConditionalAccessPolicyStage, context: CAContext,
                      event_type: str, count: int, now: datetime) -> dict:
    """
    Build the ``{tag}`` substitution context available to EMAIL_* templates. Only
    fields already loaded on the request are included here; the resolver-backed
    user attributes (email, givenname, surname) are added lazily in
    :func:`_send_action_email`, so a non-email action never triggers a resolver
    lookup.

    There is exactly one canonical name per value — no aliases — so a template
    references each value unambiguously. The names match privacyIDEA's existing
    notification vocabulary (:func:`~privacyidea.lib.utils.create_tag_dict`): the
    login is ``{username}`` and the request IP is ``{client_ip}``. (Showing the
    available tags in the policy editor and rejecting unknown ``{tags}`` when a
    template is saved belong to the policy CRUD/editor layer, not here.)
    """
    user = context.user
    return {
        # The login off the user object where there is one, and the context's own otherwise: a local admin has no
        # user object at all, and an unresolved login has one that never carried the name (see AuthPrincipal).
        "username": (user.login if user else "") or context.username or "",
        "realm": (user.realm if user else "") or "",
        "resolver": (user.resolver if user else "") or "",
        "client_ip": context.source_ip or "",
        "count": count,
        "threshold": stage.failure_threshold,
        "event_type": event_type,
        "stage_id": stage.id,
        "policy": policy.name,
        "time": now.strftime("%Y-%m-%d %H:%M:%S UTC"),
    }


def _resolve_admin_recipients(recipient_group: str | None) -> list[str]:
    """
    Resolve the EMAIL_ADMIN ``recipient_group`` to a list of email addresses.

    Supported values:

    * ``None`` / ``"internal_admins"`` / ``"admins"`` / ``"all"`` — every
      internal DB admin (the ``admin`` table) that has an email address set
    * any value containing ``"@"`` — treated as an explicit comma-separated list
      of email addresses

    An unknown group yields an empty list (the caller logs and skips).
    """
    group = (str(recipient_group).strip() if recipient_group else "internal_admins")
    if "@" in group:
        return [addr.strip() for addr in group.split(",") if addr.strip()]
    if group.lower() in ADMIN_RECIPIENT_GROUPS:
        # Imported lazily: keeps the engine's hot path free of lib.auth's heavy
        # token/container imports and avoids any import-time coupling.
        from privacyidea.lib.auth import get_all_db_admins
        return [admin.email for admin in get_all_db_admins() if admin.email]
    log.warning(f"Unknown EMAIL_ADMIN recipient_group {recipient_group!r}; "
                f"expected 'internal_admins' or a comma-separated email list.")
    return []


def _send_action_email(action_type: "ConditionalAccessAction", stage_action: ConditionalAccessStageAction,
                       user: "User | None", tags: dict) -> bool:
    """
    Send the EMAIL_ADMIN / EMAIL_USER notification for a triggered stage action.

    The stage action's ``action_value`` is a JSON object carrying
    ``smtp_identifier`` (the SMTP server configuration to use), ``subject`` and
    ``body`` (both rendered with ``{tag}`` substitution), an optional ``mimetype``
    (``plain``/``html``) and, for EMAIL_ADMIN, an optional ``recipient_group``.
    EMAIL_USER sends to the user's own email address. A missing field or a user
    without an email address is logged and skipped; this runs post-response and
    must never raise.

    *user* is ``None`` when the request carried no user to resolve - the normal case for a source-IP
    policy firing on spraying or enumeration traffic, which is exactly the traffic an EMAIL_ADMIN
    alert exists to report. The user-derived tags then render empty (as they already do in
    :func:`_base_action_tags`) and EMAIL_USER finds no recipient and skips, but the admin alert is
    still sent.

    Anything the user is told about it comes from the stage's own ``error_message``, so this reports
    only whether the mail went out.

    :return: whether the email was sent; ``False`` for a misconfiguration, no recipient, or a delivery
        failure.
    """
    email_config = stage_action.action_value if isinstance(stage_action.action_value, dict) else {}
    identifier = email_config.get("smtp_identifier") or email_config.get("identifier")
    subject, body = email_config.get("subject"), email_config.get("body")
    if not identifier or not subject or not body:
        log.warning(f"{action_type} action {stage_action.id}: needs smtp_identifier, subject and body in "
                    f"action_value; skipping.")
        return False

    # Resolver-backed attributes are fetched once, only now that an email is sent.
    info = (user.info if user else None) or {}
    render_tags = {**tags, "email": info.get("email") or "",
                   "givenname": info.get("givenname") or "", "surname": info.get("surname") or ""}

    if action_type == ConditionalAccessAction.EMAIL_USER:
        recipients = [info["email"]] if info.get("email") else []
        if not recipients:
            log.warning(f"EMAIL_USER action {stage_action.id}: user {user!r} has no email address; skipping.")
            return False
    else:  # EMAIL_ADMIN
        recipients = _resolve_admin_recipients(email_config.get("recipient_group"))
        if not recipients:
            log.warning(f"EMAIL_ADMIN action {stage_action.id}: no recipients for "
                        f"recipient_group={email_config.get('recipient_group')!r}; skipping.")
            return False

    from privacyidea.lib.smtpserver import send_email_identifier
    sent = send_email_identifier(identifier, recipients,
                                 _safe_format(str(subject), render_tags),
                                 _safe_format(str(body), render_tags),
                                 mimetype=email_config.get("mimetype", "plain"))
    if sent:
        log.info(f"{action_type} for {user!r} sent to {len(recipients)} recipient(s) via {identifier!r}.")
        return True
    log.warning(f"{action_type} for {user!r} could not be delivered via {identifier!r}.")
    return False


def _render_webhook_payload(payload: str, tags: dict, content_type: str | None = None,
                            encode_values: bool = False) -> str:
    """
    Render the ``{tag}`` placeholders of a WEBHOOK action's payload template.

    A payload that parses as a JSON object or array is substituted key by key and
    value by value and dumped again, so a tag carrying a quote cannot break the
    document — the same treatment the WebHookHandler gives a JSON payload
    (:meth:`~privacyidea.lib.eventhandler.webhookeventhandler.WebHookHandler._replace_tags`).
    Anything else is substituted as plain text. The distinction is made on the
    payload itself rather than on the webhook's ``content_type``.

    In a plain-text payload, the values are encoded for the content type of the webhook if the
    webhook says so (:func:`~privacyidea.lib.webhook.value_encoder`): URL-encoded for a form,
    escaped as JSON string content for JSON, escaped as text for XML. Some values come from the
    client: ``{username}`` is the login name the client tried. Without the encoding, a login name
    with ``&`` adds fields to a form body, one with ``"`` adds keys or elements to a JSON body, and
    one with ``<`` adds elements to an XML body.

    An unknown placeholder is left as written rather than dropping the notification, which matters
    more here than elsewhere, because the payload is what the receiving system reads. A payload
    with a template that can not be parsed, in plain text or in one string of a JSON document, is
    sent as it is, with a warning in the log. The policy validation refuses such a payload when it
    is saved.

    :param payload: the payload template of the action
    :param tags: the values of the placeholders
    :param content_type: the content type of the webhook
    :param encode_values: the setting ``encode_values`` of the webhook
    :return: the payload with the placeholders replaced
    """
    from privacyidea.lib.webhook import check_unique_json_keys, value_encoder

    def substitute(value: object) -> object:
        if isinstance(value, dict):
            result = {}
            for key, item in value.items():
                new_key = format_template(key, tags)
                if new_key in result:
                    # A value of the client must not replace another key of the document
                    raise ValueError(f"the key {key!r} gives the key {new_key!r}, which the document has already")
                result[new_key] = substitute(item)
            return result
        if isinstance(value, list):
            return [substitute(item) for item in value]
        if isinstance(value, str):
            return format_template(value, tags)
        # Numbers, booleans and None carry no placeholders and pass through.
        return value

    try:
        document = json.loads(payload)
    except (ValueError, TypeError, RecursionError):
        # A text payload, or JSON that is nested too deeply to read
        document = None
    try:
        if isinstance(document, (dict, list)):
            return json.dumps(substitute(document))
        # A bare JSON scalar ("5", "true", a quoted string) is a plain payload that happens to parse; it is
        # substituted as text.
        text = format_template(payload, tags, encode=value_encoder(content_type, encode_values))
        # A value of the client must not give a key that a JSON object of the text has already
        check_unique_json_keys(text)
        return text
    except Exception as error:  # Any error of the template: the notification still goes out
        log.warning(f"The placeholders of a WEBHOOK payload can not be replaced ({error!r}). The payload is sent "
                    f"as it is.")
        return payload


def _fire_action_webhook(stage_action: ConditionalAccessStageAction, tags: dict) -> bool:
    """
    Fire the WEBHOOK notification for a triggered stage action.

    The stage action's ``action_value`` is a JSON object carrying ``webhook``
    (the identifier of the webhook definition that owns the endpoint, the HTTP
    method, the headers and the credentials) and an optional ``payload``
    template rendered with ``{tag}`` substitution. Without a payload the
    webhook's own ``default_payload`` applies, which is what lets one webhook
    serve several policies with one body.

    Nothing about the endpoint is configured here: which URL is called, whether
    it is reachable at all and whether the outbound request guard permits it are
    all properties of the webhook definition
    (:func:`~privacyidea.lib.webhook.fire_webhook`), which never raises — a dead
    webhook can neither fail the authentication nor skip the stage's remaining
    actions.

    :return: whether the endpoint answered with a 2xx status; ``False`` for a
        misconfiguration or a delivery failure.
    """
    webhook_config = stage_action.action_value if isinstance(stage_action.action_value, dict) else {}
    identifier = webhook_config.get("webhook")
    if not identifier:
        log.warning(f"WEBHOOK action {stage_action.id}: needs a 'webhook' identifier in action_value; skipping.")
        return False

    # Imported lazily, mirroring the SMTP import in _send_action_email: the engine's hot path is evaluated on
    # every request and must not carry the webhook module's requests/TLS imports for the sake of an action that
    # fires rarely.
    from privacyidea.lib.webhook import effective_content_type, fire_webhook, get_webhook
    try:
        # Read once: the payload needs the content type, and fire_webhook() takes the configuration.
        config = get_webhook(identifier)
    except ResourceNotFoundError:
        # fire_webhook() reads the webhook again and reports that it does not exist.
        config = None

    payload = webhook_config.get("payload")
    if payload and config is not None:
        payload = _render_webhook_payload(str(payload), tags, effective_content_type(config), config["encode_values"])

    # The identifier is logged, never the URL: it is a property of the webhook definition and may embed a token.
    result = fire_webhook(identifier, payload=payload or None, config=config)
    if result["success"]:
        log.info(f"WEBHOOK action {stage_action.id} fired webhook {identifier!r} "
                 f"(status {result['status_code']}).")
        return True
    log.warning(f"WEBHOOK action {stage_action.id}: webhook {identifier!r} failed "
                f"(status {result['status_code']}): {result['error']}")
    return False


def _execute_stage_actions(policy: ConditionalAccessPolicy, stage: ConditionalAccessPolicyStage,
                           actions: Sequence[ConditionalAccessStageAction], context: CAContext,
                           subject: "LockSubject | None", now: datetime, count: int,
                           tags: dict) -> "ConditionalAccessEvaluation":
    """
    Execute the given *actions* of a triggered *stage* (the stage's pending
    actions, i.e. those whose per-action threshold condition is met). Each action
    is guarded independently: an unknown type, a misconfiguration, or a failing
    side effect (e.g. an unreachable mail server) is logged and skipped so it can
    never break the authentication flow or prevent the other actions from running.

    An outcome is recorded **only for an action that actually did something**, which is why this is the function that
    produces them: it is the one place that knows whether the lock was written, whether the mail went out, and which
    expiry ended up in the state row. A skipped action - unknown type, no valid duration, no recipient, a never-block
    IP, an undeliverable mail, a permanent lock that must not be downgraded - is logged and left out of the history, so
    every stored outcome is a thing that happened rather than a thing that was configured.

    The never-block allowlist is checked per action, in :func:`_upsert_ip_block`, not for the stage as a whole: a
    ``BLOCK_IP`` against an exempt address is skipped and not recorded, while an ``EMAIL_ADMIN`` on the same stage
    still runs and is still recorded. The stage tripped; only the block is withheld.

    :param policy: the triggering policy, for the outcomes
    :param subject: whom a ``LOCK_USER`` action locks (see :class:`LockSubject`). ``None`` where the request
        identifies nobody to lock, which only a ``source_ip`` policy reaches: it counts and blocks an IP whoever
        is behind it, so its stage still runs and a lock action on it - which the CRUD layer does not allow, and
        only a hand-written row could carry - is skipped rather than written against an empty identity.
    :param count: the count that tripped the stage, for the outcomes
    :return: one outcome per action that ran (empty if every action was skipped), and the targets whose
        restriction was actually written.
    """
    outcomes: list[ConditionalAccessOutcome] = []
    # Which rows this stage left a restriction on - noted for an action that actually restricted one, not for one
    # that was configured to: an action whose write never happened - no valid duration, no source IP, a failed
    # write - must not put a target here that no later request would be refused by. This is what the writes
    # report; evaluate_conditional_access_policies then checks it against the restriction actually in force, which
    # decides whether the outcomes claiming it are recorded at all.
    #
    # A write *declined as weakening* is left out, and consistently so: record() runs only where the upsert
    # reports it wrote (``write.succeeded and not declined``), so a declined action records no outcome either,
    # and there is nothing about that target left to verify. A restriction does stand on it - only a stronger one
    # in force declines a write - but it is the write that put it there that is listed here, not this one.
    enforced: set[ConditionalAccessTarget] = set()

    user = context.user
    source_ip = context.source_ip

    def record(action_type: str, expires_at: datetime | None = None) -> None:
        """Note that *action_type* ran, with the expiry it wrote (if any), and what it restricted."""
        outcomes.append(outcome_for_stage(policy, stage, action_type, count, expires_at=expires_at))
        target = RESTRICTED_TARGET_BY_ACTION.get(action_type)
        if target is not None:
            enforced.add(target)

    # The locks and blocks run before the notifications (EMAIL_*, WEBHOOK). A notification waits for its endpoint,
    # up to the timeout of the webhook or the SMTP server, and each lock or block commits on its own: a lock after a
    # slow notification would let further guesses through in that time. Within each group the stored order applies.
    actions = sorted(actions, key=lambda stage_action: stage_action.action_type not in RESTRICTED_TARGET_BY_ACTION)
    for action in actions:
        try:
            action_type = ConditionalAccessAction(action.action_type)
        except ValueError:
            log.warning(f"Unknown conditional-access action type {action.action_type!r} on stage {stage.id}; skipping.")
            continue

        try:
            if action_type in (ConditionalAccessAction.LOCK_USER, ConditionalAccessAction.PERMANENT_LOCK_USER):
                if subject is None:
                    log.warning(f"{action_type} action {action.id} on stage {stage.id}: this request identifies "
                                f"nobody to lock; skipping.")
                    continue
                if action_type == ConditionalAccessAction.PERMANENT_LOCK_USER:
                    # Permanent lock; action_value is ignored (mirrors PERMANENT_BLOCK_IP).
                    lock_expires_at = None
                else:
                    duration = parse_lock_duration_seconds(action.action_value)
                    if duration is None:
                        log.warning(f"LOCK_USER action {action.id} on stage {stage.id} has no valid duration "
                                    f"({action.action_value!r}); skipping.")
                        continue
                    lock_expires_at = now + timedelta(seconds=duration)
                if _upsert_user_lock_state(subject, lock_expires_at=lock_expires_at,
                                           error_message=stage.error_message, policy_name=policy.name):
                    record(action_type, expires_at=lock_expires_at)
            elif action_type in (ConditionalAccessAction.EMAIL_ADMIN, ConditionalAccessAction.EMAIL_USER):
                if _send_action_email(action_type, action, user, tags):
                    record(action_type)
            elif action_type == ConditionalAccessAction.WEBHOOK:
                if _fire_action_webhook(action, tags):
                    record(action_type)
            elif action_type in (ConditionalAccessAction.BLOCK_IP, ConditionalAccessAction.PERMANENT_BLOCK_IP):
                # BLOCK_IP on a per-user policy blocks only the source IP of the request that tripped it; it is not
                # a password-spraying detector (failures from one IP across many users).
                if not source_ip:
                    log.warning(f"{action_type} action {action.id} on stage {stage.id}: this request "
                                f"has no source IP; skipping.")
                    continue
                if action_type == ConditionalAccessAction.PERMANENT_BLOCK_IP:
                    # Permanent block; action_value is ignored (mirrors PERMANENT_LOCK_USER).
                    block_expires_at = None
                else:
                    duration = parse_lock_duration_seconds(action.action_value)
                    if duration is None:
                        log.warning(f"BLOCK_IP action {action.id} on stage {stage.id} has no valid duration "
                                    f"({action.action_value!r}); skipping.")
                        continue
                    block_expires_at = now + timedelta(seconds=duration)
                if _upsert_ip_block(source_ip, block_expires_at=block_expires_at,
                                    error_message=stage.error_message, policy_name=policy.name):
                    record(action_type, expires_at=block_expires_at)
            elif action_type in PRE_AUTH_ACTIONS:
                # DENY and RESTRICT_TOKEN_TYPES decide the current request pre-auth (see evaluate_access_decision),
                # so there is nothing to do or record here - the decision is already recorded as its own outcome in
                # _policy_access_decision.
                log.debug(f"{action_type} is a pre-auth access decision; skipping in the "
                          f"post-response engine.")
            else:
                log.info(f"Conditional-access action {action_type} is recognized but not implemented yet; skipping.")
        except Exception as ex:
            log.warning(f"Conditional-access action {action_type} (id {action.id}) on stage {stage.id} "
                        f"failed: {ex!r}; skipping.")
    return ConditionalAccessEvaluation(outcomes=outcomes, enforced_targets=enforced)


def _delete_user_lock_state(state: UserLockState) -> None:
    """
    Delete a stale :class:`UserLockState` row.

    Used by :func:`get_user_lock` to drop a timed lock the auth pre-check finds
    already expired: the row is no longer enforced and the authentication log is
    the record, so it carries nothing worth keeping. The write is defensive — a
    failure is logged and rolled back so cleaning up can never break the
    authentication response that is still in flight.
    """
    with guarded_write("the deletion of the expired user lock state "
                       f"({state.resolver!r}, {state.uid!r}, {state.realm!r})"):
        get_ca_session().delete(state)


def _delete_ip_block(state: BlockList) -> None:
    """
    Delete a :class:`BlockList` row that no longer restricts anything. The IP
    counterpart of :func:`_delete_user_lock_state`: used by :func:`get_ip_block`
    to drop a timed block the auth pre-check finds already expired, or a block on an
    IP that has since been added to the never-block allowlist. Defensive — a failure
    is logged and rolled back so cleaning up can never break the authentication
    response that is still in flight.
    """
    with guarded_write(f"the deletion of the unenforced IP block {state.ip!r}"):
        get_ca_session().delete(state)


def _upsert_user_lock_state(subject: LockSubject, *, lock_expires_at: datetime | None, error_message: str | None,
                            policy_name: str | None = None) -> bool:
    """
    Create or update the :class:`UserLockState` row for *subject*.

    The write is defensive: a failure is logged and rolled back so that writing
    the lock state can never break the authentication response that already
    completed. An existing **permanent** lock is never downgraded to a timed
    lock - which guards against a *second policy* (or a stage written before
    the CRUD rejected the combination), since one stage can never carry both
    the timed and the permanent variant.

    Only a **strictly stronger** lock is written. A permanent lock is not downgraded to a timed one, a timed lock
    is not shortened, and a write that merely restates the lock in force changes nothing. Several policies can lock
    the same user in one request (:func:`evaluate_conditional_access_policies` runs every policy tracking the
    event), and a stage can carry more than one lock action; without this rule the last write would win regardless
    of severity, so a one-hour lock followed by a ten-minute one would leave the user locked for ten minutes.

    Restating matters for the *error message*, which travels with the expiry. Policies run in priority order, so the
    first to lock a subject is the highest-priority one that did, and a later policy writing the same lock again
    would otherwise replace its wording - with its own, or with none at all, silently overriding an admin who chose
    to say something. Since the restriction is unchanged, the wording describing it stands, and the policy whose
    message was not applied is logged.

    :return: whether the lock was written. ``False`` when the write failed, or when it was declined because a
        stronger lock is already in force - the caller uses this to record the action in the history only if it
        actually changed something.
    """
    declined = False
    with guarded_write(f"the lock state for {subject}") as write:
        session = get_ca_session()
        state = session.get(UserLockState, subject.state_key)
        if state is None:
            # The role goes in with the key columns: it says which kind of principal the row locks, which the
            # key it is created under already fixes (see LockSubject), so it is never updated afterwards.
            state = UserLockState(resolver=subject.resolver, uid=subject.uid, realm=subject.realm,
                                  user_role=str(AuthLogUserRole.ADMIN_INTERNAL if subject.internal_admin
                                                else AuthLogUserRole.USER))
            session.add(state)
        elif state.lock_expires_at == lock_expires_at:
            log.info(f"Policy {policy_name!r} restates the lock already in force for {subject}; the error message of "
                     "the higher-priority policy that wrote it stands.")
            declined = True
        elif state.lock_expires_at is None and lock_expires_at is not None:
            log.info(f"Not downgrading the existing permanent lock for {subject} to a timed lock.")
            declined = True
        elif lock_expires_at is not None and lock_expires_at < state.lock_expires_at:
            log.info(f"Not shortening the existing lock for {subject}: it already runs until "
                     f"{state.lock_expires_at}.")
            declined = True
        if not declined:
            state.username = subject.username
            state.lock_expires_at = lock_expires_at
            # The cause travels with the expiry, so the row always names whoever imposed the lock now in
            # force: a policy lock that strengthens an administrator's timed one becomes a policy lock, while
            # a manual permanent lock is never downgraded and keeps its cause.
            state.lock_cause = RestrictionCause.POLICY
            # Written together with the expiry, so the error message always describes the lock now in force. Only a
            # write that strengthens the lock gets here, and its error message comes with it.
            state.error_message = error_message
    return write.succeeded and not declined


def _upsert_ip_block(source_ip: str, *, block_expires_at: datetime | None, error_message: str | None,
                     policy_name: str | None = None) -> bool:
    """
    Create or update the :class:`BlockList` row for *source_ip*.

    The IP counterpart of :func:`_upsert_user_lock_state`: the write is
    defensive (a failure is logged and rolled back so that blocking an IP can
    never break the authentication response that already completed) and a block
    is never weakened - neither downgraded from permanent to timed, nor
    shortened, which guards against a second policy rather than a sibling
    action, since one stage may never carry both variants.

    Never-block IPs (loopback and the ``PI_CONDITIONAL_ACCESS_NEVER_BLOCK``
    allowlist) are skipped: blocking shared infrastructure (a reverse proxy, NAT egress, or
    a load balancer) would lock out everyone behind it.

    :return: whether the block was written. ``False`` for a never-block IP, for a write declined because a
        stronger block is already in force, and for a failed write - so the caller records the action in the
        history only if it did something.
    """
    if is_ip_never_block(source_ip):
        log.info(f"Not blocking IP {source_ip!r}: it is on the conditional-access never-block list.")
        return False
    declined = False
    # The key an administrator's block and the pre-check's lookup both use, so all three name one row.
    identifier = canonical_block_identifier(source_ip) or source_ip
    with guarded_write(f"the IP block for {source_ip!r}") as write:
        session = get_ca_session()
        state = session.get(BlockList, identifier)
        if state is None:
            state = BlockList(ip=identifier)
            session.add(state)
        elif state.block_expires_at == block_expires_at:
            log.info(f"Policy {policy_name!r} restates the block already in force for IP {source_ip!r}; the error "
                     f"message of the higher-priority policy that wrote it stands.")
            declined = True
        elif state.block_expires_at is None and block_expires_at is not None:
            log.info(f"Not downgrading the existing permanent block for IP {source_ip!r} to a timed block.")
            declined = True
        elif block_expires_at is not None and block_expires_at < state.block_expires_at:
            log.info(f"Not shortening the existing block for IP {source_ip!r}: it already runs until "
                     f"{state.block_expires_at}.")
            declined = True
        if not declined:
            state.block_expires_at = block_expires_at
            # The cause travels with the expiry, exactly as for a user lock.
            state.block_cause = RestrictionCause.POLICY
            # See _upsert_user_lock_state: written together with the expiry.
            state.error_message = error_message
    return write.succeeded and not declined
