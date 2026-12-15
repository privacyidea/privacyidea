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
import { ComponentFixture, TestBed } from "@angular/core/testing";

import { CopyButtonComponent } from "./copy-button.component";
import { axe } from "@testing/axe";

describe("CopyButtonComponent", () => {
  let fixture: ComponentFixture<CopyButtonComponent>;
  let component: CopyButtonComponent;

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
      imports: [CopyButtonComponent]
    }).compileComponents();

    fixture = TestBed.createComponent(CopyButtonComponent);
    component = fixture.componentInstance;
    fixture.componentRef.setInput("copyText", "hello");
    fixture.detectChanges();
  });

  afterEach(() => {
    jest.useRealTimers();
  });

  it("should create", () => {
    expect(component).toBeTruthy();
  });

  it("does not submit a surrounding form", () => {
    expect(fixture.nativeElement.querySelector("button").getAttribute("type")).toBe("button");
  });

  it("onCopy toggles copied to true, then back to false after 1600ms", () => {
    jest.useFakeTimers();

    expect(component.copied()).toBe(false);

    component.onCopy();
    expect(component.copied()).toBe(true);

    jest.advanceTimersByTime(1599);
    expect(component.copied()).toBe(true);

    jest.advanceTimersByTime(1);
    expect(component.copied()).toBe(false);
  });

  describe("name", () => {
    const name = (): string | null => fixture.nativeElement.querySelector("button").getAttribute("aria-label");
    const setLabel = (label: string | null | undefined) => {
      fixture.componentRef.setInput("label", label);
      fixture.detectChanges();
    };

    it("is Copy without a label", () => {
      setLabel(undefined);
      expect(name()).toBe("Copy");
    });

    it("includes a short label", () => {
      setLabel("OATH0001");
      expect(name()).toBe("Copy OATH0001");
    });

    it("is Copy with a label of only spaces", () => {
      setLabel("   ");
      expect(name()).toBe("Copy");
    });

    it("leaves a long or multi-line label out", () => {
      setLabel("x".repeat(65));
      expect(name()).toBe("Copy");

      setLabel("line 1\nline 2");
      expect(name()).toBe("Copy");
    });
  });

  describe("live region", () => {
    const status = (): HTMLElement => fixture.nativeElement.querySelector("[role=status]");
    const statusText = (): string | undefined => status().textContent?.trim();
    const icon = (): string => fixture.nativeElement.querySelector("mat-icon").textContent.trim();
    const advance = (ms: number) => {
      jest.advanceTimersByTime(ms);
      fixture.detectChanges();
    };
    const copy = () => {
      component.onCopy();
      fixture.detectChanges();
    };

    beforeEach(() => {
      jest.useFakeTimers();
    });

    it("is a visually hidden polite status, empty until a copy", () => {
      expect(status().getAttribute("aria-live")).toBe("polite");
      expect(status().classList).toContain("visually-hidden");
      expect(statusText()).toBe("");
    });

    it("announces Copied shortly after a copy and empties with the reset", () => {
      copy();
      expect(icon()).toBe("check");
      expect(statusText()).toBe("");

      advance(100);
      expect(statusText()).toBe("Copied");

      advance(1500);
      expect(statusText()).toBe("");
      expect(icon()).toBe("content_copy");
    });

    it("announces a second copy before the reset afresh and resets 1600ms after the last copy", () => {
      copy();
      advance(100);
      expect(statusText()).toBe("Copied");

      advance(500);
      copy();
      expect(statusText()).toBe("");
      expect(icon()).toBe("check");

      advance(100);
      expect(statusText()).toBe("Copied");

      // This wait passes the first copy's reset time; the second copy keeps the check and the text.
      advance(1499);
      expect(statusText()).toBe("Copied");
      expect(icon()).toBe("check");

      advance(1);
      expect(statusText()).toBe("");
      expect(icon()).toBe("content_copy");
    });

    it("leaves no timer running once destroyed", () => {
      copy();
      fixture.destroy();
      expect(jest.getTimerCount()).toBe(0);
    });
  });

  it("passes the axe accessibility checks", async () => {
    expect(await axe(fixture.nativeElement)).toHaveNoViolations();
  });
});
