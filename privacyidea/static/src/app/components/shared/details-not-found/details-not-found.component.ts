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
import { AfterViewInit, Component, ElementRef, inject, input } from "@angular/core";
import { LiveAnnouncer } from "@angular/cdk/a11y";
import { MatIcon } from "@angular/material/icon";

/**
 * The notice a details page shows when its token or container does not exist or is not visible, laid out like the
 * empty state of a table: a short heading and the explaining sentence below it.
 * The sentence is projected by the caller so that it keeps its own i18n id. Both are announced to screen readers
 * through the LiveAnnouncer (whose live region lives permanently in the DOM) once the notice is shown, because a
 * `role="status"` element inserted together with its text is not announced reliably.
 * Place it in the page's box; it fills the space there.
 */
@Component({
  selector: "app-details-not-found",
  templateUrl: "./details-not-found.component.html",
  styleUrl: "./details-not-found.component.scss",
  imports: [MatIcon]
})
export class DetailsNotFoundComponent implements AfterViewInit {
  readonly heading = input.required<string>();

  private readonly liveAnnouncer = inject(LiveAnnouncer);
  private readonly message = inject<ElementRef<HTMLElement>>(ElementRef);

  ngAfterViewInit(): void {
    const hint = this.message.nativeElement.querySelector(".details-not-found-hint")?.textContent?.trim();
    // The period makes screen readers pause between the heading and the sentence
    const text = [this.heading().trim(), hint].filter(Boolean).join(". ");
    if (text) {
      void this.liveAnnouncer.announce(text, "polite");
    }
  }
}
