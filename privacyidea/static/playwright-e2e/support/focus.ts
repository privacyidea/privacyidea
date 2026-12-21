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

export interface FocusResult {
  // Controls inside the page content (.admin-content) whose focus changes nothing on screen.
  misses: string[];
  // How many distinct controls inside the page content were checked; the shell around it (toolbar, navigation) is
  // walked through but not counted.
  checked: number;
}

// Resolves once the page's finite animations and transitions (a focus ring fades in) have run out and the browser has
// painted the result.
const painted = (page: Page) =>
  page.evaluate(async () => {
    const finite = document.getAnimations().filter((a) => (a.effect?.getComputedTiming().iterations ?? 1) !== Infinity);
    await Promise.allSettled(finite.map((a) => a.finished));
    await new Promise<void>((done) => requestAnimationFrame(() => requestAnimationFrame(() => done())));
  });

// Closes the suggestions of the focused field with Escape, as the keyboard would; the field keeps its focus. The panel
// is attached on focus, before its suggestions arrive and show it, so an attached panel is closed whether shown or not.
async function closeSuggestions(page: Page): Promise<void> {
  if (await page.locator(".mat-mdc-autocomplete-panel").count()) {
    await page.keyboard.press("Escape");
  }
}

// Moves the focus with Tab or Shift+Tab from a field without open suggestions. The panel follows its field in the
// document, and until its suggestions arrive the field lets Tab through, so Tab would land in the panel.
async function moveFocus(page: Page, key: "Tab" | "Shift+Tab"): Promise<void> {
  await closeSuggestions(page);
  await page.keyboard.press(key);
}

// The box of the focused control once two frames in a row agree on it. A form field marks the focus of its control on
// its own box (its underline or outline), so for an input or a select inside one that box is the control.
async function settledRect(page: Page): Promise<{ x: number; y: number; width: number; height: number }> {
  const measure = () =>
    page.evaluate(
      () =>
        new Promise<{ x: number; y: number; width: number; height: number }>((done) =>
          requestAnimationFrame(() => {
            const e = document.activeElement as HTMLElement;
            const field = e.matches("input, textarea, mat-select") ? e.closest(".mat-mdc-text-field-wrapper") : null;
            const r = (field ?? e).getBoundingClientRect();
            done({ x: r.left, y: r.top, width: r.width, height: r.height });
          })
        )
    );
  let last = await measure();
  for (let i = 0; i < 30; i++) {
    const now = await measure();
    if (now.x === last.x && now.y === last.y && now.width === last.width && now.height === last.height) {
      return now;
    }
    last = now;
  }
  return last;
}

// Tabs through the page and returns the controls whose keyboard focus changes nothing on screen. A focused control
// must look different from the same control unfocused: its surroundings are captured focused, focus is taken away,
// and they are captured again; identical pixels mean no indicator. The walk goes on past the shell until `wanted`
// controls of the page content were checked or `maxStops` Tab presses were made.
export async function focusIndicatorMisses(page: Page, wanted = 40, maxStops = 150): Promise<FocusResult> {
  await page.mouse.move(0, 0);
  // A text field's blinking caret is on in one capture and off in the other; it is not a focus indicator.
  const style = await page.addStyleTag({ content: "* { caret-color: transparent !important; }" });
  const invisible: string[] = [];
  const checkedControls = new Set<string>();

  try {
    for (let i = 0; i < maxStops && checkedControls.size < wanted; i++) {
      await moveFocus(page, "Tab");
      const target = await page.evaluate(() => {
        const e = document.activeElement as HTMLElement | null;
        if (!e || e === document.body || !e.matches(":focus-visible") || !e.closest(".admin-content")) {
          return null;
        }
        e.scrollIntoView({ block: "nearest", inline: "nearest" });
        const r = e.getBoundingClientRect();
        const name = e.tagName.toLowerCase() + (e.className ? "." + String(e.className).split(" ")[0] : "");
        // The position among the page's focusable elements tells two controls of the same kind apart.
        const index = [...document.querySelectorAll(".admin-content *")].indexOf(e);
        return r.width > 0 && r.height > 0 && r.bottom > 0 && r.top < innerHeight ? { name, index } : null;
      });
      if (!target) {
        continue;
      }
      if (checkedControls.has(String(target.index))) {
        continue;
      }
      checkedControls.add(String(target.index));
      // A field with suggestions opens their panel on focus. The panel hangs below the field, inside the clip, so it is
      // closed before both captures: left in one of them, it would tell the two apart without any focus indicator.
      await closeSuggestions(page);
      // The page may still be scrolling the control into view; the clip follows it once it stands still.
      const at = await settledRect(page);
      await painted(page);
      const clip = {
        x: Math.max(0, at.x - 8),
        y: Math.max(0, at.y - 8),
        width: Math.min(at.width + 16, 1900),
        height: Math.min(at.height + 16, 400)
      };
      const focused = await page.screenshot({ clip, animations: "disabled" });
      // blur() leaves a panel open, and an open panel covers the next controls and hides their focus: one that opened
      // after the first close is closed here.
      await closeSuggestions(page);
      await page.evaluate(() => (document.activeElement as HTMLElement).blur());
      await painted(page);
      const plain = await page.screenshot({ clip, animations: "disabled" });
      if (focused.equals(plain)) {
        invisible.push(target.name);
      }
      // Back on the same control, as the keyboard would have it.
      await moveFocus(page, "Shift+Tab");
      await moveFocus(page, "Tab");
    }
  } finally {
    await style.evaluate((node) => (node as Element).remove());
  }
  return { misses: [...new Set(invisible)], checked: checkedControls.size };
}
