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
import { ElementRef, inject, Injectable, LOCALE_ID } from "@angular/core";
import { pluralize } from "@utils/i18n.utils";
import { MatSnackBar, MatSnackBarRef } from "@angular/material/snack-bar";
import { Subscription, timer } from "rxjs";
import {
  NotificationSnackbarComponent
} from "@components/shared/notification-snackbar/notification-snackbar.component";

export type NotificationSeverity = "success" | "warning" | "error" | "info";

interface QueuedNotification {
  severity: NotificationSeverity;
  message: string;
  duration?: number;
}

export interface NotificationServiceInterface {
  remainingTime: number;
  timerSub: Subscription;
  startTime: number;

  success(message: string, options?: { duration?: number }): void;

  error(message: string, options?: { duration?: number }): void;

  warning(message: string, options?: { duration?: number }): void;

  info(message: string, options?: { duration?: number }): void;

  handleResourceError(error: Error | undefined, subject: string): void;
}

@Injectable({
  providedIn: "root"
})
export class NotificationService implements NotificationServiceInterface {
  private readonly localeId: string = inject(LOCALE_ID);
  private readonly snackBar = inject(MatSnackBar);
  private readonly _debounceMs = 200;
  private readonly _maxBatchedDuration = 15000;
  private _totalDuration = 5000;
  private _queue: QueuedNotification[] = [];
  private _flushTimer: ReturnType<typeof setTimeout> | undefined;
  // The notification on screen while it has no timer: errors and warnings stay until the user closes them.
  private _persistent:
    | { ref: MatSnackBarRef<NotificationSnackbarComponent>; entries: QueuedNotification[] }
    | undefined;
  // What currently holds the countdown of a timed notification (the pointer, the keyboard focus).
  private readonly _holds = new Set<"hover" | "focus">();

  remainingTime: number = this._totalDuration;
  timerSub = new Subscription();
  startTime = 0;

  success(message: string, options?: { duration?: number }): void {
    this._enqueue("success", message, options?.duration);
  }

  error(message: string, options?: { duration?: number }): void {
    this._enqueue("error", message, options?.duration);
  }

  warning(message: string, options?: { duration?: number }): void {
    this._enqueue("warning", message, options?.duration);
  }

  info(message: string, options?: { duration?: number }): void {
    this._enqueue("info", message, options?.duration);
  }

  handleResourceError(error: Error | undefined, subject: string): void {
    if (error) {
      const err = error as HttpErrorResponse;
      const message = err.error?.result?.error?.message || error.message;
      this.error(`Failed to get ${subject}. ${message}`);
    }
  }

  private _enqueue(severity: NotificationSeverity, message: string, duration?: number): void {
    this._queue.push({ severity, message, duration });
    if (this._flushTimer !== undefined) {
      clearTimeout(this._flushTimer);
    }
    this._flushTimer = setTimeout(() => this._flush(), this._debounceMs);
  }

  private _flush(): void {
    this._flushTimer = undefined;
    if (this._queue.length === 0) return;

    const queue = this._queue;
    this._queue = [];

    // A message that is still on screen and that nobody closed yet is kept, so a later notification never replaces it.
    const open = this._persistent?.entries ?? [];
    const isOpen = (m: QueuedNotification) => open.some((o) => o.severity === m.severity && o.message === m.message);
    const entries = [...open, ...queue.filter((m) => !isOpen(m))];

    if (entries.length === 1) {
      const m = entries[0];
      this._open(m.message, m.severity, [m], m.duration);
      return;
    }

    const order: NotificationSeverity[] = ["error", "warning", "success", "info"];
    const groups = new Map<NotificationSeverity, string[]>();
    for (const sev of order) groups.set(sev, []);
    for (const m of entries) groups.get(m.severity)!.push(m.message);

    const highest = order.find((s) => groups.get(s)!.length > 0)!;

    const sections: string[] = [];
    for (const sev of order) {
      const msgs = groups.get(sev)!;
      if (msgs.length === 0) continue;
      sections.push(this._headerFor(sev, msgs.length));
      for (const msg of msgs) sections.push(`• ${msg}`);
    }

    const baseDuration = Math.max(...entries.map((m) => m.duration ?? this._totalDuration));
    const totalDuration = Math.min(baseDuration + (entries.length - 1) * 500, this._maxBatchedDuration);

    this._open(sections.join("\n"), highest, entries, totalDuration);
  }

