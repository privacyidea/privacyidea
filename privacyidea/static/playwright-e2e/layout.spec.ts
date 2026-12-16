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

import { Page } from "@playwright/test";
import { expect, test } from "./support/test";
import { TABLE_PAGES } from "./support/routes";
import {
  applyFilter,
  expectTableOrState,
  filterInput,
  measureTable,
  noMatchFilter,
  openPage,
  setSticky,
  settle
} from "./support/helpers";

test.describe("table width stays put", () => {
  for (const route of TABLE_PAGES) {
    test(`${route.name}: filtering and the sticky header do not resize the table or its card`, async ({ page }) => {
      await openPage(page, route.path);
      test.skip(!(await expectTableOrState(page)), "the list is empty, the page shows its empty state");
      const input = filterInput(page);
      test.skip((await input.count()) === 0, "no filter on this page");

      const rest = await measureTable(page);
      const states: [string, Awaited<ReturnType<typeof measureTable>>][] = [];

      await setSticky(page, true);
      states.push(["sticky", await measureTable(page)]);
      await setSticky(page, false);

      // Each filter is measured once the table shows its outcome: the panel of a filter that matches nothing, then the
      // rows again. The server-side filters answer after a pause and a request, so an idle network says nothing yet.
      const outcomes = [
        { filter: noMatchFilter(route.name), shown: page.locator(".table-scroll-region .table-state") },
        { filter: "", shown: page.locator(".table-scroll-region tr.mat-mdc-row:not(:has(.table-state))") }
      ];
      for (const { filter, shown } of outcomes) {
        await applyFilter(page, filter);
        await expect(shown.first(), `the outcome of the filter "${filter}"`).toBeVisible();
        await settle(page);
        states.push([`filter "${filter}"`, await measureTable(page)]);
        await setSticky(page, true);
        states.push([`filter "${filter}" + sticky`, await measureTable(page)]);
        await setSticky(page, false);
      }

      for (const [label, box] of states) {
        expect.soft({ card: box.card, table: box.table }, label).toEqual({ card: rest.card, table: rest.table });
      }
    });
  }
});

test.describe("sticky header", () => {
  test.use({ viewport: { width: 1920, height: 560 } });

  for (const route of TABLE_PAGES) {
    test(`${route.name}: the header stays at the top of the scroll region`, async ({ page }) => {
      await openPage(page, route.path);
      test.skip(!(await expectTableOrState(page)), "the list is empty, the page shows its empty state");
      const region = page.locator(".table-scroll-region").first();
      const scrollable = await region.evaluate((r) => r.scrollHeight - r.clientHeight > 80);
      test.skip(!scrollable, "table too short to scroll here");

      await region.evaluate((r) => (r.scrollTop = 60));
      await settle(page);
      const gap = await page.evaluate(() => {
        const r = document.querySelector(".table-scroll-region")!.getBoundingClientRect();
        const h = document.querySelector("th")!.getBoundingClientRect();
        return Math.abs(h.top - r.top);
      });
      // The region's own 1px top border sits above the header.
      expect(gap).toBeLessThanOrEqual(2);
    });
  }
});

