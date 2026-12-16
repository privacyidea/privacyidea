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
import { NgClass, NgTemplateOutlet } from "@angular/common";
import { Component, computed } from "@angular/core";
import { MatButtonModule } from "@angular/material/button";
import { MatIconModule } from "@angular/material/icon";
import { MatProgressSpinner } from "@angular/material/progress-spinner";
import { DetailsEditRegistry } from "@components/shared/details-shared/field-editing/details-edit-registry.service";
import { DetailsCardComponent } from "@components/shared/details-shared/details-card/details-card.component";
import { DetailsDescriptionCardComponent } from "@components/shared/details-shared/details-description-card/details-description-card.component";
import { DetailsInfoCardComponent } from "@components/shared/details-shared/details-info-card/details-info-card.component";
import { DetailsHeaderComponent } from "@components/shared/details-shared/details-header/details-header.component";
import { CertificateDataComponent } from "@components/token/token-enrollment/token-enrollment-data/certificate-data/certificate-data.component";
import { ScrollToTopDirective } from "@components/shared/directives/app-scroll-to-top.directive";
import { TokenDetailsMachineComponent } from "@components/token/token-details/token-details-machine/token-details-machine.component";
import { TokenDetailsActionsComponent } from "./token-details-actions/token-details-actions.component";
import { TokenDetailsAssignmentsComponent } from "./token-details-assignments/token-details-assignments.component";
import { TokenDetailsCountersComponent } from "./token-details-counters/token-details-counters.component";
import { TokenDetailsStatusComponent } from "./token-details-status/token-details-status.component";
import { OverflowNavDirective } from "@components/shared/directives/overflow-nav/overflow-nav.directive";
import { OverflowMoreMenuComponent } from "@components/shared/overflow-more-menu/overflow-more-menu.component";
import { TokenDetailsComponent } from "./token-details.component";
import { VerifyEnrollmentComponent } from "./verify-enrollment/verify-enrollment.component";
import { DetailsNotFoundComponent } from "@components/shared/details-not-found/details-not-found.component";

@Component({
  selector: "app-token-details-self-service",
  standalone: true,
  imports: [
    DetailsNotFoundComponent,
    DetailsInfoCardComponent,
    TokenDetailsActionsComponent,
    VerifyEnrollmentComponent,
    TokenDetailsStatusComponent,
    TokenDetailsCountersComponent,
    TokenDetailsAssignmentsComponent,
    DetailsDescriptionCardComponent,
    TokenDetailsMachineComponent,
    CertificateDataComponent,
    DetailsCardComponent,
    DetailsHeaderComponent,
    MatButtonModule,
    NgClass,
    NgTemplateOutlet,
    MatIconModule,
    MatProgressSpinner,
    ScrollToTopDirective,
    OverflowNavDirective,
    OverflowMoreMenuComponent
  ],
  providers: [DetailsEditRegistry],
  templateUrl: "./token-details.self-service.component.html",
  styleUrls: ["./token-details.component.scss"]
})
export class TokenDetailsSelfServiceComponent extends TokenDetailsComponent {
  protected readonly toggleActiveAllowed = computed(() =>
    this.authService.actionAllowed(this.tokenIsActive() ? "disable" : "enable")
  );
  protected readonly hasHeaderActions = computed(
    () =>
      this.toggleActiveAllowed() ||
      this.rolloverAllowed() ||
      this.authService.actionAllowed("revoke") ||
      this.authService.actionAllowed("unassign") ||
      this.authService.actionAllowed("delete")
  );
}
