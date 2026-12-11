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

import { Component, computed, effect, inject, OnDestroy, OnInit, signal, untracked, viewChild } from "@angular/core";
import { takeUntilDestroyed } from "@angular/core/rxjs-interop";
import { form, FormField } from "@angular/forms/signals";
import { MatButtonModule } from "@angular/material/button";
import { MatFormFieldModule } from "@angular/material/form-field";
import { MatIconModule } from "@angular/material/icon";
import { MatInputModule } from "@angular/material/input";
import { MatProgressSpinner } from "@angular/material/progress-spinner";
import { MatSelectModule } from "@angular/material/select";
import { ActivatedRoute, Router } from "@angular/router";
import { ROUTE_PARAMS, ROUTE_PATHS } from "@app/route_paths";
import {
  MachineResolverHostsTabComponent
} from "@components/machine-resolver/machine-resolver-hosts-tab/machine-resolver-hosts-tab.component";
import {
  MachineResolverLdapTabComponent
} from "@components/machine-resolver/machine-resolver-ldap-tab/machine-resolver-ldap-tab.component";
import { ClearableInputComponent } from "@components/shared/clearable-input/clearable-input.component";
import { CopyButtonComponent } from "@components/shared/copy-button/copy-button.component";
import {
  SimpleConfirmationDialogComponent
} from "@components/shared/dialog/confirmation-dialog/confirmation-dialog.component";
import {
  SaveAndExitDialogComponent
} from "@components/shared/dialog/save-and-exit-dialog/save-and-exit-dialog.component";
import { ScrollToTopDirective } from "@components/shared/directives/app-scroll-to-top.directive";
import { AuthService, AuthServiceInterface } from "@services/auth/auth.service";
import { DialogService, DialogServiceInterface } from "@services/dialog/dialog.service";
import {
  MachineResolver,
  MachineResolverData,
  MachineResolverService,
  MachineResolverServiceInterface
} from "@services/machine-resolver/machine-resolver.service";
import { NotificationService, NotificationServiceInterface } from "@services/notification/notification.service";
import { PendingChangesService } from "@services/pending-changes/pending-changes.service";
import { deepCopy } from "@utils/deep-copy.utils";
import { ERR, identifierName, RESOLVER_RESERVED_NAMES } from "@utils/form-rules.utils";
import { clearField, hasError, injectRevealInvalid } from "@utils/form-state.utils";
import { lastValueFrom } from "rxjs";

interface ResolverNameModel {
  resolvername: string;
}

@Component({
  selector: "app-machine-resolver-details",
  templateUrl: "./machine-resolver-details.component.html",
  styleUrls: ["./machine-resolver-details.component.scss"],
  standalone: true,
  imports: [
    FormField,
    MatButtonModule,
    MatFormFieldModule,
    MatIconModule,
    MatInputModule,
    MatSelectModule,
    ClearableInputComponent,
    CopyButtonComponent,
    ScrollToTopDirective,
    MachineResolverHostsTabComponent,
    MachineResolverLdapTabComponent,
    MatProgressSpinner
  ]
})
export class MachineResolverDetailsComponent implements OnInit, OnDestroy {
  protected readonly ERR = ERR;
  protected readonly hasError = hasError;

  readonly machineResolverService: MachineResolverServiceInterface = inject(MachineResolverService);
  readonly authService: AuthServiceInterface = inject(AuthService);
  readonly dialogService: DialogServiceInterface = inject(DialogService);
  readonly notificationService: NotificationServiceInterface = inject(NotificationService);
  private readonly pendingChangesService = inject(PendingChangesService);
  private readonly revealInvalid = injectRevealInvalid();
  private readonly router = inject(Router);
  private readonly route = inject(ActivatedRoute);

  private static withName(resolver: MachineResolver, name: string): MachineResolver {
    return { ...resolver, resolvername: name, data: { ...resolver.data, resolver: name } };
  }

