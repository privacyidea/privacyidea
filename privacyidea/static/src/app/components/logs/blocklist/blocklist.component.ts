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
import { TableStateComponent } from "@components/shared/table-state/table-state.component";
import { TableState } from "@core/models/table_state/table-state";
import { DatePipe, NgClass, TitleCasePipe } from "@angular/common";
import { computed, Component, inject, linkedSignal, signal, WritableSignal } from "@angular/core";
import { PiResponse } from "@app/app.component";
import { MatButtonModule } from "@angular/material/button";
import { MatCheckboxModule } from "@angular/material/checkbox";
import { MatFormField, MatHint, MatLabel } from "@angular/material/form-field";
import { MatIconModule } from "@angular/material/icon";
import { MatInput } from "@angular/material/input";
import { MatTableDataSource, MatTableModule } from "@angular/material/table";
import { MatTooltipModule } from "@angular/material/tooltip";
import { ExpandableMessageComponent } from "@components/shared/expandable-message/expandable-message.component";
import { Sort } from "@angular/material/sort";
import { RouterLink } from "@angular/router";
import { ROUTE_PATHS } from "@app/route_paths";
import { FilterValue } from "@core/models/filter_value/filter_value";
import { ClearableInputComponent } from "@components/shared/clearable-input/clearable-input.component";
import { ScrollEdgesDirective } from "@components/shared/directives/scroll-edges.directive";
import { ScrollToTopDirective } from "@components/shared/directives/app-scroll-to-top.directive";
import { RefocusAfterReloadDirective } from "@components/shared/directives/refocus-after-reload.directive";
import { SimpleConfirmationDialogComponent } from "@components/shared/dialog/confirmation-dialog/confirmation-dialog.component";
import {
  BlocklistEntry,
  ConditionalAccessStateService,
  ConditionalAccessStateServiceInterface
} from "@services/conditional-access-state/conditional-access-state.service";
import {
  AuthenticationLogService,
  AuthenticationLogServiceInterface
} from "@services/authentication-log/authentication-log.service";
import { AuthService, AuthServiceInterface } from "@services/auth/auth.service";
import { DialogService, DialogServiceInterface } from "@services/dialog/dialog.service";
import { NotificationService, NotificationServiceInterface } from "@services/notification/notification.service";
import { BlocklistBlockDialogComponent } from "./blocklist-block-dialog/blocklist-block-dialog.component";
import { from } from "rxjs";
import { concatMap, reduce } from "rxjs/operators";
import { TooltipAriaLabelDirective } from "@components/shared/directives/tooltip-aria-label.directive";
import { AriaSort } from "@services/table-utils/table-utils.service";

@Component({
  selector: "app-blocklist",
  templateUrl: "./blocklist.component.html",
  styleUrl: "./blocklist.component.scss",
  imports: [
    TableActionsComponent,
    TableActionsTriggerComponent,
    TooltipAriaLabelDirective,
    TableStateComponent,
    RefocusAfterReloadDirective,
    ScrollToTopDirective,
    MatTableModule,
    MatButtonModule,
    MatIconModule,
    MatTooltipModule,
    ExpandableMessageComponent,
    MatCheckboxModule,
    MatFormField,
    MatLabel,
    MatHint,
    MatInput,
    ClearableInputComponent,
    ScrollEdgesDirective,
    RouterLink,
    DatePipe,
    TitleCasePipe,
    NgClass
  ]
})
export class BlocklistComponent {
  protected readonly casService: ConditionalAccessStateServiceInterface = inject(ConditionalAccessStateService);
  protected readonly authService: AuthServiceInterface = inject(AuthService);
  protected readonly authenticationLogService: AuthenticationLogServiceInterface = inject(AuthenticationLogService);
  protected readonly dialogService: DialogServiceInterface = inject(DialogService);
  protected readonly notificationService: NotificationServiceInterface = inject(NotificationService);
  protected readonly ROUTE_PATHS = ROUTE_PATHS;

  readonly displayedColumns: string[] = [
    "select",
    "identifier",
    "state",
    "cause",
    "block_expires_at",
    "blocked_at",
    "error_message"
  ];

  // Keep the previous rows while a reload is in flight to avoid flicker.
  readonly dataSource = linkedSignal<PiResponse<BlocklistEntry[]> | undefined, MatTableDataSource<BlocklistEntry>>({
    source: () =>
      this.casService.blocklistResource.hasValue() ? this.casService.blocklistResource.value() : undefined,
    computation: (resource, previous) => {
      if (resource) {
        const dataSource = new MatTableDataSource(this.sortRows(resource.result?.value ?? []));
        dataSource.filterPredicate = this.blockFilterPredicate();
        // Re-apply the active filter: a reload builds a new data source, whose filter would otherwise
        // start out empty while the input still shows the filter text.
        dataSource.filter = this.normalizedFilter();
        return dataSource;
      }
      return previous?.value ?? new MatTableDataSource<BlocklistEntry>([]);
    }
  });

