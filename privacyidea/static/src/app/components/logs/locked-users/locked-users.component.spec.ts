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
import { LockedUsersComponent } from "./locked-users.component";
import { AuthService } from "@services/auth/auth.service";
import { ContentService } from "@services/content/content.service";
import { DialogService } from "@services/dialog/dialog.service";
import { NotificationService } from "@services/notification/notification.service";
import { RealmService } from "@services/realm/realm.service";
import { ResolverService } from "@services/resolver/resolver.service";
import { TableUtilsService } from "@services/table-utils/table-utils.service";
import { ConditionalAccessStateService } from "@services/conditional-access-state/conditional-access-state.service";
import { AuthenticationLogService } from "@services/authentication-log/authentication-log.service";
import {
  MockAuthService,
  MockAuthenticationLogService,
  MockContentService,
  MockDialogService,
  MockNotificationService,
  MockRealmService,
  MockTableUtilsService
} from "@testing/mock-services";
import { MockResolverService } from "@testing/mock-services/mock-resolver-service";
import { MockConditionalAccessStateService } from "@testing/mock-services/mock-conditional-access-state-service";
import { MockMatDialogRef } from "@testing/mock-mat-dialog-ref";
import { of } from "rxjs";
import { provideHttpClient } from "@angular/common/http";
import { provideRouter } from "@angular/router";
import { ROUTE_PATHS } from "@app/route_paths";
import { FilterValue } from "@core/models/filter_value/filter_value";
import { LockedUserEntry } from "@services/conditional-access-state/conditional-access-state.service";
import { grantRights, toolbarAction, toolbarActions, toolbarButton } from "@testing/toolbar-actions";
import { axe } from "@testing/axe";

// A local database admin: the login name is the whole identity, so it stands in uid with no resolver or realm
// beside it, and the role is what tells that row apart from an ordinary user's.
const adminEntry: LockedUserEntry = {
  resolver: "",
  uid: "superadmin",
  realm: "",
  username: "superadmin",
  permanent: true,
  lock_expires_at: null,
  seconds_remaining: null,
  user_role: "admin-internal",
  lock_cause: "POLICY",
  locked_at: "2026-01-01T09:00:00Z",
  error_message: null
};

const mockEntry: LockedUserEntry = {
  resolver: "ldapResolver",
  uid: "uid001",
  realm: "myrealm",
  username: "alice",
  permanent: false,
  lock_expires_at: "2026-01-01T10:00:00Z",
  seconds_remaining: 3600,
  user_role: "user",
  lock_cause: "POLICY",
  locked_at: "2026-01-01T09:00:00Z",
  error_message: null
};

const permanentEntry: LockedUserEntry = {
  ...mockEntry,
  username: "bob",
  uid: "uid002",
  permanent: true,
  lock_expires_at: null,
  seconds_remaining: null
};

const expiredEntry: LockedUserEntry = {
  ...mockEntry,
  username: "carol",
  uid: "uid003",
  permanent: false,
  seconds_remaining: 0
};

