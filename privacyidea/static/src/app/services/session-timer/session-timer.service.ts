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
import { computed, effect, inject, Injectable, Signal, signal, untracked } from "@angular/core";
import { MatDialogRef } from "@angular/material/dialog";
import { Router } from "@angular/router";
import { AbstractDialogComponent } from "@components/shared/dialog/abstract-dialog/abstract-dialog.component";
import {
  SESSION_EXPIRY_MESSAGE_ID,
  SessionExpiryDialogComponent,
  SessionExpiryDialogData,
  SessionExpiryDialogResult
} from "@components/shared/dialog/session-expiry-dialog/session-expiry-dialog.component";
import { AuthService, AuthServiceInterface } from "@services/auth/auth.service";
import { DialogService, DialogServiceInterface } from "@services/dialog/dialog.service";
import { NotificationService, NotificationServiceInterface } from "@services/notification/notification.service";

const EXPIRY_WARNING_MS = 30_000;

export interface SessionTimerServiceInterface {
  remainingTime: Signal<number | undefined>;

  initialTimerStart(): void;

  startTimer(): void;

  resetTimer(): void;

  startRefreshingRemainingTime(): void;

  stopTimers(): void;
}

@Injectable({ providedIn: "root" })
export class SessionTimerService implements SessionTimerServiceInterface {
  private readonly router = inject(Router);
  private readonly notificationService: NotificationServiceInterface = inject(NotificationService);
  private readonly authService: AuthServiceInterface = inject(AuthService);
  private readonly dialogService: DialogServiceInterface = inject(DialogService);
  private expiryDialog: MatDialogRef<
    AbstractDialogComponent<SessionExpiryDialogData, SessionExpiryDialogResult>,
    SessionExpiryDialogResult
  > | null = null;
  // Set once the warning has been shown for the current expiry, so a dismissed warning does not come back.
  private warned = false;
  private timer: ReturnType<typeof setTimeout> | undefined;
  private logoutTimer: ReturnType<typeof setTimeout> | undefined;
  private intervalId: ReturnType<typeof setInterval> | undefined;
  private startTime = signal(Date.now());
  private loginTime = signal(Date.now());
  private currentTime = signal(Date.now());
  private readonly logoutTimeMs = computed(() => {
    // Logout time which can be refreshed by user activity
    let logoutTime = this.authService.logoutTimeS();
    if (logoutTime === null) return null;
    logoutTime *= 1_000;
    const offset = this.currentTime() - this.startTime();
    if (offset > 0) {
      // Initially, loginTime and startTime are set to the actual time which can cause a negative offset.
      logoutTime -= offset;
    }
    return Math.max(0, logoutTime);
  });
  private readonly jwtLogoutTimeMs = computed(() => {
    // Logout time based on JWT token expiration, cannot be refreshed by user activity
    let jwtLogoutTime = this.authService.jwtLogoutTimeS();
    if (jwtLogoutTime === null) return null;
    jwtLogoutTime *= 1_000;
    const offset = this.currentTime() - this.loginTime();
    if (offset > 0) {
      // Initially, loginTime and currentTime are set to the actual time which can cause a negative offset.
      jwtLogoutTime -= offset;
    }
    return Math.max(0, jwtLogoutTime);
  });
  private readonly activityExtendsSession = computed(() => {
    const logoutTime = this.logoutTimeMs();
    const jwtLogoutTime = this.jwtLogoutTimeMs();
    return logoutTime !== null && (jwtLogoutTime === null || jwtLogoutTime - logoutTime > EXPIRY_WARNING_MS);
  });
  remainingTime = computed(() => {
    if (this.jwtLogoutTimeMs() == null && this.logoutTimeMs() == null) return;
    if (this.logoutTimeMs() == null) return this.jwtLogoutTimeMs() ?? undefined;
    if (this.jwtLogoutTimeMs() == null) return this.logoutTimeMs() ?? undefined;
    return Math.min(this.jwtLogoutTimeMs() ?? 0, this.logoutTimeMs() ?? 0);
  });