  private _headerFor(severity: NotificationSeverity, count: number): string {
    if (severity === "error") {
      return pluralize(this.localeId, count, {
        one: $localize`:@@common.error:1 error:`,
        few: $localize`:@@common.errorsFew:${count}:COUNT: errors:`,
        many: $localize`:@@common.errorsMany:${count}:COUNT: errors:`,
        other: $localize`:@@common.errors:${count}:COUNT: errors:`
      });
    }
    if (severity === "warning") {
      return pluralize(this.localeId, count, {
        one: $localize`:@@common.warning:1 warning:`,
        few: $localize`:@@common.warningsFew:${count}:COUNT: warnings:`,
        many: $localize`:@@common.warningsMany:${count}:COUNT: warnings:`,
        other: $localize`:@@common.warnings:${count}:COUNT: warnings:`
      });
    }
    if (severity === "success") {
      return pluralize(this.localeId, count, {
        one: $localize`:@@common.success:1 success:`,
        few: $localize`:@@common.successesFew:${count}:COUNT: successes:`,
        many: $localize`:@@common.successesMany:${count}:COUNT: successes:`,
        other: $localize`:@@common.successes:${count}:COUNT: successes:`
      });
    }
    return pluralize(this.localeId, count, {
      one: $localize`:@@common.info:1 info:`,
      few: $localize`:@@common.infosFew:${count}:COUNT: info:`,
      many: $localize`:@@common.infosMany:${count}:COUNT: info:`,
      other: $localize`:@@common.infos:${count}:COUNT: info:`
    });
  }

  private _open(
    message: string,
    severity: NotificationSeverity,
    entries: QueuedNotification[],
    duration?: number
  ): void {
    const persistent = severity === "error" || severity === "warning";
    // The snackbar announces its content through a live region: assertive for what needs the user's attention.
    const snackBarRef = this.snackBar.openFromComponent(NotificationSnackbarComponent, {
      data: { message },
      horizontalPosition: "center",
      verticalPosition: "bottom",
      duration: undefined,
      politeness: persistent ? "assertive" : "polite",
      panelClass: [`${severity}-snackbar`]
    });

    this._clearTimer();
    this._holds.clear();
    this._persistent = persistent ? { ref: snackBarRef, entries } : undefined;
    snackBarRef.afterDismissed().subscribe(() => {
      if (this._persistent?.ref === snackBarRef) {
        this._persistent = undefined;
      }
    });

    if (!persistent) {
      this.remainingTime = duration ?? this._totalDuration;
      this.startTime = Date.now();
      this._startTimer(snackBarRef);
    }

    snackBarRef.afterOpened().subscribe(() => {
      const snackBarElement = (snackBarRef.containerInstance as unknown as { _elementRef: ElementRef<HTMLElement> })
        ._elementRef.nativeElement;
      if (persistent) return;
      snackBarElement.addEventListener("mouseenter", () => this._hold("hover"));
      snackBarElement.addEventListener("mouseleave", () => this._release("hover", snackBarRef));
      snackBarElement.addEventListener("focusin", () => this._hold("focus"));
      snackBarElement.addEventListener("focusout", () => this._release("focus", snackBarRef));
    });
  }

  private _startTimer<T>(snackBarRef: MatSnackBarRef<T>): void {
    this._clearTimer();
    this.timerSub = timer(this.remainingTime).subscribe(() => {
      snackBarRef.dismiss();
    });
  }

  private _clearTimer(): void {
    if (this.timerSub) {
      this.timerSub.unsubscribe();
    }
  }

  private _hold(source: "hover" | "focus"): void {
    if (this._holds.size === 0) {
      this._clearTimer();
      const elapsed = Date.now() - this.startTime;
      this.remainingTime = Math.max(this.remainingTime - elapsed, 0);
    }
    this._holds.add(source);
  }

  private _release<T>(source: "hover" | "focus", snackBarRef: MatSnackBarRef<T>): void {
    this._holds.delete(source);
    if (this._holds.size === 0 && this.remainingTime > 0) {
      this.startTime = Date.now();
      this._startTimer(snackBarRef);
    }
  }
}
