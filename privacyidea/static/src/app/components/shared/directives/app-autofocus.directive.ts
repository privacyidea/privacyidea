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
import { AfterViewInit, Directive, ElementRef, inject } from "@angular/core";

@Directive({
  selector: "[appAutofocus]",
  standalone: true
})
export class AutofocusDirective implements AfterViewInit {
  private readonly el = inject(ElementRef<HTMLElement>);

  ngAfterViewInit(): void {
    queueMicrotask(() => {
      const host: HTMLElement = this.el.nativeElement;
      // A mat-select takes the focus on its host element, which carries the tabindex; its trigger cannot be focused.
      const hostFocusable =
        host instanceof HTMLInputElement ||
        host instanceof HTMLTextAreaElement ||
        host instanceof HTMLSelectElement ||
        (host.hasAttribute("tabindex") && host.tabIndex >= 0);
      const focusable = hostFocusable
        ? host
        : (host.querySelector("input, textarea, [matInput], mat-select") as HTMLElement | null);
      focusable?.focus();
    });
  }
}
