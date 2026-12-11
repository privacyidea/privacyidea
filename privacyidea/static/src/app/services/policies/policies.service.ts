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
import { computed, inject, Injectable, linkedSignal, Signal } from "@angular/core";
import { PiResponse } from "@app/app.component";
import { environment } from "@env/environment";
import { AuthService, AuthServiceInterface } from "@services/auth/auth.service";
import { ContentService, ContentServiceInterface } from "@services/content/content.service";
import { NotificationService, NotificationServiceInterface } from "@services/notification/notification.service";
import { splitMarkupSegments } from "@utils/markup.utils";
import { reloadOnNavigation } from "@utils/reload-on-navigation.utils";
import { lastValueFrom, Observable } from "rxjs";

export type ActionType = "bool" | "int" | "str" | "text";

export interface PolicyActionDetail<T extends string | number | boolean = string | number | boolean> {
  desc: string;
  type: ActionType;
  multiple?: boolean;
  group?: string;
  mainmenu?: string[];
  value?: T[];
}

export type ScopedPolicyActions = Record<string, Record<string, PolicyActionDetail>>;

export type PolicyActionGroups = Record<string, Record<string, Record<string, PolicyActionDetail>>>;

export type PoliciesList = PolicyDetail[];

export function policyActionMatchesFilter(
  actionName: string,
  detail: PolicyActionDetail | undefined,
  filter: string
): boolean {
  const searchTerm = filter.toLowerCase().trim();
  if (!searchTerm) return true;
  if (actionName.toLowerCase().includes(searchTerm)) return true;
  // Searched per text part of the description, which is exactly what the highlight pipe can mark,
  // so an action in the list always shows the user why it is there.
  return splitMarkupSegments(detail?.desc ?? "").some(
    (segment) => !segment.isMarkup && segment.text.toLowerCase().includes(searchTerm)
  );
}

/**
 * The server stores all actions of a policy as one comma-joined string and splits it at every comma not
 * preceded by a backslash, so such a comma in a value would turn the rest of the value into separate actions.
 */
export function hasUnescapedComma(value: unknown): boolean {
  return typeof value === "string" && /(?<!\\),/.test(value);
}

/**
 * The message actions in which the server turns `\,` back into a comma (the `replace(r"\,", ",")` calls in
 * tokenclass.py, emailtoken.py, smstoken.py, indexedsecrettoken.py and pushtoken.py). Every other action keeps
 * the backslash in its value.
 */
export const COMMA_UNESCAPING_ACTIONS: ReadonlySet<string> = new Set([
  "challenge_text",
  "email_challenge_text",
  "emailsubject",
  "emailtext",
  "indexedsecret_challenge_text",
  "push_challenge_text",
  "sms_challenge_text",
  "smstext"
]);

/**
 * Whether `name` collides with one of `policies`, ignoring case. `ownName` is the current name of the policy
 * being edited: it never collides with itself, and neither does a name that is left unchanged. A missing name
 * (e.g. from a policy template without one) collides with nothing.
 */
export function policyNameCollides(policies: PolicyDetail[], name: string, ownName?: string | null): boolean {
  if (!name || name === ownName) return false;
  // MySQL and MariaDB compare policy names without regard to case, so the server treats "Helpdesk" as the
  // existing policy "helpdesk" and replaces it.
  const folded = name.toLowerCase();
  return policies.some((p) => p.name !== ownName && p.name.toLowerCase() === folded);
}

/**
 * Whether the policy has check_all_resolvers set without naming a resolver. The server matches such a policy for no
 * user, so it must not be saved.
 */
export function checkAllResolversWithoutResolver(policy: Partial<PolicyDetail>): boolean {
  return !!policy.check_all_resolvers && !policy.resolver?.length;
}

/**
 * Whether `value` is acceptable for `action`, judged by the action's type: a bool is `true` or `false`, an int is
 * an integer, a str or text is not blank.
 */
