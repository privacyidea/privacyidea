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
import { MatTableDataSource, MatTableModule } from "@angular/material/table";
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
              ><span [id]="'text-' + row">Text {{ row }}</span>
              @if (!row.startsWith("missing")) {
                <button
                  type="button"
                  [id]="'remove-' + row"
                  (click)="remove(row)"
                  >Remove {{ row }}</button
                >
              }
            </td>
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

  afterEach(() => {
    jest.restoreAllMocks();
    fixture.nativeElement.remove();
  });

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

  it("focuses the table when the only row is removed and no row is left", () => {
    fixture.componentInstance.rows.set(["A"]);
    fixture.detectChanges();

    removeViaKeyboardFocus("A");
    expect(document.activeElement).toBe(host().querySelector("table"));
  });

  it("moves the focus to the next row with a control when the row in the removed row's place has none", () => {
    button("remove-A").focus();
    button("remove-A").click();
    fixture.componentInstance.rows.set(["missing-A", "B", "C"]);
    fixture.detectChanges();

    expect(document.activeElement).toBe(button("remove-B"));
  });

  it("moves the focus to the previous row with a control when no later row has one", () => {
    fixture.componentInstance.rows.set(["A", "B", "missing-C"]);
    fixture.detectChanges();

    removeViaKeyboardFocus("B");
    expect(document.activeElement).toBe(button("remove-A"));
  });

  it("focuses the table when none of the remaining rows has a control", () => {
    fixture.componentInstance.rows.set(["A", "missing-B"]);
    fixture.detectChanges();

    removeViaKeyboardFocus("A");
    expect(document.activeElement).toBe(host().querySelector("table"));
  });

  it("makes its table programmatically focusable but not part of the tab order", () => {
    expect(host().querySelector("table")!.getAttribute("tabindex")).toBe("-1");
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

  it("leaves the focus alone when a page change replaces all rows", () => {
    host().querySelector<HTMLElement>("#text-B")!.click();
    fixture.componentInstance.rows.set(["D", "E", "F"]);
    fixture.detectChanges();

    expect(document.activeElement).toBe(document.body);
  });
});

interface Row {
  serial: string;
}

@Component({
  selector: "app-mat-host",
  imports: [FocusAfterRowRemovalDirective, MatTableModule],
  template: `
    <input
      id="filter"
      aria-label="Filter" />
    <table
      mat-table
      appFocusAfterRowRemoval
      [dataSource]="dataSource()"
      [trackBy]="trackBySerial">
      <ng-container matColumnDef="serial">
        <th
          mat-header-cell
          *matHeaderCellDef
          >Serial</th
        >
        <td
          mat-cell
          *matCellDef="let row"
          ><span [id]="'text-' + row.serial">Text {{ row.serial }}</span
          ><button
            type="button"
            [id]="'remove-' + row.serial"
            >Remove {{ row.serial }}</button
          ></td
        >
      </ng-container>
      <tr
        mat-header-row
        *matHeaderRowDef="['serial']"></tr>
      <tr
        mat-row
        *matRowDef="let row; columns: ['serial']"></tr>
    </table>
  `
})
class MatHostComponent {
  dataSource = signal(new MatTableDataSource<Row>([]));
  readonly trackBySerial = (_index: number, row: Row): string => row.serial;

  // Every reload builds a new data source from new row objects, as the token and container tables do.
  load(serials: string[]) {
    this.dataSource.set(new MatTableDataSource(serials.map((serial) => ({ serial }))));
  }
}

describe("FocusAfterRowRemovalDirective in a mat-table reloaded with new data sources", () => {
  let fixture: ComponentFixture<MatHostComponent>;
  const host = (): HTMLElement => fixture.nativeElement;
  const element = (id: string): HTMLElement => host().querySelector(`#${id}`) as HTMLElement;
  const load = (serials: string[]) => {
    fixture.componentInstance.load(serials);
    fixture.detectChanges();
  };

  beforeEach(() => {
    TestBed.configureTestingModule({ imports: [MatHostComponent] });
    fixture = TestBed.createComponent(MatHostComponent);
    document.body.appendChild(fixture.nativeElement);
    load(["A", "B", "C", "D", "E", "F"]);
  });

  afterEach(() => fixture.nativeElement.remove());

  it("moves the focus to the neighbour that took the removed row's place", () => {
    element("text-C").click();
    load(["A", "B", "D", "E", "F", "G"]);

    expect(document.activeElement).toBe(element("remove-D"));
  });

  it("moves the focus to the row that took the place of a removed row clicked with keyboard focus", () => {
    element("remove-C").focus();
    element("remove-C").click();
    load(["A", "B", "D", "E", "F"]);

    expect(document.activeElement).toBe(element("remove-D"));
  });

  it("leaves the focus alone when a page change replaces all rows", () => {
    element("text-C").click();
    load(["G", "H", "I", "J", "K", "L"]);

    expect(document.activeElement).toBe(document.body);
  });

  it("leaves the focus alone when a sort keeps the clicked row", () => {
    element("text-C").click();
    load(["F", "E", "D", "C", "B", "A"]);

    expect(document.activeElement).toBe(document.body);
  });

  it("leaves the focus in the filter when a filter hides the clicked row and others", () => {
    element("text-C").click();
    element("filter").focus();
    load(["A", "F"]);

    expect(document.activeElement).toBe(element("filter"));
  });

  it("treats a filter that hides the clicked row and others as a removal once the focus is lost", () => {
    element("text-C").click();
    load(["A", "F"]);

    expect(document.activeElement).toBe(element("remove-F"));
  });
});
