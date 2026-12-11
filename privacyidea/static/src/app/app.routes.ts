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
import { NgModule } from "@angular/core";
import { RouterModule, Routes } from "@angular/router";
import { PAGE_NAMES } from "@core/route-titles";
import { DashboardLayoutService } from "@services/dashboard/dashboard-layout.service";
import { LayoutComponent } from "./components/layout/layout.component";
import { LoginComponent } from "./components/login/login.component";
import {
  PasswordRecoveryRequestComponent
} from "./components/password-recovery/request/password-recovery-request.component";
import { PasswordRecoveryResetComponent } from "./components/password-recovery/reset/password-recovery-reset.component";
import { adminMatch, AuthGuard, loginGuard, selfServiceMatch } from "./guards/auth.guard";
import { ApiClientService } from "@services/api-client/api-client.service";
import { ApplicationService } from "@services/application/application.service";
import { AuditService } from "@services/audit/audit.service";
import { AuthenticationLogService } from "@services/authentication-log/authentication-log.service";
import { ConditionalAccessStateService } from "@services/conditional-access-state/conditional-access-state.service";
import { CaConnectorService } from "@services/ca-connector/ca-connector.service";
import { ChallengesService } from "@services/token/challenges/challenges.service";
import { ClientsService } from "@services/clients/clients.service";
import { ConditionalAccessPolicyService } from "@services/conditional-access/conditional-access-policy.service";
import { ContainerService } from "@services/container/container.service";
import { ContainerTemplateService } from "@services/container-template/container-template.service";
import { ContentService } from "@services/content/content.service";
import { DialogService } from "@services/dialog/dialog.service";
import { DocumentationService } from "@services/documentation/documentation.service";
import { EventService } from "@services/event/event.service";
import { IntegrationsService } from "@services/integrations/integrations.service";
import { MachineResolverService } from "@services/machine-resolver/machine-resolver.service";
import { MachineService } from "@services/machine/machine.service";
import { PendingChangesService } from "@services/pending-changes/pending-changes.service";
import { PeriodicTaskService } from "@services/periodic-task/periodic-task.service";
import { PolicyService } from "@services/policies/policies.service";
import { PrivacyideaServerService } from "@services/privacyidea-server/privacyidea-server.service";
import { RadiusServerService } from "@services/radius-server/radius-server.service";
import { NoRealmDialogService } from "@services/no-realm-dialog/no-realm-dialog.service";
import { RealmService } from "@services/realm/realm.service";
import { ResolverService } from "@services/resolver/resolver.service";
import { ServiceIdService } from "@services/service-id/service-id.service";
import { SmsGatewayService } from "@services/sms-gateway/sms-gateway.service";
import { SmtpService } from "@services/smtp/smtp.service";
import { SubscriptionExpiryService } from "@services/subscription/subscription-expiry.service";
import { SubscriptionService } from "@services/subscription/subscription.service";
import { SystemService } from "@services/system/system.service";
import { TableUtilsService } from "@services/table-utils/table-utils.service";
import { TokengroupService } from "@services/tokengroup/tokengroup.service";
import { TokenService } from "@services/token/token.service";
import { UiPolicyService } from "@services/ui-policy/ui-policy.service";
import { UserService } from "@services/user/user.service";

export const routes: Routes = [
  { path: "login", title: PAGE_NAMES.login, component: LoginComponent, canActivate: [loginGuard] },
  {
    path: "recover",
    title: PAGE_NAMES.passwordRecovery,
    component: PasswordRecoveryRequestComponent,
    canActivate: [loginGuard]
  },
  // The link in the recovery email opens this route: the login name with the realm in the path, the recovery code
  // in the fragment.
  { path: "reset/:user", title: PAGE_NAMES.passwordReset, component: PasswordRecoveryResetComponent },
  { path: "", redirectTo: "login", pathMatch: "full" },
  {
    path: "",
    component: LayoutComponent,
    canActivateChild: [AuthGuard],
    providers: [
      ApiClientService,
      ApplicationService,
      AuditService,
      AuthenticationLogService,
      ConditionalAccessStateService,
      CaConnectorService,
      ChallengesService,
      ClientsService,
      ConditionalAccessPolicyService,
      ContainerService,
      ContainerTemplateService,
      ContentService,
      DashboardLayoutService,
      DialogService,
      DocumentationService,
      EventService,
      IntegrationsService,
      MachineResolverService,
      MachineService,
      NoRealmDialogService,
      PendingChangesService,
      PeriodicTaskService,
      PolicyService,
      PrivacyideaServerService,
      RadiusServerService,
      RealmService,
      ResolverService,
      ServiceIdService,
      SmsGatewayService,
      SmtpService,
      SubscriptionExpiryService,
      SubscriptionService,
      SystemService,
      TableUtilsService,
      TokengroupService,
      TokenService,
      UiPolicyService,
      UserService
    ],
    children: [
      {
        path: "",
        canMatch: [adminMatch],
        loadChildren: () => import("./admin.routes").then((m) => m.routes)
      },
      {
        path: "",
        canMatch: [selfServiceMatch],
        loadChildren: () => import("./self-service.routes").then((m) => m.routes)
      }
    ]
  },
  { path: "**", redirectTo: "login" }
];

@NgModule({
  imports: [RouterModule.forRoot(routes, { useHash: false })],
  exports: [RouterModule]
})
export class AppRoutingModule {}
