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
import { CdkDrag, CdkDragEnd, CdkDragMove, CdkDragStart } from "@angular/cdk/drag-drop";
import { MatIcon } from "@angular/material/icon";
import {
  afterNextRender,
  afterRenderEffect,
  Component,
  computed,
  ElementRef,
  inject,
  Injector,
  OnDestroy,
  signal,
  viewChild
} from "@angular/core";
import { WidgetFrameComponent } from "@components/dashboard/widget-frame/widget-frame.component";
import { DASHBOARD_COLUMNS, DashboardWidget, WidgetInstance, WidgetSize } from "@models/dashboard";
import { DashboardLayoutService, DashboardLayoutServiceInterface } from "@services/dashboard/dashboard-layout.service";
import { WidgetRegistryService, WidgetRegistryServiceInterface } from "@services/dashboard/widget-registry.service";
import {
  PendingChangesService,
  PendingChangesServiceInterface
} from "@services/pending-changes/pending-changes.service";

interface FieldRect {
  x: number;
  y: number;
  cols: number;
  rows: number;
}

type ResizeDir = "e" | "s" | "se";

interface ResizeState {
  id: string;
  dir: ResizeDir;
  startX: number;
  startY: number;
  startCols: number;
  startRows: number;
  rect: FieldRect;
  pitchX: number;
  pitchY: number;
}

interface ResizePreview {
  id: string;
  cols: number;
  rows: number;
  valid: boolean;
}

interface DragState {
  id: string;
  widget: WidgetInstance;
  element: HTMLElement;
  startScrollTop: number;
}

type DragTarget = FieldRect & { valid: boolean };

const ARROW_STEPS: Record<string, [number, number]> = {
  ArrowLeft: [-1, 0],
  ArrowRight: [1, 0],
  ArrowUp: [0, -1],
  ArrowDown: [0, 1]
};

@Component({
  selector: "app-dashboard",
  standalone: true,
  imports: [CdkDrag, MatIcon, WidgetFrameComponent],
  templateUrl: "./dashboard.component.html",
  styleUrl: "./dashboard.component.scss"
})
export class DashboardComponent implements OnDestroy {
  protected readonly layoutService: DashboardLayoutServiceInterface = inject(DashboardLayoutService);
  private readonly registry: WidgetRegistryServiceInterface = inject(WidgetRegistryService);
  private readonly pendingChanges: PendingChangesServiceInterface = inject(PendingChangesService);
  private readonly announcer = inject(LiveAnnouncer);
  private readonly injector = inject(Injector);
  protected readonly widgets = this.layoutService.widgets;
  protected readonly keyboardHintId = "dashboard-keyboard-hint";

  private resizeState: ResizeState | null = null;
  protected readonly resizePreview = signal<ResizePreview | null>(null);

  protected readonly columns = DASHBOARD_COLUMNS;
  protected readonly rowHeight = 40;
  protected readonly gap = 16;

  private readonly field = viewChild.required<ElementRef<HTMLElement>>("field");
  private readonly fieldScroll = viewChild.required<ElementRef<HTMLElement>>("fieldScroll");
  private dragState: DragState | null = null;

  protected readonly dragTarget = signal<DragTarget | null>(null);

  protected readonly atBottom = signal(true);

  private readonly viewportBottom = signal(0);

  private readonly trailingRows = 4;

  constructor() {
    this.layoutService.pruneForbiddenWidgets();
    afterRenderEffect(() => {
      this.fieldHeight();
      this.widgets();
      this.updateScrollMetrics();
    });
  }

  protected readonly rowCount = computed(() => {
    const maxBottom = this.widgets().reduce((bottom, widget) => Math.max(bottom, widget.y + widget.rows), 0);
    if (!this.layoutService.editMode()) {
      return maxBottom;
    }
    const visibleRows = Math.ceil(this.viewportBottom() / (this.rowHeight + this.gap));
    return Math.max(maxBottom + this.trailingRows, visibleRows + this.trailingRows);
  });

  protected readonly fieldHeight = computed(() => this.heightPx(this.rowCount()));

