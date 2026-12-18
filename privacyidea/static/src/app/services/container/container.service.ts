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
import { computed, effect, inject, Injectable, linkedSignal, Signal, signal, WritableSignal } from "@angular/core";
import { Sort } from "@angular/material/sort";
import { PiResponse } from "@app/app.component";
import {
  EnrollmentResponseDetail,
  EnrollmentUrl,
  TokenEnrollmentPayload
} from "@app/mappers/token-api-payload/_token-api-payload.mapper";
import { FilterValue } from "@core/models/filter_value/filter_value";
import { environment } from "@env/environment";
import { AuthService, AuthServiceInterface } from "@services/auth/auth.service";
import { ContentService, ContentServiceInterface } from "@services/content/content.service";
import { NotificationService, NotificationServiceInterface } from "@services/notification/notification.service";
import { RealmService, RealmServiceInterface } from "@services/realm/realm.service";
import {
  FilterableTableService,
  FilterableTableServiceInterface
} from "@services/table-utils/filterable-table-service";
import { loadedRows, RowSelector } from "@services/table-utils/row-selector";
import { TokenService, TokenServiceInterface } from "@services/token/token.service";
import { UserService, UserServiceInterface } from "@services/user/user.service";
import { buildFilterParams, filterParamsEqual, toWildcardParam, withDefaultRealm } from "@utils/filter.utils";
import { NeedRegistry } from "@utils/need-registry.utils";
import { StringUtils } from "@utils/string.utils";
import { CONTAINER_STATE_VALUES, containerStateLabel, TokenRolloutState } from "@utils/value-label.utils";
import { catchError, forkJoin, lastValueFrom, Observable, of, Subject, throwError } from "rxjs";

// `realm` is the realm of the assigned user: the backend resolves `user` together with `realm` into
// the user object the container list is filtered by. `container_realm` is the realm of the container
// itself and is a separate filter.
const apiFilterKeys = ["container_serial", "type", "description", "user", "realm", "container_realm", "state"];
const advancedApiFilterKeys = ["token_serial", "template", "assigned"];

// `realm` is the realm of the assigned user (it builds the endpoint's user object), not the container's
// own realm, which is `container_realm`. It is only ever set implicitly to scope a `user:` filter, so it
// stays out of `apiFilterKeys` and is not offered as a keyword.
const hiddenApiFilterKeys = ["realm", "has_template"];

const exactMatchKeys = new Set(["user", "realm", "container_realm", "type", "state", "assigned", "has_template"]);

// Shown in the filter field as `template: any` and `template: none`, sent as the `has_template` query param.
export const TEMPLATE_FILTER_ANY = "any";
export const TEMPLATE_FILTER_NONE = "none";

// Filter keywords, a single value maps to the `type` query param, multiple to `type_list`.
// TODO(4.0.0): send a single list-only `types` param once the backend drops the type/type_list split.
const CONTAINER_TYPE_FILTER_KEYS = new Set<string>(["type", "types"]);

export const CONTAINER_STATE_OPTIONS = CONTAINER_STATE_VALUES.map((value) => ({
  value,
  label: containerStateLabel(value)
}));

export type TemplateComparisonResult = Record<
  string,
  {
    tokens: {
      additional: string[];
      equal: boolean;
      missing: string[];
    };
  }
>;

export interface ContainerTemplateComparisonRow {
  additional: string[];
  containerSerial: string;
  equal: boolean | null;
  error?: string;
  missing: string[];
  templateName: string;
}

export interface ContainerDetails {
  count?: number;
  containers: ContainerDetailData[];
}

type ContainerRegistrationState = "registered" | "client_wait";

export interface ContainerDetailData {
  description?: string;
  info?: {
    registration_state?: ContainerRegistrationState;
    [key: string]: unknown;
  };
  internal_info_keys?: string[];
  last_authentication?: string;
  last_synchronization?: string;
  realms: string[];
  serial: string;
  states: string[];
  template?: string;
  tokens: ContainerDetailToken[];
  type: string;
  users: ContainerDetailUser[];
  select?: string;
  user_name?: string;
  user_realm?: string;
}

export interface ContainerDetailToken {
  active: boolean;
  container_serial: string;
  count: number;
  count_window: number;
  description: string;
  failcount: number;
  id: number;
  info?: {
    hashlib: string;
    tokenkind: string;
  };
  locked?: boolean;
  maxfail?: number;
  otplen?: number;
  realms?: string[];
  resolver?: string;
  revoked: boolean;
  rollout_state?: TokenRolloutState;
  serial: string;
  sync_window: number;
  tokengroup: string[];
  tokentype: string;
  user_editable: false;
  user_id: string;
  user_realm: string;
  username: string;
}

export interface ContainerDetailUser {
  user_realm: string;
  user_name: string;
  user_resolver: string;
  user_id: string;
}

export type ContainerTypes = Map<string, _ContainerType>;

interface _ContainerType {
  description: string;
  token_types: string[];
}

export interface ContainerType {
  containerType: string;
  description: string;
  token_types: string[];
}

export interface ContainerCreateData {
  type: string;
  description?: string;
  user?: string;
  realm?: string;
  name?: string;
  template?: ContainerTemplate;
  // The server loads the template of this name; not sent together with template
  template_name?: string;
}

export interface ContainerTemplate {
  container_type: string;
  default: boolean;
  name: string;
  template_options: {
    tokens: TokenEnrollmentPayload[];
  };
}

export interface ContainerTokenNotCreated {
  type: string;
  error: string;
  serial?: string;
}

export interface ContainerCreateResult {
  container_serial: string;
  tokens_not_created?: ContainerTokenNotCreated[];
  tokens?: Record<string, EnrollmentResponseDetail & { type: string }>;
}

export interface ContainerRegisterData {
  container_url: EnrollmentUrl;
  hash_algorithm: string;
  key_algorithm: string;
  nonce: string;
  offline_tokens: string[];
  passphrase_prompt: string;
  server_url: string;
  ssl_verify: boolean;
  time_stamp: string;
  ttl: number;
}

export interface ContainerUnregisterData {
  success: boolean;
}

