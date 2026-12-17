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
import { Observable, of, throwError } from "rxjs";

import { HttpErrorResponse, provideHttpClient } from "@angular/common/http";
import { provideHttpClientTesting } from "@angular/common/http/testing";
import { MatDialog } from "@angular/material/dialog";
import { provideRouter } from "@angular/router";
import { ROUTE_PATHS } from "@app/route_paths";
import { ContentService } from "@services/content/content.service";
import { NotificationService } from "@services/notification/notification.service";
import { Realm, RealmRow, Realms, RealmService } from "@services/realm/realm.service";
import { ResolverService } from "@services/resolver/resolver.service";
import { SystemService } from "@services/system/system.service";
import { TableUtilsService } from "@services/table-utils/table-utils.service";
import {
  MockContentService,
  MockHttpResourceRef,
  MockNotificationService,
  MockPiResponse,
  MockRealmService,
  MockSystemService,
  MockTableUtilsService
} from "@testing/mock-services";
import { MockPendingChangesService } from "@testing/mock-services/mock-pending-changes-service";
import { PendingChangesService } from "@services/pending-changes/pending-changes.service";
import { MockResolverService } from "@testing/mock-services/mock-resolver-service";
import { RealmTableComponent } from "./realm-table.component";
import { AuthService } from "@services/auth/auth.service";
import { MockAuthService } from "@testing/mock-services/mock-auth-service";
import { expectsTableStateGating } from "@testing/table-state-gating";
import { toolbarActions } from "@testing/toolbar-actions";
import { AXE_TIMEOUT, axe } from "@testing/axe";
import { expectsFocusAfterRowRemoval, rowButtonWithIcon } from "@testing/focus-after-row-removal";

class LocalMockMatDialog {
  result$ = of(true);
  queuedResults: Observable<unknown>[] = [];
  openedConfigs: { data?: unknown }[] = [];

  open = jest.fn((...args: unknown[]) => {
    this.openedConfigs.push((args[1] ?? {}) as { data?: unknown });
    const closed$ = this.queuedResults[this.openedConfigs.length - 1] ?? this.result$;
    return {
      afterClosed: () => closed$
    };
  });
}