  protected anchorBackgroundSize(): string {
    return `calc((100% + ${this.gap}px) / ${this.columns}) ${this.rowHeight + this.gap}px`;
  }

  protected leftCss(x: number): string {
    return `calc(${x} * ((100% - ${(this.columns - 1) * this.gap}px) / ${this.columns} + ${this.gap}px))`;
  }

  protected widthCss(cols: number): string {
    return `calc(${cols} * (100% - ${(this.columns - 1) * this.gap}px) / ${this.columns} + ${(cols - 1) * this.gap}px)`;
  }

  protected topPx(y: number): number {
    return y * (this.rowHeight + this.gap);
  }

  protected heightPx(rows: number): number {
    return rows * this.rowHeight + (rows - 1) * this.gap;
  }

  protected onDragStarted(widget: WidgetInstance, event: CdkDragStart): void {
    this.dragState = {
      id: widget.id,
      widget,
      element: event.source.element.nativeElement,
      startScrollTop: this.fieldScroll().nativeElement.scrollTop
    };
  }

  protected onFieldScroll(): void {
    this.updateScrollMetrics();
    const state = this.dragState;
    if (!state) {
      return;
    }
    const delta = this.fieldScroll().nativeElement.scrollTop - state.startScrollTop;
    state.element.style.translate = `0 ${delta}px`;
    const target = this.targetRect(state.widget, state.element);
    this.dragTarget.set({ ...target, valid: !this.collides(target, state.id) });
  }

  private updateScrollMetrics(): void {
    const el = this.fieldScroll().nativeElement;
    this.viewportBottom.set(el.scrollTop + el.clientHeight);
    this.atBottom.set(el.scrollHeight - el.scrollTop - el.clientHeight <= 1);
    this.layoutService.insertRow.set(Math.floor(el.scrollTop / (this.rowHeight + this.gap)));
  }

  protected onDragMoved(widget: WidgetInstance, event: CdkDragMove): void {
    const target = this.targetRect(widget, event.source.element.nativeElement);
    this.dragTarget.set({ ...target, valid: !this.collides(target, widget.id) });
  }

  protected onDragEnded(widget: WidgetInstance, event: CdkDragEnd): void {
    const target = this.targetRect(widget, event.source.element.nativeElement);
    this.dragTarget.set(null);
    if (this.dragState) {
      this.dragState.element.style.translate = "";
      this.dragState = null;
    }
    event.source.reset();
    if (!this.collides(target, widget.id)) {
      this.layoutService.moveWidgetTo(widget.id, target.x, target.y);
    }
  }

  private targetRect(widget: WidgetInstance, element: HTMLElement): FieldRect {
    const fieldRect = this.field().nativeElement.getBoundingClientRect();
    const rect = element.getBoundingClientRect();
    const pitchX = (fieldRect.width + this.gap) / this.columns;
    const pitchY = this.rowHeight + this.gap;
    const x = Math.min(Math.max(Math.round((rect.left - fieldRect.left) / pitchX), 0), this.columns - widget.cols);
    const y = Math.max(Math.round((rect.top - fieldRect.top) / pitchY), 0);
    return { x, y, cols: widget.cols, rows: widget.rows };
  }

  protected onResizeStart(widget: WidgetInstance, dir: ResizeDir, event: PointerEvent): void {
    event.preventDefault();
    event.stopPropagation();
    (event.target as HTMLElement).setPointerCapture(event.pointerId);

    const fieldRect = this.field().nativeElement.getBoundingClientRect();
    this.resizeState = {
      id: widget.id,
      dir,
      startX: event.clientX,
      startY: event.clientY,
      startCols: widget.cols,
      startRows: widget.rows,
      rect: { x: widget.x, y: widget.y, cols: widget.cols, rows: widget.rows },
      pitchX: (fieldRect.width + this.gap) / this.columns,
      pitchY: this.rowHeight + this.gap
    };
  }