export interface ContainerServiceInterface extends FilterableTableServiceInterface {
  readonly maxDescriptionLength: number;
  compatibleWithSelectedTokenType: WritableSignal<string | null>;
  filterContainersByTokenOwner: WritableSignal<boolean>;
  isPollingActive: Signal<boolean>;
  stopPolling$: Subject<void>;
  containerBaseUrl: string;
  eventPageSize: WritableSignal<number>;
  states: WritableSignal<string[]>;
  containerSerial: WritableSignal<string>;
  containerDetail: Signal<ContainerDetailData | null>;
  selectedContainerSerial: WritableSignal<string | null>;
  containerResource: HttpResourceRef<PiResponse<ContainerDetails> | undefined>;
  userContainersResource: HttpResourceRef<PiResponse<ContainerDetails> | undefined>;
  userContainerSerials: Signal<string[]>;
  ownContainersResource: HttpResourceRef<PiResponse<ContainerDetails> | undefined>;
  ownContainerSerials: Signal<Set<string> | undefined>;
  containersForTokenTypeResource: HttpResourceRef<PiResponse<ContainerDetails> | undefined>;
  containersForTokenType: Signal<string[]>;
  useContainersForTokenTypeWhile(needed: Signal<boolean>): void;
  containerPickerFilter: WritableSignal<string | null>;
  containerPickerResource: HttpResourceRef<PiResponse<ContainerDetails> | undefined>;
  pickableContainerDetails: Signal<ContainerDetailData[]>;
  pickableContainers: Signal<string[]>;
  containerSelection: RowSelector<ContainerDetailData>;
  containerTypesResource: HttpResourceRef<PiResponse<ContainerTypes> | undefined>;
  containerTypeOptions: Signal<ContainerType[]>;
  selectedContainerType: WritableSignal<ContainerType | undefined>;
  containerDetailsResource: HttpResourceRef<PiResponse<ContainerDetails> | undefined>;
  containerDetails: WritableSignal<ContainerDetails>;
  supportedTokenTypes: Signal<string[]>;
  templateComparison: WritableSignal<TemplateComparisonResult | null>;
  compareContainersWithTemplates: (containers: ContainerDetailData[]) => Promise<ContainerTemplateComparisonRow[]>;
  addToken: (tokenSerial: string, containerSerial: string) => Observable<PiResponse<boolean>>;
  removeToken: (tokenSerial: string, containerSerial: string) => Observable<PiResponse<boolean>>;
  setContainerRealm: (containerSerial: string, value: string[]) => Observable<PiResponse<boolean>>;
  setContainerDescription: (containerSerial: string, value: string) => Observable<PiResponse<boolean>>;
  toggleActive: (
    containerSerial: string,
    states: string[]
  ) => Observable<PiResponse<{ disabled: boolean } | { active: boolean }>>;
  setStates: (containerSerial: string, states: string[]) => Observable<PiResponse<Record<string, boolean>>>;
  unassignUser: (containerSerial: string, username: string, userRealm: string) => Observable<PiResponse<boolean>>;
  assignUser: (args: {
    containerSerial: string;
    username: string;
    userRealm: string;
  }) => Observable<PiResponse<boolean>>;
  compareWithTemplate: () => Promise<void>;
  setContainerInfos: (containerSerial: string, infos: Record<string, string>) => Observable<PiResponse<boolean>>[];
  deleteInfo: (containerSerial: string, key: string) => Observable<PiResponse<boolean>>;
  addTokenToContainer: (containerSerial: string, tokenSerial: string) => Observable<PiResponse<boolean>>;
  addTokensToContainer: (
    containerSerial: string,
    tokenSerials: string[],
    notify?: boolean
  ) => Observable<PiResponse<Record<string, boolean>>>;
  removeTokenFromContainer: (containerSerial: string, tokenSerial: string) => Observable<PiResponse<boolean>>;
  toggleAll: (action: "activate" | "deactivate") => Observable<(PiResponse<boolean> | null)[] | null>;
  removeAll: (containerSerial: string) => Observable<PiResponse<boolean> | null>;
  deleteContainer: (containerSerial: string) => Observable<PiResponse<boolean>>;
  deleteAllTokens: (param: { containerSerial: string; serialList: string }) => Observable<PiResponse<boolean>>;
  registerContainer: (params: {
    container_serial: string;
    passphrase_user: boolean;
    passphrase_prompt: string;
    passphrase_response: string;
    rollover?: boolean;
  }) => Observable<PiResponse<ContainerRegisterData>>;

  unregister: (containerSerial: string) => Observable<PiResponse<ContainerUnregisterData>>;
  containerBelongsToUser: (containerSerial: string) => false | true | undefined;

  applyFilterInput($event: Event): void;

  stopPolling(): void;

  createContainer(param: ContainerCreateData): Observable<PiResponse<ContainerCreateResult>>;

  startPolling(containerSerial: string): void;
}

@Injectable()
export class ContainerService extends FilterableTableService implements ContainerServiceInterface {
  private readonly tokenService: TokenServiceInterface = inject(TokenService);
  private readonly notificationService: NotificationServiceInterface = inject(NotificationService);
  private readonly contentService: ContentServiceInterface = inject(ContentService);
  private readonly authService: AuthServiceInterface = inject(AuthService);
  // The length of the description column of the container table.
  readonly maxDescriptionLength = 1024;
  private readonly userService: UserServiceInterface = inject(UserService);
  private readonly realmService: RealmServiceInterface = inject(RealmService);
  private readonly http = inject(HttpClient);
  private readonly isRolloverPolling = signal(false);
  readonly compatibleWithSelectedTokenType: WritableSignal<string | null> = linkedSignal({
    source: this.tokenService.selectedTokenType,
    computation: (tokenType) => tokenType?.key ?? null
  });
  filterContainersByTokenOwner: WritableSignal<boolean> = linkedSignal({
    source: this.contentService.routeUrl,
    computation: () => false
  });
  readonly isPollingActive = signal(false);
  stopPolling$ = new Subject<void>();
  containerBaseUrl = environment.proxyUrl + "/container/";
  readonly eventPageSize = signal(10);

