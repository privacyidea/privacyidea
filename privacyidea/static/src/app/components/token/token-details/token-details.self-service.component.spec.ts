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
import { MatDialog } from "@angular/material/dialog";
import { ActivatedRoute, Router } from "@angular/router";
import { AuditService } from "@services/audit/audit.service";
import { AuthService } from "@services/auth/auth.service";
import { ContainerService } from "@services/container/container.service";
import { ContentService } from "@services/content/content.service";
import { MachineService } from "@services/machine/machine.service";
import { PendingChangesService } from "@services/pending-changes/pending-changes.service";
import { RealmService } from "@services/realm/realm.service";
import { TableUtilsService } from "@services/table-utils/table-utils.service";
import { TokenService } from "@services/token/token.service";
import { UserService } from "@services/user/user.service";
import { ValidateService } from "@services/validate/validate.service";
import {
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
import { MockAuthService } from "@testing/mock-services/mock-auth-service";
import { of } from "rxjs";
import { ROUTE_PATHS } from "@app/route_paths";
import { TokenDetailsComponent } from "./token-details.component";
import { TokenDetailsSelfServiceComponent } from "./token-details.self-service.component";
import { By } from "@angular/platform-browser";
import { OverflowNavDirective } from "@components/shared/directives/overflow-nav/overflow-nav.directive";

describe("TokenDetailsSelfServiceComponent", () => {
  let fixture: ComponentFixture<TokenDetailsSelfServiceComponent>;
  let component: TokenDetailsSelfServiceComponent;
  // The serial the mocked detail resource answers with, which the route serial has to equal.
  let mockSerial: string;

  beforeEach(async () => {
    jest.clearAllMocks();

    await TestBed.configureTestingModule({
      imports: [TokenDetailsSelfServiceComponent],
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

    mockSerial = (
      (TestBed.inject(TokenService) as unknown as MockTokenService).tokenDetailResource.value() as {
        result: { value: { tokens: { serial: string }[] } };
      }
    ).result.value.tokens[0].serial;

    fixture = TestBed.createComponent(TokenDetailsSelfServiceComponent);
    component = fixture.componentInstance;

    component.tokenSerial = signal(mockSerial);
    component.tokenIsActive = signal(true);
    component.tokenIsRevoked = signal(false);
    component.infoData = signal([
      { keyMap: { key: "info", label: "Info" }, value: { key1: "value1" }, isEditing: signal(false) }
    ]);
    component.tokenDetailData = signal([
      {
        keyMap: { key: "container_serial", label: "Container", group: "assignment" },
        value: "container1",
        isEditing: signal(false)
      }
    ]);

    fixture.detectChanges();
  });

  it("creates and renders the self-service template", () => {
    expect(component).toBeInstanceOf(TokenDetailsComponent);
    expect(fixture.nativeElement.textContent).toContain(mockSerial);
  });

  it("shows the description at the top of the second information column, where the admin page has the user", () => {
    component.tokenDetailData.set([
      {
        keyMap: { key: "description", label: "Description", group: "assignment" },
        value: "some description",
        isEditing: signal(false)
      }
    ]);
    fixture.detectChanges();

    const cards = (column: string): string[] =>
      Array.from(fixture.nativeElement.querySelector(`.details-column--${column}`).children as HTMLCollection).map(
        (card) => card.tagName.toLowerCase()
      );
    expect(cards("info-a")).not.toContain("app-details-description-card");
    expect(cards("info-b")[0]).toBe("app-details-description-card");
  });

  it("moves the Information card to the end of the first column for a token without counters", () => {
    const lastCard = (column: string): string | undefined =>
      Array.from(fixture.nativeElement.querySelector(`.details-column--${column}`).children as HTMLCollection)
        .map((card) => card.tagName.toLowerCase())
        .at(-1);
    expect(lastCard("info-b")).toBe("app-details-info-card");

    component.tokenDetails.set({ ...component.tokenDetails(), tokentype: "passkey" });
    fixture.detectChanges();

    expect(lastCard("info-a")).toBe("app-details-info-card");
    expect(lastCard("info-b")).not.toBe("app-details-info-card");
  });

  it("shows a spinner instead of the page until the token details have loaded", () => {
    const tokenService = TestBed.inject(TokenService) as unknown as MockTokenService;
    grantRights(["disable", "revoke", "unassign", "delete"]);
    tokenService.tokenDetailResource.value.set(undefined as never);
    tokenService.tokenDetailResource.isLoading.set(true);
    fixture.detectChanges();

    expect(fixture.nativeElement.querySelector("mat-progress-spinner")).not.toBeNull();
    expect(fixture.nativeElement.querySelector(".header-status-actions")).toBeNull();
  });

  it("shows the not-found notice naming the serial, without header and actions, when the answer holds no token", () => {
    const tokenService = TestBed.inject(TokenService) as unknown as MockTokenService;
    grantRights(["disable", "revoke", "unassign", "delete"]);
    tokenService.tokenDetailResource.set(MockPiResponse.fromValue({ count: 0, current: 1, tokens: [] }) as never);
    fixture.detectChanges();

    expect(fixture.nativeElement.querySelector("app-details-not-found h2").textContent.trim()).toBe("Token not found");
    expect(fixture.nativeElement.querySelector("app-details-not-found p").textContent).toContain(
      `The token with the serial ${mockSerial} does not exist or you are not allowed to see it.`
    );
    expect(fixture.nativeElement.querySelector(".details-header")).toBeNull();
    expect(fixture.nativeElement.querySelector(".header-status-actions")).toBeNull();
  });

  it("offers the scroll-to-top button on its scroll container", () => {
    expect(fixture.nativeElement.querySelector(".details-container .scroll-to-top-fab")).not.toBeNull();
  });

  const grantRights = (rights: string[]): void => {
    (TestBed.inject(AuthService) as unknown as MockAuthService).authData.set({
      ...MockAuthService.MOCK_AUTH_DATA,
      role: "user",
      rights
    });
    fixture.detectChanges();
  };
  const closeDialogWith = (result: boolean | undefined): void => {
    (TestBed.inject(MatDialog).open as jest.Mock).mockReturnValue({ afterClosed: () => of(result) });
  };
  const headerButton = (label: string): HTMLButtonElement | undefined =>
    Array.from(fixture.nativeElement.querySelectorAll(".header-status-actions button") as HTMLButtonElement[]).find(
      (button) =>
        button.textContent?.replace(button.querySelector("mat-icon")?.textContent ?? "", "").trim() === label
    );

  it("moves the header actions that do not fit into More, like the administrator page", () => {
    grantRights(["disable", "revoke", "unassign", "delete"]);

    const row = fixture.debugElement.query(By.directive(OverflowNavDirective));
    expect(row).not.toBeNull();
    expect(row.nativeElement.classList).toContain("header-status-actions");
  });

  describe("activating, deactivating and revoking the token", () => {
    it("offers no header action without the rights", () => {
      grantRights([]);

      expect(fixture.nativeElement.querySelector(".header-status-actions")).toBeNull();
    });

    it("offers Deactivate for an active token with the disable right and toggles it", () => {
      const tokenService = TestBed.inject(TokenService) as unknown as MockTokenService;
      grantRights(["disable"]);

      headerButton("Deactivate")!.click();

      expect(tokenService.toggleActive).toHaveBeenCalledWith(mockSerial, true);
    });

    it("offers Activate for an inactive token only with the enable right", () => {
      component.tokenIsActive.set(false);
      grantRights(["disable"]);
      expect(headerButton("Activate")).toBeUndefined();

      grantRights(["enable"]);
      expect(headerButton("Activate")).toBeDefined();
    });

    it("revokes after the confirmation", () => {
      const tokenService = TestBed.inject(TokenService) as unknown as MockTokenService;
      grantRights(["revoke"]);
      closeDialogWith(true);

      headerButton("Revoke")!.click();

      expect(tokenService.revokeToken).toHaveBeenCalledWith(mockSerial);
    });

    it("disables Deactivate and Revoke on a revoked token", () => {
      component.tokenIsRevoked.set(true);
      grantRights(["disable", "revoke"]);

      expect(headerButton("Deactivate")?.disabled).toBe(true);
      expect(headerButton("Revoke")?.disabled).toBe(true);
    });
  });

  it("offers Rollover with token_rollover and the right to enroll the token type", () => {
    (TestBed.inject(AuthService) as unknown as MockAuthService).authData.set({
      ...MockAuthService.MOCK_AUTH_DATA,
      role: "user",
      rights: ["token_rollover", "enrollTOTP"],
      token_rollover: { totp: [""] }
    });
    component.tokenDetails.set({ ...component.tokenDetails(), tokentype: "totp" });
    fixture.detectChanges();
    expect(headerButton("Rollover")).toBeDefined();

    grantRights(["token_rollover"]);
    expect(headerButton("Rollover")).toBeUndefined();
  });

  it("disables Rollover on a revoked token", () => {
    (TestBed.inject(AuthService) as unknown as MockAuthService).authData.set({
      ...MockAuthService.MOCK_AUTH_DATA,
      role: "user",
      rights: ["token_rollover", "enrollTOTP"],
      token_rollover: { totp: [""] }
    });
    component.tokenDetails.set({ ...component.tokenDetails(), tokentype: "totp" });
    fixture.detectChanges();
    expect(headerButton("Rollover")?.disabled).toBe(false);

    component.tokenIsRevoked.set(true);
    fixture.detectChanges();

    expect(headerButton("Rollover")?.disabled).toBe(true);
  });

  describe("unassigning the token", () => {

    it("offers the Unassign button only with the unassign right", () => {
      grantRights([]);
      expect(headerButton("Unassign")).toBeUndefined();

      grantRights(["unassign"]);
      expect(headerButton("Unassign")).toBeDefined();
    });

    it("disables Unassign on a revoked token", () => {
      grantRights(["unassign"]);
      expect(headerButton("Unassign")?.disabled).toBe(false);

      component.tokenIsRevoked.set(true);
      fixture.detectChanges();

      expect(headerButton("Unassign")?.disabled).toBe(true);
    });

    it("unassigns after the confirmation and goes to the token list", () => {
      const tokenService = TestBed.inject(TokenService) as unknown as MockTokenService;
      const router = TestBed.inject(Router) as unknown as { navigateByUrl: jest.Mock };
      grantRights(["unassign"]);
      closeDialogWith(true);

      headerButton("Unassign")!.click();

      expect(tokenService.unassignUser).toHaveBeenCalledWith(mockSerial);
      expect(router.navigateByUrl).toHaveBeenCalledWith(ROUTE_PATHS.TOKENS);
      expect(component.tokenSerial()).toBe("");
    });

    it("does nothing when the confirmation is dismissed", () => {
      const tokenService = TestBed.inject(TokenService) as unknown as MockTokenService;
      grantRights(["unassign"]);
      closeDialogWith(undefined);

      headerButton("Unassign")!.click();

      expect(tokenService.unassignUser).not.toHaveBeenCalled();
    });
  });

  describe("certificate card", () => {
    const certificateCard = (): HTMLElement | null =>
      fixture.nativeElement.querySelector("app-details-card.details-certificate-area");

    it("shows the certificate data of the user's certificate token", () => {
      component.tokenDetails.set({
        ...component.tokenDetails(),
        tokentype: "certificate",
        rollout_state: "enrolled",
        info: { certificate: "-----BEGIN CERTIFICATE-----", pkcs12: "MIIK" }
      });
      fixture.detectChanges();

      const cardText = certificateCard()?.textContent ?? "";
      expect(cardText).toContain("Download Certificate");
      expect(cardText).toContain("Download PKCS#12 File");
      expect(cardText).toContain("Certificate (PEM)");
    });

    it("shows no card when hide_tokeninfo removed the certificate and the PKCS#12 file", () => {
      component.tokenDetails.set({
        ...component.tokenDetails(),
        tokentype: "certificate",
        rollout_state: "enrolled",
        info: {}
      });
      fixture.detectChanges();

      expect(certificateCard()).toBeNull();
    });
  });

  it("renders the passkey test for a passkey token", () => {
    component.tokenType.set("passkey");
    fixture.detectChanges();

    expect(fixture.nativeElement.querySelector("app-test-passkey-action button")).not.toBeNull();
  });
});
