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

import { CommonModule, NgClass } from "@angular/common";
import {
  Component,
  OnDestroy,
  OnInit,
  ViewChild,
  WritableSignal,
  computed,
  effect,
  inject,
  linkedSignal,
  signal,
  untracked
} from "@angular/core";
import { form, maxLength } from "@angular/forms/signals";
import { MatButton, MatIconButton } from "@angular/material/button";
import { MatOption } from "@angular/material/core";
import { MatIcon } from "@angular/material/icon";
import { MatLabel } from "@angular/material/form-field";
import { MatFormField, MatSelect } from "@angular/material/select";
import { MatTooltip } from "@angular/material/tooltip";
import { Router } from "@angular/router";
import { PiResponse } from "@app/app.component";
import { BaseApiPayloadMapper, TokenEnrollmentPayload } from "@app/mappers/token-api-payload/_token-api-payload.mapper";
import { getTokenApiPayloadMapper } from "@app/mappers/token-api-payload/token-api-payload-mapper-registry";
import { ROUTE_PATHS } from "@app/route_paths";
import {
  ContainerCreatedDialogComponent,
  ContainerCreationDialogData
} from "@components/container/container-create/container-created-dialog/container-created-dialog.component";
import {
  ContainerRegistrationCompletedDialogComponent,
  ContainerRegistrationCompletedDialogData
  // eslint-disable-next-line @stylistic/max-len
} from "@components/container/container-create/container-registration-completed-dialog/container-registration-completed-dialog.component";
import {
  ContainerTokensEnrolledDialogComponent,
  ContainerTokensEnrolledDialogData
  // eslint-disable-next-line @stylistic/max-len
} from "@components/container/container-create/container-tokens-enrolled-dialog/container-tokens-enrolled-dialog.component";
import {
  ContainerRegistrationModel,
  emptyRegistration,
  registrationRules
  // eslint-disable-next-line @stylistic/max-len
} from "@components/container/container-registration/container-registration-config/container-registration-config.component";
import { ContainerCreateFormComponent } from "@components/shared/container-create-form/container-create-form.component";
import { ScrollToTopDirective } from "@components/shared/directives/app-scroll-to-top.directive";
import { StickyHeaderDirective } from "@components/shared/directives/sticky-header.directive";
import { UserAssignmentComponent } from "@components/token/user-assignment/user-assignment.component";
import { AuthService, AuthServiceInterface } from "@services/auth/auth.service";
import { ContainerTemplateService } from "@services/container-template/container-template.service";
import {
  ContainerCreateData,
  ContainerRegisterData,
  ContainerService,
  ContainerServiceInterface,
  ContainerTokenNotCreated,
  ContainerTemplate,
  ContainerType
} from "@services/container/container.service";
import { DialogService, DialogServiceInterface } from "@services/dialog/dialog.service";
import { NotificationService, NotificationServiceInterface } from "@services/notification/notification.service";
import { PendingChangesService } from "@services/pending-changes/pending-changes.service";
import { EnrollTokenArguments, TokenService, TokenServiceInterface, TokenTypeKey } from "@services/token/token.service";
import { UserService, UserServiceInterface } from "@services/user/user.service";
import { injectRevealInvalid } from "@utils/form-state.utils";
import { firstValueFrom } from "rxjs";
import { TooltipAriaLabelDirective } from "@components/shared/directives/tooltip-aria-label.directive";

interface ContainerCreateModel {
  description: string;
  registration: ContainerRegistrationModel;
}

function emptyCreateModel(): ContainerCreateModel {
  return { description: "", registration: emptyRegistration() };
}

