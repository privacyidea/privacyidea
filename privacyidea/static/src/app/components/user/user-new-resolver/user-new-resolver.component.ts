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
import { Component, computed, effect, inject, OnDestroy, signal, viewChild } from "@angular/core";
import { takeUntilDestroyed } from "@angular/core/rxjs-interop";
import { disabled, form, FormField } from "@angular/forms/signals";
import { MatButtonModule } from "@angular/material/button";
import { MatCardModule } from "@angular/material/card";
import { MatError, MatFormField, MatLabel } from "@angular/material/form-field";
import { MatIconModule } from "@angular/material/icon";
import { MatInput } from "@angular/material/input";
import { MatOption, MatSelect, MatSelectModule } from "@angular/material/select";
import { ActivatedRoute, Router } from "@angular/router";
import { PiResponse } from "@app/app.component";
import { ROUTE_PARAMS, ROUTE_PATHS } from "@app/route_paths";
import { ClearableInputComponent } from "@components/shared/clearable-input/clearable-input.component";
import { SaveAndExitDialogComponent } from "@components/shared/dialog/save-and-exit-dialog/save-and-exit-dialog.component";
import { ScrollToTopDirective } from "@components/shared/directives/app-scroll-to-top.directive";
import { StickyHeaderDirective } from "@components/shared/directives/sticky-header.directive";
import { AuthService, AuthServiceInterface } from "@services/auth/auth.service";
import { DialogService, DialogServiceInterface } from "@services/dialog/dialog.service";
import { NotificationService } from "@services/notification/notification.service";
import { PendingChangesService } from "@services/pending-changes/pending-changes.service";
import { ResolverData, ResolverService, ResolverType } from "@services/resolver/resolver.service";
import { ERR, identifierName, RESOLVER_RESERVED_NAMES } from "@utils/form-rules.utils";
import { clearField, hasError, injectRevealInvalid } from "@utils/form-state.utils";
import { finalize } from "rxjs";
import { EntraidResolverComponent } from "./entraid-resolver/entraid-resolver.component";
import { HttpResolverComponent } from "./http-resolver/http-resolver.component";
import { KeycloakResolverComponent } from "./keycloak-resolver/keycloak-resolver.component";
import { LdapResolverComponent } from "./ldap-resolver/ldap-resolver.component";
import { PasswdResolverComponent } from "./passwd-resolver/passwd-resolver.component";
import { ScimResolverComponent } from "./scim-resolver/scim-resolver.component";
import { SqlResolverComponent } from "./sql-resolver/sql-resolver.component";

interface ResolverNameModel {
  resolverName: string;
}

interface ResolverSettingsModel {
  resolverType: ResolverType;
  testUsername: string;
  testUserId: string;
}

const DEFAULT_RESOLVER_SETTINGS: ResolverSettingsModel = {
  resolverType: "passwdresolver",
  testUsername: "",
  testUserId: ""
};

@Component({
  selector: "app-user-new-resolver",
  standalone: true,
  imports: [
    FormField,
    MatFormField,
    MatLabel,
    MatError,
    MatInput,
    MatSelectModule,
    MatSelect,
    MatOption,
    MatButtonModule,
    MatIconModule,
    MatCardModule,
    PasswdResolverComponent,
    ScrollToTopDirective,
    StickyHeaderDirective,
    LdapResolverComponent,
    SqlResolverComponent,
    ScimResolverComponent,
    HttpResolverComponent,
    EntraidResolverComponent,
    KeycloakResolverComponent,
    ClearableInputComponent
  ],
  templateUrl: "./user-new-resolver.component.html",
  styleUrl: "./user-new-resolver.component.scss"
})
export class UserNewResolverComponent implements OnDestroy {
  private readonly _resolverService = inject(ResolverService);
  private readonly _notificationService = inject(NotificationService);
  private readonly _router = inject(Router);
  private readonly _route = inject(ActivatedRoute);
  private readonly _dialogService: DialogServiceInterface = inject(DialogService);
  private readonly _pendingChangesService = inject(PendingChangesService);
  private readonly _revealInvalid = injectRevealInvalid();
  private readonly _revealInvalidSilent = injectRevealInvalid({ warning: false });
  protected readonly authService: AuthServiceInterface = inject(AuthService);

