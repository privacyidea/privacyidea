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
import { provideHttpClient } from "@angular/common/http";
import { provideHttpClientTesting } from "@angular/common/http/testing";
import { Signal, signal, Type } from "@angular/core";
import { ComponentFixture, TestBed } from "@angular/core/testing";
import { EditableElement } from "@components/shared/edit-buttons/edit-buttons.component";
import { ContentService } from "@services/content/content.service";
import { RealmService } from "@services/realm/realm.service";
import { TableUtilsService } from "@services/table-utils/table-utils.service";
import { UserService } from "@services/user/user.service";
import { axe } from "@testing/axe";
import { MockContentService, MockRealmService, MockTableUtilsService, MockUserService } from "@testing/mock-services";
import { MatAutocompleteTrigger } from "@angular/material/autocomplete";
import { MatOption } from "@angular/material/core";
import { By } from "@angular/platform-browser";
import { DetailsUserCardComponent } from "./details-user-card.component";
import { provideRouter } from "@angular/router";

function row(key: string, value: string): EditableElement {
  return { keyMap: { key, label: key } as EditableElement["keyMap"], value, isEditing: signal(false) };
}

const assignedUser = [row("user_realm", "realm1"), row("username", "alice"), row("user_id", "1001")];
const noUser = [row("user_realm", ""), row("username", ""), row("user_id", "")];

