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
import { CommonModule, KeyValuePipe } from "@angular/common";
import { Component, computed, inject, signal, viewChild } from "@angular/core";
import { MatButtonModule } from "@angular/material/button";
import { MatCheckbox } from "@angular/material/checkbox";
import { MatDividerModule } from "@angular/material/divider";
import { MatIconModule } from "@angular/material/icon";
import { MatMenuModule } from "@angular/material/menu";
import { MatPaginatorModule, PageEvent } from "@angular/material/paginator";
import { Sort } from "@angular/material/sort";
import { MatTableModule } from "@angular/material/table";
import { Router, RouterLink } from "@angular/router";
import { ROUTE_PATHS } from "@app/route_paths";
import { TableStateComponent } from "@components/shared/table-state/table-state.component";
import { TableState } from "@core/models/table_state/table-state";
import { FilterOption } from "@core/models/filter_value_generic/filter-option";
import { FilterValueGeneric } from "@core/models/filter_value_generic/filter-value-generic";
import { AuthService, AuthServiceInterface } from "@services/auth/auth.service";
import {
  ContainerTemplateService,
  ContainerTemplateServiceInterface
} from "@services/container-template/container-template.service";
import { ContainerTemplate } from "@services/container/container.service";
import { DialogService, DialogServiceInterface } from "@services/dialog/dialog.service";
import { RowSelector } from "@services/table-utils/row-selector";
import { ScrollEdgesDirective } from "@components/shared/directives/scroll-edges.directive";
import { PaginatorCompactRangeDirective } from "@components/shared/directives/paginator-compact-range.directive";
import { ContainerTemplatesFilterComponent } from "./container-templates-filter/container-templates-filter.component";
import {
  ContainerTemplatesTableActionsComponent
} from "./container-templates-table-actions/container-templates-table-actions.component";
import { ViewTemplateTokensComponent } from "./view-template-tokens/view-template-tokens.component";
import { FilterByLabelPipe, SortByLabelPipe } from "@components/shared/pipes/aria-label.pipe";
import { TableUtilsService, TableUtilsServiceInterface } from "@services/table-utils/table-utils.service";

const containerTemplateFilterOptions: FilterOption<ContainerTemplate>[] = [
  new FilterOption<ContainerTemplate>({
    key: "name",
    label: $localize`:@@common.name:Name`,
    matches: (item, filter) => {
      const filterValue = filter.getFilterOfKey("name");
      return !filterValue || item.name.toLowerCase().includes(filterValue.toLowerCase());
    }
  }),
  new FilterOption<ContainerTemplate>({
    key: "container_type",
    label: $localize`:@@common.containerType:Container Type`,
    matches: (item, filter) => {
      const filterValue = filter.getFilterOfKey("container_type");
      return !filterValue || item.container_type.toLowerCase().includes(filterValue.toLowerCase());
    }
  }),
  new FilterOption<ContainerTemplate>({
    key: "default",
    label: $localize`:@@common.default:Default`,
    toggle: (filter) => {
      const v = filter.getFilterOfKey("default")?.toLowerCase();
      if (v === "true") return filter.setValueOfKey("default", "false");
      if (v === "false") return filter.removeKey("default");
      return filter.setValueOfKey("default", "true");
    },
    getActionType: (filter) => {
      const v = filter.getFilterOfKey("default")?.toLowerCase();
      return v === "true" ? "change" : v === "false" ? "remove" : "add";
    },
    matches: (item, filter) => {
      const filterValue = filter.getFilterOfKey("default");
      return !filterValue || (filterValue === "true" ? item.default === true : item.default === false);
    }
  }),
  new FilterOption<ContainerTemplate>({
    key: "tokens",
    label: $localize`:@@common.tokens:Tokens`,
    matches: (item, filter) => {
      const filterString = filter.getFilterOfKey("tokens");
      if (!filterString) return true;
      if (!item.template_options.tokens) return false;
      return item.template_options.tokens.some((token) =>
        Object.values(token).some((val) => val?.toString().toLowerCase().includes(filterString.toLowerCase()))
      );
    }
  })
];

