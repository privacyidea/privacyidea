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
import { MatTooltip } from "@angular/material/tooltip";
import { CopyableComponent } from "@components/shared/copyable/copyable.component";
import { SimpleConfirmationDialogComponent } from "@components/shared/dialog/confirmation-dialog/confirmation-dialog.component";
import { TableStateComponent } from "@components/shared/table-state/table-state.component";
import { TableState } from "@core/models/table_state/table-state";
import { AuthService, AuthServiceInterface } from "@services/auth/auth.service";
import {
  ContainerDetailData,
  ContainerService,
  ContainerServiceInterface
} from "@services/container/container.service";
import { ContentService, ContentServiceInterface } from "@services/content/content.service";
import { DialogService, DialogServiceInterface } from "@services/dialog/dialog.service";
import { RowSelector } from "@services/table-utils/row-selector";
import { TableUtilsService, TableUtilsServiceInterface, trackBySerial } from "@services/table-utils/table-utils.service";
import { UserService, UserServiceInterface } from "@services/user/user.service";
import { forkJoin } from "rxjs";
import { SortByLabelPipe } from "@components/shared/pipes/aria-label.pipe";
import { ScrollFocusableDirective } from "@components/shared/directives/scroll-focusable.directive";

@Component({
  selector: "app-user-details-container-table",
  imports: [
    FocusAfterRowRemovalDirective,
    ScrollFocusableDirective,
    SortByLabelPipe,
    CopyableComponent,
    MatHeaderRowDef,
    MatRowDef,
    MatNoDataRow,
    MatTable,
    MatHeaderCellDef,
    MatColumnDef,
    MatHeaderCell,
    MatCellDef,
    MatCell,
    NgClass,
    MatTooltip,
    MatHeaderRow,
    MatRow,
    MatIcon,
    MatIconButton,
    MatButton,
    MatCheckbox,
    TableStateComponent,
    NgTemplateOutlet
  ],
  templateUrl: "./user-details-container-table.component.html",
  styleUrl: "./user-details-container-table.component.scss"
})
export class UserDetailsContainerTableComponent {
  /**
   * The way out of the empty state. Passed as a template rather than projected content because this
   * component renders it in a different place depending on the table's state, and a single
   * ng-content slot can only ever be rendered once.
   */
  readonly createAction = input<TemplateRef<unknown> | undefined>(undefined);

  protected readonly containerService: ContainerServiceInterface = inject(ContainerService);
  private readonly stateAnnouncer = inject(StateAnnouncerService);
  protected readonly trackBySerial = trackBySerial;
  protected readonly tableUtilsService: TableUtilsServiceInterface = inject(TableUtilsService);
  protected readonly contentService: ContentServiceInterface = inject(ContentService);
  protected readonly authService: AuthServiceInterface = inject(AuthService);
  protected readonly userService: UserServiceInterface = inject(UserService);
  private readonly dialogService: DialogServiceInterface = inject(DialogService);

  readonly columnsKeyMap = this.tableUtilsService.pickColumns("serial", "type", "states", "description", "realms");
  readonly columnKeys = [...this.tableUtilsService.getColumnKeys(this.columnsKeyMap)];

  /** Width tier of each data column; the row-select column keeps its own checkbox width. */
  private readonly columnWidthTiers: Record<string, "s" | "m" | "l" | "xl"> = {
    serial: "m",
    type: "s",
    states: "s",
    description: "l",
    realms: "m"
  };

  columnWidthClass(key: string): string {
    return `col-width-${this.columnWidthTiers[key] ?? "m"}`;
  }

  get displayedColumns(): string[] {
    return ["select", ...this.columnsKeyMap.map((c) => c.key)];
  }

  dataSource = new MatTableDataSource<ContainerDetailData>([]);
  sort = signal({ active: "serial", direction: "asc" } as Sort);

  userContainers: WritableSignal<ContainerDetailData[]> = linkedSignal({
    source: () => ({
      value: this.containerService.userContainersResource.hasValue()
        ? this.containerService.userContainersResource.value()
        : undefined,
      isLoading: this.containerService.userContainersResource.isLoading(),
      error: this.containerService.userContainersResource.error()
    }),
    computation: (source, previous) => {
      if (source.error) return [];
      if (!source.value) return source.isLoading ? (previous?.value ?? []) : [];

      return source.value.result?.value?.containers ?? [];
    }
  });

  selector = new RowSelector<ContainerDetailData>({
    keyGetter: (container) => container.serial,
    visibleRows: this.userContainers
  });

  readonly tableState = new TableState({
    resource: this.containerService.userContainersResource,
    count: () => this.userContainers().length,
    allowed: () => this.authService.actionAllowed("container_list")
  });

  /** Creating one is the only route out of the empty state here, so the hint is dropped without that right. */
  readonly emptyHint = computed(() =>
    this.authService.actionAllowed("container_create")
      ? $localize`:@@user.createContainerUser:Create a container for this user to see it here.`
      : ""
  );

  constructor() {
    effect(() => {
      const base = this.userContainers();
      const resource = this.containerService.userContainersResource;
      if (resource.hasValue()) {
        this.dataSource.data = this.clientsideSortContainerData(base, this.sort());
      } else {
        this.dataSource.data = [];
      }
    });

    effect(() => {
      const s = this.sort();
      this.dataSource.data = this.clientsideSortContainerData([...this.dataSource.data], s);
    });
  }

  deleteSelected() {
    const selected = this.selector.selectedRows();
    this.dialogService
      .openDialog({
        component: SimpleConfirmationDialogComponent,
        data: {
          title: $localize`:@@user.deleteContainers:Delete Containers`,
          items: selected.map((container) => container.serial),
          itemType: "container",
          confirmAction: { label: $localize`:@@common.delete:Delete`, value: true, type: "destruct" }
        }
      })
      .afterClosed()
      .subscribe({
        next: (result) => {
          if (result) {
            forkJoin(selected.map((container) => this.containerService.deleteContainer(container.serial))).subscribe({
              next: () => this.containerService.userContainersResource.reload()
            });
          }
        }
      });
  }

  unassignSelected() {
    const selected = this.selector.selectedRows();
    const username = this.userService.detailsUser().username;
    const realm = this.userService.selectedUserRealm();
    forkJoin(
      selected.map((container) => this.containerService.unassignUser(container.serial, username, realm))
    ).subscribe({
      next: () => this.containerService.userContainersResource.reload()
    });
  }

  toggleActiveSelected() {
    const selected = this.selector.selectedRows();
    forkJoin(
      selected.map((container) => this.containerService.toggleActive(container.serial, container.states))
    ).subscribe({
      next: () => {
        this.stateAnnouncer.containersActiveToggled(selected.length);
        this.containerService.userContainersResource.reload();
      }
    });
  }

  handleStateClick(element: ContainerDetailData) {
    this.containerService.toggleActive(element.serial, element.states).subscribe({
      next: () => {
        this.stateAnnouncer.containerActiveChanged(element.serial, !element.states.includes("active"));
        this.containerService.userContainersResource.reload();
      }
    });
  }

  private clientsideSortContainerData(data: ContainerDetailData[], s: Sort) {
    if (!s.direction) return data;
    const dir = s.direction === "asc" ? 1 : -1;
    const key = s.active as keyof ContainerDetailData;
    return data.sort((a: ContainerDetailData, b: ContainerDetailData) => {
      const va = (a[key] ?? "").toString().toLowerCase();
      const vb = (b[key] ?? "").toString().toLowerCase();
      if (va < vb) return -1 * dir;
      if (va > vb) return 1 * dir;
      return 0;
    });
  }
}
