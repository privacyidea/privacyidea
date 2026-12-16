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
import { AfterViewInit, Directive, ElementRef, inject, OnDestroy, Renderer2, signal } from "@angular/core";

const GAP = 8;
const PADDING = 16;
const EXTRA_MARGIN = 40;
// A host that shrinks (a flex item that gives up width before its neighbours do) marks itself with this and
// publishes the least width it needs, its reserved blocks, pinned items and trigger, in the second one.
const SHRINKS_ATTRIBUTE = "data-overflow-shrinks";
const MIN_WIDTH_ATTRIBUTE = "data-overflow-min-width";
// Width taken for a More trigger that measures 0, e.g. a host without one.
const FALLBACK_TRIGGER_WIDTH = 160;
const MAT_INTERNAL_SPANS = [
  "mat-mdc-button-touch-target",
  "mdc-button__label",
  "mat-mdc-focus-indicator",
  "mat-ripple"
];

function isActive(el: HTMLElement): boolean {
  return el.classList.contains("sub-nav-active") || el.classList.contains("nav-active");
}

function isDisabled(el: HTMLElement): boolean {
  return (el as HTMLButtonElement).disabled || el.getAttribute("aria-disabled") === "true";
}

function isVisible(el: HTMLElement): boolean {
  const style = window.getComputedStyle(el);
  return style.display !== "none" && style.visibility !== "hidden";
}

// An element laid out with display: contents has no box of its own and measures 0, so it counts as its children.
function getOuterWidth(el: HTMLElement): number {
  const style = window.getComputedStyle(el);
  if (style.display === "contents") {
    return (Array.from(el.children) as HTMLElement[]).filter(isVisible).reduce((sum, c) => sum + getOuterWidth(c), 0);
  }
  return el.offsetWidth + marginsOf(style);
}

function isItemTag(el: HTMLElement): boolean {
  return el.tagName === "BUTTON" || el.tagName === "A";
}

function marginsOf(style: CSSStyleDeclaration): number {
  return (parseFloat(style.marginLeft) || 0) + (parseFloat(style.marginRight) || 0);
}

// The width a block next to the items takes: a nested overflow row that shrinks takes its published minimum, which
// it keeps whatever width the flex layout gives it at the moment.
function getBlockWidth(el: HTMLElement): number {
  const min = el.getAttribute(MIN_WIDTH_ATTRIBUTE);
  if (el.hasAttribute(SHRINKS_ATTRIBUTE) && min !== null) {
    return parseFloat(min) + marginsOf(window.getComputedStyle(el));
  }
  return getOuterWidth(el);
}

// One item folded into the More menu: what the menu shows of a hidden original, and the original itself.
export interface OverflowNavItem {
  label: string;
  // Ligature of the original's icon, and its ms--/mdi-- classes for icons that are not ligatures.
  icon: string;
  iconClasses: string[];
  active: boolean;
  disabled: boolean;
  ariaCurrent: string | null;
  element: HTMLElement;
}

// Hides the items of a toolbar that do not fit and lists them in hiddenItems() for the host's More menu
// (app-overflow-more-menu), which the host places as a direct child marked data-overflow-more: last in the item
// wrapper, or before the spacer of a flat row.
@Directive({
  selector: "[appOverflowNav]",
  standalone: true,
  exportAs: "appOverflowNav"
})
export class OverflowNavDirective implements AfterViewInit, OnDestroy {
  // The originals the calculation hid, in their order, for the More menu of the host.
  readonly hiddenItems = signal<OverflowNavItem[]>([]);

  private el = inject(ElementRef<HTMLElement>);
  private renderer = inject(Renderer2);
  private resizeObserver: ResizeObserver | null = null;
  private mutationObserver: MutationObserver | null = null;
  private isCalculating = false;
  private initTimer: ReturnType<typeof setTimeout> | undefined;
  private hiddenOriginals: HTMLElement[] = [];

  private get container(): HTMLElement {
    return this.el.nativeElement;
  }

  // A host that shrinks has no padding of its own and no safety margin: its parent's flex layout gives it its width.
  private get shrinks(): boolean {
    return this.container.hasAttribute(SHRINKS_ATTRIBUTE);
  }

  private get spacer(): HTMLElement | null {
    return this.container.querySelector(".spacer");
  }

