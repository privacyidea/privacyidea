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
import { BASE_URL } from "./env";

// Opens a page and waits until its content (table, form or panel) has rendered and settled.
export async function openPage(page: Page, path: string): Promise<void> {
  await page.goto(path, { waitUntil: "networkidle" });
  await expectAdminPage(page);
  await settleContent(page);
}

// Waits until the page that is loaded has drawn its content, then makes it wear the emulated theme.
export async function settleContent(page: Page): Promise<void> {
  await waitForData(page);
  await settle(page);
  await forceTheme(page);
}

// Asserts that the browser ended on `path` and not on the login page or another page that the app redirected to.
export async function expectPath(page: Page, path: string): Promise<void> {
  await expect(page).not.toHaveURL(/\/login/);
  await expect(page).toHaveURL(new RegExp(`/${path.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}/?$`));
}

// Waits until the loading indicators are gone. They come and go with the data; a page measured while one shows is not
// the settled page.
export async function waitForData(page: Page): Promise<void> {
  await expect(page.locator("mat-spinner, mat-progress-spinner, mat-progress-bar")).toHaveCount(0, { timeout: 15_000 });
}

// How far the page itself scrolls sideways, in CSS px.
export async function sideways(page: Page): Promise<number> {
  return page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
}

// Asserts the page is an admin page and not the login a lost session redirects to, which would pass every check for
// the wrong page.
export async function expectAdminPage(page: Page): Promise<void> {
  await expect(page).not.toHaveURL(/\/login/);
  await expect(page.locator(".admin-content").first()).toBeVisible();
}

// Makes the page wear the theme the browser emulates (colorScheme of the test). The app applies the theme stored with
// the user ahead of prefers-color-scheme, so without this a "dark" run audits whatever the stored setting is. The
// classes on <html> are the ones ThemeService sets (light / dark, which carry color-scheme and the theme tokens);
// nothing is written to the backend. Asserts that the page really renders in that theme.
export async function forceTheme(page: Page): Promise<void> {
  const scheme = await page.evaluate(() => {
    const wanted = matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light";
    const root = document.documentElement;
    root.classList.remove("light", "dark", "system");
    root.classList.add(wanted);
    return wanted;
  });
  // Forced colors replace the page's colours with system colors; only the classes can be asserted then.
  const forced = await page.evaluate(() => matchMedia("(forced-colors: active)").matches);
  await expect
    .poll(
      () =>
        page.evaluate(() => {
          const root = document.documentElement;
          // The body's own background, or the root's where the body is transparent.
          const paint =
            [document.body, root]
              .map((e) => getComputedStyle(e).backgroundColor)
              .find((c) => !/rgba\(.*,\s*0\)$/.test(c)) ?? "rgb(255, 255, 255)";
          const [r, g, b] = (paint.match(/[\d.]+/g) ?? ["255", "255", "255"]).map(Number);
          const luminance = (0.2126 * r + 0.7152 * g + 0.0722 * b) / 255;
          return {
            classes: ["light", "dark", "system"].filter((c) => root.classList.contains(c)),
            colorScheme: getComputedStyle(root).colorScheme,
            background: luminance < 0.5 ? "dark" : "light"
          };
        }),
      { message: `the page renders in the ${scheme} theme` }
    )
    .toEqual(
      forced
        ? expect.objectContaining({ classes: [scheme] })
        : { classes: [scheme], colorScheme: scheme, background: scheme }
    );
}

// Waits until the page has laid itself out after a change of size or state, including what the observers
// (ResizeObserver, the paginator's compact range) change in answer: until the size of the document and of the main
// content stays the same for three animation frames in a row, at most two seconds.
export async function settle(page: Page): Promise<void> {
  await page.evaluate(
    () =>
      new Promise<void>((resolve) => {
        const deadline = performance.now() + 2_000;
        const measure = () => {
          const main = document.querySelector("main")?.getBoundingClientRect();
          const root = document.documentElement;
          return [root.scrollWidth, root.scrollHeight, main?.width, main?.height].join();
        };
        let last = "";
        let stable = 0;
        const frame = () => {
          const now = measure();
          stable = now === last ? stable + 1 : 0;
          last = now;
          if (stable >= 3 || performance.now() > deadline) {
            resolve();
          } else {
            requestAnimationFrame(frame);
          }
        };
        requestAnimationFrame(frame);
      })
  );
}

