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
  afterNextRender,
  AfterViewInit,
  Component,
  computed,
  effect,
  ElementRef,
  inject,
  Injector,
  input,
  linkedSignal,
  signal,
  ViewChild,
  WritableSignal
} from "@angular/core";
import { MatButton, MatIconButton } from "@angular/material/button";
import { MatIconModule } from "@angular/material/icon";
import { MatMenuModule } from "@angular/material/menu";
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
import { FocusAfterRowRemovalDirective } from "@components/shared/directives/focus-after-row-removal.directive";
import { TokenService, TokenServiceInterface } from "@services/token/token.service";
import { TooltipAriaLabelDirective } from "@components/shared/directives/tooltip-aria-label.directive";
import { SortByLabelPipe } from "@components/shared/pipes/aria-label.pipe";
import { ScrollFocusableDirective } from "@components/shared/directives/scroll-focusable.directive";
import { TruncationTooltipDirective } from "@components/shared/directives/truncation-tooltip.directive";
import { TokenActiveToggleComponent } from "@components/token/token-active-toggle/token-active-toggle.component";
import { DetailsCardComponent } from "@components/shared/details-shared/details-card/details-card.component";

interface ContainerDetailTokenData {
  token: ContainerDetailToken;
  columnKey: string;
}

@Component({
  selector: "app-container-details-token-table",
  imports: [
    MatMenuModule,
    NgTemplateOutlet,
    FocusAfterRowRemovalDirective,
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
  protected readonly trackByTokenSerial = (_index: number, row: ContainerDetailTokenData): string => row.columnKey;
  protected readonly dialogService: DialogServiceInterface = inject(DialogService);
  protected readonly containerService: ContainerServiceInterface = inject(ContainerService);
  protected readonly tokenService: TokenServiceInterface = inject(TokenService);
  protected readonly tableUtilsService: TableUtilsServiceInterface = inject(TableUtilsService);
  protected readonly ROUTE_PATHS = ROUTE_PATHS;
  protected readonly authService: AuthServiceInterface = inject(AuthService);
  protected readonly notificationService: NotificationServiceInterface = inject(NotificationService);
  private readonly router = inject(Router);
  private readonly host: HTMLElement = inject(ElementRef).nativeElement;
  private readonly injector = inject(Injector);
  // Serial of the token whose Assign Owner button was used, until the reloaded row shows its owner.
  private readonly ownerFocusSerial = signal<string | null>(null);
  // Set when tokens were added from the empty panel, whose Add Tokens button the table then replaces.
  private readonly addTokensFocusPending = signal(false);

  readonly columnsKeyMap = this.tableUtilsService.pickColumns(
    "serial",
    "tokentype",
    "active",
    "username",
    "user_realm"
  );
  readonly columnKeys = [...this.tableUtilsService.getColumnKeys(this.columnsKeyMap)];
  // A self-service user only sees their own tokens, so the realm column would only repeat theirs.
  protected readonly showsRealm = !this.authService.isSelfServiceUser();
  displayedColumns: string[] = [...this.columnKeys.filter((key) => this.showsRealm || key !== "user_realm"), "actions"];
  pageSize = 5;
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
  // The paginator shows only while there is more than one row, so it comes and goes with the rows. The table pages
  // with the one currently shown, and with none while it is hidden: added rows are then paged, and a paginator that
  // went away does not stay. A decorator query on purpose: the table renders its rows while the data source is
  // computed, and a signal query would then be marked as changed inside that computation, which Angular refuses.
  @ViewChild(MatPaginator) set paginator(paginator: MatPaginator | undefined) {
    this.tableDataSource.paginator = paginator ?? null;
  }
  sort = signal({ active: "serial", direction: "asc" } as Sort);
  @ViewChild("filterInput", { static: false }) filterInput!: ElementRef<HTMLInputElement>;

  protected readonly sortedData = computed(() => {
    const source = this.containerTokenData();
    const data = source?.data ?? [];
    return this.tableUtilsService.clientsideSortTokenData([...data], this.sort());
  });

  // The one data source of the table, which the computation below fills with the current rows.
  private readonly tableDataSource = new MatTableDataSource<ContainerDetailTokenData>([]);
  dataSource: WritableSignal<MatTableDataSource<ContainerDetailTokenData>> = linkedSignal({
    source: () => this.sortedData(),
    // The rows are mutated on the kept data source rather than a new one being handed back, so the
    // default reference equality would report "unchanged" and leave the table state on a stale count.
    equal: () => false,
    computation: (sortedData) => {
      const ds = this.tableDataSource;
      ds.data = this.containerService.containerDetailsResource.hasValue()
        ? sortedData.map((token) => ({ token, columnKey: token.serial }))
        : [];
      return ds;
    }
  });

  readonly tableState = new TableState({
    resource: this.containerService.containerDetailsResource,
    count: () => this.dataSource().data.length,
    allowed: () => this.authService.actionAllowed("container_list"),
    resetFilter: () => this.clearFilter()
  });

  containerHasSingleUser = computed<boolean>(
    () => this.containerService.containerDetails().containers.at(0)?.users.length === 1
  );

  ngAfterViewInit(): void {
    const dataSource = this.dataSource();
    dataSource.filterPredicate = (data: ContainerDetailTokenData, filter: string) => {
      const row = data.token;
      // The realm only for those who see its column, so no row matches on something not shown.
      const haystack = [
        row.serial,
        row.tokentype,
        row.username,
        this.showsRealm ? row.user_realm : "",
        String(row.active)
      ]
        .join(" ")
        .toLowerCase();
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

  // The Add menu is gone once its dialog closes, so the focus returns to the menu's button instead of the entry.
  async openAddTokensDialog(fromAddMenu = false): Promise<void> {
    const fromEmptyPanel = !this.tableState.showTable();
    const serials = await this.dialogService.openDialogAsync<unknown, string[]>({
      component: ContainerAddTokensDialogComponent,
      configOverride: fromAddMenu
        ? { restoreFocus: this.host.querySelector<HTMLElement>(".container-token-add-menu") ?? true }
        : undefined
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
        this.addTokensFocusPending.set(fromEmptyPanel);
        this.containerService.containerDetailsResource.reload();
      }
    });
  }

  // The dialog hands the focus back to the panel's Add Tokens button, which the table removes once the tokens are in;
  // the browser then drops the focus to the page. It goes to Add Tokens in the action row instead, or to the Add menu
  // where the row is too narrow. If the user has moved the focus elsewhere meanwhile, it stays there.
  private readonly restoreAddTokensFocus = effect(() => {
    if (!this.addTokensFocusPending() || !this.tableState.showTable()) return;
    afterNextRender(
      () => {
        this.addTokensFocusPending.set(false);
        const active = document.activeElement;
        if (active && active !== document.body) return;
        const targets = this.host.querySelectorAll<HTMLElement>(
          ".container-token-actions-row .add-tokens-button, .container-token-add-menu"
        );
        Array.from(targets)
          .find((target) => target.checkVisibility?.() ?? true)
          ?.focus();
      },
      { injector: this.injector }
    );
  });

  // Removing the last tokens, by a row's Remove or Delete or by Remove All or Delete All, replaces the table and the
  // action row with the empty panel, taking the focused button with them. The focus then goes to the panel's first
  // action instead of the page. If the user has moved the focus elsewhere meanwhile, it stays there.
  private tableWasShown = false;
  private readonly keepFocusWhenEmptied = effect(() => {
    const shown = this.tableState.showTable();
    const wasShown = this.tableWasShown;
    this.tableWasShown = shown;
    if (shown || !wasShown) return;
    afterNextRender(
      () => {
        const active = document.activeElement;
        if (active && active !== document.body) return;
        this.host.querySelector<HTMLElement>(".table-state-actions button")?.focus();
      },
      { injector: this.injector }
    );
  });

  // Assign Owner turns into the owner's name once the row shows the assignment, taking the focus with it. The focus
  // goes to the name's link instead, or to the row's first control where the name is plain text. If the user has moved
  // the focus elsewhere meanwhile, it stays there.
  private readonly keepFocusAfterOwnerAssignment = effect(() => {
    const serial = this.ownerFocusSerial();
    if (!serial || !this.sortedData().find((token) => token.serial === serial)?.username) return;
    afterNextRender(
      () => {
        this.ownerFocusSerial.set(null);
        const active = document.activeElement;
        if (active && active !== document.body) return;
        const row = Array.from(this.host.querySelectorAll<HTMLElement>("tr[mat-row]")).find(
          (candidate) => candidate.dataset["serial"] === serial
        );
        const target =
          row?.querySelector<HTMLElement>(".mat-column-username a[href]") ??
          row?.querySelector<HTMLElement>("a[href], button:not([disabled])");
        target?.focus();
      },
      { injector: this.injector }
    );
  });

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
          this.ownerFocusSerial.set(token.serial);
          this.containerService.containerDetailsResource.reload();
        }
      });
  }
}
