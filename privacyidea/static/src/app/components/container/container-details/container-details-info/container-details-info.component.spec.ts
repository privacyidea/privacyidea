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
import { signal } from "@angular/core";
import { ComponentFixture, TestBed } from "@angular/core/testing";
import { of } from "rxjs";

import { provideHttpClient } from "@angular/common/http";
import { provideHttpClientTesting } from "@angular/common/http/testing";
import { AuthService } from "@services/auth/auth.service";
import { ContainerService } from "@services/container/container.service";
import { MockContainerService, MockLocalService, MockNotificationService } from "@testing/mock-services";
import { MockAuthService } from "@testing/mock-services/mock-auth-service";
import { ContainerDetailsInfoComponent, ContainerInfoDetail } from "./container-details-info.component";
import { axe } from "@testing/axe";

describe("ContainerDetailsInfoComponent", () => {
  let fixture: ComponentFixture<ContainerDetailsInfoComponent>;
  let component: ContainerDetailsInfoComponent;
  let containerService: MockContainerService;

  const makeInfoEl = (value: Record<string, string>): ContainerInfoDetail<Record<string, string>> => ({
    keyMap: { label: "Info", key: "info" },
    isEditing: signal(false),
    value
  });

  const makeOtherEl = (key: string, value: unknown): ContainerInfoDetail => ({
    keyMap: { label: key, key },
    isEditing: signal(false),
    value
  });

  beforeEach(async () => {
    jest.clearAllMocks();

    await TestBed.configureTestingModule({
      imports: [ContainerDetailsInfoComponent],
      providers: [
        provideHttpClient(),
        provideHttpClientTesting(),
        { provide: ContainerService, useClass: MockContainerService },
        { provide: AuthService, useClass: MockAuthService },
        MockLocalService,
        MockNotificationService
      ]
    }).compileComponents();

    containerService = TestBed.inject(ContainerService) as unknown as MockContainerService;

    fixture = TestBed.createComponent(ContainerDetailsInfoComponent);
    component = fixture.componentInstance;

    const infoArr: ContainerInfoDetail<Record<string, string>>[] = [makeInfoEl({ a: "1" })];
    const detailArr: ContainerInfoDetail[] = [makeOtherEl("info", {})];

    fixture.componentRef.setInput("infoData", infoArr as unknown as ContainerInfoDetail[]);
    fixture.componentRef.setInput("detailData", detailArr as unknown as ContainerInfoDetail[]);
    fixture.componentRef.setInput("isAnyEditingOrRevoked", false);
    fixture.componentRef.setInput("isEditingInfo", false);
    fixture.componentRef.setInput("isEditingUser", false);

    containerService.containerSerial.set("CONT-7");

    fixture.detectChanges();
  });

  it("creates", () => {
    expect(component).toBeTruthy();
  });

  it("saveInfo adds key/value if provided, calls setContainerInfos, resets newInfo, turns off edit, and reloads", () => {
    component.isEditingInfo.set(true);
    component.newInfo.set({ key: "b", value: "2" });

    (containerService.setContainerInfos as jest.Mock).mockReturnValue(of({}));

    component.saveInfo();

    expect(containerService.setContainerInfos).toHaveBeenCalledWith("CONT-7", { a: "1", b: "2" });
    expect(component.newInfo()).toEqual({ key: "", value: "" });
    expect(component.isEditingInfo()).toBe(false);
    expect(containerService.containerDetailsResource.reload).toHaveBeenCalledTimes(1);
  });

  it("saveInfo without new pair still calls setContainerInfos and reloads", () => {
    component.isEditingInfo.set(true);
    component.newInfo.set({ key: "", value: "" });

    (containerService.setContainerInfos as jest.Mock).mockReturnValue(of({}));

    component.saveInfo();

    expect(containerService.setContainerInfos).toHaveBeenCalledWith("CONT-7", { a: "1" });
    expect(component.isEditingInfo()).toBe(false);
    expect(containerService.containerDetailsResource.reload).toHaveBeenCalledTimes(1);
  });

  it("deleteInfo calls service, marks info section as editing, and reloads", () => {
    component.isEditingInfo.set(false);

    component.deleteInfo("a");

    expect(containerService.deleteInfo).toHaveBeenCalledWith("CONT-7", "a");
    expect(component.isEditingInfo()).toBe(true);
    expect(containerService.containerDetailsResource.reload).toHaveBeenCalledTimes(1);
  });

  describe("editing the stored values", () => {
    const field = (): HTMLTextAreaElement => fixture.nativeElement.querySelector(".info-edit-field textarea");
    const readOnlyText = (): string => fixture.nativeElement.querySelector(".info-value").textContent.trim();
    const typeValue = (value: string): void => {
      field().value = value;
      field().dispatchEvent(new Event("input"));
      fixture.detectChanges();
    };

    it("shows the stored values in the editor", () => {
      fixture.componentRef.setInput("isEditingInfo", true);
      fixture.detectChanges();

      expect(field().value).toBe("1");
    });

    it("keeps typed text in the draft and leaves the stored info alone", () => {
      fixture.componentRef.setInput("isEditingInfo", true);
      fixture.detectChanges();

      typeValue("changed");

      expect(component.draftInfo()).toEqual({ a: "changed" });
      expect((component.infoData()[0].value as Record<string, string>)["a"]).toBe("1");
    });

    it("discards the typed text when editing is cancelled", () => {
      fixture.componentRef.setInput("isEditingInfo", true);
      fixture.detectChanges();
      typeValue("changed");

      component.toggleInfoEdit();
      fixture.detectChanges();

      expect(readOnlyText()).toBe("1");
      expect(component.draftInfo()).toEqual({ a: "1" });

      component.toggleInfoEdit();
      fixture.detectChanges();
      expect(field().value).toBe("1");
    });

    it("saves the typed text", () => {
      fixture.componentRef.setInput("isEditingInfo", true);
      fixture.detectChanges();
      typeValue("changed");
      (containerService.setContainerInfos as jest.Mock).mockReturnValue(of({}));

      component.saveInfo();

      expect(containerService.setContainerInfos).toHaveBeenCalledWith("CONT-7", { a: "changed" });
      expect(component.infoData()[0].value).toEqual({ a: "changed" });
    });

    it("starts from the reloaded values", () => {
      fixture.componentRef.setInput("isEditingInfo", true);
      fixture.detectChanges();
      typeValue("changed");

      fixture.componentRef.setInput("infoData", [makeInfoEl({ a: "2" })] as unknown as ContainerInfoDetail[]);
      fixture.detectChanges();

      expect(component.draftInfo()).toEqual({ a: "2" });
    });
  });

  describe("the 'add' row", () => {
    const field = (selector: string): HTMLInputElement =>
      fixture.nativeElement.querySelector(`.info-add-row ${selector}`);

    const type = (selector: string, value: string): void => {
      const el = field(selector);
      el.value = value;
      el.dispatchEvent(new Event("input"));
      fixture.detectChanges();
    };

    const kinds = (name: "key" | "value"): string[] => {
      const field = component["newInfoForm"][name];
      return field()
        .errors()
        .map((error) => error.kind);
    };

    const setRights = (): void => {
      (TestBed.inject(AuthService) as unknown as MockAuthService).authData.set({
        ...MockAuthService.MOCK_AUTH_DATA,
        rights: ["container_info"]
      });
    };

    const startEditing = (): void => {
      fixture.componentRef.setInput("isEditingInfo", true);
      fixture.detectChanges();
    };

    it("takes typed text into the model", () => {
      startEditing();

      type("input", "b");
      type("textarea", "2");

      expect(component.newInfo()).toEqual({ key: "b", value: "2" });
    });

    it("accepts an empty row", () => {
      startEditing();

      expect(component.canSave()).toBe(true);
    });

    it("requires a value once a key is typed and a key once a value is typed", () => {
      startEditing();

      type("input", "b");
      expect(kinds("value")).toEqual(["required"]);
      expect(component.canSave()).toBe(false);

      type("input", "");
      type("textarea", "2");
      expect(kinds("key")).toEqual(["required"]);
      expect(component.canSave()).toBe(false);
    });

    it("tells screen readers the key is required once a value is typed", () => {
      startEditing();
      expect(field("input").getAttribute("aria-required")).toBe("false");
      expect(field("textarea").getAttribute("aria-required")).toBe("false");

      type("textarea", "2");
      expect(field("input").getAttribute("aria-required")).toBe("true");
      expect(field("textarea").getAttribute("aria-required")).toBe("false");
    });

    it("tells screen readers the value is required once a key is typed", () => {
      startEditing();

      type("input", "b");
      expect(field("textarea").getAttribute("aria-required")).toBe("true");
      expect(field("input").getAttribute("aria-required")).toBe("false");
    });

    it("labels the add row fields Key and Info and shows no placeholder", () => {
      startEditing();
      const label = (selector: string) => field(selector).closest("mat-form-field")?.querySelector("mat-label");

      expect(label("input")?.textContent?.trim()).toBe("Key");
      expect(label("textarea")?.textContent?.trim()).toBe("Info");
      expect(field("input").hasAttribute("placeholder")).toBe(false);
      expect(field("textarea").hasAttribute("placeholder")).toBe(false);
    });

    it("shows the star of the key in its label once a value is typed and no star beside the fields", () => {
      startEditing();
      const star = (selector: string) =>
        field(selector).closest("mat-form-field")?.querySelector("label .mat-mdc-form-field-required-marker");
      expect(star("input")).toBeFalsy();

      type("textarea", "2");
      expect(star("input")).toBeTruthy();
      expect(star("textarea")).toBeFalsy();
      expect(fixture.nativeElement.querySelectorAll(".info-add-row .required-marker").length).toBe(0);
    });

    it("shows the star of the value in its label once a key is typed", () => {
      startEditing();
      const star = (selector: string) =>
        field(selector).closest("mat-form-field")?.querySelector("label .mat-mdc-form-field-required-marker");

      type("input", "b");
      expect(star("textarea")).toBeTruthy();
      expect(star("input")).toBeFalsy();
      expect(fixture.nativeElement.querySelectorAll(".info-add-row .required-marker").length).toBe(0);
    });

    it("rejects a key the info already holds", () => {
      startEditing();

      type("input", " a ");
      type("textarea", "2");

      expect(kinds("key")).toEqual(["keyExists"]);
      expect(component.canSave()).toBe(false);
    });

    it("shows the errors once the inputs were left", () => {
      startEditing();
      type("input", "a");
      type("textarea", "");
      field("input").dispatchEvent(new Event("blur"));
      fixture.detectChanges();
      expect(fixture.nativeElement.querySelector(".info-add-row mat-error").textContent).toContain("already exists");

      type("input", "b");
      field("textarea").dispatchEvent(new Event("blur"));
      fixture.detectChanges();
      expect(fixture.nativeElement.querySelector(".info-add-row mat-error").textContent).toContain(
        "Info is required."
      );

      type("input", "");
      type("textarea", "2");
      field("input").dispatchEvent(new Event("blur"));
      fixture.detectChanges();
      expect(fixture.nativeElement.querySelector(".info-add-row mat-error").textContent).toContain("Key is required.");
    });

    it("sends nothing on Save while the row is incomplete and sends once it is complete", () => {
      setRights();
      fixture.componentRef.setInput("isAnyEditingOrRevoked", true);
      startEditing();
      (containerService.setContainerInfos as jest.Mock).mockReturnValue(of({}));
      const save = (): HTMLButtonElement => fixture.nativeElement.querySelector('button[aria-label="Save"]');

      expect(save().disabled).toBe(false);

      type("input", "b");
      expect(save().disabled).toBe(false);
      save().click();
      expect(containerService.setContainerInfos).not.toHaveBeenCalled();

      type("textarea", "2");
      expect(save().disabled).toBe(false);
      save().click();
      expect(containerService.setContainerInfos).toHaveBeenCalledWith("CONT-7", { a: "1", b: "2" });
    });

    it("keeps Save enabled while the row is incomplete and focuses the missing key on click", async () => {
      setRights();
      fixture.componentRef.setInput("isAnyEditingOrRevoked", true);
      startEditing();
      const save = (): HTMLButtonElement => fixture.nativeElement.querySelector('button[aria-label="Save"]');
      type("textarea", "2");

      expect(save().disabled).toBe(false);
      save().click();
      fixture.detectChanges();
      await fixture.whenStable();

      expect(containerService.setContainerInfos).not.toHaveBeenCalled();
      expect(field("input").closest("mat-form-field")!.classList).toContain("mat-form-field-invalid");
      expect(document.activeElement).toBe(field("input"));
    });

    it("saveInfo sends nothing and touches both inputs while the row is invalid", () => {
      startEditing();
      type("input", "b");

      component.saveInfo();

      expect(containerService.setContainerInfos).not.toHaveBeenCalled();
      expect(component["newInfoForm"].key().touched()).toBe(true);
      expect(component["newInfoForm"].value().touched()).toBe(true);
      expect(component.isEditingInfo()).toBe(true);
    });

    it("saveInfo stores the key trimmed", () => {
      startEditing();
      type("input", " b ");
      type("textarea", "2");
      (containerService.setContainerInfos as jest.Mock).mockReturnValue(of({}));

      component.saveInfo();

      expect(containerService.setContainerInfos).toHaveBeenCalledWith("CONT-7", { a: "1", b: "2" });
    });

    it("clears the row when editing is toggled off", () => {
      startEditing();
      type("input", "b");
      type("textarea", "2");

      component.toggleInfoEdit();

      expect(component.newInfo()).toEqual({ key: "", value: "" });
      expect(component["newInfoForm"]().dirty()).toBe(false);
    });

    it("canSave is true outside of editing even if the row holds text", () => {
      component.newInfo.set({ key: "b", value: "" });

      expect(component.canSave()).toBe(true);
    });
  });

  it("passes the axe accessibility checks", async () => {
    fixture.detectChanges();

    expect(await axe(fixture.nativeElement)).toHaveNoViolations();
  });
});
