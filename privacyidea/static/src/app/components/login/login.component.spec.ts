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
import { ComponentFixture, TestBed } from "@angular/core/testing";
import { By } from "@angular/platform-browser";
import { provideRouter, Router } from "@angular/router";
import { ROUTE_PATHS } from "@app/route_paths";
import {
  AuthData,
  AuthDetail,
  AuthResponse,
  AuthService,
  MultiChallenge,
  WebAuthnSignRequest
} from "@services/auth/auth.service";
import { ConfigService } from "@services/config/config.service";
import { LocalService } from "@services/local/local.service";
import { NotificationService } from "@services/notification/notification.service";
import { SessionTimerService } from "@services/session-timer/session-timer.service";
import { UserSettingsService } from "@services/user-settings/user-settings.service";
import { ValidateService } from "@services/validate/validate.service";
import {
  MockAuthDetail,
  MockLocalService,
  MockNotificationService,
  MockPiResponse,
  MockRouter,
  MockSessionTimerService,
  MockValidateService
} from "@testing/mock-services";
import { MockAuthService } from "@testing/mock-services/mock-auth-service";
import { MockConfigService } from "@testing/mock-services/mock-config-service";
import { MockUserSettingsService } from "@testing/mock-services/mock-user-settings-service";
import { mockWebAuthnChallenge, mockWebAuthnSignRequest } from "@testing/mock-webauthn-challenge";
import { of, Subject, throwError } from "rxjs";
import { LoginComponent, passkeyAutofillStopDelay } from "./login.component";
import { axe } from "@testing/axe";

const visibleText = (button: HTMLElement): string =>
  button.textContent?.replace(button.querySelector("mat-icon")?.textContent ?? "", "").trim() ?? "";

