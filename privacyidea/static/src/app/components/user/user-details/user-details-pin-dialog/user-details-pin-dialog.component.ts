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
import { Component, computed, signal } from "@angular/core";
import { form, FormField } from "@angular/forms/signals";
import { MatButtonModule } from "@angular/material/button";
import { MatDialogModule } from "@angular/material/dialog";
import { MatFormFieldModule } from "@angular/material/form-field";
import { MatIconModule } from "@angular/material/icon";
import { MatInputModule } from "@angular/material/input";
import { AbstractDialogComponent } from "@components/shared/dialog/abstract-dialog/abstract-dialog.component";
import { DialogWrapperComponent } from "@components/shared/dialog/dialog-wrapper/dialog-wrapper.component";
import { DialogAction } from "@models/dialog";
import { ERR, mustEqual } from "@utils/form-rules.utils";
import { hasError, injectRevealInvalid } from "@utils/form-state.utils";

@Component({
  selector: "app-user-details-pin-dialog",
  templateUrl: "./user-details-pin-dialog.component.html",
  styleUrls: ["./user-details-pin-dialog.component.scss"],
  standalone: true,
  imports: [
    FormField,
    MatFormFieldModule,
    MatInputModule,
    MatButtonModule,
    MatDialogModule,
    MatIconModule,
    DialogWrapperComponent
  ]
})
export class UserDetailsPinDialogComponent extends AbstractDialogComponent<void, string | null> {
  // The PIN is optional: two empty fields are valid, a PIN needs the same repeat.
  readonly pinModel = signal({ pin: "", pinRepeat: "" });
  readonly pinForm = form(this.pinModel, (f) => {
    mustEqual(f.pinRepeat, () => this.pinModel().pin);
  });
  hidePin = signal(true);
  protected readonly hasError = hasError;
  protected readonly ERR = ERR;
  private readonly revealInvalid = injectRevealInvalid({
    warning: $localize`:@@common.pinsDoNotMatch:PINs do not match.`
  });

  dialogActions = computed((): DialogAction<string>[] => {
    return [
      {
        label: $localize`:@@user.confirm:Confirm`,
        value: "confirm",
        type: "confirm",
        primary: true
      }
    ];
  });

  togglePinVisibility(): void {
    this.hidePin.update((prev) => !prev);
  }

  onAction(actionValue: string): void {
    if (actionValue !== "confirm") {
      return;
    }
    if (!this.pinForm().valid()) {
      this.revealInvalid(this.pinForm);
      return;
    }
    this.dialogRef.close(this.pinModel().pin);
  }
}