const UNSORTED: Sort = { active: "", direction: "" };

@Component({
  selector: "app-container-templates",
  standalone: true,
  imports: [
    TableActionsTriggerComponent,
    SortByLabelPipe,
    FilterByLabelPipe,
    CommonModule,
    KeyValuePipe,
    MatIconModule,
    MatButtonModule,
    MatMenuModule,
    MatDividerModule,
    MatTableModule,
    ContainerTemplatesFilterComponent,
    ContainerTemplatesTableActionsComponent,
    MatCheckbox,
    ViewTemplateTokensComponent,
    MatPaginatorModule,
    TableStateComponent,
    RouterLink,
    ScrollEdgesDirective,
    PaginatorCompactRangeDirective
  ],
  templateUrl: "./container-templates.component.html",
  styleUrl: "./container-templates.component.scss"
})
export class ContainerTemplatesComponent {
  protected selectTemplateLabel(name?: string): string {
    return name
      ? $localize`:@@container.selectTemplateNamed:Select template ${name}:NAME:`
      : $localize`:@@container.selectTemplate:Select template`;
  }

  protected editTemplateLabel(name?: string): string {
    return name
      ? $localize`:@@container.editTemplateNamed:Edit template ${name}:NAME:`
      : $localize`:@@container.editTemplate:Edit template`;
  }

  readonly containerTemplateService: ContainerTemplateServiceInterface = inject(ContainerTemplateService);
  readonly authService: AuthServiceInterface = inject(AuthService);
  readonly dialogService: DialogServiceInterface = inject(DialogService);
  readonly router = inject(Router);
  readonly filterComponent = viewChild(ContainerTemplatesFilterComponent);

  // width: the col-width-* tier (see --column-width-* in styles.scss) each column's cell is fixed
  // to; "tokens" has no tier because its list of tokens can badly overflow and must stay flexible
  // (see table-width() in table.scss, which sums the other columns' tiers).
  readonly columns = {
    name: { label: $localize`:@@common.name:Name`, filterable: true, sortable: true, width: "m" },
    container_type: {
      label: $localize`:@@common.containerType:Container Type`,
      filterable: true,
      sortable: true,
      width: "s"
    },
    default: { label: $localize`:@@common.default:Default`, filterable: true, sortable: true, width: "s" },
    tokens: { label: $localize`:@@common.tokens:Tokens`, filterable: true, sortable: false, width: undefined }
  } as const;

  readonly columnKeys = computed(() => {
    const columns = Object.keys(this.columns);
    const canActOnSelection =
      this.authService.actionAllowed("container_template_create") ||
      this.authService.actionAllowed("container_template_delete");
    return canActOnSelection ? ["select", ...columns] : columns;
  });

  readonly filter = signal<FilterValueGeneric<ContainerTemplate>>(
    new FilterValueGeneric({ availableFilters: containerTemplateFilterOptions })
  );

  readonly ROUTE_PATHS = ROUTE_PATHS;
  readonly tableState = new TableState({
    resource: this.containerTemplateService.templatesResource,
    count: () => this.containerTemplateService.templates().length,
    allowed: () => this.authService.actionAllowed("container_template_list"),
    resetFilter: () => this.onFilterChange(this.filter().clear())
  });
  readonly emptyHint = computed(() =>
    this.authService.actionAllowed("container_template_create")
      ? $localize`:@@container.createTemplateRoll:Create a template to roll out containers with a predefined set of tokens.`
      : ""
  );
  readonly pageIndex = signal(0);
  readonly pageSize = signal(10);
  readonly pageSizeOptions = signal([5, 10, 25, 100]);
  protected readonly tableUtilsService: TableUtilsServiceInterface = inject(TableUtilsService);
  readonly activeSort = signal<Sort>({ active: "", direction: "" });

