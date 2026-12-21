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
import { TableActionsTriggerComponent } from "@components/shared/table-actions/table-actions-trigger.component";
import { TableAction, TableActionsComponent } from "@components/shared/table-actions/table-actions.component";
import { MatSuffix } from "@angular/material/form-field";
import { InfoHintComponent } from "@components/shared/info-hint/info-hint.component";
import { filterMatchTooltip } from "@utils/filter-hint.utils";
import { TableStateComponent } from "@components/shared/table-state/table-state.component";
import { TableState } from "@core/models/table_state/table-state";
import { DatePipe, NgClass } from "@angular/common";
import { Component, computed, ElementRef, inject, linkedSignal, ViewChild } from "@angular/core";
import { PiResponse } from "@app/app.component";
import { MatButtonModule } from "@angular/material/button";
import { MatCheckboxModule } from "@angular/material/checkbox";
import { MatError, MatFormField, MatHint, MatLabel } from "@angular/material/form-field";
import { MatIconModule } from "@angular/material/icon";
import { MatInput } from "@angular/material/input";
import { MatPaginatorModule, PageEvent } from "@angular/material/paginator";
import { MatTableDataSource, MatTableModule } from "@angular/material/table";
import { MatTooltipModule } from "@angular/material/tooltip";
import { ExpandableMessageComponent } from "@components/shared/expandable-message/expandable-message.component";
import { RouterLink } from "@angular/router";
import { ROUTE_PATHS } from "@app/route_paths";
import { FilterValue } from "@core/models/filter_value/filter_value";
import { ADMIN_INTERNAL_ROLE } from "@core/models/user_role/user-role";
import { ClearableInputComponent } from "@components/shared/clearable-input/clearable-input.component";
import { ErrorStateDirective } from "@components/shared/directives/error-state.directive";
import { PaginatorCompactRangeDirective } from "@components/shared/directives/paginator-compact-range.directive";
import { PaginatorPageSizeTooltipDirective } from "@components/shared/directives/paginator-page-size-tooltip.directive";
import { ScrollEdgesDirective } from "@components/shared/directives/scroll-edges.directive";
import { ScrollToTopDirective } from "@components/shared/directives/app-scroll-to-top.directive";
import { RefocusAfterReloadDirective } from "@components/shared/directives/refocus-after-reload.directive";
import { SimpleConfirmationDialogComponent } from "@components/shared/dialog/confirmation-dialog/confirmation-dialog.component";
import { FilterValueButtonComponent } from "@components/shared/filter-value-button/filter-value-button.component";
import { MultiSelectFilterComponent } from "@components/shared/multi-select-filter/multi-select-filter.component";
import { MultiSelectFilterOption } from "@components/shared/multi-select-filter/multi-select-filter-option";
import {
  ConditionalAccessStateService,
  ConditionalAccessStateServiceInterface,
  LockedUserEntry,
  LockedUsersPage,
  LOCKED_USERS_FILTER_KEYS
} from "@services/conditional-access-state/conditional-access-state.service";
import {
  AuthenticationLogService,
  AuthenticationLogServiceInterface
} from "@services/authentication-log/authentication-log.service";
import { AuthService, AuthServiceInterface } from "@services/auth/auth.service";
import { DialogService, DialogServiceInterface } from "@services/dialog/dialog.service";
import { NotificationService, NotificationServiceInterface } from "@services/notification/notification.service";
import { RealmService, RealmServiceInterface } from "@services/realm/realm.service";
import { ResolverService, ResolverServiceInterface } from "@services/resolver/resolver.service";
import { TableUtilsService, TableUtilsServiceInterface } from "@services/table-utils/table-utils.service";
import { UserRoleBadge, userRoleBadge } from "../user-roles";
import { from } from "rxjs";
import { concatMap, reduce } from "rxjs/operators";
import { TooltipAriaLabelDirective } from "@components/shared/directives/tooltip-aria-label.directive";

