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
import { MatSuffix } from "@angular/material/form-field";
import { InfoHintComponent } from "@components/shared/info-hint/info-hint.component";
import { NgClass } from "@angular/common";
import { Component, ElementRef, inject, linkedSignal, ViewChild, WritableSignal, computed } from "@angular/core";
import { MatButtonModule } from "@angular/material/button";
import { MatFormFieldModule } from "@angular/material/form-field";
import { MatIconModule } from "@angular/material/icon";
import { MatInputModule } from "@angular/material/input";
import { MatMenuModule } from "@angular/material/menu";
import { MatPaginator, MatPaginatorModule, PageEvent } from "@angular/material/paginator";
import { MatTableDataSource, MatTableModule } from "@angular/material/table";
import { ClearableInputComponent } from "@components/shared/clearable-input/clearable-input.component";
import { CopyableComponent } from "@components/shared/copyable/copyable.component";
import { FilterValueButtonComponent } from "@components/shared/filter-value-button/filter-value-button.component";
import { ErrorStateDirective } from "@components/shared/directives/error-state.directive";
import { ScrollToTopDirective } from "@components/shared/directives/app-scroll-to-top.directive";
import { PaginatorPageSizeTooltipDirective } from "@components/shared/directives/paginator-page-size-tooltip.directive";
import { PaginatorCompactRangeDirective } from "@components/shared/directives/paginator-compact-range.directive";
import { ScrollEdgesDirective } from "@components/shared/directives/scroll-edges.directive";
import { TableStateComponent } from "@components/shared/table-state/table-state.component";
import { TableState } from "@core/models/table_state/table-state";
import { FilterValue } from "@core/models/filter_value/filter_value";
import { AuthService, AuthServiceInterface } from "@services/auth/auth.service";
import { NotificationService, NotificationServiceInterface } from "@services/notification/notification.service";
import { TableUtilsService, TableUtilsServiceInterface } from "@services/table-utils/table-utils.service";
import {
  Challenge,
  ChallengesService,
  ChallengesServiceInterface
} from "@services/token/challenges/challenges.service";
import { TokenService, TokenServiceInterface } from "@services/token/token.service";
import { filterMatchTooltip, inlineFilterHint } from "@utils/filter-hint.utils";
import { exactMatch } from "@utils/filter.utils";
import { RefocusAfterReloadDirective } from "@components/shared/directives/refocus-after-reload.directive";

import { ChallengesTableActionsComponent } from "./challenges-table-actions/challenges-table-actions.component";
import { FilterByLabelPipe, SortByLabelPipe } from "@components/shared/pipes/aria-label.pipe";
import { ScrollFocusableDirective } from "@components/shared/directives/scroll-focusable.directive";
import { RouterLink } from "@angular/router";
import { ROUTE_PATHS } from "@app/route_paths";

// width: the col-width-* tier (see --column-width-* in styles.scss) each column's cell is fixed
// to, so the columns line up on the same scale other tables use and the table-state placeholder
// (see table-width() in table.scss) can be sized from the same numbers.
const columnKeysMap = [
  { key: "timestamp", label: $localize`:@@token.timestamp:Timestamp`, width: "l" },
  { key: "serial", label: $localize`:@@common.serial:Serial`, width: "m" },
  { key: "transaction_id", label: $localize`:@@token.transactionId:Transaction ID`, width: "l" },
  { key: "expiration", label: $localize`:@@token.expiration:Expiration`, width: "l" },
  { key: "otp_received", label: $localize`:@@token.received:Received`, width: "s" }
];

@Component({
  selector: "app-challenges-table",
  standalone: true,
  imports: [
    ErrorStateDirective,
    RouterLink,
    TableActionsTriggerComponent,
    ScrollFocusableDirective,
    FilterByLabelPipe,
    SortByLabelPipe,
    InfoHintComponent,
    MatSuffix,
    RefocusAfterReloadDirective,
    MatTableModule,
    MatPaginatorModule,
    MatFormFieldModule,
    MatInputModule,
    MatIconModule,
    MatButtonModule,
    MatMenuModule,
    NgClass,
    CopyableComponent,
    FilterValueButtonComponent,
    ScrollToTopDirective,
    ClearableInputComponent,
    ChallengesTableActionsComponent,
    ScrollEdgesDirective,
    TableStateComponent,
    PaginatorPageSizeTooltipDirective,
    PaginatorCompactRangeDirective
  ],
  templateUrl: "./challenges-table.component.html",
  styleUrls: ["./challenges-table.component.scss"]
})
export class ChallengesTableComponent {
  protected readonly tokenService: TokenServiceInterface = inject(TokenService);
  protected readonly tableUtilsService: TableUtilsServiceInterface = inject(TableUtilsService);
  protected readonly challengesService: ChallengesServiceInterface = inject(ChallengesService);
  protected readonly notificationService: NotificationServiceInterface = inject(NotificationService);
  protected readonly authService: AuthServiceInterface = inject(AuthService);

