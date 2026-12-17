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
import { SimpleConfirmationDialogComponent } from "@components/shared/dialog/confirmation-dialog/confirmation-dialog.component";
import { Router, provideRouter } from "@angular/router";
import { ROUTE_PATHS } from "@app/route_paths";
import { AuthService } from "@services/auth/auth.service";
import { DialogService } from "@services/dialog/dialog.service";
import { RadiusServer, RadiusServerService } from "@services/radius-server/radius-server.service";
import { TableUtilsService } from "@services/table-utils/table-utils.service";
import { MockMatDialogRef } from "@testing/mock-mat-dialog-ref";
import { expectsTableStateGating } from "@testing/table-state-gating";
import { MockAuthService, MockDialogService, MockRadiusService, MockTableUtilsService } from "@testing/mock-services";
import { Subject } from "rxjs";
import { RadiusServersComponent } from "./radius-servers.component";
import { setRights, toolbarAction, toolbarButton } from "@testing/toolbar-actions";
import { axe } from "@testing/axe";

describe("RadiusServersComponent", () => {
  let component: RadiusServersComponent;
  let fixture: ComponentFixture<RadiusServersComponent>;
  let radiusServiceMock: MockRadiusService;
  let dialogServiceMock: MockDialogService;
  let confirmClosed: Subject<boolean>;
  let router: Router;

  beforeEach(async () => {
    await TestBed.configureTestingModule({
      imports: [RadiusServersComponent],
      providers: [
        provideHttpClient(),
        provideHttpClientTesting(),
        provideRouter([]),
        { provide: RadiusServerService, useClass: MockRadiusService },
        { provide: AuthService, useClass: MockAuthService },
        { provide: DialogService, useClass: MockDialogService },
        { provide: TableUtilsService, useClass: MockTableUtilsService }
      ]
    }).compileComponents();

    radiusServiceMock = TestBed.inject(RadiusServerService) as unknown as MockRadiusService;
    radiusServiceMock.radiusServers.set([
      { identifier: "server1", server: "1.1.1.1" },
      { identifier: "server2", server: "2.2.2.2" }
    ] as unknown as RadiusServer[]);

    fixture = TestBed.createComponent(RadiusServersComponent);
    dialogServiceMock = TestBed.inject(DialogService) as unknown as MockDialogService;
    router = TestBed.inject(Router);
    confirmClosed = new Subject();
    const dialogRefMock = new MockMatDialogRef();
    dialogRefMock.afterClosed.mockReturnValue(confirmClosed);
    dialogServiceMock.openDialog.mockReturnValue(dialogRefMock);

    component = fixture.componentInstance;
    fixture.detectChanges();
  });

  it("gates the table on its read right, row count and filter", () => {
    expectsTableStateGating({
      state: component.tableState,
      right: "radiusserver_read"
    });
  });

  it("should create", () => {
    expect(component).toBeTruthy();
  });

  it("should only select the servers left by the filter", async () => {
    component.onFilterInput("server1");
    fixture.detectChanges();
    await fixture.whenStable();

    component.selector.selectAllRows();

    expect(component.selector.selectedRows().map((row) => row.identifier)).toEqual(["server1"]);
  });

  it("should display servers from service", () => {
    expect(component.radiusDataSource().data.length).toBe(2);
    expect(component.radiusDataSource().data[0].identifier).toBe("server1");
  });

  it("should filter servers", () => {
    component.onFilterInput("server1");
    expect(component.radiusDataSource().filter).toBe("server1");
  });

  it("should navigate to new server route on onCreateNewServer", () => {
    const spy = jest.spyOn(router, "navigateByUrl").mockResolvedValue(true);
    component.onCreateNewServer();
    expect(spy).toHaveBeenCalledWith(ROUTE_PATHS.EXTERNAL_SERVICES_RADIUS_NEW);
  });

  it("links each server identifier to its details page", () => {
    setRights(fixture, ["radiusserver_read"]);
    const item = radiusServiceMock.radiusServers()[0];
    const link = Array.from<HTMLAnchorElement>(fixture.nativeElement.querySelectorAll("td a[href]")).find(
      (anchor) => anchor.textContent?.trim() === item.identifier
    );
    expect(link?.getAttribute("href")).toBe(ROUTE_PATHS.EXTERNAL_SERVICES_RADIUS_DETAILS + item.identifier);
  });

  it("should delete server after confirmation", () => {
    const server = radiusServiceMock.radiusServers()[0];

    component.selector.selectRow(server);
    component.deleteSelected();

    expect(dialogServiceMock.openDialog).toHaveBeenCalled();
    confirmClosed.next(true);
    confirmClosed.complete();

    expect(radiusServiceMock.deleteRadiusServer).toHaveBeenCalledWith("server1");
  });

  describe("toolbar actions", () => {
    it("offers create and delete in that order", () => {
      expect(component["toolbarActions"]().map((action) => action.id)).toEqual(["create", "delete"]);
      expect(toolbarAction(component, "create").label).toBe("Create RADIUS Server");
      expect(toolbarAction(component, "delete").label).toBe("Delete");
    });

    it("shows both actions with radiusserver_write", () => {
      setRights(fixture, ["radiusserver_read", "radiusserver_write"]);

      expect(component["toolbarActions"]().every((action) => action.visible !== false)).toBe(true);
      expect(toolbarButton(fixture, "Create RADIUS Server")).toBeTruthy();
      expect(toolbarButton(fixture, "Delete")).toBeTruthy();
    });

    it("hides create and delete without radiusserver_write", () => {
      setRights(fixture, ["radiusserver_read"]);

      expect(toolbarAction(component, "create").visible).toBe(false);
      expect(toolbarAction(component, "delete").visible).toBe(false);
      expect(toolbarButton(fixture, "Create RADIUS Server")).toBeUndefined();
      expect(toolbarButton(fixture, "Delete")).toBeUndefined();
    });

    it("offers row selection only with radiusserver_write, the right of the one action that uses it", () => {
      const selectColumn = (): Element | null => fixture.nativeElement.querySelector("th.mat-column-select");

      setRights(fixture, ["radiusserver_read", "radiusserver_write"]);
      expect(selectColumn()).not.toBeNull();

      setRights(fixture, ["radiusserver_read"]);
      expect(selectColumn()).toBeNull();
    });

    it("draws no toolbar while the read right is denied", () => {
      setRights(fixture, []);

      expect(fixture.nativeElement.querySelector("app-table-actions")).toBeNull();
      expect(toolbarButton(fixture, "Create RADIUS Server")).toBeUndefined();
    });

    it("keeps create enabled and disables delete until a row is selected", () => {
      setRights(fixture, ["radiusserver_read", "radiusserver_write"]);

      expect(toolbarAction(component, "create").disabled).toBeFalsy();
      expect(toolbarAction(component, "delete").disabled).toBe(true);
      expect(toolbarButton(fixture, "Create RADIUS Server")?.disabled).toBe(false);
      expect(toolbarButton(fixture, "Delete")?.disabled).toBe(true);

      component.selector.selectRow(radiusServiceMock.radiusServers()[0]);
      fixture.detectChanges();

      expect(toolbarAction(component, "create").disabled).toBeFalsy();
      expect(toolbarAction(component, "delete").disabled).toBe(false);
      expect(toolbarButton(fixture, "Delete")?.disabled).toBe(false);
    });

    it("runs create by opening the new-entry route", () => {
      const navigate = jest.spyOn(router, "navigateByUrl").mockResolvedValue(true);
      navigate.mockClear();

      toolbarAction(component, "create").run?.();

      expect(navigate).toHaveBeenCalledTimes(1);
      expect(navigate).toHaveBeenCalledWith(ROUTE_PATHS.EXTERNAL_SERVICES_RADIUS_NEW);
    });

    it("runs delete by confirming and then deleting the selected row", () => {
      component.selector.selectRow(radiusServiceMock.radiusServers()[0]);

      toolbarAction(component, "delete").run?.();

      expect(dialogServiceMock.openDialog).toHaveBeenCalledWith(
        expect.objectContaining({ component: SimpleConfirmationDialogComponent })
      );
      expect(radiusServiceMock.deleteRadiusServer).not.toHaveBeenCalled();
      confirmClosed.next(true);
      confirmClosed.complete();

      expect(radiusServiceMock.deleteRadiusServer).toHaveBeenCalledTimes(1);
      expect(radiusServiceMock.deleteRadiusServer).toHaveBeenCalledWith("server1");
    });

    it("runs create from its rendered button", () => {
      setRights(fixture, ["radiusserver_read", "radiusserver_write"]);
      const navigate = jest.spyOn(router, "navigateByUrl").mockResolvedValue(true);
      navigate.mockClear();

      toolbarButton(fixture, "Create RADIUS Server")?.click();

      expect(navigate).toHaveBeenCalledWith(ROUTE_PATHS.EXTERNAL_SERVICES_RADIUS_NEW);
    });

    it("runs delete from its rendered button once a row is selected", () => {
      setRights(fixture, ["radiusserver_read", "radiusserver_write"]);
      component.selector.selectRow(radiusServiceMock.radiusServers()[0]);
      fixture.detectChanges();

      toolbarButton(fixture, "Delete")?.click();

      expect(dialogServiceMock.openDialog).toHaveBeenCalledWith(
        expect.objectContaining({ component: SimpleConfirmationDialogComponent })
      );
    });
  });

  describe("empty state", () => {
    beforeEach(() => {
      radiusServiceMock.radiusServers.set([]);
    });

    it("offers the create button and hint with radiusserver_write", () => {
      setRights(fixture, ["radiusserver_read", "radiusserver_write"]);

      const state: HTMLElement = fixture.nativeElement.querySelector("app-table-state");
      expect(state.querySelector("button")?.textContent).toContain("Create RADIUS Server");
      expect(state.textContent).toContain("Create a RADIUS server to forward authentication requests to it.");
    });

    it("offers neither button nor hint without radiusserver_write", () => {
      setRights(fixture, ["radiusserver_read"]);

      const state: HTMLElement = fixture.nativeElement.querySelector("app-table-state");
      expect(state.querySelector("button")).toBeNull();
      expect(state.textContent).not.toContain("Create a RADIUS server to forward authentication requests to it.");
    });
  });

  it("passes the axe accessibility checks", async () => {
    fixture.detectChanges();

    expect(await axe(fixture.nativeElement)).toHaveNoViolations();
  });
});