@Component({
  selector: "app-locked-users",
  templateUrl: "./locked-users.component.html",
  styleUrl: "./locked-users.component.scss",
  imports: [
    ErrorStateDirective,
    TableActionsComponent,
    TableActionsTriggerComponent,
    TooltipAriaLabelDirective,
    InfoHintComponent,
    MatSuffix,
    TableStateComponent,
    RefocusAfterReloadDirective,
    ScrollToTopDirective,
    MatTableModule,
    MatButtonModule,
    MatIconModule,
    MatTooltipModule,
    ExpandableMessageComponent,
    MatCheckboxModule,
    MatPaginatorModule,
    MatError,
    MatFormField,
    MatLabel,
    MatHint,
    MatInput,
    ClearableInputComponent,
    ScrollEdgesDirective,
    FilterValueButtonComponent,
    MultiSelectFilterComponent,
    RouterLink,
    NgClass,
    DatePipe,
    PaginatorPageSizeTooltipDirective,
    PaginatorCompactRangeDirective
  ]
})
export class LockedUsersComponent {
  // Every keyword is sent plain and the backend matches it exactly, unless the value itself contains a *.
  readonly filterMatchInfo = computed(() =>
    filterMatchTooltip($localize`:@@lockedUsers.lockedUser:Locked user`, LOCKED_USERS_FILTER_KEYS, () => true)
  );

  protected readonly casService: ConditionalAccessStateServiceInterface = inject(ConditionalAccessStateService);
  protected readonly authService: AuthServiceInterface = inject(AuthService);
  protected readonly authenticationLogService: AuthenticationLogServiceInterface = inject(AuthenticationLogService);
  protected readonly dialogService: DialogServiceInterface = inject(DialogService);
  protected readonly notificationService: NotificationServiceInterface = inject(NotificationService);
  protected readonly realmService: RealmServiceInterface = inject(RealmService);
  protected readonly resolverService: ResolverServiceInterface = inject(ResolverService);
  protected readonly tableUtilsService: TableUtilsServiceInterface = inject(TableUtilsService);
  protected readonly ROUTE_PATHS = ROUTE_PATHS;

  @ViewChild("filterHTMLInputElement", { static: false })
  filterInput!: ElementRef<HTMLInputElement>;

  readonly displayedColumns: string[] = [
    "select",
    "username",
    "realm",
    "resolver",
    "state",
    "cause",
    "lock_expires_at",
    "locked_at",
    "error_message"
  ];

  // Alias for the template (sort icon + sort handler fallback).
  readonly sort = this.casService.lockedUsersSort;

  // The resource throws on reading its value while it failed, which a filtered table stays mounted for
  private readonly lockedUsersPage = computed(() => ({
    resource: this.casService.lockedUsersResource.hasValue() ? this.casService.lockedUsersResource.value() : undefined,
    error: this.casService.lockedUsersResource.error()
  }));

  // Keep the previous total visible while a reload is in flight (mirrors the dataSource keep-previous).
  readonly totalLength = linkedSignal({
    source: this.lockedUsersPage,
    computation: ({ resource, error }, previous: { value: number } | undefined) =>
      error ? 0 : (resource?.result?.value?.count ?? previous?.value ?? 0)
  });

  readonly pageSizeOptions = computed(() => {
    const options = new Set(this.tableUtilsService.pageSizeOptions());
    options.add(this.casService.lockedUsersPageSize());
    return [...options].sort((a, b) => a - b);
  });

  // State filter options.
  readonly stateOptions: MultiSelectFilterOption[] = [
    { label: $localize`:@@lockedUsers.permanent:Permanent`, value: "permanent" },
    { label: $localize`:@@lockedUsers.temporary:Temporary`, value: "temporary" },
    { label: $localize`:@@lockedUsers.expired:Expired`, value: "expired" }
  ];

  // Lock cause filter options: who imposed the lock now in force.
  readonly causeOptions: MultiSelectFilterOption[] = [
    { label: $localize`:@@common.policy:Policy`, value: "POLICY" },
    { label: $localize`:@@common.manual:Manual`, value: "MANUAL" }
  ];

  // Keep the previously loaded rows visible while a reload is in flight
  readonly dataSource = linkedSignal({
    source: this.lockedUsersPage,
    computation: ({ resource, error }, previous: { value: MatTableDataSource<LockedUserEntry> } | undefined) => {
      if (error) {
        return new MatTableDataSource<LockedUserEntry>([]);
      }
      if (resource) {
        return new MatTableDataSource(resource.result?.value?.locked_users ?? []);
      }
      return previous?.value ?? new MatTableDataSource<LockedUserEntry>([]);
    }
  });

  // Selection resets whenever the underlying data changes.
  readonly selection = linkedSignal<PiResponse<LockedUsersPage> | undefined, LockedUserEntry[]>({
    source: () =>
      this.casService.lockedUsersResource.hasValue() ? this.casService.lockedUsersResource.value() : undefined,
    computation: () => []
  });

