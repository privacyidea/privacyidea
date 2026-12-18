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
import { FilterValue } from "@core/models/filter_value/filter_value";
import { MockTokenService } from "@testing/mock-services";
import { TokenColumnFilter } from "./token-column-filter";

describe("TokenColumnFilter", () => {
  let tokenService: MockTokenService;
  let columnFilter: TokenColumnFilter;

  beforeEach(() => {
    tokenService = new MockTokenService();
    tokenService.booleanKeys = new Set(["active", "assigned"]);
    columnFilter = new TokenColumnFilter(tokenService, () => "realm1");
  });

  describe("toggle", () => {
    it.each(["active", "assigned"])("cycles the boolean keyword %s through true, false and off", (keyword) => {
      columnFilter.toggle(keyword);
      expect(tokenService.activeFilter().booleanValueOfKey(keyword)).toBe(true);

      columnFilter.toggle(keyword);
      expect(tokenService.activeFilter().booleanValueOfKey(keyword)).toBe(false);

      columnFilter.toggle(keyword);
      expect(tokenService.activeFilter().hasKey(keyword)).toBe(false);
    });

    it("adds and removes any other keyword", () => {
      columnFilter.toggle("description");
      expect(tokenService.activeFilter().hasKey("description")).toBe(true);

      columnFilter.toggle("description");
      expect(tokenService.activeFilter().hasKey("description")).toBe(false);
    });

    it("sets and removes both keys of a combined keyword together", () => {
      columnFilter.toggle("infokey & infovalue");

      expect(tokenService.activeFilter().hasKey("infokey")).toBe(true);
      expect(tokenService.activeFilter().hasKey("infovalue")).toBe(true);

      columnFilter.toggle("infokey & infovalue");

      expect(tokenService.activeFilter().hasKey("infokey")).toBe(false);
      expect(tokenService.activeFilter().hasKey("infovalue")).toBe(false);
    });

    it.each(["infokey", "infovalue"])("completes a combined keyword of which only %s is set", (present) => {
      tokenService.activeFilter.set(new FilterValue().addEntry(present, "x"));

      columnFilter.toggle("infokey & infovalue");

      expect(tokenService.activeFilter().getValueOfKey(present)).toBe("x");
      expect(tokenService.activeFilter().hasKey("infokey")).toBe(true);
      expect(tokenService.activeFilter().hasKey("infovalue")).toBe(true);
    });

    it("adds the default realm to a user filter without a realm", () => {
      columnFilter.toggle("user");

      expect(tokenService.activeFilter().hasKey("user")).toBe(true);
      expect(tokenService.activeFilter().getValueOfKey("realm")).toBe("realm1");
    });

    it("keeps a realm the filter already has when the user filter is set", () => {
      tokenService.activeFilter.set(new FilterValue().addEntry("realm", "sub"));

      columnFilter.toggle("user");

      expect(tokenService.activeFilter().getValueOfKey("realm")).toBe("sub");
    });
  });

  describe("onFilterInput", () => {
    const typed = (value: string) => ({ target: { value } }) as unknown as Event;

    it("applies typed input once the user stops typing", () => {
      const event = typed("type: hotp");

      columnFilter.onFilterInput(event);

      expect(tokenService.handleFilterInput).toHaveBeenCalledWith(event);
      expect(columnFilter.waitsForEnter()).toBe(false);
    });

    it.each(["user: bob", "serial: X realm: other", "USER: bob"])("waits for Enter while '%s' is typed", (value) => {
      columnFilter.onFilterInput(typed(value));

      expect(tokenService.handleFilterInput).not.toHaveBeenCalled();
      expect(columnFilter.waitsForEnter()).toBe(true);
    });

    it("stops waiting once Enter applied the typed user", () => {
      columnFilter.onFilterInput(typed("user: bob"));

      tokenService.activeFilter.set(new FilterValue({ value: "user: bob" }));

      expect(columnFilter.waitsForEnter()).toBe(false);
    });
  });

  describe("focusInput", () => {
    const nextTick = () => new Promise((resolve) => setTimeout(resolve, 0));
    let input: HTMLInputElement;

    beforeEach(() => {
      input = document.createElement("input");
      document.body.appendChild(input);
    });

    afterEach(() => input.remove());

    it("puts the cursor behind the user keyword, before the realm that follows it", async () => {
      columnFilter.toggle("user");
      input.value = "serial: X user: realm: realm1";

      columnFilter.focusInput(input, "user");
      await nextTick();

      expect(document.activeElement).toBe(input);
      expect(input.selectionStart).toBe("serial: X user: ".length);
      expect(input.selectionEnd).toBe("serial: X user: ".length);
    });

    it.each<{ name: string; keyword: string; toggles: number }>([
      { name: "another keyword", keyword: "serial", toggles: 1 },
      { name: "a removed user keyword", keyword: "user", toggles: 2 }
    ])("only focuses the input for $name", async ({ keyword, toggles }) => {
      for (let i = 0; i < toggles; i++) {
        columnFilter.toggle(keyword);
      }
      input.value = "serial: X realm: realm1";
      const setSelectionRange = jest.spyOn(input, "setSelectionRange");

      columnFilter.focusInput(input, keyword);
      await nextTick();

      expect(document.activeElement).toBe(input);
      expect(setSelectionRange).not.toHaveBeenCalled();
    });

    it("does nothing without an input", () => {
      expect(() => columnFilter.focusInput(undefined, "user")).not.toThrow();
    });
  });

  describe("iconName", () => {
    it.each<{ filter: FilterValue; keyword: string; icon: string }>([
      { filter: new FilterValue(), keyword: "active", icon: "filter_alt" },
      { filter: new FilterValue().addEntry("active", "true"), keyword: "active", icon: "screen_rotation_alt" },
      { filter: new FilterValue().addEntry("assigned", "false"), keyword: "assigned", icon: "filter_alt_off" },
      { filter: new FilterValue(), keyword: "description", icon: "filter_alt" },
      { filter: new FilterValue().addEntry("description", "foo"), keyword: "description", icon: "filter_alt_off" },
      { filter: new FilterValue().addEntry("infokey", "a"), keyword: "infokey & infovalue", icon: "filter_alt" },
      {
        filter: new FilterValue().addEntry("infokey", "a").addEntry("infovalue", "b"),
        keyword: "infokey & infovalue",
        icon: "filter_alt_off"
      }
    ])("shows $icon for $keyword in '$filter.filterString'", ({ filter, keyword, icon }) => {
      tokenService.activeFilter.set(filter);

      expect(columnFilter.iconName(keyword)).toBe(icon);
    });
  });

  it("splits a multi-value keyword into its values", () => {
    tokenService.activeFilter.set(new FilterValue({ value: "type: hotp,totp" }));
    expect(columnFilter.selectedValues("type")).toEqual(["hotp", "totp"]);

    tokenService.activeFilter.set(new FilterValue());
    expect(columnFilter.selectedValues("type")).toEqual([]);
  });

  it("writes several values comma-separated and drops the keyword when none is left", () => {
    columnFilter.setValues("tokenrealm", ["realm1", "realm2"]);
    expect(tokenService.activeFilter().getValueOfKey("tokenrealm")).toBe("realm1,realm2");

    columnFilter.setValues("tokenrealm", []);
    expect(tokenService.activeFilter().hasKey("tokenrealm")).toBe(false);
  });

  it("sets one value and removes the keyword for an empty value", () => {
    columnFilter.setValue("realm", "realmB");
    expect(tokenService.activeFilter().getValueOfKey("realm")).toBe("realmB");

    columnFilter.setValue("realm", "");
    expect(tokenService.activeFilter().hasKey("realm")).toBe(false);
  });
});
