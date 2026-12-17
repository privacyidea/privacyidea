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
import { provideHttpClient } from "@angular/common/http";
import { provideHttpClientTesting } from "@angular/common/http/testing";
import { signal } from "@angular/core";
import { TestBed } from "@angular/core/testing";
import { FilterValue } from "@core/models/filter_value/filter_value";
import { AuthService, JwtData } from "@services/auth/auth.service";
import { ContainerDetailToken } from "@services/container/container.service";
import { TableCellValue, TableUtilsService } from "./table-utils.service";
import { TokenService } from "@services/token/token.service";
import { MockTokenService } from "@testing/mock-services";

describe("TableUtilsService", () => {
  let service: TableUtilsService;
  let authService: AuthService;

  beforeEach(() => {
    TestBed.resetTestingModule();
    TestBed.configureTestingModule({
      providers: [
        TableUtilsService,
        provideHttpClient(),
        provideHttpClientTesting(),
        { provide: TokenService, useClass: MockTokenService }
      ]
    });
    service = TestBed.inject(TableUtilsService);
    authService = TestBed.inject(AuthService);
  });

  it("should be created", () => {
    expect(service).toBeTruthy();
  });

  describe("toggleKeywordInFilter", () => {
    it("adds a missing keyword placeholder", () => {
      // expect(service.toggleKeywordInFilter("", "username")).toBe("username: ");
      expect(service.toggleKeywordInFilter({ keyword: "username", currentValue: new FilterValue() }).filterString).toBe(
        "username: "
      );
    });

    it("removes an existing keyword (idempotent)", () => {
      const once = service.toggleKeywordInFilter({
        keyword: "username",
        currentValue: new FilterValue({ value: "username: " })
      }).filterString;
      expect(once).toBe("");
      const twice = service.toggleKeywordInFilter({
        keyword: "machineid & resolver",
        currentValue: new FilterValue({ value: "machineid: 1 resolver: x" })
      }).filterString;
      expect(twice).toBe("");
    });

    it("adds a composite keyword placeholder", () => {
      const value = service.toggleKeywordInFilter({
        keyword: "machineid & resolver",
        currentValue: new FilterValue()
      }).filterString;
      expect(value).toBe("machineid: resolver: ");
    });
  });

  describe("toggleBooleanInFilter", () => {
    it("cycles through true → false → (removed)", () => {
      const step1 = service.toggleBooleanInFilter({
        keyword: "active",
        currentValue: new FilterValue()
      });
      expect(step1.filterString).toBe("active: true");
      const step2 = service.toggleBooleanInFilter({
        keyword: "active",
        currentValue: step1
      });
      expect(step2.filterString).toBe("active: false");
      const step3 = service.toggleBooleanInFilter({
        keyword: "active",
        currentValue: step2
      });
      expect(step3.filterString).toBe("");
    });

    it("converts non‑boolean value to true", () => {
      const out = service.toggleBooleanInFilter({
        keyword: "flag",
        currentValue: new FilterValue({ value: "flag: maybe" })
      });
      expect(out.filterString).toBe("flag: true");
    });
  });

  describe("canToggleActive", () => {
    const grant = (rights: string[]): void =>
      authService.jwtData.set({
        username: "",
        realm: "",
        nonce: "",
        role: "",
        authtype: "",
        exp: 0,
        rights
      } as JwtData);

    it("needs the disable right for an active token and the enable right for an inactive one", () => {
      grant(["disable"]);
      expect(service.canToggleActive({ active: true })).toBe(true);
      expect(service.canToggleActive({ active: false })).toBe(false);

      grant(["enable"]);
      expect(service.canToggleActive({ active: true })).toBe(false);
      expect(service.canToggleActive({ active: false })).toBe(true);
    });

    it("refuses revoked and locked tokens and rows without an active state", () => {
      grant(["enable", "disable"]);
      expect(service.canToggleActive({ active: true, revoked: true })).toBe(false);
      expect(service.canToggleActive({ active: true, locked: true })).toBe(false);
      expect(service.canToggleActive({ active: "" })).toBe(false);
    });
  });

  describe("getClassForColumn", () => {
    it("returns highlight-disabled when locked", () => {
      expect(service.getClassForColumn("any", { locked: true })).toBe("highlight-disabled");
    });

    it("returns the correct class for active column", () => {
      // No enable / disable rights
      expect(service.getClassForColumn("active", { active: true })).toBe("highlight-true");
      expect(service.getClassForColumn("active", { active: false })).toBe("highlight-false");
      // Allow enable / disable
      const jwtData = {
        username: "",
        realm: "",
        nonce: "",
        role: "",
        authtype: "",
        exp: 0,
        rights: ["disable", "enable"]
      };
      authService.jwtData.set(jwtData as JwtData);
      expect(service.getClassForColumn("active", { active: true })).toBe("highlight-true-clickable");
      expect(service.getClassForColumn("active", { active: false })).toBe("highlight-false-clickable");
    });

    it("marks the active state clickable only in the direction the rights allow", () => {
      authService.jwtData.set({ ...authService.jwtData(), rights: ["disable"] } as JwtData);
      expect(service.getClassForColumn("active", { active: true })).toBe("highlight-true-clickable");
      expect(service.getClassForColumn("active", { active: false })).toBe("highlight-false");
    });

    it("returns the correct class for failcount column", () => {
      expect(service.getClassForColumn("failcount", { failcount: 0, maxfail: 5 })).toBe("highlight-true");
      // reset not allowed
      expect(service.getClassForColumn("failcount", { failcount: 2, maxfail: 5 })).toBe("highlight-warning");
      expect(service.getClassForColumn("failcount", { failcount: 5, maxfail: 5 })).toBe("highlight-false");
      // Allow reset failcount
      const jwtData = {
        username: "",
        realm: "",
        nonce: "",
        role: "",
        authtype: "",
        exp: 0,
        rights: ["reset"]
      };
      authService.jwtData.set(jwtData as JwtData);
      expect(service.getClassForColumn("failcount", { failcount: 2, maxfail: 5 })).toBe("highlight-warning-clickable");
      expect(service.getClassForColumn("failcount", { failcount: 5, maxfail: 5 })).toBe("highlight-false-clickable");
    });

    it('returns "" when failcount is empty string', () => {
      expect(service.getClassForColumn("failcount", { failcount: "", maxfail: 5 })).toBe("");
    });

    it('returns "" when active is undefined', () => {
      expect(service.getClassForColumn("active", { active: undefined })).toBe("");
    });
  });

  describe("getDisplayText", () => {
    it.each([
      [{ active: true }, "Active"],
      [{ active: false }, "Deactivated"],
      [{ active: true, locked: true }, "Locked"],
      [{ active: false, revoked: true }, "Revoked"],
      [{ active: "" }, ""]
    ])('maps element → "%s"', (element, expected) => {
      expect(service.getDisplayText("active", element)).toBe(expected);
    });

    const rolloutStateCases: [string, string][] = [
      ["clientwait", "Client wait"],
      ["pending", "Pending"],
      ["enrolled", "Enrolled"],
      ["mystery", "mystery"]
    ];
    it.each(rolloutStateCases)('maps rollout_state "%s" → "%s"', (state, expected) => {
      expect(service.getDisplayText("rollout_state", { rollout_state: state })).toBe(expected);
    });

    it("returns an empty string for a rollout_state that is not a string", () => {
      expect(service.getDisplayText("rollout_state", {})).toBe("");
    });

    const tokenTypeCases: [string, string][] = [
      ["hotp", "HOTP"],
      ["applspec", "Application Specific Password"],
      ["pw", "Static Password"],
      ["mystery", "mystery"]
    ];
    it.each(tokenTypeCases)('maps tokentype "%s" → "%s"', (tokenType, expected) => {
      expect(service.getDisplayText("tokentype", { tokentype: tokenType })).toBe(expected);
    });

    it("returns an empty string for a missing tokentype", () => {
      expect(service.getDisplayText("tokentype", {})).toBe("");
    });

    const auditCellCases: [string, TableCellValue, string][] = [
      ["success", true, "Yes"],
      ["success", false, "No"],
      ["success", 1, "Yes"],
      ["success", 0, "No"],
      ["authentication", "accept", "Accept"],
      ["authentication", "challenge", "Challenge"],
      ["authentication", "reject", "Reject"],
      ["authentication", "declined", "Declined"],
      ["authentication", "DECLINED", "Declined"],
      ["authentication", "mystery", "mystery"],
      ["action", "/auth", "/auth"],
      ["success", "", ""],
      ["success", null, ""],
      ["success", undefined, ""]
    ];
    it.each(auditCellCases)('maps "%s" = %s → "%s"', (key, value, expected) => {
      expect(service.getDisplayText(key, { [key]: value })).toBe(expected);
    });

    it("returns raw value for non‑special column", () => {
      expect(service.getDisplayText("name", { name: "bob" })).toBe("bob");
    });

    it("renders a column named like an Object member as a raw cell", () => {
      expect(service.getDisplayText("constructor", { constructor: "acme" })).toBe("acme");
      expect(service.getDisplayText("toString", {})).toBe("");
    });
  });

  describe("getTooltipForColumn", () => {
    it("returns tooltip for active column", () => {
      expect(service.getTooltipForColumn("active", { active: true })).toBe("Deactivate Token");
      expect(service.getTooltipForColumn("active", { active: false })).toBe("Activate Token");
    });

    it("returns Locked / Revoked first", () => {
      expect(service.getTooltipForColumn("active", { locked: true })).toBe("Locked");
      expect(service.getTooltipForColumn("failcount", { revoked: true })).toBe("Revoked");
    });

    it('returns empty string when active = ""', () => {
      expect(service.getTooltipForColumn("active", { active: "" })).toBe("");
    });

    it("returns Reset Fail Counter only when failcount > 0", () => {
      expect(service.getTooltipForColumn("failcount", { failcount: 3 })).toBe("Reset Fail Counter");
      expect(service.getTooltipForColumn("failcount", { failcount: 0 })).toBe("");
    });
  });

  describe("getSpanClassForKey", () => {
    it.each([
      [{ key: "success", value: "" }, ""],
      [{ key: "success", value: true }, "highlight-true"],
      [{ key: "success", value: false }, "highlight-false"],
      [{ key: "description", value: "x" }, "details-table-item details-description"],
      [{ key: "active", value: "" }, ""],
      [{ key: "active", value: true }, "highlight-true"],
      [{ key: "active", value: false }, "highlight-false"],
      [{ key: "failcount", value: "", maxfail: 5 }, ""],
      [{ key: "failcount", value: 0, maxfail: 5 }, "highlight-true"],
      [{ key: "failcount", value: 2, maxfail: 5 }, "highlight-warning"],
      [{ key: "failcount", value: 5, maxfail: 5 }, "highlight-false"],
      [{ key: "other", value: null }, "details-table-item"]
    ])("maps %o → %s", (args, expected) => {
      expect(service.getSpanClassForKey(args)).toBe(expected);
    });
  });

  describe("column classes", () => {
    it.each([
      ["description", "details-scrollable-container"],
      ["maxfail", "details-value"],
      ["count_window", "details-value"],
      ["sync_window", "details-value"],
      ["other", ""]
    ])('getDivClassForKey("%s") → "%s"', (key, expected) => {
      expect(service.getDivClassForKey(key)).toBe(expected);
    });

    it.each([
      ["active", "flex-center"],
      ["failcount", "flex-center"],
      ["realms", "table-scroll-container"],
      ["description", "table-scroll-container"],
      ["xyz", "flex-center-vertical"]
    ])('getClassForColumnKey("%s") → "%s"', (col, expected) => {
      expect(service.getClassForColumnKey(col)).toBe(expected);
    });

    it('getChildClassForColumnKey returns "scroll-item" only for scroll containers', () => {
      expect(service.getChildClassForColumnKey("realms")).toBe("scroll-item");
      expect(service.getChildClassForColumnKey("active")).toBe("");
    });

    it('getTdClassForKey("description") has no fixed row height', () => {
      expect(service.getTdClassForKey("description")).toEqual(["details-value-cell-width"]);
    });

    it.each([
      ["realms", "details-row-height-tall"],
      ["tokengroup", "details-row-height-tall"],
      ["id", "details-row-height"]
    ])('getTdClassForKey("%s") includes %s', (key, expectedPart) => {
      expect(service.getTdClassForKey(key)).toContain(expectedPart);
    });

    it.each([
      ["active", false, "highlight-true"],
      ["disabled", false, "highlight-false"],
      ["damaged", false, "highlight-false"],
      ["lost", false, "highlight-false"],
      ["other", false, ""],
      ["active", true, "highlight-true-clickable"],
      ["disabled", true, "highlight-false-clickable"],
      ["damaged", true, "highlight-false-clickable"],
      ["lost", true, "highlight-false-clickable"],
      ["other", true, ""]
    ])('getSpanClassForState("%s", %s) → %s', (state, clickable, expected) => {
      expect(service.getSpanClassForState(state, clickable)).toBe(expected);
    });
  });

  describe("getSortIcon", () => {
    it.each([
      ["serial", { active: "serial", direction: "asc" as const }, "keyboard_arrow_upward"],
      ["serial", { active: "serial", direction: "desc" as const }, "keyboard_arrow_downward"],
      ["serial", { active: "serial", direction: "" as const }, "unfold_more"],
      ["serial", { active: "other", direction: "asc" as const }, "unfold_more"]
    ])('getSortIcon("%s", %o) → %s', (columnKey, sort, expected) => {
      expect(service.getSortIcon(columnKey, sort)).toBe(expected);
    });
  });

  describe("ariaSort", () => {
    it.each([
      ["serial", { active: "serial", direction: "asc" as const }, "ascending"],
      ["serial", { active: "serial", direction: "desc" as const }, "descending"],
      ["serial", { active: "serial", direction: "" as const }, "none"],
      ["serial", { active: "other", direction: "asc" as const }, "none"]
    ])('ariaSort("%s", %o) → %s', (columnKey, sort, expected) => {
      expect(service.ariaSort(columnKey, sort)).toBe(expected);
    });
  });

  it.each([
    ["active", "Active"],
    ["disabled", "Deactivated"],
    ["lost", "Lost"],
    ["damaged", "Damaged"],
    ["mystery", "mystery"]
  ])('getDisplayTextForState("%s") → %s', (state, expected) => {
    expect(service.getDisplayTextForState(state)).toBe(expected);
  });

  describe("clientsideSortTokenData", () => {
    const makeToken = (overrides: Partial<ContainerDetailToken> & Record<string, unknown> = {}) =>
      ({
        active: true,
        container_serial: "C1",
        count: 0,
        count_window: 0,
        description: "",
        failcount: 0,
        id: 0,
        revoked: false,
        serial: "",
        sync_window: 0,
        tokengroup: [],
        tokentype: "hotp",
        user_editable: false,
        user_id: "",
        user_realm: "",
        username: "",
        ...overrides
      }) as unknown as ContainerDetailToken;

    it("returns the input untouched when direction is empty", () => {
      const data = [makeToken({ serial: "B" }), makeToken({ serial: "A" })];
      const result = service.clientsideSortTokenData(data, { active: "serial", direction: "" });
      expect(result).toBe(data);
      expect(result.map((t) => t.serial)).toEqual(["B", "A"]);
    });

    it("sorts ascending by the chosen key (case-insensitive)", () => {
      const data = [makeToken({ serial: "beta" }), makeToken({ serial: "Alpha" }), makeToken({ serial: "gamma" })];
      const result = service.clientsideSortTokenData(data, { active: "serial", direction: "asc" });
      expect(result.map((t) => t.serial)).toEqual(["Alpha", "beta", "gamma"]);
    });

    it("sorts descending by the chosen key", () => {
      const data = [
        makeToken({ description: "banana" }),
        makeToken({ description: "apple" }),
        makeToken({ description: "cherry" })
      ];
      const result = service.clientsideSortTokenData(data, { active: "description", direction: "desc" });
      expect(result.map((t) => t.description)).toEqual(["cherry", "banana", "apple"]);
    });

    it("treats undefined / null values as empty strings (sorted first ascending)", () => {
      const data = [
        makeToken({ serial: "x", resolver: "zeta" }),
        makeToken({ serial: "y", resolver: undefined }),
        makeToken({ serial: "z", resolver: "alpha" })
      ];
      const result = service.clientsideSortTokenData(data, { active: "resolver", direction: "asc" });
      expect(result.map((t) => t.serial)).toEqual(["y", "z", "x"]);
    });

    it("sorts numeric fields by their stringified value", () => {
      const data = [makeToken({ failcount: 2 }), makeToken({ failcount: 10 }), makeToken({ failcount: 1 })];
      const result = service.clientsideSortTokenData(data, { active: "failcount", direction: "asc" });
      expect(result.map((t) => t.failcount)).toEqual([1, 10, 2]);
    });

    it("mutates and returns the same array reference", () => {
      const data = [makeToken({ serial: "b" }), makeToken({ serial: "a" })];
      const result = service.clientsideSortTokenData(data, { active: "serial", direction: "asc" });
      expect(result).toBe(data);
    });
  });

  describe("onSortButtonClick", () => {
    it("cycles a column through ascending -> descending -> cleared (default serial fallback)", () => {
      const sort = signal({ active: "serial", direction: "asc" as const });

      service.onSortButtonClick("event_type", sort);
      expect(sort()).toEqual({ active: "event_type", direction: "asc" });

      service.onSortButtonClick("event_type", sort);
      expect(sort()).toEqual({ active: "event_type", direction: "desc" });

      service.onSortButtonClick("event_type", sort);
      expect(sort()).toEqual({ active: "serial", direction: "asc" });
    });

    it("uses the provided fallback when clearing", () => {
      const sort = signal({ active: "timestamp", direction: "desc" as const });
      const fallback = { active: "timestamp", direction: "" as const };

      service.onSortButtonClick("event_type", sort, fallback);
      service.onSortButtonClick("event_type", sort, fallback);
      service.onSortButtonClick("event_type", sort, fallback);
      expect(sort()).toEqual({ active: "timestamp", direction: "" });
    });

    it("switching to a different column restarts at ascending", () => {
      const sort = signal({ active: "event_type", direction: "desc" as const });

      service.onSortButtonClick("username", sort);
      expect(sort()).toEqual({ active: "username", direction: "asc" });
    });
  });
});
