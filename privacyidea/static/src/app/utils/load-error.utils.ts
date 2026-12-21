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

// No connection at all, or a proxy in front of the privacyIDEA server that could not get an answer from it
const UNREACHABLE_STATUSES = new Set([0, 502, 503, 504]);
// The privacyIDEA error codes of a request that is wrong in itself: an invalid or missing parameter, a user that
// does not exist in the given realm, a realm or other value the admin's policies do not allow
const REJECTION_CODES = new Set([905, 9051, 904, 303]);

/**
 * A failed load that keeps what the backend answered, for loaders that do not hand on the
 * HttpErrorResponse itself.
 */
export class LoadError extends Error {
  constructor(
    readonly status: number,
    // The privacyIDEA error code from the response, undefined when the response carries none
    readonly code?: number,
    // The privacyIDEA error message from the response, undefined when the response carries none
    readonly backendMessage?: string
  ) {
    super(backendMessage ?? `load failed with status ${status}`);
  }
}

/** What a failed load tells about its cause. Every part is undefined where the error does not carry it. */
export class LoadErrorDetails {
  constructor(
    readonly status?: number,
    readonly code?: number,
    readonly message?: string
  ) {}

  /** Whether the privacyIDEA server could not answer at all, the one case in which retrying is likely to help. */
  get unreachable(): boolean {
    return this.status !== undefined && UNREACHABLE_STATUSES.has(this.status);
  }

  /** Whether the server refused the request as wrong in itself, which for a filtered list means the filter. */
  get rejectsFilter(): boolean {
    return this.code !== undefined && REJECTION_CODES.has(this.code);
  }
}

/** Reads status, privacyIDEA error code and message from the error a list resource failed with. */
export function loadErrorDetails(error: unknown): LoadErrorDetails {
  if (error instanceof HttpErrorResponse) {
    const backendError = error.error?.result?.error;
    return new LoadErrorDetails(error.status, backendError?.code, backendError?.message || undefined);
  }
  if (error instanceof LoadError) {
    return new LoadErrorDetails(error.status, error.code, error.backendMessage || undefined);
  }
  // A resource wraps what its loader threw when that is not shaped like an Error
  if (error instanceof Error && error.cause !== undefined) {
    return loadErrorDetails(error.cause);
  }
  return new LoadErrorDetails();
}
