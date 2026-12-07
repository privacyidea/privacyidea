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
import { signal } from "@angular/core";
import { ComponentFixture, TestBed } from "@angular/core/testing";
import { MAT_DIALOG_DATA, MatDialogRef } from "@angular/material/dialog";
import { axe } from "@testing/axe";
import {
  SESSION_EXPIRY_MESSAGE_ID,
  SessionExpiryDialogComponent,
  SessionExpiryDialogData
} from "./session-expiry-dialog.component";

describe("SessionExpiryDialogComponent", () => {
  let fixture: ComponentFixture<SessionExpiryDialogComponent>;
  let dialogRef: { close: jest.Mock };
  const remainingTime = signal<number | undefined>(30_000);

  const render = (extendable: boolean) => {
    dialogRef = { close: jest.fn() };
    remainingTime.set(30_000);
    const data: SessionExpiryDialogData = {
      remainingTime,
      extendable,
      endsAt: new Date(2026, 0, 1, 14, 32, 10)
    };
    TestBed.configureTestingModule({
      imports: [SessionExpiryDialogComponent],
      providers: [
        { provide: MatDialogRef, useValue: dialogRef },
        { provide: MAT_DIALOG_DATA, useValue: data }
      ]
    });
    fixture = TestBed.createComponent(SessionExpiryDialogComponent);
    fixture.detectChanges();
  };
  const text = (): string => (fixture.nativeElement as HTMLElement).textContent!.replace(/\s+/g, " ");
  const footerButtons = (): HTMLButtonElement[] =>
    Array.from((fixture.nativeElement as HTMLElement).querySelectorAll<HTMLButtonElement>(".pi-dialog-footer button"));

  describe("when inactivity ends the session", () => {
    beforeEach(() => render(true));

    it("names the time the session ends and the time left", () => {
      expect(text()).toContain("Your session is about to end");
      expect(text()).toContain("Your session ends at 2:32:10");
      expect(text()).toContain("Time left: 0:30");
    });

    it("offers Stay signed in as its only button", () => {
      expect(footerButtons().map((b) => b.textContent!.trim())).toEqual(["Stay signed in"]);
    });

    it("closes with true when Stay signed in is clicked", () => {
      footerButtons()[0].click();

      expect(dialogRef.close).toHaveBeenCalledWith(true);
    });

    it("counts down without announcing every second", () => {
      remainingTime.set(12_000);
      fixture.detectChanges();

      const countdown: HTMLElement = fixture.nativeElement.querySelector(".session-expiry-countdown");
      expect(countdown.textContent).toContain("0:12");
      expect(countdown.closest("[aria-live]")).toBeNull();
    });

    it("describes the dialog with the message", () => {
      const message: HTMLElement = fixture.nativeElement.querySelector(`#${SESSION_EXPIRY_MESSAGE_ID}`);
      expect(message.textContent).toContain("Your session ends at");
      expect(message.textContent).not.toContain("Time left");
    });

    it("has no axe violations", async () => {
      expect(await axe(fixture.nativeElement)).toHaveNoViolations();
    });
  });

  describe("when the session limit ends the session", () => {
    beforeEach(() => render(false));

    it("says that the session can't be extended", () => {
      expect(text()).toContain("ends at 2:32:10 PM. It can't be extended.");
      expect(text()).not.toContain("inactive");
    });

    it("offers only OK, which closes with false", () => {
      expect(footerButtons().map((b) => b.textContent!.trim())).toEqual(["OK"]);

      footerButtons()[0].click();

      expect(dialogRef.close).toHaveBeenCalledWith(false);
    });
  });
});
