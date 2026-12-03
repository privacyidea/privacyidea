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

import { Component } from "@angular/core";
import { AbstractDialogComponent } from "@components/shared/dialog/abstract-dialog/abstract-dialog.component";
import { DialogWrapperComponent } from "@components/shared/dialog/dialog-wrapper/dialog-wrapper.component";
import { DialogAction } from "@models/dialog";

@Component({
  selector: "app-simple-confirmation-dialog",
  imports: [DialogWrapperComponent],
  templateUrl: "./confirmation-dialog.component.html",
  styleUrl: "./confirmation-dialog.component.scss"
})

/**
 * Dialog component used for simple confirmations.
 * * It extends AbstractDialogComponent and requires 'SimpleConfirmationDialogData'
 * which includes a title, a confirm action (required), an optional cancel action,
 * and details about the items being affected.
 * * @see SimpleConfirmationDialogData for required input structure.
 */
export class SimpleConfirmationDialogComponent extends AbstractDialogComponent<SimpleConfirmationDialogData, boolean> {
  actions: DialogAction<boolean>[] = [{ ...this.data.confirmAction, primary: this.data.confirmAction.primary ?? true }];
  onAction(value: boolean): void {
    this.close(value);
  }

  protected asLeadItem(item: ConfirmationItem): LeadConfirmationItem | null {
    return typeof item === "string" ? null : item;
  }
}

// An item that starts with a bold lead, e.g. the unique ID of an item that is otherwise described by its values.
export interface LeadConfirmationItem {
  lead: string;
  text: string;
}

export type ConfirmationItem = string | LeadConfirmationItem;

export interface SimpleConfirmationDialogData {
  title: string;
  confirmAction: DialogAction<true>;
  items: ConfirmationItem[];
  itemType: string;
  // Optional explicit confirmation text; when set, it replaces the auto-generated "...all selected (N) <itemType>s?"
  // sentence and item list, for bulk/condition-based actions where listing individual items would be misleading (e.g.
  // purging all expired records).
  message?: string;
}
