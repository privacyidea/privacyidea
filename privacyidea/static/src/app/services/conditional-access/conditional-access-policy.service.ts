/**
 * (c) NetKnights GmbH 2026,  https://netknights.it
 *
 * This code is free software; you can redistribute it and/or
 * modify it under the terms of the GNU AFFERO GENERAL PUBLIC LICENSE
 * as published by the Free Software Foundation; either
 * version 3 of the License, or any later version.
 *
 * This code is distributed in the hope that it will be useful,
 * but WITHOUT ANY WARRANTY; without even the implied warranty of
 * MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the
 * GNU AFFERO GENERAL PUBLIC LICENSE for more details.
 *
 * You should have received a copy of the GNU Affero General Public
 * License along with this program.  If not, see <http://www.gnu.org/licenses/>.
 *
 * SPDX-License-Identifier: AGPL-3.0-or-later
 **/

import { HttpClient, HttpErrorResponse, httpResource, HttpResourceRef } from "@angular/common/http";
import { computed, effect, inject, Injectable, Signal } from "@angular/core";
import { PiResponse } from "@app/app.component";
import { environment } from "@env/environment";
import { AuthService, AuthServiceInterface } from "@services/auth/auth.service";
import { ContentService, ContentServiceInterface } from "@services/content/content.service";
import { DialogService, DialogServiceInterface } from "@services/dialog/dialog.service";
import { NotificationService, NotificationServiceInterface } from "@services/notification/notification.service";
import { lastValueFrom, Observable } from "rxjs";

// The backend serves the full event/action type lists at runtime (see eventTypesResource /
// actionTypesResource) so a new type appears without a WebUI change; these string-literal unions
// are only a compile-time safety net for per-type UI logic (e.g. ACTION_DESCRIPTIONS), and their
// values mirror AuthEventType and ConditionalAccessAction in the Python backend.
export type AuthEventType =
  | "NOT_AUTHORIZED"
  | "PASSWORD_FAIL"
  | "PIN_FAIL"
  | "TOKEN_ONLY_FAIL"
  | "MFA_FAIL"
  | "USER_UNKNOWN"
  | "NO_TOKEN"
  | "NO_USABLE_TOKEN"
  | "INVALID_TOKEN_TYPE"
  | "LOGIN_SUCCESS"
  | "CHALLENGE_CONTINUED"
  | "CHALLENGE_TRIGGERED"
  | "CHALLENGE_TRIGGER_FAIL"
  | "CHALLENGE_ANSWERED_OUT_OF_BAND"
  | "CHALLENGE_ANSWERED_FAIL"
  | "CHALLENGE_DECLINED"
  | "CHALLENGE_DECLINED_UNKNOWN_TRIGGER"
  | "CHALLENGE_CANCELLED"
  | "ENROLLMENT_TRIGGERED"
  | "ENROLLMENT_CANCELED_FAIL"
  | "ENROLLMENT_FAIL"
  | "UNKNOWN_FAIL_REASON"
  | "POST_AUTHENTICATION_FAIL"
  | "DEVICE_TOKEN_REUSED"
  | "SUSPENDED_API_KEY_USED"
  | "OFFLINE_REFILL_SUCCESS"
  | "OFFLINE_REFILL_FAIL";

export type ConditionalAccessActionType =
  | "LOCK_USER"
  | "PERMANENT_LOCK_USER"
  | "EMAIL_ADMIN"
  | "EMAIL_USER"
  | "BLOCK_IP"
  | "PERMANENT_BLOCK_IP"
  | "DENY"
  | "RESTRICT_TOKEN_TYPES"
  | "WEBHOOK";

// The action_value of a RESTRICT_TOKEN_TYPES action: "allow" keeps only tokens of the listed types in the
// authentication, "exclude" leaves out tokens of the listed types.
export interface TokenTypeRestriction {
  mode: "allow" | "exclude";
  token_types: string[];
}

// The identity a policy counts and acts on.
export type ConditionalAccessTarget = "user" | "source_ip";

// How tracked counters are compared to the stage thresholds; valid values depend on the target
// (see /conditionalaccess/targets) and mirror CountMode in the Python backend.
export type CountMode = "PER_REQUEST" | "PER_ATTEMPT" | "DISTINCT_USERS";

// Per-target constraints served by /conditionalaccess/targets: the stage actions it allows and the
// count modes it supports (both sorted; the UI treats the first count mode as the default).
// Suggested wording for a stage's error_message, bound to the action it describes and served by
// /conditionalaccess/defaulterrormessages, most severe first. Composing a suggestion for a stage is one sentence
// per action it carries, kept in this order - the same concatenation the server performs at runtime, so what the
// editor offers reads as what a user would actually be shown (ACTION_SEVERITY in
// privacyidea.lib.conditional_access.engine is the one ordering behind both). Not scoped by target - an entry for
// an action a target cannot hold simply never matches.
export interface DefaultErrorMessage {
  action_type: ConditionalAccessActionType;
  message: string;
}

