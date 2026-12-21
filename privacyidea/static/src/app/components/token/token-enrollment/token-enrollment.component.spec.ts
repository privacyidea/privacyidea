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
import { signal, WritableSignal } from "@angular/core";
import { ComponentFixture, TestBed } from "@angular/core/testing";

import { provideHttpClient } from "@angular/common/http";
import { HttpTestingController, provideHttpClientTesting } from "@angular/common/http/testing";
import {
  EnrollmentResponse,
  TokenApiPayloadMapper,
  TokenEnrollmentData
} from "@app/mappers/token-api-payload/_token-api-payload.mapper";
import { ENROLLMENT_CANCELLED } from "@components/token/token-enrollment/token-enrollment.constants";
import { ContainerCreateDialogComponent } from "@components/container/container-create-dialog/container-create-dialog.component";
import { TokenCompleteEnrollmentTwoStepComponent } from "@components/token/token-enrollment/token-complete-enrollment-two-step/token-complete-enrollment-two-step.component";
import { TokenEnrollmentSuccessComponent } from "@components/token/token-enrollment/token-enrollment-success/token-enrollment-success.component";
import { TokenVerifyEnrollmentComponent } from "@components/token/token-enrollment/token-verify-enrollment/token-verify-enrollment.component";
import { environment } from "@env/environment";
import { MockMatDialogRef } from "@testing/mock-mat-dialog-ref";
import { AuthData, AuthService } from "@services/auth/auth.service";
import { ContainerService } from "@services/container/container.service";
import { ContentService } from "@services/content/content.service";
import { DialogService } from "@services/dialog/dialog.service";
import { LocalService } from "@services/local/local.service";
import { NotificationService } from "@services/notification/notification.service";
import { PendingChangesService } from "@services/pending-changes/pending-changes.service";
import { RealmService } from "@services/realm/realm.service";
import { SystemService } from "@services/system/system.service";
import { EnrollTokenArguments, TokenService, TokenType, TokenTypeKey } from "@services/token/token.service";
import { UserData, UserService } from "@services/user/user.service";
import { VersioningService } from "@services/version/version.service";
import {
  MockContainerService,
  MockContentService,
  MockLocalService,
  MockNotificationService,
  MockRealmService,
  MockSystemService,
  MockTokenService,
  MockUserService,
  MockVersioningService
} from "@testing/mock-services";
import { clearOverlays, flushFixture, pickOption, typeInto } from "@testing/enroll-form-dom";
import { MockAuthService } from "@testing/mock-services/mock-auth-service";
import { MockDialogService } from "@testing/mock-services/mock-dialog-service";
import { MockPendingChangesService } from "@testing/mock-services/mock-pending-changes-service";
import { of } from "rxjs";
import { EnrollHotpComponent } from "./enroll-hotp/enroll-hotp.component";
import { EnrollMotpComponent } from "./enroll-motp/enroll-motp.component";
import { TokenEnrollmentComponent } from "./token-enrollment.component";
import {
  NO_QR_CODE_TOKEN_TYPES,
  NO_REGENERATE_TOKEN_TYPES,
  REGENERATE_AS_VALUES_TOKEN_TYPES
} from "./token-enrollment.constants";
import { TokenCompleteEnrollmentPushComponent } from "./token-complete-enrollment-push/token-complete-enrollment-push.component";
import { TokenEnrollmentDialogComponent } from "./token-enrollment-dialog/token-enrollment-dialog.component";
import { TokenEnrollmentSelfServiceComponent } from "./token-enrollment.self-service.component";
import { TokenEnrollmentWizardComponent } from "./token-enrollment.wizard.component";
import { TokenEnrollmentSuccessWizardComponent } from "./token-enrollment-success/token-enrollment-success.wizard.component";
import { TokenEnrollmentTypeSelectorComponent } from "./token-enrollment-type-selector/token-enrollment-type-selector.component";
import { MatTooltip } from "@angular/material/tooltip";
import { By } from "@angular/platform-browser";
import { AXE_TIMEOUT, axe } from "@testing/axe";

// Mock token enroll strategy
function installStrategy(component: TokenEnrollmentComponent, strategy: unknown): void {
  const withDefaults = strategy ? { enrollmentBlockedReason: signal(null), ...(strategy as object) } : strategy;
  Object.defineProperty(component, "enrollSwitch", {
    value: () => ({ currentStrategy: () => withDefaults }),
    configurable: true
  });
}

