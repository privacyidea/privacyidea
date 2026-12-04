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

import { HttpErrorResponse } from "@angular/common/http";
import {
  AfterViewInit,
  Component,
  computed,
  effect,
  ElementRef,
  inject,
  linkedSignal,
  OnDestroy,
  signal,
  ViewChild
} from "@angular/core";
import { form, FormField, required } from "@angular/forms/signals";
import { MatButtonModule } from "@angular/material/button";
import { MatIconModule } from "@angular/material/icon";
import { MatFormField, MatInput, MatLabel, MatSuffix } from "@angular/material/input";
import { Router, RouterLink } from "@angular/router";
import { challengesTriggered, isAuthenticationSuccessful } from "@app/app.component";
import { resolveLandingPath$ } from "@app/guards/auth.guard";
import { ROUTE_PATHS } from "@app/route_paths";
import { LoginLogoComponent } from "@components/shared/login-logo/login-logo.component";
import { parseRealms, RealmSelectComponent, realmParam } from "@components/shared/realm-select/realm-select.component";
import {
  AuthResponse,
  AuthService,
  AuthServiceInterface,
  PasswordLoginParams,
  WebAuthnSignRequest
} from "@services/auth/auth.service";
import { ConfigService } from "@services/config/config.service";
import { NotificationService, NotificationServiceInterface } from "@services/notification/notification.service";
import { SessionTimerService, SessionTimerServiceInterface } from "@services/session-timer/session-timer.service";
import { UiPreferencesService, UiPreferencesServiceInterface } from "@services/user-settings/ui-preferences.service";
import {
  mergeWebAuthnSignRequests,
  ValidateService,
  ValidateServiceInterface
} from "@services/validate/validate.service";
import { catchError, EMPTY, filter, Subscription, switchMap, take, timeout, timer } from "rxjs";

const PUSH_POLLING_INTERVAL_MS = 500;
const PUSH_POLLING_TIMEOUT_MS = 5 * 60 * 1000; // 5 minutes

@Component({
  selector: "app-login",
  templateUrl: "./login.component.html",
  standalone: true,
  imports: [
    FormField,
    MatFormField,
    MatInput,
    MatLabel,
    LoginLogoComponent,
    RouterLink,
    MatIconModule,
    MatButtonModule,
    RealmSelectComponent,
    MatSuffix
  ],
  styleUrl: "./login.component.scss"
})
export class LoginComponent implements OnDestroy, AfterViewInit {
  protected readonly showPasswordLabel = $localize`:@@login.showPassword:Show password`;
  protected readonly hidePasswordLabel = $localize`:@@login.hidePassword:Hide password`;
  private readonly authService: AuthServiceInterface = inject(AuthService);
  private readonly router = inject(Router);
  private readonly notificationService: NotificationServiceInterface = inject(NotificationService);
  private readonly sessionTimerService: SessionTimerServiceInterface = inject(SessionTimerService);
  private readonly uiPreferencesService: UiPreferencesServiceInterface = inject(UiPreferencesService);
  private readonly validateService: ValidateServiceInterface = inject(ValidateService);
  protected readonly configService = inject(ConfigService);
  private transactionId = "";
  private pollingSubscription: Subscription | null = null;
  @ViewChild("otpInput") otpInput!: ElementRef<HTMLInputElement>;
  @ViewChild("usernameInput") usernameInput?: ElementRef<HTMLInputElement>;
  username = signal<string>("");
  password = signal<string>("");
  hidePassword = signal<boolean>(true);
  otp = signal<string>("");

  usernameField = form(this.username, (f) => {
    required(f);
  });
  passwordField = form(this.password, (f) => {
    required(f);
  });
  otpField = form(this.otp, (f) => {
    required(f);
  });
  authMessage = signal<string[]>([]); // messages returned from the auth endpoint
  errorMessage = signal<string>("");

  showOtpField = signal<boolean>(false);
  pushTriggered = signal<boolean>(false);
  webAuthnTriggered = signal<WebAuthnSignRequest | null>(null);

  isLoginButtonDisabled = computed(() => {
    if (this.showOtpField()) {
      // Disable if OTP field is shown but empty
      return !this.otp();
    }
    // Disable if username or password fields are empty
    return !this.username() || !this.password();
  });

  realms = computed(() => parseRealms(this.configService.config()?.realms));

