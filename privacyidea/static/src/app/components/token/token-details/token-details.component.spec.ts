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
import { signal } from "@angular/core";
import { ComponentFixture, TestBed } from "@angular/core/testing";
import { LiveAnnouncer } from "@angular/cdk/a11y";
import { of, throwError } from "rxjs";

import { MatDialog } from "@angular/material/dialog";
import { ActivatedRoute, Router } from "@angular/router";
import { ROUTE_PATHS } from "@app/route_paths";
import { AuditService } from "@services/audit/audit.service";
import { AuthService } from "@services/auth/auth.service";
import { ContainerService } from "@services/container/container.service";
import { ContentService } from "@services/content/content.service";
import { MachineService, TokenApplication } from "@services/machine/machine.service";
import { NotificationService } from "@services/notification/notification.service";
import { PendingChangesService } from "@services/pending-changes/pending-changes.service";
import { RealmService } from "@services/realm/realm.service";
import { TableUtilsService } from "@services/table-utils/table-utils.service";
import { TokenDetails, TokenInfo, TokenService, TokenTypeKey } from "@services/token/token.service";
import { TokenRolloutState } from "@utils/value-label.utils";
import { UserService } from "@services/user/user.service";
import { ValidateService } from "@services/validate/validate.service";
import {
  failResourceLoad,
  MockAuditService,
  MockContainerService,
  MockContentService,
  MockLocalService,
  MockMachineService,
  MockNotificationService,
  MockPendingChangesService,
  MockPiResponse,
  MockRealmService,
  MockTableUtilsService,
  MockTokenService,
  MockUserService,
  MockValidateService
} from "@testing/mock-services";
import { MockHttpResourceRef } from "@testing/mock-services/mock-utils";
import { MockAuthService } from "@testing/mock-services/mock-auth-service";
import { DetailsInfoCardComponent } from "@components/shared/details-shared/details-info-card/details-info-card.component";
import { DetailsUserCardComponent } from "@components/shared/details-shared/details-user-card/details-user-card.component";
import { TokenDetailsComponent } from "./token-details.component";
import { By } from "@angular/platform-browser";
import { StickyHeaderDirective } from "@components/shared/directives/sticky-header.directive";

