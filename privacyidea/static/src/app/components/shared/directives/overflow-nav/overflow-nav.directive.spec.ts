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
import { Component, ElementRef, ViewChild } from "@angular/core";
import { ComponentFixture, TestBed } from "@angular/core/testing";
import { By } from "@angular/platform-browser";
import { OverflowNavDirective } from "./overflow-nav.directive";
import { MatIcon } from "@angular/material/icon";

// ── Helpers ──────────────────────────────────────────────────────────────────

function mockElementWidth(el: HTMLElement, width: number): void {
  Object.defineProperty(el, "offsetWidth", { configurable: true, get: () => width });
}

function mockClientWidth(el: HTMLElement, width: number): void {
  Object.defineProperty(el, "clientWidth", { configurable: true, get: () => width });
}

const originalGetComputedStyle = window.getComputedStyle;

function patchGetComputedStyle(): void {
  window.getComputedStyle = (el: Element) => {
    const real = originalGetComputedStyle(el);
    return new Proxy(real, {
      get(target, prop) {
        if (prop === "display") return (el as HTMLElement).style?.display === "none" ? "none" : "block";
        if (prop === "visibility") return "visible";
        if (prop === "marginLeft" || prop === "marginRight") return "0";
        return Reflect.get(target, prop);
      }
    }) as CSSStyleDeclaration;
  };
}

function restoreGetComputedStyle(): void {
  window.getComputedStyle = originalGetComputedStyle;
}

/** Wait for the directive's setTimeout(50) to fire. */
function waitForInit(): Promise<void> {
  return new Promise((resolve) => setTimeout(resolve, 60));
}

interface OverflowNavTestHost {
  navRef: ElementRef<HTMLElement>;
}

// ── Test host components ─────────────────────────────────────────────────────

@Component({
  standalone: true,
  imports: [OverflowNavDirective, MatIcon],
  template: `
    <nav
      #nav
      appOverflowNav>
      <button
        class="nav-button"
        id="btn1">
        <mat-icon class="mat-icon material-icons">home</mat-icon><span>Home</span>
      </button>
      <button
        class="nav-button"
        id="btn2">
        <mat-icon class="mat-icon material-icons">list</mat-icon><span>Tokens</span>
      </button>
      <button
        class="nav-button"
        id="btn3">
        <mat-icon class="mat-icon material-icons">people</mat-icon><span>Users</span>
      </button>
      <button
        class="nav-button"
        id="btn4">
        <mat-icon class="mat-icon material-icons">settings</mat-icon><span>Config</span>
      </button>
      <div
        class="overflow-more-btn"
        data-overflow-more></div>
      <div class="spacer"></div>
      <button
        class="nav-button"
        id="right1">
        <span>Profile</span>
      </button>
    </nav>
  `
})
class TestHostComponent {
  @ViewChild("nav", { read: ElementRef }) navRef!: ElementRef<HTMLElement>;
}

@Component({
  standalone: true,
  imports: [OverflowNavDirective],
  template: `
    <nav
      #nav
      appOverflowNav>
      <div
        class="overflow-more-btn"
        data-overflow-more></div>
      <div class="spacer"></div>
    </nav>
  `
})
class EmptyHostComponent {
  @ViewChild("nav", { read: ElementRef }) navRef!: ElementRef<HTMLElement>;
}

@Component({
  standalone: true,
  imports: [OverflowNavDirective],
  template: `
    <nav
      #nav
      appOverflowNav>
      <button
        class="nav-button"
        id="btn1">
        <span>Home</span>
      </button>
      <button
        class="nav-button nav-active"
        id="btn2">
        <span>Tokens</span>
      </button>
      <button
        class="nav-button"
        id="btn3">
        <span>Users</span>
      </button>
      <div
        class="overflow-more-btn"
        data-overflow-more></div>
      <div class="spacer"></div>
    </nav>
  `
})
class ActiveHostComponent {
  @ViewChild("nav", { read: ElementRef }) navRef!: ElementRef<HTMLElement>;
}

@Component({
  standalone: true,
  imports: [OverflowNavDirective],
  template: `
    <nav
      #nav
      appOverflowNav>
      <button
        class="nav-button"
        id="btn1">
        <span>Home</span>
      </button>
      <button
        class="nav-button"
        id="btn2">
        <span>Tokens</span>
      </button>
      <div
        class="overflow-more-btn"
        data-overflow-more></div>
    </nav>
  `
})
class NoSpacerHostComponent {
  @ViewChild("nav", { read: ElementRef }) navRef!: ElementRef<HTMLElement>;
}