  realm = linkedSignal({
    source: this.realms,
    computation: (realms) => {
      if (realms.length > 0) {
        return realms[0];
      } else {
        return "";
      }
    }
  });

  passkeyLoginEnabled = computed(() => {
    const loginMode = this.configService.config()?.passkey_login;
    return loginMode !== "hide";
  });

  passwordResetEnabled = computed(() => !!this.configService.config()?.password_reset);
  protected readonly passwordRecoveryPath = ROUTE_PATHS.PASSWORD_RECOVERY;

  // custom login text configured in the policies
  loginText = computed(() => this.configService.config()?.login_text || "");

  remoteUser = computed(() => this.configService.config()?.remote_user);
  useRemoteLogin = linkedSignal(() => !!this.remoteUser());
  forceRemoteUser = computed(() => this.configService.config()?.force_remote_user);

  node = computed(() => this.configService.config()?.show_node);

  constructor() {
    // Authenticated users are redirected away from the login route by loginGuard.
    effect(() => {
      if (this.showOtpField()) {
        // Use a timeout to ensure the element is rendered before trying to focus it.
        setTimeout(() => this.otpInput?.nativeElement.focus(), 0);
      }
    });
  }

  onSubmit() {
    const username = this.username();
    const isChallengeResponse = this.showOtpField();
    const password = isChallengeResponse ? this.otp() : this.password();

    const params: PasswordLoginParams = { username, password };
    const realm = this.selectedRealm();
    if (realm) {
      params.realm = realm;
    }

    if (isChallengeResponse) {
      this.stopPushPolling();
      this.authMessage.set([]);
      this.errorMessage.set("");
      params.transaction_id = this.transactionId;
    } else {
      this.resetChallengeState();
    }

    this.authService.authenticate(params).subscribe({
      next: (response) => this.evaluateResponse(response, "password"),
      error: (err) => this.handleError(err, "password")
    });
  }

  remoteLogin(): void {
    if (!this.remoteUser()) {
      this.notificationService.warning(
        $localize`:@@login.remoteUserNot:Remote user not available. Remote Login not possible.`
      );
      return;
    }
    // Cleared first, so that the alert announces a repeated failure again.
    this.errorMessage.set("");
    const params = { username: this.remoteUser() };
    this.authService.authenticate(params).subscribe({
      next: (response) => this.evaluateResponse(response, "password"),
      error: (err) => this.handleError(err, "password")
    });
  }

  switchToCredentialsLogin(): void {
    // An error of the remote login does not belong to the credentials form.
    this.errorMessage.set("");
    this.useRemoteLogin.set(false);
  }

  webAuthnLogin(): void {
    const signRequest = this.webAuthnTriggered();
    if (!signRequest) {
      console.error("WebAuthn sign request not available.");
      return;
    }

    // Cleared first, so that the alert announces a repeated failure again.
    this.errorMessage.set("");
    // The server only accepts the answer for the user of the first step, so the realm has to be the same
    const realm = this.selectedRealm();
    this.validateService
      .authenticateWebAuthn({
        signRequest: signRequest,
        transaction_id: this.transactionId,
        username: this.username(),
        ...(realm && { realm })
      })
      .subscribe({
        next: (response: AuthResponse) => this.evaluateResponse(response, "webauthn"),
        error: (err: HttpErrorResponse) => this.handleError(err, "webauthn")
      });
  }

  passkeyLogin(): void {
    // Cleared first, so that the alert announces a repeated failure again.
    this.errorMessage.set("");
    this.validateService.authenticatePasskey().subscribe({
      next: (response) => this.evaluateResponse(response, "passkey"),
      error: (err: HttpErrorResponse) => this.handleError(err, "passkey")
    });
  }

  logout(): void {
    this.authService.logout();
  }

  resetLogin(): void {
    this.resetChallengeState();
    this.showOtpField.set(false);
    this.otp.set("");
    this.password.set("");
    this.hidePassword.set(true);
  }

  ngAfterViewInit(): void {
    setTimeout(() => this.usernameInput?.nativeElement.focus(), 0);
  }

  ngOnDestroy(): void {
    this.stopPushPolling();
  }

  private selectedRealm(): string | undefined {
    return realmParam(this.realm());
  }

