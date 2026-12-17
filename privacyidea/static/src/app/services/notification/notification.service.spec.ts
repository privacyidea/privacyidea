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
import { TestBed } from "@angular/core/testing";

import { MatSnackBar, MatSnackBarConfig, MatSnackBarRef } from "@angular/material/snack-bar";
import { Subject } from "rxjs";
import {
  NotificationSnackbarComponent,
  NotificationSnackbarData
} from "@components/shared/notification-snackbar/notification-snackbar.component";
import { NotificationService } from "./notification.service";

type MockRef = Pick<MatSnackBarRef<unknown>, "afterOpened" | "afterDismissed" | "onAction" | "dismiss"> & {
  containerInstance: { _elementRef: { nativeElement: { addEventListener: jest.Mock; classList: DOMTokenList } } };
};

class MockMatSnackBar {
  private afterOpened$ = new Subject<void>();
  private afterDismissed$ = new Subject<void>();
  private onAction$ = new Subject<void>();
  private listeners: Record<string, (() => void)[]> = {};

  ref: MockRef = {
    afterOpened: jest.fn(() => this.afterOpened$.asObservable()),
    afterDismissed: jest.fn(() => this.afterDismissed$.asObservable()),
    onAction: jest.fn(() => this.onAction$.asObservable()),
    dismiss: jest.fn(),
    containerInstance: {
      _elementRef: {
        nativeElement: {
          addEventListener: jest.fn((type: string, cb: () => void) => {
            this.listeners[type] ??= [];
            this.listeners[type].push(cb);
          }),
          classList: document.createElement("div").classList
        }
      }
    }
  } as unknown as MockRef;

  openFromComponent = jest.fn<MockRef, [unknown, MatSnackBarConfig<NotificationSnackbarData>]>((_, config) => {
    // Material adds the panel classes to the container element.
    this.ref.containerInstance._elementRef.nativeElement.classList.add(...(config.panelClass as string[]));
    return this.ref;
  });

  emitAfterOpened() {
    this.afterOpened$.next();
  }

  emitAction() {
    this.onAction$.next();
  }

  emitAfterDismissed() {
    this.afterDismissed$.next();
  }

  trigger(type: "mouseenter" | "mouseleave" | "focusin" | "focusout") {
    (this.listeners[type] || []).forEach((cb) => cb());
  }

  /** The lines the n-th snackbar that was opened shows now, one per row, and its config. */
  call(n: number): { message: string; config: MatSnackBarConfig<NotificationSnackbarData> } {
    const [, config] = this.openFromComponent.mock.calls[n];
    const message = config
      .data!.lines()
      .map((line) => line.text)
      .join("\n");
    return { message, config };
  }
}

