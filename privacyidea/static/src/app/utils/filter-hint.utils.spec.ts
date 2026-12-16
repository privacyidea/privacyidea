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
import { filterColumnHint, filterInputHint, filterMatchTooltip } from "./filter-hint.utils";

describe("filterInputHint", () => {
  it("only states what the placeholder does not already show", () => {
    expect(filterInputHint()).toBe(
      `Use * as a wildcard, or start a value with = to match it exactly.\n` +
        `Quote values that contain spaces or a colon, e.g. description: "my note".\n` +
        `Case-insensitive`
    );
  });

  it("hedges the case note where the backend does not normalise case", () => {
    expect(filterInputHint({ mayBeCaseSensitive: true })).toBe(
      `Use * as a wildcard, or start a value with = to match it exactly.\n` +
        `Quote values that contain spaces or a colon, e.g. description: "my note".\n` +
        `Mostly case-insensitive`
    );
  });

  it("omits the case note when not requested", () => {
    expect(filterInputHint({ includeCaseNote: false })).toBe(
      `Use * as a wildcard, or start a value with = to match it exactly.\n` +
        `Quote values that contain spaces or a colon, e.g. description: "my note".`
    );
  });

  it("joins the sentences on one line with a custom separator", () => {
    expect(filterInputHint({ includeCaseNote: false, separator: " " })).toBe(
      `Use * as a wildcard, or start a value with = to match it exactly. ` +
        `Quote values that contain spaces or a colon, e.g. description: "my note".`
    );
  });
});

describe("filterColumnHint", () => {
  it("names partial matching where the value is wrapped in wildcards", () => {
    expect(filterColumnHint("Description", { exactMatch: false, isBoolean: false })).toBe(
      "Filter by Description\npartial match"
    );
  });

  it("names exact matching only where it applies", () => {
    expect(filterColumnHint("Realm", { exactMatch: true, isBoolean: false })).toBe("Filter by Realm\nexact match");
  });

  it("hedges keywords the database decides on", () => {
    expect(filterColumnHint("Serial", { exactMatch: false, isBoolean: false, caseNote: "usually-insensitive" })).toBe(
      "Filter by Serial\npartial match, usually case-insensitive"
    );
  });

  it("warns about keywords that are usually case-sensitive", () => {
    expect(filterColumnHint("infokey", { exactMatch: true, isBoolean: false, caseNote: "usually-sensitive" })).toBe(
      "Filter by infokey\nexact match, usually case-sensitive"
    );
  });

  it("states plain case sensitivity", () => {
    expect(filterColumnHint("x", { exactMatch: false, isBoolean: false, caseNote: "sensitive" })).toBe(
      "Filter by x\npartial match, case-sensitive"
    );
  });

  it("describes boolean keywords as true/false only", () => {
    expect(filterColumnHint("Active", { exactMatch: false, isBoolean: true })).toBe("Filter by Active\ntrue or false");
  });
});

describe("filterMatchTooltip", () => {
  const isExact = (key: string) => ["type", "user"].includes(key);

  it("leads the partial keywords with the table name and lists the exact ones below", () => {
    expect(filterMatchTooltip("Token", ["serial", "type", "description", "user"], isExact)).toBe(
      "Token partial match: serial, description\nExact match: type, user"
    );
  });

  it("leaves out a group without keywords", () => {
    expect(filterMatchTooltip("Token", ["serial"], isExact)).toBe("Token partial match: serial");
    expect(filterMatchTooltip("Token", ["user"], isExact)).toBe("Token exact match: user");
  });
});
