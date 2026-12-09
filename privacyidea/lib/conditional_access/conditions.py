# SPDX-FileCopyrightText: (C) 2026 NetKnights GmbH <https://netknights.it>
#
# SPDX-License-Identifier: AGPL-3.0-or-later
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
"""
Which requests a conditional-access policy applies to.

This is the *applicability* axis of a policy, orthogonal to the counting one: the
conditions here decide **whether** a policy is evaluated for a request at all,
while the policy's counter types, count mode and stage thresholds decide **what**
trips it. Keeping them separate is what lets the two compose - a policy can
restrict itself to a realm *and* still require a threshold of failures.

A condition is a triple of *what to read* (``condition_type``), *how to compare*
(``operator``) and *what to compare against* (``value``), evaluated against the
:class:`~privacyidea.lib.conditional_access.context.CAContext` of the current
request. Two registries define the vocabulary:

* :data:`CONDITION_TYPES` - one :class:`ConditionTypeSpec` per readable value,
  declaring how to resolve it from the context and which operators it permits.
* :data:`OPERATORS` - one :class:`OperatorSpec` per comparison, including what
  that comparison means when the request carries no value.

Adding a condition kind is therefore a registry entry, not a schema change.

All of a policy's conditions must hold (AND). A policy with **no** conditions
applies to everyone, which is why introducing them leaves existing policies
behaving exactly as before.

**Missing values follow from the operator**, by treating an absent value as one
that belongs to no set: ``IN`` does not match it, ``NOT_IN`` does. This is not
configurable, and deliberately so - it is the only reading that keeps an
exemption honest. Consider an anti-enumeration policy on a source IP carrying
``USER_REALM NOT_IN [sales]`` to spare one realm: the requests it exists to stop
probe *non-existent* usernames, which resolve to no realm at all. Were a missing
value to make the condition fail, the exemption would swallow exactly the traffic
the policy was written for. Treating "no realm" as "not sales" keeps it applying.

That one rule governs **both** things a condition does, so they can never
contradict each other - but note they ask it about different subjects:

============  ======================================  =====================================
operator      gate: the *request* carries no value    count: a *log row*'s column is NULL
============  ======================================  =====================================
``IN``        no match - the policy does not apply    row is not counted
``NOT_IN``    matches - the policy applies            row is counted
============  ======================================  =====================================

:attr:`OperatorSpec.matches_missing` states it for the gate and
:attr:`OperatorSpec.sql` for the count; the second needs the null case spelled out
because SQL's three-valued logic makes ``col NOT IN (...)`` *false* for ``NULL``,
which would have inverted the exemption in the query relative to Python. So a
request the gate admits is one whose rows the filter admits - what differs is only
that the gate reads one value (this request's) while the filter reads each row's.

**Nothing here raises.** This runs on the authentication hot path, pre-auth and
post-response, and the engine is built so that conditional access can never break
an authentication. An unknown condition type, an unknown operator, or a failing
resolver is logged and treated as *not matching*, i.e. the policy does not apply.
That is the conservative reading of "this policy carries a restriction I cannot
evaluate": a policy is never applied on the strength of a condition that could not
be checked.
"""
import logging
from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum
from typing import TYPE_CHECKING, Any

from sqlalchemy import exists, false, func, not_, or_, select, true

from privacyidea.lib import lazy_gettext
from privacyidea.lib.conditional_access.authentication_event_types import AuthLogUserRole
from privacyidea.models import AuthenticationLog, AuthenticationLogToken

if TYPE_CHECKING:
    from privacyidea.lib.conditional_access.context import CAContext
    from privacyidea.models.conditional_access_policy import ConditionalAccessPolicy, ConditionalAccessPolicyCondition

log = logging.getLogger(__name__)


