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
import { assertInInjectionContext, computed, DestroyRef, inject, Signal, signal } from "@angular/core";

/**
 * Tracks which components on screen need some data, so a resource loads it only while one of them does. Each component
 * registers once with a signal that says whether it needs the data right now, and is dropped when it is destroyed.
 */
export class NeedRegistry {
  private readonly needs = signal<ReadonlySet<Signal<boolean>>>(new Set());

  /** Whether any registered component needs the data right now. */
  readonly anyNeeded = computed(() => [...this.needs()].some((needed) => needed()));

  /**
   * Registers `needed` until the component is destroyed. Call it from the component's injection context.
   *
   * @param needed Whether the component needs the data right now.
   */
  register(needed: Signal<boolean>): void {
    assertInInjectionContext(this.register);
    this.needs.update((needs) => new Set(needs).add(needed));
    inject(DestroyRef).onDestroy(() =>
      this.needs.update((needs) => {
        const remaining = new Set(needs);
        remaining.delete(needed);
        return remaining;
      })
    );
  }
}
