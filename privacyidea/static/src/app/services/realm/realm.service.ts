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
import { computed, effect, inject, Injectable, Signal, signal, WritableSignal } from "@angular/core";
import { PiResponse } from "@app/app.component";
import { environment } from "@env/environment";
import { AuthService, AuthServiceInterface } from "@services/auth/auth.service";
import { ContentService, ContentServiceInterface } from "@services/content/content.service";
import { NotificationService, NotificationServiceInterface } from "@services/notification/notification.service";
import { reloadOnNavigation } from "@utils/reload-on-navigation.utils";
import { catchError, Observable, throwError } from "rxjs";

export type AdminRealms = string[];
export type Realms = Record<string, Realm>;

export const REALM_CUSTOM_ATTRIBUTES_ERROR_CODE = 908;
export const REALM_CA_POLICY_REFERENCE_ERROR_CODE = 909;

export interface Realm {
  default: boolean;
  id: number;
  option: string;
  resolver: RealmResolvers;
}

export interface ResolverDisplay {
  name: string;
  type: string;
  priority: number | null;
}

export interface ResolverGroup {
  nodeId: string;
  nodeLabel: string;
  resolvers: ResolverDisplay[];
}

export interface RealmRow {
  name: string;
  isDefault: boolean;
  resolverGroups: ResolverGroup[];
  resolversText: string;
}

export type RealmResolvers = RealmResolver[];

export interface RealmResolver {
  name: string;
  node: string;
  type: string;
  priority: number | null;
}

/**
 * Orders resolvers the way the backend searches them (get_ordered_resolvers): lowest priority number first,
 * a missing priority counts as 1000, equal priorities by name.
 */
export function compareResolverPriority(a: RealmResolver, b: RealmResolver): number {
  const byPriority = (a.priority || 1000) - (b.priority || 1000);
  if (byPriority !== 0) return byPriority;
  return a.name < b.name ? -1 : a.name > b.name ? 1 : 0;
}

export interface RealmServiceInterface {
  selectedRealms: WritableSignal<string[]>;
  realmResource: HttpResourceRef<PiResponse<Realms> | undefined>;
  realms: Signal<Realms>;
  realmOptions: Signal<string[]>;
  adminRealmResource: HttpResourceRef<PiResponse<AdminRealms> | undefined>;
  adminRealmOptions: Signal<string[]>;
  defaultRealmResource: HttpResourceRef<PiResponse<Realms> | undefined>;
  defaultRealm: Signal<string>;
  defaultRealmResolved: Signal<boolean>;
  noRealm: Signal<boolean>;

  createRealm(
    realm: string,
    nodeId: string,
    resolvers: { name: string; priority?: number | null }[]
  ): Observable<PiResponse<number>>;

  deleteRealm(
    realm: string,
    deleteCustomAttributes?: boolean,
    confirmCaPolicies?: boolean
  ): Observable<PiResponse<number>>;

  setDefaultRealm(realm: string): Observable<PiResponse<number>>;
}

@Injectable()
export class RealmService implements RealmServiceInterface {
  private readonly authService: AuthServiceInterface = inject(AuthService);
  private readonly contentService: ContentServiceInterface = inject(ContentService);
  private readonly notificationService: NotificationServiceInterface = inject(NotificationService);
  private readonly http = inject(HttpClient);
  private onAllowedRoute = computed(() => {
    return (
      this.contentService.onTokenDetails() ||
      this.contentService.onContainers() ||
      this.contentService.onContainersDetails() ||
      this.contentService.onTokens() ||
      this.contentService.onAnyUsersRoute() ||
      this.contentService.onContainersCreate() ||
      this.contentService.onTokensEnrollment() ||
      this.contentService.onTokensImport() ||
      this.contentService.onPolicies() ||
      this.contentService.onUserRealms() ||
      this.contentService.onAuthenticationLog() ||
      this.contentService.onLockedUsers() ||
      this.contentService.onAnyContainerTemplatesRoute() ||
      this.contentService.onDashboard()
    );
  });

  selectedRealms = signal<string[]>([]);

  realmResource = httpResource<PiResponse<Realms>>(() => {
    // Do not load the default realm for non-admin users.
    if (this.authService.role() === "user") {
      return undefined;
    }
    // Only load the default realm on relevant routes.
    if (!this.onAllowedRoute()) {
      return undefined;
    }

    return {
      url: environment.proxyUrl + "/realm/",
      method: "GET",
      headers: this.authService.getHeaders()
    };
  });

  realms = computed(() => {
    if (!this.realmResource.hasValue()) return {};
    const data = this.realmResource.value();
    return data?.result?.value || {};
  });

  realmOptions = computed(() => {
    const realms = this.realms();
    return realms ? Object.keys(realms) : [];
  });