  // A data field that is empty is the same as one that is absent, so a field typed and cleared again is no change.
  // The type in the data repeats the type of the resolver, which the backend does not return with the stored data.
  private static comparable(resolver: MachineResolver): MachineResolver {
    const data = Object.fromEntries(
      Object.entries(resolver.data).filter(([key, value]) => value !== "" && key !== "type")
    );
    return { ...resolver, data: data as unknown as MachineResolverData };
  }

  private static readonly machineResolverDefault: MachineResolver = {
    resolvername: "",
    type: "hosts",
    data: { resolver: "", type: "hosts" }
  };

  private _loadedName: string | null = null;

  readonly machineResolverTypes = this.machineResolverService.allMachineResolverTypes;

  readonly hostsTab = viewChild(MachineResolverHostsTabComponent);
  readonly ldapTab = viewChild(MachineResolverLdapTabComponent);
  readonly activeTab = computed(() => this.hostsTab() ?? this.ldapTab());

  readonly selectedName = signal<string>("");
  readonly isEditMode = computed(() => this.selectedName() !== "");

  readonly canMakeChanges = computed(() => !this.isEditMode() || this.authService.actionAllowed("mresolverwrite"));
  readonly canDeleteMachineResolver = computed(
    () => this.isEditMode() && this.authService.actionAllowed("mresolverdelete")
  );

  // The name is held by nameForm. currentMachineResolver carries the type and the data of the active tab.
  readonly nameModel = signal<ResolverNameModel>({ resolvername: "" });
  readonly nameForm = form(this.nameModel, (f) => {
    identifierName(f.resolvername, { reserved: RESOLVER_RESERVED_NAMES });
  });

  readonly originalMachineResolver = signal<MachineResolver>(
    deepCopy(MachineResolverDetailsComponent.machineResolverDefault)
  );
  readonly currentMachineResolver = signal<MachineResolver>(
    deepCopy(MachineResolverDetailsComponent.machineResolverDefault)
  );

  // The resolver as posted: the name of the form, also carried in the data.
  readonly machineResolverToSave = computed(() =>
    MachineResolverDetailsComponent.withName(this.currentMachineResolver(), this.nameModel().resolvername)
  );

  readonly isEdited = computed(() => {
    const original = this.originalMachineResolver();
    return (
      JSON.stringify(MachineResolverDetailsComponent.comparable(this.machineResolverToSave())) !==
      JSON.stringify(
        MachineResolverDetailsComponent.comparable(
          MachineResolverDetailsComponent.withName(original, original.resolvername)
        )
      )
    );
  });

  // True only for the first fetch, before the resource has ever resolved: a reload keeps the
  // previous value in place instead, so the page does not blank out under the user's own change.
  protected readonly showInitialLoading = computed(
    () =>
      this.machineResolverService.machineResolverResource.isLoading() &&
      !this.machineResolverService.machineResolverResource.hasValue()
  );

  readonly canSaveMachineResolver = computed(() => this.nameForm().valid() && (this.activeTab()?.isValid() ?? false));

  constructor() {
    this.route.paramMap.pipe(takeUntilDestroyed()).subscribe((params) => {
      this.selectedName.set(params.get(ROUTE_PARAMS.NAME) ?? "");
    });

    effect(() => {
      const name = this.selectedName();
      if (!name) {
        this._loadedName = null;
        return;
      }
      if (untracked(() => this.isEdited())) {
        return;
      }
      const resource = this.machineResolverService.machineResolverResource;
      const status = resource.status();
      if (status === "loading" || status === "reloading" || !resource.hasValue()) {
        return;
      }
      const resolver = this.machineResolverService.machineResolvers().find((r) => r.resolvername === name);
      if (resolver) {
        this.originalMachineResolver.set(deepCopy(resolver));
        this.currentMachineResolver.set(deepCopy(resolver));
        this.nameModel.set({ resolvername: resolver.resolvername });
        this.nameForm().reset();
        this._loadedName = name;
      } else {
        this.notificationService.error(
          $localize`:@@machine.machineResolverNot:Machine resolver "${name}:NAME:" not found.`
        );
        this.navigateBack();
      }
    });
  }

