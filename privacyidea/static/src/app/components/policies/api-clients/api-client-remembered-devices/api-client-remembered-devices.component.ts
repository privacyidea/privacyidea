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
import { Component, computed, ElementRef, inject, input, linkedSignal, viewChild } from "@angular/core";
import { form, FormField } from "@angular/forms/signals";
import { MatButtonModule } from "@angular/material/button";
import { MatFormFieldModule } from "@angular/material/form-field";
import { MatIconModule } from "@angular/material/icon";
import { MatDividerModule } from "@angular/material/divider";
import { MatInputModule } from "@angular/material/input";
import { MatMenuModule } from "@angular/material/menu";
import { MatPaginatorModule, PageEvent } from "@angular/material/paginator";
import { MatSelectModule } from "@angular/material/select";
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
  RememberedDeviceSortColumn
} from "@services/api-client/api-client.service";
import { RememberedDevicesList } from "@services/api-client/remembered-devices-list";
import { AuthService, AuthServiceInterface } from "@services/auth/auth.service";
import { ContentService, ContentServiceInterface } from "@services/content/content.service";
import { DialogService, DialogServiceInterface } from "@services/dialog/dialog.service";
import { IntegrationsService, IntegrationsServiceInterface } from "@services/integrations/integrations.service";
import { RealmService, RealmServiceInterface } from "@services/realm/realm.service";
import { TableUtilsService, TableUtilsServiceInterface } from "@services/table-utils/table-utils.service";
import { Debouncer } from "@utils/debounce.utils";
import { filterMatchTooltip, inlineFilterHint } from "@utils/filter-hint.utils";
import { buildFilterParams, filterParamsEqual } from "@utils/filter.utils";

const FILTER_KEYS = ["user", "ip_address", "user_agent"];
// The backend looks a login up in the user store and matches it exactly
const EXACT_FILTER_KEYS = new Set(["user"]);
// No direction: the backend's default order, newest first, without any column showing as sorted
const DEFAULT_SORT: Sort = { active: "created_at", direction: "" };
const USER_KEYWORD_RE = /(^|\s)user:/i;

@Component({
  selector: "app-api-client-remembered-devices",
  standalone: true,
  imports: [
    FormField,
    TooltipAriaLabelDirective,
    MatTableModule,
    MatButtonModule,
    MatIconModule,
    MatTooltipModule,
    MatFormFieldModule,
    MatInputModule,
    MatSelectModule,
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
    SortByLabelPipe
  ],
  templateUrl: "./api-client-remembered-devices.component.html",
  styleUrl: "./api-client-remembered-devices.component.scss"
})
export class ApiClientRememberedDevicesComponent {
  protected readonly apiClientService: ApiClientServiceInterface = inject(ApiClientService);
  protected readonly authService: AuthServiceInterface = inject(AuthService);
  protected readonly contentService: ContentServiceInterface = inject(ContentService);
  protected readonly realmService: RealmServiceInterface = inject(RealmService);
  private readonly dialogService: DialogServiceInterface = inject(DialogService);
  protected readonly tableUtilsService: TableUtilsServiceInterface = inject(TableUtilsService);
  private readonly integrationsService: IntegrationsServiceInterface = inject(IntegrationsService);

  clientId = input.required<string>();

  // The realm filter, the keyword filter and the sort order reset whenever the viewed client changes, so a stale
  // filter from a previous client (e.g. the router reusing this instance across a same-route client-to-client
  // navigation) can't carry over. The page index resets to the first page on that change and on every filter or
  // sort change.
  realmFilter = linkedSignal({ source: () => this.clientId(), computation: () => "" });
  realmFilterForm = form(this.realmFilter);

  // The applied keyword filter
  readonly filter = linkedSignal({ source: () => this.clientId(), computation: () => new FilterValue() });
  private readonly filterDebouncer = new Debouncer(this.filter);
  readonly filterDraft = this.filterDebouncer.draft;
  // What the input holds, which runs ahead of the applied filter until a user filter is applied with enter
  readonly filterInputValue = linkedSignal({ source: () => this.filter().filterString, computation: (value) => value });
  readonly sort = linkedSignal<string, Sort>({ source: () => this.clientId(), computation: () => DEFAULT_SORT });

  private readonly filterInput = viewChild<ElementRef<HTMLInputElement>>("filterInput");

  // Column names for the labels of the filter and sort buttons in the headers
  readonly userLabel = $localize`:@@common.user:User`;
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
  readonly keywordFilterActive = computed(() => Object.keys(this.filterParams()).length > 0);
  // A login is only looked up in one realm, so a user filter needs a realm
  readonly userFilterWithoutRealm = computed(() => !!this.filterParams()["user"] && !this.realmFilter());
  readonly showApplyHint = computed(
    () =>
      this.filterInputValue().trim() !== this.filter().filterString.trim() &&
      USER_KEYWORD_RE.test(this.filterInputValue())
  );