// Timed actions paired with the permanent action that writes the same row. Configuring both is redundant: a
// restriction is never weakened, so the permanent one wins whichever order they run in - which is why the timed
// half is both warned about and left out of a composed suggestion. Listed as explicit pairs rather than derived
// from "any timed action plus any permanent one", which would only be equivalent while a stage's actions are
// confined to a single target - true today (_ACTIONS_BY_TARGET on the server), but it would silently mis-flag a
// timed user lock beside a permanent IP block if that ever changes.
export const REDUNDANT_RESTRICTION_PAIRS: readonly (readonly [
  ConditionalAccessActionType,
  ConditionalAccessActionType
])[] = [
  ["LOCK_USER", "PERMANENT_LOCK_USER"],
  ["BLOCK_IP", "PERMANENT_BLOCK_IP"]
];

// Per-target constraints served by /conditionalaccess/targets: the stage actions it allows and the
// count modes it supports (both sorted; the UI treats the first count mode as the default).
export interface TargetConstraints {
  actions: ConditionalAccessActionType[];
  count_modes: CountMode[];
  // Which of this target's actions may appear more than once within one stage, which of them
  // contradict each other there, and which of them a request can ever be told about. Optional so a backend
  // that does not serve them yet - and a spec fixture that omits them - simply yields no rules rather than a
  // type error.
  repeatable_actions?: ConditionalAccessActionType[];
  exclusive_action_groups?: ConditionalAccessActionType[][];
  reporting_actions?: ConditionalAccessActionType[];
  // The registered token types a RESTRICT_TOKEN_TYPES action can name.
  token_types?: string[];
}

export interface ConditionalAccessStageAction {
  id?: number;
  action_type: ConditionalAccessActionType;
  action_value: unknown;
  // When false (default) the action fires once, at its stage's exact threshold;
  // when true it keeps firing while the count stays at or above the threshold.
  retrigger_above_threshold?: boolean;
}

// The actions that state a standing verdict instead of reacting to a failure count. They are the only ones a
// stage may carry at threshold 0, where they then apply to every request the policy covers - mirroring
// DECISION_ACTIONS and _validate_threshold_for_actions in lib/conditional_access/policy.py.
export const STANDING_DECISION_ACTIONS: string[] = ["DENY", "RESTRICT_TOKEN_TYPES"];

export interface ConditionalAccessPolicyStage {
  id?: number;
  name?: string | null;
  // Text shown to the end user when this stage turns a request away. Absent, null or empty
  // means nothing is surfaced, which is the default: a rejection reveals no conditional-access
  // detail unless an admin wrote it here. "{duration}" is replaced with the remaining time;
  // every other brace expression is shown as written.
  error_message?: string | null;
  failure_threshold: number;
  actions: ConditionalAccessStageAction[];
}

// KnownConditionType and KnownConditionOperator list only the values this WebUI has hand-written
// copy for, mirroring ConditionType / ConditionOperator in the backend's conditions registry.
// They do not type values read off the wire: that registry is open by design, the editor builds its
// rows from /conditiontypes, and an unrecognized value is simply handled by the UI rather than
// rejected as a type error, so condition_type and operator stay plain strings below.
// Their real job is keeping the WebUI's own copy tables complete: a Record keyed on these types
// turns a missing or mistyped copy entry into a compile error instead of a silent gap.
export type KnownConditionType = "USER_REALM" | "USER_ROLE" | "ENDPOINT" | "TOKEN_TYPE" | "USER_TOKEN_TYPE";
export type KnownConditionOperator = "IN" | "NOT_IN";

// One comparison a condition type permits, with the label the backend has already translated.
export interface ConditionOperatorMeta {
  name: string;
  label: string;
}

// Per condition type, /conditionalaccess/conditiontypes serves its translated label, the operators
// it permits and the values valid right now (null when the value space cannot be enumerated).
// "choices" is resolved server-side on every request, so a realm deleted since the last load shows
// up as unknown rather than staying selectable.
export interface ConditionTypeMeta {
  label: string;
  operators: ConditionOperatorMeta[];
  choices: string[] | null;
}

// One restriction on which requests a policy applies to; all of a policy's conditions must hold
// (AND), and a policy with no conditions applies to every request.
// The backend rejects an empty "value" list, so "no restriction on this type" is expressed by
// omitting the condition, not by sending an empty one.
export interface ConditionalAccessPolicyCondition {
  condition_type: string;
  operator: string;
  value: string[];
}

// Values a condition references that are no longer valid (e.g. a deleted realm), grouped by
// condition type so the editor can show the message under the right control.
export interface StaleConditionValues {
  condition_type: string;
  values: string[];
}

export interface ConditionalAccessPolicy {
  id: number;
  name: string;
  time_window_seconds: number;
  enabled: boolean;
  dry_run: boolean;
  priority: number;
  target: ConditionalAccessTarget;
  count_mode: CountMode;
  // Whether a completed login clears this policy's counted events, so the thresholds apply to consecutive
  // failures since that login. Only a "user" target resets: a "source_ip" policy aggregates a signal across
  // accounts and never does, and the pre-auth allow/deny decision never does either.
  reset_on_success: boolean;
  // The instant this policy's current enforcement episode starts counting (see
  // update_conditional_access_policy); null if it counts its full time window. Read-only - written
  // only as a side effect of turning dry_run off, to now or to null per reset_counters_on_enforce.
  // Optional because a template's "policy" is a create payload, not a stored row, and never
  // carries one.
  enforced_since?: string | null;
  counter_types_to_track: AuthEventType[];
  stages: ConditionalAccessPolicyStage[];
  // Which requests the policy applies to. Optional: a policy with no restriction simply omits this
  // key (as the shipped templates do), so an editor with nothing selected must also omit it from
  // the payload rather than send an empty list.
  conditions?: ConditionalAccessPolicyCondition[];
}

