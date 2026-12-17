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
import { FocusAfterRowRemovalDirective } from "@components/shared/directives/focus-after-row-removal.directive";
import { StateAnnouncerService } from "@services/state-announcer/state-announcer.service";
import { NgClass, NgTemplateOutlet } from "@angular/common";
import {
  Component,
  computed,
  effect,
  inject,
  input,
  linkedSignal,
  signal,
  TemplateRef,
  WritableSignal
} from "@angular/core";
import { toSignal } from "@angular/core/rxjs-interop";
import { MatButton, MatIconButton } from "@angular/material/button";
import { MatCheckbox } from "@angular/material/checkbox";
import { MatIcon } from "@angular/material/icon";
import { Sort } from "@angular/material/sort";
import {
  MatCell,
  MatCellDef,
  MatColumnDef,
  MatHeaderCell,
  MatHeaderCellDef,
  MatHeaderRow,
  MatHeaderRowDef,
  MatNoDataRow,
  MatRow,
  MatRowDef,
  MatTable,
  MatTableDataSource
} from "@angular/material/table";
import { CopyableComponent } from "@components/shared/copyable/copyable.component";
import { TableStateComponent } from "@components/shared/table-state/table-state.component";
import { TableState } from "@core/models/table_state/table-state";
import { AuthService, AuthServiceInterface } from "@services/auth/auth.service";
import {
  ContainerDetailToken,
  ContainerService,
  ContainerServiceInterface
} from "@services/container/container.service";
import { DialogService, DialogServiceInterface } from "@services/dialog/dialog.service";
import { NotificationService, NotificationServiceInterface } from "@services/notification/notification.service";
import {
  ContainerPickerDialogComponent,
  ContainerPickerOwner,
  ContainerPickerResult
} from "@components/shared/dialog/container-picker-dialog/container-picker-dialog.component";
import { RowSelector } from "@services/table-utils/row-selector";
import {
  TableUtilsService,
  TableUtilsServiceInterface,
  trackBySerial
} from "@services/table-utils/table-utils.service";
import { TokenDetails, TokenService, TokenServiceInterface } from "@services/token/token.service";
import { UserService, UserServiceInterface } from "@services/user/user.service";
import { catchError, forkJoin, map, Observable, of, switchMap } from "rxjs";
import { SortByLabelPipe } from "@components/shared/pipes/aria-label.pipe";
import { ScrollFocusableDirective } from "@components/shared/directives/scroll-focusable.directive";
import { TokenActiveToggleComponent } from "@components/token/token-active-toggle/token-active-toggle.component";
import { RouterLink } from "@angular/router";
import { ROUTE_PATHS } from "@app/route_paths";

interface BulkActionResult {
  serial: string;
  ok: boolean;
}

// The col-width-* tier (see --column-width-* in styles.scss) each column's header and cell are fixed to.
const columnWidthTiers: Record<string, "s" | "m" | "l" | "xl"> = {
  serial: "m",
  tokentype: "s",
  active: "s",
  description: "l",
  failcount: "s",
  maxfail: "s",
  container_serial: "m"
};

type BulkAction = "unassign" | "toggleActive" | "resetFailCount" | "addToContainer";

@Component({
  selector: "app-user-details-token-table",
  imports: [
    FocusAfterRowRemovalDirective,
    RouterLink,
    TokenActiveToggleComponent,
    ScrollFocusableDirective,
    SortByLabelPipe,
    CopyableComponent,
    MatButton,
    MatCell,
    MatCellDef,
    MatCheckbox,
    MatColumnDef,
    MatHeaderCell,
    MatHeaderRow,
    MatHeaderRowDef,
    MatIcon,
    MatIconButton,
    MatRow,
    MatRowDef,
    MatTable,
    NgClass,
    NgTemplateOutlet,
    MatHeaderCellDef,
    MatNoDataRow,
    TableStateComponent
  ],
  templateUrl: "./user-details-token-table.component.html",
  styleUrl: "./user-details-token-table.component.scss"
})
export class UserDetailsTokenTableComponent {
  protected readonly ROUTE_PATHS = ROUTE_PATHS;
  /**
   * The two ways out of the empty state. They are passed as templates rather than projected content
   * because this component renders them in a different place depending on the table's state, and a
   * single ng-content slot can only ever be rendered once.
   */
  readonly enrollAction = input<TemplateRef<unknown> | undefined>(undefined);
  readonly assignAction = input<TemplateRef<unknown> | undefined>(undefined);

