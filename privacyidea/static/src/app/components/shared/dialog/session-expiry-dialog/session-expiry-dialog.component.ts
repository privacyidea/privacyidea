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
import { DatePipe } from "@angular/common";
import { Component, computed, Signal } from "@angular/core";
import { AbstractDialogComponent } from "@components/shared/dialog/abstract-dialog/abstract-dialog.component";
import { DialogWrapperComponent } from "@components/shared/dialog/dialog-wrapper/dialog-wrapper.component";
import { DialogAction } from "@models/dialog";

/** Id of the message that describes the dialog, handed to MatDialog as ariaDescribedBy. */
export const SESSION_EXPIRY_MESSAGE_ID = "session-expiry-message";

export interface SessionExpiryDialogData {
  remainingTime: Signal<number | undefined>;
  // Whether user activity extends the session; false when the absolute session limit ends it.
  extendable: boolean;
  endsAt: Date;
}

/** true when the user chose to stay signed in. */
export type SessionExpiryDialogResult = boolean;

@Component({
  selector: "app-session-expiry-dialog",
  imports: [DialogWrapperComponent, DatePipe],
  templateUrl: "./session-expiry-dialog.component.html",
  styleUrl: "./session-expiry-dialog.component.scss"
})
export class SessionExpiryDialogComponent extends AbstractDialogComponent<
  SessionExpiryDialogData,
  SessionExpiryDialogResult
> {
  protected readonly messageId = SESSION_EXPIRY_MESSAGE_ID;
  protected readonly title = $localize`:@@session.aboutToEnd:Your session is about to end`;
  protected readonly remaining = computed(() => Math.max(0, this.data.remainingTime() ?? 0));
  protected readonly actions: DialogAction<SessionExpiryDialogResult>[] = this.data.extendable
    ? [{ type: "confirm", label: $localize`:@@session.staySignedIn:Stay signed in`, value: true, primary: true }]
    : [{ type: "confirm", label: $localize`:@@common.ok:OK`, value: false, primary: true }];

  protected onAction(staySignedIn: SessionExpiryDialogResult): void {
    this.close(staySignedIn);
  }
}