describe("TokenDetailsComponent", () => {
  let fixture: ComponentFixture<TokenDetailsComponent>;
  let component: TokenDetailsComponent;

  let tokenSvc: MockTokenService;
  // The serial the mocked detail resource answers with, which the route serial has to equal.
  let mockSerial: string;
  let machineSvc: MockMachineService;
  let router: { navigateByUrl: jest.Mock };

  const matDialogOpen = jest.fn();
  const matDialogMock = { open: matDialogOpen };

  beforeEach(async () => {
    jest.clearAllMocks();
    TestBed.resetTestingModule();

    router = { navigateByUrl: jest.fn().mockResolvedValue(true) };

    // Default: any dialog opened resolves with a truthy result (so "confirm" branches run).
    matDialogOpen.mockReturnValue({ afterClosed: () => of(of({})) });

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
        { provide: ContainerService, useClass: MockContainerService },
        { provide: ValidateService, useClass: MockValidateService },
        { provide: RealmService, useClass: MockRealmService },
        { provide: TableUtilsService, useClass: MockTableUtilsService },
        { provide: AuthService, useClass: MockAuthService },
        { provide: ContentService, useClass: MockContentService },
        { provide: MachineService, useClass: MockMachineService },
        { provide: PendingChangesService, useClass: MockPendingChangesService },
        { provide: UserService, useClass: MockUserService },
        { provide: MatDialog, useValue: matDialogMock },
        { provide: Router, useValue: router },
        { provide: NotificationService, useClass: MockNotificationService },
        MockLocalService,
        MockNotificationService
      ]
    }).compileComponents();

    tokenSvc = TestBed.inject(TokenService) as unknown as MockTokenService;
    machineSvc = TestBed.inject(MachineService) as unknown as MockMachineService;

    mockSerial = (
      tokenSvc.tokenDetailResource.value() as { result: { value: { tokens: { serial: string }[] } } }
    ).result.value.tokens[0].serial;

    fixture = TestBed.createComponent(TokenDetailsComponent);
    component = fixture.componentInstance;

    component.tokenSerial = signal(mockSerial);
    component.tokenIsActive = signal(false);
    component.tokenIsRevoked = signal(false);
    component.infoData = signal([
      { keyMap: { key: "info", label: "Info" }, value: { key1: "value1" }, isEditing: signal(false) }
    ]);
    component.tokenDetailData = signal([
      {
        keyMap: {
          key: "container_serial", label: "Container",
          group: "identity"
        }, value: "container1", isEditing: signal(false)
      }
    ]);

    fixture.detectChanges();
  });

  const grantRights = (rights: string[]): void => {
    (TestBed.inject(AuthService) as unknown as MockAuthService).authData.set({
      ...MockAuthService.MOCK_AUTH_DATA,
      rights
    });
  };

  it("creates", () => {
    expect(component).toBeTruthy();
  });

  it("renders the token serial in the header", () => {
    const header = fixture.nativeElement.querySelector(".details-header .h3-color");
    expect(header.textContent).toContain(mockSerial);
  });

  it("renders the description editor as a textarea with 3 rows", () => {
    component.tokenDetailData.set([
      {
        keyMap: { key: "description", label: "Description", group: "assignment" },
        value: "some description",
        isEditing: signal(false)
      }
    ]);
    jest.spyOn(component["authService"], "actionAllowed").mockReturnValue(true);
    fixture.detectChanges();

    fixture.nativeElement.querySelector('.details-card--description button[aria-label="Edit Description"]').click();
    fixture.detectChanges();

    const textarea = fixture.nativeElement.querySelector(".details-card--description textarea");
    expect(textarea).toBeTruthy();
    expect(textarea.getAttribute("rows")).toBe("3");
    expect(component.isAnyEditingOrRevoked()).toBe(true);
  });

  describe("token that cannot be shown", () => {
    const notFound = () => fixture.nativeElement.querySelector("app-details-not-found") as HTMLElement | null;
    const detailResource = () => tokenSvc.tokenDetailResource as unknown as MockHttpResourceRef<unknown>;

    it("shows the details of an existing token and no empty state", () => {
      expect(notFound()).toBeNull();
      expect(fixture.nativeElement.querySelector(".details-header")).toBeTruthy();
    });

    it("shows an empty state instead of an empty token when the answer holds no token", () => {
      const announce = jest.spyOn(TestBed.inject(LiveAnnouncer), "announce").mockResolvedValue();
      tokenSvc.tokenDetailResource.set(MockPiResponse.fromValue({ count: 0, current: 1, tokens: [] }));
      fixture.detectChanges();

      expect(notFound()!.querySelector("p")!.textContent).toContain("does not exist");
      expect(notFound()!.querySelector("h2")!.textContent!.trim()).toBe("Token not found");
      expect(notFound()!.querySelector("mat-icon")!.textContent!.trim()).toBe("disabled_visible");
      expect(notFound()!.textContent).toContain(
        `The token with the serial ${mockSerial} does not exist or you are not allowed to see it.`
      );
      expect(fixture.nativeElement.querySelector(".details-header")).toBeNull();
      expect(announce).toHaveBeenCalledWith(
        `Token not found. The token with the serial ${mockSerial} does not exist or you are not allowed to see it.`,
        "polite"
      );
    });

    it.each([403, 404])("shows the empty state when the request is refused with %s", (status) => {
      detailResource().error.set(new HttpErrorResponse({ status }));
      fixture.detectChanges();

      expect(notFound()!.textContent).toContain(
        `The token with the serial ${mockSerial} does not exist or you are not allowed to see it.`
      );
    });

    it("keeps the page when the request fails for another reason", () => {
      detailResource().error.set(new HttpErrorResponse({ status: 500 }));
      fixture.detectChanges();

      expect(notFound()).toBeNull();
    });

    it("shows no notice while there is neither an answer nor an error", () => {
      detailResource().value.set(undefined);
      fixture.detectChanges();

      expect(notFound()).toBeNull();
    });

    it("shows the empty state when the answer holds a token without a serial", () => {
      tokenSvc.tokenDetailResource.set(
        MockPiResponse.fromValue({ count: 1, current: 1, tokens: [{ tokentype: "hotp" }] } as never)
      );
      fixture.detectChanges();

      expect(notFound()).not.toBeNull();
    });

    describe("serial from the route", () => {
      const showTokens = (routeSerial: string, tokenSerials: string[]): void => {
        const template = (
          detailResource().value() as { result: { value: { tokens: Record<string, unknown>[] } } }
        ).result.value;
        const tokens = tokenSerials.map((serial) => ({ ...template.tokens[0], serial }));
        tokenSvc.tokenSerial.set(routeSerial);
        component.tokenSerial.set(routeSerial);
        tokenSvc.tokenDetailResource.set(
          MockPiResponse.fromValue({ count: tokens.length, current: 1, tokens } as never)
        );
        fixture.detectChanges();
      };
      const expectAnnouncedNotice = (routeSerial: string) => {
        expect(notFound()!.querySelector(".details-not-found-hint")!.textContent).toContain(
          `The token with the serial ${routeSerial} does not exist or you are not allowed to see it.`
        );
        expect(notFound()!.querySelector("mat-icon")!.getAttribute("aria-hidden")).toBe("true");
        expect(fixture.nativeElement.querySelector(".details-header")).toBeNull();
      };

      it("shows the empty state when a wildcard serial matches several tokens", () => {
        showTokens("HOTP*", ["HOTP1", "HOTP2"]);

        expect(notFound()).not.toBeNull();
        expectAnnouncedNotice("HOTP*");
      });

      it("shows the empty state when a wildcard serial matches a single token", () => {
        showTokens("HOTP*", ["HOTP1"]);

        expect(notFound()).not.toBeNull();
        expectAnnouncedNotice("HOTP*");
      });

      it("shows the details when the serial differs from the token only in case", () => {
        showTokens("hotp1", ["HOTP1"]);

        expect(notFound()).toBeNull();
        expect(fixture.nativeElement.querySelector(".details-header")).toBeTruthy();
      });
    });
  });

  it("resetFailCount calls service and reloads", () => {
    const reloadSpy = tokenSvc.tokenDetailResource.reload as jest.Mock;
    reloadSpy.mockClear();
    component.resetFailCount();
    expect(tokenSvc.resetFailCount).toHaveBeenCalledWith(mockSerial);
    expect(reloadSpy).toHaveBeenCalled();
  });

  it("isEditableElement defers to policy: true/false", () => {
    const spy = jest.spyOn(component["authService"], "actionAllowed");
    spy.mockReturnValueOnce(true);
    expect(component.isEditableElement("description")).toBe(true);

    spy.mockReturnValueOnce(false);
    expect(component.isEditableElement("description")).toBe(false);
  });

  it("isAnyEditingOrRevoked reflects editing flags and revoked state", () => {
    // all false
    expect(component.isAnyEditingOrRevoked()).toBe(false);

    // an inline field in edit mode
    const editing = signal(true);
    const handle = { isEditing: editing, save: jest.fn(), cancel: jest.fn() };
    component["editRegistry"].register(handle);
    expect(component.isAnyEditingOrRevoked()).toBe(true);

    // reset, set revoked
    editing.set(false);
    component.tokenIsRevoked.set(true);
    expect(component.isAnyEditingOrRevoked()).toBe(true);

    // reset all
    component.tokenIsRevoked.set(false);
    expect(component.isAnyEditingOrRevoked()).toBe(false);
  });

  it("isAttachedToMachine is true when applications exist", () => {
    machineSvc.tokenApplications.set([]);
    expect(component.isAttachedToMachine()).toBe(false);

    machineSvc.tokenApplications.set([{ id: 1 } as TokenApplication]);
    expect(component.isAttachedToMachine()).toBe(true);
  });

  it("lists the user before the realm in the User card", () => {
    const keys = component.userData().map((row) => row.keyMap.key);
    expect(keys.indexOf("username")).toBeLessThan(keys.indexOf("user_realm"));
  });

  it("saveUser assigns the selected user and realm, and leaves edit mode once the reloaded details arrive", () => {
    const userSvc = TestBed.inject(UserService) as unknown as MockUserService;
    const reloadSpy = tokenSvc.tokenDetailResource.reload as jest.Mock;
    reloadSpy.mockClear();
    userSvc.selectionUsernameFilter.set("alice");
    userSvc.selectedUserRealm.set("realmA");
    component.isEditingUser.set(true);

    component.saveUser();
    fixture.detectChanges();

    expect(tokenSvc.assignUser).toHaveBeenCalledWith({ tokenSerial: mockSerial, username: "alice", realm: "realmA" });
    expect(reloadSpy).toHaveBeenCalled();
    // Until the reloaded details arrive, the form stays open, so the card does not show "No user assigned".
    expect(component.isEditingUser()).toBe(true);
    expect(userSvc.selectedUserRealm()).toBe("realmA");

    tokenSvc.tokenDetailResource.value.set({ ...tokenSvc.tokenDetailResource.value() });
    fixture.detectChanges();

    expect(component.isEditingUser()).toBe(false);
    expect(userSvc.selectionFilter()).toBe("");
    expect(userSvc.selectedUserRealm()).toBe("");
  });

  it("saveUser leaves edit mode when the reload after the assignment fails", () => {
    const userSvc = TestBed.inject(UserService) as unknown as MockUserService;
    userSvc.selectedUserRealm.set("realmA");
    component.isEditingUser.set(true);

    component.saveUser();
    fixture.detectChanges();
    expect(component.isEditingUser()).toBe(true);

    failResourceLoad(tokenSvc.tokenDetailResource, new Error("network"));
    fixture.detectChanges();

    expect(component.isEditingUser()).toBe(false);
    expect(userSvc.selectedUserRealm()).toBe("");
  });

  it("saveUser sends no second assignment while the first one is being reloaded, and the card shows it", () => {
    const userSvc = TestBed.inject(UserService) as unknown as MockUserService;
    userSvc.selectedUserRealm.set("realmA");
    component.isEditingUser.set(true);
    fixture.detectChanges();
    const userCard = (): DetailsUserCardComponent =>
      fixture.debugElement.query(By.directive(DetailsUserCardComponent)).componentInstance;
    expect(userCard().saving()).toBe(false);

    component.saveUser();
    fixture.detectChanges();
    component.saveUser();

    expect(tokenSvc.assignUser).toHaveBeenCalledTimes(1);
    expect(userCard().saving()).toBe(true);

    tokenSvc.tokenDetailResource.value.set({ ...tokenSvc.tokenDetailResource.value() });
    fixture.detectChanges();

    expect(component.isAssigningUser()).toBe(false);
  });

  it("saveUser keeps the form open with the chosen user when the assignment fails", () => {
    const userSvc = TestBed.inject(UserService) as unknown as MockUserService;
    const reloadSpy = tokenSvc.tokenDetailResource.reload as jest.Mock;
    reloadSpy.mockClear();
    (tokenSvc.assignUser as jest.Mock).mockReturnValueOnce(throwError(() => new Error("403")));
    userSvc.selectedUserRealm.set("realmA");
    component.isEditingUser.set(true);

    component.saveUser();
    fixture.detectChanges();

    expect(component.isEditingUser()).toBe(true);
    expect(userSvc.selectedUserRealm()).toBe("realmA");
    expect(reloadSpy).not.toHaveBeenCalled();
    expect(component.isAssigningUser()).toBe(false);
  });

  it("saveInfo sends the entries with the keys the token maintains and reloads the details", () => {
    grantRights(["set"]);
    const reloadSpy = tokenSvc.tokenDetailResource.reload as jest.Mock;
    reloadSpy.mockClear();
    component.tokenDetails.set({
      ...component.tokenDetails(),
      readonly_info_keys: ["tokenkind", "hashlib"],
      settable_info_keys: ["hashlib"]
    });

    component.isEditingInfo.set(true);

    component.saveInfo({ b: "2" });

    expect(tokenSvc.setTokenInfos).toHaveBeenCalledWith(mockSerial, { b: "2" }, ["tokenkind", "hashlib"],
      ["hashlib"]);
    expect(reloadSpy).toHaveBeenCalled();
    expect(component.isEditingInfo()).toBe(false);
  });

  it("saveInfo keeps the Information card in edit mode when the save fails", () => {
    const reloadSpy = tokenSvc.tokenDetailResource.reload as jest.Mock;
    reloadSpy.mockClear();
    (tokenSvc.setTokenInfos as jest.Mock).mockReturnValueOnce(throwError(() => new Error("403")));
    component.isEditingInfo.set(true);

    component.saveInfo({ b: "2" });

    expect(component.isEditingInfo()).toBe(true);
    expect(reloadSpy).not.toHaveBeenCalled();
  });

  it("deleteInfo deletes the entry and reloads the details", () => {
    const reloadSpy = tokenSvc.tokenDetailResource.reload as jest.Mock;
    reloadSpy.mockClear();

    component.deleteInfo("a");

    expect(tokenSvc.deleteInfo).toHaveBeenCalledWith(mockSerial, "a");
    expect(reloadSpy).toHaveBeenCalled();
  });

  it("saveDescription saves the description, reloads the details and reports the success", async () => {
    const reloadSpy = tokenSvc.tokenDetailResource.reload as jest.Mock;
    reloadSpy.mockClear();

    const saved = await component.saveDescription("new description");

    expect(tokenSvc.saveTokenDetail).toHaveBeenCalledWith(mockSerial, "description", "new description");
    expect(reloadSpy).toHaveBeenCalled();
    expect(saved).toBe(true);
  });

  it("saveDescription reports a failed save, so the card keeps the typed text", async () => {
    const reloadSpy = tokenSvc.tokenDetailResource.reload as jest.Mock;
    reloadSpy.mockClear();
    (tokenSvc.saveTokenDetail as jest.Mock).mockReturnValueOnce(throwError(() => new Error("403")));

    const saved = await component.saveDescription("new description");

    expect(saved).toBe(false);
    expect(reloadSpy).not.toHaveBeenCalled();
  });

  it("unassignUser unassigns the user and reloads the details", () => {
    const reloadSpy = tokenSvc.tokenDetailResource.reload as jest.Mock;
    reloadSpy.mockClear();

    component.unassignUser();

    expect(tokenSvc.unassignUser).toHaveBeenCalledWith(mockSerial);
    expect(reloadSpy).toHaveBeenCalled();
  });

  it("toggleActive calls service and reloads the resource", () => {
    const reloadSpy = tokenSvc.tokenDetailResource.reload as jest.Mock;
    reloadSpy.mockClear();
    component.tokenIsActive.set(true);

    component.toggleActive();

    expect(tokenSvc.toggleActive).toHaveBeenCalledWith(mockSerial, true);
    expect(reloadSpy).toHaveBeenCalled();
  });

  it("labels the header activation button by the action the state allows", () => {
    jest
      .spyOn(component["authService"], "actionAllowed")
      .mockImplementation((action) => action === "enable" || action === "disable");
    const activationButton = (): HTMLButtonElement | undefined =>
      Array.from(fixture.nativeElement.querySelectorAll(".header-status-actions button") as HTMLButtonElement[]).find(
        (button) =>
          button.querySelector("mat-icon")?.textContent?.trim() === (component.tokenIsActive() ? "lock" : "play_circle")
      );

    // The mocked rights are no signal, so each step changes the state signal to re-render the header.
    component.tokenIsActive.set(false);
    fixture.detectChanges();
    expect(activationButton()?.textContent).toContain("Activate");
    expect(activationButton()?.textContent).not.toContain("Deactivate");

    component.tokenIsActive.set(true);
    fixture.detectChanges();
    expect(activationButton()?.textContent).toContain("Deactivate");
  });

  it("deleteToken confirms, deletes and navigates to TOKENS route", () => {
    component.deleteToken();

    expect(matDialogOpen).toHaveBeenCalledTimes(1);
    expect(tokenSvc.deleteToken).toHaveBeenCalledWith(mockSerial);
    expect(router.navigateByUrl).toHaveBeenCalled();
    expect(component.tokenSerial()).toBe("");
  });

  it("unassignTokenFromSelf confirms, unassigns and returns to the token list with a success message", () => {
    const notificationService = TestBed.inject(NotificationService);
    jest.spyOn(notificationService, "success");

    component.unassignTokenFromSelf();

    expect(matDialogOpen).toHaveBeenCalledTimes(1);
    expect(tokenSvc.unassignUser).toHaveBeenCalledWith(mockSerial);
    expect(notificationService.success).toHaveBeenCalledWith("Token unassigned successfully.");
    expect(router.navigateByUrl).toHaveBeenCalledWith(ROUTE_PATHS.TOKENS);
    expect(component.tokenSerial()).toBe("");
  });

  it("deleteToken does nothing when dialog is dismissed", () => {
    matDialogOpen.mockReturnValueOnce({ afterClosed: () => of(null) });
    (tokenSvc.deleteToken as jest.Mock).mockClear();

    component.deleteToken();

    expect(tokenSvc.deleteToken).not.toHaveBeenCalled();
    expect(router.navigateByUrl).not.toHaveBeenCalled();
  });

  it("revokeToken revokes and reloads the details once", () => {
    const reloadSpy = tokenSvc.tokenDetailResource.reload as jest.Mock;
    reloadSpy.mockClear();
    (tokenSvc.getTokenDetails as jest.Mock).mockClear();

    component.revokeToken();

    expect(tokenSvc.revokeToken).toHaveBeenCalledWith(mockSerial);
    expect(tokenSvc.getTokenDetails).not.toHaveBeenCalled();
    expect(reloadSpy).toHaveBeenCalledTimes(1);
  });

  it("revokeToken does nothing when dialog is dismissed", () => {
    matDialogOpen.mockReturnValueOnce({ afterClosed: () => of(null) });
    (tokenSvc.revokeToken as jest.Mock).mockClear();

    component.revokeToken();

    expect(tokenSvc.revokeToken).not.toHaveBeenCalled();
  });

  it("attachSshToMachineDialog opens the dialog with the token data and leaves the reload to it", () => {
    const reloadSpy = machineSvc.tokenApplicationResource.reload as jest.Mock;
    reloadSpy.mockClear();
    matDialogOpen.mockClear();

    component.attachSshToMachineDialog();

    expect(matDialogOpen).toHaveBeenCalledTimes(1);
    const data = matDialogOpen.mock.calls[0][1].data;
    expect(data.tokenSerial).toBe(mockSerial);
    expect(data.tokenType).toBe(component.tokenType());
    expect(reloadSpy).not.toHaveBeenCalled();
  });

  it("attachHotpToMachineDialog opens the dialog with the serial and leaves the reload to it", () => {
    const reloadSpy = machineSvc.tokenApplicationResource.reload as jest.Mock;
    reloadSpy.mockClear();
    matDialogOpen.mockClear();

    component.attachHotpToMachineDialog();

    expect(matDialogOpen).toHaveBeenCalledTimes(1);
    expect(matDialogOpen.mock.calls[0][1].data).toEqual({ tokenSerial: mockSerial });
    expect(reloadSpy).not.toHaveBeenCalled();
  });

  it("attachPasskeyToMachine posts assignment and reloads", () => {
    const postSpy = jest.spyOn(machineSvc, "postAssignMachineToToken");
    const reloadSpy = machineSvc.tokenApplicationResource.reload as jest.Mock;
    reloadSpy.mockClear();

    component.attachPasskeyToMachine();

    expect(postSpy).toHaveBeenCalledWith({
      serial: mockSerial,
      application: "offline",
      machineid: 0,
      resolver: ""
    });
    expect(reloadSpy).toHaveBeenCalled();
  });

  it("removePasskeyFromMachine deletes assignment and reloads", () => {
    machineSvc.tokenApplications.set([{ id: 77 } as TokenApplication]);
    const delSpy = jest.spyOn(machineSvc, "deleteAssignMachineToToken");
    const reloadSpy = machineSvc.tokenApplicationResource.reload as jest.Mock;
    reloadSpy.mockClear();

    component.removePasskeyFromMachine();

    expect(delSpy).toHaveBeenCalledWith({
      serial: mockSerial,
      application: "offline",
      mtid: "77"
    });
    expect(reloadSpy).toHaveBeenCalled();
  });

  it("openLostTokenDialog opens the LostToken dialog", () => {
    matDialogOpen.mockClear();
    component.openLostTokenDialog();
    expect(matDialogOpen).toHaveBeenCalledTimes(1);
  });

  it("rolloverToken opens the rollover dialog when a token is present", () => {
    matDialogOpen.mockClear();
    component.rolloverToken();
    expect(matDialogOpen).toHaveBeenCalledTimes(1);
  });

  it("rolloverToken is a no-op when tokenDetails is falsy", () => {
    matDialogOpen.mockClear();
    component.tokenDetails.set(undefined as unknown as TokenDetails);
    component.rolloverToken();
    expect(matDialogOpen).not.toHaveBeenCalled();
  });

  it("reports the restricted token info entries of the token, and nothing without one", () => {
    grantRights(["set"]);
    component.tokenDetails.set({
      ...component.tokenDetails(),
      readonly_info_keys: ["tokenkind", "hashlib"],
      undeletable_info_keys: ["tokenkind"],
      settable_info_keys: ["hashlib"]
    });
    expect(component.readonlyInfoKeys()).toEqual(["tokenkind", "hashlib"]);
    expect(component.undeletableInfoKeys()).toEqual(["tokenkind"]);
    expect(component.settableInfoKeys()).toEqual(["hashlib"]);

    // A token detail without the fields, e.g. from an older server, restricts nothing
    component.tokenDetails.set({ ...component.tokenDetails(), readonly_info_keys: undefined,
      undeletable_info_keys: undefined, settable_info_keys: undefined });
    expect(component.readonlyInfoKeys()).toEqual([]);
    expect(component.undeletableInfoKeys()).toEqual([]);
    expect(component.settableInfoKeys()).toEqual([]);
  });

  it("keeps the settable entries read only without the set right, which POST /token/set requires", () => {
    grantRights(["settokeninfo"]);
    component.tokenDetails.set({
      ...component.tokenDetails(),
      readonly_info_keys: ["tokenkind", "hashlib"],
      settable_info_keys: ["hashlib"]
    });
    fixture.detectChanges();

    expect(component.settableInfoKeys()).toEqual([]);
    const card: DetailsInfoCardComponent = fixture.debugElement.query(
      By.directive(DetailsInfoCardComponent)
    ).componentInstance;
    expect(card.settableKeys()).toEqual([]);

    component.saveInfo({ hashlib: "sha256" });
    expect(tokenSvc.setTokenInfos).toHaveBeenLastCalledWith(
      mockSerial,
      { hashlib: "sha256" },
      ["tokenkind", "hashlib"],
      []
    );
  });

  it("hides the timestamps and the certificate data in the Information card, which other cards show", () => {
    component.infoData.set([
      {
        keyMap: { key: "info", label: "Info" },
        value: {
          creation_date: "2026-12-01", assignment_date: "2026-12-02", last_auth: "2026-12-03",
          pkcs12: "p", certificate: "c", privatekey: "k", custom: "mine"
        },
        isEditing: signal(false)
      }
    ]);
    fixture.detectChanges();

    const keys = Array.from(fixture.nativeElement.querySelectorAll("app-details-info-card dt") as HTMLElement[]).map(
      (dt) => dt.textContent?.trim()
    );
    expect(keys).toEqual(["custom:"]);
  });

  describe("editing the Information card by right", () => {
    const infoCard = (): DetailsInfoCardComponent =>
      fixture.debugElement.query(By.directive(DetailsInfoCardComponent)).componentInstance;
    const showRights = (rights: string[]): void => {
      grantRights(rights);
      component.tokenDetails.set({
        ...component.tokenDetails(),
        readonly_info_keys: ["tokenkind", "hashlib"],
        settable_info_keys: ["hashlib"]
      });
      fixture.detectChanges();
    };

    it("lets an administrator with settokeninfo change every entry the server accepts", () => {
      showRights(["settokeninfo", "set"]);

      expect(infoCard().editable()).toBe(true);
      expect(infoCard().settableOnly()).toBe(false);
    });

    it("lets an administrator with only the set right change the settable entries alone", () => {
      showRights(["set"]);

      expect(infoCard().editable()).toBe(true);
      expect(infoCard().settableOnly()).toBe(true);
      expect(infoCard().settableKeys()).toEqual(["hashlib"]);
    });

    it("offers no editing without either right", () => {
      showRights([]);

      expect(infoCard().editable()).toBe(false);
    });
  });

  describe("rollover button", () => {
    const rolloverButton = (): HTMLButtonElement | undefined =>
      Array.from(fixture.nativeElement.querySelectorAll(".header-status-actions button") as HTMLButtonElement[]).find(
        (button) => button.textContent?.includes("Rollover")
      );
    const showTotpWithRights = (rights: string[]): void => {
      (TestBed.inject(AuthService) as unknown as MockAuthService).authData.set({
        ...MockAuthService.MOCK_AUTH_DATA,
        rights,
        token_rollover: { totp: [""] }
      });
      component.tokenDetails.set({ ...component.tokenDetails(), tokentype: "totp" });
      fixture.detectChanges();
    };

    it("is shown with token_rollover and the right to enroll the token type", () => {
      showTotpWithRights(["token_rollover", "enrollTOTP"]);
      expect(rolloverButton()).toBeDefined();
    });

    it("is hidden without the right to enroll the token type, which the server also requires", () => {
      showTotpWithRights(["token_rollover", "enrollHOTP"]);
      expect(rolloverButton()).toBeUndefined();
    });

    it("is hidden for a type the webui token_rollover policy does not list", () => {
      showTotpWithRights(["token_rollover", "enrollTOTP"]);
      (TestBed.inject(AuthService) as unknown as MockAuthService).authData.update((data) => ({
        ...data!,
        token_rollover: { hotp: [""] }
      }));
      fixture.detectChanges();
      expect(rolloverButton()).toBeUndefined();
    });

    it("is disabled on a revoked token", () => {
      showTotpWithRights(["token_rollover", "enrollTOTP"]);
      expect(rolloverButton()?.disabled).toBe(false);

      component.tokenIsRevoked.set(true);
      fixture.detectChanges();

      expect(rolloverButton()?.disabled).toBe(true);
    });
  });

  it("rolloverTokenTypes contains the expected token types", () => {
    const types = component["rolloverTokenTypes"]() as string[];
    expect(types).toContain("totp");
    expect(types).toContain("hotp");
  });

  it("tokenTypeKey reflects the current tokenType signal", () => {
    component.tokenType.set("yubikey");
    expect(component["tokenTypeKey"]()).toBe("yubikey" as TokenTypeKey);
    component.tokenType.set("daypassword");
    expect(component["tokenTypeKey"]()).toBe("daypassword" as TokenTypeKey);
  });

  describe("machine card", () => {
    it("should show the machines of a hotp token with manage_machine_tokens", () => {
      component.tokenType.set("hotp");
      fixture.detectChanges();
      expect(fixture.nativeElement.querySelector("app-token-details-machine")).not.toBeNull();
    });

    it("should hide the machines of a hotp token without manage_machine_tokens", () => {
      machineSvc.canListTokenApplications.set(false);
      component.tokenType.set("hotp");
      fixture.detectChanges();
      expect(fixture.nativeElement.querySelector("app-token-details-machine")).toBeNull();
    });

    it("moves the focus to the button that adds an assignment again after a card was deleted", async () => {
      jest.spyOn(component["authService"], "actionsAllowed").mockReturnValue(true);
      component.tokenType.set("sshkey");
      fixture.detectChanges();
      const attach = Array.from(
        fixture.nativeElement.querySelectorAll(".header-status-actions button") as HTMLButtonElement[]
      ).find((button) => button.textContent?.includes("Attach to Machine"))!;

      component.focusMachineActionAfterRemoval();
      fixture.detectChanges();
      await fixture.whenStable();
      expect(document.activeElement).not.toBe(attach);

      machineSvc.tokenApplications.set([]);
      fixture.detectChanges();
      await fixture.whenStable();
      await new Promise<void>((resolve) => setTimeout(resolve));

      expect(document.activeElement).toBe(attach);
    });

    it("leaves the focus where the user moved it before the reloaded assignments arrive", async () => {
      jest.spyOn(component["authService"], "actionsAllowed").mockReturnValue(true);
      component.tokenType.set("sshkey");
      fixture.detectChanges();
      const buttons = Array.from(fixture.nativeElement.querySelectorAll("button") as HTMLButtonElement[]);
      const attach = buttons.find((button) => button.textContent?.includes("Attach to Machine"))!;
      const other = buttons.find((button) => button !== attach && !button.disabled)!;

      component.focusMachineActionAfterRemoval();
      fixture.detectChanges();
      await fixture.whenStable();
      other.focus();

      machineSvc.tokenApplications.set([]);
      fixture.detectChanges();
      await fixture.whenStable();
      await new Promise<void>((resolve) => setTimeout(resolve));

      expect(document.activeElement).toBe(other);
    });

    const headerButton = (label: string): HTMLButtonElement =>
      Array.from(fixture.nativeElement.querySelectorAll(".header-status-actions button") as HTMLButtonElement[]).find(
        (button) => button.textContent?.includes(label)
      )!;

    const deliverReloadedApplications = async (applications: TokenApplication[]): Promise<void> => {
      machineSvc.tokenApplications.set(applications);
      fixture.detectChanges();
      await fixture.whenStable();
      await new Promise<void>((resolve) => setTimeout(resolve));
    };

    it("moves the focus to More when the header has moved the button there", async () => {
      jest.spyOn(component["authService"], "actionsAllowed").mockReturnValue(true);
      component.tokenType.set("sshkey");
      fixture.detectChanges();
      headerButton("Attach to Machine").classList.add("sub-overflow-hidden");
      const more = fixture.nativeElement.querySelector(".header-status-actions .overflow-more-btn");
      expect(more).not.toBeNull();

      component.focusMachineActionAfterRemoval();
      await deliverReloadedApplications([]);

      expect(document.activeElement).toBe(more);
    });

    it("moves the focus to the next assignment's card when an HOTP token keeps one", async () => {
      jest.spyOn(component["authService"], "actionsAllowed").mockReturnValue(true);
      jest.spyOn(component["authService"], "actionAllowed").mockReturnValue(true);
      const assignment = (id: number) =>
        ({
          serial: "Mock serial",
          application: "offline",
          type: "hotp",
          id,
          hostname: "",
          options: {}
        }) as TokenApplication;
      machineSvc.tokenApplications.set([assignment(1), assignment(2)]);
      component.tokenType.set("hotp");
      fixture.detectChanges();

      component.focusMachineActionAfterRemoval();
      await deliverReloadedApplications([assignment(2)]);

      const remaining = fixture.nativeElement.querySelector(".machine-panel .details-card-actions button");
      expect(remaining).not.toBeNull();
      expect(document.activeElement).toBe(remaining);
    });

    it("drops a pending focus restore when another token opens", async () => {
      jest.spyOn(component["authService"], "actionsAllowed").mockReturnValue(true);
      component.tokenType.set("sshkey");
      fixture.detectChanges();

      component.focusMachineActionAfterRemoval();
      component.tokenSerial.set("Other serial");
      fixture.detectChanges();
      await fixture.whenStable();
      await deliverReloadedApplications([]);

      expect(document.activeElement).toBe(document.body);
    });
  });

  describe("verify enrollment card", () => {
    const verifyCard = (): HTMLElement | null => fixture.nativeElement.querySelector("app-verify-enrollment");
    const showToken = (tokentype: TokenTypeKey, rollout_state: TokenRolloutState) => {
      component.tokenDetails.set({ ...component.tokenDetails(), tokentype, rollout_state });
      fixture.detectChanges();
    };

    beforeEach(() => {
      jest.spyOn(component["authService"], "actionAllowed").mockImplementation((action) => action === "enrollTOTP");
    });

    it("is shown at the top of the side column while the enrollment waits for its verification", () => {
      showToken("totp", "verify");
      const card = verifyCard();
      expect(card).not.toBeNull();
      expect(card!.parentElement?.classList).toContain("details-column--side");
      expect(card!.parentElement!.firstElementChild).toBe(card);
    });

    it("is hidden without the right to enroll the token type", () => {
      showToken("hotp", "verify");
      expect(verifyCard()).toBeNull();
    });

    it("is hidden once the token is enrolled", () => {
      showToken("totp", "enrolled");
      expect(verifyCard()).toBeNull();
    });
  });

  describe("certificate card", () => {
    const certificateCard = (): HTMLElement | null =>
      fixture.nativeElement.querySelector("app-details-card.details-certificate-area");
    const showToken = (tokentype: TokenTypeKey, rollout_state: TokenRolloutState, info: Record<string, string>) => {
      component.tokenDetails.set({ ...component.tokenDetails(), tokentype, rollout_state, info });
      fixture.detectChanges();
    };

    it("shows the certificate data in a card with a title", () => {
      showToken("certificate", "enrolled", { certificate: "-----BEGIN CERTIFICATE-----" });
      const card = certificateCard();
      expect(card?.querySelector(".details-card-title")?.textContent?.trim()).toBe("Certificate");
      expect(card?.querySelector("app-certificate-data")).not.toBeNull();
    });

    it("shows the card for the hint of a request the CA has not issued", () => {
      showToken("certificate", "pending", {});
      expect(certificateCard()).not.toBeNull();
    });

    it("shows no card without certificate data and without a hint", () => {
      showToken("certificate", "enrolled", {});
      expect(certificateCard()).toBeNull();
    });

    it("shows no card for other token types", () => {
      showToken("hotp", "enrolled", { certificate: "-----BEGIN CERTIFICATE-----" });
      expect(certificateCard()).toBeNull();
    });
  });

  it("attachPasskeyToMachine handles a failed request without reloading", () => {
    const reloadSpy = machineSvc.tokenApplicationResource.reload as jest.Mock;
    reloadSpy.mockClear();
    jest
      .spyOn(machineSvc, "postAssignMachineToToken")
      .mockReturnValueOnce(throwError(() => new Error("boom")));

    expect(() => component.attachPasskeyToMachine()).not.toThrow();
    expect(reloadSpy).not.toHaveBeenCalled();
  });

  it("removePasskeyFromMachine handles a failed request without reloading", () => {
    machineSvc.tokenApplications.set([{ id: 5 } as TokenApplication]);
    const reloadSpy = machineSvc.tokenApplicationResource.reload as jest.Mock;
    reloadSpy.mockClear();
    jest
      .spyOn(machineSvc, "deleteAssignMachineToToken")
      .mockReturnValueOnce(throwError(() => new Error("boom")));

    expect(() => component.removePasskeyFromMachine()).not.toThrow();
    expect(reloadSpy).not.toHaveBeenCalled();
  });

  it("offers the audit log next to the heading instead of among the header actions", () => {
    jest.spyOn(component["authService"], "actionAllowed").mockImplementation((action) => action === "auditlog");
    component.tokenIsActive.set(!component.tokenIsActive());
    fixture.detectChanges();

    const headerButtons = (selector: string): HTMLButtonElement[] =>
      Array.from(fixture.nativeElement.querySelectorAll(selector) as HTMLButtonElement[]);
    const auditButton = headerButtons(".details-header button").find(
      (button) => button.querySelector("mat-icon")?.textContent?.trim() === "receipt_long"
    );
    expect(auditButton?.getAttribute("aria-label")).toBe("Show in audit log");
    const headerLabels = headerButtons(".header-status-actions button").map((button) => button.textContent ?? "");
    expect(headerLabels.some((label) => label.includes("Show in Audit"))).toBe(false);
  });

  it("showTokenAuditLog sets the audit filter with the token serial", () => {
    const auditSvc = TestBed.inject(AuditService) as unknown as MockAuditService;
    component["showTokenAuditLog"]();
    expect(auditSvc.activeFilter().value).toBe(`serial: ${mockSerial}`);
  });

  it("saveAllInlineEdits saves the editing fields and open user/info edits", async () => {
    const handle = { isEditing: signal(true), save: jest.fn(), cancel: jest.fn() };
    component["editRegistry"].register(handle);

    const saveUserSpy = jest.spyOn(component, "saveUser").mockImplementation(() => undefined);
    component.isEditingUser.set(true);

    component.infoChild = {
      canSave: signal(true),
      saveInfo: jest.fn()
    } as unknown as TokenDetailsComponent["infoChild"];
    component.isEditingInfo.set(true);

    await expect(component.saveAllInlineEdits()).resolves.toBe(true);

    expect(handle.save).toHaveBeenCalled();
    expect(saveUserSpy).toHaveBeenCalled();
    expect(component.infoChild!.saveInfo).toHaveBeenCalled();
  });

  describe("validity of the inline edits", () => {
    const registerInvalidField = () => {
      const handle = { isEditing: signal(true), valid: signal(false), save: jest.fn(), cancel: jest.fn() };
      component["editRegistry"].register(handle);
      return handle;
    };

    it("saveAllInlineEdits saves nothing while an inline field is invalid", async () => {
      const handle = registerInvalidField();
      const saveUserSpy = jest.spyOn(component, "saveUser").mockImplementation(() => undefined);
      component.isEditingUser.set(true);

      await expect(component.saveAllInlineEdits()).resolves.toBe(false);

      expect(handle.save).not.toHaveBeenCalled();
      expect(saveUserSpy).not.toHaveBeenCalled();
    });

    it("saveAllInlineEdits saves nothing while the info 'add' row is incomplete", async () => {
      const handle = { isEditing: signal(true), save: jest.fn(), cancel: jest.fn() };
      component["editRegistry"].register(handle);
      component.infoChild = {
        canSave: signal(false),
        saveInfo: jest.fn()
      } as unknown as TokenDetailsComponent["infoChild"];
      component.isEditingInfo.set(true);

      await expect(component.saveAllInlineEdits()).resolves.toBe(false);

      expect(handle.save).not.toHaveBeenCalled();
      expect(component.infoChild!.saveInfo).not.toHaveBeenCalled();
    });

    it("saveAllInlineEdits saves nothing while the user assignment is incomplete", async () => {
      const saveUserSpy = jest.spyOn(component, "saveUser").mockImplementation(() => undefined);
      component.userChild = { canSave: signal(false) } as unknown as TokenDetailsComponent["userChild"];
      component.isEditingUser.set(true);

      await expect(component.saveAllInlineEdits()).resolves.toBe(false);

      expect(saveUserSpy).not.toHaveBeenCalled();
    });

    it("reports the validity to the pending changes service", () => {
      const pending = TestBed.inject(PendingChangesService) as unknown as MockPendingChangesService;
      const validChanges = (pending.registerValidChanges as jest.Mock).mock.calls.at(-1)![0] as () => boolean;
      const hasChanges = (pending.registerHasChanges as jest.Mock).mock.calls.at(-1)![0] as () => boolean;

      expect(validChanges()).toBe(true);
      expect(hasChanges()).toBe(false);

      registerInvalidField();

      expect(validChanges()).toBe(false);
      expect(hasChanges()).toBe(true);
    });
  });

  it("saveAllInlineEdits turns off info editing when no info element exists", async () => {
    component.infoData.set([]);
    component.isEditingInfo.set(true);

    await expect(component.saveAllInlineEdits()).resolves.toBe(true);

    expect(component.isEditingInfo()).toBe(false);
  });

  it("attaches the sticky header directive once the loaded page renders", () => {
    fixture.detectChanges();
    const header = fixture.debugElement.query(By.directive(StickyHeaderDirective));
    expect(header).not.toBeNull();
    expect(header.nativeElement.classList).toContain("sticky-header");
  });

  describe("columns", () => {
    type ColumnName = "info-a" | "info-b" | "side";
    const column = (name: ColumnName): HTMLElement =>
      fixture.nativeElement.querySelector(`.details-grid .details-column--${name}`);
    const cards = (name: ColumnName): string[] =>
      Array.from(column(name).children).map((card) => card.tagName.toLowerCase());

    it("shows the token itself in the first information column", () => {
      component.tokenDetailData.set([
        {
          keyMap: { key: "description", label: "Description", group: "assignment" },
          value: "some description",
          isEditing: signal(false)
        }
      ]);
      fixture.detectChanges();

      expect(cards("info-a")).toEqual([
        "app-token-details-status",
        "app-details-description-card",
        "app-token-details-counters"
      ]);
    });

    it("shows what the token is linked to in the second information column", () => {
      expect(cards("info-b")).toEqual([
        "app-details-user-card",
        "app-token-details-assignments",
        "app-token-details-machine",
        "app-details-info-card"
      ]);
    });

    const showToken = (tokentype: TokenTypeKey, rollout_state: TokenRolloutState = "enrolled") => {
      component.tokenDetails.set({ ...component.tokenDetails(), tokentype, rollout_state });
      fixture.detectChanges();
    };
    const lastCard = (name: ColumnName): string | undefined => cards(name).at(-1);

    it("keeps the Information card at the end of the second column for a token with counters", () => {
      showToken("hotp");

      expect(lastCard("info-b")).toBe("app-details-info-card");
      expect(cards("info-a")).not.toContain("app-details-info-card");
    });

    it.each(["passkey", "webauthn", "push"] as TokenTypeKey[])(
      "moves the Information card to the end of the first column for a %s token, which has no counters",
      (tokentype) => {
        showToken(tokentype);

        expect(lastCard("info-a")).toBe("app-details-info-card");
        expect(cards("info-b")).not.toContain("app-details-info-card");
        // Saving the page's pending edits reaches the card through this query, wherever the card is placed.
        expect(component.infoChild).toBeInstanceOf(DetailsInfoCardComponent);
      }
    );

    it("moves the Information card to the end of the first column while the Certificate card is shown", () => {
      showToken("certificate", "pending");

      expect(cards("info-b")).toContain("app-details-card");
      expect(lastCard("info-a")).toBe("app-details-info-card");
    });

    it("shows the action cards in the side column, after the information", () => {
      expect(cards("side")).toEqual(["app-token-details-actions"]);
      expect(column("info-a").nextElementSibling).toBe(column("info-b"));
      expect(column("info-b").parentElement!.nextElementSibling).toBe(column("side"));
    });
  });
});

