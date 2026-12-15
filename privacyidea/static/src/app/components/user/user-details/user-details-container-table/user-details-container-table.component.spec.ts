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
import { LiveAnnouncer } from "@angular/cdk/a11y";
import { WritableSignal } from "@angular/core";
import { ComponentFixture, TestBed } from "@angular/core/testing";

import { provideHttpClient } from "@angular/common/http";
import { provideHttpClientTesting } from "@angular/common/http/testing";
import { PiResponse } from "@app/app.component";
import { AuthService } from "@services/auth/auth.service";
import { StateAnnouncerService } from "@services/state-announcer/state-announcer.service";
import { ContainerDetailData, ContainerDetails, ContainerService } from "@services/container/container.service";
import { ContentService } from "@services/content/content.service";
import { DialogService } from "@services/dialog/dialog.service";
import { TableUtilsService } from "@services/table-utils/table-utils.service";
import { UserService } from "@services/user/user.service";
import {
  MockAuthService,
  MockContainerService,
  MockContentService,
  MockLoadingService,
  MockLocalService,
  MockNotificationService,
  MockPiResponse,
  MockTableUtilsService,
  MockUserService
} from "@testing/mock-services";
import { of } from "rxjs";
import { UserDetailsContainerTableComponent } from "./user-details-container-table.component";
import { expectsTableStateGating } from "@testing/table-state-gating";
import { axe } from "@testing/axe";
import { provideRouter } from "@angular/router";
import { ROUTE_PATHS } from "@app/route_paths";

