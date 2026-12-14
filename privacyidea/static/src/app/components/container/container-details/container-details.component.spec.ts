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

import { HttpErrorResponse, provideHttpClient } from "@angular/common/http";
import { provideHttpClientTesting } from "@angular/common/http/testing";
import { signal, WritableSignal } from "@angular/core";
import { ComponentFixture, TestBed } from "@angular/core/testing";
import { LiveAnnouncer } from "@angular/cdk/a11y";
import { ActivatedRoute, Router } from "@angular/router";
import { DetailsInfoCardComponent } from "@components/shared/details-shared/details-info-card/details-info-card.component";
import { DetailsUserCardComponent } from "@components/shared/details-shared/details-user-card/details-user-card.component";
import { By } from "@angular/platform-browser";
import {
  ContainerDetailsComponent,
  formatContainerTimestamp
} from "@components/container/container-details/container-details.component";
import { DetailsEditRegistry } from "@components/shared/details-shared/field-editing/details-edit-registry.service";
import { TokenDetailsComponent } from "@components/token/token-details/token-details.component";
import { AuditService } from "@services/audit/audit.service";
import {
  ContainerDetailData,
  ContainerService,
  ContainerServiceInterface
} from "@services/container/container.service";
import { ContentService } from "@services/content/content.service";
import { NotificationService } from "@services/notification/notification.service";
import { PendingChangesService } from "@services/pending-changes/pending-changes.service";
import { RealmService } from "@services/realm/realm.service";
import { TableUtilsService } from "@services/table-utils/table-utils.service";
import { TokenService } from "@services/token/token.service";
import { UserService, UserServiceInterface } from "@services/user/user.service";
import { ValidateService } from "@services/validate/validate.service";
import {
  failResourceLoad,
  MockAuditService,
  MockContainerService,
  MockContentService,
  MockHttpResourceRef,
  MockNotificationService,
  MockPiResponse,
  MockRealmService,
  MockTableUtilsService,
  MockTokenService,
  MockUserService
} from "@testing/mock-services";
import { MockPendingChangesService } from "@testing/mock-services/mock-pending-changes-service";
import { of, throwError } from "rxjs";
import { axe } from "@testing/axe";
import { AuthService, JwtData } from "@services/auth/auth.service";

class MockValidateService {
  testToken = jest.fn().mockReturnValue(of(null));
}

