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
import { provideZonelessChangeDetection } from "@angular/core";
import { ComponentFixture, TestBed } from "@angular/core/testing";
import { TestbedHarnessEnvironment } from "@angular/cdk/testing/testbed";
import { MATERIAL_ANIMATIONS } from "@angular/material/core";
import { MatMenuHarness } from "@angular/material/menu/testing";
import { OverflowNavItem } from "@components/shared/directives/overflow-nav/overflow-nav.directive";
import { axe } from "@testing/axe";
import { OverflowMoreMenuComponent } from "./overflow-more-menu.component";

// The originals the directive hid: buttons outside the component, as in a toolbar whose items folded away.
function createOriginals(labels: string[]): HTMLButtonElement[] {
  const row = document.createElement("div");
  row.className = "originals";
  document.body.appendChild(row);
  return labels.map((label) => {
    const button = document.createElement("button");
    button.type = "button";
    button.textContent = label;
    row.appendChild(button);
    return button;
  });
}

function toItem(element: HTMLElement, overrides: Partial<OverflowNavItem> = {}): OverflowNavItem {
  return {
    label: element.textContent?.trim() ?? "",
    icon: "",
    iconClasses: [],
    active: false,
    disabled: false,
    ariaCurrent: null,
    element,
    ...overrides
  };
}

const KEY_CODES: Record<string, number> = {
  Tab: 9,
  Enter: 13,
  Escape: 27,
  " ": 32,
  End: 35,
  Home: 36,
  ArrowUp: 38,
  ArrowDown: 40
};

// Presses a key on the focused element. The menu's key manager reads keyCode, which KeyboardEventInit of jsdom takes.
function press(key: string, target: Element | null = document.activeElement): void {
  const init = { key, keyCode: KEY_CODES[key], bubbles: true, cancelable: true } as KeyboardEventInit;
  (target ?? document.body).dispatchEvent(new KeyboardEvent("keydown", init));
}

