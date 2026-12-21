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
import { filterMatchTooltip } from "@utils/filter-hint.utils";
import { DatePipe, formatDate, NgClass, NgTemplateOutlet } from "@angular/common";
import { InteractivityChecker } from "@angular/cdk/a11y";
import {
  afterNextRender,
  Component,
  computed,
  effect,
  ElementRef,
  inject,
  Injector,
  linkedSignal,
  signal,
  viewChild,
  ViewChild,
  WritableSignal
} from "@angular/core";
import { MatButtonModule } from "@angular/material/button";
import { provideNativeDateAdapter } from "@angular/material/core";
import { MatDivider } from "@angular/material/divider";
import {
  DateRange,
  MAT_DATE_RANGE_SELECTION_STRATEGY,
  MatCalendar,
  MatDatepickerModule
} from "@angular/material/datepicker";
import { MatError, MatFormField, MatHint, MatLabel } from "@angular/material/form-field";
import { MatIcon, MatIconModule } from "@angular/material/icon";
import { MatInput } from "@angular/material/input";
import { MatMenuModule, MatMenuTrigger } from "@angular/material/menu";
import { MatTooltipModule } from "@angular/material/tooltip";
import { MatPaginator, PageEvent } from "@angular/material/paginator";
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
import { TableStateComponent } from "@components/shared/table-state/table-state.component";
import { TableState } from "@core/models/table_state/table-state";
import { RouterLink } from "@angular/router";
import { ConditionalAccessCell } from "./cells/conditional-access-cell/conditional-access-cell";
import { hasInfoContent, InfoCell } from "./cells/info-cell/info-cell";
import { ReasonCell } from "./cells/reason-cell/reason-cell";
import { isRecord } from "./reason-detail";
import { ClearableInputComponent } from "@components/shared/clearable-input/clearable-input.component";
import { SourceIpCell } from "./cells/source-ip-cell/source-ip-cell";
import { SortedRangeSelectionStrategy } from "./sorted-range-selection-strategy";
import { TimeRangeSlider } from "./time-range-slider/time-range-slider";
import { CopyableComponent } from "@components/shared/copyable/copyable.component";
import { FilterValueButtonComponent } from "@components/shared/filter-value-button/filter-value-button.component";
import { ScrollToTopDirective } from "@components/shared/directives/app-scroll-to-top.directive";
import { RefocusAfterReloadDirective } from "@components/shared/directives/refocus-after-reload.directive";
import { ErrorStateDirective } from "@components/shared/directives/error-state.directive";
import { PaginatorCompactRangeDirective } from "@components/shared/directives/paginator-compact-range.directive";
import { PaginatorPageSizeTooltipDirective } from "@components/shared/directives/paginator-page-size-tooltip.directive";
import { ScrollEdgesDirective } from "@components/shared/directives/scroll-edges.directive";
import { TruncationTooltipDirective } from "@components/shared/directives/truncation-tooltip.directive";
import { BreakableCodeComponent } from "@components/shared/breakable-code/breakable-code.component";
import { MultiSelectFilterComponent } from "@components/shared/multi-select-filter/multi-select-filter.component";
import { MultiSelectFilterOption } from "@components/shared/multi-select-filter/multi-select-filter-option";
import { MultiSelectMenuComponent } from "@components/shared/multi-select-filter/multi-select-menu/multi-select-menu.component";
import { AuthService, AuthServiceInterface } from "@services/auth/auth.service";
import { ClientsService, ClientsServiceInterface } from "@services/clients/clients.service";
import {
  ConditionalAccessPolicyService,
  ConditionalAccessPolicyServiceInterface
} from "@services/conditional-access/conditional-access-policy.service";
import {
  AUTHENTICATION_LOG_DEFAULT_PAGE_SIZE,
  AuthenticationLogEntry,
  AuthenticationLogService,
  AuthenticationLogServiceInterface
} from "@services/authentication-log/authentication-log.service";
import { ROUTE_PATHS } from "@app/route_paths";
import { IntegrationsService, IntegrationsServiceInterface } from "@services/integrations/integrations.service";
import { RealmService, RealmServiceInterface } from "@services/realm/realm.service";
import { TableUtilsService, TableUtilsServiceInterface } from "@services/table-utils/table-utils.service";
import { toFilterDisplay } from "@utils/date-format.utils";
import { StringUtils } from "@utils/string.utils";
import { USER_ROLE_CONFIG, UserRoleBadge, userRoleBadge as roleBadgeFor } from "../user-roles";
import { FilterByLabelPipe, SortByLabelPipe } from "@components/shared/pipes/aria-label.pipe";
import { TooltipAriaLabelDirective } from "@components/shared/directives/tooltip-aria-label.directive";

// CSS highlight class per event outcome; outcome values come from the backend's AuthEventOutcome (GET
// /authenticationlog/eventtypes), and this file only maps each one to a color.
const OUTCOME_CLASS: Record<string, string> = {
  success: "highlight-true",
  failure: "highlight-false",
  pending: "highlight-warning"
};

// User-identifying columns hidden in self-service: every row is already the logged-in user, and their realm/user
// links target admin-only pages.
const USER_SCOPED_COLUMN_KEYS = ["username", "realm"];

