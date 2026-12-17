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
import { DatePipe } from "@angular/common";
import { RouterLink } from "@angular/router";
import { ROUTE_PATHS } from "@app/route_paths";
import { Component, computed, effect, ElementRef, inject, input, linkedSignal, viewChild } from "@angular/core";
import { MatButtonModule } from "@angular/material/button";
import { MatFormFieldModule } from "@angular/material/form-field";
import { MatIconModule } from "@angular/material/icon";
import { MatDividerModule } from "@angular/material/divider";
import { MatInput, MatInputModule } from "@angular/material/input";
import { MatMenuModule } from "@angular/material/menu";
import { MatPaginatorModule, PageEvent } from "@angular/material/paginator";
import { Sort } from "@angular/material/sort";
import { MatTableModule } from "@angular/material/table";
import { MatTooltipModule } from "@angular/material/tooltip";
import { ClearableInputComponent } from "@components/shared/clearable-input/clearable-input.component";
import { SimpleConfirmationDialogComponent } from "@components/shared/dialog/confirmation-dialog/confirmation-dialog.component";
import { FilterAutocompleteDirective } from "@components/shared/directives/filter-autocomplete.directive";
import { TooltipAriaLabelDirective } from "@components/shared/directives/tooltip-aria-label.directive";
import { FilterValueButtonComponent } from "@components/shared/filter-value-button/filter-value-button.component";
import { InfoHintComponent } from "@components/shared/info-hint/info-hint.component";
import { FilterByLabelPipe, SortByLabelPipe } from "@components/shared/pipes/aria-label.pipe";
import { TableStateComponent } from "@components/shared/table-state/table-state.component";
import { FilterValue } from "@core/models/filter_value/filter_value";
import { TableState } from "@core/models/table_state/table-state";
import {
  ApiClientService,
  ApiClientServiceInterface,
  ClientRememberedDevicesQuery,
  RememberedDevice,
  RememberedDeviceSortColumn,
  PARAMETER_ERROR_CODE,
  POLICY_ERROR_CODE,
  RememberedDevicesLoadError
} from "@services/api-client/api-client.service";
import { RememberedDevicesList } from "@services/api-client/remembered-devices-list";
import { AuthService, AuthServiceInterface } from "@services/auth/auth.service";
import { DialogService, DialogServiceInterface } from "@services/dialog/dialog.service";
import { IntegrationsService, IntegrationsServiceInterface } from "@services/integrations/integrations.service";
import { RealmService, RealmServiceInterface } from "@services/realm/realm.service";
import { TableUtilsService, TableUtilsServiceInterface } from "@services/table-utils/table-utils.service";
import { PaginatorCompactRangeDirective } from "@components/shared/directives/paginator-compact-range.directive";
import { Debouncer } from "@utils/debounce.utils";
import { filterMatchTooltip, inlineFilterHint } from "@utils/filter-hint.utils";
import { buildFilterParams, filterParamsEqual, withUser } from "@utils/filter.utils";

const FILTER_KEYS = ["user", "realm", "ip_address", "user_agent"];
// The backend looks a login up in the user store and matches it exactly, and a realm by its name
const EXACT_FILTER_KEYS = new Set(["user", "realm"]);
// The filter keys the revoke-all endpoint can apply
const REVOKE_ALL_KEYS = new Set(["realm", "user"]);
// The order the backend lists the devices in when no sort is sent
const DEFAULT_SORT: Sort = { active: "created_at", direction: "desc" };
// The error codes the backend answers a filter with that matches nothing: an invalid parameter, a realm out of scope
const FILTER_REJECTION_CODES = new Set([PARAMETER_ERROR_CODE, POLICY_ERROR_CODE]);
// The keys whose values are looked up, so a change to them is applied with enter only
const ENTER_ONLY_KEYS = ["user", "realm"];

