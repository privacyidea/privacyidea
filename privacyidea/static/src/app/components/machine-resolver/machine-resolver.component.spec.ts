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
import { ROUTE_PATHS } from "@app/route_paths";
import { AuthService } from "@services/auth/auth.service";
import { MachineResolver, MachineResolverService } from "@services/machine-resolver/machine-resolver.service";
import { TableUtilsService } from "@services/table-utils/table-utils.service";
import { MockAuthService } from "@testing/mock-services/mock-auth-service";
import { expectsTableStateGating } from "@testing/table-state-gating";
import { MockMachineResolverService } from "@testing/mock-services/mock-machine-resolver-service";
import { MockTableUtilsService } from "@testing/mock-services/mock-table-utils-service";
import { of } from "rxjs";
import { MachineResolverComponent } from "./machine-resolver.component";
import { TableAction } from "@components/shared/table-actions/table-actions.component";
import { grantRights, toolbarActions, toolbarButton } from "@testing/toolbar-actions";
import { axe } from "@testing/axe";
import { expectsFocusAfterRowRemoval, rowButtonWithIcon } from "@testing/focus-after-row-removal";

class LocalMockMatDialog {
  result$ = of(true);
  open = jest.fn().mockReturnValue({
    afterClosed: () => this.result$
  });
}