// `sortable` mirrors SORTABLE_COLUMNS in privacyidea/lib/conditional_access/authentication_log.py; every column is
// sortable except `other_info`, a JSON column the backend cannot order on meaningfully, and `reason`, of which an
// entry has a list, in a table of its own.
// width: the col-width-* tier (see --column-width-* in styles.scss) each column's cell is fixed to, so a
// table.page-table-state-size(table.table-width(...)) call in the .scss listing the same tiers can be sized from the
// same numbers. other_info renders free-form JSON and only claims real width once the current page has something to
// show (see isInfoColumn/hasColumnContent), so it carries no static tier here - its width class is computed in
// columnWidthClass instead. conditional_access_outcomes renders a bounded list of badges, so unlike other_info it
// gets a fixed tier like every other column.
const columnKeysMap: { key: string; label: string; filterable: boolean; sortable: boolean; width?: string }[] = [
  // The timestamp filter lives in the table-action row (preset menu + custom-range slider), not the column header, so
  // the header only offers sorting.
  { key: "timestamp", label: $localize`:@@token.timestamp:Timestamp`, filterable: false, sortable: true, width: "m" },
  // Directly after the timestamp: the attempt id groups the rows of one logical attempt, so it reads as part of
  // locating a row rather than a detail of it.
  {
    key: "attempt_id",
    label: $localize`:@@authLog.attemptId:Attempt ID`,
    filterable: true,
    sortable: true,
    width: "s"
  },
  {
    key: "event_type",
    label: $localize`:@@authLog.eventType:Event Type`,
    filterable: true,
    sortable: true,
    width: "l"
  },
  // Why that event: several causes share one event type, and the cause is what an admin acts on. An entry lists every
  // reason it produced and matches the filter if any of them does, which is also why it cannot be sorted by.
  { key: "reason", label: $localize`:@@authLog.reasons:Reasons`, filterable: true, sortable: false, width: "l" },
  { key: "username", label: $localize`:@@common.user:User`, filterable: true, sortable: true, width: "m" },
  { key: "realm", label: $localize`:@@common.realm:Realm`, filterable: true, sortable: true, width: "s" },
  { key: "source_ip", label: $localize`:@@common.sourceIp:Source IP`, filterable: true, sortable: true, width: "m" },
  { key: "client_label", label: $localize`:@@common.client:Client`, filterable: true, sortable: true, width: "l" },
  // Which endpoint the request authenticated against ("/auth", "/validate/check", ...). Next to the client: both
  // describe the caller rather than the outcome.
  { key: "endpoint", label: $localize`:@@resolver.endpoint:Endpoint`, filterable: true, sortable: true, width: "m" },
  { key: "serial", label: $localize`:@@common.serial:Serial`, filterable: true, sortable: true, width: "m" },
  {
    key: "transaction_id",
    label: $localize`:@@token.transactionId:Transaction ID`,
    filterable: true,
    sortable: true,
    width: "m"
  },
  // Neither is sortable: other_info is JSON, and conditional-access outcomes live in their own table, read alongside
  // each entry (its filter menu is documented at OUTCOME_FILTER_KEYS below).
  {
    key: "conditional_access_outcomes",
    label: $localize`:@@authLog.conditionalAccessOutcome:Conditional Access Outcome`,
    filterable: true,
    sortable: false,
    width: "xl"
  },
  { key: "other_info", label: $localize`:@@audit.info:Info`, filterable: false, sortable: false }
];

// The columns that render a list rather than a scalar, each via its own cell component (see ./cells): they share their
// width/scroll behavior (decided here, since it depends on the whole page) and their look (cells/_info-list.scss), not
// their rendering logic.
const INFO_COLUMN_KEYS = ["conditional_access_outcomes", "other_info"];

// The marker the backend appends when an overflow was itself too long to keep whole ("...(500 more characters)", see
// _describe_overflow in lib/conditional_access/authentication_log.py). It names no token, so it is dropped before the
// overflow is read as a serial list.
const OVERFLOW_MARKER = /\.\.\.\(\d+ more characters\)$/;

// The serials cut off an entry's serial column, which the backend records under other_info.truncated rather than
// discarding (see _store_overflow in lib/conditional_access/authentication_log.py). A free-form JSON column, so
// every level is checked rather than trusted - isRecord (./reason-detail) does the same check for the other free-form
// column on this row, other_info.reason_detail.
function truncatedSerial(info: AuthenticationLogEntry["other_info"]): string | null {
  const truncated = info?.["truncated"];
  if (!isRecord(truncated)) return null;
  const serial = truncated["serial"];
  return typeof serial === "string" ? serial.replace(OVERFLOW_MARKER, "") : null;
}

// What a pick in the action-row date picker changed, as each of its two inputs reports it; an input that did not change
// leaves its part out.
interface PickedRangePart {
  start?: Date | null;
  end?: Date | null;
}

// The Conditional access column filters on three keys at once, hence a header menu instead of the single-key toggle
// other columns use; the keys mirror the backend's _FILTER_PARAMS (api/authentication_log.py) and are also typeable in
// the main filter input as advanced filters.
const OUTCOME_FILTER_KEYS = ["ca_action_type", "ca_policy_name", "ca_dry_run"];

// The two values of the dry-run filter; "Both" is the absence of the key, reached the same way every other filter is
// cleared, rather than by a third pseudo-value.
const DRY_RUN_OPTIONS: readonly MultiSelectFilterOption[] = [
  { label: $localize`:@@authLog.enforcedOnly:Enforced only`, value: "false" },
  { label: $localize`:@@authLog.dryRunOnly:Dry run only`, value: "true" }
];

// Local start/end-of-day ISO bounds for a date chosen in the range picker: the picker yields a native Date at local
// midnight, and since the log renders timestamps in local time, the bounds are the local day's edges (inclusive end at
// 23:59:59) converted to the ISO string the API filter expects.
function startOfDayIso(date: Date): string {
  const day = new Date(date);
  day.setHours(0, 0, 0, 0);
  return day.toISOString();
}

function endOfDayIso(date: Date): string {
  const day = new Date(date);
  day.setHours(23, 59, 59, 0);
  return day.toISOString();
}

// The custom-range slider has a fixed number of positions (its resolution) mapped onto a dynamic time span (the
// window), which defaults to the span from the oldest entry to now, or the widest fallback until that loads.
const RANGE_SLIDER_STEPS = 200;
const MS_PER_DAY = 86_400_000;
const DEFAULT_SLIDER_WINDOW_MS = 365 * MS_PER_DAY;

// "Last X" spans and their labels for the date-range button: when the active range ends at ~now and its duration
// matches one of these (within tolerance), the button shows that friendly period name instead of "Date Range".
const PRESET_LABELS: readonly { ms: number; label: string }[] = [
  { ms: MS_PER_DAY, label: $localize`:@@authLog.lastHours:Last 24 hours` },
  { ms: 7 * MS_PER_DAY, label: $localize`:@@authLog.lastDays2:Last 7 days` },
  { ms: 30 * MS_PER_DAY, label: $localize`:@@authLog.lastDays:Last 30 days` },
  { ms: 90 * MS_PER_DAY, label: $localize`:@@authLog.lastMonths2:Last 3 months` },
  { ms: 182 * MS_PER_DAY, label: $localize`:@@authLog.lastMonths:Last 6 months` },
  { ms: 365 * MS_PER_DAY, label: $localize`:@@authLog.lastYear:Last year` }
];

// Inverse of toFilterDisplay for the editable start_time/end_time chips: parses the mirrored display, plain ISO, or a
// partial typed datetime into an ISO string, returning null for an empty or unparsable value.
function parseFilterTimestamp(value: string | null | undefined): string | null {
  const trimmed = (value ?? "").trim();
  if (!trimmed) {
    return null;
  }
  // Normalize the mirrored "yyyy-MM-dd HH:mm:ss +00:00" form to ISO (space->T, drop the space before the offset),
  // then fall back to the raw text so plain ISO input still parses.
  for (const candidate of [trimmed.replace(" ", "T").replace(/\s+(?=[+\-Z])/, ""), trimmed]) {
    const date = new Date(candidate);
    if (!isNaN(date.getTime())) {
      return date.toISOString();
    }
  }
  return null;
}

