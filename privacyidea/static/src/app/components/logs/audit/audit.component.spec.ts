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
import { ApplicationRef } from "@angular/core";
import { ComponentFixture, TestBed } from "@angular/core/testing";
import { MatPaginator } from "@angular/material/paginator";
import { MatTableDataSource } from "@angular/material/table";
import { By } from "@angular/platform-browser";
import { ActivatedRoute } from "@angular/router";
import { FilterValue } from "@core/models/filter_value/filter_value";
import { AuditData, AuditService } from "@services/audit/audit.service";
import { AuthService } from "@services/auth/auth.service";
import { ContainerService } from "@services/container/container.service";
import { TokenService } from "@services/token/token.service";
import { ContentService } from "@services/content/content.service";
import { TableUtilsService } from "@services/table-utils/table-utils.service";
import {
  MockAuditService,
  MockContainerService,
  MockContentService,
  MockLocalService,
  MockNotificationService,
  MockPiResponse,
  MockTokenService
} from "@testing/mock-services";
import { MockAuthService } from "@testing/mock-services/mock-auth-service";
import { expectsTableStateGating } from "@testing/table-state-gating";
import { MockTableUtilsService } from "@testing/mock-services/mock-table-utils-service";
import { of } from "rxjs";
import { AuditComponent } from "./audit.component";
import { AuditSelfServiceComponent } from "./audit.self-service.component";
import { axe } from "@testing/axe";