@Component({
  selector: "app-container-create",
  imports: [
    TooltipAriaLabelDirective,
    MatButton,
    MatFormField,
    MatIcon,
    MatLabel,
    MatOption,
    MatSelect,
    MatIconButton,
    MatTooltip,
    ScrollToTopDirective,
    StickyHeaderDirective,
    NgClass,
    CommonModule,
    UserAssignmentComponent,
    ContainerCreateFormComponent
  ],
  templateUrl: "./container-create.component.html",
  styleUrl: "./container-create.component.scss"
})
export class ContainerCreateComponent implements OnInit, OnDestroy {
  protected readonly userService: UserServiceInterface = inject(UserService);
  protected readonly containerService: ContainerServiceInterface = inject(ContainerService);
  protected readonly containerTemplateService = inject(ContainerTemplateService);
  protected readonly notificationService: NotificationServiceInterface = inject(NotificationService);
  protected readonly tokenService: TokenServiceInterface = inject(TokenService);
  protected readonly dialogService: DialogServiceInterface = inject(DialogService);
  protected readonly authService: AuthServiceInterface = inject(AuthService);
  private readonly router = inject(Router);
  private readonly pendingChangesService = inject(PendingChangesService);

  @ViewChild(UserAssignmentComponent) userAssignmentComponent!: UserAssignmentComponent;

  readonly model = signal<ContainerCreateModel>(emptyCreateModel());
  readonly form = form(this.model, (f) => {
    maxLength(f.description, this.tokenService.maxDescriptionLength);
    registrationRules(f.registration, {
      value: () => this.model().registration,
      active: () => this.generateQRCode(),
      hasOwner: () => this.isUserSelected()
    });
  });
  containerSerial = this.containerService.containerSerial;
  selectedUser = this.userService.selectionUsernameFilter;
  selectedUserRealm = this.userService.selectedUserRealm;
  isUserSelected = computed(() => this.userService.selectionUsernameFilter() !== "");
  protected readonly showUserAssignment = computed(() => this.authService.actionAllowed("container_assign_user"));

  templateOptions = this.containerTemplateService.templates;
  selectedTemplate: WritableSignal<ContainerTemplate> = linkedSignal({
    source: this.containerService.selectedContainerType,
    computation: (selectedContainerType, previous) => {
      if (previous?.value && selectedContainerType?.containerType === previous.value.container_type) {
        return previous.value;
      }
      return this._getEmptyTemplate();
    }
  });
  templateIsSelected = computed(() => this.selectedTemplate()?.name !== "");

  availableTokenTypes = computed(() => {
    const containerType = this.selectedTemplate()?.container_type;
    return containerType ? this.containerTemplateService.getTokenTypesForContainerType(containerType) : [];
  });

  generateQRCode: WritableSignal<boolean> = linkedSignal({
    source: this.containerService.selectedContainerType,
    computation: (containerType?: ContainerType) =>
      containerType?.containerType === "smartphone" &&
      this.authService.actionAllowed("container_register") &&
      this.authService.actionAllowed("container_create")
  });

  registerResponse = signal<PiResponse<ContainerRegisterData> | null>(null);
  protected tokensNotCreated: ContainerTokenNotCreated[] = [];
  protected allTokensFailed = false;
  public dialogData = signal<ContainerCreationDialogData | null>(null);

  constructor() {
    this.containerSerial.set("");
    this.containerService.containerDetailsResource.set(undefined);

    effect(() => {
      this.containerService.selectedContainerType();
      untracked(() => this.resetCreateOptions());
    });

    effect(() => {
      const containerDetail = this.containerService.containerDetail();
      if (!containerDetail) return;

      if (containerDetail?.info?.registration_state === "registered") {
        const serial = containerDetail.serial;
        this.dialogService.closeAllDialogs();
        this.openRegistrationCompletedDialog(serial);
      }
    });
  }

  ngOnInit(): void {
    this.pendingChangesService.registerHasChanges(
      () => this.form().dirty() || this.selectedTemplate().name !== "" || this.selectedUser() !== ""
    );
    this.pendingChangesService.registerValidChanges(() => this.formValid());
    this.pendingChangesService.registerSave(() => this._saveForPendingChanges());
  }