// What the Client column's provenance badge says. Mirrors
// privacyidea.lib.conditional_access.authentication_log.ClientLabelSource; an unknown or absent value gets no
// badge, since an entry written before the recording says nothing about where its label came from.
const CLIENT_LABEL_SOURCE_META: Record<string, { label: string; tooltip: string }> = {
  client_id: {
    label: $localize`:@@authLog.clientId:client id`,
    tooltip: $localize`:@@authLog.nameClientGaveItself:The name the client gave itself in the request's client_id parameter.`
  },
  user_agent: {
    label: $localize`:@@authLog.userAgent:user agent`,
    tooltip: $localize`:@@authLog.userAgentHeaderClient:The User-Agent header the client sent; it names no particular integration.`
  }
};

// Full, independently-translatable tooltip per column with an inline filter button, kept as complete sentences (not
// noun-interpolated) so each language can phrase its grammar correctly; a column with no entry falls back to the
// button's generic default.
// Columns whose value is clipped instead of widening the table: the full value stays reachable via the truncation
// tooltip, the copy button and the inline filter. Width classes (see .cell-truncate-* rules) differ per column - ids
// read by their leading characters, a client label read as a name - but never narrow a column past its header's own
// width (label + filter + sort icons).
const TRUNCATED_COLUMN_CLASSES: Record<string, string> = {
  attempt_id: "cell-truncate-id",
  transaction_id: "cell-truncate-id",
  client_label: "cell-truncate-client"
};

// Key fragments that read as acronyms rather than words when an other_info key is humanized for display.
@Component({
  selector: "app-authentication-log",
  imports: [
    ErrorStateDirective,
    TooltipAriaLabelDirective,
    FilterByLabelPipe,
    SortByLabelPipe,
    InfoHintComponent,
    MatSuffix,
    TableStateComponent,
    RefocusAfterReloadDirective,
    MatCell,
    MatError,
    MatFormField,
    MatHint,
    MatInput,
    MatPaginator,
    MatHeaderCellDef,
    MatHeaderCell,
    MatTable,
    MatCellDef,
    NgClass,
    MatHeaderRowDef,
    MatHeaderRow,
    MatRowDef,
    MatNoDataRow,
    MatRow,
    MatColumnDef,
    MatLabel,
    CopyableComponent,
    FilterValueButtonComponent,
    SourceIpCell,
    RouterLink,
    ScrollToTopDirective,
    ScrollEdgesDirective,
    TruncationTooltipDirective,
    BreakableCodeComponent,
    DatePipe,
    ClearableInputComponent,
    ConditionalAccessCell,
    InfoCell,
    ReasonCell,
    TimeRangeSlider,
    MultiSelectFilterComponent,
    MultiSelectMenuComponent,
    MatDivider,
    NgTemplateOutlet,
    MatIcon,
    MatButtonModule,
    MatDatepickerModule,
    MatIconModule,
    MatMenuModule,
    MatTooltipModule,
    PaginatorPageSizeTooltipDirective,
    PaginatorCompactRangeDirective
  ],
  providers: [
    provideNativeDateAdapter(),
    { provide: MAT_DATE_RANGE_SELECTION_STRATEGY, useClass: SortedRangeSelectionStrategy }
  ],
  templateUrl: "./authentication-log.html",
  styleUrl: "./authentication-log.scss"
})
export class AuthenticationLog {
  // Every keyword is sent verbatim and the backend matches it exactly (see AuthenticationLogService.filterParams).
  readonly filterMatchInfo = computed(() =>
    filterMatchTooltip(
      $localize`:@@nav.authenticationLog:Authentication Log`,
      [...this.authenticationLogService.apiFilter, ...this.authenticationLogService.advancedApiFilter],
      () => true
    )
  );

  readonly columnKeysMap = columnKeysMap;
  // Cells whose content can grow tall (stacked serials, long JSON) get a capped, scrollable cell.
  readonly scrollableColumnKeys = ["serial", ...INFO_COLUMN_KEYS];
  // Client filter: shows the integration's label but filters by its user-agent prefix, since client_label stores
  // the full user-agent string including the version; the multi-select component appends the trailing "*". REVIEW: once
  // selected, the shared filter input displays the raw stored value (e.g. `client_label: privacyIDEA-Keycloak*`) not
  // the label the user picked; consider mapping it back for display.
  readonly clientLabelOptions = computed<MultiSelectFilterOption[]>(() =>
    this.integrationsService.integrations().map((integration) => ({
      label: integration.label,
      value: integration.policy_value
    }))
  );
  // user_role has no table column (it is "user" on almost every row); it is filtered via the "More Filter" menu.
  readonly userRoleOptions: readonly MultiSelectFilterOption[] = USER_ROLE_CONFIG.map((role) => ({
    label: role.filterLabel,
    value: role.value
  }));
  protected readonly authenticationLogService: AuthenticationLogServiceInterface = inject(AuthenticationLogService);
  protected readonly tableUtilsService: TableUtilsServiceInterface = inject(TableUtilsService);
  protected readonly ROUTE_PATHS = ROUTE_PATHS;
  protected readonly realmService: RealmServiceInterface = inject(RealmService);
  protected readonly clientsService: ClientsServiceInterface = inject(ClientsService);
  protected readonly integrationsService: IntegrationsServiceInterface = inject(IntegrationsService);
  protected readonly conditionalAccessPolicyService: ConditionalAccessPolicyServiceInterface =
    inject(ConditionalAccessPolicyService);
  protected readonly authService: AuthServiceInterface = inject(AuthService);
  private readonly injector = inject(Injector);
  private readonly interactivityChecker = inject(InteractivityChecker);
  sort = this.authenticationLogService.sort;

  readonly reasonOptions = computed<string[]>(() => this.authenticationLogService.reasons());
  readonly endpointOptions = computed<string[]>(() => this.authenticationLogService.endpoints());
  readonly eventTypeOptions = computed<string[]>(() =>
    this.authenticationLogService.eventTypes().map((entry) => entry.name)
  );
  private readonly outcomeByEventType = computed<Map<string, string>>(
    () => new Map(this.authenticationLogService.eventTypes().map((entry) => [entry.name, entry.outcome]))
  );

  // Columns to render: a self-service user only ever sees their own entries, so the user-identifying columns are
  // hidden, since their realm/user links target admin-only pages anyway.
  readonly visibleColumns = computed(() =>
    this.authService.isSelfServiceUser()
      ? this.columnKeysMap.filter((column) => !USER_SCOPED_COLUMN_KEYS.includes(column.key))
      : this.columnKeysMap
  );
  readonly visibleColumnKeys = computed(() => this.visibleColumns().map((column) => column.key));

