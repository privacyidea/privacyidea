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
import { MatDialog } from "@angular/material/dialog";
import { provideRouter, Router } from "@angular/router";
import { AuthService } from "@services/auth/auth.service";
import { ContentService } from "@services/content/content.service";
import { NotificationService } from "@services/notification/notification.service";
import { Resolver, ResolverService } from "@services/resolver/resolver.service";
import { TableUtilsService } from "@services/table-utils/table-utils.service";
import { MockNotificationService } from "@testing/mock-services";
import { expectsTableStateGating } from "@testing/table-state-gating";
import { MockAuthService } from "@testing/mock-services/mock-auth-service";
import { MockContentService } from "@testing/mock-services/mock-content-service";
import { MockResolverService } from "@testing/mock-services/mock-resolver-service";
import { MockPiResponse } from "@testing/mock-services/mock-utils";
import { MockTableUtilsService } from "@testing/mock-services/mock-table-utils-service";
import { ROUTE_PATHS } from "@app/route_paths";
import { setRights } from "@testing/toolbar-actions";
import { of, throwError } from "rxjs";
import { UserResolversComponent } from "./user-resolver.component";
import { axe } from "@testing/axe";
import { expectsFocusAfterRowRemoval, rowButtonWithIcon } from "@testing/focus-after-row-removal";

class LocalMockMatDialog {
  result$ = of(true);
  open = jest.fn().mockReturnValue({
    afterClosed: () => this.result$
  });
}