  // Selection resets whenever the underlying data changes.
  readonly selection = linkedSignal<PiResponse<BlocklistEntry[]> | undefined, BlocklistEntry[]>({
    source: () =>
      this.casService.blocklistResource.hasValue() ? this.casService.blocklistResource.value() : undefined,
    computation: () => []
  });

  protected readonly toolbarActions = computed<TableAction[]>(() => {
    const canReset = this.authService.actionAllowed("blocklist_reset");
    return [
      {
        id: "block",
        label: $localize`:@@blocklist.blockIp:Block IP`,
        tone: "secondary",
        width: "m",
        icon: "lock",
        visible: this.authService.actionAllowed("blocklist_set"),
        run: () => this.blockIp()
      },
      {
        id: "unblock",
        label: $localize`:@@blocklist.unblock:Unblock`,
        tone: "secondary",
        width: "l",
        icon: "lock_open",
        visible: canReset,
        disabled: this.selection().length === 0,
        run: () => this.removeSelected()
      },
      {
        id: "delete-expired",
        label: $localize`:@@token.deleteExpired:Delete Expired`,
        tone: "delete-secondary",
        width: "l",
        icon: "delete_sweep",
        visible: canReset,
        run: () => this.cleanUpExpired()
      }
    ];
  });

  readonly filterText = signal("");
  readonly sort: WritableSignal<Sort> = signal({ active: "identifier", direction: "asc" });

  // Pre-seeds the authentication-log filter with this entry's source IP, so the log shows only that IP's events; the
  // template's routerLink does the navigation.
  showAuthenticationLog(row: BlocklistEntry): void {
    this.authenticationLogService.authenticationLogFilter.set(new FilterValue().addEntry("source_ip", row.identifier));
  }

  blockState(row: BlocklistEntry): string {
    if (row.permanent) {
      return "permanent";
    }
    return (row.seconds_remaining ?? 0) === 0 ? "expired" : "temporary";
  }

  blockCauseLabel(row: BlocklistEntry): string {
    return row.block_cause === "MANUAL" ? $localize`:@@common.manual:Manual` : $localize`:@@common.policy:Policy`;
  }

  // Add an IP to the blocklist by hand. A never-block address is refused by the backend, and the
  // explanation reaches the admin as a notification rather than as a silently missing row.
  blockIp(): void {
    this.dialogService
      .openDialog({ component: BlocklistBlockDialogComponent })
      .afterClosed()
      .subscribe({
        next: (result) => {
          if (!result) {
            return;
          }
          this.casService
            .addBlocklistEntry({ ip: result.ip, duration_seconds: result.durationSeconds ?? undefined })
            .subscribe({
              next: (entry) => {
                if (entry) {
                  this.casService.blocklistResource.reload();
                }
              }
            });
        }
      });
  }

  blockFilterPredicate() {
    return (element: BlocklistEntry, filterValue: string): boolean => {
      if (!filterValue) {
        return true;
      }

      const lowerFilter = filterValue.toLowerCase();
      return (
        element.identifier.toLowerCase().includes(lowerFilter) ||
        element.blocked_at.toLowerCase().includes(lowerFilter) ||
        (element.block_expires_at ?? "").toLowerCase().includes(lowerFilter) ||
        this.blockState(element).toLowerCase().includes(lowerFilter) ||
        this.blockCauseLabel(element).toLowerCase().includes(lowerFilter) ||
        // The wording this address is being shown, so an admin can find every block still quoting a message
        // they have since changed.
        (element.error_message ?? "").toLowerCase().includes(lowerFilter)
      );
    };
  }

  isExpired(row: BlocklistEntry): boolean {
    return !row.permanent && (row.seconds_remaining ?? 0) === 0;
  }

  blockStateClass(row: BlocklistEntry): string {
    if (row.permanent) {
      return "highlight-false";
    }
    return this.isExpired(row) ? "highlight-true" : "highlight-warning";
  }

  onSortEvent(columnKey: string): void {
    const current = this.sort();
    let direction: Sort["direction"] = "asc";

    if (current.active === columnKey) {
      if (current.direction === "asc") {
        direction = "desc";
      } else if (current.direction === "desc") {
        direction = "";
      }
    }

    this.sort.set(direction ? { active: columnKey, direction } : { active: "identifier", direction: "asc" });
    const ds = this.dataSource();
    ds.data = this.sortRows([...ds.data]);
    ds.filter = this.normalizedFilter();
  }

  ariaSort(columnKey: string): AriaSort {
    const current = this.sort();
    if (current.active !== columnKey || !current.direction) {
      return "none";
    }
    return current.direction === "asc" ? "ascending" : "descending";
  }