  private readonly list = new RememberedDevicesList({
    apiClientService: this.apiClientService,
    scope: () => ({
      clientId: this.clientId(),
      realm: this.realmFilter(),
      filter: this.filterParams(),
      sort: this.sort()
    }),
    request: () => {
      if (!this.clientId() || !this.authService.actionAllowed("remembered_device_list")) return undefined;
      if (this.userFilterWithoutRealm()) return undefined;
      const params = this.filterParams();
      const sort = this.sort();
      const query: ClientRememberedDevicesQuery = {
        realm: this.realmFilter() || undefined,
        username: params["user"],
        ipAddress: params["ip_address"],
        userAgent: params["user_agent"]
      };
      if (sort.direction) {
        query.sortBy = sort.active as RememberedDeviceSortColumn;
        query.sortDir = sort.direction;
      }
      return { clientId: this.clientId(), query };
    },
    load: ({ clientId, query }, page) => this.apiClientService.getRememberedDevices(clientId, { ...page, ...query }),
    pageSize: 50
  });

  pageIndex = this.list.pageIndex;
  pageSize = this.list.pageSize;
  pageSizeOptions = [10, 25, 50, 100];

  displayedColumns = ["user", "ip_address", "user_agent", "created_at", "last_used_at", "expires_at", "actions"];

  realmOptions = computed(() => this.realmService.realmOptions());

  readonly devices = this.list.devices;
  readonly count = this.list.count;

  readonly tableState = new TableState({
    resource: this.list.resource,
    count: () => this.count(),
    filterActive: () => !!this.realmFilter() || this.keywordFilterActive(),
    allowed: () => this.authService.actionAllowed("remembered_device_list"),
    resetFilter: () => {
      this.realmFilter.set("");
      this.clearFilter();
    }
  });

  // A user is looked up in the user store, so a user filter is applied with enter, not after every keystroke
  onFilterInput(event: Event): void {
    const value = (event.target as HTMLInputElement).value;
    this.filterInputValue.set(value);
    if (!USER_KEYWORD_RE.test(value)) {
      this.filterDebouncer.schedule(this.filter().copyWith({ value }));
    }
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

  getFilterIconName(keyword: string): string {
    return this.filter().hasKey(keyword) ? "filter_alt_off" : "filter_alt";
  }

  setUserAgent(userAgent: string): void {
    this.filterDebouncer.update((current) =>
      userAgent ? current.addEntry("user_agent", userAgent) : current.removeKey("user_agent")
    );
  }

  onSortButtonClick(column: RememberedDeviceSortColumn): void {
    this.tableUtilsService.onSortButtonClick(column, this.sort, DEFAULT_SORT);
  }

  filterByUser(device: RememberedDevice): void {
    if (!device.user) return;
    const user = device.user;
    this.realmFilter.set(device.realm);
    this.filterDebouncer.update((current) => current.addEntry("user", user));
  }

  userDevicesTooltip(): string {
    return $localize`:@@apiClient.revokeAllUserDevices:Revoke all of this user's remembered devices on this client`;
  }

  goToUser(device: RememberedDevice): void {
    if (!device.user) return;
    this.contentService.userSelected(device.user, device.realm);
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
    const user = device.user;
    this.dialogService
      .openDialog({
        component: SimpleConfirmationDialogComponent,
        data: {
          title: $localize`:@@apiClient.revokeAllDevicesForUser:Revoke All Devices for User`,
          // The generated question would read "...revoke all for this user this remembered-device?".
          message: $localize`:@@apiClient.confirmRevokeAllUserDevices:Are you sure you want to revoke all remembered devices of ${user}:USER:@${device.realm}:REALM: on this client?`,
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
            .revokeAllForClient(this.clientId(), { realm: device.realm, user })
            .then(() => this.list.reloadFromFirstPage());
        }
      });
  }

  revokeAllLabel(): string {
    return this.realmFilter()
      ? $localize`:@@apiClient.revokeAllInThisRealm:Revoke All in This Realm`
      : $localize`:@@apiClient.revokeAll:Revoke All`;
  }

  revokeAllDisabledTooltip(): string {
    return this.keywordFilterActive()
      ? $localize`:@@apiClient.revokeAllNotWithFilter:Clear the filter to revoke all remembered devices of this client`
      : "";
  }

  revokeAll(): void {
    // The revoke does not apply the keyword filter, so it would revoke more devices than the table shows
    if (this.count() === 0 || this.keywordFilterActive()) return;
    const realm = this.realmFilter();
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