export function policyActionValueIsValid(action: PolicyActionDetail, value: string | number | boolean): boolean {
  if (!action) return false;
  const actionType = action.type;
  if (!actionType) return false;
  if (actionType === "bool" && typeof value === "boolean") return true;
  if (actionType === "int" && typeof value === "number") return Number.isInteger(value);
  if (typeof value !== "string") return false;
  if (hasUnescapedComma(value)) return false;

  if (actionType === "bool") {
    return value.toLowerCase() === "true" || value.toLowerCase() === "false";
  } else if (actionType === "int") {
    return value.trim().length > 0 && !isNaN(Number(value)) && Number.isInteger(Number(value));
  } else if (actionType === "str") {
    return value.trim().length > 0;
  } else if (actionType === "text") {
    return value.trim().length > 0;
  }
  return false;
}

export interface PolicyDetail {
  action: Record<string, string | boolean> | null;
  active: boolean;
  adminrealm: string[];
  adminuser: string[];
  check_all_resolvers: boolean;
  client: string[];
  conditions: AdditionalCondition[];
  description: string | null;
  name: string;
  pinode: string[];
  priority: number;
  realm: string[];
  resolver: string[];
  scope: string;
  time: string;
  user: string[];
  user_agents: string[];
  user_case_insensitive: boolean;
}

export type AdditionalCondition = [
  SectionOptionKey,
  string,
  ComparatorOptionKey,
  string,
  boolean,
  HandleMissingDataOptionKey
];

export type SectionOptionKey =
  | "HTTP Environment"
  | "HTTP Request header"
  | "Request Data"
  | "container"
  | "container_info"
  | "token"
  | "tokeninfo"
  | "userinfo";

export interface SectionOption {
  key: SectionOptionKey;
  label: string;
}

export const SECTION_OPTIONS: SectionOption[] = [
  { key: "HTTP Environment", label: $localize`:@@policy.httpEnvironment:HTTP Environment` },
  { key: "HTTP Request header", label: $localize`:@@policy.httpRequestHeader:HTTP Request Header` },
  { key: "Request Data", label: $localize`:@@policy.requestData:Request Data` },
  { key: "container", label: $localize`:@@common.container:Container` },
  { key: "container_info", label: $localize`:@@policy.containerInfo:Container Info` },
  { key: "token", label: $localize`:@@common.token:Token` },
  { key: "tokeninfo", label: $localize`:@@policy.tokenInfo:Token Info` },
  { key: "userinfo", label: $localize`:@@policy.userInfo:User Info` }
];
// 1. Comparator Options
export type ComparatorOptionKey =
  | "!contains"
  | "!date_within_last"
  | "!equals"
  | "!in"
  | "!matches"
  | "!string_contains"
  | "<"
  | ">"
  | "contains"
  | "date_after"
  | "date_before"
  | "date_within_last"
  | "equals"
  | "in"
  | "matches"
  | "string_contains";

export interface ComparatorOption {
  key: ComparatorOptionKey;
  label: string;
}

export const COMPARATOR_OPTIONS: ComparatorOption[] = [
  { key: "contains", label: $localize`:@@policy.contains:Contains` },
  { key: "!contains", label: $localize`:@@policy.doesNotContain:Does not contain` },
  { key: "equals", label: $localize`:@@policy.equals:Equals` },
  { key: "!equals", label: $localize`:@@policy.doesNotEqual:Does not equal` },
  { key: "matches", label: $localize`:@@policy.matchesRegex:Matches (Regex)` },
  { key: "!matches", label: $localize`:@@policy.doesNotMatchRegex:Does not match (Regex)` },
  { key: "in", label: $localize`:@@policy.in:In` },
  { key: "!in", label: $localize`:@@policy.notIn:Not in` },
  { key: "string_contains", label: $localize`:@@policy.stringContains:String contains` },
  { key: "!string_contains", label: $localize`:@@policy.stringDoesNot:String does not contain` },
  { key: "date_within_last", label: $localize`:@@policy.withinLast:Within last...` },
  { key: "!date_within_last", label: $localize`:@@policy.notWithinLast:Not within last...` },
  { key: "date_after", label: $localize`:@@policy.dateAfter:Date after` },
  { key: "date_before", label: $localize`:@@policy.dateBefore:Date before` },
  { key: "<", label: $localize`:@@policy.lessThan:Less than` },
  { key: ">", label: $localize`:@@policy.greaterThan:Greater than` }
];

// 2. Handle Missing Data Options
export type HandleMissingDataOptionKey = "raise_error" | "condition_is_false" | "condition_is_true";