// The shape sent to create/update; id is present (and ignored server-side) only on update.
// priority is number | null because a new policy starts with none, forcing the admin to pick a
// deliberate, unique value - the backend requires it and returns 400 otherwise.
export type ConditionalAccessPolicySaveParams = Omit<ConditionalAccessPolicy, "id" | "priority"> & {
  id?: number;
  priority: number | null;
  // Whether to reset the failure counters when this save turns dry_run off; only meaningful then, and
  // defaults server-side to true (see update_conditional_access_policy). Omitted rather than sent as
  // true so a create/no-op save never carries a flag that has nothing to do with it.
  reset_counters_on_enforce?: boolean;
};

// What a shipped template carries: a create payload without priority, which the catalog omits so
// the admin picks a unique one. Optional, not just nullable, because the key is absent from the
// response altogether.
export type ConditionalAccessPolicyTemplateParams = Omit<
  ConditionalAccessPolicySaveParams,
  "priority" | "reset_on_success"
> & {
  priority?: number | null;
  // Optional so a template that states no choice still type-checks; every shipped template does state one,
  // because the value decides what its thresholds mean.
  reset_on_success?: boolean;
};

// A ready-made policy the backend ships (GET /conditionalaccess/template); "policy"
// is a full create payload a client prefills, edits and POSTs as a normal policy.
export interface ConditionalAccessPolicyTemplate {
  key: string;
  description: string;
  policy: ConditionalAccessPolicyTemplateParams;
}

// The duration an action_value carries, in seconds, or null when it carries none the backend would accept.
// Mirrors privacyidea.lib.conditional_access.engine.parse_lock_duration_seconds: a bare number, a numeric
// string, or an object with duration_seconds (duration is the alias). The editor itself writes a bare number;
// the other shapes reach the WebUI from policies written through the API.
export function parseActionDurationSeconds(actionValue: unknown): number | null {
  let raw = actionValue;
  if (raw && typeof raw === "object" && !Array.isArray(raw)) {
    const record = raw as Record<string, unknown>;
    raw = "duration_seconds" in record ? record["duration_seconds"] : record["duration"];
  }
  if (typeof raw === "boolean") {
    return null;
  }
  let seconds: unknown = raw;
  if (typeof seconds === "string") {
    const trimmed = seconds.trim();
    // Matches int(...): only a plain integer literal, not "600.5" or "600abc" - the backend rejects
    // both, so accepting them here would let Save look valid and then 400.
    if (!/^-?[0-9]+$/.test(trimmed)) {
      return null;
    }
    seconds = Number.parseInt(trimmed, 10);
  }
  return typeof seconds === "number" && Number.isFinite(seconds) && seconds > 0 ? Math.trunc(seconds) : null;
}

// What is wrong with this action's action_value, or null when the backend would accept it. It is the
// client-side half of the per-action contract validated in
// privacyidea.lib.conditional_access.policy._ACTION_VALUE_VALIDATORS, so the editor can say what is
// missing next to the field instead of surfacing a 400 after the round-trip.
export function actionValueError(action: ConditionalAccessStageAction): string | null {
  const value = action.action_value;
  switch (action.action_type) {
    case "LOCK_USER":
    case "BLOCK_IP":
      return parseActionDurationSeconds(value) === null
        ? $localize`:@@conditionalAccess.enterHowLongRestriction:Enter how long the restriction lasts; without a duration this action never runs.`
        : null;
    case "EMAIL_ADMIN":
    case "EMAIL_USER": {
      const email =
        value && typeof value === "object" && !Array.isArray(value) ? (value as Record<string, unknown>) : {};
      const missing = ["subject", "body"].filter((key) => !String(email[key] ?? "").trim());
      return missing.length > 0
        ? $localize`:@@conditionalAccess.fillSubjectBodyWithout:Fill in the subject and body; without them no email is sent.`
        : null;
    }
    case "WEBHOOK": {
      // Unlike the email actions' smtp_identifier, this one is required: without it the action names no
      // endpoint at all, so it could only ever be skipped (_validate_webhook_action_value on the server).
      const webhook =
        value && typeof value === "object" && !Array.isArray(value) ? (value as Record<string, unknown>) : {};
      return String(webhook["webhook"] ?? "").trim()
        ? null
        : $localize`:@@conditionalAccess.pickWebhookToFire:Pick the webhook to fire; without one this action never runs.`;
    }
    case "RESTRICT_TOKEN_TYPES": {
      // Mirrors _validate_token_restriction_action_value on the server.
      const restriction =
        value && typeof value === "object" && !Array.isArray(value) ? (value as Record<string, unknown>) : {};
      const tokenTypes = restriction["token_types"];
      return Array.isArray(tokenTypes) && tokenTypes.length > 0
        ? null
        : $localize`:@@conditionalAccess.selectAtLeastOneTokenType:Select at least one token type.`;
    }
    default:
      // The PERMANENT_* restrictions and the DENY decision never read a value, and the backend rejects
      // one rather than ignoring it: a duration on a permanent lock reads as an expiry that never comes.
      return value == null
        ? null
        : $localize`:@@conditionalAccess.actionTakesNoValue:This action takes no value. Clear it before saving.`;
  }
}

