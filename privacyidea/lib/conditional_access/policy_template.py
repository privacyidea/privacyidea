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
Ready-made conditional-access policy templates.

The templates are a catalog of default conditional-access policies.
Each is a :class:`ConditionalAccessPolicyTemplate` constant referencing the :class:`AuthEventType`
/ :class:`ConditionalAccessAction` members directly (so a renamed event type or action
fails at import, not silently at runtime); ``policy`` is a full payload for
:func:`~privacyidea.lib.conditional_access.policy.create_conditional_access_policy`.
The shipped set is the single ``_TEMPLATES`` tuple - to add a template,
define a constant and add it there.

The REST API returns the whole catalog in one call
(:func:`list_conditional_access_policy_templates`); a client prefills a policy from a
template and submits it as a normal create request.
"""
import copy
import logging
from dataclasses import dataclass

from privacyidea.lib import lazy_gettext
from privacyidea.lib.conditional_access.authentication_event_types import (AuthEventType, CountMode,
                                                                              TRACKABLE_EVENT_TYPES)
from privacyidea.lib.conditional_access.conditions import ConditionOperator, ConditionType
from privacyidea.lib.conditional_access.engine import ConditionalAccessAction, ConditionalAccessTarget
from privacyidea.lib.log import log_with

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class ConditionalAccessPolicyTemplate:
    """
    One shipped conditional-access policy template.

    :ivar key: stable catalog identifier
    :ivar description: a ``lazy_gettext`` string, translated when serialized
    :ivar policy: the create-policy payload (see
        :mod:`~privacyidea.lib.conditional_access.policy`)
    """
    key: str
    description: object
    policy: dict


# The restricting action of every template's *highest* stage re-triggers. A fire-once action only fires on the request
# where the count equals the threshold, so a subject already past it stays unrestricted - events that predate the
# policy, or an administrator lifting a lock while the failures behind it are still inside the window. The highest
# stage owns every count from its threshold upwards, so re-triggering there catches whatever put the count up there.
# Notifications stay fire-once (one mail per request otherwise) and DENY already re-triggers by default
# (DECISION_ACTIONS). Every timed restriction here lasts at least as long as its window, so nothing re-triggers while
# the restriction stands.
PASSWORD_BRUTEFORCE = ConditionalAccessPolicyTemplate(
    key="password_bruteforce",
    description=lazy_gettext("Lock a single user after repeated wrong passwords or PINs (password brute-force)."),
    policy={
        "name": "Password Brute-Force",
        "time_window_seconds": 900,
        "enabled": True,
        "dry_run": False,
        "target": ConditionalAccessTarget.USER,
        "count_mode": CountMode.PER_REQUEST,
        # Reset on success: the threshold means "this many wrong passwords in a row", so a completed login clears
        # the slate and a legitimate user is not locked by stale failures from before it.
        "reset_on_success": True,
        "counter_types_to_track": [AuthEventType.PASSWORD_FAIL,
                                   AuthEventType.PIN_FAIL],
        "stages": [
            {"failure_threshold": 10,
             "actions": [{"action_type": ConditionalAccessAction.LOCK_USER,
                          "action_value": {"duration_seconds": 900},
                          "retrigger_above_threshold": True}]},
        ],
    })

MFA_BRUTEFORCE = ConditionalAccessPolicyTemplate(
    key="mfa_bruteforce",
    description=lazy_gettext("Progressively lock a user whose password is correct "
                             "but whose second factor keeps failing (MFA brute-force)."),
    policy={
        "name": "MFA Brute-Force (Password Compromised)",
        "time_window_seconds": 3600,
        "enabled": True,
        "dry_run": False,
        "target": ConditionalAccessTarget.USER,
        "count_mode": CountMode.PER_REQUEST,
        # Reset on success, so the escalating stages measure one uninterrupted burst: a completed login means the
        # second factor worked, and the next burst starts again at the first stage.
        "reset_on_success": True,
        "counter_types_to_track": [AuthEventType.MFA_FAIL],
        "stages": [
            {"failure_threshold": 3,
             "actions": [{"action_type": ConditionalAccessAction.LOCK_USER,
                          "action_value": {"duration_seconds": 600}}]},
            {"failure_threshold": 5,
             "actions": [
                 {"action_type": ConditionalAccessAction.LOCK_USER,
                  "action_value": {"duration_seconds": 1800}},
                 {"action_type": ConditionalAccessAction.EMAIL_ADMIN,
                  "action_value": {
                      "smtp_identifier": "",
                      "recipient_group": "internal_admins",
                      "subject": "[privacyIDEA] MFA brute-force detected for {username}",
                      "body": ("User {username}@{realm} (resolver {resolver}) from "
                               "{client_ip} tripped policy {policy}: {count}/{threshold} "
                               "{event_type} events. Time: {time}.")}},
             ]},

            # A permanent lock expires only when an administrator lifts it, so re-triggering it means one thing:
            # a failure after that unlock locks the user again while the count is still up. Reset on success is what
            # makes the unlock stick - a completed login clears the count before the next failure can count.
            {"failure_threshold": 10,
             "actions": [
                 {"action_type": ConditionalAccessAction.PERMANENT_LOCK_USER,
                  "retrigger_above_threshold": True},
                 {"action_type": ConditionalAccessAction.EMAIL_ADMIN,
                  "action_value": {
                      "smtp_identifier": "",
                      "recipient_group": "internal_admins",
                      "subject": "[privacyIDEA] MFA brute-force: {username} permanently locked",
                      "body": ("User {username}@{realm} (resolver {resolver}) from "
                               "{client_ip} was permanently locked by policy {policy} "
                               "after {count} {event_type} events. Time: {time}.")}},
             ]},
        ],
    })

# The failure event types the failed-attempt rate limits count, curated by hand rather than derived from the
# FAILURE outcome class, so adding a new failure type here is always a conscious decision, never automatic.
#
# CHALLENGE_CANCELLED is the decision worth spelling out: a user who triggers a push and then abandons it has not
# made a failed attempt, and counting it would spend part of a brute-force budget on people changing their mind.
# The other two declines stay - the repudiation because it is an attempt someone else made, and the unspecified one
# because a legacy app's reasonless decline could be either and the counting bucket must not shrink under it.
_USER_AUTH_FAILURES = [
    AuthEventType.PASSWORD_FAIL,
    AuthEventType.PIN_FAIL,
    AuthEventType.TOKEN_ONLY_FAIL,
    AuthEventType.MFA_FAIL,
    AuthEventType.CHALLENGE_ANSWERED_FAIL,
    AuthEventType.CHALLENGE_DECLINED,
    AuthEventType.CHALLENGE_DECLINED_UNKNOWN_TRIGGER,
    AuthEventType.NO_TOKEN,
    AuthEventType.NO_USABLE_TOKEN,
    AuthEventType.UNKNOWN_FAIL_REASON,
]
# The per-IP failed set is the per-user set plus USER_UNKNOWN: a source IP failing against many *distinct* accounts
# includes probing non-existent usernames (enumeration), which a per-user target cannot see.
_IP_AUTH_FAILURES = _USER_AUTH_FAILURES + [AuthEventType.USER_UNKNOWN]

USER_RATE_LIMITING = ConditionalAccessPolicyTemplate(
    key="user_rate_limiting",
    description=lazy_gettext("Rate-limit a single user's authentication: once too many attempts happen in a short "
                             "window, further attempts are briefly denied. Counts every attempt - successful, failed "
                             "or abandoned - and never locks the account (the denial lifts as the window drains)."),
    policy={
        "name": "Per-User Rate Limit",
        "time_window_seconds": 60,
        "enabled": True,
        "dry_run": False,
        "target": ConditionalAccessTarget.USER,
        # PER_ATTEMPT so a multichallenge / push login counts as one attempt; every *trackable* event type is counted
        # so successes and abandoned (pending) attempts count too - this caps the request rate, it does not lock.
        "count_mode": CountMode.PER_ATTEMPT,
        # No reset on success: a rate limit caps attempts per window, and successful attempts are part of what it
        # caps - letting one of them clear the count would make the cap unreachable for exactly the traffic it means
        # to throttle.
        "reset_on_success": False,
        "counter_types_to_track": list(TRACKABLE_EVENT_TYPES),
        "stages": [
            {"failure_threshold": 20,
             "actions": [{"action_type": ConditionalAccessAction.DENY}]},
        ],
    })

USER_FAILED_RATE_LIMITING = ConditionalAccessPolicyTemplate(
    key="user_failed_rate_limiting",
    description=lazy_gettext("Rate-limit a single user's failed authentication attempts: after too many failures in "
                             "a short window, further attempts are briefly denied. Successful logins are not counted, "
                             "so a busy legitimate user is unaffected - only a guessing burst is throttled."),
    policy={
        "name": "Per-User Failed-Attempt Rate Limit",
        "time_window_seconds": 60,
        "enabled": True,
        "dry_run": False,
        "target": ConditionalAccessTarget.USER,
        "count_mode": CountMode.PER_ATTEMPT,
        # No reset on success either: the threshold means "this many failed attempts in the window", so a success
        # in between must not hand the burst a fresh budget.
        "reset_on_success": False,
        "counter_types_to_track": list(_USER_AUTH_FAILURES),
        "stages": [
            {"failure_threshold": 10,
             "actions": [{"action_type": ConditionalAccessAction.DENY}]},
        ],
    })

PASSWORD_SPRAYING = ConditionalAccessPolicyTemplate(
    key="password_spraying",
    description=lazy_gettext("Block a source IP that fails first-factor authentication (wrong password "
                             "or PIN) against many different users in a short time (password spraying / "
                             "credential stuffing)."),
    policy={
        "name": "Password Spraying",
        "time_window_seconds": 300,
        "enabled": True,
        "dry_run": False,
        "target": ConditionalAccessTarget.SOURCE_IP,
        "count_mode": CountMode.DISTINCT_USERS,
        # The only value a source-IP policy can have: the signal spans many accounts, so one account's legitimate
        # login must not clear it.
        "reset_on_success": False,
        "counter_types_to_track": [AuthEventType.PASSWORD_FAIL, AuthEventType.PIN_FAIL],
        "stages": [
            {"failure_threshold": 20,
             "actions": [{"action_type": ConditionalAccessAction.BLOCK_IP,
                          "action_value": {"duration_seconds": 3600},
                          "retrigger_above_threshold": True}]},
        ],
    })

USER_ENUMERATION = ConditionalAccessPolicyTemplate(
    key="user_enumeration",
    description=lazy_gettext("Block a source IP that probes many different non-existent usernames in a short "
                             "time (user enumeration)."),
    policy={
        "name": "User Enumeration",
        "time_window_seconds": 300,
        "enabled": True,
        "dry_run": False,
        "target": ConditionalAccessTarget.SOURCE_IP,
        # DISTINCT_USERS keys on the attempted username, so each probed non-existent login counts as a distinct
        # targeted account - the enumeration signal, and NAT-safe (fan-out, not raw request volume).
        "count_mode": CountMode.DISTINCT_USERS,
        "reset_on_success": False,
        "counter_types_to_track": [AuthEventType.USER_UNKNOWN],
        "stages": [
            {"failure_threshold": 10,
             "actions": [{"action_type": ConditionalAccessAction.BLOCK_IP,
                          "action_value": {"duration_seconds": 3600},
                          "retrigger_above_threshold": True}]},
        ],
    })

IP_FAILED_RATE_LIMITING = ConditionalAccessPolicyTemplate(
    key="ip_failed_rate_limiting",
    description=lazy_gettext("Rate-limit a source IP that fails authentication against many different accounts in a "
                             "short window (credential stuffing, spraying or user enumeration): further requests from "
                             "that IP are briefly denied."),
    policy={
        "name": "Per-IP Failed-Attempt Rate Limit (Distinct Accounts)",
        "time_window_seconds": 300,
        "enabled": True,
        # Dry-run by default: the right distinct-account threshold depends on the environment (number of users, whether
        # a NAT/CGNAT/VPN egress is shared), so an admin should watch the logged decisions and tune it before enforcing.
        "dry_run": True,
        "target": ConditionalAccessTarget.SOURCE_IP,
        # For an IP, "attempts" is the number of DISTINCT accounts (attempted usernames) it targeted - the fan-out
        # signal, never raw request volume, so a busy shared egress is judged only by how many accounts it fails on.
        "count_mode": CountMode.DISTINCT_USERS,
        "reset_on_success": False,
        "counter_types_to_track": list(_IP_AUTH_FAILURES),
        "stages": [
            {"failure_threshold": 20,
             "actions": [{"action_type": ConditionalAccessAction.DENY}]},
        ],
    })

IP_RATE_LIMITING = ConditionalAccessPolicyTemplate(
    key="ip_rate_limiting",
    description=lazy_gettext("Rate-limit a source IP by how many different accounts it authenticates as in a short "
                             "window, regardless of success."),
    policy={
        "name": "Per-IP Rate Limit (Distinct Accounts)",
        "time_window_seconds": 300,
        "enabled": True,
        # Dry-run by default: this is the one IP template that counts successes, so a legitimate shared-egress IP can
        # trip it. It logs the decision it *would* make and enforces nothing until an admin turns dry_run off.
        "dry_run": True,
        "target": ConditionalAccessTarget.SOURCE_IP,
        "count_mode": CountMode.DISTINCT_USERS,
        "reset_on_success": False,
        "counter_types_to_track": list(TRACKABLE_EVENT_TYPES),
        "stages": [
            {"failure_threshold": 30,
             "actions": [{"action_type": ConditionalAccessAction.DENY}]},
        ],
    })

_PASSKEY_ONLY = {"mode": "allow", "token_types": ["passkey"]}
_EXCLUDE_SMS = {"mode": "exclude", "token_types": ["sms"]}
# Only the users who can use a passkey are restricted to one, so nobody is locked out by owning none.
_OWNS_PASSKEY = {"condition_type": ConditionType.USER_TOKEN_TYPE, "operator": ConditionOperator.IN,
                 "value": ["passkey"]}
# Scopes a count to the authentications made with an SMS token.
_USED_SMS = {"condition_type": ConditionType.TOKEN_TYPE, "operator": ConditionOperator.IN, "value": ["sms"]}
# The failures a wrong SMS code produces: a wrong answer to the challenge, or a wrong code sent with the PIN.
_WRONG_CODE_FAILURES = [AuthEventType.CHALLENGE_ANSWERED_FAIL, AuthEventType.MFA_FAIL, AuthEventType.TOKEN_ONLY_FAIL]

PASSKEY_ONLY = ConditionalAccessPolicyTemplate(
    key="passkey_only",
    description=lazy_gettext("Let users who have a passkey authenticate only with it. Their other tokens are left out "
                             "before any challenge is sent or OTP checked; users without a passkey are not affected. "
                             "Starts in dry run: turn it off once the outcomes look right."),
    policy={
        "name": "Passkey Only",
        "enabled": True,
        "dry_run": True,
        "target": ConditionalAccessTarget.USER,
        "count_mode": CountMode.PER_REQUEST,
        "reset_on_success": True,
        # Threshold 0 on every stage: the policy counts nothing, so it tracks no event types.
        "counter_types_to_track": [],
        "conditions": [_OWNS_PASSKEY],
        "stages": [
            {"failure_threshold": 0,
             "actions": [{"action_type": ConditionalAccessAction.RESTRICT_TOKEN_TYPES,
                          "action_value": _PASSKEY_ONLY}]},
        ],
    })

PASSKEY_STEP_UP = ConditionalAccessPolicyTemplate(
    key="passkey_step_up",
    description=lazy_gettext("After repeated failed logins, let a user who has a passkey authenticate only with it "
                             "until the failures age out of the window or the user logs in successfully."),
    policy={
        "name": "Step-Up to Passkey After Failures",
        "time_window_seconds": 900,
        "enabled": True,
        "dry_run": False,
        "target": ConditionalAccessTarget.USER,
        "count_mode": CountMode.PER_ATTEMPT,
        "reset_on_success": True,
        "counter_types_to_track": list(_USER_AUTH_FAILURES),
        "conditions": [_OWNS_PASSKEY],
        "stages": [
            {"failure_threshold": 3,
             "actions": [{"action_type": ConditionalAccessAction.RESTRICT_TOKEN_TYPES,
                          "action_value": _PASSKEY_ONLY}]},
        ],
    })

SMS_LOCK_USER = ConditionalAccessPolicyTemplate(
    key="sms_lock_user",
    description=lazy_gettext("Lock a user for 30 minutes after 5 wrong SMS codes in 15 minutes. Only "
                             "authentications with an SMS token count, and only a successful SMS login resets the "
                             "count."),
    policy={
        "name": "Lock User After Wrong SMS Codes",
        "time_window_seconds": 900,
        "enabled": True,
        "dry_run": False,
        "target": ConditionalAccessTarget.USER,
        "count_mode": CountMode.PER_REQUEST,
        "reset_on_success": True,
        "counter_types_to_track": list(_WRONG_CODE_FAILURES),
        "conditions": [_USED_SMS],
        "stages": [
            {"failure_threshold": 5,
             "actions": [{"action_type": ConditionalAccessAction.LOCK_USER,
                          "action_value": {"duration_seconds": 1800}}]},
        ],
    })

SMS_EXCLUDE = ConditionalAccessPolicyTemplate(
    key="sms_exclude",
    description=lazy_gettext("After 5 wrong SMS codes in 15 minutes, leave the user's SMS tokens out of the "
                             "authentication while their other tokens still work. SMS comes back as the failures age "
                             "out of the window or after a successful SMS login."),
    policy={
        "name": "Exclude SMS After Wrong SMS Codes",
        "time_window_seconds": 900,
        "enabled": True,
        "dry_run": False,
        "target": ConditionalAccessTarget.USER,
        "count_mode": CountMode.PER_REQUEST,
        "reset_on_success": True,
        "counter_types_to_track": list(_WRONG_CODE_FAILURES),
        "conditions": [_USED_SMS],
        "stages": [
            {"failure_threshold": 5,
             "actions": [{"action_type": ConditionalAccessAction.RESTRICT_TOKEN_TYPES,
                          "action_value": _EXCLUDE_SMS}]},
        ],
    })

# The shipped catalog. Add a template by defining a constant and listing it here.
_TEMPLATES = (PASSWORD_BRUTEFORCE, MFA_BRUTEFORCE, USER_RATE_LIMITING, USER_FAILED_RATE_LIMITING,
              PASSWORD_SPRAYING, USER_ENUMERATION, IP_FAILED_RATE_LIMITING, IP_RATE_LIMITING,
              PASSKEY_ONLY, PASSKEY_STEP_UP, SMS_LOCK_USER, SMS_EXCLUDE)


@log_with(log)
def list_conditional_access_policy_templates() -> list:
    """
    Return the whole shipped catalog, each entry as
    ``{"key": str, "description": str, "policy": dict}`` where ``policy`` is the
    payload a client submits to create a policy.
    """
    return [{"key": template.key,
             "description": str(template.description),
             "policy": copy.deepcopy(template.policy)} for template in _TEMPLATES]
