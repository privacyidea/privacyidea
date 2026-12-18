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
import { provideZonelessChangeDetection } from "@angular/core";
import { ComponentFixture, TestBed } from "@angular/core/testing";
import { MAT_DIALOG_DATA, MatDialogRef } from "@angular/material/dialog";
import { FilterValue } from "@core/models/filter_value/filter_value";
import { AuthService } from "@services/auth/auth.service";
import { ContainerService, ContainerTypes } from "@services/container/container.service";
import { RealmService } from "@services/realm/realm.service";
import { TableUtilsService } from "@services/table-utils/table-utils.service";
import { TokenDetails, Tokens, TokenService } from "@services/token/token.service";
import { axe } from "@testing/axe";
import { MockMatDialogRef } from "@testing/mock-mat-dialog-ref";
import { MockAuthService, MockContainerService, MockRealmService, MockTokenService } from "@testing/mock-services";
import { failResourceLoad, MockPiResponse } from "@testing/mock-services/mock-utils";
import { mockTokenDetails } from "@testing/mock-token-details";
import { ContainerAddTokensDialogComponent } from "./container-add-tokens-dialog.component";

describe("ContainerAddTokensDialogComponent", () => {
  let fixture: ComponentFixture<ContainerAddTokensDialogComponent>;
  let component: ContainerAddTokensDialogComponent;
  let dialogRef: MockMatDialogRef<ContainerAddTokensDialogComponent, string[]>;
  let authService: MockAuthService;
  let containerService: MockContainerService;
  let tokenService: MockTokenService;
  let realmService: MockRealmService;

  const setup = (tokens: TokenDetails[], configure?: () => void) => {
    dialogRef = new MockMatDialogRef<ContainerAddTokensDialogComponent, string[]>();
    TestBed.configureTestingModule({
      imports: [ContainerAddTokensDialogComponent],
      providers: [
        provideZonelessChangeDetection(),
        { provide: MAT_DIALOG_DATA, useValue: {} },
        { provide: MatDialogRef, useValue: dialogRef },
        { provide: AuthService, useClass: MockAuthService },
        { provide: ContainerService, useClass: MockContainerService },
        { provide: TokenService, useClass: MockTokenService },
        { provide: RealmService, useClass: MockRealmService },
        TableUtilsService
      ]
    });
    authService = TestBed.inject(AuthService) as unknown as MockAuthService;
    containerService = TestBed.inject(ContainerService) as unknown as MockContainerService;
    tokenService = TestBed.inject(TokenService) as unknown as MockTokenService;
    realmService = TestBed.inject(RealmService) as unknown as MockRealmService;
    authService.actionAllowed.mockReturnValue(true);
    tokenService.booleanKeys = new Set(["active", "assigned"]);
    // The keywords the real token service maps these columns to.
    tokenService.apiFilterKeyMap = {
      serial: "serial",
      tokentype: "type",
      active: "active",
      username: "user",
      user_realm: "realm",
      container_serial: "container_serial"
    };
    tokenService.tokenResource.set(MockPiResponse.fromValue<Tokens>({ count: tokens.length, current: 1, tokens }));
    tokenService.tokenResourceValue.set({ count: tokens.length, current: 1, tokens });
    configure?.();

    fixture = TestBed.createComponent(ContainerAddTokensDialogComponent);
    component = fixture.componentInstance;
    fixture.detectChanges();
  };

  const free = mockTokenDetails({ serial: "FREE-1", container_serial: "", username: "alice", user_realm: "realmA" });
  const other = mockTokenDetails({ serial: "OTHER-1", container_serial: "CONT-2" });
  const own = mockTokenDetails({ serial: "OWN-1", container_serial: "CONT-1" });

  const addAction = () => component.confirmActions()[0];
  const rowCheckbox = (serial: string): HTMLInputElement =>
    fixture.nativeElement.querySelector(`input[aria-label="Select token ${serial}"]`);
  const selectAllCheckbox = (): HTMLInputElement =>
    fixture.nativeElement.querySelector('input[aria-label="Select all tokens"]');
  const filterButton = (label: string): HTMLButtonElement =>
    fixture.nativeElement.querySelector(`th button[aria-label="Filter by ${label}"]`);
  const clickButton = (label: string) => {
    const button = Array.from(fixture.nativeElement.querySelectorAll("button") as NodeListOf<HTMLButtonElement>).find(
      (candidate) => candidate.textContent?.trim().endsWith(label)
    );
    expect(button).toBeDefined();
    button!.click();
    fixture.detectChanges();
  };
  // The label only: the text node before the filter control in the header cell.
  const headers = (): string[] =>
    Array.from(fixture.nativeElement.querySelectorAll("th > div") as NodeListOf<HTMLElement>).map((cell) =>
      (cell.firstChild?.textContent ?? "").trim()
    );

  it("starts each opening from the full list", () => {
    setup([free], () => tokenService.activeFilter.set(new FilterValue({ value: "serial: OLD" })));

    expect(tokenService.clearFilter).toHaveBeenCalledTimes(1);
  });

  it("asks for the token list while it is open, so the container details load it only then", () => {
    setup([free]);
    expect(tokenService.tokenPickerOpen()).toBe(true);

    fixture.destroy();

    expect(tokenService.tokenPickerOpen()).toBe(false);
  });

  it("lists only the token types the container supports", () => {
    setup([free], () => containerService.supportedTokenTypes.set(["hotp", "webauthn"]));

    expect(tokenService.activeFilter().hiddenFilterMap.get("type_list")).toBe("hotp,webauthn");
  });

  it("drops the token type scope when the container supports no known token type", () => {
    setup([free], () => tokenService.activeFilter.set(new FilterValue().updateHiddenEntry("type_list", "hotp")));

    expect(tokenService.activeFilter().hiddenFilterMap.has("type_list")).toBe(false);
  });

  it("loads the list only once the container types limit it to the supported token types", () => {
    setup([free], () => {
      containerService.containerTypesResource.set(undefined);
      containerService.supportedTokenTypes.set(["hotp"]);
    });

    expect(tokenService.tokenPickerOpen()).toBe(false);

    containerService.containerTypesResource.set(MockPiResponse.fromValue<ContainerTypes>(new Map()));
    fixture.detectChanges();

    expect(tokenService.activeFilter().hiddenFilterMap.get("type_list")).toBe("hotp");
    expect(tokenService.tokenPickerOpen()).toBe(true);
  });

  it("shows the error state instead of an unlimited list when the container types fail to load", () => {
    setup([], () => failResourceLoad(containerService.containerTypesResource, new Error("types failed")));

    expect(tokenService.tokenPickerOpen()).toBe(false);
    expect(fixture.nativeElement.textContent).toContain("The data could not be loaded");
  });

  it("tries the container types again when they failed to load", () => {
    setup([], () => failResourceLoad(containerService.containerTypesResource, new Error("types failed")));

    clickButton("Try Again");

    expect(containerService.containerTypesResource.reload).toHaveBeenCalledTimes(1);
    expect(tokenService.tokenResource.reload).not.toHaveBeenCalled();
  });

  it("tries the token list again when it failed to load", () => {
    setup([free]);
    tokenService.tokenResource.error.set(new Error("unknown realm"));
    fixture.detectChanges();

    clickButton("Try Again");

    expect(tokenService.tokenResource.reload).toHaveBeenCalledTimes(1);
    expect(containerService.containerTypesResource.reload).not.toHaveBeenCalled();
  });

  it("resets the filter from the empty list it filtered", () => {
    setup([], () => tokenService.activeFilter.set(new FilterValue({ value: "serial: NONE" })));
    tokenService.clearFilter.mockClear();

    clickButton("Reset Filter");

    expect(tokenService.clearFilter).toHaveBeenCalledTimes(1);
  });

  // tokenlist only exists in the admin policy scope, so a user never has it.
  it("shows a self-service user without free tokens the empty list, not a missing right", () => {
    setup([], () => {
      authService.role.set("user");
      authService.actionAllowed.mockImplementation((action: string) => action !== "tokenlist");
    });

    expect(fixture.nativeElement.textContent).toContain("No tokens to add");
    expect(fixture.nativeElement.textContent).not.toContain("Not allowed");
  });

  it("tells an admin without tokenlist that the list is not allowed", () => {
    setup([], () => authService.actionAllowed.mockImplementation((action: string) => action !== "tokenlist"));

    expect(fixture.nativeElement.textContent).toContain("Not allowed");
  });

  it("keeps Add disabled until a token is selected", () => {
    setup([free]);

    expect(addAction().disabled).toBe(true);

    rowCheckbox("FREE-1").click();
    fixture.detectChanges();

    expect(addAction().disabled).toBe(false);
    expect(addAction().value).toEqual(["FREE-1"]);
  });

  it("names the number of selected tokens in Add, which drops back when other rows are shown", () => {
    const second = mockTokenDetails({ serial: "FREE-2", container_serial: "" });
    setup([free, second]);

    rowCheckbox("FREE-1").click();
    fixture.detectChanges();
    expect(addAction().label).toBe("Add 1 Token");

    rowCheckbox("FREE-2").click();
    fixture.detectChanges();
    expect(addAction().label).toBe("Add 2 Tokens");

    const nextPage = mockTokenDetails({ serial: "FREE-3", container_serial: "" });
    tokenService.tokenResource.set(MockPiResponse.fromValue<Tokens>({ count: 3, current: 2, tokens: [nextPage] }));
    fixture.detectChanges();
    expect(addAction().label).toBe("Add");
  });

  it("closes with every selected serial so they are added in one request", () => {
    setup([free, other], () => tokenService.showOnlyTokenInContainer.set(true));

    selectAllCheckbox().click();
    fixture.detectChanges();
    component.onAction(addAction().value);

    expect(dialogRef.close).toHaveBeenCalledWith(["FREE-1", "OTHER-1"]);
  });

  it("does not offer the tokens that are already in this container", () => {
    setup([free, own], () => tokenService.showOnlyTokenInContainer.set(true));

    expect(rowCheckbox("OWN-1").disabled).toBe(true);
    expect(fixture.nativeElement.textContent).toContain("In this container");

    selectAllCheckbox().click();
    fixture.detectChanges();

    expect(addAction().value).toEqual(["FREE-1"]);
  });

  it("recognises the tokens of this container when the page has its serial in another letter case", () => {
    setup([free, own], () => {
      tokenService.showOnlyTokenInContainer.set(true);
      containerService.containerSerial.set("cont-1");
    });

    expect(rowCheckbox("OWN-1").disabled).toBe(true);
    expect(fixture.nativeElement.textContent).toContain("In this container");
  });

  it("keeps the total in the paginator while the next page loads", () => {
    const rangeLabel = (): string =>
      fixture.nativeElement.querySelector(".mat-mdc-paginator-range-label").textContent.trim();
    setup([free], () => tokenService.tokenResourceValue.set({ count: 45, current: 1, tokens: [free] }));
    expect(rangeLabel()).toContain("of 45");

    tokenService.tokenResource.isLoading.set(true);
    tokenService.tokenResourceValue.set(null);
    fixture.detectChanges();

    expect(rangeLabel()).toContain("of 45");
  });

  it("moves the token list to the page picked in the paginator", () => {
    setup([free], () => tokenService.tokenResourceValue.set({ count: 45, current: 1, tokens: [free] }));

    (fixture.nativeElement.querySelector(".mat-mdc-paginator-navigation-next") as HTMLButtonElement).click();

    expect(tokenService.pageIndex()).toBe(1);
  });

  it("shows no total once the token list has no value and is not loading", () => {
    const rangeLabel = (): string =>
      fixture.nativeElement.querySelector(".mat-mdc-paginator-range-label").textContent.trim();
    setup([free], () => tokenService.tokenResourceValue.set({ count: 45, current: 1, tokens: [free] }));

    tokenService.tokenResourceValue.set(null);
    fixture.detectChanges();

    expect(rangeLabel()).not.toContain("of 45");
  });

  it("shows the container column and the move hint only while tokens in a container are included", () => {
    setup([free]);

    expect(headers()).not.toContain("Container");
    expect(fixture.nativeElement.textContent).not.toContain("removes it from its previous container");

    tokenService.showOnlyTokenInContainer.set(true);
    fixture.detectChanges();

    expect(headers()).toContain("Container");
    expect(fixture.nativeElement.textContent).toContain("removes it from its previous container");
  });

  it("drops the container filter when tokens in a container are no longer included", () => {
    setup([free], () => {
      tokenService.showOnlyTokenInContainer.set(true);
      tokenService.activeFilter.set(new FilterValue({ value: "container_serial: CONT-2 type: hotp" }));
    });
    const checkboxInput = () => fixture.nativeElement.querySelector(".add-tokens-scope input") as HTMLInputElement;

    checkboxInput().click();
    fixture.detectChanges();

    expect(tokenService.showOnlyTokenInContainer()).toBe(false);
    expect(tokenService.activeFilter().hasKey("container_serial")).toBe(false);
    expect(tokenService.activeFilter().hasKey("type")).toBe(true);
  });

  it("names the checkbox at the filter while a container filter cannot apply", () => {
    const needsInclude = 'Tick "Include tokens that are in a container" to filter by container';
    setup([free], () => tokenService.activeFilter.set(new FilterValue({ value: "container_serial: CONT-2" })));

    expect(fixture.nativeElement.querySelector("mat-hint")?.textContent).toContain(needsInclude);

    tokenService.showOnlyTokenInContainer.set(true);
    fixture.detectChanges();

    expect(fixture.nativeElement.textContent).not.toContain(needsInclude);
  });

  it("describes the include checkbox with the move hint while it is shown", () => {
    setup([free]);
    const checkboxInput = () => fixture.nativeElement.querySelector(".add-tokens-scope input") as HTMLInputElement;

    expect(checkboxInput().getAttribute("aria-describedby") || null).toBeNull();

    tokenService.showOnlyTokenInContainer.set(true);
    fixture.detectChanges();

    const hint = fixture.nativeElement.querySelector(".checkbox-hint.below-checkbox") as HTMLElement;
    expect(checkboxInput().getAttribute("aria-describedby")).toBe(hint.id);
  });

  it("writes the include checkbox back to the token service", () => {
    setup([free]);

    (fixture.nativeElement.querySelector(".add-tokens-scope input") as HTMLInputElement).click();
    fixture.detectChanges();

    expect(tokenService.showOnlyTokenInContainer()).toBe(true);
  });

  it.each<{ role: "admin" | "user"; shown: boolean }>([
    { role: "admin", shown: true },
    { role: "user", shown: false }
  ])("shows the user and realm columns for the $role role: $shown", ({ role, shown }) => {
    setup([free], () => authService.authData.set({ ...MockAuthService.MOCK_AUTH_DATA, role }));

    expect(headers().includes("User")).toBe(shown);
    expect(headers().includes("Realm")).toBe(shown);
    expect(fixture.nativeElement.querySelector("tbody").textContent.includes("realmA")).toBe(shown);
  });

  it("offers the container's token types in the type filter and writes the choice to the filter", () => {
    setup([free], () => containerService.supportedTokenTypes.set(["hotp", "totp"]));

    component["columnFilter"].setValues("type", ["hotp"]);

    expect(component["tokenTypeFilterOptions"]()).toEqual(["hotp", "totp"]);
    expect(component["columnFilter"].selectedValues("type")).toEqual(["hotp"]);
  });

  it.each<{ label: string; keyword: string }>([
    { label: "Serial", keyword: "serial" },
    { label: "User", keyword: "user" }
  ])("toggles the $keyword keyword from the $label column header", ({ label, keyword }) => {
    setup([free]);

    filterButton(label).click();
    fixture.detectChanges();

    expect(tokenService.activeFilter().hasKey(keyword)).toBe(true);

    filterButton(label).click();
    fixture.detectChanges();

    expect(tokenService.activeFilter().hasKey(keyword)).toBe(false);
  });

  it("puts the cursor behind the user keyword when the user filter is set from its header", async () => {
    setup([free]);
    const filterField = fixture.nativeElement.querySelector(".add-tokens-filter input") as HTMLInputElement;
    document.body.appendChild(fixture.nativeElement);

    filterButton("User").click();
    fixture.detectChanges();
    await new Promise((resolve) => setTimeout(resolve, 0));

    expect(document.activeElement).toBe(filterField);
    expect(filterField.value).toContain("user:");
    expect(filterField.selectionStart).toBe(filterField.value.indexOf("user:") + "user: ".length);
    fixture.nativeElement.remove();
  });

  it("toggles the active filter between active, inactive and off", () => {
    setup([free]);

    filterButton("Active").click();
    expect(tokenService.activeFilter().booleanValueOfKey("active")).toBe(true);
    filterButton("Active").click();
    expect(tokenService.activeFilter().booleanValueOfKey("active")).toBe(false);
    filterButton("Active").click();
    expect(tokenService.activeFilter().hasKey("active")).toBe(false);
  });

  it("filters by the realm picked from the realm column menu and clears it again", () => {
    setup([free], () => realmService.realmOptions.set(["realmA", "realmB"]));

    component["onItemSelected"]("realm", "realmB");
    expect(tokenService.activeFilter().getValueOfKey("realm")).toBe("realmB");

    component["onItemSelected"]("realm", "");
    expect(tokenService.activeFilter().hasKey("realm")).toBe(false);
  });

  it("sorts by the token's own columns only and puts the page's sort back on close", () => {
    setup([free], () => tokenService.sort.set({ active: "serial", direction: "asc" }));
    const sortButton = (label: string): HTMLButtonElement | null =>
      fixture.nativeElement.querySelector(`th button[aria-label="Sort by ${label}"]`);

    expect(sortButton("User")).toBeNull();
    expect(sortButton("Realm")).toBeNull();

    sortButton("Type")!.click();

    expect(tokenService.sort()).toEqual({ active: "tokentype", direction: "asc" });

    fixture.destroy();

    expect(tokenService.sort()).toEqual({ active: "serial", direction: "asc" });
  });

  it("offers the container filter button only while the column is shown", () => {
    setup([free]);

    expect(filterButton("Container")).toBeNull();

    tokenService.showOnlyTokenInContainer.set(true);
    fixture.detectChanges();

    expect(filterButton("Container")).not.toBeNull();
  });

  it.each<{ include: boolean; hint: string }>([
    { include: false, hint: "Only tokens of supported types without a container are listed." },
    { include: true, hint: "Only tokens of the types this container supports are listed." }
  ])("names what the empty list leaves out (include: $include)", ({ include, hint }) => {
    setup([], () => tokenService.showOnlyTokenInContainer.set(include));

    expect(fixture.nativeElement.textContent).toContain("No tokens to add");
    expect(fixture.nativeElement.textContent).toContain(hint);
  });

  it("keeps the filter input and the column headers when the list fails to load", () => {
    setup([free]);

    tokenService.tokenResource.error.set(new Error("unknown realm"));
    fixture.detectChanges();

    expect(fixture.nativeElement.querySelector(".add-tokens-filter input")).not.toBeNull();
    expect(headers()).toContain("Serial");
    expect(fixture.nativeElement.textContent).toContain("The data could not be loaded");
  });

  it("waits for Enter while a user is typed and says so", () => {
    setup([free]);
    const filterField = fixture.nativeElement.querySelector(".add-tokens-filter input") as HTMLInputElement;

    filterField.value = "user: bob";
    filterField.dispatchEvent(new Event("input"));
    fixture.detectChanges();

    expect(tokenService.handleFilterInput).not.toHaveBeenCalled();
    expect(fixture.nativeElement.textContent).toContain("Press enter to apply the filter");
  });

  it("passes the axe accessibility checks", async () => {
    setup([free, own], () => tokenService.showOnlyTokenInContainer.set(true));

    expect(await axe(fixture.nativeElement)).toHaveNoViolations();
  });
});
