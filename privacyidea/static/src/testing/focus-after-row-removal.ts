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
import { ComponentFixture } from "@angular/core/testing";

/** The button of a row whose icon reads `icon`, for row buttons that are named by their tooltip only. */
export function rowButtonWithIcon(row: HTMLElement, icon: string): HTMLElement {
  const button = Array.from(row.querySelectorAll<HTMLElement>("button")).find(
    (candidate) => candidate.querySelector("mat-icon")?.textContent?.trim() === icon
  );
  if (!button) {
    throw new Error(`no row button with the icon ${icon}`);
  }
  return button;
}

/**
 * Deletes the middle one of three rows the way a keyboard user does: its delete button has the focus
 * when it is activated. The table is then reloaded from new row objects without that row, as after the
 * server confirmed the removal, and the focus is expected on a control of the row that took its place.
 *
 * @param load shows exactly the rows with these ids, each built as a new object.
 * @param deleteButton the delete button of a row.
 */
export function expectsFocusAfterRowRemoval(args: {
  fixture: ComponentFixture<unknown>;
  load: (ids: number[]) => void;
  deleteButton: (row: HTMLElement) => HTMLElement;
}): void {
  const { fixture, load, deleteButton } = args;
  const host = fixture.nativeElement as HTMLElement;
  const rows = (): HTMLElement[] => Array.from(host.querySelectorAll<HTMLElement>("tbody > tr[mat-row]"));
  const show = (ids: number[]): void => {
    load(ids);
    fixture.detectChanges();
  };

  document.body.appendChild(host);
  try {
    show([1, 2, 3]);
    expect(rows()).toHaveLength(3);
    const button = deleteButton(rows()[1]);
    button.focus();
    button.click();
    fixture.detectChanges();

    show([1, 3]);

    expect(rows()).toHaveLength(2);
    expect(document.activeElement).not.toBe(document.body);
    expect(rows()[1].contains(document.activeElement)).toBe(true);
  } finally {
    host.remove();
  }
}
