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
import { Platform } from "@angular/cdk/platform";
import { MatTooltip } from "@angular/material/tooltip";
import { By } from "@angular/platform-browser";
import { InfoHintComponent } from "./info-hint.component";
import { axe } from "@testing/axe";

describe("InfoHintComponent", () => {
  let component: InfoHintComponent;
  let fixture: ComponentFixture<InfoHintComponent>;

  beforeEach(async () => {
    await TestBed.configureTestingModule({
      imports: [InfoHintComponent]
    }).compileComponents();

    fixture = TestBed.createComponent(InfoHintComponent);
    component = fixture.componentInstance;
    fixture.componentRef.setInput("text", "Explanation here.");
    fixture.detectChanges();
  });

  it("should create", () => {
    expect(component).toBeTruthy();
  });

  it("should render the info icon", () => {
    const icon = fixture.debugElement.query(By.css("mat-icon"));
    expect(icon.nativeElement.textContent).toContain("info_outline");
  });

  it("should default the aria-label and allow overriding it", () => {
    let button = fixture.debugElement.query(By.css("button"));
    expect(button.nativeElement.getAttribute("aria-label")).toBe("More information");

    fixture.componentRef.setInput("ariaLabel", "About priority");
    fixture.detectChanges();
    button = fixture.debugElement.query(By.css("button"));
    expect(button.nativeElement.getAttribute("aria-label")).toBe("About priority");
  });

  describe("accessible name", () => {
    const label = () => fixture.debugElement.query(By.css("button")).nativeElement.getAttribute("aria-label");

    it("names the hint after the field it explains", () => {
      fixture.componentRef.setInput("fieldLabel", "Admin realms");
      fixture.detectChanges();

      expect(label()).toBe("More information: Admin realms");
    });

    it("prefers an explicit aria-label over the field label", () => {
      fixture.componentRef.setInput("fieldLabel", "Admin realms");
      fixture.componentRef.setInput("ariaLabel", "About priority");
      fixture.detectChanges();

      expect(label()).toBe("About priority");
    });

    it("falls back to a general name without aria-label and field label", () => {
      expect(label()).toBe("More information");
    });
  });

  describe("tooltip on click", () => {
    const tooltip = () => fixture.debugElement.query(By.directive(MatTooltip)).injector.get(MatTooltip);
    const button = () => fixture.debugElement.query(By.css("button")).nativeElement as HTMLButtonElement;

    afterEach(() => jest.useRealTimers());

    it("shows the tooltip when the button is clicked", () => {
      jest.useFakeTimers();
      button().click();
      jest.advanceTimersByTime(500);
      fixture.detectChanges();

      expect(tooltip()._isTooltipVisible()).toBe(true);
    });

    it("keeps the tooltip open when the button is clicked while it is shown by hovering", () => {
      jest.useFakeTimers();
      button().dispatchEvent(new MouseEvent("mouseenter"));
      jest.advanceTimersByTime(500);
      fixture.detectChanges();
      expect(tooltip()._isTooltipVisible()).toBe(true);

      button().click();
      jest.advanceTimersByTime(500);
      fixture.detectChanges();

      expect(tooltip()._isTooltipVisible()).toBe(true);
    });

    it("shows the tooltip after a short tap on a touch device", () => {
      // Material decides on the touch path when the view is initialised, so the fixture is created anew.
      (TestBed.inject(Platform) as unknown as { ANDROID: boolean }).ANDROID = true;
      fixture = TestBed.createComponent(InfoHintComponent);
      fixture.componentRef.setInput("text", "Explanation here.");
      fixture.detectChanges();
      jest.useFakeTimers();

      button().dispatchEvent(new Event("touchstart", { bubbles: true }));
      button().dispatchEvent(new Event("touchend", { bubbles: true }));
      button().click();
      jest.advanceTimersByTime(0);
      jest.advanceTimersByTime(2000);
      fixture.detectChanges();

      expect(tooltip()._isTooltipVisible()).toBe(true);
    });
  });

  it("does not pass a click on to its container", () => {
    const parent = (fixture.nativeElement as HTMLElement).parentElement!;
    const parentListener = jest.fn();
    parent.addEventListener("click", parentListener);

    fixture.debugElement.query(By.css("button")).nativeElement.click();

    parent.removeEventListener("click", parentListener);
    expect(parentListener).not.toHaveBeenCalled();
  });

  it("passes the axe accessibility checks", async () => {
    fixture.detectChanges();

    expect(await axe(fixture.nativeElement)).toHaveNoViolations();
  });
});