class ConditionOperator(StrEnum):
    """
    How a condition compares the value read from the request against the value
    stored on the condition.

    Only set membership exists for now, which is deliberate rather than
    provisional: every condition type currently defined reads from a closed,
    enumerable vocabulary (realm names, roles, endpoints), where a multi-select of known
    values beats a free-text comparator - it cannot be typo'd into a condition
    that silently never matches. Scalar comparison operators (equality, regex)
    earn their place when a condition type with an *open* value space arrives, and
    should then delegate to :func:`~privacyidea.lib.utils.compare.compare_values`
    rather than reimplement its regex and date handling.

    The names mirror that module's ``in`` / ``!in`` comparators, so the product
    speaks one vocabulary; the implementation differs because ``compare_values``
    expects its right-hand side as a comma-separated *string*, whereas a condition
    stores a JSON list.
    """
    IN = "IN"
    NOT_IN = "NOT_IN"


@dataclass(frozen=True)
class OperatorSpec:
    """
    One comparison a condition can use.

    :ivar name: the stored :class:`ConditionOperator` value
    :ivar label: a ``lazy_gettext`` string naming the operator for the editor
    :ivar apply: ``(actual, values) -> bool``, where *actual* is the value read
        from the request and *values* the stored list
    :ivar matches_missing: what this operator yields when the request carries no
        value at all. It follows from the operator rather than being configured,
        by treating a missing value as one that belongs to no set: it is in
        nothing (``IN`` -> False) and it is not in anything (``NOT_IN`` -> True).
        See the module docstring for why that is also the safe reading.
    :ivar sql: ``(column, values) -> ColumnElement`` - the same comparison as a SQL
        predicate, for scoping the counting query (see :func:`condition_sql_filters`).
        It must agree with :attr:`matches_missing` on a ``NULL`` column, which SQL
        does **not** give for free: ``col NOT IN (...)`` is *false* for ``NULL``
        under three-valued logic, so ``NOT_IN`` has to spell the null case out or
        the exemption would silently invert in SQL relative to Python.
    """
    name: str
    label: object
    apply: Callable[[Any, Any], bool]
    matches_missing: bool
    sql: Callable[[Any, list[str]], Any]


#: The condition operators, keyed by :class:`ConditionOperator`: how each one matches in Python and
#: in SQL, and whether it matches a request carrying no value.
OPERATORS: dict[str, OperatorSpec] = {
    ConditionOperator.IN: OperatorSpec(
        name=ConditionOperator.IN,
        label=lazy_gettext("is one of"),
        apply=lambda actual, values: actual in values,
        matches_missing=False,
        # A NULL column is in nothing, and IN already excludes it.
        sql=lambda column, values: column.in_(values)),
    ConditionOperator.NOT_IN: OperatorSpec(
        name=ConditionOperator.NOT_IN,
        label=lazy_gettext("is not one of"),
        apply=lambda actual, values: actual not in values,
        matches_missing=True,
        # A NULL column is not in anything, so it must count, which plain NOT IN alone would not do (see the sql
        # docstring above).
        sql=lambda column, values: or_(column.is_(None), column.notin_(values))),
}


