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
import { computed, inject, linkedSignal } from "@angular/core";
import { RealmService, RealmServiceInterface } from "@services/realm/realm.service";
import { TokenService, TokenServiceInterface } from "@services/token/token.service";
import { withDefaultRealm } from "@utils/filter.utils";
import { StringUtils } from "@utils/string.utils";

// A user is resolved within a realm, so a half-typed name or realm would answer with an error on every keystroke.
const USER_OR_REALM = /(^|\s)(user|realm):/;

// A keyword such as "infokey & infovalue" is a label for two keys that are filtered together.
function keysOf(keyword: string): string[] {
  return keyword.split("&").map((key) => key.trim());
}

/**
 * The filter controls of a token list: the filter input and the controls in the column headers, all working on the
 * token service's filter.
 *
 * Typed input is applied once the user stops typing, except while it holds a user or realm, which waits for Enter.
 * A boolean keyword (active, assigned) cycles through true, false and off; any other keyword is added to or
 * removed from the filter input. A user filter gets the default realm, since the backend resolves a user only
 * within a realm.
 */
export class TokenColumnFilter {
  constructor(
    private readonly tokenService: TokenServiceInterface,
    private readonly defaultRealm: () => string
  ) {}

  /** What the filter input shows: the typed text, or the applied filter once that changes. */
  readonly typedFilter = linkedSignal(() => this.tokenService.activeFilter().filterString);

  /** Whether the typed text holds a user or realm that Enter has not applied yet. */
  readonly waitsForEnter = computed(() => {
    const typed = this.typedFilter().trim().toLowerCase();
    const applied = this.tokenService.activeFilter().filterString.trim().toLowerCase();
    return typed !== applied && USER_OR_REALM.test(typed);
  });

  onFilterInput(event: Event): void {
    const value = (event.target as HTMLInputElement).value;
    this.typedFilter.set(value);
    if (!USER_OR_REALM.test(value.toLowerCase())) {
      this.tokenService.handleFilterInput(event);
    }
  }

  /** The values of a multi-value keyword, e.g. the token types of `type: hotp,totp`. */
  selectedValues(keyword: string): string[] {
    return StringUtils.splitFilterList(this.tokenService.filterDraft().getValueOfKey(keyword));
  }

  /** Sets a multi-value keyword; no values removes it. */
  setValues(keyword: string, values: string[]): void {
    this.setValue(keyword, values.join(","));
  }

  /** Sets a keyword to one value; an empty value removes it. */
  setValue(keyword: string, value: string): void {
    this.tokenService.updateFilter((current) =>
      value ? current.addEntry(keyword, value) : current.removeKey(keyword)
    );
  }

  toggle(keyword: string): void {
    this.tokenService.updateFilter((current) => {
      if (this.tokenService.booleanKeys.has(keyword)) {
        return current.toggleBooleanKey(keyword);
      }
      // A combined keyword is off only once all its keys are set, so a click on a half-set one completes it.
      const keys = keysOf(keyword);
      const toggled = keys.every((key) => current.hasKey(key))
        ? keys.reduce((filter, key) => filter.removeKey(key), current)
        : keys.filter((key) => !current.hasKey(key)).reduce((filter, key) => filter.addKey(key), current);
      return keyword === "user" ? withDefaultRealm(toggled, this.defaultRealm()) : toggled;
    });
  }

  /**
   * Moves the focus to the filter input after a keyword was toggled. A user filter is followed by its realm, so the
   * cursor goes behind "user: ", where the name is typed, instead of to the end of the input.
   */
  focusInput(input: HTMLInputElement | undefined, keyword: string): void {
    if (!input) {
      return;
    }
    input.focus();
    if (keyword !== "user" || !this.tokenService.activeFilter().hasKey("user")) {
      return;
    }
    // The input shows the toggled filter only after the next change detection.
    setTimeout(() => {
      const userIndex = input.value.indexOf("user:");
      if (userIndex !== -1) {
        const cursor = userIndex + "user: ".length;
        input.setSelectionRange(cursor, cursor);
      }
    });
  }

  /** The icon of a keyword's filter button: what a click on it does next. */
  iconName(keyword: string): string {
    const filter = this.tokenService.activeFilter();
    if (this.tokenService.booleanKeys.has(keyword)) {
      const value = filter.booleanValueOfKey(keyword);
      if (value === undefined) {
        return "filter_alt";
      }
      return value ? "screen_rotation_alt" : "filter_alt_off";
    }
    return keysOf(keyword).every((key) => filter.hasKey(key)) ? "filter_alt_off" : "filter_alt";
  }
}

/** A TokenColumnFilter on the injected token service. Must be called in an injection context. */
export function injectTokenColumnFilter(): TokenColumnFilter {
  const tokenService: TokenServiceInterface = inject(TokenService);
  const realmService: RealmServiceInterface = inject(RealmService);
  return new TokenColumnFilter(tokenService, () => realmService.defaultRealm());
}
