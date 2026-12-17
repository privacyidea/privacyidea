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
import { Component } from "@angular/core";
import { provideHttpClientTesting } from "@angular/common/http/testing";
import { provideLocationMocks } from "@angular/common/testing";
import { ComponentFixture, TestBed } from "@angular/core/testing";
import { MatSnackBar } from "@angular/material/snack-bar";
import { provideRouter } from "@angular/router";
import { ROUTE_PATHS } from "@app/route_paths";
import { NavItem, NavigationComponent } from "@components/layout/navigation/navigation.component";
import { UserUtilsPanelComponent } from "@components/layout/user-utils-panel/user-utils-panel.component";
import { WidgetPaletteComponent } from "@components/dashboard/widget-palette/widget-palette.component";
import { AuthService } from "@services/auth/auth.service";
import { ConfigService } from "@services/config/config.service";
import { ContentService } from "@services/content/content.service";
import { DashboardLayoutService } from "@services/dashboard/dashboard-layout.service";
import { PendingChangesService } from "@services/pending-changes/pending-changes.service";
import { NotificationService } from "@services/notification/notification.service";
import { SessionTimerService } from "@services/session-timer/session-timer.service";
import { UserService } from "@services/user/user.service";
import { VersioningService } from "@services/version/version.service";
import { MockConfigService } from "@testing/mock-services/mock-config-service";
import {
  MockContentService,
  MockDocumentationService,
  MockLocalService,
  MockNotificationService,
  MockPeriodicTaskService,
  MockRealmService,
  MockSessionTimerService,
  MockSystemService,
  MockUserService
} from "@testing/mock-services";
import { MockAuthService } from "@testing/mock-services/mock-auth-service";
import { RealmService } from "@services/realm/realm.service";
import { DocumentationService } from "@services/documentation/documentation.service";
import { PeriodicTaskService } from "@services/periodic-task/periodic-task.service";
import { MockEventService } from "@testing/mock-services/mock-event-service";
import { EventService } from "@services/event/event.service";
import { SystemService } from "@services/system/system.service";
import { UserSettingsService } from "@services/user-settings/user-settings.service";
import { MockUserSettingsService } from "@testing/mock-services/mock-user-settings-service";
import { axe } from "@testing/axe";
import { grantRights } from "@testing/toolbar-actions";

interface NavigationComponentPrivate {
  getFilteredNavItems: () => NavItem[];
  calculateVisibleItems: (navEl: HTMLElement) => void;
  itemWidths: Map<string, number>;
  moreButtonWidth: number;
}

// The navigation's own children, which bring services of their own, stand in empty so its template renders alone.
@Component({ selector: "app-user-utils-panel", template: "" })
class StubUserUtilsPanelComponent {}

@Component({ selector: "app-widget-palette", template: "" })
class StubWidgetPaletteComponent {}

const navigationProviders = () => [
  DashboardLayoutService,
  provideRouter([]),
  provideLocationMocks(),
  provideHttpClient(),
  provideHttpClientTesting(),
  { provide: UserService, useClass: MockUserService },
  { provide: ContentService, useClass: MockContentService },
  { provide: AuthService, useClass: MockAuthService },
  { provide: SessionTimerService, useClass: MockSessionTimerService },
  { provide: NotificationService, useClass: MockNotificationService },
  { provide: ConfigService, useClass: MockConfigService },
  { provide: MatSnackBar, useValue: { open: jest.fn() } },
  { provide: RealmService, useClass: MockRealmService },
  { provide: DocumentationService, useClass: MockDocumentationService },
  { provide: PeriodicTaskService, useClass: MockPeriodicTaskService },
  { provide: EventService, useClass: MockEventService },
  { provide: SystemService, UseClass: MockSystemService },
  { provide: UserSettingsService, useClass: MockUserSettingsService },
  PendingChangesService,
  MockLocalService
];

