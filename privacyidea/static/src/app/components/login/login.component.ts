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
  HostListener,
  inject,
  linkedSignal,
  OnDestroy,
  signal,
  untracked,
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
import { PageHeadingComponent } from "@components/shared/page-heading/page-heading.component";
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
  isBrowserNotAllowedError,
  mergeWebAuthnSignRequests,
  ValidateService,
  ValidateServiceInterface
} from "@services/validate/validate.service";
import { catchError, EMPTY, filter, Subscription, switchMap, take, timeout, timer } from "rxjs";

const PUSH_POLLING_INTERVAL_MS = 500;
const PUSH_POLLING_TIMEOUT_MS = 5 * 60 * 1000; // 5 minutes
// The autofill of passkeys stops its request this number of seconds before the server refuses the challenge, so that an
// answer reaches the server in time. The stop also closes a user verification that the user did not finish.
const PASSKEY_AUTOFILL_STOP_MARGIN_S = 10;
// The shortest time between two challenges of the autofill when a challenge expires, so that a short validity of the
// challenge does not flood the server. The autofill also waits this time after the server gave no challenge.
const PASSKEY_AUTOFILL_MIN_CHALLENGE_INTERVAL_MS = 10 * 1000;
// The autofill compares the time with the end of the challenge this often. A system sleep pauses the timers of some
// browsers, but the validity of the challenge on the server goes on.
const PASSKEY_AUTOFILL_STOP_CHECK_INTERVAL_MS = 1000;
// After this number of errors of the browser in a row, the autofill stays off until the login page opens again. The
// browser can stop each request at once, and then each new request only gets a new challenge from the server.
const PASSKEY_AUTOFILL_MAX_BROWSER_ERRORS = 3;
// After this number of requests in a row for which the server gave no challenge, the autofill stays off until the login
// page opens again.
const PASSKEY_AUTOFILL_MAX_CHALLENGE_ERRORS = 3;

/**
 * Returns the time in milliseconds after which the autofill of passkeys stops its request, before the server refuses
 * the challenge, or null if the server gave no validity.
 */