@dataclass(frozen=True)
class ConditionTypeSpec:
    """
    One value a condition can read from the request, and everything needed to
    evaluate, validate and display a condition on it.

    :ivar name: the stored ``condition_type`` value
    :ivar label: a ``lazy_gettext`` string naming the condition for the editor
    :ivar operators: the operators this type permits. Restricting them per type is
        what keeps a nonsensical pairing from ever being offered.
    :ivar choices: the currently valid values, for the editor's selection list and
        for write-time validation. Called per request rather than captured,
        because the vocabulary changes as realms are created and deleted.
        ``None`` for a type whose values cannot be enumerated.
    :ivar resolve: ``(context) -> value | None`` - reads this type's value
        from the request context, returning ``None`` when the request carries no
        usable value. There is no separate "absent" sentinel because there is
        nothing to distinguish it from: the request always carries a user object
        (an empty one when nothing resolved), so an unknown realm arrives as an
        empty string, not as an absent attribute - and both mean the same thing
        here. A future type whose value is legitimately falsy (a boolean) must
        return ``False`` rather than collapsing it, since the check below is
        ``is None`` and not a truthiness test. What a ``None`` then *means* is the
        operator's call, not the type's - see
        :attr:`OperatorSpec.matches_missing`.
    :ivar log_column: the ``authentication_log`` column holding the same value this
        type reads from the request, or ``None`` when there is none. It is what lets
        a condition scope the *counting* query and not just gate the request (see
        :func:`condition_sql_filters`); a type without one stays gate-only, which is
        the right default for a value the log does not record since a predicate cannot
        be written for it at all.
    """
    name: str
    label: object
    operators: frozenset[str]
    resolve: Callable[["CAContext"], Any]
    choices: Callable[[], list[str]] | None = None
    log_column: Any | None = None
    #: ``(operator, actual, values) -> bool`` for a type whose value is a set, which a plain membership test cannot
    #: compare. ``None`` uses the operator's own :attr:`OperatorSpec.apply`.
    compare: Callable[[str, Any, list[str]], bool] | None = None
    #: ``(operator, values) -> predicate`` for a type recorded outside the log row itself, which a single column
    #: cannot express. ``None`` uses the operator's :attr:`OperatorSpec.sql` on :attr:`log_column`.
    sql: Callable[[str, list[str]], Any] | None = None
    #: ``(row) -> value`` read off an authentication-log row for the attempt counter; ``None`` reads
    #: :attr:`log_column`.
    row_value: Callable[[Any], Any] | None = None
    #: A property of the user rather than of an authentication, so it has nothing to scope a count by: it only
    #: decides whether the policy applies, and a count over the subject's rows is left as it is.
    count_neutral: bool = False
    #: Known only once the authentication has used a token. Before that the resolver returns ``None``, and the
    #: condition is left to the count, which it scopes, instead of being treated as missing.
    decided_after_authentication: bool = False

    @property
    def scopes_count(self) -> bool:
        """Whether a condition of this type can narrow a count to the rows it describes."""
        return self.sql is not None or self.log_column is not None

    def sql_predicate(self, operator: str, values: list[str]) -> Any:
        """The condition as a predicate on ``authentication_log``, for a type that :attr:`scopes_count`."""
        if self.sql is not None:
            return self.sql(operator, values)
        return OPERATORS[operator].sql(self.log_column, values)

    def read_row(self, row) -> Any:
        """The value of this type on an authentication-log *row*, for a type that :attr:`scopes_count`."""
        if self.row_value is not None:
            return self.row_value(row)
        # log_column is a mapped column; .key is the attribute name holding the same value on the row.
        return getattr(row, self.log_column.key)

    def matches(self, operator: "OperatorSpec", actual: Any, values: list[str]) -> bool:
        """Compare a value that is present (not ``None``) with the condition's *values*."""
        if self.compare is not None:
            return self.compare(operator.name, actual, values)
        return operator.apply(actual, values)


class ConditionType(StrEnum):
    """The condition types shipped today. See :data:`CONDITION_TYPES` for their specs."""
    USER_REALM = "USER_REALM"
    USER_ROLE = "USER_ROLE"
    ENDPOINT = "ENDPOINT"
    TOKEN_TYPE = "TOKEN_TYPE"
    USER_TOKEN_TYPE = "USER_TOKEN_TYPE"


def _resolve_user_realm(context: "CAContext") -> Any:
    """
    The realm of the authenticating user, or ``None`` when there is none to read.

    "No realm" reaches this in two shapes, both reported as ``None``: the context
    may carry no user at all (:func:`~privacyidea.api.lib.utils.build_ca_context`
    collapses an empty user object to ``None``), or a user whose realm is empty.
    Note a user is *not* empty merely because they could not be resolved - a login
    naming a realm that exists keeps that realm, which is what lets a realm
    condition still apply to an unknown username in a known realm.
    """
    user = context.user
    return user.realm if user and user.realm else None


