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
import { CdkCopyToClipboard } from "@angular/cdk/clipboard";
import { Component, computed, DestroyRef, inject, input, output, signal } from "@angular/core";
import { MatIcon } from "@angular/material/icon";

@Component({
  selector: "app-copy-button",
  standalone: true,
  imports: [CdkCopyToClipboard, MatIcon],
  templateUrl: "./copy-button.component.html",
  styleUrls: ["./copy-button.component.scss"]
})
export class CopyButtonComponent {
  copyText = input.required<string>();
  /**
   * The copied value when it is shown next to the button: it names the button ("Copy OATH0001") and tells the copy
   * buttons of a page apart. Long or multi-line values are left out of the name. Never pass a secret.
   */
  label = input<string | null | undefined>("");
  copyClicked = output<void>();

  protected readonly name = computed(() => {
    const label = String(this.label() ?? "").trim();
    return label && label.length <= 64 && !/[\r\n]/.test(label)
      ? $localize`:@@common.copyValue:Copy ${label}:value:`
      : $localize`:@@common.copy:Copy`;
  });

  copied = signal(false);
  /** Fills the live region. It empties on each copy and fills again a moment later, so every copy is announced. */
  protected readonly announced = signal(false);
  private announceTimer?: ReturnType<typeof setTimeout>;
  private resetTimer?: ReturnType<typeof setTimeout>;

  constructor() {
    inject(DestroyRef).onDestroy(() => this.clearTimers());
  }

  onCopy(): void {
    this.copyClicked.emit();
    this.clearTimers();
    this.copied.set(true);
    this.announced.set(false);
    this.announceTimer = setTimeout(() => this.announced.set(true), 100);
    this.resetTimer = setTimeout(() => {
      this.copied.set(false);
      this.announced.set(false);
    }, 1600);
  }

  private clearTimers(): void {
    clearTimeout(this.announceTimer);
    clearTimeout(this.resetTimer);
  }
}
