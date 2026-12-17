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
import { MAT_DIALOG_DATA, MatDialogRef } from "@angular/material/dialog";
import { MockMatDialogRef } from "@testing/mock-mat-dialog-ref";
import {
  SaveAndExitDialogComponent,
  SaveAndExitDialogData,
  SaveAndExitDialogResult
} from "./save-and-exit-dialog.component";
import { axe } from "@testing/axe";

describe("SaveAndExitDialogComponent", () => {
  let component: SaveAndExitDialogComponent;
  let fixture: ComponentFixture<SaveAndExitDialogComponent>;
  let mockDialogRef: MockMatDialogRef<SaveAndExitDialogComponent, SaveAndExitDialogResult>;

  beforeEach(async () => {
    const mockValue: SaveAndExitDialogData = {
      title: "Unsaved Changes",
      message: "Do you want to save before leaving?",
      allowSaveExit: true,
      saveExitDisabled: false,
      saveButtonText: "save button text",
      discardButtonText: "discard button text",
      cancelButtonText: "cancel button text"
    };

    await TestBed.configureTestingModule({
      imports: [SaveAndExitDialogComponent],
      providers: [
        {
          provide: MAT_DIALOG_DATA,
          useValue: mockValue
        },
        {
          provide: MatDialogRef,
          useClass: MockMatDialogRef
        }
      ]
    }).compileComponents();

    fixture = TestBed.createComponent(SaveAndExitDialogComponent);
    component = fixture.componentInstance;
    mockDialogRef = TestBed.inject(MatDialogRef) as unknown as MockMatDialogRef<
      SaveAndExitDialogComponent,
      SaveAndExitDialogResult
    >;
    fixture.detectChanges();
  });

  const footerLabels = (target: ComponentFixture<SaveAndExitDialogComponent>): string[] =>
    Array.from(target.nativeElement.querySelectorAll(".pi-dialog-footer button") as NodeListOf<HTMLElement>).map(
      (button) => button.textContent?.trim() ?? ""
    );

  it("should create", () => {
    expect(component).toBeTruthy();
  });

  describe("Actions Logic", () => {
    it("should compute both actions when save is allowed without a save icon", () => {
      const actions = component.actions();
      expect(actions.length).toBe(2);
      const saveAction = actions.find((a) => a.value === "save-exit");
      expect(saveAction).toBeTruthy();
      expect(saveAction?.icon).toBeUndefined();
      expect(actions.some((a) => a.value === "discard")).toBeTruthy();
    });

    it("should fall back to default labels, title and message when data omits them", async () => {
      await TestBed.resetTestingModule();
      await TestBed.configureTestingModule({
        imports: [SaveAndExitDialogComponent],
        providers: [
          {
            provide: MAT_DIALOG_DATA,
            useValue: { allowSaveExit: true, saveExitDisabled: false } as SaveAndExitDialogData
          },
          { provide: MatDialogRef, useClass: MockMatDialogRef }
        ]
      }).compileComponents();

      const defaultsFixture = TestBed.createComponent(SaveAndExitDialogComponent);
      const defaultsComponent = defaultsFixture.componentInstance;
      defaultsFixture.detectChanges();

      const actions = defaultsComponent.actions();
      expect(actions.find((a) => a.value === "save-exit")?.label).toBe("Save");
      expect(actions.find((a) => a.value === "discard")?.label).toBe("Discard");
      expect(defaultsComponent.title()).toBe("Discard Changes");
      expect(defaultsComponent.message()).toBe("You have unsaved changes. Do you want to save them before exiting?");
      expect(footerLabels(defaultsFixture)).toContain("Cancel");
    });

    it("labels the cancel button with the given text", () => {
      expect(footerLabels(fixture)).toContain("cancel button text");
      expect(footerLabels(fixture)).not.toContain("Cancel");
    });
  });

  describe("Interactions", () => {
    it("should close with 'discard' on discard action", () => {
      const spy = jest.spyOn(mockDialogRef, "close");
      component.onAction("discard");
      expect(spy).toHaveBeenCalledWith("discard");
    });

    it("should close with 'save-exit' on save action", () => {
      const spy = jest.spyOn(mockDialogRef, "close");
      component.onAction("save-exit");
      expect(spy).toHaveBeenCalledWith("save-exit");
    });

    it("closes like Cancel on Escape, without a result", () => {
      const spy = jest.spyOn(mockDialogRef, "close");
      mockDialogRef.fireKeydownEvent(new KeyboardEvent("keydown", { key: "Escape" }));
      expect(spy).toHaveBeenCalledTimes(1);
      expect(spy).toHaveBeenCalledWith();
    });

    it("stays open on other keys and on a click beside it", () => {
      const spy = jest.spyOn(mockDialogRef, "close");
      mockDialogRef.fireKeydownEvent(new KeyboardEvent("keydown", { key: "Enter" }));
      mockDialogRef.fireBackdropClick();
      expect(spy).not.toHaveBeenCalled();
      expect(mockDialogRef.disableClose).toBe(true);
    });
  });

  it("passes the axe accessibility checks", async () => {
    fixture.detectChanges();

    expect(await axe(fixture.nativeElement)).toHaveNoViolations();
  });
});
