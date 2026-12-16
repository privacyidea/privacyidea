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
import { HttpClient, HttpParams, httpResource, HttpResourceRef } from "@angular/common/http";
import { inject, Injectable, linkedSignal, LOCALE_ID, signal, WritableSignal } from "@angular/core";
import { PiResponse } from "@app/app.component";
import { environment } from "@env/environment";
import { AuthService, AuthServiceInterface } from "@services/auth/auth.service";
import { ContentService, ContentServiceInterface } from "@services/content/content.service";
import { NotificationService, NotificationServiceInterface } from "@services/notification/notification.service";
import { pluralize } from "@utils/i18n.utils";
import { reloadOnNavigation } from "@utils/reload-on-navigation.utils";
import { lastValueFrom } from "rxjs";

export type ApiClientStatus = "active" | "suspended";

export interface ApiClient {
  id: string;
  display_name: string;
  client_type: string;
  key_id: string;
  status: ApiClientStatus;
  created_at: string;
  last_used_at: string | null;
}

export interface RememberedDevice {
  device_id: string;
  client_id: string;
  /** Only in the listing of a user's devices, which spans several clients */
  client_name?: string | null;
  client_type?: string | null;
  resolver: string;
  user_id: string;
  realm: string;
  user: string | null;
  ip_address: string | null;
  user_agent: string | null;
  created_at: string;
  last_used_at: string | null;
  expires_at: string;
}

export interface IssuedApiKey {
  displayName: string;
  apiKey: string;
}

/** The code of the backend's PolicyError, a request the admin's policies do not allow */
export const POLICY_ERROR_CODE = 303;
/** The code of the backend's ParameterError, a request the backend understood but rejects as invalid */
export const PARAMETER_ERROR_CODE = 905;

/** A failed listing of remembered devices, after the service has notified the user of it */
export class RememberedDevicesLoadError extends Error {
  constructor(
    readonly status: number,
    // The privacyIDEA error code from the response, undefined when the response carries none
    readonly code?: number
  ) {
    super("remembered-devices-load-failed");
  }
}

export interface RememberedDevicesPage {
  devices: RememberedDevice[];
  count: number;
  prev: number | null;
  next: number | null;
}

/** The columns the listing of a client's remembered devices can be sorted by */
export type RememberedDeviceSortColumn =
  | "realm"
  | "created_at"
  | "last_used_at"
  | "expires_at"
  | "ip_address"
  | "user_agent";

export interface ClientRememberedDevicesQuery {
  page?: number;
  pageSize?: number;
  realm?: string;
  // Matched exactly, and only within `realm`
  username?: string;
  // `*` is a wildcard
  ipAddress?: string;
  // `*` is a wildcard, which also makes the match case-insensitive
  userAgent?: string;
  sortBy?: RememberedDeviceSortColumn;
  sortDir?: "asc" | "desc";
}

export interface ApiClientServiceInterface {
  apiClientResource: HttpResourceRef<PiResponse<ApiClient[]> | undefined>;
  apiClients: WritableSignal<ApiClient[]>;
  lastIssuedKey: WritableSignal<IssuedApiKey | null>;
  rememberedDevicesReloadTrigger: WritableSignal<number>;

  reloadRememberedDevices(): void;

  dismissIssuedKey(): void;

  createClient(displayName: string, clientType: string): Promise<void>;

  updateClient(id: string, patch: { display_name?: string; status?: ApiClientStatus }): Promise<void>;

  rotateClient(id: string, displayName: string): Promise<void>;

  deleteClient(id: string): Promise<void>;

  getRememberedDevices(clientId: string, query?: ClientRememberedDevicesQuery): Promise<RememberedDevicesPage>;

  getUserRememberedDevices(
    user: string,
    realm: string,
    options?: { page?: number; pageSize?: number }
  ): Promise<RememberedDevicesPage>;

  revokeDevice(clientId: string, deviceId: string): Promise<void>;

  revokeAllForClient(clientId: string, options?: { realm?: string; user?: string }): Promise<number>;

  revokeAllForUser(user: string, realm: string): Promise<number>;
}

@Injectable()
export class ApiClientService implements ApiClientServiceInterface {
  private readonly authService: AuthServiceInterface = inject(AuthService);
  private readonly contentService: ContentServiceInterface = inject(ContentService);
  private readonly notificationService: NotificationServiceInterface = inject(NotificationService);
  private readonly http = inject(HttpClient);
  private readonly localeId: string = inject(LOCALE_ID);

  private readonly clientsBaseUrl = environment.proxyUrl + "/clients/";

