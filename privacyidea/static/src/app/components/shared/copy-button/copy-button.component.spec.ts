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

  it("passes the axe accessibility checks", async () => {
    expect(await axe(fixture.nativeElement)).toHaveNoViolations();
  });
});
