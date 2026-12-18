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
import {
  Component,
  computed,
  DestroyRef,
  effect,
  ElementRef,
  inject,
  linkedSignal,
  LOCALE_ID,
  untracked,
  viewChild
} from "@angular/core";
import { MatIconButton } from "@angular/material/button";
import { MatCheckbox } from "@angular/material/checkbox";
import { MatFormField, MatHint, MatLabel } from "@angular/material/form-field";
import { MatIcon } from "@angular/material/icon";
import { MatInput } from "@angular/material/input";
import { MatMenu, MatMenuContent, MatMenuItem, MatMenuTrigger } from "@angular/material/menu";
import { MatDivider } from "@angular/material/divider";
import { MatPaginator, PageEvent } from "@angular/material/paginator";
import { MatTableModule } from "@angular/material/table";
import { ClearableInputComponent } from "@components/shared/clearable-input/clearable-input.component";
import { AbstractDialogComponent } from "@components/shared/dialog/abstract-dialog/abstract-dialog.component";
import { DialogWrapperComponent } from "@components/shared/dialog/dialog-wrapper/dialog-wrapper.component";
import { AutofocusDirective } from "@components/shared/directives/app-autofocus.directive";
import { ScrollEdgesDirective } from "@components/shared/directives/scroll-edges.directive";
import { MultiSelectFilterComponent } from "@components/shared/multi-select-filter/multi-select-filter.component";
import { FilterByLabelPipe, SortByLabelPipe } from "@components/shared/pipes/aria-label.pipe";
import { TableStateComponent } from "@components/shared/table-state/table-state.component";
import { TableState } from "@core/models/table_state/table-state";
import { DialogAction } from "@models/dialog";
import { AuthService, AuthServiceInterface } from "@services/auth/auth.service";
import { ContainerService, ContainerServiceInterface } from "@services/container/container.service";
import { RealmService, RealmServiceInterface } from "@services/realm/realm.service";
import { loadedRows, RowSelector } from "@services/table-utils/row-selector";
import { TableUtilsService, TableUtilsServiceInterface } from "@services/table-utils/table-utils.service";
import { injectTokenColumnFilter } from "@services/token/token-column-filter";
import { TokenDetails, TokenService, TokenServiceInterface } from "@services/token/token.service";
import { pluralize } from "@utils/i18n.utils";

@Component({
  selector: "app-container-add-tokens-dialog",
  imports: [
    AutofocusDirective,
    ClearableInputComponent,
    DialogWrapperComponent,
    FilterByLabelPipe,
    MatCheckbox,
    MatDivider,
    MatFormField,
    MatHint,
    MatIcon,
    MatIconButton,
    MatInput,
    MatLabel,
    MatMenu,
    MatMenuContent,
    MatMenuItem,
    MatMenuTrigger,
    MatPaginator,
    MatTableModule,
    MultiSelectFilterComponent,
    ScrollEdgesDirective,
    SortByLabelPipe,
    TableStateComponent
  ],
  templateUrl: "./container-add-tokens-dialog.component.html",
  styleUrl: "./container-add-tokens-dialog.component.scss"
})
export class ContainerAddTokensDialogComponent extends AbstractDialogComponent<unknown, string[]> {
  private readonly containerService: ContainerServiceInterface = inject(ContainerService);
  protected readonly authService: AuthServiceInterface = inject(AuthService);
  protected readonly tokenService: TokenServiceInterface = inject(TokenService);
  protected readonly realmService: RealmServiceInterface = inject(RealmService);
  protected readonly tableUtilsService: TableUtilsServiceInterface = inject(TableUtilsService);
  private readonly localeId: string = inject(LOCALE_ID);
  protected readonly columnFilter = injectTokenColumnFilter();

  private readonly filterInput = viewChild<ElementRef<HTMLInputElement>>("filterInput");

  readonly title = $localize`:@@common.addTokensToContainer:Add Tokens to Container`;

  protected readonly containerSerial = this.containerService.containerSerial;
  // The checkbox is phrased positively, so checked means the list also holds tokens that are already in a container.
  protected readonly includeTokensInContainer = this.tokenService.showOnlyTokenInContainer;
  protected readonly moveHintId = "add-tokens-move-hint";
  // Without tokens in a container, the scope lists only tokens in no container, whatever container the filter names.
  protected readonly containerFilterIgnored = computed(
    () => !this.includeTokensInContainer() && this.tokenService.filterDraft().hasKey("container_serial")
  );

  protected readonly rows = loadedRows(this.tokenService.tokenResource, (response) => response.result?.value?.tokens);
  // A reload clears the value until the answer arrives; the paginator keeps the previous total meanwhile.
  protected readonly total = linkedSignal({
    source: () => ({
      value: this.tokenService.tokenResourceValue(),
      loading: this.tokenService.tokenResource.isLoading()
    }),
    computation: (source, previous) => source.value?.count ?? (source.loading ? (previous?.value ?? 0) : 0)
  });

  // Tokens already in this container are listed, but adding them again changes nothing, so they cannot be selected.
  protected readonly selection = new RowSelector<TokenDetails>({
    keyGetter: (token) => token.serial,
    visibleRows: computed(() => this.rows().filter((token) => !this.isInThisContainer(token)))
  });

