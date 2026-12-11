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
import { Component, input, viewChild } from "@angular/core";
import { TokenEnrollmentData } from "@app/mappers/token-api-payload/_token-api-payload.mapper";
import { EnrollTokenBase } from "@components/token/token-enrollment/enroll-token-base";
import { EnrollApplspecComponent } from "@components/token/token-enrollment/enroll-asp/enroll-applspec.component";
import {
  EnrollCertificateComponent
} from "@components/token/token-enrollment/enroll-certificate/enroll-certificate.component";
import {
  EnrollDaypasswordComponent
} from "@components/token/token-enrollment/enroll-daypassword/enroll-daypassword.component";
import { EnrollEmailComponent } from "@components/token/token-enrollment/enroll-email/enroll-email.component";
import { EnrollFoureyesComponent } from "@components/token/token-enrollment/enroll-foureyes/enroll-foureyes.component";
import { EnrollHotpComponent } from "@components/token/token-enrollment/enroll-hotp/enroll-hotp.component";
import {
  EnrollIndexedsecretComponent
} from "@components/token/token-enrollment/enroll-indexsecret/enroll-indexedsecret.component";
import { EnrollMotpComponent } from "@components/token/token-enrollment/enroll-motp/enroll-motp.component";
import { EnrollPaperComponent } from "@components/token/token-enrollment/enroll-paper/enroll-paper.component";
import { EnrollPasskeyComponent } from "@components/token/token-enrollment/enroll-passkey/enroll-passkey.component";
import { EnrollPushComponent } from "@components/token/token-enrollment/enroll-push/enroll-push.component";
import {
  EnrollQuestionComponent
} from "@components/token/token-enrollment/enroll-questionnaire/enroll-question.component";
import { EnrollRadiusComponent } from "@components/token/token-enrollment/enroll-radius/enroll-radius.component";
import {
  EnrollRegistrationComponent
} from "@components/token/token-enrollment/enroll-registration/enroll-registration.component";
import { EnrollRemoteComponent } from "@components/token/token-enrollment/enroll-remote/enroll-remote.component";
import { EnrollSmsComponent } from "@components/token/token-enrollment/enroll-sms/enroll-sms.component";
import { EnrollSpassComponent } from "@components/token/token-enrollment/enroll-spass/enroll-spass.component";
import { EnrollSshkeyComponent } from "@components/token/token-enrollment/enroll-sshkey/enroll-sshkey.component";
import { EnrollTanComponent } from "@components/token/token-enrollment/enroll-tan/enroll-tan.component";
import { EnrollTiqrComponent } from "@components/token/token-enrollment/enroll-tiqr/enroll-tiqr.component";
import { EnrollTotpComponent } from "@components/token/token-enrollment/enroll-totp/enroll-totp.component";
import { EnrollU2fComponent } from "@components/token/token-enrollment/enroll-u2f/enroll-u2f.component";
import { EnrollVascoComponent } from "@components/token/token-enrollment/enroll-vasco/enroll-vasco.component";
import { EnrollWebauthnComponent } from "@components/token/token-enrollment/enroll-webauthn/enroll-webauthn.component";
import { EnrollYubicoComponent } from "@components/token/token-enrollment/enroll-yubico/enroll-yubico.component";
import { EnrollYubikeyComponent } from "@components/token/token-enrollment/enroll-yubikey/enroll-yubikey.component";

@Component({
  selector: "app-enroll-token-type-switch",
  standalone: true,
  // The fields of the token type take part in the layout of the parent form.
  host: { class: "enroll-contents enroll-type-switch" },
  imports: [
    EnrollHotpComponent,
    EnrollTotpComponent,
    EnrollSpassComponent,
    EnrollMotpComponent,
    EnrollSshkeyComponent,
    EnrollYubikeyComponent,
    EnrollRemoteComponent,
    EnrollYubicoComponent,
    EnrollRadiusComponent,
    EnrollSmsComponent,
    EnrollFoureyesComponent,
    EnrollApplspecComponent,
    EnrollDaypasswordComponent,
    EnrollCertificateComponent,
    EnrollEmailComponent,
    EnrollIndexedsecretComponent,
    EnrollPaperComponent,
    EnrollPushComponent,
    EnrollQuestionComponent,
    EnrollRegistrationComponent,
    EnrollTanComponent,
    EnrollTiqrComponent,
    EnrollU2fComponent,
    EnrollVascoComponent,
    EnrollWebauthnComponent,
    EnrollPasskeyComponent
  ],
  templateUrl: "./enroll-token-type-switch.component.html"
})
export class EnrollTokenTypeSwitchComponent {
  readonly tokenTypeKey = input.required<string>();
  readonly wizard = input(false);
  readonly enrollmentData = input<TokenEnrollmentData | null>(null);
  // Set by the rollover dialog, where the token keeps its serial.
  readonly rollover = input(false);

  // The active child enrollment component, resolved via DI. Children register themselves as `EnrollTokenBase` via
  // `providers: [{ provide, useExisting }]`.
  readonly currentStrategy = viewChild(EnrollTokenBase);
}