  // The element whose direct A/BUTTON children fold into the menu: a direct child marked with
  // data-overflow-items (e.g. a sub navigation landmark), else the host itself.
  private get itemsRoot(): HTMLElement {
    const wrapper = Array.from(this.container.children).find((el) => el.hasAttribute("data-overflow-items"));
    return (wrapper as HTMLElement | undefined) ?? this.container;
  }

  // The host's More trigger: a direct child of the item wrapper or of the host marked data-overflow-more. It is
  // looked up on every calculation, because the wrapper can be rendered anew.
  private get trigger(): HTMLElement | null {
    for (const root of [this.itemsRoot, this.container]) {
      const found = Array.from(root.children).find((el) => el.hasAttribute("data-overflow-more"));
      if (found) return found as HTMLElement;
    }
    return null;
  }

  ngAfterViewInit(): void {
    this.setupObservers();
    this.initTimer = setTimeout(() => this.calculateOverflow(), 50);
  }

  ngOnDestroy(): void {
    clearTimeout(this.initTimer);
    this.resizeObserver?.disconnect();
    this.mutationObserver?.disconnect();
  }

  private setupObservers(): void {
    this.resizeObserver = new ResizeObserver(() => {
      if (!this.isCalculating) {
        this.calculateOverflow();
      }
    });
    this.resizeObserver.observe(this.container);

    this.mutationObserver = new MutationObserver((mutations) => {
      if (this.isCalculating) return;
      const trigger = this.trigger;
      let needsOverflowRecalc = false;
      let needsDisabledRefresh = false;
      for (const m of mutations) {
        // The trigger's own DOM (its classes, its icon) changes with the menu, not with the items.
        if (trigger?.contains(m.target)) continue;
        if (m.type === "childList" && (m.addedNodes.length > 0 || m.removedNodes.length > 0)) {
          needsOverflowRecalc = true;
          continue;
        }
        if (m.type !== "attributes") continue;
        const el = m.target as HTMLElement;
        if (m.attributeName === "class") {
          if (el.tagName === "A" || el.tagName === "BUTTON") {
            const hadActive = (m.oldValue || "").includes("nav-active");
            const hasNow = (el.className || "").includes("nav-active");
            if (hadActive !== hasNow) needsOverflowRecalc = true;
          }
        } else if (m.attributeName === MIN_WIDTH_ATTRIBUTE) {
          // A nested row that shrinks published a new minimum; its own publication is not a change for itself.
          if (el !== this.container) needsOverflowRecalc = true;
        } else if (m.attributeName === "disabled" || m.attributeName === "aria-disabled") {
          if (el.tagName === "BUTTON" || el.tagName === "A") {
            needsDisabledRefresh = true;
          }
        }
      }
      if (needsOverflowRecalc) {
        this.calculateOverflow();
      } else if (needsDisabledRefresh) {
        this.publishHiddenItems();
      }
    });
    this.mutationObserver.observe(this.container, {
      childList: true,
      subtree: true,
      attributes: true,
      attributeFilter: ["class", "disabled", "aria-disabled", MIN_WIDTH_ATTRIBUTE],
      attributeOldValue: true
    });
  }