describe("NotificationService", () => {
  let service: NotificationService;
  let snackBar: MockMatSnackBar;
  let totalDuration: number;
  let debounceMs: number;

  beforeEach(() => {
    jest.useFakeTimers();
    jest.setSystemTime(Date.parse("2025-01-01T00:00:00.000Z"));

    TestBed.configureTestingModule({
      providers: [NotificationService, { provide: MatSnackBar, useClass: MockMatSnackBar }]
    });

    service = TestBed.inject(NotificationService);
    snackBar = TestBed.inject(MatSnackBar) as unknown as MockMatSnackBar;
    // Override the large default duration with a testable value
    totalDuration = 5000;
    const privates = service as unknown as { _totalDuration: number; _debounceMs: number };
    privates._totalDuration = totalDuration;
    service.remainingTime = totalDuration;
    debounceMs = privates._debounceMs;
  });

  afterEach(() => {
    jest.clearAllMocks();
    jest.useRealTimers();
  });

  const flushDebounce = () => jest.advanceTimersByTime(debounceMs);

  describe.each([
    { method: "success" as const, panelClass: "success-snackbar" },
    { method: "info" as const, panelClass: "info-snackbar" }
  ])("$method()", ({ method, panelClass }) => {
    it("opens the notification component with the message after the debounce", () => {
      service[method]("Test message");
      expect(snackBar.openFromComponent).not.toHaveBeenCalled();

      flushDebounce();

      expect(snackBar.openFromComponent).toHaveBeenCalledWith(
        NotificationSnackbarComponent,
        expect.objectContaining({
          horizontalPosition: "center",
          verticalPosition: "bottom",
          duration: undefined,
          politeness: "polite",
          panelClass: [panelClass]
        })
      );
      expect(snackBar.call(0).message).toBe("Test message");
    });

    it("dismisses after the full duration", () => {
      service[method]("Hello");
      flushDebounce();

      jest.advanceTimersByTime(totalDuration - 1);
      expect(snackBar.ref.dismiss).not.toHaveBeenCalled();

      jest.advanceTimersByTime(1);
      expect(snackBar.ref.dismiss).toHaveBeenCalledTimes(1);
    });

    it("adds pointer and focus listeners after the snackbar opens", () => {
      service[method]("Hello");
      flushDebounce();
      expect(snackBar.ref.afterOpened).toHaveBeenCalledTimes(1);

      const addSpy = snackBar.ref.containerInstance._elementRef.nativeElement.addEventListener;
      expect(addSpy).not.toHaveBeenCalled();

      snackBar.emitAfterOpened();

      expect(addSpy).toHaveBeenCalledWith("mouseenter", expect.any(Function));
      expect(addSpy).toHaveBeenCalledWith("mouseleave", expect.any(Function));
      expect(addSpy).toHaveBeenCalledWith("focusin", expect.any(Function));
      expect(addSpy).toHaveBeenCalledWith("focusout", expect.any(Function));
    });

    it.each([
      { enter: "mouseenter" as const, leave: "mouseleave" as const },
      { enter: "focusin" as const, leave: "focusout" as const }
    ])("$enter pauses the countdown and $leave continues from the remaining time", ({ enter, leave }) => {
      service[method]("Snack");
      flushDebounce();
      snackBar.emitAfterOpened();

      jest.advanceTimersByTime(2000);

      snackBar.trigger(enter);
      const remainingAfterHold = service.remainingTime;
      expect(remainingAfterHold).toBeCloseTo(totalDuration - 2000, -2);

      jest.advanceTimersByTime(remainingAfterHold + 1000);
      expect(snackBar.ref.dismiss).not.toHaveBeenCalled();

      snackBar.trigger(leave);
      expect(snackBar.ref.dismiss).not.toHaveBeenCalled();

      jest.advanceTimersByTime(remainingAfterHold - 1);
      expect(snackBar.ref.dismiss).not.toHaveBeenCalled();

      jest.advanceTimersByTime(1);
      expect(snackBar.ref.dismiss).toHaveBeenCalledTimes(1);
    });

    it("multiple holds keep pausing/resuming correctly", () => {
      service[method]("Snack");
      flushDebounce();
      snackBar.emitAfterOpened();

      jest.advanceTimersByTime(1000);
      snackBar.trigger("mouseenter");
      const r1 = service.remainingTime;
      expect(r1).toBeCloseTo(totalDuration - 1000, -2);

      snackBar.trigger("mouseleave");
      jest.advanceTimersByTime(500);
      snackBar.trigger("focusin");
      const r2 = service.remainingTime;
      expect(r2).toBeLessThan(r1);
      expect(r2).toBeCloseTo(totalDuration - 1500, -2);

      snackBar.trigger("focusout");
      jest.advanceTimersByTime(r2);
      expect(snackBar.ref.dismiss).toHaveBeenCalledTimes(1);
    });

    it("keeps the countdown paused while the pointer or the focus still holds it", () => {
      service[method]("Snack");
      flushDebounce();
      snackBar.emitAfterOpened();

      snackBar.trigger("focusin");
      snackBar.trigger("mouseenter");
      snackBar.trigger("mouseleave");
      jest.advanceTimersByTime(totalDuration * 2);
      expect(snackBar.ref.dismiss).not.toHaveBeenCalled();

      snackBar.trigger("focusout");
      jest.advanceTimersByTime(totalDuration);
      expect(snackBar.ref.dismiss).toHaveBeenCalledTimes(1);
    });
  });

  describe.each([
    { method: "error" as const, panelClass: "error-snackbar" },
    { method: "warning" as const, panelClass: "warning-snackbar" }
  ])("$method()", ({ method, panelClass }) => {
    it("opens the notification component and announces it assertively", () => {
      service[method]("Test message");
      flushDebounce();

      expect(snackBar.openFromComponent).toHaveBeenCalledWith(
        NotificationSnackbarComponent,
        expect.objectContaining({
          duration: undefined,
          politeness: "assertive",
          panelClass: [panelClass]
        })
      );
      expect(snackBar.call(0).message).toBe("Test message");
    });

    it("stays until the user closes it", () => {
      service[method]("Hello");
      flushDebounce();

      jest.advanceTimersByTime(60 * 60 * 1000);
      expect(snackBar.ref.dismiss).not.toHaveBeenCalled();
    });
  });

  it("resets the timer when a new notification opens after the previous flushed", () => {
    service.success("First");
    flushDebounce();
    jest.advanceTimersByTime(2000);

    service.info("Second");
    flushDebounce();
    expect(service.remainingTime).toBe(totalDuration);

    jest.advanceTimersByTime(totalDuration - 1);
    expect(snackBar.ref.dismiss).not.toHaveBeenCalled();

    jest.advanceTimersByTime(1);
    expect(snackBar.ref.dismiss).toHaveBeenCalled();
  });

  it("each method passes a distinct panelClass", () => {
    const classes: string[][] = [];
    for (const method of ["success", "error", "warning", "info"] as const) {
      service[method]("x");
      flushDebounce();
      snackBar.emitAfterDismissed();
      classes.push(snackBar.call(classes.length).config.panelClass as string[]);
    }
    expect(classes).toEqual([["success-snackbar"], ["error-snackbar"], ["warning-snackbar"], ["info-snackbar"]]);
  });

  describe("handleResourceError", () => {
    it("does nothing when error is undefined", () => {
      service.handleResourceError(undefined, "tokens");
      flushDebounce();
      expect(snackBar.openFromComponent).not.toHaveBeenCalled();
    });

    it("uses the nested HttpErrorResponse result message when present", () => {
      const httpError = {
        message: "Http failure response",
        error: { result: { error: { message: "Token not found" } } }
      } as unknown as Error;

      service.handleResourceError(httpError, "tokens");
      flushDebounce();

      expect(snackBar.openFromComponent).toHaveBeenCalledTimes(1);
      const { message, config } = snackBar.call(0);
      expect(message).toBe("Failed to get tokens. Token not found");
      expect(config.panelClass).toEqual(["error-snackbar"]);
    });

    it("falls back to error.message when no nested result message is present", () => {
      const error = new Error("Network down");

      service.handleResourceError(error, "containers");
      flushDebounce();

      expect(snackBar.call(0).message).toBe("Failed to get containers. Network down");
    });
  });

  describe("_flush", () => {
    it("returns early without opening a snackbar when the queue is empty", () => {
      const flush = (service as unknown as { _flush: () => void })._flush.bind(service);
      flush();
      expect(snackBar.openFromComponent).not.toHaveBeenCalled();
    });
  });

  describe("batching", () => {
    it("coalesces multiple errors within the debounce window into one snackbar", () => {
      service.error("First error");
      service.error("Second error");
      service.error("Third error");

      expect(snackBar.openFromComponent).not.toHaveBeenCalled();

      flushDebounce();

      expect(snackBar.openFromComponent).toHaveBeenCalledTimes(1);
      const { message, config } = snackBar.call(0);
      expect(message).toContain("3 errors:");
      expect(message).toContain("• First error");
      expect(message).toContain("• Second error");
      expect(message).toContain("• Third error");
      expect(config.panelClass).toEqual(["error-snackbar"]);
    });

    it("extends the debounce window when new notifications arrive", () => {
      service.error("A");
      jest.advanceTimersByTime(debounceMs - 1);
      service.error("B");

      // First window would have flushed if not extended
      jest.advanceTimersByTime(1);
      expect(snackBar.openFromComponent).not.toHaveBeenCalled();

      jest.advanceTimersByTime(debounceMs);
      expect(snackBar.openFromComponent).toHaveBeenCalledTimes(1);
      const { message } = snackBar.call(0);
      expect(message).toContain("• A");
      expect(message).toContain("• B");
    });

    it("groups mixed-severity batches under separate headers and uses highest severity panel", () => {
      service.success("Saved");
      service.warning("Almost full");
      service.error("Boom");
      flushDebounce();

      expect(snackBar.openFromComponent).toHaveBeenCalledTimes(1);
      const { message, config } = snackBar.call(0);
      expect(config.panelClass).toEqual(["error-snackbar"]);
      expect(config.politeness).toBe("assertive");
      // Headers appear in severity order: error → warning → success
      const errorIdx = message.indexOf("1 error:");
      const warningIdx = message.indexOf("1 warning:");
      const successIdx = message.indexOf("1 success:");
      expect(errorIdx).toBeGreaterThanOrEqual(0);
      expect(warningIdx).toBeGreaterThan(errorIdx);
      expect(successIdx).toBeGreaterThan(warningIdx);
      expect(message).toContain("• Boom");
      expect(message).toContain("• Almost full");
      expect(message).toContain("• Saved");
    });

    it("uses the info panel when the batch only contains info messages", () => {
      service.info("First");
      service.info("Second");
      flushDebounce();

      const { message, config } = snackBar.call(0);
      expect(config.panelClass).toEqual(["info-snackbar"]);
      expect(message).toContain("• First");
      expect(message).toContain("• Second");
    });

    it("uses singular header for a single non-coalesced batch entry per severity", () => {
      service.error("Only one");
      service.warning("Only one warn");
      flushDebounce();
      const { message } = snackBar.call(0);
      expect(message).toContain("1 error:");
      expect(message).toContain("1 warning:");
    });

    it("extends duration for larger batches of timed messages but caps at the max", () => {
      for (let i = 0; i < 30; i++) service.success(`ok ${i}`);
      flushDebounce();
      const max = (service as unknown as { _maxBatchedDuration: number })._maxBatchedDuration;
      expect(service.remainingTime).toBe(max);
    });

    it("does not batch when calls are separated by more than the debounce window", () => {
      service.success("First");
      flushDebounce();
      expect(snackBar.openFromComponent).toHaveBeenCalledTimes(1);
      expect(snackBar.call(0).message).toBe("First");

      // Let the first snackbar dismiss so we don't conflate timers
      jest.advanceTimersByTime(totalDuration);

      service.success("Second");
      flushDebounce();
      expect(snackBar.openFromComponent).toHaveBeenCalledTimes(2);
      expect(snackBar.call(1).message).toBe("Second");
    });
  });

  describe("an error that is still on screen", () => {
    it("stays visible when a later success arrives", () => {
      service.error("Could not save");
      flushDebounce();
      service.success("Saved something else");
      flushDebounce();

      expect(snackBar.openFromComponent).toHaveBeenCalledTimes(2);
      const { message, config } = snackBar.call(1);
      expect(message).toContain("• Could not save");
      expect(message).toContain("• Saved something else");
      expect(config.panelClass).toEqual(["error-snackbar"]);
      jest.advanceTimersByTime(60_000);
      expect(snackBar.ref.dismiss).not.toHaveBeenCalled();
    });

    it("drops a merged success once its time is up without opening the error again", () => {
      service.error("Could not save");
      flushDebounce();
      service.success("Saved something else");
      flushDebounce();
      expect(snackBar.call(1).message).toContain("• Saved something else");

      jest.advanceTimersByTime(60_000);

      expect(snackBar.openFromComponent).toHaveBeenCalledTimes(2);
      expect(snackBar.call(1).message).toBe("1 error:\n• Could not save");
      expect(snackBar.ref.dismiss).not.toHaveBeenCalled();
    });

    it("keeps the lines of the error when it drops a merged success", () => {
      service.error("Could not save");
      flushDebounce();
      service.success("Saved something else");
      flushDebounce();
      const before = snackBar.call(1).config.data!.lines();

      jest.advanceTimersByTime(60_000);

      // Lines with the same keys and texts: the rendered elements of the error stay as they are.
      expect(snackBar.call(1).config.data!.lines()).toEqual(before.slice(0, 2));
    });

    it("drops a merged success from the session warning without opening the warning again", () => {
      service.warning("Session will expire in 30 seconds.");
      flushDebounce();
      service.success("Saved");
      flushDebounce();

      jest.advanceTimersByTime(60_000);

      expect(snackBar.openFromComponent).toHaveBeenCalledTimes(2);
      expect(snackBar.call(1).message).toBe("1 warning:\n• Session will expire in 30 seconds.");
      expect(snackBar.ref.dismiss).not.toHaveBeenCalled();
    });

    it("switches the panel to the persistent warning when a merged timed error runs out", () => {
      service.warning("Session will expire in 30 seconds.");
      flushDebounce();
      service.error("Could not reach the server", { persistent: false });
      flushDebounce();
      const classList = snackBar.ref.containerInstance._elementRef.nativeElement.classList;
      expect(classList.contains("error-snackbar")).toBe(true);

      jest.advanceTimersByTime(60_000);

      expect(snackBar.openFromComponent).toHaveBeenCalledTimes(2);
      expect(classList.contains("error-snackbar")).toBe(false);
      expect(classList.contains("warning-snackbar")).toBe(true);
    });

    it("counts the warnings that stay once a merged timed warning runs out", () => {
      service.warning("Session will expire in 30 seconds.");
      flushDebounce();
      service.warning("Fill in the required fields", { persistent: false });
      flushDebounce();
      expect(snackBar.call(1).message).toContain("2 warnings:");

      jest.advanceTimersByTime(60_000);

      expect(snackBar.openFromComponent).toHaveBeenCalledTimes(2);
      expect(snackBar.call(1).message).toBe("1 warning:\n• Session will expire in 30 seconds.");
    });

    it("holds the countdown of a merged success while the keyboard focus is inside", () => {
      service.error("Could not save");
      flushDebounce();
      service.success("Saved something else");
      flushDebounce();
      snackBar.emitAfterOpened();
      snackBar.trigger("focusin");

      jest.advanceTimersByTime(60_000);
      expect(snackBar.call(1).message).toContain("• Saved something else");

      snackBar.trigger("focusout");
      jest.advanceTimersByTime(60_000);
      expect(snackBar.openFromComponent).toHaveBeenCalledTimes(2);
      expect(snackBar.call(1).message).toBe("1 error:\n• Could not save");
    });

    it("is not opened and announced again when it is reported again", () => {
      service.error("Could not save");
      flushDebounce();
      service.error("Could not save");
      flushDebounce();

      expect(snackBar.openFromComponent).toHaveBeenCalledTimes(1);
      expect(snackBar.ref.dismiss).not.toHaveBeenCalled();
    });

    it("is not listed twice when it is reported again together with a new message", () => {
      service.error("Could not save");
      flushDebounce();
      service.error("Could not save");
      service.success("Saved");
      flushDebounce();

      expect(snackBar.openFromComponent).toHaveBeenCalledTimes(2);
      expect(snackBar.call(1).message.match(/Could not save/g)).toHaveLength(1);
    });

    it("is listed once when it is reported twice in one batch", () => {
      service.error("Could not save");
      service.error("Could not save");
      service.success("Saved");
      flushDebounce();

      expect(snackBar.openFromComponent).toHaveBeenCalledTimes(1);
      expect(snackBar.call(0).message.match(/Could not save/g)).toHaveLength(1);
    });

    it("is opened as a single message when a batch only holds the same error", () => {
      service.error("Could not save");
      service.error("Could not save");
      flushDebounce();

      expect(snackBar.call(0).message).toBe("Could not save");
    });

    it("keeps a merged timed warning and is not announced again when it is reported again", () => {
      service.error("Could not save");
      flushDebounce();
      service.warning("Fill in the required fields", { persistent: false });
      flushDebounce();
      service.error("Could not save");
      flushDebounce();

      expect(snackBar.openFromComponent).toHaveBeenCalledTimes(2);
      expect(snackBar.call(1).message).toContain("• Fill in the required fields");
      expect(snackBar.ref.dismiss).not.toHaveBeenCalled();
    });

    it("is not opened and announced again when a timed warning merged into it is reported again", () => {
      service.error("Could not save");
      flushDebounce();
      service.warning("Fill in the required fields", { persistent: false });
      flushDebounce();
      service.warning("Fill in the required fields", { persistent: false });
      flushDebounce();

      expect(snackBar.openFromComponent).toHaveBeenCalledTimes(2);
    });

    it("keeps a merged timed warning for its full time again when it is reported again", () => {
      service.error("Could not save");
      flushDebounce();
      service.warning("Fill in the required fields", { persistent: false });
      flushDebounce();
      const duration = service.remainingTime;
      jest.advanceTimersByTime(duration - 1000);

      service.warning("Fill in the required fields", { persistent: false });
      flushDebounce();
      jest.advanceTimersByTime(duration - 1);
      expect(snackBar.call(1).message).toContain("• Fill in the required fields");

      jest.advanceTimersByTime(1);
      expect(snackBar.call(1).message).toBe("1 error:\n• Could not save");
      expect(snackBar.openFromComponent).toHaveBeenCalledTimes(2);
    });

    it("drops a merged success that is not reported again when another merged success is", () => {
      service.error("Could not save");
      flushDebounce();
      service.success("Saved A");
      service.success("Saved B");
      flushDebounce();
      const duration = service.remainingTime;
      jest.advanceTimersByTime(duration - 1000);

      service.success("Saved A");
      flushDebounce();

      expect(snackBar.call(1).message).toContain("Saved A");
      expect(snackBar.call(1).message).not.toContain("Saved B");
      expect(snackBar.call(1).message).toContain("Could not save");
      expect(snackBar.openFromComponent).toHaveBeenCalledTimes(2);
    });

    it("starts the countdown of a merged timed warning reported again once the focus leaves", () => {
      service.error("Could not save");
      flushDebounce();
      service.warning("Fill in the required fields", { persistent: false });
      flushDebounce();
      const duration = service.remainingTime;
      snackBar.emitAfterOpened();
      jest.advanceTimersByTime(duration - 1000);
      snackBar.trigger("focusin");

      service.warning("Fill in the required fields", { persistent: false });
      flushDebounce();
      jest.advanceTimersByTime(60_000);
      expect(snackBar.call(1).message).toContain("• Fill in the required fields");

      snackBar.trigger("focusout");
      jest.advanceTimersByTime(duration - 1);
      expect(snackBar.call(1).message).toContain("• Fill in the required fields");
      jest.advanceTimersByTime(1);
      expect(snackBar.call(1).message).toBe("1 error:\n• Could not save");
    });

    it("keeps a merged timed warning that is reported again together with a new message", () => {
      service.error("Could not save");
      flushDebounce();
      service.warning("Fill in the required fields", { persistent: false });
      flushDebounce();
      service.warning("Fill in the required fields", { persistent: false });
      service.success("Saved");
      flushDebounce();

      expect(snackBar.openFromComponent).toHaveBeenCalledTimes(3);
      const { message } = snackBar.call(2);
      expect(message).toContain("• Could not save");
      expect(message.match(/Fill in the required fields/g)).toHaveLength(1);
      expect(message).toContain("• Saved");
    });

    it("does not keep a timed warning merged into it for later notifications", () => {
      service.error("Could not save");
      flushDebounce();
      service.warning("Fill in the required fields", { persistent: false });
      flushDebounce();
      expect(snackBar.call(1).message).toContain("• Fill in the required fields");

      service.success("Saved");
      flushDebounce();

      const { message, config } = snackBar.call(2);
      expect(message).toContain("• Could not save");
      expect(message).toContain("• Saved");
      expect(message).not.toContain("Fill in the required fields");
      expect(config.panelClass).toEqual(["error-snackbar"]);
    });
  });
  describe("a warning with persistent: false", () => {
    it("times out, is announced assertively and is not merged into a later success", () => {
      service.warning("Fill in the required fields", { persistent: false });
      flushDebounce();
      const first = snackBar.call(0);
      expect(first.config.politeness).toBe("assertive");
      jest.advanceTimersByTime(5000);
      expect(snackBar.ref.dismiss).toHaveBeenCalled();

      (snackBar.ref.dismiss as jest.Mock).mockClear();
      service.warning("Fill in the required fields", { persistent: false });
      flushDebounce();
      service.success("Saved");
      flushDebounce();
      const second = snackBar.call(2);
      expect(second.message).toBe("Saved");
      expect(second.config.panelClass).toEqual(["success-snackbar"]);
    });

    it("keeps persistent behaviour when no option is passed", () => {
      service.warning("Careful");
      flushDebounce();
      jest.advanceTimersByTime(60_000);
      expect(snackBar.ref.dismiss).not.toHaveBeenCalled();
    });
  });

  describe("a replaced snackbar", () => {
    type Listeners = Record<string, (() => void)[]>;
    let refs: { ref: MockRef; listeners: Listeners }[];

    beforeEach(() => {
      refs = [];
      snackBar.openFromComponent.mockImplementation(() => {
        const listeners: Listeners = {};
        const ref = {
          afterOpened: jest.fn(() => new Subject<void>()),
          afterDismissed: jest.fn(() => new Subject<void>()),
          onAction: jest.fn(() => new Subject<void>()),
          dismiss: jest.fn(),
          containerInstance: {
            _elementRef: {
              nativeElement: {
                addEventListener: jest.fn((type: string, cb: () => void) => {
                  listeners[type] ??= [];
                  listeners[type].push(cb);
                })
              }
            }
          }
        } as unknown as MockRef;
        refs.push({ ref, listeners });
        return ref;
      });
    });

    const openAndListen = (message: string) => {
      service.success(message);
      flushDebounce();
      const entry = refs[refs.length - 1];
      (entry.ref.afterOpened as jest.Mock).mock.results[0].value.next();
      return entry;
    };
    const fire = (entry: { listeners: Listeners }, type: string) => (entry.listeners[type] || []).forEach((cb) => cb());

    it.each([
      { enter: "mouseenter", leave: "mouseleave" },
      { enter: "focusin", leave: "focusout" }
    ])("does not stop the countdown of the new one on $leave", ({ enter, leave }) => {
      const old = openAndListen("First");
      fire(old, enter);
      const current = openAndListen("Second");

      fire(old, leave);
      jest.advanceTimersByTime(totalDuration);

      expect(current.ref.dismiss).toHaveBeenCalledTimes(1);
      expect(old.ref.dismiss).not.toHaveBeenCalled();
    });

    it.each(["mouseenter", "focusin"])("does not pause the countdown of the new one on %s", (enter) => {
      const old = openAndListen("First");
      const current = openAndListen("Second");

      fire(old, enter);
      jest.advanceTimersByTime(totalDuration);

      expect(current.ref.dismiss).toHaveBeenCalledTimes(1);
    });
  });

  describe("closing an error with the close action", () => {
    interface Entry {
      ref: MockRef;
      action$: Subject<void>;
      dismissed$: Subject<void>;
    }
    let refs: Entry[];

    beforeEach(() => {
      refs = [];
      snackBar.openFromComponent.mockImplementation(() => {
        const action$ = new Subject<void>();
        const dismissed$ = new Subject<void>();
        const ref = {
          afterOpened: jest.fn(() => new Subject<void>()),
          afterDismissed: jest.fn(() => dismissed$.asObservable()),
          onAction: jest.fn(() => action$.asObservable()),
          dismiss: jest.fn(),
          containerInstance: { _elementRef: { nativeElement: { addEventListener: jest.fn() } } }
        } as unknown as MockRef;
        refs.push({ ref, action$, dismissed$ });
        return ref;
      });
    });

    it("does not bring the closed error back when another notification is still in its debounce", () => {
      service.error("Could not save");
      flushDebounce();
      service.success("Saved");
      refs[0].action$.next();
      flushDebounce();

      expect(snackBar.openFromComponent).toHaveBeenCalledTimes(2);
      expect(snackBar.call(1).message).toBe("Saved");
    });

    it("opens a new notification normally after the close", () => {
      service.error("Could not save");
      flushDebounce();
      refs[0].action$.next();
      refs[0].dismissed$.next();
      service.warning("Check the input");
      flushDebounce();

      expect(snackBar.call(1).message).toBe("Check the input");
    });

    it("does not clear the entries of a newer snackbar when the old one finishes dismissing", () => {
      service.error("Could not save");
      flushDebounce();
      refs[0].action$.next();
      service.error("Another problem");
      flushDebounce();
      refs[0].dismissed$.next();
      service.success("Saved");
      flushDebounce();

      const message = snackBar.call(2).message;
      expect(message).toContain("• Another problem");
      expect(message).toContain("• Saved");
    });
  });

  describe("dismiss", () => {
    it("closes the snackbar when the message is the only one on screen", () => {
      service.warning("Session will expire");
      flushDebounce();

      service.dismiss("Session will expire");

      expect(snackBar.ref.dismiss).toHaveBeenCalledTimes(1);
      service.success("Saved");
      flushDebounce();
      expect(snackBar.call(1).message).toBe("Saved");
    });

    it("keeps the other errors on screen", () => {
      service.error("Could not save");
      service.warning("Session will expire");
      flushDebounce();

      service.dismiss("Session will expire");

      expect(snackBar.openFromComponent).toHaveBeenCalledTimes(1);
      expect(snackBar.call(0).message).toBe("1 error:\n• Could not save");
      expect(snackBar.ref.dismiss).not.toHaveBeenCalled();
      jest.advanceTimersByTime(60_000);
      expect(snackBar.ref.dismiss).not.toHaveBeenCalled();
    });

    it("drops a timed message merged into the snackbar with it", () => {
      service.error("Could not save");
      service.warning("Session will expire");
      flushDebounce();
      service.warning("Fill in the required fields", { persistent: false });
      flushDebounce();

      service.dismiss("Session will expire");

      expect(snackBar.openFromComponent).toHaveBeenCalledTimes(2);
      expect(snackBar.call(1).message).toBe("1 error:\n• Could not save");
    });

    it("switches the panel to the warning that stays when the error is dismissed", () => {
      service.error("Could not save");
      service.warning("Session will expire");
      flushDebounce();
      const classList = snackBar.ref.containerInstance._elementRef.nativeElement.classList;

      service.dismiss("Could not save");

      expect(snackBar.openFromComponent).toHaveBeenCalledTimes(1);
      expect(snackBar.call(0).message).toBe("1 warning:\n• Session will expire");
      expect(classList.contains("error-snackbar")).toBe(false);
      expect(classList.contains("warning-snackbar")).toBe(true);
    });

    it("drops the message while it waits for the debounce and keeps the others", () => {
      service.warning("Session will expire");
      service.error("Could not save");
      service.dismiss("Session will expire");
      flushDebounce();

      expect(snackBar.openFromComponent).toHaveBeenCalledTimes(1);
      expect(snackBar.call(0).message).toBe("Could not save");
    });

    it("leaves the snackbar alone when the message is not on screen", () => {
      service.error("Could not save");
      flushDebounce();

      service.dismiss("Session will expire");

      expect(snackBar.openFromComponent).toHaveBeenCalledTimes(1);
      expect(snackBar.ref.dismiss).not.toHaveBeenCalled();
    });
  });

  describe("clear", () => {
    it("closes an open persistent error and stops it from merging into the next notification", () => {
      service.error("Could not save");
      flushDebounce();
      service.clear();
      expect(snackBar.ref.dismiss).toHaveBeenCalled();
      service.success("Saved");
      flushDebounce();

      expect(snackBar.call(1).message).toBe("Saved");
    });

    it("drops notifications still waiting for the debounce", () => {
      service.warning("Session expired");
      service.clear();
      flushDebounce();

      expect(snackBar.openFromComponent).not.toHaveBeenCalled();
    });
  });

  describe("when its injector is destroyed", () => {
    // Every notification opens its snackbar through _open, whichever snackbar method that uses.
    let open: jest.SpyInstance;

    beforeEach(() => {
      open = jest.spyOn(service as unknown as { _open: () => void }, "_open");
    });

    it("drops a notification that still waits for its batch", () => {
      service.warning("Pending");
      TestBed.resetTestingModule();

      flushDebounce();
      expect(open).not.toHaveBeenCalled();
    });

    it("opens nothing for a notification raised afterwards", () => {
      TestBed.resetTestingModule();

      service.error("Late");
      flushDebounce();
      expect(open).not.toHaveBeenCalled();
    });

    it("stops the countdown of the open notification", () => {
      service.success("Open");
      flushDebounce();
      expect(open).toHaveBeenCalledTimes(1);
      TestBed.resetTestingModule();

      jest.advanceTimersByTime(totalDuration);
      expect(snackBar.ref.dismiss).not.toHaveBeenCalled();
    });
  });
});