  protected readonly tableUtilsService: TableUtilsServiceInterface = inject(TableUtilsService);
  protected readonly authService: AuthServiceInterface = inject(AuthService);
  protected readonly containerService: ContainerServiceInterface = inject(ContainerService);
  private readonly dialogService: DialogServiceInterface = inject(DialogService);
  protected readonly tokenService: TokenServiceInterface = inject(TokenService);
  private readonly stateAnnouncer = inject(StateAnnouncerService);
  protected readonly trackBySerial = trackBySerial;
  protected readonly userService: UserServiceInterface = inject(UserService);
  private readonly notificationService: NotificationServiceInterface = inject(NotificationService);
  readonly columnsKeyMap = this.tableUtilsService.pickColumns(
    "serial",
    "tokentype",
    "active",
    "description",
    "failcount",
    "maxfail",
    "container_serial"
  );
  readonly columnKeys = [...this.tableUtilsService.getColumnKeys(this.columnsKeyMap)];

  columnWidthClass(key: string): string {
    return `col-width-${columnWidthTiers[key] ?? "m"}`;
  }

  get displayedColumns(): string[] {
    return ["select", ...this.columnsKeyMap.map((column) => column.key)];
  }

  dataSource = new MatTableDataSource<ContainerDetailToken>([]);
  sort = signal({ active: "serial", direction: "asc" } as Sort);
  apiFilterKeys = this.tokenService.apiFilterKeys;
  userTokenData: WritableSignal<MatTableDataSource<TokenDetails>> = linkedSignal({
    source: () =>
      this.tokenService.userTokenResource.hasValue() ? this.tokenService.userTokenResource.value() : undefined,
    computation: (userTokenResource, previous) => {
      if (!userTokenResource) {
        return previous?.value ?? new MatTableDataSource<TokenDetails>([]);
      }
      return new MatTableDataSource<TokenDetails>(userTokenResource.result?.value?.tokens ?? []);
    }
  });
  private readonly renderedRows = toSignal(this.dataSource.connect(), {
    initialValue: [] as ContainerDetailToken[]
  });

  selector = new RowSelector<ContainerDetailToken>({
    keyGetter: (row) => row.serial,
    visibleRows: this.renderedRows
  });

  readonly tableState = new TableState({
    resource: this.tokenService.userTokenResource,
    count: () => this.userTokenData().data.length,
    allowed: () => this.authService.actionAllowed("tokenlist")
  });

  /** Both routes out of the empty state are rights-gated, so the hint only offers the ones this admin has. */
  readonly emptyHint = computed(() => {
    const canEnroll = this.authService.tokenEnrollmentAllowed();
    const canAssign = this.authService.actionAllowed("assign");
    if (canEnroll && canAssign) {
      return $localize`:@@user.enrollNewTokenHint:Enroll a new token for this user, or assign an existing one.`;
    }
    if (canEnroll) {
      return $localize`:@@user.enrollNewTokenOnly:Enroll a new token for this user.`;
    }
    if (canAssign) {
      return $localize`:@@user.assignExistingToken:Assign an existing token to this user.`;
    }
    return "";
  });

  constructor() {
    effect(() => {
      if (!this.userTokenData) {
        return;
      }
      if (!this.tokenService.userTokenResource.hasValue()) {
        this.dataSource.data = [];
        return;
      }
      const base = this.userTokenData().data ?? [];
      this.dataSource.data = this.tableUtilsService.clientsideSortTokenData(
        base as unknown as ContainerDetailToken[],
        this.sort()
      );
    });

    effect(() => {
      const s = this.sort();
      this.dataSource.data = this.tableUtilsService.clientsideSortTokenData([...this.dataSource.data], s);
    });
  }

  deleteSelected(): void {
    const serials = this.selector.selectedRows().map((r) => r.serial);
    this.tokenService.bulkDeleteWithConfirmDialog(serials, () => this.tokenService.userTokenResource.reload());
  }

  unassignSelected(): void {
    const serials = this.selector.selectedRows().map((r) => r.serial);
    forkJoin(serials.map((s) => this.runBulkAction(s, this.tokenService.unassignUser(s, false)))).subscribe({
      next: (results) => this.finishBulkAction("unassign", results)
    });
  }

  toggleActiveSelected(): void {
    const rows = this.selector.selectedRows();
    forkJoin(
      rows.map((r) => this.runBulkAction(r.serial, this.tokenService.toggleActive(r.serial, r.active, false)))
    ).subscribe({
      next: (results) => this.finishBulkAction("toggleActive", results)
    });
  }

