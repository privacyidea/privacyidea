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
import { MAT_SNACK_BAR_DATA, MatSnackBarRef } from "@angular/material/snack-bar";
import { axe } from "@testing/axe";
import { NotificationSnackbarComponent } from "./notification-snackbar.component";

describe("NotificationSnackbarComponent", () => {
  let fixture: ComponentFixture<NotificationSnackbarComponent>;
  const snackBarRef = { dismissWithAction: jest.fn() };

  beforeEach(async () => {
    await TestBed.configureTestingModule({
      imports: [NotificationSnackbarComponent],
      providers: [
        { provide: MAT_SNACK_BAR_DATA, useValue: { message: "Token enrolled" } },
        { provide: MatSnackBarRef, useValue: snackBarRef }
      ]
    }).compileComponents();
    fixture = TestBed.createComponent(NotificationSnackbarComponent);
    fixture.detectChanges();
  });

  afterEach(() => jest.clearAllMocks());

  it("shows the message", () => {
    expect(fixture.nativeElement.textContent).toContain("Token enrolled");
  });

  it("names the close button and closes the snackbar with it", () => {
    const button: HTMLButtonElement = fixture.nativeElement.querySelector("button");
    expect(button.getAttribute("aria-label")).toBe("Close");

    button.click();

    expect(snackBarRef.dismissWithAction).toHaveBeenCalledTimes(1);
  });

  it("passes the axe accessibility checks", async () => {
    expect(await axe(fixture.nativeElement)).toHaveNoViolations();
  });
});