export function passkeyAutofillStopDelay(validitySeconds: number): number | null {
  if (!(validitySeconds > 0)) {
    return null;
  }
  const stopSeconds = Math.max(validitySeconds - PASSKEY_AUTOFILL_STOP_MARGIN_S, validitySeconds / 2);
  return stopSeconds * 1000;
}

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
    PageHeadingComponent,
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
  // The realm of the request that got the current challenge, stored together with transactionId. The later requests
  // (the OTP answer, WebAuthn and push) send it again, because the server only accepts their answers for the user of
  // that request, and the realm select stays on the page during the challenge.
  private challengeRealm: string | undefined;
  private pollingSubscription: Subscription | null = null;
  // The requests of the current login: the remote login, the first request of the password form, the OTP answer,
  // WebAuthn and the final push request. Restart Login, a new login, the switch from the remote login to the password
  // form and the end of the page end them, so that a late answer changes neither the page nor the session.
  private loginRequests = new Subscription();
  // The request of the passkey login button, which a new login and the end of the page end
  private passkeyButtonRequest: Subscription | null = null;
  // The request of the Log In button, the remote login button or the WebAuthn button. A second click or a second Enter
  // while it runs starts no second request. The first request can already use up a one-time password on the server.
  private loginFormRequest: Subscription | null = null;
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

  // The browser offers its passkeys in the suggestions of the username field
  passkeyAutofillEnabled = computed(() => !!this.configService.config()?.passkey_autofill);
  // The browser runs one WebAuthn request at a time, so the autofill waits while the passkey login button runs its own.
  private readonly passkeyButtonLoginRunning = signal(false);
  // After a successful login, the page changes and starts no new request by itself.
  private readonly loginSucceeded = signal(false);
  // The autofill runs while the username field is on the page.
  private readonly passkeyAutofillActive = computed(
    () =>
      this.passkeyAutofillEnabled() &&
      !this.loginSucceeded() &&
      !this.useRemoteLogin() &&
      !this.showOtpField() &&
      !this.passkeyButtonLoginRunning()
  );
  // A new value starts a new request of the autofill, with a new challenge.
  private readonly passkeyAutofillRestart = signal(0);
  private stopPasskeyAutofillRequest: (() => void) | null = null;
  // The server checks the passkey that the user selected in the suggestions of the username field
  private passkeyAutofillChecksAnswer = false;
  private passkeyAutofillBrowserErrors = 0;
  private passkeyAutofillChallengeErrors = 0;
  private passkeyAutofillWaitsForVisiblePage = false;
  // The time (as performance.now(), which a change of the system clock does not move) at which the next request of the
  // autofill can get a new challenge
  private passkeyAutofillNextChallengeAt = 0;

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
    effect((onCleanup) => {
      if (!this.passkeyAutofillActive()) {
        return;
      }
      this.passkeyAutofillRestart();
      untracked(() => this.startPasskeyAutofill());
      onCleanup(() => this.stopPasskeyAutofill());
    });
  }

  onSubmit() {
    if (this.loginFormRequestRuns()) {
      return;
    }
    const username = this.username();
    const isChallengeResponse = this.showOtpField();
    const password = isChallengeResponse ? this.otp() : this.password();

    if (isChallengeResponse) {
      this.stopPushPolling();
      this.authMessage.set([]);
      this.errorMessage.set("");
    } else {
      // A new login ends the logins that still run.
      this.resetChallengeState();
      this.endPasskeyLogins();
    }

    const realm = isChallengeResponse ? this.challengeRealm : this.selectedRealm();
    const params: PasswordLoginParams = { username, password };
    if (realm) {
      params.realm = realm;
    }
    if (isChallengeResponse) {
      params.transaction_id = this.transactionId;
    }

    this.loginFormRequest = this.authService.authenticate(params).subscribe({
      next: (response) => this.evaluateResponse(response, "password", realm),
      error: (err) => this.handleError(err, "password")
    });
    this.loginRequests.add(this.loginFormRequest);
  }

  remoteLogin(): void {
    if (this.loginFormRequestRuns()) {
      return;
    }
    if (!this.remoteUser()) {
      this.notificationService.warning(
        $localize`:@@login.remoteUserNot:Remote user not available. Remote Login not possible.`
      );
      return;
    }
    // Cleared first, so that the alert announces a repeated failure again.
    this.errorMessage.set("");
    // A new login ends the logins that still run.
    this.endLoginRequests();
    this.endPasskeyLogins();
    const params = { username: this.remoteUser() };
    this.loginFormRequest = this.authService.authenticate(params).subscribe({
      next: (response) => this.evaluateResponse(response, "password"),
      error: (err) => this.handleError(err, "password")
    });
    this.loginRequests.add(this.loginFormRequest);
  }

  switchToCredentialsLogin(): void {
    // An error or a late answer of the remote login does not belong to the credentials form.
    this.endLoginRequests();
    this.errorMessage.set("");
    this.useRemoteLogin.set(false);
  }

  webAuthnLogin(): void {
    if (this.loginFormRequestRuns()) {
      return;
    }
    const signRequest = this.webAuthnTriggered();
    if (!signRequest) {
      console.error("WebAuthn sign request not available.");
      return;
    }

    // Cleared first, so that the alert announces a repeated failure again.
    this.errorMessage.set("");
    const realm = this.challengeRealm;
    this.loginFormRequest = this.validateService
      .authenticateWebAuthn({
        signRequest: signRequest,
        transaction_id: this.transactionId,
        username: this.username(),
        ...(realm && { realm })
      })
      .subscribe({
        next: (response: AuthResponse) => this.evaluateResponse(response, "webauthn", realm),
        error: (err: HttpErrorResponse) => {
          if (!isBrowserNotAllowedError(err)) {
            this.handleError(err, "webauthn");
          }
        }
      });
    this.loginRequests.add(this.loginFormRequest);
  }

  passkeyLogin(): void {
    // A second click starts no second request while the first one runs.
    if (this.passkeyButtonLoginRunning()) {
      return;
    }
    // Cleared first, so that the alerts announce a repeated failure again.
    this.clearPasskeyLoginMessages();
    // A new login ends the logins that still run.
    this.endLoginRequests();
    // Stopped here and not only by the effect, which runs later than the request of the button starts.
    this.stopPasskeyAutofill();
    this.passkeyButtonLoginRunning.set(true);
    this.passkeyButtonRequest = this.validateService.authenticatePasskey().subscribe({
      next: (response) => {
        this.evaluateResponse(response, "passkey");
        // After a login, the page changes and needs no autofill.
        if (!isAuthenticationSuccessful(response)) {
          this.passkeyButtonLoginRunning.set(false);
        }
      },
      error: (err: HttpErrorResponse) => {
        if (!isBrowserNotAllowedError(err)) {
          this.handleError(err, "passkey");
        }
        this.passkeyButtonLoginRunning.set(false);
      }
    });
  }

  @HostListener("document:visibilitychange")
  onVisibilityChange(): void {
    if (this.passkeyAutofillWaitsForVisiblePage && document.visibilityState === "visible") {
      this.passkeyAutofillWaitsForVisiblePage = false;
      this.restartPasskeyAutofill();
    }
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
    this.endLoginRequests();
    this.passkeyButtonRequest?.unsubscribe();
    this.stopPasskeyAutofill();
  }

  /**
   * Starts the request that offers the passkeys of the browser in the suggestions of the username field.
   * - The request stops before the server refuses the challenge. The next request gets its challenge at the earliest
   *   10 seconds after the last one, and a page that is not visible gets it when it becomes visible again.
   * - After a failed login with a passkey, a new request with a new challenge starts at once.
   * - After three errors of the browser in a row, the autofill stays off until the login page opens again.
   * - If the server gives no challenge, the next request waits 10 seconds. After three such requests in a row, the
   *   autofill stays off until the login page opens again.
   */
  private startPasskeyAutofill(): void {
    this.passkeyAutofillWaitsForVisiblePage = false;
    if (
      this.passkeyAutofillBrowserErrors >= PASSKEY_AUTOFILL_MAX_BROWSER_ERRORS ||
      this.passkeyAutofillChallengeErrors >= PASSKEY_AUTOFILL_MAX_CHALLENGE_ERRORS
    ) {
      return;
    }
    const waitMs = this.passkeyAutofillNextChallengeAt - performance.now();
    if (waitMs > 0) {
      const waitTimer = setTimeout(() => this.restartPasskeyAutofillOnVisiblePage(), waitMs);
      this.stopPasskeyAutofillRequest = () => clearTimeout(waitTimer);
      return;
    }
    const abortController = new AbortController();
    let stopTimer: ReturnType<typeof setTimeout> | undefined;
    let challengeArrivedAt = 0;
    let challengeExpires = false;
    let challengeMissing = false;
    // The server counts the validity from the creation of the challenge, which is between the start of the request and
    // its answer. The stop time counts from the start of the request, so that it never comes after the end.
    const requestStartedAtSystemTime = Date.now();
    const requestStartedAtPageTime = performance.now();
    const subscription = this.validateService
      .authenticatePasskeyWithAutofill({
        signal: abortController.signal,
        onChallenge: (validitySeconds) => {
          challengeArrivedAt = performance.now();
          this.passkeyAutofillChallengeErrors = 0;
          const stopDelay = passkeyAutofillStopDelay(validitySeconds);
          if (stopDelay === null) {
            return;
          }
          // The system clock goes on during a system sleep, as the clock of the server does. performance.now() does not
          // move when the system clock is set back. The request stops when the first of the two reaches the stop time.
          const stopAtSystemTime = requestStartedAtSystemTime + stopDelay;
          const stopAtPageTime = requestStartedAtPageTime + stopDelay;
          const checkStop = () => {
            const remainingMs = Math.min(stopAtSystemTime - Date.now(), stopAtPageTime - performance.now());
            if (remainingMs > 0) {
              stopTimer = setTimeout(checkStop, Math.min(remainingMs, PASSKEY_AUTOFILL_STOP_CHECK_INTERVAL_MS));
            } else {
              challengeExpires = true;
              abortController.abort();
            }
          };
          checkStop();
        },
        onChallengeError: () => {
          challengeMissing = true;
        },
        onCredential: () => {
          // The server checks the answer to the challenge now, so the request does not stop any more.
          clearTimeout(stopTimer);
          this.passkeyAutofillChecksAnswer = true;
          // Cleared first, so that the alerts announce a repeated failure again.
          this.clearPasskeyLoginMessages();
          // A new login ends the logins that still run.
          this.endLoginRequests();
        }
      })
      .subscribe({
        next: (response) => {
          clearTimeout(stopTimer);
          this.passkeyAutofillChecksAnswer = false;
          this.passkeyAutofillBrowserErrors = 0;
          this.evaluateResponse(response, "passkey");
          // The browser request ended with the answer. A new request offers the passkeys again, with a new challenge.
          if (!isAuthenticationSuccessful(response)) {
            this.restartPasskeyAutofill();
          }
        },
        error: (error: unknown) => {
          clearTimeout(stopTimer);
          this.passkeyAutofillChecksAnswer = false;
          if (error instanceof HttpErrorResponse) {
            // The server refused the passkey. The user can select a passkey again.
            this.passkeyAutofillBrowserErrors = 0;
            this.handleError(error, "passkey");
            this.restartPasskeyAutofill();
          } else if (++this.passkeyAutofillBrowserErrors < PASSKEY_AUTOFILL_MAX_BROWSER_ERRORS) {
            // The browser stopped the request, for example because the user cancelled the user verification.
            this.restartPasskeyAutofill();
          } else {
            console.error("The browser stopped the autofill of passkeys too often. The autofill stays off.", error);
          }
        },
        complete: () => {
          clearTimeout(stopTimer);
          if (challengeExpires) {
            this.passkeyAutofillBrowserErrors = 0;
            this.passkeyAutofillNextChallengeAt = challengeArrivedAt + PASSKEY_AUTOFILL_MIN_CHALLENGE_INTERVAL_MS;
            this.restartPasskeyAutofillOnVisiblePage();
          } else if (challengeMissing) {
            // For example, the server restarts. The next request waits, so that a server that fails does not get a
            // request in a loop.
            if (++this.passkeyAutofillChallengeErrors < PASSKEY_AUTOFILL_MAX_CHALLENGE_ERRORS) {
              this.passkeyAutofillNextChallengeAt = performance.now() + PASSKEY_AUTOFILL_MIN_CHALLENGE_INTERVAL_MS;
              this.restartPasskeyAutofillOnVisiblePage();
            } else {
              console.error("The server gave no passkey challenge too often. The autofill of passkeys stays off.");
            }
          }
        }
      });
    this.stopPasskeyAutofillRequest = () => {
      clearTimeout(stopTimer);
      this.passkeyAutofillChecksAnswer = false;
      abortController.abort();
      subscription.unsubscribe();
    };
  }

  /**
   * Empties the error alert and the status alert before a new login with a passkey. On the username form, where the
   * passkey logins run, the status alert only shows an earlier failed login with a passkey.
   */
  private clearPasskeyLoginMessages(): void {
    this.errorMessage.set("");
    this.authMessage.set([]);
  }

  private stopPasskeyAutofill(): void {
    this.stopPasskeyAutofillRequest?.();
    this.stopPasskeyAutofillRequest = null;
  }

  private restartPasskeyAutofill(): void {
    this.passkeyAutofillRestart.update((count) => count + 1);
  }

  private restartPasskeyAutofillOnVisiblePage(): void {
    if (document.visibilityState === "visible") {
      this.restartPasskeyAutofill();
    } else {
      this.passkeyAutofillWaitsForVisiblePage = true;
    }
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
          // Cleared first, so that the alert announces a repeated failure again.
          this.errorMessage.set("");
          const realm = this.challengeRealm;
          this.loginRequests.add(
            this.authService
              .authenticate({
                username: this.username(),
                password: "",
                transaction_id: this.transactionId,
                ...(realm && { realm })
              })
              .subscribe({
                next: (response) => this.evaluateResponse(response, "password", realm),
                error: (err) => this.handleError(err, "password")
              })
          );
        }
      }
    });
  }

  private loginFormRequestRuns(): boolean {
    return this.loginFormRequest !== null && !this.loginFormRequest.closed;
  }

  private endLoginRequests(): void {
    this.loginRequests.unsubscribe();
    this.loginRequests = new Subscription();
  }

  /**
   * Ends a login of the passkey button that still runs, and an answer of the autofill that the server still checks.
   * The autofill then starts again with a new challenge.
   */
  private endPasskeyLogins(): void {
    if (this.passkeyButtonRequest && !this.passkeyButtonRequest.closed) {
      this.passkeyButtonRequest.unsubscribe();
      this.passkeyButtonLoginRunning.set(false);
    }
    this.passkeyButtonRequest = null;
    if (this.passkeyAutofillChecksAnswer) {
      this.stopPasskeyAutofill();
      this.restartPasskeyAutofill();
    }
  }

  private stopPushPolling(): void {
    if (this.pollingSubscription) {
      this.pollingSubscription.unsubscribe();
      this.pollingSubscription = null;
    }
  }

  private resetChallengeState(): void {
    this.stopPushPolling();
    this.endLoginRequests();
    this.authMessage.set([]);
    this.errorMessage.set("");
    this.pushTriggered.set(false);
    this.webAuthnTriggered.set(null);
    this.transactionId = "";
    this.challengeRealm = undefined;
  }

  /**
   * Handles the answer of a login request. `requestRealm` is the realm that the request sent. A challenge in the answer
   * stores it for the later requests of the login.
   */
  private evaluateResponse(
    response: AuthResponse,
    context: "password" | "passkey" | "webauthn",
    requestRealm?: string
  ): void {
    if (isAuthenticationSuccessful(response)) {
      // Successful auth -> log in. The autofill and the push polling stop, because the page changes now.
      this.loginSucceeded.set(true);
      this.stopPushPolling();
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
        this.challengeRealm = requestRealm;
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