describe("MachineResolverComponent", () => {
  let component: MachineResolverComponent;
  let fixture: ComponentFixture<MachineResolverComponent>;
  let machineResolverServiceMock: MockMachineResolverService;
  let authServiceMock: MockAuthService;
  let dialog: LocalMockMatDialog;
  let router: Router;

  beforeEach(async () => {
    dialog = new LocalMockMatDialog();
    await TestBed.configureTestingModule({
      imports: [MachineResolverComponent],
      providers: [
        provideHttpClient(),
        provideHttpClientTesting(),
        { provide: MachineResolverService, useClass: MockMachineResolverService },
        { provide: AuthService, useClass: MockAuthService },
        { provide: TableUtilsService, useClass: MockTableUtilsService },
        { provide: MatDialog, useValue: dialog },
        provideRouter([])
      ]
    }).compileComponents();

    fixture = TestBed.createComponent(MachineResolverComponent);
    component = fixture.componentInstance;
    machineResolverServiceMock = TestBed.inject(MachineResolverService) as unknown as MockMachineResolverService;
    authServiceMock = TestBed.inject(AuthService) as unknown as MockAuthService;
    router = TestBed.inject(Router);
    jest.spyOn(router, "navigateByUrl").mockResolvedValue(true);
    // Through the rights signal rather than by pinning actionAllowed: a constant answer reads no
    // signal, so anything computed from it caches its first verdict and never re-evaluates.
    authServiceMock.authData.set({
      ...MockAuthService.MOCK_AUTH_DATA,
      rights: ["mresolverread", "mresolverwrite", "mresolverdelete"]
    });
    fixture.detectChanges();
  });

  it("gates the table on its read right, row count and filter", () => {
    expectsTableStateGating({
      state: component.tableState,
      right: "mresolverread"
    });
  });

  it("should create", () => {
    expect(component).toBeTruthy();
  });

  it("should have name and type columns defined", () => {
    expect(component.columnKeys).toEqual(["resolvername", "type"]);
  });

  it("should filter machine resolvers by name or type", () => {
    const resolvers = [
      { resolvername: "hosts1", type: "hosts", data: { resolver: "hosts1", type: "hosts" } },
      { resolvername: "ldap1", type: "ldap", data: { resolver: "ldap1", type: "ldap" } }
    ] as MachineResolver[];
    machineResolverServiceMock.machineResolvers.set(resolvers);
    fixture.detectChanges();

    const ds = component.machineResolversDataSource();
    expect(ds.filterPredicate(resolvers[0], "hosts1")).toBeTruthy();
    expect(ds.filterPredicate(resolvers[1], "ldap")).toBeTruthy();
    expect(ds.filterPredicate(resolvers[0], "nomatch")).toBeFalsy();
    expect(ds.filterPredicate(resolvers[0], "  ")).toBeTruthy();

    component.onFilterInput("ldap1");
    expect(component.machineResolversDataSource().filteredData.length).toBe(1);
    component.resetFilter();
    expect(component.filterString()).toBe("");
    expect(component.machineResolversDataSource().filteredData.length).toBe(2);
  });

  it("falls back to an empty data source while the resource has not loaded yet", () => {
    machineResolverServiceMock.machineResolverResource.value.set(undefined);
    fixture.detectChanges();
    expect(component.machineResolversDataSource().data).toEqual([]);
  });

  it("onNewMachineResolver navigates to the new page", () => {
    component.onNewMachineResolver();
    expect(router.navigateByUrl).toHaveBeenCalledWith(ROUTE_PATHS.MACHINE_RESOLVER_NEW);
  });

  it("links each resolver name to its details page", () => {
    machineResolverServiceMock.machineResolvers.set([
      { resolvername: "hosts1", type: "hosts", data: { resolver: "hosts1", type: "hosts" } } as MachineResolver
    ]);
    fixture.detectChanges();
    const link = (fixture.nativeElement as HTMLElement).querySelector<HTMLAnchorElement>(".name-actions-container a");
    expect(link?.getAttribute("href")).toBe(ROUTE_PATHS.MACHINE_RESOLVER_DETAILS + "hosts1");
  });

  it("onDeleteMachineResolver deletes after confirmation", async () => {
    dialog.result$ = of(true);
    await component.onDeleteMachineResolver({ resolvername: "hosts1" } as MachineResolver);
    expect(machineResolverServiceMock.deleteMachineResolver).toHaveBeenCalledWith("hosts1");
  });

  it("onDeleteMachineResolver does not delete when cancelled", async () => {
    dialog.result$ = of(false);
    await component.onDeleteMachineResolver({ resolvername: "hosts1" } as MachineResolver);
    expect(machineResolverServiceMock.deleteMachineResolver).not.toHaveBeenCalled();
  });

  describe("toolbar actions", () => {
    const hostsResolver = {
      resolvername: "hosts1",
      type: "hosts",
      data: { resolver: "hosts1", type: "hosts" }
    } as MachineResolver;
    const newAction = (): TableAction => toolbarActions(component).find((candidate) => candidate.id === "new")!;

    it("offers a single New Machine Resolver action", () => {
      expect(toolbarActions(component).map((candidate) => candidate.id)).toEqual(["new"]);
    });

    it("shows New Machine Resolver with mresolverwrite", () => {
      expect(newAction().visible).toBe(true);
    });

    it("hides New Machine Resolver without mresolverwrite", () => {
      grantRights(["mresolverread", "mresolverdelete"]);
      expect(newAction().visible).toBe(false);
    });

    it("keeps New Machine Resolver enabled", () => {
      expect(newAction().disabled).toBeFalsy();
    });

    it("runs onNewMachineResolver from New Machine Resolver", () => {
      const onNew = jest.spyOn(component, "onNewMachineResolver");

      newAction().run!();

      expect(onNew).toHaveBeenCalledTimes(1);
      expect(router.navigateByUrl).toHaveBeenCalledWith(ROUTE_PATHS.MACHINE_RESOLVER_NEW);
    });

    it("renders the New Machine Resolver button and navigates when it is clicked", () => {
      machineResolverServiceMock.machineResolvers.set([hostsResolver]);
      fixture.detectChanges();

      toolbarButton(fixture, "New Machine Resolver")!.click();

      expect(router.navigateByUrl).toHaveBeenCalledWith(ROUTE_PATHS.MACHINE_RESOLVER_NEW);
    });

    it("renders no toolbar button without mresolverwrite", () => {
      grantRights(["mresolverread", "mresolverdelete"]);
      machineResolverServiceMock.machineResolvers.set([hostsResolver]);
      fixture.detectChanges();

      expect(toolbarButton(fixture, "New Machine Resolver")).toBeUndefined();
    });
  });

  it("moves the focus to the next machine resolver when one is deleted with the keyboard", () => {
    expectsFocusAfterRowRemoval({
      fixture,
      load: (ids) =>
        machineResolverServiceMock.machineResolvers.set(
          ids.map(
            (id) =>
              ({
                resolvername: `hosts-${id}`,
                type: "hosts",
                data: { resolver: `hosts-${id}`, type: "hosts" }
              }) as MachineResolver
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
