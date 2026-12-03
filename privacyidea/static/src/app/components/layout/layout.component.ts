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

import { Component, computed, DOCUMENT, effect, inject, OnDestroy, OnInit, Renderer2, signal } from "@angular/core";
import { MatProgressBar } from "@angular/material/progress-bar";
import { RouterOutlet } from "@angular/router";
import { DebugNoticeComponent } from "@components/layout/debug-notice/debug-notice.component";
import { NavigationSelfServiceComponent } from "@components/layout/navigation-self-service/navigation-self-service.component";
import { NavigationSelfServiceWizardComponent } from "@components/layout/navigation-self-service/navigation-self-service.wizard.component";
import { NavigationComponent } from "@components/layout/navigation/navigation.component";
import { PageHeadingComponent } from "@components/shared/page-heading/page-heading.component";
import { SubscriptionExpiredNoticeComponent } from "@components/layout/subscription-expired-notice/subscription-expired-notice.component";
import { AuthService, AuthServiceInterface } from "@services/auth/auth.service";
import { ContentService, ContentServiceInterface } from "@services/content/content.service";
import { LoadingGroup, LoadingService, LoadingServiceInterface } from "@services/loading/loading-service";
import { NoRealmDialogService } from "@services/no-realm-dialog/no-realm-dialog.service";
import { UiPreferencesService, UiPreferencesServiceInterface } from "@services/user-settings/ui-preferences.service";

@Component({
  selector: "app-layout",
  templateUrl: "layout.component.html",
  standalone: true,
  imports: [
    RouterOutlet,
    MatProgressBar,
    NavigationComponent,
    NavigationSelfServiceComponent,
    NavigationSelfServiceWizardComponent,
    DebugNoticeComponent,
    PageHeadingComponent,
    SubscriptionExpiredNoticeComponent
  ],
  styleUrl: "./layout.component.scss"
})
export class LayoutComponent implements OnInit, OnDestroy {
  protected readonly authService: AuthServiceInterface = inject(AuthService);
  private readonly loadingService: LoadingServiceInterface = inject(LoadingService);
  private readonly uiPreferencesService: UiPreferencesServiceInterface = inject(UiPreferencesService);
  protected readonly contentService: ContentServiceInterface = inject(ContentService);
  private readonly renderer = inject(Renderer2);
  // Instantiated for its effect: it opens the dialog that points an administrator to the realm management.
  // eslint-disable-next-line @typescript-eslint/no-unused-vars
  private readonly noRealmDialog = inject(NoRealmDialogService);
  private readonly document = inject(DOCUMENT);
  showProgressBar = signal(false);
  loadingGroups = signal<LoadingGroup[]>([]);
  showLoadingUrls = this.uiPreferencesService.showLoadingUrls;
  protected readonly hasSecondaryToolbar = computed(() => this.authService.role() === "admin");

  constructor() {
    effect(() => {
      this.contentService.routeUrl();
      this.updateBodyClasses();
    });
  }

  // Moves focus to the main landmark. The hash link would otherwise be handled by the router.
  protected focusMain(event: Event): void {
    event.preventDefault();
    this.document.getElementById("main-content")?.focus();
  }

  updateBodyClasses() {
    if (this.authService.role() === "admin") {
      this.renderer.addClass(this.document.body, "admin-layout");
      this.renderer.removeClass(this.document.body, "self-service-layout");
    } else {
      this.renderer.addClass(this.document.body, "self-service-layout");
      this.renderer.removeClass(this.document.body, "admin-layout");
    }
  }

  ngOnInit(): void {
    this.loadingService.addListener("layout", () => {
      this.showProgressBar.set(this.loadingService.isLoading());
      this.loadingGroups.set(this.loadingService.getLoadingGroups());
    });
  }

  ngOnDestroy(): void {
    this.renderer.removeClass(this.document.body, "admin-layout");
    this.renderer.removeClass(this.document.body, "self-service-layout");
    this.loadingService.removeListener("layout");
  }
}
