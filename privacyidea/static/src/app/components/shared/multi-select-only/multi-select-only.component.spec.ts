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

import { LiveAnnouncer } from "@angular/cdk/a11y";
import { ComponentFixture, TestBed } from "@angular/core/testing";
import { MatSelect } from "@angular/material/select";
import { By } from "@angular/platform-browser";
import { InfoHintComponent } from "@components/shared/info-hint/info-hint.component";
import { axe, toHaveNoViolations } from "jest-axe";
import { MultiSelectOnlyComponent } from "./multi-select-only.component";

expect.extend(toHaveNoViolations);

describe("MultiSelectOnlyComponent", () => {
  let component: MultiSelectOnlyComponent<string | number>;
  let fixture: ComponentFixture<MultiSelectOnlyComponent<string | number>>;

  beforeEach(async () => {
    await TestBed.configureTestingModule({
      imports: [MultiSelectOnlyComponent]
    }).compileComponents();

    fixture = TestBed.createComponent(MultiSelectOnlyComponent<string | number>);
    component = fixture.componentInstance;

    fixture.componentRef.setInput("items", []);
    fixture.componentRef.setInput("selectedItems", []);
    fixture.detectChanges();
  });

  describe("info hint", () => {
    const infoHint = (): HTMLElement | null => fixture.nativeElement.querySelector("mat-form-field app-info-hint");

    it("shows no info hint without an info text", () => {
      expect(infoHint()).toBeNull();
    });

    it("shows an info hint with the info text inside the form field", () => {
      fixture.componentRef.setInput("infoText", "Explains the field.");
      fixture.detectChanges();

      expect(infoHint()).not.toBeNull();
      expect(fixture.debugElement.query(By.directive(InfoHintComponent)).componentInstance.text()).toBe(
        "Explains the field."
      );
    });

    const hintName = (): string | null => infoHint()!.querySelector("button")!.getAttribute("aria-label");

    it("names the info hint after the label of the field", () => {
      fixture.componentRef.setInput("label", "Select Realms");
      fixture.componentRef.setInput("infoText", "Explains the field.");
      fixture.detectChanges();

      expect(hintName()).toBe("More information: Select Realms");
    });

    it("names the info hint after the aria-label when the field has no label", () => {
      fixture.componentRef.setInput("label", "");
      fixture.componentRef.setInput("ariaLabel", "Admin realms");
      fixture.componentRef.setInput("infoText", "Explains the field.");
      fixture.detectChanges();

      expect(hintName()).toBe("More information: Admin realms");
    });

    it("does not open the select when the info hint is clicked", () => {
      fixture.componentRef.setInput("items", ["A", "B"]);
      fixture.componentRef.setInput("infoText", "Explains the field.");
      fixture.detectChanges();

      infoHint()!.querySelector("button")!.click();
      fixture.detectChanges();

      expect(fixture.debugElement.query(By.directive(MatSelect)).componentInstance.panelOpen).toBe(false);
    });
  });

  describe("error text", () => {
    const hint = (): HTMLElement | null => fixture.nativeElement.querySelector(".error-hint");

    it("shows no hint without an error text", () => {
      expect(hint()).toBeNull();
    });

    it("shows the error text under the field", () => {
      fixture.componentRef.setInput("errorText", "Select at least one option.");
      fixture.componentRef.setInput("errorId", "pick-error");
      fixture.detectChanges();

      expect(hint()?.textContent?.trim()).toBe("Select at least one option.");
      expect(hint()?.id).toBe("pick-error");
    });

    it("removes the hint once the error text is cleared", () => {
      fixture.componentRef.setInput("errorText", "Select at least one option.");
      fixture.detectChanges();
      fixture.componentRef.setInput("errorText", "");
      fixture.detectChanges();

      expect(hint()).toBeNull();
    });
  });

  describe("Computed Signals & State", () => {
    it("should remove duplicates from items", () => {
      fixture.componentRef.setInput("items", ["A", "B", "A", "C", "B"]);
      fixture.detectChanges();

      expect(component.uniqueItems()).toEqual(["A", "B", "C"]);
    });

    it("should return false for isAllSelected if lists differ", () => {
      fixture.componentRef.setInput("items", ["A", "B"]);
      fixture.componentRef.setInput("selectedItems", ["A"]);
      fixture.detectChanges();

      expect(component.isAllSelected()).toBe(false);
    });

    it("should return true for isAllSelected if all items are selected", () => {
      fixture.componentRef.setInput("items", ["A", "B"]);
      fixture.componentRef.setInput("selectedItems", ["A", "B"]);
      fixture.detectChanges();

      expect(component.isAllSelected()).toBe(true);
    });

    it("should not count a selected value outside the items towards isAllSelected", () => {
      fixture.componentRef.setInput("items", ["A", "B"]);
      fixture.componentRef.setInput("selectedItems", ["A", "X"]);
      fixture.detectChanges();

      expect(component.isAllSelected()).toBe(false);
    });

    it("should handle empty selection for triggerValue", () => {
      fixture.componentRef.setInput("items", ["A", "B"]);
      fixture.componentRef.setInput("selectedItems", []);
      fixture.detectChanges();
      expect(component.triggerValue()).toBe("");
    });

    it("should show the hint below the select and describe the select with it", () => {
      expect(fixture.nativeElement.querySelector("mat-hint")).toBeNull();
      fixture.componentRef.setInput("hint", "Only some items");
      fixture.detectChanges();
      const hint: HTMLElement = fixture.nativeElement.querySelector("mat-hint");
      expect(hint.textContent!.trim()).toBe("Only some items");
      expect(fixture.nativeElement.querySelector("mat-select").getAttribute("aria-describedby")).toContain(hint.id);
    });
  });

  describe("Single Selection (Toggle)", () => {
    it("should add item to selection if not present", () => {
      fixture.componentRef.setInput("items", ["A", "B"]);
      fixture.componentRef.setInput("selectedItems", ["A"]);
      fixture.detectChanges();
      const emitSpy = jest.spyOn(component.selectionChange, "emit");
      component.toggle("B");

      expect(emitSpy).toHaveBeenCalledWith(["A", "B"]);
    });

    it("should remove item from selection if already present", () => {
      fixture.componentRef.setInput("items", ["A", "B"]);
      fixture.componentRef.setInput("selectedItems", ["A", "B"]);
      fixture.detectChanges();
      const emitSpy = jest.spyOn(component.selectionChange, "emit");
      component.toggle("B");

      expect(emitSpy).toHaveBeenCalledWith(["A"]);
    });
  });

  describe("Select Only (One Item)", () => {
    it("should select only the target item and stop event propagation", () => {
      fixture.componentRef.setInput("items", ["A", "B", "C"]);
      fixture.componentRef.setInput("selectedItems", ["A", "C"]);
      fixture.detectChanges();

      const emitSpy = jest.spyOn(component.selectionChange, "emit");
      const mockEvent = { stopPropagation: jest.fn() } as unknown as MouseEvent;

      component.selectOnly(mockEvent, "B");

      expect(mockEvent.stopPropagation).toHaveBeenCalled();
      expect(emitSpy).toHaveBeenCalledWith(["B"]);
    });
  });

  describe("Toggle All", () => {
    it("should select all items if not all are currently selected", () => {
      fixture.componentRef.setInput("items", ["A", "B", "C"]);
      fixture.componentRef.setInput("selectedItems", ["A"]);
      fixture.detectChanges();

      const emitSpy = jest.spyOn(component.selectionChange, "emit");

      component.toggleAll();
      expect(emitSpy).toHaveBeenCalledWith(["A", "B", "C"]);
    });

    it("should deselect all items if all are currently selected", () => {
      fixture.componentRef.setInput("items", ["A", "B"]);
      fixture.componentRef.setInput("selectedItems", ["A", "B"]);
      fixture.detectChanges();

      const emitSpy = jest.spyOn(component.selectionChange, "emit");

      component.toggleAll();

      expect(emitSpy).toHaveBeenCalledWith([]);
    });

    it("should handle empty items list gracefully", () => {
      fixture.componentRef.setInput("items", []);
      fixture.componentRef.setInput("selectedItems", []);
      fixture.detectChanges();

      const emitSpy = jest.spyOn(component.selectionChange, "emit");

      component.toggleAll();

      expect(emitSpy).toHaveBeenCalledWith([]);
    });
  });

  describe("Panel Keyboard Navigation", () => {
    let select: MatSelect;
    let selectHost: HTMLElement;
    let emitSpy: jest.SpyInstance;
    let frames: Map<number, FrameRequestCallback>;
    let nextFrame: number;
    let fixtureDestroyed: boolean;

    const keyCodes: Record<string, number> = {
      Tab: 9,
      Enter: 13,
      Shift: 16,
      Escape: 27,
      " ": 32,
      End: 35,
      ArrowUp: 38,
      ArrowDown: 40,
      a: 65,
      s: 83
    };

    interface KeyOptions {
      shift?: boolean;
      ctrl?: boolean;
      meta?: boolean;
    }

    /**
     * Sends the key to the element MatSelect listens on, so its own key manager moves the
     * highlight exactly as it does in a browser. Material reads `keyCode`, which jsdom leaves at 0
     * for a constructed event.
     */
    const dispatch = (key: string, options: KeyOptions = {}): KeyboardEvent => {
      const event = new KeyboardEvent("keydown", {
        key,
        bubbles: true,
        cancelable: true,
        shiftKey: options.shift ?? false,
        ctrlKey: options.ctrl ?? false,
        metaKey: options.meta ?? false
      });
      Object.defineProperty(event, "keyCode", { get: () => keyCodes[key] ?? 0 });
      selectHost.dispatchEvent(event);
      return event;
    };

    const press = (key: string, options: KeyOptions = {}): KeyboardEvent => {
      const event = dispatch(key, options);
      const pending = [...frames.values()];
      frames.clear();
      pending.forEach((callback) => callback(0));
      fixture.detectChanges();
      return event;
    };

    const activeIndexes = () =>
      select.options.toArray().reduce<number[]>((found, option, index) => {
        return option.active ? [...found, index] : found;
      }, []);

    const clearHighlight = () => {
      select._keyManager.updateActiveItem(-1);
      select.options.forEach((option) => option.setInactiveStyles());
    };

    /** Every option of the open panel, the select-all option included. */
    const optionElements = (): HTMLElement[] => Array.from(document.querySelectorAll<HTMLElement>("mat-option"));

    /** The select-all option, which the new design renders as the first option of the panel. */
    const selectAllOption = (): HTMLElement | null =>
      document.querySelector<HTMLElement>("mat-option.select-all-option");

    /** The options that stand for an item. */
    const itemOptions = (): HTMLElement[] =>
      optionElements().filter((option) => !option.classList.contains("select-all-option"));

    const itemOption = (label: string): HTMLElement =>
      itemOptions().find((option) => option.querySelector(".item-text")?.textContent?.trim() === label)!;

    /** The option the key manager points at, which MatSelect reports as the active descendant. */
    const activeOptionElement = (): HTMLElement | null => select._keyManager.activeItem?._getHostElement() ?? null;

    const emitted = (): unknown[][] => emitSpy.mock.calls.map(([value]) => value as unknown[]);

    /** Plays the parent, which writes every emitted selection back into the component. */
    const writeBack = (selection: (string | number)[]) => {
      fixture.componentRef.setInput("selectedItems", selection);
      fixture.detectChanges();
    };

    beforeEach(() => {
      frames = new Map();
      nextFrame = 0;
      fixtureDestroyed = false;
      jest.spyOn(window, "requestAnimationFrame").mockImplementation((callback: FrameRequestCallback) => {
        nextFrame += 1;
        frames.set(nextFrame, callback);
        return nextFrame;
      });
      jest.spyOn(window, "cancelAnimationFrame").mockImplementation((handle: number) => {
        frames.delete(handle);
      });
      fixture.componentRef.setInput("items", ["A", "B", "C"]);
      fixture.componentRef.setInput("selectedItems", ["A"]);
      fixture.detectChanges();
      select = fixture.debugElement.query(By.directive(MatSelect)).componentInstance;
      selectHost = fixture.debugElement.query(By.directive(MatSelect)).nativeElement;
      emitSpy = jest.spyOn(component.selectionChange, "emit");
    });

    afterEach(() => {
      if (!fixtureDestroyed && select.panelOpen) {
        select.close();
      }
      jest.useRealTimers();
      jest.restoreAllMocks();
    });

    describe("with closed panel", () => {
      it("should ignore keys", () => {
        const event = press("Tab");

        expect(event.defaultPrevented).toBe(false);
        expect(component.keyFocus()).toBe("row");
      });
    });

    describe.each([
      { name: "an empty selection", selection: [], enterEmits: ["A", "B", "C"], announcement: "All 3 selected" },
      { name: "everything selected", selection: ["A", "B", "C"], enterEmits: [], announcement: "None selected" }
    ])("opening with $name", ({ selection, enterEmits, announcement }) => {
      beforeEach(async () => {
        writeBack(selection);
        select.open();
        fixture.detectChanges();
        await fixture.whenStable();
        fixture.detectChanges();
      });

      // MatSelect highlights the first selected option, or the first option when nothing is selected
      // (select.mjs:711-722). Both land on the select-all option, and Enter is a deliberate confirm.
      it("highlights the select-all option", () => {
        expect(selectAllOption()).not.toBeNull();
        expect(activeIndexes()).toEqual([0]);
        expect(activeOptionElement()).toBe(selectAllOption());
      });

      it("toggles every item on Enter right after opening, without the select-all value", () => {
        expect(selectAllOption()).not.toBeNull();
        const announce = jest.spyOn(TestBed.inject(LiveAnnouncer), "announce");

        press("Enter");

        expect(emitSpy).toHaveBeenLastCalledWith(enterEmits);
        expect(emitted().every((value) => value.every((item) => ["A", "B", "C"].includes(item as string)))).toBe(
          true
        );
        expect(announce).toHaveBeenCalledWith(announcement);
      });
    });

    describe("with open panel", () => {
      beforeEach(() => {
        select.open();
        fixture.detectChanges();
      });

      it("should highlight the selected row when the panel opens", () => {
        // Option 0 is the select-all option, so the selected item A is option 1.
        expect(activeIndexes()).toEqual([1]);
      });

      it("should not take over Tab when no row is highlighted", () => {
        clearHighlight();

        const event = press("Tab");

        expect(event.defaultPrevented).toBe(false);
        expect(component.keyFocus()).toBe("row");
      });

      it("should move the marker between row and Only button on Tab", () => {
        press("ArrowDown");
        expect(activeIndexes()).toEqual([2]);

        const event = press("Tab");
        expect(event.defaultPrevented).toBe(true);
        expect(component.keyFocus()).toBe("only");

        press("Tab", { shift: true });
        expect(component.keyFocus()).toBe("row");
      });

      it("should hand Tab off the Only button back to MatSelect", () => {
        press("ArrowDown");
        press("Tab");

        const event = press("Tab");

        expect(event.defaultPrevented).toBe(false);
        expect(component.keyFocus()).toBe("row");
        expect(select.panelOpen).toBe(false);
      });

      it("should step back to the row on shift+Tab from the Only button", () => {
        press("ArrowDown");
        press("Tab");

        const event = press("Tab", { shift: true });

        expect(event.defaultPrevented).toBe(true);
        expect(component.keyFocus()).toBe("row");
        expect(select.panelOpen).toBe(true);
      });

      it("should leave shift+Tab on the row to MatSelect", () => {
        press("ArrowDown");

        const event = press("Tab", { shift: true });

        expect(event.defaultPrevented).toBe(false);
        expect(select.panelOpen).toBe(false);
      });

      it("should select only the highlighted item on Enter while on the Only button", () => {
        press("ArrowDown");
        press("Tab");

        const event = press("Enter");

        expect(event.defaultPrevented).toBe(true);
        expect(emitSpy).toHaveBeenCalledWith(["B"]);
        expect(component.keyFocus()).toBe("row");
      });

      it("should select only the highlighted item on Space while on the Only button", () => {
        press("ArrowDown");
        press("ArrowDown");
        press("Tab");

        press(" ");

        expect(emitSpy).toHaveBeenCalledWith(["C"]);
      });

      it("should do nothing on Enter on the Only button once the highlight is gone", () => {
        press("ArrowDown");
        press("Tab");
        clearHighlight();

        press("Enter");

        expect(emitSpy).not.toHaveBeenCalled();
        expect(component.keyFocus()).toBe("only");
      });

      it("should keep the marker on the Only button when only a modifier is pressed", () => {
        press("ArrowDown");
        press("Tab");

        const event = press("Shift", { shift: true });

        expect(event.defaultPrevented).toBe(false);
        expect(component.keyFocus()).toBe("only");
      });

      it("should hand the marker back to the row on any other key", () => {
        press("ArrowDown");
        press("Tab");

        press("ArrowDown");

        expect(component.keyFocus()).toBe("row");
        expect(activeIndexes()).toEqual([3]);
      });

      it("should reset the marker when the panel closes", async () => {
        press("ArrowDown");
        press("Tab");
        expect(component.keyFocus()).toBe("only");

        select.close();
        await fixture.whenStable();

        expect(component.keyFocus()).toBe("row");
      });

      describe("assistive technology", () => {
        it("passes the axe checks for nested interactive controls on the open panel", async () => {
          const results = await axe(document.querySelector(".cdk-overlay-container")!, {
            runOnly: ["nested-interactive", "aria-required-children", "aria-hidden-focus"]
          });

          expect(results).toHaveNoViolations();
        });

        it("passes the ARIA checks on the open panel with the select-all option exposed", async () => {
          const overlay = document.querySelector<HTMLElement>(".cdk-overlay-container")!;
          expect(overlay.querySelector(".select-header-actions")).toBeNull();
          const option = selectAllOption();
          expect(option).not.toBeNull();
          expect(option!.closest('[aria-hidden="true"]')).toBeNull();

          const results = await axe(overlay, {
            runOnly: [
              "nested-interactive",
              "aria-required-children",
              "aria-required-parent",
              "aria-hidden-focus",
              "aria-allowed-attr",
              "aria-valid-attr-value"
            ]
          });

          expect(results).toHaveNoViolations();
        });

        it("keeps buttons and focusable elements out of the options", () => {
          // The three items plus the select-all option.
          expect(optionElements()).toHaveLength(4);
          for (const option of optionElements()) {
            expect(option.querySelector("button")).toBeNull();
            expect(option.querySelector("[tabindex]")).toBeNull();
          }
        });

        it("hides the Only control of every option from assistive technology", () => {
          expect(itemOptions()).toHaveLength(3);
          for (const option of itemOptions()) {
            const only = option.querySelector(".only-button")!;
            expect(only).not.toBeNull();
            const hidden = only.closest('[aria-hidden="true"]');
            expect(hidden).not.toBeNull();
            expect(option.contains(hidden)).toBe(true);
          }
        });

        it("announces how to select only the item when Tab steps onto the Only control", () => {
          const announce = jest.spyOn(TestBed.inject(LiveAnnouncer), "announce");
          press("ArrowDown");

          press("Tab");

          expect(announce).toHaveBeenCalledWith("Only B: press Enter to select only this item");
        });

        it("announces the result when Enter selects only the item", () => {
          press("ArrowDown");
          press("Tab");
          const announce = jest.spyOn(TestBed.inject(LiveAnnouncer), "announce");

          press("Enter");

          expect(announce).toHaveBeenCalledWith("Only B selected");
        });

        it("announces the result when Space selects only the item", () => {
          press("ArrowDown");
          press("ArrowDown");
          press("Tab");
          const announce = jest.spyOn(TestBed.inject(LiveAnnouncer), "announce");

          press(" ");

          expect(announce).toHaveBeenCalledWith("Only C selected");
        });
      });

      describe("select-all option", () => {
        it("is the first option of the panel and carries the select-all class", () => {
          const first = optionElements()[0];

          expect(first).toBeDefined();
          expect(first.classList).toContain("select-all-option");
          expect(first.textContent).toContain("Select all");
          expect(select.options.first._getHostElement()).toBe(first);
        });

        it("selects every item when clicked while only some are selected", () => {
          const announce = jest.spyOn(TestBed.inject(LiveAnnouncer), "announce");

          selectAllOption()!.click();
          fixture.detectChanges();

          expect(emitSpy).toHaveBeenLastCalledWith(["A", "B", "C"]);
          expect(announce).toHaveBeenCalledWith("All 3 selected");
        });

        it("deselects every item when clicked while all are selected", () => {
          writeBack(["A", "B", "C"]);
          const announce = jest.spyOn(TestBed.inject(LiveAnnouncer), "announce");

          selectAllOption()!.click();
          fixture.detectChanges();

          expect(emitSpy).toHaveBeenLastCalledWith([]);
          expect(announce).toHaveBeenCalledWith("None selected");
        });

        it("sends only the remaining items when a row is deselected while all are selected", () => {
          writeBack(["A", "B", "C"]);
          expect(selectAllOption()!.getAttribute("aria-selected")).toBe("true");

          itemOption("B").click();
          fixture.detectChanges();

          expect(emitSpy).toHaveBeenLastCalledWith(["A", "C"]);
          expect(emitted().every((value) => value.every((item) => ["A", "B", "C"].includes(item as string)))).toBe(
            true
          );
        });

        it("never sends the select-all option's value, also not after the last missing row is checked", () => {
          writeBack(["A", "B"]);

          itemOption("C").click();
          fixture.detectChanges();
          expect(emitSpy).toHaveBeenLastCalledWith(["A", "B", "C"]);

          writeBack(["A", "B", "C"]);
          expect(selectAllOption()!.getAttribute("aria-selected")).toBe("true");
          expect(emitted().every((value) => value.every((item) => ["A", "B", "C"].includes(item as string)))).toBe(
            true
          );
        });

        it.each([
          { selection: ["A", "B", "C"], state: "checked", ariaSelected: "true", count: "3 of 3 selected" },
          { selection: ["B"], state: "indeterminate", ariaSelected: "false", count: "1 of 3 selected" },
          { selection: [], state: "unchecked", ariaSelected: "false", count: "0 of 3 selected" },
          // A stale value outside the items must not count towards "all".
          { selection: ["A", "B", "X"], state: "indeterminate", ariaSelected: "false", count: "2 of 3 selected" }
        ])("shows the checkbox $state and reads $count for $selection", ({ selection, state, ariaSelected, count }) => {
          writeBack(selection);
          const option = selectAllOption()!;
          expect(option).not.toBeNull();
          // Material's own checkbox only knows checked and unchecked; the option carries a tri-state one of its own.
          const box = option.querySelector<HTMLElement>("mat-pseudo-checkbox:not(.mat-mdc-option-pseudo-checkbox)")!;

          expect(box).not.toBeNull();
          expect(box.getAttribute("aria-hidden")).toBe("true");
          expect(box.classList.contains("mat-pseudo-checkbox-checked")).toBe(state === "checked");
          expect(box.classList.contains("mat-pseudo-checkbox-indeterminate")).toBe(state === "indeterminate");
          expect(option.getAttribute("aria-selected")).toBe(ariaSelected);
          expect(option.querySelector(".visually-hidden")?.textContent?.trim()).toBe(count);
        });

        it("toggles every item on Enter and announces the result", () => {
          press("ArrowUp");
          expect(activeOptionElement()).toBe(selectAllOption());
          const announce = jest.spyOn(TestBed.inject(LiveAnnouncer), "announce");

          press("Enter");

          expect(emitSpy).toHaveBeenLastCalledWith(["A", "B", "C"]);
          expect(announce).toHaveBeenCalledWith("All 3 selected");
        });

        it("toggles every item off on Space and announces the result", () => {
          writeBack(["A", "B", "C"]);
          press("ArrowUp");
          expect(activeOptionElement()).toBe(selectAllOption());
          const announce = jest.spyOn(TestBed.inject(LiveAnnouncer), "announce");

          press(" ");

          expect(emitSpy).toHaveBeenLastCalledWith([]);
          expect(announce).toHaveBeenCalledWith("None selected");
        });

        it("selects all with a single emit on Ctrl+A", () => {
          const announce = jest.spyOn(TestBed.inject(LiveAnnouncer), "announce");

          const event = press("a", { ctrl: true });

          expect(event.defaultPrevented).toBe(true);
          expect(emitSpy).toHaveBeenCalledTimes(1);
          expect(emitSpy).toHaveBeenCalledWith(["A", "B", "C"]);
          expect(announce).toHaveBeenCalledWith("All 3 selected");
        });

        it("deselects all with a single emit on Cmd+A", () => {
          writeBack(["A", "B", "C"]);

          const event = press("a", { meta: true });

          expect(event.defaultPrevented).toBe(true);
          expect(emitSpy).toHaveBeenCalledTimes(1);
          expect(emitSpy).toHaveBeenCalledWith([]);
        });

        it("leaves Tab on the select-all option to MatSelect", () => {
          press("ArrowUp");
          expect(activeOptionElement()).toBe(selectAllOption());
          const announce = jest.spyOn(TestBed.inject(LiveAnnouncer), "announce");

          const event = press("Tab");

          expect(event.defaultPrevented).toBe(false);
          expect(component.keyFocus()).toBe("row");
          expect(announce).not.toHaveBeenCalledWith(expect.stringContaining("Only"));
          expect(select.panelOpen).toBe(false);
        });

        it("moves onto the select-all option on shift+ArrowUp without selecting anything", () => {
          const event = press("ArrowUp", { shift: true });

          expect(event.defaultPrevented).toBe(true);
          expect(emitSpy).not.toHaveBeenCalled();
          expect(activeOptionElement()).toBe(selectAllOption());
        });

        it("keeps typeahead off the select-all option", () => {
          fixture.componentRef.setInput("items", ["Beta", "Sigma", "Stone"]);
          fixture.componentRef.setInput("selectedItems", ["Stone"]);
          fixture.detectChanges();
          expect(select.options.first._getHostElement().classList).toContain("select-all-option");
          expect(select.options.first.getLabel()).toBe("");
          select._keyManager.setActiveItem(select.options.toArray().find((option) => option.value === "Stone")!);
          jest.useFakeTimers({ doNotFake: ["requestAnimationFrame", "cancelAnimationFrame"] });

          // From the last row the search wraps round; "Select all" would be the first match for "s".
          press("s");
          jest.advanceTimersByTime(500);
          fixture.detectChanges();

          expect(activeOptionElement()).toBe(itemOption("Sigma"));
        });
      });

      it("should leave Enter on the row to MatSelect, which toggles it", () => {
        press("ArrowDown");

        press("Enter");

        expect(emitSpy).toHaveBeenCalledWith(["A", "B"]);
      });

      it("should keep the highlight when the parent writes the selection back", () => {
        press("ArrowDown");

        writeBack(["B"]);

        expect(activeIndexes()).toEqual([2]);
      });

      it("should scroll a row that a key moved under the sticky select-all option back into view", () => {
        fixture.componentRef.setInput("items", ["A", "B", "C", "D", "E"]);
        fixture.detectChanges();
        // jsdom lays nothing out, so every offset is 0 unless the test gives the rows a geometry.
        const rowHeight = 48;
        const panelPadding = 8;
        select.options.forEach((option, index) => {
          const host = option._getHostElement();
          Object.defineProperty(host, "offsetTop", { configurable: true, get: () => panelPadding + rowHeight * index });
          Object.defineProperty(host, "offsetHeight", { configurable: true, get: () => rowHeight });
        });
        const panel: HTMLElement = select.panel.nativeElement;
        Object.defineProperty(panel, "offsetHeight", { configurable: true, get: () => 3 * rowHeight });
        const option = (value: string) => select.options.toArray().find((candidate) => candidate.value === value)!;
        select._keyManager.setActiveItem(option("D"));
        // C sits exactly at the top edge: MatSelect counts it as visible, but the sticky option covers it.
        const cTop = option("C")._getHostElement().offsetTop;
        panel.scrollTop = cTop;

        press("ArrowUp");

        expect(select._keyManager.activeItem).toBe(option("C"));
        expect(panel.scrollTop).toBe(cTop - rowHeight);
      });

      it("should leave a hand-scrolled panel alone when the key does not move the highlight", () => {
        press("ArrowUp");
        select.panel.nativeElement.scrollTop = 40;

        press("ArrowUp");

        expect(select.panel.nativeElement.scrollTop).toBe(40);
      });

      it("should drop the pending frame when destroyed", () => {
        dispatch("ArrowDown");
        const handle: number = component["scrollFrame"];
        expect(frames.has(handle)).toBe(true);

        fixtureDestroyed = true;
        fixture.destroy();

        expect(frames.has(handle)).toBe(false);
      });
    });

    it("should stop listening once destroyed", () => {
      const host: HTMLElement = fixture.nativeElement;
      const removeSpy = jest.spyOn(host, "removeEventListener");

      fixtureDestroyed = true;
      fixture.destroy();

      expect(removeSpy).toHaveBeenCalledWith("keydown", expect.any(Function), true);
    });
  });
});