  // Source-IP filter options come from the known clients, which requires the `clienttype` right and so may be empty;
  // IPs match exactly and display equals value, so plain strings suffice, and an empty list falls back to free text.
  readonly sourceIpOptions = computed<string[]>(() => {
    const dict = this.clientsService.clientsResource.value()?.result?.value ?? {};
    const ips = new Set<string>();
    for (const entries of Object.values(dict)) {
      for (const entry of entries) {
        if (entry.ip) {
          ips.add(entry.ip);
        }
      }
    }
    return Array.from(ips).sort((a, b) => a.localeCompare(b));
  });
  readonly showSourceIpMenu = computed(() => this.sourceIpOptions().length > 0);

  // Is any time filter active (a bound set, or a range narrowed on the slider)? Gates whether the picker shows a range.
  private readonly hasTimeFilter = computed(
    () => !!(this.authenticationLogService.timestampFrom() || this.authenticationLogService.timestampTo())
  );
  // The date-range picker's start/end mirror the slider window's min/max, not the narrowed filter, so dragging the
  // slider never moves the picked range; it is empty with no time filter active, with an open end while the window runs
  // up to "now".
  readonly rangePickerStart = computed<Date | null>(() =>
    this.hasTimeFilter() ? new Date(this.windowStartMs()) : null
  );
  readonly rangePickerEnd = computed<Date | null>(() =>
    this.hasTimeFilter() && !this.openEndedWindow() ? new Date(this.windowEndMs()) : null
  );
  readonly calendarRange = computed(() => new DateRange<Date>(this.rangePickerStart(), this.rangePickerEnd()));
  // Label on the date-range button: a friendly "Last X" period when the active range ends at ~now and matches a preset
  // span, otherwise the neutral default. The exact range shows on the range slider.
  readonly dateRangeLabel = computed(() => {
    const fromIso = this.authenticationLogService.timestampFrom();
    const toIso = this.authenticationLogService.timestampTo();
    if (fromIso) {
      const now = Date.now();
      const endMs = toIso ? new Date(toIso).getTime() : now;
      // Only a range ending at ~now reads as a "Last X" period; a historical range keeps the default label.
      if (now - endMs < MS_PER_DAY) {
        const duration = endMs - new Date(fromIso).getTime();
        const preset = PRESET_LABELS.find(
          (entry) => Math.abs(duration - entry.ms) <= Math.max(entry.ms * 0.05, MS_PER_DAY)
        );
        if (preset) {
          return preset.label;
        }
      }
    }
    return $localize`:@@authLog.dateRange:Date Range`;
  });

  readonly rangeSliderSteps = RANGE_SLIDER_STEPS;
  // A "now" reference for open-ended windows (those running up to the present), re-sampled when a new window starts
  // so the math below reads a stable value.
  private readonly nowAnchorMs = signal(Date.now());
  // What the loaded page spans, oldest to newest. The page is also what the histogram bins, so sizing the window to it
  // keeps the two in step: the strip fills the track instead of bunching into the corner the page happens to occupy,
  // whichever end the sort puts the page at. Null with nothing loaded, and for the skeleton rows, whose every
  // column is "".
  private readonly loadedSpanMs = computed<{ start: number; end: number } | null>(() => {
    let span: { start: number; end: number } | null = null;
    for (const entry of this.dataSource().data) {
      const ms = entry.timestamp ? new Date(entry.timestamp).getTime() : NaN;
      if (isNaN(ms)) {
        continue;
      }
      span = span ? { start: Math.min(span.start, ms), end: Math.max(span.end, ms) } : { start: ms, end: ms };
    }
    return span;
  });
  // Default window bounds with no range picked: the page's own span, so the track measures exactly what is on screen -
  // a page spanning minutes gets a track of minutes, which is the resolution to refine at. Until a page loads, "now"
  // back over the widest fallback.
  readonly defaultWindowStartMs = computed(() => {
    const span = this.loadedSpanMs();
    return span ? span.start : this.nowAnchorMs() - DEFAULT_SLIDER_WINDOW_MS;
  });
  // A page whose entries all share one timestamp spans a point, which would divide the track by zero. It is given a
  // day of width *forward* from the entry, leaving the entry itself at the window start: the leftmost thumb position
  // always means "from the oldest entry on the page", and with an open end the empty width to its right reads as time
  // running on past it.
  readonly defaultWindowEndMs = computed(() => {
    const span = this.loadedSpanMs();
    if (!span) {
      return this.nowAnchorMs();
    }
    return span.end > span.start ? span.end : span.start + MS_PER_DAY;
  });
  // The slider window [start, end] is its zoom; a date-range selection zooms it to the picked span (e.g. a single day
  // fills the whole track), and it stays writable so dragging the thumbs never re-zooms it.
  //
  // Which is why a picked range holds the window rather than the default recomputing over it: the default follows the
  // loaded page, and a picked range reloads that page, so relinking on every response would drop the picked zoom the
  // moment its own result arrived - and a thumb drag, which narrows the same bound, would re-zoom on every commit.
  readonly windowStartMs = linkedSignal<{ picked: boolean; fallback: number }, number>({
    source: () => ({
      picked: !!this.authenticationLogService.timestampFrom(),
      fallback: this.defaultWindowStartMs()
    }),
    computation: (source, previous) => (source.picked && previous ? previous.value : source.fallback)
  });
  readonly windowEndMs = linkedSignal<{ picked: boolean; fallback: number }, number>({
    source: () => ({
      picked: !!this.authenticationLogService.timestampTo(),
      fallback: this.defaultWindowEndMs()
    }),
    computation: (source, previous) => (source.picked && previous ? previous.value : source.fallback)
  });
  // Whether the window runs up to "now" (an open upper bound): true for the default or start-only window, false once
  // an end date bounds it; this governs whether the end thumb at its max means open/"now" or a concrete end.
  private readonly openEndedWindow = signal(true);
  // The parts of the action-row date picker's current pick that its inputs have reported so far (see queuePick).
  private pendingPick: PickedRangePart | null = null;
  // Thumb positions (0 = window start .. RANGE_SLIDER_STEPS = window end) derive from the active time filter relative
  // to the window, staying writable during a drag and recomputing on the next timestamp or window change.
  readonly rangeStart = linkedSignal(() => this.isoToSliderPos(this.authenticationLogService.timestampFrom(), 0));
  readonly rangeEnd = linkedSignal(() =>
    this.isoToSliderPos(this.authenticationLogService.timestampTo(), RANGE_SLIDER_STEPS)
  );
  // The moment a slider position stands for, as the summary under the slider and the thumbs' accessible values say it.
  // Always with the time of day: a step of the track spans hours even in a window of weeks, so a date alone would not
  // move while the thumb does. The window's right edge reads as whatever it actually ends at - the newest entry on the
  // page, or a picked end - and says "now" only while no page has loaded and the window still runs to the present. Not
  // keyed on openEndedWindow: that governs what the end thumb at its maximum commits (no end_time, so later entries are
  // not excluded), which is a different question from where the track stops.
  private positionLabel(pos: number): string {
    if (pos >= RANGE_SLIDER_STEPS && this.windowEndMs() === this.nowAnchorMs()) {
      return $localize`:@@common.now:now`;
    }
    const start = this.windowStartMs();
    return formatDate(start + (pos / RANGE_SLIDER_STEPS) * (this.windowEndMs() - start), "yyyy-MM-dd HH:mm", "en-US");
  }

