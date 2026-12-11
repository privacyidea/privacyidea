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

import { HttpHeaders, provideHttpClient } from "@angular/common/http";
import { HttpTestingController, provideHttpClientTesting } from "@angular/common/http/testing";
import { TestBed } from "@angular/core/testing";
import { ROUTE_PATHS } from "@app/route_paths";
import { AuthService } from "@services/auth/auth.service";
import { ContentService } from "@services/content/content.service";
import { NotificationService } from "@services/notification/notification.service";
import { MockPiResponse } from "@testing/mock-services";
import { MockAuthService } from "@testing/mock-services/mock-auth-service";
import { MockContentService } from "@testing/mock-services/mock-content-service";
import { lastValueFrom, of } from "rxjs";
import { Resolver, Resolvers, ResolverService } from "./resolver.service";

describe("ResolverService", () => {
  let resolverService: ResolverService;
  let httpMock: HttpTestingController;
  let authService: MockAuthService;
  let contentService: MockContentService;

  beforeEach(() => {
    TestBed.configureTestingModule({
      providers: [
        provideHttpClient(),
        provideHttpClientTesting(),
        { provide: AuthService, useClass: MockAuthService },
        { provide: ContentService, useClass: MockContentService },
        ResolverService
      ]
    });
    resolverService = TestBed.inject(ResolverService);
    httpMock = TestBed.inject(HttpTestingController);
    authService = TestBed.inject(AuthService) as unknown as MockAuthService;
    contentService = TestBed.inject(ContentService) as unknown as MockContentService;
    jest.spyOn(authService, "getHeaders").mockReturnValue(new HttpHeaders({ Authorization: "test-token" }));
    (authService.actionAllowed as jest.Mock).mockImplementation((action: string) => action === "resolverread");
    contentService.routeUrl.set(ROUTE_PATHS.USERS);
  });

  afterEach(() => {
    httpMock.verify();
  });

  it("should be created", () => {
    expect(resolverService).toBeTruthy();
  });

  it("should test a resolver", () => {
    resolverService.postResolverTest().subscribe();
    const req = httpMock.expectOne(resolverService.resolverBaseUrl + "test");
    expect(req.request.method).toBe("POST");
    expect(req.request.headers.get("Authorization")).toBe("test-token");
    req.flush({});
  });

  it("should post a resolver", () => {
    const resolverName = "testResolver";
    const data = { key: "value" };
    resolverService.postResolver(resolverName, data).subscribe();
    const req = httpMock.expectOne(resolverService.resolverBaseUrl + resolverName);
    expect(req.request.method).toBe("POST");
    expect(req.request.body).toEqual(data);
    expect(req.request.headers.get("Authorization")).toBe("test-token");
    req.flush({});
  });

  it("should delete a resolver", () => {
    const resolverName = "testResolver";
    resolverService.deleteResolver(resolverName).subscribe();
    const req = httpMock.expectOne(resolverService.resolverBaseUrl + resolverName);
    expect(req.request.method).toBe("DELETE");
    expect(req.request.headers.get("Authorization")).toBe("test-token");
    req.flush({});
  });

  it("should list resolvers", () => {
    resolverService.listResolvers().subscribe();
    const req = httpMock.expectOne(resolverService.resolverBaseUrl);
    expect(req.request.method).toBe("GET");
    expect(req.request.headers.get("Authorization")).toBe("test-token");
    req.flush(MockPiResponse.fromValue<Resolvers>({}));
  });

  it("should get the default resolver config", () => {
    resolverService.getDefaultResolverConfig("ldapresolver").subscribe();
    const req = httpMock.expectOne(resolverService.resolverBaseUrl + "ldapresolver/default");
    expect(req.request.method).toBe("GET");
    expect(req.request.headers.get("Authorization")).toBe("test-token");
    req.flush({});
  });

  describe("request error handling", () => {
    let notify: jest.SpyInstance;

    beforeEach(() => {
      jest.spyOn(console, "error").mockReturnValue(undefined);
      notify = jest.spyOn(TestBed.inject(NotificationService), "error").mockReturnValue(undefined);
    });

    it("should notify and rethrow when the resolver test fails", async () => {
      const promise = lastValueFrom(resolverService.postResolverTest());
      const req = httpMock.expectOne(resolverService.resolverBaseUrl + "test");
      req.flush({ result: { error: { message: "nope" } } }, { status: 400, statusText: "Bad Request" });

      await expect(promise).rejects.toBeTruthy();
      expect(notify).toHaveBeenCalledWith("Failed to test resolver. nope");
    });

    it("should notify and rethrow when saving a resolver fails", async () => {
      const promise = lastValueFrom(resolverService.postResolver("r1", {}));
      const req = httpMock.expectOne(resolverService.resolverBaseUrl + "r1");
      req.flush({ result: { error: { message: "bad" } } }, { status: 400, statusText: "Bad Request" });

      await expect(promise).rejects.toBeTruthy();
      expect(notify).toHaveBeenCalledWith("Failed to save resolver. bad");
    });

    it("should notify and rethrow when deleting a resolver fails", async () => {
      const promise = lastValueFrom(resolverService.deleteResolver("r1"));
      const req = httpMock.expectOne(resolverService.resolverBaseUrl + "r1");
      req.flush({ result: { error: { message: "denied" } } }, { status: 403, statusText: "Forbidden" });

      await expect(promise).rejects.toBeTruthy();
      expect(notify).toHaveBeenCalledWith("Failed to delete resolver. denied");
    });

    it("should notify and rethrow when fetching the default config fails", async () => {
      const promise = lastValueFrom(resolverService.getDefaultResolverConfig("ldapresolver"));
      const req = httpMock.expectOne(resolverService.resolverBaseUrl + "ldapresolver/default");
      req.flush({ result: { error: { message: "oops" } } }, { status: 500, statusText: "Server Error" });

      await expect(promise).rejects.toBeTruthy();
      expect(notify).toHaveBeenCalledWith("Failed to get default resolver config. oops");
    });
  });

  it("should request the resolvers resource on the policies route", () => {
    contentService.routeUrl.set(ROUTE_PATHS.POLICIES_NEW);
    TestBed.tick();

    httpMock.expectOne(resolverService.resolverBaseUrl).flush({ result: { status: true, value: {} } });
  });

  it("should not request the resolvers resource outside of the users and policies routes", () => {
    contentService.routeUrl.set(ROUTE_PATHS.TOKENS);
    TestBed.tick();

    httpMock.expectNone(resolverService.resolverBaseUrl);
  });

  it("should request the resolvers resource outside of a users route when loadRequested is set", () => {
    contentService.routeUrl.set(ROUTE_PATHS.TOKENS);
    resolverService.loadRequested.set(true);
    TestBed.tick();

    httpMock.expectOne(resolverService.resolverBaseUrl).flush(MockPiResponse.fromValue<Resolvers>({}));
  });

  it("should not request the resolvers resource once loadRequested is false again outside the users routes", () => {
    contentService.routeUrl.set(ROUTE_PATHS.TOKENS);
    resolverService.loadRequested.set(true);
    TestBed.tick();
    httpMock.expectOne(resolverService.resolverBaseUrl).flush(MockPiResponse.fromValue<Resolvers>({}));

    resolverService.loadRequested.set(false);
    contentService.routeUrl.set(ROUTE_PATHS.TOKENS_ENROLLMENT);
    TestBed.tick();

    httpMock.expectNone(resolverService.resolverBaseUrl);
  });

  it("should not request on loadRequested without the resolverread right", () => {
    contentService.routeUrl.set(ROUTE_PATHS.TOKENS);
    (authService.actionAllowed as jest.Mock).mockReturnValue(false);
    resolverService.loadRequested.set(true);
    TestBed.tick();

    httpMock.expectNone(resolverService.resolverBaseUrl);
  });

  it("should not request the resolvers resource without the resolverread right", () => {
    (authService.actionAllowed as jest.Mock).mockReturnValue(false);
    TestBed.tick();

    httpMock.expectNone(resolverService.resolverBaseUrl);
  });

  it("should get resolvers", async () => {
    const resolver1: Resolver = {
      censor_keys: [],
      data: {},
      resolvername: "resolver1",
      type: "ldapresolver"
    };
    const resolver2: Resolver = {
      censor_keys: [],
      data: {},
      resolvername: "resolver2",
      type: "ldapresolver"
    };
    const mockResponse = MockPiResponse.fromValue<Resolvers>({
      resolver1,
      resolver2
    });
    TestBed.tick();
    const req = httpMock.expectOne(resolverService.resolverBaseUrl);
    expect(req.request.method).toBe("GET");
    req.flush(mockResponse);
    await lastValueFrom(of({})); // Wait for async updates
    expect(resolverService.resolverResourceValue()).toEqual({ resolver1, resolver2 });
    expect(resolverService.resolvers()).toEqual([resolver1, resolver2]);
  });

  it("should handle http error of resolverResource", async () => {
    TestBed.tick();
    const req = httpMock.expectOne(resolverService.resolverBaseUrl);
    expect(req.request.method).toBe("GET");
    req.flush(MockPiResponse.fromError({ message: "Permission denied" }), {
      status: 403,
      statusText: "Permission denied"
    });
    await lastValueFrom(of({})); // Wait for async updates

    expect(resolverService.resolverResourceValue()).toEqual({});
    expect(resolverService.resolvers()).toEqual([]);
    expect(resolverService.resolverOptions()).toEqual([]);
    expect(resolverService.editableResolvers()).toEqual([]);
  });

  it("should get resolver options", async () => {
    const resolver1: Resolver = {
      censor_keys: [],
      data: {},
      resolvername: "resolver1",
      type: "ldapresolver"
    };
    const resolver2: Resolver = {
      censor_keys: [],
      data: {},
      resolvername: "resolver2",
      type: "ldapresolver"
    };
    const mockResponse = MockPiResponse.fromValue<Resolvers>({
      resolver1,
      resolver2
    });
    TestBed.tick();
    const req = httpMock.expectOne(resolverService.resolverBaseUrl);
    expect(req.request.method).toBe("GET");
    req.flush(mockResponse);
    await lastValueFrom(of({})); // Wait for async updates

    expect(resolverService.resolverOptions()).toEqual(["resolver1", "resolver2"]);
  });

  it("editableResolvers should return only editable resolvers (case-insensitive)", async () => {
    const mockResolvers = {
      ldap1: { data: { Editable: true }, type: "ldapresolver" },
      ldap2: { data: { editable: "true" }, type: "ldapresolver" },
      ldap3: { data: { EDITABLE: 1 }, type: "ldapresolver" },
      ldap4: { data: { Editable: false }, type: "ldapresolver" },
      sql1: { data: {}, type: "sqlresolver" }
    };
    const mockResponse = MockPiResponse.fromValue(mockResolvers);
    TestBed.tick();
    const req = httpMock.expectOne(resolverService.resolverBaseUrl);
    expect(req.request.method).toBe("GET");
    req.flush(mockResponse);
    await lastValueFrom(of({})); // Wait for async updates

    TestBed.tick();
    expect(resolverService.editableResolvers()).toEqual(["ldap1", "ldap2", "ldap3"]);
  });

  it("editableResolvers should count a resolver editable when either spelling of the key reads as true", async () => {
    const mockResolvers = {
      mixed1: { data: { Editable: "False", EDITABLE: "True" }, type: "ldapresolver" },
      mixed2: { data: { Editable: "0", EDITABLE: "1" }, type: "ldapresolver" },
      off: { data: { Editable: "False", EDITABLE: "0" }, type: "ldapresolver" }
    };
    TestBed.tick();
    const req = httpMock.expectOne(resolverService.resolverBaseUrl);
    req.flush(MockPiResponse.fromValue(mockResolvers));
    await lastValueFrom(of({}));

    TestBed.tick();
    expect(resolverService.editableResolvers()).toEqual(["mixed1", "mixed2"]);
  });

  it("editableResolvers should not count a value the server does not read as true and should not throw", async () => {
    const mockResolvers = {
      odd1: { data: { Editable: "yes" }, type: "ldapresolver" },
      odd2: { data: { EDITABLE: "tRuE" }, type: "ldapresolver" },
      ok: { data: { Editable: "TRUE" }, type: "ldapresolver" }
    };
    TestBed.tick();
    const req = httpMock.expectOne(resolverService.resolverBaseUrl);
    req.flush(MockPiResponse.fromValue(mockResolvers));
    await lastValueFrom(of({}));

    TestBed.tick();
    expect(() => resolverService.editableResolvers()).not.toThrow();
    expect(resolverService.editableResolvers()).toEqual(["ok"]);
  });

  it("should not request a single resolver without resolverread", () => {
    (authService.actionAllowed as jest.Mock).mockImplementation((action: string) => action !== "resolverread");
    resolverService.selectedResolverName.set("ldap/1");
    TestBed.tick();

    httpMock.expectNone((r) => r.url.endsWith(`/resolver/${encodeURIComponent("ldap/1")}`));
  });

  describe("userAttributes signal", () => {
    it("should return attribute keys for ldapresolver  with stringified mapping", async () => {
      const mockResolvers = {
        "ldap/1": { data: { USERINFO: "{ \"surname\": \"sn\", \"givenname\": \"givenName\" }" }, type: "ldapresolver" }
      };
      resolverService.selectedResolverName.set("ldap/1");
      const mockResponse = MockPiResponse.fromValue(mockResolvers);

      TestBed.tick();
      httpMock.expectOne(resolverService.resolverBaseUrl); // accept initial load of all resolvers;
      const req = httpMock.expectOne(resolverService.resolverBaseUrl + encodeURIComponent("ldap/1"));
      expect(req.request.method).toBe("GET");
      req.flush(mockResponse);
      await lastValueFrom(of({})); // Wait for async updates

      expect(resolverService.userAttributes()).toEqual(["surname", "givenname"]);
    });

    it("should return empty attributes list for invalid JSON string", async () => {
      const mockResolvers = {
        "ldap/1": { data: { USERINFO: "{ 'surname': 'sn', 'givenname': 'givenName' " }, type: "ldapresolver" }
      };
      resolverService.selectedResolverName.set("ldap/1");
      const mockResponse = MockPiResponse.fromValue(mockResolvers);

      TestBed.tick();
      httpMock.expectOne(resolverService.resolverBaseUrl); // accept initial load of all resolvers;
      const req = httpMock.expectOne(resolverService.resolverBaseUrl + encodeURIComponent("ldap/1"));
      expect(req.request.method).toBe("GET");
      req.flush(mockResponse);
      await lastValueFrom(of({})); // Wait for async updates

      expect(resolverService.userAttributes()).toEqual([]);
    });

    it("should return attribute keys for sqlresolver", async () => {
      const mockResolvers = {
        "sql/1": { data: { Map: { givenname: "displayname", email: "mail" } }, type: "sqlresolver" }
      };
      const mockResponse = MockPiResponse.fromValue(mockResolvers);
      resolverService.selectedResolverName.set("sql/1");

      TestBed.tick();
      httpMock.expectOne(resolverService.resolverBaseUrl); // accept initial load of all resolvers;
      const req = httpMock.expectOne(resolverService.resolverBaseUrl + encodeURIComponent("sql/1"));
      expect(req.request.method).toBe("GET");
      req.flush(mockResponse);
      await lastValueFrom(of({})); // Wait for async updates

      expect(resolverService.userAttributes()).toEqual(["givenname", "email"]);
    });

    it("should return attribute keys for httpresolver", async () => {
      const mockResolvers = {
        http1: {
          data: {
            attribute_mapping: {
              username: "userPrincipalName",
              mobile: "mobilePhone",
              surname: "surname"
            }
          },
          type: "httpresolver"
        }
      };
      const mockResponse = MockPiResponse.fromValue(mockResolvers);
      resolverService.selectedResolverName.set("http1");

      TestBed.tick();
      httpMock.expectOne(resolverService.resolverBaseUrl); // accept initial load of all resolvers;
      const req = httpMock.expectOne(resolverService.resolverBaseUrl + "http1");
      expect(req.request.method).toBe("GET");
      req.flush(mockResponse);
      await lastValueFrom(of({})); // Wait for async updates

      expect(resolverService.userAttributes()).toEqual(["username", "mobile", "surname"]);
    });

    it("should return empty array if no resolver resource is loaded", () => {
      expect(resolverService.userAttributes()).toEqual([]);
    });
  });
});
