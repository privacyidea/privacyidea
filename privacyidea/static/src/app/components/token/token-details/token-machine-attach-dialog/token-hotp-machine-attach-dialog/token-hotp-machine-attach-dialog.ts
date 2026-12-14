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
import { form, FormField, validate } from "@angular/forms/signals";
import { MatButtonModule } from "@angular/material/button";
import { MatDialogModule } from "@angular/material/dialog";
import { MatInputModule } from "@angular/material/input";
import { AbstractDialogComponent } from "@components/shared/dialog/abstract-dialog/abstract-dialog.component";
import { DialogWrapperComponent } from "@components/shared/dialog/dialog-wrapper/dialog-wrapper.component";
import { DialogAction } from "@models/dialog";
import { MachineService, MachineServiceInterface } from "@services/machine/machine.service";
import { injectRevealInvalid } from "@utils/form-state.utils";

export interface HotpMachineAssignDialogData {
  tokenSerial: string;
}

@Component({
  selector: "app-token-hotp-machine-attach-dialog",
  styleUrls: ["./token-hotp-machine-attach-dialog.component.scss"],
  templateUrl: "./token-hotp-machine-attach-dialog.component.html",
  standalone: true,
  imports: [FormField, MatInputModule, MatButtonModule, MatDialogModule, DialogWrapperComponent]
})
export class TokenHotpMachineAssignDialogComponent extends AbstractDialogComponent<
  HotpMachineAssignDialogData,
  boolean | null
> {
  private machineService: MachineServiceInterface = inject(MachineService);
  public tokenSerial = this.data.tokenSerial;

  assignAction: DialogAction<string> = {
    label: $localize`:@@token.assign:Assign`,
    value: "assign",
    type: "confirm",
    primary: true
  };
  onAction(actionValue: string): void {
    if (actionValue === "assign") {
      this.onAssign();
    }
  }

  countValue = signal("100");
  countForm = form(this.countValue, (f) => {
    validate(f, (ctx) => {
      const value = ctx.value();
      const numericValue = Number(value);
      if (!value || isNaN(numericValue)) return [{ kind: "required" }];
      if (numericValue < 10) return [{ kind: "min" }];
      return [];
    });
  });

  roundsValue = signal("10000");
  roundsForm = form(this.roundsValue, (f) => {
    validate(f, (ctx) => {
      const value = ctx.value();
      const numericValue = Number(value);
      if (!value || isNaN(numericValue)) return [{ kind: "required" }];
      if (numericValue < 1000) return [{ kind: "min" }];
      return [];
    });
  });

  isFormValid = computed(() => this.countForm().valid() && this.roundsForm().valid());

  private readonly revealInvalid = injectRevealInvalid();

  onAssign() {
    if (!this.isFormValid()) {
      this.revealInvalid(this.countForm, this.roundsForm);
      return;
    }

    const request = this.machineService.postAssignMachineToToken({
      application: "offline",
      count: Number(this.countValue()),
      machineid: 0,
      resolver: "",
      rounds: Number(this.roundsValue()),
      serial: this.data.tokenSerial
    });
    request.subscribe({
      next: () => {
        this.machineService.tokenApplicationResource.reload();
      },
      error: () => {
        // MachineService has already shown the error.
      }
    });
    this.dialogRef.close(true);
  }
}
