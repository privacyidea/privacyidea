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
import { signal } from "@angular/core";
import { ComponentFixture, TestBed } from "@angular/core/testing";
import { ActivatedRoute, ParamMap, Router, convertToParamMap, provideRouter } from "@angular/router";
import { ROUTE_PATHS } from "@app/route_paths";
import {
  SaveAndExitDialogComponent
} from "@components/shared/dialog/save-and-exit-dialog/save-and-exit-dialog.component";
import { AuthData, AuthService } from "@services/auth/auth.service";
import { DialogService } from "@services/dialog/dialog.service";
import { PendingChangesService } from "@services/pending-changes/pending-changes.service";
import { PrivacyideaServer, PrivacyideaServerService } from "@services/privacyidea-server/privacyidea-server.service";
import {
  MockAuthService,
  MockDialogService,
  MockPendingChangesService,
  MockPrivacyideaServerService
} from "@testing/mock-services";
import { BehaviorSubject, of } from "rxjs";
import { NewPrivacyideaServerComponent } from "./new-privacyidea-server.component";
import { axe } from "@testing/axe";

const flush = async (fixture: ComponentFixture<unknown>) => {
  fixture.detectChanges();
  await fixture.whenStable();
  fixture.detectChanges();
};

const certificateCheckbox = (fixture: ComponentFixture<unknown>): HTMLInputElement =>
  fixture.nativeElement.querySelector("mat-checkbox input") as HTMLInputElement;

const saveButton = (fixture: ComponentFixture<unknown>): HTMLButtonElement =>
  fixture.nativeElement.querySelector("button.action-button-primary") as HTMLButtonElement;

