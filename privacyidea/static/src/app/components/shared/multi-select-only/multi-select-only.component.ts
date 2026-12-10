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
  afterRenderEffect,
  Component,
  computed,
  DestroyRef,
  ElementRef,
  inject,
  input,
  output,
  signal,
  untracked,
  viewChild
} from "@angular/core";

import { LiveAnnouncer } from "@angular/cdk/a11y";
import { MatOption, MatPseudoCheckboxModule } from "@angular/material/core";
import { MatFormFieldModule } from "@angular/material/form-field";
import { MatSelect, MatSelectChange, MatSelectModule } from "@angular/material/select";
import { MatTooltipModule } from "@angular/material/tooltip";
import { InfoHintComponent } from "@components/shared/info-hint/info-hint.component";

/** Keys that carry nothing but a modifier: they never move the highlight, so the marker stays put. */
const MODIFIER_ONLY_KEYS = new Set(["Alt", "Control", "Meta", "Shift"]);

/**
 * Value of the "Select all" option. It is selected in MatSelect exactly while every item is, so the
 * option's aria-selected reads true then, and it never leaves this component in an emitted value.
 */
const SELECT_ALL = Symbol("select-all");

@Component({
  selector: "app-multi-select-only",
  standalone: true,
  imports: [MatFormFieldModule, MatSelectModule, MatTooltipModule, MatPseudoCheckboxModule, InfoHintComponent],
  templateUrl: "./multi-select-only.component.html",
  styleUrls: ["./multi-select-only.component.scss"]
})
export class MultiSelectOnlyComponent<T = string | number> {
  // Inputs
  readonly label = input<string>("");
  // The select's name when it has no visible label.
  readonly ariaLabel = input<string>("");
  readonly items = input<T[] | Set<T> | T[] | undefined>([]);
  readonly selectedItems = input<T[]>([]);
  readonly tooltipText = input<string>("");
  /** Text shown below the select, e.g. which items it offers. */
  readonly hint = input<string>("");
  /** Explanation of the field, shown in a tooltip on an info icon inside the form field. No icon while empty. */
  readonly infoText = input<string>("");

  /** Maps an item onto the text shown for it. Defaults to the item itself. */
  readonly itemLabel = input<(item: T) => string>((item: T) => String(item));

  readonly subscriptSizing = input<"dynamic" | "fixed">("fixed");

  /** Error shown below the field; empty while the selection is acceptable. */
  readonly errorText = input<string>("");

  /** Id of the error text, which the form field adds to the select's description. */
  readonly errorId = input<string>("");

  /** Width utility class applied to the form field (e.g. "input-width-xl"). Defaults to filling the host. */
  readonly fieldClass = input<string>("width-full");

  // Outputs
  readonly selectionChange = output<T[]>();

  /** Which control the keyboard marker sits on. Real focus never leaves the select. */
  readonly keyFocus = signal<"row" | "only">("row");

  private readonly hostElement = inject<ElementRef<HTMLElement>>(ElementRef);
  private readonly liveAnnouncer = inject(LiveAnnouncer);
  private readonly select = viewChild.required(MatSelect);
  private readonly selectAllOption = viewChild("selectAllOption", { read: MatOption });
  private scrollFrame = 0;

  constructor() {
    const host = this.hostElement.nativeElement;
    const onKeydown = (event: KeyboardEvent) => this.handlePanelKeydown(event);
    // Capture phase: MatSelect keeps focus on its own host and handles keys there, so a bubbling
    // listener would only run after it has already closed the panel on Tab.
    host.addEventListener("keydown", onKeydown, true);
    inject(DestroyRef).onDestroy(() => {
      host.removeEventListener("keydown", onKeydown, true);
      cancelAnimationFrame(this.scrollFrame);
    });

    // After render, not an effect: the highlight has to be restored once the new selection has
    // reached MatSelect, which happens while this component's own template bindings are updated.
    afterRenderEffect(() => {
      this.selectedItems();
      untracked(() => this.restoreHighlight());
    });

    // Typeahead matches every option's label, so "s" or "a" would land on "Select all" as soon as
    // the search wraps round. An empty label keeps it out of the search while the arrow keys still
    // reach it. The option only exists once there are items, so this has to wait for the render.
    afterRenderEffect(() => {
      const option = this.selectAllOption();
      if (option) {
        option.getLabel = () => "";
      }
    });
  }

  protected readonly selectAllValue = SELECT_ALL;

