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
import { Router } from "@angular/router";
import { ROUTE_PATHS } from "@app/route_paths";
import { AuthService, AuthServiceInterface } from "@services/auth/auth.service";
import {
  PrivacyideaServer,
  PrivacyideaServerService,
  PrivacyideaServerServiceInterface
} from "@services/privacyidea-server/privacyidea-server.service";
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
  selector: "app-privacyidea-servers",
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
    TableStateComponent,
    ScrollEdgesDirective,
    PaginatorCompactRangeDirective
  ],
  templateUrl: "./privacyidea-servers.component.html",
  styleUrl: "./privacyidea-servers.component.scss"
})
export class PrivacyideaServersComponent {
  protected readonly privacyideaServerService: PrivacyideaServerServiceInterface = inject(PrivacyideaServerService);
  protected readonly authService: AuthServiceInterface = inject(AuthService);
  protected readonly dialogService: DialogServiceInterface = inject(DialogService);
  protected readonly tableUtilsService: TableUtilsServiceInterface = inject(TableUtilsService);
  private readonly router = inject(Router);

  filterString = signal<string>("");
  pageSizeOptions = this.tableUtilsService.pageSizeOptions;
  totalLength: WritableSignal<number> = computed(
    () => this.privacyideaServerService.remoteServerOptions().length
  ) as WritableSignal<number>;
  readonly tableState = new TableState({
    resource: this.privacyideaServerService.remoteServerResource,
    count: () => this.privacyideaServerService.remoteServerOptions().length,
    allowed: () => this.authService.actionAllowed("privacyideaserver_read"),
    resetFilter: () => this.resetFilter()
  });
  readonly emptyHint = computed(() =>
    this.authService.actionAllowed("privacyideaserver_write")
      ? $localize`:@@piServer.createPrivacyIDEAServer:Create a privacyIDEA server to forward authentication requests to another instance.`
      : ""
  );

  readonly paginator = viewChild(MatPaginator);
  @ViewChild(MatSort) sort!: MatSort;
  @ViewChild("filterHTMLInputElement", { static: false }) filterInput!: ElementRef;

  // width: the col-width-* tier (see --column-width-* in styles.scss) each column's cell is fixed
  // to. url and description are left untiered: both are free text (a URL or an admin-entered
  // description) that can run arbitrarily long, so they keep flowing into the table's remaining
  // space instead of being clipped to a fixed tier.
  columnKeysMap: { key: string; width?: string }[] = [
    { key: "identifier", width: "m" },
    { key: "url" },
    { key: "tls", width: "s" },
    { key: "description" }
  ];
  private readonly canDelete = computed(() => this.authService.actionAllowed("privacyideaserver_write"));
  readonly displayedColumns = computed(() => {
    const columns = this.columnKeysMap.map((column) => column.key);
    return this.canDelete() ? ["select", ...columns] : columns;
  });

  privacyideaDataSource = computed(() => {
    const servers = this.privacyideaServerService.remoteServerOptions();
    const dataSource = new MatTableDataSource(servers);
    dataSource.paginator = this.paginator() ?? null;
    dataSource.sort = this.sort;
    return dataSource;
  });

  selector = new RowSelector<PrivacyideaServer>({
    keyGetter: (server) => server.identifier,
    visibleRows: renderedRows(this.privacyideaDataSource)
  });

  protected readonly toolbarActions = computed<TableAction[]>(() => [
    {
      id: "create",
      label: $localize`:@@common.createPrivacyidea:Create PrivacyIDEA Server`,
      tone: "primary",
      width: "l",
      fontIcon: "mdi--pi-logo",
      iconClass: "icon-badge-pad-3",
      badge: true,
      visible: this.authService.actionAllowed("privacyideaserver_write"),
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

  openEditDialog(server?: PrivacyideaServer): void {
    if (server) {
      this.router.navigate([ROUTE_PATHS.EXTERNAL_SERVICES_PRIVACYIDEA_DETAILS, server.identifier]);
    } else {
      this.router.navigateByUrl(ROUTE_PATHS.EXTERNAL_SERVICES_PRIVACYIDEA_NEW);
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
          title: $localize`:@@piServer.deletePrivacyideaServers:Delete privacyIDEA Servers`,
          items: selected.map((row) => row.identifier),
          itemType: "privacyidea-server",
          confirmAction: { label: $localize`:@@common.delete:Delete`, value: true, type: "destruct" }
        }
      })
      .afterClosed()
      .subscribe((result) => {
        if (result) {
          selected.forEach(
            (row) => void this.privacyideaServerService.deletePrivacyideaServer(row.identifier).catch(() => undefined)
          );
          this.selector.deselectAllRows();
        }
      });
  }

  onFilterInput(value: string): void {
    const trimmed = (value ?? "").trim();
    this.filterString.set(trimmed);

    const ds = this.privacyideaDataSource();
    ds.filter = trimmed.toLowerCase();
  }

  resetFilter(): void {
    this.filterString.set("");
    const ds = this.privacyideaDataSource();
    ds.filter = "";
    const inputEl = this.filterInput?.nativeElement as HTMLInputElement | undefined;
    if (inputEl) {
      inputEl.value = "";
    }
  }
}