  protected onResizeMove(event: PointerEvent): void {
    const state = this.resizeState;
    if (!state) {
      return;
    }
    const widget = this.widgets().find((candidate) => candidate.id === state.id);
    if (!widget) {
      return;
    }
    const { min, max } = this.constraintsFor(widget);
    let cols = state.startCols;
    let rows = state.startRows;
    if (state.dir !== "s") {
      const deltaCols = Math.round((event.clientX - state.startX) / state.pitchX);
      cols = Math.min(Math.max(state.startCols + deltaCols, min.cols), max.cols);
    }
    if (state.dir !== "e") {
      const deltaRows = Math.round((event.clientY - state.startY) / state.pitchY);
      rows = Math.min(Math.max(state.startRows + deltaRows, min.rows), max.rows);
    }
    const target: FieldRect = { x: state.rect.x, y: state.rect.y, cols, rows };
    this.resizePreview.set({ id: state.id, cols, rows, valid: !this.collides(target, state.id) });
  }

  protected isPinned(widget: WidgetInstance): boolean {
    return this.registry.get(widget.type)?.pinned ?? false;
  }

  /** In edit mode a widget that is not pinned takes the focus, so it can be moved and resized by keyboard. */
  protected isKeyboardMovable(widget: WidgetInstance): boolean {
    return this.layoutService.editMode() && !this.isPinned(widget);
  }

  protected widgetTitle(widget: WidgetInstance): string {
    return this.registry.get(widget.type)?.title ?? widget.type;
  }

  /**
   * Arrow keys move the focused widget by one grid cell, past widgets in the way; Shift + Arrow keys make it wider,
   * narrower, taller or shorter by one cell. Keys pressed on a control inside the widget are left to that control.
   */
  protected onWidgetKeydown(widget: WidgetInstance, event: KeyboardEvent): void {
    const step = ARROW_STEPS[event.key];
    if (!step || event.target !== event.currentTarget || event.altKey || event.ctrlKey || event.metaKey) {
      return;
    }
    if (!this.isKeyboardMovable(widget)) {
      return;
    }
    event.preventDefault();
    const [dx, dy] = step;
    if (event.shiftKey) {
      this.resizeByKey(widget, dx, dy);
    } else {
      this.moveByKey(widget, dx, dy);
    }
    const element = event.currentTarget as HTMLElement;
    afterNextRender(() => this.revealWidget(element), { injector: this.injector });
  }

  /**
   * Scrolls a widget the keyboard moved or resized into view, its focus ring included (the field's scroll padding). A
   * widget taller than the visible field shows its top, with its title; "nearest" would line up its bottom edge.
   */
  private revealWidget(element: HTMLElement): void {
    const scroller = this.fieldScroll().nativeElement;
    const style = getComputedStyle(scroller);
    const padding = (parseFloat(style.scrollPaddingTop) || 0) + (parseFloat(style.scrollPaddingBottom) || 0);
    const room = scroller.clientHeight - padding;
    element.scrollIntoView?.({ block: element.offsetHeight > room ? "start" : "nearest" });
  }

  private moveByKey(widget: WidgetInstance, dx: number, dy: number): void {
    const title = this.widgetTitle(widget);
    // The field grows downwards, so a widget can move down below the last widget.
    const maxY = this.widgets().reduce((bottom, other) => Math.max(bottom, other.y + this.effectiveRows(other)), 0);
    const cols = this.effectiveCols(widget);
    const rows = this.effectiveRows(widget);
    let x = widget.x + dx;
    let y = widget.y + dy;
    while (x >= 0 && x + cols <= this.columns && y >= 0 && y <= maxY) {
      if (!this.collides({ x, y, cols, rows }, widget.id, true)) {
        this.layoutService.moveWidgetTo(widget.id, x, y);
        void this.announcer.announce(
          $localize`:@@dashboard.widgetMovedTo:${title}:title: moved to column ${x + 1}:column:, row ${y + 1}:row:`,
          "polite"
        );
        return;
      }
      x += dx;
      y += dy;
    }
    void this.announcer.announce(
      $localize`:@@dashboard.widgetCannotMove:${title}:title: cannot move further`,
      "polite"
    );
  }

