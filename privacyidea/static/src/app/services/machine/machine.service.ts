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
import { computed, DOCUMENT, effect, inject, Injectable, linkedSignal, Signal, WritableSignal } from "@angular/core";
import { AuthService, AuthServiceInterface } from "@services/auth/auth.service";
import { ContentService, ContentServiceInterface } from "@services/content/content.service";
import { NotificationService, NotificationServiceInterface } from "@services/notification/notification.service";

import { PageEvent } from "@angular/material/paginator";
import { Sort } from "@angular/material/sort";
import { PiResponse } from "@app/app.component";
import { FilterValue } from "@core/models/filter_value/filter_value";
import { environment } from "@env/environment";
import {
  FilterableTableService,
  FilterableTableServiceInterface
} from "@services/table-utils/filterable-table-service";
import { TableUtilsService, TableUtilsServiceInterface } from "@services/table-utils/table-utils.service";
import { TokenService, TokenServiceInterface } from "@services/token/token.service";
import { buildFilterParams, filterParamsEqual } from "@utils/filter.utils";
import { NeedRegistry } from "@utils/need-registry.utils";
import { reloadOnNavigation } from "@utils/reload-on-navigation.utils";
import { catchError, Observable, shareReplay, throwError } from "rxjs";

export type TokenApplications = TokenApplication[];

export type AuthItemFields = Record<string, string>;
export type AuthItemResponse = Record<string, AuthItemFields[]>;

export type Machines = Machine[];

export interface Machine {
  hostname: string[];
  id: number;
  ip: string;
  resolver_name: string;
}

export interface TokenApplication {
  application: string;
  hostname: string;
  id: number;
  machine_id?: string;
  options: {
    service_id?: string;
    user?: string;
  };
  resolver?: string;
  serial: string;
  type: string;
}

export interface MachineServiceInterface extends FilterableTableServiceInterface {
  sshApiFilterKeys: string[];
  offlineApiFilterKeys: string[];
  machines: WritableSignal<Machines | undefined>;
  tokenApplications: Signal<TokenApplications | undefined>;
  readonly canListTokenApplications: Signal<boolean>;
  selectedApplicationType: WritableSignal<"ssh" | "offline">;
  isExactMatchKey(key: string): boolean;
  machinesResource: HttpResourceRef<PiResponse<Machines> | undefined>;
  useMachinesWhile(needed: Signal<boolean>): void;
  tokenApplicationResource: HttpResourceRef<PiResponse<TokenApplications> | undefined>;

  deleteAssignMachineToToken(args: {
    serial: string;
    application: string;
    mtid: string;
  }): Observable<PiResponse<number>>;

  postAssignMachineToToken(args: {
    service_id?: string;
    user?: string;
    serial: string;
    application: "ssh" | "offline";
    machineid: number;
    resolver: string;
    count?: number;
    rounds?: number;
  }): Observable<PiResponse<number>>;

  postTokenOption(
    hostname: string,
    machineid: string,
    resolver: string,
    serial: string,
    application: string,
    mtid: string,
    options: Record<string, string>
  ): Observable<PiResponse<{ added: number; deleted: number }>>;

  getAuthItem(challenge: string, hostname: string, application?: string): Observable<PiResponse<AuthItemResponse>>;

  postToken(
    hostname: string,
    machineid: string,
    resolver: string,
    serial: string,
    application: string
  ): Observable<PiResponse<number>>;

  getMachine(args: {
    hostname?: string;
    ip?: string;
    id?: string;
    resolver?: string;
    any?: string;
  }): Observable<PiResponse<Machines>>;

  deleteToken(serial: string, machineid: string, resolver: string, application: string): Observable<PiResponse<number>>;

  deleteTokenById(serial: string, application: string, mtid: string): Observable<PiResponse<number>>;

  getMachineTokens(args: { machineid: number; resolver: string }): Observable<PiResponse<TokenApplications>>;

  onPageEvent(event: PageEvent): void;

  onSortEvent($event: Sort): void;

  toggleFilter(filterKeyword: string): void;

  getFilterIconName(keyword: string): string;

  focusActiveInput(): void;
}

// The token types whose details show or change their machine attachments.
const TOKEN_TYPES_WITH_MACHINES = ["sshkey", "hotp", "passkey"];

@Injectable()
export class MachineService extends FilterableTableService implements MachineServiceInterface {
  private readonly authService: AuthServiceInterface = inject(AuthService);
  private readonly tableUtilsService: TableUtilsServiceInterface = inject(TableUtilsService);
  private readonly contentService: ContentServiceInterface = inject(ContentService);
  private readonly tokenService: TokenServiceInterface = inject(TokenService);
  private readonly document: Document = inject(DOCUMENT);
  private readonly http = inject(HttpClient);
  private readonly notificationService: NotificationServiceInterface = inject(NotificationService);