  states = signal<string[]>([]);
  containerSerial = this.contentService.containerSerial;
  private readonly compatibleTypes = computed<string[]>(() => {
    const compatibleTokenType = this.compatibleWithSelectedTokenType();
    if (!compatibleTokenType) return [];
    const types = this.containerTypeOptions();
    return types
      .filter((containerType) => (containerType.token_types ?? []).includes(compatibleTokenType))
      .map((containerType) => String(containerType.containerType));
  });
  private readonly serialFilterParam = computed(() =>
    toWildcardParam("container_serial", this.selectedContainerSerial(), new Set())
  );
  private readonly tokenInContainer = computed<boolean>(() => {
    let assigned = "";
    if (this.tokenService.tokenDetailResource.hasValue()) {
      const tokenDetailsRes = this.tokenService.tokenDetailResource.value();
      assigned = tokenDetailsRes?.result?.value?.tokens?.[0]?.container_serial ?? "";
    }
    return String(assigned).trim() !== "";
  });
  private pollingTimeoutId: ReturnType<typeof setTimeout> | undefined;
  containerDetail = computed(() => {
    const details = this.containerDetails();
    const serial = this.containerSerial();
    if (!details || !serial) {
      return null;
    }
    return details.containers.find((container) => container.serial === serial) ?? null;
  });
  containerTemplateBaseUrl = environment.proxyUrl + "/container/template/";

  constructor() {
    super();
    effect(() => {
      this.notificationService.handleResourceError(this.containerDetailsResource.error(), "container details");
    });
    effect(() => {
      if (this.containerResource.error()) {
        const error = this.containerResource.error() as HttpErrorResponse;
        this.notificationService.error(error.message);
      }
    });

    effect(() => {
      clearTimeout(this.pollingTimeoutId);
      const serial = this.containerSerial();
      const active = this.isPollingActive();

      const onAllowedRoute = this.contentService.onContainersCreate() || this.contentService.onContainersDetails();

      // The value of a running reload is the one from before the poll, e.g. still "registered" at the start of a
      // rollover: only the answer to the poll decides whether the registration is completed.
      if (
        !active ||
        !serial ||
        this.containerDetailsResource.isLoading() ||
        !this.containerDetailsResource.hasValue() ||
        !onAllowedRoute
      ) {
        return;
      }

      const resourceValue = this.containerDetailsResource.value();
      if (!resourceValue?.result?.value) {
        return;
      }

      const containerData = resourceValue.result.value.containers[0];
      const registrationState = containerData?.info?.registration_state;

      if (registrationState !== "registered") {
        this.pollingTimeoutId = setTimeout(() => {
          this.containerDetailsResource.reload();
        }, 2000);
      } else {
        const isRollover = this.isRolloverPolling();
        if (isRollover) {
          this.notificationService.success(
            $localize`:@@container.containerRolloverCompletedSuccessfully:Container rollover completed successfully.`
          );
        } else if (!this.contentService.onContainersCreate()) {
          this.notificationService.success(
            $localize`:@@container.containerRegisteredSuccessfully:Container registered successfully.`
          );
        }
        this.isPollingActive.set(false);
        this.isRolloverPolling.set(false);
      }
    });
  }

  // The container endpoint filters by realm exactly, so an input without a realm keyword
  // is pinned to the default realm rather than being sent unrestricted.
  override filterFromInput($event: Event): FilterValue {
    const input = $event.target as HTMLInputElement;
    return withDefaultRealm(this.activeFilter().copyWith({ value: input.value }), this.realmService.defaultRealm());
  }

  private containerRequest(params: Record<string, string | number | boolean>) {
    return {
      url: this.containerBaseUrl,
      method: "GET" as const,
      headers: this.authService.getHeaders(),
      params: { sortby: this.sort().active, sortdir: this.sort().direction, ...params }
    };
  }

  private paginatedContainerRequest(params: Record<string, string | number | boolean>) {
    return this.containerRequest({
      page: this.pageIndex() + 1,
      pagesize: this.pageSize(),
      ...params
    });
  }
  selectedContainerSerial: WritableSignal<string | null> = linkedSignal({
    source: () => this.contentService.onTokensEnrollment(),
    computation: (onTokensEnrollment, previous) => {
      return onTokensEnrollment ? (previous?.value ?? "") : "";
    }
  });

  readonly apiFilterKeys = apiFilterKeys;
  override readonly advancedApiFilterKeys = advancedApiFilterKeys;
  override readonly hiddenApiFilterKeys = hiddenApiFilterKeys;
  override readonly exactMatchKeys = exactMatchKeys;

  activeFilter: WritableSignal<FilterValue> = linkedSignal({
    source: this.contentService.routeUrl,
    computation: () => new FilterValue()
  });

  // The type keywords are collected separately, because a single value maps to the `type`
  // query param and several to `type_list`.
  override readonly filterParams = computed<Record<string, string>>(
    () => {
      const allowed = this.allFilterKeys().filter((key) => !CONTAINER_TYPE_FILTER_KEYS.has(key));

      const filterMap = this.activeFilter().filterMap;
      const templateValue = filterMap.get("template")?.trim().toLowerCase();
      if (templateValue === TEMPLATE_FILTER_ANY || templateValue === TEMPLATE_FILTER_NONE) {
        filterMap.delete("template");
        filterMap.set("has_template", templateValue === TEMPLATE_FILTER_ANY ? "true" : "false");
      }
      const params = buildFilterParams(filterMap, allowed, exactMatchKeys);

      const types = Array.from(CONTAINER_TYPE_FILTER_KEYS)
        .flatMap((key) => (filterMap.get(key) ?? "").split(","))
        .map((value) => value.trim())
        .filter((value) => StringUtils.validFilterValue(value));
      const uniqueTypes = Array.from(new Set(types));
      if (uniqueTypes.length === 1) {
        params["type"] = uniqueTypes[0];
      } else if (uniqueTypes.length > 1) {
        params["type_list"] = uniqueTypes.join(",");
      }

      return params;
    },
    { equal: filterParamsEqual }
  );

  pageSize = linkedSignal({
    source: () => ({ filter: this.activeFilter(), size: this.eventPageSize() }),
    computation: ({ size }): number => (size > 0 ? size : 10)
  });

