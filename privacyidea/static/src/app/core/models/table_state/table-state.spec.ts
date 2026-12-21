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
import { HttpErrorResponse } from "@angular/common/http";
import { signal } from "@angular/core";
import { TableState, TableStateResource } from "./table-state";

/**
 * A fake resembling Angular's own httpResource(): hasValue() drops to false the instant a reload
 * starts, exactly like the real resource.error()/hasValue() do (see _resource-chunk.mjs) - the
 * behaviour this whole file exists to not be destroyed by.
 */
function fakeResource(): TableStateResource & { startReload(): void; resolve(): void; fail(err: unknown): void } {
  const loading = signal(false);
  const hasValue = signal(false);
  const error = signal<unknown>(null);
  return {
    hasValue: () => hasValue(),
    error: () => error(),
    isLoading: () => loading(),
    reload: () => {
      error.set(null);
      hasValue.set(false);
      loading.set(true);
    },
    startReload() {
      error.set(null);
      hasValue.set(false);
      loading.set(true);
    },
    resolve() {
      hasValue.set(true);
      loading.set(false);
    },
    fail(err: unknown) {
      error.set(err);
      loading.set(false);
    }
  };
}

describe("TableState", () => {
  it("reads as loading before the first value ever arrives", () => {
    const resource = fakeResource();
    const count = signal(0);
    const state = new TableState({ resource, count: () => count() });

    expect(state.status()).toBe("loading");
    expect(state.showTable()).toBe(false);
  });

  it("moves to ready once the first value resolves with rows", () => {
    const resource = fakeResource();
    const count = signal(3);
    const state = new TableState({ resource, count: () => count() });

    resource.resolve();

    expect(state.status()).toBe("ready");
    expect(state.showTable()).toBe(true);
  });

  it("reads as empty when the first value resolves with no rows and no filter", () => {
    const resource = fakeResource();
    const count = signal(0);
    const state = new TableState({ resource, count: () => count(), filterActive: () => false });

    resource.resolve();

    expect(state.status()).toBe("empty");
    expect(state.showTable()).toBe(false);
  });

  it("keeps showing the table and its rows while a reload is in flight, instead of collapsing to loading", () => {
    const resource = fakeResource();
    const count = signal(5);
    const state = new TableState({ resource, count: () => count() });
    resource.resolve();
    expect(state.status()).toBe("ready");

    // A debounced filter/page/sort change: Angular's own resource clears hasValue() the instant
    // the reload starts, well before any response arrives - exactly what fakeResource mimics here.
    resource.startReload();

    expect(state.status()).toBe("ready");
    expect(state.showTable()).toBe(true);
  });

  it("keeps the table visible across a reload even if the caller's own count callback resets to 0 mid-flight", () => {
    // Some callers do not retain the previous count themselves - TableState must not depend on
    // that discipline: it tracks the last known count on its own.
    const resource = fakeResource();
    const liveCount = 5;
    const state = new TableState({ resource, count: () => (resource.hasValue() ? liveCount : 0) });
    resource.resolve();
    expect(state.status()).toBe("ready");

    resource.startReload();

    expect(state.status()).toBe("ready");
    expect(state.showTable()).toBe(true);
  });

  it("settles onto the new outcome once the reload resolves", () => {
    const resource = fakeResource();
    const count = signal(5);
    const state = new TableState({ resource, count: () => count(), filterActive: () => true });
    resource.resolve();

    resource.startReload();
    count.set(0);
    resource.resolve();

    expect(state.status()).toBe("filtered");
    expect(state.showTable()).toBe(true);
  });

  it("keeps the filtered state while the rows of a cleared filter load, instead of flashing the empty panel", () => {
    const resource = fakeResource();
    const count = signal(0);
    const filterActive = signal(true);
    const state = new TableState({ resource, count: () => count(), filterActive: () => filterActive() });
    resource.resolve();
    expect(state.status()).toBe("filtered");

    filterActive.set(false);
    resource.startReload();

    expect(state.status()).toBe("filtered");
    expect(state.showTable()).toBe(true);

    count.set(4);
    resource.resolve();
    expect(state.status()).toBe("ready");
  });

  it("reads as empty once a cleared filter's list loads without rows", () => {
    const resource = fakeResource();
    const count = signal(0);
    const filterActive = signal(true);
    const state = new TableState({ resource, count: () => count(), filterActive: () => filterActive() });
    resource.resolve();

    filterActive.set(false);
    resource.startReload();
    resource.resolve();

    expect(state.status()).toBe("empty");
  });

  it("reports the resource's own error even mid-reload of an already-loaded table", () => {
    const resource = fakeResource();
    const count = signal(5);
    const state = new TableState({ resource, count: () => count() });
    resource.resolve();

    resource.startReload();
    resource.fail(new Error("network down"));

    expect(state.status()).toBe("error");
    expect(state.showTable()).toBe(false);
  });

  it("still reads as denied regardless of a previously loaded value", () => {
    const resource = fakeResource();
    const count = signal(5);
    let allowed = true;
    const state = new TableState({ resource, count: () => count(), allowed: () => allowed });
    resource.resolve();

    allowed = false;
    // allowed() is read directly by the status computed each evaluation, so forcing a recompute
    // (any signal read inside status changing) is enough - resource.hasValue() itself is unchanged.
    resource.startReload();

    expect(state.status()).toBe("denied");
    expect(state.showTable()).toBe(false);
  });

  it("still shows the cancel panel for a first load that is cancelled before anything ever resolved", () => {
    const resource = fakeResource();
    const count = signal(0);
    const cancel = jest.fn();
    const state = new TableState({ resource, count: () => count(), cancel });

    resource.startReload();
    state.cancel();

    expect(state.status()).toBe("cancelled");
    expect(state.showTable()).toBe(false);
  });

  describe("a failed request", () => {
    const rejection = (code: number, message?: string) =>
      new HttpErrorResponse({ status: 400, error: { result: { status: false, error: { code, message } } } });
    const failedState = (
      options: { filterInRequest?: boolean | (() => boolean); filterActive: boolean },
      error: unknown
    ): TableState => {
      const resource = fakeResource();
      const state = new TableState({
        resource,
        count: () => 0,
        filterActive: () => options.filterActive,
        filterInRequest: options.filterInRequest
      });
      resource.resolve();
      resource.startReload();
      resource.fail(error);
      return state;
    };

    it("reads as rejected and keeps the table when the server refuses the filter the request carried", () => {
      const state = failedState({ filterInRequest: true, filterActive: true }, rejection(905, "Invalid realm"));

      expect(state.status()).toBe("rejected");
      expect(state.showTable()).toBe(true);
      expect(state.filterRejection()).toBe("Invalid realm");
    });

    it("names a generic reason for a refused filter when the server gives none", () => {
      const state = failedState({ filterInRequest: true, filterActive: true }, rejection(904));

      expect(state.filterRejection()).toBe("The server rejected the filter.");
    });

    it("keeps the table for any other error of a filtered request, without blaming the filter", () => {
      const error = rejection(907, "User store unavailable");
      const state = failedState({ filterInRequest: true, filterActive: true }, error);

      expect(state.status()).toBe("error");
      expect(state.showTable()).toBe(true);
      expect(state.filterRejection()).toBeUndefined();
    });

    it("gives way to the panel when no filter was set", () => {
      const state = failedState({ filterInRequest: true, filterActive: false }, rejection(905, "Invalid parameter"));

      expect(state.status()).toBe("error");
      expect(state.showTable()).toBe(false);
    });

    it("gives way to the panel where the request does not carry the filter", () => {
      const state = failedState({ filterActive: true }, rejection(905, "Invalid parameter"));

      expect(state.status()).toBe("error");
      expect(state.showTable()).toBe(false);
    });

    it("reads as rejected where the request carries the part of the filter that is set", () => {
      const state = failedState({ filterInRequest: () => true, filterActive: true }, rejection(905, "Invalid realm"));

      expect(state.status()).toBe("rejected");
      expect(state.showTable()).toBe(true);
    });

    it("gives way to the panel where only the part of the filter applied in the browser is set", () => {
      const state = failedState({ filterInRequest: () => false, filterActive: true }, rejection(905, "Invalid realm"));

      expect(state.status()).toBe("error");
      expect(state.showTable()).toBe(false);
      expect(state.filterRejection()).toBeUndefined();
    });

    describe("followed by a reload", () => {
      const reloadAfterFailure = () => {
        const resource = fakeResource();
        const count = signal(50);
        const cancel = jest.fn();
        const state = new TableState({
          resource,
          count: () => count(),
          filterActive: () => true,
          filterInRequest: true,
          cancel
        });
        resource.resolve();
        expect(state.status()).toBe("ready");
        resource.startReload();
        resource.fail(rejection(905, "Invalid realm"));
        count.set(0);
        expect(state.status()).toBe("rejected");
        resource.startReload();
        return { resource, count, state };
      };

      it("keeps the table and loads in its body, whose rows the failure cleared", () => {
        const { state } = reloadAfterFailure();

        expect(state.rowStatus()).toBe("loading");
        expect(state.showTable()).toBe(true);
      });

      it("reads as cancelled in the body when that reload is cancelled", () => {
        const { state } = reloadAfterFailure();

        state.cancel();

        expect(state.rowStatus()).toBe("cancelled");
        expect(state.showTable()).toBe(true);
      });

      it("shows the rows once they arrive", () => {
        const { resource, count, state } = reloadAfterFailure();

        count.set(3);
        resource.resolve();

        expect(state.status()).toBe("ready");
        expect(state.rowStatus()).toBe("filtered");
      });
    });
  });
});