  // Where the thumbs are, updated while they are dragged, so the summary shows the range a release would apply.
  readonly rangeSummaryFrom = computed(() => this.positionLabel(this.rangeStart()));
  readonly rangeSummaryTo = computed(() => this.positionLabel(this.rangeEnd()));

  // Activity histogram drawn behind the slider: the loaded entries' timestamps are bucketed across the slider window,
  // with each bar normalized (0..1) to the busiest bucket; it reflects the current page only, an indication of
  // activity, not the full total.
  readonly activityBinCount = 48;
  readonly activityHistogram = computed<number[]>(() => {
    const bins = new Array<number>(this.activityBinCount).fill(0);
    const start = this.windowStartMs();
    const span = this.windowEndMs() - start;
    for (const entry of this.dataSource().data) {
      const t = entry.timestamp ? new Date(entry.timestamp).getTime() : NaN;
      const fraction = (t - start) / span;
      if (fraction < 0 || fraction > 1) {
        continue;
      }
      bins[Math.min(this.activityBinCount - 1, Math.floor(fraction * this.activityBinCount))]++;
    }
    const max = Math.max(1, ...bins);
    return bins.map((count) => count / max);
  });

  constructor() {
    // Keep the time filter in sync with edits made directly to the start_time/end_time entries in the main filter
    // text (the slider/date picker write the same signals via applyTimeRange).
    effect(() => this.syncTimeFilterFromText());
  }

  // Drives the time filter from the start_time/end_time entries in the filter text; guards keep the signal-to-chip
  // mirroring from looping, leave an unparsable in-progress edit untouched without clearing an active filter, and clear
  // a bound only when its entry is removed or emptied.
  private syncTimeFilterFromText(): void {
    const map = this.authenticationLogService.authenticationLogFilter().filterMap;
    this.syncBoundFromText(map, "start_time", this.authenticationLogService.timestampFrom);
    this.syncBoundFromText(map, "end_time", this.authenticationLogService.timestampTo);
  }

  private syncBoundFromText(map: Map<string, string>, key: string, bound: WritableSignal<string | null>): void {
    const current = bound();
    const chip = map.get(key);
    // Chip still equals what we mirrored out of the signal -> the user did not edit it; nothing to do.
    if ((chip ?? "") === (current ? toFilterDisplay(current) : "")) {
      return;
    }
    if (!chip || !chip.trim()) {
      if (current !== null) {
        bound.set(null);
      }
      return;
    }
    const parsed = parseFilterTimestamp(chip);
    if (parsed && parsed !== current) {
      bound.set(parsed);
    }
  }

  private readonly menuCalendar = viewChild<MatCalendar<Date>>(MatCalendar);
  private readonly dateRangeTrigger = viewChild("dateRangeTrigger", { read: MatMenuTrigger });
  private readonly dateRangeTriggerElement = viewChild<string, ElementRef<HTMLElement>>("dateRangeTrigger", {
    read: ElementRef
  });
  private calendarOpenedByKeyboard = false;

  @ViewChild("filterHTMLInputElement", { static: false })
  filterInput!: ElementRef<HTMLInputElement>;

  totalLength: WritableSignal<number> = linkedSignal({
    source: () => ({
      resource: this.authenticationLogService.authenticationLogResource.hasValue()
        ? this.authenticationLogService.authenticationLogResource.value()
        : undefined,
      error: this.authenticationLogService.authenticationLogResource.error()
    }),
    computation: ({ resource, error }, previous) =>
      error ? 0 : (resource?.result?.value?.count ?? previous?.value ?? 0)
  });
  emptyResource: WritableSignal<AuthenticationLogEntry[]> = linkedSignal({
    source: this.authenticationLogService.pageSize,
    computation: (pageSize: number) =>
      Array.from(
        { length: pageSize },
        () => Object.fromEntries(this.columnKeysMap.map((col) => [col.key, ""])) as unknown as AuthenticationLogEntry
      )
  });
  dataSource: WritableSignal<MatTableDataSource<AuthenticationLogEntry>> = linkedSignal({
    source: () => ({
      resource: this.authenticationLogService.authenticationLogResource.hasValue()
        ? this.authenticationLogService.authenticationLogResource.value()
        : undefined,
      error: this.authenticationLogService.authenticationLogResource.error()
    }),
    computation: ({ resource, error }, previous) => {
      if (error) {
        return new MatTableDataSource<AuthenticationLogEntry>([]);
      }
      if (resource) {
        return new MatTableDataSource(resource.result?.value?.auth_logs);
      }
      return previous?.value ?? new MatTableDataSource(this.emptyResource());
    }
  });
  // An info-like column only earns its width when something is actually in it: it is widened for the current page when
  // at least one entry has content for it, and otherwise stays as narrow as the table wants.
  // The Info cell decides what it renders (it skips what another column shows), so it also answers whether a page has
  // any Info content to claim the column's width for.
  readonly hasInfoValues = computed(() => this.dataSource().data.some((entry) => hasInfoContent(entry.other_info)));
  readonly hasOutcomeValues = computed(() =>
    this.dataSource().data.some((entry) => (entry.conditional_access_outcomes?.length ?? 0) > 0)
  );
  // The presets, this log's default page size, the active page size, and the total number of matching entries - the
  // default so it is still offered once another size is picked, the total so the selector also offers "everything on
  // one page", sorted into place among the presets.
  pageSizeOptions = computed(() =>
    [
      ...new Set([
        ...this.tableUtilsService.pageSizeOptions(),
        AUTHENTICATION_LOG_DEFAULT_PAGE_SIZE,
        this.authenticationLogService.pageSize(),
        this.totalLength()
      ])
    ]
      .filter((size) => size > 0)
      .sort((a, b) => a - b)
  );
  onPageEvent(event: PageEvent): void {
    this.authenticationLogService.pageSize.set(event.pageSize);
    // mat-paginator emits a 0-based index; the service/API page is 1-based.
    this.authenticationLogService.pageIndex.set(event.pageIndex + 1);
  }

