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
import { MatDialogRef } from "@angular/material/dialog";
import { MatTooltip } from "@angular/material/tooltip";
import { By } from "@angular/platform-browser";
import { DialogAction } from "@models/dialog";
import { MockMatDialogRef } from "@testing/mock-mat-dialog-ref";
import { DialogWrapperComponent } from "./dialog-wrapper.component";

describe("DialogWrapperComponent", () => {
  let component: DialogWrapperComponent<DialogAction[]>;
  let fixture: ComponentFixture<DialogWrapperComponent<DialogAction[]>>;
  let nativeElement: HTMLElement;
  let dialogRef: MockMatDialogRef<unknown, unknown>;

  beforeEach(async () => {
    await TestBed.configureTestingModule({
      imports: [DialogWrapperComponent],
      providers: [{ provide: MatDialogRef, useClass: MockMatDialogRef }]
    }).compileComponents();

    fixture = TestBed.createComponent(DialogWrapperComponent<DialogAction[]>);
    component = fixture.componentInstance;
    nativeElement = fixture.nativeElement;
    dialogRef = TestBed.inject(MatDialogRef) as unknown as MockMatDialogRef<unknown, unknown>;
    fixture.componentRef.setInput("showCloseButton", true);
    fixture.componentRef.setInput("title", "Test Title");
    fixture.componentRef.setInput("actions", [
      { value: "confirm", label: "Confirm", type: "confirm", primary: true },
      { value: "delete", label: "Delete", type: "destruct", primary: true },
      { value: "reject", label: "Reject", type: "cancel" },
      { value: "help", label: "Help", type: "auxiliary", primary: true }
    ]);
    fixture.detectChanges();
  });

  it("should create", () => {
    expect(component).toBeTruthy();
  });

  it("shows the close button without the caller opting in", () => {
    const defaultFixture = TestBed.createComponent(DialogWrapperComponent<DialogAction[]>);
    defaultFixture.componentRef.setInput("title", "Defaults");
    defaultFixture.detectChanges();

    const buttons: HTMLButtonElement[] = Array.from(
      defaultFixture.nativeElement.querySelectorAll(".pi-dialog-footer button")
    );
    expect(buttons.map((button) => button.textContent?.trim())).toEqual(["Cancel"]);
  });

  it("hides the close button when the caller opts out", () => {
    fixture.componentRef.setInput("showCloseButton", false);
    fixture.detectChanges();

    const buttons: HTMLButtonElement[] = Array.from(nativeElement.querySelectorAll(".pi-dialog-footer button"));
    expect(buttons.map((button) => button.textContent?.trim())).not.toContain("Cancel");
  });

  it("closes the dialog itself by default", () => {
    const buttons: HTMLButtonElement[] = Array.from(nativeElement.querySelectorAll(".pi-dialog-footer button"));
    buttons[0].click();

    expect(dialogRef.close).toHaveBeenCalled();
  });

  it("hands the close over to the parent when handleCloseExternally is set", () => {
    const wrapperClose = jest.fn();
    component.wrapperClose.subscribe(wrapperClose);
    fixture.componentRef.setInput("handleCloseExternally", true);
    fixture.detectChanges();

    const buttons: HTMLButtonElement[] = Array.from(nativeElement.querySelectorAll(".pi-dialog-footer button"));
    buttons[0].click();

    expect(wrapperClose).toHaveBeenCalled();
    expect(dialogRef.close).not.toHaveBeenCalled();
  });

  it("caps its width at the m tier unless the caller picks another", () => {
    expect(nativeElement.querySelector(".pi-dialog")?.classList).toContain("pi-dialog-m");

    fixture.componentRef.setInput("width", "l");
    fixture.detectChanges();

    const dialog = nativeElement.querySelector(".pi-dialog");
    expect(dialog?.classList).toContain("pi-dialog-l");
    expect(dialog?.classList).not.toContain("pi-dialog-m");
  });

  it("keeps only its width fixed when the caller asks for a fixed width", () => {
    const classes = () => nativeElement.querySelector(".pi-dialog")!.classList;
    expect(classes()).not.toContain("pi-dialog-fixed-width");

    fixture.componentRef.setInput("fixedWidth", true);
    fixture.detectChanges();

    expect(classes()).toContain("pi-dialog-fixed-width");
    expect(classes()).not.toContain("pi-dialog-fixed");
  });

  it("should display the title", () => {
    const titleEl = nativeElement.querySelector("h3");
    expect(titleEl?.textContent).toContain("Test Title");
  });

  it("should display the icon", () => {
    fixture.componentRef.setInput("icon", "test_icon");
    fixture.detectChanges();
    const iconEl = nativeElement.querySelector("mat-icon");
    expect(iconEl).toBeTruthy();
    expect(iconEl?.textContent).toBe("test_icon");
  });

  it("should show the close button when showCloseButton is true", () => {
    const buttons = nativeElement.querySelectorAll(".pi-dialog-footer button");
    const closeButton = Array.from(buttons).find((btn) => btn.textContent?.trim() === "Cancel");
    expect(closeButton?.textContent?.trim()).toBe("Cancel");
    expect(closeButton).toBeTruthy();
  });

  it("should not show the close button when showCloseButton is false", () => {
    fixture.componentRef.setInput("showCloseButton", false);
    fixture.detectChanges();
    const buttons = nativeElement.querySelectorAll(".pi-dialog-footer button");
    const closeButton = Array.from(buttons).find((btn) => btn.textContent?.trim() === "Close");
    expect(closeButton).toBeUndefined();
  });

  it("should render action buttons", () => {
    const actionButtons = nativeElement.querySelectorAll(".pi-dialog-footer button");
    expect(actionButtons.length).toBe(5);
    expect(actionButtons[0].textContent?.trim()).toBe("Cancel");
    expect(actionButtons[1].textContent?.trim()).toBe("Confirm");
    expect(actionButtons[2].textContent?.trim()).toBe("Delete");
    expect(actionButtons[3].textContent?.trim()).toBe("Reject");
    expect(actionButtons[4].textContent?.trim()).toBe("Help");
  });
  it("should apply correct classes to action buttons", () => {
    const actionButtons = nativeElement.querySelectorAll(".pi-dialog-footer button");
    expect(actionButtons[1].classList).toContain("action-button-primary");
    expect(actionButtons[2].classList).toContain("action-button-delete-primary");
    expect(actionButtons[3].classList).toContain("action-button-secondary");
    expect(actionButtons[4].classList).toContain("action-button-primary");
  });
  it("should style a destructive action that is not primary as outlined only", () => {
    fixture.componentRef.setInput("actions", [{ value: "d", label: "D", type: "destruct" }]);
    fixture.detectChanges();
    const btn = nativeElement.querySelector(".pi-dialog-footer > button:last-child");
    expect(btn?.classList).toContain("action-button-delete-secondary");
    expect(btn?.classList).not.toContain("action-button-secondary");
  });
  it("should apply action-button-primary class when primary is true regardless of type", () => {
    fixture.componentRef.setInput("actions", [{ value: "p", label: "P", type: "cancel", primary: true }]);
    fixture.detectChanges();
    const btn = nativeElement.querySelector(".pi-dialog-footer > button:last-child");
    expect(btn?.classList).toContain("action-button-primary");
  });
  it("should apply cdkFocusInitial to primary action", () => {
    fixture.componentRef.setInput("actions", [
      { value: "1", label: "1", primary: false },
      { value: "2", label: "2", primary: true }
    ]);
    fixture.detectChanges();
    const buttons = nativeElement.querySelectorAll(".pi-dialog-footer button");
    expect(buttons[0].hasAttribute("cdkfocusinitial")).toBe(false);
    expect(buttons[1].hasAttribute("cdkfocusinitial")).toBe(false);
    expect(buttons[2].hasAttribute("cdkfocusinitial")).toBe(true);
  });
  it("should apply cdkFocusInitial to cancel button when cancelButtonPrimary is true", () => {
    fixture.componentRef.setInput("cancelButtonPrimary", true);
    fixture.detectChanges();
    const cancelButton = nativeElement.querySelector(".pi-dialog-footer button:first-child");
    expect(cancelButton?.hasAttribute("cdkfocusinitial")).toBe(true);
  });
  it("should keep the disabled cancel button focusable and expose the reason as its own tooltip", () => {
    fixture.componentRef.setInput("cancelButtonDisabled", true);
    fixture.componentRef.setInput("cancelButtonTooltip", "Still open: the download");
    fixture.detectChanges();
    const cancelButton = nativeElement.querySelector<HTMLButtonElement>(".pi-dialog-footer button:first-child")!;
    expect(cancelButton.getAttribute("aria-disabled")).toBe("true");
    expect(cancelButton.disabled).toBe(false);
    cancelButton.focus();
    expect(document.activeElement).toBe(cancelButton);
    const tooltipElement = fixture.debugElement.query(By.directive(MatTooltip));
    expect(tooltipElement.nativeElement).toBe(cancelButton);
    const tooltip = tooltipElement.injector.get(MatTooltip);
    expect(tooltip.message).toBe("Still open: the download");
    expect(tooltip.disabled).toBe(false);
  });
  it("should not close when the disabled cancel button is clicked", () => {
    fixture.componentRef.setInput("cancelButtonDisabled", true);
    fixture.detectChanges();
    const emit = jest.spyOn(component.wrapperClose, "emit");
    nativeElement.querySelector<HTMLButtonElement>(".pi-dialog-footer button:first-child")!.click();
    expect(emit).not.toHaveBeenCalled();
    expect(dialogRef.close).not.toHaveBeenCalled();
  });
  it("should leave the cancel button enabled and its tooltip off by default", () => {
    const cancelButton = nativeElement.querySelector<HTMLButtonElement>(".pi-dialog-footer button:first-child");
    expect(cancelButton?.disabled).toBe(false);
    const tooltip = fixture.debugElement.query(By.directive(MatTooltip)).injector.get(MatTooltip);
    expect(tooltip.disabled).toBe(true);
  });
  it("should emit onAction event with correct value when an action button is clicked", () => {
    jest.spyOn(component, "onActionClick");
    const actionButtons = nativeElement.querySelectorAll<HTMLButtonElement>(".pi-dialog-footer button");
    actionButtons[1].click();
    expect(component.onActionClick).toHaveBeenCalledWith({
      value: "confirm",
      label: "Confirm",
      type: "confirm",
      primary: true
    });
  });

  it("should throw an error if no actions and no close button", () => {
    const fixtureWrapper = TestBed.createComponent(DialogWrapperComponent);
    fixtureWrapper.componentRef.setInput("title", "Error Test");
    fixtureWrapper.componentRef.setInput("actions", []);
    fixtureWrapper.componentRef.setInput("showCloseButton", false);

    expect(() => fixtureWrapper.detectChanges()).toThrow("Dialog must have at least one action or a close button.");
  });

  it("should display the custom cancel button label", () => {
    fixture.componentRef.setInput("showCloseButton", true);
    fixture.componentRef.setInput("cancelButtonLabel", "Discard Changes");
    fixture.detectChanges();

    const buttons = nativeElement.querySelectorAll(".pi-dialog-footer button");
    // The cancel button is always the first button when showCloseButton is true
    const cancelButton = buttons[0];

    expect(cancelButton?.textContent?.trim()).toBe("Discard Changes");
  });

  it("should respect hidden and disabled states of actions", () => {
    fixture.componentRef.setInput("actions", [
      { value: "visible", label: "Visible", disabled: true },
      { value: "hidden", label: "Hidden", hidden: true }
    ]);
    fixture.detectChanges();

    const buttons = nativeElement.querySelectorAll(".pi-dialog-footer button");
    expect(buttons.length).toBe(2); // "Visible" and "Cancel" buttons should be rendered, "Hidden" should not

    const actionBtn = Array.from(buttons).find((b) => b.textContent?.trim() === "Visible") as HTMLButtonElement;
    expect(actionBtn.disabled).toBe(true);
    const hiddenBtn = Array.from(buttons).find((b) => b.textContent?.trim() === "Hidden");
    expect(hiddenBtn).toBeUndefined();
  });
});