  getSortIcon(columnKey: string): string {
    const current = this.sort();
    if (current.active !== columnKey || !current.direction) {
      return "unfold_more";
    }
    return current.direction === "asc" ? "keyboard_arrow_upward" : "keyboard_arrow_downward";
  }

  private sortRows(rows: BlocklistEntry[]): BlocklistEntry[] {
    const { active, direction } = this.sort();
    if (!direction) {
      return rows;
    }

    const sortedRows = [...rows];
    const dir = direction === "asc" ? 1 : -1;
    sortedRows.sort((a, b) =>
      this.compareValues(this.sortValueForKey(a, active), this.sortValueForKey(b, active), dir)
    );
    return sortedRows;
  }

  private sortValueForKey(row: BlocklistEntry, key: string): string | number {
    switch (key) {
      case "state":
        return this.blockState(row);
      case "cause":
        return this.blockCauseLabel(row).toLowerCase();
      case "block_expires_at":
      case "blocked_at": {
        const timestamp = Date.parse(String((row as unknown as Record<string, unknown>)[key] ?? ""));
        return Number.isNaN(timestamp) ? "" : timestamp;
      }
      default:
        return String((row as unknown as Record<string, unknown>)[key] ?? "").toLowerCase();
    }
  }

  private compareValues(a: string | number, b: string | number, dir: 1 | -1): number {
    if (typeof a === "number" && typeof b === "number") {
      return (a - b) * dir;
    }
    if (a < b) return -1 * dir;
    if (a > b) return 1 * dir;
    return 0;
  }

  isAllSelected(): boolean {
    const rows = this.dataSource().data;
    return rows.length > 0 && this.selection().length === rows.length;
  }

  toggleAllRows(): void {
    this.selection.set(this.isAllSelected() ? [] : [...this.dataSource().data]);
  }

  toggleRow(row: BlocklistEntry): void {
    const current = this.selection();
    this.selection.set(current.includes(row) ? current.filter((r) => r !== row) : [...current, row]);
  }

  // --- filtering ---

  private normalizedFilter(): string {
    return this.filterText().trim().toLowerCase();
  }

  handleFilterInput(event: Event): void {
    this.filterText.set((event.target as HTMLInputElement).value);
    this.dataSource().filter = this.normalizedFilter();
  }

  // Empty panel in place of the whole table area when no IP is blocked. The filter runs on the loaded
  // rows, so the unfiltered count decides.
  readonly tableState = new TableState({
    resource: this.casService.blocklistResource,
    count: () => this.casService.blocklistResource.value()?.result?.value?.length ?? 0,
    filterActive: () => this.filterText().length > 0,
    resetFilter: () => this.clearFilter()
  });

  clearFilter(): void {
    this.filterText.set("");
    this.dataSource().filter = "";
  }

  // --- bulk actions ---

  removeSelected(): void {
    const rows = this.selection();
    if (rows.length === 0) {
      return;
    }
    this.dialogService
      .openDialog({
        component: SimpleConfirmationDialogComponent,
        data: {
          title: $localize`:@@blocklist.removeBlocklistEntries:Remove Blocklist Entries`,
          items: rows.map((row) => row.identifier),
          itemType: "blocklist entry",
          confirmAction: { label: $localize`:@@container.remove:Remove`, value: true, type: "destruct" }
        }
      })
      .afterClosed()
      .subscribe((confirmed) => {
        if (!confirmed) {
          return;
        }
        from(rows)
          .pipe(
            concatMap((row) => this.casService.removeBlocklistEntry(row)),
            reduce((count, success) => count + (success ? 1 : 0), 0)
          )
          .subscribe((count) => {
            if (count > 0) {
              this.notificationService.success(
                $localize`:@@blocklist.removedBlocklistEntryS:Removed ${count} blocklist entry(s).`
              );
            }
            this.casService.blocklistResource.reload();
          });
      });
  }

  cleanUpExpired(): void {
    this.dialogService
      .openDialog({
        component: SimpleConfirmationDialogComponent,
        data: {
          title: $localize`:@@blocklist.cleanUpExpiredEntries:Clean Up Expired Entries`,
          items: [],
          itemType: "expired blocklist entry",
          message: $localize`:@@blocklist.permanentlyDeletesAllExpired:This permanently deletes all expired blocklist entries from the database.`,
          confirmAction: { label: $localize`:@@blocklist.cleanUp:Clean Up`, value: true, type: "destruct" }
        }
      })
      .afterClosed()
      .subscribe((confirmed) => {
        if (!confirmed) {
          return;
        }
        this.casService.purgeBlocklist().subscribe((count) => {
          this.notificationService.success(
            $localize`:@@blocklist.deletedExpiredBlocklistEntry:Deleted ${count} expired blocklist entry(s).`
          );
          this.casService.blocklistResource.reload();
        });
      });
  }
}