  protected readonly toolbarActions = computed<TableAction[]>(() => {
    const canReset = this.authService.actionAllowed("user_lock_reset");
    return [
      {
        id: "unlock",
        label: $localize`:@@common.unlock:Unlock`,
        tone: "secondary",
        width: "m",
        icon: "lock_open",
        visible: canReset,
        disabled: this.selection().length === 0,
        run: () => this.resetSelected()
      },
      {
        id: "delete-expired",
        label: $localize`:@@token.deleteExpired:Delete Expired`,
        tone: "delete-secondary",
        width: "l",
        icon: "delete_sweep",
        visible: canReset,
        run: () => this.deleteExpired()
      }
    ];
  });

  displayLogin(row: LockedUserEntry): string {
    return row.username || row.uid;
  }

  // The badge for a row that locks something other than an ordinary user, from the same table the authentication
  // log reads (see user-roles.ts); null for a user, who is the default and would wear one on nearly every row.
  roleBadge(row: LockedUserEntry): UserRoleBadge | null {
    return userRoleBadge(row.user_role);
  }

  // Whether this row locks a local database admin, who has no user page to link to and is unlocked by login name.
  isLocalAdmin(row: LockedUserEntry): boolean {
    return row.user_role === ADMIN_INTERNAL_ROLE;
  }

  // Pre-seeds the authentication-log filter with this row's identity - username, or uid for username-less rows, scoped
  // to the same realm/resolver - so the log shows only that principal's events; the template's routerLink does the
  // navigation.
  //
  // A local admin is filtered by login name and role instead: their row carries no realm or resolver, and sending
  // those empty would filter on an empty string, while the login name alone would pull in a same-named ordinary
  // user's events - the two the role keeps apart everywhere else.
  showAuthenticationLog(row: LockedUserEntry): void {
    if (this.isLocalAdmin(row)) {
      this.authenticationLogService.authenticationLogFilter.set(
        new FilterValue().addEntry("username", this.displayLogin(row)).addEntry("user_role", ADMIN_INTERNAL_ROLE)
      );
      return;
    }
    const identity = row.username
      ? new FilterValue().addEntry("username", row.username)
      : new FilterValue().addEntry("uid", row.uid);
    this.authenticationLogService.authenticationLogFilter.set(
      identity.addEntry("realm", row.realm).addEntry("resolver", row.resolver)
    );
  }

  // A stale row (an expired timed lock still on record, shown only with "Show expired") is no longer enforced:
  // not permanent and with no time left.
  isExpired(row: LockedUserEntry): boolean {
    return !row.permanent && row.seconds_remaining === 0;
  }

  // Lock-expiry status badge (same colours as the user-details page): red = permanent, orange = actively
  // locked (timed, not yet elapsed), green = expired (stale record).
  lockStateClass(row: LockedUserEntry): string {
    if (row.permanent) {
      return "highlight-false";
    }
    return this.isExpired(row) ? "highlight-true" : "highlight-warning";
  }

  lockStateLabel(row: LockedUserEntry): string {
    if (row.permanent) {
      return $localize`:@@lockedUsers.permanent:Permanent`;
    }
    return this.isExpired(row)
      ? $localize`:@@lockedUsers.expired:Expired`
      : $localize`:@@lockedUsers.temporary:Temporary`;
  }

  lockCauseLabel(row: LockedUserEntry): string {
    return row.lock_cause === "MANUAL" ? $localize`:@@common.manual:Manual` : $localize`:@@common.policy:Policy`;
  }

  isAllSelected(): boolean {
    const rows = this.dataSource().data;
    return rows.length > 0 && this.selection().length === rows.length;
  }

  toggleAllRows(): void {
    this.selection.set(this.isAllSelected() ? [] : [...this.dataSource().data]);
  }

  toggleRow(row: LockedUserEntry): void {
    const current = this.selection();
    this.selection.set(current.includes(row) ? current.filter((r) => r !== row) : [...current, row]);
  }

  // --- filtering: CSV values per key, wildcard/case-insensitive server-side) ---

  // Free-text main filter input: edit the whole FilterValue string (e.g. "usernames: alice realm: myrealm").
  handleFilterInput(event: Event): void {
    const value = (event.target as HTMLInputElement).value;
    this.casService.lockedUsersFilter.set(this.casService.lockedUsersFilter().copyWith({ value }));
  }

  // Empty panel in place of the whole table area when no user is locked.
  readonly tableState = new TableState({
    resource: this.casService.lockedUsersResource,
    count: () => this.totalLength(),
    filterActive: () => this.casService.lockedUsersFilter().isNotEmpty,
    filterInRequest: true,
    resetFilter: () => this.clearFilter()
  });

  clearFilter(): void {
    this.casService.lockedUsersFilter.set(this.casService.lockedUsersFilter().copyWith({ value: "" }));
  }

