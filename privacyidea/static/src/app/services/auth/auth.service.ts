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

import { NotificationService, NotificationServiceInterface } from "@services/notification/notification.service";
import { HttpClient, HttpHeaders } from "@angular/common/http";
import { computed, inject, Injectable, Injector, Signal, signal, WritableSignal } from "@angular/core";
import { MatDialog } from "@angular/material/dialog";
import { Router } from "@angular/router";
import { PiResponse } from "@app/app.component";
import { AUTH_DATA_STORAGE_KEY, BEARER_TOKEN_STORAGE_KEY } from "@core/constants";
import { DEFAULT_SESSION_PERSISTENCE, isSessionPersistence, SessionPersistence } from "@core/session-persistence";
import { environment } from "@env/environment";
import { PolicyAction } from "@services/auth/policy-actions";
import { DashboardDataStore } from "@services/dashboard/dashboard-data-store.service";
import { LocalService, LocalServiceInterface } from "@services/local/local.service";
import { SessionTimerService } from "@services/session-timer/session-timer.service";
import { UserSettingsService } from "@services/user-settings/user-settings.service";
import { VersioningService, VersioningServiceInterface } from "@services/version/version.service";
import { tokenTypes } from "@utils/token.utils";
import { catchError, Observable, tap, throwError } from "rxjs";

export type AuthResponse = PiResponse<AuthData, AuthDetail>;

export enum LogLevel {
  NotSet = 0,
  Debug = 10,
  Info = 20,
  Warning = 30,
  Error = 40,
  Critical = 50
}

export interface ContainerWizardConfig {
  enabled: boolean;
  type: string;
  registration: boolean;
  template: string | null;
}

/** Values of AuthData.subscription_status, as decided by the server at login. */
export const SUBSCRIPTION_STATUS = {
  /** Token count within the free tier, or a product that is never enforced. */
  WITHIN_FREE_TIER: 0,
  /** Token count over the free tier and no subscription at all. */
  FREE_TIER_EXCEEDED: 1,
  /** Expired subscription, or more tokens in use than the subscription allows. */
  INVALID: 2,
  /** Valid subscription. */
  VALID: 3
} as const;

export interface AuthData {
  log_level: number;
  menus: string[];
  realm: string;
  rights: string[];
  role: AuthRole;
  token: string;
  username: string;
  logout_time: number;
  audit_page_size: number;
  token_page_size: number;
  user_page_size: number;
  policy_template_url: string;
  default_tokentype: string;
  default_container_type: string;
  user_details: boolean;
  token_wizard: boolean;
  token_wizard_2nd: boolean;
  admin_dashboard: boolean;
  dialog_no_token: boolean;
  search_on_enter: boolean;
  timeout_action: string;
  // Absent only when talking to a server that predates the session_persistence policy.
  session_persistence?: SessionPersistence;
  token_rollover?: Record<string, string[]>;
  hide_welcome: boolean;
  hide_buttons: boolean;
  deletion_confirmation: boolean;
  show_seed: boolean;
  show_node: string;
  subscription_status: number;
  /** Whether any subscription is installed, also one of a plugin or one that expired. Sent to admins only. */
  has_subscription?: boolean;
  qr_image_android: string | null;
  qr_image_ios: string | null;
  qr_image_custom: string | null;
  qr_url_android: string | null;
  qr_url_ios: string | null;
  qr_url_custom: string | null;
  logout_redirect_url: string;
  supportmail?: string;
  require_description: string[];
  rss_age: number;
  container_wizard: ContainerWizardConfig;
}

export interface JwtData {
  username: string;
  realm: string;
  nonce: string;
  role: AuthRole;
  authtype: string;
  exp: number;
  rights: string[];
}

export type AuthRole = "admin" | "user" | "";

export interface WebAuthnSignRequestCredential {
  id: string;
  type?: PublicKeyCredentialType;
  transports?: AuthenticatorTransport[];
}

export interface WebAuthnSignRequest {
  challenge: string;
  allowCredentials: WebAuthnSignRequestCredential[];
  rpId: string;
  userVerification: UserVerificationRequirement;
  timeout?: number;
}

export interface MultiChallenge {
  client_mode: string;
  message: string;
  serial: string;
  transaction_id: string;
  type: string;
  attributes?: {
    webAuthnSignRequest?: WebAuthnSignRequest;
  };
}