  pageIndex = linkedSignal({
    source: () => ({
      filterValue: this.activeFilter(),
      pageSize: this.pageSize(),
      routeUrl: this.contentService.routeUrl()
    }),
    computation: () => 0
  });

  sort = signal<Sort>({ active: "serial", direction: "asc" });

  containerResource = httpResource<PiResponse<ContainerDetails>>(() => {
    // Do not load containers if the action is not allowed.
    if (!this.authService.actionAllowed("container_list")) {
      return undefined;
    }

    // Only load containers on routes with a container list or selection.
    if (!this.contentService.onContainers()) {
      return undefined;
    }

    // Admin does not need to load containers on the tokens route.
    if (this.authService.role() === "admin" && this.contentService.onTokens()) {
      return undefined;
    }

    return this.paginatedContainerRequest(this.filterParams());
  });

  userContainersResource = httpResource<PiResponse<ContainerDetails>>(() => {
    if (!this.authService.actionAllowed("container_list")) {
      return undefined;
    }

    // This resource is specific to the user details page, which names its user in the URL
    if (!this.contentService.onUserDetails() || !this.userService.detailsUser().username) {
      return undefined;
    }

    return this.containerRequest({
      no_token: 1,
      ...this.filterParams(),
      // The realm is only sent together with the username: on its own it filters for the containers of
      // all users of that realm, which are not the containers of the user shown on the details page.
      ...(this.userService.detailsUser().username && {
        user: this.userService.detailsUser().username,
        ...(this.userService.selectedUserRealm() && { realm: this.userService.selectedUserRealm() })
      })
    });
  });

  readonly userContainerSerials = computed<string[]>(() =>
    this.userContainersResource.hasValue()
      ? (this.userContainersResource.value()?.result?.value?.containers.map((container) => container.serial) ?? [])
      : []
  );

  // A boolean, so moving from the token list to a token's details and back does not change what the resource
  // requests: it keeps its value and loads once. Leaving the token routes resets it, so it is fresh on return.
  private readonly loadsOwnContainers = computed(
    () =>
      this.authService.isSelfServiceUser() &&
      this.authService.actionAllowed("container_list") &&
      (this.contentService.onTokens() || this.contentService.onTokenDetails())
  );

  /**
   * All containers of the logged-in self-service user, unpaginated and without their tokens. Only loaded on the
   * token routes that link to a container, as `containerResource` is paginated and only loads on the container list.
   */
  readonly ownContainersResource = httpResource<PiResponse<ContainerDetails>>(() => {
    if (!this.loadsOwnContainers()) {
      return undefined;
    }
    // No page and no pagesize: the backend then returns all containers of the user.
    return this.containerRequest({ no_token: 1 });
  });

  /** undefined while loading, an empty set when the load failed. */
  readonly ownContainerSerials = computed<Set<string> | undefined>(() => {
    if (this.ownContainersResource.error()) {
      return new Set<string>();
    }
    if (!this.ownContainersResource.hasValue()) {
      return undefined;
    }
    return new Set((this.ownContainersResource.value()?.result?.value?.containers ?? []).map((c) => c.serial));
  });

  // The container pickers of the token details, each with whether it needs the containers right now.
  private readonly pickerNeedsContainersForTokenType = new NeedRegistry();

  /**
   * On the token details, loads the containers the token could be added to while `needed` is true, until the calling
   * component is destroyed. The container picker calls it from its injection context. The enrollment form shows its
   * picker from the start and needs no call.
   *
   * @param needed Whether the picker currently needs the containers.
   */
  useContainersForTokenTypeWhile(needed: Signal<boolean>): void {
    this.pickerNeedsContainersForTokenType.register(needed);
  }

  containersForTokenTypeResource = httpResource<PiResponse<ContainerDetails>>(() => {
    // Listing needs container_list, and both pickers that offer the containers show only with container_add_token.
    if (!this.authService.actionAllowed("container_list") || !this.authService.actionAllowed("container_add_token")) {
      return undefined;
    }

    // only load for token details and enrollment
    if (!this.contentService.onTokenDetails() && !this.contentService.onTokensEnrollment()) {
      return undefined;
    }

    // for token details: only load containers if details are available and the token is not already in a container.
    if (this.contentService.onTokenDetails()) {
      if (!this.tokenService.tokenDetailResource.hasValue() || this.tokenInContainer()) {
        return undefined;
      }
      // Only the container field offers them, once it is open.
      if (!this.pickerNeedsContainersForTokenType.anyNeeded()) {
        return undefined;
      }
    }

    // Without compatible container types there is nothing to ask the backend for —
    // either no token type is selected yet or no container supports it.
    const compatibleTypes = this.compatibleTypes();
    if (compatibleTypes.length === 0) {
      return undefined;
    }

    const token = this.tokenService.tokenDetailResource.value()?.result?.value?.tokens?.[0];
    // A single value maps to the `type` query param, multiple to `type_list` (see filterParams above).
    const typeParam: Record<string, string> =
      compatibleTypes.length === 1 ? { type: compatibleTypes[0] } : { type_list: compatibleTypes.join(",") };
    const params: Record<string, string | number | boolean> = {
      no_token: 1,
      ...typeParam,
      ...this.serialFilterParam(),
      ...(this.filterContainersByTokenOwner() && token?.username && { user: token.username }),
      ...(this.filterContainersByTokenOwner() &&
        token?.username &&
        token?.user_realm && {
          realm: token.user_realm
        })
    };

    return this.paginatedContainerRequest(params);
  });

  containersForTokenType: WritableSignal<string[]> = linkedSignal({
    source: () => ({
      value: this.containersForTokenTypeResource.hasValue() ? this.containersForTokenTypeResource.value() : undefined,
      isLoading: this.containersForTokenTypeResource.isLoading(),
      error: this.containersForTokenTypeResource.error()
    }),
    computation: (source, previous): string[] => {
      if (source.error) return [];
      if (!source.value) return source.isLoading ? (previous?.value ?? []) : [];
      return source.value.result?.value?.containers.map((container) => container.serial) ?? [];
    }
  });

  // The container picker dialog is not bound to a route, so it loads its own list. A null filter
  // means no picker is open and nothing is requested.
  readonly containerPickerFilter: WritableSignal<string | null> = signal(null);

