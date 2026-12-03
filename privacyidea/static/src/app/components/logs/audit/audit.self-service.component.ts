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
import { MatSuffix } from "@angular/material/form-field";
import { InfoHintComponent } from "@components/shared/info-hint/info-hint.component";
import { DatePipe, NgClass } from "@angular/common";
import { httpResource } from "@angular/common/http";
import { Component, computed, inject } from "@angular/core";
import { MatButtonModule } from "@angular/material/button";
import { MatCardModule } from "@angular/material/card";
import { MatFormField, MatHint, MatLabel } from "@angular/material/form-field";
import { MatIcon } from "@angular/material/icon";
import { MatInput } from "@angular/material/input";
import { MatPaginator } from "@angular/material/paginator";
import {
  MatCell,
  MatCellDef,
  MatColumnDef,
  MatHeaderCell,
  MatHeaderCellDef,
  MatHeaderRow,
  MatHeaderRowDef,
  MatNoDataRow,
  MatRow,
  MatRowDef,
  MatTable
} from "@angular/material/table";
import { RouterLink } from "@angular/router";
import { ClearableInputComponent } from "@components/shared/clearable-input/clearable-input.component";
import { FilterAutocompleteDirective } from "@components/shared/directives/filter-autocomplete.directive";
import { TruncationTooltipDirective } from "@components/shared/directives/truncation-tooltip.directive";
import { CopyableComponent } from "@components/shared/copyable/copyable.component";
import { FilterValueButtonComponent } from "@components/shared/filter-value-button/filter-value-button.component";
import { PaginatorCompactRangeDirective } from "@components/shared/directives/paginator-compact-range.directive";
import { PaginatorPageSizeTooltipDirective } from "@components/shared/directives/paginator-page-size-tooltip.directive";
import { ScrollEdgesDirective } from "@components/shared/directives/scroll-edges.directive";
import { TableStateComponent } from "@components/shared/table-state/table-state.component";
import { ScrollToTopDirective } from "@components/shared/directives/app-scroll-to-top.directive";
import { PiResponse } from "@app/app.component";
import { ContainerService, ContainerServiceInterface } from "@services/container/container.service";
import { Tokens, TokenService, TokenServiceInterface } from "@services/token/token.service";
import { AuditComponent } from "./audit.component";
import { FilterByLabelPipe } from "@components/shared/pipes/aria-label.pipe";

@Component({
  selector: "app-audit-self-service",
  imports: [
    FilterByLabelPipe,
    InfoHintComponent,
    MatSuffix,
    FilterAutocompleteDirective,
    MatCardModule,
    MatCell,
    MatFormField,
    MatHint,
    MatInput,
    MatPaginator,
    MatHeaderCellDef,
    MatHeaderCell,
    MatTable,
    MatCellDef,
    NgClass,
    MatHeaderRowDef,
    MatHeaderRow,
    MatRowDef,
    MatNoDataRow,
    MatRow,
    MatColumnDef,
    MatLabel,
    CopyableComponent,
    FilterValueButtonComponent,
    RouterLink,
    MatButtonModule,
    MatIcon,
    ScrollToTopDirective,
    ClearableInputComponent,
    ScrollEdgesDirective,
    DatePipe,
    TableStateComponent,
    PaginatorPageSizeTooltipDirective,
    PaginatorCompactRangeDirective,
    TruncationTooltipDirective
  ],
  templateUrl: "./audit.self-service.component.html",
  styleUrl: "./audit.component.scss"
})
export class AuditSelfServiceComponent extends AuditComponent {
  protected readonly containerService: ContainerServiceInterface = inject(ContainerService);
  protected readonly tokenService: TokenServiceInterface = inject(TokenService);

  // The audit log of a user can name tokens that do not (or no longer) belong to the user. Only the owned ones have a
  // details page, so the visible serials are looked up in the token list. A string key keeps a reload with the same
  // serials from firing the request again.
  private readonly visibleTokenSerialsKey = computed(() => {
    const serials = new Set<string>();
    for (const row of this.auditDataSource().data) {
      if (row.serial && !row.serial.includes("*") && !row.serial.includes(",")) {
        serials.add(row.serial);
      }
    }
    return [...serials].sort().join(",");
  });

  protected readonly ownAuditTokensResource = httpResource<PiResponse<Tokens>>(() => {
    const key = this.visibleTokenSerialsKey();
    if (!key) {
      return undefined;
    }
    return {
      url: this.tokenService.tokenBaseUrl,
      method: "GET" as const,
      headers: this.authService.getHeaders(),
      params: { serial: key, pagesize: key.split(",").length, page: 1 }
    };
  });

  private readonly ownAuditTokenSerials = computed<Set<string> | undefined>(() => {
    if (this.ownAuditTokensResource.error()) {
      return new Set<string>();
    }
    if (!this.ownAuditTokensResource.hasValue()) {
      return undefined;
    }
    return new Set((this.ownAuditTokensResource.value()?.result?.value?.tokens ?? []).map((token) => token.serial));
  });

  /** undefined while the ownership is not known yet. */
  protected tokenBelongsToUser(serial: string): boolean | undefined {
    const serials = this.ownAuditTokenSerials();
    return serials ? serials.has(serial) : undefined;
  }
}
