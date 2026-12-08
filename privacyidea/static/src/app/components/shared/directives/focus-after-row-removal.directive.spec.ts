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
import { Component, signal } from "@angular/core";
import { ComponentFixture, TestBed } from "@angular/core/testing";
import { FocusAfterRowRemovalDirective } from "./focus-after-row-removal.directive";

@Component({
  selector: "app-host",
  imports: [FocusAfterRowRemovalDirective],
  template: `
    <span id="tick">{{ tick() }}</span>
    <button
      id="outside"
      type="button"
      >outside</button
    >
    <table appFocusAfterRowRemoval>
      <thead>
        <tr>
          <th>Serial</th>
        </tr>
      </thead>
      <tbody>
        @for (row of rows(); track row) {
          <tr mat-row>
            <td
              ><span [id]="'text-' + row">Text {{ row }}</span
              ><button
                type="button"
                [id]="'remove-' + row"
                (click)="remove(row)"
                >Remove {{ row }}</button
              ></td
            >
          </tr>
        }
      </tbody>
    </table>
  `
})
class HostComponent {
  rows = signal(["A", "B", "C"]);
  tick = signal(0);
  remove(row: string) {
    this.rows.update((rows) => rows.filter((r) => r !== row));
  }
}

describe("FocusAfterRowRemovalDirective", () => {
  let fixture: ComponentFixture<HostComponent>;
  const host = (): HTMLElement => fixture.nativeElement;
  const button = (id: string): HTMLButtonElement => host().querySelector(`#${id}`) as HTMLButtonElement;
  const removeViaKeyboardFocus = (row: string) => {
    button(`remove-${row}`).focus();
    button(`remove-${row}`).click();
    fixture.detectChanges();
  };

  beforeEach(() => {
    TestBed.configureTestingModule({ imports: [HostComponent] });
    fixture = TestBed.createComponent(HostComponent);
    document.body.appendChild(fixture.nativeElement);
    fixture.detectChanges();
  });

  afterEach(() => fixture.nativeElement.remove());

  it("moves the focus to the row that took the removed row's place", () => {
    removeViaKeyboardFocus("B");
    expect(document.activeElement).toBe(button("remove-C"));
  });

  it("moves the focus to the last row when the last row is removed", () => {
    removeViaKeyboardFocus("C");
    expect(document.activeElement).toBe(button("remove-B"));
  });

  it("leaves the focus alone when it is still on a control", () => {
    button("remove-A").focus();
    button("remove-A").click();
    button("outside").focus();
    fixture.detectChanges();

    expect(document.activeElement).toBe(button("outside"));
  });

  it("does nothing when the last row is removed and no row is left", () => {
    fixture.componentInstance.rows.set(["A"]);
    fixture.detectChanges();

    removeViaKeyboardFocus("A");
    expect(document.activeElement).toBe(document.body);
  });

  it("does not move the focus for a change that no click in the table preceded", () => {
    button("outside").focus();
    button("outside").blur();
    fixture.componentInstance.rows.set(["B", "C"]);
    fixture.detectChanges();

    expect(document.activeElement).toBe(document.body);
  });

  it("ignores a remembered row older than the time a removal takes", () => {
    const now = jest.spyOn(Date, "now");
    now.mockReturnValue(1_000);
    button("remove-A").focus();
    button("remove-A").click();
    now.mockReturnValue(1_000 + 31_000);
    fixture.detectChanges();
    fixture.componentInstance.rows.set(["B", "C"]);
    fixture.detectChanges();

    expect(document.activeElement).toBe(document.body);
    now.mockRestore();
  });

  it("leaves the focus alone after a click on plain cell text that removes no row", () => {
    button("outside").focus();
    host().querySelector<HTMLElement>("#text-B")!.click();
    button("outside").blur();
    fixture.componentInstance.tick.set(1);
    fixture.detectChanges();

    expect(document.activeElement).toBe(document.body);
  });

  it("leaves the focus alone when an unrelated render follows a click in a row that stays", () => {
    host().querySelector<HTMLElement>("#text-B")!.click();
    fixture.componentInstance.tick.set(1);
    fixture.detectChanges();
    fixture.componentInstance.tick.set(2);
    fixture.detectChanges();

    expect(document.activeElement).toBe(document.body);
  });

  it("restores the focus once the clicked row is removed by a later render", () => {
    host().querySelector<HTMLElement>("#text-B")!.click();
    fixture.componentInstance.tick.set(1);
    fixture.detectChanges();
    fixture.componentInstance.rows.set(["A", "C"]);
    fixture.detectChanges();

    expect(document.activeElement).toBe(button("remove-C"));
  });

  it("keeps the remembered row when the click lands outside of the table", () => {
    button("remove-B").click();
    button("outside").click();
    button("outside").blur();
    fixture.detectChanges();

    expect(document.activeElement).toBe(button("remove-C"));
  });
});
