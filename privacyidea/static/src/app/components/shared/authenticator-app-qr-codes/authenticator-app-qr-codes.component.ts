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
import { NgTemplateOutlet } from "@angular/common";
import { MatAnchor } from "@angular/material/button";
import { MatIcon } from "@angular/material/icon";
import { Component, computed, DestroyRef, inject, input, signal } from "@angular/core";
import { AuthService } from "@services/auth/auth.service";

/** The width up to which the app counts as a mobile view, as the narrow layout of the system configuration. */
const MOBILE_MEDIA_QUERY = "(max-width: 768px)";

type AuthenticatorAppStore = "android" | "ios" | "custom";

interface AuthenticatorAppQrCode {
  store: AuthenticatorAppStore;
  image: string;
  url: string | null;
}

/**
 * Shows the QR codes that lead to the authenticator app, one per configured store. Renders nothing when no image is
 * configured. On a desktop view it shows the QR codes only, on a mobile view the buttons to the app stores only, since
 * nobody can scan a code on their own screen.
 */
@Component({
  selector: "app-authenticator-app-qr-codes",
  imports: [MatAnchor, MatIcon, NgTemplateOutlet],
  templateUrl: "./authenticator-app-qr-codes.component.html",
  styleUrl: "./authenticator-app-qr-codes.component.scss"
})
export class AuthenticatorAppQrCodesComponent {
  private readonly authService = inject(AuthService);

  private readonly mobileQuery = window.matchMedia(MOBILE_MEDIA_QUERY);
  protected readonly mobile = signal(this.mobileQuery.matches);

  constructor() {
    const onChange = (event: MediaQueryListEvent) => this.mobile.set(event.matches);
    this.mobileQuery.addEventListener("change", onChange);
    inject(DestroyRef).onDestroy(() => this.mobileQuery.removeEventListener("change", onChange));
  }

  /** Edge length of one QR code in pixels. */
  readonly size = input(160);

  protected readonly qrCodes = computed<AuthenticatorAppQrCode[]>(() => {
    const candidates: { store: AuthenticatorAppStore; image: string | null; url: string | null }[] = [
      { store: "android", image: this.authService.qrImageAndroid(), url: this.authService.qrUrlAndroid() },
      { store: "ios", image: this.authService.qrImageIOS(), url: this.authService.qrUrlIOS() },
      { store: "custom", image: this.authService.qrImageCustom(), url: this.authService.qrUrlCustom() }
    ];
    return candidates.flatMap(({ store, image, url }) => (image ? [{ store, image, url }] : []));
  });
}
