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

import { TableActionsTriggerComponent } from "@components/shared/table-actions/table-actions-trigger.component";
import { TableAction, TableActionsComponent } from "@components/shared/table-actions/table-actions.component";
import { NgClass } from "@angular/common";
import { HttpErrorResponse } from "@angular/common/http";
import {
  Component,
  computed,
  ElementRef,
  inject,
  linkedSignal,
  OnDestroy,
  OnInit,
  signal,
  ViewChild,
  viewChild,
  WritableSignal
} from "@angular/core";
import { form, FormField } from "@angular/forms/signals";
import { MatButtonModule } from "@angular/material/button";
import { MatDialog } from "@angular/material/dialog";
import { MatIconModule } from "@angular/material/icon";
import { MatInput } from "@angular/material/input";
import { MatFormField, MatLabel, MatSelectModule } from "@angular/material/select";
import { Sort } from "@angular/material/sort";
import {
  MatCell,
  MatCellDef,
  MatColumnDef,
  MatFooterCell,
  MatFooterCellDef,
  MatFooterRow,
  MatFooterRowDef,
  MatHeaderCell,
  MatHeaderCellDef,
  MatHeaderRow,
  MatHeaderRowDef,
  MatNoDataRow,
  MatRow,
  MatRowDef,
  MatTable,
  MatTableDataSource
} from "@angular/material/table";
import { MatTooltip } from "@angular/material/tooltip";
import { MatMenu, MatMenuModule } from "@angular/material/menu";
import { RouterLink } from "@angular/router";
import { ROUTE_PATHS } from "@app/route_paths";
import { ClearableInputComponent } from "@components/shared/clearable-input/clearable-input.component";
import { CopyableComponent } from "@components/shared/copyable/copyable.component";
import { SimpleConfirmationDialogComponent } from "@components/shared/dialog/confirmation-dialog/confirmation-dialog.component";
import { ScrollEdgesDirective } from "@components/shared/directives/scroll-edges.directive";
import { ScrollToTopDirective } from "@components/shared/directives/app-scroll-to-top.directive";
import { TableStateComponent } from "@components/shared/table-state/table-state.component";
import { TableState } from "@core/models/table_state/table-state";
import { AuthService, AuthServiceInterface } from "@services/auth/auth.service";
import { ContentService, ContentServiceInterface } from "@services/content/content.service";
import { DialogService, DialogServiceInterface } from "@services/dialog/dialog.service";
import { NotificationService, NotificationServiceInterface } from "@services/notification/notification.service";
import { PendingChangesService } from "@services/pending-changes/pending-changes.service";
import {
  compareResolverPriority,
  REALM_CA_POLICY_REFERENCE_ERROR_CODE,
  REALM_CUSTOM_ATTRIBUTES_ERROR_CODE,
  RealmRow,
  Realms,
  RealmService,
  RealmServiceInterface,
  ResolverGroup
} from "@services/realm/realm.service";
import { ResolverService, ResolverServiceInterface } from "@services/resolver/resolver.service";
import { NodeInfo, SystemService, SystemServiceInterface } from "@services/system/system.service";
import { TableUtilsService, TableUtilsServiceInterface } from "@services/table-utils/table-utils.service";
import { concat, last, lastValueFrom, take } from "rxjs";
import { RealmDeleteAttributesDialogComponent } from "./realm-delete-attributes-dialog/realm-delete-attributes-dialog.component";
import { RefocusAfterReloadDirective } from "@components/shared/directives/refocus-after-reload.directive";
import { FocusAfterRowRemovalDirective } from "@components/shared/directives/focus-after-row-removal.directive";
import { TooltipAriaLabelDirective } from "@components/shared/directives/tooltip-aria-label.directive";
import { SortByLabelPipe } from "@components/shared/pipes/aria-label.pipe";
import { ERR, identifierName } from "@utils/form-rules.utils";
import { hasError, injectRevealInvalid } from "@utils/form-state.utils";

interface ResolverWithPriority {
  name: string;
  priority: number | null;
}

type NodeResolversMap = Record<string, ResolverWithPriority[]>;

/** The create and update payload of one node group: a priority is sent only when it holds a number. */
function toResolverPayload(resolvers: ResolverWithPriority[]): { name: string; priority?: number }[] {
  return resolvers.map((r) => {
    const num = Number(r.priority);
    return r.priority === null || Number.isNaN(num) ? { name: r.name } : { name: r.name, priority: num };
  });
}

