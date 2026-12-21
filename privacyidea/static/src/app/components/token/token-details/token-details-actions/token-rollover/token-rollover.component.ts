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

import { Component, WritableSignal, computed, inject, signal, viewChild } from "@angular/core";
import { EnrollmentResponse, TokenEnrollmentData } from "@app/mappers/token-api-payload/_token-api-payload.mapper";
import { getTokenApiPayloadMapper } from "@app/mappers/token-api-payload/token-api-payload-mapper-registry";
import { AbstractDialogComponent } from "@components/shared/dialog/abstract-dialog/abstract-dialog.component";
import { DialogWrapperComponent } from "@components/shared/dialog/dialog-wrapper/dialog-wrapper.component";
import { EnrollTokenTypeSwitchComponent } from "@components/shared/enroll-token-type-switch/enroll-token-type-switch.component";
import { EnrollmentFlow } from "@components/token/token-enrollment/enrollment-flow";
import { ENROLL_FORM_FIELD_OPTIONS } from "@components/token/token-enrollment/token-enrollment.constants";
import { TokenEnrollmentSuccessComponent } from "@components/token/token-enrollment/token-enrollment-success/token-enrollment-success.component";
import { DialogAction } from "@models/dialog";
import { DialogService, DialogServiceInterface } from "@services/dialog/dialog.service";
import { NotificationService, NotificationServiceInterface } from "@services/notification/notification.service";
import { SystemService, SystemServiceInterface } from "@services/system/system.service";
import { TokenDetails, TokenService, TokenServiceInterface } from "@services/token/token.service";
import { UserService, UserServiceInterface } from "@services/user/user.service";
import { Observable, lastValueFrom } from "rxjs";

@Component({
  selector: "app-token-rollover",
  imports: [DialogWrapperComponent, EnrollTokenTypeSwitchComponent],
  standalone: true,
  templateUrl: "./token-rollover.component.html",
  styleUrl: "./token-rollover.component.scss",
  providers: [ENROLL_FORM_FIELD_OPTIONS]
})
export class TokenRolloverComponent extends AbstractDialogComponent<
  {
    token: TokenDetails;
  },
  boolean
> {
  protected readonly tokenService: TokenServiceInterface = inject(TokenService);
  protected readonly notificationService: NotificationServiceInterface = inject(NotificationService);
  protected readonly dialogService: DialogServiceInterface = inject(DialogService);
  protected readonly userService: UserServiceInterface = inject(UserService);
  private readonly systemService: SystemServiceInterface = inject(SystemService);

  token: WritableSignal<TokenEnrollmentData | null> = signal(null);
  title = computed(() => $localize`:@@token.rolloverToken:Rollover Token ${this.token()?.serial || ""}:SERIAL:`);
  serial = signal<string | null | undefined>(null);
  // The rollover dialog closes before the enrollment dialog opens, the flow runs all steps on its own.
  readonly enrollmentFlow = new EnrollmentFlow({
    successStep: () => TokenEnrollmentSuccessComponent,
    onStepClosed: () => this.tokenService.tokenDetailResource.reload()
  });

  // Set while the rollover request runs, so a second click does not roll the token over again.
  protected readonly rollingOver = signal(false);
  dialogActions = computed<DialogAction<boolean>[]>(() => [
    {
      type: "confirm",
      label: $localize`:@@common.rollover:Rollover`,
      value: true,
      disabled: this.rollingOver()
    }
  ]);

  protected readonly enrollSwitch = viewChild(EnrollTokenTypeSwitchComponent);

  constructor() {
    super();
    // The enrollment form of the token's type reads its defaults from the system config.
    this.systemService.useSystemConfigWhile(signal(true));
    const mapperObject = getTokenApiPayloadMapper(this.data.token.tokentype);
    if (!mapperObject) {
      return;
    }
    this.token.set(mapperObject.fromTokenDetailsToEnrollmentData(this.data.token));
    this.tokenService.selectedTokenType.set({ key: this.token()!.type, name: "", text: "", info: "" });
    this.serial.set(this.token()!.serial);
  }

  private _toPromise<T>(observable: Observable<T> | Promise<T>): Promise<T> {
    if (observable instanceof Promise) {
      return observable;
    } else {
      return lastValueFrom(observable);
    }
  }

  async rolloverToken() {
    if (this.rollingOver()) {
      return;
    }
    if (!this.token()) {
      this.notificationService.warning($localize`:@@token.noTokenSelected:No token selected for rollover.`);
      return;
    }

    const strategy = this.enrollSwitch()?.currentStrategy();
    if (!strategy) {
      this.notificationService.warning(
        $localize`:@@token.rolloverAction:Rollover action is not available for the selected token type.`,
        { persistent: false }
      );
      return;
    }

    const basicOptions: TokenEnrollmentData = {
      type: this.token()!.type,
      serial: this.token()!.serial,
      description: this.token()!.description,
      rollover: true
    };

    const enrollmentArgs = strategy.buildEnrollmentArgs(basicOptions);
    if (!enrollmentArgs) {
      this.notificationService.warning(
        $localize`:@@common.pleaseFillAllOrCorrect:Please fill in all required fields or correct invalid entries.`,
        { persistent: false }
      );
      return;
    }

    let enrollmentResponse: EnrollmentResponse | null;
    this.rollingOver.set(true);
    try {
      enrollmentResponse = await this._toPromise(this.tokenService.enrollToken(enrollmentArgs));
    } catch {
      // enrollToken() has already notified about the failure.
      return;
    } finally {
      this.rollingOver.set(false);
    }

    this.enrollmentFlow.start(
      {
        response: enrollmentResponse,
        enrollParameters: enrollmentArgs,
        tokenType: enrollmentArgs.data.type,
        rollover: true
      },
      enrollmentResponse ? (strategy.firstStep?.(enrollmentResponse, enrollmentArgs.data) ?? null) : null
    );
    // The enrollment dialog takes over, so it does not open on top of the rollover form.
    this.dialogRef.close();
    if (enrollmentResponse) {
      this.enrollmentFlow.continue(enrollmentResponse);
    }
  }
}