// For a page that is a table page: whether it shows its table (true) or the panel of an empty or failed list (false).
// A page with neither has lost its content, which fails the test instead of skipping it.
export async function expectTableOrState(page: Page): Promise<boolean> {
  const table = await showsTable(page);
  if (!table) {
    expect(
      await page.locator(".table-state").count(),
      "a table page shows its table or a table-state panel"
    ).toBeGreaterThan(0);
  }
  return table;
}

export interface TableBox {
  card: number;
  region: number;
  table: number;
  rows: number;
}

export async function showsTable(page: Page): Promise<boolean> {
  return (await page.locator(".table-scroll-region table").count()) > 0;
}

// Widths of the page's table card, its scroll region and the table, in whole pixels.
export async function measureTable(page: Page): Promise<TableBox> {
  return page.evaluate(() => {
    const region = document.querySelector<HTMLElement>(".table-scroll-region")!;
    const table = region.querySelector("table")!;
    const w = (e: Element) => Math.round(e.getBoundingClientRect().width);
    return {
      card: w(region.parentElement!),
      region: w(region),
      table: w(table),
      rows: region.querySelectorAll("tr.mat-mdc-row").length
    };
  });
}

// Forces the sticky-header state the way ScrollEdgesDirective does once a table scrolls, so it shows even on
// a table with too few rows to scroll.
export async function setSticky(page: Page, on: boolean): Promise<void> {
  await page.evaluate((on) => {
    const region = document.querySelector(".table-scroll-region")!;
    region.classList.toggle("scrolled-from-top", on);
    region.classList.toggle("controls-collapsed", on);
  }, on);
  await settle(page);
}

export function filterInput(page: Page) {
  return page.locator(".filter-paginator-container input, app-policy-filter input").first();
}

// Types `text` into the page's filter and applies it: the server-side filters (tokens, containers, locked users) apply
// on Enter, the others as the text changes, and Enter is harmless to those.
export async function applyFilter(page: Page, text: string): Promise<void> {
  const input = filterInput(page);
  await input.fill(text);
  await input.press("Enter");
}

// A filter that matches nothing. A search is itself audited with the serial it names, so the audit filter uses a
// keyword no request carries. The server-side filters read "keyword: value" entries and ignore plain text; the
// blocklist matches plain text against every column.
const NO_MATCH = "zzzzqq";
const NO_MATCH_FILTER: Record<string, string> = {
  tokens: `serial: ${NO_MATCH}`,
  challenges: `serial: ${NO_MATCH}`,
  containers: `container_serial: ${NO_MATCH}`,
  audit: `action: ${NO_MATCH}`,
  "authentication log": `username: ${NO_MATCH}`,
  "container templates": `name: ${NO_MATCH}`,
  "locked users": `usernames: ${NO_MATCH}`
};

// The filter text that leaves the table page `name` without a row.
export function noMatchFilter(name: string): string {
  return NO_MATCH_FILTER[name] ?? NO_MATCH;
}

// Backend calls the shell of the app needs to render at all; everything else a page loads can be held or failed.
const SHELL_ENDPOINTS = [
  "config",
  "auth/rights",
  "user/settings",
  "realm",
  "defaultrealm",
  "info/integrations",
  "container/types",
  "policy/defs"
];

