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
import { TestBed } from "@angular/core/testing";
import { PiResponse } from "@app/app.component";
import { environment } from "@env/environment";
import { BEARER_TOKEN_STORAGE_KEY } from "@core/constants";
import { LocalService } from "@services/local/local.service";
import { VersioningService } from "@services/version/version.service";
import { MockVersioningService } from "@testing/mock-services/mock-versioning-service";
import { AppConfig, ConfigService } from "./config.service";

describe("ConfigService", () => {
  let service: ConfigService;
  let httpMock: HttpTestingController;
  let versioningService: MockVersioningService;

  const mockConfig: AppConfig = {
    remote_user: "testUser",
    force_remote_user: true,
    password_reset: true,
    hsm_ready: true,
    customization: "custom",
    realms: "realm1",
    logo: "logo.png",
    page_title: "Example Corp Login",
    show_node: "node1",
    external_links: true,
    has_job_queue: "true",
    login_text: "Welcome",
    gdpr_link: "http://gdpr",
    translation_warning: true,
    passkey_login: "hide",
    passkey_autofill: true
  };

  beforeEach(() => {
    TestBed.configureTestingModule({
      providers: [
        provideHttpClient(),
        provideHttpClientTesting(),
        ConfigService,
        { provide: VersioningService, useClass: MockVersioningService }
      ]
    });
    service = TestBed.inject(ConfigService);
    httpMock = TestBed.inject(HttpTestingController);
    versioningService = TestBed.inject(VersioningService) as MockVersioningService;
  });

  afterEach(() => {
    httpMock.verify();
  });

  it("should be created", () => {
    expect(service).toBeTruthy();
  });

  it("should have default config values", () => {
    expect(service.config()).toEqual({
      remote_user: "",
      force_remote_user: false,
      password_reset: false,
      hsm_ready: false,
      customization: "",
      realms: "",
      logo: "",
      page_title: "",
      show_node: "",
      external_links: false,
      has_job_queue: "false",
      login_text: "",
      gdpr_link: "",
      translation_warning: false,
      passkey_login: "show",
      passkey_autofill: false
    });
  });

  it("should load config from API", () => {
    // Spy on rawVersion.set
    const setSpy = jest.spyOn(versioningService.rawVersion, "set");
    service.loadConfig();
    const req = httpMock.expectOne(environment.proxyUrl + "/config");
    expect(req.request.method).toBe("GET");

    const mockResponse: PiResponse<AppConfig> = {
      id: 1,
      jsonrpc: "2.0",
      detail: {},
      result: { status: true, value: mockConfig },
      signature: "",
      time: Date.now(),
      version: "3.8",
      versionnumber: "3.8"
    };

    req.flush(mockResponse);

    expect(service.config()).toEqual(mockConfig);
    expect(service.configLoaded()).toBe(true);
    expect(setSpy).toHaveBeenCalledWith("3.8");
  });

  it("should not send an auth header when no token is stored", () => {
    const localService = TestBed.inject(LocalService);
    localService.removeData(BEARER_TOKEN_STORAGE_KEY);
    service.loadConfig();
    const req = httpMock.expectOne(environment.proxyUrl + "/config");
    expect(req.request.headers.has("PI-Authorization")).toBe(false);
    req.flush({ result: { status: true, value: mockConfig } });
  });

  it("should send the stored bearer token so an authenticated reload keeps the version", () => {
    const localService = TestBed.inject(LocalService);
    localService.saveData(BEARER_TOKEN_STORAGE_KEY, "the-jwt");
    service.loadConfig();
    const req = httpMock.expectOne(environment.proxyUrl + "/config");
    expect(req.request.headers.get("PI-Authorization")).toBe("the-jwt");
    req.flush({ result: { status: true, value: mockConfig } });
    localService.removeData(BEARER_TOKEN_STORAGE_KEY);
  });

  it("should send the query of the URL the WebUI was opened with", () => {
    const openedUrl = window.location.href;
    window.history.replaceState({}, "", "/app/v2/en/?kiosk=1&lang=de%20AT");
    try {
      service.loadConfig();
      const req = httpMock.expectOne(environment.proxyUrl + "/config?kiosk=1&lang=de%20AT");
      req.flush({ result: { status: true, value: mockConfig } });
    } finally {
      window.history.replaceState({}, "", openedUrl);
    }
  });

  it("should handle error and keep default config", () => {
    service.loadConfig();
    const req = httpMock.expectOne(environment.proxyUrl + "/config");
    req.flush(null, { status: 500, statusText: "Server Error" });

    expect(service.configLoaded()).toBe(false);
    // Should keep the default config values
    expect(service.config()).toEqual({
      remote_user: "",
      force_remote_user: false,
      password_reset: false,
      hsm_ready: false,
      customization: "",
      realms: "",
      logo: "",
      page_title: "",
      show_node: "",
      external_links: false,
      has_job_queue: "false",
      login_text: "",
      gdpr_link: "",
      translation_warning: false,
      passkey_login: "show",
      passkey_autofill: false
    });
  });
});