describe("DetailsUserCardComponent", () => {
  let fixture: ComponentFixture<DetailsUserCardComponent>;
  let component: DetailsUserCardComponent;
  let userService: MockUserService;
  let realmService: MockRealmService;

  const icons = (): (string | undefined)[] =>
    Array.from((fixture.nativeElement as HTMLElement).querySelectorAll(".details-card-actions button mat-icon")).map(
      (icon) => icon.textContent?.trim()
    );
  // Finds a button by its accessible name: the aria-label of an icon button, or the visible label of the others.
  const button = (label: string): HTMLButtonElement | null =>
    (Array.from(fixture.nativeElement.querySelectorAll("button")) as HTMLButtonElement[]).find(
      (candidate) =>
        candidate.getAttribute("aria-label") === label ||
        candidate.textContent?.replace(candidate.querySelector("mat-icon")?.textContent ?? "", "").trim() === label
    ) ?? null;

  function create<T extends DetailsUserCardComponent>(
    type: Type<T>,
    inputs: Record<string, unknown>
  ): ComponentFixture<T> {
    const created = TestBed.createComponent(type);
    created.componentRef.setInput("userKey", "username");
    for (const [name, value] of Object.entries(inputs)) {
      created.componentRef.setInput(name, value);
    }
    created.detectChanges();
    return created;
  }

  beforeEach(async () => {
    await TestBed.configureTestingModule({
      imports: [DetailsUserCardComponent],
      providers: [
        provideRouter([]),
        provideHttpClient(),
        provideHttpClientTesting(),
        { provide: TableUtilsService, useClass: MockTableUtilsService },
        { provide: UserService, useClass: MockUserService },
        { provide: ContentService, useClass: MockContentService },
        { provide: RealmService, useClass: MockRealmService }
      ]
    }).compileComponents();

    userService = TestBed.inject(UserService) as unknown as MockUserService;
    realmService = TestBed.inject(RealmService) as unknown as MockRealmService;
  });

  describe("administrator card", () => {
    function render(inputs: Record<string, unknown>): void {
      fixture = create(DetailsUserCardComponent, inputs);
      component = fixture.componentInstance;
    }

    it("renders a row for each entry and the user as a link to the user details", () => {
      render({ userData: assignedUser });

      expect(fixture.nativeElement.querySelectorAll("tr[mat-row]")).toHaveLength(3);
      const link: HTMLAnchorElement = fixture.nativeElement.querySelector("a[href]");
      expect(link.textContent?.trim()).toBe("alice");
      expect(link.getAttribute("href")).toMatch(/\/users\/details\/alice\?realm=/);
    });

    it("shows its actions in the card header, not in the user row", () => {
      render({ userData: assignedUser, unassignAllowed: true });

      const unassign = button("Unassign User")!;
      expect(unassign.closest(".details-card-actions")).not.toBeNull();
      expect(unassign.closest("table")).toBeNull();
    });

    it("finds the user row by the given key", () => {
      render({ userData: [row("user_name", "bob")], userKey: "user_name", unassignAllowed: true });

      expect(fixture.nativeElement.querySelector("a[href]")?.textContent?.trim()).toBe("bob");
      expect(icons()).toEqual(["person_remove"]);
    });

    it("offers to unassign an assigned user only with the unassign right", () => {
      render({ userData: assignedUser, assignAllowed: true, unassignAllowed: true });
      expect(icons()).toEqual(["person_remove"]);

      fixture.componentRef.setInput("unassignAllowed", false);
      fixture.detectChanges();
      expect(icons()).toEqual([]);
    });

    it("shows an empty state instead of empty rows when no user is assigned", () => {
      render({ userData: noUser, assignAllowed: true });

      expect(fixture.nativeElement.querySelector("table")).toBeNull();
      expect(fixture.nativeElement.querySelector(".user-empty-state")?.textContent).toContain("No user assigned");
      expect(icons()).toEqual([]);
    });

    it("shows the owner rows and Unassign User for an owner the user store no longer knows", () => {
      const unknownOwner = [
        row("user_realm", "realm1"),
        row("username", ""),
        row("resolver", "res1"),
        row("user_id", "1001")
      ];
      render({ userData: unknownOwner, assignAllowed: true, unassignAllowed: true });

      expect(fixture.nativeElement.querySelector(".user-empty-state")).toBeNull();
      expect(fixture.nativeElement.querySelectorAll("tr[mat-row]")).toHaveLength(4);
      expect(button("Assign User")).toBeNull();
      expect(icons()).toEqual(["person_remove"]);
      // An empty name gets no link, which would be a focusable link without a name.
      expect(fixture.nativeElement.querySelector("a[href]")).toBeNull();
    });

    it("shows the empty state when only a history row such as the last assignment has a value", () => {
      render({
        userData: [...noUser, row("assignment_date", "2026-12-01 10:00")],
        historyKeys: ["assignment_date"],
        assignAllowed: true
      });

      expect(fixture.nativeElement.querySelector(".user-empty-state")).not.toBeNull();
      expect(button("Assign User")).not.toBeNull();
    });

    it("offers Assign User in the empty state with the assign right alone", () => {
      render({ userData: noUser, assignAllowed: true, unassignAllowed: false });
      expect(button("Assign User")!.closest(".user-empty-state")).not.toBeNull();

      fixture.componentRef.setInput("assignAllowed", false);
      fixture.componentRef.setInput("unassignAllowed", true);
      fixture.detectChanges();
      expect(button("Assign User")).toBeNull();
      expect(fixture.nativeElement.querySelector(".user-empty-state")).not.toBeNull();
    });

    it("disables Assign User while another field of the page is edited, so the card keeps its layout", () => {
      render({ userData: noUser, assignAllowed: true, blockEditing: true });

      expect(button("Assign User")!.disabled).toBe(true);
    });

    it("starts editing with the realm and user fields, even before a realm is selected", () => {
      userService.selectedUserRealm.set("");
      render({ userData: noUser, assignAllowed: true });

      button("Assign User")!.click();
      fixture.detectChanges();

      expect(component.isEditing()).toBe(true);
      expect(realmService.defaultRealmResource.reload).toHaveBeenCalled();
      expect(fixture.nativeElement.querySelector("mat-select")).not.toBeNull();
      expect(fixture.nativeElement.querySelector("input[matInput]")).not.toBeNull();
    });

    it("puts the focus on the realm selection when editing starts", async () => {
      render({ userData: noUser, assignAllowed: true });

      button("Assign User")!.click();
      fixture.detectChanges();
      await new Promise<void>((resolve) => queueMicrotask(resolve));

      expect(document.activeElement).toBe(fixture.nativeElement.querySelector("mat-select"));
    });

    it("shows the realm, then the user, then Save and Cancel in the assign form", () => {
      render({ userData: noUser, assignAllowed: true, blockEditing: true, isEditing: true });

      const form: HTMLElement = fixture.nativeElement.querySelector(".user-assign-form");
      const fields = Array.from(form.querySelectorAll("mat-select, input[matInput]")).map((field) => field.tagName);
      expect(fields).toEqual(["MAT-SELECT", "INPUT"]);
      expect(button("Save")!.closest(".user-assign-form")).toBe(form);
      expect(button("Cancel")!.closest(".user-assign-form")).toBe(form);
      expect(icons()).toEqual([]);
    });

    it("needs the user list only while the assign form is open", () => {
      render({ userData: noUser, assignAllowed: true });
      expect(userService.useUserListWhile).toHaveBeenCalledTimes(1);
      const needed: Signal<boolean> = userService.useUserListWhile.mock.calls[0][0];
      expect(needed()).toBe(false);

      button("Assign User")!.click();
      fixture.detectChanges();
      expect(needed()).toBe(true);

      button("Cancel")!.click();
      fixture.detectChanges();
      expect(needed()).toBe(false);
    });

    it("moves the focus back to Assign User after cancelling", async () => {
      render({ userData: noUser, assignAllowed: true });
      button("Assign User")!.click();
      fixture.detectChanges();

      button("Cancel")!.click();
      fixture.detectChanges();
      await fixture.whenStable();

      expect(document.activeElement).toBe(button("Assign User"));
    });

    const chooseUser = (realm: string, user: string): void => {
      userService.selectedUserRealm.set(realm);
      userService.selectionFilter.set(user);
      fixture.detectChanges();
    };

    it("disables Save until both the realm and the user are chosen", () => {
      render({ userData: noUser, assignAllowed: true, blockEditing: true, isEditing: true });

      chooseUser("", "");
      expect(button("Save")!.disabled).toBe(true);
      chooseUser("realm1", "");
      expect(button("Save")!.disabled).toBe(true);
      chooseUser("", "alice");
      expect(button("Save")!.disabled).toBe(true);
      chooseUser("realm1", "alice");
      expect(button("Save")!.disabled).toBe(false);
    });

    it("saves an assign form only with the realm and the user, and blocks nothing without an open form", () => {
      render({ userData: noUser, assignAllowed: true, isEditing: false });
      chooseUser("", "");
      expect(component.canSave()).toBe(true);

      component.isEditing.set(true);
      expect(component.canSave()).toBe(false);
      chooseUser("realm1", "alice");
      expect(component.canSave()).toBe(true);
    });

    it("emits assign on save and leaves the request to the page", () => {
      render({ userData: noUser, assignAllowed: true, blockEditing: true, isEditing: true });
      chooseUser("realm1", "alice");
      const assign = jest.fn();
      component.assign.subscribe(assign);

      button("Save")!.click();

      expect(assign).toHaveBeenCalledTimes(1);
      expect(component.isEditing()).toBe(true);
    });

    it("keeps Save focusable but inert while the page assigns the user", () => {
      render({ userData: noUser, assignAllowed: true, blockEditing: true, isEditing: true, saving: true });
      chooseUser("realm1", "alice");
      const assign = jest.fn();
      component.assign.subscribe(assign);

      const save = button("Save")!;
      save.click();

      expect(save.disabled).toBe(false);
      expect(save.getAttribute("aria-disabled")).toBe("true");
      expect(assign).not.toHaveBeenCalled();
    });

    describe("keys in the user field", () => {
      const userInput = (): HTMLInputElement => fixture.nativeElement.querySelector("input[matInput]");
      const press = (key: string): KeyboardEvent => {
        const event = new KeyboardEvent("keydown", { key, cancelable: true });
        userInput().dispatchEvent(event);
        return event;
      };
      const userTrigger = (): MatAutocompleteTrigger =>
        fixture.debugElement.query(By.directive(MatAutocompleteTrigger)).injector.get(MatAutocompleteTrigger);
      const openUserList = (): void => {
        jest.spyOn(userTrigger(), "panelOpen", "get").mockReturnValue(true);
      };
      const highlightOption = (): void => {
        jest.spyOn(userTrigger(), "activeOption", "get").mockReturnValue({} as MatOption);
      };

      beforeEach(() => {
        render({ userData: noUser, assignAllowed: true, blockEditing: true, isEditing: true });
        chooseUser("realm1", "alice");
      });

      it("does not save on Enter while the user is missing", () => {
        const assign = jest.fn();
        component.assign.subscribe(assign);
        chooseUser("realm1", "");

        press("Enter");

        expect(assign).not.toHaveBeenCalled();
      });

      it("saves on Enter", () => {
        const assign = jest.fn();
        component.assign.subscribe(assign);

        expect(press("Enter").defaultPrevented).toBe(true);
        expect(assign).toHaveBeenCalledTimes(1);
      });

      it("does not save on Enter while the page assigns the user", () => {
        const assign = jest.fn();
        component.assign.subscribe(assign);
        fixture.componentRef.setInput("saving", true);
        fixture.detectChanges();

        expect(press("Enter").defaultPrevented).toBe(true);
        expect(assign).not.toHaveBeenCalled();
      });

      it("leaves Enter to the open user list while an option is highlighted", () => {
        const assign = jest.fn();
        component.assign.subscribe(assign);
        openUserList();
        highlightOption();

        press("Enter");

        expect(assign).not.toHaveBeenCalled();
      });

      it("saves on Enter while the user list is open without a highlighted option", () => {
        const assign = jest.fn();
        component.assign.subscribe(assign);
        openUserList();

        expect(press("Enter").defaultPrevented).toBe(true);
        expect(assign).toHaveBeenCalledTimes(1);
      });

      it("cancels on Escape", () => {
        press("Escape");

        expect(component.isEditing()).toBe(false);
      });

      it("leaves Escape to the open user list", () => {
        openUserList();

        press("Escape");

        expect(component.isEditing()).toBe(true);
      });
    });

    it("leaves edit mode on cancel and clears the user filter", () => {
      render({ userData: noUser, assignAllowed: true, blockEditing: true, isEditing: true });
      userService.selectionFilter.set("ali");

      button("Cancel")!.click();

      expect(component.isEditing()).toBe(false);
      expect(userService.selectionFilter()).toBe("");
    });

    it("emits unassign", () => {
      render({ userData: assignedUser, unassignAllowed: true });
      const unassign = jest.fn();
      component.unassign.subscribe(unassign);

      button("Unassign User")!.click();

      expect(unassign).toHaveBeenCalledTimes(1);
    });

    it("passes the axe accessibility checks", async () => {
      render({ userData: assignedUser, assignAllowed: true, unassignAllowed: true });

      expect(await axe(fixture.nativeElement)).toHaveNoViolations();
    });
  });
});
