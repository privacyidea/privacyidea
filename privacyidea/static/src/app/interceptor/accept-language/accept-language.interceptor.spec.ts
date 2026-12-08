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
import { LOCALE_ID } from "@angular/core";
import { TestBed } from "@angular/core/testing";
import { EMPTY } from "rxjs";
import { acceptLanguageInterceptor } from "./accept-language.interceptor";

describe("acceptLanguageInterceptor", () => {
  const run = (request: HttpRequest<unknown>, next: HttpHandlerFn) =>
    TestBed.runInInjectionContext(() => acceptLanguageInterceptor(request, next));

  beforeEach(() => {
    TestBed.resetTestingModule();
    TestBed.configureTestingModule({
      providers: [{ provide: LOCALE_ID, useValue: "zh-Hant" }]
    });
  });

  it("should send the bundle locale as Accept-Language", (done) => {
    const next: HttpHandlerFn = (request) => {
      expect(request.headers.get("Accept-Language")).toBe("zh-Hant");
      done();
      return EMPTY;
    };
    run(new HttpRequest("GET", "/test"), next);
  });

  it("should replace an Accept-Language already set on the request", (done) => {
    const request = new HttpRequest("GET", "/test", {
      headers: new HttpHeaders({ "Accept-Language": "fr" })
    });
    const next: HttpHandlerFn = (forwarded) => {
      expect(forwarded.headers.getAll("Accept-Language")).toEqual(["zh-Hant"]);
      done();
      return EMPTY;
    };
    run(request, next);
  });

  it("should preserve other headers", (done) => {
    const request = new HttpRequest("GET", "/test", {
      headers: new HttpHeaders({ "PI-Authorization": "abc" })
    });
    const next: HttpHandlerFn = (forwarded) => {
      expect(forwarded.headers.get("PI-Authorization")).toBe("abc");
      done();
      return EMPTY;
    };
    run(request, next);
  });
});