const ALL_NODES_VALUE = "__all_nodes__";
const NO_NODE_ID = "";

// width: the col-width-* tier (see --column-width-* in styles.scss) each column's cell is fixed
// to. "resolvers" and "actions" have no tier: resolvers holds a per-node list that can badly
// overflow, and actions is a multi-button cell, so both stay flexible instead of forcing a fit.
const columnKeysMap = [
  { key: "name", label: $localize`:@@common.realm:Realm`, width: "m" },
  { key: "isDefault", label: $localize`:@@common.default:Default`, width: "s" },
  { key: "resolvers", label: $localize`:@@common.resolvers:Resolvers` },
  { key: "actions", label: $localize`:@@common.actions:Actions` }
];

@Component({
  selector: "app-realm-table",
  standalone: true,
  imports: [
    RouterLink,
    TableActionsComponent,
    TableActionsTriggerComponent,
    SortByLabelPipe,
    TooltipAriaLabelDirective,
    RefocusAfterReloadDirective,
    FocusAfterRowRemovalDirective,
    ClearableInputComponent,
    CopyableComponent,
    FormField,
    MatButtonModule,
    MatCell,
    MatCellDef,
    MatColumnDef,
    MatFooterCell,
    MatFooterCellDef,
    MatFooterRow,
    MatFooterRowDef,
    MatFormField,
    MatHeaderCell,
    MatHeaderCellDef,
    MatHeaderRow,
    MatHeaderRowDef,
    MatIconModule,
    MatInput,
    MatLabel,
    MatNoDataRow,
    MatRow,
    MatRowDef,
    MatSelectModule,
    MatTable,
    MatTooltip,
    NgClass,
    ScrollToTopDirective,
    ScrollEdgesDirective,
    TableStateComponent,
    MatMenuModule
  ],
  templateUrl: "./realm-table.component.html",
  styleUrl: "./realm-table.component.scss"
})
export class RealmTableComponent implements OnDestroy, OnInit {
  protected readonly trackByRealmName = (_index: number, row: RealmRow): string => row.name;
  protected readonly unsortableColumnKeys = ["actions", "resolvers"];
  protected readonly ROUTE_PATHS = ROUTE_PATHS;
  // Services
  protected readonly authService: AuthServiceInterface = inject(AuthService);
  protected readonly contentService: ContentServiceInterface = inject(ContentService);
  protected readonly dialog = inject(MatDialog);
  protected readonly dialogService: DialogServiceInterface = inject(DialogService);
  protected readonly realmService: RealmServiceInterface = inject(RealmService);
  protected readonly resolverService: ResolverServiceInterface = inject(ResolverService);
  protected readonly systemService: SystemServiceInterface = inject(SystemService);
  protected readonly tableUtilsService: TableUtilsServiceInterface = inject(TableUtilsService);
  private readonly _notificationService: NotificationServiceInterface = inject(NotificationService);
  private readonly pendingChangesService = inject(PendingChangesService);
  private readonly revealInvalid = injectRevealInvalid({
    warning: $localize`:@@token.pleaseFillAll:Please fill in all required fields or correct invalid entries.`
  });
  // Table Config
  protected readonly columnKeysMap = columnKeysMap;
  readonly columnKeys: string[] = this.columnKeysMap.map((column) => column.key);
  // View Children
  @ViewChild("filterHTMLInputElement", { static: false }) filterInput!: ElementRef<HTMLInputElement>;
  // Table State Signals
  selectedNode = signal<string>(ALL_NODES_VALUE);
  private readonly nodeMenu = viewChild.required<MatMenu>("nodeMenu");

  /** The node select is projected into the toolbar; the menu reaches the same choice through a submenu. */
  protected readonly toolbarActions = computed<TableAction[]>(() => [
    {
      id: "node",
      label: $localize`:@@realm.node:Node`,
      tone: "secondary",
      width: "m",
      icon: "dns",
      placement: "menu",
      submenu: this.nodeMenu()
    }
  ]);

  filterString = signal<string>("");
  sort = signal({ active: "name", direction: "asc" } as Sort);

  // Create Form State
  newRealmName = signal<string>("");
  newRealmNodeResolvers = signal<NodeResolversMap>({});
  isCreatingRealm = signal<boolean>(false);
  protected readonly ERR = ERR;
  protected readonly hasError = hasError;
  readonly newRealmForm = form(this.newRealmName, (name) => identifierName(name));