export const EMPTY_CONDITIONAL_ACCESS_POLICY: ConditionalAccessPolicySaveParams = {
  name: "",
  time_window_seconds: 600,
  enabled: true,
  dry_run: false,
  enforced_since: null,
  priority: null,
  target: "user",
  count_mode: "PER_REQUEST",
  reset_on_success: true,
  counter_types_to_track: [],
  stages: []
};

export interface ConditionalAccessPolicyServiceInterface {
  readonly policiesResource: HttpResourceRef<PiResponse<ConditionalAccessPolicy[]> | undefined>;
  readonly policies: Signal<ConditionalAccessPolicy[]>;
  readonly eventTypesResource: HttpResourceRef<PiResponse<string[]> | undefined>;
  readonly eventTypes: Signal<AuthEventType[]>;
  readonly actionTypesResource: HttpResourceRef<PiResponse<string[]> | undefined>;
  readonly actionTypes: Signal<ConditionalAccessActionType[]>;
  readonly targetsResource: HttpResourceRef<PiResponse<Record<string, TargetConstraints>> | undefined>;
  readonly actionsByTarget: Signal<Record<ConditionalAccessTarget, ConditionalAccessActionType[]>>;
  readonly repeatableActionsByTarget: Signal<Record<ConditionalAccessTarget, ConditionalAccessActionType[]>>;
  readonly exclusiveGroupsByTarget: Signal<Record<ConditionalAccessTarget, ConditionalAccessActionType[][]>>;
  readonly reportingActionsByTarget: Signal<Record<ConditionalAccessTarget, ConditionalAccessActionType[]>>;
  readonly countModesByTarget: Signal<Record<ConditionalAccessTarget, CountMode[]>>;
  readonly defaultErrorMessagesResource: HttpResourceRef<PiResponse<DefaultErrorMessage[]> | undefined>;
  readonly defaultErrorMessages: Signal<DefaultErrorMessage[]>;
  readonly targets: Signal<ConditionalAccessTarget[]>;
  readonly tokenTypes: Signal<string[]>;
  readonly templatesResource: HttpResourceRef<PiResponse<ConditionalAccessPolicyTemplate[]> | undefined>;
  readonly templates: Signal<ConditionalAccessPolicyTemplate[]>;
  readonly conditionTypesResource: HttpResourceRef<PiResponse<Record<string, ConditionTypeMeta>> | undefined>;
  readonly conditionTypes: Signal<Record<string, ConditionTypeMeta>>;

  actionsForTarget(target: ConditionalAccessTarget): ConditionalAccessActionType[];

  countModesForTarget(target: ConditionalAccessTarget): CountMode[];

  unavailableActionTypes(
    actions: ConditionalAccessStageAction[],
    target: ConditionalAccessTarget,
    exceptIndex?: number
  ): Set<ConditionalAccessActionType>;

  actionConflict(
    actions: ConditionalAccessStageAction[],
    index: number,
    target: ConditionalAccessTarget
  ): "duplicate" | "exclusive" | null;

  getPolicies(): Observable<PiResponse<ConditionalAccessPolicy[]>>;

  operatorsForConditionType(conditionType: string): ConditionOperatorMeta[];

  choicesForConditionType(conditionType: string): string[] | null;

  staleConditionValues(conditions: ConditionalAccessPolicyCondition[] | undefined): StaleConditionValues[];

  savePolicy(policy: ConditionalAccessPolicySaveParams): Promise<number | undefined>;

  deletePolicy(id: number): Promise<void>;

  deleteWithConfirmDialog(policy: { id: number; name: string }): Promise<void>;

  deleteSelectedWithConfirmDialog(policies: { id: number; name: string }[]): Promise<boolean>;

  reorderPolicies(policyIds: number[], expectedPriorities?: number[]): Promise<boolean>;

  enablePolicy(id: number): Promise<void>;

  disablePolicy(id: number): Promise<void>;

  setDryRun(id: number, dryRun: boolean, resetCountersOnEnforce?: boolean): Promise<void>;
}

@Injectable()
export class ConditionalAccessPolicyService implements ConditionalAccessPolicyServiceInterface {
  private readonly authService: AuthServiceInterface = inject(AuthService);
  private readonly contentService: ContentServiceInterface = inject(ContentService);
  private readonly dialogService: DialogServiceInterface = inject(DialogService);
  private readonly notificationService: NotificationServiceInterface = inject(NotificationService);
  private readonly http = inject(HttpClient);