describe("NewPrivacyideaServerComponent", () => {
  let component: NewPrivacyideaServerComponent;
  let fixture: ComponentFixture<NewPrivacyideaServerComponent>;
  let privacyideaServerServiceMock: MockPrivacyideaServerService;
  let dialogServiceMock: MockDialogService;
  let router: Router;
  let paramMapSubject: BehaviorSubject<ParamMap>;

  beforeEach(async () => {
    paramMapSubject = new BehaviorSubject(convertToParamMap({}));

    await TestBed.configureTestingModule({
      imports: [NewPrivacyideaServerComponent],
      providers: [
        provideHttpClient(),
        provideHttpClientTesting(),
        provideRouter([]),
        { provide: PrivacyideaServerService, useClass: MockPrivacyideaServerService },
        { provide: AuthService, useClass: MockAuthService },
        { provide: DialogService, useClass: MockDialogService },
        { provide: PendingChangesService, useClass: MockPendingChangesService },
        { provide: ActivatedRoute, useValue: { paramMap: paramMapSubject.asObservable() } }
      ]
    }).compileComponents();

    const authService = TestBed.inject(AuthService) as unknown as MockAuthService;
    authService.authData.set({ ...(authService.authData() ?? ({} as AuthData)), rights: ["privacyideaserver_write"] });
    privacyideaServerServiceMock = TestBed.inject(PrivacyideaServerService) as unknown as MockPrivacyideaServerService;
    router = TestBed.inject(Router);

    fixture = TestBed.createComponent(NewPrivacyideaServerComponent);
    dialogServiceMock = TestBed.inject(DialogService) as unknown as MockDialogService;
    component = fixture.componentInstance;
    fixture.detectChanges();
  });

  it("should create", () => {
    expect(component).toBeTruthy();
  });

  it("should initialize form for create mode", () => {
    expect(component.isEditMode()).toBe(false);
    expect(component.privacyideaModel().identifier).toBe("");
  });

  it("keeps Save enabled on a new server and focuses the first required field on click", async () => {
    const button = saveButton(fixture);
    expect(button.disabled).toBe(false);

    button.click();
    fixture.detectChanges();
    await fixture.whenStable();
    fixture.detectChanges();
    await fixture.whenStable();

    expect(privacyideaServerServiceMock.postPrivacyideaServer).not.toHaveBeenCalled();
    expect(document.activeElement).toBe(
      fixture.nativeElement.querySelector('input[placeholder="myRemotePrivacyIDEAServer"]')
    );
  });

  it("keeps Test enabled on an invalid server, sends no test request and focuses the first required field", async () => {
    const testButton = Array.from<HTMLButtonElement>(fixture.nativeElement.querySelectorAll("button")).find((b) =>
      b.textContent?.includes("Send Test Request")
    )!;
    expect(testButton.disabled).toBe(false);

    testButton.click();
    fixture.detectChanges();
    await fixture.whenStable();
    fixture.detectChanges();
    await fixture.whenStable();

    expect(privacyideaServerServiceMock.testPrivacyideaServer).not.toHaveBeenCalled();
    expect(document.activeElement).toBe(
      fixture.nativeElement.querySelector('input[placeholder="myRemotePrivacyIDEAServer"]')
    );
  });

  it("should initialize form for edit mode", () => {
    privacyideaServerServiceMock.remoteServerOptions = signal([
      { identifier: "test", id: "test", name: "test", url: "http://test", tls: true }
    ]);

    paramMapSubject.next(convertToParamMap({ identifier: "test" }));

    fixture.destroy();
    fixture = TestBed.createComponent(NewPrivacyideaServerComponent);
    component = fixture.componentInstance;
    fixture.detectChanges();

    expect(component.isEditMode()).toBe(true);
    expect(component.privacyideaModel().identifier).toBe("test");
    expect(component.privacyideaForm.identifier().disabled()).toBe(true);
  });

  it("should be invalid when required fields are missing", () => {
    component.privacyideaModel.update((m) => ({ ...m, identifier: "", url: "" }));
    expect(component.privacyideaForm().valid()).toBe(false);
  });

  it.each(["test_request", ".", ".."])("rejects the reserved identifier %p", (identifier) => {
    component.privacyideaModel.update((m) => ({ ...m, identifier, url: "http://test" }));
    expect(
      component.privacyideaForm
        .identifier()
        .errors()
        .some((e) => e.kind === "reservedName")
    ).toBe(true);
    expect(component.privacyideaForm().valid()).toBe(false);
    expect(component.canSave).toBe(false);
  });

  it("should call save when form is valid", async () => {
    const navigateSpy = jest.spyOn(router, "navigateByUrl").mockResolvedValue(true);
    component.privacyideaModel.update((m) => ({ ...m, identifier: "test", url: "http://test" }));
    const success = await component.save();
    expect(success).toBe(true);
    expect(privacyideaServerServiceMock.postPrivacyideaServer).toHaveBeenCalled();
    expect(navigateSpy).toHaveBeenCalledWith(ROUTE_PATHS.EXTERNAL_SERVICES_PRIVACYIDEA);
  });

  it("save should return false on error", async () => {
    component.privacyideaModel.update((m) => ({ ...m, identifier: "test", url: "http://test" }));
    privacyideaServerServiceMock.postPrivacyideaServer = jest.fn().mockRejectedValue(new Error("post-failed"));

    const success = await component.save();
    expect(success).toBe(false);
    expect(privacyideaServerServiceMock.postPrivacyideaServer).toHaveBeenCalled();
  });

  it("should call test when form is valid", async () => {
    component.privacyideaModel.update((m) => ({ ...m, identifier: "test", url: "http://test" }));
    component.test();
    expect(privacyideaServerServiceMock.testPrivacyideaServer).toHaveBeenCalled();
  });

  it("should navigate back on cancel without changes", () => {
    const navigateSpy = jest.spyOn(router, "navigateByUrl").mockResolvedValue(true);
    component.onCancel();
    expect(navigateSpy).toHaveBeenCalledWith(ROUTE_PATHS.EXTERNAL_SERVICES_PRIVACYIDEA);
  });

  it("should show confirmation dialog on cancel with changes", () => {
    component.privacyideaForm.description().markAsDirty();
    component.onCancel();
    expect(dialogServiceMock.openDialog).toHaveBeenCalled();
  });

  it("save should return false when form is invalid", async () => {
    component.privacyideaModel.update((m) => ({ ...m, identifier: "", url: "" }));
    const result = await component.save();
    expect(result).toBe(false);
    expect(privacyideaServerServiceMock.postPrivacyideaServer).not.toHaveBeenCalled();
  });

  it("test should not call service when form is invalid", () => {
    component.privacyideaModel.update((m) => ({ ...m, identifier: "", url: "" }));
    component.test();
    expect(privacyideaServerServiceMock.testPrivacyideaServer).not.toHaveBeenCalled();
    expect(component.isTesting()).toBe(false);
  });

  it("test should set isTesting flag while waiting and reset on completion", async () => {
    component.privacyideaModel.update((m) => ({ ...m, identifier: "t", url: "http://t" }));
    let resolveFn: (value: boolean) => void;
    privacyideaServerServiceMock.testPrivacyideaServer = jest.fn(
      () => new Promise<boolean>((resolve) => (resolveFn = resolve))
    );
    component.test();
    expect(component.isTesting()).toBe(true);
    resolveFn!(true);
    await Promise.resolve();
    await Promise.resolve();
    expect(component.isTesting()).toBe(false);
  });

  describe("onCancel dialog handling", () => {
    let mockDialogRef: { afterClosed: jest.Mock };

    beforeEach(() => {
      mockDialogRef = { afterClosed: jest.fn() };
      dialogServiceMock.openDialog.mockReturnValue(mockDialogRef);
      jest.spyOn(router, "navigateByUrl").mockResolvedValue(true);
    });

    it("should open SaveAndExit dialog when there are changes", async () => {
      mockDialogRef.afterClosed.mockReturnValue(of(undefined));
      certificateCheckbox(fixture).click();
      await flush(fixture);
      component.onCancel();
      expect(dialogServiceMock.openDialog).toHaveBeenCalledWith(
        expect.objectContaining({ component: SaveAndExitDialogComponent })
      );
    });

    it("should navigate after 'discard'", async () => {
      mockDialogRef.afterClosed.mockReturnValue(of("discard"));
      component.privacyideaForm.description().markAsDirty();
      component.onCancel();
      await new Promise((r) => setTimeout(r, 0));
      expect(router.navigateByUrl).toHaveBeenCalledWith(ROUTE_PATHS.EXTERNAL_SERVICES_PRIVACYIDEA);
    });

    it("should save and navigate when 'save-exit' selected and save succeeds", async () => {
      mockDialogRef.afterClosed.mockReturnValue(of("save-exit"));
      const pcs = TestBed.inject(PendingChangesService) as unknown as MockPendingChangesService;
      pcs.save = jest.fn().mockReturnValue(Promise.resolve(true));
      component.privacyideaModel.update((m) => ({ ...m, identifier: "x", url: "http://x" }));
      component.privacyideaForm.description().markAsDirty();
      component.onCancel();
      await new Promise((r) => setTimeout(r, 0));
      expect(pcs.save).toHaveBeenCalled();
    });

    it("should not navigate when 'save-exit' but canSave is false", async () => {
      mockDialogRef.afterClosed.mockReturnValue(of("save-exit"));
      const pcs = TestBed.inject(PendingChangesService) as unknown as MockPendingChangesService;
      pcs.save = jest.fn();
      component.privacyideaModel.update((m) => ({ ...m, identifier: "", url: "" }));
      component.privacyideaForm.description().markAsDirty();
      component.onCancel();
      await new Promise((r) => setTimeout(r, 0));
      expect(pcs.save).not.toHaveBeenCalled();
    });
  });

  describe("deleteServer", () => {
    let dialog: MockDialogService;
    let pending: MockPendingChangesService;
    let service: MockPrivacyideaServerService;
    let navigateSpy: jest.SpyInstance;

    beforeEach(() => {
      dialog = TestBed.inject(DialogService) as unknown as MockDialogService;
      pending = TestBed.inject(PendingChangesService) as unknown as MockPendingChangesService;
      service = TestBed.inject(PrivacyideaServerService) as unknown as MockPrivacyideaServerService;
      navigateSpy = jest.spyOn(TestBed.inject(Router), "navigateByUrl").mockResolvedValue(true);
      component["editIdentifier"] = "pi-server";
    });

    it("does nothing without an identifier", async () => {
      component["editIdentifier"] = null;
      await component.deleteServer();
      expect(dialog.confirmDelete).not.toHaveBeenCalled();
      expect(service.deletePrivacyideaServer).not.toHaveBeenCalled();
    });

    it("does not delete when the confirmation is cancelled", async () => {
      dialog.confirmDelete.mockResolvedValue(false);
      await component.deleteServer();
      expect(service.deletePrivacyideaServer).not.toHaveBeenCalled();
      expect(navigateSpy).not.toHaveBeenCalled();
    });

    it("deletes after confirmation and navigates back to the list", async () => {
      await component.deleteServer();
      expect(dialog.confirmDelete).toHaveBeenCalledWith(expect.objectContaining({ items: ["pi-server"] }));
      expect(service.deletePrivacyideaServer).toHaveBeenCalledWith("pi-server");
      expect(pending.clearAllRegistrations).toHaveBeenCalled();
      expect(navigateSpy).toHaveBeenCalledWith(ROUTE_PATHS.EXTERNAL_SERVICES_PRIVACYIDEA);
    });

    it("stays on the page when the deletion fails", async () => {
      service.deletePrivacyideaServer.mockRejectedValue(new Error("delete failed"));
      await component.deleteServer();
      expect(pending.clearAllRegistrations).not.toHaveBeenCalled();
      expect(navigateSpy).not.toHaveBeenCalled();
    });
  });

  it("passes the axe accessibility checks", async () => {
    fixture.detectChanges();

    expect(await axe(fixture.nativeElement)).toHaveNoViolations();
  });
});