def _resolve_user_role(context: "CAContext") -> Any:
    """The role of the authenticating principal, or ``None`` if it could not be determined."""
    return context.user_role or None


def _resolve_endpoint(context: "CAContext") -> Any:
    """The endpoint the request authenticates against, or ``None`` outside a request (see
    :func:`~privacyidea.api.lib.utils.request_endpoint`)."""
    return context.endpoint or None


# The endpoints an authentication can arrive at, i.e. the paths that record an authentication-log row. The vocabulary
# of an ENDPOINT condition and of the log's endpoint filter, so both offer a list instead of a path typed by hand that
# would silently never match.
#
# Hard-coded because it cannot be derived: whether a route authenticates is decided by it calling
# ``log_authentication``, which no registry records. **A new authenticating endpoint has to be added here**, and
# EndpointConditionChoicesTestCase asserts every path listed is a route this app actually serves, so a rename cannot
# leave a dead choice behind.
AUTHENTICATING_ENDPOINTS: tuple[str, ...] = (
    "/auth",
    "/validate/check",
    "/validate/radiuscheck",
    "/validate/triggerchallenge",
    "/validate/initialize",
    "/validate/offlinerefill",
    # Recognition of a remembered device. Not an authentication, but it records the refusals of conditional access
    # (lock, block, deny) and a replayed device cookie (DEVICE_TOKEN_REUSED).
    "/validate/remember_device",
    # The out-of-band push answer. The route is /ttype/<ttype>, but push is the only token type that authenticates
    # through it, so the path it is reached under is what an admin selects.
    "/ttype/push",
)

# These additional endpoints consult token filters but do not produce authentication-log rows.
CONDITION_ENDPOINTS = (*AUTHENTICATING_ENDPOINTS, "/ttype/tiqr", "/ttype/yubikey")


def _resolve_token_types(context: "CAContext") -> Any:
    """
    The types of the tokens the authentication used, or ``None`` before it used any (see
    :attr:`~privacyidea.lib.conditional_access.context.CAContext.token_types`).
    """
    return context.token_types


def _compare_used_token_types(operator: str, actual: frozenset[str], values: list[str]) -> bool:
    """
    Compare the tokens an authentication names with the condition's types.

    An authentication can name several tokens when it cannot tell which one failed (a challenge sent to several of
    them, or a PIN they share), and any of them may be the one the request was about. The comparison therefore
    holds when **any** token satisfies it: ``IN`` when one of them has a listed type, ``NOT_IN`` when one of them has
    another type. An authentication of only listed types is the one a ``NOT_IN`` leaves out, so naming an exempt
    token next to another can never take a failure out of a count. One that names no token is missing, as for every
    condition.
    """
    if not actual:
        return OPERATORS[operator].matches_missing
    if operator == ConditionOperator.IN:
        return any(token_type in values for token_type in actual)
    return any(token_type not in values for token_type in actual)


def _used_token_type_sql(operator: str, values: list[str]) -> Any:
    """The SQL form of :func:`_compare_used_token_types`, an ``EXISTS`` on the row's tokens."""
    own_tokens = AuthenticationLogToken.auth_log_id == AuthenticationLog.id
    if operator == ConditionOperator.IN:
        return exists(select(AuthenticationLogToken.id).where(own_tokens,
                                                              AuthenticationLogToken.token_type.in_(values)))
    # A row without tokens is missing and NOT_IN counts it; one with tokens counts if any of them is not listed.
    return or_(not_(exists(select(AuthenticationLogToken.id).where(own_tokens))),
               exists(select(AuthenticationLogToken.id).where(own_tokens,
                                                              AuthenticationLogToken.token_type.notin_(values))))


def _row_token_types(row) -> frozenset[str]:
    """The token types an authentication-log row names (its ``tokens`` must be loaded)."""
    return frozenset(token.token_type for token in row.tokens)


def _resolve_user_token_types(context: "CAContext") -> Any:
    """
    The types of the tokens the user owns and can authenticate with, or ``None`` when the request has no resolved
    user (see :func:`user_token_types`).
    """
    user = context.user
    if not user or not user.uid:
        return None
    return user_token_types(user)