  readonly baseUrl = environment.proxyUrl + "/conditionalaccess/policy";
  readonly eventTypesUrl = environment.proxyUrl + "/conditionalaccess/eventtypes";
  readonly actionTypesUrl = environment.proxyUrl + "/conditionalaccess/actiontypes";
  readonly targetsUrl = environment.proxyUrl + "/conditionalaccess/targets";
  readonly templatesUrl = environment.proxyUrl + "/conditionalaccess/template";
  readonly conditionTypesUrl = environment.proxyUrl + "/conditionalaccess/conditiontypes";
  readonly defaultErrorMessagesUrl = environment.proxyUrl + "/conditionalaccess/defaulterrormessages";

  // Routes that read the conditional-access configuration: its own pages, and the authentication log's
  // Conditional access filter, which needs the real policy names and action types rather than a hardcoded list.
  private readonly onRouteUsingPolicies = computed(
    () => this.contentService.onConditionalAccess() || this.contentService.onAuthenticationLog()
  );

  readonly policiesResource = httpResource<PiResponse<ConditionalAccessPolicy[]>>(() => {
    if (!this.authService.actionAllowed("conditional_access_policy_read")) {
      return undefined;
    }
    if (!this.onRouteUsingPolicies()) {
      return undefined;
    }
    return {
      url: this.baseUrl,
      method: "GET",
      headers: this.authService.getHeaders()
    };
  });

  readonly policies: Signal<ConditionalAccessPolicy[]> = computed(() => {
    if (this.policiesResource.hasValue()) {
      return this.policiesResource.value()?.result?.value ?? [];
    }
    return [];
  });

  // Trackable event types and stage action types are served by the backend, the authoritative enum
  // source, so the editor's selects cover newly added types without a WebUI change.
  readonly eventTypesResource = httpResource<PiResponse<string[]>>(() => {
    if (
      !this.authService.actionAllowed("conditional_access_policy_read") ||
      !this.contentService.onConditionalAccess()
    ) {
      return undefined;
    }
    return {
      url: this.eventTypesUrl,
      method: "GET",
      headers: this.authService.getHeaders()
    };
  });

  readonly eventTypes: Signal<AuthEventType[]> = computed(
    () => (this.eventTypesResource.value()?.result?.value ?? []) as AuthEventType[]
  );

  readonly actionTypesResource = httpResource<PiResponse<string[]>>(() => {
    if (!this.authService.actionAllowed("conditional_access_policy_read") || !this.onRouteUsingPolicies()) {
      return undefined;
    }
    return {
      url: this.actionTypesUrl,
      method: "GET",
      headers: this.authService.getHeaders()
    };
  });

  readonly actionTypes: Signal<ConditionalAccessActionType[]> = computed(
    () => (this.actionTypesResource.value()?.result?.value ?? []) as ConditionalAccessActionType[]
  );

  // The targets and, per target, the constraints it allows: permitted actions and supported count
  // modes (see the TargetConstraints shape).
  readonly targetsResource = httpResource<PiResponse<Record<string, TargetConstraints>>>(() => {
    if (
      !this.authService.actionAllowed("conditional_access_policy_read") ||
      !this.contentService.onConditionalAccess()
    ) {
      return undefined;
    }
    return {
      url: this.targetsUrl,
      method: "GET",
      headers: this.authService.getHeaders()
    };
  });

  private readonly targetConstraints: Signal<Record<ConditionalAccessTarget, TargetConstraints>> = computed(
    () => (this.targetsResource.value()?.result?.value ?? {}) as Record<ConditionalAccessTarget, TargetConstraints>
  );

  readonly actionsByTarget: Signal<Record<ConditionalAccessTarget, ConditionalAccessActionType[]>> = computed(
    () =>
      Object.fromEntries(
        Object.entries(this.targetConstraints()).map(([target, entry]) => [target, entry.actions])
      ) as Record<ConditionalAccessTarget, ConditionalAccessActionType[]>
  );

  readonly repeatableActionsByTarget: Signal<Record<ConditionalAccessTarget, ConditionalAccessActionType[]>> = computed(
    () =>
      Object.fromEntries(
        Object.entries(this.targetConstraints()).map(([target, entry]) => [target, entry.repeatable_actions ?? []])
      ) as Record<ConditionalAccessTarget, ConditionalAccessActionType[]>
  );

  readonly exclusiveGroupsByTarget: Signal<Record<ConditionalAccessTarget, ConditionalAccessActionType[][]>> = computed(
    () =>
      Object.fromEntries(
        Object.entries(this.targetConstraints()).map(([target, entry]) => [target, entry.exclusive_action_groups ?? []])
      ) as Record<ConditionalAccessTarget, ConditionalAccessActionType[][]>
  );

  // Which of a target's actions a request can ever be told about: a restriction in force, or a denial. Served
  // rather than derived from the suggested wording, because "has a default sentence" is a different question
  // from "can report at all" - see get_target_constraints in lib/conditional_access/policy.py.
  readonly reportingActionsByTarget: Signal<Record<ConditionalAccessTarget, ConditionalAccessActionType[]>> = computed(
    () =>
      Object.fromEntries(
        Object.entries(this.targetConstraints()).map(([target, entry]) => [target, entry.reporting_actions ?? []])
      ) as Record<ConditionalAccessTarget, ConditionalAccessActionType[]>
  );

