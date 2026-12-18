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
import { Provider } from "@angular/core";
import { MAT_FORM_FIELD_DEFAULT_OPTIONS } from "@angular/material/form-field";
import { MatTooltipDefaultOptions } from "@angular/material/tooltip";
import { EnrollmentResponse } from "@app/mappers/token-api-payload/_token-api-payload.mapper";

export const CUSTOM_TOOLTIP_OPTIONS: MatTooltipDefaultOptions = {
  showDelay: 500,
  touchLongPressShowDelay: 500,
  hideDelay: 0,
  touchendHideDelay: 0,
  disableTooltipInteractivity: true
};

/**
 * Form fields of the enrollment forms take the height of their messages; within `enroll-sections` they reserve one line
 * for them. A longer hint or error moves the content below instead of covering it.
 */
export const ENROLL_FORM_FIELD_OPTIONS: Provider = {
  provide: MAT_FORM_FIELD_DEFAULT_OPTIONS,
  useValue: { appearance: "outline", subscriptSizing: "dynamic" }
};

/**
 * A list of token types that do should not show a QR code in the last enrollment step dialog.
 */
export const NO_QR_CODE_TOKEN_TYPES = [
  "certificate",
  "registration",
  "paper",
  "tan",
  "spass",
  "email",
  "yubico",
  "yubikey",
  "sms",
  "applspec",
  "indexedsecret",
  "webauthn",
  "passkey",
  "vasco"
];

/**
 * Token types that are enrolled with an authenticator app. The enrollment page and the dialog of the enrolled
 * token show the QR codes of the authenticator app for them, and so does the token wizard.
 */
export const AUTHENTICATOR_APP_TOKEN_TYPES = ["hotp", "totp", "daypassword", "push"];

/**
 * A list of token types that are not enrolled with a PIN, so the enrollment form does not offer
 * the PIN fields for them.
 */
export const NO_PIN_TOKEN_TYPES = ["certificate", "sshkey"];

/**
 * A list of token types that should not show a regenerate button in the last enrollment step dialog.
 */
export const NO_REGENERATE_TOKEN_TYPES = [
  "certificate",
  "registration",
  "spass",
  "email",
  "yubico",
  "yubikey",
  "sms",
  "applspec",
  "indexedsecret",
  "webauthn",
  "passkey",
  "vasco"
];

/**
 * A list of token types for which the regenerate button should show "Values" instead of "QR Code".
 */
export const REGENERATE_AS_VALUES_TOKEN_TYPES = ["paper", "tan"];

/**
 * A list of token types that can only exist for a concrete user, because the server refuses
 * to create them without one.
 */
export const USER_REQUIRED_TOKEN_TYPES = ["tiqr", "webauthn", "passkey", "certificate"];

/**
 * A list of token types for which assigning to a realm without a user is not offered: every
 * type that requires a user, plus push, which is tied to one user's registered device.
 */
export const NO_REALM_ONLY_TOKEN_TYPES = [...USER_REQUIRED_TOKEN_TYPES, "push"];

/**
 * Result value of an enrollment dialog whose enrollment was cancelled by the user.
 * The incomplete token has been deleted in that case.
 */
export const ENROLLMENT_CANCELLED = "enrollment-cancelled";

export type EnrollmentStepResult = EnrollmentResponse | typeof ENROLLMENT_CANCELLED | null;