  // adminRealmResource: HttpResourceRef<PiResponse<Realms, unknown> | undefined>;
  adminRealmResource = httpResource<PiResponse<AdminRealms>>(() => {
    // Do not load the default realm for non-admin users.
    if (this.authService.role() === "user") {
      return undefined;
    }
    // Only load the default realm on relevant routes.
    if (!this.onAllowedRoute()) {
      return undefined;
    }

    return {
      url: environment.proxyUrl + "/realm/superuser",
      method: "GET",
      headers: this.authService.getHeaders()
    };
  });
  adminRealmOptions: Signal<string[]> = computed(() => {
    if (!this.adminRealmResource.hasValue()) return [];
    const realms = this.adminRealmResource.value()?.result?.value;
    return realms ? realms : [];
  });

  defaultRealmResource = httpResource<PiResponse<Realms>>(() => {
    // Do not load the default realm for non-admin users.
    if (this.authService.role() === "user") {
      return undefined;
    }
    // Only load the default realm on relevant routes.
    if (!this.onAllowedRoute()) {
      return undefined;
    }

    return {
      url: environment.proxyUrl + "/defaultrealm",
      method: "GET",
      headers: this.authService.getHeaders()
    };
  });

  defaultRealm = computed<string>(() => {
    let defaultRealm = "";
    if (this.defaultRealmResource.hasValue()) {
      const data = this.defaultRealmResource.value();
      if (data?.result?.value) {
        defaultRealm = Object.keys(data.result?.value)[0] ?? "";
      }
    }
    return defaultRealm;
  });

  // False while the first default realm request is still in flight, so consumers can
  // avoid latching onto a provisional realm before the real default is known.
  // A reload keeps the known value, so it stays resolved and does not reset what consumers picked.
  defaultRealmResolved = computed<boolean>(
    () => this.defaultRealmResource.hasValue() || !this.defaultRealmResource.isLoading()
  );

  // True only once the realm list has been loaded and is empty, so it never fires on a provisional state.
  noRealm = computed<boolean>(
    () =>
      this.realmResource.hasValue() &&
      !this.realmResource.isLoading() &&
      this.realmOptions().length === 0 &&
      this.defaultRealmResolved()
  );

  constructor() {
    effect(() => {
      this.notificationService.handleResourceError(this.realmResource.error(), "realms");
    });

    effect(() => {
      this.notificationService.handleResourceError(this.defaultRealmResource.error(), "default realm");
    });

    effect(() => {
      this.notificationService.handleResourceError(this.adminRealmResource.error(), "admin realms");
    });

    reloadOnNavigation(this.realmResource, this.defaultRealmResource);
  }

  createRealm(
    realm: string,
    nodeId: string,
    resolvers: { name: string; priority?: number | null }[]
  ): Observable<PiResponse<number>> {
    let url: string;
    let body: Record<string, unknown>;

    if (!nodeId) {
      url = `${environment.proxyUrl}/realm/${encodeURIComponent(realm)}`;

      const resolverNames = resolvers.map((r) => r.name);
      body = {
        resolvers: resolverNames
      };

      resolvers.forEach((r) => {
        const num = Number(r.priority);
        if (r.priority !== null && r.priority !== undefined && !Number.isNaN(num)) {
          body[`priority.${r.name}`] = num;
        }
      });
    } else {
      url = `${environment.proxyUrl}/realm/${encodeURIComponent(realm)}/node/${nodeId}`;
      body = {
        resolver: resolvers.map((r) => {
          const base: { name: string; priority?: number } = { name: r.name };
          const num = Number(r.priority);
          if (r.priority !== null && r.priority !== undefined && !Number.isNaN(num)) {
            base.priority = num;
          }
          return base;
        })
      };
    }

    return this.http
      .post<PiResponse<number>>(url, body, {
        headers: this.authService.getHeaders()
      })
      .pipe(
        catchError((error) => {
          console.error("Failed to create realm.", error);
          const message = error.error?.result?.error?.message || "";
          this.notificationService.error(
            $localize`:@@realm.failedCreateRealm:Failed to create realm. ${message}:MESSAGE:`
          );
          return throwError(() => error);
        })
      );
  }

  deleteRealm(
    realm: string,
    deleteCustomAttributes = false,
    confirmCaPolicies = false
  ): Observable<PiResponse<number>> {
    const encodedRealm = encodeURIComponent(realm);
    const url = `${environment.proxyUrl}/realm/${encodedRealm}`;

    const params: Record<string, number> = {};
    if (deleteCustomAttributes) params["delete_custom_attributes"] = 1;
    if (confirmCaPolicies) params["confirm_ca_policies"] = 1;

    return this.http.delete<PiResponse<number>>(url, {
      headers: this.authService.getHeaders(),
      params
    });
  }

  setDefaultRealm(realm: string): Observable<PiResponse<number>> {
    const encodedRealm = encodeURIComponent(realm);
    const url = `${environment.proxyUrl}/defaultrealm/${encodedRealm}`;

    return this.http.post<PiResponse<number>>(url, {}, { headers: this.authService.getHeaders() }).pipe(
      catchError((error) => {
        console.error("Failed to set default realm.", error);
        const message = error.error?.result?.error?.message || "";
        this.notificationService.error(
          $localize`:@@realm.failedSetDefault:Failed to set default realm. ${message}:MESSAGE:`
        );
        return throwError(() => error);
      })
    );
  }
}