  private async _saveForPendingChanges(): Promise<boolean> {
    const containerType = this.containerService.selectedContainerType()?.containerType;
    if (!this.formValid()) {
      this.revealInvalidFields();
      return false;
    }
    if (!containerType) return false;

    const createData: ContainerCreateData = {
      type: containerType,
      description: this.model().description,
      user: this.userAssignmentComponent?.onlyAddToRealm()
        ? ""
        : this.userAssignmentComponent?.userFilter() || this.userService.selectedUser()?.username || ""
    };
    if (createData.user || this.userAssignmentComponent?.onlyAddToRealm()) {
      createData.realm = this.selectedUserRealm();
    }
    Object.assign(createData, this.templateCreateData());

    try {
      await firstValueFrom(this.containerService.createContainer(createData));
      return true;
    } catch {
      return false;
    }
  }

  ngOnDestroy(): void {
    this.containerService.stopPolling();
    this.pendingChangesService.clearAllRegistrations();
  }

  /**
   * The create form is valid, and so is the user assignment once it is shown.
   */
  protected formValid(): boolean {
    return this.form().valid() && (this.userAssignmentComponent?.valid() ?? true);
  }

  protected onTemplateChange(template: ContainerTemplate) {
    this.selectedTemplate.set(template);
  }

  protected clearTemplateSelection() {
    this.selectedTemplate.set(this._getEmptyTemplate());
  }

  protected compareTemplates = (t1: ContainerTemplate | null, t2: ContainerTemplate | null): boolean => {
    return t1?.name === t2?.name;
  };

  private readonly revealInvalid = injectRevealInvalid();

  private revealInvalidFields(): void {
    this.revealInvalid(this.form, () => this.userAssignmentComponent?.touchAll());
  }

  createContainer() {
    if (!this.formValid()) {
      this.revealInvalidFields();
      return;
    }
    this.registerResponse.set(null);
    const containerType = this.containerService.selectedContainerType()?.containerType;
    if (!containerType) return;

    const createData: ContainerCreateData = {
      type: containerType,
      description: this.model().description,
      user: this.userAssignmentComponent?.onlyAddToRealm()
        ? ""
        : this.userAssignmentComponent?.userFilter() || this.userService.selectedUser()?.username || ""
    };

    if (createData.user || this.userAssignmentComponent?.onlyAddToRealm()) {
      createData.realm = this.selectedUserRealm();
    }

    const template = this.selectedTemplate();
    Object.assign(createData, this.templateCreateData());

    this.containerService.createContainer(createData).subscribe({
      next: (response) => {
        const containerSerial = response.result?.value?.container_serial;
        if (!containerSerial) {
          this.notificationService.error(
            $localize`:@@container.containerCreation:Container creation failed. No container serial returned.`
          );
          return;
        }
        const tokensNotCreated = response.result?.value?.tokens_not_created ?? [];
        const allTokensFailed =
          tokensNotCreated.length > 0 && Object.keys(response.result?.value?.tokens ?? {}).length === 0;
        this.tokensNotCreated = tokensNotCreated;
        this.allTokensFailed = allTokensFailed;
        this.pendingChangesService.clearAllRegistrations();
        if (this.generateQRCode()) {
          this.registerContainer(containerSerial);
        } else {
          const tokensRecord = response.result?.value?.tokens;
          const templateTokens = [...(template?.template_options.tokens ?? [])];
          const enrolledTokens = tokensRecord
            ? Object.entries(tokensRecord).map(([serial, detail]) => ({
                ...detail,
                serial,
                enrollmentParameters: this.buildEnrollmentParameters(detail.type, serial, templateTokens)
              }))
            : [];
          if (enrolledTokens.length > 0) {
            this.openTokensEnrolledDialog({ enrolledTokens, containerSerial, tokensNotCreated });
          } else {
            this.onCreationSuccess(containerSerial);
          }
        }
      }
    });
  }

