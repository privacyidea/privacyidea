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
import { NgClass } from "@angular/common";
import { Component, computed, ElementRef, inject, signal, ViewChild, viewChild, WritableSignal } from "@angular/core";
import { MatButtonModule } from "@angular/material/button";
import { MatCheckboxModule } from "@angular/material/checkbox";
import { AuthService, AuthServiceInterface } from "@services/auth/auth.service";
import { ServiceId, ServiceIdService, ServiceIdServiceInterface } from "@services/service-id/service-id.service";
import { PaginatorCompactRangeDirective } from "@components/shared/directives/paginator-compact-range.directive";
import { RefocusAfterReloadDirective } from "@components/shared/directives/refocus-after-reload.directive";
import { ScrollEdgesDirective } from "@components/shared/directives/scroll-edges.directive";

import { MatIconModule } from "@angular/material/icon";
import { MatFormField, MatInput, MatLabel } from "@angular/material/input";
import { MatPaginator } from "@angular/material/paginator";
import { MatSort, MatSortModule } from "@angular/material/sort";
import { MatTableDataSource, MatTableModule } from "@angular/material/table";
import { Router, RouterLink } from "@angular/router";
import { ROUTE_PATHS } from "@app/route_paths";
import { ClearableInputComponent } from "@components/shared/clearable-input/clearable-input.component";
import { CopyableComponent } from "@components/shared/copyable/copyable.component";
import {
  SimpleConfirmationDialogComponent
} from "@components/shared/dialog/confirmation-dialog/confirmation-dialog.component";
import { ScrollToTopDirective } from "@components/shared/directives/app-scroll-to-top.directive";
import { TableStateComponent } from "@components/shared/table-state/table-state.component";
import { TableState } from "@core/models/table_state/table-state";
import { DialogService, DialogServiceInterface } from "@services/dialog/dialog.service";
import { renderedRows, RowSelector } from "@services/table-utils/row-selector";
import { TableUtilsService, TableUtilsServiceInterface } from "@services/table-utils/table-utils.service";

@Component({
  selector: "app-service-ids",
  standalone: true,
  imports: [
    TableActionsComponent,
    TableActionsTriggerComponent,
    RefocusAfterReloadDirective,
    NgClass,
    MatTableModule,
    MatPaginator,
    MatSortModule,
    MatIconModule,
    MatButtonModule,
    MatCheckboxModule,
    ScrollToTopDirective,
    MatFormField,
    MatLabel,
    ClearableInputComponent,
    MatInput,
    CopyableComponent,
    RouterLink,
    TableStateComponent,
    ScrollEdgesDirective,
    PaginatorCompactRangeDirective
  ],
  templateUrl: "./service-ids.component.html",
  styleUrl: "./service-ids.component.scss"
})
export class ServiceIdsComponent {
  protected readonly serviceIdService: ServiceIdServiceInterface = inject(ServiceIdService);
  protected readonly authService: AuthServiceInterface = inject(AuthService);
  protected readonly dialogService: DialogServiceInterface = inject(DialogService);
  protected readonly tableUtilsService: TableUtilsServiceInterface = inject(TableUtilsService);
  protected readonly ROUTE_PATHS = ROUTE_PATHS;
  private readonly router = inject(Router);
  filterString = signal<string>("");
  pageSizeOptions = this.tableUtilsService.pageSizeOptions;
  totalLength: WritableSignal<number> = computed(
    () => this.serviceIdService.serviceIds().length
  ) as WritableSignal<number>;
  readonly tableState = new TableState({
    resource: this.serviceIdService.serviceIdResource,
    count: () => this.serviceIdService.serviceIds().length,
    allowed: () => this.authService.actionAllowed("serviceid_list"),
    resetFilter: () => this.resetFilter()
  });
  readonly emptyHint = computed(() =>
    this.authService.actionAllowed("serviceid_add")
      ? $localize`:@@serviceId.createServiceID:Create a service ID to attach SSH tokens to it.`
      : ""
  );
  readonly paginator = viewChild(MatPaginator);
  @ViewChild(MatSort) sort!: MatSort;
  @ViewChild("filterHTMLInputElement", { static: false }) filterInput!: ElementRef<HTMLInputElement>;

  private readonly canDelete = computed(() => this.authService.actionAllowed("serviceid_delete"));
  readonly displayedColumns = computed(() => {
    const columns = ["id", "servicename", "description"];
    return this.canDelete() ? ["select", ...columns] : columns;
  });

  serviceIdDataSource = computed(() => {
    const services = this.serviceIdService.serviceIds();
    const dataSource = new MatTableDataSource(services);
    dataSource.paginator = this.paginator() ?? null;
    dataSource.sort = this.sort;
    return dataSource;
  });

  selector = new RowSelector<ServiceId>({
    keyGetter: (service) => service.servicename,
    visibleRows: renderedRows(this.serviceIdDataSource)
  });

  protected readonly toolbarActions = computed<TableAction[]>(() => [
    {
      id: "create",
      label: $localize`:@@common.createService:Create Service ID`,
      tone: "primary",
      width: "l",
      icon: "storage",
      iconClass: "icon-badge-pad-3",
      badge: true,
      visible: this.authService.actionAllowed("serviceid_add"),
      run: () => this.onCreateNewServiceId()
    },
    {
      id: "delete",
      label: $localize`:@@common.delete:Delete`,
      tone: "delete-secondary",
      width: "l",
      icon: "delete_sweep",
      disabled: !this.selector.hasSelection(),
      visible: this.canDelete(),
      run: () => this.deleteSelected()
    }
  ]);

  onCreateNewServiceId(): void {
    this.router.navigateByUrl(ROUTE_PATHS.EXTERNAL_SERVICES_SERVICE_IDS_NEW);
  }

  onEditServiceId(serviceId: ServiceId): void {
    this.router.navigate([ROUTE_PATHS.EXTERNAL_SERVICES_SERVICE_IDS_DETAILS, serviceId.servicename]);
  }

  deleteSelected(): void {
    const selected = this.selector.selectedRows();
    if (selected.length === 0) {
      return;
    }
    this.dialogService
      .openDialog({
        component: SimpleConfirmationDialogComponent,
        data: {
          title: $localize`:@@serviceId.deleteServiceIds:Delete Service IDs`,
          items: selected.map((row) => row.servicename),
          itemType: "service-id",
          confirmAction: { label: $localize`:@@common.delete:Delete`, value: true, type: "destruct" }
        }
      })
      .afterClosed()
      .subscribe((result) => {
        if (result) {
          selected.forEach((row) => void this.serviceIdService.deleteServiceId(row.servicename).catch(() => undefined));
          this.selector.deselectAllRows();
        }
      });
  }

  onFilterInput(value: string): void {
    const trimmed = (value ?? "").trim();
    this.filterString.set(trimmed);

    const ds = this.serviceIdDataSource();
    ds.filter = trimmed.toLowerCase();
  }

  resetFilter(): void {
    this.filterString.set("");
    const ds = this.serviceIdDataSource();
    ds.filter = "";
    const inputEl = this.filterInput?.nativeElement as HTMLInputElement | undefined;
    if (inputEl) {
      inputEl.value = "";
    }
  }
}