  containerPickerResource = httpResource<PiResponse<ContainerDetails>>(() => {
    const filter = this.containerPickerFilter();
    if (filter === null || !this.authService.actionAllowed("container_list")) {
      return undefined;
    }
    return this.containerRequest({
      page: 1,
      pagesize: this.pageSize(),
      no_token: 1,
      ...toWildcardParam("container_serial", filter, new Set())
    });
  });

  // The wildcard search above returns only its first page, so an exactly typed serial can be missing
  // from it. This looks the typed serial up on its own so the picker can always offer it.
  containerPickerExactResource = httpResource<PiResponse<ContainerDetails>>(() => {
    const filter = this.containerPickerFilter()?.trim();
    if (!filter || !this.authService.actionAllowed("container_list")) {
      return undefined;
    }
    return this.containerRequest({
      page: 1,
      pagesize: 1,
      no_token: 1,
      container_serial: filter
    });
  });

  pickableContainerDetails: WritableSignal<ContainerDetailData[]> = linkedSignal({
    source: () => ({
      value: this.containerPickerResource.hasValue() ? this.containerPickerResource.value() : undefined,
      isLoading: this.containerPickerResource.isLoading(),
      error: this.containerPickerResource.error(),
      exactHit: this.containerPickerExactResource.hasValue()
        ? this.containerPickerExactResource.value()?.result?.value?.containers?.[0]
        : undefined
    }),
    computation: (source, previous): ContainerDetailData[] => {
      if (source.error) return [];
      if (!source.value) return source.isLoading ? (previous?.value ?? []) : [];
      const containers = source.value.result?.value?.containers ?? [];
      const exactHit = source.exactHit;
      if (!exactHit || containers.some((container) => container.serial === exactHit.serial)) {
        return containers;
      }
      return [exactHit, ...containers];
    }
  });

  readonly pickableContainers = computed<string[]>(() =>
    this.pickableContainerDetails().map((container) => container.serial)
  );

  containerSelection = new RowSelector<ContainerDetailData>({
    keyGetter: (container) => container.serial,
    visibleRows: loadedRows(this.containerResource, (response) => response.result?.value?.containers)
  });

  containerTypesResource = httpResource<PiResponse<ContainerTypes>>(() => {
    // Only load container types on routes with a container type list or selection.
    const onAllowedRoute =
      this.contentService.onContainers() ||
      this.contentService.onContainersCreate() ||
      this.contentService.onContainersDetails() ||
      this.contentService.onContainersWizard() ||
      this.contentService.onTokensEnrollment() ||
      this.contentService.onTokenDetails();
    if (!onAllowedRoute) {
      return undefined;
    }

    return {
      url: `${this.containerBaseUrl}types`,
      method: "GET",
      headers: this.authService.getHeaders()
    };
  });

  containerTypeOptions = computed<ContainerType[]>(() => {
    if (!this.containerTypesResource.hasValue()) return [];
    const value = this.containerTypesResource.value()?.result?.value;
    if (!value) {
      return [];
    }
    return Array.from(Object.entries(value)).map(([key, containerType]) => ({
      containerType: key,
      description: containerType?.description ?? "",
      token_types: containerType?.token_types ?? []
    }));
  });

  selectedContainerType = linkedSignal<string, ContainerType | undefined>({
    source: this.contentService.routeUrl,
    computation: () => {
      let containerType = this.authService.defaultContainerType();

      if (this.contentService.onContainersWizard()) {
        containerType = this.authService.containerWizard().type || containerType;
      }
      if (this.contentService.onContainersTemplates()) {
        return undefined;
      }
      return (
        this.containerTypeOptions().find((type) => type.containerType === containerType) ||
        this.containerTypeOptions()[0] || {
          containerType: "generic",
          description: "No container type data available",
          token_types: []
        }
      );
    }
  });

  containerDetailsResource = httpResource<PiResponse<ContainerDetails>>(() => {
    const serial = this.containerSerial();
    if (serial === "" || !this.authService.actionAllowed("container_list")) return undefined;
    return {
      url: this.containerBaseUrl,
      method: "GET",
      headers: this.authService.getHeaders(),
      params: {
        container_serial: serial
      }
    };
  });

  containerDetails: WritableSignal<ContainerDetails> = linkedSignal({
    source: () => ({
      value: this.containerDetailsResource.hasValue() ? this.containerDetailsResource.value() : undefined,
      isLoading: this.containerDetailsResource.isLoading(),
      error: this.containerDetailsResource.error()
    }),
    computation: (source, previous) => {
      const empty: ContainerDetails = { containers: [], count: 0 };
      if (source.error) return empty;
      const containerDetail = source.value?.result?.value;
      if (!containerDetail) return source.isLoading ? (previous?.value ?? empty) : empty;
      return containerDetail;
    }
  });

  supportedTokenTypes = computed<string[]>(() => {
    const containerType = this.containerDetails().containers[0]?.type;
    return this.containerTypeOptions().find((type) => type.containerType === containerType)?.token_types ?? [];
  });

  addToken(tokenSerial: string, containerSerial: string): Observable<PiResponse<boolean>> {
    const headers = this.authService.getHeaders();
    return this.http
      .post<PiResponse<boolean>>(
        `${this.containerBaseUrl}${encodeURIComponent(containerSerial)}/add`,
        { serial: tokenSerial },
        { headers }
      )
      .pipe(
        catchError((error) => {
          console.error("Failed to assign container.", error);
          const message = error.error?.result?.error?.message || "";
          this.notificationService.error(
            $localize`:@@container.failedToAssignContainer:Failed to assign container. ${message}:MESSAGE:`
          );
          return throwError(() => error);
        })
      );
  }

  removeToken(tokenSerial: string, containerSerial: string): Observable<PiResponse<boolean>> {
    const headers = this.authService.getHeaders();
    return this.http
      .post<PiResponse<boolean>>(
        `${this.containerBaseUrl}${encodeURIComponent(containerSerial)}/remove`,
        { serial: tokenSerial },
        { headers }
      )
      .pipe(
        catchError((error) => {
          console.error("Failed to unassign container.", error);
          const message = error.error?.result?.error?.message || "";
          this.notificationService.error(
            $localize`:@@container.failedToUnassignContainer:Failed to unassign container. ${message}:MESSAGE:`
          );
          return throwError(() => error);
        })
      );
  }

