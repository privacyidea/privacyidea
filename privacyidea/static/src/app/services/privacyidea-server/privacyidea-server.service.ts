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
import { HttpClient, httpResource, HttpResourceRef } from "@angular/common/http";
import { computed, effect, inject, Injectable, Signal } from "@angular/core";
import { AuthService, AuthServiceInterface } from "@services/auth/auth.service";
import { ContentService, ContentServiceInterface } from "@services/content/content.service";

import { PiResponse } from "@app/app.component";
import { environment } from "@env/environment";
import { NotificationService, NotificationServiceInterface } from "@services/notification/notification.service";
import { reloadOnNavigation } from "@utils/reload-on-navigation.utils";
import { lastValueFrom } from "rxjs";

export interface PrivacyideaServer {
  identifier: string;
  id: string;
  name: string;
  url: string;
  tls: boolean;
  description?: string;
  username?: string;
  password?: string;
}

export type RemoteServer = PrivacyideaServer;

export type PrivacyideaServers = Record<string, PrivacyideaServer>;

export interface PrivacyideaServerServiceInterface {
  remoteServerResource: HttpResourceRef<PiResponse<PrivacyideaServers> | undefined>;
  readonly remoteServerOptions: Signal<PrivacyideaServer[]>;
  readonly canListRemoteServers: Signal<boolean>;

  postPrivacyideaServer(server: PrivacyideaServer): Promise<void>;

  deletePrivacyideaServer(identifier: string): Promise<void>;

  testPrivacyideaServer(params: PrivacyideaServer): Promise<boolean>;
}

@Injectable()
export class PrivacyideaServerService implements PrivacyideaServerServiceInterface {
  private readonly authService: AuthServiceInterface = inject(AuthService);
  private readonly contentService: ContentServiceInterface = inject(ContentService);
  private readonly notificationService: NotificationServiceInterface = inject(NotificationService);
  private readonly http = inject(HttpClient);

  readonly privacyideaServerBaseUrl = environment.proxyUrl + "/privacyideaserver/";
  readonly canListRemoteServers = computed<boolean>(
    () => !this.authService.isSelfServiceUser() && this.authService.actionAllowed("privacyideaserver_read")
  );

  remoteServerResource = httpResource<PiResponse<PrivacyideaServers>>(() => {
    // On the enrollment pages only the remote token type uses the list, and /privacyideaserver/ answers 403
    // without privacyideaserver_read.
    const onPageUsingTheList =
      this.contentService.onExternalPrivacyIdea() ||
      (this.contentService.onTokenEnrollmentLikely() && this.authService.actionAllowed("enrollREMOTE"));
    if (!onPageUsingTheList || !this.canListRemoteServers()) {
      return undefined;
    }
    return {
      url: this.privacyideaServerBaseUrl,
      method: "GET",
      headers: this.authService.getHeaders()
    };
  });
  remoteServerOptions = computed<PrivacyideaServer[]>(() => {
    if (!this.remoteServerResource.hasValue()) return [];
    const res = this.remoteServerResource.value();
    const values = res?.result?.value;
    if (values) {
      // remote.server_id takes the database id, not the identifier.
      return Object.entries(values).map(([identifier, server]) => ({
        ...server,
        identifier,
        id: String(server.id),
        name: identifier
      }));
    }
    return [];
  });

  constructor() {
    reloadOnNavigation(this.remoteServerResource);
    effect(() => {
      this.notificationService.handleResourceError(this.remoteServerResource.error(), "privacyIDEA servers");
    });
  }

  async postPrivacyideaServer(server: PrivacyideaServer): Promise<void> {
    const url = `${this.privacyideaServerBaseUrl}${encodeURIComponent(server.identifier)}`;
    const request = this.http.post<PiResponse<boolean>>(url, server, { headers: this.authService.getHeaders() });

    return lastValueFrom(request)
      .then(() => {
        this.notificationService.success(
          $localize`:@@piServer.successfullySaved:Successfully saved privacyIDEA server.`
        );
        this.remoteServerResource.reload();
      })
      .catch((error) => {
        const message = error.error?.result?.error?.message || "";
        this.notificationService.error(
          $localize`:@@piServer.failedSavePrivacyidea:Failed to save privacyIDEA server. ${message}:MESSAGE:`
        );
        throw new Error("post-failed");
      });
  }

  async deletePrivacyideaServer(identifier: string): Promise<void> {
    const request = this.http.delete<PiResponse<boolean>>(
      `${this.privacyideaServerBaseUrl}${encodeURIComponent(identifier)}`,
      {
        headers: this.authService.getHeaders()
      }
    );
    return lastValueFrom(request)
      .then(() => {
        this.notificationService.success(
          $localize`:@@piServer.successfullyDeleted:Successfully deleted privacyIDEA server: ${identifier}:IDENTIFIER:.`
        );
        this.remoteServerResource.reload();
      })
      .catch((error) => {
        const message = error.error?.result?.error?.message || "";
        this.notificationService.error(
          $localize`:@@piServer.failedDeletePrivacyidea:Failed to delete privacyIDEA server. ${message}:MESSAGE:`
        );
        throw new Error("delete-failed");
      });
  }

  async testPrivacyideaServer(params: PrivacyideaServer): Promise<boolean> {
    const url = `${this.privacyideaServerBaseUrl}test_request`;
    const request = this.http.post<PiResponse<boolean>>(url, params, { headers: this.authService.getHeaders() });
    return lastValueFrom(request)
      .then((res) => {
        if (res?.result?.value) {
          this.notificationService.success($localize`:@@piServer.testRequestSuccessful:Test request successful.`);
          return true;
        }
        this.notificationService.error($localize`:@@piServer.testRequestFailed:Test request failed.`);
        return false;
      })
      .catch((error) => {
        const message = error.error?.result?.error?.message || "";
        this.notificationService.error(
          $localize`:@@piServer.failedSendTest:Failed to send test request. ${message}:MESSAGE:`
        );
        return false;
      });
  }
}
