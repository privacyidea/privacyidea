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
import { provideHttpClient } from "@angular/common/http";
import { provideHttpClientTesting } from "@angular/common/http/testing";
import { ComponentFixture, TestBed } from "@angular/core/testing";
import { MatDialogRef } from "@angular/material/dialog";
import { ActivatedRoute, Router, convertToParamMap, provideRouter } from "@angular/router";
import { ROUTE_PATHS } from "@app/route_paths";
import {
  SaveAndExitDialogComponent,
  SaveAndExitDialogResult
} from "@components/shared/dialog/save-and-exit-dialog/save-and-exit-dialog.component";
import { DialogService } from "@services/dialog/dialog.service";
import { PendingChangesService } from "@services/pending-changes/pending-changes.service";
import { TokengroupService } from "@services/tokengroup/tokengroup.service";
import { MockDialogService } from "@testing/mock-services";
import { MockPendingChangesService } from "@testing/mock-services/mock-pending-changes-service";
import { MockTokengroupService } from "@testing/mock-services/mock-tokengroup-service";
import { of } from "rxjs";
import { NewTokengroupComponent } from "./new-tokengroup.component";
import { axe } from "@testing/axe";

describe("NewTokengroupComponent", () => {
  let component: NewTokengroupComponent;
  let fixture: ComponentFixture<NewTokengroupComponent>;
  let tokengroupServiceMock: MockTokengroupService;
  let router: Router;
  let pendingChangesService: MockPendingChangesService;
  let dialogService: MockDialogService;

  beforeEach(async () => {
    await TestBed.configureTestingModule({
      imports: [NewTokengroupComponent],
      providers: [
        provideHttpClient(),
        provideHttpClientTesting(),
        provideRouter([]),
        { provide: ActivatedRoute, useValue: { paramMap: of(convertToParamMap({})) } },
        { provide: TokengroupService, useClass: MockTokengroupService },
        { provide: PendingChangesService, useClass: MockPendingChangesService },
        { provide: DialogService, useClass: MockDialogService }
      ]
    }).compileComponents();

    tokengroupServiceMock = TestBed.inject(TokengroupService) as unknown as MockTokengroupService;
    pendingChangesService = TestBed.inject(PendingChangesService) as unknown as MockPendingChangesService;
    dialogService = TestBed.inject(DialogService) as unknown as MockDialogService;
    router = TestBed.inject(Router);
    jest.spyOn(router, "navigateByUrl").mockResolvedValue(true);

    fixture = TestBed.createComponent(NewTokengroupComponent);
    component = fixture.componentInstance;
    fixture.detectChanges();
  });

  it("should create", () => {
    expect(component).toBeTruthy();
  });

  it("should initialize form for create mode", () => {
    expect(component.isEditMode()).toBe(false);
    expect(component.tokengroupModel().groupname).toBe("");
  });

  it("keeps Save enabled on a new token group and focuses the identifier on click", async () => {
    const saveButton = fixture.nativeElement.querySelector(".action-button-primary") as HTMLButtonElement;
    expect(saveButton.disabled).toBe(false);

    saveButton.click();
    fixture.detectChanges();
    await fixture.whenStable();
    fixture.detectChanges();
    await fixture.whenStable();

    expect(tokengroupServiceMock.postTokengroup).not.toHaveBeenCalled();
    expect(document.activeElement).toBe(fixture.nativeElement.querySelector('input[placeholder="myNewGroup"]'));
  });

  it("should call save when form is valid", async () => {
    component.tokengroupModel.update((m) => ({
      ...m,
      groupname: "test",
      description: "desc"
    }));

    const success = await component.save();

    expect(success).toBe(true);
    expect(tokengroupServiceMock.postTokengroup).toHaveBeenCalled();
    expect(router.navigateByUrl).toHaveBeenCalledWith(ROUTE_PATHS.EXTERNAL_SERVICES_TOKENGROUPS);
  });

  it("should handle error on save", async () => {
    component.tokengroupModel.update((m) => ({
      ...m,
      groupname: "test",
      description: "desc"
    }));
    tokengroupServiceMock.postTokengroup = jest.fn().mockRejectedValue(new Error("Save failed"));
    // Clear any previous calls to close from setup

    const success = await component.save();

    expect(success).toBe(false);
    expect(tokengroupServiceMock.postTokengroup).toHaveBeenCalled();
    expect(router.navigateByUrl).not.toHaveBeenCalled();
  });

  describe("identifier field", () => {
    const identifierInput = () => fixture.nativeElement.querySelector("input") as HTMLInputElement;
    const type = async (value: string) => {
      identifierInput().value = value;
      identifierInput().dispatchEvent(new Event("input"));
      fixture.detectChanges();
      await fixture.whenStable();
      fixture.detectChanges();
    };

    it("reports required, then the invalid characters, once the field is touched", async () => {
      await type("bad name");
      expect(
        component.tokengroupForm
          .groupname()
          .errors()
          .map((e) => e.kind)
      ).toEqual(["pattern"]);
      identifierInput().dispatchEvent(new Event("blur"));
      fixture.detectChanges();
      expect(fixture.nativeElement.textContent).toContain("invalid characters");

      await type("");
      identifierInput().dispatchEvent(new Event("blur"));
      fixture.detectChanges();
      expect(
        component.tokengroupForm
          .groupname()
          .errors()
          .map((e) => e.kind)
      ).toEqual(["required"]);
      expect(fixture.nativeElement.textContent).toContain("is required");
    });

    it("marks the form dirty when the clear button empties the field", async () => {
      await type("name");
      component.tokengroupForm().reset();
      expect(component.hasChanges).toBe(false);
      const clear = identifierInput().closest("app-clearable-input")!.querySelector("button") as HTMLButtonElement;
      clear.click();
      fixture.detectChanges();
      expect(component.tokengroupModel().groupname).toBe("");
      expect(component.hasChanges).toBe(true);
    });
  });

  describe("onCancel", () => {
    let mockSaveExitDialogRef: { afterClosed: jest.Mock };

    beforeEach(() => {
      mockSaveExitDialogRef = {
        afterClosed: jest.fn()
      };
      dialogService.openDialog.mockReturnValue(
        mockSaveExitDialogRef as unknown as MatDialogRef<SaveAndExitDialogComponent, SaveAndExitDialogResult>
      );
    });

    it("should close directly when there are no changes", () => {
      component.onCancel();

      expect(dialogService.openDialog).not.toHaveBeenCalled();
      expect(router.navigateByUrl).toHaveBeenCalledWith(ROUTE_PATHS.EXTERNAL_SERVICES_TOKENGROUPS);
    });

    it("should open SaveAndExitDialog when there are changes", () => {
      mockSaveExitDialogRef.afterClosed.mockReturnValue(of("discard"));
      component.tokengroupModel.update((m) => ({
        ...m,
        groupname: "test",
        description: "desc"
      }));
      component.tokengroupForm().markAsDirty();

      component.onCancel();

      expect(dialogService.openDialog).toHaveBeenCalledWith(
        expect.objectContaining({
          component: SaveAndExitDialogComponent,
          data: expect.objectContaining({
            allowSaveExit: true
          })
        })
      );
    });

    it("should close when user selects 'discard' in cancel dialog", async () => {
      mockSaveExitDialogRef.afterClosed.mockReturnValue(of("discard"));
      component.tokengroupModel.update((m) => ({
        ...m,
        groupname: "test",
        description: "desc"
      }));
      component.tokengroupForm().markAsDirty();

      component.onCancel();

      await new Promise((resolve) => setTimeout(resolve, 0));

      expect(pendingChangesService.clearAllRegistrations).toHaveBeenCalled();
      expect(router.navigateByUrl).toHaveBeenCalledWith(ROUTE_PATHS.EXTERNAL_SERVICES_TOKENGROUPS);
    });

    it("should close when user selects 'save-exit' and save succeeds", async () => {
      component.tokengroupModel.update((m) => ({
        ...m,
        groupname: "test",
        description: "desc"
      }));
      component.tokengroupForm().markAsDirty();
      mockSaveExitDialogRef.afterClosed.mockReturnValue(of("save-exit"));
      pendingChangesService.save.mockReturnValue(Promise.resolve(true));

      component.onCancel();

      await new Promise((resolve) => setTimeout(resolve, 0));

      expect(pendingChangesService.clearAllRegistrations).toHaveBeenCalled();
      expect(router.navigateByUrl).toHaveBeenCalledWith(ROUTE_PATHS.EXTERNAL_SERVICES_TOKENGROUPS);
    });

    it("should NOT close when user selects 'save-exit' but save fails", async () => {
      component.tokengroupModel.update((m) => ({
        ...m,
        groupname: "test",
        description: "desc"
      }));
      component.tokengroupForm().markAsDirty();
      tokengroupServiceMock.postTokengroup = jest.fn().mockRejectedValue(new Error("Save failed"));
      mockSaveExitDialogRef.afterClosed.mockReturnValue(of("save-exit"));
      pendingChangesService.save.mockReturnValue(Promise.resolve(false));

      component.onCancel();

      await new Promise((resolve) => setTimeout(resolve, 0));

      expect(pendingChangesService.clearAllRegistrations).not.toHaveBeenCalled();
      expect(router.navigateByUrl).not.toHaveBeenCalled();
    });

    it("should do nothing when user selects 'save-exit' but canSave is false", async () => {
      component.tokengroupModel.update((m) => ({ ...m, groupname: "" }));
      component.tokengroupForm().markAsDirty();
      mockSaveExitDialogRef.afterClosed.mockReturnValue(of("save-exit"));

      component.onCancel();

      await new Promise((resolve) => setTimeout(resolve, 0));

      expect(pendingChangesService.save).not.toHaveBeenCalled();
      expect(pendingChangesService.clearAllRegistrations).not.toHaveBeenCalled();
      expect(router.navigateByUrl).not.toHaveBeenCalled();
    });

    it("should do nothing when user closes dialog without selecting an option", async () => {
      mockSaveExitDialogRef.afterClosed.mockReturnValue(of(undefined));
      component.tokengroupModel.update((m) => ({
        ...m,
        groupname: "test",
        description: "desc"
      }));
      component.tokengroupForm().markAsDirty();

      component.onCancel();

      await new Promise((resolve) => setTimeout(resolve, 0));

      expect(pendingChangesService.clearAllRegistrations).not.toHaveBeenCalled();
      expect(router.navigateByUrl).not.toHaveBeenCalled();
    });
  });

  describe("deleteTokengroup", () => {
    let dialog: MockDialogService;
    let pending: MockPendingChangesService;
    let service: MockTokengroupService;
    let navigateSpy: jest.SpyInstance;

    beforeEach(() => {
      dialog = TestBed.inject(DialogService) as unknown as MockDialogService;
      pending = TestBed.inject(PendingChangesService) as unknown as MockPendingChangesService;
      service = TestBed.inject(TokengroupService) as unknown as MockTokengroupService;
      navigateSpy = jest.spyOn(TestBed.inject(Router), "navigateByUrl").mockResolvedValue(true);
      component["editGroupName"] = "tokengroup";
    });

    it("does nothing without an identifier", async () => {
      component["editGroupName"] = null;
      await component.deleteTokengroup();
      expect(dialog.confirmDelete).not.toHaveBeenCalled();
      expect(service.deleteTokengroup).not.toHaveBeenCalled();
    });

    it("does not delete when the confirmation is cancelled", async () => {
      dialog.confirmDelete.mockResolvedValue(false);
      await component.deleteTokengroup();
      expect(service.deleteTokengroup).not.toHaveBeenCalled();
      expect(navigateSpy).not.toHaveBeenCalled();
    });

    it("deletes after confirmation and navigates back to the list", async () => {
      await component.deleteTokengroup();
      expect(dialog.confirmDelete).toHaveBeenCalledWith(expect.objectContaining({ items: ["tokengroup"] }));
      expect(service.deleteTokengroup).toHaveBeenCalledWith("tokengroup");
      expect(pending.clearAllRegistrations).toHaveBeenCalled();
      expect(navigateSpy).toHaveBeenCalledWith(ROUTE_PATHS.EXTERNAL_SERVICES_TOKENGROUPS);
    });

    it("stays on the page when the deletion fails", async () => {
      service.deleteTokengroup.mockRejectedValue(new Error("delete failed"));
      await component.deleteTokengroup();
      expect(pending.clearAllRegistrations).not.toHaveBeenCalled();
      expect(navigateSpy).not.toHaveBeenCalled();
    });
  });

  it("passes the axe accessibility checks", async () => {
    fixture.detectChanges();

    expect(await axe(fixture.nativeElement)).toHaveNoViolations();
  });
});