@Component({
  selector: "app-api-client-remembered-devices",
  standalone: true,
  imports: [
    RouterLink,
    TooltipAriaLabelDirective,
    MatTableModule,
    MatButtonModule,
    MatIconModule,
    MatTooltipModule,
    MatFormFieldModule,
    MatInputModule,
    MatPaginatorModule,
    DatePipe,
    TableStateComponent,
    ClearableInputComponent,
    FilterAutocompleteDirective,
    FilterValueButtonComponent,
    InfoHintComponent,
    MatDividerModule,
    MatMenuModule,
    FilterByLabelPipe,
    SortByLabelPipe,
    PaginatorCompactRangeDirective
  ],
  templateUrl: "./api-client-remembered-devices.component.html",
  styleUrl: "./api-client-remembered-devices.component.scss"
})
export class ApiClientRememberedDevicesComponent {
  protected readonly apiClientService: ApiClientServiceInterface = inject(ApiClientService);
  protected readonly authService: AuthServiceInterface = inject(AuthService);
  protected readonly realmService: RealmServiceInterface = inject(RealmService);
  private readonly dialogService: DialogServiceInterface = inject(DialogService);
  protected readonly tableUtilsService: TableUtilsServiceInterface = inject(TableUtilsService);
  private readonly integrationsService: IntegrationsServiceInterface = inject(IntegrationsService);

  clientId = input.required<string>();

  // The filter and the sort order reset whenever the viewed client changes, so a stale filter from a previous client
  // (e.g. the router reusing this instance across a same-route client-to-client navigation) can't carry over. The
  // page index resets to the first page on that change and on every filter or sort change.
  readonly filter = linkedSignal({ source: () => this.clientId(), computation: () => new FilterValue() });
  private readonly filterDebouncer = new Debouncer(this.filter);
  // What the input holds, which runs ahead of the applied filter until a user or realm filter is applied with enter
  readonly filterDraft = this.filterDebouncer.draft;
  readonly sort = linkedSignal<string, Sort>({ source: () => this.clientId(), computation: () => DEFAULT_SORT });

  readonly realmOptions = computed(() => this.realmService.realmOptions());

  private readonly filterInput = viewChild<ElementRef<HTMLInputElement>>("filterInput");
  private readonly filterMatInput = viewChild(MatInput);

  // Column names for the labels of the filter and sort buttons in the headers
  readonly userLabel = $localize`:@@common.user:User`;
  readonly realmLabel = $localize`:@@common.realm:Realm`;
  readonly ipAddressLabel = $localize`:@@common.ipAddress:IP Address`;
  readonly userAgentLabel = $localize`:@@common.userAgent:User Agent`;
  readonly createdLabel = $localize`:@@token.created:Created`;
  readonly lastUsedLabel = $localize`:@@apiClient.lastUsed:Last Used`;
  readonly expiresLabel = $localize`:@@dashboard.expires:Expires`;

  readonly filterKeywords = FILTER_KEYS;
  readonly filterHint = inlineFilterHint();
  readonly filterMatchInfo = filterMatchTooltip(
    $localize`:@@apiClient.rememberedDevices:Remembered Devices`,
    FILTER_KEYS,
    (key) => EXACT_FILTER_KEYS.has(key)
  );

  // The known user agents, named by their integration
  readonly userAgentOptions = computed(() =>
    this.integrationsService.integrations().map((integration) => ({
      label: integration.label,
      value: integration.policy_value
    }))
  );