  resetFailcountSelected(): void {
    const serials = this.selector.selectedRows().map((r) => r.serial);
    forkJoin(serials.map((s) => this.runBulkAction(s, this.tokenService.resetFailCount(s, false)))).subscribe({
      next: (results) => this.finishBulkAction("resetFailCount", results)
    });
  }

  async addToContainerSelected(): Promise<void> {
    const choice = await this.dialogService.openDialogAsync<unknown, ContainerPickerResult>({
      component: ContainerPickerDialogComponent
    });
    if (!choice?.containerSerial) {
      return;
    }
    const serials = this.selector.selectedRows().map((r) => r.serial);
    this.containerService.addTokensToContainer(choice.containerSerial, serials, false).subscribe({
      next: (response) => {
        const added = response.result?.value ?? {};
        this.finishBulkAction(
          "addToContainer",
          serials.map((serial) => ({ serial, ok: added[serial] === true }))
        );
        if (choice.assignToUser && serials.some((serial) => added[serial] === true)) {
          this.assignContainerToUser(choice.containerSerial, choice.previousOwner);
        }
      },
      error: () =>
        this.finishBulkAction(
          "addToContainer",
          serials.map((serial) => ({ serial, ok: false }))
        )
    });
  }

  private assignContainerToUser(containerSerial: string, previousOwner: ContainerPickerOwner | null): void {
    const username = this.userService.detailsUser().username;
    const userRealm = this.userService.selectedUserRealm();
    if (!username || !userRealm) {
      return;
    }
    // The assign request is built lazily so it only runs after the old owner was unassigned.
    const assign = () => this.containerService.assignUser({ containerSerial, username, userRealm });
    // A container takes only one owner, so an existing one has to go before the new one can be set.
    const request = previousOwner
      ? this.containerService
          .unassignUser(containerSerial, previousOwner.username, previousOwner.realm)
          .pipe(switchMap(() => assign()))
      : assign();
    request.subscribe({
      next: () => this.containerService.userContainersResource.reload(),
      // ContainerService already notifies about the failure, so only show the real owner again.
      error: () => this.containerService.userContainersResource.reload()
    });
  }

  resetFailCount(tokenDetails: TokenDetails): void {
    if (!tokenDetails.revoked && !tokenDetails.locked && this.authService.actionAllowed("reset")) {
      this.tokenService.resetFailCount(tokenDetails.serial).subscribe({
        next: () => {
          this.stateAnnouncer.failCountReset(tokenDetails.serial);
          this.tokenService.userTokenResource.reload();
        }
      });
    }
  }

  private runBulkAction(serial: string, request: Observable<unknown>): Observable<BulkActionResult> {
    return request.pipe(
      map(() => ({ serial, ok: true })),
      catchError(() => of({ serial, ok: false }))
    );
  }

  private finishBulkAction(action: BulkAction, results: BulkActionResult[]): void {
    this.tokenService.userTokenResource.reload();
    // A successful bulk change only updates the status cells, so its result is announced to screen readers.
    const succeeded = results.filter((r) => r.ok).length;
    if (succeeded > 0 && action === "toggleActive") {
      this.stateAnnouncer.tokensActiveToggled(succeeded);
    } else if (succeeded > 0 && action === "resetFailCount") {
      this.stateAnnouncer.tokensFailCountReset(succeeded);
    }
    const failed = results.filter((r) => !r.ok).map((r) => r.serial);
    if (failed.length > 0) {
      this.notificationService.error(this.bulkFailureMessage(action, failed, results.length));
    }
  }

  private bulkFailureMessage(action: BulkAction, failed: string[], total: number): string {
    const serials = failed.join(", ");
    switch (action) {
      case "unassign":
        return $localize`:@@user.bulkUnassignFailed:${failed.length}:COUNT:/${total}:TOTAL: unassign failed: ${serials}:SERIALS:`;
      case "toggleActive":
        return $localize`:@@user.bulkToggleActiveFailed:${failed.length}:COUNT:/${total}:TOTAL: toggle active failed: ${serials}:SERIALS:`;
      case "resetFailCount":
        return $localize`:@@user.bulkResetFailCountFailed:${failed.length}:COUNT:/${total}:TOTAL: reset fail count failed: ${serials}:SERIALS:`;
      default:
        return $localize`:@@user.bulkAddToContainerFailed:${failed.length}:COUNT:/${total}:TOTAL: add to container failed: ${serials}:SERIALS:`;
    }
  }
}
