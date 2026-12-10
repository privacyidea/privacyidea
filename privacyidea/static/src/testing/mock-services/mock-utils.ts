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
import { HttpHeaders, HttpProgressEvent, HttpResourceRef } from "@angular/common/http";
import { computed, Resource, ResourceSnapshot, ResourceStatus, Signal, signal, WritableSignal } from "@angular/core";
import { of } from "rxjs";

export function makeResource<T>(initial: T) {
  return {
    value: signal(initial) as WritableSignal<T>,
    reload: jest.fn(),
    error: jest.fn().mockReturnValue(null)
  };
}

export class MockHttpResourceRef<T> implements HttpResourceRef<T> {
  value: WritableSignal<T>;

  constructor(initial: T) {
    this.value = signal(initial) as WritableSignal<T>;
  }

  set(value: T): void {
    this.value.set(value);
    // A written value settles the resource, as it does on the real one, which aborts the load in flight.
    this.isLoading.set(false);
  }

  update(updater: (value: T) => T): void {
    this.value.set(updater(this.value()));
  }

  asReadonly(): Resource<T> {
    const readonlyResource: Resource<T> = {
      value: this.value,
      error: this.error,
      hasValue: this.hasValue.bind(this) as Resource<T>["hasValue"],
      status: this.status,
      isLoading: this.isLoading,
      snapshot: this.snapshot
    };
    return readonlyResource;
  }

  headers: Signal<HttpHeaders | undefined> = signal(undefined);
  statusCode: Signal<number | undefined> = signal(undefined);
  progress: Signal<HttpProgressEvent | undefined> = signal(undefined);

  hasValue(): this is HttpResourceRef<Exclude<T, undefined>> {
    return this.value() !== undefined;
  }

  destroy = jest.fn();

  snapshot: Signal<ResourceSnapshot<T>> = computed(() => {
    const status = this.status();
    if (status === "error") {
      return { status, error: this.error()! } as ResourceSnapshot<T>;
    }
    return { status, value: this.value() } as ResourceSnapshot<T>;
  });

  status: Signal<ResourceStatus> = signal("resolved");
  error = signal<Error | undefined>(undefined);
  isLoading: WritableSignal<boolean> = signal(false);
  reload = jest.fn().mockReturnValue(true);
}

// Ends the load of a resource with an error. Like the real resource, it then throws when its value is read.
export function failResourceLoad<T>(resource: MockHttpResourceRef<T>, error: Error): void {
  const loaded = resource.value;
  resource.value = Object.assign(
    computed(() => {
      const loadError = resource.error();
      if (loadError) throw loadError;
      return loaded();
    }),
    { set: loaded.set, update: loaded.update, asReadonly: loaded.asReadonly }
  ) as WritableSignal<T>;
  resource.hasValue = (() => !resource.error() && loaded() !== undefined) as MockHttpResourceRef<T>["hasValue"];
  resource.error.set(error);
}

export class MockBase64Service {
  base64URLToBytes = jest.fn(() => new Uint8Array([1, 2]));
  bytesToBase64 = jest.fn(() => "b64");
  bufferToBase64Url = jest.fn(() => "b64url");
  webAuthnBase64DecToArr = jest.fn(() => new Uint8Array([1, 2, 3]));
  webAuthnBase64EncArr = jest.fn(() => "enc");
  utf8ArrToStr = jest.fn(() => "user");
  strToUtf8Arr = jest.fn(() => new Uint8Array([1, 2]));
}

export class MockPiResponse<Value, Detail = unknown, Init = unknown> {
  error?: { code: number; message: string };
  id: number;
  jsonrpc: string;
  detail: Detail;
  result?: {
    authentication?: "CHALLENGE" | "POLL" | "PUSH";
    status: boolean;
    value?: Value;
    init?: Init;
    error?: { code: number; message: string };
  };
  signature: string;
  time: number;
  version: string;
  versionnumber: string;

  constructor(args: {
    detail?: Detail;
    result?: {
      authentication?: "CHALLENGE" | "POLL" | "PUSH";
      status: boolean;
      value?: Value;
      init?: Init;
      error?: { code: number; message: string };
    };
    error?: { code: number; message: string };
    id?: number;
    jsonrpc?: string;
    signature?: string;
    time?: number;
    version?: string;
    versionnumber?: string;
  }) {
    this.detail = args.detail ?? ({} as Detail);
    this.result = args.result;
    this.error = args.error;
    this.id = args.id ?? 0;
    this.jsonrpc = args.jsonrpc ?? "2.0";
    this.signature = args.signature ?? "";
    this.time = args.time ?? Date.now();
    this.version = args.version ?? "1.0";
    this.versionnumber = args.versionnumber ?? "1.0";
  }

  static fromValue<Value, Detail = unknown, Init = unknown>(
    value: Value,
    detail: Detail = {} as Detail,
    init: Init = {} as Init
  ): MockPiResponse<Value, Detail, Init> {
    return new MockPiResponse<Value, Detail, Init>({ detail, result: { status: true, value, init } });
  }

  static fromError<Value = unknown, Detail = unknown>(
    error: {
      code?: number;
      message: string;
    },
    detail: Detail = {} as Detail
  ): MockPiResponse<Value, Detail> {
    const errorWithCode = { code: error.code ?? 0, message: error.message };
    return new MockPiResponse<Value, Detail>({ detail, result: { status: false, error: errorWithCode } });
  }
}

export class MockRouter {
  navigate = jest.fn().mockResolvedValue(true);
  navigateByUrl = jest.fn().mockResolvedValue(true);
  events = of();
  url = "";
}
