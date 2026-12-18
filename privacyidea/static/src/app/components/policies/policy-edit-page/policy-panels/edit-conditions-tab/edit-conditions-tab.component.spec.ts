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

import * as fs from "fs";
import * as path from "path";
import { Component, input, output } from "@angular/core";
import { ComponentFixture, TestBed } from "@angular/core/testing";
import { By } from "@angular/platform-browser";
import { DocumentationService } from "@services/documentation/documentation.service";
import { MockDocumentationService } from "@testing/mock-services/mock-documentation-service";
import { PolicyDetail, PolicyService } from "@services/policies/policies.service";
import { MockPolicyService } from "@testing/mock-services/mock-policies-service";
import { EditConditionsTabComponent } from "./edit-conditions-tab.component";
import { axe } from "@testing/axe";

@Component({ selector: "app-edit-admin-conditions", standalone: true, template: "" })
class MockAdminComp {
  policy = input.required<PolicyDetail>();
  policyEdit = output<Partial<PolicyDetail>>();
}

@Component({ selector: "app-edit-user-conditions", standalone: true, template: "" })
class MockUserComp {
  policy = input.required<PolicyDetail>();
  policyEdit = output<Partial<PolicyDetail>>();
}

@Component({ selector: "app-edit-environment-conditions", standalone: true, template: "" })
class MockEnvComp {
  policy = input.required<PolicyDetail>();
  policyEdit = output<Partial<PolicyDetail>>();
}

@Component({ selector: "app-edit-additional-conditions", standalone: true, template: "" })
class MockAddComp {
  policy = input.required<PolicyDetail>();
  policyEdit = output<Partial<PolicyDetail>>();
}

describe("EditConditionsTabComponent", () => {
  let component: EditConditionsTabComponent;
  let fixture: ComponentFixture<EditConditionsTabComponent>;

  beforeEach(async () => {
    await TestBed.configureTestingModule({
      imports: [EditConditionsTabComponent],
      providers: [
        { provide: PolicyService, useClass: MockPolicyService },
        { provide: DocumentationService, useClass: MockDocumentationService }
      ]
    })
      .overrideComponent(EditConditionsTabComponent, {
        set: { imports: [MockAdminComp, MockUserComp, MockEnvComp, MockAddComp] }
      })
      .compileComponents();

    fixture = TestBed.createComponent(EditConditionsTabComponent);
    component = fixture.componentInstance;
    fixture.componentRef.setInput("policy", { scope: "user" });
    fixture.detectChanges();
  });

  it("should create", () => {
    expect(component).toBeTruthy();
  });

  it("should toggle admin conditions based on scope", () => {
    expect(fixture.debugElement.query(By.directive(MockAdminComp))).toBeNull();
    fixture.componentRef.setInput("policy", { scope: "admin" });
    fixture.detectChanges();
    expect(fixture.debugElement.query(By.directive(MockAdminComp))).toBeTruthy();
  });

  it("should emit policyEdit", () => {
    const spy = jest.spyOn(component.policyEdit, "emit");
    const userComp = fixture.debugElement.query(By.directive(MockUserComp)).componentInstance;
    userComp.policyEdit.emit({ realm: ["test"] });
    expect(spy).toHaveBeenCalledWith({ realm: ["test"] });
  });

  describe("general rules", () => {
    const link = () =>
      (fixture.nativeElement as HTMLElement).querySelector<HTMLAnchorElement>(".conditions-docs-link")!;

    it("states the general rules at the top", () => {
      const text = (fixture.nativeElement as HTMLElement).querySelector(".conditions-intro")!.textContent;
      expect(text).toContain("A policy applies only if the request matches all its conditions.");
    });

    it("announces that the documentation opens in a new tab", () => {
      expect(link().textContent).toContain("opens in a new tab");
    });

    it("shows a decorative open-in-new icon in the documentation link", () => {
      const icon = link().querySelector("mat-icon")!;
      expect(icon.textContent!.trim()).toBe("open_in_new");
      expect(icon.getAttribute("aria-hidden")).toBe("true");
    });

    it("links to the documentation page of the condition checks", () => {
      const docs = TestBed.inject(DocumentationService) as unknown as MockDocumentationService;
      const anchor = link();
      expect(anchor.tagName).toBe("A");
      expect(anchor.getAttribute("href")).toBe("https://example.com/versioned-docs/");
      expect(anchor.getAttribute("target")).toBe("_blank");
      expect(anchor.getAttribute("rel")).toBe("noopener");
      expect(docs.getVersionUrl).toHaveBeenCalledWith("policies/condition_checks.html");
      expect(docs.openDocumentationPage).not.toHaveBeenCalled();
      expect(anchor.textContent).toContain("(opens in a new tab)");
      expect(anchor.querySelector("mat-icon")!.getAttribute("aria-hidden")).toBe("true");
    });

    it("keeps the icon of the documentation link in the text line", () => {
      const scss = fs.readFileSync(path.resolve(__dirname, "edit-conditions-tab.component.scss"), "utf8");
      const iconRule = scss.match(/mat-icon\s*\{([^}]*)\}/)![1];
      expect(iconRule).toMatch(/display:\s*inline-flex/);
    });
  });

  it("passes the axe accessibility checks", async () => {
    fixture.detectChanges();

    expect(await axe(fixture.nativeElement)).toHaveNoViolations();
  });
});