  readonly countModesByTarget: Signal<Record<ConditionalAccessTarget, CountMode[]>> = computed(
    () =>
      Object.fromEntries(
        Object.entries(this.targetConstraints()).map(([target, entry]) => [target, entry.count_modes])
      ) as Record<ConditionalAccessTarget, CountMode[]>
  );

  // Suggested error-message wording per stage action, most severe first. Fetched rather than hard-coded so the
  // suggestions stay translated by the server and in step with the actions the engine actually supports.
  readonly defaultErrorMessagesResource = httpResource<PiResponse<DefaultErrorMessage[]>>(() => {
    if (
      !this.authService.actionAllowed("conditional_access_policy_read") ||
      !this.contentService.onConditionalAccess()
    ) {
      return undefined;
    }
    return {
      url: this.defaultErrorMessagesUrl,
      method: "GET",
      headers: this.authService.getHeaders()
    };
  });

  readonly defaultErrorMessages: Signal<DefaultErrorMessage[]> = computed(
    () => this.defaultErrorMessagesResource.value()?.result?.value ?? []
  );

  readonly targets: Signal<ConditionalAccessTarget[]> = computed(
    () => Object.keys(this.targetConstraints()) as ConditionalAccessTarget[]
  );

  // The registered token types, the same for every target.
  readonly tokenTypes: Signal<string[]> = computed(() => [
    ...new Set(Object.values(this.targetConstraints()).flatMap((entry) => entry.token_types ?? []))
  ]);

  readonly templatesResource = httpResource<PiResponse<ConditionalAccessPolicyTemplate[]>>(() => {
    if (
      !this.authService.actionAllowed("conditional_access_policy_read") ||
      !this.contentService.onConditionalAccess()
    ) {
      return undefined;
    }
    return {
      url: this.templatesUrl,
      method: "GET",
      headers: this.authService.getHeaders()
    };
  });

  readonly templates: Signal<ConditionalAccessPolicyTemplate[]> = computed(
    () => this.templatesResource.value()?.result?.value ?? []
  );

  // The condition vocabulary: per condition type its label, its operators and the values valid
  // right now. Fetched rather than hard-coded because realms are created and deleted, and a stale
  // selection list would invite a condition that can never match.
  readonly conditionTypesResource = httpResource<PiResponse<Record<string, ConditionTypeMeta>>>(() => {
    if (
      !this.authService.actionAllowed("conditional_access_policy_read") ||
      !this.contentService.onConditionalAccess()
    ) {
      return undefined;
    }
    return {
      url: this.conditionTypesUrl,
      method: "GET",
      headers: this.authService.getHeaders()
    };
  });

  readonly conditionTypes: Signal<Record<string, ConditionTypeMeta>> = computed(
    () => this.conditionTypesResource.value()?.result?.value ?? {}
  );

  // Actions allowed for a target; falls back to the full list until /targets loads,
  // so the select is never empty on first paint.
  actionsForTarget(target: ConditionalAccessTarget): ConditionalAccessActionType[] {
    return this.actionsByTarget()[target] ?? this.actionTypes();
  }

  countModesForTarget(target: ConditionalAccessTarget): CountMode[] {
    return this.countModesByTarget()[target] ?? [];
  }

  // The action types that may not be added to a stage already holding `actions`: every non-repeatable type
  // already present, plus every type mutually exclusive with one that is present. `exceptIndex` leaves one
  // action out of the judgement, so the type an action already carries is never reported against itself.
  //
  // Empty while /targets has not answered: with no rules served, nothing can be judged unavailable, and
  // guessing would put the rule in a second place (the backend enforces it either way).
  unavailableActionTypes(
    actions: ConditionalAccessStageAction[],
    target: ConditionalAccessTarget,
    exceptIndex?: number
  ): Set<ConditionalAccessActionType> {
    const repeatable = new Set(this.repeatableActionsByTarget()[target] ?? []);
    const groups = this.exclusiveGroupsByTarget()[target] ?? [];
    const unavailable = new Set<ConditionalAccessActionType>();
    if (repeatable.size === 0 && groups.length === 0) {
      return unavailable;
    }
    const present = actions.filter((_, index) => index !== exceptIndex).map((action) => action.action_type);
    for (const actionType of present) {
      if (!repeatable.has(actionType)) {
        unavailable.add(actionType);
      }
      for (const group of groups) {
        if (group.includes(actionType)) {
          group.forEach((member) => unavailable.add(member));
        }
      }
    }
    return unavailable;
  }