describe("AuditComponent (unit)", () => {
  let fixture: ComponentFixture<AuditComponent>;
  let component: AuditComponent;
  let mockAuditService: MockAuditService;
  let mockTableUtilsService: MockTableUtilsService;

  beforeEach(async () => {
    TestBed.resetTestingModule();

    TestBed.overrideComponent(AuditComponent, {
      set: {
        template: "<div></div>",
        animations: []
      }
    });

    TestBed.overrideComponent(AuditSelfServiceComponent, {
      set: {
        template: "<div></div>",
        animations: []
      }
    });

    await TestBed.configureTestingModule({
      imports: [AuditComponent],
      providers: [
        provideHttpClient(),
        provideHttpClientTesting(),
        { provide: ContainerService, useClass: MockContainerService },
        { provide: TokenService, useClass: MockTokenService },
        { provide: ActivatedRoute, useValue: { params: of({ id: "123" }) } },
        { provide: MockAuditService, useClass: MockAuditService },
        { provide: MockTableUtilsService, useClass: MockTableUtilsService },
        { provide: MockContentService, useClass: MockContentService },
        { provide: MockAuthService, useClass: MockAuthService },
        { provide: AuditService, useExisting: MockAuditService },
        { provide: TableUtilsService, useExisting: MockTableUtilsService },
        { provide: ContentService, useExisting: MockContentService },
        { provide: AuthService, useExisting: MockAuthService },
        MockLocalService,
        MockNotificationService
      ]
    }).compileComponents();

    jest.useFakeTimers();

    fixture = TestBed.createComponent(AuditComponent);
    component = fixture.componentInstance;
    mockAuditService = TestBed.inject(MockAuditService);
    mockTableUtilsService = TestBed.inject(MockTableUtilsService);
    fixture.detectChanges();
  });

  afterEach(() => {
    jest.useRealTimers();
    jest.clearAllMocks();
  });

  it("gates the table on its read right, row count and filter", () => {
    expectsTableStateGating({
      state: component.tableState,
      right: "auditlog"
    });
  });

  it("creates", () => {
    expect(component).toBeTruthy();
    expect(component.columnKeys.length).toBe(component.columnKeysMap.length);
  });

  it("creates self service", () => {
    const selfFixture = TestBed.createComponent(AuditSelfServiceComponent);
    expect(selfFixture.componentInstance).toBeTruthy();
  });

  describe("inline cell filter", () => {
    it("filters by the API keyword the column maps to", () => {
      component.apiFilterKeyMap["realm"] = "realm_name";

      component.addFilterValue("realm", "defrealm");

      expect(mockAuditService.activeFilter().getValueOfKey("realm_name")).toBe("=defrealm");
      expect(mockAuditService.activeFilter().hasKey("realm")).toBe(false);
    });

    it("filters by the column key itself when it has no API mapping", () => {
      mockAuditService.activeFilter.set(new FilterValue({ value: "serial: OLD" }));

      component.addFilterValue("serial", "HOTP1");

      expect(mockAuditService.activeFilter().getValueOfKey("serial")).toBe("=HOTP1");
    });

    it("keeps a day and a policy a partial match", () => {
      component.addFilterValue("startdate", "2026-09-25");
      component.addFilterValue("policies", "otp");

      expect(mockAuditService.activeFilter().getValueOfKey("startdate")).toBe("2026-09-25");
      expect(mockAuditService.activeFilter().getValueOfKey("policies")).toBe("otp");
    });
  });

  describe("page‑related derived signals", () => {
    it.each`
      count | expectedOptions
      ${12} | ${[5, 10, 25, 50]}
      ${10} | ${[5, 10, 25, 50]}
      ${60} | ${[5, 10, 25, 50]}
    `("total=$count → pageSizeOptions=$expectedOptions", ({ count, expectedOptions }) => {
      mockAuditService.auditResource.value.set({
        detail: undefined,
        id: 0,
        jsonrpc: "",
        signature: "",
        time: 0,
        version: "",
        versionnumber: "",
        result: {
          value: {
            count,
            auditdata: [],
            auditcolumns: [],
            current: 0
          },
          status: true
        }
      });
      expect(component.totalLength()).toBe(count);
      expect(component.pageSizeOptions()).toEqual(expectedOptions);
    });
  });

  it("pageSizeOptions should add custom page size if not included in default options", () => {
    const defaultOptions = [5, 10, 25, 50];
    mockTableUtilsService.pageSizeOptions.set(defaultOptions);
    expect(component.pageSizeOptions()).toEqual(defaultOptions);

    // Check custom page size is added but does not mutate the options from the service
    const customOptions = [5, 10, 15, 25, 50];
    mockAuditService.pageSize.set(15);
    expect(component.pageSizeOptions()).toEqual(customOptions);
    expect(mockTableUtilsService.pageSizeOptions()).toEqual(defaultOptions);

    // custom page size should still be included if selected pageSize changes
    mockAuditService.pageSize.set(10);
    expect(component.pageSizeOptions()).toEqual(customOptions);
  });

  it("auditDataSource updates when auditResource changes", () => {
    const rows: AuditData[] = [{ user: "alice" } as AuditData];
    mockAuditService.auditResource.value.set({
      detail: undefined,
      id: 0,
      jsonrpc: "",
      signature: "",
      time: 0,
      version: "",
      versionnumber: "",
      result: {
        value: {
          count: 1,
          auditdata: rows,
          auditcolumns: [],
          current: 0
        },
        status: true
      }
    });
    expect(component.auditDataSource() instanceof MatTableDataSource).toBe(true);
    expect(component.auditDataSource().data).toEqual(rows);
  });

  it("onPageEvent stores the 0-based paginator index as the 1-based API page", () => {
    component.onPageEvent({
      pageSize: 15,
      pageIndex: 2,
      length: 0,
      previousPageIndex: 1
    });
    expect(mockAuditService.pageSize()).toBe(15);
    expect(mockAuditService.pageIndex()).toBe(3);
  });
});