def _compare_owned_token_types(operator: str, actual: frozenset[str], values: list[str]) -> bool:
    """``IN``: the user owns a token of a listed type. ``NOT_IN``: the user owns none."""
    owns_one = any(token_type in values for token_type in actual)
    return owns_one if operator == ConditionOperator.IN else not owns_one


# Rollout states in which a token is set up and can authenticate. Every other state is an enrollment under way or
# one that failed.
_USABLE_ROLLOUT_STATES = ("", "enrolled")


def user_token_types(user) -> frozenset[str]:
    """
    The types of the tokens *user* owns and can authenticate with: active, not revoked, not locked and enrolled. Read
    on the conditional-access session, so this works the same before the authentication and after the response, and
    cached for the rest of the request.

    A token's fail counter is deliberately not considered. It changes with every failed attempt, so an attacker could
    exhaust it to take a token out of this set, and with it the user out of a policy meant for owners of that type.
    """
    # Deferred: the session module and the models pull in configuration that this module must not import at load.
    from privacyidea.lib.conditional_access.session import get_ca_session
    from privacyidea.lib.framework import get_request_local_store
    from privacyidea.models import Realm, Token, TokenOwner
    from flask import has_request_context

    key = (str(user.uid), (user.resolver or "").lower(), (user.realm or "").lower())
    cache = get_request_local_store().setdefault("ca_user_token_types", {}) if has_request_context() else {}
    if key in cache:
        return cache[key]
    owner = [TokenOwner.user_id == key[0], func.lower(TokenOwner.resolver) == key[1]]
    if user.realm:
        owner.append(TokenOwner.realm_id.in_(select(Realm.id).where(func.lower(Realm.name) == key[2])))
    rows = get_ca_session().scalars(
        select(Token.tokentype).join(TokenOwner, TokenOwner.token_id == Token.id)
        .where(*owner, Token.active == true(),
               or_(Token.revoked.is_(None), Token.revoked == false()),
               or_(Token.locked.is_(None), Token.locked == false()),
               or_(Token.rollout_state.is_(None), Token.rollout_state.in_(_USABLE_ROLLOUT_STATES)))).all()
    result = frozenset(token_type.lower() for token_type in rows if token_type)
    cache[key] = result
    return result


def _token_type_choices() -> list[str]:
    """The registered token types. Imported lazily to keep this module free of a config import cycle."""
    from privacyidea.lib.config import get_token_types
    return sorted(set(get_token_types()))


def _realm_choices() -> list[str]:
    """The currently configured realm names. Imported lazily to keep this module free of a config import cycle."""
    from privacyidea.lib.realm import get_realms
    return sorted(get_realms())


#: The condition types a policy may apply, keyed by :class:`ConditionType`: the request attribute each
#: reads, the operators it permits and its currently valid values.
CONDITION_TYPES: dict[str, ConditionTypeSpec] = {
    ConditionType.USER_REALM: ConditionTypeSpec(
        name=ConditionType.USER_REALM,
        label=lazy_gettext("User realm"),
        operators=frozenset({ConditionOperator.IN, ConditionOperator.NOT_IN}),
        resolve=_resolve_user_realm,
        choices=_realm_choices,
        log_column=AuthenticationLog.realm),
    ConditionType.USER_ROLE: ConditionTypeSpec(
        name=ConditionType.USER_ROLE,
        label=lazy_gettext("User role"),
        operators=frozenset({ConditionOperator.IN, ConditionOperator.NOT_IN}),
        resolve=_resolve_user_role,
        choices=lambda: sorted(AuthLogUserRole),
        log_column=AuthenticationLog.user_role),
    ConditionType.ENDPOINT: ConditionTypeSpec(
        name=ConditionType.ENDPOINT,
        label=lazy_gettext("Endpoint"),
        operators=frozenset({ConditionOperator.IN, ConditionOperator.NOT_IN}),
        resolve=_resolve_endpoint,
        choices=lambda: sorted(CONDITION_ENDPOINTS),
        log_column=AuthenticationLog.endpoint),
    ConditionType.TOKEN_TYPE: ConditionTypeSpec(
        name=ConditionType.TOKEN_TYPE,
        label=lazy_gettext("Token type"),
        operators=frozenset({ConditionOperator.IN, ConditionOperator.NOT_IN}),
        resolve=_resolve_token_types,
        choices=_token_type_choices,
        compare=_compare_used_token_types,
        sql=_used_token_type_sql,
        row_value=_row_token_types,
        decided_after_authentication=True),
    ConditionType.USER_TOKEN_TYPE: ConditionTypeSpec(
        name=ConditionType.USER_TOKEN_TYPE,
        label=lazy_gettext("User has token type"),
        operators=frozenset({ConditionOperator.IN, ConditionOperator.NOT_IN}),
        resolve=_resolve_user_token_types,
        choices=_token_type_choices,
        compare=_compare_owned_token_types,
        count_neutral=True),
}


