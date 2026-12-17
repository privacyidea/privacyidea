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
import { CommonModule } from "@angular/common";
import {
  Component,
  computed,
  ElementRef,
  inject,
  linkedSignal,
  signal,
  viewChild,
  ViewChild,
  WritableSignal
} from "@angular/core";
import { MatButtonModule } from "@angular/material/button";
import { MatFormField } from "@angular/material/form-field";
import { MatIcon } from "@angular/material/icon";
import { MatInput, MatLabel } from "@angular/material/input";
import { MatPaginator } from "@angular/material/paginator";
import { MatSlideToggle } from "@angular/material/slide-toggle";
import { Sort } from "@angular/material/sort";
import { MatTableDataSource, MatTableModule } from "@angular/material/table";
import { MatTooltip } from "@angular/material/tooltip";
import { Router, RouterLink } from "@angular/router";
import { ROUTE_PATHS } from "@app/route_paths";
import { ClearableInputComponent } from "@components/shared/clearable-input/clearable-input.component";
import { ScrollToTopDirective } from "@components/shared/directives/app-scroll-to-top.directive";
import { PaginatorCompactRangeDirective } from "@components/shared/directives/paginator-compact-range.directive";
import { HighlightPipe } from "@components/shared/pipes/highlight.pipe";
import { TableStateComponent } from "@components/shared/table-state/table-state.component";
import { FilterValueButtonComponent } from "@components/shared/filter-value-button/filter-value-button.component";
import { TableState } from "@core/models/table_state/table-state";
import { AuthService } from "@services/auth/auth.service";
import { EMPTY_EVENT, EventHandler, EventService, isValidOrdering, MAX_ORDERING } from "@services/event/event.service";
import { NotificationService } from "@services/notification/notification.service";
import { TableUtilsService, TableUtilsServiceInterface } from "@services/table-utils/table-utils.service";
import { exactMatch, matchesFilterTerm, splitExactMatch } from "@utils/filter.utils";
import { of } from "rxjs";
import { RefocusAfterReloadDirective } from "@components/shared/directives/refocus-after-reload.directive";
import { FocusAfterRowRemovalDirective } from "@components/shared/directives/focus-after-row-removal.directive";
import { ScrollEdgesDirective } from "@components/shared/directives/scroll-edges.directive";
import { TooltipAriaLabelDirective } from "@components/shared/directives/tooltip-aria-label.directive";
import { SortByLabelPipe } from "@components/shared/pipes/aria-label.pipe";

@Component({
  selector: "app-event",
  imports: [
    RouterLink,
    TableActionsComponent,
    TableActionsTriggerComponent,
    SortByLabelPipe,
    TooltipAriaLabelDirective,
    RefocusAfterReloadDirective,
    FocusAfterRowRemovalDirective,
    CommonModule,
    MatTableModule,
    MatButtonModule,
    ScrollToTopDirective,
    MatIcon,
    MatSlideToggle,
    ClearableInputComponent,
    FilterValueButtonComponent,
    MatFormField,
    MatInput,
    MatLabel,
    MatPaginator,
    HighlightPipe,
    MatTooltip,
    TableStateComponent,
    ScrollEdgesDirective,
    PaginatorCompactRangeDirective
  ],
  standalone: true,
  templateUrl: "./event.component.html",
  styleUrl: "./event.component.scss"
})
export class EventComponent {
  protected readonly trackByEventHandlerId = (_index: number, row: EventHandler): number | null => row.id;
  protected readonly ROUTE_PATHS = ROUTE_PATHS;
  protected readonly authService = inject(AuthService);
  protected readonly eventService = inject(EventService);
  protected readonly notificationService = inject(NotificationService);
  protected readonly EMPTY_EVENT = EMPTY_EVENT;
  private readonly router = inject(Router);
  protected readonly tableUtilsService: TableUtilsServiceInterface = inject(TableUtilsService);
  protected readonly Object = Object;
  protected readonly of = of;
  protected readonly Array = Array;
  columnKeysMap: Record<string, string> = {
    ordering: $localize`:@@common.ordering:Ordering`,
    name: $localize`:@@common.name:Name`,
    handlermodule: $localize`:@@event.handlerModule:Handler Module`,
    position: $localize`:@@event.position:Position`,
    event: $localize`:@@common.events:Events`,
    action: $localize`:@@common.action:Action`,
    conditions: $localize`:@@common.conditions:Conditions`,
    active: $localize`:@@common.active:Active`,
    delete: $localize`:@@common.delete:Delete`
  };
  // The col-width-* tier (see --column-width-* in styles.scss) each column's cell is fixed to, so the
  // columns line up on the same scale other tables use. "event", "action" and "conditions" hold lists
  // or free text that can badly overflow, so they are left out and keep their previous flexible width.
  columnWidths: Record<string, string> = {
    ordering: "s",
    name: "m",
    handlermodule: "s",
    position: "s",
    active: "s",
    delete: "s"
  };
  columnKeys = computed(() => {
    let keys = Object.keys(this.columnKeysMap);
    if (!this.authService.actionAllowed("eventhandling_write")) {
      keys = keys.filter((k) => k !== "delete");
    }
    return keys;
  });