  onKeywordClick(filterKeyword: string): void {
    this.authenticationLogService.authenticationLogFilter.set(
      this.tableUtilsService.toggleKeywordInFilter({
        keyword: filterKeyword,
        currentValue: this.authenticationLogService.authenticationLogFilter()
      })
    );
    this.filterInput?.nativeElement.focus();
  }

  getFilterIconName(keyword: string): string {
    return this.authenticationLogService.authenticationLogFilter().hasKey(keyword) ? "filter_alt_off" : "filter_alt";
  }

  // The real action vocabulary and the existing policy names both come from the backend, so neither list is duplicated
  // here; they read empty until the resources load, or when the admin lacks `conditional_access_policy_read` (see
  // canReadConditionalAccessPolicies below).
  readonly outcomeActionOptions = computed<string[]>(() => this.conditionalAccessPolicyService.actionTypes());
  readonly outcomePolicyOptions = computed<string[]>(() =>
    [...new Set(this.conditionalAccessPolicyService.policies().map((policy) => policy.name))].sort((a, b) =>
      a.localeCompare(b)
    )
  );
  readonly canReadConditionalAccessPolicies = computed(() =>
    this.authService.actionAllowed("conditional_access_policy_read")
  );
  // How an outcome's policy name becomes a link: it looks up the id of a currently-existing policy with that name from
  // the list this page already loads; without `conditional_access_policy_read` that list is empty, so the cell renders
  // the name as plain text (see policyIdsByName).
  readonly policyIdsByName = computed<ReadonlyMap<string, number>>(
    () => new Map(this.conditionalAccessPolicyService.policies().map((policy) => [policy.name, policy.id]))
  );

  readonly dryRunOptions = DRY_RUN_OPTIONS;
  // The trigger's accessible name states both the rule and the purpose, so it is heard before the menu opens (the
  // menu's own `note` states it too); it is a bound label rather than an i18n-marked attribute, since only a bound
  // label is something the component's tests can read back.
  readonly outcomeFilterLabel = $localize`:@@authLog.filterConditionalAccessOutcome:Filter by conditional access outcome. All conditions must match one and the same outcome.`;
  // "" means the dry-run filter is unset, i.e. both kinds of outcome match.
  readonly dryRunFilter = computed<string>(
    () => this.authenticationLogService.authenticationLogFilter().getValueOfKey("ca_dry_run") ?? ""
  );

  setDryRunFilter(value: string): void {
    this.setFilterValues("ca_dry_run", value ? [value] : []);
  }

  // Drops all three keys at once, so one entry undoes whatever was set in the submenus.
  clearOutcomeFilters(): void {
    let filter = this.authenticationLogService.authenticationLogFilter();
    for (const key of OUTCOME_FILTER_KEYS) {
      filter = filter.removeKey(key);
    }
    this.authenticationLogService.authenticationLogFilter.set(filter);
  }

  // Three-state sort cycle; clearing falls back to timestamp desc with a neutral direction so no column shows active.
  onSortClick(columnKey: string): void {
    this.tableUtilsService.onSortButtonClick(columnKey, this.sort, { active: "timestamp", direction: "" });
  }

  // Clears both the text and the time filter, bound to the input's clear (X) button; the time filter lives in its own
  // signals, so it needs its own explicit clear alongside the text.
  // Empty panel in place of the whole table area when the log has no entries at all.
  readonly tableState = new TableState({
    resource: this.authenticationLogService.authenticationLogResource,
    count: () => this.totalLength(),
    filterActive: () =>
      this.authenticationLogService.authenticationLogFilter().isNotEmpty ||
      !!this.authenticationLogService.timestampFrom() ||
      !!this.authenticationLogService.timestampTo(),
    filterInRequest: true,
    resetFilter: () => this.clearAllFilters()
  });

  clearAllFilters(): void {
    this.clearTimeFilter();
    this.authenticationLogService.clearFilter();
  }

  clearTimeFilter(): void {
    // Re-anchor "now" so the default window is recomputed from the current moment (see defaultWindowStartMs).
    this.nowAnchorMs.set(Date.now());
    this.openEndedWindow.set(true);
    this.windowStartMs.set(this.defaultWindowStartMs());
    this.windowEndMs.set(this.defaultWindowEndMs());
    this.applyTimeRange(null, null);
  }

  // Date-range picker edits: choosing a date sets the whole local day as that bound (inclusive) while preserving the
  // other bound, and clearing a field (null) drops its bound; the picked range also zooms the slider window so the
  // selected span fills the track (e.g. a single day becomes 24 hours).
  onRangeStartDateChange(date: Date | null): void {
    this.applyPickedRange(date ? startOfDayIso(date) : null, this.authenticationLogService.timestampTo());
  }

  // An end picked on or after the active start keeps that start as it is - narrowed on the slider or set by a preset.
  // One before it swaps the two, as SortedRangeSelectionStrategy does: the picked day starts the range and the active
  // start's day ends it. Both calendars show the slider window's first day as the start, so neither knows the active
  // start, which may lie after it.
  onRangeEndDateChange(date: Date | null): void {
    const fromIso = this.authenticationLogService.timestampFrom();
    if (date && fromIso && new Date(endOfDayIso(date)) < new Date(fromIso)) {
      this.applyPickedRange(startOfDayIso(date), endOfDayIso(new Date(fromIso)));
      return;
    }
    this.applyPickedRange(fromIso, date ? endOfDayIso(date) : null);
  }

  // One pick in the action-row picker can change both inputs, each firing its own dateChange - start first. The parts
  // are gathered and handled together once the pick's events are through, so the end's handling reads the bounds as
  // they were before the pick.
  onRangePickerStartChange(date: Date | null): void {
    this.queuePick({ start: date });
  }

  onRangePickerEndChange(date: Date | null): void {
    this.queuePick({ end: date });
  }

  private queuePick(part: PickedRangePart): void {
    if (this.pendingPick) {
      Object.assign(this.pendingPick, part);
      return;
    }
    const pick = { ...part };
    this.pendingPick = pick;
    queueMicrotask(() => this.flushPick(pick));
  }

  // A pick that ends the range from before the slider window's first day, which the inputs hold as the start, moves
  // both: the strategy hands back the picked day as the start and the window's first day as the end. That picked day is
  // an end pick, sorted against the active start. A pick that clears the end starts a new range; when it changed only
  // the end, the picked day is the window's first day, which the start input already holds. A pick after the window's
  // first day changes the end alone, and a first pick with no range set the start alone.
  private flushPick(pick: PickedRangePart): void {
    this.pendingPick = null;
    const { start, end } = pick;
    if (end === null) {
      const day = start === undefined ? this.rangePickerStart() : start;
      this.applyPickedRange(day ? startOfDayIso(day) : null, null);
    } else if (end) {
      this.onRangeEndDateChange(start === undefined ? end : start);
    } else if (start !== undefined) {
      this.onRangeStartDateChange(start);
    }
  }

