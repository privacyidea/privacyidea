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
import { provideRouter, Router } from "@angular/router";
import { ROUTE_PATHS } from "@app/route_paths";
import { ServiceIdsComponent } from "@components/external-services/service-ids/service-ids.component";
import { AuthService } from "@services/auth/auth.service";
import { DialogService } from "@services/dialog/dialog.service";
import { ServiceIdService } from "@services/service-id/service-id.service";
import { TableUtilsService } from "@services/table-utils/table-utils.service";
import { MockMatDialogRef } from "@testing/mock-mat-dialog-ref";
import { expectsTableStateGating } from "@testing/table-state-gating";
import {
  MockAuthService,
  MockDialogService,
  MockServiceIdService,
  MockTableUtilsService
} from "@testing/mock-services";
import { Subject } from "rxjs";
import { setRights, toolbarAction, toolbarButton } from "@testing/toolbar-actions";
import { axe } from "@testing/axe";

describe("ServiceIdsComponent", () => {
  let component: ServiceIdsComponent;
  let fixture: ComponentFixture<ServiceIdsComponent>;
  let serviceIdServiceMock: MockServiceIdService;
  let dialogServiceMock: MockDialogService;
  let confirmClosed: Subject<boolean>;
  let router: Router;

  beforeEach(async () => {
    await TestBed.configureTestingModule({
      imports: [ServiceIdsComponent],
      providers: [
        provideHttpClient(),
        provideHttpClientTesting(),
        provideRouter([]),
        { provide: ServiceIdService, useClass: MockServiceIdService },
        { provide: AuthService, useClass: MockAuthService },
        { provide: DialogService, useClass: MockDialogService },
        { provide: TableUtilsService, useClass: MockTableUtilsService }
      ]
    }).compileComponents();

    serviceIdServiceMock = TestBed.inject(ServiceIdService) as unknown as MockServiceIdService;
    serviceIdServiceMock.serviceIds.set([
      { servicename: "service1", description: "desc1", id: 1 },
      { servicename: "service2", description: "desc2", id: 2 }
    ]);

    fixture = TestBed.createComponent(ServiceIdsComponent);
    dialogServiceMock = TestBed.inject(DialogService) as unknown as MockDialogService;
    router = TestBed.inject(Router);
    jest.spyOn(router, "navigateByUrl").mockResolvedValue(true);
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
      right: "serviceid_list"
    });
  });

  it("should create", () => {
    expect(component).toBeTruthy();
  });

  it("should only select the service IDs left by the filter", async () => {
    component.onFilterInput("service1");
    fixture.detectChanges();
    await fixture.whenStable();

    component.selector.selectAllRows();

    expect(component.selector.selectedRows().map((row) => row.servicename)).toEqual(["service1"]);
  });

  it("should display service IDs from service", () => {
    expect(component.serviceIdDataSource().data.length).toBe(2);
    expect(component.serviceIdDataSource().data[0].servicename).toBe("service1");
  });

  it("should filter service IDs", () => {
    component.onFilterInput("service1");
    expect(component.serviceIdDataSource().filter).toBe("service1");
  });

  it("links each service ID name to its details page", () => {
    setRights(fixture, ["serviceid_list"]);
    const item = serviceIdServiceMock.serviceIds()[0];
    const link = Array.from<HTMLAnchorElement>(fixture.nativeElement.querySelectorAll("td a[href]")).find(
      (anchor) => anchor.textContent?.trim() === item.servicename
    );
    expect(link?.getAttribute("href")).toBe(ROUTE_PATHS.EXTERNAL_SERVICES_SERVICE_IDS_DETAILS + item.servicename);
  });

  it("should navigate to create page", () => {
    component.onCreateNewServiceId();
    expect(router.navigateByUrl).toHaveBeenCalledWith(ROUTE_PATHS.EXTERNAL_SERVICES_SERVICE_IDS_NEW);
  });

  it("should delete service ID after confirmation", async () => {
    const serviceId = serviceIdServiceMock.serviceIds()[0];
    component.selector.selectRow(serviceId);
    component.deleteSelected();
    expect(dialogServiceMock.openDialog).toHaveBeenCalled();
    confirmClosed.next(true);
    confirmClosed.complete();
    expect(serviceIdServiceMock.deleteServiceId).toHaveBeenCalledWith("service1");
  });

  describe("toolbar actions", () => {
    it("offers create and delete in that order", () => {
      expect(component["toolbarActions"]().map((action) => action.id)).toEqual(["create", "delete"]);
      expect(toolbarAction(component, "create").label).toBe("Create Service ID");
      expect(toolbarAction(component, "delete").label).toBe("Delete");
    });

    it("shows both actions with serviceid_add and serviceid_delete", () => {
      setRights(fixture, ["serviceid_list", "serviceid_add", "serviceid_delete"]);

      expect(component["toolbarActions"]().every((action) => action.visible !== false)).toBe(true);
      expect(toolbarButton(fixture, "Create Service ID")).toBeTruthy();
      expect(toolbarButton(fixture, "Delete")).toBeTruthy();
    });

    it("hides create without serviceid_add", () => {
      setRights(fixture, ["serviceid_list", "serviceid_delete"]);

      expect(toolbarAction(component, "create").visible).toBe(false);
      expect(toolbarButton(fixture, "Create Service ID")).toBeUndefined();
      expect(toolbarButton(fixture, "Delete")).toBeTruthy();
    });

    it("hides delete without serviceid_delete", () => {
      setRights(fixture, ["serviceid_list", "serviceid_add"]);

      expect(toolbarAction(component, "delete").visible).toBe(false);
      expect(toolbarButton(fixture, "Delete")).toBeUndefined();
      expect(toolbarButton(fixture, "Create Service ID")).toBeTruthy();
    });

    it("offers row selection only with serviceid_delete, the right of the one action that uses it", () => {
      const selectColumn = (): Element | null => fixture.nativeElement.querySelector("th.mat-column-select");

      setRights(fixture, ["serviceid_list", "serviceid_delete"]);
      expect(selectColumn()).not.toBeNull();

      setRights(fixture, ["serviceid_list", "serviceid_add"]);
      expect(selectColumn()).toBeNull();
    });

    it("draws no toolbar while the read right is denied", () => {
      setRights(fixture, []);

      expect(fixture.nativeElement.querySelector("app-table-actions")).toBeNull();
      expect(toolbarButton(fixture, "Create Service ID")).toBeUndefined();
    });

    it("keeps create enabled and disables delete until a row is selected", () => {
      setRights(fixture, ["serviceid_list", "serviceid_add", "serviceid_delete"]);

      expect(toolbarAction(component, "create").disabled).toBeFalsy();
      expect(toolbarAction(component, "delete").disabled).toBe(true);
      expect(toolbarButton(fixture, "Create Service ID")?.disabled).toBe(false);
      expect(toolbarButton(fixture, "Delete")?.disabled).toBe(true);

      component.selector.selectRow(serviceIdServiceMock.serviceIds()[0]);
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
      expect(navigate).toHaveBeenCalledWith(ROUTE_PATHS.EXTERNAL_SERVICES_SERVICE_IDS_NEW);
    });

    it("runs delete by confirming and then deleting the selected row", () => {
      component.selector.selectRow(serviceIdServiceMock.serviceIds()[0]);

      toolbarAction(component, "delete").run?.();

      expect(dialogServiceMock.openDialog).toHaveBeenCalledWith(
        expect.objectContaining({ component: SimpleConfirmationDialogComponent })
      );
      expect(serviceIdServiceMock.deleteServiceId).not.toHaveBeenCalled();
      confirmClosed.next(true);
      confirmClosed.complete();

      expect(serviceIdServiceMock.deleteServiceId).toHaveBeenCalledTimes(1);
      expect(serviceIdServiceMock.deleteServiceId).toHaveBeenCalledWith("service1");
    });

    it("runs create from its rendered button", () => {
      setRights(fixture, ["serviceid_list", "serviceid_add", "serviceid_delete"]);
      const navigate = jest.spyOn(router, "navigateByUrl").mockResolvedValue(true);
      navigate.mockClear();

      toolbarButton(fixture, "Create Service ID")?.click();

      expect(navigate).toHaveBeenCalledWith(ROUTE_PATHS.EXTERNAL_SERVICES_SERVICE_IDS_NEW);
    });

    it("runs delete from its rendered button once a row is selected", () => {
      setRights(fixture, ["serviceid_list", "serviceid_add", "serviceid_delete"]);
      component.selector.selectRow(serviceIdServiceMock.serviceIds()[0]);
      fixture.detectChanges();

      toolbarButton(fixture, "Delete")?.click();

      expect(dialogServiceMock.openDialog).toHaveBeenCalledWith(
        expect.objectContaining({ component: SimpleConfirmationDialogComponent })
      );
    });
  });

  describe("empty state", () => {
    beforeEach(() => {
      serviceIdServiceMock.serviceIds.set([]);
    });

    it("offers the create button and hint with serviceid_add", () => {
      setRights(fixture, ["serviceid_list", "serviceid_add"]);

      const state: HTMLElement = fixture.nativeElement.querySelector("app-table-state");
      expect(state.querySelector("button")?.textContent).toContain("Create Service ID");
      expect(state.textContent).toContain("Create a service ID to attach SSH tokens to it.");
    });

    it("offers neither button nor hint without serviceid_add", () => {
      setRights(fixture, ["serviceid_list"]);

      const state: HTMLElement = fixture.nativeElement.querySelector("app-table-state");
      expect(state.querySelector("button")).toBeNull();
      expect(state.textContent).not.toContain("Create a service ID to attach SSH tokens to it.");
    });
  });

  it("passes the axe accessibility checks", async () => {
    fixture.detectChanges();

    expect(await axe(fixture.nativeElement)).toHaveNoViolations();
  });
});