describe("UserDetailsContainerTableComponent", () => {
  let fixture: ComponentFixture<UserDetailsContainerTableComponent>;
  let component: UserDetailsContainerTableComponent;

  let containerServiceMock: MockContainerService;
  let authServiceMock: MockAuthService;
  let userServiceMock: MockUserService;

  beforeEach(async () => {
    TestBed.resetTestingModule();

    await TestBed.configureTestingModule({
      imports: [UserDetailsContainerTableComponent],
      providers: [
        provideRouter([]),
        provideHttpClient(),
        provideHttpClientTesting(),
        { provide: ContainerService, useClass: MockContainerService },
        { provide: TableUtilsService, useClass: MockTableUtilsService },
        { provide: ContentService, useClass: MockContentService },
        { provide: AuthService, useClass: MockAuthService },
        { provide: UserService, useClass: MockUserService },
        MockLocalService,
        MockNotificationService,
        MockLoadingService
      ]
    }).compileComponents();

    fixture = TestBed.createComponent(UserDetailsContainerTableComponent);

    containerServiceMock = TestBed.inject(ContainerService) as unknown as MockContainerService;
    authServiceMock = TestBed.inject(AuthService) as unknown as MockAuthService;
    userServiceMock = TestBed.inject(UserService) as unknown as MockUserService;
    // Through the rights signal rather than by pinning actionAllowed: a constant answer reads no
    // signal, so anything computed from it caches its first verdict and never re-evaluates.
    authServiceMock.authData.set({
      ...MockAuthService.MOCK_AUTH_DATA,
      rights: ["container_list", "container_create", "container_delete", "container_unassign_user", "container_state"]
    });

    component = fixture.componentInstance;
    fixture.detectChanges();
  });

  afterEach(() => jest.clearAllMocks());

  it("gates the table on its read right, row count and filter", () => {
    expectsTableStateGating({
      state: component.tableState,
      right: "container_list"
    });
  });

  it("announces the new state of a container after its state was toggled", () => {
    const announcer = TestBed.inject(StateAnnouncerService);
    const announce = jest.spyOn(announcer, "containerActiveChanged").mockImplementation();
    component.handleStateClick({ serial: "CONT1", states: ["active"] } as ContainerDetailData);
    expect(announce).toHaveBeenCalledWith("CONT1", false);
    component.handleStateClick({ serial: "CONT2", states: [] } as unknown as ContainerDetailData);
    expect(announce).toHaveBeenCalledWith("CONT2", true);
  });

  it("should create", () => {
    expect(component).toBeTruthy();
  });

  it("has the select column first followed by the data columns", () => {
    expect(component.displayedColumns).toEqual(["select", "serial", "type", "states", "description", "realms"]);
  });

  it("leaves the data source's sort unset so it keeps a working change subscription", () => {
    // MatTableDataSource reads _sort.sortChange/_sort.initialized whenever the table reconnects.
    // Anything that is not a MatSort there makes that a merge() over undefined, which throws and
    // leaves the data source unable to render. Ordering is done by this component, not by the
    // data source, so the seat stays empty.
    expect(component.dataSource.sort).toBeFalsy();
  });

  describe("userContainers signal", () => {
    const mockContainers: ContainerDetailData[] = [
      { serial: "CONT-1", type: "generic", states: [], realms: [], tokens: [], users: [] }
    ];

    it("returns [] on resource error", () => {
      containerServiceMock.userContainersResource.value.set(
        MockPiResponse.fromValue({ containers: mockContainers, count: 1 }) as unknown as PiResponse<ContainerDetails>
      );
      expect(component.userContainers()).toEqual(mockContainers);

      containerServiceMock.userContainersResource.error.set(new Error("network error"));
      expect(component.userContainers()).toEqual([]);
    });

    it("returns [] while loading with no previous containers", () => {
      containerServiceMock.userContainersResource.value.set(undefined);
      (containerServiceMock.userContainersResource.isLoading as WritableSignal<boolean>).set(true);
      expect(component.userContainers()).toEqual([]);
    });

    it("retains previous containers while loading", () => {
      containerServiceMock.userContainersResource.value.set(
        MockPiResponse.fromValue({ containers: mockContainers, count: 1 }) as unknown as PiResponse<ContainerDetails>
      );
      expect(component.userContainers()); // prime previous
      containerServiceMock.userContainersResource.value.set(undefined);
      (containerServiceMock.userContainersResource.isLoading as WritableSignal<boolean>).set(true);
      expect(component.userContainers()).toEqual(mockContainers);
    });

    it("returns containers on successful load", () => {
      containerServiceMock.userContainersResource.value.set(
        MockPiResponse.fromValue({ containers: mockContainers, count: 1 }) as unknown as PiResponse<ContainerDetails>
      );
      expect(component.userContainers()).toEqual(mockContainers);
    });
  });

  const showContainers = (...rows: ContainerDetailData[]) => {
    component.userContainers.set(rows);
    fixture.detectChanges();
    component.selector.deselectAllRows();
  };

  it("links each serial to its container's details page", () => {
    const containers: ContainerDetailData[] = [
      { serial: "CONT-LINKED", type: "generic", states: [], realms: [], tokens: [], users: [] }
    ];
    containerServiceMock.userContainersResource.value.set(
      MockPiResponse.fromValue({ containers, count: 1 }) as unknown as PiResponse<ContainerDetails>
    );
    fixture.detectChanges();

    const serial = "CONT-LINKED";
    const link = Array.from<HTMLAnchorElement>(fixture.nativeElement.querySelectorAll("td a[href]")).find(
      (anchor) => anchor.textContent?.trim() === serial
    );
    expect(link?.getAttribute("href")).toBe(ROUTE_PATHS.CONTAINERS_DETAILS + serial);
  });

  describe("selection", () => {
    it("has nothing to select when the resource has no value", () => {
      containerServiceMock.userContainersResource.value.set(undefined);
      fixture.detectChanges();

      expect(component.selector.hasVisibleRows()).toBe(false);
      expect(component.selector.allRowsSelected()).toBe(false);
    });

    it("scopes the selection to the containers of the user", () => {
      showContainers(
        { serial: "C-1", states: [] } as unknown as ContainerDetailData,
        { serial: "C-2", states: [] } as unknown as ContainerDetailData
      );

      component.selector.selectAllRows();

      expect(component.selector.selectedRows().map((row) => row.serial)).toEqual(["C-1", "C-2"]);
      expect(component.selector.allRowsSelected()).toBe(true);
    });
  });

  describe("deleteSelected", () => {
    const selected: ContainerDetailData[] = [
      { serial: "C-1", states: [] } as unknown as ContainerDetailData,
      { serial: "C-2", states: [] } as unknown as ContainerDetailData
    ];

    function mockDialogResult(result: unknown): void {
      jest
        .spyOn((component as unknown as { dialogService: DialogService }).dialogService, "openDialog")
        .mockReturnValue({ afterClosed: () => of(result) } as ReturnType<DialogService["openDialog"]>);
    }

    it("deletes every selected container and reloads when confirmed", () => {
      showContainers(...selected);
      component.selector.selectAllRows();
      mockDialogResult(true);

      component.deleteSelected();

      expect(containerServiceMock.deleteContainer).toHaveBeenCalledWith("C-1");
      expect(containerServiceMock.deleteContainer).toHaveBeenCalledWith("C-2");
      expect(containerServiceMock.userContainersResource.reload).toHaveBeenCalledTimes(1);
    });

    it("does nothing when the confirmation is dismissed", () => {
      showContainers(...selected);
      component.selector.selectAllRows();
      mockDialogResult(false);

      component.deleteSelected();

      expect(containerServiceMock.deleteContainer).not.toHaveBeenCalled();
      expect(containerServiceMock.userContainersResource.reload).not.toHaveBeenCalled();
    });
  });

  it("unassignSelected unassigns each container for the current user and reloads", () => {
    userServiceMock.detailsUser.set({ username: "alice", realm: "r1" });
    userServiceMock.selectedUserRealm.set("r1");
    showContainers(
      { serial: "C-1", states: [] } as unknown as ContainerDetailData,
      { serial: "C-2", states: [] } as unknown as ContainerDetailData
    );
    component.selector.selectAllRows();

    component.unassignSelected();

    expect(containerServiceMock.unassignUser).toHaveBeenCalledWith("C-1", "alice", "r1");
    expect(containerServiceMock.unassignUser).toHaveBeenCalledWith("C-2", "alice", "r1");
    expect(containerServiceMock.userContainersResource.reload).toHaveBeenCalledTimes(1);
  });

  it("toggleActiveSelected toggles each container and reloads", () => {
    showContainers(
      { serial: "C-1", states: ["active"] } as unknown as ContainerDetailData,
      { serial: "C-2", states: ["disabled"] } as unknown as ContainerDetailData
    );
    component.selector.selectAllRows();

    component.toggleActiveSelected();

    expect(containerServiceMock.toggleActive).toHaveBeenCalledWith("C-1", ["active"]);
    expect(containerServiceMock.toggleActive).toHaveBeenCalledWith("C-2", ["disabled"]);
    expect(containerServiceMock.userContainersResource.reload).toHaveBeenCalledTimes(1);
  });

  it("toggleActiveSelected announces the bulk result", () => {
    const announce = jest.spyOn(TestBed.inject(StateAnnouncerService), "containersActiveToggled").mockImplementation();
    showContainers(
      { serial: "C-1", states: ["active"] } as unknown as ContainerDetailData,
      { serial: "C-2", states: ["disabled"] } as unknown as ContainerDetailData
    );
    component.selector.selectAllRows();

    component.toggleActiveSelected();

    expect(announce).toHaveBeenCalledWith(2);
  });

  it("toggleActiveSelected announces a single container in the singular", () => {
    const announce = jest.spyOn(TestBed.inject(LiveAnnouncer), "announce").mockResolvedValue();
    showContainers({ serial: "C-1", states: ["active"] } as unknown as ContainerDetailData);
    component.selector.selectAllRows();

    component.toggleActiveSelected();

    expect(announce).toHaveBeenCalledWith("The active state of 1 container was toggled.", "polite");
  });

  it("keys its rows by serial and keeps the focus in the table when a row goes", () => {
    showContainers({ serial: "C-1", states: ["active"] } as unknown as ContainerDetailData);
    const table = fixture.nativeElement.querySelector("table") as HTMLElement;
    expect(table.getAttribute("tabindex")).toBe("-1");
    expect(component["trackBySerial"](0, { serial: "C-1" })).toBe("C-1");
  });

  it("passes the axe accessibility checks", async () => {
    fixture.detectChanges();

    expect(await axe(fixture.nativeElement)).toHaveNoViolations();
  });
});
