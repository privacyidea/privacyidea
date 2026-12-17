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
import * as fs from "fs";
import * as path from "path";

/**
 * Jest/jsdom has no layout or cascade engine for the global theme, so this suite pins the
 * selectors and the colour of the required-field marker in the SCSS source.
 */

const SCSS_PATH = path.resolve(__dirname, "_material-overrides.scss");
const scss = fs.readFileSync(SCSS_PATH, "utf8");

/** Returns the `{ ... }` body of the first rule whose header contains `needle`, brace-matched. */
function ruleBody(source: string, needle: string): string {
  const headerIndex = source.indexOf(needle);
  if (headerIndex === -1) {
    throw new Error(`Could not find rule "${needle}" in _material-overrides.scss`);
  }
  const braceStart = source.indexOf("{", headerIndex);
  let depth = 0;
  let i = braceStart;
  for (; i < source.length; i++) {
    if (source[i] === "{") depth++;
    else if (source[i] === "}") {
      depth--;
      if (depth === 0) break;
    }
  }
  return source.slice(braceStart + 1, i);
}

/** Returns the selector list (text between the previous `}` or `{` and the rule's `{`). */
function ruleHeader(source: string, needle: string): string {
  const headerIndex = source.indexOf(needle);
  if (headerIndex === -1) {
    throw new Error(`Could not find rule "${needle}" in _material-overrides.scss`);
  }
  const start = Math.max(source.lastIndexOf("}", headerIndex), source.lastIndexOf("{", headerIndex)) + 1;
  return source.slice(start, source.indexOf("{", headerIndex));
}

describe("required marker styles", () => {
  const ENABLED_VALID_MARKER =
    ".mat-mdc-form-field:not(.mat-form-field-disabled):not(.mat-form-field-invalid) " +
    ".mat-mdc-form-field-required-marker";

  it("gives the required marker of enabled, valid form fields and the shared required-marker the error colour", () => {
    const body = ruleBody(scss, ENABLED_VALID_MARKER);
    const header = ruleHeader(scss, ENABLED_VALID_MARKER);

    expect(header).toContain(ENABLED_VALID_MARKER);
    expect(header).toMatch(/(^|[\s,])\.required-marker(?=[\s,{]|$)/);
    expect(body).toContain("color: var(--mat-sys-error)");
  });

  it("has no rule for the class mat-mdc-form-field-required that Material never sets", () => {
    expect(scss).not.toContain(".mat-mdc-form-field-required .mdc-floating-label");
  });
});
