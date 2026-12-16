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

import { Router, RouterLink } from "@angular/router";
import { NgClass, NgTemplateOutlet } from "@angular/common";
import {
  AfterViewInit,
  Component,
  computed,
  ElementRef,
  inject,
  input,
  linkedSignal,
  signal,
  ViewChild,
  WritableSignal
} from "@angular/core";
import { MatButton, MatIconButton } from "@angular/material/button";
import { MatIconModule } from "@angular/material/icon";
import { MatInput } from "@angular/material/input";
import { MatPaginator, MatPaginatorModule } from "@angular/material/paginator";
import { MatFormField, MatLabel } from "@angular/material/select";
import { Sort } from "@angular/material/sort";
import {
  MatCell,
  MatHeaderCell,
  MatHeaderRow,
  MatRow,
  MatTable,
  MatTableDataSource,
  MatTableModule
} from "@angular/material/table";
import { MatTooltipModule } from "@angular/material/tooltip";
import { ContainerAddTokensDialogComponent } from "@components/container/container-details/container-add-tokens-dialog/container-add-tokens-dialog.component";
import { ContainerDetailsTokenActionsComponent } from "@components/container/container-details/container-details-token-actions/container-details-token-actions.component";
import { ClearableInputComponent } from "@components/shared/clearable-input/clearable-input.component";
import { CopyableComponent } from "@components/shared/copyable/copyable.component";
import { SimpleConfirmationDialogComponent } from "@components/shared/dialog/confirmation-dialog/confirmation-dialog.component";
import { TableStateComponent } from "@components/shared/table-state/table-state.component";
import { TableState } from "@core/models/table_state/table-state";
import { AuthService, AuthServiceInterface } from "@services/auth/auth.service";
import {
  ContainerDetailToken,
  ContainerService,
  ContainerServiceInterface
} from "@services/container/container.service";
import { ROUTE_PATHS } from "@app/route_paths";
import { DialogService, DialogServiceInterface } from "@services/dialog/dialog.service";
import { NotificationService, NotificationServiceInterface } from "@services/notification/notification.service";
import { TableUtilsService, TableUtilsServiceInterface } from "@services/table-utils/table-utils.service";
import { TokenService, TokenServiceInterface } from "@services/token/token.service";
import { TooltipAriaLabelDirective } from "@components/shared/directives/tooltip-aria-label.directive";
import { SortByLabelPipe } from "@components/shared/pipes/aria-label.pipe";
import { ScrollFocusableDirective } from "@components/shared/directives/scroll-focusable.directive";
import { TruncationTooltipDirective } from "@components/shared/directives/truncation-tooltip.directive";
import { TokenActiveToggleComponent } from "@components/token/token-active-toggle/token-active-toggle.component";
import { DetailsCardComponent } from "@components/shared/details-shared/details-card/details-card.component";

type ComparisonStatus = "excess" | "missing" | "correct";

interface ContainerDetailTokenData {
  token: ContainerDetailToken;
  columnKey: string;
  status: ComparisonStatus;
}

@Component({
  selector: "app-container-details-token-table",
  imports: [
    NgTemplateOutlet,
    DetailsCardComponent,
    TruncationTooltipDirective,
    TokenActiveToggleComponent,
    RouterLink,
    ScrollFocusableDirective,
    SortByLabelPipe,
    TooltipAriaLabelDirective,
    MatCell,
    MatFormField,
    MatHeaderCell,
    MatHeaderRow,
    MatLabel,
    MatRow,
    MatTable,
    MatTableModule,
    MatButton,
    MatIconButton,
    CopyableComponent,
    MatPaginatorModule,
    NgClass,
    MatIconModule,
    MatTooltipModule,
    MatInput,
    ClearableInputComponent,
    ContainerDetailsTokenActionsComponent,
    TableStateComponent
  ],
  templateUrl: "./container-details-token-table.component.html",
  styleUrl: "./container-details-token-table.component.scss"
})
export class ContainerDetailsTokenTableComponent implements AfterViewInit {
  protected readonly dialogService: DialogServiceInterface = inject(DialogService);
  protected readonly containerService: ContainerServiceInterface = inject(ContainerService);
  protected readonly tokenService: TokenServiceInterface = inject(TokenService);
  protected readonly tableUtilsService: TableUtilsServiceInterface = inject(TableUtilsService);
  protected readonly ROUTE_PATHS = ROUTE_PATHS;
  protected readonly authService: AuthServiceInterface = inject(AuthService);
  protected readonly notificationService: NotificationServiceInterface = inject(NotificationService);
  private readonly router = inject(Router);

