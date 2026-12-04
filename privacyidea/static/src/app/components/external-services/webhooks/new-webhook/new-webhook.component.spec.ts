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
import { HttpTestingController, provideHttpClientTesting } from "@angular/common/http/testing";
import { ComponentFixture, TestBed } from "@angular/core/testing";
import { ActivatedRoute, convertToParamMap, provideRouter, Router } from "@angular/router";
import { ROUTE_PATHS } from "@app/route_paths";
import { environment } from "@env/environment";
import { AuthService } from "@services/auth/auth.service";
import { ContentService } from "@services/content/content.service";
import { DialogService } from "@services/dialog/dialog.service";
import { NotificationService } from "@services/notification/notification.service";
import { PendingChangesService } from "@services/pending-changes/pending-changes.service";
import { Webhook, WEBHOOK_CENSORED, WebhookService } from "@services/webhook/webhook.service";
import { MockContentService, MockDialogService, MockNotificationService, MockPiResponse } from "@testing/mock-services";
import { MockAuthService } from "@testing/mock-services/mock-auth-service";
import { MockPendingChangesService } from "@testing/mock-services/mock-pending-changes-service";
import { MockWebhookService } from "@testing/mock-services/mock-webhook-service";
import { of } from "rxjs";
import { NewWebhookComponent } from "./new-webhook.component";

/** POST /webhook/<identifier> and its test call require webhook_write; the list needs webhook_read. */
const WRITE_RIGHTS = ["webhook_read", "webhook_write"];

/** A change of the form model. */
type ModelPatch = Partial<ReturnType<NewWebhookComponent["webhookModel"]>>;

/** The text fields of the form that have a maximum length. */
type LimitedField =
  | "identifier"
  | "description"
  | "url"
  | "content_type"
  | "username"
  | "tls_ca_bundle"
  | "client_certificate"
  | "client_key"
  | "http_proxy"
  | "https_proxy";

const STORED_WEBHOOK: Webhook = {
  identifier: "siem",
  description: "Security monitoring",
  url: "https://siem.example.com/hook",
  http_method: "POST",
  content_type: "application/json",
  default_payload: '{"source": "privacyidea"}',
  auth_type: "header",
  verify_tls: true,
  timeout: 5,
  encode_values: true,
  headers: { "X-Api-Key": WEBHOOK_CENSORED, "X-Source": "privacyidea" },
  secret_headers: ["X-Api-Key"]
};