  /**
   * Normalizes input items to a unique array.
   */
  readonly uniqueItems = computed(() => {
    const source = this.items();
    const array = source instanceof Set ? Array.from(source) : source;
    return [...new Set(array)].sort();
  });

  /**
   * Disables the select if no items are available.
   */
  readonly isDisabled = computed(() => this.uniqueItems().length === 0);

  /**
   * Determines if all available unique items are currently selected.
   */
  readonly isAllSelected = computed(() => {
    const total = this.uniqueItems().length;
    return total > 0 && this.selectedCount() === total;
  });

  /** How many of the offered items are selected. A selected value that is no item does not count. */
  readonly selectedCount = computed(() => {
    const selected = new Set(this.selectedItems());
    return this.uniqueItems().filter((item) => selected.has(item)).length;
  });

  /** State of the "Select all" checkbox: checked for all items, a dash for some, empty for none. */
  readonly selectAllState = computed<"checked" | "indeterminate" | "unchecked">(() => {
    if (this.isAllSelected()) {
      return "checked";
    }
    return this.selectedCount() > 0 ? "indeterminate" : "unchecked";
  });

  /** The value written into MatSelect: the selection, plus the "Select all" option while every item is selected. */
  readonly selectValue = computed<(T | typeof SELECT_ALL)[]>(() =>
    this.isAllSelected() ? [SELECT_ALL, ...this.selectedItems()] : this.selectedItems()
  );

  /**
   * Pre-formats the string for the mat-select-trigger to keep the template clean.
   */
  readonly triggerValue = computed(() => {
    const label = this.itemLabel();
    return this.selectedItems()
      .map((item) => label(item))
      .join(", ");
  });

  /**
   * Standard selection handler.
   */
  public onSelectionChange(event: MatSelectChange): void {
    // A click on an option moves MatSelect's own highlight with it, so the marker cannot stay on
    // the button of the row the user has just left.
    this.resetMarker();
    const values = event.value as (T | typeof SELECT_ALL)[];
    const allChecked = values.includes(SELECT_ALL);
    const items = values.filter((value): value is T => value !== SELECT_ALL);
    // MatSelect is written from selectValue(), so the "Select all" entry can only disagree with the
    // rendered state when the user toggled that option itself.
    if (allChecked !== this.isAllSelected()) {
      this.toggleAll();
      return;
    }
    this.selectionChange.emit(items);
  }

  /**
   * Deselects everything and selects ONLY the targeted item.
   */
  public selectOnly(event: MouseEvent, item: T): void {
    event.stopPropagation();
    this.selectionChange.emit([item]);
  }

  /**
   * Drives what MatSelect's key manager cannot: Tab steps between the highlighted row and its
   * "Only" button, Ctrl/Cmd+A toggles all items at once, and shift+ArrowUp onto "Select all" only
   * moves the highlight. Real focus stays on the select, mirroring how MatSelect highlights
   * options without ever focusing them.
   */
  private handlePanelKeydown(event: KeyboardEvent): void {
    const select = this.select();
    if (!select.panelOpen || MODIFIER_ONLY_KEYS.has(event.key)) {
      return;
    }

    // The correction below has to see where MatSelect's own handler left the highlight, so it is
    // queued for after the event. Not queueMicrotask: the browser runs a microtask checkpoint
    // after every listener, which would come before MatSelect has even handled the key.
    const indexBefore = select._keyManager.activeItemIndex ?? -1;
    cancelAnimationFrame(this.scrollFrame);
    this.scrollFrame = requestAnimationFrame(() => this.revealBelowSelectAll(indexBefore));

    // MatSelect's own Ctrl+A selects option by option, one emit each, and ignores Cmd+A.
    const selectAllKey =
      (event.ctrlKey || event.metaKey) && !event.altKey && !event.shiftKey && event.key.toLowerCase() === "a";
    if (selectAllKey && !select._keyManager.isTyping()) {
      event.preventDefault();
      event.stopPropagation();
      this.keyFocus.set("row");
      this.toggleAll();
      return;
    }

    // Shift+arrow selects the option it arrives on, which for "Select all" would select every item.
    if (
      event.key === "ArrowUp" &&
      event.shiftKey &&
      select._keyManager.activeItemIndex === 1 &&
      this.selectAllOption()
    ) {
      event.preventDefault();
      event.stopPropagation();
      this.keyFocus.set("row");
      select._keyManager.setActiveItem(0);
      return;
    }

    if (event.key === "Tab") {
      this.handleTab(event);
      return;
    }

    if (this.keyFocus() !== "only") {
      return;
    }

    if (event.key === "Enter" || event.key === " ") {
      const option = this.activeOption();
      if (!option) {
        return;
      }
      event.preventDefault();
      event.stopPropagation();
      this.keyFocus.set("row");
      this.selectionChange.emit([option.value as T]);
      const label = this.itemLabel()(option.value as T);
      this.liveAnnouncer.announce($localize`:@@common.onlyItemSelected:Only ${label}:ITEM: selected`);
      return;
    }

    // Anything else (arrows, Escape, typeahead) belongs to the row again.
    this.keyFocus.set("row");
  }