  readonly columnsKeyMap = this.tableUtilsService.pickColumns("serial", "tokentype", "active", "username");
  // Width tier of each data column (see the col-width-* classes in styles.scss). In this table the stylesheet narrows
  // the s columns, so that they and the 118px actions column fill the l card.
  readonly columnWidths: Record<string, "s" | "m" | "l" | "xl"> = {
    serial: "s",
    tokentype: "s",
    active: "s",
    username: "s"
  };
  readonly columnKeys = [...this.tableUtilsService.getColumnKeys(this.columnsKeyMap)];
  displayedColumns: string[] = [...this.columnKeys, "actions"];
  pageSize = 5;
  pageSizeOptions = this.tableUtilsService.pageSizeOptions;
  pageIndex = this.tokenService.pageIndex;
  containerTokenData = input.required<MatTableDataSource<ContainerDetailToken, MatPaginator>>();

  filterValue = signal("");
  containerSerial = this.containerService.containerSerial;

  assignedUser: WritableSignal<{
    user_realm: string;
    user_name: string;
    user_resolver: string;
    user_id: string;
  }> = linkedSignal({
    source: () => this.containerService.containerDetails(),
    computation: (source) =>
      source.containers[0]?.users[0] ?? {
        user_realm: "",
        user_name: "",
        user_resolver: "",
        user_id: ""
      }
  });
  tokenSerial = this.tokenService.tokenSerial;
  // The paginator shows only while there is more than one row, so it comes and goes with the rows. The table pages
  // with the one currently shown, and with none while it is hidden: added rows are then paged, and a paginator that
  // went away does not stay. A decorator query on purpose: the table renders its rows while the data source is
  // computed, and a signal query would then be marked as changed inside that computation, which Angular refuses.
  @ViewChild(MatPaginator) set paginator(paginator: MatPaginator | undefined) {
    this.tableDataSource.paginator = paginator ?? null;
  }
  sort = signal({ active: "serial", direction: "asc" } as Sort);
  apiFilterKeys = this.tokenService.apiFilterKeys;
  @ViewChild("filterInput", { static: false }) filterInput!: ElementRef<HTMLInputElement>;

  protected readonly sortedData = computed(() => {
    const source = this.containerTokenData();
    const data = source?.data ?? [];
    return this.tableUtilsService.clientsideSortTokenData([...data], this.sort());
  });

  // The one data source of the table, which the computation below fills with the current rows.
  private readonly tableDataSource = new MatTableDataSource<ContainerDetailTokenData>([]);
  dataSource: WritableSignal<MatTableDataSource<ContainerDetailTokenData>> = linkedSignal({
    source: () => {
      return {
        sortedData: this.sortedData(),
        comparison: this.containerService.templateComparison(),
        containerSerial: this.containerService.containerSerial()
      };
    },
    // The rows are mutated on the kept data source rather than a new one being handed back, so the
    // default reference equality would report "unchanged" and leave the table state on a stale count.
    equal: () => false,
    computation: (source) => {
      const { sortedData, comparison, containerSerial } = source;
      const ds = this.tableDataSource;

      if (!this.containerService.containerDetailsResource.hasValue()) {
        ds.data = [];
        return ds;
      }

      const comp = comparison?.[containerSerial];

      if (!comp || comp.tokens.equal) {
        ds.data = sortedData.map((token) => ({ token, columnKey: token.serial, status: "correct" }));
        return ds;
      }

      const actualCounts = new Map<string, number>();
      sortedData.forEach((t) => actualCounts.set(t.tokentype, (actualCounts.get(t.tokentype) ?? 0) + 1));

      const trackedCounts = new Map<string, number>();
      const mappedData: ContainerDetailTokenData[] = sortedData.map((token) => {
        const type = token.tokentype;
        const currentCount = (trackedCounts.get(type) ?? 0) + 1;
        trackedCounts.set(type, currentCount);

        let status: ComparisonStatus = "correct";
        const excessCountForType = comp.tokens.additional.filter((t) => t === type).length;
        const totalActualForType = actualCounts.get(type) ?? 0;

        if (currentCount > totalActualForType - excessCountForType) {
          status = "excess";
        }
        return { token, columnKey: token.serial, status };
      });

      comp.tokens.missing.forEach((missingType) => {
        mappedData.push({
          token: { tokentype: missingType, serial: "MISSING" } as ContainerDetailToken,
          columnKey: missingType,
          status: "missing"
        });
      });

      const statusPriority: Record<ComparisonStatus, number> = {
        missing: 1,
        excess: 2,
        correct: 3
      };

      mappedData.sort((a, b) => {
        if (statusPriority[a.status] !== statusPriority[b.status]) {
          return statusPriority[a.status] - statusPriority[b.status];
        }
        return a.token.tokentype.localeCompare(b.token.tokentype);
      });

      ds.data = mappedData;
      return ds;
    }
  });

  readonly tableState = new TableState({
    resource: this.containerService.containerDetailsResource,
    count: () => this.dataSource().data.length,
    allowed: () => this.authService.actionAllowed("container_list"),
    resetFilter: () => this.clearFilter()
  });

  isAssignableToAllToken = computed<boolean>(() => {
    const assignedUser = this.assignedUser();
    if (assignedUser.user_name === "") {
      return false;
    }
    const tokens = this.containerTokenData().data;
    return tokens.some((token) => token.username === "");
  });

