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

import { HttpHandlerFn, HttpHeaders, HttpRequest } from "@angular/common/http";
import { TestBed } from "@angular/core/testing";
import { EMPTY } from "rxjs";
import { clientHeaderInterceptor } from "./client-header.interceptor";

describe("clientHeaderInterceptor", () => {
  const run = (req: HttpRequest<unknown>, next: HttpHandlerFn) =>
    TestBed.runInInjectionContext(() => clientHeaderInterceptor(req, next));

  beforeEach(() => {
    TestBed.resetTestingModule();
  });

  it("should send the X-PI-Client header without a version", (done) => {
    const req = new HttpRequest("GET", "/test");
    const next: HttpHandlerFn = (request) => {
      expect(request.headers.get("X-PI-Client")).toBe("privacyIDEA-WebUI");
      expect(request.headers.has("User-Agent")).toBe(false);
      done();
      return EMPTY;
    };
    run(req, next);
  });

  it("should preserve other headers", (done) => {
    const req = new HttpRequest("GET", "/test", {
      headers: new HttpHeaders({ "PI-Authorization": "abc" })
    });
    const next: HttpHandlerFn = (request) => {
      expect(request.headers.get("PI-Authorization")).toBe("abc");
      expect(request.headers.get("X-PI-Client")).toBe("privacyIDEA-WebUI");
      expect(request.headers.has("User-Agent")).toBe(false);
      done();
      return EMPTY;
    };
    run(req, next);
  });
});