  selectedFilterValues(keyword: string): string[] {
    return this.splitCsv(this.casService.lockedUsersFilter().getValueOfKey(keyword));
  }

  setFilterValues(keyword: string, values: string[]): void {
    const current = this.casService.lockedUsersFilter();
    const next = values.length ? current.addEntry(keyword, values.join(",")) : current.removeKey(keyword);
    this.casService.lockedUsersFilter.set(next);
  }

  addFilterValue(keyword: string, value: string): void {
    const current = this.selectedFilterValues(keyword);
    if (!current.includes(value)) {
      this.setFilterValues(keyword, [...current, value]);
    }
  }

  // A message may contain commas, so it replaces the message filtered by instead of joining a list of them.
  filterByErrorMessage(message: string): void {
    this.casService.lockedUsersFilter.set(this.casService.lockedUsersFilter().addEntry("error_message", message));
  }

  // Header keyword button (e.g. username): one click toggles a `keyword:` term in the main filter input for
  // the admin to type a value into.
  onKeywordClick(keyword: string): void {
    this.casService.lockedUsersFilter.set(
      this.tableUtilsService.toggleKeywordInFilter({
        keyword,
        currentValue: this.casService.lockedUsersFilter()
      })
    );
    this.filterInput?.nativeElement.focus();
  }

  private splitCsv(value: string | undefined): string[] {
    return (value ?? "")
      .split(",")
      .map((entry) => entry.trim())
      .filter((entry) => entry.length > 0);
  }

  // --- sorting ---

  onSortClick(columnKey: string): void {
    this.tableUtilsService.onSortButtonClick(columnKey, this.casService.lockedUsersSort, {
      active: "locked_at",
      direction: ""
    });
  }

  // --- pagination (mat-paginator is 0-based; the service/API page is 1-based) ---

  onPageEvent(event: PageEvent): void {
    this.casService.lockedUsersPageSize.set(event.pageSize);
    this.casService.lockedUsersPageIndex.set(event.pageIndex + 1);
  }

  resetSelected(): void {
    const rows = this.selection();
    if (rows.length === 0) {
      return;
    }
    this.dialogService
      .openDialog({
        component: SimpleConfirmationDialogComponent,
        data: {
          title: $localize`:@@common.resetUserLock:Reset User Lock`,
          items: rows.map((row) => this.displayLogin(row)),
          itemType: "locked user",
          confirmAction: { label: $localize`:@@common.reset:Reset`, value: true, type: "destruct" }
        }
      })
      .afterClosed()
      .subscribe((confirmed) => {
        if (!confirmed) {
          return;
        }
        from(rows)
          .pipe(
            concatMap((row) =>
              // Every row is acted on by its own key, the local admin's included: theirs is the login name in uid,
              // with no realm or resolver, so the role is what tells the server which kind of row to look for.
              this.casService.resetUserLock(
                this.isLocalAdmin(row)
                  ? { uid: row.uid, userRole: ADMIN_INTERNAL_ROLE }
                  : { uid: row.uid, realm: row.realm, resolver: row.resolver }
              )
            ),
            reduce((count, success) => count + (success ? 1 : 0), 0)
          )
          .subscribe((count) => {
            if (count > 0) {
              this.notificationService.success($localize`:@@lockedUsers.resetUserLockS:Reset ${count} user lock(s).`);
            }
            this.casService.lockedUsersResource.reload();
          });
      });
  }

  deleteExpired(): void {
    // Generic confirmation only: the set of expired records is evaluated server-side at purge time, so a snapshot
    // listed here could be misleading (more may expire meanwhile); admins can inspect them via the "Expired" state
    // filter beforehand.
    this.dialogService
      .openDialog({
        component: SimpleConfirmationDialogComponent,
        data: {
          title: $localize`:@@lockedUsers.deleteExpiredLocks:Delete Expired Locks`,
          items: [],
          itemType: "expired lock record",
          message: $localize`:@@lockedUsers.permanentlyDeletesAllExpired:This permanently deletes all expired lock records from the database.`,
          confirmAction: { label: $localize`:@@common.delete:Delete`, value: true, type: "destruct" }
        }
      })
      .afterClosed()
      .subscribe((confirmed) => {
        if (!confirmed) {
          return;
        }
        this.casService.purgeUserLocks().subscribe((count) => {
          this.notificationService.success(
            $localize`:@@lockedUsers.deletedExpiredLockS:Deleted ${count} expired lock(s).`
          );
          this.casService.lockedUsersResource.reload();
        });
      });
  }

  protected readonly $localize = $localize;
}