  private baseUrl = environment.proxyUrl + "/machine/";
  sshApiFilterKeys = ["serial", "service_id"];
  offlineApiFilterKeys = ["serial", "count", "rounds"];
  override readonly advancedApiFilterKeys = ["hostname", "machineid & resolver"];

  // The keyword list follows the application the token details page is showing.
  get apiFilterKeys(): string[] {
    return this.selectedApplicationType() === "ssh" ? this.sshApiFilterKeys : this.offlineApiFilterKeys;
  }

  selectedApplicationType = linkedSignal({
    source: this.tokenService.tokenDetailResource.value,
    computation: (tokenDetailResource) => {
      const tokenType = tokenDetailResource?.result?.value?.tokens[0]?.tokentype;
      if (tokenType === "hotp" || tokenType === "passkey") {
        return "offline";
      }
      return "ssh";
    }
  });

  readonly activeFilter: WritableSignal<FilterValue> = linkedSignal({
    source: () => ({
      selectedApplicationType: this.selectedApplicationType(),
      tokenDetailResource: this.tokenService.tokenDetailResource.hasValue()
        ? this.tokenService.tokenDetailResource.value()
        : undefined
    }),
    computation: (source) => {
      const tokenSerial = source.tokenDetailResource?.result?.value?.tokens[0]?.serial;
      if (!tokenSerial) {
        return new FilterValue();
      }
      return new FilterValue({ value: `serial:${tokenSerial}` });
    }
  });

  // Which keywords are wrapped in wildcards and which are sent plain depends on the
  // application, so the keys cannot come from a static exactMatchKeys set.
  private plainKeys(): Set<string> {
    return new Set(
      this.selectedApplicationType() === "ssh"
        ? ["hostname", "machineid", "resolver"]
        : ["hostname", "machineid", "resolver", "count", "rounds"]
    );
  }

  /** Whether a keyword is sent plain; a combined keyword like "machineid & resolver" is when all its parts are. */
  isExactMatchKey(key: string): boolean {
    const plainKeys = this.plainKeys();
    return key.split(" & ").every((part) => plainKeys.has(part));
  }

  override readonly filterParams = computed<Record<string, string>>(
    () => {
      const isSSH = this.selectedApplicationType() === "ssh";
      const wrapKeys = new Set(isSSH ? ["serial", "service_id"] : ["serial"]);
      const plainKeys = this.plainKeys();

      return buildFilterParams(
        this.activeFilter().filterMap,
        this.allFilterKeys().filter((key) => wrapKeys.has(key) || plainKeys.has(key)),
        plainKeys
      );
    },
    { equal: filterParamsEqual }
  );

  pageSize = linkedSignal({
    source: () => ({
      selectedApplicationType: this.selectedApplicationType,
      tokenApplicationResource: this.tokenService.tokenDetailResourceValue
    }),
    computation: () => 10
  });

  pageIndex = linkedSignal({
    source: () => ({
      application: this.selectedApplicationType(),
      filter: this.activeFilter(),
      sort: this.sort(),
      tokenApplicationResource: this.tokenService.tokenDetailResourceValue
    }),
    computation: () => 0
  });

  sort = linkedSignal({
    source: this.selectedApplicationType,
    computation: () => ({ active: "serial", direction: "asc" }) as Sort
  });

  // The machine pickers on screen, each with whether it needs the machines right now.
  private readonly pickerNeedsMachines = new NeedRegistry();

  /**
   * Loads the machines while `needed` is true, until the calling component is destroyed. A machine picker calls it
   * from its injection context, so the machines are only requested once the picker is on screen.
   *
   * @param needed Whether the picker currently needs the machines.
   */
  useMachinesWhile(needed: Signal<boolean>): void {
    this.pickerNeedsMachines.register(needed);
  }

  machinesResource = httpResource<PiResponse<Machines>>(() => {
    // Do not load machines if the action is not allowed.
    if (!this.authService.actionAllowed("machinelist")) {
      return undefined;
    }
    // Load machines on the machines routes, elsewhere only for a machine picker on screen.
    const needed = this.contentService.onConfigurationMachines() || this.pickerNeedsMachines.anyNeeded();

    if (!needed) {
      return undefined;
    }

    return {
      url: `${this.baseUrl}`,
      method: "GET",
      headers: this.authService.getHeaders(),
      params: {
        any: ""
      }
    };
  });

  constructor() {
    super();
    reloadOnNavigation(this.machinesResource);
    effect(() =>
      this.notificationService.handleResourceError(this.tokenApplicationResource.error(), "token applications")
    );
  }

  readonly canListTokenApplications = computed<boolean>(() => this.authService.actionAllowed("manage_machine_tokens"));

