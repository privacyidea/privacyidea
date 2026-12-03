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
import { axe, AXE_TIMEOUT } from "@testing/axe";
import { OtpValuesComponent } from "./otp-values.component";

describe("OtpValuesComponent", () => {
  let component: OtpValuesComponent;
  let fixture: ComponentFixture<OtpValuesComponent>;

  beforeEach(async () => {
    TestBed.resetTestingModule();
    fixture = TestBed.createComponent(OtpValuesComponent);
    component = fixture.componentInstance;
  });

  it("should create", () => {
    expect(component).toBeTruthy();
  });

  it("names the print button", () => {
    fixture.componentRef.setInput("otpValues", ["123456", "654321"]);
    fixture.detectChanges();

    const printButton: HTMLButtonElement = fixture.nativeElement.querySelector("button[mat-icon-button]");
    expect(printButton.getAttribute("aria-label")).toBe("Print OTP Values");
  });

  it("opens the panel so the print button is visible", () => {
    fixture.componentRef.setInput("otpValues", ["123456"]);
    fixture.detectChanges();

    const header = fixture.nativeElement.querySelector("mat-expansion-panel-header");
    expect(header.getAttribute("aria-expanded")).toBe("true");
  });

  it("keeps every control out of the expansion panel header", () => {
    fixture.componentRef.setInput("otpValues", ["123456"]);
    fixture.detectChanges();

    const header = fixture.nativeElement.querySelector("mat-expansion-panel-header");
    expect(header.querySelectorAll("input, button, a, select, textarea, [role=button], [tabindex]").length).toBe(0);
    const printButton: HTMLButtonElement = fixture.nativeElement.querySelector("button[aria-label='Print OTP Values']");
    expect(printButton.closest(".mat-expansion-panel-body")).toBeTruthy();
  });

  it("leaves the print button out of the printed values", () => {
    fixture.componentRef.setInput("otpValues", ["123456"]);
    fixture.detectChanges();

    expect(fixture.nativeElement.querySelector("#otp-values button")).toBeNull();
  });

  it("passes the axe accessibility checks", async () => {
    fixture.componentRef.setInput("otpValues", ["123456", "654321"]);
    fixture.detectChanges();

    expect(await axe(fixture.nativeElement)).toHaveNoViolations();
  }, AXE_TIMEOUT);

  it("does not count as printed when the print window is blocked", () => {
    fixture.componentRef.setInput("otpValues", ["123456"]);
    fixture.detectChanges();
    jest.spyOn(window, "open").mockReturnValue(null);
    const printed = jest.fn();
    component.printed.subscribe(printed);

    component.printOtps();

    expect(window.open).toHaveBeenCalled();
    expect(printed).not.toHaveBeenCalled();
  });

  it("printOtps should open window", async () => {
    const mockPrintWindow = {
      document: { open: jest.fn(), write: jest.fn(), close: jest.fn() },
      focus: jest.fn(),
      print: jest.fn(),
      close: jest.fn()
    };
    jest.spyOn(window, "open").mockReturnValue(mockPrintWindow as unknown as Window);
    const printed = jest.fn();
    component.printed.subscribe(printed);
    component.printOtps();
    expect(printed).toHaveBeenCalled();
    expect(window.open).toHaveBeenCalledWith("", "_blank", "width=800,height=600");
    expect(mockPrintWindow.document.open).toHaveBeenCalled();
    expect(mockPrintWindow.document.write).toHaveBeenCalled();
    expect(mockPrintWindow.document.close).toHaveBeenCalled();
    expect(mockPrintWindow.focus).toHaveBeenCalled();
    expect(mockPrintWindow.print).toHaveBeenCalled();
    expect(mockPrintWindow.close).toHaveBeenCalled();
  });
});
