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

import { StringUtils } from "./string.utils";

describe("StringUtils", () => {
  it("should replace tags in template string with provided values", () => {
    const template = "Token with serial {{ serial }} successfully enrolled for user {{user}}.";
    const tagData = {
      serial: "1234",
      user: "alice"
    };
    const result = StringUtils.replaceWithTags(template, tagData);
    expect(result).toBe("Token with serial 1234 successfully enrolled for user alice.");
  });

  describe("splitFilterList", () => {
    it("should split a comma-separated value into trimmed entries", () => {
      expect(StringUtils.splitFilterList("hotp, totp ,push")).toEqual(["hotp", "totp", "push"]);
    });

    it("should return a single entry for a value without a comma", () => {
      expect(StringUtils.splitFilterList("hotp")).toEqual(["hotp"]);
    });

    it("should drop empty and asterisk-only entries", () => {
      expect(StringUtils.splitFilterList("hotp,,  ,*,***,totp")).toEqual(["hotp", "totp"]);
    });

    it("should return an empty array for empty, null or undefined input", () => {
      expect(StringUtils.splitFilterList("")).toEqual([]);
      expect(StringUtils.splitFilterList(null)).toEqual([]);
      expect(StringUtils.splitFilterList(undefined)).toEqual([]);
    });
  });

  describe("splitCommaList", () => {
    it("splits comma-separated entries, trims them and drops blanks", () => {
      expect(StringUtils.splitCommaList("PISP0001")).toEqual(["PISP0001"]);
      expect(StringUtils.splitCommaList("PISP0001, PISP0002 ,PISP0003")).toEqual(["PISP0001", "PISP0002", "PISP0003"]);
      expect(StringUtils.splitCommaList("PISP0001,,  ,")).toEqual(["PISP0001"]);
    });

    it("keeps asterisks, which are part of the entry", () => {
      expect(StringUtils.splitCommaList("*,PISP*")).toEqual(["*", "PISP*"]);
    });

    it("returns an empty array for empty, null or undefined input", () => {
      expect(StringUtils.splitCommaList("")).toEqual([]);
      expect(StringUtils.splitCommaList(null)).toEqual([]);
      expect(StringUtils.splitCommaList(undefined)).toEqual([]);
    });
  });

  describe("splitOnce", () => {
    it("should split at the first occurrence of the delimiter", () => {
      const result = StringUtils.splitOnce("foo:bar:baz", ":");
      expect(result).toEqual({ head: "foo", tail: "bar:baz" });
    });

    it("should return the original string and empty tail if delimiter not found", () => {
      const result = StringUtils.splitOnce("foobar", ":");
      expect(result).toEqual({ head: "foobar", tail: "" });
    });

    it("should handle empty string input", () => {
      const result = StringUtils.splitOnce("", ":");
      expect(result).toEqual({ head: "", tail: "" });
    });

    it("should handle empty delimiter (returns whole string as head, empty tail)", () => {
      const result = StringUtils.splitOnce("foo", "");
      expect(result).toEqual({ head: "", tail: "foo" });
    });

    it("should handle delimiter at the start", () => {
      const result = StringUtils.splitOnce(":foo:bar", ":");
      expect(result).toEqual({ head: "", tail: "foo:bar" });
    });

    it("should handle delimiter at the end", () => {
      const result = StringUtils.splitOnce("foo:", ":");
      expect(result).toEqual({ head: "foo", tail: "" });
    });

    it("should handle multi-character delimiter", () => {
      const result = StringUtils.splitOnce("foo--bar--baz", "--");
      expect(result).toEqual({ head: "foo", tail: "bar--baz" });
    });
    it("should handle string with only the delimiter", () => {
      const result = StringUtils.splitOnce("::", ":");
      expect(result).toEqual({ head: "", tail: ":" });
    });
    it("should handle string with multiple consecutive delimiters", () => {
      const result = StringUtils.splitOnce("foo:::bar", ":");
      expect(result).toEqual({ head: "foo", tail: "::bar" });
    });
  });
});
