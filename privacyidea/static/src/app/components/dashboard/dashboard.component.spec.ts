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
import { LiveAnnouncer } from "@angular/cdk/a11y";
import { CdkDragEnd, CdkDragMove, CdkDragStart } from "@angular/cdk/drag-drop";
import { provideHttpClient } from "@angular/common/http";
import { provideHttpClientTesting } from "@angular/common/http/testing";
import { Component, provideZonelessChangeDetection } from "@angular/core";
import { ComponentFixture, TestBed } from "@angular/core/testing";
import { provideRouter } from "@angular/router";
import { DashboardWidget, WidgetInstance, WidgetSize, WidgetTypeId } from "@models/dashboard";
import { AuthService } from "@services/auth/auth.service";
import { DashboardLayoutService } from "@services/dashboard/dashboard-layout.service";
import { WidgetRegistryService } from "@services/dashboard/widget-registry.service";
import { PendingChangesService } from "@services/pending-changes/pending-changes.service";
import { SubscriptionService } from "@services/subscription/subscription.service";
import { RealmService } from "@services/realm/realm.service";
import { UserService } from "@services/user/user.service";
import { TokenService } from "@services/token/token.service";
import { MockAuthService } from "@testing/mock-services/mock-auth-service";
import { MockSubscriptionService } from "@testing/mock-services/mock-subscription-service";
import { MockRealmService } from "@testing/mock-services/mock-realm-service";
import { MockUserService } from "@testing/mock-services/mock-user-service";
import { MockTokenService } from "@testing/mock-services/mock-token-service";
import { DashboardComponent } from "./dashboard.component";
import { axe } from "@testing/axe";

// No shipped widget is pinned, so the tests for the pinned behaviour stand one in. It
// takes over an existing type id in the registry, which keeps it renderable like any
// other widget while reporting the pinned metadata.
const PINNED_TYPE = "events";
const PINNED_SIZE: WidgetSize = { cols: 8, rows: 5 };

@Component({ selector: "app-pinned-stub-widget", standalone: true, template: "" })
class PinnedStubWidget extends DashboardWidget {
  static override readonly type = PINNED_TYPE;
  static override readonly pinned = true;
  static override readonly fixedPosition = { x: 0, y: 0 };
  static override readonly defaultSize: WidgetSize = PINNED_SIZE;
  static override readonly minSize: WidgetSize = PINNED_SIZE;
  static override readonly maxSize: WidgetSize = PINNED_SIZE;

  override reload(): void {
    // The stub only carries the pinned metadata; there is nothing to load.
  }
}