  setContainerRealm(containerSerial: string, value: string[]): Observable<PiResponse<boolean>> {
    const headers = this.authService.getHeaders();
    const valueString = value ? value.join(",") : "";
    return this.http
      .post<PiResponse<boolean>>(
        `${this.containerBaseUrl}${encodeURIComponent(containerSerial)}/realms`,
        { realms: valueString },
        { headers }
      )
      .pipe(
        catchError((error) => {
          console.error("Failed to set container realm.", error);
          const message = error.error?.result?.error?.message || "";
          this.notificationService.error(
            $localize`:@@container.failedToSetContainerRealm:Failed to set container realm. ${message}:MESSAGE:`
          );
          return throwError(() => error);
        })
      );
  }

  setContainerDescription(containerSerial: string, value: string): Observable<PiResponse<boolean>> {
    const headers = this.authService.getHeaders();
    return this.http
      .post<PiResponse<boolean>>(
        `${this.containerBaseUrl}${encodeURIComponent(containerSerial)}/description`,
        { description: value },
        { headers }
      )
      .pipe(
        catchError((error) => {
          console.error("Failed to set container description.", error);
          const message = error.error?.result?.error?.message || "";
          this.notificationService.error(
            $localize`:@@container.failedToSetContainerDescription:Failed to set container description. ${message}:MESSAGE:`
          );
          return throwError(() => error);
        })
      );
  }

  toggleActive(
    containerSerial: string,
    states: string[]
  ): Observable<PiResponse<{ disabled: boolean } | { active: boolean }>> {
    const headers = this.authService.getHeaders();
    let new_states = states
      .map((state) => {
        if (state === "active") {
          return "disabled";
        } else if (state === "disabled") {
          return "active";
        } else {
          return state;
        }
      })
      .join(",");
    if (!(states.includes("active") || states.includes("disabled"))) {
      new_states = states.concat("active").join(",");
    }
    return this.http
      .post<PiResponse<{ disabled: boolean } | { active: boolean }>>(
        `${this.containerBaseUrl}${encodeURIComponent(containerSerial)}/states`,
        { states: new_states },
        { headers }
      )
      .pipe(
        catchError((error) => {
          console.error("Failed to toggle active.", error);
          const message = error.error?.result?.error?.message || "";
          this.notificationService.error(
            $localize`:@@token.failedToToggleActive:Failed to toggle active. ${message}:MESSAGE:`
          );
          return throwError(() => error);
        })
      );
  }

  setStates(containerSerial: string, states: string[]) {
    if (states.length === 0) {
      this.notificationService.error(
        $localize`:@@container.cannotSaveContainerStatesAt:Cannot save container states: at least one state must be selected.`
      );
      return throwError(() => new Error("setStates called with empty states array"));
    }
    const headers = this.authService.getHeaders();
    return this.http
      .post<PiResponse<Record<string, boolean>>>(
        `${this.containerBaseUrl}${encodeURIComponent(containerSerial)}/states`,
        { states: states.join(",") },
        { headers }
      )
      .pipe(
        catchError((error) => {
          console.error("Failed to set container states.", error);
          const message = error.error?.result?.error?.message || "";
          this.notificationService.error(
            $localize`:@@container.failedToSetContainerStates:Failed to set container states. ${message}:MESSAGE:`
          );
          return throwError(() => error);
        })
      );
  }

  unassignUser(containerSerial: string, username: string, userRealm: string): Observable<PiResponse<boolean>> {
    const headers = this.authService.getHeaders();
    return this.http
      .post<PiResponse<boolean>>(
        `${this.containerBaseUrl}${encodeURIComponent(containerSerial)}/unassign`,
        {
          user: username,
          realm: userRealm
        },
        { headers }
      )
      .pipe(
        catchError((error) => {
          console.error("Failed to unassign user.", error);
          const message = error.error?.result?.error?.message || "";
          this.notificationService.error(
            $localize`:@@token.failedToUnassignUser:Failed to unassign user. ${message}:MESSAGE:`
          );
          return throwError(() => error);
        })
      );
  }

  assignUser(args: { containerSerial: string; username: string; userRealm: string }): Observable<PiResponse<boolean>> {
    const headers = this.authService.getHeaders();
    return this.http
      .post<PiResponse<boolean>>(
        `${this.containerBaseUrl}${encodeURIComponent(args.containerSerial)}/assign`,
        {
          user: args.username,
          realm: args.userRealm
        },
        { headers }
      )
      .pipe(
        catchError((error) => {
          console.error("Failed to assign user.", error);
          const message = error.error?.result?.error?.message || "";
          this.notificationService.error(
            $localize`:@@token.failedToAssignUser:Failed to assign user. ${message}:MESSAGE:`
          );
          return throwError(() => error);
        })
      );
  }

  setContainerInfos(containerSerial: string, infos: Record<string, string>): Observable<PiResponse<boolean>>[] {
    const headers = this.authService.getHeaders();
    const info_url = `${this.containerBaseUrl}${encodeURIComponent(containerSerial)}/info`;
    return Object.keys(infos).map((info) => {
      const infoValue = infos[info];
      return this.http
        .post<PiResponse<boolean>>(`${info_url}/${encodeURIComponent(info)}`, { value: infoValue }, { headers })
        .pipe(
          catchError((error) => {
            console.error("Failed to save container infos.", error);
            const message = error.error?.result?.error?.message || "";
            this.notificationService.error(
              $localize`:@@container.failedToSaveContainerInfos:Failed to save container infos. ${message}:MESSAGE:`
            );
            return throwError(() => error);
          })
        );
    });
  }

  deleteInfo(containerSerial: string, key: string): Observable<PiResponse<boolean>> {
    const headers = this.authService.getHeaders();
    return this.http
      .delete<PiResponse<boolean>>(
        `${this.containerBaseUrl}${encodeURIComponent(containerSerial)}/info/delete/${encodeURIComponent(key)}`,
        { headers }
      )
      .pipe(
        catchError((error) => {
          console.error("Failed to delete info.", error);
          const message = error.error?.result?.error?.message || "";
          this.notificationService.error(
            $localize`:@@container.failedToDeleteInfo:Failed to delete info. ${message}:MESSAGE:`
          );
          return throwError(() => error);
        })
      );
  }

