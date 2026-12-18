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
import { AsyncPipe, NgClass } from "@angular/common";
import { HttpClient } from "@angular/common/http";
import { Component, computed, inject, SecurityContext } from "@angular/core";
import { FormField } from "@angular/forms/signals";
import { MatButton, MatIconButton } from "@angular/material/button";
import { MatNativeDateModule } from "@angular/material/core";
import { MatDatepickerModule } from "@angular/material/datepicker";
import { MatError } from "@angular/material/form-field";
import { MatIcon } from "@angular/material/icon";
import { MatFormField, MatHint, MatInput, MatLabel } from "@angular/material/input";
import { MatTooltip } from "@angular/material/tooltip";
import { DomSanitizer } from "@angular/platform-browser";
import { ScrollToTopDirective } from "@components/shared/directives/app-scroll-to-top.directive";
import { AuthenticatorAppQrCodesComponent } from "@components/shared/authenticator-app-qr-codes/authenticator-app-qr-codes.component";
import { EnrollTokenTypeSwitchComponent } from "@components/shared/enroll-token-type-switch/enroll-token-type-switch.component";
import { environment } from "@env/environment";
import { AuthService } from "@services/auth/auth.service";
import { ContainerService, ContainerServiceInterface } from "@services/container/container.service";
import { ContentService, ContentServiceInterface } from "@services/content/content.service";
import { DialogService, DialogServiceInterface } from "@services/dialog/dialog.service";
import { NotificationService, NotificationServiceInterface } from "@services/notification/notification.service";
import { RealmService, RealmServiceInterface } from "@services/realm/realm.service";
import { TokenService, TokenServiceInterface, TokenType } from "@services/token/token.service";
import { UserService, UserServiceInterface } from "@services/user/user.service";
import { VersioningService, VersioningServiceInterface } from "@services/version/version.service";
import { tokenTypes } from "@utils/token.utils";
import { map } from "rxjs";
import { TokenEnrollmentSuccessWizardComponent } from "./token-enrollment-success/token-enrollment-success.wizard.component";
import { TokenEnrollmentComponent } from "./token-enrollment.component";
import { AUTHENTICATOR_APP_TOKEN_TYPES, ENROLL_FORM_FIELD_OPTIONS } from "./token-enrollment.constants";
import { TooltipAriaLabelDirective } from "@components/shared/directives/tooltip-aria-label.directive";

@Component({
  selector: "app-token-enrollment-wizard",
  imports: [
    TooltipAriaLabelDirective,
    FormField,
    MatNativeDateModule,
    MatDatepickerModule,
    MatButton,
    MatIcon,
    MatIconButton,
    NgClass,
    AsyncPipe,
    MatTooltip,
    ScrollToTopDirective,
    MatFormField,
    MatInput,
    MatLabel,
    MatError,
    MatHint,
    EnrollTokenTypeSwitchComponent,
    AuthenticatorAppQrCodesComponent
  ],
  templateUrl: "./token-enrollment.wizard.component.html",
  styleUrl: "./token-enrollment.component.scss",
  providers: [ENROLL_FORM_FIELD_OPTIONS]
})
export class TokenEnrollmentWizardComponent extends TokenEnrollmentComponent {
  protected readonly http = inject(HttpClient);
  protected readonly sanitizer = inject(DomSanitizer);
  protected override readonly containerService: ContainerServiceInterface = inject(ContainerService);
  protected override readonly realmService: RealmServiceInterface = inject(RealmService);
  protected override readonly notificationService: NotificationServiceInterface = inject(NotificationService);
  protected override readonly userService: UserServiceInterface = inject(UserService);
  protected override readonly tokenService: TokenServiceInterface = inject(TokenService);
  protected override readonly versioningService: VersioningServiceInterface = inject(VersioningService);
  protected override readonly contentService: ContentServiceInterface = inject(ContentService);
  protected override readonly dialogService: DialogServiceInterface = inject(DialogService);
  protected override readonly authService = inject(AuthService);
  protected override wizard = true;
  protected readonly tokenType = computed(() => {
    const defaultType = this.authService.defaultTokentype() || "hotp";
    return (
      tokenTypes.find((type) => type.key === defaultType) ||
      ({ key: defaultType, name: defaultType, info: "", text: "" } as TokenType)
    );
  });

  // TODO: Get custom path from pi.cfg
  customizationPath = "/static/public/customize/";

  readonly preTopHtml$ = this.http
    .get(environment.proxyUrl + this.customizationPath + "token-enrollment.wizard.pre.top.html", {
      responseType: "text"
    })
    .pipe(
      map((raw) => ({
        hasContent: !!raw && raw.trim().length > 0,
        sanitized: this.sanitizer.sanitize(SecurityContext.HTML, raw)
      }))
    );
  readonly preBottomHtml$ = this.http
    .get(environment.proxyUrl + this.customizationPath + "token-enrollment.wizard.pre.bottom.html", {
      responseType: "text"
    })
    .pipe(map((raw) => this.sanitizer.sanitize(SecurityContext.HTML, raw)));

  constructor() {
    super();
  }

  // The wizard keeps the inputs of the enrolled token. Its template does not create the type-specific
  // inputs anew.
  protected override readonly resetsInputsAfterEnrollment = false;
  protected override readonly successStepComponent = TokenEnrollmentSuccessWizardComponent;

  // The wizard enrolls the default token type of the user, not the type selected in the token service.
  protected override readonly showAuthenticatorApps = computed(() =>
    AUTHENTICATOR_APP_TOKEN_TYPES.includes(this.tokenType().key)
  );

  override descriptionRequired = computed(() => {
    return this.authService.requireDescription().includes(this.tokenType().key);
  });
}
