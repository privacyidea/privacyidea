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

import { HttpHeaders } from "@angular/common/http";
import { computed, linkedSignal, signal } from "@angular/core";
import { AuthData, AuthDetail, AuthRole, AuthServiceInterface, JwtData, LogLevel } from "@services/auth/auth.service";
import { of } from "rxjs";
import { MockPiResponse } from "./mock-utils";
import { MockAuthData, MockAuthDetail } from "./mock-validate-service";

export class MockAuthService implements AuthServiceInterface {
  // Properties
  readonly authUrl = "/auth";

  // Writable Signals
  readonly jwtData = signal<JwtData | null>(null);
  readonly authData = signal<AuthData | null>(MockAuthService.MOCK_AUTH_DATA);
  readonly authenticationAccepted = signal(false);

  // Signals
  readonly jwtNonce = signal(this.jwtData()?.nonce ?? "");
  readonly authtype = signal<"cookie" | "none">("cookie");
  readonly jwtExpDate = signal(new Date());
  jwtLogoutTimeS = signal<number | null>(300);
  logoutTimeS = signal<number | null>(120);
  readonly isAuthenticated = signal(true);
  readonly logLevel = signal<number>(LogLevel.NotSet);
  readonly menus = computed(() => this.authData()?.menus ?? []);
  readonly realm = linkedSignal(() => this.authData()?.realm ?? "");
  readonly rights = computed(() => this.authData()?.rights ?? []);
  readonly rightsWithValues = signal({});
  readonly role = linkedSignal<AuthRole>(() => this.authData()?.role ?? "admin");
  readonly token = computed(() => this.authData()?.token ?? "");
  readonly username = linkedSignal(() => this.authData()?.username ?? "");
  readonly auditPageSize = computed(() => this.authData()?.audit_page_size ?? 10);
  readonly tokenPageSize = computed(() => this.authData()?.token_page_size ?? 10);
  readonly userPageSize = linkedSignal(() => this.authData()?.user_page_size ?? 10);
  readonly policyTemplateUrl = computed(() => this.authData()?.policy_template_url ?? "");
  readonly defaultTokentype = computed(() => this.authData()?.default_tokentype ?? "hotp");
  readonly defaultContainerType = computed(() => this.authData()?.default_container_type ?? "generic");
  readonly userDetails = computed(() => this.authData()?.user_details ?? false);
  readonly tokenWizard = computed(() => this.authData()?.token_wizard ?? false);
  readonly tokenWizard2nd = computed(() => this.authData()?.token_wizard_2nd ?? false);
  readonly adminDashboard = computed(() => this.authData()?.admin_dashboard ?? false);
  readonly dialogNoToken = computed(() => this.authData()?.dialog_no_token ?? false);
  readonly searchOnEnter = computed(() => this.authData()?.search_on_enter ?? false);
  readonly timeoutAction = computed(() => this.authData()?.timeout_action ?? "");
  readonly tokenRollover = computed(() => Object.keys(this.authData()?.token_rollover || {}));
  readonly hideWelcome = computed(() => this.authData()?.hide_welcome ?? false);
  readonly hideButtons = computed(() => this.authData()?.hide_buttons ?? false);
  readonly deletionConfirmation = computed(() => this.authData()?.deletion_confirmation ?? false);
  readonly showSeed = computed(() => this.authData()?.show_seed ?? false);
  readonly showNode = computed(() => this.authData()?.show_node ?? "");
  readonly subscriptionStatus = computed(() => this.authData()?.subscription_status ?? 0);
  readonly hasSubscription = computed(() => this.authData()?.has_subscription ?? false);
  readonly qrImageAndroid = computed(() => this.authData()?.qr_image_android ?? null);
  readonly qrImageIOS = computed(() => this.authData()?.qr_image_ios ?? null);
  readonly qrImageCustom = computed(() => this.authData()?.qr_image_custom ?? null);
  readonly qrUrlAndroid = computed(() => this.authData()?.qr_url_android ?? null);
  readonly qrUrlIOS = computed(() => this.authData()?.qr_url_ios ?? null);
  readonly qrUrlCustom = computed(() => this.authData()?.qr_url_custom ?? null);
  readonly logoutRedirectUrl = computed(() => this.authData()?.logout_redirect_url ?? "");
  readonly supportMail = computed(() => this.authData()?.supportmail ?? "");
  readonly requireDescription = computed(() => this.authData()?.require_description ?? []);
  readonly rssAge = computed(() => this.authData()?.rss_age ?? 0);
  readonly containerWizard = computed(
    () =>
      this.authData()?.container_wizard ?? {
        enabled: false,
        type: "",
        registration: false,
        template: null
      }
  );
  readonly isSelfServiceUser = computed(() => this.role() === "user");

  // Methods
  bootstrapSession = jest.fn();
  getHeaders = jest.fn().mockReturnValue(new HttpHeaders());
  authenticate = jest
    .fn()
    .mockReturnValue(of(MockPiResponse.fromValue<AuthData, AuthDetail>(new MockAuthData(), new MockAuthDetail())));
  acceptAuthentication = jest.fn();
  updateSubscriptionStatus = jest.fn().mockImplementation((status: number) =>
    this.authData.update((data) => (data ? { ...data, subscription_status: status } : data))
  );
  logout = jest.fn();
  actionAllowed = jest.fn().mockImplementation((action: string) => this.rights().includes(action));
  actionsAllowed = jest.fn().mockReturnValue(true);
  oneActionAllowed = jest.fn().mockReturnValue(true);
  anyContainerActionAllowed = jest.fn().mockReturnValue(true);
  tokenEnrollmentAllowed = jest.fn().mockReturnValue(true);
  anyTokenActionAllowed = jest.fn().mockReturnValue(true);
  checkForceServerGenerateOTPKey = jest.fn().mockReturnValue(false);
  check2Step = jest.fn().mockReturnValue("disabled");

  static MOCK_AUTH_DATA: AuthData = {
    log_level: LogLevel.NotSet,
    menus: ["token_overview", "token_self-service_menu", "container_overview"],
    realm: "default",
    rights: [],
    role: "admin",
    token: "",
    username: "alice",
    logout_time: 3600,
    audit_page_size: 25,
    token_page_size: 10,
    user_page_size: 10,
    policy_template_url: "",
    default_tokentype: "",
    default_container_type: "",
    user_details: false,
    token_wizard: false,
    token_wizard_2nd: false,
    admin_dashboard: false,
    dialog_no_token: false,
    search_on_enter: false,
    timeout_action: "",
    token_rollover: { totp: [""] },
    hide_welcome: false,
    hide_buttons: false,
    deletion_confirmation: false,
    show_seed: false,
    show_node: "",
    subscription_status: 0,
    qr_image_android: null,
    qr_image_ios: null,
    qr_image_custom: null,
    qr_url_android: null,
    qr_url_ios: null,
    qr_url_custom: null,
    logout_redirect_url: "",
    require_description: [],
    rss_age: 0,
    container_wizard: {
      enabled: false,
      type: "",
      registration: false,
      template: null
    }
  };
}