export interface AuthDetail {
  username?: string;
  attributes?: {
    hideResponseInput?: boolean;
  };
  client_mode?: string;
  loginmode?: string;
  message?: string;
  messages?: string[];
  multi_challenge?: MultiChallenge[];
  serial?: string;
  threadid?: number;
  transaction_id?: string;
  transaction_ids?: string[];
  type?: string;
}

export type TwoStepValue = "disabled" | "allow" | "force";

/**
 * Parameters for password-based authentication. Covers standard login, remote
 * login (password omitted), and challenge response (transaction_id set).
 */
export interface PasswordLoginParams {
  username: string;
  password?: string;
  realm?: string;
  transaction_id?: string;
}

/**
 * Parameters for WebAuthn second-factor authentication. Mirrors
 * `PasskeyCheckParams` plus `username` and a nullable `userHandle`.
 */
export interface WebAuthnLoginParams {
  transaction_id: string;
  username: string;
  realm?: string;
  credential_id: string;
  authenticatorData: string;
  clientDataJSON: string;
  signature: string;
  userHandle: string | null;
}

/**
 * Union of all parameter shapes accepted by `authenticate()`.
 * Imported `PasskeyCheckParams` from `validate.service` would create a
 * cycle, so callers pass the structurally compatible shape directly.
 */
export type AuthenticateParams =
  | PasswordLoginParams
  | WebAuthnLoginParams
  | {
      transaction_id: string;
      credential_id: string;
      authenticatorData: string;
      clientDataJSON: string;
      signature: string;
      userHandle: string;
    };

export interface AuthServiceInterface {
  // Properties
  readonly authUrl: string;

  // Writable Signals
  readonly jwtData: WritableSignal<JwtData | null>;
  readonly authData: WritableSignal<AuthData | null>;
  readonly authenticationAccepted: WritableSignal<boolean>;

  // Signals
  readonly jwtNonce: Signal<string>;
  readonly authtype: Signal<"cookie" | "none">;
  readonly jwtExpDate: Signal<Date | null>;
  readonly jwtLogoutTimeS: Signal<number | null>;
  readonly logoutTimeS: Signal<number | null>;
  readonly isAuthenticated: Signal<boolean>;
  readonly logLevel: Signal<number>;
  readonly menus: Signal<string[]>;
  readonly realm: Signal<string>;
  readonly rights: Signal<string[]>;
  readonly rightsWithValues: Signal<Record<string, string | null>>;
  readonly role: Signal<AuthRole>;
  readonly token: Signal<string>;
  readonly username: Signal<string>;
  readonly auditPageSize: Signal<number>;
  readonly tokenPageSize: Signal<number | null>;
  readonly userPageSize: Signal<number>;
  readonly policyTemplateUrl: Signal<string>;
  readonly defaultTokentype: Signal<string>;
  readonly defaultContainerType: Signal<string>;
  readonly userDetails: Signal<boolean>;
  readonly tokenWizard: Signal<boolean>;
  readonly tokenWizard2nd: Signal<boolean>;
  readonly adminDashboard: Signal<boolean>;
  readonly dialogNoToken: Signal<boolean>;
  readonly searchOnEnter: Signal<boolean>;
  readonly timeoutAction: Signal<string>;
  readonly tokenRollover: Signal<string[]>;
  readonly hideWelcome: Signal<boolean>;
  readonly hideButtons: Signal<boolean>;
  readonly deletionConfirmation: Signal<boolean>;
  readonly showSeed: Signal<boolean>;
  readonly showNode: Signal<string>;
  readonly subscriptionStatus: Signal<number>;
  readonly hasSubscription: Signal<boolean>;
  readonly qrImageAndroid: Signal<string | null>;
  readonly qrImageIOS: Signal<string | null>;
  readonly qrImageCustom: Signal<string | null>;
  readonly qrUrlAndroid: Signal<string | null>;
  readonly qrUrlIOS: Signal<string | null>;
  readonly qrUrlCustom: Signal<string | null>;
  readonly logoutRedirectUrl: Signal<string>;
  readonly supportMail: Signal<string>;
  readonly requireDescription: Signal<string[]>;
  readonly rssAge: Signal<number>;
  readonly containerWizard: Signal<{
    enabled: boolean;
    type: string | null;
    registration: boolean;
    template: string | null;
  }>;
  readonly isSelfServiceUser: Signal<boolean>;