def _values_are_well_formed(condition: "ConditionalAccessPolicyCondition", policy_name: str) -> bool:
    """
    Whether a stored condition's ``value`` has the shape its operator takes - today a list, for the two
    set-membership operators. Checked with the unknown-type/operator checks rather than at comparison
    time, because a malformed condition is malformed whatever the request or row carries.

    ``value`` is a JSON column, so its Python type is guaranteed by the CRUD layer and not by the schema.
    The shape accepted here is therefore exactly the one
    :func:`~privacyidea.lib.conditional_access.policy._validate_condition_value` writes - a
    **non-empty list of strings** - and nothing weaker: an empty list, or one holding non-strings,
    compares as cleanly as a well-formed one and so would pass a mere "is it a list?" test while meaning
    nothing.

    Every rejected shape has to fail the same way, and that way has to be "does not hold". The reason is
    the asymmetry of the operators: for a value no row can match, ``IN`` answers ``False`` on its own but
    ``NOT_IN`` answers ``True`` - so a corrupted exemption would silently apply to *everything* rather
    than to nothing, both gating every request and leaving every counted row in scope.

    When a scalar operator is added the accepted shape becomes operator-dependent, and this is where
    that branches - mirroring the same note on ``_validate_condition_value``.

    :param condition: the stored condition row
    :param policy_name: the owning policy's name, for the log message only
    :return: True if the value has a usable shape
    """
    value = condition.value
    if (isinstance(value, (list, tuple)) and len(value) > 0
            and all(isinstance(entry, str) for entry in value)):
        return True
    log.warning(f"Policy {policy_name!r} carries a condition whose value is not a non-empty list of "
                f"strings ({condition.condition_type!r} / {condition.operator!r}, value {value!r}); "
                f"treating it as not matching.")
    return False


def condition_matches(condition: "ConditionalAccessPolicyCondition", context: "CAContext",
                      policy_name: str = "") -> bool:
    """
    Whether a single condition holds for *context*.

    An unknown condition type or operator, or a resolver that raises, yields
    ``False`` (the policy does not apply) and is logged - see the module docstring
    for why this never raises. A value the request does not carry is answered by
    :attr:`OperatorSpec.matches_missing`, so the admin reasons about the operator
    they picked rather than a per-type rule they cannot see.

    :param condition: the stored condition row
    :param context: what is known about the request under evaluation
    :param policy_name: the owning policy's name, for log messages only
    :return: True if the condition holds
    """
    spec = CONDITION_TYPES.get(condition.condition_type)
    operator = OPERATORS.get(condition.operator)
    if spec is None or operator is None:
        log.warning(f"Policy {policy_name!r} carries a condition with an unknown type / operator "
                    f"({condition.condition_type!r} / {condition.operator!r}); treating it as not matching.")
        return False
    if not _values_are_well_formed(condition, policy_name):
        return False
    try:
        actual = spec.resolve(context)
        if actual is None:
            # Before the authentication used a token there is nothing to compare, and the condition is not
            # missing either: it decides through the count it scopes.
            if spec.decided_after_authentication:
                return True
            return operator.matches_missing
        return spec.matches(operator, actual, condition.value)
    except Exception as ex:
        log.warning(f"Condition {condition.condition_type!r} of policy {policy_name!r} could not be "
                    f"evaluated: {ex!r}; treating it as not matching.")
        return False


