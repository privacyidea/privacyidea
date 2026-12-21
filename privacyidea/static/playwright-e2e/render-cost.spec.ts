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

// Rendering cost that grows with the data: a table page answered with more rows must not need more browser layouts
// for them. A cell that forces a layout of its own (as appScrollFocusable did before PR #6453) makes the count grow
// with the rows. The count does not depend on the speed of the machine, so it is a hard rule. The time is judged by
// how it grows, never by an absolute value: the cost of each added row may not rise by more than MAX_PER_ROW_RISE
// between the smaller and the larger sizes, which holds on any machine.

import { Browser, BrowserContext, Page, TestInfo } from "@playwright/test";
import { expect, newAdminContext } from "./support/test";
import { selfTest, SELF_PASS, SELF_USER } from "./support/self-service";
import { apiEndpoint, fakeAnswer, fakeList } from "./support/helpers";
import { choosePageSize, measureRender, RenderCost, RenderOptions, TABLE_ROWS } from "./support/render";
import { containerSerial, longWord, realmsByName, TABLE_ROWS_FOR } from "./support/perf-data";
import { BASE_URL } from "./support/env";
import { login } from "./support/session";
import { SELF_PAGES, TABLE_PAGES } from "./support/routes";

// Three sizes, ascending. Tables that draw every row of the answer (server-paginated, or without a paginator) get
// them all.
const SIZES = [25, 100, 1000];
// Each size is loaded this often and the cheapest load counts, which drops the noise of a busy machine.
const RUNS = 3;
// How many more layouts than with the smallest size the largest table may need (fonts, observers, the delayed cancel
// button).
const LAYOUT_TOLERANCE = 10;
// Proportional growth means a constant cost per added row (ratio 1 of the two slopes between the sizes). Up to 1.5 is
// measurement noise. The setup time of the page cancels out of both slopes.
const MAX_PER_ROW_RISE = 1.5;
// The 1000-row size loads three times, each load drawing all rows, the wide tables (audit) take longest.
const TEST_TIMEOUT = 300_000;
// The rows of the container tables: each container has a second, collapsed row for its details.
const CONTAINER_ROWS = "tr.example-element-row";

interface RenderTable {
  // The page as routes.ts names it.
  name: string;
  sizes: number[];
  // Makes the page's list request answer with `n` rows.
  fake: (page: Page, n: number) => Promise<void>;
  options?: RenderOptions;
  // False for the tables that paginate on the client: their 10 to 50 rows cost about as much as the noise of a load.
  timeRule?: boolean;
  // Checks the rows show what makes them expensive, after the measurement, so it does not count.
  verify?: (page: Page) => Promise<void>;
}

// A context to load one size in, and what to do with it afterwards.
type ContextFor = (n: number) => Promise<{ context: BrowserContext; release: () => Promise<void> }>;

// Answers the list request of the table page `list` with the rows of perf-data.ts.
function rowsOf(list: string): RenderTable["fake"] {
  return (page, n) => fakeList(page, list, TABLE_ROWS_FOR[list](n));
}

function table(name: string, options?: RenderOptions): RenderTable {
  return { name, sizes: SIZES, fake: rowsOf(name), options };
}

// A table that paginates on the client shows at most its largest page size, so it is measured with the page sizes
// of its paginator: every size loads the page and chooses the largest option, then counts the rows.
function paginatedTable(name: string, pageSizes: number[]): RenderTable {
  const largest = Math.max(...pageSizes);
  return {
    name,
    sizes: [pageSizes[0], largest],
    timeRule: false,
    fake: rowsOf(name),
    options: { afterLoad: (page) => choosePageSize(page, largest) }
  };
}

// The page sizes the client-paginated tables offer from their default of 10 up (TableUtilsService.pageSizeOptions is
// [5, 10, 25, 50], container templates have [5, 10, 25, 100]).
const PAGE_SIZES = [10, 25, 50];