  detailedView = signal(false);

  protected readonly toolbarActions = computed<TableAction[]>(() => [
    {
      id: "create",
      label: $localize`:@@event.createNewEvent:Create Event Handler`,
      tone: "primary",
      width: "xl",
      icon: "flag",
      iconClass: "icon-badge-pad-3",
      badge: true,
      visible: this.authService.actionAllowed("eventhandling_write"),
      run: () => this.onCreateNewEventHandler()
    },
    {
      id: "detailed-view",
      label: $localize`:@@common.detailedView:Detailed View`,
      tone: "secondary",
      width: "m",
      kind: "toggle",
      checked: this.detailedView(),
      run: () => this.toggleDetailedView()
    }
  ]);
  @ViewChild("filterHTMLInputElement", { static: false }) filterInput!: ElementRef<HTMLInputElement>;
  pageSizeOptions = this.tableUtilsService.pageSizeOptions;
  paginator = viewChild(MatPaginator);
  sort = signal({ active: "", direction: "" } as Sort);
  filterString = signal<string>("");
  // A term that asks for an exact match is highlighted without its prefix, which the text does not contain.
  readonly highlightTerm = computed(() => splitExactMatch(this.filterString().trim()).text);
  totalLength: WritableSignal<number> = linkedSignal({
    source: this.eventService.eventHandlers,
    computation: (eventResource, previous) => {
      if (eventResource) {
        return eventResource.length ?? 0;
      }
      return previous?.value ?? 0;
    }
  });
  readonly tableState = new TableState({
    resource: this.eventService.allEventsResource,
    count: () => this.eventService.eventHandlers()?.length ?? 0,
    allowed: () => this.authService.actionAllowed("eventhandling_read"),
    resetFilter: () => this.onClearFilter()
  });
  eventHandlerDataSource: WritableSignal<MatTableDataSource<EventHandler>> = linkedSignal({
    source: () => ({
      eventHandlers: this.eventService.eventHandlers(),
      paginator: this.paginator(),
      sort: this.sort()
    }),
    computation: (source) => {
      const sorted = this.clientsideSortEventData(source.eventHandlers ?? [], this.sort());
      const dataSource = new MatTableDataSource(sorted);
      dataSource.paginator = source.paginator ?? null;

      dataSource.filterPredicate = (data: EventHandler, filter: string) => {
        const normalizedFilter = filter.trim().toLowerCase();
        if (!normalizedFilter) {
          return true;
        }
        return (
          matchesFilterTerm(data.name, normalizedFilter) ||
          matchesFilterTerm(data.handlermodule, normalizedFilter) ||
          matchesFilterTerm(data.position, normalizedFilter) ||
          matchesFilterTerm(data.action, normalizedFilter) ||
          this.filterMatchesActionOptions(data, normalizedFilter) ||
          this.filterMatchesEvents(data, normalizedFilter) ||
          this.filterMatchesConditions(data, normalizedFilter)
        );
      };

      return dataSource;
    }
  });

