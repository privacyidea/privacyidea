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
import { Component, computed, inject, input } from "@angular/core";
import {
  MatAccordion,
  MatExpansionPanel,
  MatExpansionPanelHeader,
  MatExpansionPanelTitle
} from "@angular/material/expansion";
import { MatIcon } from "@angular/material/icon";
import { AuthenticatorAppQrCodesComponent } from "@components/shared/authenticator-app-qr-codes/authenticator-app-qr-codes.component";
import { AUTHENTICATOR_APP_TOKEN_TYPES } from "@components/token/token-enrollment/token-enrollment.constants";
import { AuthService, AuthServiceInterface } from "@services/auth/auth.service";

/**
 * A collapsed panel with the QR codes and links of the authenticator app, in the look of the OTP key panel. It is
 * there for the token types that are enrolled with an authenticator app, and only when a QR code is configured.
 */
@Component({
  selector: "app-authenticator-app-panel",
  imports: [
    AuthenticatorAppQrCodesComponent,
    MatAccordion,
    MatExpansionPanel,
    MatExpansionPanelHeader,
    MatExpansionPanelTitle,
    MatIcon
  ],
  templateUrl: "./authenticator-app-panel.component.html",
  styleUrl: "./authenticator-app-panel.component.scss"
})
export class AuthenticatorAppPanelComponent {
  private readonly authService: AuthServiceInterface = inject(AuthService);

  readonly tokenType = input.required<string>();

  protected readonly visible = computed(
    () =>
      AUTHENTICATOR_APP_TOKEN_TYPES.includes(this.tokenType()) &&
      !!(this.authService.qrImageAndroid() || this.authService.qrImageIOS() || this.authService.qrImageCustom())
  );
}