describe("TokenDetailsComponent linkedSignal computations", () => {
  let component: TokenDetailsComponent;

  beforeEach(async () => {
    jest.clearAllMocks();
    TestBed.resetTestingModule();

    await TestBed.configureTestingModule({
      imports: [TokenDetailsComponent],
      providers: [
        provideHttpClient(),
        provideHttpClientTesting(),
        { provide: ActivatedRoute, useValue: { params: of({ id: "123" }) } },
        { provide: AuditService, useClass: MockAuditService },
        { provide: TokenService, useClass: MockTokenService },
        { provide: ContainerService, useClass: MockContainerService },
        { provide: ValidateService, useClass: MockValidateService },
        { provide: RealmService, useClass: MockRealmService },
        { provide: TableUtilsService, useClass: MockTableUtilsService },
        { provide: AuthService, useClass: MockAuthService },
        { provide: ContentService, useClass: MockContentService },
        { provide: MachineService, useClass: MockMachineService },
        { provide: PendingChangesService, useClass: MockPendingChangesService },
        { provide: UserService, useClass: MockUserService },
        { provide: MatDialog, useValue: { open: jest.fn() } },
        { provide: Router, useValue: { navigateByUrl: jest.fn().mockResolvedValue(true) } },
        MockLocalService,
        MockNotificationService
      ]
    }).compileComponents();

    const fixture = TestBed.createComponent(TokenDetailsComponent);
    component = fixture.componentInstance;
    fixture.detectChanges();
  });

  it("recomputes empty rows when tokenDetails is cleared", () => {
    component.tokenDetails.set(undefined as unknown as TokenDetails);
    const data = component.tokenDetailData();
    expect(data.length).toBeGreaterThan(0);
    expect(data.every((d) => d.value === "")).toBe(true);

    const info = component.infoData();
    expect(info.length).toBeGreaterThan(0);
    expect(info.every((d) => d.value === "")).toBe(true);

    const user = component.userData();
    expect(user.length).toBeGreaterThan(0);
    expect(user.every((d) => d.value === "")).toBe(true);
  });

  it("formats timestamp info fields from tokenDetails.info", () => {
    component.tokenDetails.set({
      ...component.tokenDetails(),
      info: { creation_date: "2026-01-15T10:00:00Z" } as TokenInfo
    });

    const created = component.tokenDetailData().find((d) => d.keyMap.key === "creation_date");
    expect(created).toBeDefined();
    expect(typeof created!.value).toBe("string");
    expect(created!.value).not.toBe("");
    expect(created!.value).not.toBe("2026-01-15T10:00:00Z");
  });

  it("keeps the raw value when the timestamp string is unparseable", () => {
    component.tokenDetails.set({
      ...component.tokenDetails(),
      info: { creation_date: "not-a-date" } as TokenInfo
    });

    const created = component.tokenDetailData().find((d) => d.keyMap.key === "creation_date");
    expect(created?.value).toBe("not-a-date");
  });

  it("omits timestamp fields entirely when info value is empty string", () => {
    component.tokenDetails.set({
      ...component.tokenDetails(),
      info: { creation_date: "" } as TokenInfo
    });

    const created = component.tokenDetailData().find((d) => d.keyMap.key === "creation_date");
    expect(created).toBeUndefined();
  });
});