  // Why the action at `index` cannot stand next to the ones before it, or null when it can. Only the later
  // action of a colliding pair is reported, so one collision flags one action rather than both.
  actionConflict(
    actions: ConditionalAccessStageAction[],
    index: number,
    target: ConditionalAccessTarget
  ): "duplicate" | "exclusive" | null {
    const action = actions[index];
    if (!action) {
      return null;
    }
    const repeatable = new Set(this.repeatableActionsByTarget()[target] ?? []);
    const groups = this.exclusiveGroupsByTarget()[target] ?? [];
    if (repeatable.size === 0 && groups.length === 0) {
      return null;
    }
    const earlier = actions.slice(0, index).map((other) => other.action_type);
    if (!repeatable.has(action.action_type) && earlier.includes(action.action_type)) {
      return "duplicate";
    }
    const conflicting = groups.some(
      (group) =>
        group.includes(action.action_type) &&
        earlier.some((type) => type !== action.action_type && group.includes(type))
    );
    return conflicting ? "exclusive" : null;
  }

  // One-off read of the policy list for callers outside the conditional-access page, where policiesResource
  // deliberately does not fetch (e.g. the dashboard widget, which caches the response itself).
  getPolicies(): Observable<PiResponse<ConditionalAccessPolicy[]>> {
    return this.http.get<PiResponse<ConditionalAccessPolicy[]>>(this.baseUrl, {
      headers: this.authService.getHeaders()
    });
  }

  // Operators a condition type permits, with translated labels; empty until /conditiontypes loads,
  // when the editor falls back to its own labels so the control is never blank.
  operatorsForConditionType(conditionType: string): ConditionOperatorMeta[] {
    return this.conditionTypes()[conditionType]?.operators ?? [];
  }

  // Values currently valid for a condition type; null means "not enumerable" - either the type has
  // a genuinely open value space, or /conditiontypes has not loaded yet.
  // Both cases are treated the same on purpose: nothing can be judged stale without a vocabulary to
  // judge it against.
  choicesForConditionType(conditionType: string): string[] | null {
    return this.conditionTypes()[conditionType]?.choices ?? null;
  }

  // Condition values that are no longer valid, e.g. a realm deleted after the policy was written.
  // These matter because the backend rejects them on write (_validate_condition_value), so the
  // policy cannot be saved until they are resolved, and because a condition naming a value that no
  // longer exists silently stops doing what it was written to do.
  staleConditionValues(conditions: ConditionalAccessPolicyCondition[] | undefined): StaleConditionValues[] {
    return (conditions ?? [])
      .map((condition) => {
        const choices = this.choicesForConditionType(condition.condition_type);
        return {
          condition_type: condition.condition_type,
          values: choices === null ? [] : condition.value.filter((value) => !choices.includes(value))
        };
      })
      .filter((stale) => stale.values.length > 0);
  }

  constructor() {
    effect(() => {
      this.notificationService.handleResourceError(this.policiesResource.error(), "conditional-access policies");
    });
  }

  async savePolicy(policy: ConditionalAccessPolicySaveParams): Promise<number | undefined> {
    const headers = this.authService.getHeaders();
    const isUpdate = policy.id != null;
    const request = isUpdate
      ? this.http.patch<PiResponse<number>>(`${this.baseUrl}/${policy.id}`, policy, { headers })
      : this.http.post<PiResponse<number>>(this.baseUrl, policy, { headers });

    try {
      const response = await lastValueFrom(request);
      this.notificationService.success(
        isUpdate
          ? $localize`:@@conditionalAccess.successfullyUpdatedConditionalAccess:Successfully updated conditional-access policy.`
          : $localize`:@@conditionalAccess.successfullyCreatedConditionalAccess:Successfully created conditional-access policy.`
      );
      this.policiesResource.reload();
      return response?.result?.value;
    } catch (error) {
      const httpError = error as HttpErrorResponse;
      const body = httpError.error as PiResponse<number> | undefined;
      const message = body?.result?.error?.message || "";
      this.notificationService.error(
        $localize`:@@conditionalAccess.failedSaveConditionalAccess:Failed to save conditional-access policy. ` + message
      );
      return undefined;
    }
  }

  async deletePolicy(id: number): Promise<void> {
    const headers = this.authService.getHeaders();
    const request = this.http.delete<PiResponse<number>>(`${this.baseUrl}/${id}`, { headers });

    try {
      await lastValueFrom(request);
      this.notificationService.success(
        $localize`:@@conditionalAccess.successfullyDeletedConditionalAccess:Successfully deleted conditional-access policy.`
      );
      this.policiesResource.reload();
    } catch (error) {
      const httpError = error as HttpErrorResponse;
      const body = httpError.error as PiResponse<number> | undefined;
      const message = body?.result?.error?.message || "";
      this.notificationService.error(
        $localize`:@@conditionalAccess.failedDeleteConditionalAccess:Failed to delete conditional-access policy. ` +
          message
      );
    }
  }

  async deleteWithConfirmDialog(policy: { id: number; name: string }): Promise<void> {
    const confirmed = await this.dialogService.confirm({
      title: $localize`:@@conditionalAccess.deleteConditionalAccessPolicy:Delete Conditional-Access Policy`,
      message: $localize`:@@conditionalAccess.doYouReallyWant2:Do you really want to delete the policy "${policy.name}"?`,
      confirmButtonText: $localize`:@@common.delete:Delete`
    });
    if (!confirmed) {
      return;
    }
    await this.deletePolicy(policy.id);
  }

