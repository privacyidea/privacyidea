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
import { HttpClient, HttpErrorResponse, httpResource, HttpResourceRef } from "@angular/common/http";
import { computed, effect, inject, Injectable, Signal } from "@angular/core";
import { PiResponse } from "@app/app.component";
import { environment } from "@env/environment";
import { AuthService, AuthServiceInterface } from "@services/auth/auth.service";
import { ContentService, ContentServiceInterface } from "@services/content/content.service";
import { NotificationService, NotificationServiceInterface } from "@services/notification/notification.service";
import { lastValueFrom, Observable } from "rxjs";

/**
 * The placeholder the API sends in place of a stored secret, and the value to send back to keep
 * that secret unchanged. An empty string clears it; anything else replaces it. Mirrors CENSORED in
 * privacyidea.lib.crypto.
 */
export const WEBHOOK_CENSORED = "__CENSORED__";

export type WebhookAuthType = "none" | "basic" | "header" | "mtls";
export type WebhookHttpMethod = "GET" | "POST" | "PUT" | "PATCH";

export const WEBHOOK_AUTH_TYPES: readonly WebhookAuthType[] = ["none", "basic", "header", "mtls"];
export const WEBHOOK_HTTP_METHODS: readonly WebhookHttpMethod[] = ["GET", "POST", "PUT", "PATCH"];

export const WEBHOOK_JSON = "application/json";
export const WEBHOOK_FORM_URLENCODED = "application/x-www-form-urlencoded";
export const WEBHOOK_XML = "application/xml";
export const WEBHOOK_TEXT_XML = "text/xml";

/** The content types offered in the editor; any valid MIME type may be typed instead. */
export const WEBHOOK_CONTENT_TYPES: readonly string[] = [WEBHOOK_JSON, WEBHOOK_FORM_URLENCODED];

/**
 * The content types whose placeholder values `encode_values` encodes: URL-encoded for a form, escaped as the
 * content of a JSON string for JSON, and escaped for XML text for XML. The setting also applies to every content
 * type with one of the {@link WEBHOOK_ENCODED_SUFFIXES}. For any other content type the setting has no effect.
 */
export const WEBHOOK_ENCODED_CONTENT_TYPES: readonly string[] = [
  WEBHOOK_FORM_URLENCODED,
  WEBHOOK_JSON,
  // Other JSON types, line-delimited JSON included
  "text/json",
  "application/x-json",
  "application/x-ndjson",
  "application/jsonl",
  "application/x-jsonlines",
  WEBHOOK_XML,
  WEBHOOK_TEXT_XML
];

/**
 * The suffixes of the media types that the server encodes like JSON or XML, for example application/vnd.api+json
 * or application/atom+xml.
 */
export const WEBHOOK_ENCODED_SUFFIXES: readonly string[] = ["+json", "+xml"];

/**
 * The content type that the endpoint receives: the value of a configured Content-Type header, else the content type
 * setting. The encoding of the placeholder values follows it, so the editor offers `encode_values` for it.
 */
export function effectiveContentType(contentType: string, headers: readonly { key: string; value: string }[]): string {
  // The server sends the content type setting only if no Content-Type header is configured, and header names
  // compare without case. An empty header counts too, as the endpoint receives it. A secret value is not known
  // here, so such a header does not count.
  const header = headers.find(
    (row) => row.key.trim().toLowerCase() === "content-type" && row.value !== WEBHOOK_CENSORED
  );
  return header ? header.value : contentType;
}

/**
 * True when `encode_values` applies to a content type. Only the media type counts: the part before a parameter
 * such as "; charset=utf-8", trimmed and compared in lower case, as the server compares it.
 */
export function encodesPlaceholderValues(contentType: string): boolean {
  const mediaType = contentType.split(";")[0].trim().toLowerCase();
  if (WEBHOOK_ENCODED_CONTENT_TYPES.includes(mediaType)) {
    return true;
  }
  // A suffix belongs to the subtype, so it counts only after the "/" of the media type.
  return mediaType.includes("/") && WEBHOOK_ENCODED_SUFFIXES.some((suffix) => mediaType.endsWith(suffix));
}

/**
 * A webhook definition as GET /webhook/ returns it. The endpoint belongs to the object (URL, method,
 * auth, headers, TLS, proxy, timeout); the payload belongs to the call site, so `default_payload` is
 * only the body used when the caller supplies none.
 */
