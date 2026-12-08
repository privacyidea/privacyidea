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
import { ScrollFocusableDirective } from "./scroll-focusable.directive";

@Component({
  standalone: true,
  imports: [ScrollFocusableDirective],
  template: `<div appScrollFocusable></div>`
})
class HostComponent {}

describe("ScrollFocusableDirective", () => {
  let fixture: ComponentFixture<HostComponent>;
  let host: HTMLElement;
  let resizeCallback: () => void;
  const observe = jest.fn();
  const disconnect = jest.fn();

  const setSize = (scroll: { height: number; width: number }, client: { height: number; width: number }) => {
    Object.defineProperty(host, "scrollHeight", { configurable: true, value: scroll.height });
    Object.defineProperty(host, "scrollWidth", { configurable: true, value: scroll.width });
    Object.defineProperty(host, "clientHeight", { configurable: true, value: client.height });
    Object.defineProperty(host, "clientWidth", { configurable: true, value: client.width });
    resizeCallback();
  };

  beforeEach(() => {
    class FakeResizeObserver {
      constructor(callback: () => void) {
        resizeCallback = callback;
      }
      observe = observe;
      disconnect = disconnect;
    }
    (globalThis as unknown as { ResizeObserver: unknown }).ResizeObserver = FakeResizeObserver;

    fixture = TestBed.createComponent(HostComponent);
    fixture.detectChanges();
    host = fixture.nativeElement.querySelector("div");
    host.style.overflowX = "auto";
    host.style.overflowY = "auto";
  });

  it("reads no layout when it is created, only in the callback of the observer", () => {
    // A table creates one directive per cell, so a layout read at creation costs a layout of the whole table per cell
    const getComputedStyleSpy = jest.spyOn(window, "getComputedStyle");
    const sizeSpies: jest.SpyInstance[] = (["scrollHeight", "scrollWidth", "clientHeight", "clientWidth"] as const).map(
      (property) => jest.spyOn(Element.prototype, property, "get")
    );
    try {
      const secondFixture = TestBed.createComponent(HostComponent);
      secondFixture.detectChanges();
      const secondHost: HTMLElement = secondFixture.nativeElement.querySelector("div");

      expect(getComputedStyleSpy).not.toHaveBeenCalled();
      for (const sizeSpy of sizeSpies) {
        expect(sizeSpy).not.toHaveBeenCalled();
      }
      expect(observe).toHaveBeenLastCalledWith(secondHost);

      resizeCallback();

      expect(getComputedStyleSpy).toHaveBeenCalledWith(secondHost);
    } finally {
      getComputedStyleSpy.mockRestore();
      sizeSpies.forEach((sizeSpy) => sizeSpy.mockRestore());
    }
  });

  it("is not a tab stop while its content fits", () => {
    setSize({ height: 100, width: 100 }, { height: 100, width: 100 });

    expect(host.hasAttribute("tabindex")).toBe(false);
  });

  it("becomes a tab stop once its content overflows vertically", () => {
    setSize({ height: 300, width: 100 }, { height: 100, width: 100 });

    expect(host.getAttribute("tabindex")).toBe("0");
  });

  it("becomes a tab stop once its content overflows horizontally", () => {
    setSize({ height: 100, width: 300 }, { height: 100, width: 100 });

    expect(host.getAttribute("tabindex")).toBe("0");
  });

  it("drops out of the tab order when the content fits again", () => {
    setSize({ height: 300, width: 100 }, { height: 100, width: 100 });
    setSize({ height: 100, width: 100 }, { height: 100, width: 100 });

    expect(host.hasAttribute("tabindex")).toBe(false);
  });

  it.each(["visible", "hidden", "clip"])(
    "is not a tab stop when its overflow is %s although content overflows",
    (overflow) => {
      host.style.overflowX = overflow;
      host.style.overflowY = overflow;
      setSize({ height: 300, width: 300 }, { height: 100, width: 100 });

      expect(host.hasAttribute("tabindex")).toBe(false);
    }
  );

  it("is a tab stop when only one axis scrolls and that axis overflows", () => {
    host.style.overflowX = "hidden";
    host.style.overflowY = "auto";
    setSize({ height: 300, width: 300 }, { height: 100, width: 100 });
    expect(host.getAttribute("tabindex")).toBe("0");

    setSize({ height: 100, width: 300 }, { height: 100, width: 100 });
    expect(host.hasAttribute("tabindex")).toBe(false);
  });

  it("stops observing on destroy", () => {
    fixture.destroy();

    expect(disconnect).toHaveBeenCalled();
  });
});
