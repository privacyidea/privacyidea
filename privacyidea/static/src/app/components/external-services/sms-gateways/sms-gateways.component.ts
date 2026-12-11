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
import { SmsGateway, SmsGatewayService, SmsGatewayServiceInterface } from "@services/sms-gateway/sms-gateway.service";
import { PaginatorCompactRangeDirective } from "@components/shared/directives/paginator-compact-range.directive";
import { RefocusAfterReloadDirective } from "@components/shared/directives/refocus-after-reload.directive";
import { ScrollEdgesDirective } from "@components/shared/directives/scroll-edges.directive";

import { MatIconModule } from "@angular/material/icon";
import { MatFormField, MatInput, MatLabel } from "@angular/material/input";
import { MatPaginator } from "@angular/material/paginator";
import { MatSort, MatSortModule } from "@angular/material/sort";
import { MatTableDataSource, MatTableModule } from "@angular/material/table";
import { Router } from "@angular/router";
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
  selector: "app-sms-gateways",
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
  templateUrl: "./sms-gateways.component.html",
  styleUrl: "./sms-gateways.component.scss"
})
export class SmsGatewaysComponent {
  protected readonly smsGatewayService: SmsGatewayServiceInterface = inject(SmsGatewayService);
  protected readonly authService: AuthServiceInterface = inject(AuthService);
  protected readonly dialogService: DialogServiceInterface = inject(DialogService);
  protected readonly tableUtilsService: TableUtilsServiceInterface = inject(TableUtilsService);
  protected readonly ROUTE_PATHS = ROUTE_PATHS;
  private readonly router = inject(Router);

  filterString = signal<string>("");
  pageSizeOptions = this.tableUtilsService.pageSizeOptions;
  totalLength: WritableSignal<number> = computed(
    () => this.smsGatewayService.smsGateways().length
  ) as WritableSignal<number>;
  readonly tableState = new TableState({
    resource: this.smsGatewayService.smsGatewayResource,
    count: () => this.smsGatewayService.smsGateways().length,
    allowed: () => this.authService.actionAllowed("smsgateway_read"),
    resetFilter: () => this.resetFilter()
  });
  readonly emptyHint = computed(() =>
    this.authService.actionAllowed("smsgateway_write")
      ? $localize`:@@smsGateway.createSMSGateway:Create an SMS gateway to send one-time passwords by text message.`
      : ""
  );

  readonly paginator = viewChild(MatPaginator);
  @ViewChild(MatSort) sort!: MatSort;
  @ViewChild("filterHTMLInputElement", { static: false }) filterInput!: ElementRef<HTMLInputElement>;

  private readonly canDelete = computed(() => this.authService.actionAllowed("smsgateway_write"));
  readonly displayedColumns = computed(() => {
    const columns = ["name", "description", "providermodule"];
    return this.canDelete() ? ["select", ...columns] : columns;
  });

  // width: the col-width-* tier (see --column-width-* in styles.scss) each column's cell is fixed
  // to; the sum of these tiers (see table-width() in table.scss) also sizes the table-state panel
  // shown in place of the table, so it matches the table's own footprint instead of a fixed guess.
  columnWidths: Record<string, string> = {
    name: "m",
    description: "xl",
    providermodule: "l"
  };

  smsDataSource = computed(() => {
    const gateways = this.smsGatewayService.smsGateways();
    const dataSource = new MatTableDataSource(gateways);
    dataSource.paginator = this.paginator() ?? null;
    dataSource.sort = this.sort;
    return dataSource;
  });

  selector = new RowSelector<SmsGateway>({
    keyGetter: (gateway) => gateway.name,
    visibleRows: renderedRows(this.smsDataSource)
  });

  protected readonly toolbarActions = computed<TableAction[]>(() => [
    {
      id: "create",
      label: $localize`:@@common.createSmsGateway:Create SMS Gateway`,
      tone: "primary",
      width: "l",
      icon: "sms",
      iconClass: "icon-badge-pad-3",
      badge: true,
      visible: this.authService.actionAllowed("smsgateway_write"),
      run: () => this.onCreateNewGateway()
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

  onCreateNewGateway(): void {
    this.router.navigateByUrl(ROUTE_PATHS.EXTERNAL_SERVICES_SMS_NEW);
  }

  onEditGateway(gateway: SmsGateway): void {
    this.router.navigate([ROUTE_PATHS.EXTERNAL_SERVICES_SMS_DETAILS, gateway.name]);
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
          title: $localize`:@@smsGateway.deleteSmsGateways:Delete SMS Gateways`,
          items: selected.map((gateway) => gateway.name),
          itemType: "sms-gateway",
          confirmAction: { label: $localize`:@@common.delete:Delete`, value: true, type: "destruct" }
        }
      })
      .afterClosed()
      .subscribe((result) => {
        if (result) {
          selected.forEach(
            (gateway) => void this.smsGatewayService.deleteSmsGateway(gateway.name).catch(() => undefined)
          );
          this.selector.deselectAllRows();
        }
      });
  }

  onFilterInput(value: string): void {
    const trimmed = (value ?? "").trim();
    this.filterString.set(trimmed);

    const ds = this.smsDataSource();
    ds.filter = trimmed.toLowerCase();
  }

  resetFilter(): void {
    this.filterString.set("");
    const ds = this.smsDataSource();
    ds.filter = "";
    const inputEl = this.filterInput?.nativeElement as HTMLInputElement | undefined;
    if (inputEl) {
      inputEl.value = "";
    }
  }
}
