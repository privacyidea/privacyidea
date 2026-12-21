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
import { provideRouter } from "@angular/router";
import { ComponentFixture, TestBed } from "@angular/core/testing";
import { ApiClientService, RememberedDevicesLoadError } from "@services/api-client/api-client.service";
import { AuthService } from "@services/auth/auth.service";
import { ContentService } from "@services/content/content.service";
import { DialogService } from "@services/dialog/dialog.service";
import { IntegrationsService } from "@services/integrations/integrations.service";
import { RealmService } from "@services/realm/realm.service";
import { TableUtilsService } from "@services/table-utils/table-utils.service";
import { MockMatDialogRef } from "@testing/mock-mat-dialog-ref";
import { MockApiClientService, MockContentService, MockDialogService, MockRealmService } from "@testing/mock-services";
import { MockAuthService } from "@testing/mock-services/mock-auth-service";
import { MockIntegrationsService } from "@testing/mock-services/mock-integrations-service";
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
        provideRouter([]),
        { provide: ApiClientService, useClass: MockApiClientService },
        { provide: AuthService, useClass: MockAuthService },
        { provide: ContentService, useClass: MockContentService },
        { provide: DialogService, useClass: MockDialogService },
        { provide: RealmService, useClass: MockRealmService },
        { provide: IntegrationsService, useClass: MockIntegrationsService },
        TableUtilsService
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
      realm: undefined,
      sortBy: "created_at",
      sortDir: "desc"
    });
    expect(component.devices().length).toBe(2);
    expect(component.count()).toBe(2);
  });

  it("should list the realms from the realm service", () => {
    expect(component.realmOptions()).toEqual(["realm1", "realm2"]);
  });

  it("should reload with the selected realm and reset to the first page", async () => {
    component.pageIndex.set(2);
    component.setRealm("realm1");
    expect(component.realmFilter()).toBe("realm1");
    expect(component.pageIndex()).toBe(0);
    await fixture.whenStable();
    expect(apiClientServiceMock.getRememberedDevices).toHaveBeenCalledWith("client1", {
      page: 1,
      pageSize: 50,
      realm: "realm1",
      sortBy: "created_at",
      sortDir: "desc"
    });
  });

  it("should write the realm picked in the realm column's menu to the filter and reset the page", async () => {
    const trigger = (fixture.nativeElement as HTMLElement).querySelector(
      "button[aria-label='Filter by Realm']"
    ) as HTMLButtonElement;
    component.pageIndex.set(2);

    trigger.click();
    await settle();
    // Item 0 is "Clear Filter"; item 2 is realm2.
    (document.querySelectorAll(".mat-mdc-menu-item")[2] as HTMLElement).click();
    await settle();

    expect(component.realmFilter()).toBe("realm2");
    expect(component.filter().getValueOfKey("realm")).toBe("realm2");
    expect(component.pageIndex()).toBe(0);
    expect(apiClientServiceMock.getRememberedDevices).toHaveBeenCalledWith("client1", {
      page: 1,
      pageSize: 50,
      realm: "realm2",
      sortBy: "created_at",
      sortDir: "desc"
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
    component.setRealm("realm1");

    fixture.componentRef.setInput("clientId", "client2");
    await fixture.whenStable();

    expect(component.pageIndex()).toBe(0);
    expect(component.realmFilter()).toBe("");
    expect(apiClientServiceMock.getRememberedDevices).toHaveBeenCalledWith("client2", {
      page: 1,
      pageSize: 50,
      realm: undefined,
      sortBy: "created_at",
      sortDir: "desc"
    });
  });

  it("should reload the requested page on a paginator event", async () => {
    component.onPage({ pageIndex: 1, pageSize: 10, length: 2 });
    await fixture.whenStable();
    expect(apiClientServiceMock.getRememberedDevices).toHaveBeenCalledWith("client1", {
      page: 2,
      pageSize: 10,
      realm: undefined,
      sortBy: "created_at",
      sortDir: "desc"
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
    component.setRealm(realm);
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
    component.setRealm("realm1");
    expect(component.revokeAllLabel()).toBe("Revoke All in This Realm");
    component.revokeAll();
    confirmClosed.next(true);
    confirmClosed.complete();
    await fixture.whenStable();
    expect(apiClientServiceMock.revokeAllForClient).toHaveBeenCalledWith("client1", { realm: "realm1" });
  });

  it("links a resolved user to their details page in the device's realm", () => {
    const links = Array.from<HTMLAnchorElement>(fixture.nativeElement.querySelectorAll("td a[href]"));
    expect(links.map((anchor) => anchor.getAttribute("href"))).toEqual(["/users/details/alice?realm=realm1"]);
    // The realm has its own column, so the link names only the login
    expect(links[0].textContent?.trim()).toBe("alice");
    expect(links[0].hasAttribute("role")).toBe(false);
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
    component.setRealm("realm1");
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

  describe("keyword filter and sorting", () => {
    const inputEvent = (value: string): Event => ({ target: { value } }) as unknown as Event;
    const lastQuery = () => apiClientServiceMock.getRememberedDevices.mock.calls.at(-1)?.[1];

    it("should send typed IP address and user agent filters as partial matches", async () => {
      component.pageIndex.set(2);
      component.applyFilterInput(inputEvent("ip_address: 10.0 user_agent: curl"));
      await settle();

      expect(component.pageIndex()).toBe(0);
      expect(lastQuery()).toEqual(
        expect.objectContaining({ page: 1, ipAddress: "*10.0*", userAgent: "*curl*", username: undefined })
      );
    });

    it("should apply a typed filter without a user after the user stopped typing", async () => {
      jest.useFakeTimers();
      try {
        component.onFilterInput(inputEvent("ip_address: 10.0"));
        expect(component.filter().filterString).toBe("");
        jest.runOnlyPendingTimers();
        expect(component.filter().filterString).toBe("ip_address: 10.0");
      } finally {
        jest.useRealTimers();
      }
    });

    it("should apply a typed user filter only on enter, and look the login up exactly", async () => {
      jest.useFakeTimers();
      try {
        component.onFilterInput(inputEvent("user: alice realm: realm1"));
        jest.runOnlyPendingTimers();
        expect(component.filter().filterString).toBe("");
        expect(component.showApplyHint()).toBe(true);
      } finally {
        jest.useRealTimers();
      }

      component.applyFilterInput(inputEvent("user: alice realm: realm1"));
      await settle();
      expect(component.showApplyHint()).toBe(false);
      expect(lastQuery()).toEqual(expect.objectContaining({ realm: "realm1", username: "alice" }));
    });

    it("should show an error and keep the shown devices for a user filter without a realm", async () => {
      await settle();
      expect(component.devices().length).toBe(2);
      component.pageIndex.set(1);
      await settle();
      const fetchesBefore = apiClientServiceMock.getRememberedDevices.mock.calls.length;
      component.applyFilterInput(inputEvent("user: alice"));
      await settle();

      expect(component.userFilterWithoutRealm()).toBe(true);
      expect(apiClientServiceMock.getRememberedDevices.mock.calls.length).toBe(fetchesBefore);
      expect(component.devices().length).toBe(2);
      expect(component.pageIndex()).toBe(1);
      const element = fixture.nativeElement as HTMLElement;
      expect(element.querySelector("mat-error")?.textContent).toContain("Add a realm to filter by user");
      expect(element.querySelector("input[matInput]")?.getAttribute("aria-invalid")).toBe("true");
      expect(element.querySelector(".mat-form-field-invalid")).not.toBeNull();

      component.setRealm("realm1");
      await settle();
      expect(lastQuery()).toEqual(expect.objectContaining({ realm: "realm1", username: "alice" }));
      expect(element.querySelector("mat-error")).toBeNull();
      expect(element.querySelector("input[matInput]")?.getAttribute("aria-invalid")).toBe("false");
    });

    it("should filter by the user and realm of a device from its cell", async () => {
      component.filterByUser(device1);
      await settle();

      expect(component.realmFilter()).toBe("realm1");
      expect(component.filter().getValueOfKey("user")).toBe("alice");
      expect(lastQuery()).toEqual(expect.objectContaining({ realm: "realm1", username: "alice" }));
    });

    it("should offer the cell filter button only for a user that resolves", () => {
      const buttons = (fixture.nativeElement as HTMLElement).querySelectorAll("app-filter-value-button");
      expect(buttons.length).toBe(1);
    });

    it("should offer the known user agents, named by their integration", () => {
      const integrations = TestBed.inject(IntegrationsService) as unknown as MockIntegrationsService;
      const expected = integrations
        .integrations()
        .map((integration) => ({ label: integration.label, value: integration.policy_value }));
      expect(component.userAgentOptions()).toEqual(expected);
    });

    it("should filter by a picked user agent and clear it again", async () => {
      component.setUserAgent("privacyIDEA-Keycloak");
      await settle();
      expect(component.filter().getValueOfKey("user_agent")).toBe("privacyIDEA-Keycloak");
      expect(lastQuery()?.userAgent).toBe("*privacyIDEA-Keycloak*");

      component.setUserAgent("privacyIDEA-CP");
      await settle();
      expect(lastQuery()?.userAgent).toBe("*privacyIDEA-CP*");

      component.setUserAgent("");
      await settle();
      expect(component.filter().hasKey("user_agent")).toBe(false);
      expect(lastQuery()?.userAgent).toBeUndefined();
    });

    it("should add the user agent keyword to the input and focus it for a custom value", () => {
      jest.useFakeTimers();
      try {
        component.onAddCustomFilter("user_agent");
        jest.runOnlyPendingTimers();
      } finally {
        jest.useRealTimers();
      }
      const input = (fixture.nativeElement as HTMLElement).querySelector("input[matInput]");
      expect(component.filter().hasKey("user_agent")).toBe(true);
      expect(document.activeElement).toBe(input);
    });

    it("should toggle a keyword from the column header", () => {
      component.onKeywordClick("ip_address");
      expect(component.filter().hasKey("ip_address")).toBe(true);
      expect(component.getFilterIconName("ip_address")).toBe("filter_alt_off");
      component.onKeywordClick("ip_address");
      expect(component.filter().hasKey("ip_address")).toBe(false);
    });

    it("should cycle a column through ascending, descending and the default order", async () => {
      component.onSortButtonClick("ip_address");
      await settle();
      expect(lastQuery()).toEqual(expect.objectContaining({ sortBy: "ip_address", sortDir: "asc" }));

      component.onSortButtonClick("ip_address");
      await settle();
      expect(lastQuery()).toEqual(expect.objectContaining({ sortBy: "ip_address", sortDir: "desc" }));

      component.onSortButtonClick("ip_address");
      await settle();
      expect(lastQuery()).toEqual(expect.objectContaining({ sortBy: "created_at", sortDir: "desc" }));
    });

    it("should show and send the backend's default order, newest first", async () => {
      await settle();
      expect(lastQuery()).toEqual(expect.objectContaining({ sortBy: "created_at", sortDir: "desc" }));
      const createdHeader = (fixture.nativeElement as HTMLElement).querySelector(
        "button[aria-label='Sort by Created']"
      );
      expect(createdHeader?.textContent).toContain("keyboard_arrow_downward");
    });

    it("should report the sort order of each sortable column as aria-sort", async () => {
      const ariaSorts = () =>
        Array.from((fixture.nativeElement as HTMLElement).querySelectorAll("th")).map((header) =>
          header.getAttribute("aria-sort")
        );
      await settle();
      // user, realm, ip_address, user_agent, created_at, last_used_at, expires_at, actions
      expect(ariaSorts()).toEqual([null, "none", "none", "none", "descending", "none", "none", null]);

      component.onSortButtonClick("ip_address");
      await settle();
      expect(ariaSorts()).toEqual([null, "none", "ascending", "none", "none", "none", "none", null]);
    });

    it("should toggle the default column between its two directions", async () => {
      component.onSortButtonClick("created_at");
      await settle();
      expect(lastQuery()).toEqual(expect.objectContaining({ sortBy: "created_at", sortDir: "asc" }));

      component.onSortButtonClick("created_at");
      await settle();
      expect(lastQuery()).toEqual(expect.objectContaining({ sortBy: "created_at", sortDir: "desc" }));
    });

    it("should sort by realm", async () => {
      component.onSortButtonClick("realm");
      await settle();
      expect(lastQuery()).toEqual(expect.objectContaining({ sortBy: "realm", sortDir: "asc" }));
    });

    it("should go back to the first page when the sort order changes", async () => {
      component.pageIndex.set(2);
      component.onSortButtonClick("expires_at");
      expect(component.pageIndex()).toBe(0);
    });

    it("should apply other keys as usual next to an applied user and realm", () => {
      component.applyFilterInput(inputEvent("user: alice realm: realm1"));
      jest.useFakeTimers();
      try {
        component.onFilterInput(inputEvent("user: alice realm: realm1 ip_address: 10.0"));
        expect(component.showApplyHint()).toBe(false);
        jest.runOnlyPendingTimers();
        expect(component.filter().getValueOfKey("ip_address")).toBe("10.0");

        component.onFilterInput(inputEvent("ip_address: 10.0"));
        jest.runOnlyPendingTimers();
        expect(component.filter().hasKey("user")).toBe(false);

        component.onFilterInput(inputEvent("ip_address: 10.0 user: bob realm: realm1"));
        jest.runOnlyPendingTimers();
        expect(component.filter().hasKey("user")).toBe(false);
        expect(component.showApplyHint()).toBe(true);
      } finally {
        jest.useRealTimers();
      }
    });

    it("should apply a typed realm filter only on enter", () => {
      jest.useFakeTimers();
      try {
        component.onFilterInput(inputEvent("realm: real"));
        jest.runOnlyPendingTimers();
        expect(component.realmFilter()).toBe("");
      } finally {
        jest.useRealTimers();
      }
      component.applyFilterInput(inputEvent("realm: realm2"));
      expect(component.realmFilter()).toBe("realm2");
    });

    describe("input held for enter", () => {
      let filterInput: HTMLInputElement;
      const type = (value: string) => {
        filterInput.value = value;
        filterInput.dispatchEvent(new Event("input"));
        fixture.detectChanges();
      };

      beforeEach(async () => {
        await settle();
        filterInput = (fixture.nativeElement as HTMLElement).querySelector("input[matInput]") as HTMLInputElement;
        jest.useFakeTimers();
      });

      afterEach(() => jest.useRealTimers());

      it("should apply a typed user together with a realm picked from the menu", () => {
        type("user: alice");
        component.setRealm("realm1");
        fixture.detectChanges();

        expect(filterInput.value).toBe("user: alice realm: realm1");
        expect(component.filter().filterString).toBe("user: alice realm: realm1");
        expect(component.showApplyHint()).toBe(false);
      });

      it("should keep a typed user when a keyword button adds another key", () => {
        type("user: alice");
        component.onKeywordClick("ip_address");
        fixture.detectChanges();

        expect(filterInput.value).toBe("user: alice ip_address: ");
      });

      it("should offer to clear a typed user that is not applied yet", () => {
        type("user: alice");

        expect(component.filter().filterString).toBe("");
        expect((fixture.nativeElement as HTMLElement).querySelector("app-clear-button")).not.toBeNull();
      });

      it("should keep the hint and the typed text when an earlier keystroke's delay runs out", () => {
        type("ip_address: 10 realm:");
        type("ip_address: 10 realm: r1");
        jest.runOnlyPendingTimers();
        fixture.detectChanges();

        expect(component.filter().filterString).toBe("");
        expect(filterInput.value).toBe("ip_address: 10 realm: r1");
        expect(component.showApplyHint()).toBe(true);
      });

      it("should drop the typed text when the viewed client changes", () => {
        type("user: alice");
        fixture.componentRef.setInput("clientId", "other-client");
        fixture.detectChanges();

        expect(filterInput.value).toBe("");
        expect(component.showApplyHint()).toBe(false);
      });
    });

    describe("a filter the backend rejects", () => {
      const rejectFilter = async (status: number, code: number, message: string) => {
        const error = new RememberedDevicesLoadError(status, code, message);
        apiClientServiceMock.getRememberedDevices.mockRejectedValue(error);
        component.applyFilterInput(inputEvent("realm: nosuchrealm"));
        await settle();
      };
      const filterInput = (): HTMLInputElement =>
        (fixture.nativeElement as HTMLElement).querySelector("input[matInput]") as HTMLInputElement;

      it("keeps the filter in reach, marked with the server's reason, for a realm that does not exist", async () => {
        await rejectFilter(400, 905, "The realm nosuchrealm does not exist");

        expect(lastQuery()).toEqual(expect.objectContaining({ realm: "nosuchrealm" }));
        expect(component.devices()).toEqual([]);
        expect(component.tableState.status()).toBe("rejected");
        expect(component.tableState.showTable()).toBe(true);
        expect(filterInput().getAttribute("aria-invalid")).toBe("true");
        expect((fixture.nativeElement as HTMLElement).querySelector("mat-error")?.textContent).toContain(
          "The realm nosuchrealm does not exist"
        );
      });

      it("treats a realm the admin may not see the same way", async () => {
        await rejectFilter(403, 303, "You are not allowed to see realm nosuchrealm");

        expect(component.tableState.status()).toBe("rejected");
        expect(filterInput().getAttribute("aria-invalid")).toBe("true");
      });
    });

    it.each([
      ["an invalid parameter", 400, 905],
      ["a list right the admin no longer has", 403, 303]
    ])("should show a failed load for a rejected request without a filter: %s", async (_, status, code) => {
      apiClientServiceMock.getRememberedDevices.mockRejectedValue(new RememberedDevicesLoadError(status, code));
      component.sort.set({ active: "created_at", direction: "asc" });
      await settle();

      expect(lastQuery()).toEqual(
        expect.objectContaining({ realm: undefined, username: undefined, ipAddress: undefined, userAgent: undefined })
      );
      expect(component.tableState.status()).toBe("error");
    });

    it.each([
      ["another error the backend answers with 400, like an unreachable user store", 400, 907],
      ["a server error", 500, undefined]
    ])("should show a failed load for %s", async (_, status, code) => {
      apiClientServiceMock.getRememberedDevices.mockRejectedValue(new RememberedDevicesLoadError(status, code));
      component.applyFilterInput(inputEvent("user: alice realm: realm1"));
      await settle();

      expect(component.tableState.status()).toBe("error");
      expect(component.tableState.showTable()).toBe(true);
    });

    it("should offer to revoke all in the realm while only a realm filter is applied", async () => {
      component.setRealm("realm1");
      await settle();
      expect(component.revokeAllScope()).toEqual({ realm: "realm1", user: undefined });
      expect(component.revokeAllLabel()).toBe("Revoke All in This Realm");

      component.applyFilterInput(inputEvent("realm: realm1 ip_address: 10.0"));
      expect(component.revokeAllScope()).toBeUndefined();
      expect(component.revokeAllLabel()).toBe("Revoke All");
    });

    it("should offer to revoke all of the filtered user on this client", async () => {
      component.applyFilterInput(inputEvent("user: alice realm: realm1"));
      await settle();
      expect(component.revokeAllLabel()).toBe("Revoke All for This User");
      expect(component.revokeAllDisabledTooltip()).toBe("");

      component.revokeAll();
      expect(dialogServiceMock.openDialog).toHaveBeenCalledWith(
        expect.objectContaining({
          data: expect.objectContaining({ title: "Revoke All Devices for User" })
        })
      );
      confirmClosed.next(true);
      confirmClosed.complete();
      await settle();
      expect(apiClientServiceMock.revokeAllForClient).toHaveBeenCalledWith("client1", {
        realm: "realm1",
        user: "alice"
      });
    });

    it("should not offer to revoke all for a user filter without a realm", async () => {
      component.applyFilterInput(inputEvent("user: alice"));
      await settle();
      expect(component.revokeAllScope()).toBeUndefined();
      expect(component.revokeAllLabel()).toBe("Revoke All");
    });

    it("should not offer to revoke all while an IP address or user agent filter is applied", async () => {
      component.applyFilterInput(inputEvent("ip_address: 10.0"));
      await settle();

      expect(component.revokeAllScope()).toBeUndefined();
      expect(component.revokeAllLabel()).toBe("Revoke All");
      expect(component.revokeAllDisabledTooltip()).toContain("Clear the filter");
      component.revokeAll();
      expect(dialogServiceMock.openDialog).not.toHaveBeenCalled();

      component.clearFilter();
      expect(component.revokeAllScope()).toEqual({ realm: undefined, user: undefined });
      expect(component.revokeAllDisabledTooltip()).toBe("");
    });

    it("should clear the keyword filter together with the realm when the filter is reset", () => {
      component.applyFilterInput(inputEvent("realm: realm1 ip_address: 10.0"));

      component.tableState.resetFilter();

      expect(component.realmFilter()).toBe("");
      expect(component.filter().isEmpty).toBe(true);
    });

    it("should reset the keyword filter and the sort order when the viewed client changes", async () => {
      component.applyFilterInput(inputEvent("ip_address: 10.0"));
      component.onSortButtonClick("ip_address");

      fixture.componentRef.setInput("clientId", "client2");
      await settle();

      expect(component.filter().isEmpty).toBe(true);
      expect(apiClientServiceMock.getRememberedDevices.mock.calls.at(-1)?.[0]).toBe("client2");
      expect(lastQuery()?.ipAddress).toBeUndefined();
      expect(lastQuery()).toEqual(expect.objectContaining({ sortBy: "created_at", sortDir: "desc" }));
    });
  });

  it("passes the axe accessibility checks", async () => {
    fixture.detectChanges();

    expect(await axe(fixture.nativeElement)).toHaveNoViolations();
  });
});