// The API path of a request (no query): the part after the /proxy/ prefix of the dev server, or after the root of an
// instance that serves the WebUI and the API from one origin. Null for other origins and for the WebUI's own files.
export function apiEndpoint(url: URL): string | null {
  if (url.origin !== new URL(BASE_URL).origin) {
    return null;
  }
  const path = url.pathname.replace(/^\/(proxy\/)?/, "");
  if (path === "" || path.startsWith("app/") || path.startsWith("static/") || /\.[a-z0-9]+$/i.test(path)) {
    return null;
  }
  return path;
}

// Fails ("error") or never answers ("loading") the GET requests a page loads its data with, so the page stays in the
// error or loading state of its table panel. Held requests are dropped when the test ends.
export async function holdApi(page: Page, mode: "error" | "loading"): Promise<void> {
  await page.route(
    (url) => apiEndpoint(url) !== null,
    (route) => {
      const request = route.request();
      const endpoint = apiEndpoint(new URL(request.url())) as string;
      if (request.method() !== "GET" || SHELL_ENDPOINTS.some((e) => endpoint.startsWith(e))) {
        return route.continue();
      }
      if (mode === "error") {
        return route.fulfill({
          status: 500,
          contentType: "application/json",
          body: JSON.stringify({
            result: { status: false, error: { code: 1, message: "Forced by the e2e test" } },
            id: 1
          })
        });
      }
      return undefined;
    }
  );
}

// Puts the starting point of sequential focus navigation back at the top of the document, so that the next Tab lands
// on the first control instead of the one after whatever had focus last.
export async function resetFocusStart(page: Page): Promise<void> {
  await page.evaluate(() => {
    window.scrollTo(0, 0);
    const marker = document.createElement("div");
    marker.tabIndex = -1;
    document.body.prepend(marker);
    marker.focus();
    marker.remove();
  });
}

export interface TabStop {
  // The focused element and its two nearest ancestors, e.g. "button.mdc-icon-button<div.actions<mat-card".
  id: string;
  visible: boolean;
}

// Presses Tab `presses` times from the top of the document and returns each element that took focus. A press that
// leaves focus on the body or in the browser's own UI (the end of the page, or a page that re-rendered) is skipped.
export async function tabStops(page: Page, presses: number): Promise<TabStop[]> {
  await resetFocusStart(page);
  const stops: TabStop[] = [];
  for (let i = 0; i < presses; i++) {
    await page.keyboard.press("Tab");
    const stop = await page.evaluate(() => {
      const e = document.activeElement as HTMLElement | null;
      if (!e || e === document.body) {
        return null;
      }
      const r = e.getBoundingClientRect();
      const style = getComputedStyle(e);
      const path: string[] = [];
      for (let n: HTMLElement | null = e; n && path.length < 3; n = n.parentElement) {
        path.push(
          n.tagName.toLowerCase() +
            (n.id ? "#" + n.id : "") +
            (n.className ? "." + String(n.className).split(" ")[0] : "")
        );
      }
      return {
        id: path.join("<"),
        visible: r.width > 0 && r.height > 0 && style.visibility !== "hidden" && style.display !== "none"
      };
    });
    if (stop) {
      stops.push(stop);
    }
  }
  return stops;
}

const PAGED = { count: 0, current: 1, next: null, prev: null };