  // The list waits for the container types, which limit it to the token types the container supports, so their
  // failure is the list's failure.
  private readonly containerTypes = this.containerService.containerTypesResource;
  protected readonly tableState = new TableState({
    resource: {
      hasValue: () => this.tokenService.tokenResource.hasValue(),
      error: () => this.containerTypes.error() ?? this.tokenService.tokenResource.error(),
      reload: () =>
        this.containerTypes.error() ? this.containerTypes.reload() : this.tokenService.tokenResource.reload(),
      isLoading: () => this.containerTypes.isLoading() || this.tokenService.tokenResource.isLoading()
    },
    count: () => this.rows().length,
    filterActive: () => this.tokenService.activeFilter().isNotEmpty,
    // GET /token/ asks only admins for tokenlist, which does not exist in the user scope.
    allowed: () => this.authService.role() !== "admin" || this.authService.actionAllowed("tokenlist"),
    resetFilter: () => this.tokenService.clearFilter()
  });

  private readonly allColumns = this.tableUtilsService.pickColumns(
    "serial",
    "tokentype",
    "active",
    "username",
    "user_realm",
    "container_serial"
  );
  // Users see only their own tokens, so the owner columns would repeat them on every row.
  protected readonly columns = computed(() =>
    this.allColumns.filter(
      (column) =>
        (this.authService.role() === "admin" || (column.key !== "username" && column.key !== "user_realm")) &&
        (this.includeTokensInContainer() || column.key !== "container_serial")
    )
  );
  protected readonly displayedColumns = computed(() => ["select", ...this.columns().map((column) => column.key)]);
  protected readonly apiFilterKeyMap = this.tokenService.apiFilterKeyMap;
  // The backend sorts by the token's own columns only; owner and container come from other tables.
  protected readonly sortableColumns: ReadonlySet<string> = new Set(["serial", "tokentype", "active"]);
  protected readonly sort = this.tokenService.sort;
  // The list holds only the types the container supports, so only those are offered.
  protected readonly tokenTypeFilterOptions = computed(() => this.containerService.supportedTokenTypes());

  protected readonly emptyHint = computed(() =>
    this.includeTokensInContainer()
      ? $localize`:@@container.noTokensToAddHint:Only tokens of the types this container supports are listed.`
      : $localize`:@@container.noFreeTokensToAddHint:Only tokens of supported types without a container are listed.`
  );

  // The count shows that a selection only holds the rows on screen: paging or filtering visibly drops it back.
  private readonly addLabel = computed(() => {
    const count = this.selection.selectedCount();
    if (!count) return $localize`:@@common.add:Add`;
    return pluralize(this.localeId, count, {
      one: $localize`:@@container.addOneToken:Add ${count}:COUNT: Token`,
      few: $localize`:@@container.addFewTokens:Add ${count}:COUNT: Tokens`,
      many: $localize`:@@container.addManyTokens:Add ${count}:COUNT: Tokens`,
      other: $localize`:@@container.addOtherTokens:Add ${count}:COUNT: Tokens`
    });
  });

  readonly confirmActions = computed<DialogAction<string[]>[]>(() => [
    {
      label: this.addLabel(),
      // Room for the count, also in longer translations.
      className: "button-width-m",
      value: this.selection.selectedRows().map((token) => token.serial),
      type: "confirm",
      primary: true,
      disabled: !this.selection.hasSelection()
    }
  ]);

  constructor() {
    super();
    // The sort is shared with the token list page, which gets its own back once the dialog closes.
    const previousSort = this.sort();
    inject(DestroyRef).onDestroy(() => this.sort.set(previousSort));
    // Each opening starts from the full list; the scope the route and the container put on it stays.
    this.tokenService.clearFilter();
    // The container details load the token list only while this dialog is open, and only once the token types the
    // container supports limit it: unlimited, it would offer tokens the container refuses. They follow from the
    // container types and the container's own type.
    effect(() => {
      if (!this.containerTypes.hasValue() || !this.containerService.containerDetailsResource.hasValue()) return;
      const compatibleTokenTypes = this.containerService.supportedTokenTypes();
      untracked(() => {
        this.applyCompatibleTokenTypesFilter(compatibleTokenTypes);
        this.tokenService.tokenPickerOpen.set(true);
      });
    });
    inject(DestroyRef).onDestroy(() => this.tokenService.tokenPickerOpen.set(false));
  }

  protected isInThisContainer(token: TokenDetails): boolean {
    // The details page also opens for the serial in another letter case.
    return token.container_serial?.toLowerCase() === this.containerSerial().toLowerCase();
  }

  protected selectRowLabel(serial: string): string {
    return $localize`:@@token.selectTokenNamed:Select token ${serial}:SERIAL:`;
  }

  // Unticking hides the Container column, so a container filter from it goes as well instead of naming a container the
  // list no longer shows.
  protected onIncludeTokensChange(include: boolean): void {
    this.includeTokensInContainer.set(include);
    if (!include && this.tokenService.filterDraft().hasKey("container_serial")) {
      this.tokenService.updateFilter((filter) => filter.removeKey("container_serial"));
    }
  }

  protected onItemSelected(keyword: string, value: string): void {
    this.columnFilter.setValue(keyword, value);
    this.filterInput()?.nativeElement.focus();
  }

  protected onKeywordClick(keyword: string): void {
    this.columnFilter.toggle(keyword);
    this.columnFilter.focusInput(this.filterInput()?.nativeElement, keyword);
  }

  onPageEvent(event: PageEvent): void {
    this.tokenService.eventPageSize.set(event.pageSize);
    this.tokenService.pageIndex.set(event.pageIndex);
  }

  private applyCompatibleTokenTypesFilter(compatibleTokenTypes: string[]): void {
    this.tokenService.updateFilter((filter) =>
      compatibleTokenTypes.length > 0
        ? filter.updateHiddenEntry("type_list", compatibleTokenTypes.join(","))
        : filter.removeHiddenKey("type_list")
    );
  }

  onAction(serials: string[]): void {
    this.close(serials);
  }
}
