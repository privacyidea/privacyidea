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
import { MatSelect } from "@angular/material/select";
import { By } from "@angular/platform-browser";
import { PolicyService } from "@services/policies/policies.service";
import { MockPolicyService } from "@testing/mock-services/mock-policies-service";
import { PolicyScopeEditComponent } from "./policy-scope-edit.component";
import { axe } from "@testing/axe";

describe("PolicyScopeEditComponent", () => {
  let component: PolicyScopeEditComponent;
  let fixture: ComponentFixture<PolicyScopeEditComponent>;
  let policyService: MockPolicyService;

  beforeEach(async () => {
    await TestBed.configureTestingModule({
      imports: [PolicyScopeEditComponent],
      providers: [{ provide: PolicyService, useClass: MockPolicyService }]
    }).compileComponents();

    fixture = TestBed.createComponent(PolicyScopeEditComponent);
    component = fixture.componentInstance;
    policyService = TestBed.inject(PolicyService) as unknown as MockPolicyService;
    (policyService.allPolicyScopes as unknown as { set: (value: string[]) => void }).set(["admin", "user", "webui"]);
    fixture.componentRef.setInput("scope", "user");
    fixture.detectChanges();
  });

  it("should create", () => {
    expect(component).toBeTruthy();
  });

  it("should offer every scope", () => {
    const select = fixture.debugElement.query(By.directive(MatSelect));
    select.componentInstance.open();
    fixture.detectChanges();

    const options = fixture.debugElement.queryAll(By.css("mat-option"));
    expect(options.map((option) => option.componentInstance.value)).toEqual(["admin", "user", "webui"]);
    expect(select.componentInstance.value).toBe("user");
  });

  it("should emit the picked scope", () => {
    const spy = jest.spyOn(component.scopeChange, "emit");
    const select = fixture.debugElement.query(By.directive(MatSelect));
    select.componentInstance.open();
    fixture.detectChanges();

    const options = fixture.debugElement.queryAll(By.css("mat-option"));
    options.find((option) => option.componentInstance.value === "admin")!.nativeElement.click();
    fixture.detectChanges();

    expect(spy).toHaveBeenCalledWith("admin");
  });

  it("shows the scope error below the select, not inside it", () => {
    fixture.componentRef.setInput("scope", "");
    fixture.detectChanges();
    component.touch();
    fixture.detectChanges();

    const error: HTMLElement = fixture.nativeElement.querySelector("mat-error");
    expect(error).not.toBeNull();
    expect(error.closest(".mat-mdc-form-field-subscript-wrapper")).not.toBeNull();
    expect(error.closest(".mat-mdc-form-field-infix")).toBeNull();
  });

  it("shows no hint and no error before touch while no scope is chosen", () => {
    fixture.componentRef.setInput("scope", "");
    fixture.detectChanges();

    expect(fixture.nativeElement.querySelector("mat-hint")).toBeNull();
    expect(fixture.nativeElement.querySelector("mat-error")).toBeNull();
  });

  it("offers no All scopes option", () => {
    const select = fixture.debugElement.query(By.directive(MatSelect));
    select.componentInstance.open();
    fixture.detectChanges();

    const options = fixture.debugElement.queryAll(By.css("mat-option"));
    expect(options.map((option) => option.componentInstance.value)).not.toContain("");
  });

  it("marks the scope select required", () => {
    const select = fixture.debugElement.query(By.directive(MatSelect));
    expect(select.componentInstance.required).toBe(true);
    expect(fixture.nativeElement.querySelector(".mat-mdc-form-field-required-marker")).not.toBeNull();
  });

  it("clears the scope with the clear button", () => {
    const spy = jest.spyOn(component.scopeChange, "emit");
    fixture.componentRef.setInput("scope", "admin");
    fixture.detectChanges();

    fixture.nativeElement.querySelector("app-clear-button button").click();
    fixture.detectChanges();

    expect(spy).toHaveBeenCalledWith("");
  });

  it("moves the focus to the scope select when the clear button removes itself by clearing the scope", () => {
    fixture.componentRef.setInput("scope", "admin");
    fixture.detectChanges();
    component.scopeChange.subscribe((scope) => {
      fixture.componentRef.setInput("scope", scope);
      fixture.detectChanges();
    });
    const clearButton: HTMLButtonElement = fixture.nativeElement.querySelector("app-clear-button button");
    clearButton.focus();
    expect(document.activeElement).toBe(clearButton);

    clearButton.click();
    fixture.detectChanges();

    const select = fixture.debugElement.query(By.directive(MatSelect));
    expect(fixture.nativeElement.querySelector("app-clear-button")).toBeNull();
    expect(document.activeElement).toBe(select.nativeElement);
    expect(select.componentInstance.panelOpen).toBe(false);
  });

  it("shows no clear button while the scope is empty or locked", () => {
    fixture.componentRef.setInput("scope", "");
    fixture.detectChanges();
    expect(fixture.nativeElement.querySelector("app-clear-button")).toBeNull();

    fixture.componentRef.setInput("scope", "admin");
    fixture.componentRef.setInput("disabled", true);
    fixture.detectChanges();
    expect(fixture.nativeElement.querySelector("app-clear-button")).toBeNull();
  });

  it("marks the empty scope select invalid after touch and shows the required error", () => {
    const formField = (): HTMLElement => fixture.nativeElement.querySelector("mat-form-field");
    fixture.componentRef.setInput("scope", "");
    fixture.detectChanges();
    expect(formField().classList).not.toContain("mat-form-field-invalid");

    component.touch();
    fixture.detectChanges();

    expect(formField().classList).toContain("mat-form-field-invalid");
    const error = fixture.nativeElement.querySelector("mat-error");
    expect(error?.textContent.trim()).toBe("Scope is required.");
    expect(error?.querySelector("strong")?.textContent).toBe("required");
  });

  it("should disable the select when the scope is locked", () => {
    fixture.componentRef.setInput("disabled", true);
    fixture.detectChanges();

    const select = fixture.debugElement.query(By.directive(MatSelect));
    expect(select.componentInstance.disabled).toBe(true);
  });

  it("passes the axe accessibility checks", async () => {
    fixture.detectChanges();

    expect(await axe(fixture.nativeElement)).toHaveNoViolations();
  });
});
