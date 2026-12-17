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
import { Component, computed, inject, signal } from "@angular/core";
import { form, FormField } from "@angular/forms/signals";
import { MatButton } from "@angular/material/button";
import { MatError, MatFormField, MatLabel } from "@angular/material/form-field";
import { MatIcon } from "@angular/material/icon";
import { MatInput } from "@angular/material/input";
import { ScrollToTopDirective } from "@components/shared/directives/app-scroll-to-top.directive";
import { StickyHeaderDirective } from "@components/shared/directives/sticky-header.directive";
import { EnrollmentPinComponent } from "@components/shared/enrollment-pin/enrollment-pin.component";
import { ContentService, ContentServiceInterface } from "@services/content/content.service";
import { TokenService, TokenServiceInterface } from "@services/token/token.service";
import { ERR, mustEqual, requiredNonBlank } from "@utils/form-rules.utils";
import { hasError, injectRevealInvalid } from "@utils/form-state.utils";
import { ENROLL_FORM_FIELD_OPTIONS } from "@components/token/token-enrollment/token-enrollment.constants";

@Component({
  selector: "app-attach-token-self-service",
  imports: [
    FormField,
    MatError,
    MatFormField,
    MatLabel,
    MatInput,
    MatButton,
    MatIcon,
    EnrollmentPinComponent,
    ScrollToTopDirective,
    StickyHeaderDirective
  ],
  templateUrl: "./assign-token-self-service.component.html",
  styleUrl: "./assign-token-self-service.component.scss",
  providers: [ENROLL_FORM_FIELD_OPTIONS]
})
export class AssignTokenSelfServiceComponent {
  private readonly tokenService: TokenServiceInterface = inject(TokenService);
  private readonly contentService: ContentServiceInterface = inject(ContentService);
  private readonly revealInvalid = injectRevealInvalid();
  tokenSerial = this.tokenService.tokenSerial;
  protected readonly ERR = ERR;
  protected readonly hasError = hasError;
  readonly serialModel = signal({ serial: "" });
  readonly setPinValue = signal("");
  readonly repeatPinValue = signal("");
  readonly serialForm = form(this.serialModel, (f) => {
    requiredNonBlank(f.serial);
  });
  readonly setPinForm = form(this.setPinValue);
  readonly repeatPinForm = form(this.repeatPinValue, (f) => {
    mustEqual(f, this.setPinValue);
  });
  readonly canAssign = computed(() => this.serialForm().valid() && this.repeatPinForm().valid());

  assignUserToToken() {
    if (!this.canAssign()) {
      this.revealInvalid(this.serialForm, this.repeatPinForm);
      return;
    }
    const serial = this.serialModel().serial;
    this.tokenService
      .assignUser({
        tokenSerial: serial,
        username: "",
        realm: "",
        pin: this.setPinValue()
      })
      .subscribe({
        next: () => {
          this.contentService.tokenSelected(serial);
        }
      });
  }
}
