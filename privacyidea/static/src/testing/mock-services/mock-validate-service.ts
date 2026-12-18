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
import { AuthData, AuthDetail, AuthResponse, AuthRole, ContainerWizardConfig } from "@services/auth/auth.service";
import {
  ChallengeStatus,
  TriggerChallengeResponse,
  ValidateCheckResponse,
  ValidateServiceInterface
} from "@services/validate/validate.service";
import { EMPTY, of } from "rxjs";
import { MockPiResponse } from "./mock-utils";

export class MockAuthData implements AuthData {
  log_level = 0;
  menus: string[] = [];
  realm = "";
  rights: string[] = [];
  role: AuthRole = "";
  token = "";
  username = "";
  logout_time = 0;
  audit_page_size = 10;
  token_page_size = 10;
  user_page_size = 10;
  policy_template_url = "";
  default_tokentype = "";
  default_container_type = "";
  user_details = false;
  token_wizard = false;
  token_wizard_2nd = false;
  admin_dashboard = false;
  dialog_no_token = false;
  search_on_enter = false;
  timeout_action = "";
  hide_welcome = false;
  hide_buttons = false;
  deletion_confirmation = false;
  show_seed = false;
  show_node = "";
  subscription_status = 0;
  qr_image_android: string | null = null;
  qr_image_ios: string | null = null;
  qr_image_custom: string | null = null;
  qr_url_android: string | null = null;
  qr_url_ios: string | null = null;
  qr_url_custom: string | null = null;
  logout_redirect_url = "";
  require_description: string[] = [];
  rss_age = 0;
  container_wizard: ContainerWizardConfig = {
    enabled: false,
    type: "",
    registration: false,
    template: null
  };
  versionnumber = "";
}

export class MockAuthDetail implements AuthDetail {
  username = "";
}

export class MockValidateService implements ValidateServiceInterface {
  testToken = jest.fn().mockReturnValue(
    of({
      id: 1,
      jsonrpc: "2.0",
      result: { status: true, value: true },
      detail: {},
      signature: "",
      time: 0,
      version: "1.0",
      versionnumber: "1.0"
    } as ValidateCheckResponse)
  );

  triggerChallenge = jest.fn().mockReturnValue(
    of(
      MockPiResponse.fromValue<number, TriggerChallengeResponse["detail"]>(1, {
        message: "please enter otp: ",
        transaction_id: "11451135673179897001"
      })
    )
  );

  authenticatePasskey = jest
    .fn()
    .mockReturnValue(
      of(MockPiResponse.fromValue<AuthData, AuthDetail>(new MockAuthData(), new MockAuthDetail()) as AuthResponse)
    );

  // Like a browser without the autofill of passkeys: the request ends without a login
  authenticatePasskeyWithAutofill = jest.fn().mockReturnValue(EMPTY);

  authenticateWebAuthn = jest
    .fn()
    .mockReturnValue(
      of(MockPiResponse.fromValue<AuthData, AuthDetail>(new MockAuthData(), new MockAuthDetail()) as AuthResponse)
    );

  pollTransaction = jest.fn().mockReturnValue(of(true));

  pollTransactionStatus = jest.fn().mockReturnValue(of<ChallengeStatus>("accept"));
}