  private readonly filterParams = computed(
    () => buildFilterParams(this.filter().filterMap, FILTER_KEYS, EXACT_FILTER_KEYS),
    { equal: filterParamsEqual }
  );
  readonly realmFilter = computed(() => this.filterParams()["realm"] ?? "");
  readonly filterActive = computed(() => Object.keys(this.filterParams()).length > 0);
  // A login is only looked up in one realm, so a user filter needs a realm
  readonly userFilterWithoutRealm = computed(() => !!this.filterParams()["user"] && !this.realmFilter());
  // The applied filter cannot be sent, so the input is invalid
  readonly filterInvalid = computed(() => this.userFilterWithoutRealm());
  // The filter the shown devices were loaded with. An invalid filter is not sent, so the table keeps its rows and the
  // only change the user sees is the error on the filter input.
  private readonly loadedFilterParams = linkedSignal<
    { params: Record<string, string>; invalid: boolean },
    Record<string, string>
  >({
    source: () => ({ params: this.filterParams(), invalid: this.filterInvalid() }),
    computation: (source, previous) => (source.invalid && previous ? previous.value : source.params),
    equal: filterParamsEqual
  });
  // What "Revoke All" revokes: the endpoint narrows to a realm or to a user in a realm, so any other filter, or an
  // invalid one that the shown devices do not match, leaves it nothing it could revoke as shown (undefined)
  readonly revokeAllScope = computed<{ realm?: string; user?: string } | undefined>(() => {
    const params = this.filterParams();
    if (this.filterInvalid() || Object.keys(params).some((key) => !REVOKE_ALL_KEYS.has(key))) return undefined;
    return { realm: params["realm"], user: params["user"] };
  });
  readonly showApplyHint = computed(() => this.waitsForEnter(this.filterDraft().filterString));

  private readonly list = new RememberedDevicesList({
    apiClientService: this.apiClientService,
    scope: () => ({ clientId: this.clientId(), filter: this.loadedFilterParams(), sort: this.sort() }),
    request: () => {
      if (!this.clientId() || !this.authService.actionAllowed("remembered_device_list")) return undefined;
      const params = this.loadedFilterParams();
      const sort = this.sort();
      const query: ClientRememberedDevicesQuery = {
        realm: params["realm"],
        username: params["user"],
        ipAddress: params["ip_address"],
        userAgent: params["user_agent"]
      };
      query.sortBy = sort.active as RememberedDeviceSortColumn;
      query.sortDir = sort.direction === "asc" ? "asc" : "desc";
      return { clientId: this.clientId(), query };
    },
    // A filter the backend answers with a rejection matches no device: an invalid parameter, like a realm that does not
    // exist, or a realm the admin may not see, which the policy check refuses. The service's notification says why,
    // and the table shows its empty state for the filter. Every other error, like an unreachable user store, is a
    // failed load, and so is a rejection of a request without a filter, like a list right revoked after login.
    load: ({ clientId, query }, page) =>
      this.apiClientService.getRememberedDevices(clientId, { ...page, ...query }).catch((error: unknown) => {
        const code = error instanceof RememberedDevicesLoadError ? error.code : undefined;
        const filtered = [query.realm, query.username, query.ipAddress, query.userAgent].some(Boolean);
        if (filtered && code !== undefined && FILTER_REJECTION_CODES.has(code)) {
          return { devices: [], count: 0, prev: null, next: null };
        }
        throw error;
      }),
    pageSize: 50
  });

  pageIndex = this.list.pageIndex;
  pageSize = this.list.pageSize;
  pageSizeOptions = [10, 25, 50, 100];

  displayedColumns = [
    "user",
    "realm",
    "ip_address",
    "user_agent",
    "created_at",
    "last_used_at",
    "expires_at",
    "actions"
  ];

  readonly devices = this.list.devices;
  readonly count = this.list.count;

  readonly tableState = new TableState({
    resource: this.list.resource,
    count: () => this.count(),
    filterActive: () => this.filterActive(),
    allowed: () => this.authService.actionAllowed("remembered_device_list"),
    resetFilter: () => this.clearFilter()
  });

  constructor() {
    // The input has no form control Material could read an error from, so its error state is set here. That state
    // outlines the field in red, marks it aria-invalid and shows the mat-error in place of the hints.
    effect(() => {
      const filterInput = this.filterMatInput();
      if (!filterInput) return;
      filterInput.errorState = this.filterInvalid();
      filterInput.stateChanges.next();
    });
  }

