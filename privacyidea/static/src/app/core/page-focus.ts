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
  private static readonly HEADING_WAIT_MS = 10000;
  private readonly router = inject(Router);
  private readonly document = inject(DOCUMENT);
  private readonly injector = inject(EnvironmentInjector);
  private readonly dialog = inject(MatDialog);
  private path: string | null = null;
  private stopWaiting: (() => void) | null = null;

  constructor() {
    this.router.events
      .pipe(filter((event): event is NavigationEnd => event instanceof NavigationEnd))
      .subscribe((event) => {
        const path = event.urlAfterRedirects.split(/[?#]/)[0];
        const previous = this.path;
        this.path = path;
        this.stopWaiting?.();
        if (previous !== null && previous !== path) {
          // The heading text is bound to a signal that the page title strategy has just set; the render pass that
          // writes it is the one this callback follows.
          afterNextRender(() => this.focusHeading(), { injector: this.injector });
        }
      });
  }

  // The heading is focusable by script only (tabindex -1), so it never joins the tab order. The shell's hidden
  // heading is out of the scroll flow and a page's own heading sits at its top, so focusing either does not scroll
  // the page.
  private focusHeading(): void {
    if (this.dialogOpen()) return;
    const heading = this.document.querySelector<HTMLElement>("h1");
    if (heading) {
      this.focus(heading);
    } else {
      this.waitForHeading();
    }
  }

  // A page that names itself with its own heading renders it once its record has loaded. The heading takes focus when
  // it appears, unless focus has moved since the navigation.
  private waitForHeading(): void {
    const focusedBefore = this.document.activeElement;
    const observer = new MutationObserver(() => {
      const heading = this.document.querySelector<HTMLElement>("h1");
      if (!heading) return;
      stop();
      if (this.document.activeElement === focusedBefore && !this.dialogOpen()) this.focus(heading);
    });
    const timeout = setTimeout(() => stop(), PageFocusService.HEADING_WAIT_MS);
    const stop = () => {
      observer.disconnect();
      clearTimeout(timeout);
      this.stopWaiting = null;
    };
    this.stopWaiting = stop;
    observer.observe(this.document.body, { childList: true, subtree: true });
  }

  private focus(heading: HTMLElement): void {
    heading.setAttribute("tabindex", "-1");
    heading.focus({ preventScroll: true });
  }

  private dialogOpen(): boolean {
    return this.dialog.openDialogs.some((ref) => ref.getState() === MatDialogState.OPEN);
  }
}
