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

import { Component, inject } from "@angular/core";
import { PageTitleStrategy } from "@core/page-title";

/**
 * The visually hidden `<h1>` that names the current page for assistive technology. It belongs inside the page's
 * `<main>` landmark so that a screen reader user who jumps to the main content lands on the page's name. A page whose
 * route carries `ownHeading` names itself with a visible h1, so this one is left out there.
 */
@Component({
  selector: "app-page-heading",
  standalone: true,
  template: `
    @if (!pageTitle.pageHasOwnHeading()) {
      <h1 class="visually-hidden">{{ pageTitle.heading() }}</h1>
    }
  `,
  // The host adds no box, so it takes no part in the flex layout of the content area it sits in.
  styles: `
    :host {
      display: contents;
    }
  `
})
export class PageHeadingComponent {
  protected readonly pageTitle = inject(PageTitleStrategy);
}