  // A user is looked up in the user store, and a half-typed realm does not exist, so a changed user or realm is applied
  // with enter, not after every keystroke. Typing in the other keys still applies as usual. A filter menu or button
  // applies the held input together with its own change.
  onFilterInput(event: Event): void {
    const value = (event.target as HTMLInputElement).value;
    const typed = this.filter().copyWith({ value });
    if (this.waitsForEnter(value)) {
      this.filterDebouncer.hold(typed);
    } else {
      this.filterDebouncer.schedule(typed);
    }
  }

  // Whether the typed value sets a user or realm other than the applied one. Removing one needs no lookup.
  private waitsForEnter(value: string): boolean {
    const typed = this.filter().copyWith({ value });
    return ENTER_ONLY_KEYS.some((key) => {
      const typedValue = typed.getValueOfKey(key)?.trim() ?? "";
      return typedValue !== "" && typedValue !== (this.filter().getValueOfKey(key)?.trim() ?? "");
    });
  }

  applyFilterInput(event: Event): void {
    this.filterDebouncer.set(this.filter().copyWith({ value: (event.target as HTMLInputElement).value }));
  }

  clearFilter(): void {
    this.filterDebouncer.set(new FilterValue());
  }

  onKeywordClick(keyword: string): void {
    this.filterDebouncer.update((current) => current.toggleKey(keyword));
    this.filterInput()?.nativeElement.focus();
  }

  // The menu restores focus to its trigger once it closes, so focusing the input has to wait for that
  onAddCustomFilter(keyword: string): void {
    this.filterDebouncer.update((current) => current.addKey(keyword));
    setTimeout(() => this.filterInput()?.nativeElement.focus());
  }

  getFilterIconName(keyword: string): string {
    return this.filter().hasKey(keyword) ? "filter_alt_off" : "filter_alt";
  }

  setRealm(realm: string): void {
    this.filterDebouncer.update((current) => (realm ? current.addEntry("realm", realm) : current.removeKey("realm")));
  }

  setUserAgent(userAgent: string): void {
    this.filterDebouncer.update((current) =>
      userAgent ? current.addEntry("user_agent", userAgent) : current.removeKey("user_agent")
    );
  }

  // The default column toggles between its two directions: dropping its sort would only bring back the default
  onSortButtonClick(column: RememberedDeviceSortColumn): void {
    const current = this.sort();
    if (column === DEFAULT_SORT.active && current.active === column) {
      this.sort.set({ active: column, direction: current.direction === "desc" ? "asc" : "desc" });
      return;
    }
    this.tableUtilsService.onSortButtonClick(column, this.sort, DEFAULT_SORT);
  }

  ariaSort(column: RememberedDeviceSortColumn): "ascending" | "descending" | "none" {
    const { active, direction } = this.sort();
    if (active !== column || direction === "") {
      return "none";
    }
    return direction === "asc" ? "ascending" : "descending";
  }

  filterByUser(device: RememberedDevice): void {
    if (!device.user) return;
    const user = device.user;
    this.filterDebouncer.update((current) => withUser(current, user, device.realm));
  }

  userDevicesTooltip(): string {
    return $localize`:@@apiClient.revokeAllUserDevices:Revoke all of this user's remembered devices on this client`;
  }

  userLink(user: string): string[] {
    return [ROUTE_PATHS.USERS_DETAILS, user];
  }

  userQueryParams(device: RememberedDevice): { realm: string } {
    return { realm: device.realm ?? "" };
  }

  onPage(event: PageEvent): void {
    this.list.onPage(event);
  }

  revokeDevice(device: RememberedDevice): void {
    this.dialogService
      .openDialog({
        component: SimpleConfirmationDialogComponent,
        data: {
          title: $localize`:@@apiClient.revokeRememberedDevice:Revoke Remembered Device`,
          items: [this.deviceSummary(device)],
          itemType: "remembered-device",
          confirmAction: { label: $localize`:@@token.revoke:Revoke`, value: true, type: "destruct" }
        }
      })
      .afterClosed()
      .subscribe((result) => {
        if (result) {
          void this.apiClientService.revokeDevice(this.clientId(), device.device_id).then(() => {
            this.list.reloadAfterRevoke();
          });
        }
      });
  }

