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
import { ComponentFixture, TestBed } from "@angular/core/testing";
import { MAT_DIALOG_DATA, MatDialogModule, MatDialogRef } from "@angular/material/dialog";
import { of } from "rxjs";

import { TokenSshMachineAssignDialogComponent } from "./token-ssh-machine-attach-dialog";

import { Applications, ApplicationService } from "@services/application/application.service";
import { Machine, MachineService } from "@services/machine/machine.service";
import { UserData, UserService } from "@services/user/user.service";
import { MockApplicationService, MockMachineService, MockUserService } from "@testing/mock-services";
import { MockPiResponse } from "@testing/mock-services/mock-utils";
import { clearOverlays, flushFixture, matSelectAt, pickOption, typeInto } from "@testing/enroll-form-dom";
import { axe } from "@testing/axe";

describe("TokenSshMachineAssignDialogComponent", () => {
  let component: TokenSshMachineAssignDialogComponent;
  let fixture: ComponentFixture<TokenSshMachineAssignDialogComponent>;
  let dialogRef: { close: jest.Mock };
  let applicationService: MockApplicationService;
  let machineService: MockMachineService;
  let userService: MockUserService;

  beforeEach(async () => {
    dialogRef = { close: jest.fn() };
    applicationService = new MockApplicationService();
    machineService = new MockMachineService();
    userService = new MockUserService();

    await TestBed.configureTestingModule({
      imports: [TokenSshMachineAssignDialogComponent, MatDialogModule],
      providers: [
        provideHttpClient(),
        provideHttpClientTesting(),
        { provide: MAT_DIALOG_DATA, useValue: { tokenSerial: "SER-SSH", tokenDetails: {}, tokenType: "ssh" } },
        { provide: MatDialogRef, useValue: dialogRef },
        { provide: ApplicationService, useValue: applicationService },
        { provide: MachineService, useValue: machineService },
        { provide: UserService, useValue: userService }
      ]
    }).compileComponents();

    fixture = TestBed.createComponent(TokenSshMachineAssignDialogComponent);
    component = fixture.componentInstance;

    machineService.machines.set([
      { id: 1, hostname: ["host-1"], ip: "10.0.0.1", resolver_name: "resA" },
      { id: 2, hostname: ["host-2", "alias-2"], ip: "10.0.0.2", resolver_name: "resB" }
    ]);

    userService.users.set([
      { username: "alice" },
      { username: "bob" },
      { username: "carol" }
    ] as unknown as UserData[]);

    fixture.detectChanges();
  });

  afterEach(() => jest.clearAllMocks());

  it("should create", () => {
    expect(component).toBeTruthy();
  });

  it("needs the users and the machines while it is open", () => {
    expect(userService.useUserListWhile).toHaveBeenCalledTimes(1);
    expect(userService.useUserListWhile.mock.calls[0][0]()).toBe(true);
    expect(machineService.useMachinesWhile).toHaveBeenCalledTimes(1);
    expect(machineService.useMachinesWhile.mock.calls[0][0]()).toBe(true);
  });

  it("availableApplications includes 'ssh' when service IDs are available", () => {
    expect(component.availableApplications()).toEqual(["ssh"]);
  });

  it("availableServiceIds mirrors application service IDs", () => {
    expect(component.availableServiceIds()).toEqual(["svc-1", "svc-2"]);

    applicationService.applications.set({
      ssh: { options: { sshkey: { service_id: { value: [] } } } }
    } as unknown as Applications);
    expect(component.availableApplications()).toEqual([]);
    expect(component.availableServiceIds()).toEqual([]);
  });

  it("availableUsers maps usernames from user service", () => {
    expect(component.availableUsers()).toEqual(["alice", "bob", "carol"]);
  });

  it("filteredMachines respects activeFilter via selectedMachineValue effect", () => {
    expect(component.filteredMachines()).toHaveLength(2);

    component.selectedMachineValue.set("host-2");
    fixture.detectChanges();
    TestBed.tick();
    fixture.detectChanges();
    expect(component.filteredMachines()).toHaveLength(1);
    const only = component.filteredMachines()![0] as Machine;
    expect(only.hostname).toEqual(["host-2", "alias-2"]);
  });

  it("filteredUsers respects userFilter via selectedUserValue effect", () => {
    component.selectedUserValue.set("bo");
    fixture.detectChanges();
    TestBed.tick();
    fixture.detectChanges();
    expect(component.filteredUsers()).toEqual(["bob"]);

    component.selectedUserValue.set("");
    fixture.detectChanges();
    TestBed.tick();
    fixture.detectChanges();
    expect(component.filteredUsers()).toEqual(["alice", "bob", "carol"]);
  });

  it("getFullMachineName formats correctly", () => {
    const m: Machine = { id: 7, hostname: ["a", "b"], ip: "1.2.3.4", resolver_name: "R" };
    expect(component.getFullMachineName(m)).toBe("a, b [7] (1.2.3.4 in R)");
    expect(component.getFullMachineName("literal")).toBe("literal");
  });

  it("onAssign: does nothing if form invalid", () => {
    component.selectedMachineValue.set("");
    component.selectedServiceIdValue.set("");
    component.selectedUserValue.set("");

    const postSpy = jest.spyOn(machineService, "postAssignMachineToToken");

    component.onAssign();

    expect(postSpy).not.toHaveBeenCalled();
    expect(dialogRef.close).not.toHaveBeenCalled();
  });

  it("focuses the first empty field when Assign is clicked", async () => {
    const assign = fixture.nativeElement.querySelector(".pi-dialog-footer .action-button-primary") as HTMLButtonElement;
    const machineInput = fixture.nativeElement.querySelector("input") as HTMLInputElement;
    machineInput.blur();

    assign.click();
    fixture.detectChanges();
    await fixture.whenStable();
    fixture.detectChanges();

    expect(dialogRef.close).not.toHaveBeenCalled();
    expect(component.selectedMachineForm().touched()).toBe(true);
    expect(document.activeElement).toBe(machineInput);
  });

  it("onAssign: aborts if selectedMachine is a string", () => {
    component.selectedMachineValue.set("just-a-string");
    component.selectedServiceIdValue.set("svc-1");
    component.selectedUserValue.set("alice");

    const postSpy = jest.spyOn(machineService, "postAssignMachineToToken");

    component.onAssign();

    expect(postSpy).not.toHaveBeenCalled();
    expect(dialogRef.close).not.toHaveBeenCalled();
  });

  it("onAssign: posts payload, reloads resources and closes with true", () => {
    const machine: Machine = { id: 2, hostname: ["host-2"], ip: "10.0.0.2", resolver_name: "resB" };

    component.selectedMachineValue.set(machine);
    component.selectedServiceIdValue.set("svc-2");
    component.selectedUserValue.set("bob");

    const postSpy = jest
      .spyOn(machineService, "postAssignMachineToToken")
      .mockReturnValue(of(MockPiResponse.fromValue<number>(0)));

    component.onAssign();

    expect(postSpy).toHaveBeenCalledTimes(1);
    expect(postSpy).toHaveBeenCalledWith({
      service_id: "svc-2",
      user: "bob",
      serial: "SER-SSH",
      application: "ssh",
      machineid: 2,
      resolver: "resB"
    });

    expect(machineService.machinesResource.reload).toHaveBeenCalled();
    expect(machineService.tokenApplicationResource.reload).toHaveBeenCalled();

    expect(dialogRef.close).toHaveBeenCalledWith(true);
  });

  it("onCancel closes with null", () => {
    component.onCancel();
    expect(dialogRef.close).toHaveBeenCalledWith(null);
  });

  describe("selectedMachineForm validation", () => {
    it("is invalid when value is falsy or a plain string", () => {
      component.selectedMachineValue.set("");
      expect(component.selectedMachineForm().valid()).toBe(false);
      expect(
        component
          .selectedMachineForm()
          .errors()
          .some((e) => e.kind === "required")
      ).toBe(true);

      component.selectedMachineValue.set("str");
      expect(component.selectedMachineForm().valid()).toBe(false);
      expect(
        component
          .selectedMachineForm()
          .errors()
          .some((e) => e.kind === "required")
      ).toBe(true);
    });

    it("reports invalidMachine when object is missing required fields", () => {
      component.selectedMachineValue.set({ id: 1, hostname: ["h"], ip: "x" } as unknown as Machine);
      expect(component.selectedMachineForm().valid()).toBe(false);
      expect(
        component
          .selectedMachineForm()
          .errors()
          .some((e) => e.kind === "invalidMachine")
      ).toBe(true);
    });

    it("is valid for a complete machine object", () => {
      component.selectedMachineValue.set({
        id: 1,
        hostname: ["h"],
        ip: "x",
        resolver_name: "R"
      });
      expect(component.selectedMachineForm().valid()).toBe(true);
    });
  });

  describe("bound controls", () => {
    afterEach(clearOverlays);

    it("writes the typed user to the model, marks the field dirty and filters the users", async () => {
      const userInput = fixture.nativeElement.querySelectorAll("input")[1] as HTMLInputElement;
      expect(component.selectedUserForm().dirty()).toBe(false);

      await typeInto(fixture, userInput, "bo");

      expect(component.selectedUserValue()).toBe("bo");
      expect(component.selectedUserForm().dirty()).toBe(true);
      expect(component.filteredUsers()).toEqual(["bob"]);
    });

    it("renders the user error once the field was touched and is empty", async () => {
      const userInput = fixture.nativeElement.querySelectorAll("input")[1] as HTMLInputElement;
      expect(fixture.nativeElement.textContent).not.toContain("User is required");

      userInput.dispatchEvent(new Event("blur"));
      await flushFixture(fixture);

      expect(fixture.nativeElement.textContent).toContain("User is required");
    });

    it("writes the picked service ID to the model and marks the field dirty", async () => {
      await pickOption(fixture, matSelectAt(fixture), 1);

      expect(component.selectedServiceIdValue()).toBe("svc-2");
      expect(component.selectedServiceIdForm().dirty()).toBe(true);
    });
  });

  it("passes the axe accessibility checks", async () => {
    fixture.detectChanges();

    expect(await axe(fixture.nativeElement)).toHaveNoViolations();
  });
});