test.describe("dashboard edit mode", () => {
  // Opens the dashboard in edit mode. Returns false when this admin has no dashboard sub-navigation.
  async function editDashboard(page: Page): Promise<boolean> {
    await openPage(page, "dashboard");
    if ((await page.locator("nav.sub-nav").count()) === 0) {
      return false;
    }
    await page.getByRole("button", { name: "Edit Dashboard" }).click();
    // Add Widget never folds away, Cancel does on a narrow toolbar.
    await expect(page.getByRole("button", { name: "Add Widget" })).toBeVisible();
    await settle(page);
    return true;
  }

  // Leaves edit mode without saving, so the test changes nothing on the server. On a narrow toolbar Cancel sits in
  // the edit actions' own More menu.
  async function cancelEdit(page: Page): Promise<void> {
    const cancel = page.getByRole("button", { name: "Cancel", exact: true });
    if (await cancel.isVisible()) {
      await cancel.click();
      return;
    }
    const actionsMore = page.getByRole("button", { name: "More dashboard actions" });
    if (await actionsMore.isVisible()) {
      await actionsMore.click();
      await page.getByRole("menuitem", { name: "Cancel" }).click();
    }
  }

  // The folded items of the secondary toolbar, by their text.
  async function foldedItems(page: Page): Promise<string[]> {
    return page
      .locator(".secondary-toolbar .sub-overflow-hidden")
      .evaluateAll((els) => els.map((el) => el.textContent?.trim().replace(/\s+/g, " ") ?? ""));
  }

  // Every visible child of the secondary toolbar and every visible button in it whose right edge passes the
  // toolbar's right edge, i.e. is cut off.
  async function cutOff(page: Page): Promise<string[]> {
    return page.evaluate(() => {
      const toolbar = document.querySelector(".secondary-toolbar")!;
      const right = toolbar.getBoundingClientRect().right;
      const shown = (el: Element) => getComputedStyle(el).display !== "none" && el.getBoundingClientRect().width > 0;
      const elements = [...Array.from(toolbar.children), ...Array.from(toolbar.querySelectorAll("button"))];
      return elements
        .filter((el) => shown(el) && el.getBoundingClientRect().right > right + 0.5)
        .map((el) => `${el.tagName.toLowerCase()} "${(el.getAttribute("aria-label") ?? el.textContent ?? "").trim()}"`);
    });
  }

  test.describe("toolbar width", () => {
    for (const width of [900, 1400]) {
      test(`at ${width} px nothing in the secondary toolbar is cut off`, async ({ page }) => {
        await page.setViewportSize({ width, height: 1080 });
        test.skip(!(await editDashboard(page)), "no dashboard sub-navigation for this admin");
        try {
          expect(await cutOff(page)).toEqual([]);
          if (width === 1400) {
            expect(await foldedItems(page), "folded items on a wide toolbar").toEqual([]);
          } else {
            const editDiv = page.locator(".secondary-toolbar nav.sub-nav + div");
            const inside = async (name: string) => {
              const button = page.getByRole("button", { name, exact: true });
              await expect(button, name).toBeVisible();
              const [box, div] = [await button.boundingBox(), await editDiv.boundingBox()];
              return box!.x >= div!.x - 0.5 && box!.x + box!.width <= div!.x + div!.width + 0.5;
            };
            expect(await inside("Add Widget"), "Add Widget inside the edit actions").toBe(true);
            expect(await inside("More dashboard actions"), "the actions' More inside the edit actions").toBe(true);
          }
        } finally {
          await cancelEdit(page);
        }
      });
    }

    test("folds the same items again after widening and narrowing", async ({ page }) => {
      await page.setViewportSize({ width: 900, height: 1080 });
      test.skip(!(await editDashboard(page)), "no dashboard sub-navigation for this admin");
      try {
        const first = await foldedItems(page);
        await page.setViewportSize({ width: 1400, height: 1080 });
        await settle(page);
        expect(await foldedItems(page), "folded items at 1400 px").toEqual([]);
        await page.setViewportSize({ width: 900, height: 1080 });
        await settle(page);
        expect(await foldedItems(page), "folded items back at 900 px").toEqual(first);
      } finally {
        await cancelEdit(page);
      }
    });
  });

  test.describe("narrow toolbar", () => {
    test.use({ viewport: { width: 900, height: 1080 } });

    test("the sub-navigation links do not run under the edit buttons", async ({ page }) => {
      test.skip(!(await editDashboard(page)), "no dashboard sub-navigation for this admin");
      try {
        const layout = await page.evaluate(() => {
          const nav = document.querySelector("nav.sub-nav")!;
          const editDiv = nav.nextElementSibling!;
          const links = Array.from(nav.querySelectorAll<HTMLElement>(":scope > a"))
            .filter((a) => getComputedStyle(a).display !== "none" && a.getBoundingClientRect().width > 0)
            .map((a) => ({ name: a.textContent?.trim() ?? "", box: a.getBoundingClientRect().toJSON() as DOMRect }));
          const buttons = Array.from(editDiv.querySelectorAll<HTMLElement>("button")).map((b) => ({
            name: b.textContent?.trim() ?? "",
            box: b.getBoundingClientRect().toJSON() as DOMRect
          }));
          const overlaps: string[] = [];
          for (const link of links) {
            for (const button of buttons) {
              const apart =
                link.box.right <= button.box.left ||
                button.box.right <= link.box.left ||
                link.box.bottom <= button.box.top ||
                button.box.bottom <= link.box.top;
              if (!apart) {
                overlaps.push(`${link.name} / ${button.name}`);
              }
            }
          }
          return {
            overlaps,
            navRight: nav.getBoundingClientRect().right,
            editLeft: editDiv.getBoundingClientRect().left
          };
        });
        expect.soft(layout.overlaps, "visible sub-navigation links that overlap an edit button").toEqual([]);
        expect(
          layout.navRight,
          "right edge of the sub-navigation against the left edge of the edit buttons"
        ).toBeLessThanOrEqual(layout.editLeft);
      } finally {
        await cancelEdit(page);
      }
    });
  });

  test.describe("keyboard move", () => {
    test.use({ viewport: { width: 1400, height: 650 } });

    test("moving a widget up past the top of the field keeps a gap above it", async ({ page }) => {
      test.skip(!(await editDashboard(page)), "no dashboard sub-navigation for this admin");
      try {
        const cell = page.locator(".widget-cell[tabindex]").first();
        const scroller = page.locator(".dashboard-field-scroll");
        await cell.focus();
        await page.keyboard.press("ArrowDown");
        await settle(page);

        // Puts the top of the cell 2 px below the top of the scrollport.
        await page.evaluate(() => {
          const s = document.querySelector<HTMLElement>(".dashboard-field-scroll")!;
          const c = document.querySelector<HTMLElement>(".widget-cell[tabindex]")!;
          s.scrollTop += c.getBoundingClientRect().top - s.getBoundingClientRect().top - 2;
        });
        await settle(page);
        const gap = async () =>
          (await cell.evaluate((c) => c.getBoundingClientRect().top)) -
          (await scroller.evaluate((s) => s.getBoundingClientRect().top));
        expect(Math.abs((await gap()) - 2), "the cell sits 2 px below the top before the move").toBeLessThanOrEqual(1);

        await expect(cell).toBeFocused();
        await page.keyboard.press("ArrowUp");
        await settle(page);
        await expect
          .poll(gap, { message: "gap between the moved cell and the top of the scrollport" })
          .toBeGreaterThanOrEqual(5);
      } finally {
        await cancelEdit(page);
      }
    });
  });
});
