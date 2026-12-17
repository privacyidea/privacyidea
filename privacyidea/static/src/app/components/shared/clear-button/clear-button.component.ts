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
import { Component, computed, input, output } from "@angular/core";
import { MatIconButton } from "@angular/material/button";
import { MatIcon } from "@angular/material/icon";
import { MatTooltip } from "@angular/material/tooltip";
import { TooltipAriaLabelDirective } from "@components/shared/directives/tooltip-aria-label.directive";

@Component({
  selector: "app-clear-button",
  templateUrl: "./clear-button.component.html",
  imports: [TooltipAriaLabelDirective, MatIcon, MatIconButton, MatTooltip],
  styleUrls: ["./clear-button.component.scss"]
})
export class ClearButtonComponent {
  toolTipText = input<string>();
  disabled = input<boolean>(false);
  accessibleName = computed(() => this.toolTipText() || $localize`:@@common.clearInput:Clear Input`);
  clearButtonClick = output<MouseEvent>();

  clearInput(event: MouseEvent): void {
    if (this.disabled()) {
      return;
    }
    this.clearButtonClick.emit(event);
  }
}
