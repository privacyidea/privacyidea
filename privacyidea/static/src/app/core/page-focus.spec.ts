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

import { ApplicationRef, Component } from "@angular/core";
import { TestBed } from "@angular/core/testing";
import { MatDialog, MatDialogState } from "@angular/material/dialog";
import { provideRouter, Router } from "@angular/router";
import { PageFocusService } from "./page-focus";

@Component({ selector: "app-test-page", template: "" })
class TestPageComponent {}

// jest.setup.ts replaces MutationObserver by an inert mock. This stand-in keeps the callback, so a spec delivers the
// DOM change itself, after it has made it; a disconnected observer is told nothing.
class RecordingMutationObserver {
  static instances: RecordingMutationObserver[] = [];
  private connected = true;

  constructor(private readonly callback: () => void) {
    RecordingMutationObserver.instances.push(this);
  }

  observe = jest.fn();

  disconnect(): void {
    this.connected = false;
  }

  takeRecords(): MutationRecord[] {
    return [];
  }

  static notifyAll(): void {
    RecordingMutationObserver.instances
      .filter((observer) => observer.connected)
      .forEach((observer) => observer.callback());
  }
}

describe("PageFocusService", () => {
  let router: Router;
  let heading: HTMLHeadingElement;
  let filter: HTMLInputElement;
  const dialog = { openDialogs: [] as { getState: () => MatDialogState }[] };
  const dialogIn = (state: MatDialogState) => ({ getState: () => state });

  beforeEach(() => {
    dialog.openDialogs = [];
    TestBed.configureTestingModule({
      providers: [
        { provide: MatDialog, useValue: dialog },
        provideRouter([
          { path: "tokens", component: TestPageComponent },
          { path: "policies", component: TestPageComponent }
        ])
      ]
    });
    heading = document.createElement("h1");
    filter = document.createElement("input");
    document.body.append(heading, filter);
    TestBed.inject(PageFocusService);
    router = TestBed.inject(Router);
  });

  afterEach(() => {
    heading.remove();
    filter.remove();
  });

  async function navigate(url: string): Promise<void> {
    await router.navigateByUrl(url);
    TestBed.inject(ApplicationRef).tick();
  }

  it("leaves focus alone on the first navigation", async () => {
    await navigate("/tokens");
    expect(document.activeElement).not.toBe(heading);
  });

  it("focuses the heading after navigating to another path", async () => {
    await navigate("/tokens");
    await navigate("/policies");
    expect(heading.getAttribute("tabindex")).toBe("-1");
    expect(document.activeElement).toBe(heading);
  });

  it("leaves focus in an open dialog", async () => {
    dialog.openDialogs = [dialogIn(MatDialogState.OPEN)];
    await navigate("/tokens");
    filter.focus();
    await navigate("/policies");
    expect(document.activeElement).toBe(filter);
    expect(heading.hasAttribute("tabindex")).toBe(false);
  });

  it("focuses the heading when a closing dialog navigates", async () => {
    dialog.openDialogs = [dialogIn(MatDialogState.CLOSING)];
    await navigate("/tokens");
    filter.focus();
    await navigate("/policies");
    expect(document.activeElement).toBe(heading);
  });

  it("leaves focus in an open dialog while another one is closing", async () => {
    dialog.openDialogs = [dialogIn(MatDialogState.CLOSING), dialogIn(MatDialogState.OPEN)];
    await navigate("/tokens");
    filter.focus();
    await navigate("/policies");
    expect(document.activeElement).toBe(filter);
  });

  it("keeps focus when only the query parameters change", async () => {
    await navigate("/tokens");
    filter.focus();
    await navigate("/tokens?page=2");
    await navigate("/tokens?page=2&sort=serial#top");
    expect(document.activeElement).toBe(filter);
  });

  it("leaves focus alone when the new page has no heading", async () => {
    await navigate("/tokens");
    heading.remove();
    filter.focus();
    await navigate("/policies");
    expect(document.activeElement).toBe(filter);
  });

  describe("a heading that the page renders once its record has loaded", () => {
    const mockedMutationObserver = globalThis.MutationObserver;

    beforeEach(() => {
      RecordingMutationObserver.instances = [];
      globalThis.MutationObserver = RecordingMutationObserver as unknown as typeof MutationObserver;
    });

    afterEach(() => {
      globalThis.MutationObserver = mockedMutationObserver;
    });

    const mutationsDelivered = async () => RecordingMutationObserver.notifyAll();

    it("is focused when it appears", async () => {
      await navigate("/tokens");
      heading.remove();
      await navigate("/policies");

      document.body.append(heading);
      await mutationsDelivered();

      expect(document.activeElement).toBe(heading);
    });

    it("is not focused when focus has moved before it appears", async () => {
      await navigate("/tokens");
      heading.remove();
      await navigate("/policies");

      filter.focus();
      document.body.append(heading);
      await mutationsDelivered();

      expect(document.activeElement).toBe(filter);
    });

    it("is not focused while a dialog is open", async () => {
      await navigate("/tokens");
      heading.remove();
      await navigate("/policies");

      dialog.openDialogs = [dialogIn(MatDialogState.OPEN)];
      document.body.append(heading);
      await mutationsDelivered();

      expect(document.activeElement).not.toBe(heading);
    });

    it("is no longer waited for after the next navigation", async () => {
      await navigate("/tokens");
      heading.remove();
      await navigate("/policies");
      await navigate("/policies?page=2");

      document.body.append(heading);
      await mutationsDelivered();

      expect(document.activeElement).not.toBe(heading);
    });

    it("is no longer waited for after ten seconds", async () => {
      jest.useFakeTimers();
      try {
        await navigate("/tokens");
        heading.remove();
        await navigate("/policies");
        jest.advanceTimersByTime(10000);
      } finally {
        jest.useRealTimers();
      }

      document.body.append(heading);
      await mutationsDelivered();

      expect(document.activeElement).not.toBe(heading);
    });
  });
});
