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

import { A11yModule } from "@angular/cdk/a11y";
import { CommonModule } from "@angular/common";
import { Component, inject, input, OnInit, output } from "@angular/core";
import { MatButton } from "@angular/material/button";
import { MatDialogModule, MatDialogRef } from "@angular/material/dialog";
import { MatIcon, MatIconModule } from "@angular/material/icon";
import { MatTooltipModule } from "@angular/material/tooltip";
import { DialogAction } from "@models/dialog";
import { assert } from "@utils/assert";

@Component({
  selector: "app-dialog-wrapper",
  templateUrl: "./dialog-wrapper.component.html",
  standalone: true,
  imports: [CommonModule, MatDialogModule, MatIconModule, MatButton, MatIcon, MatTooltipModule, A11yModule],
  styleUrls: ["./dialog-wrapper.component.scss"]
})
export class DialogWrapperComponent<R = unknown> implements OnInit {
  private readonly dialogRef = inject(MatDialogRef);

  title = input.required<string>();
  icon = input<string>();
  // Width tier, see --dialog-width-* in styles.scss. Default holds ~65 characters of prose.
  width = input<"s" | "m" | "l" | "xl">("m");
  // Header and footer stay in place, only the body scrolls.
  scrollBody = input<boolean>(false);
  // Keeps width and height while the content changes, see the enrollment dialog. Implies scrollBody.
  fixedSize = input<boolean>(false);
  // Keeps its width while the content changes, but takes the height of its content.
  fixedWidth = input<boolean>(false);
  // The body does not scroll itself but hands its height to the content, which places its own scroll region in it,
  // e.g. a table whose header stays while its rows scroll. Needs a height from fixedSize.
  fillBody = input<boolean>(false);
  showCloseButton = input<boolean>(true);
  // Empty by default so the template falls back to the translated <div i18n>Cancel</div>.
  // A hardcoded "Cancel" here would bypass i18n and always render in English.
  cancelButtonLabel = input<string>("");
  cancelButtonPrimary = input<boolean>(false);
  cancelButtonDisabled = input<boolean>(false);
  cancelButtonTooltip = input<string>("");
  handleCloseExternally = input<boolean>(false);
  actions = input<DialogAction<R>[]>([]);
  actionTriggered = output<R>();
  wrapperClose = output<void>();

  onActionClick(action: DialogAction<R>): void {
    this.actionTriggered.emit(action.value);
  }

  onCancelClick(): void {
    // The disabled cancel button stays focusable so its tooltip can be read, so it still receives clicks.
    if (this.cancelButtonDisabled()) {
      return;
    }
    if (this.handleCloseExternally()) {
      // Emit the close event and let the parent handle it
      this.wrapperClose.emit();
    } else {
      // Close the dialog directly (default behavior)
      this.dialogRef.close();
    }
  }

  ngOnInit() {
    assert(
      this.actions().length !== 0 || this.showCloseButton(),
      "Dialog must have at least one action or a close button."
    );
  }
}
