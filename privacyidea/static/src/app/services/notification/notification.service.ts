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
import { DestroyRef, ElementRef, inject, Injectable, LOCALE_ID, signal, WritableSignal } from "@angular/core";
import { pluralize } from "@utils/i18n.utils";
import { MatSnackBar, MatSnackBarRef } from "@angular/material/snack-bar";
import { Subscription, timer } from "rxjs";
import {
  NotificationSnackbarComponent,
  NotificationSnackbarLine
} from "@components/shared/notification-snackbar/notification-snackbar.component";

export type NotificationSeverity = "success" | "warning" | "error" | "info";

interface QueuedNotification {
  severity: NotificationSeverity;
  message: string;
  duration?: number;
  persistent: boolean;
}

interface ShownNotification {
  ref: MatSnackBarRef<NotificationSnackbarComponent>;
  entries: QueuedNotification[];
  // The lines the snackbar renders. Setting them changes the open snackbar without opening it again.
  lines: WritableSignal<NotificationSnackbarLine[]>;
  // The highest severity of the entries, which picks the panel class.
  severity: NotificationSeverity;
  // How long its timed messages stay on screen.
  duration: number;
}

export interface NotificationOptions {
  duration?: number;
  /**
   * Errors and warnings stay until the user closes them. `false` makes one time out like the other
   * severities, for a message that must not outlive its cause. It is still announced assertively.
   */
  persistent?: boolean;
}

export interface NotificationServiceInterface {
  remainingTime: number;
  timerSub: Subscription;
  startTime: number;

  success(message: string, options?: NotificationOptions): void;

  error(message: string, options?: NotificationOptions): void;

  warning(message: string, options?: NotificationOptions): void;

  info(message: string, options?: NotificationOptions): void;

  /** Closes the notification on screen, including a persistent one, and drops the ones still waiting. */
  clear(): void;

  /**
   * Removes one message from the notifications still waiting and from a notification on screen that stays until
   * closed. The other messages of that notification stay on screen; it closes when none is left.
   */
  dismiss(message: string): void;

  handleResourceError(error: Error | undefined, subject: string): void;
}

@Injectable({
  providedIn: "root"
})
export class NotificationService implements NotificationServiceInterface {
  // Severities from the highest to the lowest, which is also the order of the groups in a snackbar.
  private static readonly _order: NotificationSeverity[] = ["error", "warning", "success", "info"];
  private readonly localeId: string = inject(LOCALE_ID);
  private readonly snackBar = inject(MatSnackBar);
  private readonly _debounceMs = 200;
  private readonly _maxBatchedDuration = 15000;
  private _totalDuration = 5000;
  private _queue: QueuedNotification[] = [];
  private _flushTimer: ReturnType<typeof setTimeout> | undefined;
  // The notification on screen while it holds a message that stays until the user closes it.
  private _persistent: ShownNotification | undefined;
  // The notification on screen, whether it has a timer or not.
  private activeRef: MatSnackBarRef<NotificationSnackbarComponent> | undefined;
  // What currently holds the countdown of a timed notification (the pointer, the keyboard focus).
  private readonly _holds = new Set<"hover" | "focus">();

  remainingTime: number = this._totalDuration;
  timerSub = new Subscription();
  startTime = 0;
  private _destroyed = false;

  constructor() {
    // A snackbar opens through this injector, so once it is destroyed nothing opens or counts down any more.
    inject(DestroyRef).onDestroy(() => {
      this._destroyed = true;
      clearTimeout(this._flushTimer);
      this._clearTimer();
    });
  }

  success(message: string, options?: NotificationOptions): void {
    this._enqueue("success", message, options);
  }

  error(message: string, options?: NotificationOptions): void {
    this._enqueue("error", message, options);
  }

  warning(message: string, options?: NotificationOptions): void {
    this._enqueue("warning", message, options);
  }

  info(message: string, options?: NotificationOptions): void {
    this._enqueue("info", message, options);
  }

  clear(): void {
    if (this._flushTimer !== undefined) {
      clearTimeout(this._flushTimer);
      this._flushTimer = undefined;
    }
    this._queue = [];
    this._clearTimer();
    this._holds.clear();
    const ref = this.activeRef;
    this._persistent = undefined;
    this.activeRef = undefined;
    ref?.dismiss();
  }

