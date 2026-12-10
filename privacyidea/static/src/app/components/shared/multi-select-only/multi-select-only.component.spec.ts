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

import { ComponentFixture, TestBed } from "@angular/core/testing";
import { MatSelect } from "@angular/material/select";
import { By } from "@angular/platform-browser";
import { MultiSelectOnlyComponent } from "./multi-select-only.component";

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

  describe("Selection order", () => {
    let select: MatSelect;
    let emitSpy: jest.SpyInstance;

    /** Clicks the option like a user and writes the emitted selection back, as every parent does. */
    const click = (value: string): (string | number)[] => {
      const option = select.options.find((candidate) => candidate.value === value);
      option!._selectViaInteraction();
      fixture.detectChanges();
      const emitted = emitSpy.mock.calls[emitSpy.mock.calls.length - 1][0] as (string | number)[];
      fixture.componentRef.setInput("selectedItems", emitted);
      fixture.detectChanges();
      return emitted;
    };

    const triggerText = (): string =>
      (fixture.nativeElement as HTMLElement).querySelector(".mat-mdc-select-value")?.textContent?.trim() ?? "";

    /**
     * MatSelect applies its value to newly rendered options in a microtask
     * (`_initializeSelection`), so an existing selection is only checked once that has run.
     */
    const render = async (items: string[], selectedItems: string[]) => {
      fixture.componentRef.setInput("items", items);
      fixture.componentRef.setInput("selectedItems", selectedItems);
      fixture.detectChanges();
      await fixture.whenStable();
      fixture.detectChanges();
    };

    const setUp = async (selectedItems: string[], ordered?: boolean) => {
      if (ordered !== undefined) {
        fixture.componentRef.setInput("ordered", ordered);
      }
      await render(["secp256r1", "rsa_4096"], selectedItems);
      select = fixture.debugElement.query(By.directive(MatSelect)).componentInstance;
      select.open();
      fixture.detectChanges();
      emitSpy = jest.spyOn(component.selectionChange, "emit");
    };

    afterEach(() => {
      if (select?.panelOpen) {
        select.close();
      }
    });

    describe("with ordered", () => {
      it("should emit the selection in click order when secp256r1 is checked before rsa_4096", async () => {
        await setUp([], true);

        click("secp256r1");
        expect(click("rsa_4096")).toEqual(["secp256r1", "rsa_4096"]);
      });

      it("should emit the selection in click order when rsa_4096 is checked before secp256r1", async () => {
        await setUp([], true);

        click("rsa_4096");
        expect(click("secp256r1")).toEqual(["rsa_4096", "secp256r1"]);
      });

      it("should show the trigger text in click order", async () => {
        await setUp([], true);

        click("secp256r1");
        click("rsa_4096");

        expect(triggerText()).toBe("secp256r1, rsa_4096");
      });

      it("should keep the order of an existing selection when a further value is checked", async () => {
        fixture.componentRef.setInput("ordered", true);
        await render(["secp256r1", "rsa_4096", "rsa_2048"], ["secp256r1", "rsa_4096"]);
        select = fixture.debugElement.query(By.directive(MatSelect)).componentInstance;
        select.open();
        fixture.detectChanges();
        emitSpy = jest.spyOn(component.selectionChange, "emit");

        expect(click("rsa_2048")).toEqual(["secp256r1", "rsa_4096", "rsa_2048"]);
      });

      it("should move a value to the end when it is deselected and checked again", async () => {
        await setUp(["rsa_4096", "secp256r1"], true);

        expect(click("rsa_4096")).toEqual(["secp256r1"]);
        expect(click("rsa_4096")).toEqual(["secp256r1", "rsa_4096"]);
        expect(triggerText()).toBe("secp256r1, rsa_4096");
      });

      it("should append the missing values after the current ones on select all", async () => {
        await setUp(["secp256r1"], true);

        component.toggleAll();

        expect(emitSpy).toHaveBeenCalledWith(["secp256r1", "rsa_4096"]);
      });
    });

    describe("without ordered", () => {
      it("should emit the selection in sorted option order whatever the click order", async () => {
        await setUp([]);

        click("secp256r1");
        expect(click("rsa_4096")).toEqual(["rsa_4096", "secp256r1"]);
      });

      it("should show the trigger text in sorted order whatever the click order", async () => {
        await setUp([]);

        click("secp256r1");
        click("rsa_4096");

        expect(triggerText()).toBe("rsa_4096, secp256r1");
      });

      it("should emit all values sorted on select all", async () => {
        await setUp(["secp256r1"]);

        component.toggleAll();

        expect(emitSpy).toHaveBeenCalledWith(["rsa_4096", "secp256r1"]);
      });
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
      ArrowDown: 40
    };

    /**
     * Sends the key to the element MatSelect listens on, so its own key manager moves the
     * highlight exactly as it does in a browser. Material reads `keyCode`, which jsdom leaves at 0
     * for a constructed event.
     */
    const dispatch = (key: string, options: { shift?: boolean } = {}): KeyboardEvent => {
      const event = new KeyboardEvent("keydown", {
        key,
        bubbles: true,
        cancelable: true,
        shiftKey: options.shift ?? false
      });
      Object.defineProperty(event, "keyCode", { get: () => keyCodes[key] ?? 0 });
      selectHost.dispatchEvent(event);
      return event;
    };

    const press = (key: string, options: { shift?: boolean } = {}): KeyboardEvent => {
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
      jest.restoreAllMocks();
    });

    describe("with closed panel", () => {
      it("should ignore keys", () => {
        const event = press("Tab");

        expect(event.defaultPrevented).toBe(false);
        expect(component.keyFocus()).toBe("row");
      });
    });

    describe("with open panel", () => {
      beforeEach(() => {
        select.open();
        fixture.detectChanges();
      });

      it("should highlight the selected row when the panel opens", () => {
        expect(activeIndexes()).toEqual([0]);
      });

      it("should not take over Tab when no row is highlighted", () => {
        clearHighlight();

        const event = press("Tab");

        expect(event.defaultPrevented).toBe(false);
        expect(component.keyFocus()).toBe("row");
      });

      it("should move the marker between row and Only button on Tab", () => {
        press("ArrowDown");
        expect(activeIndexes()).toEqual([1]);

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
        expect(activeIndexes()).toEqual([2]);
      });

      it("should leave Enter on the row to MatSelect, which toggles it", () => {
        press("ArrowDown");

        press("Enter");

        expect(emitSpy).toHaveBeenCalledWith(["A", "B"]);
      });

      it("should keep the highlight when the parent writes the selection back", () => {
        press("ArrowDown");

        fixture.componentRef.setInput("selectedItems", ["B"]);
        fixture.detectChanges();

        expect(activeIndexes()).toEqual([1]);
      });

      it("should not enter the header on ArrowUp from a row other than the first", () => {
        press("ArrowDown");

        press("ArrowUp");

        expect(component.keyFocus()).toBe("row");
        expect(activeIndexes()).toEqual([0]);
      });

      it("should scroll the panel to the top when a key moves the highlight onto the first row", () => {
        press("ArrowDown");
        select.panel.nativeElement.scrollTop = 40;

        press("ArrowUp");

        expect(select.panel.nativeElement.scrollTop).toBe(0);
      });

      it("should leave a hand-scrolled panel alone when the key does not move the highlight", () => {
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

      describe("header", () => {
        beforeEach(() => {
          press("ArrowUp");
        });

        it("should move the marker to the header on ArrowUp from the first row", () => {
          expect(component.keyFocus()).toBe("selectAll");
          expect(activeIndexes()).toEqual([]);
        });

        it("should toggle all items on Enter", () => {
          const event = press("Enter");

          expect(event.defaultPrevented).toBe(true);
          expect(emitSpy).toHaveBeenCalledWith(["A", "B", "C"]);
          expect(component.keyFocus()).toBe("selectAll");
        });

        it("should toggle all items on Space", () => {
          press(" ");

          expect(emitSpy).toHaveBeenCalledWith(["A", "B", "C"]);
        });

        it("should stay on the header on ArrowUp", () => {
          const event = press("ArrowUp");

          expect(event.defaultPrevented).toBe(true);
          expect(component.keyFocus()).toBe("selectAll");
        });

        it("should return to the first row on ArrowDown", () => {
          const event = press("ArrowDown");

          expect(event.defaultPrevented).toBe(true);
          expect(component.keyFocus()).toBe("row");
          expect(activeIndexes()).toEqual([0]);
        });

        it("should return to the row on any other key without swallowing it", () => {
          press("End");

          expect(component.keyFocus()).toBe("row");
          expect(activeIndexes()).toEqual([2]);
        });

        it("should hand the highlight back to the row a click moved it to", () => {
          select.options.toArray()[2]._selectViaInteraction();
          fixture.detectChanges();

          expect(component.keyFocus()).toBe("row");
          expect(activeIndexes()).toEqual([2]);
        });

        it("should reset the marker when the panel closes", async () => {
          select.close();
          await fixture.whenStable();

          expect(component.keyFocus()).toBe("row");
        });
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