  // A day picked on the "More Filter" menu's calendar: with no start yet, or both ends set, it starts a new range;
  // otherwise it ends the open one, sorted against the active start as onRangeEndDateChange does.
  onCalendarDateSelected(date: Date | null): void {
    if (!date) {
      return;
    }
    if (!this.authenticationLogService.timestampFrom() || this.authenticationLogService.timestampTo()) {
      this.applyPickedRange(startOfDayIso(date), null);
      return;
    }
    this.onRangeEndDateChange(date);
  }

  private applyPickedRange(fromIso: string | null, toIso: string | null): void {
    this.zoomSliderToRange(fromIso, toIso);
    this.applyTimeRange(fromIso, toIso);
  }

  // Zoom the slider window to the picked range so the selected span fills the whole track; a missing bound widens the
  // window to that edge - no start reverts to the default oldest edge, no end opens the window running up to now.
  private zoomSliderToRange(fromIso: string | null, toIso: string | null): void {
    this.nowAnchorMs.set(Date.now());
    this.openEndedWindow.set(!toIso);
    this.windowStartMs.set(fromIso ? new Date(fromIso).getTime() : this.defaultWindowStartMs());
    this.windowEndMs.set(toIso ? new Date(toIso).getTime() : this.defaultWindowEndMs());
  }

  // Update the thumb position live while dragging (labels only, no reload); commitTimeRange applies it on release.
  onRangeStartInput(pos: number): void {
    this.rangeStart.set(pos);
  }

  onRangeEndInput(pos: number): void {
    this.rangeEnd.set(pos);
  }

  // Apply the slider's current [start, end] thumbs as the time filter, on thumb release / keyboard commit.
  commitTimeRange(): void {
    this.applyTimeRange(this.sliderPosToIso(this.rangeStart(), false), this.sliderPosToIso(this.rangeEnd(), true));
  }

  // The slider inside the "More Filter" menu: its arrow/Home/End/Page keys move a thumb rather than the menu's focus.
  // Escape and Tab still reach the menu (see keepTabInMenu).
  keepSliderKeysInMenu(event: KeyboardEvent): void {
    if (event.key !== "Escape" && event.key !== "Tab") {
      event.stopPropagation();
    }
  }

  // The "More Filter" menu closes on any Tab it sees. Tab instead moves on through its items and the slider's thumbs -
  // all tabbable - and only a Tab past the last or before the first of them closes it.
  keepTabInMenu(event: KeyboardEvent): void {
    if (event.key === "Tab" && !this.tabLeaves(event)) {
      event.stopPropagation();
    }
  }

  private tabLeaves(event: KeyboardEvent): boolean {
    const tabbable = this.tabbableIn(event.currentTarget as HTMLElement);
    const edge = event.shiftKey ? tabbable[0] : tabbable[tabbable.length - 1];
    return !edge || edge.contains(event.target as Node);
  }

  private tabbableIn(container: HTMLElement): HTMLElement[] {
    return Array.from(container.querySelectorAll<HTMLElement>("*")).filter((el) =>
      this.interactivityChecker.isTabbable(el)
    );
  }

  // The date range submenu's calendar keeps every key but Escape: arrows/Home/End/Page move the active day and Tab
  // moves through the calendar's controls. Escape closes just the submenu and hands focus back to its "Date range"
  // item.
  keepCalendarKeysInMenu(event: KeyboardEvent): void {
    if (event.key === "Escape") {
      return;
    }
    event.stopPropagation();
    if (event.key === "Tab" && this.tabLeaves(event)) {
      event.preventDefault();
      this.leaveCalendar(event.shiftKey);
    }
  }

  // Tab leaves the calendar as if it sat right after its "Date range" item: Shift+Tab before its first control goes
  // back to that item, Tab past its last moves on to what follows the item - the slider's start thumb.
  private leaveCalendar(backwards: boolean): void {
    const triggerElement = this.dateRangeTriggerElement()?.nativeElement;
    this.dateRangeTrigger()?.closeMenu();
    if (!triggerElement?.parentElement) {
      return;
    }
    const menuTabbable = this.tabbableIn(triggerElement.parentElement);
    const next = backwards ? undefined : menuTabbable[menuTabbable.indexOf(triggerElement) + 1];
    (next ?? triggerElement).focus();
  }

  // Material's menu focuses a submenu's first item on a keyboard open; the date range submenu has none, so focus would
  // stay on its "Date range" item. Enter, Space or Right arrow there move it on to the calendar's active day instead -
  // once the submenu has opened, or straight away if hover already opened it. A hover alone leaves focus where it was.
  focusCalendarOnKeyboardOpen(event: KeyboardEvent, trigger: MatMenuTrigger): void {
    if (!["Enter", " ", "ArrowRight"].includes(event.key)) {
      return;
    }
    if (trigger.menuOpen) {
      this.focusCalendarAfterRender();
    } else {
      this.calendarOpenedByKeyboard = true;
    }
  }

  focusCalendarIfOpenedByKeyboard(): void {
    if (this.calendarOpenedByKeyboard) {
      this.calendarOpenedByKeyboard = false;
      this.focusCalendarAfterRender();
    }
  }

  private focusCalendarAfterRender(): void {
    afterNextRender(() => this.menuCalendar()?.focusActiveCell(), { injector: this.injector });
  }

  // A thumb's accessible value, the same words as the summary under the slider.
  readonly formatSliderThumb = (pos: number): string => this.positionLabel(pos);

  // Single writer of the time filter: sets timestampFrom/To (the source of truth for the API params) and mirrors them
  // into the filter text as start_time/end_time chips; a null bound removes both its chip and its API param.
  private applyTimeRange(fromIso: string | null, toIso: string | null): void {
    this.authenticationLogService.timestampFrom.set(fromIso);
    this.authenticationLogService.timestampTo.set(toIso);
    let filter = this.authenticationLogService.authenticationLogFilter();
    filter = fromIso ? filter.addEntry("start_time", toFilterDisplay(fromIso)) : filter.removeKey("start_time");
    filter = toIso ? filter.addEntry("end_time", toFilterDisplay(toIso)) : filter.removeKey("end_time");
    this.authenticationLogService.authenticationLogFilter.set(filter);
  }

