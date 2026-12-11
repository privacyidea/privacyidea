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

import { provideHttpClient } from "@angular/common/http";
import { provideHttpClientTesting } from "@angular/common/http/testing";
import { signal } from "@angular/core";
import { TokenEnrollmentData } from "@app/mappers/token-api-payload/_token-api-payload.mapper";
import { CaConnectors } from "@services/ca-connector/ca-connector.service";
import { PiResponse } from "@app/app.component";
import { MockHttpResourceRef, MockPiResponse } from "@testing/mock-services/mock-utils";
import { EnrollCertificateComponent } from "./enroll-certificate.component";
import { TokenService } from "@services/token/token.service";
import { MockTokenService, MockSystemService } from "@testing/mock-services";
import { SystemService } from "@services/system/system.service";
import { clearOverlays, flushFixture, matSelectAt, pickOption } from "@testing/enroll-form-dom";
import { axe } from "@testing/axe";

type CaConnectorResourceValue = PiResponse<CaConnectors> | undefined;

describe("EnrollCertComponent", () => {
  let component: EnrollCertificateComponent;
  let fixture: ComponentFixture<EnrollCertificateComponent>;
  let systemServiceMock: MockSystemService;

  const basicOptions: TokenEnrollmentData = { type: "certificate" };

  beforeEach(async () => {
    await TestBed.configureTestingModule({
      imports: [EnrollCertificateComponent],
      providers: [
        provideHttpClient(),
        provideHttpClientTesting(),
        { provide: TokenService, useClass: MockTokenService },
        { provide: SystemService, useClass: MockSystemService }
      ]
    }).compileComponents();

    systemServiceMock = TestBed.inject(SystemService) as unknown as MockSystemService;
    systemServiceMock.caConnectorResource = new MockHttpResourceRef<CaConnectorResourceValue>(undefined);
    fixture = TestBed.createComponent(EnrollCertificateComponent);
    component = fixture.componentInstance;
    fixture.detectChanges();
  });

  it("should create", () => {
    expect(component).toBeTruthy();
  });

  describe("ngOnInit with enrollmentData input", () => {
    it("should set initial values from enrollmentData", () => {
      fixture.componentRef.setInput("enrollmentData", {
        type: "certificate",
        caConnector: "connector-123",
        certTemplate: "template-abc"
      });
      component.ngOnInit();
      expect(component.caConnector()).toBe("connector-123");
      expect(component.certTemplate()).toBe("template-abc");
    });

    it("should ignore values from enrollmentData if they are undefined", () => {
      fixture.componentRef.setInput("enrollmentData", {
        type: "certificate",
        caConnector: undefined,
        certTemplate: undefined
      });
      component.ngOnInit();
      expect(component.caConnector()).toBe("");
      expect(component.certTemplate()).toBe("");
    });
  });

  describe("certTemplate reset", () => {
    it("should drop the selected template when another CA connector is chosen", () => {
      component.caConnector.set("conn-1");
      component.certTemplate.set("t1");

      component.caConnector.set("conn-2");

      expect(component.certTemplate()).toBe("");
    });
  });

  describe("intention toggle", () => {
    const radios = (): HTMLButtonElement[] =>
      Array.from(fixture.nativeElement.querySelectorAll("app-toggle-group [role=radio]"));

    it("should name the toggle group", () => {
      const group = fixture.nativeElement.querySelector("app-toggle-group [role=radiogroup]");

      expect(group.getAttribute("aria-label")).toBeTruthy();
    });

    it("should offer the three intentions and mark the current one", () => {
      expect(radios()).toHaveLength(3);
      expect(radios()[0].getAttribute("aria-checked")).toBe("true");
    });

    it("should update the intention when a toggle is clicked", () => {
      radios()[2].click();
      fixture.detectChanges();

      expect(component.intention()).toBe("uploadCert");
      expect(radios()[2].getAttribute("aria-checked")).toBe("true");
    });

    it("should keep the intention for a value that is not an intention", () => {
      component.onIntentionSelected("something-else");
      component.onIntentionSelected(undefined);

      expect(component.intention()).toBe("generate");
    });

    it("should accept each intention", () => {
      component.onIntentionSelected("uploadRequest");
      expect(component.intention()).toBe("uploadRequest");
    });
  });

  describe("caConnectorOptions computed", () => {
    it("should return empty array when caConnectorResource has no value", () => {
      expect(component.caConnectorOptions()).toEqual([]);
    });

    it("should map connectorname from the resource value", () => {
      (systemServiceMock.caConnectorResource as MockHttpResourceRef<CaConnectorResourceValue>).set(
        MockPiResponse.fromValue([
          { connectorname: "conn-1" },
          { connectorname: "conn-2" }
        ] as unknown as CaConnectors)
      );
      const opts = component.caConnectorOptions();
      expect(opts).toEqual(["conn-1", "conn-2"]);
    });
  });

  describe("certTemplateOptions linkedSignal", () => {
    it("should return empty list when no caConnector is selected", () => {
      systemServiceMock.caConnectors = signal<CaConnectors>([]);
      expect(component.certTemplateOptions()).toEqual([]);
    });

    it("should expose templates keys of the selected connector", () => {
      systemServiceMock.caConnectors = signal<CaConnectors>([
        { connectorname: "conn-1", type: "local", data: {}, templates: { t1: {}, t2: {} } },
        { connectorname: "conn-2", type: "local", data: {}, templates: { t3: {} } }
      ]);
      component.caConnector.set("conn-1");
      expect(component.certTemplateOptions().sort()).toEqual(["t1", "t2"]);
    });
  });

  describe("buildEnrollmentArgs", () => {
    it("should return null and mark pem touched when uploadRequest selected but pem is empty", () => {
      component.intention.set("uploadRequest");
      component.pem.set("");
      const result = component.buildEnrollmentArgs(basicOptions);
      expect(result).toBeNull();
      expect(component.pemForm().touched()).toBe(true);
    });

    it("should return null and mark the CA connector touched when generate but caConnector empty", () => {
      component.intention.set("generate");
      component.caConnector.set("");
      const result = component.buildEnrollmentArgs(basicOptions);
      expect(result).toBeNull();
      expect(component.caConnectorForm().touched()).toBe(true);
    });

    // The template is optional: the server falls back to the CA default and a freshly
    // created local CA has no templates at all.
    it("should build enrollment data when generate and certTemplate is empty", () => {
      component.intention.set("generate");
      component.caConnector.set("conn-1");
      component.certTemplate.set("");
      const result = component.buildEnrollmentArgs(basicOptions);
      expect(result).not.toBeNull();
      expect(result!.data.certTemplate).toBe("");
    });

    it("should return null and mark the CA connector touched when uploadRequest but caConnector empty", () => {
      component.intention.set("uploadRequest");
      component.pem.set("-----BEGIN CERTIFICATE REQUEST-----");
      component.caConnector.set("");
      const result = component.buildEnrollmentArgs(basicOptions);
      expect(result).toBeNull();
      expect(component.caConnectorForm().touched()).toBe(true);
    });

    it("should return enrollment data without pem when intention is generate", () => {
      component.intention.set("generate");
      component.caConnector.set("conn-1");
      component.certTemplate.set("t1");
      const result = component.buildEnrollmentArgs(basicOptions);
      expect(result).not.toBeNull();
      expect(result!.data.intention).toBe("generate");
      expect(result!.data.caConnector).toBe("conn-1");
      expect(result!.data.certTemplate).toBe("t1");
      expect(result!.data.pem).toBeUndefined();
    });

    it("should include pem and the intention when uploading a request", () => {
      component.intention.set("uploadRequest");
      component.caConnector.set("conn-1");
      component.pem.set("-----BEGIN CERTIFICATE REQUEST-----");
      const result = component.buildEnrollmentArgs(basicOptions);
      expect(result).not.toBeNull();
      expect(result!.data.intention).toBe("uploadRequest");
      expect(result!.data.pem).toBe("-----BEGIN CERTIFICATE REQUEST-----");
    });

    // An uploaded certificate is only stored, so it needs neither a CA connector nor a template.
    it("should include pem without a CA connector when intention is uploadCert", () => {
      component.intention.set("uploadCert");
      component.caConnector.set("");
      component.pem.set("-----BEGIN CERTIFICATE-----");
      const result = component.buildEnrollmentArgs(basicOptions);
      expect(result).not.toBeNull();
      expect(result!.data.intention).toBe("uploadCert");
      expect(result!.data.pem).toBe("-----BEGIN CERTIFICATE-----");
      expect(result!.data.caConnector).toBeUndefined();
      expect(result!.data.certTemplate).toBeUndefined();
    });
  });

  describe("clearTemplateSelection", () => {
    it("should reset certTemplate to empty string and mark the field dirty", () => {
      component.certTemplate.set("t1");
      component.clearTemplateSelection();
      expect(component.certTemplate()).toBe("");
      expect(component.certTemplateForm().dirty()).toBe(true);
    });
  });

  describe("CA connector and template selects", () => {
    afterEach(clearOverlays);

    beforeEach(async () => {
      (systemServiceMock.caConnectorResource as MockHttpResourceRef<CaConnectorResourceValue>).set(
        MockPiResponse.fromValue([{ connectorname: "conn-1" }, { connectorname: "conn-2" }] as unknown as CaConnectors)
      );
      systemServiceMock.caConnectors = signal<CaConnectors>([
        { connectorname: "conn-1", type: "local", data: {}, templates: { t1: {}, t2: {} } },
        { connectorname: "conn-2", type: "local", data: {}, templates: {} }
      ]);
      await flushFixture(fixture);
    });

    it("writes the picked CA connector to the model and marks the field dirty", async () => {
      await pickOption(fixture, matSelectAt(fixture, 0), 1);

      expect(component.caConnector()).toBe("conn-2");
      expect(component.caConnectorForm().dirty()).toBe(true);
    });

    it("writes the picked template to the model", async () => {
      component.caConnector.set("conn-1");
      await flushFixture(fixture);

      await pickOption(fixture, matSelectAt(fixture, 1), 1);

      expect(component.certTemplate()).toBe("t2");
      expect(component.certTemplateForm().dirty()).toBe(true);
    });

    it("renders the required error of the CA connector once the build was refused", async () => {
      expect(fixture.nativeElement.querySelector("mat-error")).toBeNull();

      component.buildEnrollmentArgs(basicOptions);
      await flushFixture(fixture);

      expect(fixture.nativeElement.textContent).toContain("CA Connector is required");
    });

    it("requires a CA connector only while the intention needs one", () => {
      expect(component.caConnectorForm().valid()).toBe(false);

      component.intention.set("uploadCert");

      expect(component.caConnectorForm().valid()).toBe(true);
    });

    it("pushes the disabled input to both selects", async () => {
      fixture.componentRef.setInput("disabled", true);
      await flushFixture(fixture);

      expect(component.caConnectorForm().disabled()).toBe(true);
      expect(component.certTemplateForm().disabled()).toBe(true);
    });
  });

  it("marks both the PEM and the CA connector as touched when both are empty", () => {
    component.intention.set("uploadRequest");
    component.pem.set("");
    component.caConnector.set("");

    component.markFieldsTouched(basicOptions);

    expect(component.pemForm().touched()).toBe(true);
    expect(component.caConnectorForm().touched()).toBe(true);
  });

  it("passes the axe accessibility checks", async () => {
    fixture.detectChanges();

    expect(await axe(fixture.nativeElement)).toHaveNoViolations();
  });
});
