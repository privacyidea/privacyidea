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

interface RememberedRow {
  row: HTMLElement;
  index: number;
  otherRows: HTMLElement[];
  at: number;
}

/**
 * Keeps keyboard focus in a table when the control that had it is removed together with its row,
 * for example after a row's delete button reloads the list. The focus moves to the first control of
 * the row that took the removed row's place, or of the last row when the removed row was the last one. A row
 * without a control passes the focus on to the next following row that has one, else to the nearest preceding one,
 * or to the table when no row has one.
 *
 * It remembers the row of the control the user last activated in the table and the other rows shown
 * then. The table's trackBy keeps a row's element across reloads and new data sources, so a row
 * element that left the document is a row that is no longer shown. Focus is only moved when the
 * focus is lost after a render, the remembered row is gone and at least one of the other rows is
 * still shown. When the removed row was the only one shown, the table itself takes the focus. A
 * click that removes nothing, a cancelled dialog or a reload that keeps the row never moves the
 * focus, and neither does a page, filter or sort change that replaces all of the rows.
 */
@Directive({
  selector: "table[appFocusAfterRowRemoval]",
  standalone: true
})
export class FocusAfterRowRemovalDirective implements OnInit, OnDestroy {
  private readonly table: HTMLElement = inject(ElementRef<HTMLElement>).nativeElement;
  private remembered: RememberedRow | null = null;

  private readonly onClick = (event: Event): void => {
    // Clicks outside of the table (the confirmation dialog, the paginator) keep the remembered row.
    const row = (event.target as HTMLElement | null)?.closest<HTMLElement>("tr[mat-row]");
    if (!row || !this.table.contains(row)) {
      return;
    }
    const rows = this.rows();
    const index = rows.indexOf(row);
    this.remembered =
      index < 0 ? null : { row, index, otherRows: rows.filter((other) => other !== row), at: Date.now() };
  };

  constructor() {
    afterEveryRender(() => this.restoreFocus());
  }

  ngOnInit(): void {
    // The table itself takes the focus when its last row is removed; it is not in the tab order.
    if (!this.table.hasAttribute("tabindex")) {
      this.table.setAttribute("tabindex", "-1");
    }
    document.addEventListener("click", this.onClick, true);
  }

  ngOnDestroy(): void {
    document.removeEventListener("click", this.onClick, true);
    this.remembered = null;
  }

  private rows(): HTMLElement[] {
    return Array.from(this.table.querySelectorAll<HTMLElement>(ROW_SELECTOR));
  }

  private restoreFocus(): void {
    const remembered = this.remembered;
    const active = document.activeElement;
    if (
      !remembered ||
      remembered.row.isConnected ||
      Date.now() - remembered.at > REMEMBER_MS ||
      (active && active !== document.body && active.isConnected)
    ) {
      return;
    }
    this.remembered = null;
    const rows = this.rows();
    // The removed row was the only one shown and no row is left: the table keeps the focus.
    if (remembered.otherRows.length === 0 && rows.length === 0) {
      this.table.focus();
      return;
    }
    // No row of the remembered render is left: a page, filter or sort change replaced the rows.
    if (!remembered.otherRows.some((other) => this.table.contains(other))) {
      return;
    }
    // A row can render only text (the missing token rows of a container); the focus then moves on to the
    // nearest following row with a control, then the nearest preceding one, and else to the table.
    const target = Math.min(remembered.index, rows.length - 1);
    const candidates = [...rows.slice(target), ...rows.slice(0, target).reverse()];
    for (const row of candidates) {
      const control = row.querySelector<HTMLElement>(FOCUSABLE_SELECTOR);
      if (control) {
        control.focus();
        return;
      }
    }
    this.table.focus();
  }
}