const ADMIN_TABLES: RenderTable[] = [
  {
    ...table("tokens"),
    verify: async (page) => {
      const first = page.locator(TABLE_ROWS).first();
      await expect(first.locator(`a[href*="${containerSerial(0)}"]`).first()).toBeAttached();
      await expect(first.getByText(longWord(0), { exact: true }).first()).toBeAttached();
    }
  },
  table("challenges"),
  table("containers", { rowSelector: CONTAINER_ROWS }),
  table("audit"),
  table("authentication log"),
  table("locked users"),
  // realm/ is not in the lists of helpers.ts, because the app shell needs it; the realm table is its only user here.
  { name: "realms", sizes: SIZES, fake: (page, n) => fakeAnswer(page, "realm/", realmsByName(n)) },
  table("resolvers"),
  table("policies"),
  table("conditional access"),
  table("machine resolvers"),
  table("periodic tasks"),
  table("clients"),
  table("blocklist"),
  paginatedTable("events", PAGE_SIZES),
  paginatedTable("machines", PAGE_SIZES),
  paginatedTable("api clients", PAGE_SIZES),
  paginatedTable("smtp servers", PAGE_SIZES),
  paginatedTable("radius servers", PAGE_SIZES),
  paginatedTable("sms gateways", PAGE_SIZES),
  paginatedTable("privacyidea servers", PAGE_SIZES),
  paginatedTable("ca connectors", PAGE_SIZES),
  paginatedTable("tokengroups", PAGE_SIZES),
  paginatedTable("service ids", PAGE_SIZES),
  paginatedTable("container templates", [10, 25, 100])
];

// The self-service pages and the admin list whose endpoint and rows they share.
const SELF_TABLES: RenderTable[] = [
  { name: "self tokens", sizes: SIZES, fake: rowsOf("tokens") },
  { name: "self containers", sizes: SIZES, fake: rowsOf("containers"), options: { rowSelector: CONTAINER_ROWS } },
  { name: "self audit", sizes: SIZES, fake: rowsOf("audit") },
  { name: "self authentication log", sizes: SIZES, fake: rowsOf("authentication log") }
];

function pathOf(name: string): string {
  const route = [...TABLE_PAGES, ...SELF_PAGES].find((r) => r.name === name);
  if (!route) {
    throw new Error(`no route named "${name}"`);
  }
  return route.path;
}

// The slopes of the time over the rows between the three sizes a < b < c, (t(b) - t(a)) / (b - a) and
// (t(c) - t(b)) / (c - b) in ms per row, their ratio and the setup time of the page, t(a) - a * slope1 in ms.
// `ratio` is null when it cannot be computed (not three sizes, or a slope of zero or less, which is "noise").
function growthOf(best: Map<number, RenderCost>): { text: string; ratio: number | null } {
  const sizes = [...best.keys()].sort((x, y) => x - y);
  const ms = (n: number): number => (best.get(n) as RenderCost).taskDuration * 1000;
  const totals = sizes.map((n) => `${n} rows ${ms(n).toFixed(1)} ms`).join(", ");
  if (sizes.length !== 3) {
    return { text: `${totals}, not three sizes, no ratio`, ratio: null };
  }
  const [a, b, c] = sizes;
  const slope1 = (ms(b) - ms(a)) / (b - a);
  const slope2 = (ms(c) - ms(b)) / (c - b);
  const text = `${totals}, setup ${(ms(a) - a * slope1).toFixed(1)} ms, slope ${a}-${b} ${slope1.toFixed(3)} ms/row, slope ${b}-${c} ${slope2.toFixed(3)} ms/row`;
  if (slope1 <= 0 || slope2 <= 0) {
    return { text: `${text}, noise, ratio not computed and not checked`, ratio: null };
  }
  const ratio = slope2 / slope1;
  return { text: `${text}, ratio ${ratio.toFixed(3)}`, ratio };
}

