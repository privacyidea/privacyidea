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

import { Browser, BrowserContext, Page } from "@playwright/test";
import { attachPageOnFailure, expect, newAdminContext, test } from "./support/test";
import { settle, sideways, tabStops } from "./support/helpers";
import { DETAIL_PAGES, openFirstRecord } from "./support/records";
import { expectNoNewViolations } from "./support/axe";
import { SCREEN, ZOOMS, zoomedViewport } from "./support/routes";

for (const scheme of ["light", "dark"] as const) {
  test.describe(`details, ${scheme} theme`, () => {
    test.use({ colorScheme: scheme });

    for (const detail of DETAIL_PAGES) {
      test(`${detail.name}: axe`, async ({ page }, testInfo) => {
        const notOpened = await openFirstRecord(page, detail);
        test.skip(!!notOpened, notOpened);
        await expectNoNewViolations(page, detail.name, scheme, testInfo);
      });
    }
  });
}

// One load per record for the rest: structure, the keyboard and the layout at each browser zoom (the viewport is
// resized rather than the page reloaded).
for (const detail of DETAIL_PAGES) {
  test.describe(`${detail.name}: structure, keyboard and zoom`, () => {
    test.describe.configure({ mode: "default" });
    let context: BrowserContext;
    let page: Page;
    let notOpened: string | undefined;

    test.beforeAll(async ({ browser }: { browser: Browser }, testInfo) => {
      context = await newAdminContext(browser, testInfo);
      page = await context.newPage();
      notOpened = await openFirstRecord(page, detail);
    });

    attachPageOnFailure(() => page);

    test.afterAll(async () => {
      await context?.close();
    });

    test("landmarks and title", async () => {
      test.skip(!!notOpened, notOpened);
      expect(await page.locator("main, [role='main']").count()).toBe(1);
      expect((await page.title()).trim()).not.toBe("");
    });

    test("the page itself never scrolls sideways at any zoom", async () => {
      test.skip(!!notOpened, notOpened);
      for (const zoom of ZOOMS) {
        await page.setViewportSize(zoomedViewport(zoom));
        await settle(page);
        expect.soft(await sideways(page), `${Math.round(zoom * 100)}% zoom`).toBeLessThanOrEqual(1);
      }
      await page.setViewportSize({ width: SCREEN.width, height: SCREEN.height });
      await settle(page);
    });

    test("Tab reaches the controls and none of them is invisible", async () => {
      test.skip(!!notOpened, notOpened);
      const stops = await tabStops(page, 40);
      expect(
        stops.filter((s) => !s.visible).map((s) => s.id),
        "focus on an invisible element"
      ).toEqual([]);
      expect(stops.length, "Tab reaches interactive elements").toBeGreaterThan(3);
    });

    test("Tab moves on from every card header action", async () => {
      test.skip(!!notOpened, notOpened);
      const actions = page.locator(".details-card-actions button:visible");
      for (let i = 0; i < (await actions.count()); i++) {
        const action = actions.nth(i);
        const name = (await action.getAttribute("aria-label")) ?? (await action.innerText());
        await action.focus();
        await page.keyboard.press("Tab");
        await settle(page);
        expect.soft(await action.evaluate((button) => button === document.activeElement), name).toBe(false);
      }
    });
  });
}