  private calculateOverflow(): void {
    if (this.isCalculating) return;
    this.isCalculating = true;
    this.hiddenOriginals = [];

    try {
      const buttons = this.getNavButtons();

      if (buttons.length === 0) {
        this.setTriggerVisible(false);
        return;
      }

      this.renderer.setStyle(this.container, "overflow", "visible");
      buttons.forEach((btn) => {
        this.renderer.removeStyle(btn, "display");
        this.renderer.removeClass(btn, "sub-overflow-hidden");
      });
      this.renderer.removeClass(this.container, "is-overflowing");
      this.setTriggerVisible(false);

      const containerWidth = this.container.clientWidth;
      const reservedWidth = this.measureReservedWidth(buttons[0]) + (this.shrinks ? 0 : EXTRA_MARGIN);
      const availableForButtons = containerWidth - reservedWidth;

      const totalWidth = buttons.reduce((sum, btn, i) => sum + btn.offsetWidth + (i > 0 ? GAP : 0), 0);

      let triggerWidth: number | undefined;
      if (this.shrinks) {
        triggerWidth = this.measureTriggerWidth();
        const pinnedWidth = buttons
          .filter((btn) => btn.hasAttribute("data-overflow-pinned"))
          .reduce((sum, btn) => sum + btn.offsetWidth + GAP, 0);
        this.publishMinWidth(reservedWidth + pinnedWidth + triggerWidth);
      }

      if (totalWidth <= availableForButtons) {
        this.renderer.setStyle(this.container, "overflow", "hidden");
        return;
      }

      triggerWidth ??= this.measureTriggerWidth();

      this.renderer.setStyle(this.container, "overflow", "hidden");

      const maxWidth = availableForButtons - triggerWidth;
      const visibleFlags = this.determineVisibleButtons(buttons, maxWidth);
      const hiddenButtons = buttons.filter((_, i) => !visibleFlags[i]);

      if (hiddenButtons.length > 0) {
        this.renderer.addClass(this.container, "is-overflowing");
        const focused = document.activeElement;
        hiddenButtons.forEach((btn) => {
          this.renderer.addClass(btn, "sub-overflow-hidden");
          this.renderer.setStyle(btn, "display", "none");
        });
        this.setTriggerVisible(true);
        // A focused item that folds away hands the focus to the More trigger instead of dropping it to the body.
        if (hiddenButtons.some((btn) => btn.contains(focused))) {
          this.trigger?.querySelector<HTMLElement>("button")?.focus();
        }
        this.hiddenOriginals = hiddenButtons;
      }
    } finally {
      this.publishHiddenItems();
      this.isCalculating = false;
    }
  }

  // The trigger is measured while it shows, as it will once items fold away.
  private measureTriggerWidth(): number {
    this.setTriggerVisible(true);
    const trigger = this.trigger;
    const width = (trigger && getOuterWidth(trigger)) || FALLBACK_TRIGGER_WIDTH;
    this.setTriggerVisible(false);
    return width;
  }

  // Written only on a change, because the parent row recalculates on every write.
  private publishMinWidth(min: number): void {
    const value = String(Math.ceil(min));
    if (this.container.getAttribute(MIN_WIDTH_ATTRIBUTE) !== value) {
      this.renderer.setAttribute(this.container, MIN_WIDTH_ATTRIBUTE, value);
    }
  }

  private measureReservedWidth(firstNavButton: HTMLElement): number {
    const padding = this.shrinks ? 0 : PADDING;
    let left = padding;
    const itemsRoot = this.itemsRoot;
    let el = this.container.firstElementChild as HTMLElement | null;
    while (
      el &&
      el !== firstNavButton &&
      el !== itemsRoot &&
      el !== this.trigger &&
      !el.classList.contains("spacer")
    ) {
      if (isVisible(el)) {
        left += getOuterWidth(el) + GAP;
      }
      el = el.nextElementSibling as HTMLElement | null;
    }
    // Blocks among or after the items that are not items themselves, e.g. a widget palette after the actions.
    let after = firstNavButton.nextElementSibling as HTMLElement | null;
    while (after && !after.classList.contains("spacer")) {
      if (!isItemTag(after) && after !== this.trigger && isVisible(after)) {
        left += getOuterWidth(after) + GAP;
      }
      after = after.nextElementSibling as HTMLElement | null;
    }
    // In an item wrapper, the blocks between the wrapper and the spacer sit next to the links as well.
    if (itemsRoot !== this.container) {
      let between = itemsRoot.nextElementSibling as HTMLElement | null;
      while (between && !between.classList.contains("spacer")) {
        if (isVisible(between)) {
          left += getBlockWidth(between) + GAP;
        }
        between = between.nextElementSibling as HTMLElement | null;
      }
    }

    let right = padding;
    const spacer = this.spacer;
    if (spacer) {
      let sibling = spacer.nextElementSibling as HTMLElement | null;
      while (sibling) {
        if (sibling !== this.trigger && isVisible(sibling)) {
          right += getOuterWidth(sibling) + GAP;
        }
        sibling = sibling.nextElementSibling as HTMLElement | null;
      }
    }

    return left + right;
  }
  private determineVisibleButtons(buttons: HTMLElement[], maxWidth: number): boolean[] {
    const visible = new Array(buttons.length).fill(false);
    let usedWidth = 0;
    const priorityIndices = new Set<number>();

    for (let i = 0; i < buttons.length; i++) {
      if (buttons[i].hasAttribute("data-overflow-pinned")) {
        const w = buttons[i].offsetWidth + GAP;
        if (usedWidth + w <= maxWidth) {
          usedWidth += w;
          visible[i] = true;
          priorityIndices.add(i);
        }
      }
    }

    const activeIndex = buttons.findIndex(isActive);
    if (activeIndex >= 0 && !priorityIndices.has(activeIndex)) {
      const w = buttons[activeIndex].offsetWidth + GAP;
      if (usedWidth + w <= maxWidth) {
        usedWidth += w;
        visible[activeIndex] = true;
        priorityIndices.add(activeIndex);
      }
      if (activeIndex > 0 && buttons[activeIndex].hasAttribute("data-overflow-child")) {
        const parentIndex = activeIndex - 1;
        if (!priorityIndices.has(parentIndex)) {
          const pw = buttons[parentIndex].offsetWidth + GAP;
          if (usedWidth + pw <= maxWidth) {
            usedWidth += pw;
            visible[parentIndex] = true;
            priorityIndices.add(parentIndex);
          }
        }
      }
    }

    for (let i = 0; i < buttons.length; i++) {
      if (priorityIndices.has(i)) continue;
      const w = buttons[i].offsetWidth + GAP;
      if (usedWidth + w <= maxWidth) {
        usedWidth += w;
        visible[i] = true;
      } else {
        break;
      }
    }

    return visible;
  }
  private setTriggerVisible(show: boolean): void {
    const trigger = this.trigger;
    if (!trigger) return;
    if (show) {
      this.renderer.removeClass(trigger, "overflow-more-hidden");
    } else {
      this.renderer.addClass(trigger, "overflow-more-hidden");
    }
  }

