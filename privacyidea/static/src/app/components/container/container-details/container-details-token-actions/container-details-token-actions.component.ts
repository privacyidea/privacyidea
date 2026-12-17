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
import { MatButton } from "@angular/material/button";
import { MatDivider } from "@angular/material/divider";
import { MatIcon } from "@angular/material/icon";
import { MatMenuModule } from "@angular/material/menu";
import { MatTableDataSource } from "@angular/material/table";
import { SimpleConfirmationDialogComponent } from "@components/shared/dialog/confirmation-dialog/confirmation-dialog.component";
import { AuthService, AuthServiceInterface } from "@services/auth/auth.service";
import {
  ContainerDetailToken,
  ContainerService,
  ContainerServiceInterface
} from "@services/container/container.service";
import { DialogService, DialogServiceInterface } from "@services/dialog/dialog.service";
import { StateAnnouncerService } from "@services/state-announcer/state-announcer.service";
import { TokenService, TokenServiceInterface } from "@services/token/token.service";

@Component({
  selector: "app-container-details-token-actions",
  templateUrl: "./container-details-token-actions.component.html",
  imports: [MatIcon, MatButton, MatDivider, MatMenuModule]
})
export class ContainerDetailsTokenActionsComponent {
  protected readonly authService: AuthServiceInterface = inject(AuthService);
  protected readonly containerService: ContainerServiceInterface = inject(ContainerService);
  protected readonly tokenService: TokenServiceInterface = inject(TokenService);
  protected readonly dialogService: DialogServiceInterface = inject(DialogService);
  private readonly stateAnnouncer = inject(StateAnnouncerService);

  containerSerial = input.required<string>();
  user = input.required<{
    user_realm: string;
    user_name: string;
    user_resolver: string;
    user_id: string;
  }>();
  tokenData = input.required<MatTableDataSource<ContainerDetailToken>>();

  isAssignableToAllToken = computed<boolean>(() => {
    const assignedUser = this.user();
    if (assignedUser.user_name === "") {
      return false;
    }
    const tokens = this.tokenData().data;
    return tokens.some((token) => token.username === "" || !token.username);
  });

  isUnassignableFromAllToken = computed<boolean>(() => {
    const tokens = this.tokenData().data;
    return tokens.some((token) => token.username && token.username !== "");
  });

  anyActiveTokens = computed(() => this.tokenData().data.some((token) => token.active));
  anyDisabledTokens = computed(() => this.tokenData().data.some((token) => token.active === false));
  unassignFromAllToken() {
    const tokenToUnassign = this.tokenData().data.filter((token) => token.username !== "");
    if (tokenToUnassign.length === 0) {
      return;
    }
    const tokenSerials = tokenToUnassign.map((token) => token.serial);
    this.dialogService
      .openDialog({
        component: SimpleConfirmationDialogComponent,
        data: {
          title: $localize`:@@container.unassignUserFrom:Unassign User from All Tokens`,
          items: tokenSerials,
          itemType: "token",
          confirmAction: { label: $localize`:@@common.unassign:Unassign`, value: true, type: "destruct" }
        }
      })
      .afterClosed()
      .subscribe({
        next: (result) => {
          if (result) {
            this.tokenService.unassignUserFromAll(tokenSerials).subscribe({
              next: () => {
                this.containerService.containerDetailsResource.reload();
              },
              error: (error) => {
                console.error("Error unassigning user from token:", error);
              }
            });
          }
        }
      });
  }

  assignToAllToken() {
    const username = this.user().user_name;
    const realm = this.user().user_realm;
    const tokensToAssign = this.tokenData().data.filter((token) => {
      return token.username !== username;
    });
    if (tokensToAssign.length === 0) {
      return;
    }
    const tokensAssignedToOtherUser = tokensToAssign.filter((token) => token.username !== "");
    const tokenSerialsAssignedToOtherUser = tokensAssignedToOtherUser.map((token) => token.serial);
    this.tokenService.unassignUserFromAll(tokenSerialsAssignedToOtherUser).subscribe({
      next: () => {
        const tokenSerialsToAssign = tokensToAssign.map((token) => token.serial);
        this.tokenService
          .assignUserToAll({
            tokenSerials: tokenSerialsToAssign,
            username: username,
            realm: realm
          })
          .subscribe({
            next: () => this.containerService.containerDetailsResource.reload(),
            error: (error) => console.error("Error assigning user to all tokens:", error)
          });
      }
    });
  }

  toggleAll(action: "activate" | "deactivate") {
    this.containerService.toggleAll(action).subscribe({
      next: (responses) => {
        this.containerService.containerDetailsResource.reload();
        // A success only updates the status cells, so the number of changed tokens is announced to screen
        // readers. A revoked token is skipped and answered with null.
        const changed = responses?.filter((response) => response !== null).length ?? 0;
        if (changed > 0) {
          this.stateAnnouncer.tokensActiveChanged(changed, action === "activate");
        }
      }
    });
  }

  removeAll() {
    const serialList = this.tokenData()
      .data.map((token) => token.serial)
      .join(",");
    this.dialogService
      .openDialog({
        component: SimpleConfirmationDialogComponent,
        data: {
          items: serialList.split(","),
          title: $localize`:@@container.removeToken:Remove Token`,
          itemType: "token",
          confirmAction: { label: $localize`:@@container.remove:Remove`, value: true, type: "destruct" }
        }
      })
      .afterClosed()
      .subscribe({
        next: (result) => {
          if (result) {
            this.containerService.removeAll(this.containerSerial()).subscribe({
              next: () => {
                this.containerService.containerDetailsResource.reload();
              }
            });
          }
        }
      });
  }

  deleteAllTokens() {
    const serialList = this.tokenData().data.map((token) => token.serial);
    this.tokenService.bulkDeleteWithConfirmDialog(serialList, () =>
      this.containerService.containerDetailsResource.reload()
    );
  }
}
