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
import { LiveAnnouncer } from "@angular/cdk/a11y";
import { inject, Injectable, LOCALE_ID } from "@angular/core";
import { pluralize } from "@utils/i18n.utils";

/**
 * Announces the result of a row action to screen readers. After a toggle only the text and colour of a
 * status pill change, which a screen reader does not report for a control that keeps the focus.
 */
@Injectable({ providedIn: "root" })
export class StateAnnouncerService {
  private readonly liveAnnouncer = inject(LiveAnnouncer);
  private readonly localeId: string = inject(LOCALE_ID);

  tokenActiveChanged(serial: string, nowActive: boolean): void {
    this.announce(
      nowActive
        ? $localize`:@@token.nowActive:Token ${serial}:SERIAL: is now active.`
        : $localize`:@@token.nowDeactivated:Token ${serial}:SERIAL: is now deactivated.`
    );
  }

  containerActiveChanged(serial: string, nowActive: boolean): void {
    this.announce(
      nowActive
        ? $localize`:@@container.nowActive:Container ${serial}:SERIAL: is now active.`
        : $localize`:@@container.nowDeactivated:Container ${serial}:SERIAL: is now deactivated.`
    );
  }

  containersActiveToggled(count: number): void {
    this.announce(
      pluralize(this.localeId, count, {
        one: $localize`:@@container.bulkActiveToggledOne:The active state of 1 container was toggled.`,
        few: $localize`:@@container.bulkActiveToggledFew:The active state of ${count}:COUNT: containers was toggled.`,
        many: $localize`:@@container.bulkActiveToggledMany:The active state of ${count}:COUNT: containers was toggled.`,
        other: $localize`:@@container.bulkActiveToggledOther:The active state of ${count}:COUNT: containers was toggled.`
      })
    );
  }

  failCountReset(serial: string): void {
    this.announce($localize`:@@token.failCountReset:Fail counter of token ${serial}:SERIAL: reset.`);
  }

  tokensActiveToggled(count: number): void {
    this.announce(
      pluralize(this.localeId, count, {
        one: $localize`:@@token.bulkActiveToggledOne:The active state of 1 token was toggled.`,
        few: $localize`:@@token.bulkActiveToggledFew:The active state of ${count}:COUNT: tokens was toggled.`,
        many: $localize`:@@token.bulkActiveToggledMany:The active state of ${count}:COUNT: tokens was toggled.`,
        other: $localize`:@@token.bulkActiveToggledOther:The active state of ${count}:COUNT: tokens was toggled.`
      })
    );
  }

  tokensActiveChanged(count: number, nowActive: boolean): void {
    this.announce(
      nowActive
        ? pluralize(this.localeId, count, {
            one: $localize`:@@token.successfullyActivatedOne:Successfully activated 1 token.`,
            few: $localize`:@@token.successfullyActivatedFew:Successfully activated ${count}:COUNT: tokens.`,
            many: $localize`:@@token.successfullyActivatedMany:Successfully activated ${count}:COUNT: tokens.`,
            other: $localize`:@@token.successfullyActivatedOther:Successfully activated ${count}:COUNT: tokens.`
          })
        : pluralize(this.localeId, count, {
            one: $localize`:@@token.successfullyDeactivatedOne:Successfully deactivated 1 token.`,
            few: $localize`:@@token.successfullyDeactivatedFew:Successfully deactivated ${count}:COUNT: tokens.`,
            many: $localize`:@@token.successfullyDeactivatedMany:Successfully deactivated ${count}:COUNT: tokens.`,
            other: $localize`:@@token.successfullyDeactivatedOther:Successfully deactivated ${count}:COUNT: tokens.`
          })
    );
  }

  tokensFailCountReset(count: number): void {
    this.announce(
      pluralize(this.localeId, count, {
        one: $localize`:@@token.bulkFailCountResetOne:The fail counter of 1 token was reset.`,
        few: $localize`:@@token.bulkFailCountResetFew:The fail counters of ${count}:COUNT: tokens were reset.`,
        many: $localize`:@@token.bulkFailCountResetMany:The fail counters of ${count}:COUNT: tokens were reset.`,
        other: $localize`:@@token.bulkFailCountResetOther:The fail counters of ${count}:COUNT: tokens were reset.`
      })
    );
  }

  private announce(message: string): void {
    void this.liveAnnouncer.announce(message, "polite");
  }
}