  // Edit Form State
  editingRealmName = signal<string | null>(null);
  editOriginalNodeResolvers = signal<NodeResolversMap>({});
  editNodeResolvers = signal<NodeResolversMap>({});
  isSavingEditedRealm = signal<boolean>(false);

  // Computeds
  nodeOptions = computed(() => {
    const nodes = this.systemService.nodes();
    return [
      { label: $localize`:@@realm.allNodes:All nodes`, value: ALL_NODES_VALUE },
      ...nodes.map((n: NodeInfo) => ({
        label: n.name,
        value: n.uuid
      }))
    ];
  });

  allNodeGroups = computed(() => {
    const nodes = this.systemService.nodes();
    return [
      { id: NO_NODE_ID, label: $localize`:@@realm.allNodes:All nodes` },
      ...nodes.map((n: NodeInfo) => ({
        label: n.name,
        id: n.uuid
      }))
    ];
  });

  resolverOptions = computed(() => {
    const resolvers = this.resolverService.resolvers();
    return resolvers.map((resolver) => ({
      name: resolver.resolvername,
      type: resolver.type
    }));
  });

  realmRows = computed<RealmRow[]>(() => {
    if (!this.realmService.realmResource.hasValue()) return [];
    const realmResource = this.realmService.realmResource.value();
    const realms: Realms | undefined = realmResource?.result?.value as Realms | undefined;
    if (!realms) return [];

    const nodes = this.systemService.nodes();
    const selectedNodeUuid = this.selectedNode();

    return Object.entries(realms).flatMap(([realmName, realm]) => {
      const resolvers = [...(realm.resolver ?? [])].sort(compareResolverPriority);

      if (selectedNodeUuid !== ALL_NODES_VALUE) {
        const matchesNode = resolvers.some((r: { node: string }) => r.node === selectedNodeUuid);
        if (!matchesNode) return [];
      }

      const groupsMap = new Map<string, ResolverGroup>();

      for (const r of resolvers) {
        const nodeKey = r.node || "__no_node__";

        if (!groupsMap.has(nodeKey)) {
          let nodeLabel: string;
          if (!r.node) {
            nodeLabel = $localize`:@@realm.allNodes:All nodes`;
          } else {
            const nodeInfo = nodes.find((n) => n.uuid === r.node || n.name === r.node);
            nodeLabel = nodeInfo?.name ?? r.node;
          }

          groupsMap.set(nodeKey, {
            nodeId: r.node ?? "",
            nodeLabel,
            resolvers: []
          });
        }

        groupsMap.get(nodeKey)!.resolvers.push({
          name: r.name,
          type: r.type,
          priority: r.priority
        });
      }

      const resolverGroups = Array.from(groupsMap.values());
      const resolversText = resolverGroups
        .flatMap((g) => g.resolvers.map((rr) => `${rr.name} ${rr.type} ${g.nodeLabel} ${rr.priority ?? ""}`))
        .join(" ");

      return [
        {
          name: realmName,
          isDefault: realm.default,
          resolverGroups,
          resolversText
        } as RealmRow
      ];
    });
  });

  realmsDataSource: WritableSignal<MatTableDataSource<RealmRow>> = linkedSignal({
    source: () => ({
      rows: this.realmRows(),
      sort: this.sort()
    }),
    computation: (src) => {
      const sortedRows = this._clientsideSortRealmData([...(src.rows ?? [])], this.sort());
      const dataSource = new MatTableDataSource(sortedRows);

      dataSource.filterPredicate = (data: RealmRow, filter: string) => {
        const normalizedFilter = filter.trim().toLowerCase();
        if (!normalizedFilter) return true;
        return (
          (data.name ?? "").toLowerCase().includes(normalizedFilter) ||
          (data.resolversText ?? "").toLowerCase().includes(normalizedFilter)
        );
      };

      dataSource.filter = this.filterString().trim().toLowerCase();
      return dataSource;
    }
  });

  readonly tableState = new TableState({
    resource: this.realmService.realmResource,
    count: () => this.realmService.realmOptions().length,
    resetFilter: () => this.resetFilter()
  });

