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
import { AfterViewInit, Directive, ElementRef, inject, input, OnDestroy, Renderer2 } from "@angular/core";

const GAP = 8;
const PADDING = 16;
const EXTRA_MARGIN = 40;
const MAT_ICON_CLASSES = ["mat-icon", "notranslate", "material-icons", "mat-ligature-font"];
const MAT_INTERNAL_SPANS = [
  "mat-mdc-button-touch-target",
  "mdc-button__label",
  "mat-mdc-focus-indicator",
  "mat-ripple"
];

let nextMenuId = 0;

function isActive(el: HTMLElement): boolean {
  return el.classList.contains("sub-nav-active") || el.classList.contains("nav-active");
}

function isVisible(el: HTMLElement): boolean {
  const style = window.getComputedStyle(el);
  return style.display !== "none" && style.visibility !== "hidden";
}

function getOuterWidth(el: HTMLElement): number {
  const style = window.getComputedStyle(el);
  return el.offsetWidth + (parseFloat(style.marginLeft) || 0) + (parseFloat(style.marginRight) || 0);
}

@Directive({
  selector: "[appOverflowNav]",
  standalone: true
})
export class OverflowNavDirective implements AfterViewInit, OnDestroy {
  // Ligature of the "More" button's icon, and of an optional badge on it. A table's action row
  // passes "menu" with a "build" badge, the same icon as the actions trigger that replaces the row
  // once the table scrolls.
  readonly overflowNavIcon = input("more_horiz");
  readonly overflowNavBadgeIcon = input<string>();

  private el = inject(ElementRef<HTMLElement>);
  private renderer = inject(Renderer2);
  private resizeObserver: ResizeObserver | null = null;
  private mutationObserver: MutationObserver | null = null;
  private moreButton!: HTMLElement;
  private menuContainer!: HTMLElement;
  private isMenuOpen = false;
  private isCalculating = false;
  private unlisteners: (() => void)[] = [];
  private menuItemUnlisteners: (() => void)[] = [];
  private menuItemSources = new WeakMap<HTMLElement, HTMLElement>();