  formatConditions(conditions: unknown): string {
    if (!conditions || typeof conditions !== "object") return "";
    return Object.entries(conditions as Record<string, unknown>)
      .map(([key, value]) => `${key}: ${String(value)}`)
      .join(", ");
  }

  onFilterInput(value: string): void {
    this.filterString.set(value);
    const ds = this.eventHandlerDataSource();
    ds.filter = value.trim().toLowerCase();
  }

  // A clicked event names one event, so it is matched in full rather than anywhere in a handler.
  filterByEvent(event: string): void {
    this.onFilterInput(exactMatch(event));
  }

  onCreateNewEventHandler() {
    this.router.navigateByUrl(ROUTE_PATHS.EVENTS_NEW);
  }

  async onDeleteEventHandler(eventHandler: EventHandler) {
    await this.eventService.deleteWithConfirmDialog(eventHandler);
    this.eventService.allEventsResource.reload();
  }

  getEventArray(event: unknown): string[] {
    return Array.isArray(event) ? event : [];
  }

  toggleDetailedView(): void {
    this.detailedView.set(!this.detailedView());
  }

  onClearFilter() {
    this.filterString.set("");
    this.onFilterInput("");
  }

  toggleActive(eventHandler: EventHandler): void {
    if (eventHandler.active) {
      this.eventService.disableEvent(eventHandler.id);
    } else {
      this.eventService.enableEvent(eventHandler.id);
    }
  }

  commitOrdering(eventHandler: EventHandler, input: HTMLInputElement): void {
    const ordering = Number(input.value);
    // The upper bound is the largest value the ordering column holds, so an out-of-range value is rejected
    // here instead of failing in the database
    if (input.value.trim() === "" || !isValidOrdering(ordering)) {
      input.value = String(eventHandler.ordering);
      this.notificationService.warning(
        $localize`:@@event.orderingHasToBeAWholeNumber:The ordering has to be a whole number between 0 and ${MAX_ORDERING}:MAXIMUM:.`
      );
      return;
    }
    if (ordering === eventHandler.ordering) {
      return;
    }

    this.eventService.updateOrdering(eventHandler, ordering).subscribe((response) => {
      this.eventService.allEventsResource.reload();
      if (response?.result?.value === undefined) {
        input.value = String(eventHandler.ordering);
        this.notificationService.error(
          $localize`:@@event.orderingNotSaved:The new ordering was not saved. The event handlers are unchanged.`
        );
        return;
      }
      this.notificationService.success(
        $localize`:@@event.orderingUpdated:Updated the ordering of ${eventHandler.name}:HANDLER:.`
      );
    });
  }

  private filterMatchesEvents(data: EventHandler, filter: string): boolean {
    // checks if the filter string matches any of the events in the event handler
    for (const event of data.event) {
      if (matchesFilterTerm(event, filter)) {
        return true;
      }
    }
    return false;
  }

  private filterMatchesConditions(data: EventHandler, filter: string): boolean {
    // checks if the filter string matches any of the events in the event handler
    for (const condition of Object.entries(data.conditions)) {
      if (matchesFilterTerm(condition[0] + ": " + condition[1], filter)) {
        return true;
      }
    }
    return false;
  }

  private filterMatchesActionOptions(data: EventHandler, filter: string): boolean {
    // checks if the filter string matches any of the events in the event handler
    for (const option of Object.entries(data.options || {})) {
      if (matchesFilterTerm(option[0] + ": " + option[1], filter)) {
        return true;
      }
    }
    return false;
  }

  private clientsideSortEventData(data: EventHandler[], s: Sort): EventHandler[] {
    if (!s.direction) return data;
    const dir = s.direction === "asc" ? 1 : -1;
    const key = s.active as keyof EventHandler;
    return data.sort((a: EventHandler, b: EventHandler) => {
      const rawA = a?.[key];
      const rawB = b?.[key];
      if (typeof rawA === "number" && typeof rawB === "number") {
        return (rawA - rawB) * dir;
      }
      const va = (rawA ?? "").toString().toLowerCase();
      const vb = (rawB ?? "").toString().toLowerCase();
      if (va < vb) return -1 * dir;
      if (va > vb) return 1 * dir;
      return 0;
    });
  }
}