  ngOnInit(): void {
    this.pendingChangesService.registerHasChanges(
      () =>
        this.newRealmName() !== "" ||
        Object.keys(this.newRealmNodeResolvers()).length > 0 ||
        (this.editingRealmName() !== null &&
          JSON.stringify(this.editNodeResolvers()) !== JSON.stringify(this.editOriginalNodeResolvers()))
    );
    this.pendingChangesService.registerValidChanges(() => this.canSubmitNewRealm());
    this.pendingChangesService.registerSave(() => this.onCreateRealm());
  }

  // --- Filter Handlers ---
  onFilterInput(value: string): void {
    const trimmed = (value ?? "").trim();
    this.filterString.set(trimmed);
    this.realmsDataSource().filter = trimmed.toLowerCase();
  }

  resetFilter(): void {
    this.filterString.set("");
    this.realmsDataSource().filter = "";
    if (this.filterInput?.nativeElement) {
      this.filterInput.nativeElement.value = "";
    }
  }

  // --- Create Handlers ---
  canSubmitNewRealm(): boolean {
    return this.newRealmForm().valid() && !this.isCreatingRealm();
  }

  resetCreateForm(): void {
    this.newRealmName.set("");
    this.newRealmForm().reset();
    this.newRealmNodeResolvers.set({});
  }

  getCreateNodeResolvers(nodeId: string): ResolverWithPriority[] {
    return this.newRealmNodeResolvers()[nodeId] ?? [];
  }

  getCreateNodeResolverNames(groupId: string): string[] {
    return this.getCreateNodeResolvers(groupId).map((res) => res.name);
  }

  onNewRealmNodeResolversChange(nodeId: string, values: string[]): void {
    const current = { ...this.newRealmNodeResolvers() };
    const existing = current[nodeId] ?? [];
    const updated: ResolverWithPriority[] = values.map((name) => {
      const found = existing.find((r) => r.name === name);
      return { name, priority: found?.priority ?? null };
    });
    current[nodeId] = updated;
    this.newRealmNodeResolvers.set(current);
  }

  setNewRealmResolverPriority(args: { nodeId: string; resolverName: string; priority?: string }): void {
    const { nodeId, resolverName, priority } = args;
    const current = { ...this.newRealmNodeResolvers() };
    const list = current[nodeId] ?? [];
    const entry = list.find((r) => r.name === resolverName);

    const num = Number(priority);
    let value: number | null;

    if (priority === "" || Number.isNaN(num)) {
      value = null;
    } else {
      value = Math.min(999, Math.max(1, num));
    }

    if (entry) {
      entry.priority = value;
    } else {
      list.push({ name: resolverName, priority: value });
    }

    current[nodeId] = [...list];
    this.newRealmNodeResolvers.set(current);
  }

  async onCreateRealm(): Promise<boolean> {
    if (this.isCreatingRealm()) return false;
    if (!this.newRealmForm().valid()) {
      this.revealInvalid(this.newRealmForm);
      return false;
    }

    this.isCreatingRealm.set(true);
    const realmName = this.newRealmName();
    const nodeResolvers = this.newRealmNodeResolvers();

    const hasGlobalGroup = Object.prototype.hasOwnProperty.call(nodeResolvers, NO_NODE_ID);
    const nodeEntries = Object.entries(nodeResolvers).filter(
      ([nodeId, resolvers]) => nodeId !== NO_NODE_ID && resolvers && resolvers.length > 0
    );

    const requests = [];

    if (hasGlobalGroup) {
      const payload = toResolverPayload(nodeResolvers[NO_NODE_ID] ?? []);
      requests.push(this.realmService.createRealm(realmName, NO_NODE_ID, payload));
    } else if (nodeEntries.length === 0) {
      requests.push(this.realmService.createRealm(realmName, NO_NODE_ID, []));
    }

    nodeEntries.forEach(([nodeId, resolvers]) => {
      const payload = toResolverPayload(resolvers ?? []);
      requests.push(this.realmService.createRealm(realmName, nodeId, payload));
    });

    try {
      await lastValueFrom(concat(...requests).pipe(last()));
      this._notificationService.success($localize`:@@realm.realmCreated:Realm created.`);
      this.resetCreateForm();
      this.realmService.realmResource.reload?.();
      return true;
    } catch (err) {
      const httpErr = err as HttpErrorResponse;
      const message = httpErr.error?.result?.error?.message || httpErr.message;
      this._notificationService.error(
        $localize`:@@realm.failedCreateRealm:Failed to create realm. ${message}:MESSAGE:`
      );
      return false;
    } finally {
      this.isCreatingRealm.set(false);
    }
  }