describe("NewWebhookComponent", () => {
  let component: NewWebhookComponent;
  let fixture: ComponentFixture<NewWebhookComponent>;
  let webhookServiceMock: MockWebhookService;
  let router: Router;

  async function setUp(identifier?: string, rights: string[] = WRITE_RIGHTS): Promise<void> {
    await TestBed.configureTestingModule({
      imports: [NewWebhookComponent],
      providers: [
        provideHttpClient(),
        provideHttpClientTesting(),
        provideRouter([]),
        {
          provide: ActivatedRoute,
          useValue: { paramMap: of(convertToParamMap(identifier ? { identifier } : {})) }
        },
        { provide: WebhookService, useClass: MockWebhookService },
        { provide: PendingChangesService, useClass: MockPendingChangesService },
        { provide: DialogService, useClass: MockDialogService },
        { provide: AuthService, useClass: MockAuthService }
      ]
    }).compileComponents();

    const authService = TestBed.inject(AuthService) as unknown as MockAuthService;
    authService.authData.set({ ...MockAuthService.MOCK_AUTH_DATA, rights });

    webhookServiceMock = TestBed.inject(WebhookService) as unknown as MockWebhookService;
    webhookServiceMock.webhooks.set([STORED_WEBHOOK]);
    router = TestBed.inject(Router);
    jest.spyOn(router, "navigateByUrl").mockResolvedValue(true);
    fixture = TestBed.createComponent(NewWebhookComponent);
    component = fixture.componentInstance;
    fixture.detectChanges();
  }

  afterEach(() => {
    jest.clearAllMocks();
    TestBed.resetTestingModule();
  });

  const flush = async (): Promise<void> => {
    fixture.detectChanges();
    await fixture.whenStable();
    fixture.detectChanges();
  };

  const formFieldOf = (label: string): HTMLElement => {
    const fields = Array.from(fixture.nativeElement.querySelectorAll("mat-form-field") as NodeListOf<HTMLElement>);
    return fields.find((field) => field.querySelector("mat-label")?.textContent?.trim() === label)!;
  };

  const clearButtonOf = (label: string): HTMLButtonElement =>
    formFieldOf(label).querySelector("app-clearable-input button") as HTMLButtonElement;

  const errorKinds = (field: { errors(): { kind: string }[] }): string[] => field.errors().map((error) => error.kind);

  /**
   * Fills the two fields a new webhook cannot do without, so that only the rule under test decides. The identifier
   * is not the one of STORED_WEBHOOK, which create mode refuses as taken.
   */
  const fillRequired = (): void => {
    component.webhookModel.update((m) => ({ ...m, identifier: "chat", url: "https://example.com/hook" }));
  };

  /** The text of the errors that show for the form field with this label. */
  const errorTextOf = (label: string): string =>
    Array.from<HTMLElement>(formFieldOf(label).querySelectorAll("mat-error"))
      .map((error) => error.textContent ?? "")
      .join(" ");

  describe("create mode", () => {
    beforeEach(async () => {
      await setUp();
    });

    it("should create", () => {
      expect(component).toBeTruthy();
      expect(component.isEditMode()).toBe(false);
    });

    it("starts from the server's own defaults", () => {
      const model = component.webhookModel();
      expect(model.identifier).toBe("");
      expect(model.http_method).toBe("POST");
      expect(model.content_type).toBe("application/json");
      expect(model.auth_type).toBe("none");
      // Verification is on unless an admin deliberately turns it off.
      expect(model.verify_tls).toBe(true);
      expect(model.timeout).toBe(3);
    });

    it("requires an identifier and an http(s) URL", () => {
      component.webhookModel.update((m) => ({ ...m, identifier: "chat", url: "ftp://example.com" }));
      expect(component.canSave).toBe(false);
      component.webhookModel.update((m) => ({ ...m, url: "https://example.com/hook" }));
      expect(component.canSave).toBe(true);
    });

    it.each([".", ".."])("rejects the reserved identifier %p", (identifier) => {
      // A browser removes these dot segments while resolving the save URL, so the POST would
      // never reach /webhook/<identifier> and the webhook would silently not be created.
      component.webhookModel.update((m) => ({ ...m, identifier, url: "https://example.com/hook" }));
      expect(
        component.webhookForm
          .identifier()
          .errors()
          .some((e) => e.kind === "reservedName")
      ).toBe(true);
      expect(component.webhookForm().valid()).toBe(false);
      expect(component.canSave).toBe(false);
    });

    describe("identifier of a stored webhook", () => {
      it.each(["siem", "SIEM"])("refuses %p, which would overwrite the stored webhook", async (identifier) => {
        // POST /webhook/<identifier> creates or updates. MySQL and MariaDB compare the identifier without case.
        component.webhookModel.update((m) => ({ ...m, identifier, url: "https://example.com/hook" }));
        await flush();

        expect(component.identifierConflict()?.identifier).toBe("siem");
        expect(errorKinds(component.webhookForm.identifier())).toContain("nameTaken");
        expect(component.canSave).toBe(false);
        // Shown at once: Save is blocked, so the reason must not wait until the field loses focus.
        expect(errorTextOf("Identifier")).toContain('A webhook with the identifier "siem" already exists.');
        expect(await component.save()).toBe(false);
        expect(webhookServiceMock.postWebhook).not.toHaveBeenCalled();
      });

      it("accepts an identifier that no stored webhook has", async () => {
        component.webhookModel.update((m) => ({ ...m, identifier: "siem-2", url: "https://example.com/hook" }));
        await flush();

        expect(component.identifierConflict()).toBeUndefined();
        expect(errorKinds(component.webhookForm.identifier())).not.toContain("nameTaken");
        expect(component.canSave).toBe(true);
        expect(errorTextOf("Identifier")).toBe("");
      });

      it("refuses an identifier that a webhook got after the form was opened", () => {
        fillRequired();
        expect(component.canSave).toBe(true);

        webhookServiceMock.webhooks.set([STORED_WEBHOOK, { ...STORED_WEBHOOK, identifier: "chat" }]);

        expect(errorKinds(component.webhookForm.identifier())).toContain("nameTaken");
        expect(component.canSave).toBe(false);
      });
    });

    describe("content type", () => {
      it.each(["json", "", "application"])("refuses %p, which is not a MIME type", async (content_type) => {
        fillRequired();
        component.webhookModel.update((m) => ({ ...m, content_type }));
        component.webhookForm.content_type().markAsTouched();
        await flush();

        expect(errorKinds(component.webhookForm.content_type())).toContain("notMimeType");
        expect(component.canSave).toBe(false);
        expect(errorTextOf("Content type")).toContain("The content type must be a MIME type");
      });

      it.each(["text/plain", "application/json; charset=utf-8"])("accepts the MIME type %p", (content_type) => {
        fillRequired();
        component.webhookModel.update((m) => ({ ...m, content_type }));

        expect(errorKinds(component.webhookForm.content_type())).toEqual([]);
        expect(component.canSave).toBe(true);
      });
    });

    it.each([
      [0, "below the minimum"],
      [3601, "above the maximum"],
      [2.5, "a fraction"]
    ])("rejects the timeout %p, %s", (timeout) => {
      // The server accepts a whole number of seconds from 1 to 3600 only.
      fillRequired();
      component.webhookModel.update((m) => ({ ...m, timeout }));
      expect(component.timeoutOutOfRange()).toBe(true);
      expect(component.canSave).toBe(false);
    });

    it.each([1, 3600])("accepts the timeout %p", (timeout) => {
      fillRequired();
      component.webhookModel.update((m) => ({ ...m, timeout }));
      expect(component.timeoutOutOfRange()).toBe(false);
      expect(component.canSave).toBe(true);
    });

    it("requires a timeout", () => {
      fillRequired();
      component.webhookModel.update((m) => ({ ...m, timeout: null }));
      expect(errorKinds(component.webhookForm.timeout())).toContain("required");
      expect(component.canSave).toBe(false);
    });

    it("refuses mTLS without a client certificate", () => {
      fillRequired();
      component.webhookModel.update((m) => ({ ...m, auth_type: "mtls" }));
      expect(errorKinds(component.webhookForm.client_certificate())).toContain("required");
      expect(component.canSave).toBe(false);

      component.webhookModel.update((m) => ({ ...m, client_certificate: "/etc/privacyidea/client.pem" }));
      expect(component.canSave).toBe(true);
    });

    it("refuses header authentication without a header", async () => {
      fillRequired();
      component.webhookModel.update((m) => ({ ...m, auth_type: "header" }));
      await flush();
      expect(errorKinds(component.webhookForm.auth_type())).toContain("headerAuthNeedsHeader");
      expect(component.canSave).toBe(false);
      // The message shows without a touch: the field the admin has to change is another one.
      expect(fixture.nativeElement.textContent).toContain("Header authentication needs at least one header.");

      component.addHeader();
      component.updateHeader(0, { key: "Authorization", value: "Bearer token", secret: true });
      await flush();
      expect(component.canSave).toBe(true);
      expect(fixture.nativeElement.textContent).not.toContain("Header authentication needs at least one header.");
    });

    it("does not count an unfinished header row for header authentication", () => {
      fillRequired();
      component.webhookModel.update((m) => ({ ...m, auth_type: "header" }));
      component.addHeader();
      expect(component.canSave).toBe(false);
    });

    describe("header rows", () => {
      beforeEach(() => {
        fillRequired();
      });

      it("refuses two headers whose names differ only in case", () => {
        // HTTP header names are not case-sensitive, so the server would send only one of them.
        component.addHeader();
        component.updateHeader(0, { key: "X-Api-Key", value: "first" });
        component.addHeader();
        component.updateHeader(1, { key: "x-api-key", value: "second" });
        expect(component.headerNameErrors()).toEqual(["duplicate", "duplicate"]);
        expect(component.canSave).toBe(false);

        component.updateHeader(1, { key: "X-Source" });
        expect(component.headerNameErrors()).toEqual([null, null]);
        expect(component.canSave).toBe(true);
      });

      it.each(["X Api", "X-Api:", "X-Ä", "X(1)", "X\\Api"])("refuses the header name %p", (key) => {
        component.addHeader();
        component.updateHeader(0, { key, value: "v" });
        expect(component.headerNameErrors()).toEqual(["invalid"]);
        expect(component.canSave).toBe(false);
      });

      it("accepts every character of an HTTP token", () => {
        component.addHeader();
        component.updateHeader(0, { key: "!#$%&'*+-.^_`|~09AZaz", value: "v" });
        expect(component.headerNameErrors()).toEqual([null]);
        expect(component.canSave).toBe(true);
      });

      it("refuses a header that has a value but no name", () => {
        component.addHeader();
        component.updateHeader(0, { key: "  ", value: "v" });
        expect(component.headerNameErrors()).toEqual(["required"]);
        expect(component.canSave).toBe(false);
      });

      it("leaves an empty row out of the save instead of refusing it", () => {
        component.addHeader();
        expect(component.headerNameErrors()).toEqual([null]);
        expect(component.canSave).toBe(true);
      });

      it.each([
        [" Bearer token", "a leading space"],
        ["\tBearer token", "a leading tab"],
        ["Bearer\ntoken", "a line feed"],
        ["Bearer\rtoken", "a carriage return"]
      ])("refuses the header value %p, with %s", async (value) => {
        // requests cannot send such a value, and the server refuses it before it stores the header.
        component.addHeader();
        component.updateHeader(0, { key: "Authorization", value });
        await flush();

        expect(component.headerValueErrors()).toEqual([true]);
        expect(component.headerNameErrors()).toEqual([null]);
        expect(component.canSave).toBe(false);
        const message = fixture.nativeElement.querySelector("#webhook-header-value-error-0") as HTMLElement;
        expect(message.textContent).toContain("A header value must not start with whitespace or contain a line break.");
        const valueInput = formFieldOf("Value").querySelector("input") as HTMLInputElement;
        expect(valueInput.getAttribute("aria-describedby")).toBe("webhook-header-value-error-0");
      });

      it.each(["", "Bearer token", "Bearer token ", WEBHOOK_CENSORED])("accepts the header value %p", async (value) => {
        component.addHeader();
        component.updateHeader(0, { key: "Authorization", value });
        await flush();

        expect(component.headerValueErrors()).toEqual([false]);
        expect(component.canSave).toBe(true);
        expect(fixture.nativeElement.querySelector("#webhook-header-value-error-0")).toBeNull();
      });

      it("accepts a header name with 255 characters, without the spaces around it", () => {
        // The form sends the trimmed name, and the server counts that one.
        component.addHeader();
        component.updateHeader(0, { key: ` ${"X".repeat(255)} `, value: "v" });
        expect(component.headerNameErrors()).toEqual([null]);
        expect(component.canSave).toBe(true);
      });

      it("refuses a header name with 256 characters", async () => {
        component.addHeader();
        component.updateHeader(0, { key: "X".repeat(256), value: "v" });
        await flush();

        expect(component.headerNameErrors()).toEqual(["tooLong"]);
        expect(component.canSave).toBe(false);
        const message = fixture.nativeElement.querySelector("#webhook-header-error-0") as HTMLElement;
        expect(message.textContent).toContain("A header name can have at most 255 characters.");
        expect(await component.save()).toBe(false);
        expect(webhookServiceMock.postWebhook).not.toHaveBeenCalled();
      });

      it("shows why a header row cannot be saved", async () => {
        component.addHeader();
        component.updateHeader(0, { key: "X-Api-Key", value: "first" });
        component.addHeader();
        component.updateHeader(1, { key: "X-API-KEY", value: "second" });
        await flush();

        const messages = Array.from<HTMLElement>(fixture.nativeElement.querySelectorAll(".checkbox-error")).map(
          (element) => element.textContent ?? ""
        );
        expect(messages.length).toBe(2);
        expect(messages.every((message) => message.includes("Another header has the same name."))).toBe(true);
      });
    });

    describe("encoding of placeholder values", () => {
      const encodeCheckbox = (): HTMLElement | undefined =>
        Array.from<HTMLElement>(fixture.nativeElement.querySelectorAll("mat-checkbox")).find((box) =>
          (box.textContent ?? "").includes("Encode Placeholder Values")
        );

      it("is on for a new webhook", () => {
        expect(component.webhookModel().encode_values).toBe(true);
      });

      it.each([
        ["application/x-www-form-urlencoded", true],
        ["Application/X-WWW-Form-Urlencoded; charset=utf-8", true],
        ["application/json", true],
        [" Application/JSON ; charset=utf-8", true],
        ["application/vnd.api+json", true],
        ["application/xml", true],
        ["text/xml", true],
        ["Text/XML; charset=utf-8", true],
        ["application/atom+xml", true],
        ["text/plain", false],
        ["text/html", false]
      ])("is offered for the content type %p: %p", async (content_type, offered) => {
        component.webhookModel.update((m) => ({ ...m, content_type }));
        await flush();
        expect(component.showEncodeValues()).toBe(offered);
        expect(encodeCheckbox() !== undefined).toBe(offered);
      });

      it("follows a configured Content-Type header, which the server sends in place of the setting", async () => {
        component.webhookModel.update((m) => ({ ...m, content_type: "text/plain" }));
        component.addHeader();
        component.updateHeader(0, { key: "Content-Type", value: "application/x-www-form-urlencoded", secret: false });
        await flush();
        expect(component.showEncodeValues()).toBe(true);

        component.updateHeader(0, { value: "text/csv" });
        component.webhookModel.update((m) => ({ ...m, content_type: "application/json" }));
        await flush();
        expect(component.showEncodeValues()).toBe(false);
      });

      it("explains what it encodes for a form, for JSON and for XML", async () => {
        await flush();
        const hint = fixture.nativeElement.querySelector("#webhook-encode-values-hint") as HTMLElement;
        expect(hint.textContent).toContain("URL encoding for a form, escaping for JSON and XML.");
        expect(hint.textContent).toContain("cannot add fields, keys or elements.");
      });

      it("is no longer offered when the clear button empties the content type", async () => {
        await flush();
        expect(encodeCheckbox()).toBeDefined();

        clearButtonOf("Content type").click();
        await flush();

        expect(component.webhookModel().content_type).toBe("");
        expect(encodeCheckbox()).toBeUndefined();
      });

      it("keeps its value while the content type changes", () => {
        component.webhookModel.update((m) => ({
          ...m,
          content_type: "application/x-www-form-urlencoded",
          encode_values: false
        }));
        component.webhookModel.update((m) => ({ ...m, content_type: "text/plain" }));
        component.webhookModel.update((m) => ({ ...m, content_type: "application/json" }));
        expect(component.webhookModel().encode_values).toBe(false);
      });

      it("is saved with the webhook", async () => {
        fillRequired();
        component.webhookModel.update((m) => ({
          ...m,
          content_type: "application/json",
          encode_values: false
        }));

        await component.save();

        expect(webhookServiceMock.postWebhook).toHaveBeenCalledWith(
          expect.objectContaining({ encode_values: false }),
          {}
        );
      });
    });

    describe("length limits", () => {
      /** A path on the server with the given number of characters. */
      const pathOf = (length: number): string => `/${"p".repeat(length - 1)}`;

      // The field, its label, the length of its column on the server, a value of a given length, and what else the
      // field needs to show and to be valid.
      const LENGTH_CASES: [LimitedField, string, number, (length: number) => string, ModelPatch][] = [
        ["identifier", "Identifier", 255, (length) => "i".repeat(length), {}],
        ["description", "Description", 2000, (length) => "d".repeat(length), {}],
        ["url", "URL", 2000, (length) => `https://${"u".repeat(length - 8)}`, {}],
        ["content_type", "Content type", 100, (length) => `application/${"x".repeat(length - 12)}`, {}],
        ["username", "Username", 255, (length) => "u".repeat(length), { auth_type: "basic" }],
        ["tls_ca_bundle", "CA bundle", 1024, pathOf, {}],
        ["client_certificate", "Client certificate", 1024, pathOf, { auth_type: "mtls" }],
        [
          "client_key",
          "Client key",
          1024,
          pathOf,
          { auth_type: "mtls", client_certificate: "/etc/privacyidea/client.pem" }
        ],
        ["http_proxy", "HTTP proxy", 1024, (length) => `http://${"h".repeat(length - 7)}`, {}],
        ["https_proxy", "HTTPS proxy", 1024, (length) => `http://${"h".repeat(length - 7)}`, {}]
      ];

      it.each(LENGTH_CASES)("accepts the field %p at its limit", async (field, label, limit, valueOf, patch) => {
        fillRequired();
        component.webhookModel.update((m) => ({ ...m, ...patch, [field]: valueOf(limit) }));
        await flush();

        expect(component.webhookModel()[field].length).toBe(limit);
        expect(errorKinds(component.webhookForm[field]())).not.toContain("maxLength");
        expect(component.canSave).toBe(true);
        expect(errorTextOf(label)).not.toContain("At most");
        // The browser stops typing at the limit, so only a stored value or a value set by code is longer.
        const input = formFieldOf(label).querySelector("input") as HTMLInputElement;
        expect(input.getAttribute("maxlength")).toBe(String(limit));
      });

      it.each(LENGTH_CASES)(
        "refuses the field %p one character over its limit",
        async (field, label, limit, valueOf, patch) => {
          fillRequired();
          component.webhookModel.update((m) => ({ ...m, ...patch, [field]: valueOf(limit + 1) }));
          await flush();

          expect(component.webhookModel()[field].length).toBe(limit + 1);
          expect(errorKinds(component.webhookForm[field]())).toContain("maxLength");
          expect(component.canSave).toBe(false);
          // Shown at once: Save is blocked, so the reason must not wait until the field loses focus.
          expect(errorTextOf(label)).toContain(`At most ${limit} characters.`);
          expect(await component.save()).toBe(false);
          expect(webhookServiceMock.postWebhook).not.toHaveBeenCalled();
        }
      );
    });

    it("insists on a username for basic authentication only", () => {
      component.webhookModel.update((m) => ({
        ...m,
        identifier: "chat",
        url: "https://example.com/hook",
        auth_type: "basic"
      }));
      expect(component.canSave).toBe(false);
      component.webhookModel.update((m) => ({ ...m, username: "pi" }));
      expect(component.canSave).toBe(true);
    });

    it("cannot test an unsaved webhook", () => {
      // The endpoint fires the stored definition, so testing here would report on something else.
      expect(component.canTest()).toBe(false);
    });

    it("saves the header table as a record plus the secret flags", async () => {
      fillRequired();
      component.addHeader();
      component.updateHeader(0, { key: "X-Api-Key", value: "s3cr3t", secret: true });
      component.addHeader();
      component.updateHeader(1, { key: "X-Source", value: "privacyidea" });
      // An unfinished row carries no name and is not a header to send.
      component.addHeader();

      await component.save();

      expect(webhookServiceMock.postWebhook).toHaveBeenCalledWith(
        expect.objectContaining({
          headers: { "X-Api-Key": "s3cr3t", "X-Source": "privacyidea" },
          secret_headers: ["X-Api-Key"]
        }),
        {}
      );
      expect(router.navigateByUrl).toHaveBeenCalledWith(ROUTE_PATHS.EXTERNAL_SERVICES_WEBHOOKS);
    });

    it("does not save an invalid form", async () => {
      expect(await component.save()).toBe(false);
      expect(webhookServiceMock.postWebhook).not.toHaveBeenCalled();
    });
  });

  describe("edit mode", () => {
    beforeEach(async () => {
      await setUp("siem");
    });

    it("treats a TLS-only edit as an unsaved change", () => {
      // The checkbox used to write straight into webhookModel, which changes the value without
      // marking the field dirty. hasChanges then stayed false - navigating away discarded the
      // edit without prompting - and canTest stayed true, so Test fired the *stored* TLS setting
      // while the form showed the new one.
      const tls = (Array.from(fixture.nativeElement.querySelectorAll("mat-checkbox")) as HTMLElement[]).find((box) =>
        (box.textContent || "").includes("Verify the server certificate")
      );
      expect(tls).toBeTruthy();
      expect(component.webhookModel().verify_tls).toBe(true);
      expect(component.hasChanges).toBe(false);
      expect(component.canTest()).toBe(true);

      (tls!.querySelector("input[type=checkbox]") as HTMLInputElement).click();
      fixture.detectChanges();

      expect(component.webhookModel().verify_tls).toBe(false);
      expect(component.hasChanges).toBe(true);
      // The test endpoint fires the stored definition, so it must be out of reach while the form
      // differs from it.
      expect(component.canTest()).toBe(false);
    });

    it("treats a cleared field as an unsaved change", async () => {
      // A clear button that wrote into webhookModel changed the value without marking the field
      // dirty: navigating away discarded the edit without a prompt, and Test fired the stored value.
      expect(component.hasChanges).toBe(false);
      expect(component.canTest()).toBe(true);

      clearButtonOf("Description").click();
      await flush();

      expect(component.webhookModel().description).toBe("");
      expect(component.webhookForm.description().dirty()).toBe(true);
      expect(component.hasChanges).toBe(true);
      expect(component.canTest()).toBe(false);
    });

    it("loads the encoding setting of a stored webhook", async () => {
      // A webhook converted from an old WebHook handler has it off.
      webhookServiceMock.webhooks.set([{ ...STORED_WEBHOOK, encode_values: false }]);
      await flush();

      expect(component.webhookModel().encode_values).toBe(false);
    });

    it("offers the encoding setting of a stored XML webhook", async () => {
      webhookServiceMock.webhooks.set([{ ...STORED_WEBHOOK, content_type: "text/xml", encode_values: false }]);
      await flush();

      const checkbox = Array.from<HTMLElement>(fixture.nativeElement.querySelectorAll("mat-checkbox")).find((box) =>
        (box.textContent ?? "").includes("Encode Placeholder Values")
      );
      expect(component.showEncodeValues()).toBe(true);
      expect((checkbox?.querySelector("input[type=checkbox]") as HTMLInputElement).checked).toBe(false);
    });

    it("does not count its own identifier as taken", () => {
      expect(component.identifierConflict()).toBeUndefined();
      expect(errorKinds(component.webhookForm.identifier())).toEqual([]);
      expect(component.canSave).toBe(true);
    });

    it("loads the stored definition, headers included", () => {
      expect(component.isEditMode()).toBe(true);
      const model = component.webhookModel();
      expect(model.identifier).toBe("siem");
      expect(model.url).toBe("https://siem.example.com/hook");
      expect(model.timeout).toBe(5);
      expect(component.headers()).toEqual([
        { key: "X-Api-Key", value: WEBHOOK_CENSORED, secret: true, originalKey: "X-Api-Key" },
        { key: "X-Source", value: "privacyidea", secret: false, originalKey: "X-Source" }
      ]);
    });

    it("sends the censored placeholder back unchanged, keeping the stored secret", async () => {
      await component.save();
      expect(webhookServiceMock.postWebhook).toHaveBeenCalledWith(
        expect.objectContaining({ headers: expect.objectContaining({ "X-Api-Key": WEBHOOK_CENSORED }) }),
        {}
      );
    });

    it("cannot save before the definition has arrived, and never to an empty identifier", async () => {
      // A reload or a deep link to /external-services/webhooks/details/siem renders while the
      // list is still loading: `data` is null and the form holds the empty defaults. Saving them
      // would POST the defaults over the stored webhook - and to /webhook/ rather than
      // /webhook/siem, because the identifier field is disabled in edit mode and a disabled field
      // skips its own required validator.
      webhookServiceMock.webhooks.set([]);
      component.webhookModel.update((m) => ({ ...m, identifier: "" }));
      component["data"] = null;

      expect(component.canSave).toBe(false);
      expect(await component.save()).toBe(false);
      expect(webhookServiceMock.postWebhook).not.toHaveBeenCalled();
    });

    it("addresses the webhook named by the route, not the one mirrored into the form", async () => {
      component.webhookModel.update((m) => ({ ...m, identifier: "", description: "changed" }));

      await component.save();

      expect(webhookServiceMock.postWebhook).toHaveBeenCalledWith(expect.objectContaining({ identifier: "siem" }), {});
    });

    it("can test an unchanged definition, but not once it is edited", () => {
      expect(component.canTest()).toBe(true);
      component.updateHeader(0, { value: "new" });
      expect(component.canTest()).toBe(false);
    });

    it("tells the server which header a renamed one used to be", async () => {
      // The form only ever holds __CENSORED__ for a secret header, and that means "keep what is
      // stored under this name". Under the new name nothing is stored, so without saying that this
      // is a rename the credential is created empty and the save still reports success.
      component.updateHeader(0, { key: "X-API-Key" });

      await component.save();

      expect(webhookServiceMock.postWebhook).toHaveBeenCalledWith(
        expect.objectContaining({
          headers: expect.objectContaining({ "X-API-Key": WEBHOOK_CENSORED })
        }),
        { "X-API-Key": "X-Api-Key" }
      );
    });

    it("reports no rename for a row that only changed its value", async () => {
      component.updateHeader(1, { value: "changed" });

      await component.save();

      expect(webhookServiceMock.postWebhook).toHaveBeenCalledWith(expect.anything(), {});
    });

    it("reports no rename for a row the admin added", async () => {
      component.addHeader();
      component.updateHeader(2, { key: "X-New", value: "v" });

      await component.save();

      expect(webhookServiceMock.postWebhook).toHaveBeenCalledWith(expect.anything(), {});
    });

    it("counts a header-only edit as an unsaved change", () => {
      expect(component.hasChanges).toBe(false);
      component.removeHeader(0);
      expect(component.hasChanges).toBe(true);
    });

    it("fires the stored webhook and keeps what the endpoint answered", async () => {
      await component.test();
      expect(webhookServiceMock.testWebhook).toHaveBeenCalledWith("siem");
      expect(component.testResult()?.success).toBe(true);
    });

    describe("secret flag of a stored secret header", () => {
      // Row 0 is X-Api-Key, a stored secret that the form holds as the placeholder. The server never stores a kept
      // secret value in clear text, so it refuses the placeholder without the secret flag.
      const rowElement = (index: number): HTMLElement =>
        fixture.nativeElement.querySelectorAll(".header-row")[index] as HTMLElement;
      const clickSecret = async (index: number): Promise<void> => {
        (rowElement(index).querySelector("mat-checkbox input[type=checkbox]") as HTMLInputElement).click();
        await flush();
      };
      const valueInput = (index: number): HTMLInputElement =>
        rowElement(index).querySelectorAll("mat-form-field input")[1] as HTMLInputElement;
      const typeValue = async (index: number, value: string): Promise<void> => {
        valueInput(index).value = value;
        valueInput(index).dispatchEvent(new Event("input"));
        await flush();
      };
      const hint = (index: number): HTMLElement | null =>
        fixture.nativeElement.querySelector(`#webhook-header-secret-hint-${index}`);

      it("empties the value and asks for it when the flag is turned off", async () => {
        await clickSecret(0);

        expect(component.headers()[0]).toEqual(
          expect.objectContaining({ key: "X-Api-Key", value: "", secret: false, secretValueCleared: true })
        );
        expect(valueInput(0).value).toBe("");
        expect(hint(0)?.textContent).toContain("The stored value is secret. Enter it again to store it unencrypted.");
        expect(valueInput(0).getAttribute("aria-describedby")).toBe("webhook-header-secret-hint-0");
        expect(component.hasChanges).toBe(true);
        // An empty value is allowed: the server then stores an empty header.
        expect(component.canSave).toBe(true);
      });

      it("saves the empty value without the secret flag", async () => {
        await clickSecret(0);

        await component.save();

        expect(webhookServiceMock.postWebhook).toHaveBeenCalledWith(
          expect.objectContaining({
            headers: { "X-Api-Key": "", "X-Source": "privacyidea" },
            secret_headers: []
          }),
          {}
        );
      });

      it("saves a typed value without the secret flag", async () => {
        await clickSecret(0);
        await typeValue(0, "new-key");

        await component.save();

        expect(webhookServiceMock.postWebhook).toHaveBeenCalledWith(
          expect.objectContaining({
            headers: { "X-Api-Key": "new-key", "X-Source": "privacyidea" },
            secret_headers: []
          }),
          {}
        );
      });

      it("brings the placeholder back when the flag is turned on again before a value is entered", async () => {
        await clickSecret(0);
        await clickSecret(0);

        expect(component.headers()[0]).toEqual(
          expect.objectContaining({ value: WEBHOOK_CENSORED, secret: true, secretValueCleared: false })
        );
        expect(valueInput(0).value).toBe(WEBHOOK_CENSORED);
        expect(hint(0)).toBeNull();
        expect(valueInput(0).getAttribute("aria-describedby")).toBeNull();

        await component.save();

        expect(webhookServiceMock.postWebhook).toHaveBeenCalledWith(
          expect.objectContaining({
            headers: { "X-Api-Key": WEBHOOK_CENSORED, "X-Source": "privacyidea" },
            secret_headers: ["X-Api-Key"]
          }),
          {}
        );
      });

      it("brings the placeholder back when a typed value was deleted again", async () => {
        await clickSecret(0);
        await typeValue(0, "new-key");
        await typeValue(0, "");
        await clickSecret(0);

        expect(component.headers()[0]).toEqual(expect.objectContaining({ value: WEBHOOK_CENSORED, secret: true }));
      });

      it("keeps a typed value when the flag is turned on again", async () => {
        await clickSecret(0);
        await typeValue(0, "new-key");
        await clickSecret(0);

        expect(component.headers()[0]).toEqual(
          expect.objectContaining({ value: "new-key", secret: true, secretValueCleared: false })
        );
        expect(hint(0)).toBeNull();
      });

      it("empties the value of a renamed stored secret too, and still reports the rename", async () => {
        component.updateHeader(0, { key: "X-API-Key" });
        await clickSecret(0);

        await component.save();

        expect(webhookServiceMock.postWebhook).toHaveBeenCalledWith(
          expect.objectContaining({
            headers: { "X-API-Key": "", "X-Source": "privacyidea" },
            secret_headers: []
          }),
          { "X-API-Key": "X-Api-Key" }
        );
      });

      it("does not touch the value of a header that is not a stored secret", async () => {
        // Row 1 is X-Source, stored in clear text. Row 2 is a new row with a secret value that was never stored.
        component.addHeader();
        component.updateHeader(2, { key: "X-New", value: "s3cr3t" });
        await flush();

        await clickSecret(1);
        await clickSecret(1);
        await clickSecret(2);
        await clickSecret(2);

        expect(component.headers()[1]).toEqual(expect.objectContaining({ value: "privacyidea", secret: false }));
        expect(component.headers()[2]).toEqual(expect.objectContaining({ value: "s3cr3t", secret: false }));
        expect(component.headers().map((row) => !!row.secretValueCleared)).toEqual([false, false, false]);
        expect(hint(1)).toBeNull();
        expect(hint(2)).toBeNull();
      });
    });

    describe("stored values that are too long", () => {
      // The browser stops typing at the limit, so only a stored value can be longer. SQLite stored such a value
      // before the server checked the lengths.
      it("shows the error at once and blocks Save", async () => {
        webhookServiceMock.webhooks.set([{ ...STORED_WEBHOOK, url: `https://${"u".repeat(1993)}` }]);
        await flush();

        expect(component.webhookModel().url.length).toBe(2001);
        expect(component.hasChanges).toBe(false);
        expect(component.canSave).toBe(false);
        expect(errorTextOf("URL")).toContain("At most 2000 characters.");
      });

      it("keeps a CA bundle that is too long editable while verification is off", async () => {
        // A disabled field skips its rules, so Save would send the value and the server would refuse it.
        webhookServiceMock.webhooks.set([
          { ...STORED_WEBHOOK, verify_tls: false, tls_ca_bundle: `/${"p".repeat(1024)}` }
        ]);
        await flush();

        expect(component.webhookForm.tls_ca_bundle().disabled()).toBe(false);
        expect(component.canSave).toBe(false);
        expect(errorTextOf("CA bundle")).toContain("At most 1024 characters.");

        component.webhookModel.update((m) => ({ ...m, tls_ca_bundle: `/${"p".repeat(1023)}` }));
        await flush();

        expect(component.webhookForm.tls_ca_bundle().disabled()).toBe(true);
        expect(component.canSave).toBe(true);
      });

      it.each([
        ["basic", { username: "u".repeat(256) }, "Username", "At most 255 characters."],
        ["mtls", { client_certificate: `/${"c".repeat(1024)}` }, "Client certificate", "At most 1024 characters."],
        [
          "mtls",
          { client_certificate: "/etc/privacyidea/client.pem", client_key: `/${"k".repeat(1024)}` },
          "Client key",
          "At most 1024 characters."
        ]
      ] as const)(
        "names the authentication type %p of a hidden field that is too long",
        async (authType, stored, label, message) => {
          // The stored webhook uses header authentication, so the fields of the other types are hidden. The form
          // saves them too, and the server refuses the long value.
          webhookServiceMock.webhooks.set([{ ...STORED_WEBHOOK, ...stored }]);
          await flush();

          expect(component.hiddenAuthTypeTooLong()).toBe(authType);
          expect(component.canSave).toBe(false);
          expect(fixture.nativeElement.textContent).toContain(
            `A field of the authentication type ${authType} is too long. Select ${authType} to shorten it.`
          );

          component.webhookModel.update((m) => ({ ...m, auth_type: authType }));
          await flush();

          expect(component.hiddenAuthTypeTooLong()).toBeNull();
          expect(errorTextOf(label)).toContain(message);
          expect(component.canSave).toBe(false);
        }
      );

      it("refuses a stored header name that is too long", async () => {
        webhookServiceMock.webhooks.set([
          { ...STORED_WEBHOOK, auth_type: "none", headers: { ["X".repeat(256)]: "v" }, secret_headers: [] }
        ]);
        await flush();

        expect(component.headerNameErrors()).toEqual(["tooLong"]);
        expect(component.canSave).toBe(false);
        expect(fixture.nativeElement.querySelector("#webhook-header-error-0")?.textContent).toContain(
          "A header name can have at most 255 characters."
        );
      });
    });
  });

  describe("request body after a change of the secret flag", () => {
    // Runs the real WebhookService, so the test reads the body that goes to POST /webhook/siem.
    let httpMock: HttpTestingController;
    const webhookUrl = `${environment.proxyUrl}/webhook/`;

    beforeEach(async () => {
      await TestBed.configureTestingModule({
        imports: [NewWebhookComponent],
        providers: [
          provideHttpClient(),
          provideHttpClientTesting(),
          provideRouter([]),
          { provide: ActivatedRoute, useValue: { paramMap: of(convertToParamMap({ identifier: "siem" })) } },
          WebhookService,
          { provide: ContentService, useClass: MockContentService },
          { provide: NotificationService, useClass: MockNotificationService },
          { provide: PendingChangesService, useClass: MockPendingChangesService },
          { provide: DialogService, useClass: MockDialogService },
          { provide: AuthService, useClass: MockAuthService }
        ]
      }).compileComponents();

      const authService = TestBed.inject(AuthService) as unknown as MockAuthService;
      authService.authData.set({ ...MockAuthService.MOCK_AUTH_DATA, rights: WRITE_RIGHTS });
      (TestBed.inject(ContentService) as unknown as MockContentService).routeUrl.set(
        ROUTE_PATHS.EXTERNAL_SERVICES_WEBHOOKS
      );
      httpMock = TestBed.inject(HttpTestingController);
      router = TestBed.inject(Router);
      jest.spyOn(router, "navigateByUrl").mockResolvedValue(true);
      fixture = TestBed.createComponent(NewWebhookComponent);
      component = fixture.componentInstance;
      fixture.detectChanges();
      TestBed.tick();
      httpMock.expectOne({ method: "GET", url: webhookUrl }).flush(MockPiResponse.fromValue([STORED_WEBHOOK]));
      await flush();
    });

    /** Saves the form and returns the body of the POST request. */
    const postedBody = async (): Promise<Record<string, unknown>> => {
      const saving = component.save();
      const request = httpMock.expectOne({ method: "POST", url: `${webhookUrl}siem` });
      const body = request.request.body as Record<string, unknown>;
      request.flush(MockPiResponse.fromValue(1));
      expect(await saving).toBe(true);
      return body;
    };

    it.each([
      ["turned off", [false], undefined, ""],
      ["turned off, then a value typed", [false], "new-key", "new-key"],
      ["turned off and on again", [false, true], undefined, WEBHOOK_CENSORED],
      ["turned off, a value typed, then turned on again", [false, true], "new-key", "new-key"]
    ])("sends the stored secret header with the flag %s", async (_, flags, typed, expectedValue) => {
      expect(component.headers()[0]).toEqual(expect.objectContaining({ key: "X-Api-Key", value: WEBHOOK_CENSORED }));
      component.setHeaderSecret(0, flags[0]);
      if (typed !== undefined) {
        component.updateHeader(0, { value: typed });
      }
      if (flags.length > 1) {
        component.setHeaderSecret(0, flags[1]);
      }

      const body = await postedBody();

      const secret = flags[flags.length - 1];
      expect(body["header.X-Api-Key"]).toBe(expectedValue);
      expect(body["secret.header.X-Api-Key"]).toBe(secret ? "1" : undefined);
      expect(body["header.X-Source"]).toBe("privacyidea");
      expect(body["secret.header.X-Source"]).toBeUndefined();
    });
  });

  describe("without webhook_write", () => {
    beforeEach(async () => {
      await setUp("siem", ["webhook_read"]);
    });

    const buttonNamed = (label: string): HTMLButtonElement | undefined =>
      Array.from<HTMLButtonElement>(fixture.nativeElement.querySelectorAll("button")).find((button) =>
        (button.textContent ?? "").includes(label)
      );

    it("offers neither save nor the test call, which both need webhook_write", () => {
      expect(component.canSave).toBe(false);
      expect(component.canTest()).toBe(false);
      expect(buttonNamed("Save")?.disabled).toBe(true);
      expect(buttonNamed("Send test request")).toBeUndefined();
    });

    it("does not post the webhook", async () => {
      expect(await component.save()).toBe(false);
      expect(webhookServiceMock.postWebhook).not.toHaveBeenCalled();
    });
  });
});
