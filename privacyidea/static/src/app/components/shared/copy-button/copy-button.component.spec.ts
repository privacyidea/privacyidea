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
import { MatTooltip } from "@angular/material/tooltip";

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

  function tooltip(): MatTooltip {
    return fixture.debugElement.query((el) => el.name === "button").injector.get(MatTooltip);
  }

  it("is named Copy and has no tooltip without a label", () => {
    expect(fixture.nativeElement.querySelector("button").getAttribute("aria-label")).toBe("Copy");
    expect(tooltip().disabled).toBe(true);
  });

  it("is named by its label, which shows as its tooltip", () => {
    fixture.componentRef.setInput("label", "Copy username");
    fixture.detectChanges();

    expect(fixture.nativeElement.querySelector("button").getAttribute("aria-label")).toBe("Copy username");
    expect(tooltip().message).toBe("Copy username");
    expect(tooltip().disabled).toBe(false);
  });

  it("passes the axe accessibility checks", async () => {
    expect(await axe(fixture.nativeElement)).toHaveNoViolations();
  });
});