describe("NavigationComponent (async, no RouterTestingModule, no MatSnackBar)", () => {
  let component: NavigationComponent;
  let fixture: ComponentFixture<NavigationComponent>;

  beforeAll(async () => {
    Object.defineProperty(window, "matchMedia", {
      writable: true,
      value: (q: string) => ({
        matches: false,
        media: q,
        onchange: null,
        addListener: jest.fn(),
        removeListener: jest.fn(),
        addEventListener: jest.fn(),
        removeEventListener: jest.fn(),
        dispatchEvent: jest.fn()
      })
    });
  });

  afterAll(() => {
    (console.error as jest.Mock)?.mockRestore?.();
  });

  beforeEach(async () => {
    await TestBed.configureTestingModule({
      imports: [NavigationComponent],
      providers: navigationProviders()
    })
      .overrideComponent(NavigationComponent, { set: { template: "" } })
      .compileComponents();

    fixture = TestBed.createComponent(NavigationComponent);
    component = fixture.componentInstance;
    fixture.detectChanges();
  });

  it("should create", () => {
    expect(component).toBeTruthy();
  });

  describe("with its template", () => {
    beforeEach(async () => {
      TestBed.resetTestingModule();
      await TestBed.configureTestingModule({
        imports: [NavigationComponent],
        providers: navigationProviders()
      })
        .overrideComponent(NavigationComponent, {
          remove: { imports: [UserUtilsPanelComponent, WidgetPaletteComponent] },
          add: { imports: [StubUserUtilsPanelComponent, StubWidgetPaletteComponent] }
        })
        .compileComponents();
      fixture = TestBed.createComponent(NavigationComponent);
    });

    it("marks the current sub-navigation page, and only that one, with aria-current", () => {
      grantRights(["getchallenges"]);
      (TestBed.inject(ContentService) as unknown as MockContentService).routeUrl.set(ROUTE_PATHS.TOKENS_CHALLENGES);
      fixture.detectChanges();

      const current = Array.from<HTMLElement>(fixture.nativeElement.querySelectorAll('[aria-current="page"]'));
      expect(current).toHaveLength(1);
      expect(current[0].getAttribute("href")).toBe(ROUTE_PATHS.TOKENS_CHALLENGES);
    });
  });

  describe("openSupport", () => {
    let openSpy: jest.SpyInstance;

    beforeEach(() => {
      openSpy = jest.spyOn(window, "open").mockImplementation(() => null);
    });

    afterEach(() => openSpy.mockRestore());

    it("opens the support mail of the subscription when the server sends one", () => {
      const authService = TestBed.inject(AuthService) as unknown as MockAuthService;
      authService.authData.update((data) => ({ ...data!, supportmail: "mailto:support@vendor.example?subject=Help" }));

      component.openSupport();

      expect(openSpy).toHaveBeenCalledWith("mailto:support@vendor.example?subject=Help", "_self");
    });

    it("opens the support page without a support mail", () => {
      component.openSupport();

      expect(openSpy).toHaveBeenCalledWith("https://netknights.it/support_link_admin", "_blank");
    });
  });

  it("should move the active item from overflow to visible list", () => {
    const contentService = TestBed.inject(ContentService) as unknown as MockContentService;
    const authService = TestBed.inject(AuthService) as unknown as MockAuthService;
    (authService.actionAllowed as jest.Mock).mockReturnValue(true);

    // Set active section to "logs" (index 6 in primaryNavItems)
    contentService.routeUrl.set(ROUTE_PATHS.AUDIT);

    // Set visible count to 3
    component.visibleNavCount.set(3);

    const visible = component.visibleNavItems;
    const overflow = component.overflowNavItems;

    // Total filtered items = 9 (assuming all are allowed in MockAuthService)
    // Audit is at index 6. 6 >= 3 is true.
    // Visible should be [items[0], items[1], items[6]]
    expect(visible.length).toBe(3);
    expect(visible[2].section).toBe("logs");

    // Overflow should contain items that were displaced or were already there
    // (policies, subscription, external, config)
    expect(overflow.length).toBe(4);
    expect(overflow.some((item) => item.section === "logs")).toBe(false);
    expect(overflow[0].section).toBe("policies");
  });

  it("should return false for isOverflowSectionActive when the active item is moved to visible list", () => {
    const contentService = TestBed.inject(ContentService) as unknown as MockContentService;
    const authService = TestBed.inject(AuthService) as unknown as MockAuthService;
    (authService.actionAllowed as jest.Mock).mockReturnValue(true);

    contentService.routeUrl.set(ROUTE_PATHS.AUDIT);
    component.visibleNavCount.set(3);

    expect(component.isOverflowSectionActive()).toBe(false);
  });

  it("should account for padding and gap when calculating visible items", () => {
    const navEl = document.createElement("div");
    Object.defineProperty(navEl, "clientWidth", { value: 300, configurable: true });

    const item1 = document.createElement("div");
    item1.className = "nav-item";
    item1.setAttribute("data-section", "token");
    Object.defineProperty(item1, "offsetWidth", { value: 100, configurable: true });

    const item2 = document.createElement("div");
    item2.className = "nav-item";
    item2.setAttribute("data-section", "container");
    Object.defineProperty(item2, "offsetWidth", { value: 100, configurable: true });

    // Mock the "more" button to avoid using the large default fallback (180)
    const moreBtn = document.createElement("div");
    moreBtn.className = "nav-item";
    const moreBtnInner = document.createElement("button");
    moreBtnInner.className = "more-button";
    moreBtn.appendChild(moreBtnInner);
    Object.defineProperty(moreBtn, "offsetWidth", { value: 50, configurable: true });
    navEl.appendChild(moreBtn);

    navEl.appendChild(item1);
    navEl.appendChild(item2);

    const componentPrivate = component as unknown as NavigationComponentPrivate;
    jest
      .spyOn(componentPrivate, "getFilteredNavItems")
      .mockReturnValue([{ section: "token" }, { section: "container" }] as NavItem[]);

    componentPrivate.calculateVisibleItems(navEl);

    expect(component.visibleNavCount()).toBe(2);

    // Shrink navWidth - should trigger overflow
    // To fit 1 item (100px) with more button (50px) and safety buffer (30px), we need at least 180px.
    Object.defineProperty(navEl, "clientWidth", { value: 200, configurable: true });
    componentPrivate.calculateVisibleItems(navEl);
    // item1(100) fits in availableWidth (200 - 50 - 30 = 120).
    expect(component.visibleNavCount()).toBe(1);
  });

  it("should grow visibleNavCount when space becomes available using stored widths", () => {
    const navEl = document.createElement("div");
    Object.defineProperty(navEl, "clientWidth", { value: 300, configurable: true });

    const item1 = document.createElement("div");
    item1.className = "nav-item";
    item1.setAttribute("data-section", "token");
    Object.defineProperty(item1, "offsetWidth", { value: 100, configurable: true });

    const item2 = document.createElement("div");
    item2.className = "nav-item";
    item2.setAttribute("data-section", "container");
    Object.defineProperty(item2, "offsetWidth", { value: 100, configurable: true });

    navEl.appendChild(item1);
    navEl.appendChild(item2);

    const componentPrivate = component as unknown as NavigationComponentPrivate;
    jest
      .spyOn(componentPrivate, "getFilteredNavItems")
      .mockReturnValue([{ section: "token" }, { section: "container" }] as NavItem[]);

    // Initial calculation to store widths
    componentPrivate.calculateVisibleItems(navEl);
    expect(component.visibleNavCount()).toBe(2);

    // Remove item2 from DOM (simulating Angular removing it from visible items)
    navEl.removeChild(item2);

    // Grow container
    Object.defineProperty(navEl, "clientWidth", { value: 500, configurable: true });
    componentPrivate.calculateVisibleItems(navEl);

    // Should still calculate 2 visible items because it remembers the width of 'container'
    expect(component.visibleNavCount()).toBe(2);
  });

  describe("overflow stability (no flip-flop)", () => {
    const sections = ["a", "b", "c", "d", "e", "f", "g", "h"];
    let priv: NavigationComponentPrivate;

    const navWithWidth = (width: number): HTMLElement => {
      const navEl = document.createElement("div");
      Object.defineProperty(navEl, "clientWidth", { value: width, configurable: true });
      return navEl;
    };

    beforeEach(() => {
      priv = component as unknown as NavigationComponentPrivate;
      jest.spyOn(priv, "getFilteredNavItems").mockReturnValue(sections.map((section) => ({ section }) as NavItem));
      priv.itemWidths = new Map(sections.map((section) => [section, 100]));
      priv.moreButtonWidth = 110;
      component.visibleNavCount.set(sections.length);
    });

    const run = (width: number): number => {
      priv.calculateVisibleItems(navWithWidth(width));
      return component.visibleNavCount();
    };

    it("is idempotent at every container width", () => {
      for (let width = 0; width <= 1000; width++) {
        const first = run(width);
        for (let i = 0; i < 3; i++) {
          expect(run(width)).toBe(first);
        }
      }
    });

    it("never grows while shrinking and never shrinks while growing", () => {
      let previous = run(1000);
      for (let width = 1000; width >= 0; width--) {
        const count = run(width);
        expect(count).toBeLessThanOrEqual(previous);
        previous = count;
      }
      for (let width = 0; width <= 1000; width++) {
        const count = run(width);
        expect(count).toBeGreaterThanOrEqual(previous);
        previous = count;
      }
    });

    it("needs more room to unfold an item than to fold it", () => {
      const foldWidth = new Map<number, number>();
      let previous = run(1000);
      for (let width = 1000; width >= 0; width--) {
        const count = run(width);
        if (count < previous) foldWidth.set(count, width);
        previous = count;
      }
      for (let width = 0; width <= 1000; width++) {
        const count = run(width);
        if (count > previous) {
          // Items 1..count are shown from here on; folding back to count - 1 happened at foldWidth.
          expect(width).toBeGreaterThanOrEqual((foldWidth.get(previous) ?? -1) + 16);
        }
        previous = count;
      }
    });

    it("does not flip-flop when the width jitters around a fold threshold", () => {
      let width = 1000;
      while (run(width) === sections.length) width--;
      const counts = new Set<number>();
      for (let i = 0; i < 20; i++) {
        counts.add(run(width + (i % 2) * 6));
      }
      expect(counts.size).toBe(1);
    });

    it("gives the same result whether or not the More button is rendered", () => {
      const withMore = navWithWidth(500);
      const moreItem = document.createElement("div");
      moreItem.className = "nav-item";
      const moreBtn = document.createElement("button");
      moreBtn.className = "more-button";
      moreItem.appendChild(moreBtn);
      Object.defineProperty(moreItem, "offsetWidth", { value: 110, configurable: true });
      withMore.appendChild(moreItem);

      priv.calculateVisibleItems(withMore);
      const rendered = component.visibleNavCount();
      component.visibleNavCount.set(sections.length);
      priv.calculateVisibleItems(navWithWidth(500));
      expect(component.visibleNavCount()).toBe(rendered);
    });

    it("keeps the stored width of an item while it is hovered", () => {
      const navEl = navWithWidth(500);
      const item = document.createElement("div");
      item.className = "nav-item";
      item.setAttribute("data-section", "a");
      Object.defineProperty(item, "offsetWidth", { value: 140, configurable: true });
      jest.spyOn(item, "matches").mockReturnValue(true);
      navEl.appendChild(item);

      priv.calculateVisibleItems(navEl);
      expect(priv.itemWidths.get("a")).toBe(100);
    });
  });

  describe("customLogo and versionPrefix", () => {
    it("should return null for customLogo when no logo is configured", () => {
      const configService = TestBed.inject(ConfigService) as unknown as MockConfigService;
      configService.config.set({ ...configService.config(), logo: "" });

      expect(component.customLogo()).toBeNull();
    });

    it("should build customLogo URL when a logo is configured", () => {
      const configService = TestBed.inject(ConfigService) as unknown as MockConfigService;
      configService.config.set({ ...configService.config(), logo: "my-logo.png" });

      const logo = component.customLogo();
      expect(logo).not.toBeNull();
      expect(logo).toContain("/static/public/my-logo.png");
    });

    it("should return empty versionPrefix when no custom logo is set", () => {
      const configService = TestBed.inject(ConfigService) as unknown as MockConfigService;
      configService.config.set({ ...configService.config(), logo: "" });

      expect(component.versionPrefix()).toBe("");
    });

    it("should return 'privacyIDEA ' versionPrefix when a custom logo is set", () => {
      const configService = TestBed.inject(ConfigService) as unknown as MockConfigService;
      configService.config.set({ ...configService.config(), logo: "my-logo.png" });

      expect(component.versionPrefix()).toBe("privacyIDEA ");
    });

    it("should expose the version from VersioningService", () => {
      const versioningService = TestBed.inject(VersioningService);
      expect(typeof versioningService.version()).toBe("string");
    });
  });

  describe("activeSection", () => {
    let contentService: MockContentService;

    beforeEach(() => {
      contentService = TestBed.inject(ContentService) as unknown as MockContentService;
    });

    it("should default to 'token' for an unknown route", () => {
      contentService.routeUrl.set("/something/else");
      expect(component.activeSection()).toBe("token");
    });

    it("should detect 'token' for containers route", () => {
      contentService.routeUrl.set(ROUTE_PATHS.CONTAINERS);
      expect(component.activeSection()).toBe("token");
    });

    it("should detect 'users' for users route", () => {
      contentService.routeUrl.set(ROUTE_PATHS.USERS);
      expect(component.activeSection()).toBe("users");
    });

    it("should detect 'policies' for policies route", () => {
      contentService.routeUrl.set(ROUTE_PATHS.POLICIES);
      expect(component.activeSection()).toBe("policies");
    });

    it("should detect 'policies' for events route", () => {
      contentService.routeUrl.set(ROUTE_PATHS.EVENTS);
      expect(component.activeSection()).toBe("policies");
    });

    it("should detect 'subscription' for subscription route", () => {
      contentService.routeUrl.set(ROUTE_PATHS.SUBSCRIPTION);
      expect(component.activeSection()).toBe("subscription");
    });

    it("should detect 'logs' for logs route", () => {
      contentService.routeUrl.set(ROUTE_PATHS.AUDIT);
      expect(component.activeSection()).toBe("logs");
    });

    it("should detect 'external_services' for external services route", () => {
      contentService.routeUrl.set(ROUTE_PATHS.EXTERNAL_SERVICES_SMTP);
      expect(component.activeSection()).toBe("external_services");
    });

    it("should detect 'config' for configuration route", () => {
      contentService.routeUrl.set(ROUTE_PATHS.CONFIGURATION_SYSTEM);
      expect(component.activeSection()).toBe("config");
    });

    it("should detect 'token' for tokens route", () => {
      contentService.routeUrl.set(ROUTE_PATHS.TOKENS);
      expect(component.activeSection()).toBe("token");
    });

    it("should detect 'dashboard' for dashboard route", () => {
      contentService.routeUrl.set(ROUTE_PATHS.DASHBOARD);
      expect(component.activeSection()).toBe("dashboard");
    });

    it("should keep 'dashboard' active for the news route", () => {
      contentService.routeUrl.set(ROUTE_PATHS.NEWS);
      expect(component.activeSection()).toBe("dashboard");
    });
  });

  describe("getFilteredNavItems", () => {
    let authService: MockAuthService;
    let componentPrivate: NavigationComponentPrivate;

    beforeEach(() => {
      authService = TestBed.inject(AuthService) as unknown as MockAuthService;
      componentPrivate = component as unknown as NavigationComponentPrivate;
    });

    it("should keep the 'token' section when only container actions are allowed", () => {
      (authService.anyTokenActionAllowed as jest.Mock).mockReturnValue(false);
      (authService.anyContainerActionAllowed as jest.Mock).mockReturnValue(true);

      expect(componentPrivate.getFilteredNavItems().some((item) => item.section === "token")).toBe(true);
    });

    it("should drop the 'token' section when neither token nor container actions are allowed", () => {
      (authService.anyTokenActionAllowed as jest.Mock).mockReturnValue(false);
      (authService.anyContainerActionAllowed as jest.Mock).mockReturnValue(false);

      expect(componentPrivate.getFilteredNavItems().some((item) => item.section === "token")).toBe(false);
    });

    it("should keep the 'policies' section when only eventhandling_read is allowed", () => {
      (authService.actionAllowed as jest.Mock).mockImplementation((action: string) => action === "eventhandling_read");

      expect(componentPrivate.getFilteredNavItems().some((item) => item.section === "policies")).toBe(true);
    });

    it("should drop the 'policies' section when neither policyread nor eventhandling_read is allowed", () => {
      (authService.actionAllowed as jest.Mock).mockReturnValue(false);

      expect(componentPrivate.getFilteredNavItems().some((item) => item.section === "policies")).toBe(false);
    });
  });

  describe("dashboard toolbar actions", () => {
    let layoutService: DashboardLayoutService;

    beforeEach(() => {
      layoutService = TestBed.inject(DashboardLayoutService);
      layoutService.editMode.set(false);
    });

    it("should begin a staged edit when entering edit mode", () => {
      const beginSpy = jest.spyOn(layoutService, "beginEdit");
      component["enterDashboardEdit"]();
      expect(beginSpy).toHaveBeenCalled();
      expect(layoutService.editMode()).toBe(true);
    });

    it("should commit the staged edit on save", () => {
      const saveSpy = jest.spyOn(layoutService, "saveEdit");
      component["enterDashboardEdit"]();
      component["saveDashboard"]();
      expect(saveSpy).toHaveBeenCalled();
      expect(layoutService.editMode()).toBe(false);
    });

    it("should discard the staged edit on cancel", () => {
      const cancelSpy = jest.spyOn(layoutService, "cancelEdit");
      component["enterDashboardEdit"]();
      component["cancelDashboard"]();
      expect(cancelSpy).toHaveBeenCalled();
      expect(layoutService.editMode()).toBe(false);
    });

    it("should register the pending-changes save hook while editing", () => {
      const pendingChanges = TestBed.inject(PendingChangesService);
      component["enterDashboardEdit"]();
      expect(pendingChanges.hasSaveFn).toBe(true);

      component["saveDashboard"]();
      expect(pendingChanges.hasSaveFn).toBe(false);
    });
  });

  it("passes the axe accessibility checks", async () => {
    fixture.detectChanges();

    expect(await axe(fixture.nativeElement)).toHaveNoViolations();
  });
});

