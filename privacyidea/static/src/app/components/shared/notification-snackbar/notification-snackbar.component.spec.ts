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
import { MAT_SNACK_BAR_DATA, MatSnackBarRef } from "@angular/material/snack-bar";
import { axe } from "@testing/axe";
import { NotificationSnackbarComponent, NotificationSnackbarLine } from "./notification-snackbar.component";

describe("NotificationSnackbarComponent", () => {
  let fixture: ComponentFixture<NotificationSnackbarComponent>;
  const snackBarRef = { dismissWithAction: jest.fn() };
  const header: NotificationSnackbarLine = { key: "header:error", text: "1 error:" };
  const error: NotificationSnackbarLine = { key: "error:Could not save", text: "• Could not save" };
  const warningHeader: NotificationSnackbarLine = { key: "header:warning", text: "1 warning:" };
  const warning: NotificationSnackbarLine = { key: "warning:Session expires", text: "• Session expires" };
  let lines: ReturnType<typeof signal<NotificationSnackbarLine[]>>;
  let resizeCallbacks: (() => void)[];

  beforeEach(async () => {
    resizeCallbacks = [];
    class FakeResizeObserver {
      constructor(callback: () => void) {
        resizeCallbacks.push(callback);
      }
      observe = jest.fn();
      disconnect = jest.fn();
    }
    (globalThis as unknown as { ResizeObserver: unknown }).ResizeObserver = FakeResizeObserver;
    lines = signal([header, error, warningHeader, warning]);
    await TestBed.configureTestingModule({
      imports: [NotificationSnackbarComponent],
      providers: [
        { provide: MAT_SNACK_BAR_DATA, useValue: { lines: lines.asReadonly() } },
        { provide: MatSnackBarRef, useValue: snackBarRef }
      ]
    }).compileComponents();
    fixture = TestBed.createComponent(NotificationSnackbarComponent);
    fixture.detectChanges();
  });

  afterEach(() => jest.clearAllMocks());

  const rendered = (): HTMLElement[] => Array.from(fixture.nativeElement.querySelectorAll(".notification-line"));

  it("shows each line as its own element", () => {
    expect(rendered().map((el) => el.textContent)).toEqual([
      "1 error:",
      "• Could not save",
      "1 warning:",
      "• Session expires"
    ]);
  });

  it("removes dropped lines and leaves the nodes and text of the others untouched", () => {
    // Every node of the message with its text: a node that stays is the same object with the same text.
    const nodes = (): [Node, string | null][] => {
      const walker = document.createTreeWalker(fixture.nativeElement.querySelector(".notification-message"));
      const all: [Node, string | null][] = [];
      while (walker.nextNode()) all.push([walker.currentNode, walker.currentNode.nodeValue]);
      return all;
    };
    const before = nodes();
    const [, , warningHeaderEl, warningEl] = rendered();

    lines.set([{ ...warningHeader }, { ...warning }]);
    fixture.detectChanges();

    expect(rendered()[0]).toBe(warningHeaderEl);
    expect(rendered()[1]).toBe(warningEl);
    expect(rendered().map((el) => el.textContent)).toEqual(["1 warning:", "• Session expires"]);
    // Only removals: no node is added and no text changes, so the live region holding the lines announces nothing.
    const after = nodes();
    expect(after.length).toBeLessThan(before.length);
    for (const [node, text] of after) {
      expect(before.find(([n]) => n === node)).toEqual([node, text]);
    }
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

  describe("with more lines than fit", () => {
    const manyLines = Array.from({ length: 200 }, (_, i) => ({
      key: `error:${i}`,
      text: `• Could not save item ${i}`
    }));
    let message: HTMLElement;

    beforeEach(() => {
      lines.set([{ key: "header:error", text: "200 errors:" }, ...manyLines]);
      fixture.detectChanges();
      message = fixture.nativeElement.querySelector(".notification-message");
      // jsdom applies no component styles and lays nothing out: the overflow and the sizes stand in for the
      // stylesheet and a message that is taller than half the window.
      message.style.overflowY = "auto";
      Object.defineProperty(message, "scrollHeight", { configurable: true, value: 4000 });
      Object.defineProperty(message, "clientHeight", { configurable: true, value: 400 });
      resizeCallbacks.forEach((callback) => callback());
    });

    it("scrolls the lines in a region that is a tab stop and keeps the close button outside of it", () => {
      const button: HTMLButtonElement = fixture.nativeElement.querySelector("button");

      expect(rendered()).toHaveLength(201);
      expect(rendered().every((line) => message.contains(line))).toBe(true);
      expect(message.getAttribute("tabindex")).toBe("0");
      expect(message.contains(button)).toBe(false);
    });

    it("passes the axe accessibility checks", async () => {
      expect(await axe(fixture.nativeElement)).toHaveNoViolations();
    });
  });
});
