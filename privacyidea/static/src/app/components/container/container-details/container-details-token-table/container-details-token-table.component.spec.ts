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
import { MatTableDataSource } from "@angular/material/table";
import { provideRouter, Router } from "@angular/router";
import { SimpleConfirmationDialogComponent } from "@components/shared/dialog/confirmation-dialog/confirmation-dialog.component";
import { AuthService } from "@services/auth/auth.service";
import { ContainerDetails, ContainerDetailToken, ContainerService } from "@services/container/container.service";
import { ContentService } from "@services/content/content.service";
import { DialogService } from "@services/dialog/dialog.service";
import { NotificationService } from "@services/notification/notification.service";
import { TableUtilsService } from "@services/table-utils/table-utils.service";
import { TokenService } from "@services/token/token.service";
import { UserService } from "@services/user/user.service";
import { MockMatDialogRef } from "@testing/mock-mat-dialog-ref";
import { expectsTableStateGating } from "@testing/table-state-gating";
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
import { MockPiResponse } from "@testing/mock-services/mock-utils";
import { Subject, of } from "rxjs";
import { ROUTE_PATHS } from "@app/route_paths";
import { ContainerDetailsTokenTableComponent } from "./container-details-token-table.component";
import { axe } from "@testing/axe";
import { By } from "@angular/platform-browser";
import { MatPaginator } from "@angular/material/paginator";

