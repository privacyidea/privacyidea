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
import { Component, computed, inject, output } from "@angular/core";
import { MatIconButton } from "@angular/material/button";
import { MatIcon } from "@angular/material/icon";
import { DetailsCardComponent } from "@components/shared/details-shared/details-card/details-card.component";
import {
  SimpleConfirmationDialogComponent
} from "@components/shared/dialog/confirmation-dialog/confirmation-dialog.component";
import { AuthService, AuthServiceInterface } from "@services/auth/auth.service";
import { ContentService, ContentServiceInterface } from "@services/content/content.service";
import { DialogService, DialogServiceInterface } from "@services/dialog/dialog.service";
import {
  MachineService,
  MachineServiceInterface,
  TokenApplication,
  TokenApplications
} from "@services/machine/machine.service";

@Component({
  selector: "app-token-details-machine",
  standalone: true,
  imports: [MatIconButton, MatIcon, DetailsCardComponent],
  templateUrl: "./token-details-machine.component.html",
  styleUrl: "./token-details-machine.component.scss"
})
export class TokenDetailsMachineComponent {
  private static readonly hiddenKeys = new Set(["serial", "application", "type", "id"]);

  private machineService: MachineServiceInterface = inject(MachineService);
  private contentService: ContentServiceInterface = inject(ContentService);
  private readonly authService: AuthServiceInterface = inject(AuthService);
  private readonly dialogService: DialogServiceInterface = inject(DialogService);

  protected readonly offlineTitle = $localize`:@@token.offlineParameter:Offline Parameter`;
  protected readonly offlineDeleteLabel = $localize`:@@token.deleteOfflineParameter:Delete Offline Parameter`;
  protected readonly sshTitle = $localize`:@@token.sshKeyAssignment:SSH Key Assignment`;
  protected readonly sshDeleteLabel = $localize`:@@token.deleteSshKeyAssignment:Delete SSH Key Assignment`;

  // The server removes an assignment only with this right, like the offline and machine actions of the page header.
  protected readonly canDelete = computed(() => this.authService.actionAllowed("manage_machine_tokens"));

  // After a deletion the card is gone, so the page decides where the focus goes.
  readonly removed = output<void>();

  machineData = computed<TokenApplications>(() => this.machineService.tokenApplications() || []);

  visibleEntries(machine: TokenApplication): [string, string][] {
    const out: [string, string][] = [];
    for (const [key, value] of Object.entries(machine)) {
      if (TokenDetailsMachineComponent.hiddenKeys.has(key)) continue;
      if (key === "options" && value && typeof value === "object") {
        for (const [optKey, optValue] of Object.entries(value as Record<string, string>)) {
          if (optValue !== null && optValue !== undefined && optValue !== "") {
            out.push([optKey, String(optValue)]);
          }
        }
      } else if (value !== null && value !== undefined && value !== "") {
        out.push([key, String(value)]);
      }
    }
    return out;
  }

  protected confirmUnassign(machine: TokenApplication): void {
    const ssh = machine.application === "ssh";
    this.dialogService
      .openDialog({
        component: SimpleConfirmationDialogComponent,
        data: {
          title: ssh ? this.sshDeleteLabel : this.offlineDeleteLabel,
          message: ssh
            ? $localize`:@@token.deleteSshKeyAssignmentMessage:The machine then no longer receives this SSH key from privacyIDEA.`
            : $localize`:@@token.deleteOfflineParameterMessage:privacyIDEA no longer provides offline values for this token. Values a machine has already stored stay usable there until the machine asks privacyIDEA for new ones.`,
          items: [],
          itemType: "",
          confirmAction: { label: $localize`:@@common.delete:Delete`, value: true, type: "destruct" }
        }
      })
      .afterClosed()
      .subscribe((confirmed) => {
        if (confirmed) {
          this.unassignMachine(machine.id, machine.application);
        }
      });
  }

  unassignMachine(mtid: number, application: string): void {
    this.machineService
      .deleteAssignMachineToToken({
        serial: this.contentService.tokenSerial(),
        application: application,
        mtid: mtid.toString()
      })
      .subscribe({
        next: () => {
          this.machineService.tokenApplicationResource.reload();
          this.removed.emit();
        }
      });
  }
}
