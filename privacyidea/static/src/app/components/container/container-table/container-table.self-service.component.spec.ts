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
import { provideRouter } from "@angular/router";
import { AuthService } from "@services/auth/auth.service";
import { ContainerDetailData, ContainerService } from "@services/container/container.service";
import { ContainerTemplateService } from "@services/container-template/container-template.service";
import { ContentService } from "@services/content/content.service";
import { DialogService } from "@services/dialog/dialog.service";
import { NotificationService } from "@services/notification/notification.service";
import { RealmService } from "@services/realm/realm.service";
import { TableUtilsService } from "@services/table-utils/table-utils.service";
import { TokenService } from "@services/token/token.service";
import { MockMatDialogRef } from "@testing/mock-mat-dialog-ref";
import {
  MockContainerService,
  MockContentService,
  MockDialogService,
  MockLocalService,
  MockNotificationService,
  MockTableUtilsService,
  MockTokenService
} from "@testing/mock-services";
import { MockAuthService } from "@testing/mock-services/mock-auth-service";
import { MockContainerTemplateService } from "@testing/mock-services/mock-container-template-service";
import { MockPiResponse } from "@testing/mock-services/mock-utils";
import { MockRealmService } from "@testing/mock-services/mock-realm-service";
import { expectsTableStateGating } from "@testing/table-state-gating";
import { Subject } from "rxjs";
import { ContainerTableSelfServiceComponent } from "./container-table.self-service.component";
import { axe } from "@testing/axe";

