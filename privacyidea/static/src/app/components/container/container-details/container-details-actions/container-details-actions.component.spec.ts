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
import { ComponentFixture, TestBed } from "@angular/core/testing";
import { MAT_DIALOG_DATA, MatDialog, MatDialogRef } from "@angular/material/dialog";
import { Router } from "@angular/router";
import { ROUTE_PATHS } from "@app/route_paths";
import { AuthService } from "@services/auth/auth.service";
import {
  ContainerDetailData,
  ContainerRegisterData,
  ContainerService,
  ContainerUnregisterData
} from "@services/container/container.service";
import { ContentService } from "@services/content/content.service";
import { NotificationService } from "@services/notification/notification.service";
import { MockMatDialogRef } from "@testing/mock-mat-dialog-ref";
import { ContainerTemplateComparisonDialogComponent } from "@components/container/container-details/container-template-comparison-dialog/container-template-comparison-dialog.component";
import {
  MockContainerService,
  MockContentService,
  MockLocalService,
  MockNotificationService,
  MockRouter
} from "@testing/mock-services";
import { MockAuthService } from "@testing/mock-services/mock-auth-service";
import { MockPiResponse } from "@testing/mock-services/mock-utils";
import { of, Subject } from "rxjs";
import { ContainerDetailsActionsComponent } from "./container-details-actions.component";
import { axe } from "@testing/axe";