  async deleteSelectedWithConfirmDialog(policies: { id: number; name: string }[]): Promise<boolean> {
    if (policies.length === 0) {
      return false;
    }
    const confirmed = await this.dialogService.confirm({
      title: $localize`:@@conditionalAccess.deleteConditionalAccessPolicies:Delete Conditional-Access Policies`,
      message: $localize`:@@conditionalAccess.doYouReallyWant:Do you really want to delete ${policies.length} selected policies?`,
      confirmButtonText: $localize`:@@common.delete:Delete`
    });
    if (!confirmed) {
      return false;
    }
    const headers = this.authService.getHeaders();
    try {
      await Promise.all(
        policies.map((policy) =>
          lastValueFrom(this.http.delete<PiResponse<number>>(`${this.baseUrl}/${policy.id}`, { headers }))
        )
      );
      this.notificationService.success(
        $localize`:@@conditionalAccess.successfullyDeletedConditionalAccess2:Successfully deleted ${policies.length} conditional-access policies.`
      );
      this.policiesResource.reload();
      return true;
    } catch (error) {
      const httpError = error as HttpErrorResponse;
      const body = httpError.error as PiResponse<number> | undefined;
      const message = body?.result?.error?.message || "";
      this.notificationService.error(
        $localize`:@@conditionalAccess.failedDeleteConditionalAccess2:Failed to delete conditional-access policies. ` +
          message
      );
      this.policiesResource.reload();
      return false;
    }
  }

  // Send the one flag rather than the whole policy: the backend validates only the fields it is
  // given, so a policy carrying a value that is no longer valid - a deleted realm in a condition,
  // say - can still be switched on and off instead of being frozen until it is repaired. It also
  // cannot overwrite another admin's concurrent edit of the fields this toggle does not touch.
  private async patchFlag(
    id: number,
    flag: { enabled: boolean } | { dry_run: boolean; reset_counters_on_enforce?: boolean },
    errorMessage: string
  ) {
    const headers = this.authService.getHeaders();
    try {
      await lastValueFrom(this.http.patch(`${this.baseUrl}/${id}`, flag, { headers }));
    } catch {
      this.notificationService.error(errorMessage);
    }
    this.policiesResource.reload();
  }

  async enablePolicy(id: number): Promise<void> {
    await this.patchFlag(
      id,
      { enabled: true },
      $localize`:@@conditionalAccess.failedEnableConditionalAccess:Failed to enable conditional-access policy.`
    );
  }

  async disablePolicy(id: number): Promise<void> {
    await this.patchFlag(
      id,
      { enabled: false },
      $localize`:@@conditionalAccess.failedDisableConditionalAccess:Failed to disable conditional-access policy.`
    );
  }

  async setDryRun(id: number, dryRun: boolean, resetCountersOnEnforce?: boolean): Promise<void> {
    await this.patchFlag(
      id,
      dryRun ? { dry_run: dryRun } : { dry_run: dryRun, reset_counters_on_enforce: resetCountersOnEnforce },
      dryRun
        ? $localize`:@@conditionalAccess.failedSwitchConditionalAccess:Failed to switch the conditional-access policy to dry-run mode.`
        : $localize`:@@conditionalAccess.failedSwitchConditionalAccess2:Failed to switch the conditional-access policy to enforcing mode.`
    );
  }

  // Rearranges the evaluation order: the listed policies take over the priority values this same
  // set already holds, in the given order, so a single swap only needs to send two ids (see
  // reorder_conditional_access_policies() for the invariant).
  // expectedPriorities asserts what each policy held when the caller read it, so a concurrent
  // rearrangement 409s instead of silently overwriting another admin's change; it covers only the
  // submitted policies, so two admins reordering different parts of the list do not conflict.
  async reorderPolicies(policyIds: number[], expectedPriorities?: number[]): Promise<boolean> {
    const headers = this.authService.getHeaders();
    try {
      await lastValueFrom(
        this.http.put<PiResponse<boolean>>(
          `${this.baseUrl}/order`,
          { policy_ids: policyIds, ...(expectedPriorities ? { expected_priorities: expectedPriorities } : {}) },
          { headers }
        )
      );
      this.notificationService.success(
        $localize`:@@conditionalAccess.successfullySavedNewConditional:Successfully saved the new conditional-access policy order.`
      );
      this.policiesResource.reload();
      return true;
    } catch (error) {
      const httpError = error as HttpErrorResponse;
      const body = httpError.error as PiResponse<boolean> | undefined;
      const message = body?.result?.error?.message || "";
      // The API reports the 409 conflict but gives no user-facing advice, so this client supplies
      // the wording itself, keyed off the status code. The reload below is what makes "refreshed"
      // true in that message; the edit page then re-seeds its draft from the reloaded list (see the
      // reseed effect in ConditionalAccessComponent).
      this.notificationService.error(
        httpError.status === 409
          ? $localize`:@@conditionalAccess.someoneElseChangedPriorities:Someone else changed priorities while you were rearranging them. The list has been refreshed - please redo your changes. `
          : $localize`:@@conditionalAccess.failedReorderConditionalAccess:Failed to reorder conditional-access policies. ` +
              message
      );
      this.policiesResource.reload();
      return false;
    }
  }
}