  private _editInitialized = false;

  ldapResolver = viewChild(LdapResolverComponent);
  sqlResolver = viewChild(SqlResolverComponent);
  passwdResolver = viewChild(PasswdResolverComponent);
  scimResolver = viewChild(ScimResolverComponent);
  httpResolver = viewChild(HttpResolverComponent);
  entraidResolver = viewChild(EntraidResolverComponent);
  keycloakResolver = viewChild(KeycloakResolverComponent);
  private _activeResolver = computed(() => {
    return (
      this.ldapResolver() ||
      this.sqlResolver() ||
      this.passwdResolver() ||
      this.scimResolver() ||
      this.entraidResolver() ||
      this.keycloakResolver() ||
      this.httpResolver()
    );
  });
  formData: ResolverData = { fileName: "/etc/passwd" };
  isSaving = signal(false);
  isTesting = signal(false);
  isEditMode = signal(false);
  protected readonly ERR = ERR;
  protected readonly hasError = hasError;
  protected readonly clearField = clearField;
  // Resolver type and the connection test inputs
  resolverSettingsModel = signal<ResolverSettingsModel>({ ...DEFAULT_RESOLVER_SETTINGS });
  resolverSettingsForm = form(this.resolverSettingsModel, (f) => {
    disabled(f.resolverType, () => this.isEditMode());
  });
  resolverType = computed(() => this.resolverSettingsModel().resolverType);
  testUsername = computed(() => this.resolverSettingsModel().testUsername);
  testUserId = computed(() => this.resolverSettingsModel().testUserId);
  // Resolver name form
  resolverNameModel = signal<ResolverNameModel>({ resolverName: "" });
  resolverNameForm = form(this.resolverNameModel, (f) => {
    identifierName(f.resolverName, { reserved: RESOLVER_RESERVED_NAMES });
  });

  constructor() {
    this._route.paramMap.pipe(takeUntilDestroyed()).subscribe((params) => {
      this._resolverService.selectedResolverName.set(params.get(ROUTE_PARAMS.NAME) || "");
    });

    this._pendingChangesService.registerHasChanges(() => this.hasChanges);
    this._pendingChangesService.registerSave(() => this.onSave());
    this._pendingChangesService.registerValidChanges(() => this.canSave);

    effect(() => {
      const selectedName = this._resolverService.selectedResolverName();
      const resourceRef = this._resolverService.selectedResolverResource;

      this.isEditMode.set(!!selectedName);

      if (!selectedName) {
        if (this._editInitialized) {
          this._resetForm();
          this._editInitialized = false;
        }
        return;
      }

      const status = resourceRef.status();
      if (status === "loading" || status === "reloading" || !resourceRef.hasValue()) {
        if (status === "reloading") {
          this._editInitialized = false;
        }
        return;
      }

      const resource = resourceRef.value();
      if (resource?.result?.value && !this._editInitialized) {
        const resolver = resource.result.value[selectedName];
        if (resolver) {
          this.resolverNameModel.set({ resolverName: resolver.resolvername || selectedName });
          this.resolverSettingsModel.update((m) => ({ ...m, resolverType: resolver.type }));
          this.formData = { ...(resolver.data || {}) };
          this._editInitialized = true;
        }
      }
    });
  }

  get resolverName(): string {
    return this.resolverNameModel().resolverName;
  }

  get isAdditionalFieldsInvalid(): boolean {
    const resolver = this._activeResolver();
    if (!resolver) return false;
    return !resolver.isValid();
  }

  get canSave(): boolean {
    const nameValid = this.resolverNameForm.resolverName().valid();
    return nameValid && !!this.resolverType() && !this.isAdditionalFieldsInvalid && !this.isSaving();
  }

  get hasChanges(): boolean {
    const resolver = this._activeResolver();
    const resolverDirty = resolver ? resolver.isDirty() : false;
    if (resolverDirty || this.resolverNameForm().dirty()) {
      return true;
    }
    if (this.isEditMode()) {
      return this.testUsername() !== "" || this.testUserId() !== "";
    }
    return (
      this.resolverNameModel().resolverName !== "" ||
      this.resolverType() !== "passwdresolver" ||
      this.testUsername() !== "" ||
      this.testUserId() !== ""
    );
  }

