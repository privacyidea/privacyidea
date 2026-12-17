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
import { expectTableOrState, openPage, settle, settleContent } from "./support/helpers";
import { ClipProblem, clippedControls } from "./support/clipping";
import { DETAIL_PAGES, openFirstRecord } from "./support/records";
import { SCREEN, TABLE_PAGES, ZOOMS } from "./support/routes";

// #6275: a cell whose text is longer than the cell must not hide its actions. The copy button of a serial, the button
// that edits a user and the inputs next to long names are all clipped or covered when the text takes the room.
// Each page is loaded once and checked at every browser zoom, since a zoomed page has the narrower cells.

async function atEachZoom(page: Page, check: (zoom: number) => Promise<void>): Promise<void> {
  for (const zoom of [...ZOOMS].reverse()) {
    await page.setViewportSize({ width: Math.round(SCREEN.width / zoom), height: Math.round(SCREEN.height / zoom) });
    await settle(page);
    await check(zoom);
  }
  await page.setViewportSize({ width: SCREEN.width, height: SCREEN.height });
  await settle(page);
}

const describe = (problems: ClipProblem[]): string[] => [...new Set(problems.map((p) => `${p.control}: ${p.problem}`))];

async function expectEveryControlReachable(page: Page): Promise<void> {
  await atEachZoom(page, async (zoom) => {
    expect.soft(describe(await clippedControls(page)), `${Math.round(zoom * 100)}% zoom`).toEqual([]);
  });
}

test.describe("table pages: no control is clipped or covered", () => {
  for (const route of TABLE_PAGES) {
    test(route.name, async ({ page }) => {
      await openPage(page, route.path);
      test.skip(!(await expectTableOrState(page)), "the list is empty, the page shows its empty state");
      await expectEveryControlReachable(page);
    });
  }
});

test.describe("detail pages: no control is clipped or covered", () => {
  for (const detail of DETAIL_PAGES) {
    test.describe(detail.name, () => {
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

      test("every control stays reachable at each zoom", async () => {
        test.skip(!!notOpened, notOpened);
        await expectEveryControlReachable(page);
      });
    });
  }
});

// A user name far longer than any cell: the edit and unassign buttons of the container's user row must not cover it.
const LONG_USER = "a.very.long.user.name.of.a.person.with.a.long.last.name@example-company-department.example.org";
// A serial far longer than its cell: the copy button of the container's token row must stay reachable. The token is
// injected as the container's only token, so the check has its row on the first page of the table (which pages and
// sorts by serial), whatever tokens the first container holds.
const LONG_SERIAL = "TOTP0000LONGSERIAL0000000000000000000000000000000000000000000000000001";
const LONG_SERIAL_TOKEN = {
  active: true,
  container_serial: "",
  count: 0,
  count_window: 10,
  description: "",
  failcount: 0,
  id: 999999,
  revoked: false,
  serial: LONG_SERIAL,
  sync_window: 1000,
  tokengroup: [],
  tokentype: "totp",
  user_editable: false,
  user_id: "",
  user_realm: "",
  username: ""
};

test.describe("container details with a long user name and serial", () => {
  test("the user and token rows keep their buttons clear of the text at each zoom", async ({ page }) => {
    await page.route("**/proxy/container/?container_serial=*", async (route) => {
      const response = await route.fetch();
      const body = await response.json();
      const container = body.result.value.containers[0];
      container.users = [{ user_name: LONG_USER, user_realm: "realm1", user_resolver: "resolver1", user_id: "0" }];
      container.tokens = [{ ...LONG_SERIAL_TOKEN, container_serial: container.serial }];
      await route.fulfill({ response, json: body });
    });
    await openPage(page, "containers");
    test.skip((await page.locator("tr.mat-mdc-row").count()) === 0, "no container to open");
    await page.locator("tr.mat-mdc-row td.mat-column-serial").locator("a").first().click();
    await page.waitForLoadState("networkidle");
    await settleContent(page);
    await expect(page.getByText(LONG_USER)).toBeVisible();
    const serialCell = page
      .locator("app-container-details-token-table td.mat-column-serial")
      .filter({ hasText: LONG_SERIAL });
    await expect(serialCell.locator("app-copy-button button")).toHaveCount(1);
    await expectEveryControlReachable(page);
  });
});

// The realm select and the user input of the User card's assign form fill the form up to their own maximum width
// (--input-width-m) and stay inside the card at each zoom. Only opens the form; nothing is saved.
test.describe("container details, choosing a user", () => {
  test("the realm and user fields fill the assign form at each zoom", async ({ page }) => {
    await page.route("**/proxy/container/?container_serial=*", async (route) => {
      const response = await route.fetch();
      const body = await response.json();
      body.result.value.containers[0].users = [];
      await route.fulfill({ response, json: body });
    });
    await openPage(page, "containers");
    test.skip((await page.locator("tr.mat-mdc-row").count()) === 0, "no container to open");
    await page.locator("tr.mat-mdc-row td.mat-column-serial").locator("a").first().click();
    await page.waitForLoadState("networkidle");
    await settleContent(page);
    await page.getByRole("button", { name: "Assign User" }).click();
    const form = page.locator("app-details-user-card .user-assign-form");
    await expect(form.locator("mat-form-field").filter({ hasText: "Enter User" })).toBeVisible();

    await atEachZoom(page, async (zoom) => {
      const sizes = await form.evaluate((formElement) => {
        const style = getComputedStyle(formElement);
        const formRect = formElement.getBoundingClientRect();
        const card = formElement.closest("app-details-card")!.getBoundingClientRect();
        return {
          room: formRect.width - parseFloat(style.paddingLeft) - parseFloat(style.paddingRight),
          cardRight: card.right,
          fields: Array.from(formElement.querySelectorAll("mat-form-field")).map((field) => {
            const rect = field.getBoundingClientRect();
            const label = field.querySelector("mat-label")!.textContent!.trim();
            return { label, width: rect.width, right: rect.right };
          })
        };
      });
      const label = `${Math.round(zoom * 100)}% zoom`;
      expect.soft(sizes.fields.length, `${label}: realm and user field`).toBe(2);
      for (const field of sizes.fields) {
        const fill = `${label}: ${field.label} is ${field.width}px in ${sizes.room}px of room`;
        expect.soft(Math.abs(field.width - Math.min(sizes.room, 240)), fill).toBeLessThanOrEqual(1);
        const inside = `${label}: ${field.label} ends inside the card`;
        expect.soft(field.right, inside).toBeLessThanOrEqual(sizes.cardRight + 0.5);
      }
    });
  });
});