describe("ContainerDetailsActionsComponent", () => {
  let component: ContainerDetailsActionsComponent;
  let fixture: ComponentFixture<ContainerDetailsActionsComponent>;
  let mockContainerService: MockContainerService;
  let authServiceMock: MockAuthService;
  let mockNotificationService: MockNotificationService;
  let dialogOpen: jest.Mock;
  let dialogCloseAll: jest.Mock;
  let openDialogs: unknown[];

  beforeEach(async () => {
    TestBed.resetTestingModule();

    dialogOpen = jest.fn().mockReturnValue({
      afterClosed: () => of({ confirmed: true })
    });
    dialogCloseAll = jest.fn();
    openDialogs = [];
    await TestBed.configureTestingModule({
      imports: [ContainerDetailsActionsComponent],
      providers: [
        provideHttpClient(),
        { provide: AuthService, useClass: MockAuthService },
        { provide: ContainerService, useClass: MockContainerService },
        { provide: NotificationService, useClass: MockNotificationService },
        { provide: ContentService, useClass: MockContentService },
        { provide: MatDialog, useValue: { open: dialogOpen, closeAll: dialogCloseAll, openDialogs } },
        { provide: MAT_DIALOG_DATA, useValue: {} },
        { provide: MatDialogRef, useClass: MockMatDialogRef },
        { provide: Router, useClass: MockRouter },
        MockLocalService
      ]
    }).compileComponents();

    fixture = TestBed.createComponent(ContainerDetailsActionsComponent);
    component = fixture.componentInstance;
    mockContainerService = TestBed.inject(ContainerService) as unknown as MockContainerService;
    authServiceMock = TestBed.inject(AuthService) as unknown as MockAuthService;
    mockNotificationService = TestBed.inject(NotificationService) as unknown as MockNotificationService;

    fixture.componentRef.setInput("containerSerial", "SMPH-1");
    fixture.componentRef.setInput("containerType", "smartphone");
  });

  it("should create", () => {
    expect(component).toBeTruthy();
  });

  it.each<{ allowed: boolean }>([{ allowed: true }, { allowed: false }])(
    "shows the action row only if an action is allowed: $allowed",
    ({ allowed }) => {
      authServiceMock.actionAllowed.mockReturnValue(allowed);
      fixture.detectChanges();

      const row = (fixture.nativeElement as HTMLElement).querySelector(".container-actions-row");
      expect(row !== null).toBe(allowed);
    }
  );

  it("offers the comparison with the template to an admin who may do nothing else with the container", () => {
    authServiceMock.actionAllowed.mockImplementation((action: string) => action === "container_template_list");
    mockContainerService.containerDetail.set({ serial: "SMPH-1", template: "tpl" } as ContainerDetailData);
    fixture.detectChanges();

    const buttons = Array.from<HTMLElement>(fixture.nativeElement.querySelectorAll(".container-actions-row button"));
    expect(buttons.some((button) => button.textContent!.includes("Compare to Template"))).toBe(true);
  });

  it("opens the comparison with the container's template in a dialog", () => {
    const container = { serial: "SMPH-1", template: "tpl", tokens: [] } as unknown as ContainerDetailData;
    mockContainerService.containerDetail.set(container);

    component.openTemplateComparison();

    expect(dialogOpen).toHaveBeenCalledWith(
      ContainerTemplateComparisonDialogComponent,
      expect.objectContaining({ data: { container } })
    );
  });

  it("should call deleteContainer and navigate on success", () => {
    mockContainerService.deleteContainer = jest.fn().mockReturnValue(of({}));
    jest.spyOn(component["router"], "navigateByUrl");
    component.deleteContainer();
    expect(dialogOpen).toHaveBeenCalled();
    expect(mockContainerService.deleteContainer).toHaveBeenCalledWith("SMPH-1");
    expect(component["router"].navigateByUrl).toHaveBeenCalled();
  });

  it.each([
    ["user", true],
    ["admin", false]
  ] as const)("shows Unassign with container_unassign_user to a %s: %p", (role, shown) => {
    authServiceMock.role.set(role);
    authServiceMock.actionAllowed.mockImplementation((action: string) => action === "container_unassign_user");
    fixture.detectChanges();

    const labels = Array.from((fixture.nativeElement as HTMLElement).querySelectorAll("button")).map((button) =>
      button.textContent?.trim()
    );
    expect(labels.some((label) => label?.endsWith("Unassign"))).toBe(shown);
  });

  it("unassigns the logged-in user, confirms it and returns to the container list", () => {
    authServiceMock.role.set("user");
    authServiceMock.username.set("alice");
    authServiceMock.realm.set("r1");
    mockContainerService.unassignUser = jest.fn().mockReturnValue(of({}));
    jest.spyOn(component["router"], "navigateByUrl");
    jest.spyOn(mockNotificationService, "success");

    component.unassignContainerFromSelf();

    expect(dialogOpen).toHaveBeenCalled();
    expect(mockContainerService.unassignUser).toHaveBeenCalledWith("SMPH-1", "alice", "r1");
    expect(mockNotificationService.success).toHaveBeenCalledWith("Container unassigned successfully.");
    expect(component["router"].navigateByUrl).toHaveBeenCalledWith(ROUTE_PATHS.CONTAINERS);
  });

  it("should call openRegisterInitDialog", () => {
    component.openRegisterInitDialog(false);
    expect(dialogOpen).toHaveBeenCalled();
  });

  it("should call registerContainer, open finalize dialog", () => {
    const registerResponse = MockPiResponse.fromValue<ContainerRegisterData>({} as ContainerRegisterData);
    mockContainerService.registerContainer = jest.fn().mockReturnValue(of(registerResponse));
    jest.spyOn(component, "openRegisterFinalizeDialog");
    jest.spyOn(mockContainerService, "startPolling");
    component.registerContainer(false, "", "", false);
    expect(mockContainerService.registerContainer).toHaveBeenCalled();
    expect(component.openRegisterFinalizeDialog).toHaveBeenCalledWith(registerResponse, false);
    expect(mockContainerService.startPolling).toHaveBeenCalledWith("SMPH-1");
  });

  it("should call unregisterContainer and show notification", () => {
    const unregisterResponse = MockPiResponse.fromValue<ContainerUnregisterData>({ success: true });
    mockContainerService.unregister.mockReturnValue(of(unregisterResponse));
    jest.spyOn(mockNotificationService, "success");
    jest.spyOn(mockContainerService.containerDetailsResource, "reload");
    component.unregisterContainer();
    expect(mockContainerService.unregister).toHaveBeenCalledWith("SMPH-1");
    expect(mockNotificationService.success).toHaveBeenCalledWith("Container unregistered successfully.");
    expect(mockContainerService.containerDetailsResource.reload).toHaveBeenCalled();
  });

  it("should notify an error when unregisterContainer reports failure", () => {
    const unregisterResponse = MockPiResponse.fromValue<ContainerUnregisterData>({ success: false });
    mockContainerService.unregister.mockReturnValue(of(unregisterResponse));
    jest.spyOn(mockNotificationService, "error");
    component.unregisterContainer();
    expect(mockNotificationService.error).toHaveBeenCalledWith("Failed to unregister container.");
  });

  describe("focus after the registration changed", () => {
    const showRegistrationState = (state: string): void => {
      mockContainerService.containerDetails.set({
        containers: [{ serial: "SMPH-1", type: "smartphone", info: { registration_state: state } }],
        count: 1
      } as never);
      fixture.detectChanges();
    };
    const headerButton = (label: string): HTMLButtonElement | undefined =>
      Array.from<HTMLButtonElement>(fixture.nativeElement.querySelectorAll(".container-actions-row button")).find(
        (button) => button.textContent?.includes(label)
      );
    const settle = async (): Promise<void> => {
      await fixture.whenStable();
      await new Promise((resolve) => setTimeout(resolve));
    };

    beforeEach(() => authServiceMock.actionAllowed.mockReturnValue(true));

    it("moves the focus to Register once Unregister has gone", async () => {
      showRegistrationState("registered");
      mockContainerService.unregister.mockReturnValue(
        of(MockPiResponse.fromValue<ContainerUnregisterData>({ success: true }))
      );
      headerButton("Unregister")!.focus();

      headerButton("Unregister")!.click();
      showRegistrationState("");
      await settle();

      expect(document.activeElement).toBe(headerButton("Register"));
    });

    it("moves the focus to More where Register folded away into it", async () => {
      showRegistrationState("registered");
      mockContainerService.unregister.mockReturnValue(
        of(MockPiResponse.fromValue<ContainerUnregisterData>({ success: true }))
      );
      headerButton("Unregister")!.focus();

      headerButton("Unregister")!.click();
      showRegistrationState("");
      // What OverflowNavDirective does to an action that no longer fits the row.
      headerButton("Register")!.classList.add("sub-overflow-hidden");
      await settle();

      expect(document.activeElement).toBe(fixture.nativeElement.querySelector(".overflow-more-btn"));
    });

    it("leaves the focus where the user moved it meanwhile", async () => {
      const elsewhere = document.createElement("button");
      document.body.appendChild(elsewhere);
      showRegistrationState("registered");
      mockContainerService.unregister.mockReturnValue(
        of(MockPiResponse.fromValue<ContainerUnregisterData>({ success: true }))
      );

      headerButton("Unregister")!.click();
      elsewhere.focus();
      showRegistrationState("");
      await settle();

      expect(document.activeElement).toBe(elsewhere);
      elsewhere.remove();
    });

    it("moves the focus to Unregister once the registration completed and its dialog closed", async () => {
      const finalizeClosed = new Subject<void>();
      const finalizeDialog = { afterClosed: () => finalizeClosed };
      dialogOpen.mockImplementation(() => {
        openDialogs.push(finalizeDialog);
        finalizeClosed.subscribe(() => openDialogs.splice(openDialogs.indexOf(finalizeDialog), 1));
        return finalizeDialog;
      });
      showRegistrationState("client_wait");
      headerButton("Register")!.focus();

      component.registerContainer(false, "", "");
      showRegistrationState("registered");
      await settle();
      // While the dialog is open the focus is the dialog's; it returns to the header only once the dialog closed.
      expect(document.activeElement).toBe(document.body);

      finalizeClosed.next();
      finalizeClosed.complete();
      await settle();

      expect(document.activeElement).toBe(headerButton("Unregister"));
    });
  });

  it("passes the axe accessibility checks", async () => {
    fixture.detectChanges();

    expect(await axe(fixture.nativeElement)).toHaveNoViolations();
  });
});
