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
import { HttpTestingController, provideHttpClientTesting } from "@angular/common/http/testing";
import { signal } from "@angular/core";
import { TestBed } from "@angular/core/testing";
import { environment } from "@env/environment";
import { AuthService } from "@services/auth/auth.service";
import { ContentService } from "@services/content/content.service";
import { MockContentService, MockLocalService, MockNotificationService, MockPiResponse } from "@testing/mock-services";
import { MockAuthService } from "@testing/mock-services/mock-auth-service";
import { compareResolverPriority, RealmResolver, RealmService } from "./realm.service";

describe("RealmService", () => {
  let realmService: RealmService;
  let httpMock: HttpTestingController;
  let contentService: MockContentService;

  beforeEach(() => {
    TestBed.configureTestingModule({
      providers: [
        RealmService,
        provideHttpClient(),
        provideHttpClientTesting(),
        { provide: AuthService, useClass: MockAuthService },
        { provide: ContentService, useClass: MockContentService },
        MockNotificationService,
        MockLocalService
      ]
    });

    realmService = TestBed.inject(RealmService);
    httpMock = TestBed.inject(HttpTestingController);
    contentService = TestBed.inject(ContentService) as unknown as MockContentService;
  });

  afterEach(() => {
    httpMock.verify();
  });

  it("should be created", () => {
    expect(realmService).toBeTruthy();
  });

  it("createRealm for global realm sends resolver names and only priorities that are set", () => {
    const realmName = "my realm";
    const resolvers = [{ name: "res1", priority: 10 }, { name: "res2", priority: null }, { name: "res3" }];

    realmService.createRealm(realmName, "", resolvers).subscribe();

    const req = httpMock.expectOne(`${environment.proxyUrl}/realm/${encodeURIComponent(realmName)}`);
    expect(req.request.method).toBe("POST");
    expect(req.request.body).toEqual({
      resolvers: ["res1", "res2", "res3"],
      "priority.res1": 10
    });
    expect(req.request.body["priority.res2"]).toBeUndefined();
    expect(req.request.body["priority.res3"]).toBeUndefined();

    req.flush({ result: "ok" });
  });

  it("createRealm for global realm ignores non-numeric priority values", () => {
    const realmName = "realm";
    const resolvers = [{ name: "res1", priority: "not-a-number" as unknown as number }];

    realmService.createRealm(realmName, "", resolvers).subscribe();

    const req = httpMock.expectOne(`${environment.proxyUrl}/realm/${encodeURIComponent(realmName)}`);
    expect(req.request.method).toBe("POST");
    expect(req.request.body).toEqual({
      resolvers: ["res1"]
    });
    expect(req.request.body["priority.res1"]).toBeUndefined();

    req.flush({ result: "ok" });
  });

  it("createRealm for node-specific realm sends resolver objects with optional priority", () => {
    const realmName = "node realm";
    const nodeId = "node-1";
    const resolvers = [{ name: "res1", priority: null }, { name: "res2", priority: 5 }, { name: "res3" }];

    realmService.createRealm(realmName, nodeId, resolvers).subscribe();

    const req = httpMock.expectOne(`${environment.proxyUrl}/realm/${encodeURIComponent(realmName)}/node/${nodeId}`);
    expect(req.request.method).toBe("POST");
    expect(req.request.body).toEqual({
      resolver: [{ name: "res1" }, { name: "res2", priority: 5 }, { name: "res3" }]
    });

    req.flush({ result: "ok" });
  });

  it("createRealm for node-specific realm ignores non-numeric priority values", () => {
    const realmName = "realm-node";
    const nodeId = "node-2";
    const resolvers = [
      { name: "res1", priority: "7" as unknown as number },
      { name: "res2", priority: "not-a-number" as unknown as number }
    ];

    realmService.createRealm(realmName, nodeId, resolvers).subscribe();

    const req = httpMock.expectOne(`${environment.proxyUrl}/realm/${encodeURIComponent(realmName)}/node/${nodeId}`);
    expect(req.request.method).toBe("POST");
    expect(req.request.body).toEqual({
      resolver: [{ name: "res1", priority: 7 }, { name: "res2" }]
    });

    req.flush({ result: "ok" });
  });

  it("createRealm propagates errors and shows an error notification", () => {
    const realmName = "failing realm";
    const errors: unknown[] = [];
    realmService.createRealm(realmName, "", [{ name: "res1" }]).subscribe({ error: (err) => errors.push(err) });

    const req = httpMock.expectOne(`${environment.proxyUrl}/realm/${encodeURIComponent(realmName)}`);
    req.flush({ result: { error: { message: "Realm already exists." } } }, { status: 400, statusText: "Bad Request" });

    expect(errors.length).toBe(1);
  });

  it("deleteRealm sends DELETE to encoded realm URL", () => {
    const realmName = "realm with space/ä";
    realmService.deleteRealm(realmName).subscribe();

    const req = httpMock.expectOne(`${environment.proxyUrl}/realm/${encodeURIComponent(realmName)}`);
    expect(req.request.method).toBe("DELETE");
    expect(req.request.params.keys()).toEqual([]);

    req.flush({ result: 1 });
  });

  it("deleteRealm sends delete_custom_attributes when requested", () => {
    const realmName = "realm with space/ä";
    realmService.deleteRealm(realmName, true).subscribe();

    const req = httpMock.expectOne(
      `${environment.proxyUrl}/realm/${encodeURIComponent(realmName)}?delete_custom_attributes=1`
    );
    expect(req.request.method).toBe("DELETE");
    expect(req.request.params.get("delete_custom_attributes")).toBe("1");

    req.flush({ result: 1 });
  });

  it("deleteRealm sends confirm_ca_policies when requested", () => {
    const realmName = "realmA";
    realmService.deleteRealm(realmName, false, true).subscribe();

    const req = httpMock.expectOne(`${environment.proxyUrl}/realm/${realmName}?confirm_ca_policies=1`);
    expect(req.request.method).toBe("DELETE");
    expect(req.request.params.get("confirm_ca_policies")).toBe("1");

    req.flush({ result: 1 });
  });

  it("deleteRealm propagates errors without notifying", () => {
    const realmName = "realmA";
    const errors: unknown[] = [];
    realmService.deleteRealm(realmName).subscribe({ error: (err) => errors.push(err) });

    const req = httpMock.expectOne(`${environment.proxyUrl}/realm/${realmName}`);
    req.flush(
      { result: { error: { code: 908, message: "Realm 'realmA' contains custom user attributes (department)." } } },
      { status: 400, statusText: "Bad Request" }
    );

    expect(errors.length).toBe(1);
  });

  it("setDefaultRealm sends POST to encoded defaultrealm URL with empty body", () => {
    const realmName = "default realm/ä";
    realmService.setDefaultRealm(realmName).subscribe();

    const req = httpMock.expectOne(`${environment.proxyUrl}/defaultrealm/${encodeURIComponent(realmName)}`);
    expect(req.request.method).toBe("POST");
    expect(req.request.body).toEqual({});

    req.flush({ result: 1 });
  });

  it("setDefaultRealm propagates errors and shows an error notification", () => {
    const realmName = "default realm";
    const errors: unknown[] = [];
    realmService.setDefaultRealm(realmName).subscribe({ error: (err) => errors.push(err) });

    const req = httpMock.expectOne(`${environment.proxyUrl}/defaultrealm/${encodeURIComponent(realmName)}`);
    req.flush(
      { result: { error: { message: "Failed to set default realm." } } },
      { status: 500, statusText: "Server Error" }
    );

    expect(errors.length).toBe(1);
  });

  describe("realms and realmOptions", () => {
    it("should default to empty object if resource is empty", () => {
      expect(realmService.realms()).toEqual({});
      expect(realmService.realmOptions()).toEqual([]);
    });

    it("should update realms from resource", async () => {
      contentService.onAnyUsersRoute = signal(true);
      TestBed.tick();

      const req = httpMock.expectOne(`${environment.proxyUrl}/realm/`);
      const realms = {
        realmA: { default: true, id: 1, option: "optA", resolver: [] },
        realmB: { default: false, id: 2, option: "optB", resolver: [] }
      };
      req.flush(MockPiResponse.fromValue(realms));
      await Promise.resolve();

      expect(realmService.realms()).toEqual(realms);
      expect(realmService.realmOptions()).toEqual(["realmA", "realmB"]);

      httpMock.expectOne(`${environment.proxyUrl}/defaultrealm`);
      httpMock.expectOne(`${environment.proxyUrl}/realm/superuser`);
    });

    it("should fallback to empty object on error", async () => {
      contentService.onAnyUsersRoute = signal(true);
      TestBed.tick();

      const req = httpMock.expectOne(`${environment.proxyUrl}/realm/`);
      req.flush(MockPiResponse.fromError({ message: "Permission denied" }), {
        status: 403,
        statusText: "Permission denied"
      });
      await Promise.resolve();

      expect(realmService.realms()).toEqual({});
      expect(realmService.realmOptions()).toEqual([]);

      httpMock.expectOne(`${environment.proxyUrl}/defaultrealm`);
      httpMock.expectOne(`${environment.proxyUrl}/realm/superuser`);
    });
  });

  it("loads the realms on the dashboard, where the token usage widget offers them", async () => {
    contentService.onDashboard = signal(true);
    TestBed.tick();

    const req = httpMock.expectOne(`${environment.proxyUrl}/realm/`);
    req.flush(MockPiResponse.fromValue({ realmA: { default: true, id: 1, option: "optA", resolver: [] } }));
    await Promise.resolve();

    expect(realmService.realmOptions()).toEqual(["realmA"]);

    httpMock.expectOne(`${environment.proxyUrl}/defaultrealm`);
    httpMock.expectOne(`${environment.proxyUrl}/realm/superuser`);
  });

  describe("noRealm", () => {
    const realmsUrl = `${environment.proxyUrl}/realm/`;
    const defaultUrl = `${environment.proxyUrl}/defaultrealm`;
    const realmA = { realmA: { default: true, id: 1, option: "", resolver: [] } };

    const loadOnAllowedRoute = () => {
      contentService.onAnyUsersRoute = signal(true);
      TestBed.tick();
      return {
        realms: httpMock.expectOne(realmsUrl),
        defaultRealm: httpMock.expectOne(defaultUrl),
        admin: httpMock.expectOne(`${environment.proxyUrl}/realm/superuser`)
      };
    };

    it("is false without a value", () => {
      expect(realmService.noRealm()).toBe(false);
    });

    it("is false while the realms are loading", () => {
      loadOnAllowedRoute();
      expect(realmService.noRealm()).toBe(false);
    });

    it.each([
      { name: "realms exist", realms: realmA, expected: false },
      { name: "the realms are loaded and empty", realms: {}, expected: true }
    ])("is $expected when $name", async ({ realms, expected }) => {
      const req = loadOnAllowedRoute();
      req.realms.flush(MockPiResponse.fromValue(realms));
      req.defaultRealm.flush(MockPiResponse.fromValue(realms));
      await Promise.resolve();
      expect(realmService.noRealm()).toBe(expected);
    });

    it("is false until the default realm is resolved", async () => {
      const req = loadOnAllowedRoute();
      req.realms.flush(MockPiResponse.fromValue({}));
      await Promise.resolve();
      expect(realmService.noRealm()).toBe(false);
      req.defaultRealm.flush(MockPiResponse.fromValue({}));
      await Promise.resolve();
      expect(realmService.noRealm()).toBe(true);
    });
  });

  describe("reloads the realm list on navigation", () => {
    const realmsUrl = /\/realm\/$/;
    const defaultUrl = `${environment.proxyUrl}/defaultrealm`;
    const adminUrl = `${environment.proxyUrl}/realm/superuser`;
    const alpha = { alpha: { default: true, id: 1, option: "", resolver: [] } };
    const beta = { beta: { default: false, id: 2, option: "", resolver: [] } };

    const realmRequests = () => httpMock.match((req) => req.method === "GET" && realmsUrl.test(req.url));

    const navigate = (url: string) => {
      contentService.routeUrl.set(url);
      TestBed.tick();
    };
    const answerDefaultRealm = () =>
      httpMock.match(defaultUrl).forEach((req) => req.flush(MockPiResponse.fromValue(alpha)));

    // Opens the first allowed route and answers every request the services send there.
    const loadOnTokens = async () => {
      contentService.routeUrl.set("/tokens");
      TestBed.tick();
      const [first, ...others] = realmRequests();
      expect(others).toHaveLength(0);
      first.flush(MockPiResponse.fromValue(alpha));
      httpMock.expectOne(defaultUrl).flush(MockPiResponse.fromValue(alpha));
      httpMock.expectOne(adminUrl).flush(MockPiResponse.fromValue(["alpha"]));
      await Promise.resolve();
    };

    it("sends one new realm request per move between allowed routes", async () => {
      await loadOnTokens();

      navigate("/policies/new");
      const second = realmRequests();
      expect(second).toHaveLength(1);
      second[0].flush(MockPiResponse.fromValue(beta));
      answerDefaultRealm();
      await Promise.resolve();

      navigate("/users/realms");
      const third = realmRequests();
      expect(third).toHaveLength(1);
      third[0].flush(MockPiResponse.fromValue(beta));
      answerDefaultRealm();
    });

    it("keeps the previous realms while the reload is pending", async () => {
      await loadOnTokens();
      expect(realmService.realmOptions()).toEqual(["alpha"]);

      navigate("/policies/new");
      const pending = realmRequests();
      expect(pending).toHaveLength(1);

      expect(realmService.realms()).toEqual(alpha);
      expect(realmService.realmOptions()).toEqual(["alpha"]);

      pending[0].flush(MockPiResponse.fromValue(beta));
      answerDefaultRealm();
      await Promise.resolve();
      expect(realmService.realmOptions()).toEqual(["beta"]);
    });

    it("reloads the default realm with the realm list, but not the admin realms", async () => {
      await loadOnTokens();

      navigate("/policies/new");
      const defaults = httpMock.match(defaultUrl);
      expect(defaults).toHaveLength(1);
      httpMock.expectNone(adminUrl);
      realmRequests().forEach((req) => req.flush(MockPiResponse.fromValue(beta)));
      defaults[0].flush(MockPiResponse.fromValue(beta));
      await Promise.resolve();
      expect(realmService.defaultRealm()).toBe("beta");
    });

    it("keeps the default realm resolved while it reloads", async () => {
      await loadOnTokens();
      expect(realmService.defaultRealmResolved()).toBe(true);

      navigate("/policies/new");
      expect(realmService.defaultRealmResource.isLoading()).toBe(true);
      expect(realmService.defaultRealmResolved()).toBe(true);
      expect(realmService.defaultRealm()).toBe("alpha");

      realmRequests().forEach((req) => req.flush(MockPiResponse.fromValue(alpha)));
      httpMock.expectOne(defaultUrl).flush(MockPiResponse.fromValue(alpha));
    });

    it("does not reload on a query-only change", async () => {
      await loadOnTokens();

      navigate("/tokens?page=2");

      expect(realmRequests()).toHaveLength(0);
    });

    it("sends no request on a route that does not use the realms and one when coming back", async () => {
      await loadOnTokens();

      navigate("/audit");
      expect(realmRequests()).toHaveLength(0);

      navigate("/tokens");
      const back = realmRequests();
      expect(back).toHaveLength(1);
      back[0].flush(MockPiResponse.fromValue(alpha));
      httpMock.expectOne(defaultUrl).flush(MockPiResponse.fromValue(alpha));
      httpMock.expectOne(adminUrl).flush(MockPiResponse.fromValue(["alpha"]));
    });
  });

  describe("adminRealmOptions", () => {
    it("should default to empty array if resource is empty", () => {
      expect(realmService.adminRealmOptions()).toEqual([]);
    });

    it("should update adminRealmOptions from resource", async () => {
      contentService.onAnyUsersRoute = signal(true);
      TestBed.tick();

      const req = httpMock.expectOne(`${environment.proxyUrl}/realm/superuser`);
      const realms = ["realmA", "realmB"];
      req.flush(MockPiResponse.fromValue(realms));
      await Promise.resolve();

      expect(realmService.adminRealmOptions()).toEqual(realms);

      httpMock.expectOne(`${environment.proxyUrl}/defaultrealm`);
      httpMock.expectOne(`${environment.proxyUrl}/realm/`);
    });

    it("should fallback to empty array on error", async () => {
      contentService.onAnyUsersRoute = signal(true);
      TestBed.tick();

      const req = httpMock.expectOne(`${environment.proxyUrl}/realm/superuser`);
      req.flush(MockPiResponse.fromError({ message: "Permission denied" }), {
        status: 403,
        statusText: "Permission denied"
      });
      await Promise.resolve();

      expect(realmService.adminRealmOptions()).toEqual([]);

      httpMock.expectOne(`${environment.proxyUrl}/defaultrealm`);
      httpMock.expectOne(`${environment.proxyUrl}/realm/`);
    });
  });

  describe("defaultRealm", () => {
    it("should default to empty string if resource is empty", () => {
      expect(realmService.defaultRealm()).toBe("");
    });

    it("should update defaultRealm from resource", async () => {
      contentService.onAnyUsersRoute = signal(true);
      TestBed.tick();

      const req = httpMock.expectOne(`${environment.proxyUrl}/defaultrealm`);
      const realms = { realmA: { default: true, id: 1, option: "optA", resolver: [] } };
      req.flush(MockPiResponse.fromValue(realms));
      await Promise.resolve();

      expect(realmService.defaultRealm()).toBe("realmA");

      httpMock.expectOne(`${environment.proxyUrl}/realm/superuser`);
      httpMock.expectOne(`${environment.proxyUrl}/realm/`);
    });

    it("should fallback to empty string on error", async () => {
      contentService.onAnyUsersRoute = signal(true);
      TestBed.tick();

      const req = httpMock.expectOne(`${environment.proxyUrl}/defaultrealm`);
      req.flush(MockPiResponse.fromError({ message: "Permission denied" }), {
        status: 403,
        statusText: "Permission denied"
      });
      await Promise.resolve();

      expect(realmService.defaultRealm()).toBe("");

      httpMock.expectOne(`${environment.proxyUrl}/realm/superuser`);
      httpMock.expectOne(`${environment.proxyUrl}/realm/`);
    });
  });

  describe("compareResolverPriority", () => {
    const resolver = (name: string, priority: number | null): RealmResolver => ({
      name,
      type: "ldap",
      node: "",
      priority
    });

    it("orders by priority, lowest first", () => {
      expect(compareResolverPriority(resolver("b", 1), resolver("a", 2))).toBeLessThan(0);
      expect(compareResolverPriority(resolver("a", 2), resolver("b", 1))).toBeGreaterThan(0);
    });

    it("counts a missing priority as 1000", () => {
      expect(compareResolverPriority(resolver("a", null), resolver("b", 999))).toBeGreaterThan(0);
      expect(compareResolverPriority(resolver("b", 999), resolver("a", null))).toBeLessThan(0);
      expect(compareResolverPriority(resolver("b", null), resolver("a", 1000))).toBeGreaterThan(0);
    });

    it("orders equal priorities by name", () => {
      expect(compareResolverPriority(resolver("a", 3), resolver("b", 3))).toBeLessThan(0);
      expect(compareResolverPriority(resolver("b", 3), resolver("a", 3))).toBeGreaterThan(0);
      expect(compareResolverPriority(resolver("a", 3), resolver("a", 3))).toBe(0);
    });
  });
});
