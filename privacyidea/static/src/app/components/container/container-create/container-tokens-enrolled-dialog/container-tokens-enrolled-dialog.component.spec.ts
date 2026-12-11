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
import { MAT_DIALOG_DATA, MatDialogRef } from "@angular/material/dialog";
import { ContentService } from "@services/content/content.service";
import { MockContentService } from "@testing/mock-services/mock-content-service";
import {
  ContainerTokensEnrolledDialogComponent,
  ContainerTokensEnrolledDialogData,
  EnrolledTokenInfo
} from "./container-tokens-enrolled-dialog.component";
import { BaseApiPayloadMapper, EnrollmentResponse } from "@app/mappers/token-api-payload/_token-api-payload.mapper";
import { By } from "@angular/platform-browser";
import {
  TokenEnrollmentDataComponent
} from "@components/token/token-enrollment/token-enrollment-data/token-enrollment-data.component";
import { TokenService, TokenTypeKey } from "@services/token/token.service";
import { of, Subject } from "rxjs";
import { MockTokenService } from "@testing/mock-services";
import { axe } from "@testing/axe";
import { DialogService } from "@services/dialog/dialog.service";
import { MockDialogService } from "@testing/mock-services/mock-dialog-service";
import { MockMatDialogRef } from "@testing/mock-mat-dialog-ref";

const dialogClose = jest.fn();
const dialogRefMock = { close: dialogClose };

const makeToken = (serial: string, type: TokenTypeKey): EnrolledTokenInfo => ({
  serial,
  type,
  googleurl: { img: "img", value: "url", description: "" },
  enrollmentParameters: {
    data: { type, serial, generateOnServer: true },
    mapper: new BaseApiPayloadMapper()
  }
});

const threeTokens: ContainerTokensEnrolledDialogData = {
  containerSerial: "CONT-001",
  enrolledTokens: [makeToken("TOK-1", "hotp"), makeToken("TOK-2", "totp"), makeToken("TOK-3", "daypassword")]
};

