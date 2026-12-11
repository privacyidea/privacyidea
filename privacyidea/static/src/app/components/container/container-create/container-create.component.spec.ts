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
import { of, throwError } from "rxjs";

import { HttpClient, provideHttpClient } from "@angular/common/http";
import { signal } from "@angular/core";
import { MatDialog } from "@angular/material/dialog";
import { By } from "@angular/platform-browser";
import { Router } from "@angular/router";
import { PiResponse } from "@app/app.component";
import { TokenEnrollmentPayload } from "@app/mappers/token-api-payload/_token-api-payload.mapper";
import { getTokenApiPayloadMapper } from "@app/mappers/token-api-payload/token-api-payload-mapper-registry";
import { ROUTE_PATHS } from "@app/route_paths";
import {
  ContainerRegistrationConfigComponent
  // eslint-disable-next-line @stylistic/max-len
} from "@components/container/container-registration/container-registration-config/container-registration-config.component";
import {
  ContainerRegistrationCompletedDialogComponent
  // eslint-disable-next-line @stylistic/max-len
} from "@components/container/container-create/container-registration-completed-dialog/container-registration-completed-dialog.component";
import {
  ContainerRegistrationCompletedDialogWizardComponent
  // eslint-disable-next-line @stylistic/max-len
} from "@components/container/container-create/container-registration-completed-dialog/container-registration-completed-dialog.wizard.component";
import { AuthService } from "@services/auth/auth.service";
import { ContainerTemplateService } from "@services/container-template/container-template.service";
import {
  ContainerCreateResult,
  ContainerDetailData,
  ContainerRegisterData,
  ContainerService,
  ContainerTemplate
} from "@services/container/container.service";
import { ContentService } from "@services/content/content.service";
import { DialogService } from "@services/dialog/dialog.service";
import { NotificationService } from "@services/notification/notification.service";
import { PendingChangesService } from "@services/pending-changes/pending-changes.service";
import { RealmService } from "@services/realm/realm.service";
import { EnrollTokenArguments, TokenService, TokenTypeKey } from "@services/token/token.service";
import { UserService } from "@services/user/user.service";
import { VersioningService } from "@services/version/version.service";
import {
  MockContainerService,
  MockContainerTemplateService,
  MockContentService,
  MockDialogService,
  MockLocalService,
  MockNotificationService,
  MockRealmService,
  MockRouter,
  MockTokenService,
  MockUserService
} from "@testing/mock-services";
import { MockAuthService } from "@testing/mock-services/mock-auth-service";
import { MockPendingChangesService } from "@testing/mock-services/mock-pending-changes-service";
import { ContainerCreateComponent } from "./container-create.component";
import {
  ContainerTokensEnrolledDialogData
} from "./container-tokens-enrolled-dialog/container-tokens-enrolled-dialog.component";
import { ContainerCreateSelfServiceComponent } from "./container-create.self-service.component";
import { ContainerCreateWizardComponent } from "./container-create.wizard.component";
import {
  ContainerCreatedDialogWizardComponent
} from "./container-created-dialog/container-created-dialog.wizard.component";

interface ComponentPrivates {
  buildEnrollmentParameters: (
    tokenType: TokenTypeKey,
    serial: string,
    templateTokens: TokenEnrollmentPayload[]
  ) => EnrollTokenArguments;
  registerContainer: (serial: string, regenerate?: boolean) => void;
  openRegistrationDialog: (response: PiResponse<ContainerRegisterData>, serial: string) => void;
  registerResponse: ReturnType<typeof signal<PiResponse<ContainerRegisterData> | null>>;
}

class MockIntersectionObserver {
  observe = jest.fn();
  disconnect = jest.fn();

  constructor(
    private callback: IntersectionObserverCallback,
    private options?: IntersectionObserverInit
  ) {}
}

Object.defineProperty(globalThis, "IntersectionObserver", {
  writable: true,
  configurable: true,
  value: MockIntersectionObserver
});

class IOStub {
  private cb: (entries: IntersectionObserverEntry[]) => void;
  observe = jest.fn();
  disconnect = jest.fn();

  constructor(cb: IntersectionObserverCallback, _opts?: IntersectionObserverInit) {
    void _opts;
    this.cb = (entries: IntersectionObserverEntry[]) => cb(entries, this as unknown as IntersectionObserver);
  }

  trigger(entries: IntersectionObserverEntry[]) {
    this.cb(entries);
  }
}

const lastIOInstances: IOStub[] = [];
Object.defineProperty(globalThis, "IntersectionObserver", {
  configurable: true,
  writable: true,
  value: class extends IOStub {
    constructor(cb: IntersectionObserverCallback, opts?: IntersectionObserverInit) {
      super(cb, opts);
      lastIOInstances.push(this);
    }
  }
});

const dialogOpen = jest.fn(() => ({ afterClosed: () => of(null) }));
const dialogCloseAll = jest.fn();
const matDialogMock = { open: dialogOpen, closeAll: dialogCloseAll };