  private resizeByKey(widget: WidgetInstance, dx: number, dy: number): void {
    const title = this.widgetTitle(widget);
    const { min, max } = this.constraintsFor(widget);
    const currentCols = this.effectiveCols(widget);
    const currentRows = this.effectiveRows(widget);
    const cols = Math.min(Math.max(currentCols + dx, min.cols), max.cols);
    const rows = Math.min(Math.max(currentRows + dy, min.rows), max.rows);
    if (cols === currentCols && rows === currentRows) {
      // The width is also capped by the right edge of the field, which can come before the type's maximum width.
      // The height has no such edge, since the field grows downwards.
      const typeMaxCols = this.registry.get(widget.type)?.maxSize.cols ?? this.columns;
      let message: string;
      if (dx > 0 && cols < typeMaxCols) {
        message = $localize`:@@dashboard.widgetReachesEdge:${title}:title: cannot grow further, it reaches the edge of the dashboard`;
      } else if (dx + dy > 0) {
        message = $localize`:@@dashboard.widgetMaximumSize:${title}:title: has reached its maximum size`;
      } else {
        message = $localize`:@@dashboard.widgetMinimumSize:${title}:title: has reached its minimum size`;
      }
      void this.announcer.announce(message, "polite");
      return;
    }
    if (this.collides({ x: widget.x, y: widget.y, cols, rows }, widget.id, true)) {
      void this.announcer.announce(
        $localize`:@@dashboard.widgetResizeBlocked:${title}:title: cannot grow, another widget is in the way`,
        "polite"
      );
      return;
    }
    this.layoutService.resizeWidget(widget.id, cols, rows);
    void this.announcer.announce(
      $localize`:@@dashboard.widgetResizedTo:${title}:title: ${cols}:cols: columns wide, ${rows}:rows: rows high`,
      "polite"
    );
  }

  private constraintsFor(widget: WidgetInstance): { min: WidgetSize; max: WidgetSize } {
    const widgetType = this.registry.get(widget.type);
    if (widgetType?.pinned) {
      return { min: widgetType.defaultSize, max: widgetType.defaultSize };
    }
    const floor = DashboardWidget.minSize;
    return {
      min: {
        cols: Math.max(widgetType?.minSize.cols ?? 0, floor.cols),
        rows: Math.max(widgetType?.minSize.rows ?? 0, floor.rows)
      },
      max: {
        cols: Math.min(widgetType?.maxSize.cols ?? this.columns, this.columns - widget.x),
        rows: widgetType?.maxSize.rows ?? Infinity
      }
    };
  }

  protected onResizeEnd(): void {
    const preview = this.resizePreview();
    this.resizeState = null;
    this.resizePreview.set(null);
    if (preview?.valid) {
      this.layoutService.resizeWidget(preview.id, preview.cols, preview.rows);
    }
  }

  protected effectiveCols(widget: WidgetInstance): number {
    const preview = this.resizePreview();
    const cols = preview?.id === widget.id ? preview.cols : widget.cols;
    const { min, max } = this.constraintsFor(widget);
    return Math.min(Math.max(cols, min.cols), max.cols);
  }

  protected effectiveRows(widget: WidgetInstance): number {
    const preview = this.resizePreview();
    const rows = preview?.id === widget.id ? preview.rows : widget.rows;
    const { min, max } = this.constraintsFor(widget);
    return Math.min(Math.max(rows, min.rows), max.rows);
  }

  protected isResizingInvalid(widget: WidgetInstance): boolean {
    const preview = this.resizePreview();
    return preview?.id === widget.id && !preview.valid;
  }

  /** With `rendered`, other widgets occupy the clamped size they are drawn with instead of the stored one. */
  private collides(rect: FieldRect, excludeId: string, rendered = false): boolean {
    return this.widgets().some((other) => {
      const cols = rendered ? this.effectiveCols(other) : other.cols;
      const rows = rendered ? this.effectiveRows(other) : other.rows;
      return (
        other.id !== excludeId &&
        rect.x < other.x + cols &&
        rect.x + rect.cols > other.x &&
        rect.y < other.y + rows &&
        rect.y + rect.rows > other.y
      );
    });
  }

  ngOnDestroy(): void {
    if (this.layoutService.editMode()) {
      this.layoutService.cancelEdit();
    }
    this.pendingChanges.clearAllRegistrations();
  }
}