  columnsKeyMap = columnKeysMap;
  displayedColumns = columnKeysMap.map((c) => c.key);
  pageSizeOptions = this.tableUtilsService.pageSizeOptions;
  apiFilterKeys = this.challengesService.apiFilterKeys;
  readonly filterHint = inlineFilterHint();
  readonly filterMatchInfo = computed(() =>
    filterMatchTooltip(
      $localize`:@@common.challenge:Challenge`,
      [...this.challengesService.apiFilterKeys, ...this.challengesService.advancedApiFilterKeys],
      (key) => this.challengesService.exactMatchKeys.has(key)
    )
  );
  advancedApiFilterKeys = this.challengesService.advancedApiFilterKeys;
  tokenSerial = this.tokenService.tokenSerial;
  pageSize = this.challengesService.pageSize;
  pageIndex = this.challengesService.pageIndex;
  sort = this.challengesService.sort;
  length: WritableSignal<number> = linkedSignal({
    source: () => ({
      challengesResource: this.challengesService.challengesResource.hasValue()
        ? this.challengesService.challengesResource.value()
        : undefined,
      error: this.challengesService.challengesResource.error()
    }),
    computation: ({ challengesResource, error }, prev) => {
      if (error) {
        return 0;
      }
      return challengesResource?.result?.value?.count ?? prev?.value ?? 0;
    }
  });
  challengesDataSource: WritableSignal<MatTableDataSource<Challenge>> = linkedSignal({
    source: () => ({
      challengesResource: this.challengesService.challengesResource.hasValue()
        ? this.challengesService.challengesResource.value()
        : undefined,
      error: this.challengesService.challengesResource.error()
    }),
    computation: ({ challengesResource, error }, previous) => {
      if (error) {
        return new MatTableDataSource<Challenge>([]);
      }
      if (challengesResource) {
        return new MatTableDataSource(challengesResource.result?.value?.challenges);
      }
      // A reload in flight clears the resource value before the new response arrives - keep
      // showing the previous rows instead of flashing empty, now that the table itself stays
      // mounted through a reload (see TableState.lastKnownCount).
      return previous?.value ?? new MatTableDataSource<Challenge>([]);
    }
  });
  readonly tableState = new TableState({
    resource: this.challengesService.challengesResource,
    count: () => this.length(),
    filterActive: () => !this.challengesService.activeFilter().isEmpty,
    filterInRequest: true,
    allowed: () => this.authService.actionAllowed("getchallenges"),
    resetFilter: () => this.challengesService.clearFilter()
  });

  @ViewChild("filterHTMLInputElement", { static: false })
  filterInput!: ElementRef<HTMLInputElement>;

  @ViewChild(MatPaginator) paginator!: MatPaginator;

  onPageEvent(event: PageEvent) {
    this.pageSize.set(event.pageSize);
    this.pageIndex.set(event.pageIndex);
  }

  toggleFilter(filterKeyword: string): void {
    this.challengesService.updateFilter((current) =>
      this.tableUtilsService.toggleKeywordInFilter({
        keyword: filterKeyword,
        currentValue: current
      })
    );
  }

  isFilterSelected(filter: string, inputValue: FilterValue): boolean {
    return inputValue.hasKey(filter);
  }

  getFilterIconName(keyword: string): string {
    const isSelected = this.isFilterSelected(keyword, this.challengesService.activeFilter());
    return isSelected ? "filter_alt_off" : "filter_alt";
  }

  // A clicked cell value names one entry, so it is matched in full rather than anywhere in the column.
  addFilterValue(keyword: string, value: string): void {
    this.challengesService.updateFilter((current) => current.addEntry(keyword, exactMatch(value)));
  }

  onKeywordClick(filterKeyword: string): void {
    this.toggleFilter(filterKeyword);
    this.filterInput?.nativeElement.focus();
  }

  /** The details page a challenge's serial links to: the container's for a container challenge, else the token's. */
  serialLink(element: { data: { type: string }; serial: string }): string[] {
    const detailsPath =
      element.data && element.data.type === "container" ? ROUTE_PATHS.CONTAINERS_DETAILS : ROUTE_PATHS.TOKENS_DETAILS;
    return [detailsPath, element.serial];
  }
}