  // Methods
  bootstrapSession(): void;

  getHeaders(): HttpHeaders;

  authenticate(params: AuthenticateParams): Observable<AuthResponse>;

  acceptAuthentication(): void;

  updateSubscriptionStatus(status: number): void;

  logout(): void;

  actionAllowed(action: PolicyAction): boolean;

  actionsAllowed(actions: PolicyAction[]): boolean;

  oneActionAllowed(actions: PolicyAction[]): boolean;

  anyContainerActionAllowed(): boolean;

  tokenEnrollmentAllowed(): boolean;

  anyTokenActionAllowed(): boolean;

  checkForceServerGenerateOTPKey(tokenType: string): boolean;

  check2Step(tokenType: string): TwoStepValue;
}

@Injectable({
  providedIn: "root"
})
export class AuthService implements AuthServiceInterface {
  readonly authUrl = environment.proxyUrl + "/auth";
  // Writable Signals
  readonly jwtData = signal<JwtData | null>(null);
  readonly authData = signal<AuthData | null>(null);
  readonly authenticationAccepted = signal<boolean>(false);
  // Server clock minus browser clock in ms, taken at login: the JWT exp is in server time, so
  // comparing it with an unadjusted browser clock that runs ahead logs the user out at once.
  private readonly serverClockOffsetMs = signal<number>(0);
  // Computed signals
  readonly jwtNonce = computed(() => this.jwtData()?.nonce || "");
  readonly authtype = computed(() => (this.jwtData()?.authtype || this.jwtData() ? "cookie" : "none"));
  readonly jwtExpDate = computed(() => {
    const exp = this.jwtData()?.exp;
    return exp ? new Date(exp * 1000) : null;
  });
  readonly jwtLogoutTimeS = computed(() => {
    const expiration = this.jwtExpDate();
    if (expiration == null) return null;
    const serverNow = Date.now() + this.serverClockOffsetMs();
    return Math.max(0, Math.floor((expiration.getTime() - serverNow) / 1000));
  });
  readonly logoutTimeS = computed(() => this.authData()?.logout_time || null);
  readonly isAuthenticated = computed(() => this.authenticationAccepted() && !!this.authData());
  readonly logLevel = computed(() => this.authData()?.log_level || LogLevel.NotSet);
  readonly menus = computed(() => this.authData()?.menus || []);
  readonly realm = computed(() => this.jwtData()?.realm || this.authData()?.realm || "");
  readonly rights = computed(() => this.jwtData()?.rights || this.authData()?.rights || []);
  readonly rightsWithValues = computed(() => {
    const rightsList = this.rights();
    const result: Record<string, string | null> = {};
    rightsList.forEach((entry) => {
      const equation_index = entry.indexOf("=");
      if (equation_index === -1) {
        if (!(entry in result)) {
          // avoid overwriting existing keys with null if they have a value in another entry
          result[entry] = null;
        }
      } else {
        const key = entry.substring(0, equation_index);
        result[key] = entry.substring(equation_index + 1);
      }
    });
    return result;
  });
  readonly role = computed(() => this.jwtData()?.role || this.authData()?.role || "");
  readonly token = computed(() => this.authData()?.token || "");
  readonly username = computed(() => this.jwtData()?.username || this.authData()?.username || "");
  readonly auditPageSize = computed(() => this.authData()?.audit_page_size || 10);
  readonly tokenPageSize = computed(() => this.authData()?.token_page_size || null);
  readonly userPageSize = computed(() => this.authData()?.user_page_size || 10);
  readonly policyTemplateUrl = computed(() => this.authData()?.policy_template_url || "");
  readonly defaultTokentype = computed(() => this.authData()?.default_tokentype || "hotp");
  readonly defaultContainerType = computed(() => this.authData()?.default_container_type || "generic");
  readonly userDetails = computed(() => this.authData()?.user_details || false);
  readonly tokenWizard = computed(() => this.authData()?.token_wizard || false);
  readonly tokenWizard2nd = computed(() => this.authData()?.token_wizard_2nd || false);
  readonly adminDashboard = computed(() => this.role() === "admin");
  readonly dialogNoToken = computed(() => this.authData()?.dialog_no_token || false);
  readonly searchOnEnter = computed(() => this.authData()?.search_on_enter || false);
  readonly timeoutAction = computed(() => this.authData()?.timeout_action || "logout");
  readonly tokenRollover = computed(() => Object.keys(this.authData()?.token_rollover || {}));
  readonly hideWelcome = computed(() => this.authData()?.hide_welcome || false);
  readonly hideButtons = computed(() => this.authData()?.hide_buttons || false);
  readonly deletionConfirmation = computed(() => this.authData()?.deletion_confirmation || false);
  readonly showSeed = computed(() => this.authData()?.show_seed || false);
  readonly showNode = computed(() => this.authData()?.show_node || "");
  readonly subscriptionStatus = computed(() => this.authData()?.subscription_status || 0);
  readonly hasSubscription = computed(() => this.authData()?.has_subscription || false);
  readonly qrImageAndroid = computed(() => this.authData()?.qr_image_android || null);
  readonly qrImageIOS = computed(() => this.authData()?.qr_image_ios || null);
  readonly qrImageCustom = computed(() => this.authData()?.qr_image_custom || null);
  readonly qrUrlAndroid = computed(() => this.authData()?.qr_url_android || null);
  readonly qrUrlIOS = computed(() => this.authData()?.qr_url_ios || null);
  readonly qrUrlCustom = computed(() => this.authData()?.qr_url_custom || null);
  readonly logoutRedirectUrl = computed(() => this.authData()?.logout_redirect_url || "");
  readonly supportMail = computed(() => this.authData()?.supportmail || "");
  readonly requireDescription = computed(() => this.authData()?.require_description || []);
  readonly rssAge = computed(() => this.authData()?.rss_age || 0);
  readonly containerWizard = computed(
    () =>
      this.authData()?.container_wizard || {
        enabled: false,
        type: null,
        registration: false,
        template: null
      }
  );
  readonly isSelfServiceUser = computed(() => this.role() === "user");