// The GET request each table page loads its rows with (its API path, see apiEndpoint), what a privacyIDEA
// instance without data answers to it and, for an answer that wraps its rows in an object, the field that holds
// them. Requests of the same page for other things (realms, resolvers, filter choices) are left alone.
const EMPTY_LISTS: Record<string, { endpoint: string; value: unknown; field?: string }> = {
  tokens: { endpoint: "token/", value: { ...PAGED, tokens: [] }, field: "tokens" },
  challenges: {
    endpoint: "token/challenges/",
    value: { ...PAGED, challenges: [], redis_cache_enabled: false },
    field: "challenges"
  },
  containers: { endpoint: "container/", value: { ...PAGED, containers: [] }, field: "containers" },
  "container templates": { endpoint: "container/templates", value: { templates: [] }, field: "templates" },
  users: { endpoint: "user/", value: [] },
  resolvers: { endpoint: "resolver/", value: {} },
  policies: { endpoint: "policy/", value: [] },
  "conditional access": { endpoint: "conditionalaccess/policy", value: [] },
  "api clients": { endpoint: "clients/", value: [] },
  events: { endpoint: "event/", value: [] },
  machines: { endpoint: "machine/", value: [] },
  "machine resolvers": { endpoint: "machineresolver/", value: {} },
  "periodic tasks": { endpoint: "periodictask/", value: [] },
  audit: { endpoint: "audit/", value: { ...PAGED, auditcolumns: [], auditdata: [] }, field: "auditdata" },
  "authentication log": { endpoint: "authenticationlog/", value: { ...PAGED, auth_logs: [] }, field: "auth_logs" },
  clients: { endpoint: "client/", value: {} },
  "locked users": {
    endpoint: "conditionalaccess/lock/users",
    value: { ...PAGED, locked_users: [] },
    field: "locked_users"
  },
  blocklist: { endpoint: "conditionalaccess/blocklist", value: [] },
  "smtp servers": { endpoint: "smtpserver/", value: {} },
  "radius servers": { endpoint: "radiusserver/", value: {} },
  "sms gateways": { endpoint: "smsgateway/", value: [] },
  "privacyidea servers": { endpoint: "privacyideaserver/", value: {} },
  "ca connectors": { endpoint: "caconnector/", value: [] },
  tokengroups: { endpoint: "tokengroup/", value: {} },
  "service ids": { endpoint: "serviceid/", value: {} }
};

// Whether emptyApi knows the list endpoint of the table page `name`.
export function hasEmptyList(name: string): boolean {
  return name in EMPTY_LISTS;
}

// The list value of the table page `name` holding `rows`: in the field of a wrapped answer (with `count`, where the
// answer has one, set to the number of rows), as the list itself, or as the dictionary of a page whose endpoint
// answers with one keyed by name (no rows, [], is the empty dictionary there).
function listValue(name: string, rows: unknown[] | Record<string, unknown>): unknown {
  const list = EMPTY_LISTS[name];
  if (list.field) {
    const value = list.value as Record<string, unknown>;
    const count = Array.isArray(rows) ? rows.length : Object.keys(rows).length;
    return { ...value, [list.field]: rows, ...("count" in value ? { count } : {}) };
  }
  if (Array.isArray(rows) && rows.length === 0 && !Array.isArray(list.value)) {
    return list.value;
  }
  if (Array.isArray(list.value) !== Array.isArray(rows)) {
    throw new Error(`fakeList: the list of "${name}" is ${Array.isArray(list.value) ? "a list" : "a dictionary"}`);
  }
  return rows;
}

// Answers every GET of the API path `endpoint` (see apiEndpoint) with `value` as the result. The rest of the backend
// stays real.
export async function fakeAnswer(page: Page, endpoint: string, value: unknown): Promise<void> {
  await page.route(
    (url) => apiEndpoint(url) === endpoint,
    (route) => {
      const request = route.request();
      if (request.method() !== "GET") {
        return route.continue();
      }
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          id: 1,
          jsonrpc: "2.0",
          result: { status: true, value },
          time: 0,
          version: "e2e"
        })
      });
    }
  );
}

// Answers the list request of the table page `name` with `rows` (a dictionary for the pages whose endpoint answers
// with one), whatever page size or page it asks for, so that a test decides how many rows the table gets.
export async function fakeList(page: Page, name: string, rows: unknown[] | Record<string, unknown>): Promise<void> {
  await fakeAnswer(page, EMPTY_LISTS[name].endpoint, listValue(name, rows));
}

// Answers the list request of the table page `name` with a valid response that holds no rows, so the page shows the
// panel of an instance without data (app-table-state, status "empty"). The rest of the backend stays real.
export async function emptyApi(page: Page, name: string): Promise<void> {
  await fakeList(page, name, []);
}