describe("OverflowMoreMenuComponent", () => {
  let fixture: ComponentFixture<OverflowMoreMenuComponent>;
  let originals: HTMLButtonElement[];

  async function setup(items: OverflowNavItem[], inputs: Record<string, unknown> = {}) {
    TestBed.configureTestingModule({
      imports: [OverflowMoreMenuComponent],
      providers: [
        provideZonelessChangeDetection(),
        { provide: MATERIAL_ANIMATIONS, useValue: { animationsDisabled: true } }
      ]
    });
    fixture = TestBed.createComponent(OverflowMoreMenuComponent);
    fixture.componentRef.setInput("items", items);
    for (const [name, value] of Object.entries(inputs)) {
      fixture.componentRef.setInput(name, value);
    }
    fixture.detectChanges();
    await fixture.whenStable();
    const loader = TestbedHarnessEnvironment.documentRootLoader(fixture);
    const menu = await loader.getHarness(MatMenuHarness.with({ selector: ".overflow-more-btn" }));
    return { menu };
  }

  async function setItems(items: OverflowNavItem[]): Promise<void> {
    fixture.componentRef.setInput("items", items);
    fixture.detectChanges();
    await fixture.whenStable();
  }

  const trigger = () => fixture.nativeElement.querySelector(".overflow-more-btn") as HTMLButtonElement;
  const panel = () => document.querySelector(".mat-mdc-menu-panel") as HTMLElement | null;
  const menuItems = () => Array.from(document.querySelectorAll<HTMLElement>(".mat-mdc-menu-panel [mat-menu-item]"));
  const focusedText = () => document.activeElement?.textContent?.trim();

  // Opens the menu the way a keyboard does: the key marks the opening as a keyboard one, the button's activation
  // (the click the browser fires for Enter and Space) opens it, and the menu then focuses its first enabled item.
  async function openWithKey(key: string): Promise<void> {
    trigger().focus();
    press(key, trigger());
    trigger().click();
    fixture.detectChanges();
    await fixture.whenStable();
  }

  async function settle(): Promise<void> {
    fixture.detectChanges();
    await fixture.whenStable();
  }

  beforeEach(() => {
    originals = createOriginals(["Home", "Tokens", "Users", "Config"]);
  });

  afterEach(() => {
    fixture?.destroy();
    document.querySelectorAll(".originals").forEach((el) => el.remove());
  });

  describe("the trigger", () => {
    it("shows the more_horiz icon without a badge and the label More by default", async () => {
      await setup(originals.map((el) => toItem(el)));
      const icons = Array.from(trigger().querySelectorAll("mat-icon")).map((icon) => icon.textContent?.trim());
      expect(icons).toEqual(["more_horiz"]);
      expect(trigger().querySelector(".icon-badge")).toBeNull();
      expect(trigger().textContent).toContain("More");
    });

    it("shows the given icon with the given badge", async () => {
      await setup(
        originals.map((el) => toItem(el)),
        { icon: "menu", badgeIcon: "build" }
      );
      const icons = Array.from(trigger().querySelectorAll(".icon-badge mat-icon"));
      expect(icons.map((icon) => icon.textContent?.trim())).toEqual(["menu", "build"]);
      expect(icons[1].classList).toContain("icon-badge-overlay");
      expect(icons[1].classList).toContain("icon-badge-corner");
    });

    it("is a plain button built like the other composite icons, not a Material button", async () => {
      await setup(
        originals.map((el) => toItem(el)),
        { icon: "menu", badgeIcon: "build" }
      );
      const button = trigger();
      expect(button.tagName).toBe("BUTTON");
      expect(button.getAttribute("type")).toBe("button");
      expect(button.classList).toContain("overflow-more-btn");
      expect(button.classList).toContain("nav-button");
      // No Material button: its state layer paints the hover fill that shows as a disc behind the badge.
      expect(Array.from(button.classList).filter((cls) => /^(mat-mdc-button|mdc-button)/.test(cls))).toEqual([]);
      expect(button.querySelector(".mat-mdc-button-persistent-ripple, .mdc-button__label")).toBeNull();
      // The menu trigger and the name stay.
      expect(button.id).toBe(fixture.componentInstance.triggerId);
      expect(button.getAttribute("aria-haspopup")).toBe("menu");
      const shown = button.cloneNode(true) as HTMLElement;
      shown.querySelectorAll("[aria-hidden='true']").forEach((el) => el.remove());
      expect(shown.textContent?.trim()).toBe("More");
      // The badge: the base icon and the overlay icon in a span.icon-badge, a direct child of the button.
      const badge = button.querySelector(":scope > .icon-badge") as HTMLElement;
      expect(badge).toBeTruthy();
      const icons = Array.from(badge.children) as HTMLElement[];
      expect(icons.map((icon) => [icon.tagName, icon.textContent?.trim()])).toEqual([
        ["MAT-ICON", "menu"],
        ["MAT-ICON", "build"]
      ]);
      expect(icons[0].classList).not.toContain("icon-badge-overlay");
      expect(icons[1].classList).toContain("icon-badge-overlay");
    });

    it("stays in the DOM while there is nothing to fold", async () => {
      await setup([]);
      expect(trigger()).toBeTruthy();
    });
  });

  describe("accessibility", () => {
    it("names the trigger More and labels the panel by the trigger", async () => {
      const { menu } = await setup(originals.map((el) => toItem(el)));
      const named = trigger().cloneNode(true) as HTMLElement;
      named.querySelectorAll("[aria-hidden='true']").forEach((el) => el.remove());
      expect(trigger().getAttribute("aria-label")).toBeNull();
      expect(named.textContent?.trim()).toBe("More");
      expect(trigger().id).toBe(fixture.componentInstance.triggerId);

      await menu.open();
      expect(panel()?.getAttribute("aria-labelledby")).toBe(trigger().id);
      expect(await axe(fixture.nativeElement)).toHaveNoViolations();
    });

    it("names the trigger by its label when one is given and keeps the visible text More", async () => {
      await setup(
        originals.map((el) => toItem(el)),
        { label: "More dashboard actions" }
      );
      const shown = trigger().cloneNode(true) as HTMLElement;
      shown.querySelectorAll("[aria-hidden='true']").forEach((el) => el.remove());
      expect(trigger().getAttribute("aria-label")).toBe("More dashboard actions");
      expect(shown.textContent?.trim()).toBe("More");
    });

    it("names the trigger More when no label is given", async () => {
      await setup(originals.map((el) => toItem(el)));
      const shown = trigger().cloneNode(true) as HTMLElement;
      shown.querySelectorAll("[aria-hidden='true']").forEach((el) => el.remove());
      expect(trigger().hasAttribute("aria-label")).toBe(false);
      expect(shown.textContent?.trim()).toBe("More");
    });

    it("marks the trigger as a collapsed menu button", async () => {
      await setup(originals.map((el) => toItem(el)));
      expect(trigger().getAttribute("aria-haspopup")).toBe("menu");
      expect(trigger().getAttribute("aria-expanded")).toBe("false");
    });

    it("points aria-controls of the open trigger at the panel and keeps aria-expanded in step", async () => {
      const { menu } = await setup(originals.map((el) => toItem(el)));
      await menu.open();
      expect(trigger().getAttribute("aria-expanded")).toBe("true");
      expect(panel()?.id).toBeTruthy();
      expect(trigger().getAttribute("aria-controls")).toBe(panel()?.id);
      await menu.close();
      expect(trigger().getAttribute("aria-expanded")).toBe("false");
    });

    it("gives the panel the menu role and every item the menuitem role", async () => {
      const { menu } = await setup(originals.map((el) => toItem(el)));
      await menu.open();
      expect(panel()?.getAttribute("role")).toBe("menu");
      expect(menuItems().length).toBe(4);
      menuItems().forEach((item) => expect(item.getAttribute("role")).toBe("menuitem"));
    });

    it("gives the item of the current page aria-current page and the other items none", async () => {
      const { menu } = await setup([
        toItem(originals[0]),
        toItem(originals[1], { active: true, ariaCurrent: "page" }),
        toItem(originals[2])
      ]);
      await menu.open();
      const byText = (text: string) => menuItems().find((item) => item.textContent?.trim() === text);
      expect(byText("Tokens")?.getAttribute("aria-current")).toBe("page");
      expect(byText("Home")?.hasAttribute("aria-current")).toBe(false);
      expect(byText("Users")?.hasAttribute("aria-current")).toBe(false);
    });
  });

  describe("items", () => {
    it("shows one item per hidden original with its label and icon", async () => {
      const { menu } = await setup([
        toItem(originals[0], { icon: "home" }),
        toItem(originals[1], { icon: "", iconClasses: ["mdi--github"] })
      ]);
      await menu.open();
      const [home, tokens] = menuItems();
      expect(home.querySelector("mat-icon")?.textContent?.trim()).toBe("home");
      expect(home.textContent).toContain("Home");
      expect(tokens.querySelector("mat-icon")?.classList).toContain("mdi--github");
      expect(tokens.textContent).toContain("Tokens");
    });

    it("clicks the original when its item is chosen", async () => {
      const clicked = jest.fn();
      originals[2].addEventListener("click", clicked);
      const { menu } = await setup(originals.map((el) => toItem(el)));
      await menu.clickItem({ text: "Users" });
      expect(clicked).toHaveBeenCalledTimes(1);
    });

    it("disables the item of a disabled original", async () => {
      const { menu } = await setup([toItem(originals[0], { disabled: true }), toItem(originals[1])]);
      await menu.open();
      const items = await menu.getItems();
      expect(await items[0].isDisabled()).toBe(true);
      expect(await items[1].isDisabled()).toBe(false);
    });
  });

  describe("when the items run out", () => {
    it("closes the open menu and sets aria-expanded back to false", async () => {
      const { menu } = await setup(originals.map((el) => toItem(el)));
      await menu.open();
      expect(await menu.isOpen()).toBe(true);
      await setItems([]);
      expect(await menu.isOpen()).toBe(false);
      expect(trigger().getAttribute("aria-expanded")).toBe("false");
    });

    it("moves focus from the panel to the original of the focused item, not to the body", async () => {
      const { menu } = await setup(originals.map((el) => toItem(el)));
      await menu.open();
      const items = await menu.getItems();
      await items[1].focus();
      expect(await items[1].isFocused()).toBe(true);
      await setItems([]);
      expect(document.activeElement).not.toBe(document.body);
      expect(document.activeElement).toBe(originals[1]);
    });
  });

  describe("when the original of the focused item fits again", () => {
    it("closes the menu and moves focus to that original while other items still overflow", async () => {
      const { menu } = await setup(originals.map((el) => toItem(el)));
      await menu.open();
      const items = await menu.getItems();
      await items[0].focus();
      expect(await items[0].isFocused()).toBe(true);
      await setItems(originals.slice(1).map((el) => toItem(el)));
      expect(await menu.isOpen()).toBe(false);
      expect(trigger().getAttribute("aria-expanded")).toBe("false");
      expect(document.activeElement).not.toBe(document.body);
      expect(document.activeElement).toBe(originals[0]);
    });

    it("keeps the menu open when focus is not in the panel, even if the last focused item goes", async () => {
      const { menu } = await setup(originals.map((el) => toItem(el)));
      await menu.open();
      const items = await menu.getItems();
      await items[0].focus();
      expect(await items[0].isFocused()).toBe(true);
      // Focus then leaves the panel for the trigger, while the item focused last is still remembered.
      trigger().focus();
      expect(document.activeElement).toBe(trigger());
      expect(panel()?.contains(document.activeElement)).toBe(false);
      await setItems([toItem(originals[3])]);
      expect(await menu.isOpen()).toBe(true);
      expect(trigger().getAttribute("aria-expanded")).toBe("true");
      expect(document.activeElement).toBe(trigger());
    });
  });

  describe("keyboard", () => {
    it.each(["Enter", " "])("opens the menu with %p and focuses the first item", async (key) => {
      await setup(originals.map((el) => toItem(el)));
      await openWithKey(key);
      expect(trigger().getAttribute("aria-expanded")).toBe("true");
      expect(document.activeElement).toBe(menuItems()[0]);
      expect(focusedText()).toBe("Home");
    });

    it("skips a disabled first item when opening by keyboard", async () => {
      const row = createOriginals(["Archive", "Browse", "Compose"]);
      await setup([toItem(row[0], { disabled: true }), toItem(row[1]), toItem(row[2])]);
      await openWithKey("Enter");
      expect(focusedText()).toBe("Browse");
    });

    it("moves focus with ArrowDown and ArrowUp and wraps at both ends", async () => {
      await setup(originals.map((el) => toItem(el)));
      await openWithKey("Enter");
      const items = menuItems();
      press("ArrowDown");
      expect(document.activeElement).toBe(items[1]);
      press("ArrowUp");
      expect(document.activeElement).toBe(items[0]);
      press("ArrowUp");
      expect(document.activeElement).toBe(items[3]);
      press("ArrowDown");
      expect(document.activeElement).toBe(items[0]);
    });

    it("jumps to the last item with End and to the first with Home", async () => {
      await setup(originals.map((el) => toItem(el)));
      await openWithKey("Enter");
      const items = menuItems();
      press("End");
      expect(document.activeElement).toBe(items[3]);
      press("Home");
      expect(document.activeElement).toBe(items[0]);
    });

    it("closes the menu with Escape and returns focus to the trigger", async () => {
      const { menu } = await setup(originals.map((el) => toItem(el)));
      await openWithKey("Enter");
      press("ArrowDown");
      press("Escape");
      await settle();
      expect(await menu.isOpen()).toBe(false);
      expect(trigger().getAttribute("aria-expanded")).toBe("false");
      expect(document.activeElement).toBe(trigger());
    });

    it("closes the menu with Escape after a mouse opened it", async () => {
      const { menu } = await setup(originals.map((el) => toItem(el)));
      await menu.open();
      press("Escape", panel());
      await settle();
      expect(await menu.isOpen()).toBe(false);
      expect(document.activeElement).toBe(trigger());
    });

    it("closes the menu with Tab", async () => {
      const { menu } = await setup(originals.map((el) => toItem(el)));
      await openWithKey("Enter");
      press("Tab");
      await settle();
      expect(await menu.isOpen()).toBe(false);
      expect(trigger().getAttribute("aria-expanded")).toBe("false");
    });
  });
});