describe("ContainerDetailsTokenTableComponent", () => {
  let fixture: ComponentFixture<ContainerDetailsTokenTableComponent>;
  let component: ContainerDetailsTokenTableComponent;

  let containerServiceMock: MockContainerService;
  let tokenServiceMock: MockTokenService;
  let dialogServiceMock: MockDialogService;
  let confirmClosed: Subject<boolean>;

  beforeEach(async () => {
    TestBed.resetTestingModule();
    await TestBed.configureTestingModule({
      imports: [ContainerDetailsTokenTableComponent],
      providers: [
        provideHttpClient(),
        provideHttpClientTesting(),
        { provide: AuthService, useClass: MockAuthService },
        { provide: ContainerService, useClass: MockContainerService },
        { provide: TokenService, useClass: MockTokenService },
        { provide: TableUtilsService, useClass: MockTableUtilsService },
        { provide: NotificationService, useClass: MockNotificationService },
        provideRouter([]),
        { provide: UserService, useClass: class {} },
        { provide: ContentService, useClass: MockContentService },
        { provide: DialogService, useClass: MockDialogService },
        MockLocalService
      ]
    }).compileComponents();

    fixture = TestBed.createComponent(ContainerDetailsTokenTableComponent);
    component = fixture.componentInstance;

    containerServiceMock = TestBed.inject(ContainerService) as unknown as MockContainerService;
    tokenServiceMock = TestBed.inject(TokenService) as unknown as MockTokenService;

    dialogServiceMock = TestBed.inject(DialogService) as unknown as MockDialogService;
    confirmClosed = new Subject();
    const dialogRefMock = new MockMatDialogRef();
    dialogRefMock.afterClosed.mockReturnValue(confirmClosed);
    dialogServiceMock.openDialog.mockReturnValue(dialogRefMock);

    fixture.componentRef.setInput(
      "containerTokenData",
      new MatTableDataSource<ContainerDetailToken>([
        {
          serial: "Mock serial",
          tokentype: "hotp",
          active: true,
          username: "userA"
        },
        {
          serial: "Another serial",
          tokentype: "totp",
          active: false,
          username: "userB"
        }
      ] as ContainerDetailToken[])
    );

    fixture.detectChanges();
  });

  afterEach(() => jest.clearAllMocks());

  it.each<{ role: "admin" | "user"; shown: boolean }>([
    { role: "admin", shown: true },
    { role: "user", shown: false }
  ])("shows the realm of the token's user only to an admin: $role", ({ role, shown }) => {
    (TestBed.inject(AuthService) as unknown as MockAuthService).authData.set({
      ...MockAuthService.MOCK_AUTH_DATA,
      role,
      rights: ["container_list"]
    });
    const table = TestBed.createComponent(ContainerDetailsTokenTableComponent);
    table.componentRef.setInput(
      "containerTokenData",
      new MatTableDataSource([{ serial: "T-1", username: "alice", user_realm: "realm1" }] as ContainerDetailToken[])
    );
    table.detectChanges();

    const cells = Array.from<HTMLElement>(table.nativeElement.querySelectorAll("td.mat-mdc-cell")).map((cell) =>
      cell.textContent!.trim()
    );
    expect(cells).toContain("alice");
    expect(cells.includes("realm1")).toBe(shown);
  });

  describe("filtering by realm", () => {
    const serialsMatching = (role: "admin" | "user", filter: string): string[] => {
      (TestBed.inject(AuthService) as unknown as MockAuthService).authData.set({
        ...MockAuthService.MOCK_AUTH_DATA,
        role,
        rights: ["container_list"]
      });
      const table = TestBed.createComponent(ContainerDetailsTokenTableComponent);
      table.componentRef.setInput(
        "containerTokenData",
        new MatTableDataSource([
          { serial: "T-1", username: "alice", user_realm: "north" },
          { serial: "T-2", username: "bob", user_realm: "south" }
        ] as ContainerDetailToken[])
      );
      table.detectChanges();
      table.componentInstance.handleFilterInput({ target: { value: filter } } as unknown as Event);
      return table.componentInstance.dataSource().filteredData.map((row) => row.token.serial);
    };

    it("finds a token by the realm of its user for an admin", () => {
      expect(serialsMatching("admin", "north")).toEqual(["T-1"]);
    });

    it("does not match a self-service user's filter on the realm, whose column they do not see", () => {
      expect(serialsMatching("user", "north")).toEqual([]);
    });
  });

  describe("token rows", () => {
    const showTokens = (role: "admin" | "user") => {
      (TestBed.inject(AuthService) as unknown as MockAuthService).authData.set({
        ...MockAuthService.MOCK_AUTH_DATA,
        role,
        username: "userA",
        rights: ["container_list"]
      });
      fixture.componentRef.setInput(
        "containerTokenData",
        new MatTableDataSource([
          { serial: "T-1", tokentype: "hotp", active: true, username: "userA", user_realm: "r1" }
        ] as ContainerDetailToken[])
      );
      fixture.detectChanges();
    };
    const linkWithText = (text: string): HTMLAnchorElement | undefined =>
      Array.from<HTMLAnchorElement>(fixture.nativeElement.querySelectorAll("tbody a")).find(
        (a) => a.textContent?.trim() === text
      );

    describe("assigning the container's user to a token without owner", () => {
      const showOwnerlessToken = (rights: string[], role: "admin" | "user" = "admin"): void => {
        (TestBed.inject(AuthService) as unknown as MockAuthService).authData.set({
          ...MockAuthService.MOCK_AUTH_DATA,
          role,
          rights: ["container_list", ...rights]
        });
        (TestBed.inject(ContainerService) as unknown as MockContainerService).containerDetails.set({
          containers: [{ serial: "C-1", users: [{ user_name: "alice", user_realm: "r1" }] }],
          count: 1
        } as unknown as ContainerDetails);
        fixture.componentRef.setInput(
          "containerTokenData",
          new MatTableDataSource([
            { serial: "T-1", tokentype: "hotp", active: true, username: "" }
          ] as ContainerDetailToken[])
        );
        fixture.detectChanges();
      };
      const assignButton = (): HTMLButtonElement | null =>
        fixture.nativeElement.querySelector("td.mat-column-username button");
      const showAssignedToken = (): void => {
        fixture.componentRef.setInput(
          "containerTokenData",
          new MatTableDataSource([
            { serial: "T-1", tokentype: "hotp", active: true, username: "alice", user_realm: "r1" }
          ] as ContainerDetailToken[])
        );
        fixture.detectChanges();
      };

      it("offers the button with the assign right", () => {
        showOwnerlessToken(["assign"]);

        expect(assignButton()).not.toBeNull();
      });

      it("hides the button without the assign right, which POST /token/assign requires", () => {
        showOwnerlessToken([]);

        expect(assignButton()).toBeNull();
      });

      it("moves the focus to the owner's name once the row shows the assignment", async () => {
        showOwnerlessToken(["assign"]);
        assignButton()!.focus();

        assignButton()!.click();
        showAssignedToken();
        await fixture.whenStable();

        expect(document.activeElement).toBe(fixture.nativeElement.querySelector("td.mat-column-username a"));
      });

      it("moves the focus to the serial where the owner's name is no link", async () => {
        showOwnerlessToken(["assign"], "user");
        assignButton()!.focus();

        assignButton()!.click();
        showAssignedToken();
        await fixture.whenStable();

        expect(document.activeElement).toBe(linkWithText("T-1"));
      });

      it("leaves the focus where the user moved it meanwhile", async () => {
        const elsewhere = document.createElement("button");
        document.body.appendChild(elsewhere);
        showOwnerlessToken(["assign"]);

        assignButton()!.click();
        elsewhere.focus();
        showAssignedToken();
        await fixture.whenStable();

        expect(document.activeElement).toBe(elsewhere);
        elsewhere.remove();
      });
    });

    it.each(["admin", "user"] as const)("passes the axe accessibility checks for the %s", async (role) => {
      (TestBed.inject(TableUtilsService) as unknown as MockTableUtilsService).getDisplayText.mockReturnValue("Active");
      showTokens(role);

      expect(await axe(fixture.nativeElement)).toHaveNoViolations();
    });

    it("reloads the container details once the token state was toggled", () => {
      (TestBed.inject(TableUtilsService) as unknown as MockTableUtilsService).canToggleActive.mockReturnValue(true);
      showTokens("user");

      fixture.nativeElement.querySelector("td.mat-column-active button").click();

      expect(tokenServiceMock.toggleActive).toHaveBeenCalledWith("T-1", true);
      expect(containerServiceMock.containerDetailsResource.reload).toHaveBeenCalledTimes(1);
    });

    it("links the token serial to the token details", () => {
      showTokens("user");

      expect(linkWithText("T-1")?.getAttribute("href")).toBe("/tokens/details/T-1");
    });

    it("links admins to the details of the token owner in their realm", () => {
      showTokens("admin");

      expect(linkWithText("userA")?.getAttribute("href")).toBe("/users/details/userA?realm=r1");
    });

    it("shows users the token owner as text, since they cannot open user details", () => {
      showTokens("user");

      expect(linkWithText("userA")).toBeUndefined();
      expect(fixture.nativeElement.querySelector("tbody").textContent).toContain("userA");
    });
  });

  it("leaves the empty state once rows appear on the kept data source", () => {
    // The data source is mutated in place and the same reference returned, so the table state can
    // only see new rows if that signal still reports a change.
    (TestBed.inject(AuthService) as unknown as MockAuthService).authData.set({
      ...MockAuthService.MOCK_AUTH_DATA,
      rights: ["container_list"]
    });
    fixture.componentRef.setInput("containerTokenData", new MatTableDataSource([] as never[]));
    fixture.detectChanges();
    expect(component.tableState.status()).toBe("empty");

    fixture.componentRef.setInput("containerTokenData", new MatTableDataSource([{ serial: "T-NEW" }] as never[]));
    fixture.detectChanges();

    expect(component.dataSource().data.length).toBe(1);
    expect(component.tableState.status()).toBe("ready");
  });

  it("shows the actions on the tokens in the action row only while the container holds tokens", () => {
    (TestBed.inject(AuthService) as unknown as MockAuthService).authData.set({
      ...MockAuthService.MOCK_AUTH_DATA,
      rights: ["container_list", "enable"]
    });
    const tokenActions = (): HTMLElement | null =>
      fixture.nativeElement.querySelector(".container-token-actions-row app-container-details-token-actions");
    fixture.componentRef.setInput("containerTokenData", new MatTableDataSource([{ serial: "T-1" }] as never[]));
    fixture.detectChanges();

    expect(tokenActions()).not.toBeNull();

    fixture.componentRef.setInput("containerTokenData", new MatTableDataSource([] as never[]));
    fixture.detectChanges();

    expect(tokenActions()).toBeNull();
  });

  describe("getting tokens into the container", () => {
    const grant = (rights: string[], canEnroll: boolean) => {
      const auth = TestBed.inject(AuthService) as unknown as MockAuthService;
      auth.authData.set({ ...MockAuthService.MOCK_AUTH_DATA, rights });
      auth.tokenEnrollmentAllowed.mockReturnValue(canEnroll);
    };
    const showTokens = (tokens: ContainerDetailToken[]) => {
      fixture.componentRef.setInput("containerTokenData", new MatTableDataSource(tokens));
      fixture.detectChanges();
    };
    const buttonLabels = (selector: string): string[] =>
      Array.from<HTMLButtonElement>(fixture.nativeElement.querySelectorAll(`${selector} button`)).map(
        (button) => button.textContent?.trim() ?? ""
      );
    const panel = (): HTMLElement => fixture.nativeElement.querySelector("app-table-state");

    it("offers Enroll Token and Add Tokens in the action row while the container holds tokens", () => {
      grant(["container_list", "container_add_token"], true);
      showTokens([{ serial: "T-1" }] as ContainerDetailToken[]);

      expect(buttonLabels(".container-token-actions-row")).toEqual(
        expect.arrayContaining([expect.stringContaining("Enroll Token"), expect.stringContaining("Add Tokens")])
      );
      expect(panel()).toBeNull();
    });

    describe("Add menu for a narrow row", () => {
      const addMenuTrigger = (): HTMLButtonElement | null =>
        fixture.nativeElement.querySelector(".container-token-add-menu");
      const openAddMenu = (): HTMLButtonElement[] => {
        addMenuTrigger()!.click();
        fixture.detectChanges();
        return Array.from(document.querySelectorAll<HTMLButtonElement>(".mat-mdc-menu-panel button[mat-menu-item]"));
      };

      it.each<{ name: string; rights: string[]; canEnroll: boolean; offered: boolean }>([
        { name: "enroll and add", rights: ["container_list", "container_add_token"], canEnroll: true, offered: true },
        { name: "only enroll", rights: ["container_list"], canEnroll: true, offered: false },
        { name: "only add", rights: ["container_list", "container_add_token"], canEnroll: false, offered: false }
      ])("is offered only for both enroll and add: $name", ({ rights, canEnroll, offered }) => {
        grant(rights, canEnroll);
        showTokens([{ serial: "T-1" }] as ContainerDetailToken[]);

        expect(addMenuTrigger() !== null).toBe(offered);
      });

      it("enrolls a token in this container from its first entry", () => {
        grant(["container_list", "container_add_token"], true);
        showTokens([{ serial: "T-1" }] as ContainerDetailToken[]);
        const enroll = jest.spyOn(component, "enrollTokenInContainer").mockImplementation(() => undefined);

        const [enrollItem] = openAddMenu();
        expect(enrollItem.textContent).toContain("Enroll Token");
        enrollItem.click();

        expect(enroll).toHaveBeenCalled();
      });

      it("opens the Add Tokens dialog from its second entry", () => {
        grant(["container_list", "container_add_token"], true);
        showTokens([{ serial: "T-1" }] as ContainerDetailToken[]);
        const openDialog = jest.spyOn(component, "openAddTokensDialog").mockResolvedValue();

        const [, addItem] = openAddMenu();
        expect(addItem.textContent).toContain("Add Tokens");
        addItem.click();

        expect(openDialog).toHaveBeenCalled();
      });

      it("returns the focus to the menu's button when its Add Tokens dialog closes", () => {
        grant(["container_list", "container_add_token"], true);
        showTokens([{ serial: "T-1" }] as ContainerDetailToken[]);
        dialogServiceMock.openDialogAsync.mockResolvedValue(undefined);

        const [, addItem] = openAddMenu();
        addItem.click();

        expect(dialogServiceMock.openDialogAsync).toHaveBeenCalledWith(
          expect.objectContaining({ configOverride: { restoreFocus: addMenuTrigger() } })
        );
      });
    });

    it("offers Enroll Token and Add Tokens in the empty panel, not in the action row, without tokens", () => {
      grant(["container_list", "container_add_token"], true);
      showTokens([]);

      expect(buttonLabels(".container-token-actions-row")).toEqual([]);
      expect(buttonLabels(".table-state-actions")).toEqual([
        expect.stringContaining("Enroll Token"),
        expect.stringContaining("Add Tokens")
      ]);
      expect(panel().querySelector(".table-state-icon")!.textContent!.trim()).toBe("remove_moderator");
    });

    it.each<{ name: string; rights: string[]; canEnroll: boolean; hint: string }>([
      {
        name: "enroll and add",
        rights: ["container_list", "container_add_token"],
        canEnroll: true,
        hint: "Enroll a new token in this container, or add an existing one."
      },
      {
        name: "only enroll",
        rights: ["container_list"],
        canEnroll: true,
        hint: "Enroll a new token in this container."
      },
      {
        name: "only add",
        rights: ["container_list", "container_add_token"],
        canEnroll: false,
        hint: "Add an existing token to this container."
      }
    ])("names in the empty panel what the user may do: $name", ({ rights, canEnroll, hint }) => {
      grant(rights, canEnroll);
      showTokens([]);

      expect(panel().querySelector(".table-state-hint")!.textContent!.trim()).toBe(hint);
    });

    it("shows no hint when the user may neither enroll nor add", () => {
      grant(["container_list"], false);
      showTokens([]);

      expect(panel().querySelector(".table-state-hint")).toBeNull();
      expect(buttonLabels(".table-state-actions")).toEqual([]);
    });
  });

  describe("enrolling a token", () => {
    const enrollButton = (): HTMLButtonElement | undefined =>
      Array.from<HTMLButtonElement>(fixture.nativeElement.querySelectorAll("button")).find((button) =>
        button.textContent?.includes("Enroll Token")
      );

    it.each<{ allowed: boolean }>([{ allowed: true }, { allowed: false }])(
      "offers Enroll Token when enrolling is allowed: $allowed",
      ({ allowed }) => {
        (TestBed.inject(AuthService) as unknown as MockAuthService).tokenEnrollmentAllowed.mockReturnValue(allowed);
        fixture.componentRef.setInput("containerTokenData", new MatTableDataSource([] as never[]));
        fixture.detectChanges();

        expect(enrollButton() !== undefined).toBe(allowed);
      }
    );

    it("opens the enrollment with this container selected", () => {
      const navigate = jest.spyOn(TestBed.inject(Router), "navigateByUrl").mockResolvedValue(true);

      enrollButton()!.click();

      expect(containerServiceMock.selectedContainerSerial()).toBe("CONT-1");
      expect(navigate).toHaveBeenCalledWith(ROUTE_PATHS.TOKENS_ENROLLMENT);
    });
  });

  describe("adding tokens", () => {
    const addButton = (): HTMLButtonElement | undefined =>
      Array.from<HTMLButtonElement>(fixture.nativeElement.querySelectorAll("button")).find((button) =>
        button.textContent?.includes("Add Tokens")
      );
    const grant = (rights: string[]) => {
      (TestBed.inject(AuthService) as unknown as MockAuthService).authData.set({
        ...MockAuthService.MOCK_AUTH_DATA,
        rights
      });
      fixture.detectChanges();
    };

    it.each<{ rights: string[]; shown: boolean }>([
      { rights: ["container_list", "container_add_token"], shown: true },
      { rights: ["container_list"], shown: false }
    ])("offers Add Tokens with the rights $rights: $shown", ({ rights, shown }) => {
      grant(rights);

      expect(addButton() !== undefined).toBe(shown);
    });

    it("adds the chosen tokens in one request and reloads the container", async () => {
      dialogServiceMock.openDialogAsync.mockResolvedValue(["T-1", "T-2"]);
      containerServiceMock.addTokensToContainer.mockReturnValue(
        of(MockPiResponse.fromValue({ "T-1": true, "T-2": true }))
      );
      const containerReload = jest.spyOn(containerServiceMock.containerDetailsResource, "reload");

      await component.openAddTokensDialog();

      expect(containerServiceMock.addTokensToContainer).toHaveBeenCalledWith("CONT-1", ["T-1", "T-2"]);
      expect(containerReload).toHaveBeenCalled();
      expect(TestBed.inject(NotificationService).error).not.toHaveBeenCalled();
    });

    it("names the tokens the server did not add", async () => {
      dialogServiceMock.openDialogAsync.mockResolvedValue(["T-1", "T-2", "T-3"]);
      containerServiceMock.addTokensToContainer.mockReturnValue(
        of(MockPiResponse.fromValue({ "T-1": true, "T-2": false }))
      );

      await component.openAddTokensDialog();

      expect(TestBed.inject(NotificationService).error).toHaveBeenCalledWith(
        "These tokens could not be added: T-2, T-3"
      );
    });

    it("moves the focus to Add Tokens in the action row after the first tokens were added", async () => {
      grant(["container_list", "container_add_token"]);
      fixture.componentRef.setInput("containerTokenData", new MatTableDataSource([] as never[]));
      fixture.detectChanges();
      addButton()!.focus();
      dialogServiceMock.openDialogAsync.mockResolvedValue(["T-1"]);
      containerServiceMock.addTokensToContainer.mockReturnValue(of(MockPiResponse.fromValue({ "T-1": true })));

      await component.openAddTokensDialog();
      fixture.componentRef.setInput("containerTokenData", new MatTableDataSource([{ serial: "T-1" }] as never[]));
      fixture.detectChanges();
      await fixture.whenStable();

      expect(document.activeElement).toBe(
        fixture.nativeElement.querySelector(".container-token-actions-row .add-tokens-button")
      );
    });

    it("leaves the focus where the user put it after the first tokens were added", async () => {
      grant(["container_list", "container_add_token"]);
      const elsewhere = document.createElement("button");
      document.body.appendChild(elsewhere);
      fixture.componentRef.setInput("containerTokenData", new MatTableDataSource([] as never[]));
      fixture.detectChanges();
      dialogServiceMock.openDialogAsync.mockResolvedValue(["T-1"]);
      containerServiceMock.addTokensToContainer.mockReturnValue(of(MockPiResponse.fromValue({ "T-1": true })));

      await component.openAddTokensDialog();
      elsewhere.focus();
      fixture.componentRef.setInput("containerTokenData", new MatTableDataSource([{ serial: "T-1" }] as never[]));
      fixture.detectChanges();
      await fixture.whenStable();

      expect(document.activeElement).toBe(elsewhere);
      elsewhere.remove();
    });

    it("moves the focus to the empty panel's first action when the last token leaves the container", async () => {
      grant(["container_list", "container_add_token", "container_remove_token"]);
      fixture.componentRef.setInput("containerTokenData", new MatTableDataSource([{ serial: "T-1" }] as never[]));
      fixture.detectChanges();
      fixture.nativeElement.querySelector("td button[aria-label='Remove Token from Container']").focus();

      fixture.componentRef.setInput("containerTokenData", new MatTableDataSource([] as never[]));
      fixture.detectChanges();
      await fixture.whenStable();

      expect(document.activeElement).toBe(fixture.nativeElement.querySelector(".table-state-actions button"));
    });

    it("leaves the focus where the user put it when the last token leaves the container", async () => {
      grant(["container_list", "container_add_token"]);
      const elsewhere = document.createElement("button");
      document.body.appendChild(elsewhere);
      fixture.componentRef.setInput("containerTokenData", new MatTableDataSource([{ serial: "T-1" }] as never[]));
      fixture.detectChanges();
      elsewhere.focus();

      fixture.componentRef.setInput("containerTokenData", new MatTableDataSource([] as never[]));
      fixture.detectChanges();
      await fixture.whenStable();

      expect(document.activeElement).toBe(elsewhere);
      elsewhere.remove();
    });

    it.each<{ name: string; result: string[] | undefined }>([
      { name: "cancelled", result: undefined },
      { name: "empty", result: [] }
    ])("sends nothing when the dialog is $name", async ({ result }) => {
      dialogServiceMock.openDialogAsync.mockResolvedValue(result);

      await component.openAddTokensDialog();

      expect(containerServiceMock.addTokensToContainer).not.toHaveBeenCalled();
    });
  });

  it("gates the table on its read right, row count and filter", () => {
    expectsTableStateGating({
      state: component.tableState,
      right: "container_list"
    });
  });

  it("creates the component", () => {
    expect(component).toBeTruthy();
  });

  it("adds remove/delete columns when actionAllowed is true (constructor logic)", () => {
    const auth = TestBed.inject(AuthService) as unknown as MockAuthService;
    jest.spyOn(auth, "actionAllowed").mockReturnValue(true);

    const fx = TestBed.createComponent(ContainerDetailsTokenTableComponent);
    const cmp = fx.componentInstance;

    expect(cmp.displayedColumns).toEqual(expect.arrayContaining(["actions"]));
  });

  it("leaves sort unset on both internal and external data sources", () => {
    // MatTableDataSource reads _sort.sortChange/_sort.initialized whenever the table reconnects.
    // Anything that is not a MatSort there makes that a merge() over undefined, which throws and
    // leaves the data source unable to render. Ordering is done by this component, not by the
    // data source, so the seat stays empty.
    const ds = component.containerTokenData();
    expect(ds.sort).toBeFalsy();
    expect(component.dataSource().sort).toBeFalsy();
  });

  describe("paging", () => {
    beforeEach(() => {
      (TestBed.inject(AuthService) as unknown as MockAuthService).authData.set({
        ...MockAuthService.MOCK_AUTH_DATA,
        rights: ["container_list"]
      });
    });

    const showTokenCount = async (count: number): Promise<void> => {
      fixture.componentRef.setInput(
        "containerTokenData",
        new MatTableDataSource(
          Array.from({ length: count }, (_, index) => ({
            serial: `T-${index}`,
            tokentype: "hotp",
            active: true,
            username: ""
          })) as ContainerDetailToken[]
        )
      );
      fixture.detectChanges();
      await fixture.whenStable();
    };
    const shownRows = (): number => fixture.nativeElement.querySelectorAll("tbody tr.mat-mdc-row").length;
    const shownPaginator = (): MatPaginator | undefined =>
      fixture.debugElement.query(By.directive(MatPaginator))?.componentInstance;

    it("pages the rows added to a container that showed a single token", async () => {
      await showTokenCount(1);
      expect(shownPaginator()).toBeUndefined();

      await showTokenCount(7);

      expect(component.dataSource().paginator).toBe(shownPaginator());
      expect(shownRows()).toBe(5);
    });

    it("pages with the current paginator after it went away and came back", async () => {
      await showTokenCount(6);
      const first = shownPaginator();

      await showTokenCount(1);
      expect(component.dataSource().paginator).toBeNull();
      await showTokenCount(6);

      expect(shownPaginator()).not.toBe(first);
      expect(component.dataSource().paginator).toBe(shownPaginator());
      expect(shownRows()).toBe(5);
    });

    it("keeps showing the rows when the container reloads with the same tokens", async () => {
      await showTokenCount(6);
      await showTokenCount(6);

      expect(shownRows()).toBe(5);
    });
  });

  it("updates filterValue & sets filter on both internal and external data sources", () => {
    const mockEvent = { target: { value: " testFilter " } } as unknown as Event;
    component.handleFilterInput(mockEvent);

    expect(component.filterValue()).toBe("testFilter");
    expect(component.dataSource().filter).toBe("testfilter");
    expect(component.containerTokenData().filter).toBe("testfilter");
  });

  it("removeTokenFromContainer confirms and removes on confirm=true", () => {
    jest
      .spyOn(containerServiceMock, "removeTokenFromContainer")
      .mockReturnValue(of(MockPiResponse.fromValue<boolean>(true)));
    component.removeTokenFromContainer("CONT-1", "Mock serial");
    expect(dialogServiceMock.openDialog).toHaveBeenCalledWith({
      component: SimpleConfirmationDialogComponent,
      data: {
        confirmAction: { label: "Remove", type: "destruct", value: true },
        itemType: "token",
        items: ["Mock serial"],
        title: "Remove Token"
      }
    });
    confirmClosed.next(true);
    confirmClosed.complete();
    expect(containerServiceMock.removeTokenFromContainer).toHaveBeenCalledWith("CONT-1", "Mock serial");
    expect(containerServiceMock.containerDetailsResource.reload).toHaveBeenCalled();
  });

  it("removeTokenFromContainer does nothing when confirm=false", () => {
    confirmClosed.next(false);
    confirmClosed.complete();
    component.removeTokenFromContainer("CONT-1", "Mock serial");
    expect(containerServiceMock.removeTokenFromContainer).not.toHaveBeenCalled();
  });

  it("deleteTokenFromContainer confirms and deletes on confirm=true", () => {
    component.deleteTokenFromContainer("Another serial");
    expect(dialogServiceMock.openDialog).toHaveBeenCalledWith({
      component: SimpleConfirmationDialogComponent,
      data: {
        confirmAction: { label: "Delete", type: "destruct", value: true },
        itemType: "token",
        items: ["Another serial"],
        title: "Delete Token"
      }
    });
    confirmClosed.next(true);
    confirmClosed.complete();
    expect(tokenServiceMock.deleteToken).toHaveBeenCalledWith("Another serial");
    expect(containerServiceMock.containerDetailsResource.reload).toHaveBeenCalled();
  });

  it("assignUserToToken assigns the selected user and notifies success", () => {
    const notificationService = TestBed.inject(NotificationService);
    component.assignedUser.set({ user_name: "userA", user_realm: "realm1", user_resolver: "", user_id: "" });

    component.assignUserToToken({ serial: "Mock serial", active: true } as ContainerDetailToken);

    expect(tokenServiceMock.assignUser).toHaveBeenCalledWith({
      tokenSerial: "Mock serial",
      username: "userA",
      realm: "realm1"
    });
    expect(notificationService.success).toHaveBeenCalledWith("User assigned to token");
    expect(containerServiceMock.containerDetailsResource.reload).toHaveBeenCalled();
  });
});
