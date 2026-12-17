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
import { SaveAndExitDialogResult } from "@components/shared/dialog/save-and-exit-dialog/save-and-exit-dialog.component";
import { AuthService } from "@services/auth/auth.service";
import { DialogService } from "@services/dialog/dialog.service";
import { SmsGatewayService } from "@services/sms-gateway/sms-gateway.service";
import { TableUtilsService } from "@services/table-utils/table-utils.service";
import { MockMatDialogRef } from "@testing/mock-mat-dialog-ref";
import { expectsTableStateGating } from "@testing/table-state-gating";
import {
  MockAuthService,
  MockDialogService,
  MockSmsGatewayService,
  MockTableUtilsService
} from "@testing/mock-services";
import { Subject } from "rxjs";
import { SmsGatewaysComponent } from "./sms-gateways.component";
import { setRights, toolbarAction, toolbarButton } from "@testing/toolbar-actions";
import { axe } from "@testing/axe";

describe("SmsGatewaysComponent", () => {
  let component: SmsGatewaysComponent;
  let fixture: ComponentFixture<SmsGatewaysComponent>;
  let smsGatewayServiceMock: MockSmsGatewayService;
  let dialogServiceMock: MockDialogService;
  let confirmClosed: Subject<SaveAndExitDialogResult>;
  let router: Router;

  beforeEach(async () => {
    await TestBed.configureTestingModule({
      imports: [SmsGatewaysComponent],
      providers: [
        provideHttpClient(),
        provideHttpClientTesting(),
        provideRouter([]),
        { provide: SmsGatewayService, useClass: MockSmsGatewayService },
        { provide: AuthService, useClass: MockAuthService },
        { provide: DialogService, useClass: MockDialogService },
        { provide: TableUtilsService, useClass: MockTableUtilsService }
      ]
    }).compileComponents();

    smsGatewayServiceMock = TestBed.inject(SmsGatewayService) as unknown as MockSmsGatewayService;
    smsGatewayServiceMock.smsGateways.set([
      { name: "gw1", providermodule: "mod1", options: {}, headers: {} },
      { name: "gw2", providermodule: "mod2", options: {}, headers: {} }
    ]);

    fixture = TestBed.createComponent(SmsGatewaysComponent);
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
      right: "smsgateway_read"
    });
  });

  it("should create", () => {
    expect(component).toBeTruthy();
  });

  it("should display gateways from service", () => {
    expect(component.smsDataSource().data.length).toBe(2);
    expect(component.smsDataSource().data[0].name).toBe("gw1");
  });

  it("should filter gateways", () => {
    component.onFilterInput("gw1");
    expect(component.smsDataSource().filter).toBe("gw1");
  });

  it("should navigate to create page", () => {
    component.onCreateNewGateway();
    expect(router.navigateByUrl).toHaveBeenCalledWith(ROUTE_PATHS.EXTERNAL_SERVICES_SMS_NEW);
  });

  it("links each gateway name to its details page", () => {
    setRights(fixture, ["smsgateway_read"]);
    const item = smsGatewayServiceMock.smsGateways()[0];
    const link = Array.from<HTMLAnchorElement>(fixture.nativeElement.querySelectorAll("td a[href]")).find(
      (anchor) => anchor.textContent?.trim() === item.name
    );
    expect(link?.getAttribute("href")).toBe(ROUTE_PATHS.EXTERNAL_SERVICES_SMS_DETAILS + item.name);
  });

  it("should only select the gateways left by the filter", async () => {
    component.onFilterInput("gw1");
    fixture.detectChanges();
    await fixture.whenStable();

    component.selector.selectAllRows();

    expect(component.selector.selectedRows().map((row) => row.name)).toEqual(["gw1"]);
  });

  it("should delete the selected gateways after confirmation", () => {
    const gateway = smsGatewayServiceMock.smsGateways()[0];
    component.selector.selectRow(gateway);
    component.deleteSelected();
    expect(dialogServiceMock.openDialog).toHaveBeenCalled();
    confirmClosed.next("discard");
    confirmClosed.complete();
    expect(smsGatewayServiceMock.deleteSmsGateway).toHaveBeenCalledWith("gw1");
    expect(component.selector.selectedCount()).toBe(0);
  });

  it("should not open the dialog when nothing is selected", () => {
    component.deleteSelected();
    expect(dialogServiceMock.openDialog).not.toHaveBeenCalled();
  });

  describe("toolbar actions", () => {
    it("offers create and delete in that order", () => {
      expect(component["toolbarActions"]().map((action) => action.id)).toEqual(["create", "delete"]);
      expect(toolbarAction(component, "create").label).toBe("Create SMS Gateway");
      expect(toolbarAction(component, "delete").label).toBe("Delete");
    });

    it("shows both actions with smsgateway_write", () => {
      setRights(fixture, ["smsgateway_read", "smsgateway_write"]);

      expect(component["toolbarActions"]().every((action) => action.visible !== false)).toBe(true);
      expect(toolbarButton(fixture, "Create SMS Gateway")).toBeTruthy();
      expect(toolbarButton(fixture, "Delete")).toBeTruthy();
    });

    it("hides create and delete without smsgateway_write", () => {
      setRights(fixture, ["smsgateway_read"]);

      expect(toolbarAction(component, "create").visible).toBe(false);
      expect(toolbarAction(component, "delete").visible).toBe(false);
      expect(toolbarButton(fixture, "Create SMS Gateway")).toBeUndefined();
      expect(toolbarButton(fixture, "Delete")).toBeUndefined();
    });

    it("offers row selection only with smsgateway_write, the right of the one action that uses it", () => {
      const selectColumn = (): Element | null => fixture.nativeElement.querySelector("th.mat-column-select");

      setRights(fixture, ["smsgateway_read", "smsgateway_write"]);
      expect(selectColumn()).not.toBeNull();

      setRights(fixture, ["smsgateway_read"]);
      expect(selectColumn()).toBeNull();
    });

    it("draws no toolbar while the read right is denied", () => {
      setRights(fixture, []);

      expect(fixture.nativeElement.querySelector("app-table-actions")).toBeNull();
      expect(toolbarButton(fixture, "Create SMS Gateway")).toBeUndefined();
    });

    it("keeps create enabled and disables delete until a row is selected", () => {
      setRights(fixture, ["smsgateway_read", "smsgateway_write"]);

      expect(toolbarAction(component, "create").disabled).toBeFalsy();
      expect(toolbarAction(component, "delete").disabled).toBe(true);
      expect(toolbarButton(fixture, "Create SMS Gateway")?.disabled).toBe(false);
      expect(toolbarButton(fixture, "Delete")?.disabled).toBe(true);

      component.selector.selectRow(smsGatewayServiceMock.smsGateways()[0]);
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
      expect(navigate).toHaveBeenCalledWith(ROUTE_PATHS.EXTERNAL_SERVICES_SMS_NEW);
    });

    it("runs delete by confirming and then deleting the selected row", () => {
      component.selector.selectRow(smsGatewayServiceMock.smsGateways()[0]);

      toolbarAction(component, "delete").run?.();

      expect(dialogServiceMock.openDialog).toHaveBeenCalledWith(
        expect.objectContaining({ component: SimpleConfirmationDialogComponent })
      );
      expect(smsGatewayServiceMock.deleteSmsGateway).not.toHaveBeenCalled();
      confirmClosed.next("discard");
      confirmClosed.complete();

      expect(smsGatewayServiceMock.deleteSmsGateway).toHaveBeenCalledTimes(1);
      expect(smsGatewayServiceMock.deleteSmsGateway).toHaveBeenCalledWith("gw1");
    });

    it("runs create from its rendered button", () => {
      setRights(fixture, ["smsgateway_read", "smsgateway_write"]);
      const navigate = jest.spyOn(router, "navigateByUrl").mockResolvedValue(true);
      navigate.mockClear();

      toolbarButton(fixture, "Create SMS Gateway")?.click();

      expect(navigate).toHaveBeenCalledWith(ROUTE_PATHS.EXTERNAL_SERVICES_SMS_NEW);
    });

    it("runs delete from its rendered button once a row is selected", () => {
      setRights(fixture, ["smsgateway_read", "smsgateway_write"]);
      component.selector.selectRow(smsGatewayServiceMock.smsGateways()[0]);
      fixture.detectChanges();

      toolbarButton(fixture, "Delete")?.click();

      expect(dialogServiceMock.openDialog).toHaveBeenCalledWith(
        expect.objectContaining({ component: SimpleConfirmationDialogComponent })
      );
    });
  });

  describe("empty state", () => {
    beforeEach(() => {
      smsGatewayServiceMock.smsGateways.set([]);
    });

    it("offers the create button and hint with smsgateway_write", () => {
      setRights(fixture, ["smsgateway_read", "smsgateway_write"]);

      const state: HTMLElement = fixture.nativeElement.querySelector("app-table-state");
      expect(state.querySelector("button")?.textContent).toContain("Create SMS Gateway");
      expect(state.textContent).toContain("Create an SMS gateway to send one-time passwords by text message.");
    });

    it("offers neither button nor hint without smsgateway_write", () => {
      setRights(fixture, ["smsgateway_read"]);

      const state: HTMLElement = fixture.nativeElement.querySelector("app-table-state");
      expect(state.querySelector("button")).toBeNull();
      expect(state.textContent).not.toContain("Create an SMS gateway to send one-time passwords by text message.");
    });
  });

  it("passes the axe accessibility checks", async () => {
    fixture.detectChanges();

    expect(await axe(fixture.nativeElement)).toHaveNoViolations();
  });
});