  /**
   * Tab steps from the highlighted row onto its "Only" button, shift+Tab steps back off it.
   * Tabbing forward off the button is left to MatSelect, so the panel still closes and focus moves
   * on to the next control instead of the marker cycling between the two forever.
   */
  private handleTab(event: KeyboardEvent): void {
    if (this.keyFocus() === "only") {
      this.keyFocus.set("row");
      if (event.shiftKey) {
        event.preventDefault();
        event.stopPropagation();
        this.announceRow();
      }
      return;
    }

    const option = this.activeOption();
    // "Select all" has no Only button, so Tab there is MatSelect's and leaves the panel.
    if (event.shiftKey || !option || option === this.selectAllOption()) {
      return;
    }
    event.preventDefault();
    event.stopPropagation();
    this.keyFocus.set("only");
    const label = this.itemLabel()(option.value as T);
    this.liveAnnouncer.announce($localize`:@@common.onlyItemHint:Only ${label}:ITEM:: press Enter to select only this item`);
  }

  /** Puts the marker back on the highlighted row. */
  public resetMarker(): void {
    this.keyFocus.set("row");
  }

  /**
   * The marker is not a focused element, so assistive technology reads the row MatSelect reports
   * as the active descendant - which stays on the row while the marker is on its button.
   * Announcing the move keeps what is read in step with what Enter will do.
   */
  private announceRow(): void {
    const option = this.activeOption();
    if (option) {
      this.liveAnnouncer.announce(this.itemLabel()(option.value as T));
    }
  }

  /**
   * MatSelect scrolls the highlighted option just far enough to be inside the panel, so a row moved
   * onto the top edge ends up under the sticky "Select all" option. Scroll it down by that option's
   * height. Only a key press that moved the highlight onto an item row may scroll: a panel the user
   * scrolled by hand has to stay where it is.
   */
  private revealBelowSelectAll(previousIndex: number): void {
    const select = this.select();
    const selectAll = this.selectAllOption();
    const index = select._keyManager.activeItemIndex ?? -1;
    const active = this.activeOption();
    if (!select.panelOpen || !selectAll || !active || index === previousIndex || active === selectAll) {
      return;
    }
    const panel = select.panel.nativeElement;
    const coveredHeight = selectAll._getHostElement().offsetHeight;
    const rowTop = active._getHostElement().offsetTop;
    if (rowTop < panel.scrollTop + coveredHeight) {
      panel.scrollTop = Math.max(0, rowTop - coveredHeight);
    }
  }

  /**
   * Restores the highlight that writing a value clears: MatSelect resets every option's active
   * styles when a new selection is written into it, but leaves its key manager on the same row -
   * so without this the marker vanishes as soon as the parent writes an emitted selection back.
   */
  private restoreHighlight(): void {
    if (this.select().panelOpen) {
      this.activeOption()?.setActiveStyles();
    }
  }

  /** The row the key manager points at - the same one MatSelect reports as its active descendant. */
  private activeOption(): MatOption | null {
    return this.select()._keyManager?.activeItem ?? null;
  }

  /**
   * Toggles a single item.
   */
  public toggle(item: T): void {
    const currentSelection = this.selectedItems();
    const isSelected = currentSelection.includes(item);
    const newSelection = isSelected
      ? currentSelection.filter((i) => i !== item) // Remove item
      : [...currentSelection, item]; // Add item

    this.selectionChange.emit(newSelection);
  }

  /**
   * Toggles between selecting all and none, and says which it was: the other rows change without
   * being the active descendant, so assistive technology would not read it.
   */
  public toggleAll(): void {
    const selectAll = !this.isAllSelected();
    const total = this.uniqueItems().length;
    this.selectionChange.emit(selectAll ? this.uniqueItems() : []);
    if (total > 0) {
      this.liveAnnouncer.announce(
        selectAll
          ? $localize`:@@common.allItemsSelected:All ${total}:COUNT: selected`
          : $localize`:@@common.noneSelected:None selected`
      );
    }
  }
}