describe("UserSourcesComponent", () => {
  let component: UserResolversComponent;
  let fixture: ComponentFixture<UserResolversComponent>;
  let resolverService: MockResolverService;
  let notificationService: MockNotificationService;
  let dialog: LocalMockMatDialog;
  let router: Router;

  beforeEach(async () => {
    dialog = new LocalMockMatDialog();
    await TestBed.configureTestingModule({
      imports: [UserResolversComponent],
      providers: [
        provideHttpClient(),
        provideHttpClientTesting(),
        { provide: ResolverService, useClass: MockResolverService },
        { provide: TableUtilsService, useClass: MockTableUtilsService },
        { provide: NotificationService, useClass: MockNotificationService },
        { provide: AuthService, useClass: MockAuthService },
        { provide: ContentService, useClass: MockContentService },
        { provide: MatDialog, useValue: dialog },
        provideRouter([])
      ]
    })
      .overrideComponent(UserResolversComponent, {
        add: {
          providers: [
            { provide: MatDialog, useValue: dialog },
            { provide: ContentService, useClass: MockContentService }
          ]
        }
      })
      .compileComponents();

    fixture = TestBed.createComponent(UserResolversComponent);
    component = fixture.componentInstance;
    resolverService = TestBed.inject(ResolverService) as unknown as MockResolverService;
    notificationService = TestBed.inject(NotificationService) as unknown as MockNotificationService;
    router = TestBed.inject(Router);

    fixture.detectChanges();
  });

  it("gates the table on its read right, row count and filter", () => {
    expectsTableStateGating({
      state: component.tableState,
      right: "resolverread"
    });
  });

  it("should create", () => {
    expect(component).toBeTruthy();
  });

  it("should have columns defined", () => {
    expect(component.columnKeys).toContain("resolvername");
    expect(component.columnKeys).toContain("type");
    expect(component.columnKeys).not.toContain("actions");
  });

  it("should filter resolvers", () => {
    const resolvers = [
      { resolvername: "admin", type: "passwdresolver", censor_keys: [], data: {} },
      { resolvername: "sql-res", type: "sqlresolver", censor_keys: [], data: {} }
    ] as Resolver[];
    resolverService.setResolvers(resolvers);
    fixture.detectChanges();

    component.onFilterInput("admin");
    expect(component.resolversDataSource().filter).toBe("admin");
    expect(component.resolversDataSource().filteredData.length).toBe(1);
    expect(component.resolversDataSource().filteredData[0].resolvername).toBe("admin");

    component.resetFilter();
    expect(component.filterString()).toBe("");
    expect(component.resolversDataSource().filter).toBe("");
    expect(component.resolversDataSource().filteredData.length).toBe(2);
  });

  it("filterPredicate should match name or type", () => {
    const resolvers = [{ resolvername: "admin", type: "passwdresolver", censor_keys: [], data: {} }] as Resolver[];
    resolverService.setResolvers(resolvers);
    fixture.detectChanges();

    const ds = component.resolversDataSource();
    expect(ds.filterPredicate(resolvers[0], "admin")).toBeTruthy();
    expect(ds.filterPredicate(resolvers[0], "passwd")).toBeTruthy();
    expect(ds.filterPredicate(resolvers[0], "nomatch")).toBeFalsy();
    expect(ds.filterPredicate(resolvers[0], "  ")).toBeTruthy();
  });

  it("onEditResolver should navigate to the resolver's details page", () => {
    jest.spyOn(router, "navigate").mockResolvedValue(true);
    const resolver = { resolvername: "res1", type: "sqlresolver", censor_keys: [], data: {} } as Resolver;
    component.onEditResolver(resolver);

    expect(router.navigate).toHaveBeenCalledWith([ROUTE_PATHS.USERS_RESOLVERS_DETAILS, "res1"]);
  });

  it("links each resolver name to its details page", () => {
    resolverService.setResolvers([
      { resolvername: "res1", type: "sqlresolver", censor_keys: [], data: {} }
    ] as Resolver[]);
    setRights(fixture, ["resolverread"]);

    const link = Array.from<HTMLAnchorElement>(fixture.nativeElement.querySelectorAll("td a[href]")).find(
      (anchor) => anchor.textContent?.trim() === "res1"
    );
    expect(link?.getAttribute("href")).toBe(ROUTE_PATHS.USERS_RESOLVERS_DETAILS + "res1");
  });

  it("onDeleteResolver should delete after confirmation", () => {
    dialog.result$ = of(true);
    const resolver = { resolvername: "res1", type: "passwdresolver", censor_keys: [], data: {} } as Resolver;

    component.onDeleteResolver(resolver);

    expect(dialog.open).toHaveBeenCalled();
    expect(resolverService.deleteResolver).toHaveBeenCalledWith("res1");
    expect(notificationService.success).toHaveBeenCalledWith(expect.stringContaining("deleted"));
  });

  it("onDeleteResolver should not delete if cancelled", () => {
    dialog.result$ = of(false);
    const resolver = { resolvername: "res1", type: "passwdresolver", censor_keys: [], data: {} } as Resolver;

    component.onDeleteResolver(resolver);

    expect(dialog.open).toHaveBeenCalled();
    expect(resolverService.deleteResolver).not.toHaveBeenCalled();
  });

  it("onDeleteResolver should show a not-found error when the deleted count is negative", () => {
    dialog.result$ = of(true);
    const resolver = { resolvername: "res1", type: "passwdresolver", censor_keys: [], data: {} } as Resolver;
    resolverService.deleteResolver.mockReturnValue(of(MockPiResponse.fromValue<number>(-1)));

    component.onDeleteResolver(resolver);

    expect(notificationService.error).toHaveBeenCalledWith(expect.stringContaining("not found"));
    expect(notificationService.success).not.toHaveBeenCalled();
  });

  it("onDeleteResolver should show error if delete fails", () => {
    dialog.result$ = of(true);
    const resolver = { resolvername: "res1", type: "passwdresolver", censor_keys: [], data: {} } as Resolver;
    resolverService.deleteResolver.mockReturnValue(throwError(() => ({ message: "Delete failed" })));

    component.onDeleteResolver(resolver);

    expect(notificationService.error).toHaveBeenCalledWith(expect.stringContaining("Delete failed"));
  });

  it("onDeleteResolver should show error message from response if delete fails", () => {
    dialog.result$ = of(true);
    const resolver = { resolvername: "res1", type: "passwdresolver", censor_keys: [], data: {} } as Resolver;
    const errorResponse = {
      error: {
        result: {
          error: {
            message: "Server error message"
          }
        }
      }
    };
    resolverService.deleteResolver.mockReturnValue(throwError(() => errorResponse));

    component.onDeleteResolver(resolver);

    expect(notificationService.error).toHaveBeenCalledWith(expect.stringContaining("Server error message"));
  });

  it("moves the focus to the next resolver when one is deleted with the keyboard", () => {
    setRights(fixture, ["resolverread", "resolverdelete"]);
    expectsFocusAfterRowRemoval({
      fixture,
      load: (ids) =>
        resolverService.setResolvers(
          ids.map(
            (id) => ({ resolvername: `res-${id}`, type: "passwdresolver", censor_keys: [], data: {} }) as Resolver
          )
        ),
      deleteButton: (row) => rowButtonWithIcon(row, "delete")
    });
  });

  it("passes the axe accessibility checks", async () => {
    fixture.detectChanges();

    expect(await axe(fixture.nativeElement)).toHaveNoViolations();
  });
});
