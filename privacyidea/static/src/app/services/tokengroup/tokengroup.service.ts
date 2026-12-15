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
import { effect, inject, Injectable, linkedSignal, WritableSignal } from "@angular/core";
import { PiResponse } from "@app/app.component";
import { environment } from "@env/environment";
import { AuthService, AuthServiceInterface } from "@services/auth/auth.service";
import { ContentService, ContentServiceInterface } from "@services/content/content.service";
import { NotificationService, NotificationServiceInterface } from "@services/notification/notification.service";
import { reloadOnNavigation } from "@utils/reload-on-navigation.utils";
import { lastValueFrom } from "rxjs";

type Tokengroups = Record<string, _Tokengroup>;

interface _Tokengroup {
  description: string;
  id: number;
}

export interface Tokengroup {
  groupname: string;
  description: string;
  id?: number;
}

export interface TokengroupServiceInterface {
  tokengroupResource: HttpResourceRef<PiResponse<Tokengroups> | undefined>;
  tokengroups: WritableSignal<Tokengroup[]>;

  postTokengroup(tokengroup: Tokengroup): Promise<void>;

  deleteTokengroup(groupname: string): Promise<void>;
}

@Injectable()
export class TokengroupService implements TokengroupServiceInterface {
  private readonly authService: AuthServiceInterface = inject(AuthService);
  private readonly contentService: ContentServiceInterface = inject(ContentService);
  private readonly notificationService: NotificationServiceInterface = inject(NotificationService);
  private readonly http = inject(HttpClient);

  private readonly tokengroupBaseUrl = environment.proxyUrl + "/tokengroup/";
  tokengroupResource = httpResource<PiResponse<Tokengroups>>(() => {
    if (!this.contentService.onExternalTokenGroups() || !this.authService.actionAllowed("tokengroup_list")) {
      return undefined;
    }
    return {
      url: this.tokengroupBaseUrl,
      method: "GET",
      headers: this.authService.getHeaders()
    };
  });
  tokengroups: WritableSignal<Tokengroup[]> = linkedSignal({
    source: () => ({
      value: this.tokengroupResource.hasValue() ? this.tokengroupResource.value() : undefined,
      isLoading: this.tokengroupResource.isLoading(),
      error: this.tokengroupResource.error()
    }),
    computation: (source, previous) => {
      if (source.error) return [];
      const value = source.value?.result?.value;
      if (!value) return source.isLoading ? (previous?.value ?? []) : [];
      return Object.entries(value).map(([groupname, { description, id }]) => ({
        groupname,
        description,
        id
      }));
    }
  });

  constructor() {
    reloadOnNavigation(this.tokengroupResource);
    effect(() => {
      this.notificationService.handleResourceError(this.tokengroupResource.error(), "tokengroups");
    });
  }

  async postTokengroup(tokengroup: Tokengroup): Promise<void> {
    const url = `${this.tokengroupBaseUrl}${encodeURIComponent(tokengroup.groupname)}`;
    const request = this.http.post<PiResponse<number>>(url, tokengroup, { headers: this.authService.getHeaders() });

    return lastValueFrom(request)
      .then(() => {
        this.notificationService.success($localize`:@@tokenGroup.successfullySaved:Successfully saved tokengroup.`);
        this.tokengroupResource.reload();
      })
      .catch((error) => {
        const message = error.error?.result?.error?.message || "";
        this.notificationService.error(
          $localize`:@@tokenGroup.failedSaveTokengroup:Failed to save tokengroup. ${message}:MESSAGE:`
        );
        throw new Error("post-failed");
      });
  }

  async deleteTokengroup(groupname: string): Promise<void> {
    const request = this.http.delete<PiResponse<number>>(`${this.tokengroupBaseUrl}${encodeURIComponent(groupname)}`, {
      headers: this.authService.getHeaders()
    });
    return lastValueFrom(request)
      .then(() => {
        this.notificationService.success(
          $localize`:@@tokenGroup.successfullyDeleted:Successfully deleted tokengroup: ${groupname}:GROUP:.`
        );
        this.tokengroupResource.reload();
      })
      .catch((error) => {
        const message = error.error?.result?.error?.message || "";
        this.notificationService.error(
          $localize`:@@tokenGroup.failedDeleteTokengroup:Failed to delete tokengroup. ${message}:MESSAGE:`
        );
        throw new Error("delete-failed");
      });
  }
}
