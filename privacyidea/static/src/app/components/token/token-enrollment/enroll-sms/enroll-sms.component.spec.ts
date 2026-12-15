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

import { HttpResourceRef, provideHttpClient } from "@angular/common/http";
import { provideHttpClientTesting } from "@angular/common/http/testing";
import { signal, WritableSignal } from "@angular/core";
import { TokenEnrollmentData } from "@app/mappers/token-api-payload/_token-api-payload.mapper";
import { SmsEnrollmentData } from "@app/mappers/token-api-payload/sms-token-api-payload.mapper";
import { AuthData, AuthService } from "@services/auth/auth.service";
import { ContentService } from "@services/content/content.service";
import { SmsGateway, SmsGatewayService } from "@services/sms-gateway/sms-gateway.service";
import { SystemConfigResponse, SystemService } from "@services/system/system.service";
import { TokenService } from "@services/token/token.service";
import { MockContentService, MockSmsGatewayService, MockSystemService, MockTokenService } from "@testing/mock-services";
import { MockAuthService } from "@testing/mock-services/mock-auth-service";
import { MockPiResponse } from "@testing/mock-services/mock-utils";
import { EnrollSmsComponent } from "./enroll-sms.component";
import { clearOverlays, clickCheckbox, flushFixture, matSelectAt, pickOption } from "@testing/enroll-form-dom";
import { axe } from "@testing/axe";
import { ERR } from "@utils/form-rules.utils";
import { hasError } from "@utils/form-state.utils";

type SystemConfigResourceValue = SystemConfigResponse | undefined;

