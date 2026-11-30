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
import { signal, Type } from "@angular/core";
import { ComponentFixture, TestBed } from "@angular/core/testing";
import { EditableElement } from "@components/shared/edit-buttons/edit-buttons.component";
import { ContentService } from "@services/content/content.service";
import { RealmService } from "@services/realm/realm.service";
import { TableUtilsService } from "@services/table-utils/table-utils.service";
import { UserService } from "@services/user/user.service";
import { axe } from "@testing/axe";
import { MockContentService, MockRealmService, MockTableUtilsService, MockUserService } from "@testing/mock-services";
import { MatAutocompleteTrigger } from "@angular/material/autocomplete";
import { By } from "@angular/platform-browser";
import { DetailsUserCardComponent } from "./details-user-card.component";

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
    Array.from((fixture.nativeElement as HTMLElement).querySelectorAll(".details-card-actions button mat-icon")).map((icon) =>
      icon.textContent?.trim()
    );
  const button = (label: string): HTMLButtonElement | null =>
    fixture.nativeElement.querySelector(`button[aria-label="${label}"]`);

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
      expect(fixture.nativeElement.querySelector("a[role='button']")?.textContent?.trim()).toBe("alice");
    });

    it("shows its actions in the card header, not in the user row", () => {
      render({ userData: assignedUser, unassignAllowed: true });

      const unassign = button("Unassign User")!;
      expect(unassign.closest(".details-card-actions")).not.toBeNull();
      expect(unassign.closest("table")).toBeNull();
    });

    it("finds the user row by the given key", () => {
      render({ userData: [row("user_name", "bob")], userKey: "user_name", unassignAllowed: true });

      expect(fixture.nativeElement.querySelector("a[role='button']")?.textContent?.trim()).toBe("bob");
      expect(icons()).toEqual(["person_remove"]);
    });

    it("offers to unassign an assigned user only with the unassign right", () => {
      render({ userData: assignedUser, assignAllowed: true, unassignAllowed: true });
      expect(icons()).toEqual(["person_remove"]);

      fixture.componentRef.setInput("unassignAllowed", false);
      fixture.detectChanges();
      expect(icons()).toEqual([]);
    });

    it("offers to assign a user with the assign right alone", () => {
      render({ userData: noUser, assignAllowed: true, unassignAllowed: false });
      expect(icons()).toEqual(["person_add"]);

      fixture.componentRef.setInput("assignAllowed", false);
      fixture.componentRef.setInput("unassignAllowed", true);
      fixture.detectChanges();
      expect(icons()).toEqual([]);
    });

    it("hides its actions while another field of the page is edited", () => {
      render({ userData: noUser, assignAllowed: true, blockEditing: true });

      expect(icons()).toEqual([]);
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

    it("keeps save and cancel while it is the field being edited", () => {
      render({ userData: noUser, assignAllowed: true, blockEditing: true, isEditing: true });

      expect(button("Save")).not.toBeNull();
      expect(button("Cancel")).not.toBeNull();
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

    it("emits assign on save and leaves the request to the page", () => {
      render({ userData: noUser, assignAllowed: true, blockEditing: true, isEditing: true });
      chooseUser("realm1", "alice");
      const assign = jest.fn();
      component.assign.subscribe(assign);

      button("Save")!.click();

      expect(assign).toHaveBeenCalledTimes(1);
      expect(component.isEditing()).toBe(true);
    });

    describe("keys in the user field", () => {
      const userInput = (): HTMLInputElement => fixture.nativeElement.querySelector("input[matInput]");
      const press = (key: string): KeyboardEvent => {
        const event = new KeyboardEvent("keydown", { key, cancelable: true });
        userInput().dispatchEvent(event);
        return event;
      };
      const openUserList = (): void => {
        const trigger = fixture.debugElement.query(By.directive(MatAutocompleteTrigger)).injector.get(MatAutocompleteTrigger);
        jest.spyOn(trigger, "panelOpen", "get").mockReturnValue(true);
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

      it("leaves Enter to the open user list", () => {
        const assign = jest.fn();
        component.assign.subscribe(assign);
        openUserList();

        press("Enter");

        expect(assign).not.toHaveBeenCalled();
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