  addTokenToContainer(containerSerial: string, tokenSerial: string): Observable<PiResponse<boolean>> {
    const headers = this.authService.getHeaders();
    return this.http
      .post<PiResponse<boolean>>(
        `${this.containerBaseUrl}${encodeURIComponent(containerSerial)}/add`,
        { serial: tokenSerial },
        { headers }
      )
      .pipe(
        catchError((error) => {
          console.error("Failed to add token to container.", error);
          const message = error.error?.result?.error?.message || "";
          this.notificationService.error(
            $localize`:@@container.failedToAddTokenTo:Failed to add token to container. ${message}:MESSAGE:`
          );
          return throwError(() => error);
        })
      );
  }

  // Several tokens go in one request: parallel single adds each rewrite the whole token list of the
  // container, so the last one to commit drops the tokens the others added.
  addTokensToContainer(
    containerSerial: string,
    tokenSerials: string[],
    notify = true
  ): Observable<PiResponse<Record<string, boolean>>> {
    const headers = this.authService.getHeaders();
    return this.http
      .post<PiResponse<Record<string, boolean>>>(
        `${this.containerBaseUrl}${encodeURIComponent(containerSerial)}/addall`,
        { serial: tokenSerials.join(",") },
        { headers }
      )
      .pipe(
        catchError((error) => {
          console.error("Failed to add tokens to container.", error);
          if (notify) {
            const message = error.error?.result?.error?.message || "";
            this.notificationService.error(
              $localize`:@@container.failedToAddTokensTo:Failed to add tokens to container. ${message}:MESSAGE:`
            );
          }
          return throwError(() => error);
        })
      );
  }

  removeTokenFromContainer(containerSerial: string, tokenSerial: string): Observable<PiResponse<boolean>> {
    const headers = this.authService.getHeaders();
    return this.http
      .post<PiResponse<boolean>>(
        `${this.containerBaseUrl}${encodeURIComponent(containerSerial)}/remove`,
        { serial: tokenSerial },
        { headers }
      )
      .pipe(
        catchError((error) => {
          console.error("Failed to remove token from container.", error);
          const message = error.error?.result?.error?.message || "";
          this.notificationService.error(
            $localize`:@@container.failedToRemoveTokenFrom:Failed to remove token from container. ${message}:MESSAGE:`
          );
          return throwError(() => error);
        })
      );
  }

  toggleAll(action: "activate" | "deactivate"): Observable<(PiResponse<boolean> | null)[] | null> {
    const data = this.containerDetails();

    if (!data || !Array.isArray(data.containers[0].tokens)) {
      this.notificationService.warning(
        $localize`:@@container.noValidTokensArrayFound:No valid tokens array found in data.`
      );
      return of(null);
    }

    const tokensForAction =
      action === "activate"
        ? data.containers[0].tokens.filter((token) => !token.active)
        : data.containers[0].tokens.filter((token) => token.active);

    if (tokensForAction.length === 0) {
      this.notificationService.warning($localize`:@@container.noTokensForAction:No tokens for action.`, {
        persistent: false
      });
      return of(null);
    }
    return forkJoin(
      tokensForAction.map((token: { serial: string; active: boolean; revoked: boolean }) => {
        return !token.revoked ? this.tokenService.toggleActive(token.serial, token.active) : of(null);
      })
    ).pipe(
      catchError((error) => {
        console.error("Failed to toggle all.", error);
        const message = error.error?.result?.error?.message || "";
        this.notificationService.error(
          $localize`:@@container.failedToToggleAll:Failed to toggle all. ${message}:MESSAGE:`
        );
        return throwError(() => error);
      })
    );
  }

  removeAll(containerSerial: string): Observable<PiResponse<boolean> | null> {
    const data = this.containerDetails();

    if (!data || !Array.isArray(data.containers[0].tokens)) {
      console.error("No valid tokens array found in data.", data);
      this.notificationService.warning(
        $localize`:@@container.noValidTokensArrayFound:No valid tokens array found in data.`
      );
      return of(null);
    }

    const tokensForAction = data.containers[0].tokens.map((token) => token.serial);

    if (tokensForAction.length === 0) {
      console.error("No tokens to remove. Returning []");
      this.notificationService.warning($localize`:@@container.noTokensToRemove:No tokens to remove.`, {
        persistent: false
      });
      return of(null);
    }

    const headers = this.authService.getHeaders();

    return this.http
      .post<PiResponse<boolean>>(
        `${this.containerBaseUrl}${encodeURIComponent(containerSerial)}/removeall`,
        { serial: tokensForAction.join(",") },
        { headers }
      )
      .pipe(
        catchError((error) => {
          console.error("Failed to remove all.", error);
          const message = error.error?.result?.error?.message || "";
          this.notificationService.error(
            $localize`:@@container.failedToRemoveAll:Failed to remove all. ${message}:MESSAGE:`
          );
          return throwError(() => error);
        })
      );
  }

  deleteContainer(containerSerial: string): Observable<PiResponse<boolean>> {
    const headers = this.authService.getHeaders();
    return this.http
      .delete<PiResponse<boolean>>(`${this.containerBaseUrl}${encodeURIComponent(containerSerial)}`, { headers })
      .pipe(
        catchError((error) => {
          console.error("Failed to delete container.", error);
          const message = error.error?.result?.error?.message || "";
          this.notificationService.error(
            $localize`:@@container.failedToDeleteContainer:Failed to delete container. ${message}:MESSAGE:`
          );
          return throwError(() => error);
        })
      );
  }

  deleteAllTokens(param: { containerSerial: string; serialList: string }): Observable<PiResponse<boolean>> {
    const headers = this.authService.getHeaders();
    return this.http
      .post<PiResponse<boolean>>(
        `${this.containerBaseUrl}${encodeURIComponent(param.containerSerial)}/removeall`,
        { serial: param.serialList },
        { headers }
      )
      .pipe(
        catchError((error) => {
          console.error("Failed to delete all tokens.", error);
          const message = error.error?.result?.error?.message || "";
          this.notificationService.error(
            $localize`:@@container.failedToDeleteAllTokens:Failed to delete all tokens. ${message}:MESSAGE:`
          );
          return throwError(() => error);
        })
      );
  }