  dismiss(message: string): void {
    this._queue = this._queue.filter((m) => m.message !== message);
    const shown = this._persistent;
    if (!shown?.entries.some((m) => m.message === message)) return;
    // The timed messages merged into the snackbar go with it. The rest stays in place: opening the snackbar again
    // would announce the messages that stay once more.
    const rest = shown.entries.filter((m) => m.persistent && m.message !== message);
    if (rest.length > 0) {
      this._clearTimer();
      this._removeInPlace(shown, rest);
      return;
    }
    this._persistent = undefined;
    this.activeRef = undefined;
    shown.ref.dismiss();
  }

  handleResourceError(error: Error | undefined, subject: string): void {
    if (error) {
      const err = error as HttpErrorResponse;
      const message = err.error?.result?.error?.message || error.message;
      this.error(`Failed to get ${subject}. ${message}`);
    }
  }

  private _enqueue(severity: NotificationSeverity, message: string, options?: NotificationOptions): void {
    if (this._destroyed) return;
    const persistent = (severity === "error" || severity === "warning") && options?.persistent !== false;
    this._queue.push({ severity, message, duration: options?.duration, persistent });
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

    // A persistent message that is still on screen and that nobody closed yet is kept, so a later notification never
    // replaces it. A timed message merged into that snackbar is kept only when it is reported again, so it does not
    // outlive its cause.
    const same = (a: QueuedNotification, b: QueuedNotification) => a.severity === b.severity && a.message === b.message;
    const current = this._persistent;
    const shown = current?.entries ?? [];
    const kept = shown.filter((m) => m.persistent || queue.some((q) => same(q, m)));
    // The same message reported more than once within the batch is listed once.
    const added: QueuedNotification[] = [];
    for (const m of queue) {
      if (!shown.some((s) => same(s, m)) && !added.some((a) => same(a, m))) added.push(m);
    }
    // Every queued message is already on screen: reopening the same text would animate and announce it again. A timed
    // message among them that is reported again stays for its full time from now on; the timed messages that are not
    // reported again leave the snackbar in place, as they would with a new message.
    if (added.length === 0) {
      if (current && shown.some((m) => !m.persistent && queue.some((q) => same(q, m)))) {
        if (kept.length < shown.length) this._removeInPlace(current, kept);
        this._restartCountdown(current);
      }
      return;
    }
    this._show([...kept, ...added]);
  }

  /** Starts the countdown of the timed messages of the snackbar over, or once the pointer and focus leave it. */
  private _restartCountdown(shown: ShownNotification): void {
    this.remainingTime = shown.duration;
    if (this._holds.size > 0) return;
    this.startTime = Date.now();
    this._startTimer(shown.ref);
  }

  /** Opens one snackbar that lists the given messages, grouped by severity when there is more than one. */
  private _show(entries: QueuedNotification[]): void {
    if (entries.length === 1) {
      const m = entries[0];
      this._open([m], this._linesFor([m], false), m.duration);
      return;
    }

    const baseDuration = Math.max(...entries.map((m) => m.duration ?? this._totalDuration));
    const totalDuration = Math.min(baseDuration + (entries.length - 1) * 500, this._maxBatchedDuration);

    this._open(entries, this._linesFor(entries, true), totalDuration);
  }

  private _highest(entries: QueuedNotification[]): NotificationSeverity {
    return NotificationService._order.find((sev) => entries.some((m) => m.severity === sev))!;
  }

