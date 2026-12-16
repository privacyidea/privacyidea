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
import { Component, input, OnChanges, SimpleChanges, viewChild } from "@angular/core";
import { MatIconModule } from "@angular/material/icon";
import { MatMenuModule, MatMenuTrigger } from "@angular/material/menu";
import { OverflowNavItem } from "@components/shared/directives/overflow-nav/overflow-nav.directive";

let nextTriggerId = 0;

// The More button and menu of an appOverflowNav host: a Material menu over the originals the directive hid. The
// host places it as a direct child marked data-overflow-more and passes the directive's hiddenItems() in.
@Component({
  selector: "app-overflow-more-menu",
  standalone: true,
  imports: [MatIconModule, MatMenuModule],
  templateUrl: "./overflow-more-menu.component.html",
  styleUrl: "./overflow-more-menu.component.scss"
})
export class OverflowMoreMenuComponent implements OnChanges {
  readonly items = input<OverflowNavItem[]>([]);
  // Ligature of the trigger's icon, and of an optional badge on it (a table's action row passes "menu" and "build").
  readonly icon = input("more_horiz");
  readonly badgeIcon = input<string>();
  // Accessible name of the trigger, used only as its aria-label, when More alone is too vague, e.g. a second More in
  // the same toolbar. The visible text stays More.
  readonly label = input<string>();

  readonly triggerId = `overflow-more-trigger-${++nextTriggerId}`;

  private readonly menuTrigger = viewChild.required(MatMenuTrigger);
  // The item that had focus last, so focus can go to its original when the menu closes under it.
  private lastFocused: OverflowNavItem | null = null;

  // When every original fits again the menu has nothing left to show, so an open menu closes. It also closes when the
  // original of the focused item fits again while others still overflow, since that item's button goes. This runs on
  // the input change itself, an explicit hook rather than an effect, because closing the menu and moving focus are one
  // step that belongs to that moment.
  ngOnChanges(changes: SimpleChanges): void {
    const change = changes["items"];
    // On the first change the view, and with it the trigger, does not exist yet, and no menu can be open.
    if (!change || change.firstChange) return;
    const trigger = this.menuTrigger();
    if (!trigger.menuOpen) return;
    const panelId = trigger.menu?.panelId;
    const panel = panelId ? document.getElementById(panelId) : null;
    const focusWasInPanel = !!panel && panel.contains(document.activeElement);
    const current = this.items();
    // Some items are left: close only when the item that has focus is among the removed ones, since its button goes.
    const lastFocused = this.lastFocused;
    const focusedGone = focusWasInPanel && !!lastFocused && !current.some((i) => i.element === lastFocused.element);
    if (current.length > 0 && !focusedGone) return;
    const previous = (change.previousValue as OverflowNavItem[] | undefined) ?? [];
    trigger.closeMenu();
    if (focusWasInPanel) {
      // The originals show again: focus goes to the one whose item had focus, else to the first of them.
      const target = lastFocused?.element ?? previous[0]?.element;
      target?.focus();
    }
    this.lastFocused = null;
  }

  protected onItemFocus(item: OverflowNavItem): void {
    this.lastFocused = item;
  }

  protected choose(item: OverflowNavItem): void {
    item.element.click();
  }
}