  // --- Edit Handlers ---
  canSaveEditedRealm(row: RealmRow): boolean {
    return this.editingRealmName() === row.name && !this.isSavingEditedRealm();
  }

  startEditRealm(row: RealmRow): void {
    if (!row?.name) return;

    const map: NodeResolversMap = {};
    row.resolverGroups.forEach((g) => {
      const key = g.nodeId ?? NO_NODE_ID;
      map[key] = g.resolvers.map((r) => ({
        name: r.name,
        priority: r.priority ?? null
      }));
    });

    const original: NodeResolversMap = {};
    const editable: NodeResolversMap = {};
    Object.entries(map).forEach(([nodeId, list]) => {
      original[nodeId] = list.map((r) => ({ ...r }));
      editable[nodeId] = list.map((r) => ({ ...r }));
    });

    this.editOriginalNodeResolvers.set(original);
    this.editNodeResolvers.set(editable);
    this.editingRealmName.set(row.name);
  }

  cancelEditRealm(): void {
    this.editingRealmName.set(null);
    this.editOriginalNodeResolvers.set({});
    this.editNodeResolvers.set({});
    this.isSavingEditedRealm.set(false);
  }

  getEditNodeResolvers(nodeId: string): ResolverWithPriority[] {
    return this.editNodeResolvers()[nodeId] ?? [];
  }

  getEditNodeResolverNames(nodeId: string): string[] {
    return this.getEditNodeResolvers(nodeId).map((r) => r.name);
  }

  onEditNodeResolversChange(nodeId: string, values: string[]): void {
    const current = this.editNodeResolvers();
    const prevList = current[nodeId] ?? [];

    const updated: ResolverWithPriority[] = values.map((name) => {
      const existing = prevList.find((r) => r.name === name);
      return { name, priority: existing?.priority ?? null };
    });

    this.editNodeResolvers.set({ ...current, [nodeId]: updated });
  }

  setEditResolverPriority(nodeId: string, resolverName: string, priority: string | null | undefined): void {
    const current = this.editNodeResolvers();
    const list = [...(current[nodeId] ?? [])];
    const entry = list.find((r) => r.name === resolverName);

    if (!entry) return;

    const num = Number(priority);
    entry.priority = priority === null || priority === "" || Number.isNaN(num) ? null : Math.min(999, Math.max(1, num));

    this.editNodeResolvers.set({ ...current, [nodeId]: list });
  }

  saveEditedRealm(row: RealmRow): void {
    if (!this.canSaveEditedRealm(row)) return;

    this.isSavingEditedRealm.set(true);
    const realmName = row.name;
    const current = this.editNodeResolvers();

    const hasGlobalGroup = Object.prototype.hasOwnProperty.call(current, NO_NODE_ID);
    const nodeEntries = Object.entries(current).filter(([nodeId]) => nodeId !== NO_NODE_ID);

    if (!hasGlobalGroup && nodeEntries.length === 0) {
      this._notificationService.warning($localize`:@@realm.noResolversConfigured:No resolvers configured.`, {
        persistent: false
      });
      this.isSavingEditedRealm.set(false);
      return;
    }

    const requests = [];

    if (hasGlobalGroup) {
      const payload = toResolverPayload(current[NO_NODE_ID] ?? []);
      requests.push(this.realmService.createRealm(realmName, NO_NODE_ID, payload));
    }

    nodeEntries.forEach(([nodeId, list]) => {
      const payload = toResolverPayload(list ?? []);
      requests.push(this.realmService.createRealm(realmName, nodeId, payload));
    });

    concat(...requests)
      .pipe(last())
      .subscribe({
        next: () => {
          this._notificationService.success($localize`:@@realm.realmUpdated:Realm "${realmName}:REALM:" updated.`);
          this.cancelEditRealm();
          this.realmService.realmResource.reload?.();
        },
        error: (err: HttpErrorResponse) => {
          const message = err.error?.result?.error?.message || err.message;
          this._notificationService.error(
            $localize`:@@realm.failedUpdateRealm:Failed to update realm. ${message}:MESSAGE:`
          );
        }
      })
      .add(() => this.isSavingEditedRealm.set(false));
  }

  // --- Row Action Handlers ---
  onDeleteRealm(row: RealmRow): void {
    if (!row?.name) return;
    // Custom user attributes and conditional-access policy references, if any, surface as a
    // second confirmation from the DELETE call itself (see _deleteRealm's 908/909 handling) -
    // no upfront pre-check needed, and the DELETE call is authoritative regardless.
    this._confirmPlainDelete(row.name);
  }