  bootstrapSession(): void {
    this.restoreSession();
  }

  getHeaders(): HttpHeaders {
    return new HttpHeaders({
      "PI-Authorization": this.localService.getData(BEARER_TOKEN_STORAGE_KEY) || ""
    });
  }

  authenticate(params: AuthenticateParams): Observable<AuthResponse> {
    return this.http
      .post<AuthResponse>(this.authUrl, JSON.stringify(params), {
        headers: new HttpHeaders({
          "Content-Type": "application/json",
          Accept: "application/json"
        }),
        withCredentials: true
      })
      .pipe(
        tap((response) => {
          const value = response.result?.value;
          if (response?.result?.status && value) {
            this.serverClockOffsetMs.set(this.clockOffsetOf(response));
            // A warning left from the previous session (it expired, it was no longer valid) has served its
            // purpose on the login page and must not be merged into the notifications of the new session.
            this.notificationService.clear();
            this.acceptAuthentication();
            this.authData.set(value);
            this.jwtData.set(this.decodeJwtPayload(value.token));
            // Before the first write, so the session goes to the storage the policy names.
            this.localService.usePersistence(this.persistenceOf(value));
            this.dropOwnStaleSession(value.token);
            this.localService.saveData(BEARER_TOKEN_STORAGE_KEY, value.token);
            this.localService.saveData(AUTH_DATA_STORAGE_KEY, JSON.stringify(this.persistableAuthData(value)));
            // Update version after login — the hide_version policy strips the
            // version from pre-login responses, but the /auth response includes
            // it because g.logged_in_user is set during authentication.
            if (response.versionnumber) {
              this.versioningService.rawVersion.set(response.versionnumber);
            }
          }
        }),
        catchError((error) => {
          return throwError(() => error);
        })
      );
  }

  acceptAuthentication(): void {
    this.authenticationAccepted.set(true);
  }

  /**
   * The subscription status is decided at login, so it goes stale when the subscription changes during the
   * session. This replaces it, in the storage that restores the session on a reload as well.
   */
  updateSubscriptionStatus(status: number): void {
    const current = this.authData();
    if (!current) {
      return;
    }
    const updated: AuthData = { ...current, subscription_status: status };
    this.authData.set(updated);
    this.localService.saveData(AUTH_DATA_STORAGE_KEY, JSON.stringify(this.persistableAuthData(updated)));
  }

