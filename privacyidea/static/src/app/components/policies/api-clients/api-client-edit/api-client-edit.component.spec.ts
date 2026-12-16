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
import { By } from "@angular/platform-browser";
import { MatSelect } from "@angular/material/select";
import { MatDialogRef } from "@angular/material/dialog";
import { ActivatedRoute, convertToParamMap, provideRouter, Router } from "@angular/router";
import { ROUTE_PATHS } from "@app/route_paths";
import {
  SaveAndExitDialogComponent,
  SaveAndExitDialogResult
} from "@components/shared/dialog/save-and-exit-dialog/save-and-exit-dialog.component";
import { ApiClientService } from "@services/api-client/api-client.service";
import { AuthService } from "@services/auth/auth.service";
import { ContentService } from "@services/content/content.service";
import { DialogService } from "@services/dialog/dialog.service";
import { IntegrationsService } from "@services/integrations/integrations.service";
import { PendingChangesService } from "@services/pending-changes/pending-changes.service";
import { RealmService } from "@services/realm/realm.service";
import { TableUtilsService } from "@services/table-utils/table-utils.service";
import {
  MockApiClientService,
  MockAuthService,
  MockContentService,
  MockDialogService,
  MockIntegrationsService,
  MockRealmService,
  MockTableUtilsService
} from "@testing/mock-services";
import { MockMatDialogRef } from "@testing/mock-mat-dialog-ref";
import { MockPendingChangesService } from "@testing/mock-services/mock-pending-changes-service";
import { touchAll } from "@utils/form-state.utils";
import { of, Subject } from "rxjs";
import { ApiClientEditComponent } from "./api-client-edit.component";
import { axe } from "@testing/axe";