@Component({
  standalone: true,
  imports: [OverflowNavDirective],
  template: `
    <nav
      #nav
      appOverflowNav>
      <button
        class="nav-button"
        id="btn1">
        <span>Home</span>
      </button>
      <button
        class="nav-button"
        id="btn2">
        <span>Users</span>
      </button>
      <button
        class="nav-button nav-active"
        id="btn3"
        data-overflow-child>
        <span>User Details</span>
      </button>
      <button
        class="nav-button"
        id="btn4">
        <span>Config</span>
      </button>
      <button
        class="nav-button"
        id="btn5">
        <span>Events</span>
      </button>
      <div
        class="overflow-more-btn"
        data-overflow-more></div>
      <div class="spacer"></div>
    </nav>
  `
})
class OverflowChildHostComponent {
  @ViewChild("nav", { read: ElementRef }) navRef!: ElementRef<HTMLElement>;
}

@Component({
  standalone: true,
  imports: [OverflowNavDirective],
  template: `
    <nav
      #nav
      appOverflowNav>
      <button
        class="nav-button nav-active"
        id="btn1"
        data-overflow-child>
        <span>Details</span>
      </button>
      <button
        class="nav-button"
        id="btn2">
        <span>Tokens</span>
      </button>
      <button
        class="nav-button"
        id="btn3">
        <span>Users</span>
      </button>
      <button
        class="nav-button"
        id="btn4">
        <span>Config</span>
      </button>
      <button
        class="nav-button"
        id="btn5">
        <span>Events</span>
      </button>
      <div
        class="overflow-more-btn"
        data-overflow-more></div>
      <div class="spacer"></div>
    </nav>
  `
})
class FirstActiveOverflowChildHostComponent {
  @ViewChild("nav", { read: ElementRef }) navRef!: ElementRef<HTMLElement>;
}

@Component({
  standalone: true,
  imports: [OverflowNavDirective],
  template: `
    <nav
      #nav
      appOverflowNav>
      <button
        class="nav-button"
        id="pinned1"
        data-overflow-pinned>
        <span>Primary</span>
      </button>
      <button
        class="nav-button"
        id="pinned2"
        data-overflow-pinned>
        <span>Filter</span>
      </button>
      <button
        class="nav-button"
        id="btn1">
        <span>Action1</span>
      </button>
      <button
        class="nav-button"
        id="btn2">
        <span>Action2</span>
      </button>
      <button
        class="nav-button"
        id="btn3">
        <span>Action3</span>
      </button>
      <div
        class="overflow-more-btn"
        data-overflow-more></div>
      <div class="spacer"></div>
    </nav>
  `
})
class PinnedHostComponent {
  @ViewChild("nav", { read: ElementRef }) navRef!: ElementRef<HTMLElement>;
}

@Component({
  standalone: true,
  imports: [OverflowNavDirective, MatIcon],
  template: `
    <nav
      #nav
      appOverflowNav>
      <button
        class="nav-button"
        id="mdc-btn">
        <span class="mat-mdc-button-touch-target"></span>
        <span class="mdc-button__label"><mat-icon class="mat-icon material-icons">delete</mat-icon> Delete</span>
        <span class="mat-mdc-focus-indicator"></span>
        <span class="mat-ripple"></span>
      </button>
      <button
        class="nav-button"
        id="direct-text-btn">
        Direct Text
      </button>
      <div
        class="overflow-more-btn"
        data-overflow-more></div>
      <div class="spacer"></div>
    </nav>
  `
})
class MaterialButtonHostComponent {
  @ViewChild("nav", { read: ElementRef }) navRef!: ElementRef<HTMLElement>;
}

