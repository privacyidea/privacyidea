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
import { ComponentFixture, TestBed } from "@angular/core/testing";
import { MatSelect } from "@angular/material/select";
import { By } from "@angular/platform-browser";
import { ApiClientService } from "@services/api-client/api-client.service";
import { AuthService } from "@services/auth/auth.service";
import { ContentService } from "@services/content/content.service";
import { DialogService } from "@services/dialog/dialog.service";
import { RealmService } from "@services/realm/realm.service";
import { MockMatDialogRef } from "@testing/mock-mat-dialog-ref";
import { MockApiClientService, MockContentService, MockDialogService, MockRealmService } from "@testing/mock-services";
import { MockAuthService } from "@testing/mock-services/mock-auth-service";
import { Subject } from "rxjs";
import { ApiClientRememberedDevicesComponent } from "./api-client-remembered-devices.component";
import { axe } from "@testing/axe";

describe("ApiClientRememberedDevicesComponent", () => {
  let component: ApiClientRememberedDevicesComponent;
  let fixture: ComponentFixture<ApiClientRememberedDevicesComponent>;
  let apiClientServiceMock: MockApiClientService;
  let realmServiceMock: MockRealmService;
  let dialogServiceMock: MockDialogService;
  let confirmClosed: Subject<boolean>;

  const device1 = {
    device_id: "dev1",
    client_id: "client1",
    resolver: "res1",
    user_id: "u1",
    realm: "realm1",
    user: "alice",
    ip_address: "10.0.0.1",
    user_agent: "ua",
    created_at: "2026-01-01T00:00:00Z",
    last_used_at: null,
    expires_at: "2026-02-01T00:00:00Z"
  };
  const device2 = {
    device_id: "dev2",
    client_id: "client1",
    resolver: "res1",
    user_id: "u2",
    realm: "realm2",
    user: null,
    ip_address: null,
    user_agent: null,
    created_at: "2026-01-02T00:00:00Z",
    last_used_at: null,
    expires_at: "2026-02-02T00:00:00Z"
  };

  const settle = async (): Promise<void> => {
    for (let i = 0; i < 3; i++) {
      await fixture.whenStable();
      fixture.detectChanges();
    }
  };

  beforeEach(async () => {
    await TestBed.configureTestingModule({
      imports: [ApiClientRememberedDevicesComponent],
      providers: [
        { provide: ApiClientService, useClass: MockApiClientService },
        { provide: AuthService, useClass: MockAuthService },
        { provide: ContentService, useClass: MockContentService },
        { provide: DialogService, useClass: MockDialogService },
        { provide: RealmService, useClass: MockRealmService }
      ]
    }).compileComponents();

    apiClientServiceMock = TestBed.inject(ApiClientService) as unknown as MockApiClientService;
    apiClientServiceMock.getRememberedDevices = jest
      .fn()
      .mockResolvedValue({ devices: [device1, device2], count: 2, prev: null, next: null });

    realmServiceMock = TestBed.inject(RealmService) as unknown as MockRealmService;
    realmServiceMock.realmOptions.set(["realm1", "realm2"]);

    const authServiceMock = TestBed.inject(AuthService) as unknown as MockAuthService;
    authServiceMock.authData.set({
      ...MockAuthService.MOCK_AUTH_DATA,
      rights: ["remembered_device_list", "remembered_device_revoke"]
    });

    dialogServiceMock = TestBed.inject(DialogService) as unknown as MockDialogService;
    confirmClosed = new Subject();
    const dialogRefMock = new MockMatDialogRef();
    dialogRefMock.afterClosed.mockReturnValue(confirmClosed);
    dialogServiceMock.openDialog.mockReturnValue(dialogRefMock);

    fixture = TestBed.createComponent(ApiClientRememberedDevicesComponent);
    fixture.componentRef.setInput("clientId", "client1");
    component = fixture.componentInstance;
    fixture.detectChanges();
    await fixture.whenStable();
  });

  it("should create and load the client's remembered devices", () => {
    expect(component).toBeTruthy();
    expect(apiClientServiceMock.getRememberedDevices).toHaveBeenCalledWith("client1", {
      page: 1,
      pageSize: 50,
      realm: undefined
    });
    expect(component.devices().length).toBe(2);
    expect(component.count()).toBe(2);
  });

  it("should list the realms from the realm service", () => {
    expect(component.realmOptions()).toEqual(["realm1", "realm2"]);
  });

  it("should reload with the selected realm and reset to the first page", async () => {
    component.pageIndex.set(2);
    component.realmFilterForm().controlValue.set("realm1");
    expect(component.realmFilter()).toBe("realm1");
    expect(component.pageIndex()).toBe(0);
    await fixture.whenStable();
    expect(apiClientServiceMock.getRememberedDevices).toHaveBeenCalledWith("client1", {
      page: 1,
      pageSize: 50,
      realm: "realm1"
    });
  });

  it("should write the realm picked in the select to the filter and reset the page", async () => {
    const select = fixture.debugElement.query(By.directive(MatSelect)).componentInstance as MatSelect;
    component.pageIndex.set(2);

    select.open();
    await settle();
    // Option 0 is "All realms"; option 2 is realm2.
    (document.querySelectorAll("mat-option")[2] as HTMLElement).click();
    await settle();

    expect(component.realmFilter()).toBe("realm2");
    expect(component.realmFilterForm().dirty()).toBe(true);
    expect(component.pageIndex()).toBe(0);
    expect(apiClientServiceMock.getRememberedDevices).toHaveBeenCalledWith("client1", {
      page: 1,
      pageSize: 50,
      realm: "realm2"
    });
  });

  it("should keep the page when the paginator moves and the realm filter is unchanged", async () => {
    component.onPage({ pageIndex: 1, pageSize: 10, length: 20 });
    await settle();
    expect(component.pageIndex()).toBe(1);
  });

  it("should reset the page and realm filter when the viewed client changes", async () => {
    // The router can reuse this component instance across a same-route client-to-client
    // navigation, so stale paging/filtering from the previous client must not carry over.
    component.pageIndex.set(2);
    component.realmFilter.set("realm1");

    fixture.componentRef.setInput("clientId", "client2");
    await fixture.whenStable();

    expect(component.pageIndex()).toBe(0);
    expect(component.realmFilter()).toBe("");
    expect(apiClientServiceMock.getRememberedDevices).toHaveBeenCalledWith("client2", {
      page: 1,
      pageSize: 50,
      realm: undefined
    });
  });

  it("should reload the requested page on a paginator event", async () => {
    component.onPage({ pageIndex: 1, pageSize: 10, length: 2 });
    await fixture.whenStable();
    expect(apiClientServiceMock.getRememberedDevices).toHaveBeenCalledWith("client1", {
      page: 2,
      pageSize: 10,
      realm: undefined
    });
  });

  it("should revoke a single device after confirmation and reload", async () => {
    component.revokeDevice(device1);
    expect(dialogServiceMock.openDialog).toHaveBeenCalled();
    confirmClosed.next(true);
    confirmClosed.complete();
    await settle();
    expect(apiClientServiceMock.revokeDevice).toHaveBeenCalledWith("client1", "dev1");
    expect(apiClientServiceMock.getRememberedDevices).toHaveBeenCalledTimes(2);
    expect(component.pageIndex()).toBe(0);
  });

  it("names the device in the confirmation as its table row does", () => {
    component.revokeDevice(device1);
    expect(dialogServiceMock.openDialog).toHaveBeenCalledWith(
      expect.objectContaining({
        data: expect.objectContaining({ items: ["alice@realm1 · 10.0.0.1 · ua"] })
      })
    );
  });

  it("names a device without a resolved account, IP and user agent by its user ID", () => {
    component.revokeDevice({ ...device1, user: null, ip_address: null, user_agent: null });
    expect(dialogServiceMock.openDialog).toHaveBeenCalledWith(
      expect.objectContaining({
        data: expect.objectContaining({ items: ["u1@realm1"] })
      })
    );
  });

  it("should not revoke a device when the confirmation is cancelled", () => {
    component.revokeDevice(device1);
    confirmClosed.next(false);
    confirmClosed.complete();
    expect(apiClientServiceMock.revokeDevice).not.toHaveBeenCalled();
  });

  it("should revoke every device a user holds on this client", async () => {
    component.revokeAllForUser(device1);
    confirmClosed.next(true);
    confirmClosed.complete();
    await fixture.whenStable();
    expect(apiClientServiceMock.revokeAllForClient).toHaveBeenCalledWith("client1", {
      realm: "realm1",
      user: "alice"
    });
  });

  it("asks to revoke all devices of the user on this client, with a button that fits its label", () => {
    component.revokeAllForUser(device1);
    expect(dialogServiceMock.openDialog).toHaveBeenCalledWith(
      expect.objectContaining({
        data: expect.objectContaining({
          message: "Are you sure you want to revoke all remembered devices of alice@realm1 on this client?",
          items: [],
          confirmAction: expect.objectContaining({ label: "Revoke All for This User", className: "button-width-l" })
        })
      })
    );
  });

  it("should do nothing when revoking all for a user without a resolved account", () => {
    component.revokeAllForUser(device2);
    expect(dialogServiceMock.openDialog).not.toHaveBeenCalled();
  });

  it("should revoke all remembered devices for the client when no realm is selected", async () => {
    expect(component.revokeAllLabel()).toBe("Revoke All");
    component.revokeAll();
    confirmClosed.next(true);
    confirmClosed.complete();
    await fixture.whenStable();
    expect(apiClientServiceMock.revokeAllForClient).toHaveBeenCalledWith("client1", { realm: undefined });
  });

  it("should do nothing when revoking all with no devices", async () => {
    apiClientServiceMock.getRememberedDevices = jest
      .fn()
      .mockResolvedValue({ devices: [], count: 0, prev: null, next: null });
    apiClientServiceMock.reloadRememberedDevices();
    await fixture.whenStable();

    expect(component.count()).toBe(0);
    component.revokeAll();
    expect(dialogServiceMock.openDialog).not.toHaveBeenCalled();
  });

  it.each([
    ["without a realm", "", undefined],
    ["with a realm", "realm1", "button-width-l"]
  ])("sizes the Revoke All confirm button to its label %s", (_, realm, className) => {
    component.realmFilter.set(realm);
    component.revokeAll();
    expect(dialogServiceMock.openDialog).toHaveBeenCalledWith(
      expect.objectContaining({
        data: expect.objectContaining({ confirmAction: expect.objectContaining({ className }) })
      })
    );
  });

  it("should scope a realm-filtered revoke-all to this client only", async () => {
    // Regression: this used to call the client-independent endpoint, so revoking "all in
    // this realm" from one client's page wiped that realm's devices on every other client.
    component.realmFilter.set("realm1");
    expect(component.revokeAllLabel()).toBe("Revoke All in This Realm");
    component.revokeAll();
    confirmClosed.next(true);
    confirmClosed.complete();
    await fixture.whenStable();
    expect(apiClientServiceMock.revokeAllForClient).toHaveBeenCalledWith("client1", { realm: "realm1" });
  });

  it("should navigate to the resolved user's details", () => {
    const contentService = TestBed.inject(ContentService) as unknown as MockContentService;
    component.goToUser(device1);
    expect(contentService.userSelected).toHaveBeenCalledWith("alice", "realm1");
  });

  it("should do nothing when the account no longer resolves", () => {
    const contentService = TestBed.inject(ContentService) as unknown as MockContentService;
    component.goToUser(device2);
    expect(contentService.userSelected).not.toHaveBeenCalled();
  });
  it("should report a failed load as a failure, not as an empty client", async () => {
    // Regression: the service used to swallow the error into an empty page, so the table
    // stated "This client has no remembered devices" - a positive claim about
    // security-relevant state that nobody had verified.
    apiClientServiceMock.getRememberedDevices = jest.fn().mockRejectedValue(new Error("boom"));
    apiClientServiceMock.reloadRememberedDevices();
    await fixture.whenStable();
    fixture.detectChanges();

    expect(component.tableState.status()).toBe("error");
    expect(component.devices()).toEqual([]);
    expect(component.count()).toBe(0);

    const text = (fixture.nativeElement as HTMLElement).textContent ?? "";
    expect(text).toContain("could not be loaded");
    expect(text).not.toContain("has no remembered devices");
  });

  it("should show the empty state in place of the table when the client has no remembered devices", async () => {
    apiClientServiceMock.getRememberedDevices = jest
      .fn()
      .mockResolvedValue({ devices: [], count: 0, prev: null, next: null });
    apiClientServiceMock.reloadRememberedDevices();
    await settle();

    expect(component.tableState.status()).toBe("empty");
    const element = fixture.nativeElement as HTMLElement;
    expect(element.textContent).toContain("No remembered devices yet");
    expect(element.querySelector("table")).toBeNull();
    expect(element.querySelector("mat-paginator")).toBeNull();
  });

  it("should keep the table and offer to reset the filter when the selected realm has no devices", async () => {
    apiClientServiceMock.getRememberedDevices = jest
      .fn()
      .mockResolvedValue({ devices: [], count: 0, prev: null, next: null });
    component.realmFilterForm().controlValue.set("realm1");
    await settle();

    expect(component.tableState.status()).toBe("filtered");
    const element = fixture.nativeElement as HTMLElement;
    expect(element.querySelector("table")).not.toBeNull();
    expect(element.textContent).toContain("No entries match the filter");

    component.tableState.resetFilter();
    expect(component.realmFilter()).toBe("");
  });

  it("should re-fetch through the page reset alone when revoking all off page 0", async () => {
    // Resetting the page is itself a re-fetch trigger. Pulling the reload hook on top of
    // it is the redundant second request the fix removed, so the hook must stay untouched.
    component.onPage({ pageIndex: 2, pageSize: 50, length: 200 });
    await fixture.whenStable();
    const fetchesBefore = apiClientServiceMock.getRememberedDevices.mock.calls.length;
    const hookCallsBefore = apiClientServiceMock.reloadRememberedDevices.mock.calls.length;

    component.revokeAll();
    confirmClosed.next(true);
    confirmClosed.complete();
    await settle();

    expect(component.pageIndex()).toBe(0);
    expect(apiClientServiceMock.reloadRememberedDevices.mock.calls.length).toBe(hookCallsBefore);
    expect(apiClientServiceMock.getRememberedDevices.mock.calls.length).toBe(fetchesBefore + 1);
  });

  it("should re-fetch through the reload hook when revoking all already on page 0", async () => {
    const fetchesBefore = apiClientServiceMock.getRememberedDevices.mock.calls.length;

    component.revokeAll();
    confirmClosed.next(true);
    confirmClosed.complete();
    await settle();

    expect(component.pageIndex()).toBe(0);
    expect(apiClientServiceMock.reloadRememberedDevices).toHaveBeenCalled();
    expect(apiClientServiceMock.getRememberedDevices.mock.calls.length).toBe(fetchesBefore + 1);
  });

  it("should re-fetch when the service's reload hook is pulled", async () => {
    // The top-bar refresh button reaches this table only through that hook.
    const before = apiClientServiceMock.getRememberedDevices.mock.calls.length;
    apiClientServiceMock.reloadRememberedDevices();
    await fixture.whenStable();
    expect(apiClientServiceMock.getRememberedDevices.mock.calls.length).toBe(before + 1);
  });

  it("passes the axe accessibility checks", async () => {
    fixture.detectChanges();

    expect(await axe(fixture.nativeElement)).toHaveNoViolations();
  });
});
