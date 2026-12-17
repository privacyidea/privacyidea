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
import { MatTooltip } from "@angular/material/tooltip";
import { By } from "@angular/platform-browser";
import { axe } from "@testing/axe";
import { ClearButtonComponent } from "./clear-button.component";

describe("ClearButtonComponent", () => {
  let component: ClearButtonComponent;
  let fixture: ComponentFixture<ClearButtonComponent>;

  TestBed.configureTestingModule({
    imports: [ClearButtonComponent]
  }).compileComponents();

  beforeEach(() => {
    fixture = TestBed.createComponent(ClearButtonComponent);
    component = fixture.componentInstance;
    fixture.detectChanges();
  });

  it("should create the component", () => {
    expect(component).toBeTruthy();
  });

  it("should emit clearButtonClick event when clearInput is called", () => {
    jest.spyOn(component.clearButtonClick, "emit");
    component.clearInput(new MouseEvent("click"));
    expect(component.clearButtonClick.emit).toHaveBeenCalled();
  });

  it("should not emit clearButtonClick when disabled", () => {
    fixture.componentRef.setInput("disabled", true);
    jest.spyOn(component.clearButtonClick, "emit");
    component.clearInput(new MouseEvent("click"));
    expect(component.clearButtonClick.emit).not.toHaveBeenCalled();
  });

  it("names the button 'Clear Input' when no tooltip text is given", () => {
    const button: HTMLButtonElement = fixture.nativeElement.querySelector("button");
    expect(button.getAttribute("aria-label")).toBe("Clear Input");
  });

  it("shows no tooltip for the fallback name", async () => {
    const button: HTMLButtonElement = fixture.nativeElement.querySelector("button");
    const tooltip = fixture.debugElement.query(By.directive(MatTooltip)).injector.get(MatTooltip);
    expect(tooltip.message).toBe("");
    expect(button.getAttribute("aria-label")).toBe("Clear Input");
  });

  it("uses the given tooltip text as the name", () => {
    fixture.componentRef.setInput("toolTipText", "Clear realm");
    fixture.detectChanges();
    const button: HTMLButtonElement = fixture.nativeElement.querySelector("button");
    expect(button.getAttribute("aria-label")).toBe("Clear realm");
  });

  it("passes the axe accessibility checks", async () => {
    expect(await axe(fixture.nativeElement)).toHaveNoViolations();
  });
});
