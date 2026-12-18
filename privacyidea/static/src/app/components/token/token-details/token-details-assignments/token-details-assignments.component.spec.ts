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
import { provideRouter } from "@angular/router";
import { provideHttpClient } from "@angular/common/http";
import { provideHttpClientTesting } from "@angular/common/http/testing";
import { ComponentFixture, TestBed } from "@angular/core/testing";
import { Signal, WritableSignal } from "@angular/core";
import { FieldTree } from "@angular/forms/signals";
import { DetailsEditRegistry } from "@components/shared/details-shared/field-editing/details-edit-registry.service";
import { EditableField } from "@components/shared/details-shared/field-editing/editable-field";
import { AuthService } from "@services/auth/auth.service";
import { ContainerService } from "@services/container/container.service";
import { ContentService } from "@services/content/content.service";
import { DialogService } from "@services/dialog/dialog.service";
import { RealmService } from "@services/realm/realm.service";
import { TokenGroup, TokenGroups, TokenService } from "@services/token/token.service";
import { MockMatDialogRef } from "@testing/mock-mat-dialog-ref";
import {
  MockContainerService,
  MockContentService,
  MockDialogService,
  MockRealmService,
  MockTokenService
} from "@testing/mock-services";
import { MockAuthService } from "@testing/mock-services/mock-auth-service";
import { MockPiResponse } from "@testing/mock-services/mock-utils";
import { mockTokenDetails } from "@testing/mock-token-details";
import { of } from "rxjs";
import { TokenDetailsAssignmentsComponent } from "./token-details-assignments.component";
import { axe } from "@testing/axe";

interface AssignmentsFieldInternals {
  realmsField: EditableField;
  tokengroupField: EditableField;
  containerField: EditableField;
  containerInput: WritableSignal<string>;
  containerForm: FieldTree<string>;
  realmOptions: () => { value: string; label: string; disabled: boolean }[];
  tokengroupSelectOptions: () => { value: string; label: string; disabled: boolean }[];
  tokengroupOptions: WritableSignal<string[]>;
  selectedTokengroup: WritableSignal<string[]>;
  str: (value: unknown) => string;
  removeContainer: () => void;
  openContainerCreateDialog: () => void;
}