describe("ApiClientEditComponent", () => {
  let component: ApiClientEditComponent;
  let fixture: ComponentFixture<ApiClientEditComponent>;
  let apiClientServiceMock: MockApiClientService;
  let router: Router;
  let pendingChangesService: MockPendingChangesService;
  let dialogService: MockDialogService;

  async function setup(paramMap: Record<string, string> = {}) {
    await TestBed.configureTestingModule({
      imports: [ApiClientEditComponent],
      providers: [
        provideHttpClient(),
        provideHttpClientTesting(),
        provideRouter([]),
        {
          provide: ActivatedRoute,
          useValue: { paramMap: of(convertToParamMap(paramMap)) }
        },
        { provide: ApiClientService, useClass: MockApiClientService },
        { provide: AuthService, useClass: MockAuthService },
        { provide: IntegrationsService, useClass: MockIntegrationsService },
        { provide: PendingChangesService, useClass: MockPendingChangesService },
        { provide: DialogService, useClass: MockDialogService },
        { provide: TableUtilsService, useClass: MockTableUtilsService }
      ]
    }).compileComponents();

    apiClientServiceMock = TestBed.inject(ApiClientService) as unknown as MockApiClientService;
    pendingChangesService = TestBed.inject(PendingChangesService) as unknown as MockPendingChangesService;
    dialogService = TestBed.inject(DialogService) as unknown as MockDialogService;
    router = TestBed.inject(Router);
    jest.spyOn(router, "navigateByUrl").mockResolvedValue(true);

    fixture = TestBed.createComponent(ApiClientEditComponent);
    component = fixture.componentInstance;
    fixture.detectChanges();
  }

  async function setupEditMode(rights?: string[]) {
    apiClientServiceMock = new MockApiClientService();
    apiClientServiceMock.apiClients.set([
      {
        id: "abc",
        display_name: "Existing Client",
        client_type: "keycloak",
        key_id: "key1",
        status: "active",
        created_at: "2026-01-01T00:00:00Z",
        last_used_at: null
      }
    ]);

    await TestBed.configureTestingModule({
      imports: [ApiClientEditComponent],
      providers: [
        provideHttpClient(),
        provideHttpClientTesting(),
        provideRouter([]),
        {
          provide: ActivatedRoute,
          useValue: { paramMap: of(convertToParamMap({ id: "abc" })) }
        },
        { provide: ApiClientService, useValue: apiClientServiceMock },
        { provide: AuthService, useClass: MockAuthService },
        { provide: ContentService, useClass: MockContentService },
        { provide: IntegrationsService, useClass: MockIntegrationsService },
        { provide: PendingChangesService, useClass: MockPendingChangesService },
        { provide: DialogService, useClass: MockDialogService },
        { provide: TableUtilsService, useClass: MockTableUtilsService },
        { provide: RealmService, useClass: MockRealmService }
      ]
    }).compileComponents();

    pendingChangesService = TestBed.inject(PendingChangesService) as unknown as MockPendingChangesService;
    dialogService = TestBed.inject(DialogService) as unknown as MockDialogService;
    router = TestBed.inject(Router);
    jest.spyOn(router, "navigateByUrl").mockResolvedValue(true);

    if (rights) {
      const authServiceMock = TestBed.inject(AuthService) as unknown as MockAuthService;
      authServiceMock.authData.set({ ...MockAuthService.MOCK_AUTH_DATA, rights });
    }

    fixture = TestBed.createComponent(ApiClientEditComponent);
    component = fixture.componentInstance;
    fixture.detectChanges();
  }

  it("should create in create mode and dismiss any issued key", async () => {
    await setup();
    expect(component).toBeTruthy();
    expect(component.isEditMode()).toBe(false);
    expect(component.apiClientModel().display_name).toBe("");
    expect(apiClientServiceMock.dismissIssuedKey).toHaveBeenCalled();
  });

  it("should dismiss a lingering issued key again when the router reuses this instance for a different client", async () => {
    // The router can reuse this component instance across a same-route id change
    // (e.g. navigating directly from one client's detail page to another's), so a
    // plaintext key just issued for the previous client must not linger.
    const paramMap$ = new Subject<ReturnType<typeof convertToParamMap>>();
    await TestBed.configureTestingModule({
      imports: [ApiClientEditComponent],
      providers: [
        provideHttpClient(),
        provideHttpClientTesting(),
        provideRouter([]),
        { provide: ActivatedRoute, useValue: { paramMap: paramMap$ } },
        { provide: ApiClientService, useClass: MockApiClientService },
        { provide: AuthService, useClass: MockAuthService },
        { provide: IntegrationsService, useClass: MockIntegrationsService },
        { provide: PendingChangesService, useClass: MockPendingChangesService },
        { provide: DialogService, useClass: MockDialogService },
        { provide: TableUtilsService, useClass: MockTableUtilsService }
      ]
    }).compileComponents();
    apiClientServiceMock = TestBed.inject(ApiClientService) as unknown as MockApiClientService;
    fixture = TestBed.createComponent(ApiClientEditComponent);
    fixture.detectChanges();

    paramMap$.next(convertToParamMap({ id: "client-a" }));
    (apiClientServiceMock.dismissIssuedKey as jest.Mock).mockClear();

    paramMap$.next(convertToParamMap({ id: "client-b" }));

    expect(apiClientServiceMock.dismissIssuedKey).toHaveBeenCalled();
  });

  it("keeps Save enabled on a new client and shows the required errors on click", async () => {
    await setup();
    (TestBed.inject(AuthService) as unknown as MockAuthService).authData.set({
      ...MockAuthService.MOCK_AUTH_DATA,
      rights: ["api_client_add"]
    });
    fixture.detectChanges();
    const saveButton = Array.from<HTMLButtonElement>(fixture.nativeElement.querySelectorAll("button")).find((b) =>
      b.textContent?.includes("Save")
    )!;
    expect(saveButton.disabled).toBe(false);

    saveButton.click();
    await fixture.whenStable();
    fixture.detectChanges();
    await fixture.whenStable();

    const input: HTMLInputElement = fixture.nativeElement.querySelector("mat-form-field input");
    expect(fixture.nativeElement.querySelector("mat-error")?.textContent).toContain("Display name is required.");
    expect(document.activeElement).toBe(input);
    expect(apiClientServiceMock.createClient).not.toHaveBeenCalled();
  });

  it("should call createClient when saving a new client", async () => {
    await setup();
    component.apiClientModel.update((m) => ({ ...m, display_name: "My Client", client_type: "keycloak" }));

    const success = await component.save();

    expect(success).toBe(true);
    expect(apiClientServiceMock.createClient).toHaveBeenCalledWith("My Client", "keycloak");
    expect(router.navigateByUrl).toHaveBeenCalledWith(ROUTE_PATHS.POLICIES_API_CLIENTS);
  });

  it("should keep on page if create fails", async () => {
    await setup();
    component.apiClientModel.update((m) => ({ ...m, display_name: "My Client", client_type: "keycloak" }));
    apiClientServiceMock.createClient = jest.fn().mockRejectedValue(new Error("Save failed"));

    const success = await component.save();

    expect(success).toBe(false);
    expect(router.navigateByUrl).not.toHaveBeenCalled();
  });

  it("titles the edit page with the client name after a colon", async () => {
    await setupEditMode();
    fixture.detectChanges();

    const title: HTMLElement = fixture.nativeElement.querySelector("h3");
    expect(title.textContent?.trim()).toBe("Edit API Client: Existing Client");
    expect(title.querySelector(".h3-color")?.textContent).toBe("Existing Client");
  });

  it("should load the existing client and call updateClient in edit mode", async () => {
    await setupEditMode();

    expect(component.isEditMode()).toBe(true);
    expect(component.apiClientModel().display_name).toBe("Existing Client");

    component.apiClientModel.update((m) => ({ ...m, display_name: "Renamed", status: "suspended" }));
    const success = await component.save();

    expect(success).toBe(true);
    expect(apiClientServiceMock.updateClient).toHaveBeenCalledWith("abc", {
      display_name: "Renamed",
      status: "suspended"
    });
    expect(router.navigateByUrl).toHaveBeenCalledWith(ROUTE_PATHS.POLICIES_API_CLIENTS);
  });

  it("should not let a list-only admin edit the display name", async () => {
    // Regression: only the Save button was gated, so this admin could dirty the form and
    // then be offered "Save & exit", which ends in a 403 from the backend.
    await setupEditMode(["api_client_list"]);

    expect(component.canEditFields()).toBe(false);
    expect(component.apiClientForm.display_name().disabled()).toBe(true);
  });

  it("should let an admin with the edit right edit the display name", async () => {
    await setupEditMode(["api_client_list", "api_client_edit"]);

    expect(component.canEditFields()).toBe(true);
    expect(component.apiClientForm.display_name().disabled()).toBe(false);
  });

  it("should fill the form once the client list arrives late", async () => {
    // The list is usually already loaded, but a direct URL hit reaches this page first.
    apiClientServiceMock = new MockApiClientService();
    apiClientServiceMock.apiClients.set([]);

    await TestBed.configureTestingModule({
      imports: [ApiClientEditComponent],
      providers: [
        provideHttpClient(),
        provideHttpClientTesting(),
        provideRouter([]),
        { provide: ActivatedRoute, useValue: { paramMap: of(convertToParamMap({ id: "abc" })) } },
        { provide: ApiClientService, useValue: apiClientServiceMock },
        { provide: AuthService, useClass: MockAuthService },
        { provide: ContentService, useClass: MockContentService },
        { provide: IntegrationsService, useClass: MockIntegrationsService },
        { provide: PendingChangesService, useClass: MockPendingChangesService },
        { provide: DialogService, useClass: MockDialogService },
        { provide: TableUtilsService, useClass: MockTableUtilsService },
        { provide: RealmService, useClass: MockRealmService }
      ]
    }).compileComponents();

    fixture = TestBed.createComponent(ApiClientEditComponent);
    component = fixture.componentInstance;
    fixture.detectChanges();

    expect(component.apiClientModel().display_name).toBe("");

    apiClientServiceMock.apiClients.set([
      {
        id: "abc",
        display_name: "Arrived Late",
        client_type: "keycloak",
        key_id: "key1",
        status: "active",
        created_at: "2026-01-01T00:00:00Z",
        last_used_at: null
      }
    ]);
    fixture.detectChanges();

    expect(component.apiClientModel().display_name).toBe("Arrived Late");
  });

  it("should not discard typed changes when the list reloads with unchanged values", async () => {
    // The old effect guarded this with a dirty check; the model is now keyed on the
    // record's values, so an identical reload does not recompute at all.
    await setupEditMode();
    component.apiClientModel.update((model) => ({ ...model, display_name: "Typed By Admin" }));

    apiClientServiceMock.apiClients.update((clients) => clients.map((client) => ({ ...client })));
    fixture.detectChanges();

    expect(component.apiClientModel().display_name).toBe("Typed By Admin");
  });

  describe("form fields", () => {
    const nativeElement = (): HTMLElement => fixture.nativeElement;
    const allowAdding = () => {
      const authServiceMock = TestBed.inject(AuthService) as unknown as MockAuthService;
      authServiceMock.authData.set({ ...MockAuthService.MOCK_AUTH_DATA, rights: ["api_client_add"] });
      fixture.detectChanges();
    };
    const clientTypeSelect = () => fixture.debugElement.query(By.directive(MatSelect)).componentInstance as MatSelect;

    it("should write a picked client type to the model and mark the field dirty", async () => {
      await setup();
      expect(component.apiClientForm.client_type().dirty()).toBe(false);

      clientTypeSelect().open();
      fixture.detectChanges();
      await fixture.whenStable();
      (document.querySelectorAll("mat-option")[0] as HTMLElement).click();
      fixture.detectChanges();

      const firstOption = (
        TestBed.inject(IntegrationsService) as unknown as MockIntegrationsService
      ).apiClientIntegrations()[0];
      expect(component.apiClientModel().client_type).toBe(firstOption.id);
      expect(component.apiClientForm.client_type().dirty()).toBe(true);
      expect(component.hasChanges).toBe(true);
    });

    it("should render the required errors after touching every field", async () => {
      await setup();
      allowAdding();
      expect(nativeElement().querySelector("mat-error")).toBeNull();

      await touchAll(component.apiClientForm);
      fixture.detectChanges();

      const errors = Array.from(nativeElement().querySelectorAll("mat-error")).map((el) => el.textContent);
      expect(errors).toHaveLength(2);
      expect(errors[0]).toContain("Display name is required");
      expect(errors[1]).toContain("Client type is required");
    });

    it("should clear the display name through the clear button and mark it dirty", async () => {
      await setup();
      allowAdding();
      component.apiClientModel.update((m) => ({ ...m, display_name: "My Client" }));
      fixture.detectChanges();

      (nativeElement().querySelector("app-clear-button button") as HTMLElement).click();
      fixture.detectChanges();

      expect(component.apiClientModel().display_name).toBe("");
      expect(component.apiClientForm.display_name().dirty()).toBe(true);
    });

    it("should show the label of the client type as a disabled read-only field in edit mode", async () => {
      await setupEditMode();
      apiClientServiceMock.apiClients.update((clients) =>
        clients.map((client) => ({ ...client, client_type: "privacyidea-keycloak" }))
      );
      fixture.detectChanges();

      expect(component.apiClientModel().client_type).toBe("privacyidea-keycloak");
      const input = nativeElement().querySelector<HTMLInputElement>("input[disabled]:not([placeholder])");
      expect(input?.value).toBe("Keycloak");
      expect(component.apiClientForm.client_type().disabled()).toBe(true);
    });
  });

  describe("rotateKey", () => {
    let confirmClosed: Subject<boolean>;

    beforeEach(async () => {
      await setupEditMode();
      confirmClosed = new Subject();
      const dialogRefMock = new MockMatDialogRef();
      dialogRefMock.afterClosed.mockReturnValue(confirmClosed);
      dialogService.openDialog.mockReturnValue(dialogRefMock);
    });

    it("should rotate the key after confirmation", () => {
      component.rotateKey();

      expect(dialogService.openDialog).toHaveBeenCalledWith(
        expect.objectContaining({
          data: expect.objectContaining({ items: ["Existing Client"] })
        })
      );
      confirmClosed.next(true);
      confirmClosed.complete();

      expect(apiClientServiceMock.rotateClient).toHaveBeenCalledWith("abc", "Existing Client");
    });

    it("should not rotate the key when the confirmation is cancelled", () => {
      component.rotateKey();
      confirmClosed.next(false);
      confirmClosed.complete();

      expect(apiClientServiceMock.rotateClient).not.toHaveBeenCalled();
    });
  });

  describe("onCancel", () => {
    let mockSaveExitDialogRef: Partial<MatDialogRef<SaveAndExitDialogComponent, SaveAndExitDialogResult>> & {
      afterClosed: jest.Mock;
    };

    beforeEach(async () => {
      await setup();
      mockSaveExitDialogRef = {
        afterClosed: jest.fn()
      };
      dialogService.openDialog.mockReturnValue(mockSaveExitDialogRef);
    });

    it("should navigate back directly when there are no changes", () => {
      component.onCancel();

      expect(dialogService.openDialog).not.toHaveBeenCalled();
      expect(router.navigateByUrl).toHaveBeenCalledWith(ROUTE_PATHS.POLICIES_API_CLIENTS);
    });

    it("should open SaveAndExitDialog when there are changes", () => {
      mockSaveExitDialogRef.afterClosed.mockReturnValue(of("discard"));
      component.apiClientModel.update((m) => ({ ...m, display_name: "test" }));
      component.apiClientForm().markAsDirty();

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

    it("should navigate back when user selects 'discard' in cancel dialog", async () => {
      mockSaveExitDialogRef.afterClosed.mockReturnValue(of("discard"));
      component.apiClientModel.update((m) => ({ ...m, display_name: "test" }));
      component.apiClientForm().markAsDirty();

      component.onCancel();

      await new Promise((resolve) => setTimeout(resolve, 0));

      expect(pendingChangesService.clearAllRegistrations).toHaveBeenCalled();
      expect(router.navigateByUrl).toHaveBeenCalledWith(ROUTE_PATHS.POLICIES_API_CLIENTS);
    });

    it("should save and navigate back when user selects 'save-exit' in cancel dialog", async () => {
      mockSaveExitDialogRef.afterClosed.mockReturnValue(of("save-exit"));
      component.apiClientModel.update((m) => ({ ...m, display_name: "test", client_type: "keycloak" }));
      component.apiClientForm().markAsDirty();

      component.onCancel();

      await new Promise((resolve) => setTimeout(resolve, 0));

      expect(pendingChangesService.save).toHaveBeenCalled();
      expect(pendingChangesService.clearAllRegistrations).toHaveBeenCalled();
      expect(router.navigateByUrl).toHaveBeenCalledWith(ROUTE_PATHS.POLICIES_API_CLIENTS);
    });

    it("should not navigate back when 'save-exit' fails to save", async () => {
      mockSaveExitDialogRef.afterClosed.mockReturnValue(of("save-exit"));
      pendingChangesService.save.mockReturnValueOnce(false);
      component.apiClientModel.update((m) => ({ ...m, display_name: "test", client_type: "keycloak" }));
      component.apiClientForm().markAsDirty();

      component.onCancel();

      await new Promise((resolve) => setTimeout(resolve, 0));

      expect(pendingChangesService.clearAllRegistrations).not.toHaveBeenCalled();
      expect(router.navigateByUrl).not.toHaveBeenCalled();
    });

    it("should not navigate back when 'save-exit' is selected on an invalid form", async () => {
      mockSaveExitDialogRef.afterClosed.mockReturnValue(of("save-exit"));
      component.apiClientForm().markAsDirty();

      component.onCancel();

      await new Promise((resolve) => setTimeout(resolve, 0));

      expect(pendingChangesService.save).not.toHaveBeenCalled();
      expect(router.navigateByUrl).not.toHaveBeenCalled();
    });
  });

  it("should not save an invalid form", async () => {
    await setup();

    const success = await component.save();

    expect(success).toBe(false);
    expect(apiClientServiceMock.createClient).not.toHaveBeenCalled();
  });

  describe("deleteClient", () => {
    it("does nothing in create mode", async () => {
      await setup();
      await component.deleteClient();
      expect(dialogService.confirmDelete).not.toHaveBeenCalled();
      expect(apiClientServiceMock.deleteClient).not.toHaveBeenCalled();
    });

    it("asks with the display name, deletes by id and navigates back", async () => {
      await setupEditMode();
      await component.deleteClient();
      expect(dialogService.confirmDelete).toHaveBeenCalledWith(expect.objectContaining({ items: ["Existing Client"] }));
      expect(apiClientServiceMock.deleteClient).toHaveBeenCalledWith("abc");
      expect(pendingChangesService.clearAllRegistrations).toHaveBeenCalled();
      expect(router.navigateByUrl).toHaveBeenCalledWith(ROUTE_PATHS.POLICIES_API_CLIENTS);
    });

    it("falls back to the id when the client is not in the list", async () => {
      await setupEditMode();
      apiClientServiceMock.apiClients.set([]);
      await component.deleteClient();
      expect(dialogService.confirmDelete).toHaveBeenCalledWith(expect.objectContaining({ items: ["abc"] }));
    });

    it("does not delete when the confirmation is cancelled", async () => {
      await setupEditMode();
      dialogService.confirmDelete.mockResolvedValue(false);
      await component.deleteClient();
      expect(apiClientServiceMock.deleteClient).not.toHaveBeenCalled();
      expect(router.navigateByUrl).not.toHaveBeenCalled();
    });

    it("stays on the page when the deletion fails", async () => {
      await setupEditMode();
      apiClientServiceMock.deleteClient.mockRejectedValue(new Error("delete failed"));
      await component.deleteClient();
      expect(pendingChangesService.clearAllRegistrations).not.toHaveBeenCalled();
      expect(router.navigateByUrl).not.toHaveBeenCalled();
    });
  });

  it("passes the axe accessibility checks", async () => {
    await setup();
    fixture.detectChanges();

    expect(await axe(fixture.nativeElement)).toHaveNoViolations();
  });
});
