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

import { Component, inject, signal } from "@angular/core";
import { form, FormField, required } from "@angular/forms/signals";
import { MatButton } from "@angular/material/button";
import { MatIcon } from "@angular/material/icon";
import { MatError, MatFormField, MatInput, MatLabel } from "@angular/material/input";
import { NotificationService, NotificationServiceInterface } from "@services/notification/notification.service";
import { TokenService, TokenServiceInterface } from "@services/token/token.service";
import { DetailsCardComponent } from "@components/shared/details-shared/details-card/details-card.component";
import { ERR } from "@utils/form-rules.utils";
import { hasError, injectRevealInvalid } from "@utils/form-state.utils";

@Component({
  selector: "app-verify-enrollment",
  imports: [DetailsCardComponent, MatFormField, MatError, MatInput, MatLabel, MatButton, MatIcon, FormField],
  templateUrl: "./verify-enrollment.component.html",
  styleUrl: "./verify-enrollment.component.scss"
})
export class VerifyEnrollmentComponent {
  protected readonly tokenService: TokenServiceInterface = inject(TokenService);
  protected readonly notificationService: NotificationServiceInterface = inject(NotificationService);

  private readonly revealInvalid = injectRevealInvalid();
  protected readonly ERR = ERR;
  protected readonly hasError = hasError;

  otpValue = signal("");
  otpForm = form(this.otpValue, (f) => {
    required(f);
  });

  verifyOTP() {
    if (!this.otpForm().valid()) {
      this.revealInvalid(this.otpForm);
      return;
    }
    this.tokenService.verifyToken(this.tokenService.tokenSerial(), this.otpValue()).subscribe({
      next: (response) => {
        this.tokenService.tokenDetailResource.reload();
        if (response?.result?.status && response?.detail?.rollout_state === "enrolled") {
          this.notificationService.success($localize`:@@token.tokenVerified:Token verified successfully!`);
        }
      }
    });
  }
}