  registerContainer(params: {
    container_serial: string;
    passphrase_user: boolean;
    passphrase_prompt: string;
    passphrase_response: string;
    rollover?: boolean;
  }): Observable<PiResponse<ContainerRegisterData>> {
    const headers = this.authService.getHeaders();
    return this.http
      .post<PiResponse<ContainerRegisterData>>(`${this.containerBaseUrl}register/initialize`, params, { headers })
      .pipe(
        catchError((error) => {
          console.error("Failed to register container.", error);
          const message = error.error?.result?.error?.message || "";
          this.notificationService.error(
            $localize`:@@container.failedToRegisterContainer:Failed to register container. ${message}:MESSAGE:`
          );
          return throwError(() => error);
        })
      );
  }

  unregister(containerSerial: string) {
    this.stopPolling();
    const headers = this.authService.getHeaders();
    return this.http
      .post<PiResponse<ContainerUnregisterData>>(
        `${this.containerBaseUrl}register/${encodeURIComponent(containerSerial)}/terminate`,
        {},
        { headers }
      )
      .pipe(
        catchError((error) => {
          console.error("Failed to unregister container.", error);
          const message = error.error?.result?.error?.message || "";
          this.notificationService.error(
            $localize`:@@container.failedToUnregisterContainer:Failed to unregister container. ${message}:MESSAGE:`
          );
          return throwError(() => error);
        })
      );
  }

  containerBelongsToUser(containerSerial: string): false | true | undefined {
    const serials = this.ownContainerSerials();
    if (!serials) {
      return undefined;
    }
    return serials.has(containerSerial);
  }

  stopPolling(): void {
    clearTimeout(this.pollingTimeoutId);
    this.isPollingActive.set(false);
    this.stopPolling$.next();
  }

  createContainer(createData: ContainerCreateData): Observable<PiResponse<ContainerCreateResult>> {
    const headers = this.authService.getHeaders();
    return this.http
      .post<PiResponse<ContainerCreateResult>>(`${this.containerBaseUrl}init`, createData, { headers })
      .pipe(
        catchError((error) => {
          console.error("Failed to create container.", error);
          const message = error.error?.result?.error?.message || "";
          this.notificationService.error(
            $localize`:@@container.failedToCreateContainer:Failed to create container. ${message}:MESSAGE:`
          );
          return throwError(() => error);
        })
      );
  }

  startPolling(containerSerial: string, isRollover = false): void {
    if (this.isPollingActive()) {
      return;
    }
    this.containerSerial.set(containerSerial);
    this.isRolloverPolling.set(isRollover);
    this.isPollingActive.set(true);
    // A reload keeps the loaded value while polling, a new request would drop it and blank the details page.
    // A reload is ignored while a request is running, whose answer may be from before the registration: setting the
    // value cancels that request.
    if (this.containerDetailsResource.isLoading()) {
      this.containerDetailsResource.set(this.containerDetailsResource.value());
    }
    this.containerDetailsResource.reload();
  }

  async compareWithTemplate() {
    const serial = this.containerSerial();
    const details = this.containerDetails();

    const container = details?.containers.find((c) => c.serial === serial);
    const templateName = container?.template;

    if (!serial || !templateName) {
      console.warn("Missing serial or template for comparison");
      return;
    }

    const headers = this.authService.getHeaders();
    const observable = this.http
      .get<PiResponse<TemplateComparisonResult>>(
        `${this.containerTemplateBaseUrl}${templateName}/compare?container_serial=${serial}`,
        { headers }
      )
      .pipe(
        catchError((error) => {
          const message = error.error?.result?.error?.message || "";
          this.notificationService.error(
            $localize`:@@container.failedToCompare:Failed to compare: ${message}:MESSAGE:`
          );
          return of(null);
        })
      );

    const result = await lastValueFrom(observable);
    this.templateComparison.set(result?.result?.value ?? null);
  }

  async compareContainersWithTemplates(containers: ContainerDetailData[]): Promise<ContainerTemplateComparisonRow[]> {
    return Promise.all(
      containers.map(async (container): Promise<ContainerTemplateComparisonRow> => {
        const templateName = container.template ?? "";
        if (!templateName) {
          return {
            additional: [],
            containerSerial: container.serial,
            equal: null,
            missing: [],
            templateName: ""
          };
        }

        try {
          const response = await lastValueFrom(
            this.http.get<PiResponse<TemplateComparisonResult>>(
              `${this.containerTemplateBaseUrl}${encodeURIComponent(templateName)}/compare`,
              {
                headers: this.authService.getHeaders(),
                params: { container_serial: container.serial }
              }
            )
          );
          const comparison = response.result?.value?.[container.serial];
          if (!comparison) {
            throw new Error(`No comparison result was returned for container ${container.serial}.`);
          }
          return {
            additional: comparison.tokens.additional,
            containerSerial: container.serial,
            equal: comparison.tokens.equal,
            missing: comparison.tokens.missing,
            templateName
          };
        } catch (error) {
          // One failed comparison must not hide the results of the other containers.
          return {
            additional: [],
            containerSerial: container.serial,
            equal: null,
            error: this.comparisonErrorMessage(error),
            missing: [],
            templateName
          };
        }
      })
    );
  }

  private comparisonErrorMessage(error: unknown): string {
    if (error instanceof HttpErrorResponse) {
      const serverMessage: unknown = (error.error as { result?: { error?: { message?: unknown } } } | null)?.result
        ?.error?.message;
      if (typeof serverMessage === "string" && serverMessage) {
        return serverMessage;
      }
      return error.message;
    }
    if (error instanceof Error && error.message) {
      return error.message;
    }
    return $localize`:@@container.unknownComparisonError:An unknown error occurred.`;
  }

  readonly templateComparison = linkedSignal<string, TemplateComparisonResult | null>({
    source: () => this.containerSerial(),
    computation: () => null
  });
}