// Loads `table` with each of its sizes RUNS times, each load on a fresh page, and requires that the cheapest load of
// the largest size needs at most LAYOUT_TOLERANCE more layouts than the one of the smallest. Then the cost of each
// added row may rise at most MAX_PER_ROW_RISE from the first to the second slope. The times and the
// ratio are reported as an annotation.
async function expectFlatLayouts(table: RenderTable, contextFor: ContextFor, testInfo: TestInfo): Promise<void> {
  const best = new Map<number, RenderCost>();
  // The sizes alternate in each round, so that a busy phase of the machine hits every size and not one size's block.
  for (let run = 0; run < RUNS; run++) {
    for (const n of table.sizes) {
      const { context, release } = await contextFor(n);
      try {
        // A fresh page per load, so the counters start with it.
        const page = await context.newPage();
        try {
          await table.fake(page, n);
          const cost = await measureRender(page, pathOf(table.name), n, table.options);
          if (run === 0) {
            await table.verify?.(page);
          }
          const before = best.get(n);
          best.set(n, {
            layouts: Math.min(before?.layouts ?? Infinity, cost.layouts),
            taskDuration: Math.min(before?.taskDuration ?? Infinity, cost.taskDuration)
          });
        } finally {
          await page.close();
        }
      } finally {
        await release();
      }
    }
  }
  const { text, ratio } =
    table.timeRule === false
      ? {
          text: `${[...best].map(([n, c]) => `${n} rows ${(c.taskDuration * 1000).toFixed(1)} ms`).join(", ")}, time rule not applied: client-paginated, at most 50 rows`,
          ratio: null
        }
      : growthOf(best);
  testInfo.annotations.push({ type: "render cost", description: text });
  const smallest = table.sizes[0];
  const largest = table.sizes[table.sizes.length - 1];
  const layoutsOfSmallest = (best.get(smallest) as RenderCost).layouts;
  const layoutsOfLargest = (best.get(largest) as RenderCost).layouts;
  testInfo.annotations.push({
    type: "layouts",
    description: `${smallest} rows ${layoutsOfSmallest}, ${largest} rows ${layoutsOfLargest}, delta ${layoutsOfLargest - layoutsOfSmallest}`
  });
  expect(
    layoutsOfLargest - layoutsOfSmallest,
    `LayoutCount(${largest}) - LayoutCount(${smallest}) = ${layoutsOfLargest} - ${layoutsOfSmallest}`
  ).toBeLessThanOrEqual(LAYOUT_TOLERANCE);
  if (ratio !== null) {
    expect(
      ratio,
      `${table.name}: the time per added row rises by more than 50 % with the rows (slope ratio = ${ratio.toFixed(3)})`
    ).toBeLessThanOrEqual(MAX_PER_ROW_RISE);
  }
}

// The administrator's session with `n` as the user page size: the users table shows that many rows of the list. The
// page size comes with the login answer, and the session keeps it encrypted, so the login answer is changed.
async function sessionWithUserPageSize(browser: Browser, n: number): Promise<string> {
  return login(
    browser,
    BASE_URL,
    process.env["E2E_USER"] ?? "admin",
    process.env["E2E_PASS"] ?? "admin",
    undefined,
    async (page) => {
      await page.route(
        (url) => apiEndpoint(url) === "auth",
        async (route) => {
          if (route.request().method() !== "POST") {
            return route.continue();
          }
          const response = await route.fetch();
          const json = await response.json();
          if (json?.result?.value) {
            json.result.value.user_page_size = n;
          }
          return route.fulfill({ response, json });
        }
      );
    }
  );
}

// One table at a time in one worker, so the times are not measured against other tables loading next to them. Mode
// "default" keeps the order without the parallelism of playwright.config.ts, and unlike "serial" a failing table does
// not skip the tables after it. A retry would measure a second time and hide a growing count behind one lucky run.
// Playwright gives tests with different worker fixtures a worker of their own, so every test of this file, the admin
// ones as well, is declared with selfTest (support/self-service.ts) and builds its admin context itself.
selfTest.describe.configure({ mode: "default", retries: 0 });
// Tracing and screenshots record DOM snapshots while the page loads, which would be measured as render time.
selfTest.use({ trace: "off", screenshot: "off" });

selfTest.describe("render cost", () => {
  for (const table of ADMIN_TABLES) {
    selfTest(`${table.name}: layout count does not grow with the rows`, async ({ browser }, testInfo) => {
      selfTest.setTimeout(TEST_TIMEOUT);
      await expectFlatLayouts(
        table,
        async () => {
          const context = await newAdminContext(browser, testInfo);
          return { context, release: () => context.close() };
        },
        testInfo
      );
    });
  }

  // The users table shows the user page size of the login, so each size logs in with its own.
  selfTest("users: layout count does not grow with the rows", async ({ browser }, testInfo) => {
    selfTest.setTimeout(TEST_TIMEOUT);
    const users: RenderTable = { name: "users", sizes: SIZES, fake: rowsOf("users") };
    await expectFlatLayouts(
      users,
      async (n) => {
        const context = await newAdminContext(browser, testInfo, await sessionWithUserPageSize(browser, n));
        return { context, release: () => context.close() };
      },
      testInfo
    );
  });
});

selfTest.describe("render cost, self-service", () => {
  // selfTest does not skip without the self-service user (support/self-service.ts), so the tests do.
  selfTest.beforeEach(() => {
    selfTest.skip(!SELF_USER || !SELF_PASS, "E2E_SELF_USER and E2E_SELF_PASS are not set");
  });

  for (const table of SELF_TABLES) {
    selfTest(`${table.name}: layout count does not grow with the rows`, async ({ context }, testInfo) => {
      selfTest.setTimeout(TEST_TIMEOUT);
      await expectFlatLayouts(table, async () => ({ context, release: async () => undefined }), testInfo);
    });
  }
});
