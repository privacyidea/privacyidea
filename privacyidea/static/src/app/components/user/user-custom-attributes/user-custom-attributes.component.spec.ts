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
import { WritableSignal } from "@angular/core";
import { ComponentFixture, TestBed } from "@angular/core/testing";
import { UserService } from "@services/user/user.service";
import { MockUserService } from "@testing/mock-services";
import { of } from "rxjs";
import { CustomAttributeDraft } from "./custom-attribute-draft";
import { UserCustomAttributesComponent } from "./user-custom-attributes.component";

describe("UserCustomAttributesComponent", () => {
  let fixture: ComponentFixture<UserCustomAttributesComponent>;
  let userServiceMock: MockUserService;
  let draft: CustomAttributeDraft;

  beforeEach(async () => {
    await TestBed.configureTestingModule({
      imports: [UserCustomAttributesComponent],
      providers: [{ provide: UserService, useClass: MockUserService }]
    }).compileComponents();

    userServiceMock = TestBed.inject(UserService) as unknown as MockUserService;
    draft = TestBed.runInInjectionContext(() => new CustomAttributeDraft());
    fixture = TestBed.createComponent(UserCustomAttributesComponent);
    fixture.componentRef.setInput("draft", draft);
  });

  describe("editing a stored attribute", () => {
    const editButtons = () =>
      fixture.nativeElement.querySelectorAll(
        "button[aria-label='Edit custom attribute']"
      ) as NodeListOf<HTMLButtonElement>;

    beforeEach(() => {
      userServiceMock.userAttributesList.set([
        { key: "department", value: "sales" },
        { key: "legacy-key", value: "1233" }
      ]);
    });

    it("offers editing only for keys the policy allows to set", () => {
      (userServiceMock.attributeSetMap as WritableSignal<Record<string, string[]>>).set({
        department: ["sales", "finance"]
      });
      (userServiceMock.keyOptions as WritableSignal<string[]>).set(["department"]);
      fixture.detectChanges();

      expect(editButtons().length).toBe(1);
    });

    it("edits the value of a fixed key in its own row with the values the policy allows", () => {
      (userServiceMock.attributeSetMap as WritableSignal<Record<string, string[]>>).set({
        department: ["sales", "finance"]
      });
      (userServiceMock.keyOptions as WritableSignal<string[]>).set(["department"]);
      fixture.detectChanges();

      editButtons()[0].click();
      fixture.detectChanges();

      expect(draft.editingKey()).toBe("department");
      expect(draft.editValue()).toBe("sales");
      expect(draft.editValueOptions()).toEqual(["sales", "finance"]);
      expect(draft.addKeyInput()).toBe("");
      expect(draft.selectedKey()).toBeNull();
      expect(editButtons().length).toBe(0);
    });

    // Text of an element as a screen reader reads it: aria-hidden parts such as the required asterisk are left out.
    const readText = (el: Element | null): string => {
      const clone = el!.cloneNode(true) as Element;
      clone.querySelectorAll("[aria-hidden='true']").forEach((hidden) => hidden.remove());
      return clone.textContent!.trim();
    };
    const textsOf = (ids: string | null): string[] =>
      (ids ?? "")
        .split(" ")
        .filter(Boolean)
        .map((id) => readText(fixture.nativeElement.querySelector(`[id="${id}"]`)));
    const accessibleName = (control: HTMLElement): string => {
      if (control.hasAttribute("aria-labelledby")) {
        return textsOf(control.getAttribute("aria-labelledby")).join(" ");
      }
      if (control.hasAttribute("aria-label")) {
        return control.getAttribute("aria-label")!;
      }
      return readText(fixture.nativeElement.querySelector(`label[for="${control.id}"]`));
    };

    it("names the edit input by its visible Attribute Value label and describes it with the key of its row", () => {
      (userServiceMock.hasWildcardKey as WritableSignal<boolean>).set(true);
      (userServiceMock.attributeSetMap as WritableSignal<Record<string, string[]>>).set({ "*": ["*"] });
      fixture.detectChanges();

      editButtons()[1].click();
      fixture.detectChanges();

      const rowInput = fixture.nativeElement.querySelector("app-detail-field-row input") as HTMLInputElement;
      expect(accessibleName(rowInput)).toBe("Attribute Value");
      expect(textsOf(rowInput.getAttribute("aria-describedby"))).toContain("legacy-key");
    });

    it("names the edit select by its visible Attribute Value label and describes it with the key of its row", () => {
      (userServiceMock.attributeSetMap as WritableSignal<Record<string, string[]>>).set({
        department: ["sales", "finance"]
      });
      (userServiceMock.keyOptions as WritableSignal<string[]>).set(["department"]);
      fixture.detectChanges();

      editButtons()[0].click();
      fixture.detectChanges();

      const rowSelect = fixture.nativeElement.querySelector("app-detail-field-row mat-select") as HTMLElement;
      expect(accessibleName(rowSelect)).toBe("Attribute Value");
      expect(textsOf(rowSelect.getAttribute("aria-describedby"))).toContain("department");
    });

    it("saves the edited value under the same key and closes the row", async () => {
      (userServiceMock.hasWildcardKey as WritableSignal<boolean>).set(true);
      (userServiceMock.attributeSetMap as WritableSignal<Record<string, string[]>>).set({ "*": ["*"] });
      fixture.detectChanges();

      expect(editButtons().length).toBe(2);
      editButtons()[1].click();
      fixture.detectChanges();

      const rowInput = fixture.nativeElement.querySelector(
        "app-detail-field-row input"
      ) as HTMLInputElement;
      expect(rowInput.value).toBe("1233");
      rowInput.value = "4567";
      rowInput.dispatchEvent(new Event("input"));
      fixture.detectChanges();

      const rowSave = fixture.nativeElement.querySelector(
        "app-detail-field-row button[aria-label='Save']"
      ) as HTMLButtonElement;
      rowSave.click();
      await fixture.whenStable();

      expect(userServiceMock.setUserAttribute).toHaveBeenCalledWith("legacy-key", "4567");
      expect(draft.editingKey()).toBeNull();
    });

    it("cancelling the row edit keeps the stored value", () => {
      (userServiceMock.hasWildcardKey as WritableSignal<boolean>).set(true);
      (userServiceMock.attributeSetMap as WritableSignal<Record<string, string[]>>).set({ "*": ["*"] });
      fixture.detectChanges();
      editButtons()[0].click();
      fixture.detectChanges();

      (
        fixture.nativeElement.querySelector("app-detail-field-row button[aria-label='Cancel']") as HTMLButtonElement
      ).click();
      fixture.detectChanges();

      expect(draft.editingKey()).toBeNull();
      expect(userServiceMock.setUserAttribute).not.toHaveBeenCalled();
      expect(fixture.nativeElement.textContent).toContain("sales");
    });

    it("keeps the row open with the entered value when the server refuses the value", async () => {
      userServiceMock.setUserAttribute.mockReturnValue(of(undefined));
      draft.startEdit("department", "sales");
      draft.editValue.set("marketing");

      const saved = await draft.saveEdit();

      expect(saved).toBe(false);
      expect(draft.editingKey()).toBe("department");
      expect(draft.editValue()).toBe("marketing");
      expect(userServiceMock.userAttributesResource.reload).not.toHaveBeenCalled();
    });
  });

  it("keeps the entered key and value when the server refuses a new attribute", async () => {
    userServiceMock.setUserAttribute.mockReturnValue(of(undefined));
    draft.startAdd();
    draft.keyMode.set("input");
    draft.addKeyInput.set("room");
    draft.addValueInput.set("live-check-1");

    const added = await draft.add();

    expect(added).toBe(false);
    expect(draft.addKeyInput()).toBe("room");
    expect(draft.addValueInput()).toBe("live-check-1");
    expect(draft.isAdding()).toBe(true);
  });

  it("renders nothing without a settable key and without stored attributes", () => {
    fixture.detectChanges();
    expect(fixture.nativeElement.querySelector("app-details-card")).toBeNull();
  });

  const addButton = () =>
    Array.from(fixture.nativeElement.querySelectorAll("button") as NodeListOf<HTMLButtonElement>).find((b) =>
      b.textContent?.includes("Add Attribute")
    );

  it("shows the empty row for a new attribute only after the add button was clicked", () => {
    (userServiceMock.hasWildcardKey as WritableSignal<boolean>).set(true);
    (userServiceMock.attributeSetMap as WritableSignal<Record<string, string[]>>).set({ "*": ["*"] });
    fixture.detectChanges();
    expect(fixture.nativeElement.querySelector(".new-attribute-row")).toBeNull();

    addButton()!.click();
    fixture.detectChanges();
    expect(fixture.nativeElement.querySelector(".new-attribute-row")).not.toBeNull();
    expect(addButton()).toBeUndefined();

    (fixture.nativeElement.querySelector(".new-attribute-row button[aria-label='Cancel']") as HTMLButtonElement).click();
    fixture.detectChanges();
    expect(fixture.nativeElement.querySelector(".new-attribute-row")).toBeNull();
    expect(addButton()).toBeDefined();
  });

  it("offers no add button without a settable key", () => {
    userServiceMock.userAttributesList.set([{ key: "department", value: "sales" }]);
    fixture.detectChanges();
    expect(addButton()).toBeUndefined();
  });

  it("offers an empty top row with a free-text key and value for a wildcard policy and saves it", async () => {
    (userServiceMock.hasWildcardKey as WritableSignal<boolean>).set(true);
    (userServiceMock.attributeSetMap as WritableSignal<Record<string, string[]>>).set({ "*": ["*"] });
    fixture.detectChanges();
    addButton()!.click();
    fixture.detectChanges();

    const inputs = fixture.nativeElement.querySelectorAll(".new-attribute-row input") as NodeListOf<HTMLInputElement>;
    expect(inputs.length).toBe(2);
    inputs[0].value = "city";
    inputs[0].dispatchEvent(new Event("input"));
    inputs[1].value = "Berlin";
    inputs[1].dispatchEvent(new Event("input"));
    fixture.detectChanges();

    const saveButton = fixture.nativeElement.querySelector(
      ".new-attribute-row button[aria-label='Save']"
    ) as HTMLButtonElement;
    expect(saveButton.disabled).toBe(false);
    saveButton.click();
    await fixture.whenStable();

    expect(userServiceMock.setUserAttribute).toHaveBeenCalledWith("city", "Berlin");
    expect(draft.addKeyInput()).toBe("");
    expect(draft.isAdding()).toBe(false);
  });
});