  ngOnInit(): void {
    this.pendingChangesService.registerHasChanges(() => this.isEdited());
    this.pendingChangesService.registerValidChanges(() => this.canSaveMachineResolver());
    this.pendingChangesService.registerSave(() => this.saveMachineResolver());
  }

  ngOnDestroy(): void {
    this.pendingChangesService.clearAllRegistrations();
  }

  clearName(): void {
    clearField(this.nameForm.resolvername, "");
  }

  onMachineResolverTypeChange(newType: string) {
    const current = this.currentMachineResolver();
    this.currentMachineResolver.set({
      ...current,
      type: newType,
      data: { resolver: this.nameModel().resolvername, type: newType }
    });
  }

  onNewData(newData: MachineResolverData) {
    this.currentMachineResolver.set({ ...this.currentMachineResolver(), data: newData });
  }

  async saveMachineResolver(): Promise<boolean> {
    if (!this.canSaveMachineResolver()) {
      this.revealInvalid(this.nameForm, () => void this.activeTab()?.touchAll());
      return false;
    }
    const current = this.machineResolverToSave();
    try {
      await this.machineResolverService.postTestMachineResolver(current);
    } catch (error) {
      if ((error as Error).message === "post-failed") {
        const result = await lastValueFrom(
          this.dialogService
            .openDialog({
              component: SimpleConfirmationDialogComponent,
              data: {
                title: $localize`:@@machine.saveMachineResolver:Save machine resolver despite test failure?`,
                confirmAction: { label: $localize`:@@common.proceed:Proceed`, value: true, type: "destruct" },
                items: [current.resolvername || $localize`:@@machine.newMachineResolver:New Machine Resolver`],
                itemType: "machine resolver"
              }
            })
            .afterClosed()
        );
        if (!result) return false;
      } else {
        return false;
      }
    }
    try {
      await this.machineResolverService.postMachineResolver(current);
    } catch {
      return false;
    }
    this.originalMachineResolver.set(deepCopy(current));
    this.navigateBack();
    return true;
  }

  async onCancel(): Promise<void> {
    if (!this.isEdited()) {
      this.exitEditOrNavigate();
      return;
    }
    try {
      const result = await lastValueFrom(
        this.dialogService
          .openDialog({
            component: SaveAndExitDialogComponent,
            data: {
              title: $localize`:@@common.discardChanges:Discard Changes`,
              allowSaveExit: this.canSaveMachineResolver(),
              saveExitDisabled: !this.canSaveMachineResolver()
            }
          })
          .afterClosed()
      );
      if (result === "save-exit") {
        if (!this.canSaveMachineResolver()) return;
        await this.saveMachineResolver();
      } else if (result === "discard") {
        this.exitEditOrNavigate();
      }
    } catch (err) {
      console.error("Error handling unsaved changes dialog:", err);
    }
  }

  async deleteMachineResolver(): Promise<void> {
    const name = this.selectedName();
    if (!name) {
      return;
    }
    const confirmed = await this.dialogService.confirmDelete({
      title: $localize`:@@machine.deleteMachine:Delete Machine Resolver`,
      items: [name],
      itemType: "machine resolver"
    });
    if (!confirmed) {
      return;
    }
    try {
      await this.machineResolverService.deleteMachineResolver(name);
    } catch {
      return;
    }
    this.navigateBack();
  }

  private exitEditOrNavigate(): void {
    this.navigateBack();
  }

  private navigateBack(): void {
    this.pendingChangesService.clearAllRegistrations();
    this.router.navigateByUrl(ROUTE_PATHS.MACHINE_RESOLVER);
  }
}