describe("TokenDetailsAssignmentsComponent", () => {
  let component: TokenDetailsAssignmentsComponent;
  let internals: AssignmentsFieldInternals;
  let fixture: ComponentFixture<TokenDetailsAssignmentsComponent>;
  let tokenService: MockTokenService;
  let realmService: MockRealmService;
  let containerService: MockContainerService;
  let dialogService: MockDialogService;

  beforeEach(async () => {
    await TestBed.configureTestingModule({
      imports: [TokenDetailsAssignmentsComponent],
      providers: [
        provideHttpClient(),
        provideRouter([]),
        provideHttpClientTesting(),
        DetailsEditRegistry,
        { provide: TokenService, useClass: MockTokenService },
        { provide: AuthService, useClass: MockAuthService },
        { provide: RealmService, useClass: MockRealmService },
        { provide: ContainerService, useClass: MockContainerService },
        { provide: ContentService, useClass: MockContentService },
        { provide: DialogService, useClass: MockDialogService }
      ]
    }).compileComponents();

    fixture = TestBed.createComponent(TokenDetailsAssignmentsComponent);
    component = fixture.componentInstance;
    internals = component as unknown as AssignmentsFieldInternals;
    tokenService = TestBed.inject(TokenService) as unknown as MockTokenService;
    realmService = TestBed.inject(RealmService) as unknown as MockRealmService;
    containerService = TestBed.inject(ContainerService) as unknown as MockContainerService;
    dialogService = TestBed.inject(DialogService) as unknown as MockDialogService;
    fixture.componentRef.setInput("tokenDetails", mockTokenDetails());
    fixture.detectChanges();
  });

  it("should create", () => {
    expect(component).toBeTruthy();
  });

  it("renders the realms, tokengroup and container rows", () => {
    // realms + tokengroup render a list display when not editing
    expect(fixture.nativeElement.querySelectorAll("app-details-list-display").length).toBe(2);
    // container row
    expect(fixture.nativeElement.querySelector(".container-serial-row")).toBeTruthy();

    const keys = Array.from(
      (fixture.nativeElement as HTMLElement).querySelectorAll<HTMLElement>(".detail-field-label")
    ).map((el) => el.textContent?.trim());
    expect(keys).toEqual(["Token Realms", "Token Groups", "Container Serial"]);
  });

  it("computes realmOptions from realmService.realmOptions, disabling the current user realm", () => {
    realmService.realmOptions.set(["realm1", "realm2"]);
    fixture.componentRef.setInput("userRealm", "realm2");
    fixture.detectChanges();

    expect(internals.realmOptions()).toEqual([
      { value: "realm1", label: "realm1", disabled: false },
      { value: "realm2", label: "realm2", disabled: true }
    ]);
  });

  it.each([
    [["tokengroups", "tokengroup_list"], true],
    [["tokengroups"], false],
    [["tokengroup_list"], false]
  ])("with the rights %j offers editing the token groups: %s", (rights, editable) => {
    (TestBed.inject(AuthService) as unknown as MockAuthService).authData.set({
      ...MockAuthService.MOCK_AUTH_DATA,
      rights
    });
    fixture.detectChanges();

    const tokengroupRow = Array.from(
      (fixture.nativeElement as HTMLElement).querySelectorAll<HTMLElement>("app-detail-field-row")
    ).find((row) => row.querySelector(".detail-field-label")?.textContent?.trim() === "Token Groups");
    expect(!!tokengroupRow?.querySelector("app-edit-buttons")).toBe(editable);
  });

  it("computes tokengroupSelectOptions from tokengroupOptions, disabling the current user realm", () => {
    internals.tokengroupOptions.set(["group1", "group2"]);
    fixture.componentRef.setInput("userRealm", "group2");
    fixture.detectChanges();

    expect(internals.tokengroupSelectOptions()).toEqual([
      { value: "group1", label: "group1", disabled: false },
      { value: "group2", label: "group2", disabled: true }
    ]);
  });

  it("realmsField.toggle() seeds selectedRealms from the token realms when entering edit mode", () => {
    fixture.componentRef.setInput("tokenDetails", mockTokenDetails({ realms: ["realmA", "realmB"] }));
    fixture.detectChanges();

    internals.realmsField.toggle();

    expect(internals.realmsField.isEditing()).toBe(true);
    expect(realmService.selectedRealms()).toEqual(["realmA", "realmB"]);
  });

  it("realmsField.cancel() restores selectedRealms from the token realms and leaves edit mode", () => {
    fixture.componentRef.setInput("tokenDetails", mockTokenDetails({ realms: ["realmA"] }));
    fixture.detectChanges();

    internals.realmsField.toggle();
    realmService.selectedRealms.set(["otherRealm"]);

    internals.realmsField.cancel();

    expect(realmService.selectedRealms()).toEqual(["realmA"]);
    expect(internals.realmsField.isEditing()).toBe(false);
  });

  it("realmsField.commit() persists the selected realms by token serial and reloads the token details", async () => {
    const tokenDetails = mockTokenDetails({ realms: ["realmA"], serial: "TOK-1" });
    fixture.componentRef.setInput("tokenDetails", tokenDetails);
    fixture.detectChanges();
    tokenService.setTokenRealm.mockReturnValue(of(MockPiResponse.fromValue(true)));

    internals.realmsField.toggle();
    realmService.selectedRealms.set(["realmB"]);

    await internals.realmsField.commit();

    expect(tokenService.setTokenRealm).toHaveBeenCalledWith("TOK-1", ["realmB"]);
    expect(tokenService.tokenDetailResource.reload).toHaveBeenCalled();
    expect(internals.realmsField.isEditing()).toBe(false);
  });

  it("tokengroupField.toggle() seeds selectedTokengroup and fetches tokengroups when none are loaded yet", () => {
    fixture.componentRef.setInput(
      "tokenDetails",
      mockTokenDetails({ tokengroup: ["group1"] as unknown as TokenGroup[] })
    );
    fixture.detectChanges();
    tokenService.getTokengroups.mockReturnValue(
      of(MockPiResponse.fromValue({ group1: [], group2: [] } as unknown as TokenGroups))
    );

    internals.tokengroupField.toggle();

    expect(internals.tokengroupField.isEditing()).toBe(true);
    expect(internals.selectedTokengroup()).toEqual(["group1"]);
    expect(tokenService.getTokengroups).toHaveBeenCalled();
    expect(internals.tokengroupOptions()).toEqual(["group1", "group2"]);
  });

  it("tokengroupField.toggle() does not refetch tokengroups when options are already loaded", () => {
    internals.tokengroupOptions.set(["existingGroup"]);
    fixture.componentRef.setInput(
      "tokenDetails",
      mockTokenDetails({ tokengroup: ["existingGroup"] as unknown as TokenGroup[] })
    );
    fixture.detectChanges();

    internals.tokengroupField.toggle();

    expect(tokenService.getTokengroups).not.toHaveBeenCalled();
    expect(internals.selectedTokengroup()).toEqual(["existingGroup"]);
    expect(internals.tokengroupOptions()).toEqual(["existingGroup"]);
  });

  it("tokengroupField.toggle() falls back to an empty tokengroup list when the response has no value", () => {
    tokenService.getTokengroups.mockReturnValue(
      of(MockPiResponse.fromValue<TokenGroups>(undefined as unknown as TokenGroups))
    );

    internals.tokengroupField.toggle();

    expect(internals.tokengroupOptions()).toEqual([]);
  });

  it("tokengroupField.cancel() restores selectedTokengroup from the token tokengroup and leaves edit mode", () => {
    fixture.componentRef.setInput(
      "tokenDetails",
      mockTokenDetails({ tokengroup: ["group1"] as unknown as TokenGroup[] })
    );
    fixture.detectChanges();
    tokenService.getTokengroups.mockReturnValue(of(MockPiResponse.fromValue({ group1: [] } as unknown as TokenGroups)));

    internals.tokengroupField.toggle();
    internals.selectedTokengroup.set(["otherGroup"]);

    internals.tokengroupField.cancel();

    expect(internals.selectedTokengroup()).toEqual(["group1"]);
    expect(internals.tokengroupField.isEditing()).toBe(false);
  });

  it("tokengroupField.commit() persists the selected tokengroup by serial and reloads the token details", async () => {
    const tokenDetails = mockTokenDetails({ tokengroup: ["group1"] as unknown as TokenGroup[], serial: "TOK-2" });
    fixture.componentRef.setInput("tokenDetails", tokenDetails);
    fixture.detectChanges();
    tokenService.setTokengroup.mockReturnValue(of(MockPiResponse.fromValue(1)));
    tokenService.getTokengroups.mockReturnValue(of(MockPiResponse.fromValue({ group1: [] } as unknown as TokenGroups)));

    internals.tokengroupField.toggle();
    internals.selectedTokengroup.set(["group2"]);

    await internals.tokengroupField.commit();

    expect(tokenService.setTokengroup).toHaveBeenCalledWith("TOK-2", ["group2"]);
    expect(tokenService.tokenDetailResource.reload).toHaveBeenCalled();
    expect(internals.tokengroupField.isEditing()).toBe(false);
  });

  it("shows the date of the user assignment only when one is passed", () => {
    const assignmentRow = (): HTMLElement | undefined =>
      Array.from(fixture.nativeElement.querySelectorAll("app-detail-field") as HTMLElement[]).find((field) =>
        field.textContent?.includes("Assigned to User")
      );
    expect(assignmentRow()).toBeUndefined();

    fixture.componentRef.setInput("assignmentDate", "19.11.2026, 09:11:57");
    fixture.detectChanges();

    expect(assignmentRow()?.textContent).toContain("19.11.2026, 09:11:57");
  });

  it.each([
    ["admin", false],
    ["self-service", true]
  ])("names the %s container link by the serial it shows and links to the container", (_, selfService) => {
    containerService.containerBelongsToUser.mockReturnValue(true);
    fixture.componentRef.setInput("selfService", selfService);
    fixture.componentRef.setInput("tokenDetails", mockTokenDetails({ container_serial: "CONT-1" }));
    fixture.detectChanges();

    const link: HTMLElement = fixture.nativeElement.querySelector(".container-serial-row a");
    expect(link.hasAttribute("aria-label")).toBe(false);
    expect(link.textContent?.trim()).toBe("CONT-1");
    expect(link.getAttribute("href")).toBe("/containers/details/CONT-1");
  });

  it.each([false, undefined])("shows the self-service container serial as plain text when not owned (%s)", (owns) => {
    containerService.containerBelongsToUser.mockReturnValue(owns);
    fixture.componentRef.setInput("selfService", true);
    fixture.componentRef.setInput("tokenDetails", mockTokenDetails({ container_serial: "CONT-1" }));
    fixture.detectChanges();

    const row: HTMLElement = fixture.nativeElement.querySelector(".container-serial-row");
    expect(row.querySelector("a")).toBeNull();
    expect(row.textContent).toContain("CONT-1");
  });

  describe("container input", () => {
    const input = (): HTMLInputElement | null => fixture.nativeElement.querySelector(".container-serial-row input");

    const openContainerEditing = (): void => {
      internals.containerField.toggle();
      fixture.detectChanges();
    };

    const type = (value: string): void => {
      input()!.value = value;
      input()!.dispatchEvent(new Event("input"));
      fixture.detectChanges();
    };

    const kinds = (): string[] =>
      internals
        .containerForm()
        .errors()
        .map((error) => error.kind);

    it("needs the containers for the token type only while the container field is open", () => {
      expect(containerService.useContainersForTokenTypeWhile).toHaveBeenCalledTimes(1);
      const needed: Signal<boolean> = containerService.useContainersForTokenTypeWhile.mock.calls[0][0];
      expect(needed()).toBe(false);

      openContainerEditing();
      expect(needed()).toBe(true);

      internals.containerField.cancel();
      expect(needed()).toBe(false);
    });

    it("containerField.toggle() clears the typed container and the service selection when entering edit mode", () => {
      containerService.selectedContainerSerial.set("preset");
      internals.containerInput.set("typed");

      internals.containerField.toggle();

      expect(internals.containerField.isEditing()).toBe(true);
      expect(internals.containerInput()).toBe("");
      expect(containerService.selectedContainerSerial()).toBe("");
    });

    it("containerField.cancel() resets the input and the service selection and leaves edit mode", () => {
      openContainerEditing();
      type("CONT-X");
      expect(containerService.selectedContainerSerial()).toBe("CONT-X");

      internals.containerField.cancel();
      fixture.detectChanges();

      expect(internals.containerInput()).toBe("");
      expect(containerService.selectedContainerSerial()).toBe("");
      expect(internals.containerField.isEditing()).toBe(false);
    });

    it("passes every keystroke to the container service", () => {
      openContainerEditing();

      type("C");
      expect(containerService.selectedContainerSerial()).toBe("C");
      type("CO");
      expect(containerService.selectedContainerSerial()).toBe("CO");
    });

    it("leaves the service selection alone while not editing", () => {
      containerService.selectedContainerSerial.set("kept");

      internals.containerInput.set("elsewhere");
      fixture.detectChanges();

      expect(containerService.selectedContainerSerial()).toBe("kept");
    });

    it("takes the container from the autocomplete options", () => {
      (containerService.containersForTokenType as WritableSignal<string[]>).set(["CONT-A", "CONT-B"]);
      openContainerEditing();

      input()!.dispatchEvent(new Event("focusin"));
      input()!.click();
      fixture.detectChanges();
      const option = Array.from(document.querySelectorAll<HTMLElement>("mat-option")).find(
        (el) => el.textContent?.trim() === "CONT-B"
      );
      option!.click();
      fixture.detectChanges();

      expect(internals.containerInput()).toBe("CONT-B");
      expect(containerService.selectedContainerSerial()).toBe("CONT-B");
      expect(input()!.value).toBe("CONT-B");
    });

    it("clears the input with the clear button", () => {
      openContainerEditing();
      type("CONT-1");

      fixture.nativeElement.querySelector(".container-serial-row app-clear-button button").click();
      fixture.detectChanges();

      expect(internals.containerInput()).toBe("");
      expect(containerService.selectedContainerSerial()).toBe("");
      expect(internals.containerForm().dirty()).toBe(true);
    });

    it("requires a container: an empty or blank input is invalid and Save adds nothing", () => {
      (TestBed.inject(AuthService) as unknown as MockAuthService).authData.set({
        ...MockAuthService.MOCK_AUTH_DATA,
        rights: ["container_add_token"]
      });
      openContainerEditing();
      fixture.componentRef.setInput("isAnyEditingOrRevoked", true);
      fixture.detectChanges();
      const save = (): HTMLButtonElement =>
        fixture.nativeElement.querySelector('button[aria-label="Save Container Serial"]') as HTMLButtonElement;

      expect(kinds()).toEqual(["required"]);
      expect(internals.containerField.valid()).toBe(false);
      expect(save().disabled).toBe(false);
      save().click();
      fixture.detectChanges();
      expect(containerService.addToken).not.toHaveBeenCalled();

      type("   ");
      expect(kinds()).toEqual(["required"]);
      expect(save().disabled).toBe(false);
      save().click();
      fixture.detectChanges();
      expect(containerService.addToken).not.toHaveBeenCalled();

      type("CONT-1");
      expect(kinds()).toEqual([]);
      expect(internals.containerField.valid()).toBe(true);
      expect(save().disabled).toBe(false);
    });

    it("shows the required error once the input was left", () => {
      openContainerEditing();
      expect(fixture.nativeElement.querySelector("mat-error")).toBeNull();

      input()!.dispatchEvent(new Event("blur"));
      fixture.detectChanges();

      expect(fixture.nativeElement.querySelector("mat-error").textContent).toContain("Container serial is required.");
    });

    it("containerField.commit() adds the token to the trimmed container and reloads the token details", async () => {
      fixture.componentRef.setInput("tokenDetails", mockTokenDetails({ serial: "TOK-3" }));
      fixture.detectChanges();
      openContainerEditing();
      type(" CONT-9 ");

      await internals.containerField.commit();

      expect(containerService.addToken).toHaveBeenCalledWith("TOK-3", "CONT-9");
      expect(containerService.selectedContainerSerial()).toBe("CONT-9");
      expect(tokenService.tokenDetailResource.reload).toHaveBeenCalled();
      expect(internals.containerField.isEditing()).toBe(false);
    });

    it("containerField.commit() adds nothing and keeps editing when no container was entered", async () => {
      openContainerEditing();
      type("   ");

      await internals.containerField.commit();

      expect(containerService.addToken).not.toHaveBeenCalled();
      expect(internals.containerForm().touched()).toBe(true);
      expect(internals.containerField.isEditing()).toBe(true);
    });
  });

  it("removeContainer() does nothing when the token has no container", () => {
    fixture.componentRef.setInput("tokenDetails", mockTokenDetails({ container_serial: "" }));
    fixture.detectChanges();

    internals.removeContainer();

    expect(containerService.removeToken).not.toHaveBeenCalled();
  });

  it("removeContainer() removes the token from its container and reloads the token details", () => {
    const tokenDetails = mockTokenDetails({ container_serial: "CONT-5", serial: "TOK-4" });
    fixture.componentRef.setInput("tokenDetails", tokenDetails);
    fixture.detectChanges();
    containerService.selectedContainerSerial.set("CONT-5");

    internals.removeContainer();

    expect(containerService.removeToken).toHaveBeenCalledWith("TOK-4", "CONT-5");
    expect(containerService.selectedContainerSerial()).toBe("");
    expect(tokenService.tokenDetailResource.reload).toHaveBeenCalled();
  });

  it("str() returns an empty string for null or undefined and stringifies other values", () => {
    expect(internals.str(null)).toBe("");
    expect(internals.str(undefined)).toBe("");
    expect(internals.str(123)).toBe("123");
    expect(internals.str("abc")).toBe("abc");
  });

  it("openContainerCreateDialog() passes the token owner to the dialog and selects the created serial", () => {
    fixture.componentRef.setInput("tokenDetails", mockTokenDetails({ username: "alice", user_realm: "realm1" }));
    fixture.detectChanges();

    internals.openContainerCreateDialog();

    expect(dialogService.openDialog).toHaveBeenCalledWith(
      expect.objectContaining({ data: { username: "alice", userRealm: "realm1" } })
    );
    const dialogRef = dialogService.openDialog.mock.results[0].value as MockMatDialogRef<unknown, string>;
    dialogRef.close("CONT-NEW");

    expect(containerService.selectedContainerSerial()).toBe("CONT-NEW");
    expect(internals.containerInput()).toBe("CONT-NEW");
  });

  it("openContainerCreateDialog() passes no user for an unassigned token and keeps the selection on cancel", () => {
    containerService.selectedContainerSerial.set("CONT-OLD");

    internals.openContainerCreateDialog();

    expect(dialogService.openDialog).toHaveBeenCalledWith(expect.objectContaining({ data: {} }));
    const dialogRef = dialogService.openDialog.mock.results[0].value as MockMatDialogRef<unknown, string>;
    dialogRef.close(undefined);

    expect(containerService.selectedContainerSerial()).toBe("CONT-OLD");
  });

  it("passes the axe accessibility checks with a linked container", async () => {
    containerService.containerBelongsToUser.mockReturnValue(true);
    fixture.componentRef.setInput("tokenDetails", mockTokenDetails({ container_serial: "CONT-1" }));
    fixture.detectChanges();

    expect(await axe(fixture.nativeElement)).toHaveNoViolations();
  });
});
