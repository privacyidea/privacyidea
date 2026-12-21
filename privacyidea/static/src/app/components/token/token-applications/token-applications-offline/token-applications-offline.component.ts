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

import { MatSuffix } from "@angular/material/form-field";
import { InfoHintComponent } from "@components/shared/info-hint/info-hint.component";
import { NgClass } from "@angular/common";
import { Component, computed, ElementRef, inject, ViewChild } from "@angular/core";
import { MatButtonModule } from "@angular/material/button";
import { MatIconModule } from "@angular/material/icon";
import { MatInput } from "@angular/material/input";
import { MatPaginatorModule } from "@angular/material/paginator";
import { MatFormField, MatLabel } from "@angular/material/select";
import { MatTableDataSource, MatTableModule } from "@angular/material/table";
import { MatTabsModule } from "@angular/material/tabs";
import { MatError, MatHint } from "@angular/material/form-field";
import { ClearableInputComponent } from "@components/shared/clearable-input/clearable-input.component";
import { CopyableComponent } from "@components/shared/copyable/copyable.component";
import { FilterValueButtonComponent } from "@components/shared/filter-value-button/filter-value-button.component";
import { TableStateComponent } from "@components/shared/table-state/table-state.component";
import { TableState } from "@core/models/table_state/table-state";
import { TokenApplicationsActionsComponent } from "@components/token/token-applications/token-applications-actions/token-applications-actions.component";
import { AuthService, AuthServiceInterface } from "@services/auth/auth.service";
import { MachineService, MachineServiceInterface, TokenApplication } from "@services/machine/machine.service";
import { TableUtilsService, TableUtilsServiceInterface } from "@services/table-utils/table-utils.service";
import { TokenService, TokenServiceInterface } from "@services/token/token.service";
import { filterMatchTooltip, inlineFilterHint } from "@utils/filter-hint.utils";
import { exactMatch } from "@utils/filter.utils";
import { ErrorStateDirective } from "@components/shared/directives/error-state.directive";
import { RefocusAfterReloadDirective } from "@components/shared/directives/refocus-after-reload.directive";
import { PaginatorCompactRangeDirective } from "@components/shared/directives/paginator-compact-range.directive";
import { FilterByLabelPipe, SortByLabelPipe } from "@components/shared/pipes/aria-label.pipe";
import { ScrollFocusableDirective } from "@components/shared/directives/scroll-focusable.directive";
import { RouterLink } from "@angular/router";
import { ROUTE_PATHS } from "@app/route_paths";

@Component({
  selector: "app-token-applications-offline",
  standalone: true,
  imports: [
    ErrorStateDirective,
    RouterLink,
    ScrollFocusableDirective,
    FilterByLabelPipe,
    SortByLabelPipe,
    InfoHintComponent,
    MatSuffix,
    RefocusAfterReloadDirective,
    MatTabsModule,
    MatTableModule,
    MatPaginatorModule,
    MatError,
    MatFormField,
    MatInput,
    MatLabel,
    NgClass,
    CopyableComponent,
    FilterValueButtonComponent,
    ClearableInputComponent,
    MatIconModule,
    MatButtonModule,
    TokenApplicationsActionsComponent,
    MatHint,
    TableStateComponent,
    PaginatorCompactRangeDirective
  ],
  templateUrl: "./token-applications-offline.component.html",
  styleUrls: ["./token-applications-offline.component.scss"]
})
export class TokenApplicationsOfflineComponent {
  protected readonly ROUTE_PATHS = ROUTE_PATHS;
  protected readonly machineService: MachineServiceInterface = inject(MachineService);
  protected readonly tableUtilsService: TableUtilsServiceInterface = inject(TableUtilsService);
  protected readonly tokenService: TokenServiceInterface = inject(TokenService);
  protected readonly authService: AuthServiceInterface = inject(AuthService);
  readonly columnsKeyMap = this.tableUtilsService.pickColumns("serial", "count", "rounds");
  // The col-width-* tier (see --column-width-* in styles.scss) each column is fixed to: the serial is
  // medium, the count and rounds numbers are small.
  protected readonly columnWidths: Readonly<Record<string, "s" | "m" | "l" | "xl">> = {
    serial: "m",
    count: "s",
    rounds: "s"
  };
  readonly columnKeys = [...this.tableUtilsService.getColumnKeys(this.columnsKeyMap)];
  pageSizeOptions = this.tableUtilsService.pageSizeOptions;
  length = computed(() => this.machineService.tokenApplications()?.length ?? 0);
  displayedColumns: string[] = this.columnsKeyMap.map((column) => column.key);
  sort = this.machineService.sort;
  readonly filterHint = inlineFilterHint();
  readonly filterMatchInfo = computed(() =>
    filterMatchTooltip(
      $localize`:@@token.offlineMachine:Offline machine`,
      [...this.machineService.apiFilterKeys, ...this.machineService.advancedApiFilterKeys],
      (key) => this.machineService.isExactMatchKey(key)
    )
  );

  dataSource = computed(() => {
    const data = this.machineService.tokenApplications();
    if (data) {
      return new MatTableDataSource<TokenApplication>(data);
    }
    return new MatTableDataSource<TokenApplication>([]);
  });
  readonly tableState = new TableState({
    resource: this.machineService.tokenApplicationResource,
    count: () => this.length(),
    filterActive: () => !this.machineService.activeFilter().isEmpty,
    filterInRequest: true,
    allowed: () => this.authService.actionAllowed("manage_machine_tokens"),
    resetFilter: () => this.machineService.clearFilter()
  });
  @ViewChild("filterInput", { static: false })
  filterInput!: ElementRef<HTMLInputElement>;

  getObjectStrings(options: object) {
    return Object.entries(options).map(([key, value]) => `${key}: ${value}`);
  }

  getFilterIconName(keyword: string): string {
    return this.machineService.getFilterIconName(keyword);
  }

  // A clicked cell value names one entry, so it is matched in full rather than anywhere in the column.
  addFilterValue(keyword: string, value: string): void {
    this.machineService.updateFilter((current) => current.addEntry(keyword, exactMatch(value)));
  }

  onKeywordClick(filterKeyword: string): void {
    this.machineService.toggleFilter(filterKeyword);
    this.machineService.focusActiveInput();
  }
}
