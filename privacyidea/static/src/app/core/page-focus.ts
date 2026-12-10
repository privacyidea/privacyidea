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

import { afterNextRender, EnvironmentInjector, inject, Injectable } from "@angular/core";
import { DOCUMENT } from "@angular/common";
import { NavigationEnd, Router } from "@angular/router";
import { MatDialog, MatDialogState } from "@angular/material/dialog";
import { filter } from "rxjs";

/**
 * Moves focus to the page heading when the router lands on another page, so keyboard and screen reader users start at
 * the top of the new content instead of on the control that triggered the navigation (which has often been removed).
 * A navigation that keeps the path (a query parameter, a sort, a filter) leaves focus where it is, and so does the
 * first navigation after load. While a dialog is open, focus stays in the dialog, which manages its own focus. A dialog
 * that is closing (it stays in `openDialogs` until its exit animation ends) does not count: when it navigates as it
 * closes, the heading takes focus, and the dialog then leaves focus there instead of returning it to its trigger.
 */
@Injectable({ providedIn: "root" })
export class PageFocusService {
  private readonly router = inject(Router);
  private readonly document = inject(DOCUMENT);
  private readonly injector = inject(EnvironmentInjector);
  private readonly dialog = inject(MatDialog);
  private path: string | null = null;

  constructor() {
    this.router.events
      .pipe(filter((event): event is NavigationEnd => event instanceof NavigationEnd))
      .subscribe((event) => {
        const path = event.urlAfterRedirects.split(/[?#]/)[0];
        const previous = this.path;
        this.path = path;
        if (previous !== null && previous !== path) {
          // The heading text is bound to a signal that the page title strategy has just set; the render pass that
          // writes it is the one this callback follows.
          afterNextRender(() => this.focusHeading(), { injector: this.injector });
        }
      });
  }

  // The heading is focusable by script only (tabindex -1), so it never joins the tab order. It is visually hidden and
  // out of the scroll flow, so focusing it does not move the page or place it under the sticky toolbar.
  private focusHeading(): void {
    if (this.dialog.openDialogs.some((ref) => ref.getState() === MatDialogState.OPEN)) return;
    const heading = this.document.querySelector<HTMLElement>("h1");
    if (!heading) return;
    heading.setAttribute("tabindex", "-1");
    heading.focus({ preventScroll: true });
  }
}
