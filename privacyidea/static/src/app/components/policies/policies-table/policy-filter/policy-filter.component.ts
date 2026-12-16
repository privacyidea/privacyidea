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
import {
  AfterViewInit,
  Component,
  computed,
  ElementRef,
  Input,
  input,
  output,
  signal,
  viewChild
} from "@angular/core";
import { MatInputModule } from "@angular/material/input";
import { ClearableInputComponent } from "@components/shared/clearable-input/clearable-input.component";
import { FilterAutocompleteDirective } from "@components/shared/directives/filter-autocomplete.directive";
import { RefocusAfterReloadDirective } from "@components/shared/directives/refocus-after-reload.directive";
import { FilterValueGeneric } from "@core/models/filter_value_generic/filter-value-generic";
import { PolicyDetail } from "@services/policies/policies.service";
import { filterMatchTooltip, inlineFilterHint } from "@utils/filter-hint.utils";

@Component({
  selector: "app-policy-filter",
  standalone: true,
  imports: [
    InfoHintComponent,
    MatSuffix,
    FilterAutocompleteDirective,
    RefocusAfterReloadDirective,
    MatInputModule,
    ClearableInputComponent
  ],
  templateUrl: "./policy-filter.component.html",
  styleUrl: "./policy-filter.component.scss"
})
export class PolicyFilterComponent implements AfterViewInit {
  /**
   * Classic @Input for initialization from parent.
   */
  @Input() set initialFilter(value: FilterValueGeneric<PolicyDetail>) {
    if (value) {
      this.applyFilter(value);
    }
  }

  unfilteredPolicies = input<PolicyDetail[]>([]);
  readonly isLoading = input<boolean>(false);
  readonly filterHint = inlineFilterHint();
  // The policies are filtered in the browser: priority compares numbers and active reads true or false, every other
  // keyword matches anywhere in the field.
  readonly filterMatchInfo = computed(() =>
    filterMatchTooltip(
      $localize`:@@common.policy:Policy`,
      ["name", "scope", "description", "actions", "conditions", "priority", "active"],
      (key) => ["priority", "active"].includes(key)
    )
  );

  readonly filterChange = output<FilterValueGeneric<PolicyDetail>>();
  readonly inputElement = viewChild.required<ElementRef<HTMLInputElement>>("filterHTMLInputElement");

  // Internal state for filtering logic
  readonly filter = signal<FilterValueGeneric<PolicyDetail>>(new FilterValueGeneric({ availableFilters: [] }));
  readonly filterKeywords = computed(() => [...this.filter().availableFilters.keys()]);
  readonly isEmpty = signal(true);

  // The raw string bound to the input [value]
  public lastFilter: FilterValueGeneric<PolicyDetail> | null = null;

  private _viewInitialized = false;

  /**
   * Manually updates the filter state.
   * Uses a guard to prevent redundant signal updates and DOM jitter.
   */
  public updateFilterManually(newFilter: FilterValueGeneric<PolicyDetail>): void {
    if (this.applyFilter(newFilter)) {
      this.focusInput();
    }
  }

  // Applies the filter without moving focus; returns whether the state changed.
  private applyFilter(newFilter: FilterValueGeneric<PolicyDetail>): boolean {
    // Use strict comparison on trimmed strings to avoid ghost updates
    if (
      this.lastFilter?.rawValue.trim() !== newFilter.rawValue.trim() ||
      this.lastFilter?.availableFilters !== newFilter.availableFilters ||
      this.lastFilter?.apiFilterString !== newFilter.apiFilterString
    ) {
      this.filter.set(newFilter);
      this.isEmpty.set(newFilter.rawValue.trim() === "");
      this.lastFilter = newFilter;
      return true;
    }
    return false;
  }

  ngAfterViewInit(): void {
    this._viewInitialized = true;
  }

  /**
   * Resets the filter and notifies the parent.
   */
  public clearFilter(): void {
    const empty = this.filter().clear();
    this.filter.set(empty);
    this.isEmpty.set(true);
    this.lastFilter = empty;
    this.inputElement().nativeElement.value = "";
    this.filterChange.emit(empty);
    this.focusInput();
  }

  /**
   * Synchronizes UI input with the model.
   * Only updates the bound 'rawValue' if the parser actively modified the text.
   */
  public onFilterChange(event: Event): void {
    const inputEl = event.target as HTMLInputElement;
    const currentText = inputEl.value;

    if (currentText === undefined) return;
    this.isEmpty.set(currentText === "");

    const updatedFilter = this.filter().setByString(currentText);

    // Only force a [value] update if the parser corrected the input (e.g., duplicates)
    this.lastFilter = updatedFilter;
    this.filterChange.emit(updatedFilter);
  }

  /**
   * Restores focus to the native input element.
   */
  public focusInput(): void {
    if (this._viewInitialized) {
      this.inputElement().nativeElement.focus();
    }
  }
}
