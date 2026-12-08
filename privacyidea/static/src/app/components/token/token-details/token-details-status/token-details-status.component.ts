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
import { NgClass } from "@angular/common";
import { Component, computed, inject, input } from "@angular/core";
import { MatIconButton } from "@angular/material/button";
import { MatIcon } from "@angular/material/icon";
import { MatTooltip } from "@angular/material/tooltip";
import { DetailFieldComponent } from "@components/shared/details-shared/detail-field/detail-field.component";
import { DetailFieldRowComponent } from "@components/shared/details-shared/field-editing/detail-field-row/detail-field-row.component";
import { DetailsCardComponent } from "@components/shared/details-shared/details-card/details-card.component";
import { AuthService, AuthServiceInterface } from "@services/auth/auth.service";
import { StateAnnouncerService } from "@services/state-announcer/state-announcer.service";
import { TableUtilsService, TableUtilsServiceInterface } from "@services/table-utils/table-utils.service";
import { TokenDetails, TokenService, TokenServiceInterface } from "@services/token/token.service";
import { tokenTypeLabel } from "@utils/token.utils";
import { ROLLOUT_STATE_VALUES, tokenStateLabel, valueDisplayLabel } from "@utils/value-label.utils";
import { formatTokenTimestamp } from "../token-details.constants";

@Component({
  selector: "app-token-details-status",
  standalone: true,
  imports: [
    DetailsCardComponent,
    DetailFieldComponent,
    DetailFieldRowComponent,
    NgClass,
    MatIcon,
    MatIconButton,
    MatTooltip
  ],
  templateUrl: "./token-details-status.component.html",
  styleUrl: "./token-details-status.component.scss"
})
export class TokenDetailsStatusComponent {
  protected readonly tokenService: TokenServiceInterface = inject(TokenService);
  protected readonly tableUtilsService: TableUtilsServiceInterface = inject(TableUtilsService);
  protected readonly authService: AuthServiceInterface = inject(AuthService);
  private readonly stateAnnouncer = inject(StateAnnouncerService);

  readonly tokenDetails = input.required<TokenDetails>();
  readonly isAnyEditingOrRevoked = input(false);

  protected readonly tokenIsActive = this.tokenService.tokenIsActive;
  protected readonly tokenIsRevoked = this.tokenService.tokenIsRevoked;
  protected readonly maxfail = computed(() => this.tokenDetails().maxfail);
  protected readonly toggleActiveHint = computed(() =>
    this.tableUtilsService.getTooltipForColumn("active", { active: this.tokenIsActive() })
  );
  protected readonly createdDisplay = computed(
    () => formatTokenTimestamp(this.tokenDetails().info?.["creation_date"]) ?? ""
  );
  protected readonly lastAuthDisplay = computed(
    () => formatTokenTimestamp(this.tokenDetails().info?.["last_auth"]) ?? ""
  );
  protected readonly tokenTypeDisplay = computed(() => {
    const tokenType = this.tokenDetails().tokentype;
    return tokenType ? (tokenTypeLabel(tokenType) ?? tokenType) : "";
  });
  protected readonly rolloutStateDisplay = computed(() =>
    valueDisplayLabel(this.tokenDetails().rollout_state, ROLLOUT_STATE_VALUES, { vocabulary: true })
  );
  protected readonly activeDisplay = computed(() =>
    this.tokenIsRevoked()
      ? tokenStateLabel("revoked")
      : tokenStateLabel(this.tokenIsActive() ? "active" : "deactivated")
  );

  protected str(value: unknown): string {
    return value === null || value === undefined ? "" : String(value);
  }

  protected toggleActive(): void {
    const serial = this.tokenService.tokenSerial();
    const nowActive = !this.tokenService.tokenIsActive();
    this.tokenService.toggleActive(serial, this.tokenService.tokenIsActive()).subscribe({
      next: () => {
        this.stateAnnouncer.tokenActiveChanged(serial, nowActive);
        this.tokenService.tokenDetailResource.reload();
      }
    });
  }

  protected resetFailCount(): void {
    const serial = this.tokenService.tokenSerial();
    this.tokenService.resetFailCount(serial).subscribe({
      next: () => {
        this.stateAnnouncer.failCountReset(serial);
        this.tokenService.tokenDetailResource.reload();
      }
    });
  }
}
