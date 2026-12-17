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
import { axe } from "@testing/axe";
import { DetailsInfoCardComponent } from "./details-info-card.component";

describe("DetailsInfoCardComponent", () => {
  let component: DetailsInfoCardComponent;
  let fixture: ComponentFixture<DetailsInfoCardComponent>;
  let saved: jest.Mock;
  let deleted: jest.Mock;

  const set = (name: string, value: unknown): void => {
    fixture.componentRef.setInput(name, value);
    fixture.detectChanges();
  };
  const headerButton = (label: string): HTMLButtonElement | null =>
    fixture.nativeElement.querySelector(`.details-card-actions button[aria-label="${label}"]`);
  const valueOf = (key: string): HTMLElement =>
    Array.from(fixture.nativeElement.querySelectorAll("dt") as HTMLElement[]).find(
      (dt) => dt.textContent?.trim() === `${key}:`
    )!.nextElementSibling as HTMLElement;
  const type = (field: HTMLInputElement | HTMLTextAreaElement, value: string): void => {
    field.value = value;
    field.dispatchEvent(new Event("input"));
    fixture.detectChanges();
  };
  const newKeyField = (): HTMLInputElement => fixture.nativeElement.querySelector(".info-add-row input");
  const newValueField = (): HTMLTextAreaElement => fixture.nativeElement.querySelector(".info-add-row textarea");
  const startEditing = (): void => {
    component.isEditing.set(true);
    fixture.detectChanges();
  };

  beforeEach(async () => {
    await TestBed.configureTestingModule({ imports: [DetailsInfoCardComponent] }).compileComponents();
    fixture = TestBed.createComponent(DetailsInfoCardComponent);
    component = fixture.componentInstance;
    fixture.componentRef.setInput("info", { a: "1", hidden: "x", maintained: "m", settable: "s" });
    fixture.componentRef.setInput("hiddenKeys", ["hidden"]);
    fixture.componentRef.setInput("readonlyKeys", ["maintained", "settable"]);
    fixture.componentRef.setInput("settableKeys", ["settable"]);
    fixture.componentRef.setInput("undeletableKeys", ["maintained"]);
    fixture.componentRef.setInput("editable", true);
    saved = jest.fn();
    deleted = jest.fn();
    component.save.subscribe(saved);
    component.deleteEntry.subscribe(deleted);
    fixture.detectChanges();
  });

  it("shows the entries except the hidden ones", () => {
    const keys = Array.from(fixture.nativeElement.querySelectorAll("dt") as HTMLElement[]).map((dt) => dt.textContent);

    expect(keys).toEqual(["a:", "maintained:", "settable:"]);
  });

  it("offers Edit in the collapsed card's header, not without the right or before the entries are loaded", () => {
    expect(headerButton("Edit Information")).not.toBeNull();

    set("editable", false);
    expect(headerButton("Edit Information")).toBeNull();

    set("editable", true);
    set("info", undefined);
    expect(headerButton("Edit Information")).toBeNull();
  });

  it("offers Edit for an object without entries, so that a first one can be added", () => {
    set("info", {});
    expect(fixture.nativeElement.querySelectorAll("dt")).toHaveLength(0);

    headerButton("Edit Information")!.click();
    fixture.detectChanges();

    expect(newKeyField()).not.toBeNull();
    expect(newValueField()).not.toBeNull();
  });

  it("opens a collapsed card when editing starts", () => {
    expect(component["card"]().expanded()).toBe(false);

    headerButton("Edit Information")!.click();
    fixture.detectChanges();

    expect(component.isEditing()).toBe(true);
    expect(component["card"]().expanded()).toBe(true);
  });

  describe("editing", () => {
    beforeEach(startEditing);

    it("names each field by its key, without the colon, and each delete button by the entry it removes", () => {
      const keyLabel = Array.from(fixture.nativeElement.querySelectorAll("dt span") as HTMLElement[]).find(
        (span) => span.textContent === "a"
      )!;
      const field = valueOf("a").querySelector("textarea")!;

      expect(keyLabel.id).not.toBe("");
      expect(field.getAttribute("aria-labelledby")).toBe(keyLabel.id);
      expect(valueOf("a").querySelector("button")!.getAttribute("aria-label")).toBe("Delete a");
      expect(valueOf("settable").querySelector("textarea")!.getAttribute("aria-labelledby")).not.toBe(keyLabel.id);
    });

    it("names the add field Key or Info in its required error", () => {
      const errorTexts = (): string[] =>
        Array.from(fixture.nativeElement.querySelectorAll(".info-add-row mat-error") as HTMLElement[]).map((error) =>
          (error.textContent ?? "").trim()
        );

      type(newKeyField(), "b");
      component.saveInfo();
      fixture.detectChanges();
      expect(errorTexts()).toEqual(["Info is required."]);

      type(newKeyField(), "");
      type(newValueField(), "x");
      component.saveInfo();
      fixture.detectChanges();
      expect(errorTexts()).toEqual(["Key is required."]);
    });

    it("offers a field for a normal entry, with its value, and a delete button", () => {
      expect(valueOf("a").querySelector("textarea")!.value).toBe("1");
      expect(valueOf("a").querySelector("button[aria-label='Delete a']")).not.toBeNull();
    });

    it("shows an entry the server maintains as text, without a field or delete button", () => {
      expect(valueOf("maintained").querySelector("textarea")).toBeNull();
      expect(valueOf("maintained").querySelector("button")).toBeNull();
      expect(valueOf("maintained").textContent).toContain("m");
    });

    it("offers a field for a maintained entry the server accepts a new value for", () => {
      expect(valueOf("settable").querySelector("textarea")!.value).toBe("s");
    });

    it("offers only the delete button for a maintained entry the server lets delete, such as refilltoken", () => {
      set("info", { a: "1", refilltoken: "r" });
      set("readonlyKeys", ["refilltoken"]);
      set("settableKeys", []);
      set("undeletableKeys", []);

      expect(valueOf("refilltoken").querySelector("textarea")).toBeNull();
      expect(valueOf("refilltoken").textContent).toContain("r");
      expect(valueOf("refilltoken").querySelector("button[aria-label='Delete refilltoken']")).not.toBeNull();
    });

    describe("the add row when editing starts again", () => {
      const errors = (): number => fixture.nativeElement.querySelectorAll(".info-add-row mat-error").length;
      const reopen = (): void => {
        headerButton("Edit Information")!.click();
        fixture.detectChanges();
      };

      it("is empty and shows no errors after Cancel", () => {
        type(newKeyField(), "b");
        // A save while the row is incomplete shows what is missing.
        newKeyField().dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", ctrlKey: true }));
        fixture.detectChanges();
        expect(errors()).toBeGreaterThan(0);

        headerButton("Cancel editing Information")!.click();
        fixture.detectChanges();
        reopen();

        expect(newKeyField().value).toBe("");
        expect(newValueField().value).toBe("");
        expect(errors()).toBe(0);
      });

      it("is empty and shows no errors after the page ended a successful save", () => {
        type(newKeyField(), "b");
        type(newValueField(), "3");
        headerButton("Save Information")!.click();
        expect(saved).toHaveBeenCalledWith({ b: "3" });

        component.isEditing.set(false);
        fixture.detectChanges();
        reopen();

        expect(newKeyField().value).toBe("");
        expect(newValueField().value).toBe("");
        expect(errors()).toBe(0);
      });
    });

    describe("with only the settable entries open to change", () => {
      beforeEach(() => set("settableOnly", true));

      it("offers a field for the settable entries alone, and nothing to add or delete", () => {
        expect(valueOf("settable").querySelector("textarea")!.value).toBe("s");
        expect(valueOf("a").querySelector("textarea")).toBeNull();
        expect(valueOf("a").textContent).toContain("1");
        expect(fixture.nativeElement.querySelector(".info-grid button")).toBeNull();
        expect(newKeyField()).toBeNull();
      });

      it("saves the changed settable entry", () => {
        type(valueOf("settable").querySelector("textarea")!, "t");

        headerButton("Save Information")!.click();

        expect(saved).toHaveBeenCalledWith({ settable: "t" });
      });
    });

    it("keeps the typed text in the draft and leaves the stored entries alone until saved", () => {
      type(valueOf("a").querySelector("textarea")!, "2");

      expect(component.info()).toEqual({ a: "1", hidden: "x", maintained: "m", settable: "s" });
    });

    it("emits only the changed and the added entries on save, and stays in edit mode until the page ends it", () => {
      type(valueOf("a").querySelector("textarea")!, "2");
      type(newKeyField(), " b ");
      type(newValueField(), "3");

      headerButton("Save Information")!.click();
      fixture.detectChanges();

      expect(saved).toHaveBeenCalledWith({ a: "2", b: "3" });
      expect(component.isEditing()).toBe(true);
    });

    it("keeps the typed values when the page does not end the editing, as after a failed save", () => {
      type(valueOf("a").querySelector("textarea")!, "2");
      type(newKeyField(), "b");
      type(newValueField(), "3");

      headerButton("Save Information")!.click();
      fixture.detectChanges();

      expect(valueOf("a").querySelector("textarea")!.value).toBe("2");
      expect(newKeyField().value).toBe("b");
      expect(newValueField().value).toBe("3");
    });

    describe("when the entries are reloaded during editing, e.g. after deleting one", () => {
      beforeEach(() => set("info", { a: "1", b: "2", c: "3" }));

      it("keeps the typed values of the remaining entries and drops the deleted one", () => {
        type(valueOf("a").querySelector("textarea")!, "typed");
        type(valueOf("b").querySelector("textarea")!, "typed too");

        set("info", { a: "1", c: "3" });

        expect(valueOf("a").querySelector("textarea")!.value).toBe("typed");
        expect(fixture.nativeElement.querySelectorAll("dt")).toHaveLength(2);
        headerButton("Save Information")!.click();
        expect(saved).toHaveBeenCalledWith({ a: "typed" });
      });

      it("shows the reloaded value of an entry that was not changed", () => {
        type(valueOf("a").querySelector("textarea")!, "typed");

        set("info", { a: "1", c: "changed elsewhere" });

        expect(valueOf("c").querySelector("textarea")!.value).toBe("changed elsewhere");
      });

      it("keeps the add row", () => {
        type(newKeyField(), "new");
        type(newValueField(), "value");

        set("info", { a: "1", c: "3" });

        expect(newKeyField().value).toBe("new");
        expect(newValueField().value).toBe("value");
      });
    });

    it("emits no entries when nothing was changed", () => {
      component.saveInfo();

      expect(saved).toHaveBeenCalledWith({});
    });

    it("keeps Save enabled while the add row is incomplete and does not save then", () => {
      type(newKeyField(), "b");

      expect(component.canSave()).toBe(false);
      expect(headerButton("Save Information")!.disabled).toBe(false);

      headerButton("Save Information")!.click();
      fixture.detectChanges();

      expect(saved).not.toHaveBeenCalled();
      expect(fixture.nativeElement.textContent).toContain("Info is required.");
    });

    it("focuses the missing key on Save while a value has no key", async () => {
      // The card body is collapsed (inert) until it is expanded.
      component["card"]().expanded.set(true);
      fixture.detectChanges();
      type(newValueField(), "x");

      headerButton("Save Information")!.click();
      fixture.detectChanges();
      await fixture.whenStable();

      expect(saved).not.toHaveBeenCalled();
      expect(newKeyField().closest("mat-form-field")!.classList).toContain("mat-form-field-invalid");
      expect(document.activeElement).toBe(newKeyField());
    });

    it("tells screen readers the key is required once a value is typed", () => {
      expect(newKeyField().getAttribute("aria-required")).toBe("false");
      expect(newValueField().getAttribute("aria-required")).toBe("false");

      type(newValueField(), "x");
      expect(newKeyField().getAttribute("aria-required")).toBe("true");
      expect(newValueField().getAttribute("aria-required")).toBe("false");
    });

    it("tells screen readers the value is required once a key is typed", () => {
      type(newKeyField(), "b");

      expect(newValueField().getAttribute("aria-required")).toBe("true");
      expect(newKeyField().getAttribute("aria-required")).toBe("false");
    });

    const starOf = (field: HTMLElement): Element | null | undefined =>
      field.closest("mat-form-field")?.querySelector("label .mat-mdc-form-field-required-marker");
    const addRowMarkers = (): number =>
      fixture.nativeElement.querySelectorAll(".info-add-row .required-marker").length;

    it("labels the add row fields Key and Info and shows no placeholder", () => {
      const label = (field: HTMLElement) => field.closest("mat-form-field")?.querySelector("mat-label");

      expect(label(newKeyField())?.textContent?.trim()).toBe("Key");
      expect(label(newValueField())?.textContent?.trim()).toBe("Info");
      expect(newKeyField().hasAttribute("placeholder")).toBe(false);
      expect(newValueField().hasAttribute("placeholder")).toBe(false);
    });

    it("shows the star of the key in its label once a value is typed and no star beside the fields", () => {
      expect(starOf(newKeyField())).toBeFalsy();

      type(newValueField(), "x");
      expect(starOf(newKeyField())).toBeTruthy();
      expect(starOf(newValueField())).toBeFalsy();
      expect(addRowMarkers()).toBe(0);
    });

    it("shows the star of the value in its label once a key is typed", () => {
      type(newKeyField(), "b");

      expect(starOf(newValueField())).toBeTruthy();
      expect(starOf(newKeyField())).toBeFalsy();
      expect(addRowMarkers()).toBe(0);
    });

    it("refuses a new key that already exists", () => {
      type(newKeyField(), "a");
      type(newValueField(), "x");
      newKeyField().dispatchEvent(new Event("blur"));
      fixture.detectChanges();

      expect(component.canSave()).toBe(false);
      expect(fixture.nativeElement.textContent).toContain("This key already exists.");
    });

    it("emits the key of an entry to delete", () => {
      valueOf("a").querySelector<HTMLButtonElement>("button[aria-label='Delete a']")!.click();

      expect(deleted).toHaveBeenCalledWith("a");
    });

    describe("focus after deleting an entry", () => {
      const deleteButton = (key: string): HTMLButtonElement =>
        valueOf(key).querySelector<HTMLButtonElement>(`button[aria-label='Delete ${key}']`)!;
      const deleteWithKeyboard = (key: string): void => {
        deleteButton(key).focus();
        deleteButton(key).click();
      };
      const reloadWithout = async (key: string): Promise<void> => {
        const info: Record<string, string> = { ...component.info() };
        delete info[key];
        set("info", info);
        await fixture.whenStable();
      };

      it("moves to the next entry with a field, past one the server maintains", async () => {
        deleteWithKeyboard("a");
        await reloadWithout("a");

        expect(document.activeElement).toBe(valueOf("settable").querySelector("textarea"));
      });

      it("moves to the add row after the last entry", async () => {
        deleteWithKeyboard("settable");
        await reloadWithout("settable");

        expect(document.activeElement).toBe(newKeyField());
      });

      it("stays where the user has moved it meanwhile", async () => {
        deleteWithKeyboard("a");
        newValueField().focus();
        await reloadWithout("a");

        expect(document.activeElement).toBe(newValueField());
      });

      it("waits until the reloaded entries no longer hold the deleted one", async () => {
        deleteWithKeyboard("a");
        set("info", { ...component.info() });
        await fixture.whenStable();
        expect(document.activeElement).toBe(deleteButton("a"));

        await reloadWithout("a");

        expect(document.activeElement).toBe(valueOf("settable").querySelector("textarea"));
      });
    });

    it("saves on Ctrl+Enter in a field and names the keys", () => {
      expect(fixture.nativeElement.textContent).toContain("Ctrl+Enter saves, Escape cancels.");
      type(newKeyField(), "b");
      type(newValueField(), "3");

      newValueField().dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", ctrlKey: true }));

      expect(saved).toHaveBeenCalledWith({ b: "3" });
    });

    it("cancels on Escape in a field and drops the typed text", () => {
      type(valueOf("a").querySelector("textarea")!, "2");

      valueOf("a")
        .querySelector("textarea")!
        .dispatchEvent(new KeyboardEvent("keydown", { key: "Escape" }));
      fixture.detectChanges();

      expect(saved).not.toHaveBeenCalled();
      expect(component.isEditing()).toBe(false);
      startEditing();
      expect(valueOf("a").querySelector("textarea")!.value).toBe("1");
    });
  });

  it("passes the axe accessibility checks", async () => {
    expect(await axe(fixture.nativeElement)).toHaveNoViolations();
  });
});