def conditions_match_row(policy: "ConditionalAccessPolicy", row) -> bool:
    """
    Whether every condition of *policy* holds for a single ``authentication_log`` *row*.

    The row counterpart of :func:`policy_matches_context`, and the third place the same question is
    asked (gate: the request; scope: the counted rows). It exists for ``PER_ATTEMPT`` counting, which
    cannot use the SQL predicates of :func:`condition_sql_filters`: that counter reduces all rows
    sharing an ``attempt_id`` to the one event that classifies the attempt, and a ``WHERE`` clause
    filters rows *before* the reduction sees them. Dropping one row of an attempt corrupts the
    reduction rather than narrowing it - most sharply when the dropped row is the ``LOGIN_SUCCESS``
    that should have superseded the attempt's failures, which then counts as a failure. Applying the
    conditions to the reduced outcome row instead leaves the reduction whole and asks the question
    once, of the row that actually classifies the attempt.

    Each condition reads its own :attr:`ConditionTypeSpec.log_column` off the row, so this is the
    ``apply``/``matches_missing`` pair :func:`condition_matches` uses - not the ``sql`` pair. That is
    why ``NOT_IN`` needs no null-handling here: the missing-value rule is the operator's, applied
    directly, rather than something SQL's three-valued logic has to be talked into agreeing with.

    Fails closed like its siblings: an unknown type/operator, a type without a ``log_column``, or a
    raising comparison yields ``False`` (the row does not count) and is logged, never raises. A policy
    with no conditions matches every row.

    :param policy: the policy whose conditions are evaluated; only ``conditions`` is read
    :param row: the :class:`~privacyidea.models.AuthenticationLog` row to test
    :return: True if every condition holds for the row
    """
    for condition in policy.conditions:
        spec = CONDITION_TYPES.get(condition.condition_type)
        operator = OPERATORS.get(condition.operator)
        if spec is not None and spec.count_neutral:
            continue
        if spec is None or operator is None or not spec.scopes_count:
            log.warning(f"Policy {policy.name!r} carries a condition that cannot be evaluated against an "
                        f"authentication-log row ({condition.condition_type!r} / {condition.operator!r}); "
                        f"treating it as not matching.")
            return False
        if not _values_are_well_formed(condition, policy.name):
            return False
        try:
            actual = spec.read_row(row)
            if actual is None:
                if not operator.matches_missing:
                    return False
                continue
            if not spec.matches(operator, actual, condition.value):
                return False
        except Exception as ex:
            log.warning(f"Condition {condition.condition_type!r} of policy {policy.name!r} could not be "
                        f"evaluated against an authentication-log row: {ex!r}; treating it as not matching.")
            return False
    return True


def get_condition_types() -> dict[str, dict]:
    """
    Describe every available condition type, so the policy editor is built from
    server metadata instead of a hard-coded client-side list (mirroring
    :func:`~privacyidea.lib.conditional_access.policy.get_target_constraints`).

    Each entry carries the translated ``label``, the ``operators`` the type
    permits (each with its own label), and the currently valid ``choices``
    (``None`` when the values cannot be enumerated).

    ``choices`` is resolved on every call rather than cached: the realm list
    changes as realms are created and deleted, and a stale selection list would
    invite an admin to write a condition that can never match.
    """
    return {
        spec.name: {
            "label": str(spec.label),
            "operators": [{"name": OPERATORS[operator].name, "label": str(OPERATORS[operator].label)}
                          for operator in sorted(spec.operators)],
            "choices": spec.choices() if spec.choices else None,
        } for spec in CONDITION_TYPES.values()
    }