  private get container(): HTMLElement {
    return this.el.nativeElement;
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

  ngAfterViewInit(): void {
    this.createMoreButton();
    this.setupObservers();
    setTimeout(() => this.calculateOverflow(), 50);
  }

  ngOnDestroy(): void {
    this.resizeObserver?.disconnect();
    this.mutationObserver?.disconnect();
    [...this.unlisteners, ...this.menuItemUnlisteners].forEach((fn) => fn());
    this.menuContainer?.parentNode?.removeChild(this.menuContainer);
  }

  private listen(target: "window" | "document" | "body" | Element, event: string, handler: (e: Event) => void): void {
    this.unlisteners.push(this.renderer.listen(target, event, handler));
  }

  private createMatIcon(ligature: string, extraClasses: string[] = []): HTMLElement {
    const icon = this.renderer.createElement("mat-icon");
    for (const cls of [...MAT_ICON_CLASSES, ...extraClasses]) {
      this.renderer.addClass(icon, cls);
    }
    icon.textContent = ligature;
    return icon;
  }

  private createMoreButton(): void {
    this.moreButton = this.renderer.createElement("button");
    this.renderer.setAttribute(this.moreButton, "type", "button");
    this.renderer.setStyle(this.moreButton, "cursor", "pointer");
    this.renderer.setStyle(this.moreButton, "flex-shrink", "0");
    for (const cls of ["overflow-more-btn", "nav-button", "mdc-button", "mat-mdc-button", "overflow-more-hidden"]) {
      this.renderer.addClass(this.moreButton, cls);
    }
    const menuId = `overflow-nav-menu-${++nextMenuId}`;
    this.renderer.setAttribute(this.moreButton, "aria-haspopup", "menu");
    this.renderer.setAttribute(this.moreButton, "aria-expanded", "false");
    this.renderer.setAttribute(this.moreButton, "aria-controls", menuId);
    this.renderer.setAttribute(this.moreButton, "id", `${menuId}-trigger`);

    const icon = this.createMatIcon(this.overflowNavIcon());
    const badgeIcon = this.overflowNavBadgeIcon();
    if (badgeIcon) {
      const badge = this.renderer.createElement("span");
      this.renderer.addClass(badge, "icon-badge");
      this.renderer.appendChild(badge, icon);
      this.renderer.appendChild(badge, this.createMatIcon(badgeIcon, ["icon-badge-overlay", "icon-badge-corner"]));
      this.renderer.appendChild(this.moreButton, badge);
    } else {
      this.renderer.appendChild(this.moreButton, icon);
    }

    const label = this.renderer.createElement("span");
    label.textContent = $localize`:@@common.more:More`;
    this.renderer.appendChild(this.moreButton, label);

    this.menuContainer = this.renderer.createElement("div");
    this.renderer.addClass(this.menuContainer, "overflow-dropdown");
    this.renderer.setAttribute(this.menuContainer, "id", menuId);
    this.renderer.setAttribute(this.menuContainer, "role", "menu");
    this.renderer.setAttribute(this.menuContainer, "aria-labelledby", `${menuId}-trigger`);
    this.renderer.setStyle(this.menuContainer, "display", "none");

    this.listen(this.moreButton, "click", (e: Event) => {
      e.stopPropagation();
      this.toggleMenu();
    });
    this.listen(this.moreButton, "keydown", (e: Event) => this.onMoreButtonKeydown(e as KeyboardEvent));
    this.listen(this.menuContainer, "keydown", (e: Event) => this.onMenuKeydown(e as KeyboardEvent));
    this.listen("document", "click", () => {
      if (this.isMenuOpen) this.closeMenu();
    });

    this.placeMoreButton();
    this.renderer.appendChild(document.body, this.menuContainer);
  }

  // The More button closes the row of items: last in the item wrapper, else before the spacer. It is
  // checked again on every calculation, because the wrapper can be rendered anew.
  private placeMoreButton(): void {
    const itemsRoot = this.itemsRoot;
    if (itemsRoot !== this.container) {
      if (itemsRoot.lastElementChild !== this.moreButton) {
        this.renderer.appendChild(itemsRoot, this.moreButton);
      }
      return;
    }
    if (this.moreButton.parentElement === this.container) return;
    const spacer = this.spacer;
    if (spacer && spacer.parentElement === this.container) {
      this.renderer.insertBefore(this.container, this.moreButton, spacer);
    } else {
      this.renderer.appendChild(this.container, this.moreButton);
    }
  }

  private onMoreButtonKeydown(event: KeyboardEvent): void {
    if (event.key === "Enter" || event.key === " ") {
      event.preventDefault();
      if (this.isMenuOpen) {
        this.closeMenu();
      } else {
        this.openMenu();
        this.focusMenuItem(0);
      }
    } else if (event.key === "ArrowDown" || event.key === "ArrowUp") {
      event.preventDefault();
      if (!this.isMenuOpen) this.openMenu();
      this.focusMenuItem(event.key === "ArrowDown" ? 0 : -1);
    }
  }

  private onMenuKeydown(event: KeyboardEvent): void {
    const items = this.enabledMenuItems();
    const current = items.indexOf(document.activeElement as HTMLElement);
    switch (event.key) {
      case "ArrowDown":
        event.preventDefault();
        this.focusMenuItem(current < 0 ? 0 : (current + 1) % items.length);
        break;
      case "ArrowUp":
        event.preventDefault();
        this.focusMenuItem(current <= 0 ? -1 : current - 1);
        break;
      case "Home":
        event.preventDefault();
        this.focusMenuItem(0);
        break;
      case "End":
        event.preventDefault();
        this.focusMenuItem(-1);
        break;
      case "Escape":
        event.preventDefault();
        this.closeMenu();
        this.moreButton.focus();
        break;
      case "Tab":
        // Focus goes back to the More button first, so the browser's Tab continues from there
        // instead of from the menu at the end of the body.
        this.closeMenu();
        this.moreButton.focus();
        break;
    }
  }

  private enabledMenuItems(): HTMLElement[] {
    return (Array.from(this.menuContainer.children) as HTMLElement[]).filter(
      (item) => !(item as HTMLButtonElement).disabled
    );
  }

  /** Focuses the enabled menu item at `index`, counted from the end when negative. */
  private focusMenuItem(index: number): void {
    const items = this.enabledMenuItems();
    if (items.length === 0) return;
    items[index < 0 ? items.length + index : index]?.focus();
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
      let needsOverflowRecalc = false;
      let needsDisabledRefresh = false;
      for (const m of mutations) {
        if (m.type === "childList" && (m.addedNodes.length > 0 || m.removedNodes.length > 0)) {
          needsOverflowRecalc = true;
          continue;
        }
        if (m.type !== "attributes") continue;
        const el = m.target as HTMLElement;
        if (m.attributeName === "class") {
          if (el === this.moreButton) continue;
          if (el.tagName === "A" || el.tagName === "BUTTON") {
            const hadActive = (m.oldValue || "").includes("nav-active");
            const hasNow = (el.className || "").includes("nav-active");
            if (hadActive !== hasNow) needsOverflowRecalc = true;
          }
        } else if (m.attributeName === "disabled" || m.attributeName === "aria-disabled") {
          if (el.tagName === "BUTTON" || el.tagName === "A") {
            needsDisabledRefresh = true;
          }
        }
      }
      if (needsOverflowRecalc) {
        this.calculateOverflow();
      } else if (needsDisabledRefresh && this.isMenuOpen) {
        this.refreshMenuItemStates();
      }
    });
    this.mutationObserver.observe(this.container, {
      childList: true,
      subtree: true,
      attributes: true,
      attributeFilter: ["class", "disabled", "aria-disabled"],
      attributeOldValue: true
    });
  }

  private calculateOverflow(): void {
    if (this.isCalculating) return;
    this.isCalculating = true;

    try {
      this.placeMoreButton();
      const buttons = this.getNavButtons();

      if (buttons.length === 0) {
        this.setMoreButtonVisible(false);
        this.closeMenu();
        return;
      }

      this.renderer.setStyle(this.container, "overflow", "visible");
      buttons.forEach((btn) => {
        this.renderer.removeStyle(btn, "display");
        this.renderer.removeClass(btn, "sub-overflow-hidden");
      });
      this.renderer.removeClass(this.container, "is-overflowing");
      this.setMoreButtonVisible(false);

      const containerWidth = this.container.clientWidth;
      const reservedWidth = this.measureReservedWidth(buttons[0]) + EXTRA_MARGIN;
      const availableForButtons = containerWidth - reservedWidth;

      const totalWidth = buttons.reduce((sum, btn, i) => sum + btn.offsetWidth + (i > 0 ? GAP : 0), 0);

      if (totalWidth <= availableForButtons) {
        this.renderer.setStyle(this.container, "overflow", "hidden");
        return;
      }

      this.setMoreButtonVisible(true);
      const moreButtonWidth = getOuterWidth(this.moreButton) || 160;
      this.setMoreButtonVisible(false);

      this.renderer.setStyle(this.container, "overflow", "hidden");

      const maxWidth = availableForButtons - moreButtonWidth;
      const visibleFlags = this.determineVisibleButtons(buttons, maxWidth);
      const hiddenButtons = buttons.filter((_, i) => !visibleFlags[i]);

      if (hiddenButtons.length > 0) {
        this.renderer.addClass(this.container, "is-overflowing");
        hiddenButtons.forEach((btn) => {
          this.renderer.addClass(btn, "sub-overflow-hidden");
          this.renderer.setStyle(btn, "display", "none");
        });
        this.setMoreButtonVisible(true);
        this.updateMenuContent(hiddenButtons);
      } else {
        this.closeMenu();
      }
    } finally {
      this.isCalculating = false;
    }
  }

  private measureReservedWidth(firstNavButton: HTMLElement): number {
    let left = PADDING;
    const itemsRoot = this.itemsRoot;
    let el = this.container.firstElementChild as HTMLElement | null;
    while (
      el &&
      el !== firstNavButton &&
      el !== itemsRoot &&
      el !== this.moreButton &&
      !el.classList.contains("spacer")
    ) {
      if (isVisible(el)) {
        left += getOuterWidth(el) + GAP;
      }
      el = el.nextElementSibling as HTMLElement | null;
    }

    let right = PADDING;
    const spacer = this.spacer;
    if (spacer) {
      let sibling = spacer.nextElementSibling as HTMLElement | null;
      while (sibling) {
        if (sibling !== this.moreButton && sibling !== this.menuContainer && isVisible(sibling)) {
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

  private setMoreButtonVisible(show: boolean): void {
    if (show) {
      this.renderer.removeClass(this.moreButton, "overflow-more-hidden");
    } else {
      this.renderer.addClass(this.moreButton, "overflow-more-hidden");
    }
  }

  private getNavButtons(): HTMLElement[] {
    const spacer = this.spacer;
    return (Array.from(this.itemsRoot.children) as HTMLElement[]).filter(
      (el) =>
        el !== this.moreButton &&
        (el.tagName === "BUTTON" || el.tagName === "A") &&
        !el.classList.contains("overflow-more-btn") &&
        !el.closest(".spacer") &&
        (!spacer || !(spacer.compareDocumentPosition(el) & Node.DOCUMENT_POSITION_FOLLOWING))
    );
  }

  private updateMenuContent(hiddenButtons: HTMLElement[]): void {
    this.menuItemUnlisteners.forEach((fn) => fn());
    this.menuItemUnlisteners = [];
    this.menuContainer.innerHTML = "";

    for (const btn of hiddenButtons) {
      const menuItem = this.renderer.createElement("button");
      this.renderer.setAttribute(menuItem, "type", "button");
      this.renderer.setAttribute(menuItem, "role", "menuitem");
      this.renderer.setAttribute(menuItem, "tabindex", "-1");
      const current = btn.getAttribute("aria-current");
      if (current) {
        this.renderer.setAttribute(menuItem, "aria-current", current);
      }
      this.renderer.setStyle(menuItem, "text-decoration", "none");
      this.renderer.addClass(menuItem, "overflow-menu-item");
      if (isActive(btn)) {
        this.renderer.addClass(menuItem, "overflow-menu-item-active");
      }
      this.menuItemSources.set(menuItem, btn);
      this.applyDisabledState(menuItem, btn);

      const srcIcon = btn.querySelector("mat-icon");
      if (srcIcon) {
        const customClasses: string[] = [];
        srcIcon.classList.forEach((cls: string) => {
          if (cls.startsWith("ms--") || cls.startsWith("mdi--")) {
            customClasses.push(cls);
          }
        });
        this.renderer.appendChild(menuItem, this.createMatIcon(srcIcon.textContent?.trim() || "", customClasses));
      }

      const label = this.renderer.createElement("span");
      label.textContent = this.extractButtonText(btn);
      this.renderer.appendChild(menuItem, label);

      this.menuItemUnlisteners.push(
        this.renderer.listen(menuItem, "click", (e: Event) => {
          e.stopPropagation();
          if (this.isButtonDisabled(btn)) return;
          const focusWasInMenu = this.menuContainer.contains(document.activeElement);
          btn.click();
          this.closeMenu();
          const active = document.activeElement;
          if (focusWasInMenu && (!active || active === document.body || this.menuContainer.contains(active))) {
            this.moreButton.focus();
          }
        })
      );

      this.renderer.appendChild(this.menuContainer, menuItem);
    }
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
  }

  private toggleMenu(): void {
    if (this.isMenuOpen) {
      this.closeMenu();
    } else {
      this.openMenu();
    }
  }

  private openMenu(): void {
    this.refreshMenuItemStates();
    const rect = this.moreButton.getBoundingClientRect();
    this.renderer.setStyle(this.menuContainer, "position", "fixed");
    this.renderer.setStyle(this.menuContainer, "top", `${rect.bottom + 4}px`);
    this.renderer.setStyle(this.menuContainer, "left", `${rect.left}px`);
    this.renderer.setStyle(this.menuContainer, "display", "block");
    this.renderer.setAttribute(this.moreButton, "aria-expanded", "true");
    this.isMenuOpen = true;
  }

  private isButtonDisabled(btn: HTMLElement): boolean {
    return (btn as HTMLButtonElement).disabled || btn.getAttribute("aria-disabled") === "true";
  }

  private applyDisabledState(menuItem: HTMLElement, btn: HTMLElement): void {
    if (this.isButtonDisabled(btn)) {
      this.renderer.setAttribute(menuItem, "disabled", "");
      this.renderer.setAttribute(menuItem, "aria-disabled", "true");
      this.renderer.addClass(menuItem, "overflow-menu-item-disabled");
    } else {
      this.renderer.removeAttribute(menuItem, "disabled");
      this.renderer.removeAttribute(menuItem, "aria-disabled");
      this.renderer.removeClass(menuItem, "overflow-menu-item-disabled");
    }
  }

  private refreshMenuItemStates(): void {
    for (const item of Array.from(this.menuContainer.children) as HTMLElement[]) {
      const src = this.menuItemSources.get(item);
      if (src) this.applyDisabledState(item, src);
    }
  }

  private closeMenu(): void {
    this.renderer.setStyle(this.menuContainer, "display", "none");
    this.renderer.setAttribute(this.moreButton, "aria-expanded", "false");
    this.isMenuOpen = false;
  }
}