  tokenApplicationResource = httpResource<PiResponse<TokenApplications>>(() => {
    if (!this.canListTokenApplications()) {
      return undefined;
    }
    // Only load token applications on the token applications or token details routes.
    const onAllowedRoute = this.contentService.onTokensApplications() || this.contentService.onTokenDetails();

    if (!onAllowedRoute) {
      return undefined;
    }
    // The token details ask only for the shown token's applications, so they wait until its details are loaded, and
    // only sshkey, hotp and passkey tokens show them.
    if (this.contentService.onTokenDetails()) {
      const token = this.tokenService.tokenDetailResourceValue()?.tokens?.[0];
      if (
        !token ||
        // The details page matches the serial in the URL case-insensitively, so this gate does as well.
        token.serial?.toLowerCase() !== this.tokenService.tokenSerial().toLowerCase() ||
        !TOKEN_TYPES_WITH_MACHINES.includes(token.tokentype)
      ) {
        return undefined;
      }
    }

    const params = {
      application: this.selectedApplicationType(),
      page: this.pageIndex() + 1,
      pagesize: this.pageSize(),
      sortby: this.sort()?.active || "serial",
      sortdir: this.sort()?.direction || "asc",
      ...this.filterParams()
    };

    return {
      url: this.baseUrl + "token",
      method: "GET",
      headers: this.authService.getHeaders(),
      params: params
    };
  });

  machines: WritableSignal<Machines | undefined> = linkedSignal({
    source: () => ({
      value: this.machinesResource.hasValue() ? this.machinesResource.value() : undefined,
      isLoading: this.machinesResource.isLoading(),
      error: this.machinesResource.error()
    }),
    computation: (source, previous) => {
      if (source.error) return undefined;
      const value = source.value?.result?.value;
      if (!value) return source.isLoading ? previous?.value : undefined;
      return value;
    }
  });

  tokenApplications: Signal<TokenApplications | undefined> = linkedSignal({
    source: () => ({
      value: this.tokenApplicationResource.hasValue() ? this.tokenApplicationResource.value() : undefined,
      isLoading: this.tokenApplicationResource.isLoading(),
      error: this.tokenApplicationResource.error()
    }),
    computation: (source, previous) => {
      if (source.error) return undefined;
      const value = source.value?.result?.value;
      if (!value) return source.isLoading ? previous?.value : undefined;
      return value;
    }
  });

  deleteAssignMachineToToken(args: {
    serial: string;
    application: string;
    mtid: string;
  }): Observable<PiResponse<number>> {
    const headers = this.authService.getHeaders();
    const url =
      `${this.baseUrl}token/${encodeURIComponent(args.serial)}/` +
      `${encodeURIComponent(args.application)}/${encodeURIComponent(args.mtid)}`;
    return this.http
      .delete<PiResponse<number>>(url, { headers })
      .pipe(
        catchError((error) => {
          const message = error.error?.result?.error?.message || "";
          this.notificationService.error(
            $localize`:@@machine.failedToDetachToken:Failed to detach token from machine. ${message}:MESSAGE:`
          );
          return throwError(() => error);
        }),
        shareReplay(1)
      );
  }

  postAssignMachineToToken(args: {
    service_id?: string;
    user?: string;
    serial: string;
    application: string;
    machineid: number;
    resolver: string;
    count?: number;
    rounds?: number;
  }): Observable<PiResponse<number>> {
    const headers = this.authService.getHeaders();
    return this.http.post<PiResponse<number>>(`${this.baseUrl}token`, args, { headers }).pipe(
      catchError((error) => {
        const message = error.error?.result?.error?.message || "";
        this.notificationService.error(
          $localize`:@@machine.failedToAttachToken:Failed to attach token to machine. ${message}:MESSAGE:`
        );
        return throwError(() => error);
      }),
      shareReplay(1)
    );
  }

  postTokenOption(
    hostname: string,
    machineid: string,
    resolver: string,
    serial: string,
    application: string,
    mtid: string,
    options: Record<string, string>
  ): Observable<PiResponse<{ added: number; deleted: number }>> {
    const headers = this.authService.getHeaders();
    const body: Record<string, string> = { hostname, machineid, resolver, serial, application, mtid, ...options };
    return this.http
      .post<PiResponse<{ added: number; deleted: number }>>(`${this.baseUrl}tokenoption`, body, { headers })
      .pipe(shareReplay(1));
  }

  getAuthItem(challenge: string, hostname: string, application?: string): Observable<PiResponse<AuthItemResponse>> {
    const headers = this.authService.getHeaders();
    const params = new HttpParams().set("challenge", challenge).set("hostname", hostname);
    return this.http
      .get<PiResponse<AuthItemResponse>>(
        application ? `${this.baseUrl}authitem/${encodeURIComponent(application)}` : `${this.baseUrl}authitem`,
        {
          headers,
          params
        }
      )
      .pipe(shareReplay(1));
  }