export interface HandleMissingDataOption {
  key: HandleMissingDataOptionKey;
  label: string;
}

export const HANDLE_MISSING_DATA_OPTIONS: HandleMissingDataOption[] = [
  { key: "raise_error", label: $localize`:@@policy.raiseError:Raise error` },
  { key: "condition_is_false", label: $localize`:@@policy.conditionFalse:Condition is false` },
  { key: "condition_is_true", label: $localize`:@@policy.conditionTrue:Condition is true` }
];

// 3. User Agent Options - the picker entries now come from the shared integration
// catalog (see services/integrations/integrations.service.ts): Integration.policy_value
// is the key, Integration.label is the label.
export interface UserAgentOption {
  key: string;
  label: string;
}


export interface PolicyServiceInterface {
  readonly isEditMode: Signal<boolean>;
  readonly policyActions: Signal<ScopedPolicyActions>;
  readonly allPolicyActionsFlat: Signal<Record<string, PolicyActionDetail>>;
  readonly allPolicyScopes: Signal<string[]>;
  readonly policyActionsByGroup: Signal<PolicyActionGroups>;
  readonly allPolicies: Signal<PolicyDetail[]>;
  allPoliciesResource: HttpResourceRef<PiResponse<PolicyDetail[], unknown> | undefined>;
  policyActionResource: HttpResourceRef<PiResponse<ScopedPolicyActions> | undefined>;

  getEmptyPolicy(): PolicyDetail;

  filteredPolicyActionGroups(alreadyAddedActionNames: string[], filterValue: string): PolicyActionGroups;

  getActionDetail(actionName: string, scope: string): PolicyActionDetail | null;

  getGroupOfAction(actionName: string, scope: string): string | null;

  getScopeOfAction(name: string): string | null;

  canSavePolicy(policy: PolicyDetail): boolean;

  /** Whether `name` collides with a loaded policy; see {@link policyNameCollides}. */
  isPolicyNameTaken(name: string, ownName?: string | null): boolean;

  getDetailsOfAction(actionName: string, scope?: string): PolicyActionDetail | null;

  copyPolicy(oldName: string, newName: string): Promise<PiResponse<Record<string, number>>>;

  createPolicy(policyData: PolicyDetail): Promise<PiResponse<Record<string, number>>>;

  deletePolicy(name: string): Promise<PiResponse<number>>;

  enablePolicy(name: string): Promise<PiResponse<number>>;

  disablePolicy(name: string): Promise<PiResponse<number>>;

  isScopeChangeable(policy: PolicyDetail): boolean;

  getPolicies(): Observable<PiResponse<PolicyDetail[]>>;

  getActionNamesOf(scope?: string, group?: string): string[];

  getActionsOf(scope?: string, group?: string): Record<string, PolicyActionDetail>;

  actionValueIsValid(action: PolicyActionDetail, value: string | number | boolean): boolean;

  saveNewPolicy(newPolicy: PolicyDetail): Promise<boolean>;

  policyHasConditions(policy: PolicyDetail): boolean;

  policyHasAdminConditions(policy: PolicyDetail): boolean;

  policyHasUserConditions(policy: PolicyDetail): boolean;

  policyHasEnvironmentConditions(policy: PolicyDetail): boolean;

  policyHasAdditionalConditions(policy: PolicyDetail): boolean;

  policyHasActions(policy: PolicyDetail): boolean;

  isPolicyEdited(editedPolicy: PolicyDetail, originalPolicy: PolicyDetail): boolean;

  togglePolicyActive(policy: PolicyDetail): void;

  savePolicyEdits(originalPolicyName: string, updatedPolicy: PolicyDetail): Promise<boolean>;
}

@Injectable()
export class PolicyService implements PolicyServiceInterface {
  private readonly contentService: ContentServiceInterface = inject(ContentService);
  private readonly notificationService: NotificationServiceInterface = inject(NotificationService);
  private readonly authService: AuthServiceInterface = inject(AuthService);
  private readonly http = inject(HttpClient);