  /**
   * The template part of the create request: the template selected on the page, if it has tokens.
   */
  protected templateCreateData(): Pick<ContainerCreateData, "name" | "template" | "template_name"> {
    const template = this.selectedTemplate();
    return template && template.template_options.tokens.length > 0 ? { name: template.name, template } : {};
  }

  protected buildEnrollmentParameters(
    tokenType: TokenTypeKey,
    serial: string,
    templateTokens: TokenEnrollmentPayload[]
  ): EnrollTokenArguments {
    const mapper = getTokenApiPayloadMapper(tokenType) ?? new BaseApiPayloadMapper();
    const templateIndex = templateTokens.findIndex((token) => token.type === tokenType);
    const payload =
      templateIndex >= 0 ? templateTokens.splice(templateIndex, 1)[0] : ({ type: tokenType } as TokenEnrollmentPayload);
    return {
      data: { ...mapper.fromApiPayload(payload), serial: serial, generateOnServer: true },
      mapper: mapper
    };
  }

  protected onCreationSuccess(serial: string) {
    if (this.allTokensFailed) {
      // The create page navigates away without a dialog, so the toast is the only place the failure is shown.
      const notCreated = this.tokensNotCreated.map((entry) => `${entry.type} (${entry.error})`).join(", ");
      this.notificationService.error(
        $localize`:@@container.noTokenCreated:The container was created, but none of the tokens of the template was created: ${notCreated}:notCreated:`
      );
    }
    this.router.navigate([ROUTE_PATHS.CONTAINERS_DETAILS, serial]);
  }

  protected registerContainer(serial: string, regenerate = false) {
    const registration = this.model().registration;
    this.containerService
      .registerContainer({
        container_serial: serial,
        passphrase_user: registration.store,
        passphrase_response: registration.response,
        passphrase_prompt: registration.prompt
      })
      .subscribe((registerResponse) => {
        this.registerResponse.set(registerResponse);
        if (regenerate) {
          this.dialogData.update((data) => (data ? { ...data, response: registerResponse } : data));
        } else {
          this.containerSerial.set(serial);
          this.openRegistrationDialog(registerResponse, serial);
        }
      });
  }

  reopenEnrollmentDialog() {
    const currentResponse = this.registerResponse();
    if (currentResponse) {
      this.openRegistrationDialog(currentResponse, this.containerService.containerSerial());
    }
  }

  protected openRegistrationDialog(response: PiResponse<ContainerRegisterData>, serial: string) {
    this.dialogData.set({
      response: response,
      containerSerial: this.containerSerial,
      registerContainer: this.registerContainer.bind(this),
      tokensNotCreated: this.tokensNotCreated,
      allTokensFailed: this.allTokensFailed
    });

    const dialogRef = this.dialogService.openDialog({
      component: ContainerCreatedDialogComponent,
      data: this.dialogData
    });

    this.containerService.startPolling(serial);
    dialogRef.afterClosed().subscribe(() => this.containerService.stopPolling());
  }

  protected openTokensEnrolledDialog(data: ContainerTokensEnrolledDialogData) {
    this.dialogService.openDialog({
      component: ContainerTokensEnrolledDialogComponent,
      data,
      configOverride: { minWidth: "750px", disableClose: true }
    });
  }

  protected openRegistrationCompletedDialog(serial: string) {
    this.dialogService.openDialog({
      component: ContainerRegistrationCompletedDialogComponent,
      data: { containerSerial: serial } as ContainerRegistrationCompletedDialogData
    });
  }

  protected resetCreateOptions = () => {
    this.registerResponse.set(null);
    this.form().reset(emptyCreateModel());
    this.clearTemplateSelection();
  };

  private _getEmptyTemplate(): ContainerTemplate {
    return {
      container_type: this.containerService.selectedContainerType()?.containerType ?? "",
      default: false,
      name: "",
      template_options: { tokens: [] }
    };
  }
}
