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
import { ChangeDetectionStrategy, Component, inject } from "@angular/core";
import { MatIconButton } from "@angular/material/button";
import { MatIcon } from "@angular/material/icon";
import { MAT_SNACK_BAR_DATA, MatSnackBarActions, MatSnackBarLabel, MatSnackBarRef } from "@angular/material/snack-bar";

export interface NotificationSnackbarData {
  message: string;
}

/**
 * The content of a notification: the message and an icon button that closes it. The icon button takes an
 * accessible name, which the text action of the built-in snackbar cannot.
 */
@Component({
  selector: "app-notification-snackbar",
  standalone: true,
  imports: [MatIcon, MatIconButton, MatSnackBarActions, MatSnackBarLabel],
  templateUrl: "./notification-snackbar.component.html",
  styleUrl: "./notification-snackbar.component.scss",
  changeDetection: ChangeDetectionStrategy.OnPush
})
export class NotificationSnackbarComponent {
  protected readonly data = inject<NotificationSnackbarData>(MAT_SNACK_BAR_DATA);
  private readonly snackBarRef = inject<MatSnackBarRef<NotificationSnackbarComponent>>(MatSnackBarRef);
  protected readonly closeLabel = $localize`:@@common.close:Close`;

  protected close(): void {
    this.snackBarRef.dismissWithAction();
  }
}
