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
import { NotificationService } from "@services/notification/notification.service";
import { MockAuthService, MockContentService, MockNotificationService, MockPiResponse } from "@testing/mock-services";
import { CaConnector, CaConnectorService } from "./ca-connector.service";

describe("CaConnectorService", () => {
  let service: CaConnectorService;
  let httpMock: HttpTestingController;
  let notifyMock: MockNotificationService;
  let contentService: MockContentService;
  let authService: MockAuthService;

  beforeEach(() => {
    TestBed.configureTestingModule({
      providers: [
        provideHttpClient(),
        provideHttpClientTesting(),
        CaConnectorService,
        { provide: AuthService, useClass: MockAuthService },
        { provide: NotificationService, useClass: MockNotificationService },
        { provide: ContentService, useClass: MockContentService }
      ]
    });
    service = TestBed.inject(CaConnectorService);
    httpMock = TestBed.inject(HttpTestingController);
    notifyMock = TestBed.inject(NotificationService) as unknown as MockNotificationService;
    contentService = TestBed.inject(ContentService) as unknown as MockContentService;
    contentService.onExternalCaConnectors = signal(true);
    authService = TestBed.inject(AuthService) as unknown as MockAuthService;
    // The connectors are only requested by an admin who may read them.
    authService.authData.set({ ...MockAuthService.MOCK_AUTH_DATA, rights: ["caconnectorread"] });
  });

  afterEach(() => {
    httpMock.verify();
  });

  it("should be created", () => {
    expect(service).toBeTruthy();
  });

  it("should post CA connector", async () => {
    const connector: CaConnector = { connectorname: "test/1", type: "local", data: {} };
    const promise = service.postCaConnector(connector);

    const req = httpMock.expectOne(`${environment.proxyUrl}/caconnector/${encodeURIComponent("test/1")}`);
    expect(req.request.method).toBe("POST");
    req.flush({ result: { status: true } });

    await promise;
    expect(notifyMock.success).toHaveBeenCalledWith("Successfully saved CA connector.");
  });

  it("should show error notification when posting CA connector fails", async () => {
    const connector: CaConnector = { connectorname: "test/1", type: "local", data: {} };
    const promise = service.postCaConnector(connector);

    const req = httpMock.expectOne(`${environment.proxyUrl}/caconnector/${encodeURIComponent("test/1")}`);
    req.flush(MockPiResponse.fromError({ message: "Something went wrong" }), {
      status: 400,
      statusText: "Bad Request"
    });

    await expect(promise).rejects.toThrow();
    expect(notifyMock.error).toHaveBeenCalledWith("Failed to save CA connector. Something went wrong");
  });

  it("should delete CA connector", async () => {
    const promise = service.deleteCaConnector("test/1");

    const req = httpMock.expectOne(`${environment.proxyUrl}/caconnector/${encodeURIComponent("test/1")}`);
    expect(req.request.method).toBe("DELETE");
    req.flush({ result: { status: true } });

    await promise;
    expect(notifyMock.success).toHaveBeenCalledWith("Successfully deleted CA connector: test/1.");
  });

  it("should show error notification when deleting CA connector fails", async () => {
    const promise = service.deleteCaConnector("test/1");

    const req = httpMock.expectOne(`${environment.proxyUrl}/caconnector/${encodeURIComponent("test/1")}`);
    req.flush(MockPiResponse.fromError({ message: "Something went wrong" }), {
      status: 400,
      statusText: "Bad Request"
    });

    await expect(promise).rejects.toThrow();
    expect(notifyMock.error).toHaveBeenCalledWith("Failed to delete CA connector. Something went wrong");
  });

  it("should get CA specific options", async () => {
    const promise = service.getCaSpecificOptions("microsoft/1", { hostname: "test" });

    const req = httpMock.expectOne(
      `${environment.proxyUrl}/caconnector/specific/${encodeURIComponent("microsoft/1")}?hostname=test`
    );
    expect(req.request.method).toBe("GET");
    req.flush({ result: { value: { available_cas: ["CA1"] } } });

    const result = await promise;
    expect(result).toEqual({ available_cas: ["CA1"] });
  });

  it("should show error notification when fetching CA specific options fails", async () => {
    const promise = service.getCaSpecificOptions("microsoft/1", { hostname: "test" });

    const req = httpMock.expectOne(
      `${environment.proxyUrl}/caconnector/specific/${encodeURIComponent("microsoft/1")}?hostname=test`
    );
    req.flush(MockPiResponse.fromError({ message: "Something went wrong" }), {
      status: 400,
      statusText: "Bad Request"
    });

    await expect(promise).rejects.toThrow();
    expect(notifyMock.error).toHaveBeenCalledWith("Failed to fetch CA specific options. Something went wrong");
  });

  it("should get caConnectors", async () => {
    TestBed.tick();
    let req = httpMock.expectOne((req) => req.url.includes(service.caConnectorBaseUrl));
    let caConnectors = [{ connectorname: "test", type: "local", data: {} }];
    req.flush(MockPiResponse.fromValue(caConnectors));
    await Promise.resolve();
    expect(service.caConnectors()).toEqual(caConnectors);

    // Update response
    service.caConnectorResource.reload();
    TestBed.tick();
    req = httpMock.expectOne((req) => req.url.includes(service.caConnectorBaseUrl));
    caConnectors = [
      { connectorname: "test", type: "local", data: {} },
      { connectorname: "test2", type: "local", data: {} }
    ];
    req.flush(MockPiResponse.fromValue(caConnectors));
    await Promise.resolve();
    expect(service.caConnectors()).toEqual(caConnectors);

    // Return empty array for failed response
    service.caConnectorResource.reload();
    TestBed.tick();
    req = httpMock.expectOne((req) => req.url.includes(service.caConnectorBaseUrl));
    req.flush("Error", { status: 500, statusText: "Unexpected error occurred" });
    await Promise.resolve();
    expect(service.caConnectors()).toEqual([]);
  });

  it("should not request the connectors without caconnectorread", () => {
    authService.authData.set({ ...MockAuthService.MOCK_AUTH_DATA, rights: [] });
    TestBed.tick();

    httpMock.expectNone((req) => req.url === service.caConnectorBaseUrl);
    expect(service.caConnectors()).toEqual([]);
  });

  it("should handle error for caConnectorResource", async () => {
    TestBed.tick();
    const req = httpMock.expectOne((req) => req.url.includes(service.caConnectorBaseUrl));
    req.flush("Error", { status: 403, statusText: "Permission denied" });
    await Promise.resolve();
    TestBed.tick();
    expect(service.caConnectors()).toEqual([]);
    expect(notifyMock.handleResourceError).toHaveBeenCalledWith(
      expect.objectContaining({ status: 403 }),
      "CA connectors"
    );
  });
});