  private startPushPolling(): void {
    this.stopPushPolling();

    const poll$ = timer(0, PUSH_POLLING_INTERVAL_MS).pipe(
      switchMap(() => this.validateService.pollTransaction(this.transactionId)),
      filter((success) => success === true),
      take(1),
      timeout(PUSH_POLLING_TIMEOUT_MS),
      catchError((err) => {
        if (err.name === "TimeoutError") {
          this.errorMessage.set(
            $localize`:@@login.pushPollingTimedOut:Polling for push notification timed out. Please try again.`
          );
        } else {
          // The error is already handled by the service, just log it here.
          console.error("Error during push polling:", err);
        }
        return EMPTY; // Stop the stream
      })
    );

    this.pollingSubscription = poll$.subscribe({
      next: (success) => {
        if (success) {
          this.authService
            .authenticate({
              username: this.username(),
              password: "",
              transaction_id: this.transactionId
            })
            .subscribe({
              next: (response) => this.evaluateResponse(response, "password"),
              error: (err) => this.handleError(err, "password")
            });
        }
      }
    });
  }

  private stopPushPolling(): void {
    if (this.pollingSubscription) {
      this.pollingSubscription.unsubscribe();
      this.pollingSubscription = null;
    }
  }

  private resetChallengeState(): void {
    this.stopPushPolling();
    this.authMessage.set([]);
    this.errorMessage.set("");
    this.pushTriggered.set(false);
    this.webAuthnTriggered.set(null);
    this.transactionId = "";
  }

  private evaluateResponse(response: AuthResponse, context: "password" | "passkey" | "webauthn"): void {
    if (isAuthenticationSuccessful(response)) {
      // Successful auth -> log in
      this.showOtpField.set(false);
      this.sessionTimerService.initialTimerStart();
      // Applies the stored theme and, if the user prefers another language, loads
      // that locale bundle instead of continuing into the app.
      this.uiPreferencesService.sync();
      resolveLandingPath$(this.authService, this.uiPreferencesService).subscribe((path) => {
        this.router.navigateByUrl(path).then();
      });
    } else if (challengesTriggered(response)) {
      // Setup depending on what kind of challenges were triggered
      if (response.detail.multi_challenge?.length) {
        this.transactionId = response.detail.transaction_id || "";
        this.pushTriggered.set(response.detail.multi_challenge.some((c) => c.type === "push"));
        this.webAuthnTriggered.set(mergeWebAuthnSignRequests(response.detail.multi_challenge));
        if (this.pushTriggered()) {
          this.startPushPolling();
        }
      }
      // A password login can result in an OTP challenge, but a passkey login failing just fails.
      if (context === "password") {
        this.showOtpField.set(true);
      }
      const defaultMessages = {
        password: $localize`:@@login.challengeResponseRequired:Challenge response required.`,
        passkey: $localize`:@@login.passkeyFailed:Login with passkey failed.`,
        webauthn: $localize`:@@login.webauthnFailed:Login with WebAuthn failed.`
      };
      if (response.detail.multi_challenge?.length) {
        this.authMessage.set([...new Set(response.detail.multi_challenge.map((c) => c.message))]);
      } else {
        const message = response.detail.message || defaultMessages[context];
        this.authMessage.set([message]);
      }
    } else {
      // fail
      const defaultMessages = {
        password: $localize`:@@login.authenticationFailed:Authentication failed.`,
        passkey: $localize`:@@login.passkeyFailed:Login with passkey failed.`,
        webauthn: $localize`:@@login.webauthnFailed:Login with WebAuthn failed.`
      };
      const message =
        response.result?.error?.message ||
        (
          response.detail as {
            message?: string;
          }
        )?.message ||
        defaultMessages[context];
      this.errorMessage.set(message);
    }
  }

  private handleError(err: HttpErrorResponse, context: "password" | "passkey" | "webauthn"): void {
    const defaultMessages = {
      password: $localize`:@@login.authenticationFailed:Authentication failed.`,
      passkey: $localize`:@@login.passkeyError:Error during Passkey login`,
      webauthn: $localize`:@@login.webauthnError:Error during WebAuthn login`
    };
    const message = err.error?.result?.error?.message || defaultMessages[context];
    this.errorMessage.set(message);

    if (context === "password") {
      this.password.set("");
      this.hidePassword.set(true);
      if (this.showOtpField()) {
        // Empty the value and focus again
        this.otp.set("");
        setTimeout(() => this.otpInput?.nativeElement.focus(), 0);
      }
    }
  }
}