describe("EnrollSmsComponent", () => {
  let component: EnrollSmsComponent;
  let fixture: ComponentFixture<EnrollSmsComponent>;
  let authServiceMock: MockAuthService;
  let smsGatewayServiceMock: MockSmsGatewayService;
  let systemServiceMock: MockSystemService;

  const basicOptions: TokenEnrollmentData = { type: "sms" } as TokenEnrollmentData;

  beforeEach(async () => {
    await TestBed.configureTestingModule({
      imports: [EnrollSmsComponent],
      providers: [
        provideHttpClient(),
        provideHttpClientTesting(),
        { provide: SystemService, useClass: MockSystemService },
        { provide: TokenService, useClass: MockTokenService },
        { provide: ContentService, useClass: MockContentService },
        { provide: SmsGatewayService, useClass: MockSmsGatewayService }
      ]
    }).compileComponents();

    fixture = TestBed.createComponent(EnrollSmsComponent);
    component = fixture.componentInstance;
    authServiceMock = TestBed.inject(AuthService) as unknown as MockAuthService;
    smsGatewayServiceMock = TestBed.inject(SmsGatewayService) as unknown as MockSmsGatewayService;
    systemServiceMock = TestBed.inject(SystemService) as unknown as MockSystemService;
    fixture.detectChanges();
  });

  it("should create", () => {
    expect(component).toBeTruthy();
  });

  describe("ngOnInit with enrollmentData input", () => {
    it("should set initial values from enrollmentData", () => {
      fixture.componentRef.setInput("enrollmentData", {
        type: "sms",
        smsGateway: "TestGateway",
        readNumberDynamically: true,
        phoneNumber: "+1234567890"
      });
      fixture.detectChanges();
      component.ngOnInit();
      expect(component.smsGateway()).toBe("TestGateway");
      expect(component.readNumberDynamically()).toBe(true);
      expect(component.phoneNumber()).toBe("+1234567890");
    });

    it("should ignore values from enrollmentData if they are undefined", () => {
      fixture.componentRef.setInput("enrollmentData", {
        type: "sms",
        smsGateway: undefined,
        readNumberDynamically: undefined,
        phoneNumber: undefined
      });
      component.ngOnInit();
      expect(component.smsGateway()).toBe("");
      expect(component.readNumberDynamically()).toBe(false);
      expect(component.phoneNumber()).toBe("");
    });
  });

  describe("smsGatewayOptions computed", () => {
    it("should parse gateways from the sms_gateways right when available", () => {
      authServiceMock.authData.set({ rights: ["sms_gateways=gw1 gw2 gw3"] } as Partial<AuthData> as AuthData);
      const opts = component.smsGatewayOptions();
      expect(opts).toEqual(["gw1", "gw2", "gw3"]);
    });

    it("should fall back to smsGateways service when no right exists", () => {
      authServiceMock.authData.set({ rights: [] } as Partial<AuthData> as AuthData);
      (smsGatewayServiceMock as unknown as { smsGateways: WritableSignal<SmsGateway[]> }).smsGateways = signal<
        SmsGateway[]
      >([
        { name: "service-gw1", providermodule: "m", options: {}, headers: {} },
        { name: "service-gw2", providermodule: "m", options: {}, headers: {} }
      ]);
      const opts = component.smsGatewayOptions();
      expect(opts).toEqual(["service-gw1", "service-gw2"]);
    });

    it("should append the default identifier when not already present", () => {
      authServiceMock.authData.set({ rights: ["sms_gateways=gw1"] } as Partial<AuthData> as AuthData);
      (
        systemServiceMock.systemConfigResource as HttpResourceRef<SystemConfigResourceValue>
      ).value.set(MockPiResponse.fromValue({ "sms.identifier": "default-gw" }));
      const opts = component.smsGatewayOptions();
      expect(opts).toContain("default-gw");
      expect(opts).toContain("gw1");
    });
  });

  describe("defaultSMSGatewayIsSet", () => {
    it("should be false when no sms gateway is configured", () => {
      (
        systemServiceMock.systemConfigResource as HttpResourceRef<SystemConfigResourceValue>
      ).value.set(MockPiResponse.fromValue({}));
      expect(component.defaultSMSGatewayIsSet()).toBe(false);
    });

    it("should be true when sms.identifier is configured", () => {
      (
        systemServiceMock.systemConfigResource as HttpResourceRef<SystemConfigResourceValue>
      ).value.set(MockPiResponse.fromValue({ "sms.identifier": "main-gw" }));
      expect(component.defaultSMSGatewayIsSet()).toBe(true);
    });
  });

  describe("buildEnrollmentArgs", () => {
    it("should return null and mark smsGateway form touched when no gateway selected", () => {
      component.smsGateway.set("");
      const result = component.buildEnrollmentArgs(basicOptions);
      expect(result).toBeNull();
      expect(component.smsGatewayForm().touched()).toBe(true);
    });

    it("should return null and mark phoneNumber form touched when phone number is invalid", () => {
      component.smsGateway.set("gw1");
      component.readNumberDynamically.set(false);
      component.phoneNumber.set("not-a-number");
      const result = component.buildEnrollmentArgs(basicOptions);
      expect(result).toBeNull();
      expect(component.phoneNumberForm().touched()).toBe(true);
    });

    it("should skip phoneNumber validation when readNumberDynamically is true", () => {
      component.smsGateway.set("gw1");
      component.readNumberDynamically.set(true);
      component.phoneNumber.set("");
      const result = component.buildEnrollmentArgs(basicOptions);
      expect(result).not.toBeNull();
      expect(result!.data.readNumberDynamically).toBe(true);
      expect((result!.data as SmsEnrollmentData).phoneNumber).toBeUndefined();
    });

    it("should include phoneNumber when readNumberDynamically is false", () => {
      component.smsGateway.set("gw1");
      component.readNumberDynamically.set(false);
      component.phoneNumber.set("+12345678");
      const result = component.buildEnrollmentArgs(basicOptions);
      expect(result).not.toBeNull();
      expect(result!.data.smsGateway).toBe("gw1");
      expect((result!.data as SmsEnrollmentData).phoneNumber).toBe("+12345678");
    });
  });

  describe("phoneNumberForm validation", () => {
    const hasPatternError = () => hasError(component.phoneNumberForm, ERR.pattern);

    it.each([
      "+4915112345678",
      "004915112345678",
      "0170 1234567",
      "0170/1234567",
      "+49 170-123 45 67",
      "0170 - 1234567",
      "00491701234567890123"
    ])("accepts %s", (phone) => {
      component.phoneNumber.set(phone);
      expect(hasPatternError()).toBe(false);
    });

    it.each(["abc", "0170.1234567", "+49 (0) 170 1234567", "49+1701234567", " 01701234567", "0170 1234567 ", "+"])(
      "rejects %s",
      (phone) => {
        component.phoneNumber.set(phone);
        expect(hasPatternError()).toBe(true);
      }
    );
  });

  describe("onSmsConfigKeydown", () => {
    it("should navigate when Enter pressed", () => {
      const spy = jest.spyOn(component, "goToSmsConfig").mockReturnValue();
      component.onSmsConfigKeydown(new KeyboardEvent("keydown", { key: "Enter" }));
      expect(spy).toHaveBeenCalled();
    });

    it("should navigate when Space pressed", () => {
      const spy = jest.spyOn(component, "goToSmsConfig").mockReturnValue();
      component.onSmsConfigKeydown(new KeyboardEvent("keydown", { key: " " }));
      expect(spy).toHaveBeenCalled();
    });

    it("should ignore other keys", () => {
      const spy = jest.spyOn(component, "goToSmsConfig").mockReturnValue();
      component.onSmsConfigKeydown(new KeyboardEvent("keydown", { key: "a" }));
      expect(spy).not.toHaveBeenCalled();
    });
  });

  describe("bound controls", () => {
    afterEach(clearOverlays);

    it("writes a click on the checkbox to the model, marks it dirty and disables the phone number", async () => {
      expect(component.phoneNumberForm().disabled()).toBe(false);

      await clickCheckbox(fixture);

      expect(component.readNumberDynamically()).toBe(true);
      expect(component.readNumberDynamicallyForm().dirty()).toBe(true);
      expect(component.phoneNumberForm().disabled()).toBe(true);
    });

    it("writes the picked SMS gateway to the model", async () => {
      smsGatewayServiceMock.smsGateways.set([{ name: "gw-a" }, { name: "gw-b" }] as SmsGateway[]);
      await flushFixture(fixture);

      await pickOption(fixture, matSelectAt(fixture), 1);

      expect(component.smsGateway()).toBe("gw-b");
      expect(component.smsGatewayForm().dirty()).toBe(true);
    });

    it("renders the required error of the gateway select once the build was refused", async () => {
      expect(component.buildEnrollmentArgs(basicOptions)).toBeNull();
      await flushFixture(fixture);

      expect(fixture.nativeElement.textContent).toContain("SMS Gateway is required");
    });

    it("renders the format error, not the required error, for a malformed phone number", async () => {
      component.smsGateway.set("gw1");
      component.phoneNumber.set("0170.1234567");
      expect(component.buildEnrollmentArgs(basicOptions)).toBeNull();
      await flushFixture(fixture);

      expect(fixture.nativeElement.textContent).toContain("a leading +");
      expect(fixture.nativeElement.textContent).not.toContain("Phone number is required");
    });

    it("renders the required error, not the format error, for an empty phone number", async () => {
      component.smsGateway.set("gw1");
      expect(component.buildEnrollmentArgs(basicOptions)).toBeNull();
      await flushFixture(fixture);

      expect(fixture.nativeElement.textContent).toContain("Phone number is required");
      expect(fixture.nativeElement.textContent).not.toContain("a leading +");
    });
  });

  it("marks both the gateway and the phone number as touched when both are empty", () => {
    component.smsGateway.set("");
    component.readNumberDynamically.set(false);
    component.phoneNumber.set("");

    component.markFieldsTouched(basicOptions);

    expect(component.smsGatewayForm().touched()).toBe(true);
    expect(component.phoneNumberForm().touched()).toBe(true);
  });

  it("passes the axe accessibility checks", async () => {
    fixture.detectChanges();

    expect(await axe(fixture.nativeElement)).toHaveNoViolations();
  });
});