  readonly filteredContainerTemplates = computed(() => {
    const templates = this.containerTemplateService.templates();
    if (templates.length === 0) {
      return [];
    }
    return this.filter().hasActiveFilters ? this.filter().filterItems(templates) : templates;
  });

  readonly sortedContainerTemplates = computed(() => {
    const data = [...this.filteredContainerTemplates()];
    const sort = this.activeSort();

    if (!sort.active || sort.direction === "" || this.containerTemplateService.templates().length === 0) {
      return data;
    }

    return data.sort((a, b) => {
      const isAsc = sort.direction === "asc";
      const valueA = a[sort.active as keyof ContainerTemplate];
      const valueB = b[sort.active as keyof ContainerTemplate];

      if (valueA === valueB) {
        return 0;
      }

      const modifier = isAsc ? 1 : -1;

      if (typeof valueA === "string" && typeof valueB === "string") {
        return valueA.localeCompare(valueB) * modifier;
      }
      if (valueA === undefined || valueA === null) {
        return 1 * modifier; // undefined/null values are sorted last
      }
      if (valueB === undefined || valueB === null) {
        return -1 * modifier; // undefined/null values are sorted last
      }

      return (valueA < valueB ? -1 : 1) * modifier;
    });
  });

  readonly totalLength = computed(() => {
    const templates = this.containerTemplateService.templates();
    return templates.length > 0 ? this.filteredContainerTemplates().length : 0;
  });

  readonly pagedContainerTemplates = computed(() => {
    const data = this.sortedContainerTemplates();
    const templates = this.containerTemplateService.templates();
    if (templates.length === 0) return data;

    const startIndex = this.pageIndex() * this.pageSize();
    return data.slice(startIndex, startIndex + this.pageSize());
  });

  readonly selector = new RowSelector<ContainerTemplate>({
    keyGetter: (template) => template.name,
    visibleRows: computed(() => this.pagedContainerTemplates().filter((template) => !!template.name))
  });

  readonly keepOrder = () => 0;

  onSortClick(column: string): void {
    this.tableUtilsService.onSortButtonClick(column, this.activeSort, UNSORTED);
  }

  ariaSort(column: string): "ascending" | "descending" | "none" {
    const { active, direction } = this.activeSort();
    if (active !== column || direction === "") {
      return "none";
    }
    return direction === "asc" ? "ascending" : "descending";
  }

  onPageEvent(event: PageEvent): void {
    this.pageSize.set(event.pageSize);
    this.pageIndex.set(event.pageIndex);
  }

  onFilterChange(newFilter: FilterValueGeneric<ContainerTemplate>): void {
    this.filter.set(newFilter);
    this.pageIndex.set(0);
  }

  onClickFilter(filterKey: string): void {
    const option = containerTemplateFilterOptions.find((o) => o.key === filterKey);
    this.onFilterChange(option?.toggle ? option.toggle(this.filter()) : this.filter().toggleKey(filterKey));
    this.filterComponent()?.focusInput();
  }

  onContainerTypeSelected(type: string | undefined): void {
    const current = this.filter();
    this.onFilterChange(type ? current.setValueOfKey("container_type", type) : current.removeKey("container_type"));
  }

  getFilterIconName(columnKey: string): string {
    const actionType =
      containerTemplateFilterOptions.find((o) => o.key === columnKey)?.getActionType?.(this.filter()) ?? "none";
    switch (actionType) {
      case "add":
        return "filter_alt";
      case "remove":
        return "filter_alt_off";
      case "change":
        return "screen_rotation_alt";
      default:
        return "filter_alt";
    }
  }

  onClickTemplateName(template: ContainerTemplate): void {
    if (!template.name) return;
    this.router.navigate([ROUTE_PATHS.CONTAINERS_TEMPLATES_DETAILS, template.name]);
  }
}