describe("RealmTableComponent", () => {
  let fixture: ComponentFixture<RealmTableComponent>;
  let component: RealmTableComponent;
  let realmService: MockRealmService;
  let notificationService: MockNotificationService;
  let dialog: LocalMockMatDialog;
  let resolverService: MockResolverService;
  let pendingChangesService: MockPendingChangesService;

  beforeEach(async () => {
    await TestBed.configureTestingModule({
      imports: [RealmTableComponent],
      providers: [
        { provide: AuthService, useClass: MockAuthService },
        provideHttpClient(),
        provideHttpClientTesting(),
        { provide: TableUtilsService, useClass: MockTableUtilsService },
        { provide: RealmService, useClass: MockRealmService },
        { provide: SystemService, useClass: MockSystemService },
        { provide: ContentService, useClass: MockContentService },
        { provide: NotificationService, useClass: MockNotificationService },
        { provide: MatDialog, useClass: LocalMockMatDialog },
        { provide: ResolverService, useClass: MockResolverService },
        provideRouter([]),
        { provide: PendingChangesService, useClass: MockPendingChangesService }
      ]
    }).compileComponents();

    fixture = TestBed.createComponent(RealmTableComponent);
    component = fixture.componentInstance;

    realmService = TestBed.inject(RealmService) as unknown as MockRealmService;
    notificationService = TestBed.inject(NotificationService) as unknown as MockNotificationService;
    dialog = TestBed.inject(MatDialog) as unknown as LocalMockMatDialog;
    resolverService = TestBed.inject(ResolverService) as unknown as MockResolverService;
    pendingChangesService = TestBed.inject(PendingChangesService) as unknown as MockPendingChangesService;

    fixture.detectChanges();
  });

  it("gates the table on its read right, row count and filter", () => {
    expectsTableStateGating({
      state: component.tableState
    });
  });

  it("should create", () => {
    expect(component).toBeTruthy();
  });

  it("should have correct column keys", () => {
    expect(component.columnKeys).toEqual(["name", "isDefault", "resolvers", "actions"]);
  });

  it("nodeOptions should include All nodes and system nodes", () => {
    const options = component.nodeOptions();
    expect(options.length).toBe(3);
    expect(options[0]).toEqual({ label: "All nodes", value: "__all_nodes__" });
    expect(options[1]).toEqual({ label: "Node 1", value: "node-1" });
    expect(options[2]).toEqual({ label: "Node 2", value: "node-2" });
  });

  it("allNodeGroups should include NO_NODE_ID and all nodes", () => {
    const groups = component.allNodeGroups();
    expect(groups.length).toBe(3);
    expect(groups[0]).toEqual({ id: "", label: "All nodes" });
    expect(groups[1]).toEqual({ id: "node-1", label: "Node 1" });
    expect(groups[2]).toEqual({ id: "node-2", label: "Node 2" });
  });

  it("resolverOptions should map resolvername and type from ResolverService", () => {
    resolverService.setResolvers([
      {
        resolvername: "res1",
        type: "ldapresolver",
        censor_keys: [],
        data: {}
      },
      {
        resolvername: "res2",
        type: "sqlresolver",
        censor_keys: [],
        data: {}
      },
      {
        resolvername: "res3",
        type: "scimresolver",
        censor_keys: [],
        data: {}
      }
    ]);

    const options = component.resolverOptions();
    expect(options).toEqual(
      expect.arrayContaining([
        { name: "res1", type: "ldapresolver" },
        { name: "res2", type: "sqlresolver" },
        { name: "res3", type: "scimresolver" }
      ])
    );
    expect(options.length).toBe(3);
  });

  it("realmRows should build resolverGroups and resolversText", () => {
    const realms: Realms = {
      realmA: {
        default: true,
        resolver: [
          { name: "resGlobal", type: "ldap", node: "", priority: null },
          { name: "resNode", type: "sql", node: "node-1", priority: 5 }
        ]
      } as Realm
    };

    const ref = realmService.realmResource as unknown as MockHttpResourceRef<MockPiResponse<Realms> | undefined>;
    ref.set(MockPiResponse.fromValue<Realms>(realms));

    const rows = component.realmRows();
    expect(rows.length).toBe(1);

    const row = rows[0];
    expect(row.name).toBe("realmA");
    expect(row.isDefault).toBe(true);
    expect(row.resolverGroups.length).toBe(2);

    const globalGroup = row.resolverGroups.find((g) => g.nodeId === "");
    const nodeGroup = row.resolverGroups.find((g) => g.nodeId === "node-1");

    expect(globalGroup?.nodeLabel).toBe("All nodes");
    expect(globalGroup?.resolvers[0]).toEqual({
      name: "resGlobal",
      type: "ldap",
      priority: null
    });

    expect(nodeGroup?.nodeLabel).toBe("Node 1");
    expect(nodeGroup?.resolvers[0]).toEqual({
      name: "resNode",
      type: "sql",
      priority: 5
    });

    expect(row.resolversText).toContain("resGlobal ldap All nodes");
    expect(row.resolversText).toContain("resNode sql Node 1 5");
  });

  it("realmRows should list the resolvers of a node by priority, then by name", () => {
    const realms: Realms = {
      realmA: {
        default: false,
        resolver: [
          { name: "resNoPrio", type: "ldap", node: "", priority: null },
          { name: "resB", type: "sql", node: "", priority: 2 },
          { name: "resA", type: "sql", node: "", priority: 2 },
          { name: "resFirst", type: "ldap", node: "", priority: 1 }
        ]
      } as Realm
    };

    const ref = realmService.realmResource as unknown as MockHttpResourceRef<MockPiResponse<Realms> | undefined>;
    ref.set(MockPiResponse.fromValue<Realms>(realms));

    const names = component.realmRows()[0].resolverGroups[0].resolvers.map((r) => r.name);
    expect(names).toEqual(["resFirst", "resA", "resB", "resNoPrio"]);
  });

  it("realmRows should list a realm without resolvers with no resolver groups", () => {
    const realms: Realms = { realmA: { default: false } as Realm };

    const ref = realmService.realmResource as unknown as MockHttpResourceRef<MockPiResponse<Realms> | undefined>;
    ref.set(MockPiResponse.fromValue<Realms>(realms));

    const row = component.realmRows()[0];
    expect(row.name).toBe("realmA");
    expect(row.resolverGroups).toEqual([]);
  });

  it("realmRows should filter by selected node", () => {
    const realms: Realms = {
      realmA: {
        default: false,
        resolver: [
          { name: "resGlobal", type: "ldap", node: "", priority: null },
          { name: "resNode", type: "sql", node: "node-1", priority: 5 }
        ]
      } as Realm,
      realmB: {
        default: false,
        resolver: [{ name: "resOther", type: "http", node: "node-2", priority: 3 }]
      } as Realm
    };

    const ref = realmService.realmResource as unknown as MockHttpResourceRef<MockPiResponse<Realms> | undefined>;
    ref.set(MockPiResponse.fromValue<Realms>(realms));

    component.selectedNode.set("node-1");
    const rowsNode1 = component.realmRows();
    expect(rowsNode1.length).toBe(1);
    expect(rowsNode1[0].name).toBe("realmA");

    component.selectedNode.set("node-2");
    const rowsNode2 = component.realmRows();
    expect(rowsNode2.length).toBe(1);
    expect(rowsNode2[0].name).toBe("realmB");

    component.selectedNode.set("non-existing");
    const rowsNone = component.realmRows();
    expect(rowsNone.length).toBe(0);
  });

  it("onNewRealmNodeResolversChange should set resolvers with null priority", () => {
    component.newRealmNodeResolvers.set({});
    component.onNewRealmNodeResolversChange("node-1", ["res1", "res2"]);

    const map = component.newRealmNodeResolvers();
    expect(map["node-1"]).toEqual([
      { name: "res1", priority: null },
      { name: "res2", priority: null }
    ]);
  });

  it("onNewRealmNodeResolversChange should keep existing priorities", () => {
    component.newRealmNodeResolvers.set({
      "node-1": [{ name: "res1", priority: 10 }]
    });

    component.onNewRealmNodeResolversChange("node-1", ["res1", "res2"]);

    const map = component.newRealmNodeResolvers();
    expect(map["node-1"]).toEqual([
      { name: "res1", priority: 10 },
      { name: "res2", priority: null }
    ]);
  });

  it("setNewRealmResolverPriority should set and clamp priority, allow null", () => {
    component.newRealmNodeResolvers.set({
      "node-1": [{ name: "res1", priority: null }]
    });

    component.setNewRealmResolverPriority({ nodeId: "node-1", resolverName: "res1", priority: String(10) });
    expect(component.newRealmNodeResolvers()["node-1"][0].priority).toBe(10);

    component.setNewRealmResolverPriority({ nodeId: "node-1", resolverName: "res1", priority: String(0) });
    expect(component.newRealmNodeResolvers()["node-1"][0].priority).toBe(1);

    component.setNewRealmResolverPriority({ nodeId: "node-1", resolverName: "res1", priority: String(2000) });
    expect(component.newRealmNodeResolvers()["node-1"][0].priority).toBe(999);

    component.setNewRealmResolverPriority({ nodeId: "node-1", resolverName: "res1", priority: String("") });
    expect(component.newRealmNodeResolvers()["node-1"][0].priority).toBeNull();
  });

  it("setEditResolverPriority should set and clamp priority, allow null", () => {
    component.editNodeResolvers.set({
      "node-1": [{ name: "res1", priority: 5 }]
    });

    component.setEditResolverPriority("node-1", "res1", String(20));
    expect(component.editNodeResolvers()["node-1"][0].priority).toBe(20);

    component.setEditResolverPriority("node-1", "res1", String(0));
    expect(component.editNodeResolvers()["node-1"][0].priority).toBe(1);

    component.setEditResolverPriority("node-1", "res1", String(2000));
    expect(component.editNodeResolvers()["node-1"][0].priority).toBe(999);

    component.setEditResolverPriority("node-1", "res1", "");
    expect(component.editNodeResolvers()["node-1"][0].priority).toBeNull();
  });

  it("canSubmitNewRealm should depend on name and isCreatingRealm", () => {
    component.newRealmName.set("");
    component.isCreatingRealm.set(false);
    expect(component.canSubmitNewRealm()).toBe(false);

    component.newRealmName.set("  ");
    expect(component.canSubmitNewRealm()).toBe(false);

    component.newRealmName.set("realm");
    component.isCreatingRealm.set(true);
    expect(component.canSubmitNewRealm()).toBe(false);

    component.isCreatingRealm.set(false);
    expect(component.canSubmitNewRealm()).toBe(true);
  });

  describe("create form name", () => {
    const nameInput = (): HTMLInputElement =>
      fixture.nativeElement.querySelector(".new-realm-footer-row input[matInput]") as HTMLInputElement;
    const errorTexts = (): string[] =>
      Array.from(fixture.nativeElement.querySelectorAll(".new-realm-footer-row mat-error")).map((e) =>
        (e as HTMLElement).textContent!.trim()
      );
    const kinds = (): string[] =>
      component
        .newRealmForm()
        .errors()
        .map((e) => e.kind);

    it("reports required for an empty name", () => {
      expect(kinds()).toEqual(["required"]);
      expect(component.newRealmForm().valid()).toBe(false);
    });

    it("reports pattern for characters outside the identifier set, including whitespace", () => {
      component.newRealmName.set("bad name");
      expect(kinds()).toEqual(["pattern"]);
      component.newRealmName.set("  ");
      expect(kinds()).toEqual(["pattern"]);
      component.newRealmName.set("ok.Name_1-x");
      expect(kinds()).toEqual([]);
      expect(component.newRealmForm().valid()).toBe(true);
    });

    it("typing in the input updates the model and marks the field dirty", () => {
      const input = nameInput();
      input.value = "typedRealm";
      input.dispatchEvent(new Event("input"));
      fixture.detectChanges();

      expect(component.newRealmName()).toBe("typedRealm");
      expect(component.newRealmForm().dirty()).toBe(true);
      expect(component.canSubmitNewRealm()).toBe(true);
    });

    it("shows the invalid-characters error once the field is touched", () => {
      const input = nameInput();
      input.value = "bad name";
      input.dispatchEvent(new Event("input"));
      input.dispatchEvent(new Event("blur"));
      fixture.detectChanges();

      expect(component.newRealmForm().touched()).toBe(true);
      expect(errorTexts()).toEqual(["Invalid characters."]);
    });

    it("shows the required error for a touched empty name", () => {
      const input = nameInput();
      input.dispatchEvent(new Event("blur"));
      fixture.detectChanges();

      expect(errorTexts()).toEqual(["Name is required."]);
    });

    it("shows no error before the field is touched", () => {
      component.newRealmName.set("bad name");
      fixture.detectChanges();

      expect(errorTexts()).toEqual([]);
    });

    it("keeps Create enabled with an empty realm name and focuses the name on click", async () => {
      const createButton = (): HTMLButtonElement =>
        fixture.nativeElement.querySelector(".new-realm-footer-row .action-button-primary") as HTMLButtonElement;
      const createSpy = jest.spyOn(realmService, "createRealm");
      fixture.detectChanges();
      expect(createButton().disabled).toBe(false);

      createButton().click();
      await fixture.whenStable();
      fixture.detectChanges();
      await fixture.whenStable();

      expect(createSpy).not.toHaveBeenCalled();
      expect(errorTexts()).toEqual(["Name is required."]);
      expect(document.activeElement).toBe(nameInput());
    });

    it("resetCreateForm clears touched and dirty state", () => {
      const input = nameInput();
      input.value = "typed";
      input.dispatchEvent(new Event("input"));
      input.dispatchEvent(new Event("blur"));
      expect(component.newRealmForm().touched()).toBe(true);

      component.resetCreateForm();
      fixture.detectChanges();

      expect(component.newRealmName()).toBe("");
      expect(component.newRealmForm().touched()).toBe(false);
      expect(component.newRealmForm().dirty()).toBe(false);
      expect(errorTexts()).toEqual([]);
    });
  });

  it("resetCreateForm should clear name and resolvers", () => {
    component.newRealmName.set("realm");
    component.newRealmNodeResolvers.set({ "node-1": [{ name: "res1", priority: 1 }] });

    component.resetCreateForm();

    expect(component.newRealmName()).toBe("");
    expect(component.newRealmNodeResolvers()).toEqual({});
  });

  it("onCreateRealm warns once with the invalid-entries text for an invalid realm name", async () => {
    component.newRealmName.set("bad name");

    expect(await component.onCreateRealm()).toBe(false);

    expect(notificationService.warning).toHaveBeenCalledTimes(1);
    expect(notificationService.warning).toHaveBeenCalledWith(
      "Please fill in all required fields or correct invalid entries.",
      { persistent: false }
    );
  });

  it("onCreateRealm should resolve false when cannot submit", async () => {
    component.newRealmName.set("");
    component.isCreatingRealm.set(false);

    const result = await component.onCreateRealm();

    expect(result).toBe(false);
    expect(realmService.createRealm).not.toHaveBeenCalled();
  });

  it("onCreateRealm should create realm with global resolvers and optional priorities", async () => {
    component.newRealmName.set("realmA");
    component.newRealmNodeResolvers.set({
      "": [
        { name: "res1", priority: 10 },
        { name: "res2", priority: null }
      ],
      "node-1": [
        { name: "res3", priority: 5 },
        { name: "res4", priority: null }
      ]
    });

    const result = await component.onCreateRealm();

    expect(result).toBe(true);
    expect(realmService.createRealm).toHaveBeenCalledTimes(2);

    const callGlobal = (realmService.createRealm as jest.Mock).mock.calls[0];
    expect(callGlobal[0]).toBe("realmA");
    expect(callGlobal[1]).toBe("");
    expect(callGlobal[2]).toEqual([{ name: "res1", priority: 10 }, { name: "res2" }]);

    const callNode = (realmService.createRealm as jest.Mock).mock.calls[1];
    expect(callNode[0]).toBe("realmA");
    expect(callNode[1]).toBe("node-1");
    expect(callNode[2]).toEqual([{ name: "res3", priority: 5 }, { name: "res4" }]);

    expect(notificationService.success).toHaveBeenCalledWith("Realm created.");
    expect(component.newRealmName()).toBe("");
    expect(component.newRealmNodeResolvers()).toEqual({});
    expect(component.isCreatingRealm()).toBe(false);
    expect(realmService.realmResource.reload).toHaveBeenCalled();
  });

  it("onCreateRealm should create realm with empty resolver list when none configured", async () => {
    component.newRealmName.set("realmEmpty");
    component.newRealmNodeResolvers.set({});

    const result = await component.onCreateRealm();

    expect(result).toBe(true);
    expect(realmService.createRealm).toHaveBeenCalledTimes(1);
    const call = (realmService.createRealm as jest.Mock).mock.calls[0];
    expect(call[0]).toBe("realmEmpty");
    expect(call[1]).toBe("");
    expect(call[2]).toEqual([]);
  });

  it("onCreateRealm should show an error when realm creation fails", async () => {
    component.newRealmName.set("realmA");
    component.newRealmNodeResolvers.set({});
    const createError = new HttpErrorResponse({
      status: 400,
      statusText: "Bad Request",
      error: { result: { error: { message: "Realm already exists." } } }
    });
    (realmService.createRealm as jest.Mock).mockImplementationOnce(() => throwError(() => createError));

    const result = await component.onCreateRealm();

    expect(result).toBe(false);
    expect(notificationService.error).toHaveBeenCalledWith("Failed to create realm. Realm already exists.");
    expect(component.isCreatingRealm()).toBe(false);
  });

  it("startEditRealm should initialize editing state and maps", () => {
    const row: RealmRow = {
      name: "realmA",
      isDefault: false,
      resolversText: "",
      resolverGroups: [
        {
          nodeId: "",
          nodeLabel: "All nodes",
          resolvers: [{ name: "res1", type: "ldap", priority: null }]
        },
        {
          nodeId: "node-1",
          nodeLabel: "Node 1",
          resolvers: [{ name: "res2", type: "sql", priority: 5 }]
        }
      ]
    };

    component.startEditRealm(row);

    expect(component.editingRealmName()).toBe("realmA");

    const original = component.editOriginalNodeResolvers();
    const editable = component.editNodeResolvers();

    expect(original).toEqual({
      "": [{ name: "res1", priority: null }],
      "node-1": [{ name: "res2", priority: 5 }]
    });
    expect(editable).toEqual(original);
  });

  it("cancelEditRealm should reset editing state", () => {
    component.editingRealmName.set("realmA");
    component.editOriginalNodeResolvers.set({ "node-1": [{ name: "res1", priority: 1 }] });
    component.editNodeResolvers.set({ "node-1": [{ name: "res1", priority: 2 }] });
    component.isSavingEditedRealm.set(true);

    component.cancelEditRealm();

    expect(component.editingRealmName()).toBeNull();
    expect(component.editOriginalNodeResolvers()).toEqual({});
    expect(component.editNodeResolvers()).toEqual({});
    expect(component.isSavingEditedRealm()).toBe(false);
  });

  it("canSaveEditedRealm should be true only when same realm and not saving", () => {
    const row = { name: "realmA" } as unknown as RealmRow;

    component.editingRealmName.set("realmA");
    component.isSavingEditedRealm.set(false);
    expect(component.canSaveEditedRealm(row)).toBe(true);

    component.isSavingEditedRealm.set(true);
    expect(component.canSaveEditedRealm(row)).toBe(false);

    component.editingRealmName.set("other");
    component.isSavingEditedRealm.set(false);
    expect(component.canSaveEditedRealm(row)).toBe(false);
  });

  it("saveEditedRealm should show error when no resolvers configured", () => {
    const row = { name: "realmA" } as unknown as RealmRow;
    component.editingRealmName.set("realmA");
    component.editNodeResolvers.set({});

    component.saveEditedRealm(row);

    expect(notificationService.warning).toHaveBeenCalledWith("No resolvers configured.", { persistent: false });
    expect(realmService.createRealm).not.toHaveBeenCalled();
    expect(component.isSavingEditedRealm()).toBe(false);
  });

  it("saveEditedRealm should send updated resolvers and reset editing state", () => {
    const row = { name: "realmA" } as unknown as RealmRow;

    component.editingRealmName.set("realmA");
    component.editNodeResolvers.set({
      "": [
        { name: "res1", priority: 10 },
        { name: "res2", priority: null }
      ],
      "node-1": [{ name: "res3", priority: 7 }]
    });

    component.saveEditedRealm(row);

    expect(realmService.createRealm).toHaveBeenCalledTimes(2);

    const callGlobal = (realmService.createRealm as jest.Mock).mock.calls[0];
    expect(callGlobal[0]).toBe("realmA");
    expect(callGlobal[1]).toBe("");
    expect(callGlobal[2]).toEqual([{ name: "res1", priority: 10 }, { name: "res2" }]);

    const callNode = (realmService.createRealm as jest.Mock).mock.calls[1];
    expect(callNode[0]).toBe("realmA");
    expect(callNode[1]).toBe("node-1");
    expect(callNode[2]).toEqual([{ name: "res3", priority: 7 }]);

    expect(notificationService.success).toHaveBeenCalledWith('Realm "realmA" updated.');
    expect(component.editingRealmName()).toBeNull();
    expect(component.isSavingEditedRealm()).toBe(false);
    expect(realmService.realmResource.reload).toHaveBeenCalled();
  });

  it("saveEditedRealm should show an error when saving fails", () => {
    const row = { name: "realmA" } as unknown as RealmRow;
    const saveError = new HttpErrorResponse({
      status: 400,
      statusText: "Bad Request",
      error: { result: { error: { message: "Resolver not found." } } }
    });

    component.editingRealmName.set("realmA");
    component.editNodeResolvers.set({ "": [{ name: "res1", priority: null }] });
    (realmService.createRealm as jest.Mock).mockImplementationOnce(() => throwError(() => saveError));

    component.saveEditedRealm(row);

    expect(notificationService.error).toHaveBeenCalledWith("Failed to update realm. Resolver not found.");
    expect(component.isSavingEditedRealm()).toBe(false);
  });

  it("onDeleteRealm should do nothing when row has no name", () => {
    component.onDeleteRealm({} as unknown as RealmRow);
    expect(dialog.open).not.toHaveBeenCalled();
  });

  it("onDeleteRealm should show the plain dialog and delete when there is nothing to warn about", () => {
    dialog.result$ = of(true);
    const row = { name: "realmA" } as unknown as RealmRow;

    component.onDeleteRealm(row);

    expect(dialog.open).toHaveBeenCalledTimes(1);
    expect(realmService.deleteRealm).toHaveBeenCalledWith("realmA", false, false);
    expect(notificationService.success).toHaveBeenCalledWith('Realm "realmA" deleted.');
    expect(realmService.realmResource.reload).toHaveBeenCalled();
  });

  it("onDeleteRealm should not delete when the plain dialog is cancelled", () => {
    dialog.result$ = of(false);
    const row = { name: "realmA" } as unknown as RealmRow;

    component.onDeleteRealm(row);

    expect(dialog.open).toHaveBeenCalledTimes(1);
    expect(realmService.deleteRealm).not.toHaveBeenCalled();
  });

  it("onDeleteRealm should retry with the cascade flag when the DELETE call reports custom attributes", () => {
    dialog.queuedResults = [of(true), of(true)];
    const customAttributesError = new HttpErrorResponse({
      status: 400,
      statusText: "Bad Request",
      error: {
        result: {
          error: {
            code: 908,
            message:
              'Realm "realmA" contains custom user attributes (department). ' +
              "Deleting the realm will also delete these custom user attributes."
          }
        }
      }
    });
    (realmService.deleteRealm as jest.Mock).mockImplementationOnce(() => throwError(() => customAttributesError));
    const row = { name: "realmA" } as unknown as RealmRow;

    component.onDeleteRealm(row);

    expect(dialog.open).toHaveBeenCalledTimes(2);
    expect(dialog.openedConfigs[1].data).toEqual({
      realmName: "realmA",
      message:
        'Realm "realmA" contains custom user attributes (department). ' +
        "Deleting the realm will also delete these custom user attributes."
    });
    expect(realmService.deleteRealm).toHaveBeenNthCalledWith(1, "realmA", false, false);
    expect(realmService.deleteRealm).toHaveBeenNthCalledWith(2, "realmA", true, false);
    expect(notificationService.success).toHaveBeenCalledWith('Realm "realmA" deleted.');
    expect(notificationService.error).not.toHaveBeenCalled();
  });

  it("onDeleteRealm should retry with the confirm flag when the DELETE call reports a CA policy reference", () => {
    dialog.queuedResults = [of(true), of(true)];
    const caPolicyError = new HttpErrorResponse({
      status: 400,
      statusText: "Bad Request",
      error: {
        result: {
          error: {
            code: 909,
            message:
              "Realm 'realmA' is still referenced by conditional-access policies (excludes_realmA). " +
              "Deleting the realm will leave those policies referencing a realm that no longer exists."
          }
        }
      }
    });
    (realmService.deleteRealm as jest.Mock).mockImplementationOnce(() => throwError(() => caPolicyError));
    const row = { name: "realmA" } as unknown as RealmRow;

    component.onDeleteRealm(row);

    expect(dialog.open).toHaveBeenCalledTimes(2);
    expect(realmService.deleteRealm).toHaveBeenNthCalledWith(1, "realmA", false, false);
    expect(realmService.deleteRealm).toHaveBeenNthCalledWith(2, "realmA", false, true);
    expect(notificationService.success).toHaveBeenCalledWith('Realm "realmA" deleted.');
    expect(notificationService.error).not.toHaveBeenCalled();
  });

  it("onDeleteRealm should not retry when the warning dialog is cancelled", () => {
    dialog.queuedResults = [of(true), of(false)];
    const customAttributesError = new HttpErrorResponse({
      status: 400,
      statusText: "Bad Request",
      error: {
        result: {
          error: { code: 908, message: "Realm contains custom user attributes." }
        }
      }
    });
    (realmService.deleteRealm as jest.Mock).mockImplementationOnce(() => throwError(() => customAttributesError));
    const row = { name: "realmA" } as unknown as RealmRow;

    component.onDeleteRealm(row);

    expect(realmService.deleteRealm).toHaveBeenCalledTimes(1);
    expect(notificationService.success).not.toHaveBeenCalled();
  });

  it("onDeleteRealm should show a plain error for other error codes", () => {
    dialog.result$ = of(true);
    const tokenError = new HttpErrorResponse({
      status: 400,
      statusText: "Bad Request",
      error: {
        result: {
          error: {
            code: 904,
            message: "Realm can not be deleted, because a user of this realm is still assigned to a token."
          }
        }
      }
    });
    (realmService.deleteRealm as jest.Mock).mockImplementationOnce(() => throwError(() => tokenError));
    const row = { name: "realmA" } as unknown as RealmRow;

    component.onDeleteRealm(row);

    expect(dialog.open).toHaveBeenCalledTimes(1);
    expect(realmService.deleteRealm).toHaveBeenCalledTimes(1);
    expect(notificationService.error).toHaveBeenCalledWith(
      "Failed to delete realm. Realm can not be deleted, because a user of this realm is still assigned to a token."
    );
  });

  it("onSetDefaultRealm should do nothing when row has no name", () => {
    component.onSetDefaultRealm({} as unknown as RealmRow);
    expect(realmService.setDefaultRealm).not.toHaveBeenCalled();
  });

  it("onSetDefaultRealm should call service and reload resources", () => {
    const row = { name: "realmA" } as unknown as RealmRow;

    component.onSetDefaultRealm(row);

    expect(realmService.setDefaultRealm).toHaveBeenCalledWith("realmA");
    expect(notificationService.success).toHaveBeenCalledWith('Realm "realmA" set as default.');
    expect(realmService.realmResource.reload).toHaveBeenCalled();
    expect(realmService.defaultRealmResource.reload).toHaveBeenCalled();
  });

  it("onSetDefaultRealm should show an error when the service call fails", () => {
    const row = { name: "realmA" } as unknown as RealmRow;
    const setDefaultError = new HttpErrorResponse({
      status: 400,
      statusText: "Bad Request",
      error: { result: { error: { message: "Realm not found." } } }
    });
    (realmService.setDefaultRealm as jest.Mock).mockImplementationOnce(() => throwError(() => setDefaultError));

    component.onSetDefaultRealm(row);

    expect(notificationService.error).toHaveBeenCalledWith("Failed to set default realm. Realm not found.");
  });

  it("links each resolver of a realm to the resolver's details page", () => {
    const ref = realmService.realmResource as unknown as MockHttpResourceRef<MockPiResponse<Realms> | undefined>;
    ref.set(
      MockPiResponse.fromValue<Realms>({
        realmA: { default: false, resolver: [{ name: "res1", type: "ldap", node: "", priority: null }] } as Realm
      })
    );
    fixture.detectChanges();

    const link = Array.from<HTMLAnchorElement>(fixture.nativeElement.querySelectorAll("td a[href]")).find(
      (anchor) => anchor.textContent?.trim() === "res1"
    );
    expect(link?.getAttribute("href")).toBe(ROUTE_PATHS.USERS_RESOLVERS_DETAILS + "res1");
  });

  describe("pending changes", () => {
    it("registers hasChanges, validChanges, and save in ngOnInit", () => {
      expect(pendingChangesService.registerHasChanges).toHaveBeenCalled();
      expect(pendingChangesService.registerValidChanges).toHaveBeenCalled();
      expect(pendingChangesService.registerSave).toHaveBeenCalled();
    });

    it("hasChanges reflects newRealmName, newRealmNodeResolvers, and edit diff", () => {
      const fn = (pendingChangesService.registerHasChanges as jest.Mock).mock.calls[0][0] as () => boolean;

      expect(fn()).toBe(false);

      component.newRealmName.set("newRealm");
      expect(fn()).toBe(true);
      component.newRealmName.set("");

      component.newRealmNodeResolvers.set({ node1: [{ name: "res", priority: null }] });
      expect(fn()).toBe(true);
      component.newRealmNodeResolvers.set({});

      // Entering edit mode alone (no diff) should NOT trigger hasChanges
      component.editingRealmName.set("someRealm");
      expect(fn()).toBe(false);

      // Edit diff triggers hasChanges
      component.editNodeResolvers.set({ node1: [{ name: "res", priority: 1 }] });
      expect(fn()).toBe(true);
    });

    it("validChanges reflects canSubmitNewRealm", () => {
      const fn = (pendingChangesService.registerValidChanges as jest.Mock).mock.calls[0][0] as () => boolean;
      expect(fn()).toBe(false);

      component.newRealmName.set("validName");
      expect(fn()).toBe(true);

      component.newRealmName.set("invalid name with spaces");
      expect(fn()).toBe(false);
    });

    it("ngOnDestroy clears all pending-changes registrations", () => {
      component.ngOnDestroy();
      expect(pendingChangesService.clearAllRegistrations).toHaveBeenCalled();
    });
  });

  describe("toolbar actions", () => {
    const openActionsMenu = (): void => {
      (fixture.nativeElement.querySelector("app-table-actions-trigger button") as HTMLButtonElement).click();
      fixture.detectChanges();
    };
    const menuItem = (label: string): HTMLButtonElement | undefined =>
      (Array.from(document.querySelectorAll("button[mat-menu-item]")) as HTMLButtonElement[]).find((button) =>
        button.textContent!.includes(label)
      );

    it("offers a single Node action", () => {
      expect(toolbarActions(component).map((candidate) => candidate.id)).toEqual(["node"]);
    });

    it("offers the Node action in the menu only, as the node select already fills the toolbar", () => {
      const node = toolbarActions(component)[0];
      expect(node.placement).toBe("menu");
      expect(
        fixture.nativeElement.querySelectorAll("app-table-actions > div > button:not(.overflow-more-btn)").length
      ).toBe(0);
    });

    it("keeps the Node action visible and enabled for every user", () => {
      const node = toolbarActions(component)[0];
      expect(node.visible).toBeUndefined();
      expect(node.disabled).toBeUndefined();
    });

    it("opens the node submenu instead of running a handler", () => {
      const node = toolbarActions(component)[0];
      expect(node.submenu).toBeDefined();
      expect(node.run).toBeUndefined();
    });

    it("lists the node choices as items of the Node submenu", () => {
      openActionsMenu();
      menuItem("Node")!.click();
      fixture.detectChanges();

      expect(menuItem("All nodes")).toBeDefined();
      expect(menuItem("Node 1")).toBeDefined();
      expect(menuItem("Node 2")).toBeDefined();
    });

    it("selects the node a submenu item names", () => {
      expect(component.selectedNode()).toBe("__all_nodes__");
      openActionsMenu();
      menuItem("Node")!.click();
      fixture.detectChanges();

      menuItem("Node 2")!.click();
      fixture.detectChanges();

      expect(component.selectedNode()).toBe("node-2");
    });
  });

  it("reports a sort state only on the columns that have a sort button", () => {
    const realms: Realms = {
      realmA: { id: 1, default: true, option: "", resolver: [], node: {} } as unknown as Realm
    } as unknown as Realms;
    const ref = realmService.realmResource as unknown as MockHttpResourceRef<MockPiResponse<Realms> | undefined>;
    ref.set(MockPiResponse.fromValue<Realms>(realms));
    fixture.detectChanges();
    const headers = Array.from(
      (fixture.nativeElement as HTMLElement).querySelectorAll<HTMLElement>("th[mat-header-cell]")
    );
    const sortable = headers.filter((th) => th.querySelector("button.sort-button"));
    const unsortable = headers.filter((th) => !th.querySelector("button.sort-button"));
    expect(sortable.length).toBeGreaterThan(0);
    expect(unsortable.length).toBe(2);
    sortable.forEach((th) => expect(th.getAttribute("aria-sort")).toBe("none"));
    unsortable.forEach((th) => expect(th.hasAttribute("aria-sort")).toBe(false));
  });

  it("moves the focus to the next realm when one is deleted with the keyboard", () => {
    const authService = TestBed.inject(AuthService) as unknown as MockAuthService;
    authService.authData.set({ ...MockAuthService.MOCK_AUTH_DATA, rights: ["resolverwrite", "resolverdelete"] });
    const ref = realmService.realmResource as unknown as MockHttpResourceRef<MockPiResponse<Realms> | undefined>;
    expectsFocusAfterRowRemoval({
      fixture,
      load: (ids) =>
        ref.set(
          MockPiResponse.fromValue<Realms>(
            Object.fromEntries(ids.map((id) => [`realm-${id}`, { default: false, id, option: "", resolver: [] }]))
          )
        ),
      deleteButton: (row) => rowButtonWithIcon(row, "delete")
    });
  });

  it(
    "passes the axe accessibility checks",
    async () => {
      fixture.detectChanges();

      expect(await axe(fixture.nativeElement)).toHaveNoViolations();
    },
    AXE_TIMEOUT
  );
});
