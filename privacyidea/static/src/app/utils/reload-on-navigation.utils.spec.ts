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
import { HttpResourceRef, httpResource, provideHttpClient } from "@angular/common/http";
import { HttpTestingController, provideHttpClientTesting } from "@angular/common/http/testing";
import { computed } from "@angular/core";
import { TestBed } from "@angular/core/testing";
import { ContentService } from "@services/content/content.service";
import { MockContentService } from "@testing/mock-services";
import { reloadOnNavigation } from "./reload-on-navigation.utils";

describe("reloadOnNavigation", () => {
  let contentService: MockContentService;
  let first: { reload: jest.Mock };
  let second: { reload: jest.Mock };
  const asResource = (stub: { reload: jest.Mock }) => stub as unknown as HttpResourceRef<unknown>;

  beforeEach(() => {
    TestBed.configureTestingModule({
      providers: [{ provide: ContentService, useClass: MockContentService }]
    });
    contentService = TestBed.inject(ContentService) as unknown as MockContentService;
    first = { reload: jest.fn() };
    second = { reload: jest.fn() };
    contentService.routeUrl.set("/x");
    TestBed.runInInjectionContext(() => reloadOnNavigation(asResource(first), asResource(second)));
    TestBed.tick();
    jest.clearAllMocks();
  });

  it("reloads every resource once when the path changes", () => {
    contentService.routeUrl.set("/y");
    TestBed.tick();

    expect(first.reload).toHaveBeenCalledTimes(1);
    expect(second.reload).toHaveBeenCalledTimes(1);
  });

  it("reloads once per path change", () => {
    contentService.routeUrl.set("/y");
    TestBed.tick();
    contentService.routeUrl.set("/z");
    TestBed.tick();

    expect(first.reload).toHaveBeenCalledTimes(2);
    expect(second.reload).toHaveBeenCalledTimes(2);
  });

  it("does not reload on a query-only change", () => {
    contentService.routeUrl.set("/x?page=2");
    TestBed.tick();

    expect(first.reload).not.toHaveBeenCalled();
    expect(second.reload).not.toHaveBeenCalled();
  });

  it("does not reload when the path is set to the same value", () => {
    contentService.routeUrl.set("/x");
    TestBed.tick();

    expect(first.reload).not.toHaveBeenCalled();
    expect(second.reload).not.toHaveBeenCalled();
  });
});

describe("reloadOnNavigation with a route-gated http resource", () => {
  const url = "/live-check/items";
  let contentService: MockContentService;
  let httpMock: HttpTestingController;
  let resource: HttpResourceRef<{ items: string[] } | undefined>;

  const navigate = (routeUrl: string) => {
    contentService.routeUrl.set(routeUrl);
    TestBed.tick();
  };
  const requests = () => httpMock.match(url);

  beforeEach(() => {
    TestBed.configureTestingModule({
      providers: [
        provideHttpClient(),
        provideHttpClientTesting(),
        { provide: ContentService, useClass: MockContentService }
      ]
    });
    contentService = TestBed.inject(ContentService) as unknown as MockContentService;
    httpMock = TestBed.inject(HttpTestingController);
    TestBed.runInInjectionContext(() => {
      const gate = computed(() => contentService.routePath().startsWith("/a"));
      resource = httpResource<{ items: string[] }>(() => (gate() ? { url } : undefined));
      reloadOnNavigation(resource);
    });
    navigate("/a/list");
    const first = requests();
    expect(first).toHaveLength(1);
    first[0].flush({ items: ["first"] });
  });

  afterEach(() => {
    httpMock.verify();
  });

  it("sends one new request between pages that use the resource and keeps the value while it loads", async () => {
    navigate("/a/details/1");

    const reload = requests();
    expect(reload).toHaveLength(1);
    expect(resource.value()).toEqual({ items: ["first"] });

    reload[0].flush({ items: ["second"] });
    await Promise.resolve();
    TestBed.tick();
    expect(resource.value()).toEqual({ items: ["second"] });
  });

  it("sends no request on a page that does not use the resource", () => {
    navigate("/b");

    expect(requests()).toHaveLength(0);
  });

  it("sends exactly one request when coming back to a page that uses the resource", () => {
    navigate("/b");
    expect(requests()).toHaveLength(0);

    navigate("/a/list");

    const back = requests();
    expect(back).toHaveLength(1);
    back[0].flush({ items: ["again"] });
  });

  it("sends no request on a query-only change", () => {
    navigate("/a/list?page=2");

    expect(requests()).toHaveLength(0);
  });
});
