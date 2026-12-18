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
import { By } from "@angular/platform-browser";
import { ChipListInputComponent } from "@components/shared/chip-list-input/chip-list-input.component";
import { InfoHintComponent } from "@components/shared/info-hint/info-hint.component";
import { RealmService } from "@services/realm/realm.service";
import { AXE_TIMEOUT, axe } from "@testing/axe";
import { MockRealmService } from "@testing/mock-services";
import { EditAdminConditionsComponent } from "./edit-admin-conditions.component";

describe("EditAdminConditionsComponent", () => {
  let component: EditAdminConditionsComponent;
  let fixture: ComponentFixture<EditAdminConditionsComponent>;

  beforeEach(async () => {
    await TestBed.configureTestingModule({
      imports: [EditAdminConditionsComponent],
      providers: [{ provide: RealmService, useClass: MockRealmService }]
    }).compileComponents();

    fixture = TestBed.createComponent(EditAdminConditionsComponent);
    component = fixture.componentInstance;
    fixture.componentRef.setInput("policy", {
      adminuser: ["admin1"],
      adminrealm: ["realm1"]
    });
    fixture.detectChanges();
  });

  it("should create", () => {
    expect(component).toBeTruthy();
  });

  const chipList = () => fixture.debugElement.query(By.directive(ChipListInputComponent));
  const chipTexts = () =>
    Array.from((fixture.nativeElement as HTMLElement).querySelectorAll(".mat-mdc-chip-action-label")).map((row) =>
      row.textContent!.trim()
    );

  it("should show the admin users as chips", () => {
    expect(chipTexts()).toEqual(["admin1"]);
  });

  it("should emit only the admin users when an entry is added", () => {
    const spy = jest.spyOn(component.policyEdit, "emit");
    chipList().triggerEventHandler("valuesChange", ["admin1", "admin2"]);
    expect(spy).toHaveBeenCalledWith({ adminuser: ["admin1", "admin2"] });
  });

  it("should emit only the admin users when an entry is removed", () => {
    const spy = jest.spyOn(component.policyEdit, "emit");
    chipList().triggerEventHandler("valuesChange", []);
    expect(spy).toHaveBeenCalledWith({ adminuser: [] });
  });

  it("should emit only the admin realms when they are selected", () => {
    const spy = jest.spyOn(component.policyEdit, "emit");
    component.selectAdminRealm(["realm2"]);
    expect(spy).toHaveBeenCalledWith({ adminrealm: ["realm2"] });
  });

  it("should add the chips an admin types", async () => {
    const spy = jest.spyOn(component.policyEdit, "emit");
    const input = (fixture.nativeElement as HTMLElement).querySelector("input")!;
    input.value = "admin3";
    input.dispatchEvent(new Event("input"));
    const enter = new KeyboardEvent("keydown", { bubbles: true, cancelable: true });
    Object.defineProperty(enter, "keyCode", { get: () => 13 });
    input.dispatchEvent(enter);
    expect(spy).toHaveBeenCalledWith({ adminuser: ["admin1", "admin3"] });
  });

  describe("info hints", () => {
    const hintTexts = (): string[] =>
      fixture.debugElement.queryAll(By.directive(InfoHintComponent)).map((hint) => hint.componentInstance.text());

    it("explains the admin realm and the admin name", () => {
      expect(hintTexts()).toEqual([
        expect.stringContaining("has an empty realm"),
        expect.stringContaining("A value with a leading ! or - excludes exactly this name")
      ]);
    });

    it("renders each hint inside its own form field", () => {
      const fields = Array.from((fixture.nativeElement as HTMLElement).querySelectorAll("mat-form-field"));
      expect(fields.map((field) => field.querySelectorAll("app-info-hint").length)).toEqual([1, 1]);
    });
  });

  it(
    "passes the axe accessibility checks",
    async () => {
      fixture.detectChanges();
      await fixture.whenStable();
      expect(await axe(fixture.nativeElement)).toHaveNoViolations();
    },
    AXE_TIMEOUT
  );
});
