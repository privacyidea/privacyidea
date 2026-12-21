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

import { HttpErrorResponse } from "@angular/common/http";
import { LoadError, loadErrorDetails } from "./load-error.utils";

describe("loadErrorDetails", () => {
  const httpError = (status: number, body: unknown = null): HttpErrorResponse =>
    new HttpErrorResponse({ status, error: body });
  const privacyideaError = (code: number, message: string) => ({
    result: { status: false, error: { code, message } }
  });

  it("reads status, code and message of an error the privacyIDEA server answered", () => {
    const details = loadErrorDetails(httpError(400, privacyideaError(907, "The user store is not available")));

    expect(details.status).toBe(400);
    expect(details.code).toBe(907);
    expect(details.message).toBe("The user store is not available");
    expect(details.unreachable).toBe(false);
  });

  it("reads the same from a loader's own LoadError", () => {
    const details = loadErrorDetails(new LoadError(400, 905, "Invalid realm"));

    expect(details.code).toBe(905);
    expect(details.message).toBe("Invalid realm");
  });

  it("reads the error a resource wrapped", () => {
    const wrapped = new Error("wrapped", { cause: httpError(400, privacyideaError(904, "User does not exist")) });

    expect(loadErrorDetails(wrapped).code).toBe(904);
  });

  describe("unreachable", () => {
    const unreachable = (status: number): boolean => loadErrorDetails(httpError(status)).unreachable;

    it("holds for a request without any answer", () => {
      expect(unreachable(0)).toBe(true);
    });

    it("holds for a proxy that got no answer from the server", () => {
      expect(unreachable(502)).toBe(true);
      expect(unreachable(503)).toBe(true);
      expect(unreachable(504)).toBe(true);
    });

    it("does not hold for an error the server answered", () => {
      expect(unreachable(400)).toBe(false);
      expect(unreachable(500)).toBe(false);
    });
  });

  describe("rejectsFilter", () => {
    const rejects = (code: number): boolean =>
      loadErrorDetails(httpError(400, privacyideaError(code, "refused"))).rejectsFilter;

    it("holds for a request that is wrong in itself", () => {
      expect(rejects(905)).toBe(true);
      expect(rejects(9051)).toBe(true);
      expect(rejects(904)).toBe(true);
    });

    it("holds for a value the admin's policies do not allow", () => {
      expect(rejects(303)).toBe(true);
    });

    it("does not hold for a failure of the server or its user stores", () => {
      expect(rejects(907)).toBe(false);
      expect(rejects(902)).toBe(false);
    });
  });

  it("leaves out what a body that is no privacyIDEA response does not carry", () => {
    const details = loadErrorDetails(httpError(502, "<html>Bad Gateway</html>"));

    expect(details.code).toBeUndefined();
    expect(details.message).toBeUndefined();
  });

  it("knows nothing about an error that is no failed request", () => {
    const details = loadErrorDetails(new Error("boom"));

    expect(details.status).toBeUndefined();
    expect(details.unreachable).toBe(false);
  });
});