export interface Webhook {
  id?: number;
  identifier: string;
  description?: string;
  url: string;
  http_method: WebhookHttpMethod;
  content_type: string;
  default_payload?: string | null;
  auth_type: WebhookAuthType;
  username?: string;
  password?: string;
  verify_tls: boolean;
  tls_ca_bundle?: string;
  client_certificate?: string;
  client_key?: string;
  client_key_password?: string;
  http_proxy?: string;
  https_proxy?: string;
  timeout: number;
  /**
   * Whether the values that replace the placeholders of a plain-text payload are encoded for the content type:
   * URL-encoded for application/x-www-form-urlencoded, so a value with & or = stays one field, escaped as JSON
   * string content for a JSON type, so a value with a quote stays one string, and escaped for XML text for an XML
   * type, so a value with < or & adds no element. {@link encodesPlaceholderValues} names the content types. No
   * effect for another content type.
   */
  encode_values: boolean;
  headers: Record<string, string>;
  /**
   * Names of the headers whose values are stored encrypted. Sent back as `secret.header.*` so a
   * round-trip does not rewrite an encrypted header in clear text.
   */
  secret_headers: string[];
}

/** What POST /webhook/<identifier>/test reports; a failed delivery is still HTTP 200. */
export interface WebhookTestResult {
  success: boolean;
  status_code: number | null;
  response: string;
  error: string | null;
}

export interface WebhookServiceInterface {
  webhookResource: HttpResourceRef<PiResponse<Webhook[]> | undefined>;
  readonly webhooks: Signal<Webhook[]>;
  readonly webhookIdentifiers: Signal<string[]>;

  postWebhook(webhook: Webhook, headerRenames?: Record<string, string>): Promise<void>;

  testWebhook(identifier: string, payload?: string): Promise<WebhookTestResult | null>;

  deleteWebhook(identifier: string): Promise<void>;

  listWebhooks(): Observable<PiResponse<Webhook[]>>;
}

@Injectable()
export class WebhookService implements WebhookServiceInterface {
  readonly webhookBaseUrl = environment.proxyUrl + "/webhook/";
  readonly webhooks = computed<Webhook[]>(() => {
    if (!this.webhookResource.hasValue()) return [];
    return this.webhookResource.value()?.result?.value ?? [];
  });
  readonly webhookIdentifiers = computed<string[]>(() => this.webhooks().map((webhook) => webhook.identifier));
  private readonly authService: AuthServiceInterface = inject(AuthService);
  private readonly contentService: ContentServiceInterface = inject(ContentService);
  readonly webhookResource = httpResource<PiResponse<Webhook[]>>(() => {
    // Conditional access appears in this list because its WEBHOOK stage action picks the webhook that
    // is fired from these identifiers, the way the email actions pick an SMTP server; the event page
    // because the WebHook handler picks one the same way, and shows its URL and content type.
    const onPageUsingTheList =
      this.contentService.onExternalWebhook() ||
      this.contentService.onConditionalAccess() ||
      this.contentService.onEvents();
    // /webhook/ itself requires webhook_read, so this guard skips the request rather than letting it 403; only
    // the Webhooks menu entry is gated on that right, so pages that merely consume the list need this check too.
    if (!onPageUsingTheList || !this.authService.actionAllowed("webhook_read")) {
      return undefined;
    }
    return {
      url: `${this.webhookBaseUrl}`,
      method: "GET",
      headers: this.authService.getHeaders()
    };
  });
  private readonly notificationService: NotificationServiceInterface = inject(NotificationService);
  private readonly http = inject(HttpClient);

  constructor() {
    effect(() => {
      this.notificationService.handleResourceError(this.webhookResource.error(), "webhooks");
    });
  }