  constructor() {
    effect(() => {
      const remainingTime = this.remainingTime();
      if (remainingTime === undefined) {
        return;
      }
      if (remainingTime > 0 && remainingTime <= EXPIRY_WARNING_MS + 1_000 && !this.warned) {
        // The time refreshes once a second and can step from exactly 31 s to exactly 30 s, so the warning
        // comes at the first value at or below 31 s instead of waiting for one inside a one-second window.
        this.warned = true;
        untracked(() => this.openExpiryWarning(remainingTime));
      }
    });
  }

  initialTimerStart(): void {
    this.loginTime.set(Date.now());
    this.startRefreshingRemainingTime();
    this.startTimer();
  }

  startTimer(): void {
    this.resetTimer();
    // Read before the restart, so it describes the expiry the current warning is about.
    if (this.activityExtendsSession()) {
      // The restarted inactivity timer ends the current expiry, so its warning is out of date and the next
      // expiry warns again, however short the restarted session is. When the session limit ends the session,
      // activity does not move the expiry, so its warning stays open instead of closing and reopening.
      this.warned = false;
      this.closeExpiryWarning();
    }
    this.startTime.set(Date.now());
    let sessionTimeoutMs = this.remainingTime();
    if (sessionTimeoutMs != null) {
      // Trigger logout slightly before the actual timeout to already open the notification and ensure the user sees it
      sessionTimeoutMs = Math.max(0, sessionTimeoutMs - 500);
      this.timer = setTimeout(() => {
        this.handleSessionTimeout();
      }, sessionTimeoutMs);
    } else {
      clearTimeout(this.timer);
      this.timer = undefined;
      console.warn("Session timeout is not defined. Cannot start session timer.");
    }
  }

  resetTimer(): void {
    if (this.timer) {
      clearTimeout(this.timer);
    }
  }

  startRefreshingRemainingTime(): void {
    this.clearRefreshInterval();
    this.intervalId = setInterval(() => {
      this.currentTime.set(Date.now());
    }, 1000);
  }

  /**
   * Disarms everything the ended session armed -- including the delay between the expiry
   * warning and the logout it triggers, which would otherwise still end a session that began
   * inside that window.
   */
  stopTimers(): void {
    this.closeExpiryWarning();
    this.warned = false;
    this.resetTimer();
    this.timer = undefined;
    clearTimeout(this.logoutTimer);
    this.logoutTimer = undefined;
    this.clearRefreshInterval();
    this.intervalId = undefined;
  }

  /**
   * The warning is a dialog, so it stays until the user acts on it (WCAG 2.2.1). Its time is not
   * announced on every tick; the message names the time at which the session ends.
   */
  private openExpiryWarning(remainingTime: number): void {
    if (this.expiryDialog) {
      return;
    }
    const dialogRef = this.dialogService.openDialog<SessionExpiryDialogData, SessionExpiryDialogResult>({
      component: SessionExpiryDialogComponent,
      data: {
        remainingTime: this.remainingTime,
        extendable: this.activityExtendsSession(),
        endsAt: new Date(Date.now() + remainingTime)
      },
      // Only the dialog's own button or the service closes it, so Escape and a backdrop click cannot skip it.
      configOverride: { ariaDescribedBy: SESSION_EXPIRY_MESSAGE_ID, disableClose: true }
    });
    this.expiryDialog = dialogRef;
    dialogRef.afterClosed().subscribe((staySignedIn) => {
      if (this.expiryDialog === dialogRef) {
        this.expiryDialog = null;
      }
      if (staySignedIn === true && this.authService.isAuthenticated()) {
        this.startTimer();
      }
    });
  }

  private closeExpiryWarning(): void {
    this.expiryDialog?.close();
    this.expiryDialog = null;
  }

  private handleSessionTimeout(): void {
    this.closeExpiryWarning();
    this.notificationService.warning(
      $localize`:@@common.yourSessionHas:Your session has expired. You will be logged out and redirected to the login page.`
    );
    // Keep notification visible for 1.5s before logging out to ensure the user sees it
    this.logoutTimer = setTimeout(() => {
      this.clearRefreshInterval();
      this.resetTimer();
      this.authService.logout();
    }, 1500);
  }

  private clearRefreshInterval(): void {
    if (this.intervalId) {
      clearInterval(this.intervalId);
    }
  }
}