describe("NotificationService with the Material snack bar", () => {
  let service: NotificationService;
  let open: jest.SpyInstance;

  beforeEach(() => {
    jest.useFakeTimers();
    TestBed.configureTestingModule({ providers: [NotificationService] });
    service = TestBed.inject(NotificationService);
    open = jest.spyOn(TestBed.inject(MatSnackBar), "openFromComponent");
  });

  afterEach(() => {
    service.clear();
    jest.advanceTimersByTime(1000);
    jest.useRealTimers();
  });

  // Runs the debounce, the enter animation and the move of the content into the live region.
  const settle = (ms = 1000) => {
    jest.advanceTimersByTime(ms);
    TestBed.tick();
  };
  const containers = () => document.querySelectorAll("mat-snack-bar-container");
  const liveText = () => containers()[0].querySelector("[aria-live]")!.textContent;

  it.each([
    { method: "error" as const, persistent: "Could not save" },
    { method: "warning" as const, persistent: "Session will expire in 30 seconds." }
  ])("drops a merged success from the $method in the live region it was announced in", ({ method, persistent }) => {
    service[method](persistent);
    settle();
    service.success("Saved something else");
    settle();
    const container = containers()[0];
    const live = container.querySelector("[aria-live]")!;
    const persistentLine = Array.from(live.querySelectorAll(".notification-line")).find(
      (el) => el.textContent === `• ${persistent}`
    )!;
    expect(live.textContent).toContain("Saved something else");

    settle(60_000);

    expect(open).toHaveBeenCalledTimes(2);
    expect(containers()).toHaveLength(1);
    expect(containers()[0]).toBe(container);
    expect(container.querySelector("[aria-live]")).toBe(live);
    expect(liveText()).toContain(persistent);
    expect(liveText()).not.toContain("Saved something else");
    expect(live.contains(persistentLine)).toBe(true);
  });

  it("removes the dismissed session warning from the live region the error was announced in", () => {
    service.error("Could not save");
    service.warning("Session will expire in 30 seconds.");
    settle();
    const container = containers()[0];
    const live = container.querySelector("[aria-live]")!;
    expect(live.textContent).toContain("Session will expire in 30 seconds.");

    service.dismiss("Session will expire in 30 seconds.");
    settle();

    expect(open).toHaveBeenCalledTimes(1);
    expect(containers()).toHaveLength(1);
    expect(containers()[0]).toBe(container);
    expect(liveText()).toContain("Could not save");
    expect(liveText()).not.toContain("Session will expire");
  });
});
