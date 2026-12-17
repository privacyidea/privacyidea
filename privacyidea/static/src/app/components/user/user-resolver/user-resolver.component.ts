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
import { NgClass } from "@angular/common";
import { Component, computed, inject, linkedSignal, signal, viewChild, WritableSignal } from "@angular/core";
import { MatButtonModule } from "@angular/material/button";
import { MatFormFieldModule } from "@angular/material/form-field";
import { MatIconModule } from "@angular/material/icon";
import { MatInputModule } from "@angular/material/input";
import { MatPaginator, MatPaginatorModule } from "@angular/material/paginator";
import { MatSelectModule } from "@angular/material/select";
import { MatSort, MatSortModule } from "@angular/material/sort";
import { MatTableDataSource, MatTableModule } from "@angular/material/table";
import { MatTooltipModule } from "@angular/material/tooltip";
import { MatMenuModule } from "@angular/material/menu";
import { Router, RouterLink } from "@angular/router";
import { ROUTE_PATHS } from "@app/route_paths";
import { ClearableInputComponent } from "@components/shared/clearable-input/clearable-input.component";
import { SimpleConfirmationDialogComponent } from "@components/shared/dialog/confirmation-dialog/confirmation-dialog.component";
import { ScrollToTopDirective } from "@components/shared/directives/app-scroll-to-top.directive";
import { TableStateComponent } from "@components/shared/table-state/table-state.component";
import { TableState } from "@core/models/table_state/table-state";
import { ResolverTableActionsComponent } from "@components/user/user-resolver/resolver-table-actions/resolver-table-actions.component";
import { AuthService } from "@services/auth/auth.service";
import { DialogService, DialogServiceInterface } from "@services/dialog/dialog.service";
import { NotificationService } from "@services/notification/notification.service";
import { Resolver, ResolverService } from "@services/resolver/resolver.service";
import { TableUtilsService } from "@services/table-utils/table-utils.service";
import { RefocusAfterReloadDirective } from "@components/shared/directives/refocus-after-reload.directive";
import { FocusAfterRowRemovalDirective } from "@components/shared/directives/focus-after-row-removal.directive";
import { ScrollEdgesDirective } from "@components/shared/directives/scroll-edges.directive";
import { TooltipAriaLabelDirective } from "@components/shared/directives/tooltip-aria-label.directive";

// width: the col-width-* tier (see --column-width-* in styles.scss) each column's cell is fixed
// to, so page-table-state-size's min-width (see table-width() in table.scss) can be sized from
// the same numbers.
const columnKeysMap = [
  { key: "resolvername", label: $localize`:@@common.name:Name`, width: "xxl" },
  { key: "type", label: $localize`:@@common.type:Type`, width: "m" }
];

@Component({
  selector: "app-user-resolver",
  standalone: true,
  imports: [
    TableActionsTriggerComponent,
    TooltipAriaLabelDirective,
    RefocusAfterReloadDirective,
    FocusAfterRowRemovalDirective,
    NgClass,
    MatTableModule,
    MatPaginatorModule,
    MatSortModule,
    MatFormFieldModule,
    MatInputModule,
    MatSelectModule,
    MatIconModule,
    MatButtonModule,
    MatTooltipModule,
    ClearableInputComponent,
    ScrollToTopDirective,
    ResolverTableActionsComponent,
    TableStateComponent,
    RouterLink,
    ScrollEdgesDirective,
    MatMenuModule
  ],
  templateUrl: "./user-resolver.component.html",
  styleUrl: "./user-resolver.component.scss"
})
export class UserResolversComponent {
  protected readonly trackByResolverName = (_index: number, row: Resolver): string => row.resolvername;
  protected readonly columnKeysMap = columnKeysMap;
  readonly columnKeys: string[] = this.columnKeysMap.map((column) => column.key);

  protected readonly resolverService = inject(ResolverService);
  protected readonly tableUtilsService = inject(TableUtilsService);
  protected readonly notificationService = inject(NotificationService);
  protected readonly dialogService: DialogServiceInterface = inject(DialogService);
  protected readonly authService = inject(AuthService);
  private readonly router = inject(Router);

  paginator = viewChild(MatPaginator);
  sort = viewChild(MatSort);

  filterString = signal<string>("");

  resolversDataSource: WritableSignal<MatTableDataSource<Resolver>> = linkedSignal({
    source: () => ({
      resolvers: this.resolverService.resolvers(),
      paginator: this.paginator(),
      sort: this.sort()
    }),
    computation: (source) => {
      const dataSource = new MatTableDataSource(source.resolvers ?? []);
      dataSource.paginator = source.paginator ?? null;
      dataSource.sort = source.sort ?? null;

      dataSource.filterPredicate = (data: Resolver, filter: string) => {
        const normalizedFilter = filter.trim().toLowerCase();
        if (!normalizedFilter) {
          return true;
        }
        return (
          data.resolvername.toLowerCase().includes(normalizedFilter) ||
          data.type.toLowerCase().includes(normalizedFilter)
        );
      };

      dataSource.filter = this.filterString().trim().toLowerCase();
      return dataSource;
    }
  });

  readonly ROUTE_PATHS = ROUTE_PATHS;
  readonly tableState = new TableState({
    resource: this.resolverService.resolversResource,
    count: () => this.resolverService.resolvers().length,
    allowed: () => this.authService.actionAllowed("resolverread"),
    resetFilter: () => this.resetFilter()
  });
  readonly emptyHint = computed(() =>
    this.authService.actionAllowed("resolverwrite")
      ? $localize`:@@resolver.createAResolverToRead:Create a resolver to read users from a user store.`
      : ""
  );

  onFilterInput(value: string): void {
    this.filterString.set(value);
    const ds = this.resolversDataSource();
    ds.filter = value.trim().toLowerCase();
  }

  resetFilter(): void {
    this.filterString.set("");
    const ds = this.resolversDataSource();
    ds.filter = "";
  }

  onEditResolver(resolver: Resolver): void {
    this.router.navigate([ROUTE_PATHS.USERS_RESOLVERS_DETAILS, resolver.resolvername]);
  }

  onDeleteResolver(resolver: Resolver): void {
    this.dialogService
      .openDialog({
        component: SimpleConfirmationDialogComponent,
        data: {
          title: $localize`:@@resolver.deleteResolver:Delete Resolver`,
          items: [resolver.resolvername],
          itemType: "resolver",
          confirmAction: { label: $localize`:@@common.delete:Delete`, value: true, type: "destruct" }
        }
      })
      .afterClosed()
      .subscribe((result) => {
        if (!result) {
          return;
        }
        this.resolverService.deleteResolver(resolver.resolvername).subscribe({
          next: (res) => {
            if (res.result?.status === true && (res.result.value ?? -1) >= 0) {
              this.notificationService.success(
                $localize`:@@resolver.resolverDeleted:Resolver "${resolver.resolvername}:RESOLVER:" deleted.`
              );
              this.resolverService.resolversResource.reload?.();
            } else {
              this.notificationService.error(
                $localize`:@@resolver.resolverNotFound:Resolver "${resolver.resolvername}:RESOLVER:" not found.`
              );
            }
          },
          error: (err) => {
            const message = err.error?.result?.error?.message || err.message;
            this.notificationService.error(
              $localize`:@@resolver.failedDeleteResolver:Failed to delete resolver. ${message}:MESSAGE:`
            );
          }
        });
      });
  }
}