  apiClientResource = httpResource<PiResponse<ApiClient[]>>(() => {
    if (this.authService.isSelfServiceUser()) return undefined;
    if (!this.contentService.onApiClients() || !this.authService.actionAllowed("api_client_list")) return undefined;
    return {
      url: this.clientsBaseUrl,
      method: "GET",
      headers: this.authService.getHeaders()
    };
  });

  constructor() {
    reloadOnNavigation(this.apiClientResource);
  }

  apiClients: WritableSignal<ApiClient[]> = linkedSignal({
    source: () => ({
      value: this.apiClientResource.hasValue() ? this.apiClientResource.value() : undefined,
      isLoading: this.apiClientResource.isLoading(),
      error: this.apiClientResource.error()
    }),
    computation: (source, previous) => {
      if (source.error) return [];
      const value = source.value?.result?.value;
      if (!value) return source.isLoading ? (previous?.value ?? []) : [];
      return value;
    }
  });

  lastIssuedKey: WritableSignal<IssuedApiKey | null> = signal(null);

  rememberedDevicesReloadTrigger: WritableSignal<number> = signal(0);

  reloadRememberedDevices(): void {
    this.rememberedDevicesReloadTrigger.update((trigger) => trigger + 1);
  }

  dismissIssuedKey(): void {
    this.lastIssuedKey.set(null);
  }

  async createClient(displayName: string, clientType: string): Promise<void> {
    const request = this.http.post<PiResponse<ApiClient & { api_key: string }>>(
      this.clientsBaseUrl,
      { display_name: displayName, client_type: clientType },
      { headers: this.authService.getHeaders() }
    );
    return lastValueFrom(request)
      .then((response) => {
        const value = response.result?.value;
        if (value) {
          this.lastIssuedKey.set({ displayName: value.display_name, apiKey: value.api_key });
        }
        this.notificationService.success(
          $localize`:@@apiClient.successfullyCreatedApiClient:Successfully created API client: ${displayName}:NAME:.`
        );
        this.apiClientResource.reload();
      })
      .catch((error) => {
        const message = error.error?.result?.error?.message || "";
        this.notificationService.error(
          $localize`:@@apiClient.failedToCreateApiClient:Failed to create API client. ${message}:MESSAGE:`
        );
        throw new Error("create-failed");
      });
  }

  async updateClient(id: string, patch: { display_name?: string; status?: ApiClientStatus }): Promise<void> {
    const request = this.http.patch<PiResponse<ApiClient>>(`${this.clientsBaseUrl}${encodeURIComponent(id)}`, patch, {
      headers: this.authService.getHeaders()
    });
    return lastValueFrom(request)
      .then(() => {
        this.notificationService.success(
          $localize`:@@apiClient.successfullySavedApiClient:Successfully saved API client.`
        );
        this.apiClientResource.reload();
      })
      .catch((error) => {
        const message = error.error?.result?.error?.message || "";
        this.notificationService.error(
          $localize`:@@apiClient.failedToSaveApiClient:Failed to save API client. ${message}:MESSAGE:`
        );
        throw new Error("update-failed");
      });
  }

  async rotateClient(id: string, displayName: string): Promise<void> {
    const request = this.http.post<PiResponse<ApiClient & { api_key: string }>>(
      `${this.clientsBaseUrl}${encodeURIComponent(id)}/rotate`,
      {},
      { headers: this.authService.getHeaders() }
    );
    return lastValueFrom(request)
      .then((response) => {
        const value = response.result?.value;
        if (value) {
          this.lastIssuedKey.set({ displayName: value.display_name, apiKey: value.api_key });
        }
        this.notificationService.success(
          $localize`:@@apiClient.successfullyRotatedApiKey:Successfully rotated the API key for: ${displayName}:NAME:.`
        );
        this.apiClientResource.reload();
      })
      .catch((error) => {
        const message = error.error?.result?.error?.message || "";
        this.notificationService.error(
          $localize`:@@apiClient.failedToRotateApiKey:Failed to rotate API key. ${message}:MESSAGE:`
        );
        throw new Error("rotate-failed");
      });
  }

  async deleteClient(id: string): Promise<void> {
    const request = this.http.delete<PiResponse<string>>(`${this.clientsBaseUrl}${encodeURIComponent(id)}`, {
      headers: this.authService.getHeaders()
    });
    return lastValueFrom(request)
      .then(() => {
        this.notificationService.success(
          $localize`:@@apiClient.successfullyDeletedApiClient:Successfully deleted API client.`
        );
        this.apiClientResource.reload();
      })
      .catch((error) => {
        const message = error.error?.result?.error?.message || "";
        this.notificationService.error(
          $localize`:@@apiClient.failedToDeleteApiClient:Failed to delete API client. ${message}:MESSAGE:`
        );
        throw new Error("delete-failed");
      });
  }