  logout(): void {
    const redirectUrl = this.logoutRedirectUrl();
    this.endSession();
    if (redirectUrl) this.redirect(redirectUrl);
  }

  protected redirect(url: string): void {
    window.location.assign(url);
  }

  private endSession(): void {
    // Without this the timeout armed for the session that just ended stays live and logs the
    // next one out; the interval would keep ticking for the life of the page as well.
    this.injector.get(SessionTimerService).stopTimers();
    this.dialog.closeAll();
    this.authData.set(null);
    this.jwtData.set(null);
    this.serverClockOffsetMs.set(0);
    this.clearStoredSession();
    this.authenticationAccepted.set(false);
    this.clearUserScopedCaches();
    this.router.navigate(["login"]);
  }

  private clearUserScopedCaches(): void {
    this.dashboardDataStore.invalidate();
    this.injector.get(UserSettingsService).clearCache();
  }

  actionAllowed(action: PolicyAction): boolean {
    return this.rights().includes(action);
  }

  actionsAllowed(actions: PolicyAction[]): boolean {
    return actions.every((action) => this.actionAllowed(action));
  }

  oneActionAllowed(actions: PolicyAction[]): boolean {
    return actions.some((action) => this.actionAllowed(action));
  }

  anyContainerActionAllowed(): boolean {
    return this.oneActionAllowed([
      "container_list",
      "container_create",
      "container_template_list",
      "container_template_create"
    ]);
  }

  tokenEnrollmentAllowed(): boolean {
    const enrollPolicies = tokenTypes.map((type) => ("enroll" + type.key.toUpperCase()) as PolicyAction);
    return this.oneActionAllowed(enrollPolicies);
  }

  anyTokenActionAllowed(): boolean {
    const allowed = this.oneActionAllowed(["tokenlist", "getchallenges", "getserial", "machinelist"]);
    return allowed || this.tokenEnrollmentAllowed();
  }

  checkForceServerGenerateOTPKey(tokenType: string): boolean {
    return this.actionAllowed((tokenType + "_force_server_generate") as PolicyAction);
  }

  check2Step(tokenType: string): TwoStepValue {
    const key = tokenType + "_2step";
    const value = this.rightsWithValues()[key];
    if (value === "allow") {
      return "allow";
    } else if (value === "force") {
      return "force";
    } else {
      return "disabled";
    }
  }

  private readonly router = inject(Router);
  private readonly notificationService: NotificationServiceInterface = inject(NotificationService);
  private readonly dialog = inject(MatDialog);
  private readonly localService: LocalServiceInterface = inject(LocalService);
  private readonly http = inject(HttpClient);
  private readonly versioningService: VersioningServiceInterface = inject(VersioningService);
  private readonly dashboardDataStore = inject(DashboardDataStore);
  // Resolved lazily: UserSettingsService and SessionTimerService inject the AuthService
  // themselves, so an eager inject() here would be a circular dependency.
  private readonly injector = inject(Injector);

  decodeJwtPayload(token: string): JwtData | null {
    if (!token) {
      return null;
    }
    try {
      const parts = token.split(".");
      if (parts.length !== 3) {
        throw new Error("Invalid JWT token format");
      }

      const payloadBase64 = parts[1];
      const payloadJson = atob(payloadBase64.replace(/-/g, "+").replace(/_/g, "/"));
      return JSON.parse(payloadJson);
    } catch (e) {
      console.error("Failed to decode JWT:", e);
      return null;
    }
  }

  /**
   * The persistence the server asked for. An unknown value -- an older server that sends none,
   * or a policy set to something that is not an allowed value -- falls back to the default
   * rather than being trusted into a storage decision.
   */
  private persistenceOf(authData: AuthData): SessionPersistence {
    const persistence = authData.session_persistence;
    if (isSessionPersistence(persistence)) {
      return persistence;
    }
    if (persistence !== undefined) {
      console.warn(`Unknown session_persistence "${persistence}", falling back to ${DEFAULT_SESSION_PERSISTENCE}.`);
    }
    return DEFAULT_SESSION_PERSISTENCE;
  }

