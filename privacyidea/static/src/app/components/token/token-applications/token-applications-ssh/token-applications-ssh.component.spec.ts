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
import { provideHttpClientTesting } from "@angular/common/http/testing";
import { ComponentFixture, TestBed } from "@angular/core/testing";
import { MatTableDataSource } from "@angular/material/table";
import { MatTabsModule } from "@angular/material/tabs";
import { CopyButtonComponent } from "@components/shared/copy-button/copy-button.component";
import { TokenApplicationsComponent } from "@components/token/token-applications/token-applications.component";
import { MachineService, TokenApplication } from "@services/machine/machine.service";
import { TokenService } from "@services/token/token.service";
import {
  MockContentService,
  MockLocalService,
  MockMachineService,
  MockNotificationService,
  MockTableUtilsService
} from "@testing/mock-services";
import { TokenApplicationsSshComponent } from "./token-applications-ssh.component";
import { TableUtilsService } from "@services/table-utils/table-utils.service";
import { ContentService } from "@services/content/content.service";
import { AuthService } from "@services/auth/auth.service";
import { MockAuthService } from "@testing/mock-services/mock-auth-service";
import { FilterValue } from "@core/models/filter_value/filter_value";
import { expectsTableStateGating } from "@testing/table-state-gating";
import { axe } from "@testing/axe";
import { provideRouter } from "@angular/router";
import { ROUTE_PATHS } from "@app/route_paths";
import { grantRights } from "@testing/toolbar-actions";

describe("TokenApplicationsSshComponent (Jest)", () => {
  let fixture: ComponentFixture<TokenApplicationsSshComponent>;
  let component: TokenApplicationsSshComponent;

  const mockTokenService: Partial<TokenService> = {};
  let machineServiceMock: MockMachineService;

  beforeEach(async () => {
    TestBed.resetTestingModule();
    await TestBed.configureTestingModule({
      imports: [TokenApplicationsSshComponent, MatTabsModule, CopyButtonComponent],
      providers: [
        provideRouter([]),
        { provide: AuthService, useClass: MockAuthService },
        provideHttpClient(),
        provideHttpClientTesting(),
        { provide: MachineService, useClass: MockMachineService },
        { provide: TokenService, useValue: mockTokenService },
        { provide: TokenApplicationsComponent, useValue: TokenApplicationsComponent },
        { provide: TableUtilsService, useClass: MockTableUtilsService },
        { provide: ContentService, useClass: MockContentService },
        MockLocalService,
        MockNotificationService
      ]
    }).compileComponents();

    fixture = TestBed.createComponent(TokenApplicationsSshComponent);
    component = fixture.componentInstance;
    machineServiceMock = TestBed.inject(MachineService) as unknown as MockMachineService;
    fixture.detectChanges();
  });

  it("empties the table while the first page loads and after an error", () => {
    machineServiceMock.tokenApplications.set(undefined as never);
    machineServiceMock.tokenApplicationResource.value.set(undefined as never);
    expect(component.dataSource().data).toEqual([]);

    machineServiceMock.tokenApplicationResource.error.set(new Error("boom"));
    expect(component.dataSource().data).toEqual([]);
  });

  it("gates the table on its read right, row count and filter", () => {
    expectsTableStateGating({
      state: component.tableState,
      right: "manage_machine_tokens"
    });
  });

  it("should create", () => {
    expect(component).toBeTruthy();
  });

  it("should have correct displayedColumns", () => {
    expect(component.displayedColumns).toEqual(["serial", "service_id", "user"]);
  });

  it("should return object strings correctly", () => {
    const options = { key1: "value1", key2: "value2" };
    expect(component.getObjectStrings(options)).toEqual(["key1: value1", "key2: value2"]);
  });

  it("links each serial to its token's and each user to the user's details page", () => {
    machineServiceMock.tokenApplications.set([
      {
        id: 1,
        serial: "SSH1",
        options: {},
        type: "sshkey",
        application: "ssh",
        user: "alice",
        user_realm: "realm1"
      } as unknown as TokenApplication
    ]);
    grantRights(["manage_machine_tokens"]);
    fixture.detectChanges();

    const href = (text: string) =>
      Array.from<HTMLAnchorElement>(fixture.nativeElement.querySelectorAll("td a[href]"))
        .find((anchor) => anchor.textContent?.trim() === text)
        ?.getAttribute("href");
    expect(href("SSH1")).toBe(ROUTE_PATHS.TOKENS_DETAILS + "SSH1");
    expect(href("alice")).toBe(ROUTE_PATHS.USERS_DETAILS + "/alice?realm=realm1");
  });

  describe("dataSource computed", () => {
    it("returns a MatTableDataSource when tokenApplications() yields data", () => {
      const fakeApps: TokenApplication[] = [
        {
          id: 1,
          machine_id: "m1",
          options: {},
          resolver: "",
          serial: "",
          type: "",
          application: ""
        } as TokenApplication
      ];
      machineServiceMock.tokenApplications!.set(fakeApps);

      // trigger recompute
      fixture.detectChanges();

      const ds = component.dataSource();
      expect(ds).toBeInstanceOf(MatTableDataSource);
      expect((ds as MatTableDataSource<TokenApplication>).data).toEqual(fakeApps);
      expect(component.length()).toBe(1);
    });
  });

  describe("inline cell filter", () => {
    it("replaces the column's filter with the clicked value, matched exactly", () => {
      machineServiceMock.activeFilter.set(new FilterValue({ value: "serial: OLD" }));

      component.addFilterValue("serial", "SSH1");

      expect(machineServiceMock.activeFilter().getValueOfKey("serial")).toBe("=SSH1");
    });
  });

  it("passes the axe accessibility checks", async () => {
    fixture.detectChanges();

    expect(await axe(fixture.nativeElement)).toHaveNoViolations();
  });
});