  isUnassignableFromAllToken = computed<boolean>(() => {
    const tokens = this.containerTokenData().data;
    return tokens.some((token) => token.username !== "");
  });

  containerHasSingleUser = computed<boolean>(
    () => this.containerService.containerDetails().containers.at(0)?.users.length === 1
  );

  ngAfterViewInit(): void {
    const dataSource = this.dataSource();
    dataSource.filterPredicate = (data: ContainerDetailTokenData, filter: string) => {
      const row = data.token;
      const haystack = [row.serial, row.tokentype, row.username, String(row.active)].join(" ").toLowerCase();
      return haystack.includes(filter);
    };
  }

  handleFilterInput($event: Event): void {
    const raw = ($event.target as HTMLInputElement).value ?? "";
    const trimmed = raw.trim();
    this.filterValue.set(trimmed);
    const normalised = trimmed.toLowerCase();
    this.dataSource().filter = normalised;

    this.containerTokenData().filter = normalised;
  }

  clearFilter(): void {
    this.filterValue.set("");
    this.dataSource().filter = "";

    this.containerTokenData().filter = "";
  }

  // Both ways out of the empty state are rights-gated, so the hint only offers the ones the user has.
  readonly emptyHint = computed(() => {
    const canEnroll = this.authService.tokenEnrollmentAllowed();
    const canAdd = this.authService.actionAllowed("container_add_token");
    if (canEnroll && canAdd) {
      return $localize`:@@container.enrollOrAddTokenHint:Enroll a new token in this container, or add an existing one.`;
    }
    if (canEnroll) {
      return $localize`:@@container.enrollTokenOnlyHint:Enroll a new token in this container.`;
    }
    if (canAdd) {
      return $localize`:@@container.addExistingTokenHint:Add an existing token to this container.`;
    }
    return "";
  });

  enrollTokenInContainer(): void {
    this.containerService.selectedContainerSerial.set(this.containerSerial());
    this.router.navigateByUrl(ROUTE_PATHS.TOKENS_ENROLLMENT);
  }

  async openAddTokensDialog(): Promise<void> {
    const serials = await this.dialogService.openDialogAsync<unknown, string[]>({
      component: ContainerAddTokensDialogComponent
    });
    if (!serials?.length) {
      return;
    }
    const containerSerial = this.containerSerial();
    this.containerService.addTokensToContainer(containerSerial, serials).subscribe({
      next: (response) => {
        const added = response.result?.value ?? {};
        const failed = serials.filter((serial) => added[serial] !== true);
        if (failed.length > 0) {
          const failedSerials = failed.join(", ");
          this.notificationService.error(
            $localize`:@@container.tokensNotAdded:These tokens could not be added: ${failedSerials}:SERIALS:`
          );
        }
        this.containerService.containerDetailsResource.reload();
        this.tokenService.tokenResource.reload();
      }
    });
  }

  removeTokenFromContainer(containerSerial: string, tokenSerial: string) {
    this.dialogService
      .openDialog({
        component: SimpleConfirmationDialogComponent,
        data: {
          title: $localize`:@@container.removeToken:Remove Token`,
          items: [tokenSerial],
          itemType: "token",
          confirmAction: { label: $localize`:@@container.remove:Remove`, value: true, type: "destruct" }
        }
      })
      .afterClosed()
      .subscribe({
        next: (result) => {
          if (result) {
            this.containerService.removeTokenFromContainer(containerSerial, tokenSerial).subscribe({
              next: () => {
                this.containerService.containerDetailsResource.reload();
              }
            });
          }
        }
      });
  }

  deleteAllTokens() {
    const serialList = this.containerTokenData().data.map((token) => token.serial);
    this.tokenService.bulkDeleteWithConfirmDialog(serialList, this.containerService.containerDetailsResource.reload);
  }

  deleteTokenFromContainer(tokenSerial: string) {
    this.dialogService
      .openDialog({
        component: SimpleConfirmationDialogComponent,
        data: {
          title: $localize`:@@common.deleteToken:Delete Token`,
          items: [tokenSerial],
          itemType: "token",
          confirmAction: { label: $localize`:@@common.delete:Delete`, value: true, type: "destruct" }
        }
      })
      .afterClosed()
      .subscribe({
        next: (result) => {
          if (result) {
            this.tokenService.deleteToken(tokenSerial).subscribe({
              next: () => {
                this.containerService.containerDetailsResource.reload();
              }
            });
          }
        }
      });
  }

  assignUserToToken(token: ContainerDetailToken): void {
    const user = this.assignedUser();
    this.tokenService
      .assignUser({
        tokenSerial: token.serial,
        username: user.user_name,
        realm: user.user_realm
      })
      .subscribe({
        next: () => {
          this.notificationService.success($localize`:@@container.userAssignedToken:User assigned to token`);
          this.containerService.containerDetailsResource.reload();
        }
      });
  }
}
