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
import { Component, computed, input } from "@angular/core";
import { MatIconButton } from "@angular/material/button";
import { MatIcon } from "@angular/material/icon";
import { MatTooltip } from "@angular/material/tooltip";
import { TooltipAriaLabelDirective } from "@components/shared/directives/tooltip-aria-label.directive";

/**
 * A muted info icon that reveals a longer explanation in a tooltip on hover/focus,
 * so extra guidance is available on demand without cluttering the layout. Place it
 * next to a field (e.g. as a `matSuffix`) or a section heading. A click on the icon
 * stays inside it, so the form field around it does not open its select or focus its input.
 */
@Component({
  selector: "app-info-hint",
  templateUrl: "./info-hint.component.html",
  styleUrls: ["./info-hint.component.scss"],
  imports: [TooltipAriaLabelDirective, MatIcon, MatIconButton, MatTooltip],
  host: { "(click)": "$event.stopPropagation()" }
})
export class InfoHintComponent {
  readonly text = input.required<string>();
  /** The label of the field the hint explains, used to give the button a distinct name. */
  readonly fieldLabel = input<string>("");
  readonly ariaLabel = input<string>("");

  protected readonly name = computed(
    () =>
      this.ariaLabel() ||
      (this.fieldLabel()
        ? $localize`:@@common.moreInformationAbout:More information: ${this.fieldLabel()}:FIELD:`
        : $localize`:@@common.moreInformation:More information`)
  );
}