  readonly policyBaseUrl = environment.proxyUrl + "/policy/";
  readonly isEditMode = linkedSignal({
    source: () => this.contentService.routeUrl(),
    computation: () => false
  });
  /**
   * Filter policy actions by the actionFilter signal and already added actions.
   * @returns {PolicyActionGroups} The filtered policy actions grouped by scope and group.
   */
  // currentActionGroupsFiltered = computed<PolicyActionGroups>(() => {
  //   return this.filteredPolicyActionGroups(this.alreadyAddedActionNames(), this.actionFilter());
  // });

  // A reload in flight clears allPoliciesResource's value before the new response arrives - keep
  // the previous list instead of dropping to empty, now that the table stays mounted through a
  // reload (see TableState.lastKnownCount).
  _allPolicies: Signal<PolicyDetail[]> = linkedSignal({
    source: () => (this.allPoliciesResource.hasValue() ? this.allPoliciesResource.value()?.result?.value : undefined),
    computation: (source, previous) => source ?? previous?.value ?? []
  });

  filteredGroupNamesOf(selectedScope: string, alreadyAddedActionNames: string[], filter: string): string[] {
    const policyActionGroupFiltered = this.filteredPolicyActionGroups(alreadyAddedActionNames, filter)[selectedScope];
    if (!policyActionGroupFiltered) return [];
    return Object.keys(policyActionGroupFiltered);
  }

  readonly policyActionResource = httpResource<PiResponse<ScopedPolicyActions>>(() => {
    if (!this.contentService.onPolicies() || !this.authService.actionAllowed("policyread")) {
      return undefined;
    }

    return {
      url: `${this.policyBaseUrl}defs`,
      method: "GET",
      headers: this.authService.getHeaders()
    };
  });

  getEmptyPolicy(): PolicyDetail {
    return {
      action: null,
      active: true,
      adminrealm: [],
      adminuser: [],
      check_all_resolvers: false,
      client: [],
      conditions: [],
      description: null,
      name: "",
      pinode: [],
      priority: 1,
      realm: [],
      resolver: [],
      scope: "",
      time: "",
      user: [],
      user_agents: [],
      user_case_insensitive: false
    };
  }

  policyActions = computed(() => {
    if (!this.policyActionResource.hasValue()) return {};
    return this.policyActionResource.value()?.result?.value ?? {};
  });
  allPolicyActionsFlat = computed(() => {
    const policyActions = this.policyActions();
    const flat: Record<string, PolicyActionDetail> = {};
    for (const scope in policyActions) {
      const actions = policyActions[scope];
      for (const actionName in actions) {
        flat[actionName] = actions[actionName];
      }
    }
    return flat;
  });
  allPolicyScopes = computed(() => {
    const policyActions = this.policyActions();
    return Object.keys(policyActions);
  });
  policyActionsByGroup = computed<PolicyActionGroups>(() => {
    const policyActions = this.policyActions();
    const grouped: PolicyActionGroups = {};
    for (const scope in policyActions) {
      const actions = policyActions[scope];
      grouped[scope] = {};
      for (const actionName in actions) {
        const action = actions[actionName];
        const group = action.group || "Other";
        if (!grouped[scope][group]) {
          grouped[scope][group] = {};
        }
        grouped[scope][group][actionName] = action;
      }
    }
    return grouped;
  });

  filteredPolicyActionGroups(alreadyAddedActionNames: string[], filterValue: string): PolicyActionGroups {
    // Also filter out already added actions
    if (!filterValue && alreadyAddedActionNames.length === 0) {
      return this.policyActionsByGroup();
    }
    if (!this.policyActionResource.hasValue()) return {};
    const policyActions = this.policyActionResource.value()?.result?.value;
    if (!policyActions) return {};
    const grouped: PolicyActionGroups = {};
    filterValue = filterValue.toLowerCase();
    for (const scope in policyActions) {
      const actions = policyActions[scope];
      grouped[scope] = {};
      for (const actionName in actions) {
        if (alreadyAddedActionNames.includes(actionName)) {
          continue;
        }
        const action = actions[actionName];
        if (!policyActionMatchesFilter(actionName, action, filterValue)) {
          continue;
        }
        const group = action.group || "Other";
        if (!grouped[scope][group]) {
          grouped[scope][group] = {};
        }
        grouped[scope][group][actionName] = action;
      }
    }
    return grouped;
  }