describe("ContainerTokensEnrolledDialogComponent", () => {
  let component: ContainerTokensEnrolledDialogComponent;
  let fixture: ComponentFixture<ContainerTokensEnrolledDialogComponent>;
  let contentService: MockContentService;

  beforeEach(async () => {
    jest.clearAllMocks();
    await TestBed.configureTestingModule({
      imports: [ContainerTokensEnrolledDialogComponent],
      providers: [
        { provide: MatDialogRef, useValue: dialogRefMock },
        { provide: MAT_DIALOG_DATA, useValue: threeTokens },
        { provide: ContentService, useClass: MockContentService },
        { provide: TokenService, useClass: MockTokenService },
        { provide: DialogService, useClass: MockDialogService }
      ]
    }).compileComponents();

    fixture = TestBed.createComponent(ContainerTokensEnrolledDialogComponent);
    component = fixture.componentInstance;
    contentService = TestBed.inject(ContentService) as unknown as MockContentService;
    fixture.detectChanges();
  });

  it("creates", () => {
    expect(component).toBeTruthy();
  });

  describe("regenerating one of the tokens", () => {
    const regenerated = (detail: Record<string, unknown>): EnrollmentResponse =>
      ({
        type: "hotp",
        result: { status: true },
        detail: { type: "hotp", ...detail }
      }) as unknown as EnrollmentResponse;

    const emitRegenerated = (response: EnrollmentResponse) => {
      fixture.debugElement
        .query(By.css("app-token-enrollment-data"))
        .triggerEventHandler("enrollmentResponseChange", response);
      fixture.detectChanges();
    };

    it("passes the enrollment parameters of the current token to the enrollment data", () => {
      const enrollmentData = fixture.debugElement.query(By.directive(TokenEnrollmentDataComponent))
        .componentInstance as TokenEnrollmentDataComponent;

      expect(enrollmentData.enrollmentParameters()).toBe(threeTokens.enrolledTokens[0].enrollmentParameters);
      expect(enrollmentData.enrolledInputData()).toBe(threeTokens.enrolledTokens[0]);
    });

    it("regenerating via the button keeps the new QR code while paging through the tokens", () => {
      const tokenService = TestBed.inject(TokenService) as unknown as MockTokenService;
      tokenService.enrollToken = jest
        .fn()
        .mockReturnValue(
          of(regenerated({ serial: "TOK-1", googleurl: { img: "regenerated-img", value: "regenerated-url" } }))
        );
      const regenerateButton = Array.from(fixture.nativeElement.querySelectorAll("button")).find((button) =>
        (button as HTMLButtonElement).textContent?.includes("Regenerate QR Code")
      ) as HTMLButtonElement;
      expect(regenerateButton).toBeTruthy();

      regenerateButton.click();
      fixture.detectChanges();

      expect(tokenService.enrollToken).toHaveBeenCalledWith(
        expect.objectContaining({ data: expect.objectContaining({ serial: "TOK-1", generateOnServer: true }) })
      );
      expect(component.currentToken().googleurl?.img).toBe("regenerated-img");

      component.next();
      component.previous();
      fixture.detectChanges();

      expect(component.currentToken().googleurl?.img).toBe("regenerated-img");
      const enrollmentData = fixture.debugElement.query(By.directive(TokenEnrollmentDataComponent))
        .componentInstance as TokenEnrollmentDataComponent;
      expect(enrollmentData.enrolledData().googleurl?.img).toBe("regenerated-img");
    });

    it("applies a response to the token it belongs to even when another one is on screen", () => {
      component.next();
      fixture.detectChanges();
      expect(component.currentToken().serial).toBe("TOK-2");

      emitRegenerated(regenerated({ serial: "TOK-1", googleurl: { img: "late-img", value: "late-url" } }));

      expect(component.enrolledTokens()[0].googleurl?.img).toBe("late-img");
      expect(component.enrolledTokens()[1].googleurl?.img).toBe("img");
      expect(component.currentToken().serial).toBe("TOK-2");
    });

    it("ignores a response that carries no serial", () => {
      emitRegenerated(regenerated({ googleurl: { img: "unattributable", value: "url" } }));

      expect(component.enrolledTokens().map((token) => token.googleurl?.img)).toEqual(["img", "img", "img"]);
    });

    it("shows the regenerated data and leaves the other tokens untouched", () => {
      emitRegenerated(
        regenerated({ serial: "TOK-1", googleurl: { img: "regenerated-img", value: "regenerated-url" } })
      );

      expect(component.currentToken().googleurl?.img).toBe("regenerated-img");
      expect(component.enrolledTokens()[1].googleurl?.img).toBe("img");
      expect(component.total()).toBe(3);
    });

    it("keeps the regenerated data when paging away and back", () => {
      emitRegenerated(
        regenerated({ serial: "TOK-1", googleurl: { img: "regenerated-img", value: "regenerated-url" } })
      );

      component.next();
      component.previous();

      expect(component.currentToken().googleurl?.img).toBe("regenerated-img");
    });

    it("keeps regenerated OTP values of a value based token when paging away and back", () => {
      emitRegenerated(regenerated({ serial: "TOK-1", otps: { "0": "111111", "1": "222222" } }));

      component.next();
      component.previous();

      expect(component.currentToken()["otps"]).toEqual({ "0": "111111", "1": "222222" });
    });

    it("keeps serial, type and enrollment parameters of the regenerated token", () => {
      emitRegenerated(
        regenerated({ serial: "TOK-1", googleurl: { img: "regenerated-img", value: "regenerated-url" } })
      );

      expect(component.currentToken().serial).toBe("TOK-1");
      expect(component.currentToken().type).toBe("hotp");
      expect(component.currentToken().enrollmentParameters).toBe(threeTokens.enrolledTokens[0].enrollmentParameters);
    });

    it("regenerating the second token does not affect the first one", () => {
      component.next();
      fixture.detectChanges();

      emitRegenerated(
        regenerated({ serial: "TOK-2", googleurl: { img: "regenerated-img", value: "regenerated-url" } })
      );

      expect(component.currentToken().serial).toBe("TOK-2");
      expect(component.currentToken().googleurl?.img).toBe("regenerated-img");

      component.previous();
      expect(component.currentToken().googleurl?.img).toBe("img");
    });
  });

  it("starts on first token with correct total and progress", () => {
    expect(component.currentIndex()).toBe(0);
    expect(component.total()).toBe(3);
    expect(component.isFirst()).toBe(true);
    expect(component.isLast()).toBe(false);
    expect(component.progress()).toBeCloseTo(33.3, 0);
  });

  it("next() advances to second token", () => {
    component.next();
    expect(component.currentIndex()).toBe(1);
    expect(component.isFirst()).toBe(false);
    expect(component.isLast()).toBe(false);
  });

  it("previous() goes back from second to first token", () => {
    component.next();
    component.previous();
    expect(component.currentIndex()).toBe(0);
    expect(component.isFirst()).toBe(true);
  });

  it("next() does not advance past last token", () => {
    component.next();
    component.next();
    component.next();
    expect(component.currentIndex()).toBe(2);
    expect(component.isLast()).toBe(true);
  });

  it("previous() does not go before first token", () => {
    component.previous();
    expect(component.currentIndex()).toBe(0);
  });

  it("isLast() is true on last token and progress is 100%", () => {
    component.next();
    component.next();
    expect(component.isLast()).toBe(true);
    expect(component.progress()).toBe(100);
  });

  it("dialogActions: Previous button is disabled on first token", () => {
    const prev = component.dialogActions().find((a) => a.value === "previous")!;
    expect(prev.disabled).toBe(true);
  });

  it("dialogActions: Previous button is enabled after first token", () => {
    component.next();
    const prev = component.dialogActions().find((a) => a.value === "previous")!;
    expect(prev.disabled).toBe(false);
  });

  it("dialogActions: shows Next action when not on last token", () => {
    const hasNext = component.dialogActions().some((a) => a.value === "next");
    const hasFinish = component.dialogActions().some((a) => a.value === "finish");
    expect(hasNext).toBe(true);
    expect(hasFinish).toBe(false);
  });

  it("dialogActions: shows Finish action on last token", () => {
    component.next();
    component.next();
    const hasNext = component.dialogActions().some((a) => a.value === "next");
    const hasFinish = component.dialogActions().some((a) => a.value === "finish");
    expect(hasNext).toBe(false);
    expect(hasFinish).toBe(true);
  });

  it("onDialogAction('next') advances index", () => {
    component.onDialogAction("next");
    expect(component.currentIndex()).toBe(1);
  });

  it("onDialogAction('previous') decrements index", () => {
    component.next();
    component.onDialogAction("previous");
    expect(component.currentIndex()).toBe(0);
  });

  it("onDialogAction('finish') closes dialog and navigates to container details", () => {
    component.onDialogAction("finish");
    expect(dialogClose).toHaveBeenCalled();
    expect(contentService.navigateContainerDetails).toHaveBeenCalledWith("CONT-001");
  });

  it("finish() closes dialog and navigates to container details", () => {
    component.finish();
    expect(dialogClose).toHaveBeenCalled();
    expect(contentService.navigateContainerDetails).toHaveBeenCalledWith("CONT-001");
  });

  describe("once-only enrollment data", () => {
    const registrationToken = (serial: string, code: string): EnrolledTokenInfo => ({
      serial,
      type: "registration",
      registrationcode: code,
      enrollmentParameters: { data: { type: "registration", serial }, mapper: new BaseApiPayloadMapper() }
    });
    let dialogService: MockDialogService;

    const answerConfirmation = (confirmed: boolean) => {
      const confirmationRef = new MockMatDialogRef();
      confirmationRef.afterClosed.mockReturnValue(of(confirmed));
      dialogService.openDialog.mockReturnValue(confirmationRef);
    };
    const reveal = () => {
      fixture.nativeElement.querySelector(".enrollment-secret__toggle").click();
      fixture.detectChanges();
    };
    const showTokens = (tokens: EnrolledTokenInfo[]) => {
      component.enrolledTokens.set(tokens);
      component.currentIndex.set(0);
      fixture.detectChanges();
    };

    beforeEach(() => {
      dialogService = TestBed.inject(DialogService) as unknown as MockDialogService;
    });

    it("leaves right away when nothing is unsaved", () => {
      component.finish();

      expect(dialogService.openDialog).not.toHaveBeenCalled();
      expect(dialogClose).toHaveBeenCalled();
    });

    it("asks before going to the container and stays when not confirmed", () => {
      showTokens([registrationToken("REG-1", "11112222")]);
      answerConfirmation(false);

      component.finish();

      expect(dialogService.openDialog).toHaveBeenCalledWith(
        expect.objectContaining({
          data: expect.objectContaining({
            title: "Enrollment Data Not Saved",
            message: expect.stringContaining("The registration code is shown only once."),
            confirmAction: expect.objectContaining({ label: "Go to Container" })
          })
        })
      );
      expect(dialogClose).not.toHaveBeenCalled();
      expect(contentService.navigateContainerDetails).not.toHaveBeenCalled();
    });

    it("goes to the container once confirmed", () => {
      showTokens([registrationToken("REG-1", "11112222")]);
      answerConfirmation(true);

      component.finish();

      expect(dialogClose).toHaveBeenCalled();
      expect(contentService.navigateContainerDetails).toHaveBeenCalledWith("CONT-001");
    });

    it("names each token whose data is unsaved", () => {
      showTokens([registrationToken("REG-1", "11112222"), registrationToken("REG-2", "33334444")]);
      component.next();
      fixture.detectChanges();
      answerConfirmation(false);

      component.finish();

      const message = dialogService.openDialog.mock.calls[0][0].data.message as string;
      expect(message).toContain("REG-1: The registration code is shown only once.");
      expect(message).toContain("REG-2: The registration code is shown only once.");
    });

    it("masks the next token's secret again and keeps what was saved while paging", () => {
      showTokens([registrationToken("REG-1", "11112222"), registrationToken("REG-2", "33334444")]);
      reveal();
      component.next();
      fixture.detectChanges();

      expect(fixture.nativeElement.querySelector("app-enrollment-secret code").textContent).not.toContain("3333");

      component.previous();
      fixture.detectChanges();
      component.next();
      fixture.detectChanges();
      answerConfirmation(false);

      component.finish();

      const message = dialogService.openDialog.mock.calls[0][0].data.message as string;
      expect(message).toBe(
        "The registration code is shown only once. If you close this dialog now, it cannot be retrieved again."
      );
    });

    it("asks for a token whose values were regenerated while another token was on screen", () => {
      const pending = new Subject<EnrollmentResponse>();
      (TestBed.inject(TokenService) as unknown as MockTokenService).enrollToken = jest.fn().mockReturnValue(pending);
      const paperToken = (serial: string, otp: string): EnrolledTokenInfo => ({
        serial,
        type: "paper",
        otps: { 0: otp } as never,
        enrollmentParameters: { data: { type: "paper", serial }, mapper: new BaseApiPayloadMapper() }
      });
      showTokens([paperToken("PPR-1", "111111"), registrationToken("REG-2", "33334444")]);
      fixture.debugElement.query(By.directive(TokenEnrollmentDataComponent)).componentInstance.onOtpValuesPrinted();
      fixture.detectChanges();

      fixture.debugElement.query(By.directive(TokenEnrollmentDataComponent)).componentInstance.regenerateQRCode();
      fixture.detectChanges();
      component.next();
      fixture.detectChanges();
      reveal();
      pending.next({
        type: "paper",
        result: { status: true },
        detail: { type: "paper", serial: "PPR-1", otps: { 0: "999999" } }
      } as unknown as EnrollmentResponse);
      fixture.detectChanges();
      answerConfirmation(false);

      component.finish();

      expect(dialogService.openDialog.mock.calls[0][0].data.message).toContain("The OTP values are shown only once.");
    });

    it("does not ask once every token's data is saved", () => {
      showTokens([registrationToken("REG-1", "11112222"), registrationToken("REG-2", "33334444")]);
      reveal();
      component.next();
      fixture.detectChanges();
      reveal();

      component.finish();

      expect(dialogService.openDialog).not.toHaveBeenCalled();
      expect(dialogClose).toHaveBeenCalled();
    });
  });

  describe("tokens the template did not create", () => {
    const notCreated = [
      { type: "hotp", error: "Policy hotp_blocked forbids it", serial: "OATH0009" },
      { type: "totp", error: "Maximum number of tokens reached" }
    ];

    afterEach(() => {
      delete threeTokens.tokensNotCreated;
    });

    // The provider hands out the threeTokens object itself, so a new component reads the changed field.
    const createWith = (data: ContainerTokensEnrolledDialogData) => {
      threeTokens.tokensNotCreated = data.tokensNotCreated;
      const f = TestBed.createComponent(ContainerTokensEnrolledDialogComponent);
      f.detectChanges();
      return f.nativeElement as HTMLElement;
    };

    it("lists every token that was not created as '<type> (<error>)'", () => {
      const text = createWith({ ...threeTokens, tokensNotCreated: notCreated }).textContent ?? "";

      expect(text).toContain("hotp (Policy hotp_blocked forbids it)");
      expect(text).toContain("totp (Maximum number of tokens reached)");
    });

    it("uses the singular when one token was not created", () => {
      const el = createWith({ ...threeTokens, tokensNotCreated: [notCreated[0]] });

      const n = el.querySelector('[data-testid="tokens-not-created"]') as HTMLElement;
      expect(n.textContent).toContain("This token of the template was not created:");
      expect(n.textContent).not.toContain("These tokens");
    });

    it("uses the plural when several tokens were not created", () => {
      const el = createWith({ ...threeTokens, tokensNotCreated: notCreated });

      const n = el.querySelector('[data-testid="tokens-not-created"]') as HTMLElement;
      expect(n.textContent).toContain("These tokens of the template were not created:");
    });

    it.each([[undefined], [[]]])("shows no notice when tokensNotCreated is %j", (value) => {
      const el = createWith({ ...threeTokens, tokensNotCreated: value });

      expect(el.textContent).not.toContain("not created");
      expect(el.textContent).not.toContain("Policy hotp_blocked");
    });

    it("shows the notice in a red callout box", () => {
      const el = createWith({ ...threeTokens, tokensNotCreated: notCreated });

      const notice = el.querySelector('[data-testid="tokens-not-created"]') as HTMLElement;
      expect(notice).toBeTruthy();
      expect(notice.classList).toContain("inline-callout");
      expect(notice.classList).toContain("inline-callout-error");
      expect(notice.classList).not.toContain("inline-callout-caution");
      expect(notice.classList).not.toContain("inline-caution");
    });

    it("places the notice before the list of enrolled tokens", () => {
      const el = createWith({ ...threeTokens, tokensNotCreated: notCreated });

      const notice = el.querySelector('[data-testid="tokens-not-created"]') as HTMLElement;
      const enrolled = el.querySelector(".enrollment-data") as HTMLElement;
      expect(notice).toBeTruthy();
      expect(notice.compareDocumentPosition(enrolled) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    });

    it("renders no notice container without tokensNotCreated", () => {
      const el = createWith({ ...threeTokens, tokensNotCreated: undefined });

      expect(el.querySelector('[data-testid="tokens-not-created"]')).toBeNull();
    });
  });

  it("passes the axe accessibility checks", async () => {
    fixture.detectChanges();

    expect(await axe(fixture.nativeElement)).toHaveNoViolations();
  });
});