describe("ContainerCreateComponent", () => {
  let fixture: ComponentFixture<ContainerCreateComponent>;
  let component: ContainerCreateComponent;

  let containerServiceMock: MockContainerService;
  let userService: MockUserService;
  let authService: MockAuthService;
  let notificationService: MockNotificationService;
  let routerMock: MockRouter;
  let httpClientMock: { get: jest.Mock };
  let dialogServiceMock: MockDialogService;
  let pendingChangesService: MockPendingChangesService;

  let contentService: MockContentService;

  beforeEach(async () => {
    jest.clearAllMocks();
    httpClientMock = {
      get: jest.fn().mockReturnValue(of(""))
    };
    class DummyVersioningService {}
    await TestBed.configureTestingModule({
      imports: [ContainerCreateComponent],
      providers: [
        provideHttpClient(),
        { provide: MatDialog, useValue: matDialogMock },
        { provide: NotificationService, useClass: MockNotificationService },
        { provide: Router, useClass: MockRouter },
        { provide: AuthService, useClass: MockAuthService },
        { provide: ContainerService, useClass: MockContainerService },
        { provide: ContentService, useClass: MockContentService },
        { provide: RealmService, useClass: MockRealmService },
        { provide: TokenService, useClass: MockTokenService },
        { provide: UserService, useClass: MockUserService },
        { provide: HttpClient, useValue: httpClientMock },
        { provide: VersioningService, useClass: DummyVersioningService },
        { provide: DialogService, useClass: MockDialogService },
        { provide: PendingChangesService, useClass: MockPendingChangesService },
        { provide: ContainerTemplateService, useClass: MockContainerTemplateService },
        MockLocalService
      ]
    }).compileComponents();

    fixture = TestBed.createComponent(ContainerCreateComponent);
    component = fixture.componentInstance;

    containerServiceMock = TestBed.inject(ContainerService) as unknown as MockContainerService;
    userService = TestBed.inject(UserService) as unknown as MockUserService;
    authService = TestBed.inject(AuthService) as unknown as MockAuthService;
    authService.actionAllowed.mockReturnValue(true);
    notificationService = TestBed.inject(NotificationService) as unknown as MockNotificationService;
    routerMock = TestBed.inject(Router) as unknown as MockRouter;
    (routerMock.navigateByUrl as jest.Mock).mockResolvedValue(true);
    contentService = TestBed.inject(ContentService) as unknown as MockContentService;
    dialogServiceMock = TestBed.inject(DialogService) as unknown as MockDialogService;
    pendingChangesService = TestBed.inject(PendingChangesService) as unknown as MockPendingChangesService;

    jest
      .spyOn(containerServiceMock, "createContainer")
      .mockReturnValue(of({ result: { value: { container_serial: "C-001" } } } as PiResponse<ContainerCreateResult>));
    jest.spyOn(containerServiceMock, "pollContainerRolloutState").mockReturnValue(
      of({
        result: { value: { containers: [{ info: { registration_state: "client_wait" } }] } }
      } as unknown as PiResponse<ContainerDetailData>)
    );

    fixture.detectChanges();
  });

  it("creates", () => {
    expect(component).toBeTruthy();
  });

  it("creates self service", () => {
    const selfFixture = TestBed.createComponent(ContainerCreateSelfServiceComponent);
    expect(selfFixture.componentInstance).toBeTruthy();
  });

  it("creates wizard", () => {
    const wizardFixture = TestBed.createComponent(ContainerCreateWizardComponent);
    expect(wizardFixture.componentInstance).toBeTruthy();
  });

  it.each([
    ["admin", () => fixture],
    ["self-service", () => TestBed.createComponent(ContainerCreateSelfServiceComponent)]
  ])("names the container type select by its visible label (%s)", (_, createFixture) => {
    const typeFixture = createFixture();
    typeFixture.detectChanges();
    const select: HTMLElement = typeFixture.nativeElement.querySelector(".type-select mat-select");
    const labelId = select.getAttribute("aria-labelledby")?.split(" ")[0] ?? "";
    const label = typeFixture.nativeElement.querySelector(".type-select label");

    expect(label?.textContent?.trim()).toBe("Container Type");
    expect(label?.id).toBe(labelId);
  });

  it.each([
    ["admin", () => fixture, true],
    ["self-service", () => TestBed.createComponent(ContainerCreateSelfServiceComponent), false]
  ])("shows the user assignment with container_assign_user only to an admin (%s)", (_, createFixture, shown) => {
    const assignFixture = createFixture();
    assignFixture.detectChanges();

    expect(assignFixture.nativeElement.querySelector("app-user-assignment") !== null).toBe(shown);
  });

  it("non-QR create: opens the container details", () => {
    containerServiceMock.selectedContainerType.set({ containerType: "generic", description: "", token_types: [] });

    const regSpy = jest.spyOn(component as unknown as ComponentPrivates, "registerContainer");

    component.createContainer();

    expect(containerServiceMock.createContainer).toHaveBeenCalledWith(
      expect.objectContaining({
        type: "generic",
        description: "",
        user: userService.selectionUsernameFilter()
      })
    );
    expect(regSpy).not.toHaveBeenCalled();
    expect(routerMock.navigate).toHaveBeenCalledWith([ROUTE_PATHS.CONTAINERS_DETAILS, "C-001"]);
  });

  it("createContainer: forces empty user and still sets realm when onlyAddToRealm is enabled", () => {
    containerServiceMock.selectedContainerType.set({ containerType: "generic", description: "", token_types: [] });
    component.userAssignmentComponent.userFilter.set("someuser");
    component.userAssignmentComponent.onlyAddToRealm.set(true);

    component.createContainer();

    expect(containerServiceMock.createContainer).toHaveBeenCalledWith(
      expect.objectContaining({
        type: "generic",
        user: "",
        realm: userService.selectedUserRealm()
      })
    );
  });

  describe("buildEnrollmentParameters", () => {
    const buildFor = (tokenType: TokenTypeKey, serial: string, templateTokens: TokenEnrollmentPayload[]) =>
      (component as unknown as ComponentPrivates).buildEnrollmentParameters(tokenType, serial, templateTokens);

    it("takes the token options from the template and targets the enrolled serial", () => {
      const templateTokens = [{ type: "hotp", hashlib: "sha256", otplen: 8 }] as TokenEnrollmentPayload[];

      const parameters = buildFor("hotp", "OATH0001", templateTokens);

      expect(parameters.data).toEqual(
        expect.objectContaining({
          type: "hotp",
          serial: "OATH0001",
          hashAlgorithm: "sha256",
          otpLength: 8
        })
      );
      expect(parameters.mapper).toBe(getTokenApiPayloadMapper("hotp"));
    });

    it("always asks the server for a new secret so the regenerated QR code really changes", () => {
      const templateTokens = [{ type: "hotp" }] as TokenEnrollmentPayload[];

      const parameters = buildFor("hotp", "OATH0001", templateTokens);

      expect(parameters.data["generateOnServer"]).toBe(true);
      expect(parameters.mapper.toApiPayload(parameters.data)).toEqual(
        expect.objectContaining({ serial: "OATH0001", genkey: 1 })
      );
    });

    it("consumes one template entry per token so tokens of the same type keep their own options", () => {
      const templateTokens = [
        { type: "hotp", otplen: 6 },
        { type: "hotp", otplen: 8 }
      ] as TokenEnrollmentPayload[];

      const first = buildFor("hotp", "OATH0001", templateTokens);
      const second = buildFor("hotp", "OATH0002", templateTokens);

      expect(first.data["otpLength"]).toBe(6);
      expect(second.data["otpLength"]).toBe(8);
      expect(templateTokens).toEqual([]);
    });

    it("falls back to the bare token type when the template holds no matching entry", () => {
      const parameters = buildFor("paper", "PPR0001", []);

      expect(parameters.data).toEqual(expect.objectContaining({ type: "paper", serial: "PPR0001" }));
      expect(parameters.mapper).toBe(getTokenApiPayloadMapper("paper"));
    });
  });

  it("hands the enrollment parameters of every enrolled token to the tokens-enrolled dialog", () => {
    containerServiceMock.selectedContainerType.set({ containerType: "generic", description: "", token_types: [] });
    component.selectedTemplate.set({
      container_type: "generic",
      default: false,
      name: "two-factor",
      template_options: { tokens: [{ type: "hotp", hashlib: "sha256" }] as TokenEnrollmentPayload[] }
    });
    (containerServiceMock.createContainer as jest.Mock).mockReturnValueOnce(
      of({
        result: {
          value: {
            container_serial: "C-001",
            tokens: { OATH0001: { type: "hotp", serial: "OATH0001", googleurl: { img: "img", value: "url" } } }
          }
        }
      } as unknown as PiResponse<ContainerCreateResult>)
    );

    component.createContainer();

    const dialogData = dialogServiceMock.openDialog.mock.calls.at(-1)?.[0].data as ContainerTokensEnrolledDialogData;
    expect(dialogData.enrolledTokens).toHaveLength(1);
    expect(dialogData.enrolledTokens[0].enrollmentParameters.data).toEqual(
      expect.objectContaining({ type: "hotp", serial: "OATH0001", hashAlgorithm: "sha256", generateOnServer: true })
    );
  });

  it("sends the name and the content of a selected template that holds a single token", () => {
    containerServiceMock.selectedContainerType.set({ containerType: "generic", description: "", token_types: [] });
    const template = {
      container_type: "generic",
      default: false,
      name: "single-token",
      template_options: { tokens: [{ type: "hotp" }] as TokenEnrollmentPayload[] }
    };
    component.selectedTemplate.set(template);

    component.createContainer();

    expect(containerServiceMock.createContainer).toHaveBeenCalledWith(
      expect.objectContaining({ type: "generic", name: "single-token", template })
    );
  });

  it("shows snack if createContainer returns no serial", () => {
    containerServiceMock.selectedContainerType.set({ containerType: "generic", description: "", token_types: [] });
    (containerServiceMock.createContainer as jest.Mock).mockReturnValueOnce(
      of({ result: { value: {} } } as unknown as PiResponse<ContainerCreateResult>)
    );

    component.createContainer();

    expect(notificationService.error).toHaveBeenCalledWith("Container creation failed. No container serial returned.");
    expect(routerMock.navigate).not.toHaveBeenCalled();
  });

  describe("tokens the template did not create", () => {
    const notCreated = [
      { type: "hotp", error: "Policy hotp_blocked forbids it", serial: "OATH0009" },
      { type: "totp", error: "Maximum number of tokens reached" }
    ];
    // At least one token was created, so the template only partly failed.
    const createdTokens = { OATH0001: { type: "daypassword", googleurl: { img: "", value: "", description: "" } } };

    const respondWith = (value: Partial<ContainerCreateResult>) =>
      (containerServiceMock.createContainer as jest.Mock).mockReturnValueOnce(
        of({
          result: { value: { container_serial: "C-001", ...value } }
        } as unknown as PiResponse<ContainerCreateResult>)
      );

    it("passes the tokens not created to the container created dialog on the QR path", () => {
      containerServiceMock.selectedContainerType.set({ containerType: "smartphone", description: "", token_types: [] });
      respondWith({ tokens: createdTokens as never, tokens_not_created: notCreated });
      fixture.detectChanges();

      component.createContainer();

      const data = dialogServiceMock.openDialog.mock.calls[0][0].data as () => { tokensNotCreated?: unknown };
      expect(data().tokensNotCreated).toEqual(notCreated);
    });

    it("passes the tokens not created to the tokens enrolled dialog when some tokens were created", () => {
      containerServiceMock.selectedContainerType.set({ containerType: "generic", description: "", token_types: [] });
      respondWith({ tokens: createdTokens as never, tokens_not_created: notCreated });
      const openSpy = jest.spyOn(
        component as unknown as { openTokensEnrolledDialog: (d: ContainerTokensEnrolledDialogData) => void },
        "openTokensEnrolledDialog"
      );

      component.createContainer();

      expect(openSpy).toHaveBeenCalledWith(expect.objectContaining({ tokensNotCreated: notCreated }));
    });

    it.each([[undefined], [{}]])(
      "shows one error toast with every type and error and opens the container details when all failed (tokens is %j)",
      (tokens) => {
        containerServiceMock.selectedContainerType.set({ containerType: "generic", description: "", token_types: [] });
        respondWith({ tokens: tokens as never, tokens_not_created: notCreated });

        component.createContainer();

        expect(notificationService.error).toHaveBeenCalledTimes(1);
        expect(notificationService.warning).not.toHaveBeenCalled();
        const text = (notificationService.error as jest.Mock).mock.calls[0][0] as string;
        for (const entry of notCreated) {
          expect(text).toContain(entry.type);
          expect(text).toContain(entry.error);
        }
        expect(dialogServiceMock.openDialog).not.toHaveBeenCalled();
        expect(routerMock.navigate).toHaveBeenCalledWith([ROUTE_PATHS.CONTAINERS_DETAILS, "C-001"]);
      }
    );

    it("flags the QR dialog data when every token failed", () => {
      containerServiceMock.selectedContainerType.set({ containerType: "smartphone", description: "", token_types: [] });
      respondWith({ tokens_not_created: notCreated });
      fixture.detectChanges();

      component.createContainer();

      const data = dialogServiceMock.openDialog.mock.calls[0][0].data as () => {
        tokensNotCreated?: unknown;
        allTokensFailed?: boolean;
      };
      expect(data().tokensNotCreated).toEqual(notCreated);
      expect(data().allTokensFailed).toBe(true);
    });

    it("lists the failed tokens only in the tokens enrolled dialog, without a toast, when some were created", () => {
      containerServiceMock.selectedContainerType.set({ containerType: "generic", description: "", token_types: [] });
      respondWith({ tokens: createdTokens as never, tokens_not_created: notCreated });

      component.createContainer();

      expect(dialogServiceMock.openDialog).toHaveBeenCalledTimes(1);
      const dialogData = dialogServiceMock.openDialog.mock.calls[0][0].data as ContainerTokensEnrolledDialogData;
      expect(dialogData.tokensNotCreated).toEqual(notCreated);
      expect(notificationService.warning).not.toHaveBeenCalled();
      expect(notificationService.error).not.toHaveBeenCalled();
      expect(routerMock.navigate).not.toHaveBeenCalled();
    });

    it.each([
      ["some tokens were created", createdTokens],
      ["every token failed", undefined]
    ])(
      "registers the container and lists the failed tokens only in the created dialog, no toast, on the QR path (%s)",
      (_case, tokens) => {
        containerServiceMock.selectedContainerType.set({
          containerType: "smartphone",
          description: "",
          token_types: []
        });
        respondWith({ tokens: tokens as never, tokens_not_created: notCreated });
        fixture.detectChanges();
        const regSpy = jest.spyOn(component as unknown as ComponentPrivates, "registerContainer");

        component.createContainer();

        expect(regSpy).toHaveBeenCalledWith("C-001");
        const data = dialogServiceMock.openDialog.mock.calls[0][0].data as () => { tokensNotCreated?: unknown };
        expect(data().tokensNotCreated).toEqual(notCreated);
        expect(notificationService.warning).not.toHaveBeenCalled();
        expect(notificationService.error).not.toHaveBeenCalled();
      }
    );

    it.each([[undefined], [[]]])("does not warn when tokens_not_created is %j", (value) => {
      containerServiceMock.selectedContainerType.set({ containerType: "generic", description: "", token_types: [] });
      (containerServiceMock.createContainer as jest.Mock).mockReturnValueOnce(
        of({
          result: { value: { container_serial: "C-001", tokens_not_created: value } }
        } as unknown as PiResponse<ContainerCreateResult>)
      );

      component.createContainer();

      expect(notificationService.warning).not.toHaveBeenCalled();
      expect(routerMock.navigate).toHaveBeenCalledWith([ROUTE_PATHS.CONTAINERS_DETAILS, "C-001"]);
    });
  });

  it("QR path (smartphone): calls registerContainer", async () => {
    containerServiceMock.selectedContainerType.set({ containerType: "smartphone", description: "", token_types: [] });

    fixture.detectChanges();

    const regSpy = jest.spyOn(component as unknown as ComponentPrivates, "registerContainer");
    component.createContainer();

    expect(containerServiceMock.createContainer).toHaveBeenCalled();
    expect(regSpy).toHaveBeenCalledWith("C-001");
  });

  it("creates a smartphone without registering it when the register right is missing", () => {
    authService.actionAllowed.mockImplementation((action: string) => action !== "container_register");
    containerServiceMock.selectedContainerType.set({ containerType: "smartphone", description: "", token_types: [] });
    fixture.detectChanges();
    const regSpy = jest.spyOn(component as unknown as ComponentPrivates, "registerContainer");

    component.createContainer();

    expect(component.generateQRCode()).toBe(false);
    expect(containerServiceMock.createContainer).toHaveBeenCalledWith(expect.objectContaining({ type: "smartphone" }));
    expect(regSpy).not.toHaveBeenCalled();
    expect(routerMock.navigate).toHaveBeenCalledWith([ROUTE_PATHS.CONTAINERS_DETAILS, "C-001"]);
  });

  it("registerContainer: sets containerSerial signal before opening dialog", () => {
    let serialAtDialogOpen = "";
    jest.spyOn(component as unknown as ComponentPrivates, "openRegistrationDialog").mockImplementation(() => {
      serialAtDialogOpen = containerServiceMock.containerSerial();
    });

    (component as unknown as ComponentPrivates).registerContainer("C-SET-SERIAL");

    expect(serialAtDialogOpen).toBe("C-SET-SERIAL");
  });

  it("registerContainer: stores response, opens dialog, and starts polling", () => {
    const pollSpy = jest.spyOn(containerServiceMock, "startPolling");
    const openDialogSpy = jest.spyOn(dialogServiceMock, "openDialog");

    (component as unknown as ComponentPrivates).registerContainer("C-001");
    fixture.detectChanges();

    expect(containerServiceMock.registerContainer).toHaveBeenCalledWith({
      container_serial: "C-001",
      passphrase_user: false,
      passphrase_response: "",
      passphrase_prompt: ""
    });
    expect(openDialogSpy).toHaveBeenCalled();
    expect(pollSpy).toHaveBeenCalledWith("C-001");
  });

  it("reopenEnrollmentDialog opens dialog and polls again", () => {
    (component as unknown as ComponentPrivates).registerResponse.set({
      result: { value: {} }
    } as unknown as PiResponse<ContainerRegisterData>);
    containerServiceMock.containerSerial.set("CONT-42");

    const openDialogSpy = jest.spyOn(dialogServiceMock, "openDialog");
    const pollSpy = jest.spyOn(containerServiceMock, "startPolling");

    component.reopenEnrollmentDialog();
    fixture.detectChanges();

    expect(openDialogSpy).toHaveBeenCalled();
    expect(pollSpy).toHaveBeenCalledWith("CONT-42");
  });

  it("closing enrollment dialog manually stops polling", () => {
    const stopPollingSpy = jest.spyOn(containerServiceMock, "stopPolling");

    (component as unknown as ComponentPrivates).registerContainer("C-001");
    fixture.detectChanges();

    const dialogRef = dialogServiceMock.openDialog.mock.results[0].value;
    dialogRef.close();

    expect(stopPollingSpy).toHaveBeenCalled();
  });

  it("pollContainerRolloutState: closes dialog and opens completed dialog when state === 'registered'", () => {
    const closeAllSpy = jest.spyOn(dialogServiceMock, "closeAllDialogs");
    const openDialogSpy = jest.spyOn(dialogServiceMock, "openDialog");

    containerServiceMock.containerDetail.set({
      serial: "CONT-OK",
      type: "smartphone",
      info: { registration_state: "registered" },
      users: [],
      tokens: [],
      realms: [],
      states: [],
      select: ""
    } as unknown as ContainerDetailData);

    fixture.detectChanges();

    expect(closeAllSpy).toHaveBeenCalled();
    expect(openDialogSpy).toHaveBeenCalled();

    expect(openDialogSpy).toHaveBeenCalledWith(
      expect.objectContaining({
        component: ContainerRegistrationCompletedDialogComponent,
        data: { containerSerial: "CONT-OK" }
      })
    );
  });

  it("pollContainerRolloutState: keeps dialog open when state == 'client_wait'", () => {
    const dialog = TestBed.inject(MatDialog);
    const closeSpy = jest.spyOn(dialog, "closeAll");
    const openSpy = jest.spyOn(dialog, "open");

    containerServiceMock.containerDetail.set({
      serial: "CONT-WAIT",
      type: "smartphone",
      info: { registration_state: "client_wait" },
      users: [],
      tokens: [],
      realms: [],
      states: [],
      select: ""
    } as unknown as ContainerDetailData);

    fixture.detectChanges();
    TestBed.tick();

    expect(closeSpy).not.toHaveBeenCalled();
    expect(openSpy).not.toHaveBeenCalled();
  });

  it("smartphone without registration wizard policy does not open registration completed dialog", () => {
    TestBed.createComponent(ContainerCreateWizardComponent).destroy();
    TestBed.createComponent(ContainerCreateSelfServiceComponent).destroy();
    authService.authData.set({
      ...authService.authData()!,
      container_wizard: { ...authService.authData()!.container_wizard, registration: false }
    });

    const dialog = TestBed.inject(MatDialog);
    const registerSpy = jest.spyOn(dialog, "open");
    const stopPollingSpy = jest.spyOn(containerServiceMock, "stopPolling");

    jest.spyOn(containerServiceMock.containerDetailsResource, "value").mockReturnValue({
      result: { value: { containers: [{ type: "smartphone", info: { registration_state: "registered" } }] } }
    } as unknown as ReturnType<typeof containerServiceMock.containerDetailsResource.value>);

    containerServiceMock.containerSerial.set("CONT-NO-REG");

    fixture.detectChanges();
    TestBed.tick();

    expect(stopPollingSpy).toHaveBeenCalled();
    expect(registerSpy).not.toHaveBeenCalled();
  });

  it("smartphone with registration wizard policy but no register right skips the registration completed dialog", () => {
    TestBed.createComponent(ContainerCreateWizardComponent).destroy();
    TestBed.createComponent(ContainerCreateSelfServiceComponent).destroy();
    authService.authData.set({
      ...authService.authData()!,
      container_wizard: { ...authService.authData()!.container_wizard, registration: true }
    });
    authService.actionAllowed.mockImplementation((action: string) => action !== "container_register");

    const dialog = TestBed.inject(MatDialog);
    const registerSpy = jest.spyOn(dialog, "open");
    const stopPollingSpy = jest.spyOn(containerServiceMock, "stopPolling");

    jest.spyOn(containerServiceMock.containerDetailsResource, "value").mockReturnValue({
      result: { value: { containers: [{ type: "smartphone", info: { registration_state: "registered" } }] } }
    } as unknown as ReturnType<typeof containerServiceMock.containerDetailsResource.value>);

    containerServiceMock.containerSerial.set("CONT-NO-RIGHT");

    fixture.detectChanges();
    TestBed.tick();

    expect(stopPollingSpy).toHaveBeenCalled();
    expect(registerSpy).not.toHaveBeenCalled();
  });

  describe("stale registration validity", () => {
    const createButton = () =>
      fixture.nativeElement.querySelector(".enroll-button-container button.action-button-primary") as HTMLButtonElement;
    const settle = async () => {
      fixture.detectChanges();
      await fixture.whenStable();
      fixture.detectChanges();
    };

    it("enables Create again after switching from an invalid smartphone registration to another type", async () => {
      containerServiceMock.selectedContainerType.set({ containerType: "smartphone", description: "", token_types: [] });
      await settle();
      const config = fixture.debugElement.query(By.directive(ContainerRegistrationConfigComponent));
      expect(config).not.toBeNull();
      expect(component.generateQRCode()).toBe(true);
      const prompt = config.nativeElement.querySelector("textarea") as HTMLTextAreaElement;
      prompt.value = "Enter passphrase";
      prompt.dispatchEvent(new Event("input"));
      await settle();
      expect(component.form().valid()).toBe(false);
      expect(createButton().disabled).toBe(false);

      containerServiceMock.selectedContainerType.set({ containerType: "generic", description: "", token_types: [] });
      await settle();

      expect(fixture.debugElement.query(By.directive(ContainerRegistrationConfigComponent))).toBeNull();
      expect(component.model().registration.prompt).toBe("");
      expect(component.form().valid()).toBe(true);
      expect(createButton().disabled).toBe(false);
    });

    it("keeps Create enabled for an invalid registration while no QR code is generated", async () => {
      containerServiceMock.selectedContainerType.set({ containerType: "smartphone", description: "", token_types: [] });
      await settle();
      component.generateQRCode.set(false);
      component.model.update((model) => ({ ...model, registration: { ...model.registration, prompt: "Prompt" } }));
      await settle();

      expect(component.form().valid()).toBe(true);
      expect(createButton().disabled).toBe(false);
    });

    it("keeps Create enabled but marks an invalid registration as blocking while a QR code is generated", async () => {
      containerServiceMock.selectedContainerType.set({ containerType: "smartphone", description: "", token_types: [] });
      await settle();
      component.model.update((model) => ({ ...model, registration: { ...model.registration, prompt: "Prompt" } }));
      await settle();

      expect(component.form().valid()).toBe(false);
      expect(createButton().disabled).toBe(false);
    });
  });

  describe("revealing an invalid registration", () => {
    it("keeps Create enabled with an invalid registration and focuses the first invalid field on click", async () => {
      const createButton = () =>
        fixture.nativeElement.querySelector(
          ".enroll-button-container button.action-button-primary"
        ) as HTMLButtonElement;
      const settle = async () => {
        fixture.detectChanges();
        await fixture.whenStable();
        fixture.detectChanges();
      };
      containerServiceMock.selectedContainerType.set({ containerType: "smartphone", description: "", token_types: [] });
      await settle();
      component.model.update((model) => ({
        ...model,
        registration: { ...model.registration, prompt: "Prompt", response: "one", repeat: "two" }
      }));
      await settle();
      const createSpy = jest.spyOn(containerServiceMock, "createContainer");
      expect(component.form().valid()).toBe(false);
      expect(createButton().disabled).toBe(false);

      createButton().click();
      await settle();
      await fixture.whenStable();

      const repeat = fixture.debugElement
        .query(By.directive(ContainerRegistrationConfigComponent))
        .nativeElement.querySelectorAll("input:not([type=checkbox])")[1] as HTMLInputElement;
      expect(createSpy).not.toHaveBeenCalled();
      expect(document.activeElement).toBe(repeat);
    });
  });

  describe("create options", () => {
    const typeDescription = async (text: string) => {
      const textarea = fixture.nativeElement.querySelector("textarea") as HTMLTextAreaElement;
      textarea.value = text;
      textarea.dispatchEvent(new Event("input"));
      fixture.detectChanges();
      await fixture.whenStable();
    };

    it("takes the typed description into the created container", async () => {
      containerServiceMock.selectedContainerType.set({ containerType: "generic", description: "", token_types: [] });
      fixture.detectChanges();
      await typeDescription("typed description");

      component.createContainer();

      expect(containerServiceMock.createContainer).toHaveBeenCalledWith(
        expect.objectContaining({ description: "typed description" })
      );
    });

    it("limits the description to the maximum description length of the token service", () => {
      component.model.update((model) => ({ ...model, description: "x".repeat(81) }));
      expect(
        component.form
          .description()
          .errors()
          .map((error) => error.kind)
      ).toEqual(["maxLength"]);
      expect(component.form().valid()).toBe(false);
      component.model.update((model) => ({ ...model, description: "x".repeat(80) }));
      expect(component.form().valid()).toBe(true);
    });

    it("clears the entered options and the dirty state when the container type changes", async () => {
      containerServiceMock.selectedContainerType.set({ containerType: "smartphone", description: "", token_types: [] });
      fixture.detectChanges();
      await typeDescription("typed description");
      component.model.update((model) => ({
        ...model,
        registration: { prompt: "Prompt", response: "a", repeat: "a", store: false }
      }));
      expect(component.form().dirty()).toBe(true);

      containerServiceMock.selectedContainerType.set({ containerType: "generic", description: "", token_types: [] });
      fixture.detectChanges();
      await fixture.whenStable();

      expect(component.model()).toEqual({
        description: "",
        registration: { prompt: "", response: "", repeat: "", store: false }
      });
      expect(component.form().dirty()).toBe(false);
    });

    it("does not create a container and touches the fields while the form is invalid", () => {
      containerServiceMock.selectedContainerType.set({ containerType: "generic", description: "", token_types: [] });
      component.model.update((model) => ({ ...model, description: "x".repeat(81) }));

      component.createContainer();

      expect(containerServiceMock.createContainer).not.toHaveBeenCalled();
      expect(component.form.description().touched()).toBe(true);
    });

    it("does not create a container while the user assignment is invalid", () => {
      containerServiceMock.selectedContainerType.set({ containerType: "generic", description: "", token_types: [] });
      fixture.detectChanges();
      Object.defineProperty(component.userAssignmentComponent, "valid", { value: () => false });

      component.createContainer();

      expect(containerServiceMock.createContainer).not.toHaveBeenCalled();
    });

    it("allows the user store passphrase once a user is selected", async () => {
      containerServiceMock.selectedContainerType.set({ containerType: "smartphone", description: "", token_types: [] });
      userService.selectionUsernameFilter.set("");
      fixture.detectChanges();
      expect(component.form.registration.store().disabled()).toBe(true);

      userService.selectionUsernameFilter.set("testuser");
      expect(component.form.registration.store().disabled()).toBe(false);
    });

    it("registers with the passphrase settings of the form", () => {
      containerServiceMock.selectedContainerType.set({ containerType: "smartphone", description: "", token_types: [] });
      fixture.detectChanges();
      component.model.update((model) => ({
        ...model,
        registration: { prompt: "Prompt", response: "secret", repeat: "secret", store: false }
      }));

      component.createContainer();

      expect(containerServiceMock.registerContainer).toHaveBeenCalledWith({
        container_serial: "C-001",
        passphrase_user: false,
        passphrase_response: "secret",
        passphrase_prompt: "Prompt"
      });
    });

    it("registers with the user store passphrase", () => {
      containerServiceMock.selectedContainerType.set({ containerType: "smartphone", description: "", token_types: [] });
      fixture.detectChanges();
      component.model.update((model) => ({
        ...model,
        registration: { prompt: "Prompt", response: "", repeat: "", store: true }
      }));

      component.createContainer();

      expect(containerServiceMock.registerContainer).toHaveBeenCalledWith({
        container_serial: "C-001",
        passphrase_user: true,
        passphrase_response: "",
        passphrase_prompt: "Prompt"
      });
    });
  });

  describe("registerHasChanges", () => {
    let hasChangesFn: () => boolean;

    beforeEach(() => {
      hasChangesFn = (pendingChangesService.registerHasChanges as jest.Mock).mock.calls[0][0] as () => boolean;
    });

    it("returns false when all fields are empty", () => {
      expect(hasChangesFn()).toBe(false);
    });

    it("returns true when the description is typed", () => {
      const textarea = fixture.nativeElement.querySelector("textarea") as HTMLTextAreaElement;
      textarea.value = "my description";
      textarea.dispatchEvent(new Event("input"));
      expect(hasChangesFn()).toBe(true);
    });

    it("returns false when the description is only set in the model", () => {
      component.model.update((model) => ({ ...model, description: "my description" }));
      expect(hasChangesFn()).toBe(false);
    });

    it("returns true when a template is selected", () => {
      component.selectedTemplate.set({
        name: "my-template",
        container_type: "generic",
        default: false,
        template_options: { tokens: [] }
      } as ContainerTemplate);
      expect(hasChangesFn()).toBe(true);
    });

    it("returns true when a user is selected", () => {
      userService.selectionUsernameFilter.set("testuser");
      expect(hasChangesFn()).toBe(true);
    });
  });

  describe("registerSave / registerValidChanges", () => {
    it("registers validChanges and save callbacks in ngOnInit", () => {
      expect(pendingChangesService.registerValidChanges).toHaveBeenCalled();
      expect(pendingChangesService.registerSave).toHaveBeenCalled();
    });

    it("validChanges reflects the validity of the form", () => {
      const fn = (pendingChangesService.registerValidChanges as jest.Mock).mock.calls[0][0] as () => boolean;
      expect(fn()).toBe(true);
      component.model.update((model) => ({ ...model, description: "x".repeat(81) }));
      expect(fn()).toBe(false);
    });

    it("save returns false when container type is not selected", async () => {
      containerServiceMock.selectedContainerType.set(undefined);
      const fn = (pendingChangesService.registerSave as jest.Mock).mock.calls[0][0] as () => Promise<boolean>;
      const result = await fn();
      expect(result).toBe(false);
      expect(containerServiceMock.createContainer).not.toHaveBeenCalled();
    });

    it("save returns false when the form is invalid", async () => {
      containerServiceMock.selectedContainerType.set({ containerType: "generic", description: "", token_types: [] });
      component.model.update((model) => ({ ...model, description: "x".repeat(81) }));
      const fn = (pendingChangesService.registerSave as jest.Mock).mock.calls[0][0] as () => Promise<boolean>;
      const result = await fn();
      expect(result).toBe(false);
      expect(containerServiceMock.createContainer).not.toHaveBeenCalled();
    });

    it("save creates container and returns true on success", async () => {
      containerServiceMock.selectedContainerType.set({ containerType: "generic", description: "", token_types: [] });
      component.model.update((model) => ({ ...model, description: "desc" }));
      const fn = (pendingChangesService.registerSave as jest.Mock).mock.calls[0][0] as () => Promise<boolean>;
      const result = await fn();
      expect(result).toBe(true);
      expect(containerServiceMock.createContainer).toHaveBeenCalledWith(
        expect.objectContaining({ description: "desc" })
      );
    });

    it("save forces empty user when onlyAddToRealm is enabled", async () => {
      containerServiceMock.selectedContainerType.set({ containerType: "generic", description: "", token_types: [] });
      component.userAssignmentComponent.userFilter.set("someuser");
      component.userAssignmentComponent.onlyAddToRealm.set(true);

      const fn = (pendingChangesService.registerSave as jest.Mock).mock.calls[0][0] as () => Promise<boolean>;
      const result = await fn();

      expect(result).toBe(true);
      expect(containerServiceMock.createContainer).toHaveBeenCalledWith(
        expect.objectContaining({
          user: "",
          realm: userService.selectedUserRealm()
        })
      );
    });

    it("save returns false when createContainer throws", async () => {
      containerServiceMock.selectedContainerType.set({ containerType: "generic", description: "", token_types: [] });
      (containerServiceMock.createContainer as jest.Mock).mockReturnValueOnce(throwError(() => new Error("fail")));
      const fn = (pendingChangesService.registerSave as jest.Mock).mock.calls[0][0] as () => Promise<boolean>;
      const result = await fn();
      expect(result).toBe(false);
    });
  });

  describe("ngOnDestroy", () => {
    it("clears pending-changes registrations on destroy", () => {
      component.ngOnDestroy();
      expect(pendingChangesService.clearAllRegistrations).toHaveBeenCalled();
    });
  });

  describe("wizard", () => {
    let wizardFixture: ComponentFixture<ContainerCreateWizardComponent>;
    let wizardComponent: ContainerCreateWizardComponent;

    beforeEach(() => {
      wizardFixture = TestBed.createComponent(ContainerCreateWizardComponent);
      wizardComponent = wizardFixture.componentInstance;
    });

    it("resets the description and passphrase entries but keeps the user store flag on a type change", async () => {
      containerServiceMock.selectedContainerType.set({ containerType: "generic", description: "", token_types: [] });
      wizardFixture.detectChanges();
      wizardComponent.model.set({
        description: "desc",
        registration: { prompt: "Prompt", response: "a", repeat: "a", store: true }
      });

      containerServiceMock.selectedContainerType.set({ containerType: "smartphone", description: "", token_types: [] });
      wizardFixture.detectChanges();
      await wizardFixture.whenStable();

      expect(wizardComponent.model()).toEqual({
        description: "",
        registration: { prompt: "", response: "", repeat: "", store: true }
      });
      expect(wizardComponent.form().dirty()).toBe(false);
    });

    it("show loaded templates if not empty", async () => {
      authService.authData.set({
        ...authService.authData()!,
        container_wizard: { enabled: true, type: "generic", registration: false, template: null }
      });
      httpClientMock.get.mockReturnValueOnce(of("Mock TOP HTML")).mockReturnValueOnce(of("Mock BOTTOM HTML"));
      wizardFixture = TestBed.createComponent(ContainerCreateWizardComponent);
      wizardFixture.detectChanges();
      expect(wizardFixture.nativeElement.textContent).toContain("Mock TOP HTML");
      expect(wizardFixture.nativeElement.textContent).toContain("Mock BOTTOM HTML");
      expect(wizardFixture.nativeElement.textContent).not.toContain("Create Generic Container");
    });

    it("show default content if customization templates are empty", async () => {
      containerServiceMock.selectedContainerType.set({ containerType: "generic", description: "", token_types: [] });
      authService.authData.set({
        ...authService.authData()!,
        container_wizard: { enabled: true, type: "generic", registration: false, template: null }
      });
      wizardFixture.detectChanges();
      expect(wizardFixture.nativeElement.textContent).toContain("Create Generic Container");
    });

    it("container wizard creates smartphone with template and registration", () => {
      authService.authData.set({
        ...authService.authData()!,
        container_wizard: {
          enabled: true,
          type: "smartphone",
          registration: true,
          template: "custom-template"
        }
      });

      contentService.routeUrl.set(ROUTE_PATHS.CONTAINERS_WIZARD);
      containerServiceMock.selectedContainerType.set({ containerType: "smartphone", description: "", token_types: [] });

      const createSpy = jest.spyOn(containerServiceMock, "createContainer");
      const registerSpy = jest.spyOn(containerServiceMock, "registerContainer");

      wizardComponent.createContainer();

      expect(createSpy).toHaveBeenCalledWith(
        expect.objectContaining({ description: "", type: "smartphone", user: "" })
      );
      expect(registerSpy).toHaveBeenCalled();
    });

    it("container wizard does not register smartphone if register right is missing", () => {
      authService.authData.set({
        ...authService.authData()!,
        container_wizard: {
          enabled: true,
          type: "smartphone",
          registration: true,
          template: "custom-template"
        }
      });
      authService.actionAllowed.mockImplementation((action: string) => action !== "container_register");

      contentService.routeUrl.set(ROUTE_PATHS.CONTAINERS_WIZARD);
      containerServiceMock.selectedContainerType.set({ containerType: "smartphone", description: "", token_types: [] });

      const createSpy = jest.spyOn(containerServiceMock, "createContainer");
      const registerSpy = jest.spyOn(containerServiceMock, "registerContainer");

      wizardComponent.createContainer();

      expect(createSpy).toHaveBeenCalled();
      expect(wizardComponent.generateQRCode()).toBe(false);
      expect(registerSpy).not.toHaveBeenCalled();
    });

    it("wizard registerContainer sets containerSerial before openRegistrationDialog is called", () => {
      let serialAtDialogOpen = "";
      jest.spyOn(wizardComponent as unknown as ComponentPrivates, "openRegistrationDialog").mockImplementation(() => {
        serialAtDialogOpen = containerServiceMock.containerSerial();
      });

      (wizardComponent as unknown as ComponentPrivates).registerContainer("W-SERIAL");

      expect(serialAtDialogOpen).toBe("W-SERIAL");
    });

    it("passes the failed tokens and the all-failed flag to the wizard registration dialog without a toast", () => {
      const notCreated = [
        { type: "hotp", error: "Policy hotp_blocked forbids it", serial: "OATH0009" },
        { type: "totp", error: "Maximum number of tokens reached" }
      ];
      containerServiceMock.selectedContainerType.set({ containerType: "smartphone", description: "", token_types: [] });
      (containerServiceMock.createContainer as jest.Mock).mockReturnValueOnce(
        of({
          result: { value: { container_serial: "C-001", tokens_not_created: notCreated } }
        } as unknown as PiResponse<ContainerCreateResult>)
      );
      wizardFixture.detectChanges();

      wizardComponent.createContainer();

      const data = dialogServiceMock.openDialog.mock.calls[0][0].data as () => {
        tokensNotCreated?: unknown;
        allTokensFailed?: boolean;
      };
      expect(data().tokensNotCreated).toEqual(notCreated);
      expect(data().allTokensFailed).toBe(true);
      expect(notificationService.error).not.toHaveBeenCalled();
      expect(notificationService.warning).not.toHaveBeenCalled();
    });

    it("container wizard creates generic container without template and without registration", () => {
      containerServiceMock.selectedContainerType.set({ containerType: "generic", description: "", token_types: [] });

      authService.authData.set({
        ...authService.authData()!,
        container_wizard: {
          enabled: true,
          type: "generic",
          registration: false,
          template: null
        }
      });
      contentService.routeUrl.set(ROUTE_PATHS.CONTAINERS_WIZARD);

      const createSpy = jest.spyOn(containerServiceMock, "createContainer");
      const registerSpy = jest.spyOn(containerServiceMock, "registerContainer");

      wizardComponent.createContainer();

      expect(createSpy).toHaveBeenCalledWith(
        expect.objectContaining({
          type: "generic"
        })
      );

      expect(wizardComponent.generateQRCode()).toBe(false);
      expect(registerSpy).not.toHaveBeenCalled();
    });

    it("container wizard opens create dialog for non-smartphone", () => {
      const openDialogSpy = jest.spyOn(dialogServiceMock, "openDialog");

      authService.authData.set({
        ...authService.authData()!,
        container_wizard: { enabled: true, type: "generic", registration: false, template: null }
      });

      jest
        .spyOn(containerServiceMock, "createContainer")
        .mockReturnValue(
          of({ result: { value: { container_serial: "CONT-GENERIC" } } } as PiResponse<ContainerCreateResult>)
        );

      containerServiceMock.selectedContainerType.set({ containerType: "generic", description: "", token_types: [] });
      wizardComponent.createContainer();
      wizardFixture.detectChanges();
      expect(openDialogSpy).toHaveBeenCalledWith(
        expect.objectContaining({
          component: ContainerCreatedDialogWizardComponent
        })
      );
    });

    it("smartphone without register policy in wizard opens create dialog", () => {
      authService.actionAllowed.mockImplementation((action: string) => action !== "container_register");
      authService.authData.set({
        ...authService.authData()!,
        container_wizard: { enabled: true, type: "smartphone", registration: false, template: null }
      });

      wizardFixture = TestBed.createComponent(ContainerCreateWizardComponent);
      wizardFixture.detectChanges();

      containerServiceMock.selectedContainerType.set({ containerType: "smartphone", description: "", token_types: [] });

      const openDialogSpy = jest.spyOn(dialogServiceMock, "openDialog");

      wizardFixture.componentInstance.createContainer();

      expect(openDialogSpy).toHaveBeenCalledWith(
        expect.objectContaining({ component: ContainerCreatedDialogWizardComponent })
      );
    });

    it("wizard opens ContainerRegistrationCompletedDialogWizardComponent when registration state is registered", () => {
      authService.authData.set({
        ...authService.authData()!,
        container_wizard: { enabled: true, type: "smartphone", registration: true, template: null }
      });

      wizardFixture = TestBed.createComponent(ContainerCreateWizardComponent);
      wizardFixture.detectChanges();

      const openDialogSpy = jest.spyOn(dialogServiceMock, "openDialog");

      containerServiceMock.containerDetail.set({
        serial: "CONT-WIZARD-DONE",
        type: "smartphone",
        info: { registration_state: "registered" },
        users: [],
        tokens: [],
        realms: [],
        states: [],
        select: ""
      } as unknown as ContainerDetailData);

      wizardFixture.detectChanges();
      expect(openDialogSpy).toHaveBeenCalledWith(
        expect.objectContaining({
          component: ContainerRegistrationCompletedDialogWizardComponent,
          data: { containerSerial: "CONT-WIZARD-DONE" }
        })
      );
    });

    describe("container wizard template", () => {
      const setWizard = (template: string | null, registration = false) =>
        authService.authData.set({
          ...authService.authData()!,
          container_wizard: { enabled: true, type: "generic", registration, template }
        });
      const sentData = () => (containerServiceMock.createContainer as jest.Mock).mock.calls.at(-1)[0];

      beforeEach(() => {
        containerServiceMock.selectedContainerType.set({ containerType: "generic", description: "", token_types: [] });
      });

      it("the wizard sends the template of container_wizard_template", () => {
        setWizard("wizard_template");
        TestBed.createComponent(ContainerCreateWizardComponent).componentInstance.createContainer();

        expect(sentData()).toEqual(expect.objectContaining({ type: "generic", template_name: "wizard_template" }));
        expect(sentData().template).toBeUndefined();
      });

      it("saving the wizard when leaving the page sends the template of container_wizard_template", async () => {
        setWizard("wizard_template");
        (pendingChangesService.registerSave as jest.Mock).mockClear();
        TestBed.createComponent(ContainerCreateWizardComponent).componentInstance.ngOnInit();
        const save = (pendingChangesService.registerSave as jest.Mock).mock.calls.at(-1)[0] as () => Promise<boolean>;

        await save();

        expect(sentData()).toEqual(expect.objectContaining({ type: "generic", template_name: "wizard_template" }));
        expect(sentData().template).toBeUndefined();
      });

      it("the wizard sends no template without container_wizard_template", () => {
        setWizard(null);
        TestBed.createComponent(ContainerCreateWizardComponent).componentInstance.createContainer();

        expect(sentData()).not.toHaveProperty("template_name");
      });

      it("the create page does not send the wizard template", () => {
        setWizard("wizard_template");
        component.createContainer();

        expect(sentData()).not.toHaveProperty("template_name");
      });

      it("the wizard waits for the registration of the container it registers", () => {
        setWizard(null, true);
        containerServiceMock.selectedContainerType.set({
          containerType: "smartphone",
          description: "",
          token_types: []
        });
        TestBed.createComponent(ContainerCreateWizardComponent).componentInstance.createContainer();

        expect(containerServiceMock.registerContainer).toHaveBeenCalled();
        expect(containerServiceMock.startPolling).toHaveBeenCalledWith("C-001");
      });
    });
  });
});
