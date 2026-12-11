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
import { Component, input } from "@angular/core";

@Component({
  selector: "app-detail-field-row",
  exportAs: "appDetailFieldRow",
  standalone: true,
  host: {
    "[class.detail-field--editing]": "isEditing()"
  },
  templateUrl: "./detail-field-row.component.html",
  styleUrl: "./detail-field-row.component.scss"
})
export class DetailFieldRowComponent {
  private static nextId = 0;

  /** Unique id of the visible label element; controls inside the row reference it via aria-labelledby. */
  readonly labelId = `detail-field-label-${DetailFieldRowComponent.nextId++}`;
  readonly label = input.required<string>();
  readonly isEditing = input(false);
}