  // Maps a slider position (0 = window start, max = window end) to an ISO timestamp, spread linearly over the window;
  // for an open-ended window the end thumb at its maximum means "up to now", so it maps to null (no end_time).
  private sliderPosToIso(pos: number, isEnd: boolean): string | null {
    if (isEnd && pos >= RANGE_SLIDER_STEPS && this.openEndedWindow()) {
      return null;
    }
    const start = this.windowStartMs();
    const span = this.windowEndMs() - start;
    const ms = start + (pos / RANGE_SLIDER_STEPS) * span;
    // Emits whole-second precision to match the seconds shown in the chip/summary, since a sub-second value would look
    // identical there yet silently mismatch an entry's real timestamp; flooring the inclusive start keeps a boundary
    // entry >= it, and ceiling the inclusive end keeps it <= it.
    const seconds = isEnd ? Math.ceil(ms / 1000) : Math.floor(ms / 1000);
    return new Date(seconds * 1000).toISOString();
  }

  // Inverse of sliderPosToIso: places an ISO timestamp on the slider axis relative to the current window, clamped to
  // the visible range. A null bound falls back to the given edge (start -> window start, end -> window end).
  private isoToSliderPos(iso: string | null, fallback: number): number {
    if (!iso) {
      return fallback;
    }
    const start = this.windowStartMs();
    const span = this.windowEndMs() - start;
    const fraction = (new Date(iso).getTime() - start) / span;
    return Math.min(RANGE_SLIDER_STEPS, Math.max(0, Math.round(fraction * RANGE_SLIDER_STEPS)));
  }

  // Predefined-value filters (event_type, realm) hold one or more comma-separated values the API splits as CSV.
  // The shared multi-select-filter component renders these and emits the full next selection.
  selectedFilterValues(keyword: string): string[] {
    return StringUtils.splitCommaList(this.authenticationLogService.authenticationLogFilter().getValueOfKey(keyword));
  }

  setFilterValues(keyword: string, values: string[]): void {
    const currentFilter = this.authenticationLogService.authenticationLogFilter();
    const newFilter = values.length
      ? currentFilter.addEntry(keyword, values.join(","))
      : currentFilter.removeKey(keyword);
    this.authenticationLogService.authenticationLogFilter.set(newFilter);
  }

  // Whether a @default cell shows the inline "filter by this value" button: columns whose header already offers a
  // reliable value picker don't need it. client_label, reason and endpoint never need it - each has its own menu,
  // unconditionally rendered from an authoritative vocabulary. source_ip always needs it: its header menu
  // (showSourceIpMenu) lists known-client addresses, not the log's actual values, so it may be showing while
  // still not offering this row's IP.
  showInlineCellFilter(columnKey: string): boolean {
    return columnKey !== "client_label" && columnKey !== "reason" && columnKey !== "endpoint";
  }

  // What the Client column's badge says about where the label came from, or null when the entry predates the
  // recording. The two are worth very different amounts: a client_id is a name an integration gave itself, a
  // User-Agent is a string any browser sends.
  clientLabelBadge(source: string | null | undefined): { label: string; tooltip: string } | null {
    return source ? (CLIENT_LABEL_SOURCE_META[source] ?? null) : null;
  }

  // The width class a clipped column's value carries, or null for a column shown in full.
  truncatedClass(columnKey: string): string | null {
    return TRUNCATED_COLUMN_CLASSES[columnKey] ?? null;
  }

  // Inline "filter by this value" action on a cell: add the value to the column's filter (a no-op if already there).
  addFilterValue(keyword: string, value: string): void {
    const current = this.selectedFilterValues(keyword);
    if (!current.includes(value)) {
      this.setFilterValues(keyword, [...current, value]);
    }
  }

  // "Enter custom value" from a selection menu: ensures the key is present in the main filter input and focuses it, so
  // the user can type a free value (no wildcard) like the plain free-text filter columns. Focus is deferred because the
  // menu closes on click and restores focus to its trigger afterward, which would override a synchronous focus() call.
  onAddCustomFilter(keyword: string): void {
    this.authenticationLogService.authenticationLogFilter.set(
      this.authenticationLogService.authenticationLogFilter().addKey(keyword)
    );
    setTimeout(() => this.filterInput?.nativeElement.focus());
  }

  // Color a row by its event's outcome (success/failure/pending); unknown/empty/not-yet-loaded values stay unstyled.
  getEventTypeClass(value: string): string {
    const outcome = this.outcomeByEventType().get(value);
    return outcome ? (OUTCOME_CLASS[outcome] ?? "") : "";
  }

  // The tokens a *failed* entry names, i.e. the ones the attempt was made against (see AUTH_EVENT_SERIALS_KEY), which
  // the Reasons cell splits its findings by. Only a failure: on a success or a challenge the same column names the
  // token the outcome is *about* - the one that authenticated, the ones challenged, the one just enrolled - which
  // says nothing about anyone's findings. Decided here because this component already owns the outcome lookup (see
  // getEventTypeClass), and an event type it has no outcome for yields nothing rather than a guess.
  //
  // The serials cut off the column are taken along: a row naming more of them than fit keeps the rest in other_info
  // (see truncatedSerial), and without them the dialog would file those tokens as ones that had no part in the
  // outcome - the very thing the split exists to avoid.
  usedSerials(entry: AuthenticationLogEntry): string[] {
    if (this.outcomeByEventType().get(entry.event_type) !== "failure") return [];
    return [...this.splitSerials(entry.serial), ...this.splitSerials(truncatedSerial(entry.other_info))];
  }

  // Whether *column* renders a list (Info / Conditional access) rather than a scalar - both get the scrollable
  // cell treatment (cell-scroll-info), but only other_info also varies its width by whether the current page has
  // anything to put in it (see columnWidthClass): conditional_access_outcomes is a bounded set of badges, so it
  // keeps a fixed tier like every other column.
  isInfoColumn(column: string): boolean {
    return INFO_COLUMN_KEYS.includes(column);
  }

  hasColumnContent(column: string): boolean {
    return column === "conditional_access_outcomes" ? this.hasOutcomeValues() : this.hasInfoValues();
  }

  // The col-width-* class (or the dedicated 300px info sizing) a column's th/td carries, so both stay in
  // lockstep: a table column is only as wide as its widest constrained cell.
  columnWidthClass(column: { key: string; width?: string }): string {
    if (column.key === "other_info") {
      return this.hasColumnContent(column.key) ? "cell-info-sized" : "col-width-s";
    }
    return `col-width-${column.width}`;
  }

  // Badge for an admin principal, or null for a regular user / unknown value so the template renders nothing.
  userRoleBadge(value: string | null | undefined): UserRoleBadge | null {
    return roleBadgeFor(value);
  }

  // The serial column may hold several comma-separated serials; render each as its own token link.
  splitSerials(value: string | null | undefined): string[] {
    return StringUtils.splitCommaList(value);
  }
}