describe("ContainerTableSelfServiceComponent", () => {
  let component: ContainerTableSelfServiceComponent;
  let fixture: ComponentFixture<ContainerTableSelfServiceComponent>;
  let containerService: MockContainerService;
  let dialogServiceMock: MockDialogService;
  let confirmClosed: Subject<boolean>;

  beforeEach(async () => {
    TestBed.resetTestingModule();

    await TestBed.configureTestingModule({
      imports: [ContainerTableSelfServiceComponent, MatDialogModule],
      providers: [
        provideHttpClient(),
        provideHttpClientTesting(),
        { provide: AuthService, useClass: MockAuthService },
        { provide: ContainerService, useClass: MockContainerService },
        { provide: ContainerTemplateService, useClass: MockContainerTemplateService },
        { provide: TableUtilsService, useClass: MockTableUtilsService },
        { provide: NotificationService, useClass: MockNotificationService },
        { provide: ContentService, useClass: MockContentService },
        { provide: RealmService, useClass: MockRealmService },
        { provide: DialogService, useClass: MockDialogService },
        { provide: TokenService, useClass: MockTokenService },
        { provide: MAT_DIALOG_DATA, useValue: {} },
        { provide: MatDialogRef, useClass: MockMatDialogRef },
        provideRouter([]),
        MockLocalService,
        MockNotificationService
      ]
    }).compileComponents();

    fixture = TestBed.createComponent(ContainerTableSelfServiceComponent);
    containerService = TestBed.inject(ContainerService) as unknown as MockContainerService;

    dialogServiceMock = TestBed.inject(DialogService) as unknown as MockDialogService;
    confirmClosed = new Subject();
    const dialogRefMock = new MockMatDialogRef();
    dialogRefMock.afterClosed.mockReturnValue(confirmClosed);
    dialogServiceMock.openDialog.mockReturnValue(dialogRefMock);

    component = fixture.componentInstance;
    fixture.detectChanges();
  });

  afterEach(() => jest.clearAllMocks());

  it("should create", () => {
    expect(component).toBeTruthy();
  });

  const showContainer = (container: Partial<ContainerDetailData>) => {
    (TestBed.inject(AuthService) as unknown as MockAuthService).authData.set({
      ...MockAuthService.MOCK_AUTH_DATA,
      rights: ["container_list"]
    });
    containerService.containerResource.set(
      MockPiResponse.fromValue({
        count: 1,
        containers: [
          {
            serial: "C-1",
            states: [],
            realms: [],
            tokens: [],
            type: "generic",
            description: "",
            users: [],
            ...container
          } as unknown as ContainerDetailData
        ]
      })
    );
    fixture.detectChanges();
  };
  const stateToggle = (): HTMLElement | null => fixture.nativeElement.querySelector("td span[role=button]");

  it("links the container serial and its tokens to their details pages", () => {
    showContainer({
      tokens: [{ serial: "T-1", tokentype: "hotp", container_serial: "C-1" }]
    } as unknown as Partial<ContainerDetailData>);
    fixture.nativeElement.querySelector("tr[mat-row] button.expand-button").click();
    fixture.detectChanges();

    const hrefOf = (text: string) =>
      Array.from<HTMLAnchorElement>(fixture.nativeElement.querySelectorAll("a"))
        .find((a) => a.textContent?.trim() === text)
        ?.getAttribute("href");
    expect(hrefOf("C-1")).toBe("/containers/details/C-1");
    expect(hrefOf("T-1")).toBe("/tokens/details/T-1");
  });

  describe("row expansion", () => {
    const expandButton = (): HTMLButtonElement =>
      fixture.nativeElement.querySelector("tr[mat-row] button.expand-button");

    beforeEach(() => {
      containerService.containerBelongsToUser.mockReturnValue(true);
      showContainer({
        tokens: [{ serial: "T-1", tokentype: "hotp", container_serial: "C-1" }]
      } as unknown as Partial<ContainerDetailData>);
    });

    it("names the button after the container and reports the collapsed state", () => {
      expect(expandButton().getAttribute("aria-label")).toBe("Show tokens of C-1");
      expect(expandButton().getAttribute("aria-expanded")).toBe("false");
      expect(expandButton().getAttribute("aria-controls")).toBe("container-tokens-C-1");
      expect(fixture.nativeElement.querySelector("#container-tokens-C-1")).toBeTruthy();
    });

    it("expands and collapses with the button", () => {
      expandButton().click();
      fixture.detectChanges();
      expect(expandButton().getAttribute("aria-expanded")).toBe("true");
      expect(expandButton().getAttribute("aria-label")).toBe("Hide tokens of C-1");
      expect(fixture.nativeElement.querySelector(".expanded-detail")).toBeTruthy();

      expandButton().click();
      fixture.detectChanges();
      expect(expandButton().getAttribute("aria-expanded")).toBe("false");
    });

    it("does not expand when the row itself is clicked", () => {
      fixture.nativeElement.querySelector("tr[mat-row]").click();
      fixture.detectChanges();
      expect(expandButton().getAttribute("aria-expanded")).toBe("false");
    });

    it("keeps the row expanded when the container is reloaded", () => {
      expandButton().click();
      fixture.detectChanges();
      showContainer({
        tokens: [{ serial: "T-1", tokentype: "hotp", container_serial: "C-1" }]
      } as unknown as Partial<ContainerDetailData>);
      expect(expandButton().getAttribute("aria-expanded")).toBe("true");
    });
  });

  it("shows a token the backend returns as serial only as plain text and a full token as link", () => {
    showContainer({
      tokens: [{ serial: "T-OWN", tokentype: "hotp", container_serial: "C-1" }, { serial: "T-FOREIGN" }]
    } as unknown as Partial<ContainerDetailData>);
    fixture.nativeElement.querySelector("tr[mat-row] button.expand-button").click();
    fixture.detectChanges();

    const anchorTexts = Array.from<HTMLAnchorElement>(fixture.nativeElement.querySelectorAll("a")).map((a) =>
      a.textContent?.trim()
    );
    expect(anchorTexts).toContain("T-OWN");
    expect(anchorTexts).not.toContain("T-FOREIGN");
    expect(fixture.nativeElement.textContent).toContain("T-FOREIGN");
  });

  it("passes the axe accessibility checks with an expanded container row", async () => {
    (TestBed.inject(TableUtilsService) as unknown as MockTableUtilsService).getDisplayTextForState.mockReturnValue(
      "Active"
    );
    showContainer({
      states: ["active"],
      tokens: [{ serial: "T-1", tokentype: "hotp", container_serial: "C-1" }]
    } as unknown as Partial<ContainerDetailData>);
    fixture.nativeElement.querySelector("tr[mat-row] button.expand-button").click();
    fixture.detectChanges();

    expect(await axe(fixture.nativeElement)).toHaveNoViolations();
  });

  describe("state toggle", () => {
    let handleStateClick: jest.SpyInstance;

    beforeEach(() => {
      handleStateClick = jest.spyOn(component, "handleStateClick").mockImplementation(() => {
        /* empty */
      });
    });

    it("toggles the container state with Space", () => {
      showContainer({ states: ["active"] });
      const space = new KeyboardEvent("keydown", { key: " ", cancelable: true });

      stateToggle()!.dispatchEvent(space);

      expect(handleStateClick).toHaveBeenCalledWith(component.containerDataSource().data[0]);
      expect(space.defaultPrevented).toBe(true);
    });

    it("toggles the state without expanding the row", () => {
      showContainer({ states: ["active"] });

      stateToggle()!.click();

      expect(handleStateClick).toHaveBeenCalled();
      expect(component.expandedElement).toBeNull();
    });

    it("is not offered for a container without a state, which would leave it without a name", () => {
      showContainer({ states: [] });

      expect(stateToggle()).toBeNull();
    });
  });

  describe("delete column", () => {
    const deleteButton = (): HTMLElement | null =>
      fixture.nativeElement.querySelector('button[aria-label="Delete Container"]');
    const grant = (rights: string[]) => {
      (TestBed.inject(AuthService) as unknown as MockAuthService).authData.set({
        ...MockAuthService.MOCK_AUTH_DATA,
        rights
      });
      fixture.detectChanges();
    };

    it("is shown with the right to delete containers", () => {
      showContainer({});
      grant(["container_list", "container_delete"]);

      expect(component.columnKeysSelfService()).toEqual(["serial", "type", "states", "description", "delete"]);
      expect(deleteButton()).not.toBeNull();
    });

    it("is hidden without the right to delete containers", () => {
      showContainer({});

      expect(component.columnKeysSelfService()).toEqual(["serial", "type", "states", "description"]);
      expect(fixture.nativeElement.querySelector("td")).not.toBeNull();
      expect(deleteButton()).toBeNull();
    });

    it("has no sort button, as there is nothing to sort by", () => {
      showContainer({});
      grant(["container_list", "container_delete"]);

      const headers = Array.from<HTMLElement>(fixture.nativeElement.querySelectorAll("th"));
      const header = (text: string) => headers.find((th) => th.textContent?.trim().startsWith(text))!;

      expect(header("Serial").querySelector(".sort-button")).not.toBeNull();
      expect(header("Delete").querySelector(".sort-button")).toBeNull();
      expect(header("Delete").hasAttribute("aria-sort")).toBe(false);
    });
  });

  it("deleteContainer opens confirmation dialog, deletes and reloads when confirmed", () => {
    const serial = "CONT-DEL";
    const deleteSpy = jest.spyOn(containerService, "deleteContainer");
    const reloadSpy = jest.spyOn(containerService.containerResource, "reload");

    component.deleteContainer(serial);
    confirmClosed.next(true);
    confirmClosed.complete();

    expect(dialogServiceMock.openDialog).toHaveBeenCalled();
    expect(deleteSpy).toHaveBeenCalledWith(serial);
    expect(reloadSpy).toHaveBeenCalled();
  });

  it("deleteContainer does nothing when dialog closes with falsy value", () => {
    const serial = "CONT-NOOP";
    const deleteSpy = jest.spyOn(containerService, "deleteContainer");
    const reloadSpy = jest.spyOn(containerService.containerResource, "reload");

    component.deleteContainer(serial);

    confirmClosed.next(false);
    confirmClosed.complete();

    expect(dialogServiceMock.openDialog).toHaveBeenCalled();
    expect(deleteSpy).not.toHaveBeenCalled();
    expect(reloadSpy).not.toHaveBeenCalled();
  });

  it("gates the table on its read right, row count and filter", () => {
    expectsTableStateGating({
      state: component.tableState,
      right: "container_list"
    });
  });
});