describe("TokenEnrollmentComponent", () => {
  let fixture: ComponentFixture<TokenEnrollmentComponent>;
  let component: TokenEnrollmentComponent;
  let tokenService: MockTokenService;
  let userService: MockUserService;
  let notificationServiceMock: MockNotificationService;
  let dialogServiceMock: MockDialogService;
  // How often the enrollment dialog was opened; each enrollment runs all its steps in one.
  const enrollmentDialogsOpened = () =>
    dialogServiceMock.openDialog.mock.calls.filter(([args]) => args.component === TokenEnrollmentDialogComponent)
      .length;
  let authServiceMock: MockAuthService;
  let pendingChangesService: MockPendingChangesService;
  let httpTestingController: HttpTestingController;

  beforeAll(() => {
    Object.defineProperty(window, "matchMedia", {
      writable: true,
      value: (q: string) => ({
        matches: false,
        media: q,
        onchange: null,
        addListener: jest.fn(),
        removeListener: jest.fn(),
        addEventListener: jest.fn(),
        removeEventListener: jest.fn(),
        dispatchEvent: jest.fn()
      })
    });

    class IO {
      observe = jest.fn();
      disconnect = jest.fn();
    }

    (globalThis as unknown as { IntersectionObserver: typeof IO }).IntersectionObserver = IO;
  });

  beforeEach(async () => {
    await TestBed.configureTestingModule({
      imports: [TokenEnrollmentComponent],
      providers: [
        provideHttpClient(),
        provideHttpClientTesting(),
        MockLocalService,
        MockNotificationService,
        { provide: LocalService, useExisting: MockLocalService },
        { provide: NotificationService, useExisting: MockNotificationService },
        { provide: ContainerService, useClass: MockContainerService },
        { provide: RealmService, useClass: MockRealmService },
        { provide: SystemService, useClass: MockSystemService },
        { provide: UserService, useClass: MockUserService },
        { provide: TokenService, useClass: MockTokenService },
        { provide: ContentService, useClass: MockContentService },
        { provide: AuthService, useClass: MockAuthService },
        { provide: VersioningService, useClass: MockVersioningService },
        { provide: DialogService, useClass: MockDialogService },
        { provide: PendingChangesService, useClass: MockPendingChangesService }
      ]
    }).compileComponents();

    fixture = TestBed.createComponent(TokenEnrollmentComponent);
    component = fixture.componentInstance;

    tokenService = TestBed.inject(TokenService) as unknown as MockTokenService;
    userService = TestBed.inject(UserService) as unknown as MockUserService;
    notificationServiceMock = TestBed.inject(NotificationService) as unknown as MockNotificationService;
    dialogServiceMock = TestBed.inject(DialogService) as unknown as MockDialogService;
    authServiceMock = TestBed.inject(AuthService) as unknown as MockAuthService;
    pendingChangesService = TestBed.inject(PendingChangesService) as unknown as MockPendingChangesService;
    httpTestingController = TestBed.inject(HttpTestingController);

    fixture.detectChanges();
  });

  afterEach(() => {
    httpTestingController.verify();
    jest.clearAllMocks();
  });

  it("creates", () => {
    expect(component).toBeTruthy();
  });

  it("creates self service", () => {
    const selfFixture = TestBed.createComponent(TokenEnrollmentSelfServiceComponent);
    expect(selfFixture.componentInstance).toBeTruthy();
  });

  it("formatDateTimeOffset builds the expected ISO-ish string", () => {
    const d = new Date("2025-09-10T00:00:00Z");
    const result = component.formatDateTimeOffset(d, "08:05", "+02:00");
    expect(result).toBe("2025-09-10T08:05+0200");
  });

  it("no default values for validity period", () => {
    expect(component.selectedStartDate()).toBeNull();
    expect(component.selectedEndDate()).toBeNull();
  });

  it("repeatPinForm is invalid when PINs differ and valid when equal", () => {
    component.setPin.set("1234");
    component.repeatPin.set("9999");
    expect(component.repeatPinForm().valid()).toBe(false);
    expect(
      component
        .repeatPinForm()
        .errors()
        .some((e) => e.kind === "pinMismatch")
    ).toBe(true);

    component.repeatPin.set("1234");
    expect(component.repeatPinForm().valid()).toBe(true);
  });

  it("isUserRequired depends on selected token type", () => {
    tokenService.selectedTokenType.set({ key: "hotp", name: "HOTP", info: "", text: "HOTP" });
    expect(component.isUserRequired()).toBe(false);

    tokenService.selectedTokenType.set({ key: "webauthn", name: "Webauthn", info: "", text: "WebAuthn" });
    expect(component.isUserRequired()).toBe(true);

    tokenService.selectedTokenType.set({ key: "passkey", name: "Passkey", info: "", text: "Passkey" });
    expect(component.isUserRequired()).toBe(true);

    tokenService.selectedTokenType.set({ key: "certificate", name: "Certificate", info: "", text: "Cert" });
    expect(component.isUserRequired()).toBe(true);
  });

  describe("enrollToken()", () => {
    it("snacks and returns when no token type selected", async () => {
      tokenService.selectedTokenType.set("" as unknown as TokenType);

      await component.enrollToken();

      expect(notificationServiceMock.warning).toHaveBeenCalledWith("Please select a token type.", {
        persistent: false
      });
    });

    it("snacks with a warning that times out when the selected type has no enrollment action", async () => {
      tokenService.selectedTokenType.set({ key: "hotp", name: "HOTP", info: "", text: "" });
      userService.selectedUser.set(null);
      installStrategy(component, undefined);
      jest.spyOn(component, "isFormInvalid").mockReturnValue(false);

      expect(await component.enrollToken()).toBe(false);

      expect(notificationServiceMock.warning).toHaveBeenCalledWith(
        "Enrollment action is not available for the selected token type.",
        { persistent: false }
      );
    });

    it("snacks once when user is required but missing", async () => {
      tokenService.selectedTokenType.set({ key: "webauthn", name: "Webauthn", info: "", text: "" });
      userService.selectedUser.set(null);

      component.setPin.set("1234");
      component.repeatPin.set("1234");
      userService.selectedUserRealm.set("realm1");
      userService.selectionFilter.set("alice");

      await component.enrollToken();

      expect(notificationServiceMock.warning).toHaveBeenCalledTimes(1);
      expect(notificationServiceMock.warning).toHaveBeenCalledWith(
        "Please fill in all required fields or correct invalid entries.",
        { persistent: false }
      );
    });

    it("snacks once when form is invalid (e.g., PIN mismatch)", async () => {
      tokenService.selectedTokenType.set({ key: "hotp", name: "HOTP", info: "", text: "" });
      userService.selectedUser.set(null);

      component.setPin.set("1234");
      component.repeatPin.set("9999");

      await component.enrollToken();

      expect(notificationServiceMock.warning).toHaveBeenCalledTimes(1);
      expect(notificationServiceMock.warning).toHaveBeenCalledWith(
        "Please fill in all required fields or correct invalid entries.",
        { persistent: false }
      );
    });

    it("blocks Enroll and marks form invalid when the selected type has no enrollment component", async () => {
      tokenService.selectedTokenType.set({
        key: "custom_plugin_type",
        name: "Custom Type",
        info: "",
        text: ""
      } as unknown as TokenType);
      fixture.detectChanges();
      await fixture.whenStable();

      expect(component.enrollmentBlockedReason()).not.toBeNull();
      expect(component.isFormInvalid()).toBe(true);
    });

    it("shows the success step of a created token whatever the page selects meanwhile", () => {
      // The page switched to a type that needs a user, but the token was enrolled without one.
      tokenService.selectedTokenType.set({ key: "webauthn", name: "Webauthn", info: "", text: "" });
      const response = { detail: { rollout_state: "enrolled" } } as unknown as EnrollmentResponse;
      component.enrollmentFlow.start({
        response,
        enrollParameters: {} as unknown as EnrollTokenArguments,
        tokenType: "hotp"
      });

      component.enrollmentFlow.continue(response);

      expect(notificationServiceMock.warning).not.toHaveBeenCalled();
      expect(component.enrollmentFlow.stepComponent()).toBe(TokenEnrollmentSuccessComponent);
    });

    it("Default values for enrollment", () => {
      const enrollmentArgsGetterSpy = jest.fn().mockReturnValue({ data: {}, mapper: {} });
      installStrategy(component, { buildEnrollmentArgs: enrollmentArgsGetterSpy });

      component.enrollToken();

      const expected_parameters = {
        type: "hotp",
        description: "",
        containerSerial: "",
        validityPeriodStart: "",
        validityPeriodEnd: "",
        user: "",
        realm: "",
        onlyAddToRealm: false,
        pin: "",
        serial: null
      };
      expect(enrollmentArgsGetterSpy).toHaveBeenCalledWith(expected_parameters);
    });

    // A token type that is enrolled without a PIN hides the fields, so a PIN left over from
    // another type neither travels with the request nor blocks it through the repeat mismatch
    // it can no longer show.
    it("Does not submit a PIN for a token type that is enrolled without one", () => {
      const enrollmentArgsGetterSpy = jest.fn().mockReturnValue({ data: {}, mapper: {} });
      installStrategy(component, { buildEnrollmentArgs: enrollmentArgsGetterSpy });
      component.setPin.set("1234");
      component.repeatPin.set("");
      tokenService.selectedTokenType.set({ key: "sshkey", name: "SSH Key", info: "", text: "" });

      component.enrollToken();

      expect(component["showPinFields"]()).toBe(false);
      expect(component.isFormInvalid()).toBe(false);
      expect(enrollmentArgsGetterSpy).toHaveBeenCalledWith(expect.objectContaining({ pin: "" }));
    });

    it.each([
      [["container_add_token"], "CONT0001"],
      [["container_list"], ""]
    ])("with the rights %j submits the preset container %j", (rights, containerSerial) => {
      const enrollmentArgsGetterSpy = jest.fn().mockReturnValue({ data: {}, mapper: {} });
      installStrategy(component, { buildEnrollmentArgs: enrollmentArgsGetterSpy });
      authServiceMock.authData.set({ ...authServiceMock.authData()!, rights });
      component.selectedContainer.set("CONT0001");

      component.enrollToken();

      expect(enrollmentArgsGetterSpy).toHaveBeenCalledWith(expect.objectContaining({ containerSerial }));
    });

    it("Submits the PIN and enforces the repeat for a type that uses one", () => {
      const enrollmentArgsGetterSpy = jest.fn().mockReturnValue({ data: {}, mapper: {} });
      installStrategy(component, { buildEnrollmentArgs: enrollmentArgsGetterSpy });
      component.setPin.set("1234");
      component.repeatPin.set("");
      tokenService.selectedTokenType.set({ key: "hotp", name: "HOTP", info: "", text: "" });

      expect(component["showPinFields"]()).toBe(true);
      expect(component.isFormInvalid()).toBe(true);

      component.repeatPin.set("1234");

      expect(component.isFormInvalid()).toBe(false);
      component.enrollToken();
      expect(enrollmentArgsGetterSpy).toHaveBeenCalledWith(expect.objectContaining({ pin: "1234" }));
    });

    it("Treats the form as invalid while the token type reports its enrollment as blocked", () => {
      // A fresh instance: installStrategy swaps in an untracked function, so it must precede the first evaluation.
      const blockedComponent = TestBed.createComponent(TokenEnrollmentComponent).componentInstance;
      installStrategy(blockedComponent, {
        buildEnrollmentArgs: jest.fn(),
        enrollmentBlockedReason: signal("no right")
      });

      expect(blockedComponent.isFormInvalid()).toBe(true);
      expect(blockedComponent.enrollmentBlockedReason()).toBe("no right");
    });

    it("Hands the blocking reason to the enroll button of the type selector", () => {
      const blockedFixture = TestBed.createComponent(TokenEnrollmentComponent);
      blockedFixture.componentInstance.enrollmentBlockedReason = signal("no right");
      blockedFixture.detectChanges();

      const selector = blockedFixture.debugElement.query(By.directive(TokenEnrollmentTypeSelectorComponent));
      expect(selector.componentInstance.enrollBlockedReason()).toBe("no right");
    });

    it("names the blocking reason when the blocked Enroll button is clicked", async () => {
      const blockedFixture = TestBed.createComponent(TokenEnrollmentComponent);
      blockedFixture.componentInstance.enrollmentBlockedReason = signal("no right");
      blockedFixture.detectChanges();
      tokenService.selectedTokenType.set({ key: "hotp", name: "HOTP", info: "", text: "" });
      tokenService.enrollToken.mockClear();
      notificationServiceMock.warning.mockClear();

      const button: HTMLButtonElement = blockedFixture.nativeElement.querySelector("button[type='submit']");
      expect(button.disabled).toBe(false);
      expect(button.getAttribute("aria-disabled")).toBeNull();
      button.click();
      await blockedFixture.whenStable();

      expect(tokenService.enrollToken).not.toHaveBeenCalled();
      expect(notificationServiceMock.warning).toHaveBeenCalledTimes(1);
      expect(notificationServiceMock.warning).toHaveBeenCalledWith("no right", { persistent: false });
    });

    it("Setting validity dates works", () => {
      const enrollmentArgsGetterSpy = jest.fn().mockReturnValue({ data: {}, mapper: {} });
      installStrategy(component, { buildEnrollmentArgs: enrollmentArgsGetterSpy });
      component.selectedStartDate.set(new Date("2026-01-01"));
      component.selectedEndDate.set(new Date("2026-12-31"));

      component.enrollToken();

      const expected_parameters = {
        type: "hotp",
        description: "",
        containerSerial: "",
        validityPeriodStart: "2026-01-01T00:00+0000",
        validityPeriodEnd: "2026-12-31T23:59+0000",
        user: "",
        realm: "",
        onlyAddToRealm: false,
        pin: "",
        serial: null
      };
      expect(enrollmentArgsGetterSpy).toHaveBeenCalledWith(expected_parameters);
    });

    describe("enrollment flows", () => {
      it("Simple enrollment only opens last step dialog", async () => {
        tokenService.selectedTokenType.set({ key: "totp", name: "TOTP", info: "", text: "" });
        const enrollmentArgsGetterFn = jest.fn().mockReturnValue({
          data: { type: "totp" },
          mapper: jest.fn().mockReturnValue({ type: "totp" }) as unknown as TokenApiPayloadMapper<TokenEnrollmentData>
        });
        installStrategy(component, { buildEnrollmentArgs: enrollmentArgsGetterFn });

        // Simulate 2-step init enrollment response
        const enrollResponse = {
          result: { status: true },
          detail: { serial: "TOTP0123456", googleurl: { img: "", value: "" } }
        };
        tokenService.enrollToken.mockReturnValueOnce(of(enrollResponse));

        // Call enrollToken (should open last step dialog)
        await component.enrollToken();

        expect(enrollmentArgsGetterFn).toHaveBeenCalledTimes(1);
        expect(component.enrollmentFlow.dialogData()?.response).toBe(enrollResponse);

        expect(tokenService.enrollToken).toHaveBeenCalled();
        expect(enrollmentDialogsOpened()).toBe(1);
        expect(component.enrollmentFlow.stepComponent()).toBe(TokenEnrollmentSuccessComponent);
      });

      it("shows the token type's first step in the enrollment dialog and resets after deleting the token", async () => {
        tokenService.selectedTokenType.set({ key: "push", name: "Push", info: "", text: "" });
        const firstStep = jest.fn().mockReturnValue({ kind: "push" });
        installStrategy(component, {
          buildEnrollmentArgs: jest.fn().mockReturnValue({
            data: { type: "push" },
            mapper: jest.fn() as unknown as TokenApiPayloadMapper<TokenEnrollmentData>
          }),
          firstStep
        });
        const firstResponse = { result: { status: true }, detail: { serial: "PIPU0001", rollout_state: "clientwait" } };
        tokenService.enrollToken.mockReturnValueOnce(of(firstResponse));

        const result = await component.enrollToken();

        expect(result).toBe(true);
        expect(firstStep).toHaveBeenCalledWith(firstResponse, { type: "push" });
        expect(enrollmentDialogsOpened()).toBe(1);
        expect(component.enrollmentFlow.stepComponent()).toBe(TokenCompleteEnrollmentPushComponent);

        component.enrollmentFlow.finishStep(ENROLLMENT_CANCELLED);

        expect(component.enrollmentFlow.dialogData()).toBeNull();
      });

      it("leaves the page with Save only once the enrollment dialog is closed", async () => {
        tokenService.selectedTokenType.set({ key: "push", name: "Push", info: "", text: "" });
        installStrategy(component, {
          buildEnrollmentArgs: jest.fn().mockReturnValue({
            data: { type: "push" },
            mapper: jest.fn() as unknown as TokenApiPayloadMapper<TokenEnrollmentData>
          }),
          firstStep: jest.fn().mockReturnValue({ kind: "push" })
        });
        tokenService.enrollToken.mockReturnValueOnce(
          of({ result: { status: true }, detail: { serial: "PIPU0001", rollout_state: "clientwait" } })
        );
        const save = (pendingChangesService.registerSave as jest.Mock).mock.calls.at(-1)[0] as () => Promise<boolean>;
        let saved: boolean | undefined;

        void save().then((result) => (saved = result));
        await new Promise((resolve) => setTimeout(resolve));
        expect(enrollmentDialogsOpened()).toBe(1);
        expect(saved).toBeUndefined();

        component.enrollmentFlow.close();
        await new Promise((resolve) => setTimeout(resolve));
        expect(saved).toBe(true);
      });

      it("resets the pending enrollment when the complete dialog cancels it", async () => {
        tokenService.selectedTokenType.set({ key: "hotp", name: "HOTP", info: "", text: "" });
        installStrategy(component, {
          buildEnrollmentArgs: jest.fn().mockReturnValue({
            data: { type: "hotp" },
            mapper: jest.fn() as unknown as TokenApiPayloadMapper<TokenEnrollmentData>
          })
        });
        tokenService.enrollToken.mockReturnValueOnce(
          of({ result: { status: true }, detail: { serial: "OATH0001", rollout_state: "clientwait" } })
        );

        await component.enrollToken();
        expect(component.enrollmentFlow.stepComponent()).toBe(TokenCompleteEnrollmentTwoStepComponent);
        component.enrollmentFlow.finishStep(ENROLLMENT_CANCELLED);

        expect(component.enrollmentFlow.dialogData()).toBeNull();
      });

      it("resets the pending enrollment when the verify dialog cancels it", async () => {
        tokenService.selectedTokenType.set({ key: "hotp", name: "HOTP", info: "", text: "" });
        installStrategy(component, {
          buildEnrollmentArgs: jest.fn().mockReturnValue({
            data: { type: "hotp" },
            mapper: jest.fn() as unknown as TokenApiPayloadMapper<TokenEnrollmentData>
          })
        });
        tokenService.enrollToken.mockReturnValueOnce(
          of({ result: { status: true }, detail: { serial: "OATH0002", verify: { message: "Enter OTP" } } })
        );

        await component.enrollToken();
        expect(component.enrollmentFlow.stepComponent()).toBe(TokenVerifyEnrollmentComponent);
        component.enrollmentFlow.finishStep(ENROLLMENT_CANCELLED);

        expect(component.enrollmentFlow.dialogData()).toBeNull();
      });

      it("Strategy with showEnrollDataInLastStep false hides the enroll data in the last step dialog", async () => {
        tokenService.selectedTokenType.set({ key: "push", name: "Push", info: "", text: "" });
        const enrollmentArgsGetterFn = jest.fn().mockReturnValue({
          data: { type: "push" },
          mapper: jest.fn().mockReturnValue({ type: "push" }) as unknown as TokenApiPayloadMapper<TokenEnrollmentData>
        });
        installStrategy(component, {
          buildEnrollmentArgs: enrollmentArgsGetterFn,
          showEnrollDataInLastStep: false
        });

        const enrollResponse = {
          result: { status: true },
          detail: { serial: "PIPU0001", rollout_state: "enrolled", pushurl: { img: "img", value: "url" } }
        };
        tokenService.enrollToken.mockReturnValueOnce(of(enrollResponse));

        await component.enrollToken();

        expect(component.enrollmentFlow.dialogData()?.showEnrollData).toBe(false);
        expect(component.enrollmentFlow.stepComponent()).toBe(TokenEnrollmentSuccessComponent);
      });

      it("passes the enrolled token type to the dialogs, not the selected one", async () => {
        tokenService.selectedTokenType.set({ key: "hotp", name: "HOTP", info: "", text: "" });
        const enrollmentArgsGetterFn = jest.fn().mockReturnValue({
          data: { type: "email" },
          mapper: jest.fn().mockReturnValue({ type: "email" }) as unknown as TokenApiPayloadMapper<TokenEnrollmentData>
        });
        installStrategy(component, { buildEnrollmentArgs: enrollmentArgsGetterFn });
        tokenService.enrollToken.mockReturnValueOnce(
          of({ result: { status: true }, detail: { serial: "PIEM0001", rollout_state: "enrolled" } })
        );

        await component.enrollToken();

        expect(component.enrollmentFlow.dialogData()?.tokenType).toBe("email");
        expect(component.enrollmentFlow.dialogData()?.wizard).toBe(false);
      });

      it("tells the dialogs that they belong to the wizard and opens the wizard success dialog", async () => {
        const wizardComponent = TestBed.createComponent(TokenEnrollmentWizardComponent).componentInstance;
        tokenService.selectedTokenType.set({ key: "hotp", name: "HOTP", info: "", text: "" });
        installStrategy(wizardComponent, {
          buildEnrollmentArgs: jest.fn().mockReturnValue({
            data: { type: "hotp" },
            mapper: jest.fn() as unknown as TokenApiPayloadMapper<TokenEnrollmentData>
          })
        });
        tokenService.enrollToken.mockReturnValueOnce(
          of({ result: { status: true }, detail: { serial: "OATH0001", rollout_state: "enrolled" } })
        );

        await wizardComponent.enrollToken();

        expect(wizardComponent.enrollmentFlow.dialogData()?.wizard).toBe(true);
        expect(wizardComponent.enrollmentFlow.stepComponent()).toBe(TokenEnrollmentSuccessWizardComponent);
      });

      it("Strategy with showEnrollDataInLastStep true keeps the enroll data in the last step dialog", async () => {
        tokenService.selectedTokenType.set({ key: "totp", name: "TOTP", info: "", text: "" });
        const enrollmentArgsGetterFn = jest.fn().mockReturnValue({
          data: { type: "totp" },
          mapper: jest.fn().mockReturnValue({ type: "totp" }) as unknown as TokenApiPayloadMapper<TokenEnrollmentData>
        });
        installStrategy(component, {
          buildEnrollmentArgs: enrollmentArgsGetterFn,
          showEnrollDataInLastStep: true
        });

        const enrollResponse = {
          result: { status: true },
          detail: { serial: "TOTP0123456", googleurl: { img: "", value: "" } }
        };
        tokenService.enrollToken.mockReturnValueOnce(of(enrollResponse));

        await component.enrollToken();

        expect(component.enrollmentFlow.dialogData()?.showEnrollData).toBe(true);
        expect(component.enrollmentFlow.stepComponent()).toBe(TokenEnrollmentSuccessComponent);
      });

      it("enrolls only one token while the request runs, and disables Enroll Token meanwhile", async () => {
        tokenService.selectedTokenType.set({ key: "hotp", name: "HOTP", info: "", text: "" });
        installStrategy(component, {
          buildEnrollmentArgs: jest.fn().mockReturnValue({
            data: { type: "hotp" },
            mapper: jest.fn() as unknown as TokenApiPayloadMapper<TokenEnrollmentData>
          })
        });
        let answer!: (response: unknown) => void;
        tokenService.enrollToken.mockReturnValue(new Promise((resolve) => (answer = resolve)));

        const first = component.enrollToken();
        await expect(component.enrollToken()).resolves.toBe(false);
        fixture.detectChanges();

        expect(tokenService.enrollToken).toHaveBeenCalledTimes(1);
        const button: HTMLButtonElement = fixture.nativeElement.querySelector("button[type='submit']");
        expect(button.getAttribute("aria-disabled")).toBe("true");

        answer({ result: { status: true }, detail: { serial: "OATH0001", rollout_state: "enrolled" } });
        await expect(first).resolves.toBe(true);
        fixture.detectChanges();
        expect(button.getAttribute("aria-disabled")).toBeNull();
      });

      // enrollToken() of the token service reports the failure itself. The component used to
      // notify a second time and then re-await the rejected promise, which aborted the rest
      // of the method with an unhandled rejection.
      it("returns false on a rejected enrollment without notifying twice", async () => {
        tokenService.selectedTokenType.set({ key: "hotp", name: "HOTP", info: "", text: "" });
        component.setPin.set("1111");
        component.repeatPin.set("1111");

        const error = { error: { result: { error: { message: "nope" } } } };
        const enrollmentArgsGetterFn = jest.fn().mockReturnValue({});
        installStrategy(component, { buildEnrollmentArgs: enrollmentArgsGetterFn });
        tokenService.enrollToken.mockReturnValue(Promise.reject(error));

        await expect(component.enrollToken()).resolves.toBe(false);

        expect(notificationServiceMock.error).not.toHaveBeenCalled();
      });

      it("keeps the unsaved-changes guard when the enrollment request fails", async () => {
        tokenService.selectedTokenType.set({ key: "hotp", name: "HOTP", info: "", text: "" });
        installStrategy(component, {
          buildEnrollmentArgs: jest.fn().mockReturnValue({
            data: { type: "hotp" },
            mapper: jest.fn() as unknown as TokenApiPayloadMapper<TokenEnrollmentData>
          })
        });
        tokenService.enrollToken.mockReturnValue(Promise.reject(new Error("rejected")));
        pendingChangesService.clearAllRegistrations.mockClear();

        await expect(component.enrollToken()).resolves.toBe(false);

        expect(pendingChangesService.clearAllRegistrations).not.toHaveBeenCalled();
      });

      it("warns once when the strategy cannot build the enrollment arguments", async () => {
        tokenService.selectedTokenType.set({ key: "hotp", name: "HOTP", info: "", text: "" });
        installStrategy(component, { buildEnrollmentArgs: jest.fn().mockReturnValue(null) });

        await expect(component.enrollToken()).resolves.toBe(false);

        expect(notificationServiceMock.warning).toHaveBeenCalledTimes(1);
        expect(notificationServiceMock.warning).toHaveBeenCalledWith(
          "Please fill in all required fields or correct invalid entries.",
          { persistent: false }
        );
        expect(tokenService.enrollToken).not.toHaveBeenCalled();
      });

      it("Two step enrollment: complete dialog -> last step dialog", async () => {
        tokenService.selectedTokenType.set({ key: "totp", name: "TOTP", info: "", text: "" });
        const enrollmentArgsGetterFn = jest.fn().mockReturnValue({
          data: { type: "totp" },
          mapper: jest.fn().mockReturnValue({
            type: "totp",
            "2stepinit": true
          }) as unknown as TokenApiPayloadMapper<TokenEnrollmentData>
        });
        installStrategy(component, { buildEnrollmentArgs: enrollmentArgsGetterFn });

        // Simulate 2-step init enrollment response
        const twoStepDetail = {
          serial: "TOTP0123456",
          "2step_output": 64,
          "2step_difficulty": 10000,
          "2step_salt": 1,
          googleurl: { img: "", value: "" },
          rollout_state: "clientwait"
        };
        const enrollResponse = { result: { status: true }, detail: twoStepDetail, type: "hotp" };
        tokenService.enrollToken.mockReturnValueOnce(of(enrollResponse));

        const completeDetail = { serial: "TOTP0123456", googleurl: { img: "", value: "" }, rollout_state: "" };
        const completeResponse = { result: { status: true }, detail: completeDetail, type: "hotp" };

        await component.enrollToken();

        expect(tokenService.enrollToken).toHaveBeenCalled();
        expect(component.enrollmentFlow.stepComponent()).toBe(TokenCompleteEnrollmentTwoStepComponent);
        expect(component.enrollmentFlow.dialogData()?.response).toBe(enrollResponse);

        component.enrollmentFlow.finishStep(completeResponse as unknown as EnrollmentResponse);

        // No verification was asked for, so the success step follows in the same dialog.
        expect(component.enrollmentFlow.stepComponent()).toBe(TokenEnrollmentSuccessComponent);
        expect(component.enrollmentFlow.dialogData()?.response).toBe(completeResponse);
        expect(enrollmentDialogsOpened()).toBe(1);
      });

      it("Two step + verify enrollment: complete dialog -> verify dialog -> last step dialog", async () => {
        tokenService.selectedTokenType.set({ key: "totp", name: "TOTP", info: "", text: "" });
        const enrollmentArgsGetterFn = jest.fn().mockReturnValue({
          data: { type: "totp" },
          mapper: jest.fn().mockReturnValue({
            type: "totp",
            "2stepinit": true
          }) as unknown as TokenApiPayloadMapper<TokenEnrollmentData>
        });
        installStrategy(component, { buildEnrollmentArgs: enrollmentArgsGetterFn });

        // Simulate 2-step init enrollment response
        const twoStepDetail = {
          serial: "TOTP0123456",
          "2step_output": 64,
          "2step_difficulty": 10000,
          "2step_salt": 1,
          googleurl: { img: "", value: "" },
          rollout_state: "clientwait"
        };
        const enrollResponse = { result: { status: true }, detail: twoStepDetail };
        tokenService.enrollToken.mockReturnValueOnce(of(enrollResponse));

        const completeDetail = {
          serial: "TOTP0123456",
          googleurl: { img: "", value: "" },
          rollout_state: "verify",
          verify: { message: "Please enter a valid OTP value of the new token" }
        };
        const completeResponse = { result: { status: true }, detail: completeDetail };
        const verifyResponse = {
          result: { status: true },
          detail: { serial: "TOTP0123456", rollout_state: "enrolled" }
        };

        await component.enrollToken();
        expect(component.enrollmentFlow.stepComponent()).toBe(TokenCompleteEnrollmentTwoStepComponent);

        component.enrollmentFlow.finishStep(completeResponse as unknown as EnrollmentResponse);
        expect(component.enrollmentFlow.stepComponent()).toBe(TokenVerifyEnrollmentComponent);
        expect(component.enrollmentFlow.dialogData()?.response).toBe(completeResponse);

        component.enrollmentFlow.finishStep(verifyResponse as unknown as EnrollmentResponse);
        expect(component.enrollmentFlow.stepComponent()).toBe(TokenEnrollmentSuccessComponent);
        expect(component.enrollmentFlow.dialogData()?.response).toBe(verifyResponse);
        expect(enrollmentDialogsOpened()).toBe(1);
      });

      it("Verify enrollment: verify dialog -> last step dialog", async () => {
        tokenService.selectedTokenType.set({ key: "totp", name: "TOTP", info: "", text: "" });
        const enrollmentArgsGetterFn = jest.fn().mockReturnValue({
          data: { type: "totp" },
          mapper: jest.fn().mockReturnValue({ type: "totp" }) as unknown as TokenApiPayloadMapper<TokenEnrollmentData>
        });
        installStrategy(component, { buildEnrollmentArgs: enrollmentArgsGetterFn });

        // Simulate init enrollment response
        const completeDetail = {
          serial: "TOTP0123456",
          googleurl: { img: "", value: "" },
          rollout_state: "verify",
          verify: { message: "Please enter a valid OTP value of the new token" }
        };
        const enrollResponse = { result: { status: true }, detail: completeDetail };
        tokenService.enrollToken.mockReturnValueOnce(of(enrollResponse));

        const verifyResponse = {
          result: { status: true },
          detail: { serial: "TOTP0123456", rollout_state: "enrolled" }
        };

        await component.enrollToken();
        expect(component.enrollmentFlow.stepComponent()).toBe(TokenVerifyEnrollmentComponent);
        expect(component.enrollmentFlow.dialogData()?.response).toBe(enrollResponse);

        component.enrollmentFlow.finishStep(verifyResponse as unknown as EnrollmentResponse);
        expect(component.enrollmentFlow.stepComponent()).toBe(TokenEnrollmentSuccessComponent);
        expect(component.enrollmentFlow.dialogData()?.response).toBe(verifyResponse);
        expect(enrollmentDialogsOpened()).toBe(1);
      });
    });
  });

  describe("open/reopen dialog flows", () => {
    it("stores the response and opens the last step dialog", () => {
      tokenService.selectedTokenType.set({ key: "hotp", name: "HOTP", info: "", text: "" });
      component.enrollmentFlow.dialogData.set({
        response: {} as unknown as EnrollmentResponse,
        enrollParameters: {} as unknown as EnrollTokenArguments,
        tokenType: "hotp"
      });
      const response = { detail: {} } as unknown as EnrollmentResponse;
      component.enrollmentFlow.continue(response);

      expect(enrollmentDialogsOpened()).toBe(1);
      expect(component.enrollmentFlow.stepComponent()).toBe(TokenEnrollmentSuccessComponent);
      expect(component.enrollmentFlow.dialogData()?.tokenType).toBe("hotp");
      expect(component.enrollmentFlow.dialogData()?.response).toEqual(response);
    });

    describe("input reset after enrollment", () => {
      const lastStepData = () => ({
        response: {} as unknown as EnrollmentResponse,
        enrollParameters: {} as unknown as EnrollTokenArguments,
        tokenType: "hotp"
      });
      const fillInputs = (c: TokenEnrollmentComponent) => {
        c.descriptionForm().controlValue.set("my token");
        c.setPin.set("1234");
        c.repeatPin.set("1234");
        c.selectedStartDate.set(new Date());
        c.selectedEndTime.set("12:00");
      };
      // Finishes the enrollment, which opens the last step dialog.
      const openLastStep = (c: TokenEnrollmentComponent) =>
        c.enrollmentFlow.continue({ detail: {} } as unknown as EnrollmentResponse);
      const strategyArgs = (type: string) =>
        jest.fn().mockReturnValue({
          data: { type },
          mapper: jest.fn() as unknown as TokenApiPayloadMapper<TokenEnrollmentData>
        });

      it("resets the inputs when the last step dialog of a new enrollment opens", () => {
        component.enrollmentFlow.dialogData.set(lastStepData());
        component["inputsResetPending"] = true;
        fillInputs(component);
        const generation = component["inputsGeneration"]();

        openLastStep(component);

        expect(component.description()).toBe("");
        expect(component.setPin()).toBe("");
        expect(component.repeatPin()).toBe("");
        expect(component.selectedStartDate()).toBeNull();
        expect(component.selectedEndTime()).toBe("23:59");
        expect(component.isDirty()).toBe(false);
        expect(component["inputsGeneration"]()).toBe(generation + 1);
      });

      it("keeps the inputs for the next token when the last step dialog is reopened", () => {
        component.enrollmentFlow.dialogData.set(lastStepData());
        component["inputsResetPending"] = true;
        openLastStep(component);
        fillInputs(component);
        const generation = component["inputsGeneration"]();

        openLastStep(component);

        expect(component.description()).toBe("my token");
        expect(component.setPin()).toBe("1234");
        expect(component["inputsGeneration"]()).toBe(generation);
      });

      it("registers the unsaved-changes guard again for the next token", () => {
        component.enrollmentFlow.dialogData.set(lastStepData());
        component["inputsResetPending"] = true;
        (pendingChangesService.registerHasChanges as jest.Mock).mockClear();

        openLastStep(component);

        expect(pendingChangesService.registerHasChanges).toHaveBeenCalledTimes(1);
        const hasChanges = (pendingChangesService.registerHasChanges as jest.Mock).mock.calls[0][0] as () => boolean;
        expect(hasChanges()).toBe(false);
        component.descriptionForm().controlValue.set("next token");
        expect(hasChanges()).toBe(true);
      });

      it("keeps the container but does not report it as an unsaved change", () => {
        component.enrollmentFlow.dialogData.set(lastStepData());
        component["inputsResetPending"] = true;
        component.selectedContainerForm().controlValue.set("CONT-7");
        expect(component.selectedContainerForm().dirty()).toBe(true);

        openLastStep(component);

        expect(component.selectedContainer()).toBe("CONT-7");
        expect(component.isDirty()).toBe(false);
      });

      it("does not reset after a cancelled enrollment", () => {
        component["inputsResetPending"] = true;
        component.resetEnrollment();
        component.enrollmentFlow.dialogData.set(lastStepData());
        fillInputs(component);

        openLastStep(component);

        expect(component.description()).toBe("my token");
      });

      it("resets the inputs in self service", () => {
        const selfComponent = TestBed.createComponent(TokenEnrollmentSelfServiceComponent).componentInstance;
        selfComponent.enrollmentFlow.dialogData.set(lastStepData());
        selfComponent["inputsResetPending"] = true;
        fillInputs(selfComponent);

        openLastStep(selfComponent);

        expect(dialogServiceMock.openDialog).toHaveBeenCalled();
        expect(selfComponent.description()).toBe("");
        expect(selfComponent.setPin()).toBe("");
      });

      it("keeps the inputs in the wizard", () => {
        const wizardComponent = TestBed.createComponent(TokenEnrollmentWizardComponent).componentInstance;
        wizardComponent.enrollmentFlow.dialogData.set(lastStepData());
        wizardComponent["inputsResetPending"] = true;
        fillInputs(wizardComponent);
        const generation = wizardComponent["inputsGeneration"]();

        openLastStep(wizardComponent);

        expect(dialogServiceMock.openDialog).toHaveBeenCalled();
        expect(wizardComponent.description()).toBe("my token");
        expect(wizardComponent.setPin()).toBe("1234");
        expect(wizardComponent["inputsGeneration"]()).toBe(generation);
      });

      it("resets all inputs when the push step is closed before the app registered the token", async () => {
        tokenService.selectedTokenType.set({ key: "push", name: "Push", info: "", text: "" });
        installStrategy(component, {
          buildEnrollmentArgs: strategyArgs("push"),
          firstStep: () => ({ kind: "push" })
        });
        tokenService.enrollToken.mockReturnValueOnce(
          of({ result: { status: true }, detail: { serial: "PIPU0002", rollout_state: "clientwait" } })
        );
        component.descriptionForm().controlValue.set("first token");
        const generation = component["inputsGeneration"]();
        pendingChangesService.clearAllRegistrations.mockClear();
        (pendingChangesService.registerHasChanges as jest.Mock).mockClear();

        await component.enrollToken();

        expect(component.enrollmentFlow.stepComponent()).toBe(TokenCompleteEnrollmentPushComponent);
        expect(pendingChangesService.clearAllRegistrations).toHaveBeenCalledTimes(1);
        expect(pendingChangesService.registerHasChanges).not.toHaveBeenCalled();

        (pendingChangesService.registerHasChanges as jest.Mock).mockClear();
        component.enrollmentFlow.close();

        expect(component.description()).toBe("");
        // The flow holds the first step, so the type-specific inputs can be created anew.
        expect(component["inputsGeneration"]()).toBe(generation + 1);
        expect(pendingChangesService.registerHasChanges).toHaveBeenCalledTimes(1);
        expect(component.canReopenEnrollmentDialog()).toBe(true);
      });

      it("keeps the inputs for the next token when a push enrollment finishes on reopen", async () => {
        tokenService.selectedTokenType.set({ key: "push", name: "Push", info: "", text: "" });
        const enrolledResponse = {
          result: { status: true },
          detail: { serial: "PIPU0003", rollout_state: "enrolled" }
        } as unknown as EnrollmentResponse;
        installStrategy(component, {
          buildEnrollmentArgs: strategyArgs("push"),
          firstStep: () => ({ kind: "push" })
        });
        tokenService.enrollToken.mockReturnValueOnce(
          of({ result: { status: true }, detail: { serial: "PIPU0003", rollout_state: "clientwait" } })
        );
        await component.enrollToken();
        component.enrollmentFlow.close();
        component.descriptionForm().controlValue.set("next token");
        component.setPin.set("5678");
        component.repeatPin.set("5678");
        dialogServiceMock.openDialog.mockClear();

        component.reopenEnrollmentDialog();

        expect(enrollmentDialogsOpened()).toBe(1);
        expect(component.enrollmentFlow.stepComponent()).toBe(TokenCompleteEnrollmentPushComponent);
        expect(component.enrollmentFlow.reopened).toBe(true);

        component.enrollmentFlow.finishStep(enrolledResponse);

        expect(component.enrollmentFlow.stepComponent()).toBe(TokenEnrollmentSuccessComponent);
        expect(component.description()).toBe("next token");
        expect(component.setPin()).toBe("5678");

        // The next reopen shows the success step and does not poll again.
        component.enrollmentFlow.close();
        dialogServiceMock.openDialog.mockClear();
        component.reopenEnrollmentDialog();
        expect(enrollmentDialogsOpened()).toBe(1);
        expect(component.enrollmentFlow.stepComponent()).toBe(TokenEnrollmentSuccessComponent);
      });

      it("offers no reopen once a FIDO2 registration is closed", async () => {
        installStrategy(component, {
          buildEnrollmentArgs: strategyArgs("passkey"),
          firstStep: () => ({ kind: "fido2", register: () => new Promise(() => undefined) })
        });
        tokenService.enrollToken.mockReturnValueOnce(
          of({ result: { status: true }, detail: { serial: "PIPK0001", rollout_state: "clientwait" } })
        );
        await component.enrollToken();
        expect(component.canReopenEnrollmentDialog()).toBe(true);

        component.enrollmentFlow.close();

        expect(component.canReopenEnrollmentDialog()).toBe(false);
      });

      it("resets the inputs when the verify dialog closes before the verification", async () => {
        installStrategy(component, { buildEnrollmentArgs: strategyArgs("hotp") });
        tokenService.enrollToken.mockReturnValueOnce(
          of({ result: { status: true }, detail: { serial: "OATH0003", verify: { message: "Enter OTP" } } })
        );
        component.descriptionForm().controlValue.set("first token");
        const generation = component["inputsGeneration"]();

        await component.enrollToken();
        expect(component.enrollmentFlow.stepComponent()).toBe(TokenVerifyEnrollmentComponent);
        component.enrollmentFlow.close();

        expect(component.description()).toBe("");
        // No reopen action depends on the HOTP inputs, so they are created anew.
        expect(component["inputsGeneration"]()).toBe(generation + 1);
        expect(component.enrollmentFlow.dialogData()).not.toBeNull();
      });
    });

    it("reopenEnrollmentDialog: reopens with the regenerated response instead of the initial one", async () => {
      tokenService.selectedTokenType.set({ key: "totp", name: "TOTP", info: "", text: "" });
      installStrategy(component, {
        buildEnrollmentArgs: jest.fn().mockReturnValue({
          data: { type: "totp" },
          mapper: jest.fn() as unknown as TokenApiPayloadMapper<TokenEnrollmentData>
        })
      });
      const enrollResponse = {
        result: { status: true },
        detail: { serial: "TOTP0001", googleurl: { img: "initial-img", value: "initial-url" } }
      } as unknown as EnrollmentResponse;
      tokenService.enrollToken.mockReturnValueOnce(of(enrollResponse));
      await component.enrollToken();

      const regenerated = {
        result: { status: true },
        detail: { serial: "TOTP0001", googleurl: { img: "regenerated-img", value: "regenerated-url" } }
      } as unknown as EnrollmentResponse;
      component.enrollmentFlow.dialogData()?.onEnrollmentResponseChange?.(regenerated);

      expect(component.enrollmentFlow.dialogData()?.response).toBe(regenerated);

      component.enrollmentFlow.close();
      dialogServiceMock.openDialog.mockClear();
      component.reopenEnrollmentDialog();

      expect(enrollmentDialogsOpened()).toBe(1);
      expect(component.enrollmentFlow.stepComponent()).toBe(TokenEnrollmentSuccessComponent);
      expect(component.enrollmentFlow.dialogData()?.response).toBe(regenerated);
    });

    it("reopenEnrollmentDialog: falls back to last-step data", () => {
      tokenService.selectedTokenType.set({ key: "hotp", name: "HOTP", info: "", text: "" });
      component.enrollmentFlow.dialogData.set({
        tokenType: "hotp",
        response: { result: {}, detail: {} } as unknown as EnrollmentResponse,
        enrollParameters: {} as unknown as EnrollTokenArguments
      });

      component.reopenEnrollmentDialog();
      expect(dialogServiceMock.openDialog).toHaveBeenCalledTimes(1);
      expect(enrollmentDialogsOpened()).toBe(1);
      expect(component.enrollmentFlow.stepComponent()).toBe(TokenEnrollmentSuccessComponent);
    });
  });

  describe("openContainerCreateDialog()", () => {
    it("passes the selected user to the dialog and preselects the created container", () => {
      userService.selectedUser.set({ username: "alice" } as unknown as UserData);
      userService.selectedUserRealm.set("realm1");

      (component as unknown as { openContainerCreateDialog: () => void }).openContainerCreateDialog();

      expect(dialogServiceMock.openDialog).toHaveBeenCalledWith(
        expect.objectContaining({
          component: ContainerCreateDialogComponent,
          data: { username: "alice", userRealm: "realm1", checkUserAssignment: true }
        })
      );
      const dialogRef = dialogServiceMock.openDialog.mock.results[0].value as MockMatDialogRef<unknown, string>;
      dialogRef.close("CONT-NEW");

      expect(component.selectedContainer()).toBe("CONT-NEW");
      expect(component.isDirty()).toBe(true);
    });

    it("passes no user to the dialog when none is selected and keeps the selection on cancel", () => {
      userService.selectedUser.set(null);
      component.selectedContainer.set("CONT-OLD");

      (component as unknown as { openContainerCreateDialog: () => void }).openContainerCreateDialog();

      expect(dialogServiceMock.openDialog).toHaveBeenCalledWith(
        expect.objectContaining({
          data: { username: undefined, userRealm: undefined, checkUserAssignment: true }
        })
      );
      const dialogRef = dialogServiceMock.openDialog.mock.results[0].value as MockMatDialogRef<unknown, string>;
      dialogRef.close(undefined);

      expect(component.selectedContainer()).toBe("CONT-OLD");
    });
  });

  describe("ngOnInit subscriptions", () => {
    it("selectedContainer signal updates containerService.selectedContainer", () => {
      const containers = TestBed.inject(ContainerService) as unknown as MockContainerService;

      component.selectedContainer.set("CONT-9");
      component.ngOnInit();
      component.selectedContainer.set("CONT-42");
      fixture.detectChanges();

      expect(containers.selectedContainerSerial()).toBe("CONT-42");
    });
  });

  describe("authenticator app QR codes", () => {
    const withQrCode = () =>
      authServiceMock.authData.set({
        ...authServiceMock.authData(),
        qr_image_android: "data:image/png;base64,AAA",
        qr_url_android: "https://example.com/android"
      } as AuthData);
    const select = (key: TokenTypeKey) => tokenService.selectedTokenType.set({ key, name: key, info: "", text: key });
    const codes = (root: HTMLElement) => root.querySelector("app-authenticator-app-qr-codes");

    it.each<TokenTypeKey>(["hotp", "totp", "daypassword", "push"])(
      "shows them on the enrollment page for %s",
      (key) => {
        withQrCode();
        select(key);
        fixture.detectChanges();

        expect(codes(fixture.nativeElement)).not.toBeNull();
        expect(
          codes(fixture.nativeElement)!.querySelector(".authenticator-app-qr-caption a")!.getAttribute("href")
        ).toBe("https://example.com/android");
      }
    );

    // The codes are the last block of the form content, after every section of the page.
    const expectAtTheEnd = (root: HTMLElement) => {
      const content = codes(root)!.parentElement!;
      expect(content.classList).toContain("enroll-sections");
      expect(content.lastElementChild).toBe(codes(root));
      expect(content.querySelectorAll(":scope > *").length).toBeGreaterThan(2);
    };

    it("puts them after the last section of the admin page", () => {
      withQrCode();
      select("totp");
      fixture.detectChanges();

      expectAtTheEnd(fixture.nativeElement);
      const accordion = fixture.nativeElement.querySelector("mat-accordion");
      expect(
        accordion.compareDocumentPosition(codes(fixture.nativeElement)!) & Node.DOCUMENT_POSITION_FOLLOWING
      ).toBeTruthy();
    });

    it("puts them after the last section of the self-service page", () => {
      withQrCode();
      select("totp");
      const selfFixture = TestBed.createComponent(TokenEnrollmentSelfServiceComponent);
      selfFixture.detectChanges();

      expectAtTheEnd(selfFixture.nativeElement);
      const description = selfFixture.nativeElement.querySelector("textarea");
      expect(
        description.compareDocumentPosition(codes(selfFixture.nativeElement)!) & Node.DOCUMENT_POSITION_FOLLOWING
      ).toBeTruthy();
    });

    it("shows them on the self-service enrollment page", () => {
      withQrCode();
      select("totp");
      const selfFixture = TestBed.createComponent(TokenEnrollmentSelfServiceComponent);
      selfFixture.detectChanges();

      expect(codes(selfFixture.nativeElement)).not.toBeNull();
    });

    it("leaves them out for other token types", () => {
      withQrCode();
      select("spass");
      fixture.detectChanges();

      expect(codes(fixture.nativeElement)).toBeNull();
    });

    it("leaves them out when no image is configured", () => {
      select("hotp");
      fixture.detectChanges();

      expect(codes(fixture.nativeElement)?.querySelector("li") ?? null).toBeNull();
    });

    it("puts the heading Authenticator App above them on the admin and the self-service page", () => {
      const headings = (root: HTMLElement) =>
        Array.from(root.querySelectorAll("h4")).filter((h) => h.textContent!.trim() === "Authenticator App");
      withQrCode();
      select("totp");
      fixture.detectChanges();
      const selfFixture = TestBed.createComponent(TokenEnrollmentSelfServiceComponent);
      selfFixture.detectChanges();

      [fixture, selfFixture].forEach((f) => {
        const first = codes(f.nativeElement)!.firstElementChild!;
        expect(first.tagName).toBe("H4");
        expect(first.textContent!.trim()).toBe("Authenticator App");
        expect(headings(f.nativeElement).length).toBe(1);
      });

      authServiceMock.authData.set({ ...authServiceMock.authData(), qr_image_android: null } as unknown as AuthData);
      fixture.detectChanges();
      selfFixture.detectChanges();
      expect(headings(fixture.nativeElement).length).toBe(0);
      expect(headings(selfFixture.nativeElement).length).toBe(0);
    });

    // The wizard enrolls the default token type, so the type selected in the token service must not decide.
    const openWizard = (defaultType: TokenTypeKey, selected: TokenTypeKey) => {
      select(selected);
      authServiceMock.authData.set({ ...authServiceMock.authData(), default_tokentype: defaultType } as AuthData);
      const wizardFixture = TestBed.createComponent(TokenEnrollmentWizardComponent);
      wizardFixture.detectChanges();
      httpTestingController.match(() => true).forEach((request) => request.flush(""));
      wizardFixture.detectChanges();
      expect(wizardFixture.nativeElement.querySelector("app-enroll-token-type-switch")).not.toBeNull();
      return wizardFixture.nativeElement as HTMLElement;
    };

    it.each<TokenTypeKey>(["hotp", "totp", "daypassword", "push"])(
      "shows them in the wizard for the default token type %s",
      (defaultType) => {
        withQrCode();
        const root = openWizard(defaultType, "spass");

        const wizardCodes = codes(root)!;
        expect(wizardCodes).not.toBeNull();
        expect(wizardCodes.querySelector("li")).not.toBeNull();
        expect(wizardCodes.firstElementChild!.tagName).toBe("H4");
        expect(wizardCodes.firstElementChild!.textContent!.trim()).toBe("Authenticator App");
      }
    );

    it("leaves them out in the wizard for other default token types", () => {
      withQrCode();
      const root = openWizard("spass", "hotp");

      expect(codes(root)).toBeNull();
      expect(Array.from(root.querySelectorAll("h4")).some((h) => h.textContent!.includes("Authenticator App"))).toBe(
        false
      );
    });

    it("shows no heading in the wizard without an image", () => {
      const root = openWizard("hotp", "hotp");

      expect(Array.from(root.querySelectorAll("h4")).some((h) => h.textContent!.includes("Authenticator App"))).toBe(
        false
      );
    });
  });

  describe("wizard", () => {
    let wizardFixture: ComponentFixture<TokenEnrollmentWizardComponent>;
    let wizardComponent: TokenEnrollmentWizardComponent;

    beforeEach(() => {
      wizardFixture = TestBed.createComponent(TokenEnrollmentWizardComponent);
      wizardComponent = wizardFixture.componentInstance;
    });

    it("creates", () => {
      expect(wizardComponent).toBeTruthy();
      wizardFixture.detectChanges();
      const req = httpTestingController.expectOne(
        environment.proxyUrl + "/static/public/customize/token-enrollment.wizard.pre.top.html"
      );
      req.flush("");
      const req2 = httpTestingController.expectOne(
        environment.proxyUrl + "/static/public/customize/token-enrollment.wizard.pre.bottom.html"
      );
      req2.flush("");
    });

    it("keeps the enroll button enabled and shows the blocking reason on it", () => {
      // Set before the first render so isFormInvalid picks it up.
      wizardComponent.enrollmentBlockedReason = signal("no right");
      wizardFixture.detectChanges();
      httpTestingController
        .expectOne(environment.proxyUrl + "/static/public/customize/token-enrollment.wizard.pre.top.html")
        .flush("");
      httpTestingController
        .expectOne(environment.proxyUrl + "/static/public/customize/token-enrollment.wizard.pre.bottom.html")
        .flush("");
      wizardFixture.detectChanges();

      const button: HTMLButtonElement = wizardFixture.nativeElement.querySelector("button[type='submit']");
      expect(button.disabled).toBe(false);
      expect(button.getAttribute("aria-disabled")).toBeNull();
      const tooltip = wizardFixture.debugElement.query(By.css("button[type='submit']")).injector.get(MatTooltip);
      expect(tooltip.disabled).toBe(false);
      expect(tooltip.message).toBe("no right");
    });

    it("show default content if no custom content is defined", () => {
      authServiceMock.authData.set({
        ...authServiceMock.authData()!,
        token_wizard: true
      });
      wizardFixture.detectChanges();
      const req = httpTestingController.expectOne(
        environment.proxyUrl + "/static/public/customize/token-enrollment.wizard.pre.top.html"
      );
      req.flush("");
      const req2 = httpTestingController.expectOne(
        environment.proxyUrl + "/static/public/customize/token-enrollment.wizard.pre.bottom.html"
      );
      req2.flush("");
      wizardFixture.detectChanges();
      expect(wizardFixture.nativeElement.textContent).toContain("Enroll HOTP Token");
    });

    it("show custom content if defined", () => {
      authServiceMock.authData.set({
        ...authServiceMock.authData()!,
        token_wizard: true
      });
      wizardFixture.detectChanges();
      const req = httpTestingController.expectOne(
        environment.proxyUrl + "/static/public/customize/token-enrollment.wizard.pre.top.html"
      );
      req.flush("Custom Content");
      const req2 = httpTestingController.expectOne(
        environment.proxyUrl + "/static/public/customize/token-enrollment.wizard.pre.bottom.html"
      );
      req2.flush("");
      wizardFixture.detectChanges();
      expect(wizardFixture.nativeElement.textContent).toContain("Custom Content");
      expect(wizardFixture.nativeElement.textContent).not.toContain("Enroll HOTP Token");
    });

    describe("wizard renders description correctly", () => {
      beforeEach(() => {
        wizardFixture.detectChanges();
        const req = httpTestingController.expectOne(
          environment.proxyUrl + "/static/public/customize/token-enrollment.wizard.pre.top.html"
        );
        req.flush("");
        const req2 = httpTestingController.expectOne(
          environment.proxyUrl + "/static/public/customize/token-enrollment.wizard.pre.bottom.html"
        );
        req2.flush("");
      });

      it("description form reports required error when description is required and empty", () => {
        authServiceMock.authData.set({
          ...authServiceMock.authData()!,
          require_description: ["hotp"],
          token_wizard: true,
          default_tokentype: "hotp"
        });
        wizardFixture.detectChanges();
        expect(wizardComponent.descriptionRequired()).toBe(true);
        wizardComponent.description.set("");
        wizardComponent.descriptionForm().markAsTouched();
        wizardFixture.detectChanges();
        expect(
          wizardComponent
            .descriptionForm()
            .errors()
            .some((e) => e.kind === "required")
        ).toBe(true);
      });

      it("description form is valid when description is not required", () => {
        authServiceMock.authData.set({
          ...authServiceMock.authData()!,
          require_description: ["totp"],
          token_wizard: true,
          default_tokentype: "hotp"
        });
        wizardFixture.detectChanges();
        expect(wizardComponent.descriptionRequired()).toBe(false);
        wizardComponent.description.set("");
        wizardComponent.descriptionForm().markAsTouched();
        wizardFixture.detectChanges();
        expect(
          wizardComponent
            .descriptionForm()
            .errors()
            .some((e) => e.kind === "required")
        ).toBe(false);
        expect(wizardComponent.descriptionForm().valid()).toBe(true);
      });

      it("shows description input only if description is required", () => {
        // Description required
        authServiceMock.authData.set({
          ...authServiceMock.authData()!,
          require_description: ["hotp"],
          token_wizard: true,
          default_tokentype: "hotp"
        });
        wizardFixture.detectChanges();
        expect(wizardFixture.nativeElement.querySelector("mat-form-field.description-form")).not.toBeNull();

        // Description not required
        authServiceMock.authData.set({
          ...authServiceMock.authData()!,
          require_description: [],
          token_wizard: true,
          default_tokentype: "hotp"
        });
        wizardFixture.detectChanges();
        expect(wizardFixture.nativeElement.querySelector("mat-form-field.description-form")).toBeNull();
      });

      it("shows the description error when the enabled Enroll button is clicked and enrolls nothing", async () => {
        authServiceMock.authData.set({
          ...authServiceMock.authData()!,
          require_description: ["hotp"],
          token_wizard: true,
          default_tokentype: "hotp"
        });
        wizardFixture.detectChanges();

        const button: HTMLButtonElement = wizardFixture.nativeElement.querySelector("button[type='submit']");
        expect(button.disabled).toBe(false);
        expect(button.getAttribute("aria-disabled")).toBeNull();
        expect(wizardFixture.nativeElement.textContent).not.toContain("Description is required.");
        tokenService.enrollToken.mockClear();

        // The click on the enabled button reveals the errors instead of enrolling.
        button.click();
        await wizardFixture.whenStable();
        wizardFixture.detectChanges();
        expect(tokenService.enrollToken).not.toHaveBeenCalled();

        expect(wizardComponent.descriptionForm().touched()).toBe(true);
        expect(wizardFixture.nativeElement.textContent).toContain("Description is required.");
      });
    });
  });

  describe("Enroll with invalid fields", () => {
    const variants: [string, typeof TokenEnrollmentComponent][] = [
      ["admin", TokenEnrollmentComponent],
      ["self-service", TokenEnrollmentSelfServiceComponent]
    ];

    describe.each(variants)("%s", (_variant, componentType) => {
      const renderWithMissingDescription = () => {
        authServiceMock.authData.set({ ...authServiceMock.authData()!, require_description: ["hotp"] });
        const freshFixture = TestBed.createComponent(componentType);
        freshFixture.detectChanges();
        const button: HTMLButtonElement = freshFixture.nativeElement.querySelector("button[type='submit']");
        return { freshFixture, button };
      };

      it("keeps Enroll enabled while only fields are invalid", () => {
        const { freshFixture, button } = renderWithMissingDescription();

        expect(freshFixture.componentInstance.isFormInvalid()).toBe(true);
        expect(freshFixture.componentInstance.enrollmentBlockedReason()).toBeNull();
        expect(button.disabled).toBe(false);
        expect(button.getAttribute("aria-disabled")).toBeNull();
      });

      it("focuses the first invalid field when Enroll is clicked on an invalid form", async () => {
        const { freshFixture, button } = renderWithMissingDescription();
        tokenService.enrollToken.mockClear();
        button.focus();

        button.click();
        await freshFixture.whenStable();
        freshFixture.detectChanges();
        await freshFixture.whenStable();

        expect(tokenService.enrollToken).not.toHaveBeenCalled();
        const active = document.activeElement as HTMLElement;
        expect(active).not.toBe(button);
        expect(active.closest("mat-form-field")?.classList).toContain("mat-form-field-invalid");
      });

      it("reveals the description and HOTP key with one click on Enroll and focuses the first of them", async () => {
        tokenService.selectedTokenType.set({ key: "hotp", name: "HOTP", info: "", text: "" });
        const { freshFixture, button } = renderWithMissingDescription();
        const hotp = freshFixture.debugElement.query(By.directive(EnrollHotpComponent))
          .componentInstance as EnrollHotpComponent;
        hotp.generateOnServer.set(false);
        freshFixture.detectChanges();
        tokenService.enrollToken.mockClear();
        const root: HTMLElement = freshFixture.nativeElement;
        const description = root.querySelector("textarea")!.closest("mat-form-field")!;
        const key = root.querySelector("input[placeholder='Enter OTP key']")!.closest("mat-form-field")!;

        button.click();
        await freshFixture.whenStable();
        freshFixture.detectChanges();
        await freshFixture.whenStable();

        expect(tokenService.enrollToken).not.toHaveBeenCalled();
        expect({
          description: description.classList.contains("mat-form-field-invalid"),
          key: key.classList.contains("mat-form-field-invalid")
        }).toEqual({ description: true, key: true });
        const first = description.compareDocumentPosition(key) & Node.DOCUMENT_POSITION_FOLLOWING ? description : key;
        expect(first.contains(document.activeElement)).toBe(true);
      });

      it.each([
        [true, { key: false, pin: true, repeat: true }],
        [false, { key: true, pin: true, repeat: true }]
      ])("mOTP with generate on server %s: one click on Enroll renders every empty field red", async (gen, red) => {
        tokenService.selectedTokenType.set({ key: "motp", name: "mOTP", info: "", text: "" });
        const freshFixture = TestBed.createComponent(componentType);
        freshFixture.detectChanges();
        const motp = freshFixture.debugElement.query(By.directive(EnrollMotpComponent))
          .componentInstance as EnrollMotpComponent;
        motp.generateOnServer.set(gen);
        freshFixture.detectChanges();
        tokenService.enrollToken.mockClear();
        const root: HTMLElement = freshFixture.nativeElement;
        const isRed = (selector: string) =>
          root.querySelector(selector)!.closest("mat-form-field")!.classList.contains("mat-form-field-invalid");

        root.querySelector<HTMLButtonElement>("button[type='submit']")!.click();
        await freshFixture.whenStable();
        freshFixture.detectChanges();

        expect(tokenService.enrollToken).not.toHaveBeenCalled();
        expect({
          key: isRed("app-enroll-motp input[placeholder='Enter OTP key']"),
          pin: isRed("app-enroll-motp app-masked-input:not([placeholder]) input"),
          repeat: isRed("app-enroll-motp input[placeholder='Repeat Password']")
        }).toEqual(red);
      });
    });
  });

  describe("bound controls", () => {
    afterEach(clearOverlays);

    const hasChanges = () => (pendingChangesService.registerHasChanges as jest.Mock).mock.calls[0][0] as () => boolean;
    // The container input is the last clearable input, after the user filter of the assignment.
    const container = () =>
      Array.from(fixture.nativeElement.querySelectorAll("app-clearable-input input")).pop() as HTMLInputElement;
    const timeInputs = () =>
      Array.from(fixture.nativeElement.querySelectorAll("input[type=time]")) as HTMLInputElement[];
    const errors = () =>
      Array.from(fixture.nativeElement.querySelectorAll("mat-error")).map((el) => (el as HTMLElement).textContent);

    beforeEach(async () => {
      authServiceMock.authData.set({
        ...authServiceMock.authData()!,
        rights: ["userlist", "container_add_token", "enrollpin"],
        require_description: ["hotp"]
      });
      await flushFixture(fixture);
    });

    it("offers adding the token to a container only with container_add_token", async () => {
      const heading = () => (fixture.nativeElement as HTMLElement).textContent?.includes("Add Token to a Container");
      expect(heading()).toBe(true);

      authServiceMock.authData.set({ ...authServiceMock.authData()!, rights: ["userlist", "container_list"] });
      await flushFixture(fixture);
      expect(heading()).toBe(false);
    });

    it("reports no changes before any control is touched", () => {
      expect(component.isDirty()).toBe(false);
      expect(hasChanges()()).toBe(false);
    });

    it("writes the container input to the model and reports changes", async () => {
      await typeInto(fixture, container(), "CONT-7");

      expect(component.selectedContainer()).toBe("CONT-7");
      expect(component.selectedContainerForm().dirty()).toBe(true);
      expect(hasChanges()()).toBe(true);
    });

    it("writes a container picked from the autocomplete to the model and reports changes", async () => {
      const containers = TestBed.inject(ContainerService) as unknown as MockContainerService;
      (containers.containersForTokenType as WritableSignal<string[]>).set(["CONT-1", "CONT-2"]);
      await flushFixture(fixture);

      container().focus();
      container().dispatchEvent(new Event("focusin"));
      await flushFixture(fixture);
      (document.querySelectorAll("mat-option")[1] as HTMLElement).click();
      await flushFixture(fixture);

      expect(component.selectedContainer()).toBe("CONT-2");
      expect(component.selectedContainerForm().dirty()).toBe(true);
      expect(hasChanges()()).toBe(true);
    });

    it("clears the container through the field and reports changes", async () => {
      component.selectedContainer.set("CONT-7");
      await flushFixture(fixture);
      expect(component.isDirty()).toBe(false);

      component["clearContainer"]();

      expect(component.selectedContainer()).toBe("");
      expect(component.selectedContainerForm().dirty()).toBe(true);
      expect(component.isDirty()).toBe(true);
    });

    it("writes the picked timezone to the model and reports changes", async () => {
      await pickOption(fixture, fixture.debugElement.query(By.css(".zone-picker mat-select")).componentInstance, 14);

      expect(component.selectedTimezoneOffset()).toBe("+02:00");
      expect(component.isDirty()).toBe(true);
    });

    it("writes the validity times to the model and reports changes", async () => {
      await typeInto(fixture, timeInputs()[0], "08:30");
      await typeInto(fixture, timeInputs()[1], "17:45");

      expect(component.selectedStartTime()).toBe("08:30");
      expect(component.selectedEndTime()).toBe("17:45");
      expect(component.selectedStartTimeForm().dirty()).toBe(true);
      expect(component.selectedEndTimeForm().dirty()).toBe(true);
    });

    it("writes the typed validity dates to the model and reports changes", async () => {
      const [startDate, endDate] = Array.from(
        fixture.nativeElement.querySelectorAll(".date-picker input")
      ) as HTMLInputElement[];

      await typeInto(fixture, startDate, "2026-03-04");
      await typeInto(fixture, endDate, "2026-05-06");

      expect(component.selectedStartDate()?.getMonth()).toBe(2);
      expect(component.selectedEndDate()?.getDate()).toBe(6);
      expect(component.selectedStartDateForm().dirty()).toBe(true);
      expect(component.selectedEndDateForm().dirty()).toBe(true);
    });

    it("writes null for a validity date that cannot be parsed", async () => {
      const [startDate] = Array.from(
        fixture.nativeElement.querySelectorAll(".date-picker input")
      ) as HTMLInputElement[];
      component.selectedStartDate.set(new Date("2026-03-04"));

      await typeInto(fixture, startDate, "not a date");

      expect(component.selectedStartDate()).toBeNull();
    });

    it("touches every field on a refused enrollment so the errors render", async () => {
      expect(errors()).toHaveLength(0);

      await component.enrollToken();
      await flushFixture(fixture);

      expect(component.descriptionForm().touched()).toBe(true);
      expect(errors().join(" ")).toContain("Description is required");
    });

    it("renders the length error for a description above the maximum", async () => {
      const description = fixture.nativeElement.querySelector("textarea") as HTMLTextAreaElement;

      await typeInto(fixture, description, "x".repeat(tokenService.maxDescriptionLength + 1));
      description.dispatchEvent(new Event("blur"));
      await flushFixture(fixture);

      expect(component.isFormInvalid()).toBe(true);
      expect(errors().join(" ")).toContain("must not exceed");
    });

    it("treats a description of only whitespace as missing while a description is required", async () => {
      expect(component.descriptionRequired()).toBe(true);
      const description = fixture.nativeElement.querySelector("textarea") as HTMLTextAreaElement;

      await typeInto(fixture, description, "   ");
      description.dispatchEvent(new Event("blur"));
      await flushFixture(fixture);

      expect(component.descriptionForm().valid()).toBe(false);
      expect(component.isFormInvalid()).toBe(true);
      expect(errors().join(" ")).toContain("Description is required");
    });

    it("accepts a description of exactly the maximum length", async () => {
      const description = fixture.nativeElement.querySelector("textarea") as HTMLTextAreaElement;

      await typeInto(fixture, description, "x".repeat(tokenService.maxDescriptionLength));
      description.dispatchEvent(new Event("blur"));
      await flushFixture(fixture);

      expect(component.descriptionForm().valid()).toBe(true);
      expect(errors().join(" ")).not.toContain("must not exceed");
    });

    it("renders the user errors on a refused enrollment of a type that needs a user", async () => {
      tokenService.selectedTokenType.set({ key: "webauthn", name: "Webauthn", info: "", text: "" });
      await flushFixture(fixture);
      expect(component.isFormInvalid()).toBe(true);

      await component.enrollToken();
      await flushFixture(fixture);

      expect(errors().join(" ")).toContain("User Realm is required");
      expect(notificationServiceMock.warning).toHaveBeenCalledWith(
        "Please fill in all required fields or correct invalid entries.",
        { persistent: false }
      );
    });

    it("reads the validity of the user assignment", async () => {
      tokenService.selectedTokenType.set({ key: "webauthn", name: "Webauthn", info: "", text: "" });
      component.description.set("a token");
      await flushFixture(fixture);
      expect(component.isFormInvalid()).toBe(true);

      userService.selectedUserRealm.set("realm1");
      userService.selectedUser.set({ username: "alice" } as UserData);
      await flushFixture(fixture);

      expect(component.userAssignmentComponent()?.valid()).toBe(true);
      expect(component.isFormInvalid()).toBe(false);
    });

    it("does not require a user for a type that works without one", () => {
      tokenService.selectedTokenType.set({ key: "hotp", name: "HOTP", info: "", text: "" });
      component.description.set("a token");

      expect(component.isFormInvalid()).toBe(false);
    });

    it("falls back to the session user where the assignment component is not rendered", async () => {
      const selfService = TestBed.createComponent(TokenEnrollmentSelfServiceComponent);
      tokenService.selectedTokenType.set({ key: "webauthn", name: "Webauthn", info: "", text: "" });
      userService.selectedUser.set(null);
      await flushFixture(selfService);

      expect(selfService.componentInstance.isFormInvalid()).toBe(true);

      userService.selectedUser.set({ username: "alice" } as UserData);
      await flushFixture(selfService);
      expect(selfService.componentInstance.isFormInvalid()).toBe(false);
    });

    it("keeps validChanges false while the user is missing", async () => {
      const validChanges = (pendingChangesService.registerValidChanges as jest.Mock).mock.calls[0][0] as () => boolean;
      tokenService.selectedTokenType.set({ key: "webauthn", name: "Webauthn", info: "", text: "" });
      userService.selectedUser.set(null);
      await flushFixture(fixture);

      expect(validChanges()).toBe(false);
    });
  });

  describe("pending changes", () => {
    it("registers hasChanges, validChanges, and save in ngOnInit", () => {
      expect(pendingChangesService.registerHasChanges).toHaveBeenCalled();
      expect(pendingChangesService.registerValidChanges).toHaveBeenCalled();
      expect(pendingChangesService.registerSave).toHaveBeenCalled();
    });

    it("hasChanges reflects the form's dirty state", () => {
      const fn = (pendingChangesService.registerHasChanges as jest.Mock).mock.calls[0][0] as () => boolean;
      expect(fn()).toBe(false);
      component.descriptionForm().markAsDirty();
      expect(fn()).toBe(true);
    });

    it("validChanges is false when no token type is selected", () => {
      const fn = (pendingChangesService.registerValidChanges as jest.Mock).mock.calls[0][0] as () => boolean;
      tokenService.selectedTokenType.set({ key: "", name: "", info: "", text: "" } as unknown as TokenType);
      expect(fn()).toBe(false);
    });

    it("ngOnDestroy clears all pending-changes registrations", () => {
      component.ngOnDestroy();
      expect(pendingChangesService.clearAllRegistrations).toHaveBeenCalled();
    });

    it("registers the guard again after a cancelled enrollment", async () => {
      tokenService.selectedTokenType.set({ key: "push", name: "Push", info: "", text: "" });
      installStrategy(component, {
        buildEnrollmentArgs: jest.fn().mockReturnValue({
          data: { type: "push" },
          mapper: jest.fn() as unknown as TokenApiPayloadMapper<TokenEnrollmentData>
        }),
        firstStep: () => ({ kind: "push" })
      });
      tokenService.enrollToken.mockReturnValueOnce(
        of({ result: { status: true }, detail: { serial: "PIPU0004", rollout_state: "clientwait" } })
      );
      const registerHasChanges = pendingChangesService.registerHasChanges as jest.Mock;
      registerHasChanges.mockClear();
      pendingChangesService.clearAllRegistrations.mockClear();

      await component.enrollToken();
      component.enrollmentFlow.finishStep(ENROLLMENT_CANCELLED);

      expect(registerHasChanges).toHaveBeenCalledTimes(1);
      const lastClear = Math.max(0, ...pendingChangesService.clearAllRegistrations.mock.invocationCallOrder);
      expect(registerHasChanges.mock.invocationCallOrder[0]).toBeGreaterThan(lastClear);
    });

    it("does not register the guard of a destroyed component when a dialog closes late", () => {
      fixture.destroy();
      const registerHasChanges = pendingChangesService.registerHasChanges as jest.Mock;
      registerHasChanges.mockClear();

      component.resetEnrollment();

      expect(registerHasChanges).not.toHaveBeenCalled();
    });
  });

  it(
    "passes the axe accessibility checks",
    async () => {
      fixture.detectChanges();

      expect(await axe(fixture.nativeElement)).toHaveNoViolations();
    },
    AXE_TIMEOUT
  );
});

