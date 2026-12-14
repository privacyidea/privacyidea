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
import { MatDialog } from "@angular/material/dialog";
import { AuthService } from "@services/auth/auth.service";
import { ContentService } from "@services/content/content.service";
import { MachineService, TokenApplication } from "@services/machine/machine.service";
import { MockAuthService, MockContentService, MockMachineService } from "@testing/mock-services";
import { of } from "rxjs";
import { TokenDetailsMachineComponent } from "./token-details-machine.component";
import { axe } from "@testing/axe";

describe("TokenDetailsMachineComponent", () => {
  let component: TokenDetailsMachineComponent;
  let fixture: ComponentFixture<TokenDetailsMachineComponent>;

  let machineService: MockMachineService;
  let contentService: MockContentService;

  beforeEach(async () => {
    await TestBed.configureTestingModule({
      imports: [TokenDetailsMachineComponent],
      providers: [
        provideHttpClient(),
        provideHttpClientTesting(),
        { provide: MachineService, useClass: MockMachineService },
        { provide: ContentService, useClass: MockContentService },
        { provide: AuthService, useClass: MockAuthService },
        { provide: MatDialog, useValue: { open: jest.fn() } }
      ]
    }).compileComponents();

    machineService = TestBed.inject(MachineService) as unknown as MockMachineService;
    contentService = TestBed.inject(ContentService) as unknown as MockContentService;

    fixture = TestBed.createComponent(TokenDetailsMachineComponent);
    component = fixture.componentInstance;

    fixture.detectChanges();
  });

  it("should create", () => {
    expect(component).toBeTruthy();
  });

  it("visibleEntries hides internal keys, flattens options, and skips empty values", () => {
    const machine = {
      serial: "Mock serial",
      application: "ssh",
      type: "sshkey",
      id: 42,
      machine_id: "machine1",
      hostname: "host1",
      resolver: "",
      options: { service_id: "webserver", user: "root", empty: "", missing: undefined }
    } as unknown as TokenApplication;

    expect(component.visibleEntries(machine)).toEqual([
      ["machine_id", "machine1"],
      ["hostname", "host1"],
      ["service_id", "webserver"],
      ["user", "root"]
    ]);
  });

  it("unassignMachine deletes the assignment and reloads the applications", () => {
    contentService.tokenSerial.set("Mock serial");
    const deleteSpy = jest.spyOn(machineService, "deleteAssignMachineToToken");
    const reloadSpy = machineService.tokenApplicationResource.reload as jest.Mock;
    reloadSpy.mockClear();

    component.unassignMachine(42, "ssh");

    expect(deleteSpy).toHaveBeenCalledWith({ serial: "Mock serial", application: "ssh", mtid: "42" });
    expect(reloadSpy).toHaveBeenCalled();
  });

  describe("cards", () => {
    const offline = {
      serial: "S",
      application: "offline",
      type: "hotp",
      id: 1,
      hostname: "",
      options: { count: "10" }
    };
    const ssh = {
      serial: "S",
      application: "ssh",
      type: "sshkey",
      id: 2,
      hostname: "host1",
      options: { user: "root" }
    };
    const cards = (): HTMLElement[] => Array.from(fixture.nativeElement.querySelectorAll("app-details-card"));
    const deleteButton = (card: HTMLElement): HTMLButtonElement | null =>
      card.querySelector(".details-card-actions button");
    const allowDelete = (allowed: boolean): void => {
      (TestBed.inject(AuthService) as unknown as MockAuthService).authData.set({
        ...MockAuthService.MOCK_AUTH_DATA,
        rights: allowed ? ["manage_machine_tokens"] : []
      });
      fixture.detectChanges();
    };
    const closeDialogWith = (result: boolean | undefined): void => {
      (TestBed.inject(MatDialog).open as jest.Mock).mockReturnValue({ afterClosed: () => of(result) });
    };

    beforeEach(() => {
      machineService.tokenApplications.set([offline, ssh] as unknown as TokenApplication[]);
      allowDelete(true);
    });

    it("names each card and its delete button by the kind of assignment", () => {
      const [offlineCard, sshCard] = cards();

      expect(offlineCard.querySelector(".details-card-title")!.textContent).toContain("Offline Parameter");
      expect(deleteButton(offlineCard)!.getAttribute("aria-label")).toBe("Delete Offline Parameter");
      expect(sshCard.querySelector(".details-card-title")!.textContent).toContain("SSH Key Assignment");
      expect(deleteButton(sshCard)!.getAttribute("aria-label")).toBe("Delete SSH Key Assignment");
    });

    it("offers Delete only with the right to manage machine tokens", () => {
      allowDelete(false);

      expect(cards().map(deleteButton)).toEqual([null, null]);
    });

    it("deletes after the confirmation and tells the page", () => {
      const deleteSpy = jest.spyOn(machineService, "deleteAssignMachineToToken");
      const removed = jest.fn();
      component.removed.subscribe(removed);
      closeDialogWith(true);

      deleteButton(cards()[1])!.click();

      expect(deleteSpy).toHaveBeenCalledWith(expect.objectContaining({ application: "ssh", mtid: "2" }));
      expect(removed).toHaveBeenCalled();
    });

    it("keeps the assignment when the confirmation is dismissed", () => {
      const deleteSpy = jest.spyOn(machineService, "deleteAssignMachineToToken");
      closeDialogWith(undefined);

      deleteButton(cards()[0])!.click();

      expect(deleteSpy).not.toHaveBeenCalled();
    });

    it("passes the axe accessibility checks with cards", async () => {
      expect(await axe(fixture.nativeElement)).toHaveNoViolations();
    });
  });
});
