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
import { MatIcon } from "@angular/material/icon";
import { AuthService } from "@services/auth/auth.service";

type AuthenticatorAppStore = "android" | "ios" | "custom";

interface AuthenticatorAppQrCode {
  store: AuthenticatorAppStore;
  image: string;
  url: string | null;
  /** Visible text above the link, empty when there is none. */
  label: string;
  /** The text of the link: the name of the store, or the host of a custom URL. */
  linkText: string;
  /** The Material icon in front of the link text, empty for none. */
  icon: string;
  alt: string;
}

/**
 * Shows the QR codes that lead to the authenticator app, one per configured store, each with a link above the image
 * to the same target. Only the caption is the link, the image is not. Renders nothing when no image is configured.
 */
@Component({
  selector: "app-authenticator-app-qr-codes",
  imports: [MatIcon],
  templateUrl: "./authenticator-app-qr-codes.component.html",
  styleUrl: "./authenticator-app-qr-codes.component.scss"
})
export class AuthenticatorAppQrCodesComponent {
  private readonly authService = inject(AuthService);

  readonly size = input(160);

  protected readonly qrCodes = computed<AuthenticatorAppQrCode[]>(() => {
    const candidates: (Omit<AuthenticatorAppQrCode, "image"> & { image: string | null })[] = [
      {
        store: "android",
        image: this.authService.qrImageAndroid(),
        url: this.authService.qrUrlAndroid(),
        label: "",
        linkText: $localize`:@@authenticatorAppQr.androidLinkText:Google Play`,
        icon: "android",
        alt: $localize`:@@authenticatorAppQr.androidAlt:QR code: privacyIDEA Authenticator in Google Play`
      },
      {
        store: "ios",
        image: this.authService.qrImageIOS(),
        url: this.authService.qrUrlIOS(),
        label: "",
        linkText: $localize`:@@authenticatorAppQr.iosLinkText:App Store`,
        icon: "apple",
        alt: $localize`:@@authenticatorAppQr.iosAlt:QR code: privacyIDEA Authenticator in the App Store`
      },
      {
        store: "custom",
        image: this.authService.qrImageCustom(),
        url: this.authService.qrUrlCustom(),
        label: $localize`:@@authenticatorAppQr.customLabel:Authenticator app`,
        // The WebUI cannot know whether the URL leads to an app, a store or an info page, so the link shows the host.
        linkText: this.hostOf(this.authService.qrUrlCustom()),
        icon: "",
        alt: $localize`:@@authenticatorAppQr.customAlt:QR code: authenticator app`
      }
    ];
    return candidates.flatMap(({ image, ...rest }) => (image ? [{ ...rest, image }] : []));
  });

  private hostOf(url: string | null): string {
    if (!url) return "";
    try {
      return new URL(url).host || url;
    } catch {
      return url;
    }
  }
}