  getActionDetail = (actionName: string, scope: string): PolicyActionDetail | null => {
    const actions = this.policyActions();

    if (actions && actions[scope]) {
      return actions[scope][actionName] ?? null;
    }
    return null;
  };

  getGroupOfAction(actionName: string, scope: string): string | null {
    const policyActions = this.policyActions();
    if (policyActions && policyActions[scope]) {
      const actions = policyActions[scope];
      if (actions && actions[actionName]) {
        return actions[actionName].group || null;
      }
    }
    return null;
  }

  getScopeOfAction(name: string): string | null {
    const policyActions = this.policyActions();
    for (const scope in policyActions) {
      const actions = policyActions[scope];
      if (actions && actions[name]) {
        return scope;
      }
    }
    return null;
  }

  allPolicies = linkedSignal({
    source: () => this._allPolicies(),
    computation: (source) => {
      return source.sort((a, b) => a.priority - b.priority);
    }
  });

  canSavePolicy(policy: PolicyDetail): boolean {
    if (!policy) return false;
    if (!policy.name || policy.name.trim() === "") return false;
    if (!policy.scope || policy.scope.trim() === "") return false;
    if (!this.policyHasActions(policy)) return false;
    return true;
  }

  isPolicyNameTaken(name: string, ownName?: string | null): boolean {
    return policyNameCollides(this.allPolicies(), name, ownName);
  }

  getDetailsOfAction(actionName: string, scope?: string): PolicyActionDetail | null {
    if (!actionName) return null;
    if (scope) {
      return this.policyActions()[scope]?.[actionName] ?? null;
    }
    return this.allPolicyActionsFlat()[actionName] ?? null;
  }

  copyPolicy(oldName: string, newName: string): Promise<PiResponse<Record<string, number>>> {
    const policyData = this.allPolicies().find((p) => p.name === oldName);
    if (!policyData) return Promise.reject("Policy not found");
    const copiedPolicy: PolicyDetail = { ...policyData, name: String(newName) };
    return this.createPolicy(copiedPolicy);
  }

  // -----------------------------------
  // 2.3 Computed Signals (Derived State)
  // -----------------------------------

  createPolicy(policyData: PolicyDetail): Promise<PiResponse<Record<string, number>>> {
    // The policy is listed right away and leaves the list again when the server does not create it.
    const listedPolicy = { ...policyData };
    this.allPolicies.set([...this.allPolicies(), listedPolicy]);
    const unlistPolicy = () => this.allPolicies.set(this.allPolicies().filter((p) => p !== listedPolicy));

    const headers = this.authService.getHeaders();
    return lastValueFrom(
      this.http.post<PiResponse<Record<string, number>>>(
        `${this.policyBaseUrl}${encodeURIComponent(policyData.name)}`,
        policyData,
        { headers }
      )
    ).then(
      (response) => {
        if (!response?.result?.status) {
          unlistPolicy();
        }
        return response;
      },
      (error) => {
        unlistPolicy();
        throw error;
      }
    );
  }

  async deletePolicy(name: string): Promise<PiResponse<number>> {
    const allPolicies = this.allPolicies();
    if (!allPolicies) return Promise.reject("No policies found");
    const policy = allPolicies.find((p) => p.name === name);
    if (!policy) return Promise.reject(`Policy with name ${name} not found`);

    // Optimistic update
    const updatedPolicies = allPolicies.filter((p) => p.name !== name);
    this.allPolicies.set(updatedPolicies);

    // Do request
    const headers = this.authService.getHeaders();
    let result: PiResponse<number>;
    try {
      result = await lastValueFrom(
        this.http.delete<PiResponse<number>>(`${this.policyBaseUrl}${encodeURIComponent(name)}`, { headers })
      );
    } catch (error) {
      // Rollback optimistic update
      this.allPolicies.set(allPolicies);
      throw error;
    }
    // Reload policies to ensure state is correct
    if (result && !result.result?.error) {
      this.allPoliciesResource.reload();
    } else {
      // Rollback optimistic update
      this.allPolicies.set(allPolicies);
    }
    return result;
  }

  enablePolicy(name: string): Promise<PiResponse<number>> {
    const headers = this.authService.getHeaders();
    return lastValueFrom(
      this.http.post<PiResponse<number>>(`${this.policyBaseUrl}enable/${encodeURIComponent(name)}`, {}, { headers })
    );
  }