describe("token-enrollment constants", () => {
  const hasQr = (type: string) => !NO_QR_CODE_TOKEN_TYPES.includes(type);
  const canRegenerate = (type: string) => !NO_REGENERATE_TOKEN_TYPES.includes(type);
  const regenerateLabel = (type: string) => (REGENERATE_AS_VALUES_TOKEN_TYPES.includes(type) ? "Values" : "QR Code");

  it("REGENERATE_AS_VALUES_TOKEN_TYPES is a subset of NO_QR_CODE_TOKEN_TYPES", () => {
    const allIn = REGENERATE_AS_VALUES_TOKEN_TYPES.every((t) => NO_QR_CODE_TOKEN_TYPES.includes(t));
    expect(allIn).toBe(true);
  });

  it("NO_REGENERATE_TOKEN_TYPES contains WebAuthn and Passkey", () => {
    expect(NO_REGENERATE_TOKEN_TYPES).toEqual(expect.arrayContaining(["webauthn", "passkey"]));
  });

  it("NO_QR_CODE_TOKEN_TYPES lists paper and tan; does not include hotp", () => {
    expect(NO_QR_CODE_TOKEN_TYPES).toEqual(expect.arrayContaining(["paper", "tan"]));
    expect(NO_QR_CODE_TOKEN_TYPES).not.toContain("hotp");
  });

  it("hotp → shows QR, can regenerate, label is 'QR Code'", () => {
    expect(hasQr("hotp")).toBe(true);
    expect(canRegenerate("hotp")).toBe(true);
    expect(regenerateLabel("hotp")).toBe("QR Code");
  });

  it("paper → no QR, can regenerate, label is 'Values'", () => {
    expect(hasQr("paper")).toBe(false);
    expect(canRegenerate("paper")).toBe(true);
    expect(regenerateLabel("paper")).toBe("Values");
  });

  it("tan → no QR, can regenerate, label is 'Values'", () => {
    expect(hasQr("tan")).toBe(false);
    expect(canRegenerate("tan")).toBe(true);
    expect(regenerateLabel("tan")).toBe("Values");
  });

  it("indexedsecret → no QR and cannot regenerate", () => {
    expect(hasQr("indexedsecret")).toBe(false);
    expect(canRegenerate("indexedsecret")).toBe(false);
    expect(regenerateLabel("indexedsecret")).toBe("QR Code");
  });

  it("vasco → no QR and cannot regenerate, as the blob comes from the hardware token", () => {
    expect(hasQr("vasco")).toBe(false);
    expect(canRegenerate("vasco")).toBe(false);
  });

  it("webauthn → no QR, cannot regenerate; label would be 'QR Code'", () => {
    expect(hasQr("webauthn")).toBe(false);
    expect(canRegenerate("webauthn")).toBe(false);
    expect(regenerateLabel("webauthn")).toBe("QR Code");
  });

  it("passkey → no QR, cannot regenerate; label would be 'QR Code'", () => {
    expect(hasQr("passkey")).toBe(false);
    expect(canRegenerate("passkey")).toBe(false);
    expect(regenerateLabel("passkey")).toBe("QR Code");
  });
});
