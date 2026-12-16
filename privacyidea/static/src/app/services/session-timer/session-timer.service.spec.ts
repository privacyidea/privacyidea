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
import { WritableSignal } from "@angular/core";
import { TestBed } from "@angular/core/testing";
import { Router } from "@angular/router";
import { SessionExpiryDialogComponent } from "@components/shared/dialog/session-expiry-dialog/session-expiry-dialog.component";
import { AuthService } from "@services/auth/auth.service";
import { DialogService } from "@services/dialog/dialog.service";
import { NotificationService, NotificationServiceInterface } from "@services/notification/notification.service";
import { MockNotificationService, MockRouter } from "@testing/mock-services";
import { MockAuthService } from "@testing/mock-services/mock-auth-service";
import { MockDialogService } from "@testing/mock-services/mock-dialog-service";
import { MockMatDialogRef } from "@testing/mock-mat-dialog-ref";
import { SessionTimerService } from "./session-timer.service";

interface SessionTimerInternals {
  startTime: WritableSignal<number>;
  loginTime: WritableSignal<number>;
  currentTime: WritableSignal<number>;
  notificationService: NotificationServiceInterface;
  logoutTimeMs: () => number | null;
  jwtLogoutTimeMs: () => number | null;
}

describe("SessionTimerService", () => {
  let service: SessionTimerService;
  let internals: SessionTimerInternals;
  let router: MockRouter;
  let authService: MockAuthService;
  let notify: MockNotificationService;
  let dialogs: MockDialogService;

  beforeEach(() => {
    jest.useFakeTimers();
    jest.setSystemTime(Date.parse("2025-01-01T00:00:00.000Z"));

    TestBed.configureTestingModule({
      providers: [
        { provide: Router, useClass: MockRouter },
        { provide: AuthService, useClass: MockAuthService },
        { provide: NotificationService, useClass: MockNotificationService },
        { provide: DialogService, useClass: MockDialogService },
        SessionTimerService
      ]
    });

    router = TestBed.inject(Router) as unknown as MockRouter;
    notify = TestBed.inject(NotificationService) as unknown as MockNotificationService;
    dialogs = TestBed.inject(DialogService) as unknown as MockDialogService;
    service = TestBed.inject(SessionTimerService);
    internals = service as unknown as SessionTimerInternals;
    authService = TestBed.inject(AuthService) as unknown as MockAuthService;
  });

  afterEach(() => {
    jest.clearAllTimers();
    jest.useRealTimers();
    jest.restoreAllMocks();
  });

  it("should be created", () => {
    expect(service).toBeTruthy();
  });

  it("remainingTime is undefined when no logout time is configured", () => {
    authService.logoutTimeS.set(null);
    authService.jwtLogoutTimeS.set(null);
    expect(service.remainingTime()).toBeUndefined();
  });

  it("remainingTime uses jwt time if logout time is not set", () => {
    authService.logoutTimeS.set(null);
    authService.jwtLogoutTimeS.set(30);
    internals.startTime.set(Date.now());
    internals.currentTime.set(Date.now());
    expect(service.remainingTime()).toEqual(30_000);
  });

  it("remainingTime uses logout time if jwt time is not set", () => {
    authService.logoutTimeS.set(20);
    authService.jwtLogoutTimeS.set(null);
    internals.startTime.set(Date.now());
    internals.currentTime.set(Date.now());
    expect(service.remainingTime()).toEqual(20_000);
  });

  it("remainingTime allows 0 values", () => {
    authService.logoutTimeS.set(0);
    authService.jwtLogoutTimeS.set(null);
    internals.startTime.set(Date.now());
    internals.currentTime.set(Date.now());
    expect(service.remainingTime()).toEqual(0);

    authService.logoutTimeS.set(null);
    authService.jwtLogoutTimeS.set(0);
    expect(service.remainingTime()).toEqual(0);

    authService.logoutTimeS.set(0);
    authService.jwtLogoutTimeS.set(0);
    expect(service.remainingTime()).toEqual(0);
  });

  it("remainingTime uses shortest time if both are given", () => {
    authService.logoutTimeS.set(20);
    authService.jwtLogoutTimeS.set(30);
    internals.startTime.set(Date.now());
    internals.currentTime.set(Date.now());
    expect(service.remainingTime()).toEqual(20_000);

    authService.logoutTimeS.set(40);
    authService.jwtLogoutTimeS.set(30);
    internals.startTime.set(Date.now());
    internals.currentTime.set(Date.now());
    expect(service.remainingTime()).toEqual(30_000);
  });

  it("startTimer warns when logout time is not defined and does not schedule timeout", () => {
    const warnSpy = jest.spyOn(console, "warn").mockReturnValue();
    authService.logoutTimeS.set(null);
    authService.jwtLogoutTimeS.set(null);
    service.startTimer();
    jest.advanceTimersByTime(60_000);
    expect(warnSpy).toHaveBeenCalledWith("Session timeout is not defined. Cannot start session timer.");
    expect(authService.logout).not.toHaveBeenCalled();
    expect(router.navigate).not.toHaveBeenCalled();
  });

  describe("expiry warning", () => {
    const warnAt30Seconds = () => {
      service.initialTimerStart();
      TestBed.tick();
    };
    const openedDialog = () => dialogs.openDialog.mock.results[0].value as MockMatDialogRef<unknown, boolean>;
    const dialogData = () => dialogs.openDialog.mock.calls[0][0].data;

    it("opens a dialog instead of a notification that disappears", () => {
      authService.logoutTimeS.set(30.5);
      authService.jwtLogoutTimeS.set(600);

      warnAt30Seconds();

      expect(dialogs.openDialog).toHaveBeenCalledTimes(1);
      expect(dialogs.openDialog).toHaveBeenCalledWith(
        expect.objectContaining({
          component: SessionExpiryDialogComponent,
          configOverride: expect.objectContaining({ disableClose: true })
        })
      );
      expect(dialogs.openDialog).toHaveBeenCalledWith(
        expect.objectContaining({
          configOverride: expect.objectContaining({ ariaDescribedBy: "session-expiry-message" })
        })
      );
      expect(notify.warning).not.toHaveBeenCalled();
    });

    it("offers to stay signed in when inactivity ends the session", () => {
      authService.logoutTimeS.set(30.5);
      authService.jwtLogoutTimeS.set(600);

      warnAt30Seconds();

      expect(dialogData().extendable).toBe(true);
      expect(dialogData().endsAt.getTime()).toBe(Date.now() + 30_500);
      expect(dialogData().remainingTime()).toBe(30_500);
    });

    it("does not offer more time when the session limit ends the session", () => {
      authService.logoutTimeS.set(600);
      authService.jwtLogoutTimeS.set(30.5);

      warnAt30Seconds();

      expect(dialogData().extendable).toBe(false);
    });

    it("does not offer more time when the session limit ends at the same moment", () => {
      authService.logoutTimeS.set(30.5);
      authService.jwtLogoutTimeS.set(30.5);

      warnAt30Seconds();

      expect(dialogData().extendable).toBe(false);
    });

    it("offers to stay signed in when inactivity ends the session shortly before the session limit", () => {
      authService.logoutTimeS.set(30.5);
      authService.jwtLogoutTimeS.set(50);

      warnAt30Seconds();

      expect(dialogData().extendable).toBe(true);
      expect(dialogData().endsAt.getTime()).toBe(Date.now() + 30_500);
    });

    it("warns when the time steps from exactly 31 s to exactly 30 s", () => {
      authService.logoutTimeS.set(600);
      authService.jwtLogoutTimeS.set(45);
      service.initialTimerStart();
      TestBed.tick();

      jest.advanceTimersByTime(14_000);
      TestBed.tick();
      expect(service.remainingTime()).toBe(31_000);
      jest.advanceTimersByTime(1_000);
      TestBed.tick();
      expect(service.remainingTime()).toBe(30_000);

      expect(dialogs.openDialog).toHaveBeenCalledTimes(1);
    });

    it("does not warn again after OK on the session limit warning", () => {
      authService.logoutTimeS.set(600);
      authService.jwtLogoutTimeS.set(30.5);
      warnAt30Seconds();

      openedDialog().close(false);
      jest.advanceTimersByTime(5_000);
      TestBed.tick();

      expect(dialogs.openDialog).toHaveBeenCalledTimes(1);
    });

    it("warns again before the next expiry once the session has been extended", () => {
      authService.logoutTimeS.set(31.5);
      authService.jwtLogoutTimeS.set(600);
      service.initialTimerStart();
      jest.advanceTimersByTime(1_000);
      TestBed.tick();
      expect(dialogs.openDialog).toHaveBeenCalledTimes(1);

      openedDialog().close(true);
      internals.currentTime.set(Date.now());
      TestBed.tick();
      jest.advanceTimersByTime(1_000);
      TestBed.tick();

      expect(dialogs.openDialog).toHaveBeenCalledTimes(2);
    });

    it("opens the dialog only once while it is open", () => {
      authService.logoutTimeS.set(30.9);
      warnAt30Seconds();
      // One refresh interval, so the warning effect runs again while the dialog is open.
      jest.advanceTimersByTime(1_000);
      TestBed.tick();

      expect(dialogs.openDialog).toHaveBeenCalledTimes(1);
    });

    it("restarts the inactivity timer when Stay signed in is chosen", () => {
      authService.logoutTimeS.set(30.5);
      authService.jwtLogoutTimeS.set(600);
      warnAt30Seconds();
      jest.advanceTimersByTime(10_000);
      const startTimerSpy = jest.spyOn(service, "startTimer");

      openedDialog().close(true);

      expect(startTimerSpy).toHaveBeenCalled();
      internals.currentTime.set(Date.now());
      expect(service.remainingTime()).toBe(30_500);
    });

    it("does not restart the timer when the dialog is closed otherwise", () => {
      authService.logoutTimeS.set(30.5);
      authService.jwtLogoutTimeS.set(600);
      warnAt30Seconds();
      const startTimerSpy = jest.spyOn(service, "startTimer");

      openedDialog().close(false);

      expect(startTimerSpy).not.toHaveBeenCalled();
    });

    it("closes the dialog once activity has extended the session", () => {
      authService.logoutTimeS.set(60.5);
      authService.jwtLogoutTimeS.set(600);
      service.initialTimerStart();
      // The remaining time refreshes once a second: after 30s it is 30.5s, inside the warning window.
      jest.advanceTimersByTime(30_000);
      TestBed.tick();
      expect(dialogs.openDialog).toHaveBeenCalledTimes(1);
      const closeSpy = openedDialog().close;

      service.startTimer();
      internals.currentTime.set(Date.now());
      TestBed.tick();

      expect(closeSpy).toHaveBeenCalled();
    });

    it("closes the dialog on activity and warns again when the policy is 31 s or shorter", () => {
      authService.logoutTimeS.set(20);
      authService.jwtLogoutTimeS.set(600);
      service.initialTimerStart();
      TestBed.tick();
      expect(dialogs.openDialog).toHaveBeenCalledTimes(1);
      const first = openedDialog();

      jest.advanceTimersByTime(5_000);
      service.startTimer();
      internals.currentTime.set(Date.now());
      TestBed.tick();

      expect(first.close).toHaveBeenCalled();
      // The restarted session is inside the warning window again, so it warns for the new expiry.
      expect(dialogs.openDialog).toHaveBeenCalledTimes(2);
    });

    it("keeps the session limit warning open when activity cannot extend the session", () => {
      authService.logoutTimeS.set(600);
      authService.jwtLogoutTimeS.set(30.5);
      warnAt30Seconds();
      const first = openedDialog();

      service.startTimer();
      jest.advanceTimersByTime(1_000);
      TestBed.tick();

      expect(first.close).not.toHaveBeenCalled();
      expect(dialogs.openDialog).toHaveBeenCalledTimes(1);
    });

    it("warns about the session limit after staying signed in shortly before it", () => {
      authService.logoutTimeS.set(60.5);
      authService.jwtLogoutTimeS.set(100);
      const loginTime = Date.now();
      service.initialTimerStart();
      // After 30 s the inactivity timeout is 30.5 s away and the session limit 70 s.
      jest.advanceTimersByTime(30_000);
      TestBed.tick();
      expect(dialogData().extendable).toBe(true);

      // The restarted inactivity timeout ends 9.5 s before the session limit, so it still ends the session first.
      openedDialog().close(true);
      jest.advanceTimersByTime(30_000);
      TestBed.tick();
      expect(dialogs.openDialog).toHaveBeenCalledTimes(2);
      expect(dialogs.openDialog.mock.calls[1][0].data.extendable).toBe(true);
      expect(dialogs.openDialog.mock.calls[1][0].data.endsAt.getTime()).toBe(Date.now() + 30_500);

      // Staying signed in again moves the end to the session limit, which gets its own warning.
      (dialogs.openDialog.mock.results[1].value as MockMatDialogRef<unknown, boolean>).close(true);
      jest.advanceTimersByTime(9_000);
      TestBed.tick();

      expect(dialogs.openDialog).toHaveBeenCalledTimes(3);
      expect(dialogs.openDialog.mock.calls[2][0].data.extendable).toBe(false);
      expect(dialogs.openDialog.mock.calls[2][0].data.endsAt.getTime()).toBe(loginTime + 100_000);
    });

    it("closes the dialog when the session times out", () => {
      authService.logoutTimeS.set(30.5);
      authService.jwtLogoutTimeS.set(600);
      warnAt30Seconds();
      const closeSpy = openedDialog().close;

      jest.advanceTimersByTime(30_500);

      expect(closeSpy).toHaveBeenCalled();
      expect(notify.warning).toHaveBeenCalledWith(
        "Your session has expired. You will be logged out and redirected to the login page."
      );
    });

    it("closes the dialog when the timers stop", () => {
      authService.logoutTimeS.set(30.5);
      warnAt30Seconds();
      const closeSpy = openedDialog().close;

      service.stopTimers();

      expect(closeSpy).toHaveBeenCalled();
    });
  });

  it("startTimer schedules timeout and triggers logout on expiry", () => {
    authService.logoutTimeS.set(2);
    const clearIntervalSpy = jest.spyOn(globalThis, "clearInterval");

    service.startRefreshingRemainingTime();
    service.startTimer();

    jest.advanceTimersByTime(2000);
    expect(notify.warning).toHaveBeenCalledWith(
      "Your session has expired. You will be logged out and redirected to the login page."
    );
    jest.advanceTimersByTime(1500);
    expect(authService.logout).toHaveBeenCalled();
    expect(clearIntervalSpy).toHaveBeenCalled();
  });

  it("resetTimer cancels a scheduled timeout", () => {
    authService.logoutTimeS.set(1);
    service.startTimer();
    service.resetTimer();

    jest.advanceTimersByTime(2000);

    expect(authService.logout).not.toHaveBeenCalled();
    expect(router.navigate).not.toHaveBeenCalled();
  });

  it("startRefreshingRemainingTime updates remainingTime every second", () => {
    authService.logoutTimeS.set(10);

    service.startTimer();
    const initial = service.remainingTime()!;
    expect(initial).toBeGreaterThanOrEqual(10_000 - 5);

    service.startRefreshingRemainingTime();
    jest.advanceTimersByTime(3000);

    const after3s = service.remainingTime()!;
    expect(after3s).toBeLessThanOrEqual(7000 + 25);
    expect(after3s).toBeGreaterThanOrEqual(6500);
  });

  it("stopTimers keeps the ended session's timeout from logging the next one out", () => {
    authService.logoutTimeS.set(2);
    service.initialTimerStart();

    service.stopTimers();
    jest.advanceTimersByTime(60_000);

    expect(notify.warning).not.toHaveBeenCalled();
    expect(authService.logout).not.toHaveBeenCalled();
  });

  it("startRefreshingRemainingTime keeps a single interval running", () => {
    service.startRefreshingRemainingTime();
    const afterFirst = jest.getTimerCount();
    service.startRefreshingRemainingTime();
    expect(jest.getTimerCount()).toBe(afterFirst);
  });

  it("shows the warning when remainingTime enters the 30–31s window", async () => {
    authService.logoutTimeS.set(31);
    service.startTimer();

    const t = Date.now();
    internals.startTime.set(t);
    internals.currentTime.set(t + 500);

    await Promise.resolve();
    jest.runOnlyPendingTimers();
    TestBed.tick();

    expect(dialogs.openDialog).toHaveBeenCalledWith(
      expect.objectContaining({ component: SessionExpiryDialogComponent })
    );
  });

  it("remainingTime counts down relative to startTime when timer restarted", () => {
    authService.logoutTimeS.set(5);
    service.startRefreshingRemainingTime();

    service.startTimer();
    const initial = service.remainingTime()!;
    expect(initial).toBeGreaterThanOrEqual(4900);

    jest.advanceTimersByTime(2000);
    service.startTimer();
    internals.currentTime.set(Date.now());

    const resetValue = service.remainingTime()!;
    expect(resetValue).toBeGreaterThanOrEqual(4900);
    expect(resetValue).toBeLessThanOrEqual(5000);
  });

  it("logoutTimeMs clamps negative values to zero", () => {
    authService.logoutTimeS.set(-10);
    internals.startTime.set(Date.now());
    internals.currentTime.set(Date.now());
    expect(internals.logoutTimeMs()).toBe(0);
  });

  it("logoutTimeMs allows 0 value", () => {
    authService.logoutTimeS.set(0);
    internals.startTime.set(Date.now());
    internals.currentTime.set(Date.now());
    expect(internals.logoutTimeMs()).toBe(0);
  });

  it("logoutTimeMs returns correct value for positive input", () => {
    authService.logoutTimeS.set(100);
    internals.startTime.set(Date.now());
    internals.currentTime.set(Date.now());
    expect(internals.logoutTimeMs()).toBe(100_000);
  });

  it("logoutTimeMs returns null for null input", () => {
    authService.logoutTimeS.set(null);
    expect(internals.logoutTimeMs()).toBeNull();
  });

  it("jwtLogoutTimeMs clamps negative values to zero", () => {
    authService.jwtLogoutTimeS.set(-10);
    internals.loginTime.set(Date.now());
    internals.currentTime.set(Date.now());
    expect(internals.jwtLogoutTimeMs()).toBe(0);
  });

  it("jwtLogoutTimeMs allows 0", () => {
    authService.jwtLogoutTimeS.set(0);
    internals.loginTime.set(Date.now());
    internals.currentTime.set(Date.now());
    expect(internals.jwtLogoutTimeMs()).toBe(0);
  });

  it("jwtLogoutTimeMs returns correct value for positive input", () => {
    authService.jwtLogoutTimeS.set(100);
    internals.loginTime.set(Date.now());
    internals.currentTime.set(Date.now());
    expect(internals.jwtLogoutTimeMs()).toBe(100_000);
  });

  it("jwtLogoutTimeMs returns null for null input", () => {
    authService.jwtLogoutTimeS.set(null);
    expect(internals.jwtLogoutTimeMs()).toBeNull();
  });

  it("initiallyStartTimer sets loginTime, strats time refreshing and starts timer", () => {
    const startTimerSpy = jest.spyOn(service, "startTimer");
    const startRefreshingSpy = jest.spyOn(service, "startRefreshingRemainingTime");

    internals.startTime.set(Date.now() - 5000);
    internals.loginTime.set(Date.now() - 5000);
    internals.currentTime.set(Date.now() - 5000);

    service.initialTimerStart();

    expect(internals.loginTime()).toBeGreaterThanOrEqual(Date.now() - 500);
    expect(internals.startTime()).toBeGreaterThanOrEqual(Date.now() - 500);
    expect(startRefreshingSpy).toHaveBeenCalled();
    expect(startTimerSpy).toHaveBeenCalled();
  });
});