  ngOnDestroy(): void {
    this._resolverService.selectedResolverName.set("");
    this._pendingChangesService.clearAllRegistrations();
  }

  onTypeChange(type: ResolverType): void {
    if (this.isEditMode()) {
      return;
    }

    if (type === "passwdresolver") {
      this.formData = { fileName: "/etc/passwd" };
    } else if (type === "ldapresolver") {
      this.formData = {
        TLS_VERSION: "2",
        TLS_VERIFY: true,
        SCOPE: "SUBTREE",
        AUTHTYPE: "Simple",
        TIMEOUT: 5,
        CACHE_TIMEOUT: 120,
        SIZELIMIT: 500,
        SERVERPOOL_ROUNDS: 2,
        SERVERPOOL_SKIP: 30,
        UIDTYPE: "DN"
      };
    } else {
      this.formData = {};
    }
  }

  // Touches the name and the fields of the active resolver type, so each shows its error, and focuses the first one.
  // The silent reveal is for a branch that shows its own warning.
  private _revealInvalidFields(reveal = this._revealInvalid): void {
    reveal(this.resolverNameForm, () => void this._activeResolver()?.touchAll());
  }

  async onSave(): Promise<boolean> {
    const name = this.resolverNameModel().resolverName.trim();
    if (!name) {
      this._revealInvalidFields(this._revealInvalidSilent);
      this._notificationService.warning($localize`:@@resolver.pleaseEnterResolver:Please enter a resolver name.`, {
        persistent: false
      });
      return false;
    }
    if (!this.resolverNameForm.resolverName().valid()) {
      this._revealInvalidFields();
      return false;
    }
    if (!this.resolverType()) {
      this._notificationService.warning($localize`:@@resolver.pleaseSelectResolver:Please select a resolver type.`, {
        persistent: false
      });
      return false;
    }
    if (this.isAdditionalFieldsInvalid) {
      this._revealInvalidFields();
      return false;
    }

    this.isSaving.set(true);
    const payload = {
      type: this.resolverType(),
      ...this.formData,
      ...this._getAdditionalData()
    };

    return new Promise<boolean>((resolve) => {
      this._resolverService
        .postResolver(name, payload)
        .pipe(finalize(() => setTimeout(() => this.isSaving.set(false))))
        .subscribe({
          next: (res) => {
            if (res.result?.status === true && (res.result.value ?? 0) >= 0) {
              this._notificationService.success(
                this.isEditMode()
                  ? $localize`:@@resolver.resolverUpdated:Resolver "${name}:NAME:" updated.`
                  : $localize`:@@resolver.resolverCreated:Resolver "${name}:NAME:" created.`
              );
              this._resolverService.resolversResource.reload?.();
              this._closeOrReset();
              resolve(true);
            } else {
              this._notifyError($localize`:@@resolver.failedSaveResolver:Failed to save resolver.`, res);
              resolve(false);
            }
          },
          error: (err) => {
            this._notifyError($localize`:@@resolver.failedSaveResolver:Failed to save resolver.`, err);
            resolve(false);
          },
          complete: () => setTimeout(() => this.isSaving.set(false))
        });
    });
  }

  onTest(): void {
    this._runTest(false);
  }

  onQuickTest(): void {
    this._runTest(true);
  }

  onCancel(): void {
    if (this.hasChanges) {
      this._dialogService
        .openDialog({
          component: SaveAndExitDialogComponent,
          data: {
            title: $localize`:@@common.discardChanges:Discard Changes`,
            allowSaveExit: this.canSave,
            saveExitDisabled: !this.canSave
          }
        })
        .afterClosed()
        .subscribe((result) => {
          if (result === "save-exit") {
            if (!this.canSave) return;
            Promise.resolve(this._pendingChangesService.save()).then((success) => {
              if (success) {
                this._closeCurrent();
              }
            });
          } else if (result === "discard") {
            this._closeCurrent();
          }
        });
    } else {
      this._closeCurrent();
    }
  }

  private _getAdditionalData(): ResolverData {
    const resolver = this._activeResolver();
    if (!resolver) return {};
    return resolver.getValue() as unknown as ResolverData;
  }