  disablePolicy(name: string): Promise<PiResponse<number>> {
    const headers = this.authService.getHeaders();
    return lastValueFrom(
      this.http.post<PiResponse<number>>(`${this.policyBaseUrl}disable/${encodeURIComponent(name)}`, {}, { headers })
    );
  }

  getPolicies(): Observable<PiResponse<PolicyDetail[]>> {
    return this.http.get<PiResponse<PolicyDetail[]>>(this.policyBaseUrl, {
      headers: this.authService.getHeaders()
    });
  }

  isScopeChangeable(policy: PolicyDetail): boolean {
    if (!policy.action) return true;
    return Object.keys(policy.action).length === 0;
  }

  getActionNamesOf(scope?: string, group?: string): string[] {
    const actions = this.policyActions();
    if (!actions) return [];
    if (scope) {
      if (group) {
        const actionsInGroup = Object.entries(actions[scope] || {}).filter(
          ([, actionDetail]) => actionDetail.group === group
        );
        return actionsInGroup.map(([actionName]) => actionName);
      } else {
        return Object.keys(actions[scope] || {});
      }
    } else {
      return Object.keys(this.allPolicyActionsFlat());
    }
  }

  getActionsOf(scope?: string, group?: string): Record<string, PolicyActionDetail> {
    const actions = this.policyActions();
    const result: Record<string, PolicyActionDetail> = {};
    if (!actions) return result;
    if (scope) {
      if (group) {
        let actionsInGroup: [string, PolicyActionDetail][];
        if (group === "Other") {
          actionsInGroup = Object.entries(actions[scope] || {}).filter(([, actionDetail]) => !actionDetail.group);
        } else {
          actionsInGroup = Object.entries(actions[scope] || {}).filter(
            ([, actionDetail]) => actionDetail.group === group
          );
        }

        for (const [actionName, actionDetail] of actionsInGroup) {
          result[actionName] = actionDetail;
        }
      } else {
        const actionsInScope = Object.entries(actions[scope] || {});
        for (const [actionName, actionDetail] of actionsInScope) {
          result[actionName] = actionDetail;
        }
      }
    } else {
      const allActions = this.allPolicyActionsFlat();
      for (const actionName in allActions) {
        result[actionName] = allActions[actionName];
      }
    }
    return result;
  }

  actionValueIsValid(action: PolicyActionDetail, value: string | number | boolean): boolean {
    return policyActionValueIsValid(action, value);
  }

  async saveNewPolicy(newPolicy: PolicyDetail): Promise<boolean> {
    return this.createPolicy(newPolicy)
      .then((response) => {
        this.allPoliciesResource.reload();
        if (response && response.result?.status) {
          this.notificationService.success($localize`:@@policy.policyCreated:Policy created successfully.`);
          return true;
        } else {
          const error = response.result?.error?.message || "";
          this.notificationService.error($localize`:@@policy.creatingPolicy:Creating policy failed: ${error}:DETAIL:`);
          return false;
        }
      })
      .catch((error) => {
        console.error("Error creating policy: ", error);
        const errorMessage = error.error?.result?.error?.message || "";
        this.notificationService.error(
          $localize`:@@policy.creatingPolicy:Creating policy failed: ${errorMessage}:DETAIL:`
        );
        this.allPoliciesResource.reload();
        return false;
      });
  }

  policyHasConditions(policy: PolicyDetail): boolean {
    if (this.policyHasAdminConditions(policy)) return true;
    if (this.policyHasUserConditions(policy)) return true;
    if (this.policyHasEnvironmentConditions(policy)) return true;
    if (this.policyHasAdditionalConditions(policy)) return true;
    return false;
  }

  policyHasAdminConditions(policy: PolicyDetail): boolean {
    if (policy?.adminrealm && policy.adminrealm.length > 0) return true;
    if (policy?.adminuser && policy.adminuser.length > 0) return true;
    return false;
  }

  policyHasUserConditions(policy: PolicyDetail): boolean {
    if (policy?.realm && policy.realm.length > 0) return true;
    if (policy?.resolver && policy.resolver.length > 0) return true;
    if (policy?.user && policy.user.length > 0) return true;
    return false;
  }

