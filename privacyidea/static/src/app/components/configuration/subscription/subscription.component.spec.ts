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
import { AXE_TIMEOUT, axe } from "@testing/axe";
import { ComponentFixture, TestBed } from "@angular/core/testing";
import { MatDialogRef } from "@angular/material/dialog";
import { MatSnackBarModule } from "@angular/material/snack-bar";
import { By } from "@angular/platform-browser";
import { AbstractDialogComponent } from "@components/shared/dialog/abstract-dialog/abstract-dialog.component";
import { SimpleConfirmationDialogComponent } from "@components/shared/dialog/confirmation-dialog/confirmation-dialog.component";
import { AuthService } from "@services/auth/auth.service";
import { DialogService } from "@services/dialog/dialog.service";
import { NotificationService } from "@services/notification/notification.service";
import { SubscriptionService } from "@services/subscription/subscription.service";
import { MockDialogService, MockNotificationService, MockPiResponse } from "@testing/mock-services";
import { expectsTableStateGating } from "@testing/table-state-gating";
import { MockAuthService } from "@testing/mock-services/mock-auth-service";
import { MockSubscriptionService } from "@testing/mock-services/mock-subscription-service";
import { of } from "rxjs";
import { SubscriptionComponent } from "./subscription.component";

describe("SubscriptionComponent", () => {
  let component: SubscriptionComponent;
  let fixture: ComponentFixture<SubscriptionComponent>;
  let subscriptionService: MockSubscriptionService;
  let notificationService: MockNotificationService;
  let authService: MockAuthService;
  let dialogService: MockDialogService;

  const mockSubscriptions = {
    app1: {
      application: "app1",
      timedelta: -20,
      level: "Gold",
      num_users: 100,
      active_users: 50,
      num_tokens: 200,
      active_tokens: 80,
      num_clients: 10,
      date_from: "2024-01-01",
      date_till: "2025-01-01",
      for_name: "Customer A",
      for_email: "a@example.com",
      for_address: "Address A",
      for_phone: "123",
      for_url: "http://a.com",
      for_comment: "Comment A",
      by_name: "Issuer X",
      by_url: "http://x.com",
      by_address: "Address X",
      by_email: "x@example.com",
      by_phone: "456"
    }
  };

  beforeEach(async () => {
    subscriptionService = new MockSubscriptionService();
    notificationService = new MockNotificationService();
    authService = new MockAuthService();
    dialogService = new MockDialogService();

    await TestBed.configureTestingModule({
      imports: [SubscriptionComponent, MatSnackBarModule],
      providers: [
        { provide: SubscriptionService, useValue: subscriptionService },
        { provide: NotificationService, useValue: notificationService },
        { provide: AuthService, useValue: authService },
        { provide: DialogService, useValue: dialogService }
      ]
    }).compileComponents();

    fixture = TestBed.createComponent(SubscriptionComponent);
    component = fixture.componentInstance;
  });

  it("gates the table on its read right, row count and filter", () => {
    expectsTableStateGating({
      state: component.tableState
    });
  });

  it("should create", () => {
    fixture.detectChanges();
    expect(component).toBeTruthy();
  });

  it("hides the file input with the hidden attribute and no style attribute", () => {
    fixture.detectChanges();

    const fileInput: HTMLInputElement = fixture.nativeElement.querySelector('input[type="file"]');
    expect(fileInput.hidden).toBe(true);
    expect(fileInput.hasAttribute("style")).toBe(false);
  });

  it("should render subscriptions", () => {
    subscriptionService.subscriptionsResource.set(MockPiResponse.fromValue(mockSubscriptions));
    fixture.detectChanges();

    const detailElements = fixture.debugElement.queryAll(By.css(".subscription-details"));
    expect(detailElements.length).toBe(1);
    expect(fixture.nativeElement.textContent).toContain("app1");
    expect(fixture.nativeElement.textContent).toContain("Gold");
  });

  it("should show valid subscription alert when timedelta < -14", () => {
    subscriptionService.subscriptionsResource.set(MockPiResponse.fromValue(mockSubscriptions));
    fixture.detectChanges();

    const alert = fixture.debugElement.query(By.css(".alert-success"));
    expect(alert).toBeTruthy();
    expect(alert.nativeElement.textContent).toContain("Valid subscription");
  });

  it("should show warning alert when -14 <= timedelta < 0", () => {
    const subscriptions = {
      app1: { ...mockSubscriptions.app1, timedelta: -5 }
    };
    subscriptionService.subscriptionsResource.set(MockPiResponse.fromValue(subscriptions));
    fixture.detectChanges();

    const alert = fixture.debugElement.query(By.css(".alert-warning"));
    expect(alert).toBeTruthy();
    expect(alert.nativeElement.textContent).toContain("Subscription about to expire");
  });

  it("should show danger alert when timedelta >= 0", () => {
    const subscriptions = {
      app1: { ...mockSubscriptions.app1, timedelta: 5 }
    };
    subscriptionService.subscriptionsResource.set(MockPiResponse.fromValue(subscriptions));
    fixture.detectChanges();

    const alert = fixture.debugElement.query(By.css(".alert-danger"));
    expect(alert).toBeTruthy();
    expect(alert.nativeElement.textContent).toContain("Subscription expired");
  });

  it("should call upload and show success snackbar", () => {
    fixture.detectChanges();
    const file = new File([""], "test.txt");
    const event = {
      currentTarget: {
        files: [file]
      }
    } as unknown as Event;

    subscriptionService.uploadSubscriptionFile.mockReturnValue(of(MockPiResponse.fromValue({})));

    component.upload(event);

    expect(subscriptionService.uploadSubscriptionFile).toHaveBeenCalledWith(file);
    expect(notificationService.success).toHaveBeenCalledWith("File uploaded successfully.");
    expect(subscriptionService.reload).toHaveBeenCalled();
  });

  it("should call deleteSubscription and show success snackbar when confirmed", () => {
    fixture.detectChanges();
    subscriptionService.deleteSubscription.mockReturnValue(of(MockPiResponse.fromValue(true)));
    dialogService.openDialog.mockReturnValue({
      afterClosed: () => of(true)
    } as unknown as MatDialogRef<AbstractDialogComponent<unknown, boolean>, boolean>);

    component.deleteSubscription("app1");

    expect(dialogService.openDialog).toHaveBeenCalledWith({
      component: SimpleConfirmationDialogComponent,
      data: {
        title: "Delete Subscription",
        items: ["app1"],
        itemType: "subscription",
        confirmAction: { label: "Delete", value: true, type: "destruct" }
      }
    });
    expect(subscriptionService.deleteSubscription).toHaveBeenCalledWith("app1");
    expect(notificationService.success).toHaveBeenCalledWith("Subscription deleted successfully.");
    expect(subscriptionService.reload).toHaveBeenCalled();
  });

  it("should not call deleteSubscription when cancelled", () => {
    fixture.detectChanges();
    dialogService.openDialog.mockReturnValue({
      afterClosed: () => of(false)
    } as unknown as MatDialogRef<AbstractDialogComponent<unknown, boolean>, boolean>);

    component.deleteSubscription("app1");

    expect(dialogService.openDialog).toHaveBeenCalled();
    expect(subscriptionService.deleteSubscription).not.toHaveBeenCalled();
    expect(notificationService.warning).not.toHaveBeenCalled();
    expect(subscriptionService.reload).not.toHaveBeenCalled();
  });

  it("should hide delete button if action not allowed", () => {
    authService.actionAllowed.mockReturnValue(false);
    subscriptionService.subscriptionsResource.set(MockPiResponse.fromValue(mockSubscriptions));
    fixture.detectChanges();

    const deleteBtn = fixture.debugElement.query(By.css(".action-button-delete-secondary"));
    expect(deleteBtn).toBeFalsy();
  });

  it("should show delete button if action allowed", () => {
    authService.actionAllowed.mockReturnValue(true);
    subscriptionService.subscriptionsResource.set(MockPiResponse.fromValue(mockSubscriptions));
    fixture.detectChanges();

    const deleteBtn = fixture.debugElement.query(By.css(".action-button-delete-secondary"));
    expect(deleteBtn).toBeTruthy();
  });

  it("passes the axe accessibility checks", async () => {
    fixture.detectChanges();
    await fixture.whenStable();
    expect(await axe(fixture.nativeElement)).toHaveNoViolations();
  }, AXE_TIMEOUT);
});