describe("NewPrivacyideaServerComponent bound controls", () => {
  let component: NewPrivacyideaServerComponent;
  let fixture: ComponentFixture<NewPrivacyideaServerComponent>;
  let serviceMock: MockPrivacyideaServerService;

  const existing: PrivacyideaServer = {
    id: "1",
    name: "pi-1",
    identifier: "pi-1",
    url: "https://pi.example.com",
    tls: true,
    description: ""
  };

  beforeEach(async () => {
    await TestBed.configureTestingModule({
      imports: [NewPrivacyideaServerComponent],
      providers: [
        provideHttpClient(),
        provideHttpClientTesting(),
        provideRouter([]),
        { provide: PrivacyideaServerService, useClass: MockPrivacyideaServerService },
        { provide: AuthService, useClass: MockAuthService },
        { provide: DialogService, useClass: MockDialogService },
        { provide: PendingChangesService, useClass: MockPendingChangesService },
        { provide: ActivatedRoute, useValue: { paramMap: of(convertToParamMap({ identifier: "pi-1" })) } }
      ]
    }).compileComponents();
    serviceMock = TestBed.inject(PrivacyideaServerService) as unknown as MockPrivacyideaServerService;
    serviceMock.remoteServerOptions.set([existing]);
    fixture = TestBed.createComponent(NewPrivacyideaServerComponent);
    component = fixture.componentInstance;
    await flush(fixture);
  });

  it("keeps Save disabled while nothing changed", () => {
    expect(component.hasChanges).toBe(false);
    expect(saveButton(fixture).disabled).toBe(true);
  });

  it("writes the certificate checkbox to the model and marks the form dirty", async () => {
    expect(certificateCheckbox(fixture).checked).toBe(true);
    certificateCheckbox(fixture).click();
    await flush(fixture);
    expect(component.privacyideaModel().tls).toBe(false);
    expect(component.privacyideaForm.tls().dirty()).toBe(true);
    expect(component.hasChanges).toBe(true);
  });

  it("enables Save when only the certificate checkbox changed", async () => {
    certificateCheckbox(fixture).click();
    await flush(fixture);
    expect(component.privacyideaForm().valid()).toBe(true);
    expect(saveButton(fixture).disabled).toBe(false);
  });

  it("shows a model change in the checkbox", async () => {
    component.privacyideaModel.update((m) => ({ ...m, tls: false }));
    await flush(fixture);
    expect(certificateCheckbox(fixture).checked).toBe(false);
  });

  it("keeps the checkbox edit when the server list is reloaded", async () => {
    certificateCheckbox(fixture).click();
    await flush(fixture);

    serviceMock.remoteServerOptions.set([{ ...existing, tls: true, url: "https://other.example.com" }]);
    await flush(fixture);

    expect(component.privacyideaModel().tls).toBe(false);
    expect(component.privacyideaModel().url).toBe("https://pi.example.com");
  });

  it("re-initializes from a reloaded list while the form is pristine", async () => {
    serviceMock.remoteServerOptions.set([{ ...existing, url: "https://other.example.com" }]);
    await flush(fixture);
    expect(component.privacyideaModel().url).toBe("https://other.example.com");
    expect(component.hasChanges).toBe(false);
  });

  it("marks the form dirty when a clear button empties a field and keeps Save clickable", async () => {
    const clear = fixture.nativeElement
      .querySelector('input[placeholder="https://pi17.example.com/"]')
      .closest("app-clearable-input")
      .querySelector("button") as HTMLButtonElement;
    clear.click();
    await flush(fixture);
    expect(component.privacyideaModel().url).toBe("");
    expect(component.privacyideaForm.url().dirty()).toBe(true);
    expect(component.privacyideaForm().valid()).toBe(false);
    expect(saveButton(fixture).disabled).toBe(false);
  });
});