  policyHasEnvironmentConditions(policy: PolicyDetail): boolean {
    if (policy?.pinode && policy.pinode.length > 0) return true;
    if (policy?.time && policy.time.length > 0) return true;
    if (policy?.client && policy.client.length > 0) return true;
    if (policy?.user_agents && policy.user_agents.length > 0) return true;
    return false;
  }

  policyHasAdditionalConditions(policy: PolicyDetail): boolean {
    if (policy?.conditions && policy.conditions.length > 0) return true;
    return false;
  }

  policyHasActions(policy: PolicyDetail): boolean {
    if (policy?.action && Object.keys(policy.action).length > 0) {
      return true;
    }
    return false;
  }

  isPolicyEdited(editedPolicy: PolicyDetail, originalPolicy: PolicyDetail): boolean {
    if (JSON.stringify(originalPolicy) === JSON.stringify(this.getEmptyPolicy())) {
      // remove scope temporarily and then compare to ignore scope changes
      const selectedWithoutScope = Object.fromEntries(Object.entries(editedPolicy).filter(([k]) => k !== "scope"));
      const originalWithoutScope = Object.fromEntries(Object.entries(originalPolicy).filter(([k]) => k !== "scope"));
      return JSON.stringify(selectedWithoutScope) !== JSON.stringify(originalWithoutScope);
    } else {
      return JSON.stringify(editedPolicy) !== JSON.stringify(originalPolicy);
    }
  }

  togglePolicyActive(policy: PolicyDetail): void {
    const action = policy.active ? this.disablePolicy(policy.name) : this.enablePolicy(policy.name);
    // Optimistic update
    const currentPolicies = this.allPolicies();
    this.allPolicies.set(currentPolicies.map((p) => (p.name === policy.name ? { ...p, active: !policy.active } : p)));
    // Do request
    action.catch((error) => {
      // Rollback optimistic update
      this.allPolicies.set(currentPolicies);
      console.error("Error toggling policy active state: ", error);
    });
    // Reload policies to ensure state is correct (in case other properties changed)
    action.then(() => {
      this.allPoliciesResource.reload();
    });
  }

  async savePolicyEdits(originalPolicyName: string, updatedPolicy: PolicyDetail): Promise<boolean> {
    let lastStableState = [...this.allPolicies()];
    const headers = this.authService.getHeaders();
    const hasNameChange = updatedPolicy.name && updatedPolicy.name !== originalPolicyName;

    this.allPolicies.set(lastStableState.map((p) => (p.name === originalPolicyName ? { ...p, ...updatedPolicy } : p)));

    try {
      await lastValueFrom(
        this.http.post(`${this.policyBaseUrl}${encodeURIComponent(originalPolicyName)}`, updatedPolicy, { headers })
      );

      lastStableState = lastStableState.map((p) =>
        p.name === originalPolicyName ? { ...p, ...updatedPolicy, name: originalPolicyName } : p
      );

      if (hasNameChange) {
        await lastValueFrom(
          this.http.patch(
            `${this.policyBaseUrl}${encodeURIComponent(originalPolicyName)}`,
            { name: updatedPolicy.name },
            { headers }
          )
        );
      }

      this.allPoliciesResource.reload();
      this.notificationService.success($localize`:@@policy.policyUpdated:Policy updated successfully`);
      return true;
    } catch (error) {
      this.allPolicies.set(lastStableState);
      const httpError = error as HttpErrorResponse;
      let errorMessage = httpError?.error?.result?.error?.message || "";
      errorMessage = errorMessage ? `: ${errorMessage}` : "";
      this.notificationService.error(
        $localize`:@@policy.savingPolicyFailed:Saving policy failed${errorMessage}:DETAIL:`
      );
      return false;
    }
  }

  readonly allPoliciesResource = httpResource<PiResponse<PolicyDetail[]>>(() => {
    // Only load policies if the action is allowed.
    if (!this.authService.actionAllowed("policyread")) {
      return undefined;
    }
    // Only load policies on policies route.
    if (!this.contentService.onPolicies()) {
      return undefined;
    }
    return {
      url: `${this.policyBaseUrl}`,
      method: "GET",
      headers: this.authService.getHeaders()
    };
  });

  constructor() {
    reloadOnNavigation(this.allPoliciesResource);
  }
}