def policy_conditions_are_scopable(policy: "ConditionalAccessPolicy") -> bool:
    """
    Whether *every* condition of *policy* can be expressed as a predicate on the
    authentication log, so the policy's count can be narrowed to the rows its
    conditions describe instead of the policy merely being gated on the current
    request (see :func:`condition_sql_filters`).

    All or nothing, deliberately: a policy mixing a scopable condition with one
    that is not cannot have "half" of its conditions honoured by the query, and
    silently applying only the scopable half would count rows the admin excluded.
    Such a policy therefore stays on the gate-only path, which is the behaviour it
    had before scoping existed.

    A policy with no conditions is *not* scopable - there is nothing to scope, and
    the caller must not take the scoped path for it.

    :param policy: the policy whose conditions are inspected
    :return: True only if the policy has at least one condition and every one of
        them names a known type with a ``log_column`` and a known operator, i.e.
        :func:`condition_sql_filters` can express all of them. False means the
        count must be left unscoped.
    """
    scoping = [condition for condition in policy.conditions
               if not ((spec := CONDITION_TYPES.get(condition.condition_type)) is not None and spec.count_neutral)]
    if not scoping:
        return False
    return all(
        (spec := CONDITION_TYPES.get(condition.condition_type)) is not None
        and spec.scopes_count
        and condition.operator in OPERATORS
        for condition in scoping
    )


def condition_sql_filters(policy: "ConditionalAccessPolicy") -> list:
    """
    The policy's conditions as SQL predicates on ``authentication_log``, for
    narrowing which rows a count considers.

    This is the *counting* half of a condition, applied in addition to - never
    instead of - the applicability half (:func:`policy_matches_context`). The two
    ask the same question of different subjects: gating asks it of the request in
    front of us, scoping asks it of each row of the subject's history. Both use the
    one missing-value rule, so they cannot disagree (see the module docstring).

    It is what a ``source_ip`` policy needs to count what its admin asked for: the
    subject is the IP, whose rows span many identities, realms and roles, so without
    a filter a narrowly scoped policy would still count the IP's entire history. For
    a ``user`` policy the predicates are redundant - the subject pins the realm, and
    with it the role - but harmless, which is why there is one rule for both.

    Only call this when :func:`policy_conditions_are_scopable` is true. A condition
    without a ``log_column`` is logged and skipped here rather than silently
    widening the count, but relying on that would count rows the admin excluded.

    :param policy: the policy whose conditions are translated; its ``conditions``
        relationship is read, nothing is written
    :return: one SQLAlchemy predicate per condition, to be ANDed into the counting
        query's ``WHERE``. Empty when the policy has no conditions, or when none of
        them can be expressed against the log.
    """
    filters = []
    for condition in policy.conditions:
        spec = CONDITION_TYPES.get(condition.condition_type)
        operator = OPERATORS.get(condition.operator)
        if spec is not None and spec.count_neutral:
            continue
        if spec is None or not spec.scopes_count or operator is None:
            log.warning(f"Policy {policy.name!r} carries a condition that cannot scope a count "
                        f"({condition.condition_type!r} / {condition.operator!r}); it is not applied to the query.")
            continue
        values = condition.value if isinstance(condition.value, (list, tuple)) else []
        filters.append(spec.sql_predicate(operator.name, list(values)))
    return filters


def policy_matches_context(policy: "ConditionalAccessPolicy", context: "CAContext") -> bool:
    """
    Whether *policy* applies to the request described by *context* at all.

    Every condition must hold (AND); a policy with no conditions applies to
    everyone. The engine calls this before counting anything, so a policy that
    does not apply costs no database work.

    :param policy: the policy whose conditions are checked
    :param context: what is known about the request under evaluation
    :return: True if the policy applies to this request
    """
    return all(condition_matches(condition, context, policy.name)
               for condition in policy.conditions)