describe("LockedUsersComponent", () => {
  let fixture: ComponentFixture<LockedUsersComponent>;
  let component: LockedUsersComponent;
  let casService: MockConditionalAccessStateService;
  let dialogService: MockDialogService;
  let notificationService: MockNotificationService;
  let tableUtilsService: MockTableUtilsService;
  let authLogService: MockAuthenticationLogService;

  beforeEach(async () => {
    TestBed.resetTestingModule();

    await TestBed.configureTestingModule({
      imports: [LockedUsersComponent],
      providers: [
        { provide: AuthService, useClass: MockAuthService },
        { provide: ContentService, useClass: MockContentService },
        { provide: DialogService, useClass: MockDialogService },
        { provide: NotificationService, useClass: MockNotificationService },
        { provide: RealmService, useClass: MockRealmService },
        { provide: ResolverService, useClass: MockResolverService },
        { provide: TableUtilsService, useClass: MockTableUtilsService },
        { provide: ConditionalAccessStateService, useClass: MockConditionalAccessStateService },
        { provide: AuthenticationLogService, useClass: MockAuthenticationLogService },
        provideHttpClient(),
        provideRouter([])
      ]
    }).compileComponents();

    fixture = TestBed.createComponent(LockedUsersComponent);
    component = fixture.componentInstance;
    casService = TestBed.inject(ConditionalAccessStateService) as unknown as MockConditionalAccessStateService;
    dialogService = TestBed.inject(DialogService) as unknown as MockDialogService;
    notificationService = TestBed.inject(NotificationService) as unknown as MockNotificationService;
    tableUtilsService = TestBed.inject(TableUtilsService) as unknown as MockTableUtilsService;
    authLogService = TestBed.inject(AuthenticationLogService) as unknown as MockAuthenticationLogService;
    fixture.detectChanges();
  });

  afterEach(() => {
    jest.clearAllMocks();
  });

  it("should be created", () => {
    expect(component).toBeTruthy();
  });

  describe("showAuthenticationLog", () => {
    it("seeds the auth-log filter with username, realm and resolver", () => {
      component.showAuthenticationLog(mockEntry);
      const filter = authLogService.authenticationLogFilter().filterMap;
      expect(filter.get("username")).toBe("alice");
      expect(filter.get("realm")).toBe("myrealm");
      expect(filter.get("resolver")).toBe("ldapResolver");
      expect(filter.has("uid")).toBe(false);
    });

    it("falls back to uid when the row has no username", () => {
      component.showAuthenticationLog({ ...mockEntry, username: "" });
      const filter = authLogService.authenticationLogFilter().filterMap;
      expect(filter.get("uid")).toBe("uid001");
      expect(filter.has("username")).toBe(false);
      expect(filter.get("realm")).toBe("myrealm");
      expect(filter.get("resolver")).toBe("ldapResolver");
    });

    it("filters a local admin by login name and role, without the realm and resolver they do not have", () => {
      component.showAuthenticationLog(adminEntry);
      const filter = authLogService.authenticationLogFilter().filterMap;
      expect(filter.get("username")).toBe("superadmin");
      expect(filter.get("user_role")).toBe("admin-internal");
      // Sent empty these would filter on an empty string; the login name alone would pull in a same-named
      // ordinary user's events.
      expect(filter.has("realm")).toBe(false);
      expect(filter.has("resolver")).toBe(false);
    });
  });

  it("dataSource is empty when the resource has no value", () => {
    casService.setLockedUsersResourceUndefined();
    expect(component.dataSource().data).toEqual([]);
  });

  it("dataSource reflects the resource value", () => {
    casService.setLockedUsers([mockEntry]);
    expect(component.dataSource().data).toEqual([mockEntry]);
  });

  it("keeps the previous rows while the resource reloads (no flicker)", () => {
    casService.setLockedUsers([mockEntry]);
    expect(component.dataSource().data).toEqual([mockEntry]);
    // Simulate an in-flight reload: the resource temporarily has no value.
    casService.setLockedUsersResourceUndefined();
    expect(component.dataSource().data).toEqual([mockEntry]);
  });

  it("links a user's login name to the user's details page, but not a local admin's", () => {
    casService.setLockedUsers([mockEntry, adminEntry]);
    grantRights(["userlist"]);
    fixture.detectChanges();

    const links = Array.from<HTMLAnchorElement>(fixture.nativeElement.querySelectorAll("td a[href]"));
    const link = links.find((anchor) => anchor.textContent?.trim() === "alice");
    expect(link?.getAttribute("href")).toBe(ROUTE_PATHS.USERS_DETAILS + "/alice?realm=myrealm");
    expect(links.some((anchor) => anchor.textContent?.trim() === "superadmin")).toBe(false);
  });

  it("displayLogin returns the username, or the uid as fallback", () => {
    expect(component.displayLogin(mockEntry)).toBe("alice");
    expect(component.displayLogin({ ...mockEntry, username: "" })).toBe("uid001");
  });

  it("isExpired is false for active and permanent locks, true for elapsed timed locks", () => {
    expect(component.isExpired(mockEntry)).toBe(false);
    expect(component.isExpired(permanentEntry)).toBe(false);
    expect(component.isExpired(expiredEntry)).toBe(true);
  });

  it("lock-state badge is red/permanent, orange/active, green/expired", () => {
    expect(component.lockStateClass(permanentEntry)).toBe("highlight-false");
    expect(component.lockStateClass(mockEntry)).toBe("highlight-warning");
    expect(component.lockStateClass(expiredEntry)).toBe("highlight-true");
    expect(component.lockStateLabel(permanentEntry)).toBe("Permanent");
    expect(component.lockStateLabel(mockEntry)).toBe("Temporary");
    expect(component.lockStateLabel(expiredEntry)).toBe("Expired");
  });

  it("onKeywordClick delegates to the table-utils keyword toggler and stores the result", () => {
    const toggled = new FilterValue({ value: "usernames: " });
    (tableUtilsService.toggleKeywordInFilter as jest.Mock).mockReturnValue(toggled);
    component.onKeywordClick("usernames");
    expect(tableUtilsService.toggleKeywordInFilter).toHaveBeenCalledWith({
      keyword: "usernames",
      currentValue: expect.any(FilterValue)
    });
    expect(casService.lockedUsersFilter()).toBe(toggled);
  });

  it("shows the empty panel instead of the table when no user is locked", () => {
    casService.setLockedUsers([]);
    fixture.detectChanges();

    expect(fixture.nativeElement.textContent).toContain("No locked users");
    expect(fixture.nativeElement.querySelector(".table-scroll-region")).toBeNull();
  });

  it("onKeywordClick focuses the filter input so the value can be typed right away", () => {
    // The filter input only renders with at least one locked user; none shows the empty panel.
    casService.setLockedUsers([adminEntry]);
    fixture.detectChanges();
    (tableUtilsService.toggleKeywordInFilter as jest.Mock).mockReturnValue(new FilterValue({ value: "usernames: " }));
    const focusSpy = jest.spyOn(component.filterInput.nativeElement, "focus");

    component.onKeywordClick("usernames");

    expect(focusSpy).toHaveBeenCalled();
  });

  it("sets and reads the state filter", () => {
    component.setFilterValues("states", ["expired"]);
    expect(component.selectedFilterValues("states")).toEqual(["expired"]);
  });

  it("selects and deselects rows", () => {
    casService.setLockedUsers([mockEntry, permanentEntry]);
    component.toggleRow(mockEntry);
    expect(component.selection()).toEqual([mockEntry]);
    component.toggleAllRows();
    expect(component.selection().length).toBe(2);
    expect(component.isAllSelected()).toBe(true);
    component.toggleAllRows();
    expect(component.selection()).toEqual([]);
  });

  it("resets the selected locks after confirmation", () => {
    casService.setLockedUsers([mockEntry, permanentEntry]);
    component.selection.set([mockEntry, permanentEntry]);
    const dialogRef = new MockMatDialogRef<unknown, boolean>();
    (dialogService.openDialog as jest.Mock).mockReturnValue(dialogRef);
    (casService.resetUserLock as jest.Mock).mockReturnValue(of(true));

    component.resetSelected();
    dialogRef.close(true);

    expect(dialogService.openDialog).toHaveBeenCalled();
    expect(casService.resetUserLock).toHaveBeenCalledTimes(2);
    expect(casService.resetUserLock).toHaveBeenCalledWith({
      uid: mockEntry.uid,
      realm: mockEntry.realm,
      resolver: mockEntry.resolver
    });
    expect(notificationService.success).toHaveBeenCalled();
    expect(casService.lockedUsersResource.reload).toHaveBeenCalled();
  });

  it("unlocks a local admin by the key of the listed row and the role, having no realm to be named by", () => {
    casService.setLockedUsers([adminEntry]);
    component.selection.set([adminEntry]);
    const dialogRef = new MockMatDialogRef<unknown, boolean>();
    (dialogService.openDialog as jest.Mock).mockReturnValue(dialogRef);
    (casService.resetUserLock as jest.Mock).mockReturnValue(of(true));

    component.resetSelected();
    dialogRef.close(true);

    expect(casService.resetUserLock).toHaveBeenCalledWith({
      uid: adminEntry.uid,
      userRole: "admin-internal"
    });
  });

  it("badges a local admin and leaves an ordinary user unmarked", () => {
    expect(component.roleBadge(adminEntry)?.class).toBe("role-badge-admin-internal");
    expect(component.roleBadge(mockEntry)).toBeNull();
    expect(component.isLocalAdmin(adminEntry)).toBe(true);
    expect(component.isLocalAdmin(mockEntry)).toBe(false);
  });

  it("does NOT reset when the dialog is cancelled", () => {
    component.selection.set([mockEntry]);
    const dialogRef = new MockMatDialogRef<unknown, boolean>();
    (dialogService.openDialog as jest.Mock).mockReturnValue(dialogRef);

    component.resetSelected();
    dialogRef.close(false);

    expect(casService.resetUserLock).not.toHaveBeenCalled();
  });

  it("does nothing when resetSelected is called with an empty selection", () => {
    component.selection.set([]);
    component.resetSelected();
    expect(dialogService.openDialog).not.toHaveBeenCalled();
  });

  it("sets and reads filter values (CSV per key)", () => {
    component.setFilterValues("realms", ["r1", "r2"]);
    expect(component.selectedFilterValues("realms")).toEqual(["r1", "r2"]);
    component.setFilterValues("realms", []);
    expect(component.selectedFilterValues("realms")).toEqual([]);
  });

  it("addFilterValue appends without duplicates (username fast filter)", () => {
    component.addFilterValue("usernames", "alice");
    component.addFilterValue("usernames", "alice");
    component.addFilterValue("usernames", "bob");
    expect(component.selectedFilterValues("usernames")).toEqual(["alice", "bob"]);
  });

  it("filterByErrorMessage keeps a message with commas whole and replaces the previous one", () => {
    component.filterByErrorMessage("Locked.");
    component.filterByErrorMessage("Your account is locked, please contact the helpdesk.");
    expect(casService.lockedUsersFilter().getValueOfKey("error_message")).toBe(
      "Your account is locked, please contact the helpdesk."
    );
  });

  it("onSortClick delegates to the table-utils sort cycler", () => {
    component.onSortClick("locked_at");
    expect(tableUtilsService.onSortButtonClick).toHaveBeenCalledWith("locked_at", casService.lockedUsersSort, {
      active: "locked_at",
      direction: ""
    });
  });

  it("onPageEvent updates page size and the 1-based page index", () => {
    component.onPageEvent({ pageIndex: 2, pageSize: 25, length: 100, previousPageIndex: 0 });
    expect(casService.lockedUsersPageSize()).toBe(25);
    expect(casService.lockedUsersPageIndex()).toBe(3);
  });

  it("totalLength reflects the resource count", () => {
    casService.setLockedUsers([mockEntry, permanentEntry]);
    expect(component.totalLength()).toBe(2);
  });

  it("confirms, then deletes expired locks and reloads", () => {
    const dialogRef = new MockMatDialogRef<unknown, boolean>();
    (dialogService.openDialog as jest.Mock).mockReturnValue(dialogRef);
    (casService.purgeUserLocks as jest.Mock).mockReturnValue(of(3));

    component.deleteExpired();
    dialogRef.close(true);

    expect(dialogService.openDialog).toHaveBeenCalled();
    expect(casService.purgeUserLocks).toHaveBeenCalled();
    expect(notificationService.success).toHaveBeenCalled();
    expect(casService.lockedUsersResource.reload).toHaveBeenCalled();
  });

  it("does NOT purge when the delete-expired dialog is cancelled", () => {
    const dialogRef = new MockMatDialogRef<unknown, boolean>();
    (dialogService.openDialog as jest.Mock).mockReturnValue(dialogRef);

    component.deleteExpired();
    dialogRef.close(false);

    expect(casService.purgeUserLocks).not.toHaveBeenCalled();
  });

  it("handleFilterInput writes the raw input into the shared filter", () => {
    component.handleFilterInput({ target: { value: "usernames: alice" } } as unknown as Event);
    expect(casService.lockedUsersFilter().getValueOfKey("usernames")).toBe("alice");
  });

  it("lists the stored wording as a column", () => {
    // An admin looking at a locked user should see what that user is actually told, without opening the policy -
    // and the row carries the message stored at lock time, not what the stage says now. Material throws on a
    // displayed column with no matColumnDef, so this also covers the template wiring.
    casService.setLockedUsers([
      { ...mockEntry, error_message: "Locked. Try again in about {duration}." },
      { ...mockEntry, username: "bob", uid: "uid002" }
    ]);
    expect(component.displayedColumns).toContain("error_message");
    const byUser = new Map(component.dataSource().data.map((row) => [row.username, row.error_message]));
    expect(byUser.get("alice")).toBe("Locked. Try again in about {duration}.");
    expect(byUser.get("bob")).toBeNull();
  });

  it("clearFilter empties the shared filter", () => {
    casService.lockedUsersFilter.set(new FilterValue({ value: "usernames: alice" }));
    component.clearFilter();
    expect(casService.lockedUsersFilter().getValueOfKey("usernames")).toBeFalsy();
  });

  describe("toolbar actions", () => {
    it("offers unlock and delete-expired in that order", () => {
      expect(toolbarActions(component).map((candidate) => candidate.id)).toEqual(["unlock", "delete-expired"]);
    });

    it("hides every action without user_lock_reset", () => {
      grantRights(["blocklist_reset", "user_lock_set"]);
      expect(toolbarActions(component).map((candidate) => candidate.visible)).toEqual([false, false]);
    });

    it("shows Unlock and Delete Expired with user_lock_reset", () => {
      grantRights(["user_lock_reset"]);
      expect(toolbarAction(component, "unlock").visible).toBe(true);
      expect(toolbarAction(component, "delete-expired").visible).toBe(true);
    });

    it("disables Unlock without a selection and enables it with one", () => {
      grantRights(["user_lock_reset"]);
      casService.setLockedUsers([mockEntry, permanentEntry]);
      expect(toolbarAction(component, "unlock").disabled).toBe(true);

      component.selection.set([mockEntry]);

      expect(toolbarAction(component, "unlock").disabled).toBe(false);
    });

    it("keeps Delete Expired enabled without a selection", () => {
      grantRights(["user_lock_reset"]);
      expect(toolbarAction(component, "delete-expired").disabled).toBeFalsy();
    });

    it("runs resetSelected from Unlock", () => {
      const resetSelected = jest.spyOn(component, "resetSelected").mockImplementation();
      const deleteExpired = jest.spyOn(component, "deleteExpired").mockImplementation();

      toolbarAction(component, "unlock").run!();

      expect(resetSelected).toHaveBeenCalledTimes(1);
      expect(deleteExpired).not.toHaveBeenCalled();
    });

    it("runs deleteExpired from Delete Expired", () => {
      const resetSelected = jest.spyOn(component, "resetSelected").mockImplementation();
      const deleteExpired = jest.spyOn(component, "deleteExpired").mockImplementation();

      toolbarAction(component, "delete-expired").run!();

      expect(deleteExpired).toHaveBeenCalledTimes(1);
      expect(resetSelected).not.toHaveBeenCalled();
    });

    it("resets the selected locks through the Unlock action", () => {
      grantRights(["user_lock_reset"]);
      casService.setLockedUsers([mockEntry, permanentEntry]);
      component.selection.set([permanentEntry]);
      const dialogRef = new MockMatDialogRef<unknown, boolean>();
      (dialogService.openDialog as jest.Mock).mockReturnValue(dialogRef);
      (casService.resetUserLock as jest.Mock).mockReturnValue(of(true));

      toolbarAction(component, "unlock").run!();
      dialogRef.close(true);

      expect(casService.resetUserLock).toHaveBeenCalledTimes(1);
      expect(casService.resetUserLock).toHaveBeenCalledWith({
        uid: permanentEntry.uid,
        realm: permanentEntry.realm,
        resolver: permanentEntry.resolver
      });
      expect(casService.purgeUserLocks).not.toHaveBeenCalled();
    });

    it("purges the expired locks through the Delete Expired action", () => {
      grantRights(["user_lock_reset"]);
      const dialogRef = new MockMatDialogRef<unknown, boolean>();
      (dialogService.openDialog as jest.Mock).mockReturnValue(dialogRef);
      (casService.purgeUserLocks as jest.Mock).mockReturnValue(of(1));

      toolbarAction(component, "delete-expired").run!();
      dialogRef.close(true);

      expect(casService.purgeUserLocks).toHaveBeenCalledTimes(1);
      expect(casService.resetUserLock).not.toHaveBeenCalled();
    });

    it("renders no toolbar buttons without user_lock_reset", () => {
      casService.setLockedUsers([mockEntry]);
      fixture.detectChanges();

      expect(toolbarButton(fixture, "Unlock")).toBeUndefined();
      expect(toolbarButton(fixture, "Delete Expired")).toBeUndefined();
    });

    it("disables the rendered Unlock button until a row is selected", () => {
      grantRights(["user_lock_reset"]);
      casService.setLockedUsers([mockEntry]);
      fixture.detectChanges();
      expect(toolbarButton(fixture, "Unlock")!.disabled).toBe(true);

      component.selection.set([mockEntry]);
      fixture.detectChanges();

      expect(toolbarButton(fixture, "Unlock")!.disabled).toBe(false);
    });

    it("asks to confirm the reset when the Unlock toolbar button is clicked", () => {
      grantRights(["user_lock_reset"]);
      casService.setLockedUsers([mockEntry]);
      component.selection.set([mockEntry]);
      fixture.detectChanges();
      const dialogRef = new MockMatDialogRef<unknown, boolean>();
      (dialogService.openDialog as jest.Mock).mockReturnValue(dialogRef);
      (casService.resetUserLock as jest.Mock).mockReturnValue(of(true));

      toolbarButton(fixture, "Unlock")!.click();
      dialogRef.close(true);

      expect(dialogService.openDialog).toHaveBeenCalledTimes(1);
      expect(casService.resetUserLock).toHaveBeenCalledWith(expect.objectContaining({ uid: mockEntry.uid }));
    });

    it("asks to confirm the clean-up when the Delete Expired toolbar button is clicked", () => {
      grantRights(["user_lock_reset"]);
      casService.setLockedUsers([mockEntry]);
      fixture.detectChanges();
      const dialogRef = new MockMatDialogRef<unknown, boolean>();
      (dialogService.openDialog as jest.Mock).mockReturnValue(dialogRef);

      toolbarButton(fixture, "Delete Expired")!.click();
      dialogRef.close(true);

      expect(casService.purgeUserLocks).toHaveBeenCalledTimes(1);
    });
  });

  it("passes the axe accessibility checks", async () => {
    fixture.detectChanges();

    expect(await axe(fixture.nativeElement)).toHaveNoViolations();
  });
});
