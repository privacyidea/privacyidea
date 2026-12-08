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
import { afterEveryRender, Directive, ElementRef, inject, OnDestroy, OnInit } from "@angular/core";

const ROW_SELECTOR = "tbody > tr[mat-row]:not(.example-detail-row)";
const FOCUSABLE_SELECTOR = "a[href], button:not([disabled]), [tabindex='0']";
// A removal is confirmed in a dialog and then reloaded from the server; a remembered row older than this is stale.
const REMEMBER_MS = 30_000;

/**
 * Keeps keyboard focus in a table when the control that had it is removed together with its row,
 * for example after a row's delete button reloads the list. The focus moves to the first control of
 * the row that took the removed row's place, or of the last row when the removed row was the last one.
 *
 * It remembers the row of the control the user last activated in the table. Focus is only moved when
 * the focus is lost after a render and the remembered row is no longer in the document, so a click
 * that removes nothing, a cancelled dialog or a reload that keeps the focused control (trackBy) never
 * moves it.
 */
@Directive({
  selector: "table[appFocusAfterRowRemoval]",
  standalone: true
})
export class FocusAfterRowRemovalDirective implements OnInit, OnDestroy {
  private readonly table: HTMLElement = inject(ElementRef<HTMLElement>).nativeElement;
  private rowIndex: number | null = null;
  private rememberedRow: HTMLElement | null = null;
  private rememberedAt = 0;

  private readonly onClick = (event: Event): void => {
    // Clicks outside of the table (the confirmation dialog, the paginator) keep the remembered row.
    const row = (event.target as HTMLElement | null)?.closest<HTMLElement>("tr[mat-row]");
    if (!row || !this.table.contains(row)) {
      return;
    }
    const index = this.rows().indexOf(row);
    this.rowIndex = index < 0 ? null : index;
    this.rememberedRow = index < 0 ? null : row;
    this.rememberedAt = Date.now();
  };

  constructor() {
    afterEveryRender(() => this.restoreFocus());
  }

  ngOnInit(): void {
    document.addEventListener("click", this.onClick, true);
  }

  ngOnDestroy(): void {
    document.removeEventListener("click", this.onClick, true);
  }

  private rows(): HTMLElement[] {
    return Array.from(this.table.querySelectorAll<HTMLElement>(ROW_SELECTOR));
  }

  private restoreFocus(): void {
    const index = this.rowIndex;
    const active = document.activeElement;
    if (
      index === null ||
      this.rememberedRow?.isConnected ||
      Date.now() - this.rememberedAt > REMEMBER_MS ||
      (active && active !== document.body && active.isConnected)
    ) {
      return;
    }
    this.rowIndex = null;
    this.rememberedRow = null;
    const rows = this.rows();
    if (rows.length === 0) {
      return;
    }
    rows[Math.min(index, rows.length - 1)].querySelector<HTMLElement>(FOCUSABLE_SELECTOR)?.focus();
  }
}