  private getNavButtons(): HTMLElement[] {
    const spacer = this.spacer;
    return (Array.from(this.itemsRoot.children) as HTMLElement[]).filter(
      (el) =>
        isItemTag(el) &&
        !el.hasAttribute("data-overflow-more") &&
        !el.closest(".spacer") &&
        (!spacer || !(spacer.compareDocumentPosition(el) & Node.DOCUMENT_POSITION_FOLLOWING))
    );
  }

  // Publishes what the menu shows of each hidden original, read anew, so a changed disabled state reaches the menu.
  private publishHiddenItems(): void {
    this.hiddenItems.set(this.hiddenOriginals.map((btn) => this.toItem(btn)));
  }

  private toItem(btn: HTMLElement): OverflowNavItem {
    const srcIcon = btn.querySelector("mat-icon");
    const iconClasses: string[] = [];
    srcIcon?.classList.forEach((cls: string) => {
      if (cls.startsWith("ms--") || cls.startsWith("mdi--")) {
        iconClasses.push(cls);
      }
    });
    return {
      label: this.extractButtonText(btn),
      icon: srcIcon?.textContent?.trim() || "",
      iconClasses,
      active: isActive(btn),
      disabled: isDisabled(btn),
      // The menu copy stands in for the current page's link, so it carries its aria-current as well.
      ariaCurrent: btn.getAttribute("aria-current") || (isActive(btn) ? "page" : null),
      element: btn
    };
  }

  private extractButtonText(btn: HTMLElement): string {
    for (const span of Array.from(btn.querySelectorAll("span"))) {
      if (MAT_INTERNAL_SPANS.some((cls) => span.classList.contains(cls))) continue;
      const text = span.textContent?.trim();
      if (text) return text;
    }
    const labelSpan = btn.querySelector(".mdc-button__label");
    if (labelSpan) {
      const textParts: string[] = [];
      for (const node of Array.from(labelSpan.childNodes)) {
        if (node.nodeType === Node.TEXT_NODE) {
          const text = node.textContent?.trim();
          if (text) textParts.push(text);
        }
      }
      if (textParts.length > 0) return textParts.join(" ");
    }
    const directText: string[] = [];
    for (const node of Array.from(btn.childNodes)) {
      if (node.nodeType === Node.TEXT_NODE) {
        const text = node.textContent?.trim();
        if (text) directText.push(text);
      }
    }
    if (directText.length > 0) return directText.join(" ");
    return btn.textContent?.trim() || "";
  }}