  /**
   * Flatten a webhook into the parameters POST /webhook/<identifier> expects: the headers go out as
   * `header.<name>`, their secret flags as `secret.header.<name>`, and `clear_headers` is what says
   * "remove the last one" - with no `header.*` parameter at all the server keeps the stored set,
   * so an emptied header table would otherwise be a silent no-op. The other fields, `encode_values`
   * included, go out as they are: the request body is JSON, so a boolean stays a boolean.
   *
   * The one exception is a password that the authentication type does not use: `password` without basic
   * authentication and `client_key_password` without mTLS go out empty, which clears them on the server. The
   * editor shows each of them only for its own type, so otherwise it sends back the `__CENSORED__` placeholder of
   * a password that is not on screen. The server reads that as "keep the stored password" and then refuses a
   * change of the URL, with no field on screen to enter the password again.
   */
  private static toRequestBody(webhook: Webhook, headerRenames?: Record<string, string>): Record<string, unknown> {
    // `id` is the database key the list carries; the endpoint takes the identifier from the path.
    const { headers, secret_headers, id: __, ...rest } = webhook;
    const body: Record<string, unknown> = { ...rest };
    if (webhook.auth_type !== "basic") {
      body["password"] = "";
    }
    if (webhook.auth_type !== "mtls") {
      body["client_key_password"] = "";
    }
    const names = Object.keys(headers ?? {});
    for (const name of names) {
      body[`header.${name}`] = headers[name];
      if ((secret_headers ?? []).includes(name)) {
        body[`secret.header.${name}`] = "1";
      }
    }
    for (const [newName, oldName] of Object.entries(headerRenames ?? {})) {
      if (newName !== oldName && names.includes(newName)) {
        body[`rename.header.${newName}`] = oldName;
      }
    }
    if (names.length === 0) {
      body["clear_headers"] = true;
    }
    return body;
  }

  /**
   * @param headerRenames new header name -> the name it is stored under. A header is addressed by
   *   its name, so without this a rename is a delete plus a create - and the editor never holds a
   *   secret header's value, only the `__CENSORED__` placeholder, which means "keep what is stored
   *   under this name". Only the client knows a rename happened, so only it can say so.
   */
  async postWebhook(webhook: Webhook, headerRenames?: Record<string, string>): Promise<void> {
    const url = `${this.webhookBaseUrl}${encodeURIComponent(webhook.identifier)}`;
    const request = this.http.post<PiResponse<number>>(url, WebhookService.toRequestBody(webhook, headerRenames), {
      headers: this.authService.getHeaders()
    });

    try {
      await lastValueFrom(request);
      this.notificationService.success($localize`:@@webhook.successfullySaved:Successfully saved webhook.`);
      this.webhookResource.reload();
    } catch (error) {
      const message = (error as HttpErrorResponse).error?.result?.error?.message || "";
      this.notificationService.error($localize`:@@webhook.failedSave:Failed to save webhook. ${message}:MESSAGE:`);
      throw new Error("post-failed", { cause: error });
    }
  }

  /**
   * Fire the stored webhook once. A webhook that answers with an error is not an API error: the
   * request succeeds and the result carries `success: false` with the reason, which is reported
   * here rather than thrown. `null` means the request itself failed (no webhook, no right).
   */
  async testWebhook(identifier: string, payload?: string): Promise<WebhookTestResult | null> {
    const url = `${this.webhookBaseUrl}${encodeURIComponent(identifier)}/test`;
    const body = payload ? { payload } : {};
    const request = this.http.post<PiResponse<WebhookTestResult>>(url, body, {
      headers: this.authService.getHeaders()
    });
    try {
      const res = await lastValueFrom(request);
      const result = res?.result?.value ?? null;
      if (result?.success) {
        this.notificationService.success(
          $localize`:@@webhook.testSucceeded:The endpoint answered with status ${result.status_code}:STATUS:.`
        );
      } else {
        this.notificationService.error(
          $localize`:@@webhook.testFailed:The webhook failed: ${result?.error || result?.status_code || ""}:REASON:`
        );
      }
      return result;
    } catch (error) {
      const message = (error as HttpErrorResponse).error?.result?.error?.message || "";
      this.notificationService.error($localize`:@@webhook.failedTest:Could not test the webhook. ${message}:MESSAGE:`);
      return null;
    }
  }

  async deleteWebhook(identifier: string): Promise<void> {
    const request = this.http.delete<PiResponse<number>>(`${this.webhookBaseUrl}${encodeURIComponent(identifier)}`, {
      headers: this.authService.getHeaders()
    });
    try {
      await lastValueFrom(request);
      this.notificationService.success(
        $localize`:@@webhook.successfullyDeleted:Successfully deleted webhook: ${identifier}:IDENTIFIER:.`
      );
      this.webhookResource.reload();
    } catch (error) {
      const message = (error as HttpErrorResponse).error?.result?.error?.message || "";
      this.notificationService.error($localize`:@@webhook.failedDelete:Failed to delete webhook. ${message}:MESSAGE:`);
      throw new Error("delete-failed", { cause: error });
    }
  }

  listWebhooks(): Observable<PiResponse<Webhook[]>> {
    return this.http.get<PiResponse<Webhook[]>>(this.webhookBaseUrl, {
      headers: this.authService.getHeaders()
    });
  }
}