  private _confirmPlainDelete(realmName: string): void {
    this.dialogService
      .openDialog({
        component: SimpleConfirmationDialogComponent,
        data: {
          title: $localize`:@@realm.deleteRealm:Delete Realm`,
          items: [realmName],
          itemType: "realm",
          confirmAction: { label: $localize`:@@common.delete:Delete`, value: true, type: "destruct" }
        }
      })
      .afterClosed()
      .subscribe({
        next: (result) => {
          if (!result) return;
          this._deleteRealm(realmName);
        }
      });
  }

  onSetDefaultRealm(row: RealmRow): void {
    if (!row?.name) return;

    this.realmService
      .setDefaultRealm(row.name)
      .pipe(take(1))
      .subscribe({
        next: () => {
          this._notificationService.success(
            $localize`:@@realm.realmSetAsDefault:Realm "${row.name}:NAME:" set as default.`
          );
          this.realmService.realmResource.reload?.();
          this.realmService.defaultRealmResource.reload?.();
        },
        error: (err: HttpErrorResponse) => {
          const message = err.error?.result?.error?.message || err.message;
          this._notificationService.error(
            $localize`:@@realm.failedSetDefault:Failed to set default realm. ${message}:MESSAGE:`
          );
        }
      });
  }

  ngOnDestroy(): void {
    this.pendingChangesService.clearAllRegistrations();
  }

  // --- Private Helpers ---
  private _deleteRealm(realmName: string, deleteCustomAttributes = false, confirmCaPolicies = false): void {
    this.realmService.deleteRealm(realmName, deleteCustomAttributes, confirmCaPolicies).subscribe({
      next: () => {
        this._notificationService.success($localize`:@@realm.realmDeleted:Realm "${realmName}:REALM:" deleted.`);
        this.realmService.realmResource.reload?.();
      },
      error: (err: HttpErrorResponse) => {
        const error = err.error?.result?.error;
        // The realm's warnings may have changed since onDeleteRealm fetched them (e.g. a CA
        // policy was saved in another tab in the meantime), so these codes can still come back
        // here even though the single upfront dialog already asked for confirmation once.
        if (!deleteCustomAttributes && error?.code === REALM_CUSTOM_ATTRIBUTES_ERROR_CODE) {
          this._confirmDeleteRealmWarning(realmName, error.message, () =>
            this._deleteRealm(realmName, true, confirmCaPolicies)
          );
          return;
        }
        if (!confirmCaPolicies && error?.code === REALM_CA_POLICY_REFERENCE_ERROR_CODE) {
          this._confirmDeleteRealmWarning(realmName, error.message, () =>
            this._deleteRealm(realmName, deleteCustomAttributes, true)
          );
          return;
        }
        const message = error?.message || err.message;
        this._notificationService.error(
          $localize`:@@realm.failedDeleteRealm:Failed to delete realm. ${message}:MESSAGE:`
        );
      }
    });
  }

  private _confirmDeleteRealmWarning(realmName: string, message: string, onConfirm: () => void): void {
    this.dialogService
      .openDialog({
        component: RealmDeleteAttributesDialogComponent,
        data: { realmName, message }
      })
      .afterClosed()
      .subscribe({
        next: (confirmed) => {
          if (!confirmed) return;
          onConfirm();
        }
      });
  }

  private _clientsideSortRealmData(data: RealmRow[], s: Sort): RealmRow[] {
    if (!s.direction) return data;
    const dir = s.direction === "desc" ? -1 : 1;
    const key = s.active as keyof RealmRow;

    return data.sort((a: RealmRow, b: RealmRow) => {
      let va: number | string;
      let vb: number | string;
      if (key === "isDefault") {
        va = a.isDefault ? 1 : 0;
        vb = b.isDefault ? 1 : 0;
      } else if (key === "name") {
        va = (a.name ?? "").toString().toLowerCase();
        vb = (b.name ?? "").toString().toLowerCase();
      } else {
        va = (a?.[key] ?? "").toString().toLowerCase();
        vb = (b?.[key] ?? "").toString().toLowerCase();
      }
      if (va < vb) return -1 * dir;
      if (va > vb) return 1 * dir;
      return 0;
    });
  }
}