describe("ContainerDetailsComponent", () => {
  let component: ContainerDetailsComponent;
  let fixture: ComponentFixture<ContainerDetailsComponent>;
  let containerService: ContainerServiceInterface;
  // The serial the mocked detail resource answers with, which the route serial has to equal.
  let mockSerial: string;
  let userService: UserServiceInterface;
  let pendingChangesService: MockPendingChangesService;

  beforeEach(async () => {
    TestBed.resetTestingModule();
    await TestBed.configureTestingModule({
      imports: [TokenDetailsComponent],
      providers: [
        provideHttpClient(),
        provideHttpClientTesting(),
        {
          provide: ActivatedRoute,
          useValue: {
            params: of({ id: "123" })
          }
        },
        { provide: AuditService, useClass: MockAuditService },
        { provide: TokenService, useClass: MockTokenService },
        { provide: ValidateService, useClass: MockValidateService },
        { provide: NotificationService, useClass: MockNotificationService },
        { provide: ContainerService, useClass: MockContainerService },
        { provide: UserService, useClass: MockUserService },
        { provide: PendingChangesService, useClass: MockPendingChangesService },
        { provide: TableUtilsService, useClass: MockTableUtilsService },
        { provide: RealmService, useClass: MockRealmService },
        { provide: ContentService, useClass: MockContentService }
      ]
    }).compileComponents();

    fixture = TestBed.createComponent(ContainerDetailsComponent);
    component = fixture.componentInstance;

    component.infoData = signal([
      {
        keyMap: { key: "info", label: "Info" },
        value: { key1: "value1", key2: "value2" },
        isEditing: signal(false)
      }
    ]);
    component.userData = signal([
      {
        keyMap: { key: "user", label: "User" },
        value: "",
        isEditing: signal(false)
      }
    ]);

    containerService = TestBed.inject(ContainerService);
    mockSerial = (
      containerService.containerDetailsResource as unknown as MockHttpResourceRef<{
        result: { value: { containers: { serial: string }[] } };
      }>
    ).value()!.result.value.containers[0].serial;
    component.tokenSerial = signal(mockSerial);
    component.containerSerial = signal(mockSerial);
    userService = TestBed.inject(UserService);
    pendingChangesService = TestBed.inject(PendingChangesService) as unknown as MockPendingChangesService;

    fixture.detectChanges();
  });

  afterEach(() => {
    jest.clearAllMocks();
  });

  it("creates the component", () => {
    expect(component).toBeTruthy();
  });

  it.each([
    ["admin", true],
    ["user", false]
  ])("shows the user card to a %s: %p", (role, shown) => {
    component["authService"].jwtData.set({ role } as unknown as JwtData);
    fixture.detectChanges();

    expect(fixture.nativeElement.querySelector("app-details-user-card") !== null).toBe(shown);
  });

  it("addTokenToContainer calls service with correct params", () => {
    component.containerSerial = signal("container1");

    component.addTokenToContainer({
      serial: "Mock Serial",
      tokentype: "hotp",
      active: true,
      username: "username"
    });

    expect(containerService.addTokenToContainer).toHaveBeenCalledWith("container1", "Mock Serial");
  });

  it("saveInfo sends one request per entry and reloads the container", () => {
    const saveSpy = jest.spyOn(containerService, "setContainerInfos").mockReturnValue([of({}), of({})] as never);
    const reloadSpy = jest.spyOn(containerService.containerDetailsResource, "reload");

    component.isEditingInfo.set(true);

    component.saveInfo({ a: "1", b: "2" });

    expect(saveSpy).toHaveBeenCalledWith(mockSerial, { a: "1", b: "2" });
    expect(reloadSpy).toHaveBeenCalledTimes(1);
    expect(component.isEditingInfo()).toBe(false);
  });

  it("saveInfo sends nothing without changed entries and ends the editing", () => {
    jest.spyOn(containerService, "setContainerInfos").mockReturnValue([]);
    const reloadSpy = jest.spyOn(containerService.containerDetailsResource, "reload");
    component.isEditingInfo.set(true);

    component.saveInfo({});

    expect(reloadSpy).not.toHaveBeenCalled();
    expect(component.isEditingInfo()).toBe(false);
  });

  it("saveInfo keeps the Information card in edit mode when a request fails", () => {
    jest
      .spyOn(containerService, "setContainerInfos")
      .mockReturnValue([of({}), throwError(() => new Error("403"))] as never);
    const reloadSpy = jest.spyOn(containerService.containerDetailsResource, "reload");
    component.isEditingInfo.set(true);

    component.saveInfo({ a: "1", b: "2" });

    expect(component.isEditingInfo()).toBe(true);
    expect(reloadSpy).not.toHaveBeenCalled();
  });

  it("deleteInfo deletes the entry and reloads the container", () => {
    const deleteSpy = jest.spyOn(containerService, "deleteInfo").mockReturnValue(of({}) as never);
    const reloadSpy = jest.spyOn(containerService.containerDetailsResource, "reload");

    component.deleteInfo("a");

    expect(deleteSpy).toHaveBeenCalledWith(mockSerial, "a");
    expect(reloadSpy).toHaveBeenCalled();
  });

  describe("Description card", () => {
    const grantRights = (rights: string[]): void => {
      TestBed.inject(AuthService).jwtData.set({ rights } as unknown as JwtData);
      fixture.detectChanges();
    };
    const card = (): HTMLElement => fixture.nativeElement.querySelector(".details-card--description");
    const editButton = (): HTMLButtonElement | null => card().querySelector('button[aria-label="Edit Description"]');

    it("offers Edit only with the container_description right", () => {
      grantRights([]);
      expect(editButton()).toBeNull();

      grantRights(["container_description"]);
      expect(editButton()).not.toBeNull();
    });

    it("limits the description to the 1024 characters of a container", () => {
      grantRights(["container_description"]);
      editButton()!.click();
      fixture.detectChanges();

      expect(card().querySelector("textarea")!.getAttribute("maxlength")).toBe("1024");
      expect(card().querySelector(".mat-mdc-form-field-hint-end")!.textContent).toContain("/ 1024");
    });

    it("saves the text typed into the card through the container service and reloads", async () => {
      const reloadSpy = jest.spyOn(containerService.containerDetailsResource, "reload");
      grantRights(["container_description"]);
      editButton()!.click();
      fixture.detectChanges();
      const field: HTMLTextAreaElement = card().querySelector("textarea")!;
      field.value = "new text";
      field.dispatchEvent(new Event("input"));
      fixture.detectChanges();

      card().querySelector<HTMLButtonElement>('button[aria-label="Save Description"]')!.click();
      await new Promise<void>((resolve) => setTimeout(resolve));
      fixture.detectChanges();

      expect(containerService.setContainerDescription).toHaveBeenCalledWith(mockSerial, "new text");
      expect(reloadSpy).toHaveBeenCalled();
      expect(card().querySelector("textarea")).toBeNull();
    });
  });

  it("hides the registration state in the Information card, which the Status card shows", () => {
    component.infoData.set([
      {
        keyMap: { key: "info", label: "Info" },
        value: { registration_state: "registered", custom: "mine" },
        isEditing: signal(false)
      }
    ]);
    fixture.detectChanges();

    const keys = Array.from(fixture.nativeElement.querySelectorAll("app-details-info-card dt") as HTMLElement[]).map(
      (dt) => dt.textContent?.trim()
    );
    expect(keys).toEqual(["custom:"]);
  });

  it("offers no field and no delete button for an internal info entry while editing", () => {
    component.containerDetails.set({ ...component.containerDetails(), internal_info_keys: ["creation_date"] });
    component.infoData.set([
      {
        keyMap: { key: "info", label: "Info" },
        value: { creation_date: "2026-12-01", custom: "mine" },
        isEditing: signal(false)
      }
    ]);
    component.isEditingInfo.set(true);
    fixture.detectChanges();

    const valueOf = (key: string): HTMLElement =>
      Array.from(fixture.nativeElement.querySelectorAll("app-details-info-card dt") as HTMLElement[]).find(
        (dt) => dt.textContent?.trim() === `${key}:`
      )!.nextElementSibling as HTMLElement;
    expect(valueOf("creation_date").querySelector("textarea")).toBeNull();
    expect(valueOf("creation_date").querySelector("button[aria-label='Delete creation_date']")).toBeNull();
    expect(valueOf("creation_date").textContent).toContain("2026-12-01");
    expect(valueOf("custom").querySelector("textarea")).not.toBeNull();
    expect(valueOf("custom").querySelector("button[aria-label='Delete custom']")).not.toBeNull();
  });

  it("saveDescription saves the description, reloads the container and reports the success", async () => {
    const saveSpy = jest.spyOn(containerService, "setContainerDescription").mockReturnValue(of({}) as never);
    const reloadSpy = jest.spyOn(containerService.containerDetailsResource, "reload");

    const saved = await component.saveDescription("new text");

    expect(saveSpy).toHaveBeenCalledWith(mockSerial, "new text");
    expect(reloadSpy).toHaveBeenCalled();
    expect(saved).toBe(true);
  });

  it("saveDescription reports a failed save, so the card keeps the typed text", async () => {
    jest
      .spyOn(containerService, "setContainerDescription")
      .mockReturnValue(throwError(() => new Error("403")) as never);
    const reloadSpy = jest.spyOn(containerService.containerDetailsResource, "reload");

    const saved = await component.saveDescription("new text");

    expect(saved).toBe(false);
    expect(reloadSpy).not.toHaveBeenCalled();
  });

  it("enters user edit mode, saves, and exits", () => {
    jest.spyOn(containerService, "assignUser").mockReturnValue(of({}) as never);

    component.userData.set([
      {
        keyMap: { key: "user_name", label: "User Name" },
        value: "",
        isEditing: signal(false)
      }
    ]);

    component.isEditingUser.set(true);
    userService.selectedUserRealm.set("realmUser");
    fixture.detectChanges();
    userService.selectionFilter.set("alice");
    fixture.detectChanges();

    component.saveUser();
    fixture.detectChanges();

    expect(containerService.assignUser).toHaveBeenCalledWith({
      containerSerial: mockSerial,
      username: "alice",
      userRealm: "realmUser"
    });
    // Until the reloaded details arrive, the form stays open, so the card does not show "No user assigned".
    expect(component.isEditingUser()).toBe(true);

    const resource = containerService.containerDetailsResource;
    resource.value.set({ ...resource.value() } as never);
    fixture.detectChanges();

    expect(component.isEditingUser()).toBe(false);
  });

  it("closes the assign form when the reload after the assignment fails", () => {
    jest.spyOn(containerService, "assignUser").mockReturnValue(of({}) as never);
    userService.selectedUserRealm.set("realmUser");
    component.isEditingUser.set(true);

    component.saveUser();
    fixture.detectChanges();
    expect(component.isEditingUser()).toBe(true);

    const resource = containerService.containerDetailsResource as unknown as MockHttpResourceRef<unknown>;
    failResourceLoad(resource, new Error("network"));
    fixture.detectChanges();

    expect(component.isEditingUser()).toBe(false);
    expect(userService.selectedUserRealm()).toBe("");
  });

  it("sends no second assignment while the first one is being reloaded", () => {
    jest.spyOn(containerService, "assignUser").mockReturnValue(of({}) as never);
    userService.selectedUserRealm.set("realmUser");
    component.isEditingUser.set(true);
    fixture.detectChanges();
    const userCard = (): DetailsUserCardComponent =>
      fixture.debugElement.query(By.directive(DetailsUserCardComponent)).componentInstance;

    component.saveUser();
    fixture.detectChanges();
    component.saveUser();

    expect(containerService.assignUser).toHaveBeenCalledTimes(1);
    expect(userCard().saving()).toBe(true);

    const resource = containerService.containerDetailsResource;
    resource.value.set({ ...resource.value() } as never);
    fixture.detectChanges();

    expect(component.isAssigningUser()).toBe(false);
  });

  it("keeps the assign form open when assigning the user fails", () => {
    jest.spyOn(containerService, "assignUser").mockReturnValue(throwError(() => new Error("403")) as never);
    component.isEditingUser.set(true);

    component.saveUser();
    fixture.detectChanges();

    expect(component.isEditingUser()).toBe(true);
    expect(component.isAssigningUser()).toBe(false);
  });

  it("selectedStates linkedSignal defaults to [] when containerDetails has no states", () => {
    component.containerDetails.set({
      serial: "Mock serial",
      states: undefined as unknown as string[],
      realms: [],
      tokens: [],
      type: "generic",
      users: []
    });
    expect(component.selectedStates()).toEqual([]);
  });

  it("unassignUser triggers service and refresh", () => {
    jest.spyOn(containerService, "unassignUser").mockReturnValue(of({}) as never);

    component.userData.set([
      {
        keyMap: { key: "user_name", label: "User Name" },
        value: "bob",
        isEditing: signal(false)
      },
      {
        keyMap: { key: "user_realm", label: "User Realm" },
        value: "realmUser",
        isEditing: signal(false)
      }
    ]);

    component.unassignUser();

    expect(containerService.unassignUser).toHaveBeenCalledWith(mockSerial, "bob", "realmUser");
  });

  describe("lastAuthenticationDisplay", () => {
    it("returns formatted date when last_authentication is set", () => {
      component.containerDetails.set({
        serial: "Mock serial",
        states: [],
        realms: [],
        tokens: [],
        type: "generic",
        users: [],
        last_authentication: "2025-03-15T10:30:00Z"
      } as unknown as ContainerDetailData);

      const result = component["lastAuthenticationDisplay"]();
      expect(result).toContain("2025");
    });

    it("returns empty string when last_authentication is undefined", () => {
      component.containerDetails.set({
        serial: "Mock serial",
        states: [],
        realms: [],
        tokens: [],
        type: "generic",
        users: []
      } as unknown as ContainerDetailData);

      expect(component["lastAuthenticationDisplay"]()).toBe("");
    });
  });

  describe("lastSynchronizationDisplay", () => {
    it("returns formatted date when last_synchronization is set", () => {
      component.containerDetails.set({
        serial: "Mock serial",
        states: [],
        realms: [],
        tokens: [],
        type: "generic",
        users: [],
        last_synchronization: "2024-12-25T08:00:00Z"
      } as unknown as ContainerDetailData);

      const result = component["lastSynchronizationDisplay"]();
      expect(result).toContain("2024");
    });

    it("returns empty string when last_synchronization is undefined", () => {
      component.containerDetails.set({
        serial: "Mock serial",
        states: [],
        realms: [],
        tokens: [],
        type: "generic",
        users: []
      } as unknown as ContainerDetailData);

      expect(component["lastSynchronizationDisplay"]()).toBe("");
    });
  });

  describe("registrationStateDisplay", () => {
    it("returns the registration_state as string when present", () => {
      component.containerDetails.set({
        serial: "Mock serial",
        states: [],
        realms: [],
        tokens: [],
        type: "generic",
        users: [],
        info: { registration_state: "registered" }
      } as unknown as ContainerDetailData);

      expect(component["registrationStateDisplay"]()).toBe("registered");
    });

    it("returns empty string when info is undefined", () => {
      component.containerDetails.set({
        serial: "Mock serial",
        states: [],
        realms: [],
        tokens: [],
        type: "generic",
        users: []
      } as unknown as ContainerDetailData);

      expect(component["registrationStateDisplay"]()).toBe("");
    });

    it("returns empty string when registration_state is null", () => {
      component.containerDetails.set({
        serial: "Mock serial",
        states: [],
        realms: [],
        tokens: [],
        type: "generic",
        users: [],
        info: { registration_state: null }
      } as unknown as ContainerDetailData);

      expect(component["registrationStateDisplay"]()).toBe("");
    });
  });

  describe("constructor effects", () => {
    it("sets tokenService pageSize to 5", () => {
      const tokenService = TestBed.inject(TokenService);
      expect(tokenService.pageSize()).toBe(5);
    });
  });

  describe("container that cannot be shown", () => {
    const notFound = () => fixture.nativeElement.querySelector("app-details-not-found") as HTMLElement | null;

    it("shows the details of an existing container and no empty state", () => {
      expect(notFound()).toBeNull();
    });

    it("shows an empty state and does not redirect when the answer holds no container", async () => {
      const navigateSpy = jest.spyOn(TestBed.inject(Router), "navigateByUrl").mockResolvedValue(true);
      const announce = jest.spyOn(TestBed.inject(LiveAnnouncer), "announce").mockResolvedValue();
      containerService.containerDetailsResource.set(MockPiResponse.fromValue({ containers: [], count: 0 }));
      fixture.detectChanges();
      await new Promise((resolve) => setTimeout(resolve, 0));

      expect(notFound()!.querySelector("p")!.textContent).toContain("does not exist");
      expect(notFound()!.querySelector("h2")!.textContent!.trim()).toBe("Container not found");
      expect(notFound()!.querySelector("mat-icon")!.textContent!.trim()).toBe("disabled_visible");
      expect(notFound()!.textContent).toContain(
        `The container with the serial ${mockSerial} does not exist or you are not allowed to see it.`
      );
      expect(fixture.nativeElement.querySelector(".details-header")).toBeNull();
      expect(announce).toHaveBeenCalledWith(
        "Container not found. " +
          `The container with the serial ${mockSerial} does not exist or you are not allowed to see it.`,
        "polite"
      );
      expect(navigateSpy).not.toHaveBeenCalled();
    });

    it("shows the empty state when the answer carries no container list at all", () => {
      containerService.containerDetailsResource.set({ result: { status: true, value: {} } } as never);
      fixture.detectChanges();

      expect(notFound()!.textContent).toContain(
        `The container with the serial ${mockSerial} does not exist or you are not allowed to see it.`
      );
    });

    it.each([403, 404])("shows the empty state when the request is refused with %s", (status) => {
      (containerService.containerDetailsResource as unknown as MockHttpResourceRef<unknown>).error.set(
        new HttpErrorResponse({ status })
      );
      fixture.detectChanges();

      expect(notFound()!.textContent).toContain(
        `The container with the serial ${mockSerial} does not exist or you are not allowed to see it.`
      );
    });

    it("keeps the page when the request fails for another reason", () => {
      (containerService.containerDetailsResource as unknown as MockHttpResourceRef<unknown>).error.set(
        new HttpErrorResponse({ status: 500 })
      );
      fixture.detectChanges();

      expect(notFound()).toBeNull();
    });

    it("shows no notice while there is neither an answer nor an error", () => {
      (containerService.containerDetailsResource as unknown as MockHttpResourceRef<unknown>).value.set(undefined);
      fixture.detectChanges();

      expect(notFound()).toBeNull();
    });

    it("shows the empty state when the answer holds a container without a serial", () => {
      containerService.containerDetailsResource.set(
        MockPiResponse.fromValue({ containers: [{ type: "generic" }], count: 1 }) as never
      );
      fixture.detectChanges();

      expect(notFound()).not.toBeNull();
    });

    describe("serial from the route", () => {
      const showContainers = (routeSerial: string, containerSerials: string[]): void => {
        const template = (
          containerService.containerDetailsResource as unknown as MockHttpResourceRef<{
            result: { value: { containers: Record<string, unknown>[] } };
          }>
        ).value()!.result!.value.containers[0];
        const containers = containerSerials.map((serial) => ({ ...template, serial }));
        (containerService.containerSerial as WritableSignal<string>).set(routeSerial);
        component.containerSerial.set(routeSerial);
        containerService.containerDetailsResource.set(
          MockPiResponse.fromValue({ containers, count: containers.length }) as never
        );
        fixture.detectChanges();
      };
      const expectAnnouncedNotice = (routeSerial: string) => {
        expect(notFound()!.querySelector(".details-not-found-hint")!.textContent).toContain(
          `The container with the serial ${routeSerial} does not exist or you are not allowed to see it.`
        );
        expect(notFound()!.querySelector("mat-icon")!.getAttribute("aria-hidden")).toBe("true");
        expect(fixture.nativeElement.querySelector(".details-header")).toBeNull();
      };

      it("shows the empty state when a wildcard serial matches several containers", () => {
        showContainers("CONT*", ["CONT0001", "CONT0002"]);

        expect(notFound()).not.toBeNull();
        expectAnnouncedNotice("CONT*");
      });

      it("shows the empty state when a wildcard serial matches a single container", () => {
        showContainers("CONT*", ["CONT0001"]);

        expect(notFound()).not.toBeNull();
        expectAnnouncedNotice("CONT*");
      });

      it("shows the details when the serial differs from the container only in case", () => {
        showContainers("cont0001", ["CONT0001"]);

        expect(notFound()).toBeNull();
        expect(fixture.nativeElement.querySelector("app-details-header")).toBeTruthy();
      });
    });
  });

  it("userRealm reflects the assigned user's realm for the user link", () => {
    component.containerDetails.set({
      serial: "Mock serial",
      states: [],
      realms: [],
      tokens: [],
      type: "generic",
      users: [{ user_realm: "themis", user_name: "alice", user_resolver: "res", user_id: "1" }]
    } as unknown as ContainerDetailData);

    expect(component.userRealm()).toBe("themis");
  });

  describe("pending changes", () => {
    it("registers hasChanges in ngOnInit", () => {
      expect(pendingChangesService.registerHasChanges).toHaveBeenCalled();
    });

    it("hasChanges reflects editing state of inline fields", () => {
      const fn = (pendingChangesService.registerHasChanges as jest.Mock).mock.calls[0][0] as () => boolean;
      expect(fn()).toBe(false);

      component.isEditingUser.set(true);
      expect(fn()).toBe(true);
      component.isEditingUser.set(false);

      component.isEditingInfo.set(true);
      expect(fn()).toBe(true);
    });

    it("does not count unloaded container details as pending changes", () => {
      containerService.containerDetailsResource.set(undefined);

      const fn = (pendingChangesService.registerHasChanges as jest.Mock).mock.calls[0][0] as () => boolean;
      expect(fn()).toBe(false);
    });

    it("counts an open registered field editor as pending changes while the details have not loaded", () => {
      containerService.containerDetailsResource.set(undefined);
      fixture.debugElement.injector
        .get(DetailsEditRegistry)
        .register({ isEditing: signal(true), save: jest.fn(), cancel: jest.fn() });

      const fn = (pendingChangesService.registerHasChanges as jest.Mock).mock.calls[0][0] as () => boolean;
      expect(fn()).toBe(true);
    });

    it("still blocks editing while the container details have not loaded", () => {
      containerService.containerDetailsResource.set(undefined);

      expect(component.isAnyEditing()).toBe(true);
    });

    it("ngOnDestroy clears all pending-changes registrations", () => {
      component.ngOnDestroy();
      expect(pendingChangesService.clearAllRegistrations).toHaveBeenCalled();
    });

    it("registers validChanges and save in ngOnInit", () => {
      expect(pendingChangesService.registerValidChanges).toHaveBeenCalled();
      expect(pendingChangesService.registerSave).toHaveBeenCalled();
    });

    it("saveAllInlineEdits saves every inline field that is in edit mode", async () => {
      const editing = { isEditing: signal(true), save: jest.fn(), cancel: jest.fn() };
      const idle = { isEditing: signal(false), save: jest.fn(), cancel: jest.fn() };
      component["editRegistry"].register(editing);
      component["editRegistry"].register(idle);

      const result = await component.saveAllInlineEdits();

      expect(result).toBe(true);
      expect(editing.save).toHaveBeenCalledTimes(1);
      expect(idle.save).not.toHaveBeenCalled();
    });

    it("saveAllInlineEdits calls saveUser when isEditingUser", async () => {
      component.isEditingUser.set(true);
      const userSaveSpy = jest.spyOn(component, "saveUser").mockReturnValue();

      await component.saveAllInlineEdits();

      expect(userSaveSpy).toHaveBeenCalled();
    });

    it("saveAllInlineEdits delegates info save to infoChild when isEditingInfo and info exists", async () => {
      component.isEditingInfo.set(true);
      const infoSaveSpy = jest.fn();
      component.infoChild = {
        canSave: signal(true),
        saveInfo: infoSaveSpy
      } as unknown as DetailsInfoCardComponent;

      await component.saveAllInlineEdits();

      expect(infoSaveSpy).toHaveBeenCalledWith();
    });

    it("validChanges reports true while every open edit may be saved", () => {
      const fn = (pendingChangesService.registerValidChanges as jest.Mock).mock.calls[0][0] as () => boolean;
      expect(fn()).toBe(true);
    });

    it("validChanges reports false while an inline field holds an invalid value", () => {
      const fn = (pendingChangesService.registerValidChanges as jest.Mock).mock.calls[0][0] as () => boolean;
      component["editRegistry"].register({
        isEditing: signal(true),
        valid: signal(false),
        save: jest.fn(),
        cancel: jest.fn()
      });

      expect(fn()).toBe(false);
    });

    it("validChanges reports false while the info 'add' row is incomplete", () => {
      const fn = (pendingChangesService.registerValidChanges as jest.Mock).mock.calls[0][0] as () => boolean;
      component.infoChild = { canSave: signal(false) } as unknown as DetailsInfoCardComponent;

      expect(fn()).toBe(false);
    });

    it("saveAllInlineEdits saves nothing while an inline field holds an invalid value", async () => {
      const invalid = { isEditing: signal(true), valid: signal(false), save: jest.fn(), cancel: jest.fn() };
      component["editRegistry"].register(invalid);
      const userSaveSpy = jest.spyOn(component, "saveUser").mockReturnValue();
      component.isEditingUser.set(true);

      const result = await component.saveAllInlineEdits();

      expect(result).toBe(false);
      expect(invalid.save).not.toHaveBeenCalled();
      expect(userSaveSpy).not.toHaveBeenCalled();
    });

    it("saveAllInlineEdits saves nothing while the info 'add' row is incomplete", async () => {
      const infoSaveSpy = jest.fn();
      component.infoChild = {
        canSave: signal(false),
        saveInfo: infoSaveSpy
      } as unknown as DetailsInfoCardComponent;
      component.isEditingInfo.set(true);

      const result = await component.saveAllInlineEdits();

      expect(result).toBe(false);
      expect(infoSaveSpy).not.toHaveBeenCalled();
    });

    it("saveAllInlineEdits saves nothing while the user assignment is incomplete", async () => {
      const userSaveSpy = jest.spyOn(component, "saveUser").mockReturnValue();
      component.userChild = { canSave: signal(false) } as unknown as DetailsUserCardComponent;
      component.isEditingUser.set(true);

      const result = await component.saveAllInlineEdits();

      expect(result).toBe(false);
      expect(userSaveSpy).not.toHaveBeenCalled();
    });

    it("saveAllInlineEdits is a no-op when nothing is in edit mode", async () => {
      component.infoData.set([]);
      component.isEditingUser.set(false);
      component.isEditingInfo.set(false);
      const userSpy = jest.spyOn(component, "saveUser").mockReturnValue();
      component.infoChild = { canSave: signal(true), saveInfo: jest.fn() } as unknown as DetailsInfoCardComponent;

      const result = await component.saveAllInlineEdits();

      expect(result).toBe(true);
      expect(userSpy).not.toHaveBeenCalled();
      expect(component.infoChild!.saveInfo).not.toHaveBeenCalled();
    });

    it("saveAllInlineEdits clears isEditingInfo when info element is missing", async () => {
      component.infoData.set([]);
      component.isEditingInfo.set(true);
      const infoSaveSpy = jest.fn();
      component.infoChild = {
        canSave: signal(true),
        saveInfo: infoSaveSpy
      } as unknown as DetailsInfoCardComponent;

      await component.saveAllInlineEdits();

      expect(infoSaveSpy).not.toHaveBeenCalled();
      expect(component.isEditingInfo()).toBe(false);
    });
  });

  it("passes the axe accessibility checks", async () => {
    fixture.detectChanges();

    expect(await axe(fixture.nativeElement)).toHaveNoViolations();
  });
});

describe("formatContainerTimestamp", () => {
  it("returns undefined for undefined input", () => {
    expect(formatContainerTimestamp(undefined)).toBeUndefined();
  });

  it("returns undefined for empty string input", () => {
    expect(formatContainerTimestamp("")).toBeUndefined();
  });

  it("returns the original string for an invalid date", () => {
    expect(formatContainerTimestamp("not-a-date")).toBe("not-a-date");
  });

  it("formats a valid ISO date string", () => {
    const result = formatContainerTimestamp("2025-03-15T10:30:00Z");
    expect(result).toBeDefined();
    // The exact format depends on the locale, but it should contain the year
    expect(result).toContain("2025");
  });

  it("formats a valid date-only string", () => {
    const result = formatContainerTimestamp("2024-12-25");
    expect(result).toBeDefined();
    expect(result).toContain("2024");
  });
});