  async getRememberedDevices(clientId: string, query?: ClientRememberedDevicesQuery): Promise<RememberedDevicesPage> {
    let params = new HttpParams().set("page", query?.page ?? 1).set("pagesize", query?.pageSize ?? 50);
    const optionalParams: [string, string | undefined][] = [
      ["realm", query?.realm],
      ["username", query?.username],
      ["ip_address", query?.ipAddress],
      ["user_agent", query?.userAgent],
      ["sortby", query?.sortBy],
      ["sortdir", query?.sortDir]
    ];
    for (const [name, value] of optionalParams) {
      if (value) params = params.set(name, value);
    }
    return this.loadRememberedDevices(
      `${this.clientsBaseUrl}${encodeURIComponent(clientId)}/remembered_devices`,
      params
    );
  }

  async getUserRememberedDevices(
    user: string,
    realm: string,
    options?: { page?: number; pageSize?: number }
  ): Promise<RememberedDevicesPage> {
    const params = new HttpParams()
      .set("user", user)
      .set("realm", realm)
      .set("page", options?.page ?? 1)
      .set("pagesize", options?.pageSize ?? 50);
    return this.loadRememberedDevices(`${this.clientsBaseUrl}remembered_devices`, params);
  }

  private async loadRememberedDevices(url: string, params: HttpParams): Promise<RememberedDevicesPage> {
    const request = this.http.get<PiResponse<RememberedDevicesPage>>(url, {
      headers: this.authService.getHeaders(),
      params
    });
    return lastValueFrom(request)
      .then((response) => response.result?.value ?? { devices: [], count: 0, prev: null, next: null })
      .catch((error) => {
        const message = error.error?.result?.error?.message || "";
        this.notificationService.error(
          $localize`:@@apiClient.failedToLoadRememberedDevices:Failed to load remembered devices. ${message}:MESSAGE:`
        );
        throw new RememberedDevicesLoadError(error.status, error.error?.result?.error?.code);
      });
  }

  async revokeDevice(clientId: string, deviceId: string): Promise<void> {
    const request = this.http.delete<PiResponse<string>>(
      `${this.clientsBaseUrl}${encodeURIComponent(clientId)}/remembered_devices/${encodeURIComponent(deviceId)}`,
      { headers: this.authService.getHeaders() }
    );
    return lastValueFrom(request)
      .then(() => {
        this.notificationService.success(
          $localize`:@@apiClient.successfullyRevokedRememberedDevice:Successfully revoked the remembered device.`
        );
      })
      .catch((error) => {
        const message = error.error?.result?.error?.message || "";
        this.notificationService.error(
          $localize`:@@apiClient.failedToRevokeRememberedDevice:Failed to revoke the remembered device. ${message}:MESSAGE:`
        );
        throw new Error("revoke-failed");
      });
  }

  async revokeAllForClient(clientId: string, options?: { realm?: string; user?: string }): Promise<number> {
    let params = new HttpParams();
    if (options?.realm) params = params.set("realm", options.realm);
    if (options?.user) params = params.set("user", options.user);
    return this.revokeRememberedDevices(
      `${this.clientsBaseUrl}${encodeURIComponent(clientId)}/remembered_devices`,
      params
    );
  }

  async revokeAllForUser(user: string, realm: string): Promise<number> {
    const params = new HttpParams().set("user", user).set("realm", realm);
    return this.revokeRememberedDevices(`${this.clientsBaseUrl}remembered_devices`, params);
  }

  private async revokeRememberedDevices(url: string, params: HttpParams): Promise<number> {
    const request = this.http.delete<PiResponse<number>>(url, { headers: this.authService.getHeaders(), params });
    return lastValueFrom(request)
      .then((response) => {
        const count = response.result?.value ?? 0;
        this.notificationService.success(
          pluralize(this.localeId, count, {
            one: $localize`:@@apiClient.revokedOneDevice:Revoked 1 remembered device.`,
            few: $localize`:@@apiClient.revokedDevicesFew:Revoked ${count}:COUNT: remembered devices.`,
            many: $localize`:@@apiClient.revokedDevicesMany:Revoked ${count}:COUNT: remembered devices.`,
            other: $localize`:@@apiClient.revokedDevices:Revoked ${count}:COUNT: remembered devices.`
          })
        );
        return count;
      })
      .catch((error) => {
        const message = error.error?.result?.error?.message || "";
        this.notificationService.error(
          $localize`:@@apiClient.failedToRevokeRememberedDevices:Failed to revoke remembered devices. ${message}:MESSAGE:`
        );
        throw new Error("revoke-all-failed");
      });
  }
}