describe("AuditComponent (template rendering)", () => {
  let fixture: ComponentFixture<AuditComponent>;
  let component: AuditComponent;
  let mockAuditService: MockAuditService;

  beforeEach(async () => {
    TestBed.resetTestingModule();

    await TestBed.configureTestingModule({
      imports: [AuditComponent],
      providers: [
        provideHttpClient(),
        provideHttpClientTesting(),
        { provide: ContainerService, useClass: MockContainerService },
        { provide: TokenService, useClass: MockTokenService },
        { provide: ActivatedRoute, useValue: { params: of({ id: "123" }) } },
        { provide: MockAuditService, useClass: MockAuditService },
        { provide: MockTableUtilsService, useClass: MockTableUtilsService },
        { provide: MockContentService, useClass: MockContentService },
        { provide: MockAuthService, useClass: MockAuthService },
        { provide: AuditService, useExisting: MockAuditService },
        { provide: TableUtilsService, useExisting: MockTableUtilsService },
        { provide: ContentService, useExisting: MockContentService },
        { provide: AuthService, useExisting: MockAuthService },
        MockLocalService,
        MockNotificationService
      ]
    }).compileComponents();

    const authServiceMock = TestBed.inject(AuthService) as unknown as MockAuthService;
    authServiceMock.authData.set({ ...MockAuthService.MOCK_AUTH_DATA, rights: ["auditlog"] });

    fixture = TestBed.createComponent(AuditComponent);
    component = fixture.componentInstance;
    mockAuditService = TestBed.inject(MockAuditService);
    fixture.detectChanges();
  });

  afterEach(() => {
    jest.clearAllMocks();
  });

  const showRows = (rows: AuditData[], count = 1) =>
    mockAuditService.auditResource.value.set({
      detail: undefined,
      id: 0,
      jsonrpc: "",
      signature: "",
      time: 0,
      version: "",
      versionnumber: "",
      result: {
        value: {
          count,
          auditdata: rows,
          auditcolumns: [],
          current: 0
        },
        status: true
      }
    });

  it.each([AuditComponent, AuditSelfServiceComponent])(
    "%p shows the 1-based API page on the 0-based paginator",
    (componentType) => {
      const pageFixture = TestBed.createComponent(componentType);
      showRows(
        Array.from({ length: 10 }, () => ({}) as AuditData),
        25
      );
      mockAuditService.pageIndex.set(2);
      pageFixture.detectChanges();

      const paginator = pageFixture.debugElement.query(By.directive(MatPaginator)).componentInstance as MatPaginator;
      expect(paginator.pageIndex).toBe(1);
    }
  );

  it("renders the startdate column as one ISO date and time, not the raw server string", () => {
    showRows([{ startdate: "2026-01-15T10:00:00.123456" } as AuditData]);
    fixture.detectChanges();

    const startdateColumnIndex = component.columnKeysMap.findIndex((c) => c.key === "startdate");
    const cells = fixture.nativeElement.querySelectorAll("tbody td");
    const cellText = cells[startdateColumnIndex].textContent.trim();

    expect(cellText).toContain("2026-01-15 10:00:00");
    expect(cellText).not.toContain("2026-01-15T10:00:00");
  });

  it.each([
    ["admin", AuditComponent],
    ["self-service", AuditSelfServiceComponent]
  ])("names the %s filter input by its visible label", (_, componentType) => {
    showRows([{ startdate: "2026-01-15T10:00:00.123456" } as AuditData]);
    const filterFixture = TestBed.createComponent<AuditComponent>(componentType);
    filterFixture.detectChanges();
    const element: HTMLElement = filterFixture.nativeElement;
    const input = element.querySelector<HTMLInputElement>(".mat-mdc-form-field input")!;

    expect(input.hasAttribute("aria-label")).toBe(false);
    expect(element.querySelector(`label[for="${input.id}"]`)?.textContent).toContain("Filter Audit Log");
  });

  describe("links", () => {
    const hrefOf = (element: HTMLElement, text: string) =>
      Array.from(element.querySelectorAll<HTMLAnchorElement>("tbody a"))
        .find((a) => a.textContent?.trim() === text)
        ?.getAttribute("href");

    beforeEach(() => showRows([{ serial: "S-1", container_serial: "C-1", user: "alice", realm: "r1" } as AuditData]));

    describe.each([
      ["admin", AuditComponent],
      ["self-service", AuditSelfServiceComponent]
    ])("%s link checks", (_, componentType) => {
      let httpMock: HttpTestingController;

      const render = async (
        options: {
          ownedTokens?: string[];
          ownedContainers?: string[];
          tokenFails?: boolean;
          containerFails?: boolean;
        } = {}
      ) => {
        httpMock = TestBed.inject(HttpTestingController);
        // The shared outer fixture would issue the same requests a second time.
        fixture.destroy();
        const linkFixture = TestBed.createComponent<AuditComponent>(componentType);
        linkFixture.detectChanges();
        const tokenRequests = httpMock.match((r) => r.url === TestBed.inject(TokenService).tokenBaseUrl);
        tokenRequests.forEach((request) =>
          options.tokenFails
            ? request.flush("err", { status: 500, statusText: "Server Error" })
            : request.flush(
                MockPiResponse.fromValue({
                  count: 0,
                  current: 1,
                  tokens: (options.ownedTokens ?? []).map((serial) => ({ serial }))
                })
              )
        );
        const containerRequests = httpMock.match((r) => r.url === TestBed.inject(ContainerService).containerBaseUrl);
        containerRequests.forEach((request) => {
          const serial = request.request.params.get("container_serial") ?? "";
          if (options.containerFails) {
            request.flush("err", { status: 500, statusText: "Server Error" });
            return;
          }
          const owned = (options.ownedContainers ?? []).includes(serial);
          request.flush(MockPiResponse.fromValue({ containers: owned ? [{ serial }] : [], count: owned ? 1 : 0 }));
        });
        await TestBed.inject(ApplicationRef).whenStable();
        linkFixture.detectChanges();
        return { element: linkFixture.nativeElement as HTMLElement, tokenRequests, containerRequests };
      };

      beforeEach(() => {
        (TestBed.inject(AuthService) as unknown as MockAuthService).authData.set({
          ...MockAuthService.MOCK_AUTH_DATA,
          rights: ["auditlog", "container_list"]
        });
      });

      afterEach(() => httpMock.verify());

      it("links the serials that are linkable", async () => {
        const { element } = await render({ ownedTokens: ["S-1"], ownedContainers: ["C-1"] });

        expect(hrefOf(element, "S-1")).toBe("/tokens/details/S-1");
        expect(hrefOf(element, "C-1")).toBe("/containers/details/C-1");
      });

      it("shows serials that are not linkable as plain text", async () => {
        const { element } = await render();

        expect(hrefOf(element, "S-1")).toBeUndefined();
        expect(hrefOf(element, "C-1")).toBeUndefined();
        expect(element.querySelector("tbody")!.textContent).toContain("S-1");
        expect(element.querySelector("tbody")!.textContent).toContain("C-1");
      });

      it("treats a failed token and container check as not linkable", async () => {
        const { element } = await render({ tokenFails: true, containerFails: true });

        expect(hrefOf(element, "S-1")).toBeUndefined();
        expect(hrefOf(element, "C-1")).toBeUndefined();
      });

      it("asks for the distinct visible token serials in one request and skips wildcard, list and empty serials", async () => {
        showRows([
          { serial: "B" },
          { serial: "A" },
          { serial: "B" },
          { serial: "X*" },
          { serial: "P,Q" },
          { serial: "" }
        ] as AuditData[]);
        const { tokenRequests } = await render({ ownedTokens: ["A"] });

        expect(tokenRequests).toHaveLength(1);
        expect(tokenRequests[0].request.params.get("serial")).toBe("A,B");
        expect(tokenRequests[0].request.params.get("pagesize")).toBe("2");
        expect(tokenRequests[0].request.params.get("page")).toBe("1");
      });

      it("sends one container request per distinct container serial", async () => {
        showRows([
          ...Array.from({ length: 5 }, () => ({ container_serial: "C-1" })),
          { container_serial: "C-2" },
          { container_serial: "X*" },
          { container_serial: "" }
        ] as AuditData[]);
        const { containerRequests } = await render({ ownedContainers: ["C-1"] });

        expect(containerRequests.map((r) => r.request.params.get("container_serial"))).toEqual(["C-1", "C-2"]);
        containerRequests.forEach((r) => {
          expect(r.request.params.get("no_token")).toBe("1");
          expect(r.request.params.get("pagesize")).toBe("1");
          expect(r.request.params.get("page")).toBe("1");
        });
      });

      it("sends no container request and shows plain text without container_list", async () => {
        (TestBed.inject(AuthService) as unknown as MockAuthService).authData.set({
          ...MockAuthService.MOCK_AUTH_DATA,
          rights: ["auditlog"]
        });
        const { element, containerRequests } = await render({ ownedContainers: ["C-1"] });

        expect(containerRequests).toHaveLength(0);
        expect(hrefOf(element, "C-1")).toBeUndefined();
      });
    });

    it.each([
      ["admin", AuditComponent],
      ["self-service", AuditSelfServiceComponent]
    ])("passes the %s axe accessibility checks", async (_, componentType) => {
      const axeFixture = TestBed.createComponent<AuditComponent>(componentType);
      axeFixture.detectChanges();

      expect(await axe(axeFixture.nativeElement)).toHaveNoViolations();
    });

    it("links admins to the details of the user in their realm", () => {
      fixture.detectChanges();

      expect(hrefOf(fixture.nativeElement, "alice")).toBe("/users/details/alice?realm=r1");
    });

    it("links users to their own details", () => {
      const selfFixture = TestBed.createComponent(AuditSelfServiceComponent);
      selfFixture.detectChanges();

      expect(hrefOf(selfFixture.nativeElement, "alice")).toBe("/users/details");
    });
  });
});