  private _runTest(quick: boolean): void {
    if (!this.resolverType()) {
      this._notificationService.warning($localize`:@@resolver.pleaseSelectResolver:Please select a resolver type.`, {
        persistent: false
      });
      return;
    }

    if (this.isAdditionalFieldsInvalid) {
      this._revealInvalid(() => void this._activeResolver()?.touchAll());
      return;
    }

    this.isTesting.set(true);

    const payload: ResolverData = {
      type: this.resolverType(),
      ...this.formData,
      test_username: this.testUsername(),
      test_userid: this.testUserId(),
      ...this._getAdditionalData()
    };

    if (quick) {
      payload["SIZELIMIT"] = 1;
    }

    if (this.isEditMode()) {
      payload["resolver"] = this.resolverNameModel().resolverName;
    }

    this._resolverService
      .postResolverTest(payload)
      .pipe(finalize(() => setTimeout(() => this.isTesting.set(false))))
      .subscribe({
        next: (res) => {
          if (res.result?.status === true && res.result.value === true) {
            const detail = res.detail?.description || "";
            this._notificationService.success(
              $localize`:@@resolver.resolverTestExecuted:Resolver test executed: ${detail}:DETAIL:`,
              { duration: 20000 }
            );
          } else {
            this._notifyError(
              $localize`:@@resolver.failedTestResolver:Failed to test resolver.`,
              res,
              "Connection test failed."
            );
          }
        },
        error: (err) =>
          this._notifyError($localize`:@@resolver.failedTestResolver:Failed to test resolver.`, err, "Network error")
      });
  }

  private _notifyError(
    prefix: string,
    errorSource: HttpErrorResponse | PiResponse<unknown>,
    testFallback?: string
  ): void {
    const source = errorSource as Partial<HttpErrorResponse> &
      Partial<PiResponse<unknown, { description?: string } | undefined>>;
    const detail =
      source.error?.result?.error?.message ||
      source.error?.message ||
      source.message ||
      source.detail?.description ||
      source.result?.error?.message ||
      $localize`:@@resolver.unknownServer:Unknown server error.`;

    if (detail.includes("Detailed error")) {
      this._notificationService.error(detail);
    } else if (testFallback && detail.includes(testFallback)) {
      this._notificationService.error(detail);
    } else if (testFallback && detail === $localize`:@@resolver.unknownServer:Unknown server error.`) {
      this._notificationService.error(`${prefix} ${testFallback}`);
    } else {
      this._notificationService.error(`${prefix} ${detail}`);
    }
  }

  private _resetForm(): void {
    this.resolverNameModel.set({ resolverName: "" });
    this.resolverNameForm().reset();
    this.resolverSettingsModel.set({ ...DEFAULT_RESOLVER_SETTINGS });
    this.resolverSettingsForm().reset();
    this.formData = { fileName: "/etc/passwd" };
  }

  private _closeOrReset(): void {
    if (!this.isEditMode()) {
      this._resetForm();
    }
    this._closeCurrent();
  }

  async deleteResolver(): Promise<void> {
    const name = this._resolverService.selectedResolverName();
    if (!name) {
      return;
    }
    const confirmed = await this._dialogService.confirmDelete({
      title: $localize`:@@resolver.deleteResolver:Delete Resolver`,
      items: [name],
      itemType: "resolver"
    });
    if (!confirmed) {
      return;
    }
    this._resolverService.deleteResolver(name).subscribe({
      next: (res) => {
        if (res.result?.status === true && (res.result.value ?? -1) >= 0) {
          this._notificationService.success(
            $localize`:@@resolver.resolverDeleted:Resolver "${name}:RESOLVER:" deleted.`
          );
          this._resolverService.resolversResource.reload?.();
          this._closeCurrent();
        } else {
          this._notificationService.error(
            $localize`:@@resolver.resolverNotFound:Resolver "${name}:RESOLVER:" not found.`
          );
        }
      },
      error: (err) => {
        const message = err.error?.result?.error?.message || err.message;
        this._notificationService.error(
          $localize`:@@resolver.failedDeleteResolver:Failed to delete resolver. ${message}:MESSAGE:`
        );
      }
    });
  }

  private _closeCurrent(): void {
    this._pendingChangesService.clearAllRegistrations();
    this._router.navigateByUrl(ROUTE_PATHS.USERS_RESOLVERS);
  }
}