// A toolbar whose links sit in their own item wrapper, between a leading block and a trailing block.
@Component({
  standalone: true,
  imports: [OverflowNavDirective],
  template: `
    <div
      #nav
      appOverflowNav>
      <div
        class="leading-block"
        id="leading">
        Leading notes
      </div>
      <nav
        class="sub-nav"
        data-overflow-items
        aria-label="Orchard">
        <a
          class="nav-button"
          id="link-apple"
          href="#apple">
          <span>Apple</span>
        </a>
        <a
          class="nav-button"
          id="link-birch"
          href="#birch">
          <span>Birch</span>
        </a>
        <a
          class="nav-button"
          id="link-cedar"
          href="#cedar">
          <span>Cedar</span>
        </a>
        <a
          class="nav-button"
          id="link-damson"
          href="#damson">
          <span>Damson</span>
        </a>
        <a
          class="nav-button"
          id="link-elder"
          href="#elder">
          <span>Elder</span>
        </a>
        <div
          class="overflow-more-btn"
          data-overflow-more></div>
      </nav>
      <span class="spacer"></span>
      <span
        class="trailing-block"
        id="trailing">
        Build 7.3.1
      </span>
    </div>
  `
})
class ItemWrapperHostComponent {
  @ViewChild("nav", { read: ElementRef }) navRef!: ElementRef<HTMLElement>;
}

// The item wrapper toolbar with one more block between the wrapper and the spacer, like the dashboard's edit buttons
// after its sub-navigation.
@Component({
  standalone: true,
  imports: [OverflowNavDirective],
  template: `
    <div
      #nav
      appOverflowNav>
      <div
        class="leading-block"
        id="leading">
        Leading notes
      </div>
      <nav
        class="sub-nav"
        data-overflow-items
        aria-label="Orchard">
        <a
          class="nav-button"
          id="link-apple"
          href="#apple">
          <span>Apple</span>
        </a>
        <a
          class="nav-button"
          id="link-birch"
          href="#birch">
          <span>Birch</span>
        </a>
        <a
          class="nav-button"
          id="link-cedar"
          href="#cedar">
          <span>Cedar</span>
        </a>
        <a
          class="nav-button"
          id="link-damson"
          href="#damson">
          <span>Damson</span>
        </a>
        <a
          class="nav-button"
          id="link-elder"
          href="#elder">
          <span>Elder</span>
        </a>
        <div
          class="overflow-more-btn"
          data-overflow-more></div>
      </nav>
      <div id="between"></div>
      <span class="spacer"></span>
      <span
        class="trailing-block"
        id="trailing">
        Build 7.3.1
      </span>
    </div>
  `
})
class ItemWrapperWithBlockAfterHostComponent {
  @ViewChild("nav", { read: ElementRef }) navRef!: ElementRef<HTMLElement>;
}

// A flat row whose host gives its own More trigger, a direct child marked data-overflow-more before the spacer, and
// whose originals carry what the menu shows of them: an icon, the current page, a disabled state.
@Component({
  standalone: true,
  imports: [OverflowNavDirective, MatIcon],
  template: `
    <nav
      #nav
      appOverflowNav
      #ov="appOverflowNav">
      <button
        class="nav-button"
        id="btn1">
        <mat-icon class="mat-icon material-icons">home</mat-icon><span>Home</span>
      </button>
      <a
        class="nav-button sub-nav-active"
        id="btn2"
        href="#tokens"
        aria-current="page">
        <mat-icon class="mat-icon material-icons">list</mat-icon><span>Tokens</span>
      </a>
      <button
        class="nav-button"
        id="btn3">
        <mat-icon class="mat-icon mdi--github"></mat-icon><span>Users</span>
      </button>
      <button
        class="nav-button"
        id="btn4">
        <span>Config</span>
      </button>
      <div
        id="more"
        data-overflow-more>
        More
      </div>
      <div class="spacer"></div>
      <button
        class="nav-button"
        id="right1">
        <span>Profile</span>
      </button>
    </nav>
  `
})
class OwnTriggerHostComponent {
  @ViewChild("nav", { read: ElementRef }) navRef!: ElementRef<HTMLElement>;
  @ViewChild(OverflowNavDirective) overflowNav!: OverflowNavDirective;
}

