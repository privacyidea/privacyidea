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
import { computed, linkedSignal, Signal, WritableSignal } from "@angular/core";
import { LoadErrorDetails, loadErrorDetails } from "@utils/load-error.utils";

export type TableStatus = "denied" | "loading" | "cancelled" | "error" | "rejected" | "empty" | "filtered" | "ready";

export interface TableStateResource {
  hasValue(): boolean;
  error(): unknown;
  reload(): unknown;
  isLoading(): boolean;
}

export interface TableStateOptions {
  readonly resource: TableStateResource;
  readonly count: () => number;
  readonly filterActive?: () => boolean;
  // True where the request carries the filter, so that a failed request may be the filter's fault. A function where
  // only a part of the filter is sent and the rest is applied in the browser: true while the sent part is not empty.
  readonly filterInRequest?: boolean | (() => boolean);
  readonly allowed?: () => boolean;
  readonly resetFilter?: () => void;
  readonly cancel?: () => void;
}

export class TableState {
  readonly status: Signal<TableStatus>;
  readonly rowStatus: Signal<TableStatus>;
  /**
   * False while a standalone state panel takes the place of the whole table area - filter, paginator,
   * actions and table alike - because nothing the user does to them brings rows back.
   * The filtered state keeps them, because the filter is what the user has to change to get rows back.
   */
  readonly showTable: Signal<boolean>;

  private readonly cancelled: WritableSignal<boolean> = linkedSignal({
    source: () => this.options.resource.isLoading(),
    computation: (isLoading, previous) => (isLoading ? false : (previous?.value ?? false))
  });

  /**
   * The row count last seen while the resource actually had a value, frozen across a reload -
   * undefined only until the very first value ever arrives. Angular's resource() clears
   * hasValue() to false the instant its reactive request changes identity (a fresh filter/page/
   * sort, not just the very first fetch), so raw hasValue() cannot tell "nothing loaded yet" from
   * "reloading, but the last page of rows is still meaningful". Without this, every reload of an
   * already-loaded table would read as "loading" and showTable() would tear down and rebuild the
   * whole filter/paginator/table view underneath the user, taking keyboard focus with it.
   */
  private readonly lastKnownCount: Signal<number | undefined> = linkedSignal({
    source: () => (this.options.resource.hasValue() ? this.options.count() : undefined),
    computation: (sourceCount, previous) => sourceCount ?? previous?.value
  });

  /**
   * Whether a filter was active when the rows last arrived, frozen across a reload like the count. Read live, clearing
   * the filter of an empty filtered list would turn it into the empty list while the unfiltered rows load, swapping the
   * filter, paginator and table for the empty panel until they arrive.
   */
  private readonly lastKnownFilterActive: Signal<boolean> = linkedSignal({
    source: () => (this.options.resource.hasValue() ? (this.options.filterActive?.() ?? false) : undefined),
    computation: (sourceActive, previous) => sourceActive ?? previous?.value ?? false
  });

  /**
   * Whether the last load failed and no value has arrived since. The tables clear their rows on a failure, so the
   * count frozen from before it no longer describes the rows on screen during the reload that follows.
   */
  private readonly failedSinceLastValue: Signal<boolean> = linkedSignal({
    source: () => (this.options.resource.error() != null ? true : this.options.resource.hasValue() ? false : undefined),
    computation: (failed, previous) => failed ?? previous?.value ?? false
  });

  constructor(private readonly options: TableStateOptions) {
    this.status = computed(() => {
      // Read unconditionally, like the snapshots below, so that it holds the failure once the reload clears the error.
      this.failedSinceLastValue();
      if (this.options.allowed?.() === false) {
        return "denied";
      }
      if (this.options.resource.error() != null) {
        return this.failedWithFilter() && this.errorDetails()?.rejectsFilter ? "rejected" : "error";
      }
      // Both read unconditionally, not just when hasValue() is false: linkedSignal only snapshots a
      // value when it is actually read, so skipping this while hasValue() is true would leave it
      // with nothing to fall back to the moment a reload clears hasValue() again.
      const count = this.lastKnownCount();
      const filterActive = this.lastKnownFilterActive();
      if (count === undefined) {
        return this.cancelled() ? "cancelled" : "loading";
      }
      if (count > 0) {
        return "ready";
      }
      return filterActive ? "filtered" : "empty";
    });
    this.rowStatus = computed(() => {
      const status = this.status();
      // The table stays for the reload after a failure, but its rows are gone: the body speaks for the load.
      if (this.failedSinceLastValue() && (status === "ready" || status === "filtered" || status === "empty")) {
        return this.cancelled() ? "cancelled" : "loading";
      }
      return status === "ready" ? "filtered" : status;
    });
    this.isFiltered = computed(() => this.options.filterActive?.() ?? false);
    this.showTable = computed(() => {
      const status = this.status();
      // A failed request that carried a filter keeps the filter in reach, since the filter is its likeliest cause
      if (status === "error" || status === "rejected") {
        return this.failedWithFilter();
      }
      if (status === "empty" || status === "denied" || status === "cancelled") {
        return false;
      }
      // A table of placeholder rows is shaped like data, so ending the load on the empty panel
      // reads as rows arriving and then being taken away. The panel speaks for the load as well,
      // which makes every outcome a change of its contents rather than a change of what is on screen.
      return status !== "loading";
    });
  }

  /**
   * Whether a filter is narrowing the list right now. Read by the error panel: where the request
   * carries the filter, the filter is a candidate cause of the failure, and retrying the same
   * request cannot clear it.
   */
  readonly isFiltered: Signal<boolean>;

  /**
   * What the server said about a filter it rejected, for the error of the filter input. Undefined unless the
   * status is `rejected`.
   */
  readonly filterRejection: Signal<string | undefined> = computed(() =>
    this.status() === "rejected"
      ? (this.errorDetails()?.message ??
        $localize`:@@common.theServerRejectedTheFilter:The server rejected the filter.`)
      : undefined
  );

  private readonly failedWithFilter: Signal<boolean> = computed(
    () => this.filterInRequest() && this.options.resource.error() != null && this.isFiltered()
  );

  private filterInRequest(): boolean {
    const filterInRequest = this.options.filterInRequest;
    return typeof filterInRequest === "function" ? filterInRequest() : filterInRequest === true;
  }

  /** What the failed request tells about its cause, for the error panel. Undefined while no request failed. */
  readonly errorDetails: Signal<LoadErrorDetails | undefined> = computed(() => {
    const error = this.options.resource.error();
    return error == null ? undefined : loadErrorDetails(error);
  });

  get canResetFilter(): boolean {
    return this.options.resetFilter !== undefined;
  }

  get canCancel(): boolean {
    return this.options.cancel !== undefined;
  }

  cancel(): void {
    if (!this.options.cancel) {
      return;
    }
    this.cancelled.set(true);
    this.options.cancel();
  }

  retry(): void {
    this.cancelled.set(false);
    this.options.resource.reload();
  }

  resetFilter(): void {
    this.options.resetFilter?.();
  }
}
