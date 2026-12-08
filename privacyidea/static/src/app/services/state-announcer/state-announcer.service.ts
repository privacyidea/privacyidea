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
import { inject, Injectable } from "@angular/core";

/**
 * Announces the result of a row action to screen readers. After a toggle only the text and colour of a
 * status pill change, which a screen reader does not report for a control that keeps the focus.
 */
@Injectable({ providedIn: "root" })
export class StateAnnouncerService {
  private readonly liveAnnouncer = inject(LiveAnnouncer);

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
    this.announce($localize`:@@container.bulkActiveToggled:The active state of ${count}:COUNT: containers was toggled.`);
  }

  failCountReset(serial: string): void {
    this.announce($localize`:@@token.failCountReset:Fail counter of token ${serial}:SERIAL: reset.`);
  }

  private announce(message: string): void {
    void this.liveAnnouncer.announce(message, "polite");
  }
}