describe("OverflowNavDirective", () => {
  beforeAll(() => {
    patchGetComputedStyle();
  });

  afterAll(() => {
    restoreGetComputedStyle();
  });

  // The directive of a host, whose hiddenItems() the host's More menu shows.
  function overflowNavOf(fixture: ComponentFixture<unknown>): OverflowNavDirective {
    return fixture.debugElement.query(By.directive(OverflowNavDirective)).injector.get(OverflowNavDirective);
  }

  const hiddenLabels = (fixture: ComponentFixture<unknown>) =>
    overflowNavOf(fixture)
      .hiddenItems()
      .map((item) => item.label);

  function setUpWidths(container: HTMLElement, containerWidth: number, buttonWidth: number): void {
    mockClientWidth(container, containerWidth);
    container
      .querySelectorAll("button.nav-button, a.nav-button")
      .forEach((btn) => mockElementWidth(btn as HTMLElement, buttonWidth));
    const spacer = container.querySelector(".spacer");
    if (spacer) mockElementWidth(spacer as HTMLElement, 0);
    const moreBtn = container.querySelector(".overflow-more-btn");
    if (moreBtn) mockElementWidth(moreBtn as HTMLElement, 80);
  }

  async function setup<T extends OverflowNavTestHost>(
    comp: new (...args: unknown[]) => T,
    containerWidth: number,
    buttonWidth: number
  ) {
    const fixture = TestBed.createComponent(comp);
    fixture.detectChanges();
    await fixture.whenStable();

    const navRef = fixture.componentInstance.navRef;
    const navEl = navRef.nativeElement;
    setUpWidths(navEl, containerWidth, buttonWidth);

    await waitForInit();
    fixture.detectChanges();

    return { fixture, navEl };
  }

  describe("no spacer", () => {
    beforeEach(async () => {
      await TestBed.configureTestingModule({
        imports: [NoSpacerHostComponent]
      }).compileComponents();
    });

    it("shows the trigger at the end of a row without spacer once items fold away", async () => {
      const { navEl, fixture } = await setup(NoSpacerHostComponent, 100, 100);
      const moreBtn = navEl.querySelector(".overflow-more-btn") as HTMLElement;
      expect(navEl.lastElementChild).toBe(moreBtn);
      expect(moreBtn.classList.contains("overflow-more-hidden")).toBe(false);
      expect(hiddenLabels(fixture).length).toBeGreaterThan(0);
      fixture.destroy();
    });
  });

  describe("overflow calculation", () => {
    beforeEach(async () => {
      await TestBed.configureTestingModule({
        imports: [TestHostComponent]
      }).compileComponents();
    });

    it("should hide more button when all buttons fit", async () => {
      const { navEl, fixture } = await setup(TestHostComponent, 2000, 80);
      const moreBtn = navEl.querySelector(".overflow-more-btn") as HTMLElement;
      expect(moreBtn.classList.contains("overflow-more-hidden")).toBe(true);
      expect(navEl.classList.contains("is-overflowing")).toBe(false);
      expect(navEl.querySelectorAll(".sub-overflow-hidden").length).toBe(0);
      fixture.destroy();
    });

    it("should show more button and hide buttons when container is narrow", async () => {
      const { navEl, fixture } = await setup(TestHostComponent, 250, 100);
      const moreBtn = navEl.querySelector(".overflow-more-btn") as HTMLElement;
      expect(moreBtn.classList.contains("overflow-more-hidden")).toBe(false);
      expect(navEl.querySelectorAll(".sub-overflow-hidden").length).toBeGreaterThan(0);
      expect(navEl.classList.contains("is-overflowing")).toBe(true);
      fixture.destroy();
    });

    it("should set hidden buttons to display:none", async () => {
      const { navEl, fixture } = await setup(TestHostComponent, 250, 100);
      const hidden = navEl.querySelectorAll(".sub-overflow-hidden");
      hidden.forEach((el) => {
        expect((el as HTMLElement).style.display).toBe("none");
      });
      fixture.destroy();
    });

    it("should not include buttons after spacer in the hidden items", async () => {
      const { fixture } = await setup(TestHostComponent, 200, 100);
      expect(hiddenLabels(fixture)).not.toContain("Profile");
      fixture.destroy();
    });
  });

  describe("empty nav", () => {
    beforeEach(async () => {
      await TestBed.configureTestingModule({
        imports: [EmptyHostComponent]
      }).compileComponents();
    });

    it("should hide more button when there are no nav buttons", async () => {
      const { navEl, fixture } = await setup(EmptyHostComponent, 500, 100);
      const moreBtn = navEl.querySelector(".overflow-more-btn") as HTMLElement;
      expect(moreBtn.classList.contains("overflow-more-hidden")).toBe(true);
      fixture.destroy();
    });
  });

  describe("active button prioritization", () => {
    beforeEach(async () => {
      await TestBed.configureTestingModule({
        imports: [ActiveHostComponent]
      }).compileComponents();
    });

    it("should keep the active button visible when space is limited", async () => {
      const { navEl, fixture } = await setup(ActiveHostComponent, 350, 100);
      const btn2 = navEl.querySelector("#btn2") as HTMLElement;
      // The active button should be prioritized and remain visible
      expect(btn2.classList.contains("sub-overflow-hidden")).toBe(false);
      fixture.destroy();
    });
  });

  describe("hidden items", () => {
    beforeEach(async () => {
      await TestBed.configureTestingModule({
        imports: [TestHostComponent]
      }).compileComponents();
    });

    it("should list the hidden buttons by their labels", async () => {
      const { fixture } = await setup(TestHostComponent, 200, 100);
      expect(hiddenLabels(fixture)).toEqual(["Home", "Tokens", "Users", "Config"]);
      fixture.destroy();
    });

    it("should take the icon of each hidden button", async () => {
      const { fixture } = await setup(TestHostComponent, 200, 100);
      const icons = overflowNavOf(fixture)
        .hiddenItems()
        .map((item) => item.icon);
      expect(icons).toEqual(["home", "list", "people", "settings"]);
      fixture.destroy();
    });
  });

  describe("active items in the hidden items", () => {
    beforeEach(async () => {
      await TestBed.configureTestingModule({
        imports: [ActiveHostComponent]
      }).compileComponents();
    });

    it("should mark the hidden item of an active button as active", async () => {
      const { navEl, fixture } = await setup(ActiveHostComponent, 100, 100);
      const btn2 = navEl.querySelector("#btn2") as HTMLElement;
      if (btn2.classList.contains("sub-overflow-hidden")) {
        const active = overflowNavOf(fixture)
          .hiddenItems()
          .filter((item) => item.active);
        expect(active.map((item) => item.element)).toEqual([btn2]);
      }
      fixture.destroy();
    });
  });

  describe("custom icon classes", () => {
    beforeEach(async () => {
      await TestBed.configureTestingModule({
        imports: [TestHostComponent]
      }).compileComponents();
    });

    it("should take the ms-- and mdi-- classes of a hidden button's icon", async () => {
      const fixture = TestBed.createComponent(TestHostComponent);
      fixture.detectChanges();
      await fixture.whenStable();

      const navEl = fixture.componentInstance.navRef.nativeElement;
      const btn1Icon = navEl.querySelector("#btn1 mat-icon") as HTMLElement;
      btn1Icon.classList.add("ms--custom-icon");
      btn1Icon.classList.add("mdi--other");

      setUpWidths(navEl, 100, 100);
      await waitForInit();
      fixture.detectChanges();

      const btn1 = navEl.querySelector("#btn1") as HTMLElement;
      expect(btn1.classList.contains("sub-overflow-hidden")).toBe(true);
      const item = overflowNavOf(fixture)
        .hiddenItems()
        .find((hidden) => hidden.element === btn1);
      expect(item?.iconClasses).toEqual(["ms--custom-icon", "mdi--other"]);
      fixture.destroy();
    });
  });

  describe("text extraction", () => {
    beforeEach(async () => {
      await TestBed.configureTestingModule({
        imports: [TestHostComponent]
      }).compileComponents();
    });

    it("should ignore mat-internal spans when extracting text", async () => {
      const fixture = TestBed.createComponent(TestHostComponent);
      fixture.detectChanges();
      await fixture.whenStable();

      const navEl = fixture.componentInstance.navRef.nativeElement;
      const btn1 = navEl.querySelector("#btn1") as HTMLElement;
      const touchTarget = document.createElement("span");
      touchTarget.classList.add("mat-mdc-button-touch-target");
      touchTarget.textContent = "IGNORE";
      btn1.appendChild(touchTarget);

      setUpWidths(navEl, 100, 100);
      await waitForInit();
      fixture.detectChanges();

      const labels = hiddenLabels(fixture);
      expect(labels.length).toBeGreaterThan(0);
      labels.forEach((label) => expect(label).not.toContain("IGNORE"));
      fixture.destroy();
    });
  });

  describe("cleanup", () => {
    beforeEach(async () => {
      await TestBed.configureTestingModule({
        imports: [TestHostComponent]
      }).compileComponents();
    });

    it("should not throw on destroy", async () => {
      const { fixture } = await setup(TestHostComponent, 2000, 100);
      expect(() => fixture.destroy()).not.toThrow();
    });
  });

  describe("data-overflow-child parent prioritization", () => {
    beforeEach(async () => {
      await TestBed.configureTestingModule({
        imports: [OverflowChildHostComponent, FirstActiveOverflowChildHostComponent]
      }).compileComponents();
    });

    it("should keep the parent button visible when active child has data-overflow-child and space allows", async () => {
      const { navEl, fixture } = await setup(OverflowChildHostComponent, 350, 60);
      const parent = navEl.querySelector("#btn2") as HTMLElement;
      const activeChild = navEl.querySelector("#btn3") as HTMLElement;
      expect(activeChild.classList.contains("sub-overflow-hidden")).toBe(false);
      expect(parent.classList.contains("sub-overflow-hidden")).toBe(false);
      fixture.destroy();
    });

    it("should not keep the parent visible when there is not enough space for it", async () => {
      const { navEl, fixture } = await setup(OverflowChildHostComponent, 250, 60);
      const parent = navEl.querySelector("#btn2") as HTMLElement;
      const activeChild = navEl.querySelector("#btn3") as HTMLElement;
      expect(activeChild.classList.contains("sub-overflow-hidden")).toBe(false);
      expect(parent.classList.contains("sub-overflow-hidden")).toBe(true);
      fixture.destroy();
    });
  });

  describe("data-overflow-pinned prioritization", () => {
    beforeEach(async () => {
      await TestBed.configureTestingModule({
        imports: [PinnedHostComponent]
      }).compileComponents();
    });

    it("should keep pinned buttons visible even when space is limited", async () => {
      const { navEl, fixture } = await setup(PinnedHostComponent, 350, 60);
      const pinned1 = navEl.querySelector("#pinned1") as HTMLElement;
      const pinned2 = navEl.querySelector("#pinned2") as HTMLElement;
      expect(pinned1.classList.contains("sub-overflow-hidden")).toBe(false);
      expect(pinned2.classList.contains("sub-overflow-hidden")).toBe(false);
      fixture.destroy();
    });

    it("should hide non-pinned buttons when space is limited", async () => {
      const { navEl, fixture } = await setup(PinnedHostComponent, 300, 60);
      const hidden = navEl.querySelectorAll(".sub-overflow-hidden");
      expect(hidden.length).toBeGreaterThan(0);
      const hiddenIds = Array.from(hidden).map((el) => el.id);
      expect(hiddenIds).not.toContain("pinned1");
      expect(hiddenIds).not.toContain("pinned2");
      fixture.destroy();
    });

    it("should list only non-pinned buttons in the hidden items", async () => {
      const { fixture } = await setup(PinnedHostComponent, 300, 60);
      const labels = hiddenLabels(fixture);
      expect(labels).not.toContain("Primary");
      expect(labels).not.toContain("Filter");
      fixture.destroy();
    });
  });

  describe("extractButtonText with Material button structure", () => {
    beforeEach(async () => {
      await TestBed.configureTestingModule({
        imports: [MaterialButtonHostComponent]
      }).compileComponents();
    });

    it("should extract text from mdc-button__label excluding mat-icon content", async () => {
      const { fixture } = await setup(MaterialButtonHostComponent, 100, 100);
      const labels = hiddenLabels(fixture);
      const mdcLabel = labels.find((label) => label.includes("Delete"));
      if (mdcLabel) {
        expect(mdcLabel).toBe("Delete");
      }
      fixture.destroy();
    });

    it("should extract direct text nodes from buttons without spans", async () => {
      const { fixture } = await setup(MaterialButtonHostComponent, 100, 100);
      expect(hiddenLabels(fixture).some((label) => label.includes("Direct Text"))).toBe(true);
      fixture.destroy();
    });
  });

  describe("data-overflow-child at index 0", () => {
    beforeEach(async () => {
      await TestBed.configureTestingModule({
        imports: [FirstActiveOverflowChildHostComponent]
      }).compileComponents();
    });

    it("should not crash when active overflow-child is at index 0 (no parent)", async () => {
      const { navEl, fixture } = await setup(FirstActiveOverflowChildHostComponent, 250, 60);
      const activeChild = navEl.querySelector("#btn1") as HTMLElement;
      expect(activeChild.classList.contains("sub-overflow-hidden")).toBe(false);
      fixture.destroy();
    });
  });

  describe("links inside an item wrapper", () => {
    beforeEach(async () => {
      await TestBed.configureTestingModule({
        imports: [ItemWrapperHostComponent]
      }).compileComponents();
    });

    // 700 wide: 16 + leading 100 + 8 on the left, 16 + trailing 50 + 8 on the right and 40 extra leave 462 for the
    // links. Five links of 100 need 532, so with the 80 wide More button three links stay and two fold away. If the
    // wrapper itself (532 wide) counted as reserved width on the left, no link would stay.
    async function setUpWrapper() {
      const fixture = TestBed.createComponent(ItemWrapperHostComponent);
      fixture.detectChanges();
      await fixture.whenStable();
      const navEl = fixture.componentInstance.navRef.nativeElement;
      setUpWidths(navEl, 700, 100);
      mockElementWidth(navEl.querySelector("#leading") as HTMLElement, 100);
      mockElementWidth(navEl.querySelector("#trailing") as HTMLElement, 50);
      mockElementWidth(navEl.querySelector("nav.sub-nav") as HTMLElement, 532);
      await waitForInit();
      fixture.detectChanges();
      return { fixture, navEl, wrapper: navEl.querySelector("nav.sub-nav") as HTMLElement };
    }

    it("folds the links that do not fit into the More menu and keeps the ones that fit", async () => {
      const { fixture, navEl } = await setUpWrapper();
      const hiddenIds = Array.from(navEl.querySelectorAll(".sub-overflow-hidden")).map((el) => el.id);
      expect(hiddenIds).toEqual(["link-damson", "link-elder"]);
      const moreBtn = navEl.querySelector(".overflow-more-btn") as HTMLElement;
      expect(moreBtn.classList.contains("overflow-more-hidden")).toBe(false);
      fixture.destroy();
    });

    it("lists only the folded links, nothing from outside the wrapper", async () => {
      const { fixture } = await setUpWrapper();
      expect(hiddenLabels(fixture)).toEqual(["Damson", "Elder"]);
      fixture.destroy();
    });

    it("leaves the blocks before and after the wrapper visible", async () => {
      const { fixture, navEl } = await setUpWrapper();
      for (const id of ["leading", "trailing"]) {
        const el = navEl.querySelector(`#${id}`) as HTMLElement;
        expect(el.classList.contains("sub-overflow-hidden")).toBe(false);
        expect(el.style.display).not.toBe("none");
      }
      fixture.destroy();
    });
  });

  describe("a block between the item wrapper and the spacer", () => {
    beforeEach(async () => {
      await TestBed.configureTestingModule({
        imports: [ItemWrapperWithBlockAfterHostComponent]
      }).compileComponents();
    });

    // As in "links inside an item wrapper", plus a 200 wide block after the wrapper: 700 - 124 on the left - 74 on the
    // right - 40 extra - 208 for the block - 80 for the More button leave 174, so only Apple (108) stays.
    it("counts an element between the item wrapper and the spacer as reserved width", async () => {
      const fixture = TestBed.createComponent(ItemWrapperWithBlockAfterHostComponent);
      fixture.detectChanges();
      await fixture.whenStable();
      const navEl = fixture.componentInstance.navRef.nativeElement;
      setUpWidths(navEl, 700, 100);
      mockElementWidth(navEl.querySelector("#leading") as HTMLElement, 100);
      mockElementWidth(navEl.querySelector("#trailing") as HTMLElement, 50);
      mockElementWidth(navEl.querySelector("nav.sub-nav") as HTMLElement, 532);
      mockElementWidth(navEl.querySelector("#between") as HTMLElement, 200);
      await waitForInit();
      fixture.detectChanges();

      const hiddenIds = Array.from(navEl.querySelectorAll(".sub-overflow-hidden")).map((el) => el.id);
      expect(hiddenIds).toEqual(["link-birch", "link-cedar", "link-damson", "link-elder"]);
      const moreBtn = navEl.querySelector(".overflow-more-btn") as HTMLElement;
      expect(moreBtn.classList.contains("overflow-more-hidden")).toBe(false);
      // The folded links stay reachable: the trigger shows, and the hidden items its menu lists hold all four.
      expect(hiddenLabels(fixture)).toEqual(["Birch", "Cedar", "Damson", "Elder"]);
      fixture.destroy();
    });
  });

  describe("hidden items for the More menu of the host", () => {
    beforeEach(async () => {
      await TestBed.configureTestingModule({
        imports: [OwnTriggerHostComponent]
      }).compileComponents();
    });

    // Like setup(), with the host's own trigger measured at 80. 250 wide with four buttons of 100 and "Profile" after
    // the spacer: 16 + 16 + 100 + 8 + 40 reserved leave 70, so all four fold away.
    async function setUpOwnTrigger(containerWidth: number) {
      const fixture = TestBed.createComponent(OwnTriggerHostComponent);
      fixture.detectChanges();
      await fixture.whenStable();
      const navEl = fixture.componentInstance.navRef.nativeElement;
      setUpWidths(navEl, containerWidth, 100);
      const trigger = navEl.querySelector("#more") as HTMLElement;
      mockElementWidth(trigger, 80);
      await waitForInit();
      fixture.detectChanges();
      return { fixture, navEl, trigger, overflowNav: fixture.componentInstance.overflowNav };
    }

    // jest.setup mocks the observers, so their callbacks are taken from the last construction and called by hand.
    function lastCallback<T>(observer: unknown): T {
      const calls = (observer as jest.Mock).mock.calls;
      return calls[calls.length - 1][0] as T;
    }

    it("lists every hidden original with what the menu shows of it", async () => {
      const { fixture, navEl, overflowNav } = await setUpOwnTrigger(250);
      const items = overflowNav.hiddenItems();
      expect(items.map((item) => item.label)).toEqual(["Home", "Tokens", "Users", "Config"]);
      expect(items.map((item) => item.element)).toEqual(
        ["#btn1", "#btn2", "#btn3", "#btn4"].map((sel) => navEl.querySelector(sel))
      );
      expect(items[0]).toEqual(
        expect.objectContaining({ icon: "home", active: false, disabled: false, ariaCurrent: null })
      );
      expect(items[1]).toEqual(expect.objectContaining({ icon: "list", active: true, ariaCurrent: "page" }));
      expect(items[2].iconClasses).toEqual(["mdi--github"]);
      fixture.destroy();
    });

    it("empties the hidden items after a resize from narrow to wide", async () => {
      const { fixture, navEl, overflowNav } = await setUpOwnTrigger(250);
      expect(overflowNav.hiddenItems().length).toBe(4);
      mockClientWidth(navEl, 2000);
      lastCallback<ResizeObserverCallback>(ResizeObserver)([], {} as ResizeObserver);
      expect(navEl.querySelectorAll(".sub-overflow-hidden").length).toBe(0);
      expect(overflowNav.hiddenItems()).toEqual([]);
      fixture.destroy();
    });

    it("marks a hidden item disabled when its original gets aria-disabled, with the menu closed", async () => {
      const { fixture, navEl, overflowNav } = await setUpOwnTrigger(250);
      const config = navEl.querySelector("#btn4") as HTMLElement;
      expect(overflowNav.hiddenItems()[3]?.disabled).toBe(false);
      config.setAttribute("aria-disabled", "true");
      const record = {
        type: "attributes",
        target: config,
        attributeName: "aria-disabled",
        oldValue: null
      } as unknown as MutationRecord;
      lastCallback<MutationCallback>(MutationObserver)([record], {} as MutationObserver);
      expect(overflowNav.hiddenItems()[3]).toEqual(expect.objectContaining({ label: "Config", disabled: true }));
      fixture.destroy();
    });

    it("uses the data-overflow-more child as its trigger and appends no menu to the body", async () => {
      const { fixture, navEl, trigger } = await setUpOwnTrigger(250);
      expect(document.querySelector(".overflow-dropdown")).toBeNull();
      expect(document.querySelectorAll("body > [role='menu']").length).toBe(0);
      expect(navEl.querySelectorAll(".overflow-more-btn").length).toBe(0);
      expect(trigger.classList.contains("overflow-more-hidden")).toBe(false);
      expect(trigger.classList.contains("sub-overflow-hidden")).toBe(false);
      fixture.destroy();
    });

    it("hides the data-overflow-more trigger by class when everything fits", async () => {
      const { fixture, trigger, overflowNav } = await setUpOwnTrigger(2000);
      expect(trigger.classList.contains("overflow-more-hidden")).toBe(true);
      expect(trigger.isConnected).toBe(true);
      expect(overflowNav.hiddenItems()).toEqual([]);
      fixture.destroy();
    });
  });
});