describe("LoginComponent", () => {
  let fixture: ComponentFixture<LoginComponent>;
  let component: LoginComponent;
  let authService: MockAuthService;
  let localService: MockLocalService;
  let configService: MockConfigService;
  let notificationService: MockNotificationService;
  let sessionTimerService: MockSessionTimerService;
  let validateService: MockValidateService;
  let router: MockRouter;

  beforeEach(async () => {
    await TestBed.configureTestingModule({
      imports: [LoginComponent],
      providers: [
        provideHttpClient(),
        provideHttpClientTesting(),
        { provide: AuthService, useClass: MockAuthService },
        { provide: LocalService, useClass: MockLocalService },
        { provide: NotificationService, useClass: MockNotificationService },
        { provide: ValidateService, useClass: MockValidateService },
        { provide: SessionTimerService, useClass: MockSessionTimerService },
        { provide: Router, useClass: MockRouter },
        { provide: ConfigService, useClass: MockConfigService },
        { provide: UserSettingsService, useClass: MockUserSettingsService }
      ]
    }).compileComponents();

    // Use a double cast to inform TypeScript that we know the injected service is a mock.
    authService = TestBed.inject(AuthService) as unknown as MockAuthService;
    localService = TestBed.inject(LocalService) as unknown as MockLocalService;
    notificationService = TestBed.inject(NotificationService) as unknown as MockNotificationService;
    sessionTimerService = TestBed.inject(SessionTimerService) as unknown as MockSessionTimerService;
    validateService = TestBed.inject(ValidateService) as unknown as MockValidateService;
    configService = TestBed.inject(ConfigService) as unknown as MockConfigService;
    router = TestBed.inject(Router) as unknown as MockRouter;
    (router.navigateByUrl as jest.Mock).mockResolvedValue(true);
    (router.navigate as jest.Mock).mockResolvedValue(true);

    // Default setup for most tests (not logged in)
    fixture = TestBed.createComponent(LoginComponent);
    component = fixture.componentInstance;
    fixture.detectChanges();
  });

  it("should create", () => {
    expect(component).toBeTruthy();
  });

  describe("login button", () => {
    const loginButton = () => fixture.nativeElement.querySelector("button.login-btn") as HTMLButtonElement;

    it.each([
      ["only the username", "test-user", ""],
      ["only the password", "", "test-pass"]
    ])("is disabled while %s is filled in", (_, username, password) => {
      component.username.set(username);
      component.password.set(password);
      fixture.detectChanges();

      expect(component.isLoginButtonDisabled()).toBe(true);
      expect(loginButton().disabled).toBe(true);
    });

    it("is enabled once the username and the password are filled in", () => {
      component.username.set("test-user");
      component.password.set("test-pass");
      fixture.detectChanges();

      expect(component.isLoginButtonDisabled()).toBe(false);
      expect(loginButton().disabled).toBe(false);
    });
  });

  describe("required marker", () => {
    it("shows no required star on the username and password fields", () => {
      const host: HTMLElement = fixture.nativeElement;
      expect(host.querySelectorAll(".mat-mdc-form-field-required-marker").length).toBe(0);
      expect(host.querySelector("input#username")?.getAttribute("aria-required")).toBe("true");
      expect(host.querySelector("input#password")?.getAttribute("aria-required")).toBe("true");
    });

    it("shows no required star on the OTP field after a challenge", () => {
      authService.authenticate.mockReturnValue(
        of(
          new MockPiResponse<AuthData, AuthDetail>({
            detail: { message: "Please enter OTP" },
            result: { authentication: "CHALLENGE", status: true }
          })
        )
      );
      component.onSubmit();
      fixture.detectChanges();

      const otp: HTMLElement | null = fixture.nativeElement.querySelector("input#otp");
      expect(otp).not.toBeNull();
      expect(otp!.closest("mat-form-field")!.querySelector(".mat-mdc-form-field-required-marker")).toBeNull();
    });
  });

  describe("when already logged in", () => {
    it("does not warn (loginGuard redirects authenticated users away from the login route)", () => {
      authService.isAuthenticated.set(true);
      const warn = jest.spyOn(console, "warn").mockImplementation();

      // Re-run constructor logic by creating a new component with the new state
      const loggedInFixture = TestBed.createComponent(LoginComponent);
      loggedInFixture.detectChanges();

      expect(notificationService.warning).not.toHaveBeenCalledWith("User is already logged in.");
      expect(warn).not.toHaveBeenCalledWith("User is already logged in.");

      warn.mockRestore();
    });
  });

  describe("wizard", () => {
    beforeEach(() => {
      component.username.set("test-user");
      component.password.set("test-pass");
    });

    it("should redirect to token wizard", () => {
      authService.authData.set({
        ...authService.authData()!,
        role: "user",
        token_wizard: true
      });
      component.onSubmit();

      expect(router.navigateByUrl).toHaveBeenCalledWith(ROUTE_PATHS.TOKENS_WIZARD);
    });

    it("should redirect to token wizard first if token and container wizard are enabled", () => {
      authService.authData.set({
        ...authService.authData()!,
        role: "user",
        token_wizard: true,
        container_wizard: { enabled: true, type: "smartphone", registration: false, template: null }
      });
      component.onSubmit();

      expect(router.navigateByUrl).toHaveBeenCalledWith(ROUTE_PATHS.TOKENS_WIZARD);
    });

    it("should redirect to container wizard if only container wizard is enabled", () => {
      authService.authData.set({
        ...authService.authData()!,
        role: "user",
        token_wizard: false,
        container_wizard: { enabled: true, type: "smartphone", registration: false, template: null }
      });
      component.onSubmit();

      expect(router.navigateByUrl).toHaveBeenCalledWith(ROUTE_PATHS.CONTAINERS_WIZARD);
    });
  });

  describe("onSubmit", () => {
    beforeEach(() => {
      component.username.set("test-user");
      component.password.set("test-pass");
      authService.authData.set({
        ...authService.authData()!,
        admin_dashboard: true
      });
    });

    it("should call authService.authenticate with username/password", () => {
      component.onSubmit();

      expect(authService.authenticate).toHaveBeenCalledWith({
        username: "test-user",
        password: "test-pass"
      });
      expect(router.navigateByUrl).toHaveBeenCalledWith(ROUTE_PATHS.DASHBOARD);
    });

    it("should call authService.authenticate with username/password/realm", () => {
      component.realm.set("test-realm");
      component.onSubmit();

      expect(authService.authenticate).toHaveBeenCalledWith({
        username: "test-user",
        password: "test-pass",
        realm: "test-realm"
      });
      expect(router.navigateByUrl).toHaveBeenCalledWith(ROUTE_PATHS.DASHBOARD);
    });

    it("sends the realm of the first request in the OTP answer, also after a change of the realm select", () => {
      const challengeResponse = new MockPiResponse<AuthData, AuthDetail>({
        detail: {
          transaction_id: "tx-otp",
          multi_challenge: [{ type: "hotp", message: "Enter the OTP" } as MultiChallenge]
        },
        result: { authentication: "CHALLENGE", status: true }
      });
      authService.authenticate.mockReturnValue(new Subject<AuthResponse>());
      authService.authenticate.mockReturnValueOnce(of(challengeResponse));
      component.realm.set("realm2");
      component.onSubmit();

      expect(component.showOtpField()).toBe(true);

      component.realm.set("realm1");
      component.otp.set("123456");
      component.onSubmit();

      expect(authService.authenticate).toHaveBeenLastCalledWith({
        username: "test-user",
        password: "123456",
        realm: "realm2",
        transaction_id: "tx-otp"
      });
    });

    it("should call authService.authenticate not with empty realm", () => {
      component.realm.set("");
      component.onSubmit();

      expect(authService.authenticate).toHaveBeenCalledWith({
        username: "test-user",
        password: "test-pass"
      });
      expect(router.navigateByUrl).toHaveBeenCalledWith(ROUTE_PATHS.DASHBOARD);
    });

    it("should redirect admins to the token overview when the dashboard policy is disabled", () => {
      authService.authData.set({
        ...authService.authData()!,
        admin_dashboard: false
      });
      component.onSubmit();

      expect(router.navigateByUrl).toHaveBeenCalledWith(ROUTE_PATHS.TOKENS);
    });

    it("should not send the realm when the '-' no-realm sentinel is selected", () => {
      component.realm.set("-");
      component.onSubmit();

      expect(authService.authenticate).toHaveBeenCalledWith({
        username: "test-user",
        password: "test-pass"
      });
      expect(router.navigateByUrl).toHaveBeenCalledWith(ROUTE_PATHS.DASHBOARD);
    });

    it("should handle a complex multi-challenge response with WebAuthn and OTP", () => {
      const webAuthnSignRequestData: WebAuthnSignRequest = {
        allowCredentials: [
          {
            id: "sLGtMkbtYaEl2sYAD4iDdsVRUyihBfPBDhkVQemXUujuLE2G7WdSO5sb0IfGE-dwsABqT00mcqR9oTntiP0mEQ",
            transports: ["usb", "internal", "nfc", "ble"] as AuthenticatorTransport[],
            type: "public-key"
          }
        ],
        challenge: "AiHIAWAv283XqtFFlyzmfdQwzevsDLHKdiHrt6iUiA8",
        rpId: "fritz.box",
        timeout: 60000,
        userVerification: "discouraged"
      };

      const multiChallengeResponse = new MockPiResponse<AuthData, AuthDetail>({
        detail: {
          transaction_id: "02247192477167467513",
          multi_challenge: [
            {
              client_mode: "interactive",
              message: "please enter otp: ",
              serial: "OATH0000719A",
              transaction_id: "02247192477167467513",
              type: "hotp"
            },
            {
              client_mode: "interactive",
              message: "please enter otp: ",
              serial: "OATH000545CD",
              transaction_id: "02247192477167467513",
              type: "hotp"
            },
            {
              attributes: { webAuthnSignRequest: webAuthnSignRequestData },
              client_mode: "webauthn",
              message: "Please confirm with your WebAuthn token (Generic WebAuthn Token)",
              serial: "WAN0002E3AE",
              transaction_id: "02247192477167467513",
              type: "webauthn"
            }
          ]
        },
        result: { authentication: "CHALLENGE", status: true }
      });
      authService.authenticate.mockReturnValue(of(multiChallengeResponse));

      component.onSubmit();
      // "please enter otp:" is not duplicated
      expect(component.authMessage()).toEqual([
        "please enter otp: ",
        "Please confirm with your WebAuthn token (Generic WebAuthn Token)"
      ]);
      expect(component.showOtpField()).toBe(true);
      expect(component.webAuthnTriggered()).toEqual(webAuthnSignRequestData);
      expect((component as unknown as { transactionId: string }).transactionId).toBe("02247192477167467513");
      expect(component.pushTriggered()).toBe(false); // No push challenge in this specific multi_challenge

      expect(localService.saveData).not.toHaveBeenCalled();
      expect(sessionTimerService.startRefreshingRemainingTime).not.toHaveBeenCalled();
      expect(sessionTimerService.startTimer).not.toHaveBeenCalled();
      expect(router.navigateByUrl).not.toHaveBeenCalled();
    });

    it("should combine the allowed credentials of all WebAuthn tokens into one sign request", () => {
      authService.authenticate.mockReturnValue(
        of(
          new MockPiResponse<AuthData, AuthDetail>({
            detail: {
              transaction_id: "tx-webauthn",
              multi_challenge: [
                mockWebAuthnChallenge("WAN00000001", mockWebAuthnSignRequest("credential-key-1")),
                mockWebAuthnChallenge("WAN00000002", mockWebAuthnSignRequest("credential-key-2"))
              ]
            },
            result: { authentication: "CHALLENGE", status: true }
          })
        )
      );

      component.onSubmit();

      expect(component.webAuthnTriggered()).toEqual({
        ...mockWebAuthnSignRequest("credential-key-1"),
        allowCredentials: [
          ...mockWebAuthnSignRequest("credential-key-1").allowCredentials,
          ...mockWebAuthnSignRequest("credential-key-2").allowCredentials
        ]
      });
    });

    it("should drop the WebAuthn sign request when the next challenge has no WebAuthn entry", () => {
      const hotpChallenge = (transactionId: string): MultiChallenge => ({
        client_mode: "interactive",
        message: "please enter otp: ",
        serial: "OATH00000001",
        transaction_id: transactionId,
        type: "hotp"
      });
      authService.authenticate
        .mockReturnValueOnce(
          of(
            new MockPiResponse<AuthData, AuthDetail>({
              detail: {
                transaction_id: "tx-webauthn",
                multi_challenge: [
                  mockWebAuthnChallenge("WAN00000001", mockWebAuthnSignRequest("credential-key-1")),
                  hotpChallenge("tx-webauthn")
                ]
              },
              result: { authentication: "CHALLENGE", status: true }
            })
          )
        )
        .mockReturnValueOnce(
          of(
            new MockPiResponse<AuthData, AuthDetail>({
              detail: { transaction_id: "tx-next", multi_challenge: [hotpChallenge("tx-next")] },
              result: { authentication: "CHALLENGE", status: true }
            })
          )
        );

      component.onSubmit();
      expect(component.webAuthnTriggered()).not.toBeNull();

      component.otp.set("123456");
      component.onSubmit();

      expect(component.webAuthnTriggered()).toBeNull();
      expect((component as unknown as { transactionId: string }).transactionId).toBe("tx-next");
    });

    it("should handle a challenge response", () => {
      const challengeResponse = new MockPiResponse<AuthData, AuthDetail>({
        detail: { message: "Please enter OTP" }, // Use detail.message for simple cases
        result: { authentication: "CHALLENGE", status: true }
      });
      authService.authenticate.mockReturnValue(of(challengeResponse));

      component.onSubmit();

      expect(component.authMessage()).toEqual(["Please enter OTP"]); // Now this assertion is correct
      expect(component.showOtpField()).toBe(true);
      expect(localService.saveData).not.toHaveBeenCalled();
      expect(sessionTimerService.startRefreshingRemainingTime).not.toHaveBeenCalled();
      expect(sessionTimerService.startTimer).not.toHaveBeenCalled();
      expect(router.navigateByUrl).not.toHaveBeenCalled();
    });

    it("should submit otp and transaction_id on challenge response", () => {
      // GIVEN: The component is in a challenge state
      component.showOtpField.set(true);
      component.otp.set("654321");
      (component as unknown as { transactionId: string }).transactionId = "tx123";

      // WHEN: The form is submitted
      component.onSubmit();

      // THEN: The correct parameters are sent
      expect(authService.authenticate).toHaveBeenCalledWith({
        username: "test-user",
        password: "654321",
        transaction_id: "tx123"
      });
    });

    it("should handle a failed login", () => {
      const errorResponse = {
        error: {
          result: {
            error: { message: "Invalid credentials" }
          }
        }
      };
      authService.authenticate.mockReturnValue(throwError(() => errorResponse));

      component.onSubmit();

      expect(component.errorMessage()).toBe("Invalid credentials");
      expect(component.password()).toBe(""); // Password field should be cleared
    });

    it("shows the translated fallback, not Angular's text, when the server sends no error message", () => {
      authService.authenticate.mockReturnValue(
        throwError(() => new HttpErrorResponse({ status: 0, statusText: "Unknown Error", url: "/auth" }))
      );

      component.onSubmit();

      expect(component.errorMessage()).toBe("Authentication failed.");
    });

    it("should toggle password visibility", () => {
      // GIVEN: The password field is initially hidden
      expect(component.hidePassword()).toBe(true);
      const passwordInput = fixture.debugElement.query(By.css("#password")).nativeElement;
      expect(passwordInput.type).toBe("password");

      // WHEN: Clicking the visibility toggle button
      const toggleButton = fixture.debugElement.query(By.css("button[matSuffix]"));
      toggleButton.nativeElement.click();
      fixture.detectChanges();

      // THEN: The password field should be visible
      expect(component.hidePassword()).toBe(false);
      expect(passwordInput.type).toBe("text");

      // AND: Clicking it again should hide it
      toggleButton.nativeElement.click();
      fixture.detectChanges();
      expect(component.hidePassword()).toBe(true);
      expect(passwordInput.type).toBe("password");
    });

    it("should reset password visibility on login reset", () => {
      // GIVEN: password visibility is toggled to show
      component.hidePassword.set(false);
      fixture.detectChanges();
      expect(fixture.debugElement.query(By.css("#password")).nativeElement.type).toBe("text");

      // WHEN: Resetting the login
      component.resetLogin();
      fixture.detectChanges();

      // THEN: password visibility should be reset to hidden
      expect(component.hidePassword()).toBe(true);
      expect(fixture.debugElement.query(By.css("#password")).nativeElement.type).toBe("password");
    });

    it("should reset password visibility on login error", () => {
      // GIVEN: password visibility is toggled to show
      component.hidePassword.set(false);
      fixture.detectChanges();
      expect(fixture.debugElement.query(By.css("#password")).nativeElement.type).toBe("text");

      // AND: Auth fails
      const errorResponse = { error: { result: { error: { message: "Invalid credentials" } } } };
      authService.authenticate.mockReturnValue(throwError(() => errorResponse));

      // WHEN: Submitting login
      component.onSubmit();
      fixture.detectChanges();

      // THEN: password visibility should be reset to hidden
      expect(component.hidePassword()).toBe(true);

      // The password input stays in the DOM because showOtpField is false and useRemoteLogin is false.
      const passwordInput = fixture.debugElement.query(By.css("#password"));
      expect(passwordInput).not.toBeNull();
      expect(passwordInput.nativeElement.type).toBe("password");
    });
  });

  describe("passkeyLogin", () => {
    it("should call validateService.authenticatePasskey and handle success", () => {
      authService.authData.set({
        ...authService.authData()!,
        admin_dashboard: true
      });
      const successResponse = MockPiResponse.fromValue<AuthData, AuthDetail>({ token: "passkey-token" } as AuthData);
      jest.spyOn(validateService, "authenticatePasskey").mockReturnValue(of(successResponse));

      component.passkeyLogin();

      expect(validateService.authenticatePasskey).toHaveBeenCalled();
      expect(router.navigateByUrl).toHaveBeenCalledWith("/dashboard");
    });

    it("should handle failure", () => {
      const errorResponse = { error: { result: { error: { message: "Passkey auth failed" } } } };
      jest.spyOn(validateService, "authenticatePasskey").mockReturnValue(throwError(() => errorResponse));

      component.passkeyLogin();

      expect(component.errorMessage()).toBe("Passkey auth failed");
    });

    it("shows the translated fallback, not the browser's text, when the passkey dialog fails", () => {
      jest
        .spyOn(validateService, "authenticatePasskey")
        .mockReturnValue(throwError(() => new DOMException("The relying party ID is not valid.", "SecurityError")));

      component.passkeyLogin();

      expect(component.errorMessage()).toBe("Error during Passkey login");
    });

    it("shows no error when the user closes the passkey dialog, and the button works again", () => {
      jest
        .spyOn(validateService, "authenticatePasskey")
        .mockReturnValue(
          throwError(() => new DOMException("The operation either timed out or was not allowed.", "NotAllowedError"))
        );
      component.errorMessage.set("Error during Passkey login");
      fixture.detectChanges();
      const alert = fixture.nativeElement.querySelector(".error-message[role=alert]") as HTMLElement;

      component.passkeyLogin();
      fixture.detectChanges();

      expect(alert.textContent?.trim()).toBe("");

      component.passkeyLogin();

      expect(validateService.authenticatePasskey).toHaveBeenCalledTimes(2);
    });

    it("empties the alert during a passkey retry, so that the same error is announced again", () => {
      const passkeyResult = new Subject<AuthResponse>();
      jest.spyOn(validateService, "authenticatePasskey").mockReturnValue(passkeyResult);
      component.errorMessage.set("Error during Passkey login");
      fixture.detectChanges();
      const alert = fixture.nativeElement.querySelector(".error-message[role=alert]") as HTMLElement;

      component.passkeyLogin();
      fixture.detectChanges();

      expect(alert.textContent?.trim()).toBe("");

      passkeyResult.error(new DOMException("The relying party ID is not valid.", "SecurityError"));
      fixture.detectChanges();

      expect(alert.textContent).toContain("Error during Passkey login");
    });

    it("starts no second request on a second click while its login runs", () => {
      jest.spyOn(validateService, "authenticatePasskey").mockReturnValue(new Subject<AuthResponse>());

      component.passkeyLogin();
      component.passkeyLogin();

      expect(validateService.authenticatePasskey).toHaveBeenCalledTimes(1);
    });

    it("ends a password login that still runs", () => {
      const passwordAnswer = new Subject<AuthResponse>();
      authService.authenticate.mockReturnValue(passwordAnswer);
      jest.spyOn(validateService, "authenticatePasskey").mockReturnValue(new Subject<AuthResponse>());
      component.username.set("test-user");
      component.password.set("test-pass");
      component.onSubmit();

      expect(passwordAnswer.observed).toBe(true);

      component.passkeyLogin();

      expect(passwordAnswer.observed).toBe(false);
    });

    it("ends when the user submits the password while it runs, so that the button works again", () => {
      const passkeyAnswer = new Subject<AuthResponse>();
      jest.spyOn(validateService, "authenticatePasskey").mockReturnValue(passkeyAnswer);
      authService.authenticate.mockReturnValue(new Subject<AuthResponse>());
      component.passkeyLogin();
      component.username.set("test-user");
      component.password.set("test-pass");

      component.onSubmit();

      expect(passkeyAnswer.observed).toBe(false);

      component.passkeyLogin();

      expect(validateService.authenticatePasskey).toHaveBeenCalledTimes(2);
    });

    it("empties the status of an earlier passkey login that the server answered with a challenge", () => {
      jest.spyOn(validateService, "authenticatePasskey").mockReturnValue(new Subject<AuthResponse>());
      component.authMessage.set(["Login with passkey failed."]);

      component.passkeyLogin();

      expect(component.authMessage()).toEqual([]);
    });
  });

  describe("webAuthnLogin", () => {
    it("should call validateService.authenticateWebAuthn with correct data", () => {
      const signRequest = { challenge: "abc" } as unknown as WebAuthnSignRequest;
      component.webAuthnTriggered.set(signRequest);
      component.username.set("test-user");
      (component as unknown as { transactionId: string }).transactionId = "tx-webauthn";
      const mockResponse = new MockPiResponse<AuthData, AuthDetail>({ detail: new MockAuthDetail() });
      jest.spyOn(validateService, "authenticateWebAuthn").mockReturnValue(of(mockResponse));

      component.webAuthnLogin();

      expect(validateService.authenticateWebAuthn).toHaveBeenCalledWith({
        signRequest: signRequest,
        transaction_id: "tx-webauthn",
        username: "test-user"
      });
    });

    it("sends the realm of the first request with the WebAuthn response, not the realm that is selected now", () => {
      const signRequest = { challenge: "abc" } as unknown as WebAuthnSignRequest;
      component.webAuthnTriggered.set(signRequest);
      component.username.set("test-user");
      component.realm.set("other-realm");
      const internals = component as unknown as { transactionId: string; challengeRealm: string };
      internals.transactionId = "tx-webauthn";
      internals.challengeRealm = "test-realm";
      const mockResponse = new MockPiResponse<AuthData, AuthDetail>({ detail: new MockAuthDetail() });
      jest.spyOn(validateService, "authenticateWebAuthn").mockReturnValue(of(mockResponse));

      component.webAuthnLogin();

      expect(validateService.authenticateWebAuthn).toHaveBeenCalledWith({
        signRequest: signRequest,
        transaction_id: "tx-webauthn",
        username: "test-user",
        realm: "test-realm"
      });
    });

    it("empties the alert during a WebAuthn retry, so that the same error is announced again", () => {
      const webAuthnResult = new Subject<AuthResponse>();
      jest.spyOn(validateService, "authenticateWebAuthn").mockReturnValue(webAuthnResult);
      component.webAuthnTriggered.set({ challenge: "abc" } as unknown as WebAuthnSignRequest);
      component.errorMessage.set("Error during WebAuthn login");
      fixture.detectChanges();
      const alert = fixture.nativeElement.querySelector(".error-message[role=alert]") as HTMLElement;

      component.webAuthnLogin();
      fixture.detectChanges();

      expect(alert.textContent?.trim()).toBe("");

      webAuthnResult.error(new DOMException("The relying party ID is not valid.", "SecurityError"));
      fixture.detectChanges();

      expect(alert.textContent).toContain("Error during WebAuthn login");
    });

    it("shows no error when the user closes the WebAuthn dialog", () => {
      jest
        .spyOn(validateService, "authenticateWebAuthn")
        .mockReturnValue(
          throwError(() => new DOMException("The operation either timed out or was not allowed.", "NotAllowedError"))
        );
      component.webAuthnTriggered.set({ challenge: "abc" } as unknown as WebAuthnSignRequest);
      component.errorMessage.set("Error during WebAuthn login");
      fixture.detectChanges();
      const alert = fixture.nativeElement.querySelector(".error-message[role=alert]") as HTMLElement;

      component.webAuthnLogin();
      fixture.detectChanges();

      expect(alert.textContent?.trim()).toBe("");
    });

    it("should do nothing if webAuthn is not triggered", () => {
      const webAuthnSpy = jest.spyOn(validateService, "authenticateWebAuthn");
      component.webAuthnTriggered.set(null);

      component.webAuthnLogin();

      expect(webAuthnSpy).not.toHaveBeenCalled();
    });
  });

  describe("Push Polling", () => {
    beforeEach(() => {
      jest.useFakeTimers();
    });

    afterEach(() => {
      jest.useRealTimers();
    });

    it("should start polling when a push challenge is received", async () => {
      const pollSpy = jest.spyOn(validateService, "pollTransaction").mockReturnValue(of(false));
      const challengeResponse = new MockPiResponse<AuthData, AuthDetail>({
        detail: {
          transaction_id: "tx-push",
          multi_challenge: [{ type: "push" } as MultiChallenge]
        },
        result: { authentication: "CHALLENGE", status: true }
      });
      authService.authenticate.mockReturnValue(of(challengeResponse));

      component.onSubmit();
      jest.advanceTimersByTime(1000); // Let some polling happen (5 polls at 200ms)
      await Promise.resolve();

      expect(component.pushTriggered()).toBe(true);
      expect(pollSpy).toHaveBeenCalledWith("tx-push");
      expect(pollSpy.mock.calls.length).toBeGreaterThan(1);

      component.ngOnDestroy(); // cleanup
    });

    it("should stop polling and log in on successful poll", async () => {
      // Succeed on second poll
      jest.spyOn(validateService, "pollTransaction").mockReturnValueOnce(of(false)).mockReturnValueOnce(of(true));
      const successResponse = MockPiResponse.fromValue<AuthData, AuthDetail>({ token: "push-token" } as AuthData);
      authService.authenticate.mockReturnValue(of(successResponse));
      const internals = component as unknown as { transactionId: string; startPushPolling: () => void };
      internals.transactionId = "tx-push-success";
      component.username.set("test-user");

      internals.startPushPolling();
      jest.advanceTimersByTime(500); // 2 polls at 200ms interval + buffer
      await Promise.resolve();

      expect(authService.authenticate).toHaveBeenCalledWith({
        username: "test-user",
        password: "",
        transaction_id: "tx-push-success"
      });
    });

    it("sends the realm of the first request in the request that ends the push login", async () => {
      jest.spyOn(validateService, "pollTransaction").mockReturnValueOnce(of(true));
      authService.authenticate.mockReturnValue(new Subject<AuthResponse>());
      component.realm.set("realm1");
      const internals = component as unknown as {
        transactionId: string;
        challengeRealm: string;
        startPushPolling: () => void;
      };
      internals.transactionId = "tx-push-realm";
      internals.challengeRealm = "realm2";
      component.username.set("test-user");

      internals.startPushPolling();
      jest.advanceTimersByTime(0);
      await Promise.resolve();

      expect(authService.authenticate).toHaveBeenCalledWith({
        username: "test-user",
        password: "",
        transaction_id: "tx-push-realm",
        realm: "realm2"
      });
    });

    it("empties the alert before the request that ends the push login, to announce a repeated failure", async () => {
      jest.spyOn(validateService, "pollTransaction").mockReturnValueOnce(of(false)).mockReturnValueOnce(of(true));
      const loginResult = new Subject<AuthResponse>();
      authService.authenticate.mockReturnValue(loginResult);
      const internals = component as unknown as { transactionId: string; startPushPolling: () => void };
      internals.transactionId = "tx-push-retry";
      component.errorMessage.set("Authentication failed.");

      internals.startPushPolling();
      jest.advanceTimersByTime(500);
      await Promise.resolve();

      expect(authService.authenticate).toHaveBeenCalled();
      expect(component.errorMessage()).toBe("");

      loginResult.error(new HttpErrorResponse({ status: 401 }));

      expect(component.errorMessage()).toBe("Authentication failed.");
    });
  });

  describe("logout", () => {
    it("delegates to authService.logout() (which clears storage and navigates)", () => {
      const authServiceSpy = jest.spyOn(authService, "logout");
      component.logout();
      expect(authServiceSpy).toHaveBeenCalled();
    });
  });

  describe("Realm Selection", () => {
    it("should display realm selection if realms are provided", () => {
      configService.config.set({
        ...configService.config(),
        realms: "realm1,realm2"
      });
      fixture.detectChanges();

      expect(component.realms()).toEqual(["realm1", "realm2"]);
      expect(component.realm()).toEqual("realm1");
      const realmSelect = fixture.debugElement.query(By.css("mat-select"));
      expect(realmSelect).toBeTruthy();

      // Open the select dropdown to render options
      realmSelect.componentInstance.open();
      fixture.detectChanges();

      const options = fixture.debugElement.queryAll(By.css("mat-option"));
      expect(options.length).toBe(2);
      expect(options[0].nativeElement.textContent).toContain("realm1");
      expect(options[1].nativeElement.textContent).toContain("realm2");
    });

    it("should preselect the first realm", () => {
      configService.config.set({
        ...configService.config(),
        realms: "realmA,realmB"
      });
      fixture.detectChanges();

      expect(component.realm()).toBe("realmA");
    });

    describe("bound select", () => {
      const flush = async () => {
        fixture.detectChanges();
        await fixture.whenStable();
        fixture.detectChanges();
      };
      const pickRealm = async (index: number) => {
        fixture.debugElement.query(By.css("mat-select")).componentInstance.open();
        await flush();
        (document.querySelectorAll("mat-option")[index] as HTMLElement).click();
        await flush();
      };

      beforeEach(async () => {
        configService.config.set({ ...configService.config(), realms: "realm1,realm2" });
        await flush();
      });

      it("should show the model value in the select", () => {
        const select = fixture.debugElement.query(By.css("mat-select")).componentInstance;
        expect(select.value).toBe("realm1");
      });

      it("should update the model when a realm is chosen", async () => {
        await pickRealm(1);

        expect(component.realm()).toBe("realm2");
      });

      it("should send the chosen realm in the submit payload", async () => {
        component.username.set("test-user");
        component.password.set("test-pass");
        await pickRealm(1);

        component.onSubmit();

        expect(authService.authenticate).toHaveBeenCalledWith({
          username: "test-user",
          password: "test-pass",
          realm: "realm2"
        });
      });

      it("should clear the realm when the clear button is clicked", async () => {
        const clearButton = fixture.debugElement.query(By.css("app-clear-button button"));
        clearButton.nativeElement.click();
        await flush();

        expect(component.realm()).toBe("");
        expect(fixture.debugElement.query(By.css("app-clear-button"))).toBeFalsy();
        expect(fixture.debugElement.query(By.css("mat-select")).componentInstance.value).toBe("");
      });
    });

    it("should not display realm selection if realms list is empty", () => {
      configService.config.set({
        ...configService.config(),
        realms: ""
      });
      fixture.detectChanges();

      const realmSelect = fixture.debugElement.query(By.css("mat-select"));
      expect(realmSelect).toBeFalsy();
    });
  });

  describe("Accessible names and messages", () => {
    const textButtons = (): HTMLButtonElement[] =>
      (Array.from(fixture.nativeElement.querySelectorAll("button")) as HTMLButtonElement[]).filter((button) =>
        visibleText(button)
      );

    it("names the Log In and passkey buttons by their visible text", () => {
      configService.config.set({ ...configService.config(), passkey_login: "show" });
      fixture.detectChanges();

      expect(textButtons().map(visibleText)).toEqual(["Log In", "Log In With Passkey"]);
      expect(textButtons().filter((button) => button.hasAttribute("aria-label"))).toEqual([]);
    });

    it("names the WebAuthn button by its visible text", () => {
      component.showOtpField.set(true);
      component.webAuthnTriggered.set(mockWebAuthnSignRequest("credential-key-1"));
      fixture.detectChanges();

      const webAuthnButton = textButtons().find((button) => button.textContent?.includes("WebAuthn"));
      expect(webAuthnButton).toBeDefined();
      expect(webAuthnButton?.hasAttribute("aria-label")).toBe(false);
    });

    it("announces the authentication messages in a status region that is present before they arrive", () => {
      fixture.detectChanges();
      const status = fixture.nativeElement.querySelector(".login-message[role=status]") as HTMLElement;
      expect(status).not.toBeNull();
      expect(status.textContent?.trim()).toBe("");

      component.authMessage.set(["Please enter OTP"]);
      fixture.detectChanges();

      expect(fixture.nativeElement.querySelector(".login-message[role=status]")).toBe(status);
      expect(status.textContent).toContain("Please enter OTP");
    });

    it("shows a login error in an alert that is present before the error arrives", () => {
      fixture.detectChanges();
      const alert = fixture.nativeElement.querySelector(".error-message[role=alert]") as HTMLElement;
      expect(alert).not.toBeNull();
      expect(alert.textContent?.trim()).toBe("");

      component.errorMessage.set("Invalid credentials");
      fixture.detectChanges();

      expect(fixture.nativeElement.querySelector(".error-message[role=alert]")).toBe(alert);
      expect(alert.textContent).toContain("Invalid credentials");
    });
  });

  describe("Restart login button", () => {
    const restartButton = (): HTMLButtonElement | null => fixture.nativeElement.querySelector(".reset-btn");

    it("is hidden until the one-time password is asked for", () => {
      fixture.detectChanges();
      expect(restartButton()).toBeNull();
    });

    it("sits below the login button and is named by its visible text", () => {
      component.showOtpField.set(true);
      fixture.detectChanges();

      const buttons = Array.from(fixture.nativeElement.querySelectorAll(".login-buttons > button")) as HTMLElement[];
      expect(buttons).toHaveLength(2);
      expect(buttons[0].classList).toContain("login-btn");
      expect(buttons[1]).toBe(restartButton());
      expect(restartButton()?.textContent).toContain("Restart Login");
      expect(restartButton()?.hasAttribute("aria-label")).toBe(false);
    });

    it("returns to the first login step", () => {
      component.showOtpField.set(true);
      fixture.detectChanges();

      restartButton()?.click();
      fixture.detectChanges();

      expect(component.showOtpField()).toBe(false);
      expect(restartButton()).toBeNull();
    });
  });

  describe("Requests of an ended login", () => {
    const challengeResponse = (transactionId: string) =>
      new MockPiResponse<AuthData, AuthDetail>({
        detail: {
          transaction_id: transactionId,
          multi_challenge: [{ type: "hotp", message: "Enter the OTP" } as MultiChallenge]
        },
        result: { authentication: "CHALLENGE", status: true }
      });
    const internals = () => component as unknown as { transactionId: string; startPushPolling: () => void };

    const startOtpAnswer = (answer: Subject<AuthResponse>) => {
      authService.authenticate.mockReturnValueOnce(of(challengeResponse("tx-first"))).mockReturnValueOnce(answer);
      component.username.set("test-user");
      component.password.set("test-pass");
      component.onSubmit();
      component.otp.set("123456");
      component.onSubmit();
    };
    const startWebAuthnAnswer = (answer: Subject<AuthResponse>) => {
      component.showOtpField.set(true);
      component.webAuthnTriggered.set({ challenge: "abc" } as unknown as WebAuthnSignRequest);
      jest.spyOn(validateService, "authenticateWebAuthn").mockReturnValue(answer);
      component.webAuthnLogin();
    };
    const startFinalPushRequest = (answer: Subject<AuthResponse>) => {
      component.showOtpField.set(true);
      jest.spyOn(validateService, "pollTransaction").mockReturnValue(of(true));
      authService.authenticate.mockReturnValue(answer);
      internals().transactionId = "tx-push";
      internals().startPushPolling();
      jest.advanceTimersByTime(0);
    };

    beforeEach(() => {
      jest.useFakeTimers();
    });

    afterEach(() => {
      jest.useRealTimers();
    });

    it.each([
      ["the OTP answer", startOtpAnswer],
      ["the WebAuthn answer", startWebAuthnAnswer],
      ["the final push request", startFinalPushRequest]
    ])("ignores the late answer to %s after Restart Login", (_, startRequest) => {
      const answer = new Subject<AuthResponse>();
      startRequest(answer);

      expect(answer.observed).toBe(true);

      component.resetLogin();

      expect(answer.observed).toBe(false);

      answer.next(challengeResponse("tx-late"));

      expect(component.showOtpField()).toBe(false);
      expect(internals().transactionId).toBe("");
      expect(component.errorMessage()).toBe("");
    });

    it("ignores the late answer of the remote login after the switch to the credentials form", () => {
      configService.config.set({ ...configService.config(), remote_user: "testuser", force_remote_user: false });
      const answer = new Subject<AuthResponse>();
      authService.authenticate.mockReturnValue(answer);
      component.remoteLogin();

      expect(answer.observed).toBe(true);

      component.switchToCredentialsLogin();

      expect(answer.observed).toBe(false);

      answer.error(new HttpErrorResponse({ status: 401 }));

      expect(component.errorMessage()).toBe("");
    });

    it.each([
      [
        "a password login",
        (answer: Subject<AuthResponse>) => {
          authService.authenticate.mockReturnValue(answer);
          component.username.set("test-user");
          component.password.set("test-pass");
          component.onSubmit();
        }
      ],
      [
        "a login of the passkey button",
        (answer: Subject<AuthResponse>) => {
          jest.spyOn(validateService, "authenticatePasskey").mockReturnValue(answer);
          component.passkeyLogin();
        }
      ]
    ])("ends %s that still runs when the login page closes", (_, startLogin) => {
      const answer = new Subject<AuthResponse>();
      startLogin(answer);

      expect(answer.observed).toBe(true);

      fixture.destroy();

      expect(answer.observed).toBe(false);
    });

    const startFirstRequest = (answer: Subject<AuthResponse>) => {
      authService.authenticate.mockReturnValue(answer);
      component.username.set("test-user");
      component.password.set("test-pass");
      component.onSubmit();
    };
    const startRemoteLogin = (answer: Subject<AuthResponse>) => {
      configService.config.set({ ...configService.config(), remote_user: "testuser", force_remote_user: false });
      authService.authenticate.mockReturnValue(answer);
      component.remoteLogin();
    };

    it.each([
      ["Log In with the password", startFirstRequest, () => component.onSubmit(), () => authService.authenticate],
      ["Log In with the OTP", startOtpAnswer, () => component.onSubmit(), () => authService.authenticate],
      ["the remote login", startRemoteLogin, () => component.remoteLogin(), () => authService.authenticate],
      [
        "the WebAuthn button",
        startWebAuthnAnswer,
        () => component.webAuthnLogin(),
        () => validateService.authenticateWebAuthn as jest.Mock
      ]
    ])(
      "starts no second request on a second click of %s while the first one runs, and keeps the first one",
      (_, startRequest, clickAgain, requestMock) => {
        const answer = new Subject<AuthResponse>();
        startRequest(answer);
        const requestCount = requestMock().mock.calls.length;

        clickAgain();

        expect(requestMock().mock.calls.length).toBe(requestCount);
        expect(answer.observed).toBe(true);

        answer.error(new HttpErrorResponse({ status: 401 }));
        clickAgain();

        expect(requestMock().mock.calls.length).toBe(requestCount + 1);
      }
    );

    it.each([
      [
        "Restart Login",
        () => {
          startOtpAnswer(new Subject<AuthResponse>());
          component.resetLogin();
        }
      ],
      [
        "the passkey button",
        () => {
          startFirstRequest(new Subject<AuthResponse>());
          jest.spyOn(validateService, "authenticatePasskey").mockReturnValue(new Subject<AuthResponse>());
          component.passkeyLogin();
        }
      ]
    ])("lets Log In start a new login after %s ends the running request", (_, endRunningRequest) => {
      endRunningRequest();
      const requestCount = authService.authenticate.mock.calls.length;
      component.username.set("test-user");
      component.password.set("test-pass");

      component.onSubmit();

      expect(authService.authenticate.mock.calls.length).toBe(requestCount + 1);
    });
  });

  describe("Passkey autofill", () => {
    interface AutofillArguments {
      signal: AbortSignal;
      onChallenge: (validitySeconds: number) => void;
      onChallengeError: () => void;
      onCredential: () => void;
    }

    interface AutofillRequest extends AutofillArguments {
      result: Subject<AuthResponse>;
    }

    let autofillRequests: AutofillRequest[];
    let visibilityState: jest.SpyInstance | undefined;
    const usernameInput = (): HTMLInputElement | null => fixture.nativeElement.querySelector("#username");
    const lastRequest = (): AutofillRequest => autofillRequests[autofillRequests.length - 1];
    const enableAutofill = () => {
      configService.config.set({ ...configService.config(), passkey_autofill: true });
      fixture.detectChanges();
    };

    beforeEach(() => {
      autofillRequests = [];
      // As in the service, the request completes when the signal aborts it
      validateService.authenticatePasskeyWithAutofill.mockImplementation((args: AutofillArguments) => {
        const result = new Subject<AuthResponse>();
        args.signal.addEventListener("abort", () => result.complete());
        autofillRequests.push({ ...args, result });
        return result;
      });
    });

    afterEach(() => {
      visibilityState?.mockRestore();
      visibilityState = undefined;
      jest.useRealTimers();
    });

    it("is off without the passkey_autofill policy", () => {
      fixture.detectChanges();

      expect(validateService.authenticatePasskeyWithAutofill).not.toHaveBeenCalled();
      expect(usernameInput()?.getAttribute("autocomplete")).toBe("username");
    });

    it("offers the passkeys in the suggestions of the username field with the policy", () => {
      enableAutofill();

      expect(autofillRequests).toHaveLength(1);
      expect(usernameInput()?.getAttribute("autocomplete")).toBe("username webauthn");
    });

    it("logs in with the passkey that the user selects", () => {
      authService.authData.set({ ...authService.authData()!, admin_dashboard: true });
      enableAutofill();

      lastRequest().result.next(MockPiResponse.fromValue<AuthData, AuthDetail>({ token: "passkey-token" } as AuthData));
      fixture.detectChanges();

      expect(router.navigateByUrl).toHaveBeenCalledWith("/dashboard");
      expect(autofillRequests).toHaveLength(1);
    });

    it("shows the error of the server and starts a new request with a new challenge", () => {
      enableAutofill();

      lastRequest().result.error(
        new HttpErrorResponse({ error: { result: { error: { message: "Passkey auth failed" } } }, status: 401 })
      );
      fixture.detectChanges();

      expect(component.errorMessage()).toBe("Passkey auth failed");
      expect(autofillRequests).toHaveLength(2);
    });

    it("empties the alerts when the user selects a passkey, so that a repeated failure is announced again", () => {
      const serverError = () =>
        new HttpErrorResponse({ error: { result: { error: { message: "Passkey auth failed" } } }, status: 401 });
      enableAutofill();
      lastRequest().result.error(serverError());
      fixture.detectChanges();

      // The new challenge keeps the error, so that the user can read it
      lastRequest().onChallenge(120);
      expect(component.errorMessage()).toBe("Passkey auth failed");

      lastRequest().onCredential();
      expect(component.errorMessage()).toBe("");

      lastRequest().result.error(serverError());
      fixture.detectChanges();
      expect(component.errorMessage()).toBe("Passkey auth failed");

      // The status alert shows a passkey that the server answered with a challenge
      lastRequest().result.next(
        new MockPiResponse<AuthData, AuthDetail>({ detail: {}, result: { authentication: "CHALLENGE", status: true } })
      );
      fixture.detectChanges();
      expect(component.authMessage()).toEqual(["Login with passkey failed."]);

      lastRequest().onCredential();
      expect(component.authMessage()).toEqual([]);
    });

    it("ends a password login that still runs when the user selects a passkey", () => {
      enableAutofill();
      const passwordAnswer = new Subject<AuthResponse>();
      authService.authenticate.mockReturnValue(passwordAnswer);
      component.username.set("test-user");
      component.password.set("test-pass");
      component.onSubmit();

      expect(passwordAnswer.observed).toBe(true);

      lastRequest().onCredential();

      expect(passwordAnswer.observed).toBe(false);
    });

    it("ends the check of the selected passkey when the user submits the password, and starts again", () => {
      enableAutofill();
      lastRequest().onCredential();
      authService.authenticate.mockReturnValue(new Subject<AuthResponse>());
      component.username.set("test-user");
      component.password.set("test-pass");

      component.onSubmit();
      fixture.detectChanges();

      expect(autofillRequests[0].signal.aborted).toBe(true);
      expect(autofillRequests).toHaveLength(2);
    });

    it("counts the stop time from the start of the request, not from the arrival of the challenge", () => {
      jest.useFakeTimers();
      visibilityState = jest.spyOn(document, "visibilityState", "get").mockReturnValue("visible");
      enableAutofill();

      // The challenge arrives 3 seconds after the start of the request
      jest.advanceTimersByTime(3_000);
      lastRequest().onChallenge(5);

      expect(autofillRequests[0].signal.aborted).toBe(true);
    });

    it("does not stop the request while the server checks the passkey that the user selected", () => {
      jest.useFakeTimers();
      enableAutofill();
      lastRequest().onChallenge(120);
      lastRequest().onCredential();

      jest.advanceTimersByTime(110_000);
      fixture.detectChanges();

      expect(autofillRequests[0].signal.aborted).toBe(false);
      expect(autofillRequests).toHaveLength(1);
    });

    it("starts a new request if the server answers the passkey with a challenge", () => {
      enableAutofill();

      lastRequest().result.next(
        new MockPiResponse<AuthData, AuthDetail>({ detail: {}, result: { authentication: "CHALLENGE", status: true } })
      );
      fixture.detectChanges();

      expect(component.authMessage()).toEqual(["Login with passkey failed."]);
      expect(component.showOtpField()).toBe(false);
      expect(autofillRequests).toHaveLength(2);
    });

    it("starts a new request after an error of the browser, but stops after three errors in a row", () => {
      const consoleError = jest.spyOn(console, "error").mockImplementation();
      enableAutofill();

      for (let attempt = 0; attempt < 3; attempt++) {
        lastRequest().result.error(new DOMException("The operation was aborted.", "NotAllowedError"));
        fixture.detectChanges();
      }

      expect(autofillRequests).toHaveLength(3);
      expect(component.errorMessage()).toBe("");
      expect(consoleError).toHaveBeenCalledTimes(1);
      consoleError.mockRestore();
    });

    it("stays off after three errors of the browser in a row, also after the passkey button and Restart Login", () => {
      const consoleError = jest.spyOn(console, "error").mockImplementation();
      enableAutofill();
      for (let attempt = 0; attempt < 3; attempt++) {
        lastRequest().result.error(new DOMException("The operation was aborted.", "NotAllowedError"));
        fixture.detectChanges();
      }
      expect(autofillRequests).toHaveLength(3);

      const buttonResult = new Subject<AuthResponse>();
      validateService.authenticatePasskey.mockReturnValue(buttonResult);
      component.passkeyLogin();
      fixture.detectChanges();
      buttonResult.error(new DOMException("The operation was aborted.", "NotAllowedError"));
      fixture.detectChanges();

      expect(autofillRequests).toHaveLength(3);

      component.showOtpField.set(true);
      fixture.detectChanges();
      component.resetLogin();
      fixture.detectChanges();

      expect(autofillRequests).toHaveLength(3);
      consoleError.mockRestore();
    });

    it("counts only the errors of the browser in a row", () => {
      enableAutofill();

      for (let attempt = 0; attempt < 2; attempt++) {
        lastRequest().result.error(new DOMException("The operation was aborted.", "NotAllowedError"));
        fixture.detectChanges();
      }
      lastRequest().result.error(new HttpErrorResponse({ status: 401 }));
      fixture.detectChanges();
      lastRequest().result.error(new DOMException("The operation was aborted.", "NotAllowedError"));
      fixture.detectChanges();

      expect(autofillRequests).toHaveLength(5);
    });

    it("waits 10 seconds after the server gave no challenge, and stays off after three such requests in a row", () => {
      jest.useFakeTimers();
      visibilityState = jest.spyOn(document, "visibilityState", "get").mockReturnValue("visible");
      const consoleError = jest.spyOn(console, "error").mockImplementation();
      enableAutofill();

      for (let attempt = 1; attempt < 3; attempt++) {
        lastRequest().onChallengeError();
        lastRequest().result.complete();
        fixture.detectChanges();
        jest.advanceTimersByTime(9_999);
        fixture.detectChanges();
        expect(autofillRequests).toHaveLength(attempt);

        jest.advanceTimersByTime(1);
        fixture.detectChanges();
        expect(autofillRequests).toHaveLength(attempt + 1);
      }
      lastRequest().onChallengeError();
      lastRequest().result.complete();
      fixture.detectChanges();
      jest.advanceTimersByTime(60_000);
      fixture.detectChanges();

      expect(autofillRequests).toHaveLength(3);
      expect(component.errorMessage()).toBe("");
      expect(consoleError).toHaveBeenCalledTimes(1);
      consoleError.mockRestore();
    });

    it("counts only the requests without a challenge in a row", () => {
      jest.useFakeTimers();
      visibilityState = jest.spyOn(document, "visibilityState", "get").mockReturnValue("visible");
      enableAutofill();
      const requestWithoutChallenge = () => {
        lastRequest().onChallengeError();
        lastRequest().result.complete();
        fixture.detectChanges();
        jest.advanceTimersByTime(10_000);
        fixture.detectChanges();
      };

      requestWithoutChallenge();
      requestWithoutChallenge();
      lastRequest().onChallenge(120);
      lastRequest().result.error(new HttpErrorResponse({ status: 401 }));
      fixture.detectChanges();
      requestWithoutChallenge();
      requestWithoutChallenge();

      expect(autofillRequests).toHaveLength(6);
    });

    describe("after a successful login with a challenge", () => {
      const successResponse = () =>
        MockPiResponse.fromValue<AuthData, AuthDetail>({ token: "login-token" } as AuthData);

      beforeEach(() => {
        jest.useFakeTimers();
        authService.authData.set({ ...authService.authData()!, admin_dashboard: true });
        enableAutofill();
        authService.authenticate.mockReturnValueOnce(
          of(
            new MockPiResponse<AuthData, AuthDetail>({
              detail: {
                transaction_id: "tx-challenge",
                multi_challenge: [
                  { type: "hotp", message: "Enter the OTP" } as MultiChallenge,
                  { type: "push", message: "Confirm the login on your phone" } as MultiChallenge
                ]
              },
              result: { authentication: "CHALLENGE", status: true }
            })
          )
        );
        validateService.pollTransaction.mockReturnValue(of(false));
        component.username.set("test-user");
        component.password.set("test-pass");
        component.onSubmit();
        fixture.detectChanges();
      });

      it.each([
        [
          "the OTP",
          () => {
            authService.authenticate.mockReturnValueOnce(of(successResponse()));
            component.otp.set("123456");
            component.onSubmit();
          }
        ],
        [
          "WebAuthn",
          () => {
            component.webAuthnTriggered.set({ challenge: "abc" } as unknown as WebAuthnSignRequest);
            validateService.authenticateWebAuthn.mockReturnValue(of(successResponse()));
            component.webAuthnLogin();
          }
        ],
        [
          "push",
          () => {
            authService.authenticate.mockReturnValueOnce(of(successResponse()));
            validateService.pollTransaction.mockReturnValue(of(true));
            jest.advanceTimersByTime(500);
          }
        ]
      ])("requests no new passkey challenge and stops the push polling after %s", (_, logIn) => {
        expect(autofillRequests).toHaveLength(1);
        expect(autofillRequests[0].signal.aborted).toBe(true);

        logIn();
        fixture.detectChanges();
        const pollCount = validateService.pollTransaction.mock.calls.length;
        jest.advanceTimersByTime(60_000);
        fixture.detectChanges();

        expect(router.navigateByUrl).toHaveBeenCalledWith("/dashboard");
        expect(autofillRequests).toHaveLength(1);
        expect(validateService.pollTransaction.mock.calls.length).toBe(pollCount);
      });
    });

    it("gets a new challenge shortly before the server refuses the old one", () => {
      jest.useFakeTimers();
      visibilityState = jest.spyOn(document, "visibilityState", "get").mockReturnValue("visible");
      enableAutofill();
      lastRequest().onChallenge(120);

      jest.advanceTimersByTime(109_999);
      expect(autofillRequests[0].signal.aborted).toBe(false);

      jest.advanceTimersByTime(1);
      fixture.detectChanges();

      expect(autofillRequests[0].signal.aborted).toBe(true);
      expect(autofillRequests).toHaveLength(2);
    });

    it("stops the request before a short challenge expires, and gets the next one 10 seconds after the last", () => {
      jest.useFakeTimers();
      visibilityState = jest.spyOn(document, "visibilityState", "get").mockReturnValue("visible");
      enableAutofill();
      lastRequest().onChallenge(5);

      jest.advanceTimersByTime(2_499);
      expect(autofillRequests[0].signal.aborted).toBe(false);

      jest.advanceTimersByTime(1);
      fixture.detectChanges();

      expect(autofillRequests[0].signal.aborted).toBe(true);
      expect(autofillRequests).toHaveLength(1);

      jest.advanceTimersByTime(7_499);
      fixture.detectChanges();
      expect(autofillRequests).toHaveLength(1);

      jest.advanceTimersByTime(1);
      fixture.detectChanges();
      expect(autofillRequests).toHaveLength(2);
    });

    it("stops the request on time if the system clock is set back", () => {
      jest.useFakeTimers();
      visibilityState = jest.spyOn(document, "visibilityState", "get").mockReturnValue("visible");
      enableAutofill();
      lastRequest().onChallenge(120);

      jest.setSystemTime(Date.now() - 100_000);
      jest.advanceTimersByTime(109_999);
      expect(autofillRequests[0].signal.aborted).toBe(false);

      jest.advanceTimersByTime(1);
      expect(autofillRequests[0].signal.aborted).toBe(true);
    });

    it("stops the request after a system sleep, which pauses the timers but not the clock of the server", () => {
      jest.useFakeTimers();
      visibilityState = jest.spyOn(document, "visibilityState", "get").mockReturnValue("visible");
      enableAutofill();
      lastRequest().onChallenge(120);
      jest.advanceTimersByTime(50_000);

      expect(autofillRequests[0].signal.aborted).toBe(false);

      // The system sleeps for 100 seconds: the clock goes on, but the timers and performance.now() do not
      jest.setSystemTime(Date.now() + 100_000);
      jest.advanceTimersByTime(1_000);
      fixture.detectChanges();

      expect(autofillRequests[0].signal.aborted).toBe(true);
      expect(autofillRequests).toHaveLength(2);
    });

    it("keeps the wait for the next challenge after Restart Login", () => {
      jest.useFakeTimers();
      visibilityState = jest.spyOn(document, "visibilityState", "get").mockReturnValue("visible");
      enableAutofill();
      lastRequest().onChallenge(5);
      jest.advanceTimersByTime(2_500);
      fixture.detectChanges();

      component.showOtpField.set(true);
      fixture.detectChanges();
      component.resetLogin();
      fixture.detectChanges();

      expect(autofillRequests).toHaveLength(1);

      jest.advanceTimersByTime(7_500);
      fixture.detectChanges();

      expect(autofillRequests).toHaveLength(2);
    });

    it("gets the next challenge of a page that is hidden at the end of the wait when the page becomes visible", () => {
      jest.useFakeTimers();
      visibilityState = jest.spyOn(document, "visibilityState", "get").mockReturnValue("visible");
      enableAutofill();
      lastRequest().onChallenge(5);
      jest.advanceTimersByTime(2_500);
      fixture.detectChanges();

      expect(autofillRequests[0].signal.aborted).toBe(true);

      visibilityState.mockReturnValue("hidden");
      jest.advanceTimersByTime(7_500);
      fixture.detectChanges();

      expect(autofillRequests).toHaveLength(1);

      visibilityState.mockReturnValue("visible");
      document.dispatchEvent(new Event("visibilitychange"));
      fixture.detectChanges();

      expect(autofillRequests).toHaveLength(2);
    });

    it("gets the new challenge of a hidden page when the page becomes visible again", () => {
      jest.useFakeTimers();
      visibilityState = jest.spyOn(document, "visibilityState", "get").mockReturnValue("hidden");
      enableAutofill();
      lastRequest().onChallenge(120);

      jest.advanceTimersByTime(110_000);
      fixture.detectChanges();

      expect(autofillRequests[0].signal.aborted).toBe(true);
      expect(autofillRequests).toHaveLength(1);

      visibilityState.mockReturnValue("visible");
      document.dispatchEvent(new Event("visibilitychange"));
      fixture.detectChanges();

      expect(autofillRequests).toHaveLength(2);

      // A further change of the visibility starts no further request
      document.dispatchEvent(new Event("visibilitychange"));
      fixture.detectChanges();

      expect(autofillRequests).toHaveLength(2);
    });

    it("stops its request while the passkey login button runs its own, and starts again after a failed login", () => {
      enableAutofill();
      const buttonResult = new Subject<AuthResponse>();
      let autofillAbortedBeforeButtonRequest: boolean | undefined;
      validateService.authenticatePasskey.mockImplementation(() => {
        autofillAbortedBeforeButtonRequest = autofillRequests[0].signal.aborted;
        return buttonResult;
      });

      component.passkeyLogin();
      fixture.detectChanges();

      expect(autofillAbortedBeforeButtonRequest).toBe(true);
      expect(autofillRequests).toHaveLength(1);

      buttonResult.error(new DOMException("The operation was aborted.", "NotAllowedError"));
      fixture.detectChanges();

      expect(autofillRequests).toHaveLength(2);
    });

    it("stops while the one-time password is asked for, and starts again after Restart Login", () => {
      enableAutofill();

      component.showOtpField.set(true);
      fixture.detectChanges();

      expect(autofillRequests[0].signal.aborted).toBe(true);
      expect(usernameInput()).toBeNull();

      component.resetLogin();
      fixture.detectChanges();

      expect(autofillRequests).toHaveLength(2);
    });

    it("waits in the remote login view until the user switches to the credentials form", () => {
      configService.config.set({
        ...configService.config(),
        remote_user: "testuser",
        force_remote_user: false,
        passkey_autofill: true
      });
      fixture.detectChanges();

      expect(autofillRequests).toHaveLength(0);

      component.switchToCredentialsLogin();
      fixture.detectChanges();

      expect(autofillRequests).toHaveLength(1);
    });

    it("stops its request when the login page closes", () => {
      enableAutofill();

      fixture.destroy();

      expect(autofillRequests[0].signal.aborted).toBe(true);
    });

    it("passes the axe accessibility checks", async () => {
      enableAutofill();

      expect(await axe(fixture.nativeElement)).toHaveNoViolations();
    });
  });

  describe("Remote user login", () => {
    const buttonWithText = (text: string): HTMLButtonElement | null =>
      (Array.from(fixture.nativeElement.querySelectorAll("button")) as HTMLButtonElement[]).find(
        (button) => visibleText(button) === text
      ) ?? null;

    it("should show remote user login button when remote_user is set", () => {
      configService.config.set({ ...configService.config(), remote_user: "testuser", force_remote_user: false });
      fixture.detectChanges();
      expect(buttonWithText("Log In")).not.toBeNull();
    });

    it("should call remoteLogin and authenticate with remote_user", () => {
      configService.config.set({ ...configService.config(), remote_user: "testuser", force_remote_user: false });
      fixture.detectChanges();
      const authSpy = jest.spyOn(authService, "authenticate").mockReturnValue(of({ result: { status: true } }));
      const remoteLoginSpy = jest.spyOn(component, "remoteLogin");
      buttonWithText("Log In")?.click();
      fixture.detectChanges();
      expect(remoteLoginSpy).toHaveBeenCalled();
      expect(authSpy).toHaveBeenCalledWith({ username: "testuser" });
    });

    it("shows a failed remote login in an alert that is present before the error arrives", () => {
      configService.config.set({ ...configService.config(), remote_user: "testuser", force_remote_user: false });
      fixture.detectChanges();
      const alert = fixture.nativeElement.querySelector(".error-message[role=alert]") as HTMLElement;
      expect(alert).not.toBeNull();
      expect(alert.textContent?.trim()).toBe("");
      jest
        .spyOn(authService, "authenticate")
        .mockReturnValue(throwError(() => ({ error: { result: { error: { message: "Remote login failed" } } } })));

      buttonWithText("Log In")?.click();
      fixture.detectChanges();

      expect(fixture.nativeElement.querySelector(".error-message[role=alert]")).toBe(alert);
      expect(alert.textContent).toContain("Remote login failed");
    });

    it("empties the alert during a remote login retry, so that the same error is announced again", () => {
      configService.config.set({ ...configService.config(), remote_user: "testuser", force_remote_user: false });
      const remoteResult = new Subject<AuthResponse>();
      jest.spyOn(authService, "authenticate").mockReturnValue(remoteResult);
      component.errorMessage.set("Remote login failed");
      fixture.detectChanges();
      const alert = fixture.nativeElement.querySelector(".error-message[role=alert]") as HTMLElement;

      buttonWithText("Log In")?.click();
      fixture.detectChanges();

      expect(alert.textContent?.trim()).toBe("");

      remoteResult.error({ error: { result: { error: { message: "Remote login failed" } } } });
      fixture.detectChanges();

      expect(alert.textContent).toContain("Remote login failed");
    });

    it("does not carry a remote login error over to the credentials form", () => {
      configService.config.set({ ...configService.config(), remote_user: "testuser", force_remote_user: false });
      fixture.detectChanges();
      component.errorMessage.set("Remote login failed");
      fixture.detectChanges();

      buttonWithText("Login with Credentials")?.click();
      fixture.detectChanges();

      expect(fixture.nativeElement.querySelector(".error-message[role=alert]")?.textContent?.trim()).toBe("");
    });

    it("remoteLogin should show error if remote_user is not set", () => {
      configService.config.set({ ...configService.config(), remote_user: "" });
      fixture.detectChanges();
      const spy = jest.spyOn(notificationService, "warning");
      component.remoteLogin();
      expect(spy).toHaveBeenCalledWith(expect.stringContaining("Remote user not available"));
    });

    it("Login with credentials button should switch to normal login", () => {
      configService.config.set({ ...configService.config(), remote_user: "testuser", force_remote_user: false });
      fixture.detectChanges();
      expect(component.useRemoteLogin()).toBe(true);
      buttonWithText("Login with Credentials")?.click();
      fixture.detectChanges();

      expect(component.useRemoteLogin()).toBe(false);
      expect(buttonWithText("Login with Credentials")).toBeNull();
      expect(fixture.nativeElement.querySelector("form .login-btn")).not.toBeNull();
    });

    it("should hide login with credentials button if forceRemoteUser is true", () => {
      configService.config.set({ ...configService.config(), remote_user: "testuser", force_remote_user: true });
      fixture.detectChanges();
      expect(buttonWithText("Login with Credentials")).toBeNull();
    });
  });
});