describe("NavigationComponent secondary toolbar (rendered template)", () => {
  let fixture: ComponentFixture<NavigationComponent>;
  let contentService: MockContentService;
  let authService: MockAuthService;

  const ALL_SUB_NAV_RIGHTS = [
    "auditlog",
    "authentication_log_read",
    "clienttype",
    "user_lock_read",
    "blocklist_read",
    "configread",
    "machinelist",
    "mresolverread",
    "periodictask_read",
    "smtpserver_read",
    "radiusserver_read",
    "caconnectorread",
    "privacyideaserver_read",
    "tokengroup_list",
    "serviceid_list",
    "importtokens",
    "getchallenges",
    "api_client_list",
    "eventhandling_read"
  ];

  beforeAll(() => {
    Object.defineProperty(window, "matchMedia", {
      writable: true,
      value: (q: string) => ({
        matches: false,
        media: q,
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
    await TestBed.configureTestingModule({
      imports: [NavigationComponent],
      providers: [
        DashboardLayoutService,
        provideRouter([]),
        provideLocationMocks(),
        provideHttpClient(),
        provideHttpClientTesting(),
        { provide: UserService, useClass: MockUserService },
        { provide: ContentService, useClass: MockContentService },
        { provide: AuthService, useClass: MockAuthService },
        { provide: SessionTimerService, useClass: MockSessionTimerService },
        { provide: NotificationService, useClass: MockNotificationService },
        { provide: ConfigService, useClass: MockConfigService },
        { provide: MatSnackBar, useValue: { open: jest.fn() } },
        { provide: RealmService, useClass: MockRealmService },
        { provide: DocumentationService, useClass: MockDocumentationService },
        { provide: PeriodicTaskService, useClass: MockPeriodicTaskService },
        { provide: EventService, useClass: MockEventService },
        { provide: SystemService, useClass: MockSystemService },
        { provide: UserSettingsService, useClass: MockUserSettingsService },
        PendingChangesService,
        MockLocalService
      ]
    })
      .overrideComponent(NavigationComponent, {
        remove: { imports: [UserUtilsPanelComponent] },
        add: { imports: [StubUserUtilsPanelComponent] }
      })
      .compileComponents();

    contentService = TestBed.inject(ContentService) as unknown as MockContentService;
    authService = TestBed.inject(AuthService) as unknown as MockAuthService;
    authService.authData.set({
      ...MockAuthService.MOCK_AUTH_DATA,
      rights: ALL_SUB_NAV_RIGHTS,
      admin_dashboard: true,
      rss_age: 14
    });
  });

  function render(url: string, onDashboard = false): HTMLElement {
    contentService.routeUrl.set(url);
    contentService.onDashboard.set(onDashboard);
    fixture = TestBed.createComponent(NavigationComponent);
    fixture.detectChanges();
    return fixture.nativeElement as HTMLElement;
  }

  const SECTIONS: { section: string; url: string; label: string; onDashboard?: boolean }[] = [
    { section: "dashboard", url: ROUTE_PATHS.DASHBOARD, label: "Dashboard", onDashboard: true },
    { section: "token", url: ROUTE_PATHS.TOKENS, label: "Token" },
    { section: "users", url: ROUTE_PATHS.USERS, label: "Users" },
    { section: "policies", url: ROUTE_PATHS.POLICIES, label: "Policies" },
    { section: "subscription", url: ROUTE_PATHS.SUBSCRIPTION, label: "Subscription" },
    { section: "logs", url: ROUTE_PATHS.AUDIT, label: "Audit" },
    { section: "config", url: ROUTE_PATHS.CONFIGURATION_SYSTEM, label: "Configuration" },
    { section: "external_services", url: ROUTE_PATHS.EXTERNAL_SERVICES_SMTP, label: "External Services" }
  ];

  describe.each(SECTIONS)("on the $section section", ({ url, label, onDashboard }) => {
    it(`renders one sub nav named "${label}" that holds the links of the section`, () => {
      const root = render(url, onDashboard);
      const toolbar = root.querySelector(".secondary-toolbar") as HTMLElement;
      const subNavs = toolbar.querySelectorAll("nav.sub-nav");
      expect(subNavs.length).toBe(1);
      const subNav = subNavs[0] as HTMLElement;
      expect(subNav.hasAttribute("data-overflow-items")).toBe(true);
      expect(subNav.getAttribute("aria-label")).toBe(label);
      expect(subNav.querySelectorAll("a").length).toBeGreaterThan(0);
      // Every link of the toolbar outside the open-source footer text is a sub-nav link.
      const strayLinks = Array.from(toolbar.querySelectorAll("a")).filter(
        (a) => !a.closest("nav.sub-nav") && !a.closest(".footer-text")
      );
      expect(strayLinks).toEqual([]);
    });

    it("keeps the footer, the help buttons and the version outside the sub nav", () => {
      const root = render(url, onDashboard);
      const toolbar = root.querySelector(".secondary-toolbar") as HTMLElement;
      const outsideSelectors = [
        ".footer-text",
        ".footer-icons",
        ".spacer",
        ".docs-button-full",
        ".translate-button",
        ".version-text"
      ];
      for (const selector of outsideSelectors) {
        const el = toolbar.querySelector(selector);
        expect({ selector, present: !!el }).toEqual({ selector, present: true });
        expect({ selector, inSubNav: !!el?.closest("nav.sub-nav") }).toEqual({ selector, inSubNav: false });
      }
    });

    it("closes the sub nav with its More menu, the trigger of the overflow handling", () => {
      const root = render(url, onDashboard);
      const subNav = root.querySelector("nav.sub-nav") as HTMLElement;
      const more = subNav.lastElementChild as HTMLElement;
      expect(more.tagName).toBe("APP-OVERFLOW-MORE-MENU");
      expect(more.hasAttribute("data-overflow-more")).toBe(true);
      expect(more.querySelector("button.overflow-more-btn")).toBeTruthy();
    });

    it("places the sub nav after the main navigation in DOM order", () => {
      const root = render(url, onDashboard);
      const mainNav = root.querySelector("nav.main-nav") as HTMLElement;
      const subNav = root.querySelector("nav.sub-nav") as HTMLElement;
      expect(subNav).toBeTruthy();
      expect(mainNav.compareDocumentPosition(subNav) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    });
  });

  it("keeps the dashboard edit button outside the sub nav", () => {
    const root = render(ROUTE_PATHS.DASHBOARD, true);
    const editButton = Array.from(root.querySelectorAll(".secondary-toolbar button")).find(
      (b) => b.textContent?.includes("Edit Dashboard")
    );
    expect(editButton).toBeTruthy();
    expect(root.querySelector("nav.sub-nav")).toBeTruthy();
    expect(editButton!.closest("nav.sub-nav")).toBeNull();
  });

  describe("focus when the dashboard edit mode starts or ends", () => {
    const editAction = (root: HTMLElement, text: string): HTMLButtonElement =>
      Array.from(root.querySelectorAll<HTMLButtonElement>(".edit-actions button")).find((b) =>
        b.textContent?.includes(text)
      )!;

    // Clicks the button the way the keyboard does, with the focus on it, and lets the toolbar render the new mode.
    async function press(root: HTMLElement, text: string): Promise<void> {
      const button = editAction(root, text);
      expect(button).toBeTruthy();
      button.focus();
      button.click();
      fixture.detectChanges();
      await fixture.whenStable();
    }

    it("moves the focus to Save when Edit Dashboard starts the edit mode", async () => {
      const root = render(ROUTE_PATHS.DASHBOARD, true);
      await press(root, "Edit Dashboard");
      expect(document.activeElement).not.toBe(document.body);
      expect(document.activeElement).toBe(editAction(root, "Save"));
    });

    it("moves the focus to Edit Dashboard when Cancel ends the edit mode", async () => {
      const root = render(ROUTE_PATHS.DASHBOARD, true);
      await press(root, "Edit Dashboard");
      await press(root, "Cancel");
      expect(document.activeElement).not.toBe(document.body);
      expect(document.activeElement).toBe(editAction(root, "Edit Dashboard"));
    });

    it("moves the focus to Edit Dashboard when Save ends the edit mode", async () => {
      const root = render(ROUTE_PATHS.DASHBOARD, true);
      await press(root, "Edit Dashboard");
      await press(root, "Save");
      expect(document.activeElement).not.toBe(document.body);
      expect(document.activeElement).toBe(editAction(root, "Edit Dashboard"));
    });
  });

  it("renders no sub nav on the dashboard when no sub-nav link is allowed", () => {
    authService.authData.set({ ...MockAuthService.MOCK_AUTH_DATA, admin_dashboard: false, rss_age: 0 });
    const root = render(ROUTE_PATHS.DASHBOARD, true);
    expect(root.querySelector(".secondary-toolbar")).toBeTruthy();
    expect(root.querySelector("nav.sub-nav")).toBeNull();
  });

  it("keeps the sub nav with the active details link on an SMTP server page without any list right", () => {
    authService.authData.set({ ...MockAuthService.MOCK_AUTH_DATA, rights: [] });
    authService.oneActionAllowed.mockReturnValue(false);
    const root = render(ROUTE_PATHS.EXTERNAL_SERVICES_SMTP_DETAILS + "relay-north");
    const subNav = root.querySelector("nav.sub-nav") as HTMLElement;
    expect(subNav).toBeTruthy();
    expect(subNav.getAttribute("aria-label")).toBe("External Services");
    const links = Array.from(subNav.querySelectorAll("a"));
    expect(links.length).toBe(1);
    expect(links[0].classList).toContain("sub-nav-active");
    expect(links[0].getAttribute("aria-current")).toBe("page");
  });

  it("renders no sub nav in the audit section when none of its links is allowed", () => {
    authService.authData.set({ ...MockAuthService.MOCK_AUTH_DATA, rights: [] });
    authService.oneActionAllowed.mockReturnValue(false);
    const root = render(ROUTE_PATHS.AUDIT);
    expect(root.querySelector(".secondary-toolbar")).toBeTruthy();
    expect(root.querySelector("nav.sub-nav")).toBeNull();
  });

  it("marks only the active sub-nav link with aria-current page", () => {
    const root = render(ROUTE_PATHS.TOKENS);
    const toolbar = root.querySelector(".secondary-toolbar") as HTMLElement;
    const active = Array.from(toolbar.querySelectorAll("a.sub-nav-active"));
    expect(active.length).toBe(1);
    expect(active[0].getAttribute("aria-current")).toBe("page");
    const inactive = Array.from(toolbar.querySelectorAll("a:not(.sub-nav-active)")).filter(
      (a) => !a.closest(".footer-text")
    );
    expect(inactive.length).toBeGreaterThan(0);
    inactive.forEach((a) => expect(a.hasAttribute("aria-current")).toBe(false));
  });

  it("marks the active audit link with aria-current page on the audit page", () => {
    const root = render(ROUTE_PATHS.AUDIT);
    const active = root.querySelector(".secondary-toolbar a.sub-nav-active") as HTMLElement;
    expect(active.textContent).toContain("Audit Log");
    expect(active.getAttribute("aria-current")).toBe("page");
  });
});
