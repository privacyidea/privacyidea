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
import { Component, computed, ElementRef, inject, signal, ViewChild, viewChild, WritableSignal } from "@angular/core";
import { MatButtonModule } from "@angular/material/button";
import { MatCheckboxModule } from "@angular/material/checkbox";
import { Router } from "@angular/router";
import { ROUTE_PATHS } from "@app/route_paths";
import { AuthService, AuthServiceInterface } from "@services/auth/auth.service";
import {
  CaConnector,
  CaConnectorService,
  CaConnectorServiceInterface
} from "@services/ca-connector/ca-connector.service";
import { RefocusAfterReloadDirective } from "@components/shared/directives/refocus-after-reload.directive";
import { PaginatorCompactRangeDirective } from "@components/shared/directives/paginator-compact-range.directive";

import { MatIconModule } from "@angular/material/icon";
import { MatFormField, MatInput, MatLabel } from "@angular/material/input";
import { MatPaginator } from "@angular/material/paginator";
import { MatSort, MatSortModule } from "@angular/material/sort";
import { MatTableDataSource, MatTableModule } from "@angular/material/table";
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
import { ScrollEdgesDirective } from "@components/shared/directives/scroll-edges.directive";

@Component({
  selector: "app-ca-connectors",
  standalone: true,
  imports: [
    TableActionsComponent,
    TableActionsTriggerComponent,
    RefocusAfterReloadDirective,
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
    TableStateComponent,
    ScrollEdgesDirective,
    PaginatorCompactRangeDirective
  ],
  templateUrl: "./ca-connectors.component.html",
  styleUrl: "./ca-connectors.component.scss"
})
export class CaConnectorsComponent {
  protected readonly caConnectorService: CaConnectorServiceInterface = inject(CaConnectorService);
  protected readonly authService: AuthServiceInterface = inject(AuthService);
  protected readonly dialogService: DialogServiceInterface = inject(DialogService);
  protected readonly tableUtilsService: TableUtilsServiceInterface = inject(TableUtilsService);
  private readonly router = inject(Router);

  filterString = signal<string>("");
  pageSizeOptions = this.tableUtilsService.pageSizeOptions;
  totalLength: WritableSignal<number> = computed(
    () => this.caConnectorService.caConnectors().length
  ) as WritableSignal<number>;
  readonly tableState = new TableState({
    resource: this.caConnectorService.caConnectorResource,
    count: () => this.caConnectorService.caConnectors().length,
    allowed: () => this.authService.actionAllowed("caconnectorread"),
    resetFilter: () => this.resetFilter()
  });
  readonly emptyHint = computed(() =>
    this.authService.actionAllowed("caconnectorwrite")
      ? $localize`:@@caConnector.createCAConnector:Create a CA connector to issue and manage certificates from privacyIDEA.`
      : ""
  );

  readonly paginator = viewChild(MatPaginator);
  @ViewChild(MatSort) sort!: MatSort;
  @ViewChild("filterHTMLInputElement", { static: false }) filterInput!: ElementRef<HTMLInputElement>;

  private readonly canDelete = computed(() => this.authService.actionAllowed("caconnectordelete"));
  readonly displayedColumns = computed(() => {
    const columns = ["connectorname", "type"];
    return this.canDelete() ? ["select", ...columns] : columns;
  });

  caConnectorDataSource = computed(() => {
    const connectors = this.caConnectorService.caConnectors();
    const dataSource = new MatTableDataSource(connectors);
    dataSource.paginator = this.paginator() ?? null;
    dataSource.sort = this.sort;
    return dataSource;
  });

  selector = new RowSelector<CaConnector>({
    keyGetter: (connector) => connector.connectorname,
    visibleRows: renderedRows(this.caConnectorDataSource)
  });

  protected readonly toolbarActions = computed<TableAction[]>(() => [
    {
      id: "create",
      label: $localize`:@@common.createCaConnector:Create CA Connector`,
      tone: "primary",
      width: "l",
      icon: "assured_workload",
      iconClass: "icon-badge-pad-3",
      badge: true,
      visible: this.authService.actionAllowed("caconnectorwrite"),
      run: () => this.openEditDialog()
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

  openEditDialog(connector?: CaConnector): void {
    if (connector) {
      this.router.navigate([ROUTE_PATHS.EXTERNAL_SERVICES_CA_CONNECTORS_DETAILS, connector.connectorname]);
    } else {
      this.router.navigateByUrl(ROUTE_PATHS.EXTERNAL_SERVICES_CA_CONNECTORS_NEW);
    }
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
          title: $localize`:@@caConnector.deleteCaConnectors:Delete CA Connectors`,
          items: selected.map((row) => row.connectorname),
          itemType: "ca-connector",
          confirmAction: { label: $localize`:@@common.delete:Delete`, value: true, type: "destruct" }
        }
      })
      .afterClosed()
      .subscribe((result) => {
        if (result) {
          selected.forEach(
            (row) => void this.caConnectorService.deleteCaConnector(row.connectorname).catch(() => undefined)
          );
          this.selector.deselectAllRows();
        }
      });
  }

  onFilterInput(value: string): void {
    const trimmed = (value ?? "").trim();
    this.filterString.set(trimmed);

    const ds = this.caConnectorDataSource();
    ds.filter = trimmed.toLowerCase();
  }

  resetFilter(): void {
    this.filterString.set("");
    const ds = this.caConnectorDataSource();
    ds.filter = "";
    const inputEl = this.filterInput?.nativeElement as HTMLInputElement | undefined;
    if (inputEl) {
      inputEl.value = "";
    }
  }
}
