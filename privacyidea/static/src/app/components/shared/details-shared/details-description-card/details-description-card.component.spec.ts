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
import { DetailsEditRegistry } from "@components/shared/details-shared/field-editing/details-edit-registry.service";
import { axe } from "@testing/axe";
import { DetailsDescriptionCardComponent } from "./details-description-card.component";

describe("DetailsDescriptionCardComponent", () => {
  const limit = 80;
  let component: DetailsDescriptionCardComponent;
  let fixture: ComponentFixture<DetailsDescriptionCardComponent>;
  let registry: DetailsEditRegistry;
  let saved: jest.Mock;

  const textarea = (): HTMLTextAreaElement | null => fixture.nativeElement.querySelector("textarea");
  const button = (label: string): HTMLButtonElement | null =>
    fixture.nativeElement.querySelector(`button[aria-label="${label}"]`);

  // Clicks an edit button; the page's `blockEditing` follows the registry like in the details pages.
  const clickButton = (label: string): void => {
    button(label)!.click();
    fixture.componentRef.setInput("blockEditing", registry.anyEditing());
    fixture.detectChanges();
  };

  // The save waits for the page's answer, so the field closes a task after the click.
  const saveByButton = async (): Promise<void> => {
    clickButton("Save Description");
    await new Promise<void>((resolve) => setTimeout(resolve));
    fixture.detectChanges();
  };

  const type = (value: string): void => {
    textarea()!.value = value;
    textarea()!.dispatchEvent(new Event("input"));
    fixture.detectChanges();
  };

  const press = async (key: string, modifier: KeyboardEventInit = {}): Promise<void> => {
    textarea()!.dispatchEvent(new KeyboardEvent("keydown", { key, ...modifier }));
    await fixture.whenStable();
    fixture.componentRef.setInput("blockEditing", registry.anyEditing());
    fixture.detectChanges();
  };

  beforeEach(async () => {
    await TestBed.configureTestingModule({
      imports: [DetailsDescriptionCardComponent],
      providers: [DetailsEditRegistry]
    }).compileComponents();
    registry = TestBed.inject(DetailsEditRegistry);

    fixture = TestBed.createComponent(DetailsDescriptionCardComponent);
    component = fixture.componentInstance;
    fixture.componentRef.setInput("description", "some description");
    fixture.componentRef.setInput("maxLength", limit);
    fixture.componentRef.setInput("label", "Token Description");
    fixture.componentRef.setInput("editable", true);
    saved = jest.fn().mockResolvedValue(true);
    fixture.componentRef.setInput("save", saved);
    fixture.detectChanges();
  });

  it("shows the description, or a dash when there is none", () => {
    expect(fixture.nativeElement.querySelector(".description-text").textContent).toContain("some description");

    fixture.componentRef.setInput("description", "");
    fixture.detectChanges();

    expect(fixture.nativeElement.querySelector(".description-text").textContent).toContain("-");
  });

  it("shows its edit buttons in the card header, and none without the right", () => {
    expect(button("Edit Description")!.closest(".details-card-actions")).not.toBeNull();

    fixture.componentRef.setInput("editable", false);
    fixture.detectChanges();

    expect(button("Edit Description")).toBeNull();
  });

  it("opens a textarea with 3 rows, its label and the focus, starting from the description", async () => {
    clickButton("Edit Description");
    await new Promise<void>((resolve) => queueMicrotask(resolve));

    expect(textarea()!.getAttribute("rows")).toBe("3");
    expect(fixture.nativeElement.querySelector("mat-label")?.textContent?.trim()).toBe("Token Description");
    expect(textarea()!.getAttribute("placeholder")).toBeNull();
    expect(textarea()!.value).toBe("some description");
    expect(document.activeElement).toBe(textarea());
  });

  it("starts from an empty text when there is no description", () => {
    fixture.componentRef.setInput("description", undefined);
    clickButton("Edit Description");

    expect(textarea()!.value).toBe("");
  });

  it("shows the keys and the number of typed characters", () => {
    clickButton("Edit Description");
    type("abcd");

    expect(fixture.nativeElement.textContent).toContain("Ctrl+Enter saves, Escape cancels.");
    expect(fixture.nativeElement.querySelector(".mat-mdc-form-field-hint-end").textContent).toContain(`4 / ${limit}`);
  });

  it("hands the typed text to the page's save and leaves edit mode once it succeeded", async () => {
    clickButton("Edit Description");
    type("new description");

    await saveByButton();

    expect(saved).toHaveBeenCalledWith("new description");
    expect(textarea()).toBeNull();
  });

  it("shows the saved text until the reloaded description arrives, and then the reloaded one", async () => {
    clickButton("Edit Description");
    type("new description");

    await saveByButton();

    const shown = (): string => fixture.nativeElement.querySelector(".description-text").textContent.trim();
    expect(shown()).toBe("new description");

    fixture.componentRef.setInput("description", "new description, as stored");
    fixture.detectChanges();
    expect(shown()).toBe("new description, as stored");
  });

  it("stays in edit mode with the typed text when the save failed", async () => {
    saved.mockResolvedValueOnce(false);
    clickButton("Edit Description");
    type("new description");

    await saveByButton();

    expect(saved).toHaveBeenCalledWith("new description");
    expect(textarea()!.value).toBe("new description");
  });

  it.each([
    ["Ctrl+Enter", { ctrlKey: true }],
    ["Cmd+Enter", { metaKey: true }]
  ])("saves on %s", async (_, modifier) => {
    clickButton("Edit Description");
    type("new description");

    await press("Enter", modifier);

    expect(saved).toHaveBeenCalledWith("new description");
    expect(textarea()).toBeNull();
  });

  it("cancels on Escape and keeps the shown description", async () => {
    clickButton("Edit Description");
    type("typed");

    await press("Escape");

    expect(saved).not.toHaveBeenCalled();
    expect(textarea()).toBeNull();
    expect(fixture.nativeElement.querySelector(".description-text").textContent).toContain("some description");
  });

  it("starts from the description again after cancelling", () => {
    clickButton("Edit Description");
    type("typed");
    clickButton("Cancel editing Description");
    clickButton("Edit Description");

    expect(textarea()!.value).toBe("some description");
  });

  it("accepts a text of exactly the limit", () => {
    clickButton("Edit Description");
    type("x".repeat(limit));

    expect(component["field"].valid()).toBe(true);
    expect(registry.anyInvalid()).toBe(false);
  });

  it("blocks a longer text: shows the error, saves nothing on Save or Ctrl+Enter", async () => {
    clickButton("Edit Description");
    type("x".repeat(limit + 1));
    textarea()!.dispatchEvent(new Event("blur"));
    fixture.detectChanges();

    expect(fixture.nativeElement.querySelector("mat-error").textContent).toContain(`${limit} characters`);
    expect(button("Save Description")!.disabled).toBe(false);
    expect(registry.anyInvalid()).toBe(true);

    clickButton("Save Description");
    await fixture.whenStable();

    expect(saved).not.toHaveBeenCalled();
    expect(textarea()).not.toBeNull();

    await press("Enter", { ctrlKey: true });

    expect(saved).not.toHaveBeenCalled();
    expect(component["descriptionForm"]().touched()).toBe(true);
    expect(textarea()).not.toBeNull();
  });

  it("takes the limit from its input", () => {
    fixture.componentRef.setInput("maxLength", 1024);
    clickButton("Edit Description");
    type("x".repeat(500));

    expect(component["field"].valid()).toBe(true);
    expect(fixture.nativeElement.querySelector(".mat-mdc-form-field-hint-end").textContent).toContain("500 / 1024");
  });

  it("registers its edit handle so save all and cancel all reach it", async () => {
    clickButton("Edit Description");
    type("via registry");

    expect(registry.anyEditing()).toBe(true);
    await registry.saveAll();

    expect(saved).toHaveBeenCalledWith("via registry");
    expect(registry.anyEditing()).toBe(false);
  });

  it("passes the axe accessibility checks", async () => {
    expect(await axe(fixture.nativeElement)).toHaveNoViolations();
  });
});