  postToken(
    hostname: string,
    machineid: string,
    resolver: string,
    serial: string,
    application: string
  ): Observable<PiResponse<number>> {
    const headers = this.authService.getHeaders();
    return this.http
      .post<
        PiResponse<number>
      >(`${this.baseUrl}token`, { hostname, machineid, resolver, serial, application }, { headers })
      .pipe(shareReplay(1));
  }

  getMachine(args: {
    hostname?: string;
    ip?: string;
    id?: string;
    resolver?: string;
    any?: string;
  }): Observable<PiResponse<Machines>> {
    const { hostname, ip, id, resolver, any } = args;
    const headers = this.authService.getHeaders();
    let params = new HttpParams();
    if (hostname !== undefined) params = params.set("hostname", hostname);
    if (ip !== undefined) params = params.set("ip", ip);
    if (id !== undefined) params = params.set("id", id);
    if (resolver !== undefined) params = params.set("resolver", resolver);
    if (any !== undefined) params = params.set("any", any);
    return this.http
      .get<PiResponse<Machines>>(`${this.baseUrl}`, {
        headers,
        params
      })
      .pipe(shareReplay(1));
  }

  deleteToken(
    serial: string,
    machineid: string,
    resolver: string,
    application: string
  ): Observable<PiResponse<number>> {
    const headers = this.authService.getHeaders();
    const url =
      `${this.baseUrl}token/${encodeURIComponent(serial)}/${encodeURIComponent(machineid)}/` +
      `${encodeURIComponent(resolver)}/${encodeURIComponent(application)}`;
    return this.http
      .delete<PiResponse<number>>(url, { headers })
      .pipe(shareReplay(1));
  }

  deleteTokenById(serial: string, application: string, id: string): Observable<PiResponse<number>> {
    const headers = this.authService.getHeaders();
    const url =
      `${this.baseUrl}token/${encodeURIComponent(serial)}/` +
      `${encodeURIComponent(application)}/${encodeURIComponent(id)}`;
    return this.http
      .delete<PiResponse<number>>(url, { headers })
      .pipe(shareReplay(1));
  }

  getMachineTokens(args: { machineid: number; resolver: string }): Observable<PiResponse<TokenApplications>> {
    const headers = this.authService.getHeaders();
    const params = new HttpParams().set("machineid", args.machineid).set("resolver", args.resolver);
    return this.http
      .get<PiResponse<TokenApplications>>(`${this.baseUrl}token`, {
        headers,
        params
      })
      .pipe(shareReplay(1));
  }

  onPageEvent(event: PageEvent): void {
    this.pageSize.set(event.pageSize);
    this.pageIndex.set(event.pageIndex);
  }

  onSortEvent($event: Sort): void {
    this.sort.set($event);
  }

  toggleFilter(filterKeyword: string): void {
    let newValue;
    if (filterKeyword === "machineid & resolver") {
      const current = this.activeFilter();
      const hasMachineId = current.hasKey("machineid");
      const hasResolver = current.hasKey("resolver");

      if (hasMachineId && hasResolver) {
        newValue = this.tableUtilsService.toggleKeywordInFilter({ keyword: "machineid", currentValue: current });
        newValue = this.tableUtilsService.toggleKeywordInFilter({ keyword: "resolver", currentValue: newValue });
      } else if (!hasMachineId && !hasResolver) {
        newValue = this.tableUtilsService.toggleKeywordInFilter({ keyword: "machineid", currentValue: current });
        newValue = this.tableUtilsService.toggleKeywordInFilter({ keyword: "resolver", currentValue: newValue });
      } else if (hasMachineId && !hasResolver) {
        newValue = this.tableUtilsService.toggleKeywordInFilter({ keyword: "resolver", currentValue: current });
      } else {
        newValue = this.tableUtilsService.toggleKeywordInFilter({ keyword: "machineid", currentValue: current });
      }
    } else {
      newValue = this.tableUtilsService.toggleKeywordInFilter({
        keyword: filterKeyword,
        currentValue: this.activeFilter()
      });
    }
    this.setFilter(newValue);
  }

  getFilterIconName(keyword: string): string {
    if (keyword === "machineid & resolver") {
      const current = this.activeFilter();
      const selected = current.hasKey("machineid") && current.hasKey("resolver");
      return selected ? "filter_alt_off" : "filter_alt";
    }
    const isSelected = this.activeFilter().hasKey(keyword);
    return isSelected ? "filter_alt_off" : "filter_alt";
  }

  focusActiveInput(): void {
    const type = this.selectedApplicationType();
    const id = type === "ssh" ? "ssh-filter-input" : "offline-filter-input";
    setTimeout(() => {
      const el = this.document.getElementById(id) as HTMLInputElement | null;
      el?.focus();
    });
  }
}
