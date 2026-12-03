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
import { ComponentFixture, TestBed } from "@angular/core/testing";

import { MAT_DIALOG_DATA, MatDialogRef } from "@angular/material/dialog";
import { MockMatDialogRef } from "@testing/mock-mat-dialog-ref";
import { SimpleConfirmationDialogComponent, SimpleConfirmationDialogData } from "./confirmation-dialog.component";
import { axe } from "@testing/axe";

describe("ConfirmationDialogComponent", () => {
  let component: SimpleConfirmationDialogComponent;
  let fixture: ComponentFixture<SimpleConfirmationDialogComponent>;

  beforeEach(async () => {
    const mockValue: SimpleConfirmationDialogData = {
      title: "Confirm Deletion",
      confirmAction: {
        type: "destruct",
        label: "Delete",
        value: true
      },
      items: ["Item 1", "Item 2", "Item 3"],
      itemType: "items"
    };

    await TestBed.configureTestingModule({
      imports: [SimpleConfirmationDialogComponent],
      providers: [
        {
          provide: MAT_DIALOG_DATA,
          useValue: mockValue
        },
        {
          provide: MatDialogRef,
          useClass: MockMatDialogRef
        }
      ]
    }).compileComponents();

    fixture = TestBed.createComponent(SimpleConfirmationDialogComponent);
    component = fixture.componentInstance;
    fixture.detectChanges();
  });

  it("should create", () => {
    expect(component).toBeTruthy();
  });

  it("spreads several items over columns", () => {
    expect(fixture.nativeElement.querySelector("ul").classList).toContain("item-columns");
  });

  it("keeps a single item at the full width", async () => {
    TestBed.resetTestingModule();
    await TestBed.configureTestingModule({
      imports: [SimpleConfirmationDialogComponent],
      providers: [
        {
          provide: MAT_DIALOG_DATA,
          useValue: {
            title: "Revoke All Remembered Devices",
            confirmAction: { type: "destruct", label: "Revoke All", value: true },
            items: ["All remembered devices for this client"],
            itemType: "remembered-device"
          } satisfies SimpleConfirmationDialogData
        },
        { provide: MatDialogRef, useClass: MockMatDialogRef }
      ]
    }).compileComponents();
    const singleFixture = TestBed.createComponent(SimpleConfirmationDialogComponent);
    singleFixture.detectChanges();

    expect(singleFixture.nativeElement.querySelector("ul").classList).not.toContain("item-columns");
  });

  it("shows the lead of an item in bold before its text", async () => {
    TestBed.resetTestingModule();
    await TestBed.configureTestingModule({
      imports: [SimpleConfirmationDialogComponent],
      providers: [
        {
          provide: MAT_DIALOG_DATA,
          useValue: {
            title: "Revoke Remembered Device",
            confirmAction: { type: "destruct", label: "Revoke", value: true },
            items: [{ lead: "dev1", text: "alice@realm1 · 10.0.0.1" }],
            itemType: "remembered device"
          } satisfies SimpleConfirmationDialogData
        },
        { provide: MatDialogRef, useClass: MockMatDialogRef }
      ]
    }).compileComponents();
    const leadFixture = TestBed.createComponent(SimpleConfirmationDialogComponent);
    leadFixture.detectChanges();
    const item: HTMLElement = leadFixture.nativeElement.querySelector("li");

    expect(item.querySelector("strong")?.textContent).toBe("dev1");
    expect(item.textContent?.replace(/\s+/g, " ").trim()).toBe("dev1: alice@realm1 · 10.0.0.1");
  });

  it("passes the axe accessibility checks", async () => {
    fixture.detectChanges();

    expect(await axe(fixture.nativeElement)).toHaveNoViolations();
  });
});