describe("DashboardComponent", () => {
  let fixture: ComponentFixture<DashboardComponent>;
  let component: DashboardComponent;
  let layoutService: DashboardLayoutService;

  const FIELD_WIDTH = 1196;

  const stubFieldRect = (): void => {
    const field = component["field"]().nativeElement as HTMLElement;
    field.getBoundingClientRect = () =>
      ({
        left: 0,
        top: 0,
        width: FIELD_WIDTH,
        height: 1000,
        right: FIELD_WIDTH,
        bottom: 1000,
        x: 0,
        y: 0,
        toJSON: () => ({})
      }) as DOMRect;
  };

  const stubScroll = (scrollTop: number, clientHeight: number, scrollHeight: number): HTMLElement => {
    const el = component["fieldScroll"]().nativeElement as HTMLElement;
    Object.defineProperty(el, "clientHeight", { value: clientHeight, configurable: true });
    Object.defineProperty(el, "scrollHeight", { value: scrollHeight, configurable: true });
    el.scrollTop = scrollTop;
    return el;
  };

  const pointerEvent = (overrides: Partial<PointerEvent> = {}): PointerEvent =>
    ({
      clientX: 0,
      clientY: 0,
      pointerId: 1,
      preventDefault: jest.fn(),
      stopPropagation: jest.fn(),
      target: { setPointerCapture: jest.fn() },
      ...overrides
    }) as unknown as PointerEvent;

  const dragEvent = (element: HTMLElement) => ({
    source: { element: { nativeElement: element }, reset: jest.fn() }
  });

  const firstWidget = (): WidgetInstance => layoutService.widgets()[0];

  const pinnedWidget = (): WidgetInstance => layoutService.widgets().find((widget) => widget.type === PINNED_TYPE)!;

  beforeEach(async () => {
    await TestBed.configureTestingModule({
      imports: [DashboardComponent],
      providers: [
        DashboardLayoutService,
        provideZonelessChangeDetection(),
        provideHttpClient(),
        provideHttpClientTesting(),
        provideRouter([]),
        PendingChangesService,
        { provide: AuthService, useClass: MockAuthService },
        { provide: TokenService, useClass: MockTokenService },
        { provide: UserService, useClass: MockUserService },
        { provide: RealmService, useClass: MockRealmService },
        { provide: SubscriptionService, useClass: MockSubscriptionService }
      ]
    }).compileComponents();

    (TestBed.inject(AuthService) as unknown as MockAuthService).actionAllowed.mockReturnValue(true);
    const registry = TestBed.inject(WidgetRegistryService);
    const realGet = registry.get.bind(registry);
    jest
      .spyOn(registry, "get")
      .mockImplementation((type: string) => (type === PINNED_TYPE ? PinnedStubWidget : realGet(type)));
    layoutService = TestBed.inject(DashboardLayoutService);
    layoutService.widgets.set([
      { id: "tokens-1", type: "tokens", x: 0, y: 0, cols: 6, rows: 8 },
      { id: "pinned-1", type: PINNED_TYPE, x: 16, y: 0, ...PINNED_SIZE }
    ]);
    layoutService.editMode.set(false);

    fixture = TestBed.createComponent(DashboardComponent);
    component = fixture.componentInstance;
    fixture.detectChanges();
  });

  it("should create", () => {
    expect(component).toBeTruthy();
  });

  describe("layout geometry helpers", () => {
    it("should build the left offset for a column index", () => {
      expect(component["leftCss"](2)).toBe("calc(2 * ((100% - 368px) / 24 + 16px))");
    });

    it("should build the width for a column span", () => {
      expect(component["widthCss"](3)).toBe("calc(3 * (100% - 368px) / 24 + 32px)");
    });

    it("should compute the top offset from the row pitch", () => {
      expect(component["topPx"](3)).toBe(168);
    });

    it("should compute the height for a row span", () => {
      expect(component["heightPx"](2)).toBe(96);
    });

    it("should expose the dot-grid background size", () => {
      expect(component["anchorBackgroundSize"]()).toBe("calc((100% + 16px) / 24) 56px");
    });
  });

  describe("rowCount / fieldHeight", () => {
    it("should be exactly the lowest widget's bottom in view mode", () => {
      expect(component["rowCount"]()).toBe(8);
      expect(component["fieldHeight"]()).toBe(component["heightPx"](8));
    });

    it("should add trailing rows in edit mode", () => {
      layoutService.editMode.set(true);
      component["viewportBottom"].set(0);
      expect(component["rowCount"]()).toBe(12);
    });

    it("should extend past the visible viewport while editing", () => {
      layoutService.editMode.set(true);
      component["viewportBottom"].set(440);
      expect(component["rowCount"]()).toBe(12);
    });
  });

  describe("scroll metrics", () => {
    it("should flag the bottom when scrolled to the end", () => {
      stubScroll(600, 400, 1000);
      component["onFieldScroll"]();
      expect(component["atBottom"]()).toBe(true);
    });

    it("should not flag the bottom when more content is below", () => {
      stubScroll(0, 400, 1000);
      component["onFieldScroll"]();
      expect(component["atBottom"]()).toBe(false);
    });

    it("should track the top visible row as the preferred insert row", () => {
      stubScroll(440, 400, 2000);
      component["onFieldScroll"]();
      expect(layoutService.insertRow()).toBe(7);
    });
  });

  describe("collision detection", () => {
    it("should report a collision with an overlapping widget", () => {
      expect(component["collides"]({ x: 0, y: 0, cols: 1, rows: 1 }, "other")).toBe(true);
    });

    it("should exclude the widget being moved", () => {
      expect(component["collides"]({ x: 0, y: 0, cols: 1, rows: 1 }, firstWidget().id)).toBe(false);
    });

    it("should report no collision in an empty area", () => {
      expect(component["collides"]({ x: 20, y: 20, cols: 2, rows: 2 }, "other")).toBe(false);
    });
  });

  describe("resize preview accessors", () => {
    it("should use the preview size for the widget being resized", () => {
      const widget = firstWidget();
      component["resizePreview"].set({ id: widget.id, cols: 10, rows: 6, valid: true });

      expect(component["effectiveCols"](widget)).toBe(10);
      expect(component["effectiveRows"](widget)).toBe(6);
    });

    it("should keep the original size for other widgets", () => {
      const widget = firstWidget();
      component["resizePreview"].set({ id: "someone-else", cols: 10, rows: 6, valid: true });

      expect(component["effectiveCols"](widget)).toBe(widget.cols);
      expect(component["effectiveRows"](widget)).toBe(widget.rows);
    });

    it("should clamp an oversized stored widget down to its max for display", () => {
      const oversized: WidgetInstance = { id: "x", type: "tokens", x: 0, y: 0, cols: 20, rows: 20 };
      expect(component["effectiveCols"](oversized)).toBe(12);
      expect(component["effectiveRows"](oversized)).toBe(11);
    });

    it("should clamp an undersized stored widget up to its min for display", () => {
      const tiny: WidgetInstance = { id: "x", type: "tokens", x: 0, y: 0, cols: 1, rows: 1 };
      expect(component["effectiveCols"](tiny)).toBe(4);
      expect(component["effectiveRows"](tiny)).toBe(3);
    });

    it("should clamp display width to the field's right edge", () => {
      const nearEdge: WidgetInstance = { id: "x", type: "tokens", x: 22, y: 0, cols: 8, rows: 8 };
      expect(component["effectiveCols"](nearEdge)).toBe(2);
    });

    it("should report an invalid resize only for the previewed widget", () => {
      const widget = firstWidget();
      component["resizePreview"].set({ id: widget.id, cols: 10, rows: 6, valid: false });

      expect(component["isResizingInvalid"](widget)).toBe(true);
      expect(component["isResizingInvalid"]({ ...widget, id: "other" })).toBe(false);
    });
  });

  describe("resize interaction", () => {
    beforeEach(() => {
      stubFieldRect();
      layoutService.editMode.set(true);
    });

    it("should clamp the width down to the effective minimum (tokens: 4 cols)", () => {
      const widget = firstWidget();
      component["onResizeStart"](widget, "e", pointerEvent({ clientX: 1000 }));
      component["onResizeMove"](pointerEvent({ clientX: 0 }));

      expect(component["resizePreview"]()?.cols).toBe(4);
    });

    it("should clamp the width up to the widget's max (tokens: 12 cols)", () => {
      const widget = firstWidget();
      component["onResizeStart"](widget, "e", pointerEvent({ clientX: 0 }));
      component["onResizeMove"](pointerEvent({ clientX: 100000 }));

      expect(component["resizePreview"]()?.cols).toBe(12);
    });

    it("should clamp the height down to the effective minimum (tokens: 3 rows)", () => {
      const widget = firstWidget();
      component["onResizeStart"](widget, "s", pointerEvent({ clientY: 1000 }));
      component["onResizeMove"](pointerEvent({ clientY: 0 }));

      expect(component["resizePreview"]()?.rows).toBe(3);
    });

    it("should clamp the height up to the widget's max (tokens: 11 rows)", () => {
      const widget = firstWidget();
      component["onResizeStart"](widget, "s", pointerEvent({ clientY: 0 }));
      component["onResizeMove"](pointerEvent({ clientY: 100000 }));

      expect(component["resizePreview"]()?.rows).toBe(11);
    });

    it("should apply a valid resize to the layout on resize end", () => {
      const resizeSpy = jest.spyOn(layoutService, "resizeWidget");
      const widget = firstWidget();

      component["onResizeStart"](widget, "se", pointerEvent({ clientX: 0, clientY: 0 }));
      component["onResizeMove"](pointerEvent({ clientX: 100, clientY: 88 }));
      component["onResizeEnd"]();

      expect(resizeSpy).toHaveBeenCalledWith(widget.id, 8, 10);
      expect(component["resizePreview"]()).toBeNull();
    });

    it("should not apply an invalid resize", () => {
      const resizeSpy = jest.spyOn(layoutService, "resizeWidget");
      component["resizePreview"].set({ id: firstWidget().id, cols: 10, rows: 6, valid: false });

      component["onResizeEnd"]();

      expect(resizeSpy).not.toHaveBeenCalled();
    });

    it("should pin a pinned widget to its fixed size while resizing", () => {
      const pinned = pinnedWidget();

      component["onResizeStart"](pinned, "se", pointerEvent({ clientX: 0, clientY: 0 }));
      component["onResizeMove"](pointerEvent({ clientX: 100000, clientY: 100000 }));

      const preview = component["resizePreview"]();
      expect(preview?.cols).toBe(PINNED_SIZE.cols);
      expect(preview?.rows).toBe(PINNED_SIZE.rows);
    });

    it("should ignore a resize move without an active resize", () => {
      component["onResizeMove"](pointerEvent({ clientX: 100, clientY: 100 }));
      expect(component["resizePreview"]()).toBeNull();
    });

    it("should ignore a resize move once the resized widget is gone", () => {
      const widget = firstWidget();
      component["onResizeStart"](widget, "se", pointerEvent({ clientX: 0, clientY: 0 }));
      layoutService.widgets.set(layoutService.widgets().filter((candidate) => candidate.id !== widget.id));

      component["onResizeMove"](pointerEvent({ clientX: 100, clientY: 100 }));

      expect(component["resizePreview"]()).toBeNull();
    });

    it("should fall back to the floor minimum and an unbounded max for an unregistered widget type", () => {
      const widget: WidgetInstance = {
        id: "unknown-1",
        type: "not-a-real-widget-type" as WidgetTypeId,
        x: 0,
        y: 0,
        cols: 6,
        rows: 4
      };
      layoutService.widgets.set([...layoutService.widgets(), widget]);

      component["onResizeStart"](widget, "se", pointerEvent({ clientX: 0, clientY: 0 }));
      component["onResizeMove"](pointerEvent({ clientX: -100000, clientY: 100000 }));

      const preview = component["resizePreview"]();
      expect(preview?.cols).toBe(DashboardWidget.minSize.cols);
      expect(preview?.rows).toBeGreaterThan(component["columns"]);
    });
  });

  describe("pinned widgets", () => {
    it("should report the pinned widget as pinned", () => {
      expect(component["isPinned"](pinnedWidget())).toBe(true);
    });

    it("should report a regular widget as not pinned", () => {
      expect(component["isPinned"](firstWidget())).toBe(false);
    });

    it("should report a widget of an unregistered type as not pinned", () => {
      const widget: WidgetInstance = {
        id: "unknown-1",
        type: "not-a-real-widget-type" as WidgetTypeId,
        x: 0,
        y: 0,
        cols: 6,
        rows: 4
      };
      expect(component["isPinned"](widget)).toBe(false);
    });
  });

  describe("drag interaction", () => {
    beforeEach(() => {
      stubFieldRect();
      layoutService.editMode.set(true);
    });

    it("should remember the widget being dragged on drag start", () => {
      const widget = firstWidget();
      const element = document.createElement("div");
      component["onDragStarted"](widget, dragEvent(element) as unknown as CdkDragStart);

      expect(component["dragState"]?.id).toBe(widget.id);
    });

    it("should publish a drop target while dragging", () => {
      const widget = firstWidget();
      const element = document.createElement("div");
      component["onDragMoved"](widget, dragEvent(element) as unknown as CdkDragMove);

      const target = component["dragTarget"]();
      expect(target).not.toBeNull();
      expect(target?.x).toBe(0);
      expect(target?.valid).toBe(true);
    });

    it("should move the widget and clear the drop target on drag end", () => {
      const moveSpy = jest.spyOn(layoutService, "moveWidgetTo");
      const widget = firstWidget();
      const element = document.createElement("div");

      component["onDragStarted"](widget, dragEvent(element) as unknown as CdkDragStart);
      component["onDragEnded"](widget, dragEvent(element) as unknown as CdkDragEnd);

      expect(moveSpy).toHaveBeenCalledWith(widget.id, 0, 0);
      expect(component["dragTarget"]()).toBeNull();
      expect(component["dragState"]).toBeNull();
    });

    it("should not move the widget when the drop target collides", () => {
      const moveSpy = jest.spyOn(layoutService, "moveWidgetTo");
      const widget = firstWidget();
      const element = document.createElement("div");
      element.getBoundingClientRect = () =>
        ({
          left: 800,
          top: 0,
          width: 0,
          height: 0,
          right: 800,
          bottom: 0,
          x: 800,
          y: 0,
          toJSON: () => ({})
        }) as DOMRect;

      component["onDragEnded"](widget, dragEvent(element) as unknown as CdkDragEnd);

      expect(moveSpy).not.toHaveBeenCalled();
      expect(component["dragTarget"]()).toBeNull();
    });

    it("should follow the scroll position and update the drop target while dragging", () => {
      const widget = firstWidget();
      const element = document.createElement("div");

      stubScroll(0, 400, 1000);
      component["onDragStarted"](widget, dragEvent(element) as unknown as CdkDragStart);

      stubScroll(100, 400, 1000);
      component["onFieldScroll"]();

      expect(element.style.translate).toBe("0 100px");
      expect(component["dragTarget"]()).not.toBeNull();
    });
  });

  describe("edit lifecycle cleanup", () => {
    it("should cancel a staged edit when the component is destroyed", () => {
      const cancelSpy = jest.spyOn(layoutService, "cancelEdit");
      layoutService.beginEdit();
      expect(layoutService.editMode()).toBe(true);

      fixture.destroy();

      expect(cancelSpy).toHaveBeenCalled();
      expect(layoutService.editMode()).toBe(false);
    });
  });

  describe("keyboard move and resize", () => {
    let announce: jest.SpyInstance;

    const cell = (id: string): HTMLElement => {
      const index = layoutService.widgets().findIndex((widget) => widget.id === id);
      return fixture.nativeElement.querySelectorAll(".widget-cell")[index];
    };
    const widget = (id: string): WidgetInstance => layoutService.widgets().find((candidate) => candidate.id === id)!;
    const press = (target: HTMLElement, key: string, shiftKey = false): KeyboardEvent => {
      const event = new KeyboardEvent("keydown", { key, shiftKey, bubbles: true, cancelable: true });
      target.dispatchEvent(event);
      fixture.detectChanges();
      return event;
    };
    const lastAnnouncement = (): string => announce.mock.calls.at(-1)?.[0];

    beforeEach(() => {
      announce = jest.spyOn(TestBed.inject(LiveAnnouncer), "announce").mockResolvedValue();
      layoutService.editMode.set(true);
      fixture.detectChanges();
    });

    it("makes a widget a focusable, named group described by the keyboard hint in edit mode", () => {
      const tokens = cell("tokens-1");
      const hint = fixture.nativeElement.querySelector(".dashboard-keyboard-hint-text") as HTMLElement;

      expect(tokens.getAttribute("tabindex")).toBe("0");
      expect(tokens.getAttribute("role")).toBe("group");
      expect(tokens.getAttribute("aria-label")).toBe("Token Usage");
      expect(tokens.getAttribute("aria-describedby")).toBe(hint.id);
      expect(hint.textContent).toContain("arrow keys");
    });

    it("keeps pinned widgets and the widgets outside edit mode out of the tab order", () => {
      expect(cell("pinned-1").hasAttribute("tabindex")).toBe(false);

      layoutService.editMode.set(false);
      fixture.detectChanges();

      expect(cell("tokens-1").hasAttribute("tabindex")).toBe(false);
      expect(cell("tokens-1").hasAttribute("role")).toBe(false);
      expect(fixture.nativeElement.querySelector(".dashboard-keyboard-hint")).toBeNull();
    });

    it("moves the widget by one cell with an arrow key and announces the new position", () => {
      const event = press(cell("tokens-1"), "ArrowRight");

      expect(event.defaultPrevented).toBe(true);
      expect(widget("tokens-1")).toMatchObject({ x: 1, y: 0 });
      expect(lastAnnouncement()).toBe("Token Usage moved to column 2, row 1");

      press(cell("tokens-1"), "ArrowDown");

      expect(widget("tokens-1")).toMatchObject({ x: 1, y: 1 });
      expect(lastAnnouncement()).toBe("Token Usage moved to column 2, row 2");
    });

    it("scrolls the moved widget into view, from its top when it is taller than the visible field", () => {
      stubScroll(0, 300, 2000);
      const tokens = cell("tokens-1");
      const scrollIntoView = jest.fn();
      tokens.scrollIntoView = scrollIntoView;

      Object.defineProperty(tokens, "offsetHeight", { value: 200, configurable: true });
      press(tokens, "ArrowDown");
      TestBed.tick();

      expect(scrollIntoView).toHaveBeenLastCalledWith({ block: "nearest" });

      Object.defineProperty(tokens, "offsetHeight", { value: 400, configurable: true });
      press(tokens, "ArrowUp");
      TestBed.tick();

      expect(scrollIntoView).toHaveBeenLastCalledWith({ block: "start" });
    });

    it("moves past a widget in the way to the next free position", () => {
      layoutService.widgets.update((widgets) => [
        ...widgets,
        { id: "tokens-2", type: "tokens", x: 0, y: 8, cols: 6, rows: 4 }
      ]);
      fixture.detectChanges();

      press(cell("tokens-1"), "ArrowDown");

      expect(widget("tokens-1")).toMatchObject({ x: 0, y: 12 });
    });

    it("does not move the widget past the edge of the field and says so", () => {
      press(cell("tokens-1"), "ArrowLeft");
      press(cell("tokens-1"), "ArrowUp");

      expect(widget("tokens-1")).toMatchObject({ x: 0, y: 0 });
      expect(lastAnnouncement()).toBe("Token Usage cannot move further");
    });

    it("resizes the widget by one cell with Shift and an arrow key and announces the new size", () => {
      press(cell("tokens-1"), "ArrowRight", true);

      expect(widget("tokens-1")).toMatchObject({ x: 0, y: 0, cols: 7, rows: 8 });
      expect(lastAnnouncement()).toBe("Token Usage 7 columns wide, 8 rows high");

      press(cell("tokens-1"), "ArrowUp", true);

      expect(widget("tokens-1")).toMatchObject({ cols: 7, rows: 7 });
      expect(lastAnnouncement()).toBe("Token Usage 7 columns wide, 7 rows high");
    });

    it("stops resizing at the widget's minimum and maximum size", () => {
      layoutService.resizeWidget("tokens-1", 4, 3);
      fixture.detectChanges();

      press(cell("tokens-1"), "ArrowLeft", true);

      expect(widget("tokens-1")).toMatchObject({ cols: 4, rows: 3 });
      expect(lastAnnouncement()).toBe("Token Usage has reached its minimum size");

      layoutService.resizeWidget("tokens-1", 12, 11);
      fixture.detectChanges();

      press(cell("tokens-1"), "ArrowDown", true);

      expect(widget("tokens-1")).toMatchObject({ cols: 12, rows: 11 });
      expect(lastAnnouncement()).toBe("Token Usage has reached its maximum size");

      press(cell("tokens-1"), "ArrowRight", true);

      expect(widget("tokens-1")).toMatchObject({ cols: 12, rows: 11 });
      expect(lastAnnouncement()).toBe("Token Usage has reached its maximum size");
    });

    it("says that the widget reaches the edge of the dashboard when the edge stops it below its maximum width", () => {
      layoutService.moveWidgetTo("tokens-1", 18, 8);
      fixture.detectChanges();

      press(cell("tokens-1"), "ArrowRight", true);

      expect(widget("tokens-1")).toMatchObject({ x: 18, cols: 6 });
      expect(lastAnnouncement()).toBe("Token Usage cannot grow further, it reaches the edge of the dashboard");

      layoutService.resizeWidget("tokens-1", 6, 11);
      fixture.detectChanges();

      press(cell("tokens-1"), "ArrowDown", true);

      expect(widget("tokens-1")).toMatchObject({ cols: 6, rows: 11 });
      expect(lastAnnouncement()).toBe("Token Usage has reached its maximum size");
    });

    it("says that a widget of an unregistered type reaches the edge of the dashboard", () => {
      const unknown: WidgetInstance = {
        id: "unknown-1",
        type: "not-a-real-widget-type" as WidgetTypeId,
        x: 20,
        y: 8,
        cols: 4,
        rows: 4
      };
      layoutService.widgets.set([...layoutService.widgets(), unknown]);

      component["resizeByKey"](unknown, 1, 0);

      expect(lastAnnouncement()).toBe(
        "not-a-real-widget-type cannot grow further, it reaches the edge of the dashboard"
      );
    });

    it("says that the widget has reached its maximum size when its maximum width ends at the edge", () => {
      layoutService.widgets.update((widgets) => widgets.filter((candidate) => candidate.id !== "pinned-1"));
      layoutService.moveWidgetTo("tokens-1", 12, 0);
      layoutService.resizeWidget("tokens-1", 12, 8);
      fixture.detectChanges();

      press(cell("tokens-1"), "ArrowRight", true);

      expect(widget("tokens-1")).toMatchObject({ x: 12, cols: 12 });
      expect(lastAnnouncement()).toBe("Token Usage has reached its maximum size");
    });

    it("does not grow the widget into another one", () => {
      layoutService.moveWidgetTo("tokens-1", 10, 0);
      fixture.detectChanges();

      press(cell("tokens-1"), "ArrowRight", true);

      expect(widget("tokens-1")).toMatchObject({ x: 10, cols: 6 });
      expect(lastAnnouncement()).toBe("Token Usage cannot grow, another widget is in the way");
    });

    describe("with stored sizes that differ from the rendered sizes", () => {
      it("moves a widget stored wider than the grid by its rendered width", () => {
        layoutService.widgets.set([{ id: "tokens-1", type: "tokens", x: 0, y: 0, cols: 40, rows: 8 }]);
        fixture.detectChanges();

        press(cell("tokens-1"), "ArrowRight");

        expect(widget("tokens-1")).toMatchObject({ x: 1, y: 0 });
        expect(lastAnnouncement()).toBe("Token Usage moved to column 2, row 1");
      });

      it("moves a widget stored narrower than its minimum by its rendered width", () => {
        layoutService.widgets.set([{ id: "tokens-1", type: "tokens", x: 19, y: 0, cols: 1, rows: 1 }]);
        fixture.detectChanges();

        press(cell("tokens-1"), "ArrowRight");
        expect(widget("tokens-1").x).toBe(20);

        press(cell("tokens-1"), "ArrowRight");
        expect(widget("tokens-1").x).toBe(20);
        expect(lastAnnouncement()).toBe("Token Usage cannot move further");
      });

      it("is not blocked by the invisible part of an oversized widget", () => {
        layoutService.widgets.set([
          { id: "tokens-1", type: "tokens", x: 0, y: 0, cols: 4, rows: 3 },
          { id: "tokens-2", type: "tokens", x: 5, y: 0, cols: 4, rows: 3 },
          { id: "tokens-3", type: "tokens", x: 0, y: 3, cols: 4, rows: 30 }
        ]);
        fixture.detectChanges();

        press(cell("tokens-1"), "ArrowDown");

        expect(widget("tokens-1")).toMatchObject({ x: 0, y: 14 });
      });

      it("is blocked by the rendered area of an undersized widget", () => {
        layoutService.widgets.set([
          { id: "tokens-1", type: "tokens", x: 0, y: 0, cols: 4, rows: 3 },
          { id: "tokens-2", type: "tokens", x: 4, y: 0, cols: 1, rows: 1 }
        ]);
        fixture.detectChanges();

        press(cell("tokens-1"), "ArrowRight");

        expect(widget("tokens-1")).toMatchObject({ x: 8, y: 0 });
      });

      it("resizes from the rendered size of an oversized widget", () => {
        layoutService.widgets.set([{ id: "tokens-1", type: "tokens", x: 0, y: 0, cols: 20, rows: 20 }]);
        fixture.detectChanges();

        press(cell("tokens-1"), "ArrowRight", true);
        expect(lastAnnouncement()).toBe("Token Usage has reached its maximum size");

        press(cell("tokens-1"), "ArrowLeft", true);

        expect(widget("tokens-1")).toMatchObject({ cols: 11, rows: 11 });
        expect(lastAnnouncement()).toBe("Token Usage 11 columns wide, 11 rows high");
      });

      it("resizes from the rendered size of an undersized widget", () => {
        layoutService.widgets.set([{ id: "tokens-1", type: "tokens", x: 0, y: 0, cols: 1, rows: 1 }]);
        fixture.detectChanges();

        press(cell("tokens-1"), "ArrowLeft", true);
        expect(lastAnnouncement()).toBe("Token Usage has reached its minimum size");

        press(cell("tokens-1"), "ArrowRight", true);

        expect(widget("tokens-1")).toMatchObject({ cols: 5, rows: 3 });
        expect(lastAnnouncement()).toBe("Token Usage 5 columns wide, 3 rows high");
      });

      it("grows into free space that only an oversized neighbour's invisible part covers", () => {
        layoutService.widgets.set([
          { id: "tokens-1", type: "tokens", x: 0, y: 14, cols: 4, rows: 3 },
          { id: "tokens-2", type: "tokens", x: 0, y: 0, cols: 4, rows: 30 }
        ]);
        fixture.detectChanges();

        press(cell("tokens-1"), "ArrowDown", true);

        expect(widget("tokens-1")).toMatchObject({ cols: 4, rows: 4 });
      });
    });

    it("leaves arrow keys on controls inside the widget to those controls", () => {
      const removeButton = cell("tokens-1").querySelector("button.widget-remove") as HTMLElement;

      const event = press(removeButton, "ArrowRight");

      expect(event.defaultPrevented).toBe(false);
      expect(widget("tokens-1")).toMatchObject({ x: 0, y: 0 });
      expect(announce).not.toHaveBeenCalled();
    });

    it("ignores arrow keys with Ctrl, other keys, and pinned widgets", () => {
      cell("tokens-1").dispatchEvent(new KeyboardEvent("keydown", { key: "ArrowRight", ctrlKey: true, bubbles: true }));
      press(cell("tokens-1"), "Enter");
      press(cell("pinned-1"), "ArrowLeft");

      expect(widget("tokens-1")).toMatchObject({ x: 0, y: 0 });
      expect(widget("pinned-1")).toMatchObject({ x: 16, y: 0 });
      expect(announce).not.toHaveBeenCalled();
    });

    it("passes the axe accessibility checks in edit mode", async () => {
      expect(await axe(fixture.nativeElement)).toHaveNoViolations();
    });
  });

  it("passes the axe accessibility checks", async () => {
    fixture.detectChanges();

    expect(await axe(fixture.nativeElement)).toHaveNoViolations();
  });
});
