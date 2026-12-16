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

import { Component } from "@angular/core";
import { ComponentFixture, TestBed } from "@angular/core/testing";
import { provideRouter, RouterOutlet } from "@angular/router";
import { MatProgressBar } from "@angular/material/progress-bar";
import { DebugNoticeComponent } from "@components/layout/debug-notice/debug-notice.component";
import { PageHeadingComponent } from "@components/shared/page-heading/page-heading.component";
import { SubscriptionExpiredNoticeComponent } from "@components/layout/subscription-expired-notice/subscription-expired-notice.component";
import { NoRealmDialogService } from "@services/no-realm-dialog/no-realm-dialog.service";
import { LayoutComponent } from "@components/layout/layout.component";
import { AuthService } from "@services/auth/auth.service";
import { ContentService } from "@services/content/content.service";
import { LoadingService } from "@services/loading/loading-service";
import { MockAuthService, MockContentService } from "@testing/mock-services";
import { axe } from "@testing/axe";

@Component({ selector: "app-navigation", template: "", standalone: true })
class NavigationStubComponent {}

@Component({ selector: "app-navigation-self-service", template: "", standalone: true })
class NavigationSelfServiceStubComponent {}

@Component({ selector: "app-navigation-self-service-wizard", template: "", standalone: true })
class NavigationSelfServiceWizardStubComponent {}

class MockLoadingService {
  addListener = jest.fn();
  removeListener = jest.fn();
  isLoading = jest.fn().mockReturnValue(false);
  getLoadingGroups = jest.fn().mockReturnValue([]);
}

describe("LayoutComponent", () => {
  let component: LayoutComponent;
  let fixture: ComponentFixture<LayoutComponent>;

  beforeAll(() => {
    Object.defineProperty(window, "matchMedia", {
      writable: true,
      value: (query: string) => ({
        matches: false,
        media: query,
        onchange: null,
        addListener: jest.fn(),
        removeListener: jest.fn(),
        addEventListener: jest.fn(),
        removeEventListener: jest.fn(),
        dispatchEvent: jest.fn()
      })
    });
  });

  beforeEach(async () => {
    TestBed.resetTestingModule();
    await TestBed.configureTestingModule({
      imports: [LayoutComponent],
      providers: [
        provideRouter([]),
        { provide: AuthService, useClass: MockAuthService },
        { provide: ContentService, useClass: MockContentService },
        { provide: LoadingService, useClass: MockLoadingService },
        { provide: NoRealmDialogService, useValue: {} }
      ]
    })
      .overrideComponent(LayoutComponent, {
        set: {
          imports: [
            RouterOutlet,
            MatProgressBar,
            NavigationStubComponent,
            NavigationSelfServiceStubComponent,
            NavigationSelfServiceWizardStubComponent,
            DebugNoticeComponent,
            PageHeadingComponent,
            SubscriptionExpiredNoticeComponent
          ]
        }
      })
      .compileComponents();

    fixture = TestBed.createComponent(LayoutComponent);
    component = fixture.componentInstance;
    fixture.detectChanges();
  });

  it("should create", () => {
    expect(component).toBeTruthy();
  });

  it("should render router-outlet in the DOM", () => {
    fixture.detectChanges();

    const layoutElement = fixture.nativeElement.querySelector(".layout");
    expect(layoutElement).toBeTruthy();

    expect(layoutElement.querySelector("router-outlet")).toBeTruthy();
  });

  describe("landmarks and skip link", () => {
    let authService: MockAuthService;

    beforeEach(() => {
      authService = TestBed.inject(AuthService) as unknown as MockAuthService;
    });

    it.each(["admin", "user"] as const)("renders exactly one main around the routed content for %s", (role) => {
      authService.role.set(role);
      fixture.detectChanges();

      const mains = fixture.nativeElement.querySelectorAll("main");
      expect(mains).toHaveLength(1);
      expect(mains[0].id).toBe("main-content");
      expect(mains[0].getAttribute("tabindex")).toBe("-1");
      expect(mains[0].querySelector("router-outlet")).not.toBeNull();
      expect(mains[0].querySelector("h1.visually-hidden")).not.toBeNull();
    });

    it("keeps the navigation outside the main landmark", () => {
      authService.role.set("user");
      fixture.detectChanges();

      expect(fixture.nativeElement.querySelector("main app-navigation-self-service")).toBeNull();
      expect(fixture.nativeElement.querySelector("main app-navigation")).toBeNull();
    });

    it("places the skip link before all other content, pointing at main", () => {
      fixture.detectChanges();

      const first = fixture.nativeElement.querySelector(".layout").firstElementChild as HTMLAnchorElement;
      expect(first.classList.contains("skip-link")).toBe(true);
      expect(first.getAttribute("href")).toBe("#main-content");
      expect(first.textContent).toContain("Skip to main content");
    });

    it("moves focus to main without following the hash link when the skip link is activated", () => {
      fixture.detectChanges();
      const link = fixture.nativeElement.querySelector(".skip-link") as HTMLAnchorElement;
      const main = fixture.nativeElement.querySelector("main") as HTMLElement;
      document.body.appendChild(fixture.nativeElement);

      const event = new MouseEvent("click", { bubbles: true, cancelable: true });
      link.dispatchEvent(event);

      expect(event.defaultPrevented).toBe(true);
      expect(document.activeElement).toBe(main);
      fixture.nativeElement.remove();
    });
  });

  describe("admin content padding", () => {
    let contentService: MockContentService;

    beforeEach(() => {
      contentService = TestBed.inject(ContentService) as unknown as MockContentService;
    });

    it("should flush the content padding on the dashboard route", () => {
      contentService.onDashboard.set(true);
      fixture.detectChanges();

      expect(fixture.nativeElement.querySelector(".admin-content.admin-content-flush")).not.toBeNull();
    });

    it("should keep the content padding off the dashboard route", () => {
      contentService.onDashboard.set(false);
      fixture.detectChanges();

      expect(fixture.nativeElement.querySelector(".admin-content.admin-content-flush")).toBeNull();
    });
  });

  describe("subscription expired notice", () => {
    let authService: MockAuthService;

    beforeEach(() => {
      authService = TestBed.inject(AuthService) as unknown as MockAuthService;
      authService.authData.update((data) => ({ ...data!, subscription_status: 2 }));
    });

    it("is rendered in the admin layout", () => {
      authService.role.set("admin");
      fixture.detectChanges();

      expect(fixture.nativeElement.querySelector(".admin-layout .subscription-expired-notice")).not.toBeNull();
    });

    it("is not rendered for a self-service user", () => {
      authService.role.set("user");
      fixture.detectChanges();

      expect(fixture.nativeElement.querySelector(".subscription-expired-notice")).toBeNull();
    });
  });

  it("passes the axe accessibility checks", async () => {
    fixture.detectChanges();

    expect(await axe(fixture.nativeElement)).toHaveNoViolations();
  });
});