  /**
   * The lines of a snackbar: the message alone, or a header per severity followed by its messages. A line keeps its
   * key while the snackbar is open, so a later change of the messages only removes the lines of the dropped ones.
   */
  private _linesFor(entries: QueuedNotification[], grouped: boolean): NotificationSnackbarLine[] {
    if (!grouped) {
      return entries.map((m) => ({ key: `${m.severity}:${m.message}`, text: m.message }));
    }
    const lines: NotificationSnackbarLine[] = [];
    for (const sev of NotificationService._order) {
      const msgs = entries.filter((m) => m.severity === sev);
      if (msgs.length === 0) continue;
      lines.push({ key: `header:${sev}`, text: this._headerFor(sev, msgs.length) });
      for (const m of msgs) lines.push({ key: `${sev}:${m.message}`, text: `• ${m.message}` });
    }
    return lines;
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
    entries: QueuedNotification[],
    initialLines: NotificationSnackbarLine[],
    duration: number = this._totalDuration
  ): void {
    // Stays until closed while any of its messages is persistent. Its timed messages still run out: they are then
    // removed from it.
    const persistent = entries.some((m) => m.persistent);
    const timed = entries.some((m) => !m.persistent);
    const severity = this._highest(entries);
    const lines = signal(initialLines);
    // The snackbar announces its content through a live region: assertive for what needs the user's attention.
    const snackBarRef = this.snackBar.openFromComponent(NotificationSnackbarComponent, {
      data: { lines: lines.asReadonly() },
      horizontalPosition: "center",
      verticalPosition: "bottom",
      duration: undefined,
      politeness: severity === "error" || severity === "warning" ? "assertive" : "polite",
      panelClass: [`${severity}-snackbar`]
    });

    this._clearTimer();
    this._holds.clear();
    this._persistent = persistent ? { ref: snackBarRef, entries, lines, severity, duration } : undefined;
    this.activeRef = snackBarRef;
    // The close action drops the persistent entries at once: a flush that runs while the exit animation is still
    // playing must not reuse them and reopen the message the user just closed.
    snackBarRef.onAction().subscribe(() => {
      if (this._persistent?.ref === snackBarRef) {
        this._persistent = undefined;
      }
    });
    snackBarRef.afterDismissed().subscribe(() => {
      if (this.activeRef === snackBarRef) {
        this.activeRef = undefined;
      }
      if (this._persistent?.ref === snackBarRef) {
        this._persistent = undefined;
      }
    });

    if (timed) {
      this.remainingTime = duration;
      this.startTime = Date.now();
      this._startTimer(snackBarRef);
    }

    snackBarRef.afterOpened().subscribe(() => {
      const snackBarElement = this._containerElement(snackBarRef);
      if (!timed) return;
      snackBarElement.addEventListener("mouseenter", () => this._hold("hover", snackBarRef));
      snackBarElement.addEventListener("mouseleave", () => this._release("hover", snackBarRef));
      snackBarElement.addEventListener("focusin", () => this._hold("focus", snackBarRef));
      snackBarElement.addEventListener("focusout", () => this._release("focus", snackBarRef));
    });
  }

  private _startTimer<T>(snackBarRef: MatSnackBarRef<T>): void {
    this._clearTimer();
    this.timerSub = timer(this.remainingTime).subscribe(() => this._expire(snackBarRef));
  }

  private _containerElement<T>(snackBarRef: MatSnackBarRef<T>): HTMLElement {
    return (snackBarRef.containerInstance as unknown as { _elementRef: ElementRef<HTMLElement> })._elementRef
      .nativeElement;
  }

  /**
   * Closes a timed notification. One that also holds persistent messages stays open and only loses the lines of its
   * timed messages: opening it again would animate it and announce the persistent messages once more.
   */
  private _expire<T>(snackBarRef: MatSnackBarRef<T>): void {
    const shown = this._persistent;
    if (shown?.ref === snackBarRef) {
      const persistent = shown.entries.filter((m) => m.persistent);
      this._removeInPlace(shown, persistent);
      return;
    }
    snackBarRef.dismiss();
  }

  /**
   * Narrows the open snackbar to the given entries, a subset of the ones it shows, without opening it again. Only
   * the lines of the dropped entries leave the page, and the live region does not announce a removal. The one text
   * that can change is the count in the header of a severity that keeps some of its messages and loses others; the
   * live region then announces that header alone.
   */
  private _removeInPlace(shown: ShownNotification, entries: QueuedNotification[]): void {
    shown.entries = entries;
    shown.lines.set(this._linesFor(entries, true));
    const severity = this._highest(entries);
    if (severity !== shown.severity) {
      this._containerElement(shown.ref).classList.replace(`${shown.severity}-snackbar`, `${severity}-snackbar`);
      shown.severity = severity;
    }
  }

  private _clearTimer(): void {
    if (this.timerSub) {
      this.timerSub.unsubscribe();
    }
  }

  // A snackbar that was replaced or closed no longer owns the countdown, so its late events are ignored.
  private _hold<T>(source: "hover" | "focus", snackBarRef: MatSnackBarRef<T>): void {
    if (snackBarRef !== this.activeRef) return;
    if (this._holds.size === 0) {
      this._clearTimer();
      const elapsed = Date.now() - this.startTime;
      this.remainingTime = Math.max(this.remainingTime - elapsed, 0);
    }
    this._holds.add(source);
  }

  private _release<T>(source: "hover" | "focus", snackBarRef: MatSnackBarRef<T>): void {
    if (snackBarRef !== this.activeRef) return;
    this._holds.delete(source);
    if (this._holds.size === 0 && this.remainingTime > 0) {
      this.startTime = Date.now();
      this._startTimer(snackBarRef);
    }
  }
}
