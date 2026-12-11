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
import { Router } from "@angular/router";
import { ROUTE_PATHS } from "@app/route_paths";
import {
  ContainerTemplateCopyDialogComponent
  // eslint-disable-next-line @stylistic/max-len
} from "@components/container/container-templates/dialogs/container-template-copy-dialog/container-template-copy-dialog.component";
import {
  ContainerTemplateDeleteDialogComponent
  // eslint-disable-next-line @stylistic/max-len
} from "@components/container/container-templates/dialogs/container-template-delete-dialog/container-template-delete-dialog.component";
import { TableAction } from "@components/shared/table-actions/table-actions.component";
import { AuthService } from "@services/auth/auth.service";
import { ContainerTemplate } from "@services/container/container.service";
import { ContainerTemplateService } from "@services/container-template/container-template.service";
import { DialogService } from "@services/dialog/dialog.service";
import { MockContainerTemplateService, MockDialogService } from "@testing/mock-services";
import { MockAuthService } from "@testing/mock-services/mock-auth-service";
import { grantRights, setRights } from "@testing/toolbar-actions";
import { ContainerTemplatesTableActionsComponent } from "./container-templates-table-actions.component";
import { axe } from "@testing/axe";

describe("ContainerTemplatesTableActionsComponent", () => {
  let component: ContainerTemplatesTableActionsComponent;
  let fixture: ComponentFixture<ContainerTemplatesTableActionsComponent>;
  let dialogServiceMock: MockDialogService;
  let containerTemplateServiceMock: MockContainerTemplateService;

  const mockTemplates = [
    { name: "Template1", container_type: "type1" },
    { name: "Template2", container_type: "type2" }
  ] as unknown as ContainerTemplate[];

  beforeEach(async () => {
    await TestBed.configureTestingModule({
      imports: [ContainerTemplatesTableActionsComponent],
      providers: [
        { provide: AuthService, useClass: MockAuthService },
        { provide: DialogService, useClass: MockDialogService },
        { provide: ContainerTemplateService, useClass: MockContainerTemplateService },
        { provide: Router, useValue: { navigateByUrl: jest.fn() } }
      ]
    }).compileComponents();
    grantRights(["container_template_create", "container_template_delete"]);

    fixture = TestBed.createComponent(ContainerTemplatesTableActionsComponent);
    component = fixture.componentInstance;
    dialogServiceMock = TestBed.inject(DialogService) as unknown as MockDialogService;
    containerTemplateServiceMock = TestBed.inject(ContainerTemplateService) as unknown as MockContainerTemplateService;

    // Default input
    fixture.componentRef.setInput("selectedTemplates", []);
    fixture.detectChanges();
  });

  it("should create", () => {
    expect(component).toBeTruthy();
  });

  const action = (id: string): TableAction => component["actions"]().find((candidate) => candidate.id === id)!;
  const hasButton = (label: string): boolean =>
    fixture.debugElement.queryAll(By.css("button")).some((button) => button.nativeElement.textContent.includes(label));

  it("hides Create and Copy without container_template_create", () => {
    setRights(fixture, ["container_template_delete"]);

    expect(action("create").visible).toBe(false);
    expect(action("copy").visible).toBe(false);
    expect(action("delete").visible).toBe(true);
    expect(hasButton("Create Template")).toBe(false);
    expect(hasButton("Copy")).toBe(false);
    expect(hasButton("Delete")).toBe(true);
  });

  it("hides Delete without container_template_delete", () => {
    setRights(fixture, ["container_template_create"]);

    expect(action("delete").visible).toBe(false);
    expect(hasButton("Delete")).toBe(false);
    expect(hasButton("Create Template")).toBe(true);
    expect(hasButton("Copy")).toBe(true);
  });

  it("should disable Copy and Delete buttons when no templates are selected", () => {
    const buttons = fixture.debugElement.queryAll(By.css("button"));
    // Create is always enabled, Copy (index 1) and Delete (index 2) should be disabled
    expect(buttons[1].nativeElement.disabled).toBeTruthy();
    expect(buttons[2].nativeElement.disabled).toBeTruthy();
  });

  it("should enable Copy and Delete buttons when templates are selected", () => {
    fixture.componentRef.setInput("selectedTemplates", [mockTemplates[0]]);
    fixture.detectChanges();

    const buttons = fixture.debugElement.queryAll(By.css("button"));
    expect(buttons[1].nativeElement.disabled).toBeFalsy();
    expect(buttons[2].nativeElement.disabled).toBeFalsy();
  });

  it("should navigate to create route when Create is clicked", () => {
    const router = TestBed.inject(Router);
    const navigateSpy = jest.spyOn(router, "navigateByUrl");
    component.onClickCreateTemplate();
    expect(navigateSpy).toHaveBeenCalledWith(ROUTE_PATHS.CONTAINERS_TEMPLATES_CREATE);
  });

  it("should open Copy dialog and call service for each selected template", async () => {
    fixture.componentRef.setInput("selectedTemplates", mockTemplates);
    fixture.detectChanges();

    const dialogSpy = jest
      .spyOn(dialogServiceMock, "openDialogAsync")
      .mockResolvedValueOnce("Template1_Copy")
      .mockResolvedValueOnce("Template2_Copy");
    const serviceSpy = jest.spyOn(containerTemplateServiceMock, "copyTemplate");

    await component.openCopyTemplateDialog();

    expect(dialogSpy).toHaveBeenCalledTimes(2);
    expect(dialogSpy).toHaveBeenNthCalledWith(
      1,
      expect.objectContaining({
        component: ContainerTemplateCopyDialogComponent,
        data: "Template1"
      })
    );
    expect(serviceSpy).toHaveBeenCalledTimes(2);
    expect(serviceSpy).toHaveBeenCalledWith(mockTemplates[0], "Template1_Copy");
    expect(serviceSpy).toHaveBeenCalledWith(mockTemplates[1], "Template2_Copy");
  });

  it("should not call copyTemplate if dialog is cancelled (null result)", async () => {
    fixture.componentRef.setInput("selectedTemplates", [mockTemplates[0]]);
    fixture.detectChanges();

    jest.spyOn(dialogServiceMock, "openDialogAsync").mockResolvedValue(null);
    const serviceSpy = jest.spyOn(containerTemplateServiceMock, "copyTemplate");

    await component.openCopyTemplateDialog();

    expect(serviceSpy).not.toHaveBeenCalled();
  });

  it("should not call copyTemplate if returned name equals the original name", async () => {
    fixture.componentRef.setInput("selectedTemplates", [mockTemplates[0]]);
    fixture.detectChanges();

    jest.spyOn(dialogServiceMock, "openDialogAsync").mockResolvedValue("Template1");
    const serviceSpy = jest.spyOn(containerTemplateServiceMock, "copyTemplate");

    await component.openCopyTemplateDialog();

    expect(serviceSpy).not.toHaveBeenCalled();
  });

  it("should open Delete dialog and call service for each selected template if confirmed", async () => {
    fixture.componentRef.setInput("selectedTemplates", mockTemplates);
    fixture.detectChanges();

    const dialogSpy = jest.spyOn(dialogServiceMock, "openDialogAsync").mockResolvedValue(true);
    const serviceSpy = jest.spyOn(containerTemplateServiceMock, "deleteTemplates");

    await component.openDeleteTemplateDialog();

    expect(dialogSpy).toHaveBeenCalledTimes(1);
    expect(dialogSpy).toHaveBeenNthCalledWith(
      1,
      expect.objectContaining({
        component: ContainerTemplateDeleteDialogComponent,
        data: mockTemplates
      })
    );
    expect(serviceSpy).toHaveBeenCalledTimes(1);
    expect(serviceSpy).toHaveBeenCalledWith(["Template1", "Template2"]);
  });

  it("should not call deleteTemplates if deletion is not confirmed", async () => {
    fixture.componentRef.setInput("selectedTemplates", [mockTemplates[0]]);
    fixture.detectChanges();

    jest.spyOn(dialogServiceMock, "openDialogAsync").mockResolvedValue(false);
    const serviceSpy = jest.spyOn(containerTemplateServiceMock, "deleteTemplates");

    await component.openDeleteTemplateDialog();

    expect(serviceSpy).not.toHaveBeenCalled();
  });

  it("passes the axe accessibility checks", async () => {
    fixture.detectChanges();

    expect(await axe(fixture.nativeElement)).toHaveNoViolations();
  });
});