describe("passkeyLoginEnabled signal", () => {
  let fixture: ComponentFixture<LoginComponent>;
  let component: LoginComponent;
  let configService: ConfigService;

  beforeEach(async () => {
    await TestBed.configureTestingModule({
      imports: [LoginComponent],
      providers: [provideHttpClient(), ConfigService]
    }).compileComponents();

    fixture = TestBed.createComponent(LoginComponent);
    component = fixture.componentInstance;
    configService = TestBed.inject(ConfigService);
  });

  it("should be true if passkey_login is not 'hide'", () => {
    configService.config.set({
      ...configService.config(),
      passkey_login: "show"
    });
    fixture.detectChanges();
    expect(component.passkeyLoginEnabled()).toBe(true);

    configService.config.set({
      ...configService.config(),
      passkey_login: "somethingelse"
    });
    fixture.detectChanges();
    expect(component.passkeyLoginEnabled()).toBe(true);
  });

  it("should be false if passkey_login is 'hide'", () => {
    configService.config.set({
      ...configService.config(),
      passkey_login: "hide"
    });
    fixture.detectChanges();
    expect(component.passkeyLoginEnabled()).toBe(false);
  });
});

describe("LoginComponent password reset link", () => {
  let fixture: ComponentFixture<LoginComponent>;
  let configService: MockConfigService;

  beforeEach(async () => {
    await TestBed.configureTestingModule({
      imports: [LoginComponent],
      providers: [
        provideRouter([]),
        provideHttpClient(),
        provideHttpClientTesting(),
        { provide: AuthService, useClass: MockAuthService },
        { provide: LocalService, useClass: MockLocalService },
        { provide: NotificationService, useClass: MockNotificationService },
        { provide: ValidateService, useClass: MockValidateService },
        { provide: SessionTimerService, useClass: MockSessionTimerService },
        { provide: ConfigService, useClass: MockConfigService },
        { provide: UserSettingsService, useClass: MockUserSettingsService }
      ]
    }).compileComponents();
    configService = TestBed.inject(ConfigService) as unknown as MockConfigService;
    fixture = TestBed.createComponent(LoginComponent);
  });

  const resetLink = (): HTMLAnchorElement | null => fixture.nativeElement.querySelector(".password-reset-link");

  it("is hidden while the password_reset policy is not active", () => {
    fixture.detectChanges();
    expect(resetLink()).toBeNull();
  });

  it("links to the password recovery page if the password_reset policy is active", () => {
    configService.config.update((config) => ({ ...config, password_reset: true }));
    fixture.detectChanges();
    expect(resetLink()?.getAttribute("href")).toBe(ROUTE_PATHS.PASSWORD_RECOVERY);
  });

  it("is hidden while the one-time password is asked for", () => {
    configService.config.update((config) => ({ ...config, password_reset: true }));
    fixture.componentInstance.showOtpField.set(true);
    fixture.detectChanges();
    expect(resetLink()).toBeNull();
  });

  it("passes the axe accessibility checks", async () => {
    fixture.detectChanges();

    expect(await axe(fixture.nativeElement)).toHaveNoViolations();
  });
});

describe("passkeyAutofillStopDelay", () => {
  it.each([
    [120, 110_000],
    [30, 20_000],
    // 10 seconds before the end of a short validity is less than half of it
    [16, 8_000],
    [5, 2_500],
    [86_400, 86_390_000]
  ])("stops the request for a validity of %d s after %d ms", (validitySeconds, delay) => {
    expect(passkeyAutofillStopDelay(validitySeconds)).toBe(delay);
  });

  it.each([0, -5, NaN])("does not stop the request without a validity (%d)", (validitySeconds) => {
    expect(passkeyAutofillStopDelay(validitySeconds)).toBeNull();
  });
});
