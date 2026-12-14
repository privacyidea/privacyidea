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
import { afterNextRender, Component, DestroyRef, ElementRef, inject, input, signal, viewChild } from "@angular/core";
import { MatIcon } from "@angular/material/icon";

@Component({
  selector: "app-details-card",
  standalone: true,
  imports: [MatIcon],
  templateUrl: "./details-card.component.html",
  styleUrl: "./details-card.component.scss"
})
export class DetailsCardComponent {
  private static nextId = 0;

  readonly title = input<string>("");
  readonly collapsible = input(false);
  readonly collapseLocked = input(false);
  readonly expanded = signal(false);
  protected readonly bodyId = `details-card-body-${DetailsCardComponent.nextId++}`;
  private readonly host: HTMLElement = inject<ElementRef<HTMLElement>>(ElementRef).nativeElement;
  private readonly actions = viewChild.required<ElementRef<HTMLElement>>("actions");
  // Whether the focus was in this card when it was last anywhere on the page.
  private focusWasInside = false;

  constructor() {
    this.host.addEventListener("focusin", () => (this.focusWasInside = true));
    this.host.addEventListener("focusout", (event: FocusEvent) => {
      const next = event.relatedTarget as Node | null;
      if (next) {
        this.focusWasInside = this.host.contains(next);
        return;
      }
      // Without a next element the user left the focus on the page, unless the focused element was removed.
      const left = event.target as HTMLElement;
      queueMicrotask(() => {
        if (left.isConnected) {
          this.focusWasInside = false;
        }
      });
    });
    const destroyRef = inject(DestroyRef);
    // Focusing or clicking elsewhere ends the wait for a restore, even when the focus had already fallen to the page.
    const leaveCard = (event: Event) => {
      if (!this.host.contains(event.target as Node)) {
        this.focusWasInside = false;
      }
    };
    document.addEventListener("focusin", leaveCard);
    document.addEventListener("pointerdown", leaveCard);
    destroyRef.onDestroy(() => {
      document.removeEventListener("focusin", leaveCard);
      document.removeEventListener("pointerdown", leaveCard);
    });
    afterNextRender(() => {
      // Only added and removed actions; attribute changes also come from a blur (FocusMonitor's cdk-focused classes),
      // and reacting to those would pull the focus back to the first action on every Tab.
      const observer = new MutationObserver(() => this.keepFocusInCard());
      observer.observe(this.actions().nativeElement, { childList: true, subtree: true });
      destroyRef.onDestroy(() => observer.disconnect());
    });
  }

  // Ending an edit removes the focused field or button and swaps the header actions; the browser then drops the focus
  // to the page. It goes to the first header action instead, for example Edit after Cancel, or, when the header has
  // none, to the first button or link of the body, for example Assign User after Unassign. A destructive action marked
  // with data-no-focus-restore never gets the focus this way, so that one more key press does not trigger it: after an
  // assignment the focus goes to the user name, not to Unassign User.
  private keepFocusInCard(): void {
    const active = document.activeElement;
    if (!this.focusWasInside || (active && active !== document.body)) {
      return;
    }
    const restorable = ":not([disabled]):not([data-no-focus-restore])";
    const target =
      this.actions().nativeElement.querySelector<HTMLElement>(`button${restorable}`) ??
      this.host.querySelector<HTMLElement>(
        [`button${restorable}`, `a[href]${restorable}`, `[role="button"][tabindex="0"]${restorable}`]
          .map((selector) => `.details-card-body ${selector}`)
          .join(", ")
      );
    // Without a target yet, for example while the reloaded content is still missing, the next change tries again.
    if (target) {
      this.focusWasInside = false;
      target.focus();
    }
  }

  protected toggleExpanded(): void {
    if (this.collapseLocked()) {
      return;
    }
    this.expanded.set(!this.expanded());
  }
}
