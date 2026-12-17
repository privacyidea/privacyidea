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
import { AuthService } from "@services/auth/auth.service";
import { NotificationService, NotificationServiceInterface } from "@services/notification/notification.service";
import { MockNotificationService, MockRouter } from "@testing/mock-services";
import { MockAuthService } from "@testing/mock-services/mock-auth-service";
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

  beforeEach(() => {
    jest.useFakeTimers();
    jest.setSystemTime(Date.parse("2025-01-01T00:00:00.000Z"));

    TestBed.configureTestingModule({
      providers: [
        { provide: Router, useClass: MockRouter },
        { provide: AuthService, useClass: MockAuthService },
        { provide: NotificationService, useClass: MockNotificationService },
        SessionTimerService
      ]
    });

    router = TestBed.inject(Router) as unknown as MockRouter;
    notify = TestBed.inject(NotificationService) as unknown as MockNotificationService;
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

    it("tells how to stay signed in when inactivity ends the session", () => {
      authService.logoutTimeS.set(30.5);
      authService.jwtLogoutTimeS.set(600);

      warnAt30Seconds();

      expect(notify.warning).toHaveBeenCalledWith(
        "Session will expire in 30 seconds. Click, press a key or move the mouse to stay signed in."
      );
    });

    it("does not promise more time when the session limit ends the session", () => {
      authService.logoutTimeS.set(600);
      authService.jwtLogoutTimeS.set(30.5);

      warnAt30Seconds();

      expect(notify.warning).toHaveBeenCalledWith("Session will expire in 30 seconds.");
    });

    it.each([
      ["at the same moment", 30.5],
      ["shortly after", 50]
    ])("does not promise more time when the session limit ends %s", (_, jwtLogoutTimeS) => {
      authService.logoutTimeS.set(30.5);
      authService.jwtLogoutTimeS.set(jwtLogoutTimeS);

      warnAt30Seconds();

      expect(notify.warning).toHaveBeenCalledWith("Session will expire in 30 seconds.");
    });

    it("closes only the warning once activity extends the session", () => {
      authService.logoutTimeS.set(60.5);
      authService.jwtLogoutTimeS.set(600);
      service.initialTimerStart();
      jest.advanceTimersByTime(30_000);
      TestBed.tick();
      const warning = "Session will expire in 30 seconds. Click, press a key or move the mouse to stay signed in.";
      expect(notify.warning).toHaveBeenCalledWith(warning);
      expect(notify.dismiss).not.toHaveBeenCalled();

      service.startTimer();
      TestBed.tick();

      expect(notify.dismiss).toHaveBeenCalledTimes(1);
      expect(notify.dismiss).toHaveBeenCalledWith(warning);
      expect(notify.clear).not.toHaveBeenCalled();

      jest.advanceTimersByTime(1_000);
      TestBed.tick();
      expect(notify.dismiss).toHaveBeenCalledTimes(1);
    });

    it("keeps the warning when activity cannot extend the session", () => {
      authService.logoutTimeS.set(600);
      authService.jwtLogoutTimeS.set(60.5);
      service.initialTimerStart();
      jest.advanceTimersByTime(30_000);
      TestBed.tick();
      expect(notify.warning).toHaveBeenCalledWith("Session will expire in 30 seconds.");

      service.startTimer();
      jest.advanceTimersByTime(1_000);
      TestBed.tick();

      expect(notify.dismiss).not.toHaveBeenCalled();
    });

    it("does not carry the warning of an ended session into the next one", () => {
      const warning = "Session will expire in 30 seconds. Click, press a key or move the mouse to stay signed in.";
      authService.logoutTimeS.set(60.5);
      authService.jwtLogoutTimeS.set(600);
      service.initialTimerStart();
      jest.advanceTimersByTime(30_000);
      TestBed.tick();
      expect(notify.warning).toHaveBeenCalledWith(warning);

      service.stopTimers();
      authService.logoutTimeS.set(null);
      authService.jwtLogoutTimeS.set(null);
      TestBed.tick();
      notify.warning.mockClear();
      notify.dismiss.mockClear();

      authService.logoutTimeS.set(60.5);
      authService.jwtLogoutTimeS.set(600);
      service.initialTimerStart();
      TestBed.tick();
      jest.advanceTimersByTime(30_000);
      TestBed.tick();

      expect(notify.warning).toHaveBeenCalledTimes(1);
      expect(notify.warning).toHaveBeenCalledWith(warning);
      expect(notify.dismiss).not.toHaveBeenCalled();
    });

    it("closes the warning before it tells that the session has expired", () => {
      const warning = "Session will expire in 30 seconds. Click, press a key or move the mouse to stay signed in.";
      const expired = "Your session has expired. You will be logged out and redirected to the login page.";
      authService.logoutTimeS.set(60.5);
      authService.jwtLogoutTimeS.set(600);
      service.initialTimerStart();
      jest.advanceTimersByTime(30_000);
      TestBed.tick();
      expect(notify.warning).toHaveBeenCalledWith(warning);

      jest.advanceTimersByTime(30_000);
      TestBed.tick();

      expect(notify.warning).toHaveBeenLastCalledWith(expired);
      expect(notify.dismiss).toHaveBeenCalledTimes(1);
      expect(notify.dismiss).toHaveBeenCalledWith(warning);
      // Dismissed first: the expired message is not merged into the warning that asks for activity
      expect(notify.dismiss.mock.invocationCallOrder[0]).toBeLessThan(notify.warning.mock.invocationCallOrder[1]);

      jest.advanceTimersByTime(1_500);
      service.stopTimers();
      TestBed.tick();
      expect(authService.logout).toHaveBeenCalled();
      expect(notify.dismiss).toHaveBeenCalledTimes(1);
      expect(notify.clear).not.toHaveBeenCalled();
    });

    it("closes only the warning when the session ends another way", () => {
      const warning = "Session will expire in 30 seconds. Click, press a key or move the mouse to stay signed in.";
      authService.logoutTimeS.set(60.5);
      authService.jwtLogoutTimeS.set(600);
      service.initialTimerStart();
      jest.advanceTimersByTime(30_000);
      TestBed.tick();
      expect(notify.warning).toHaveBeenCalledWith(warning);

      service.stopTimers();
      TestBed.tick();

      expect(notify.dismiss).toHaveBeenCalledTimes(1);
      expect(notify.dismiss).toHaveBeenCalledWith(warning);
      expect(notify.clear).not.toHaveBeenCalled();
    });

    it("does not close anything when a session that showed no warning ends", () => {
      authService.logoutTimeS.set(60.5);
      authService.jwtLogoutTimeS.set(600);
      service.initialTimerStart();
      jest.advanceTimersByTime(10_000);
      TestBed.tick();

      service.stopTimers();

      expect(notify.dismiss).not.toHaveBeenCalled();
    });

    it("does not close anything when activity extends a session that showed no warning", () => {
      authService.logoutTimeS.set(60.5);
      authService.jwtLogoutTimeS.set(600);
      service.initialTimerStart();
      jest.advanceTimersByTime(10_000);
      TestBed.tick();

      service.startTimer();
      TestBed.tick();

      expect(notify.dismiss).not.toHaveBeenCalled();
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

  it("shows a 30s warning when remainingTime enters the 30–31s window", async () => {
    authService.logoutTimeS.set(31);
    service.startTimer();

    const snackSpy = jest.spyOn(internals.notificationService, "warning");

    const t = Date.now();
    internals.startTime.set(t);
    internals.currentTime.set(t + 500);

    await Promise.resolve();
    jest.runOnlyPendingTimers();

    expect(snackSpy).toHaveBeenCalledWith(
      "Session will expire in 30 seconds. Click, press a key or move the mouse to stay signed in."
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
