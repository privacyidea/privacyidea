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

import { NgClass } from "@angular/common";
import { Component, computed, inject } from "@angular/core";
import { MatButtonModule } from "@angular/material/button";
import { MatFormFieldModule } from "@angular/material/form-field";
import { MatIcon } from "@angular/material/icon";
import { MatInputModule } from "@angular/material/input";
import { MatPaginatorModule } from "@angular/material/paginator";
import { MatTableModule } from "@angular/material/table";
import { Router, RouterLink } from "@angular/router";
import { ROUTE_PATHS } from "@app/route_paths";
import { ContainerTableComponent } from "@components/container/container-table/container-table.component";
import { CopyableComponent } from "@components/shared/copyable/copyable.component";
import { SimpleConfirmationDialogComponent } from "@components/shared/dialog/confirmation-dialog/confirmation-dialog.component";
import { PaginatorPageSizeTooltipDirective } from "@components/shared/directives/paginator-page-size-tooltip.directive";
import { PaginatorCompactRangeDirective } from "@components/shared/directives/paginator-compact-range.directive";
import { ScrollEdgesDirective } from "@components/shared/directives/scroll-edges.directive";
import { ScrollToTopDirective } from "@components/shared/directives/app-scroll-to-top.directive";
import { TableStateComponent } from "@components/shared/table-state/table-state.component";
import { TableState } from "@core/models/table_state/table-state";
import { AuthService, AuthServiceInterface } from "@services/auth/auth.service";
import { ContainerService, ContainerServiceInterface } from "@services/container/container.service";
import { DialogService, DialogServiceInterface } from "@services/dialog/dialog.service";
import { NotificationService, NotificationServiceInterface } from "@services/notification/notification.service";
import { TableUtilsService, TableUtilsServiceInterface } from "@services/table-utils/table-utils.service";
import { FocusAfterRowRemovalDirective } from "@components/shared/directives/focus-after-row-removal.directive";
import { TokenService, TokenServiceInterface } from "@services/token/token.service";
import { TruncationTooltipDirective } from "@components/shared/directives/truncation-tooltip.directive";
import { SortByLabelPipe } from "@components/shared/pipes/aria-label.pipe";
import { ScrollFocusableDirective } from "@components/shared/directives/scroll-focusable.directive";

@Component({
  selector: "app-container-table-self-service",
  standalone: true,
  imports: [
    FocusAfterRowRemovalDirective,
    RouterLink,
    ScrollFocusableDirective,
    SortByLabelPipe,
    TruncationTooltipDirective,
    MatTableModule,
    MatFormFieldModule,
    MatInputModule,
    MatPaginatorModule,
    NgClass,
    CopyableComponent,
    MatIcon,
    MatButtonModule,
    ScrollToTopDirective,
    ScrollEdgesDirective,
    TableStateComponent,
    PaginatorPageSizeTooltipDirective,
    PaginatorCompactRangeDirective
  ],
  templateUrl: "./container-table.self-service.component.html",
  styleUrl: "./container-table.component.scss"
})
export class ContainerTableSelfServiceComponent extends ContainerTableComponent {
  protected override readonly containerService: ContainerServiceInterface = inject(ContainerService);
  protected override readonly tokenService: TokenServiceInterface = inject(TokenService);
  protected override readonly tableUtilsService: TableUtilsServiceInterface = inject(TableUtilsService);
  protected readonly notificationService: NotificationServiceInterface = inject(NotificationService);
  protected readonly dialogService: DialogServiceInterface = inject(DialogService);
  protected override readonly authService: AuthServiceInterface = inject(AuthService);
  protected readonly router = inject(Router);
  override readonly tableState = new TableState({
    resource: this.containerResource,
    count: () => this.total(),
    filterActive: () => !this.containerService.activeFilter().isEmpty,
    allowed: () => this.authService.actionAllowed("container_list"),
    resetFilter: () => this.containerService.clearFilter()
  });
  override readonly emptyHint = computed(() =>
    this.authService.rights().includes("container_create")
      ? $localize`:@@container.createYourFirstContainerTo:Create your first container to group the tokens you use.`
      : ""
  );

  navigateToCreate(): void {
    this.router.navigateByUrl(ROUTE_PATHS.CONTAINERS_CREATE);
  }

  // Columns of row actions: they hold buttons, not values, so there is nothing to sort by.
  protected readonly actionColumnKeys: readonly string[] = ["delete"];

  readonly columnKeysMapSelfService = computed(() => {
    const columnKeys = [
      { key: "serial", label: $localize`:@@common.serial:Serial`, width: "m" },
      { key: "type", label: $localize`:@@common.type:Type`, width: "s" },
      { key: "states", label: $localize`:@@common.status:Status`, width: "m" },
      { key: "description", label: $localize`:@@common.description:Description`, width: "xl" }
    ];
    if (this.authService.actionAllowed("container_delete"))
      columnKeys.push({ key: "delete", label: $localize`:@@common.delete:Delete`, width: "s" });
    return columnKeys;
  });
  readonly columnKeysSelfService = computed(() => this.columnKeysMapSelfService().map((column) => column.key));

  constructor() {
    super();
  }

  deleteContainer(serial: string): void {
    this.dialogService
      .openDialog({
        component: SimpleConfirmationDialogComponent,
        data: {
          title: $localize`:@@container.deleteContainer:Delete Container`,
          items: [serial],
          itemType: "container",
          confirmAction: { label: $localize`:@@common.delete:Delete`, value: true, type: "destruct" }
        }
      })
      .afterClosed()
      .subscribe({
        next: (result) => {
          if (result) {
            this.containerService.deleteContainer(serial).subscribe({
              next: () => {
                this.notificationService.success(
                  $localize`:@@container.containerDeleted:Container deleted successfully.`
                );
                this.containerService.containerResource.reload();
              }
            });
          }
        }
      });
  }
}