  /**
   * Drops a session left in the storage this login does not use, but only when it belongs to
   * the principal that just logged in: their own older session is theirs to lose, which is what
   * lets a narrowed policy take effect here instead of at that token's expiry. A session of
   * anyone else -- another tab, another user of this browser -- is left alone.
   */
  private dropOwnStaleSession(token: string): void {
    const stale = this.decodeJwtPayload(this.localService.inactiveSessionToken());
    const current = this.decodeJwtPayload(token);
    if (
      stale &&
      current &&
      stale.username === current.username &&
      stale.realm === current.realm &&
      stale.role === current.role
    ) {
      this.localService.clearInactiveSession();
    }
  }

  /**
   * Strip the fields that the bearer token already carries before persisting the auth data.
   * The token (stored separately) is the source of truth for identity and rights via the
   * decoded JWT, so the token string and the JWT claims (rights, role, username, realm) are
   * not duplicated into storage. What remains is the UI/policy config that is not in the JWT,
   * plus the server clock offset.
   */
  private persistableAuthData(
    authData: AuthData
  ): Omit<AuthData, "token" | "rights" | "role" | "username" | "realm"> & { server_clock_offset_ms: number } {
    // eslint-disable-next-line @typescript-eslint/no-unused-vars
    const { token, rights, role, username, realm, ...rest } = authData;
    // The offset travels with the session so a reload still checks the JWT exp in server time.
    return { ...rest, server_clock_offset_ms: this.serverClockOffsetMs() };
  }

  /** Server time (`time`, unix seconds) minus browser time in ms, 0 when the response has none. */
  private clockOffsetOf(response: AuthResponse): number {
    const serverTimeS = response.time;
    if (typeof serverTimeS !== "number" || !Number.isFinite(serverTimeS)) {
      return 0;
    }
    const browserMs = Date.now();
    const serverMs = serverTimeS * 1000;
    const offsetMs = serverMs - browserMs;
    if (Math.abs(offsetMs) > 60_000) {
      const skewS = Math.round(Math.abs(offsetMs) / 1000);
      const direction = offsetMs < 0 ? "ahead of" : "behind";
      console.warn(
        `Browser clock is ${skewS} s ${direction} the server clock ` +
          `(server: ${new Date(serverMs).toISOString()}, browser: ${new Date(browserMs).toISOString()}). ` +
          `Session expiry is computed in server time.`
      );
    }
    return offsetMs;
  }

  /**
   * Rehydrate the session from storage on bootstrap so a full page reload (e.g. switching
   * the UI language, which loads a different locale bundle) does not drop an active login.
   * The token and the auth data are restored only while the JWT is still valid; an
   * expired or corrupt session is cleared instead.
   */
  private restoreSession(): void {
    try {
      const token = this.localService.getData(BEARER_TOKEN_STORAGE_KEY);
      if (!token) {
        return;
      }
      const jwt = this.decodeJwtPayload(token);
      const storedAuthData = this.localService.getData(AUTH_DATA_STORAGE_KEY);
      const stored = storedAuthData
        ? (JSON.parse(storedAuthData) as AuthData & { server_clock_offset_ms?: unknown })
        : null;
      // A session stored before the offset was persisted has none: fall back to the browser clock.
      const storedOffset = stored?.server_clock_offset_ms;
      const offsetMs = typeof storedOffset === "number" && Number.isFinite(storedOffset) ? storedOffset : 0;
      // Treat a missing/zero exp as expired: such a token cannot establish a valid session.
      if (!jwt || !jwt.exp || jwt.exp * 1000 <= Date.now() + offsetMs) {
        this.clearStoredSession();
        return;
      }
      if (!stored) {
        // A token without its auth data cannot be restored; clear it so getHeaders() does not
        // keep sending a bearer token for a session the UI considers logged out.
        this.clearStoredSession();
        return;
      }
      // eslint-disable-next-line @typescript-eslint/no-unused-vars
      const { server_clock_offset_ms, ...restoredAuthData } = stored;
      this.serverClockOffsetMs.set(offsetMs);
      this.authData.set(restoredAuthData);
      this.jwtData.set(jwt);
      this.authenticationAccepted.set(true);
    } catch {
      this.clearStoredSession();
    }
  }

  private clearStoredSession(): void {
    this.localService.clearSession();
  }
}
