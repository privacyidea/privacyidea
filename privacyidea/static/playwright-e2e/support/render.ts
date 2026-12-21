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

import { expect, Page } from "@playwright/test";
import { waitForData } from "./helpers";

// The rows of a Material table, as records.ts finds them.
export const TABLE_ROWS = "tr.mat-mdc-row, mat-row, .mat-mdc-row";

export interface RenderCost {
  // How often the browser laid the page out while it loaded and drew its rows. A count that grows with the rows
  // means each row forces a layout of its own.
  layouts: number;
  // How long the main thread was busy while the page loaded, in seconds.
  taskDuration: number;
}

export interface RenderOptions {
  // The rows of the table, where a row is more than one element (TABLE_ROWS otherwise).
  rowSelector?: string;
  // What happens after the page has loaded and before the rows are counted, such as choosing a page size; its cost is
  // part of the measurement, so every size of one table must do the same.
  afterLoad?: (page: Page) => Promise<void>;
}

// Opens `path` on `page` and returns what loading it and drawing `rows` table rows cost the browser. The page must be
// fresh: the CDP counters run from Performance.enable and with the document, so the session is opened before the
// page loads and the absolute values are read afterwards (a difference taken around goto would miss the new
// document's start).
export async function measureRender(
  page: Page,
  path: string,
  rows: number,
  options: RenderOptions = {}
): Promise<RenderCost> {
  const cdp = await page.context().newCDPSession(page);
  try {
    await cdp.send("Performance.enable");
    await page.goto(path, { waitUntil: "networkidle" });
    await expect(page).not.toHaveURL(/\/login/);
    await waitForData(page);
    await options.afterLoad?.(page);
    await expect(
      page.locator(options.rowSelector ?? TABLE_ROWS),
      `the table draws all ${rows} rows of the answer`
    ).toHaveCount(rows);
    const { metrics } = await cdp.send("Performance.getMetrics");
    const metric = (name: string): number => {
      const found = metrics.find((m) => m.name === name);
      if (!found) {
        throw new Error(`Performance.getMetrics has no ${name}`);
      }
      return found.value;
    };
    return { layouts: metric("LayoutCount"), taskDuration: metric("TaskDuration") };
  } finally {
    await cdp.detach().catch(() => undefined);
  }
}

// Chooses `size` in the page size menu of the page's (first) paginator and waits until the menu has closed. The click
// goes to the paginator's touch target, which lies over the select and takes the pointer (a click on the mat-select
// itself waits forever for it). A missing menu or option fails within the timeout instead of the test's.
export async function choosePageSize(page: Page, size: number): Promise<void> {
  await page.locator("mat-paginator .mat-mdc-paginator-touch-target").first().click({ timeout: 15_000 });
  await page.getByRole("option", { name: String(size), exact: true }).click({ timeout: 15_000 });
  await expect(page.locator(".cdk-overlay-container mat-option")).toHaveCount(0);
}