  // The device as its table row shows it, so it can be recognised in the confirmation.
  private deviceSummary(device: RememberedDevice): string {
    const account = `${device.user ?? device.user_id}@${device.realm}`;
    return [account, device.ip_address, device.user_agent].filter(Boolean).join(" · ");
  }

  // One user can hold several remembered devices on the same client (one per
  // browser/device they logged in from), so this revokes every one of them -
  // still only on the client being viewed.
  revokeAllForUser(device: RememberedDevice): void {
    if (!device.user) return;
    this.confirmRevokeAllForUser(device.user, device.realm);
  }

  private confirmRevokeAllForUser(user: string, realm: string): void {
    this.dialogService
      .openDialog({
        component: SimpleConfirmationDialogComponent,
        data: {
          title: $localize`:@@apiClient.revokeAllDevicesForUser:Revoke All Devices for User`,
          // The generated question would read "...revoke all for this user this remembered-device?".
          message: $localize`:@@apiClient.confirmRevokeAllUserDevices:Are you sure you want to revoke all remembered devices of ${user}:USER:@${realm}:REALM: on this client?`,
          items: [],
          itemType: "remembered-device",
          confirmAction: {
            label: $localize`:@@apiClient.revokeAllForThisUser:Revoke All for This User`,
            value: true,
            type: "destruct",
            className: "button-width-l"
          }
        }
      })
      .afterClosed()
      .subscribe((result) => {
        if (result) {
          void this.apiClientService
            .revokeAllForClient(this.clientId(), { realm, user })
            .then(() => this.list.reloadFromFirstPage());
        }
      });
  }

  revokeAllLabel(): string {
    const scope = this.revokeAllScope();
    if (scope?.user) return $localize`:@@apiClient.revokeAllForThisUser:Revoke All for This User`;
    if (scope?.realm) return $localize`:@@apiClient.revokeAllInThisRealm:Revoke All in This Realm`;
    return $localize`:@@apiClient.revokeAll:Revoke All`;
  }

  revokeAllDisabledTooltip(): string {
    return !this.revokeAllScope()
      ? $localize`:@@apiClient.revokeAllNotWithFilter:Clear the filter to revoke all remembered devices of this client`
      : "";
  }

  revokeAll(): void {
    const scope = this.revokeAllScope();
    if (this.count() === 0 || !scope) return;
    // A user filter always comes with its realm, see userFilterWithoutRealm
    if (scope.user && scope.realm) {
      this.confirmRevokeAllForUser(scope.user, scope.realm);
      return;
    }
    const realm = scope.realm;
    this.dialogService
      .openDialog({
        component: SimpleConfirmationDialogComponent,
        data: {
          title: realm
            ? $localize`:@@apiClient.revokeAllInRealm:Revoke All in Realm`
            : $localize`:@@apiClient.revokeAllRememberedDevices:Revoke All Remembered Devices`,
          items: [
            realm
              ? $localize`:@@apiClient.allDevicesForClientInRealm:All remembered devices for this client in realm ${realm}:REALM:`
              : $localize`:@@apiClient.allDevicesForClient:All remembered devices for this client`
          ],
          itemType: "remembered-device",
          // The realm variant of the label does not fit the default button width.
          confirmAction: {
            label: this.revokeAllLabel(),
            value: true,
            type: "destruct",
            className: realm ? "button-width-l" : undefined
          }
        }
      })
      .afterClosed()
      .subscribe((result) => {
        if (!result) return;
        void this.apiClientService
          .revokeAllForClient(this.clientId(), { realm: realm || undefined })
          .then(() => this.list.reloadFromFirstPage());
      });
  }
}
