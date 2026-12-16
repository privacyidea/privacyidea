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
import { StateAnnouncerService } from "@services/state-announcer/state-announcer.service";
import {
  afterNextRender,
  Component,
  computed,
  effect,
  ElementRef,
  inject,
  Injector,
  linkedSignal,
  OnDestroy,
  OnInit,
  signal,
  untracked,
  viewChild,
  ViewChild,
  WritableSignal
} from "@angular/core";
import { MatButton } from "@angular/material/button";
import { MatProgressSpinner } from "@angular/material/progress-spinner";
import { Router } from "@angular/router";
import { SimpleConfirmationDialogComponent } from "@components/shared/dialog/confirmation-dialog/confirmation-dialog.component";
import { EditableElement } from "@components/shared/edit-buttons/edit-buttons.component";
import { CertificateDataComponent } from "@components/token/token-enrollment/token-enrollment-data/certificate-data/certificate-data.component";
import { AuthService, AuthServiceInterface } from "@services/auth/auth.service";
import { ContainerService, ContainerServiceInterface } from "@services/container/container.service";
import { ContentService, ContentServiceInterface } from "@services/content/content.service";
import { RealmService, RealmServiceInterface } from "@services/realm/realm.service";
import { UserService, UserServiceInterface } from "@services/user/user.service";
import { TokenDetails, TokenService, TokenServiceInterface, TokenTypeKey } from "@services/token/token.service";
import { tokenTypes } from "@utils/token.utils";
import { LostTokenComponent } from "./token-details-actions/lost-token/lost-token.component";
import { TokenRolloverComponent } from "./token-details-actions/token-rollover/token-rollover.component";
import {
  BLOB_INFO_KEYS,
  CERTIFICATE_HINT_STATES,
  formatTokenTimestamp,
  infoDetailsKeyMap,
  TIMESTAMP_INFO_KEYS,
  tokenDetailsKeyMap,
  tokenDetailsRightsMap,
  USER_TIMESTAMP_INFO_KEYS,
  userDetailsKeyMap
} from "./token-details.constants";
import {
  HotpMachineAssignDialogData,
  TokenHotpMachineAssignDialogComponent
} from "./token-machine-attach-dialog/token-hotp-machine-attach-dialog/token-hotp-machine-attach-dialog";

import { NgClass, NgTemplateOutlet } from "@angular/common";
import { catchError, firstValueFrom, map, of } from "rxjs";
import { MatIcon } from "@angular/material/icon";
import { ROUTE_PATHS } from "@app/route_paths";
import { DetailsCardComponent } from "@components/shared/details-shared/details-card/details-card.component";
import { DetailsDescriptionCardComponent } from "@components/shared/details-shared/details-description-card/details-description-card.component";
import { DetailsInfoCardComponent } from "@components/shared/details-shared/details-info-card/details-info-card.component";
import { DetailsHeaderComponent } from "@components/shared/details-shared/details-header/details-header.component";
import { DetailsUserCardComponent } from "@components/shared/details-shared/details-user-card/details-user-card.component";
import { DetailsEditRegistry } from "@components/shared/details-shared/field-editing/details-edit-registry.service";
import { ScrollToTopDirective } from "@components/shared/directives/app-scroll-to-top.directive";
import { OverflowNavDirective } from "@components/shared/directives/overflow-nav/overflow-nav.directive";
import { OverflowMoreMenuComponent } from "@components/shared/overflow-more-menu/overflow-more-menu.component";
import { FilterValue } from "@core/models/filter_value/filter_value";
import { AuditService, AuditServiceInterface } from "@services/audit/audit.service";
import { PolicyAction } from "@services/auth/policy-actions";
import { DialogService, DialogServiceInterface } from "@services/dialog/dialog.service";
import { MachineService, MachineServiceInterface } from "@services/machine/machine.service";
import { NotificationService, NotificationServiceInterface } from "@services/notification/notification.service";
import { PendingChangesService } from "@services/pending-changes/pending-changes.service";
import { TokenDetailsActionsComponent } from "./token-details-actions/token-details-actions.component";
import { TokenDetailsAssignmentsComponent } from "./token-details-assignments/token-details-assignments.component";
import { TokenDetailsCountersComponent } from "./token-details-counters/token-details-counters.component";
import { TokenDetailsMachineComponent } from "./token-details-machine/token-details-machine.component";
import { TokenDetailsStatusComponent } from "./token-details-status/token-details-status.component";
import { StickyHeaderDirective } from "@components/shared/directives/sticky-header.directive";
import { VerifyEnrollmentComponent } from "./verify-enrollment/verify-enrollment.component";
import {
  SshMachineAssignDialogData,
  TokenSshMachineAssignDialogComponent
} from "./token-machine-attach-dialog/token-ssh-machine-attach-dialog/token-ssh-machine-attach-dialog";
import { DetailsNotFoundComponent } from "@components/shared/details-not-found/details-not-found.component";

@Component({
  imports: [
    DetailsNotFoundComponent,
    StickyHeaderDirective,
    MatIcon,
    NgClass,
    NgTemplateOutlet,
    DetailsUserCardComponent,
    DetailsInfoCardComponent,
    TokenDetailsActionsComponent,
    VerifyEnrollmentComponent,
    TokenDetailsStatusComponent,
    TokenDetailsCountersComponent,
    TokenDetailsAssignmentsComponent,
    DetailsDescriptionCardComponent,
    MatButton,
    ScrollToTopDirective,
    TokenDetailsMachineComponent,
    DetailsHeaderComponent,
    OverflowNavDirective,
    OverflowMoreMenuComponent,
    MatProgressSpinner,
    CertificateDataComponent,
    DetailsCardComponent
  ],
  providers: [DetailsEditRegistry],
  templateUrl: "./token-details.component.html",
  styleUrls: ["./token-details.component.scss"]
})
export class TokenDetailsComponent implements OnInit, OnDestroy {
  private readonly hostRef = inject<ElementRef<HTMLElement>>(ElementRef);
  protected readonly dialogService: DialogServiceInterface = inject(DialogService);
  protected readonly tokenService: TokenServiceInterface = inject(TokenService);
  private readonly stateAnnouncer = inject(StateAnnouncerService);
  protected readonly containerService: ContainerServiceInterface = inject(ContainerService);
  protected readonly realmService: RealmServiceInterface = inject(RealmService);
  protected readonly contentService: ContentServiceInterface = inject(ContentService);
  protected readonly authService: AuthServiceInterface = inject(AuthService);
  protected readonly userService: UserServiceInterface = inject(UserService);
  protected readonly editRegistry = inject(DetailsEditRegistry);
  protected readonly machineService: MachineServiceInterface = inject(MachineService);
  private readonly notificationService: NotificationServiceInterface = inject(NotificationService);
  private readonly auditService: AuditServiceInterface = inject(AuditService);
  private readonly pendingChangesService = inject(PendingChangesService);
  private readonly router = inject(Router);
  protected readonly ROUTE_PATHS = ROUTE_PATHS;
  protected isLost = signal(false);
  protected readonly rolloverTokenTypes = computed(() =>
    tokenTypes.filter((t) => t.rollover === true).map((t) => t.key)
  );
  protected readonly tokenTypeKey = computed(() => this.tokenType() as TokenTypeKey);
  // The server checks the right to enroll the token's type for the verification
  protected readonly showVerifyEnrollment = computed(
    () =>
      this.tokenDetails().rollout_state === "verify" &&
      this.authService.actionAllowed(`enroll${this.tokenType().toUpperCase()}` as PolicyAction)
  );
  // The server rolls a token over like a new enrollment, so it also needs the right to enroll the token type.
  protected readonly rolloverAllowed = computed(
    () =>
      this.authService.actionAllowed("token_rollover") &&
      this.authService.actionAllowed(`enroll${this.tokenType().toUpperCase()}` as PolicyAction) &&
      this.authService.tokenRollover().includes(this.tokenType()) &&
      this.rolloverTokenTypes().includes(this.tokenTypeKey())
  );
  tokenIsActive = this.tokenService.tokenIsActive;
  tokenIsRevoked = this.tokenService.tokenIsRevoked;
  tokenSerial = this.tokenService.tokenSerial;
  protected readonly userHistoryKeys: readonly string[] = USER_TIMESTAMP_INFO_KEYS;
  isEditingUser = signal(false);
  // The token details loaded when an assignment succeeded, null if none were; the form stays open until
  // the reloaded ones arrive.
  private readonly detailsBeforeAssignment = signal<unknown>(undefined);
  // From Save until the form closes or the assignment fails; a second Save meanwhile would assign the user again.
  readonly isAssigningUser = signal(false);
  isEditingInfo = signal(false);
  isAttachedToMachine = computed<boolean>(() => {
    const tokenApplications = this.machineService.tokenApplications();
    if (!tokenApplications) return false;
    if (tokenApplications.length === 0) return false;
    return true;
  });
  tokenDetailResource = this.tokenService.tokenDetailResource;
  protected readonly showInitialLoading = computed(
    () => this.tokenDetailResource.isLoading() && !this.tokenDetailResource.hasValue()
  );
  // The token does not exist or the user may not see it: the answer is a refusal or does not hold exactly this
  // serial, so a wildcard serial that matches tokens also shows the notice. The compare ignores case because,
  // depending on the database, the backend may match serials without regard to case. A transient failure (network,
  // server error) is reported by the service and keeps the page.
  protected readonly tokenNotFound = computed(() => {
    const error = this.tokenDetailResource.error();
    if (error) {
      return (error as { status?: number }).status === 403 || (error as { status?: number }).status === 404;
    }
    if (!this.tokenDetailResource.hasValue()) return false;
    const tokens = this.tokenDetailResource.value()?.result?.value?.tokens ?? [];
    return tokens.length !== 1 || tokens[0].serial?.toLowerCase() !== this.tokenSerial().toLowerCase();
  });
  tokenDetails: WritableSignal<TokenDetails> = linkedSignal({
    source: () => (this.tokenDetailResource.hasValue() ? this.tokenDetailResource.value() : undefined),
    computation: (tokenDetailResource) => {
      const tokenDetail = tokenDetailResource?.result?.value?.tokens[0] as TokenDetails | undefined;
      return (
        tokenDetail ?? {
          active: false,
          container_serial: "",
          count: 0,
          count_window: 0,
          description: "",
          failcount: 0,
          id: 0,
          info: {},
          locked: false,
          maxfail: 0,
          otplen: 0,
          realms: [],
          resolver: "",
          revoked: false,
          rollout_state: "",
          serial: "",
          sync_window: 0,
          tokengroup: [],
          tokentype: "hotp",
          user_id: "",
          user_realm: "",
          username: ""
        }
      );
    }
  });
  tokenDetailData = linkedSignal({
    source: this.tokenDetails,
    computation: (details) => {
      if (!details) {
        return tokenDetailsKeyMap.map((detail) => ({
          keyMap: detail,
          value: "",
          isEditing: signal(false)
        }));
      }
      return tokenDetailsKeyMap
        .map((detail) => {
          const fromInfo = (TIMESTAMP_INFO_KEYS as readonly string[]).includes(detail.key);
          const value = fromInfo
            ? formatTokenTimestamp(details.info?.[detail.key])
            : details[detail.key as keyof TokenDetails];
          return {
            keyMap: detail,
            value,
            isEditing: signal(false)
          };
        })
        .filter((detail) => detail.value !== undefined);
    }
  });
  /** Info entries the token maintains itself, so the token info endpoint refuses to change them */
  readonlyInfoKeys = computed(() => this.tokenDetails()?.readonly_info_keys ?? []);
  /** Info entries the token info endpoint refuses to remove, a subset of readonlyInfoKeys */
  undeletableInfoKeys = computed(() => this.tokenDetails()?.undeletable_info_keys ?? []);
  /**
   * Info entries that POST /token/set accepts, a subset of readonlyInfoKeys. That endpoint needs the set right; without
   * it they stay read only like the other entries of readonlyInfoKeys.
   */
  settableInfoKeys = computed(() =>
    this.authService.actionAllowed("set") ? (this.tokenDetails()?.settable_info_keys ?? []) : []
  );
  infoData = linkedSignal({
    source: this.tokenDetails,
    computation: (details) => {
      if (!details) {
        return infoDetailsKeyMap.map((detail) => ({
          keyMap: detail,
          value: "",
          isEditing: signal(false)
        }));
      }
      return infoDetailsKeyMap
        .map((detail) => ({
          keyMap: detail,
          value: details[detail.key as keyof TokenDetails],
          isEditing: signal(false)
        }))
        .filter((detail) => detail.value !== undefined);
    }
  });
  // The token info, for the Information card; empty until the token has loaded.
  protected readonly tokenInfo = computed(
    () => (this.infoData()[0]?.value || undefined) as Record<string, string> | undefined
  );
  // Timestamps are shown in the Status and User cards, files in the Certificate card.
  protected readonly hiddenInfoKeys: readonly string[] = [...TIMESTAMP_INFO_KEYS, ...BLOB_INFO_KEYS];
  userData = linkedSignal({
    source: this.tokenDetails,
    computation: (details) => {
      if (!details) {
        return userDetailsKeyMap.map((detail) => ({
          keyMap: detail,
          value: "",
          isEditing: signal(false)
        }));
      }
      return userDetailsKeyMap
        .map((detail) => {
          const fromInfo = (USER_TIMESTAMP_INFO_KEYS as readonly string[]).includes(detail.key);
          const value = fromInfo
            ? formatTokenTimestamp(details.info?.[detail.key])
            : details[detail.key as keyof TokenDetails];
          return {
            keyMap: detail,
            value,
            isEditing: signal(false)
          };
        })
        .filter((detail) => detail.value !== undefined);
    }
  });
  showCounters = computed(() => {
    const type = this.tokenDetails()?.tokentype;
    return !(type === "webauthn" || type === "passkey" || type === "push");
  });
  // Without a Counters card, or with the tall Certificate card in the second column, the Information card balances the
  // two information columns better at the end of the first one. It depends on the token type only, so nothing moves
  // while a card is edited or expanded.
  protected readonly infoInFirstColumn = computed(() => !this.showCounters() || this.showCertificateData());
  descriptionRow = computed(
    () => this.tokenDetailData().find((r) => r.keyMap.key === "description") as EditableElement<string> | undefined
  );
  tokenType = linkedSignal({
    source: this.tokenDetails,
    computation: () => this.tokenDetails()?.tokentype ?? ""
  });

  protected readonly assignmentDate = computed(
    () => formatTokenTimestamp(this.tokenDetails()?.info?.["assignment_date"]) ?? ""
  );
  protected readonly certificateInfo = computed(() => (this.tokenDetails()?.info?.["certificate"] as string) ?? "");
  protected readonly pkcs12Info = computed(() => (this.tokenDetails()?.info?.["pkcs12"] as string) ?? "");
  // Only when the card has something to show: the files, or the hint of a request the CA has not issued.
  protected readonly showCertificateData = computed(
    () =>
      this.tokenType() === "certificate" &&
      (!!this.certificateInfo() ||
        !!this.pkcs12Info() ||
        CERTIFICATE_HINT_STATES.includes(this.tokenDetails()?.rollout_state ?? ""))
  );
  userRealm = "";
  isAnyEditingOrRevoked = computed(() => {
    return (
      // Block editing until the token details have loaded for the first time.
      !this.tokenDetailResource.hasValue() ||
      this.editRegistry.anyEditing() ||
      this.isEditingUser() ||
      this.isEditingInfo() ||
      this.tokenIsRevoked()
    );
  });

  constructor() {
    // The assign form closes only once the reloaded details show the new owner, or the reload failed, so the User card
    // does not show "No user assigned" in between.
    effect(() => {
      const before = this.detailsBeforeAssignment();
      if (before === undefined) return;
      // The value of a failed load throws when read, so the error is checked first.
      if (!this.tokenDetailResource.error() && this.tokenDetailResource.value() === before) return;
      untracked(() => {
        this.detailsBeforeAssignment.set(undefined);
        this.isAssigningUser.set(false);
        this.userService.selectionFilter.set("");
        this.userService.selectedUserRealm.set("");
        this.isEditingUser.set(false);
      });
    });

    effect(() => {
      if (!this.tokenDetails()) return;
      this.tokenIsActive.set(this.tokenDetails().active);
      this.tokenIsRevoked.set(this.tokenDetails().revoked);
      this.realmService.selectedRealms.set(this.tokenDetails().realms);
      this.userRealm = (this.userData().find((detail) => detail.keyMap.key === "user_realm")?.value as string) || "";
      this.containerService.compatibleWithSelectedTokenType.set(this.tokenDetails().tokentype);
    });

    // A focus restore still waiting when another token opens belongs to the previous one, for example after a failed
    // reload.
    effect(() => {
      this.tokenSerial();
      this.focusMachineActionPending.set(false);
    });

    // A deleted machine card takes the focus with it. When the reloaded assignments arrive, the focus goes to the
    // header button that adds one again, or to "More" when the header has moved it there. For an HOTP token that
    // button only appears when no assignment is left; otherwise the focus goes to the next assignment's card.
    // If the user has moved the focus elsewhere meanwhile, it stays there.
    effect(() => {
      const applications = this.machineService.tokenApplications();
      if (!this.focusMachineActionPending() || applications === this.applicationsBeforeRemoval) return;
      afterNextRender(
        () => {
          this.focusMachineActionPending.set(false);
          // The header's overflow menu moves a new button into "More" only after this render, so look after it.
          setTimeout(() => {
            const active = document.activeElement;
            if (active && active !== document.body) return;
            const button: HTMLElement | undefined = this.machineAction()?.nativeElement;
            const overflowed = button?.classList.contains("sub-overflow-hidden");
            const target = overflowed
              ? button?.closest(".header-status-actions")?.querySelector<HTMLElement>(".overflow-more-btn")
              : (button ??
                this.hostRef.nativeElement.querySelector<HTMLElement>(".machine-panel .details-card-actions button"));
            target?.focus();
          });
        },
        { injector: this.injector }
      );
    });
  }

  @ViewChild(DetailsInfoCardComponent) infoChild?: DetailsInfoCardComponent;
  @ViewChild(DetailsUserCardComponent) userChild?: DetailsUserCardComponent;

  private readonly machineAction = viewChild("machineAction", { read: ElementRef });
  private readonly focusMachineActionPending = signal(false);
  private applicationsBeforeRemoval: unknown;
  private readonly injector = inject(Injector);

  ngOnInit(): void {
    this.pendingChangesService.registerHasChanges(
      () => this.editRegistry.anyEditing() || this.isEditingUser() || this.isEditingInfo()
    );
    this.pendingChangesService.registerValidChanges(() => this.canSaveInlineEdits());
    this.pendingChangesService.registerSave(() => this.saveAllInlineEdits());
  }

  /** False while an open inline edit holds a value that must not be saved. */
  protected canSaveInlineEdits(): boolean {
    return (
      !this.editRegistry.anyInvalid() && (this.infoChild?.canSave() ?? true) && (this.userChild?.canSave() ?? true)
    );
  }

  async saveAllInlineEdits(): Promise<boolean> {
    if (!this.canSaveInlineEdits()) {
      return false;
    }
    await this.editRegistry.saveAll();
    if (this.isEditingUser()) {
      this.saveUser();
    }
    if (this.isEditingInfo()) {
      if (this.tokenInfo()) {
        this.infoChild?.saveInfo();
      } else {
        this.isEditingInfo.set(false);
      }
    }
    return true;
  }

  ngOnDestroy(): void {
    this.pendingChangesService.clearAllRegistrations();
  }

  resetFailCount(): void {
    this.tokenService.resetFailCount(this.tokenSerial()).subscribe({
      next: () => {
        this.stateAnnouncer.failCountReset(this.tokenSerial());
        this.tokenDetailResource.reload();
      }
    });
  }

  saveUser(): void {
    if (this.isAssigningUser()) {
      return;
    }
    this.isAssigningUser.set(true);
    this.tokenService
      .assignUser({
        tokenSerial: this.tokenSerial(),
        username: this.userService.selectionUsernameFilter(),
        realm: this.userService.selectedUserRealm()
      })
      .subscribe({
        next: () => {
          const loaded = this.tokenDetailResource.hasValue() ? this.tokenDetailResource.value() : null;
          this.detailsBeforeAssignment.set(loaded);
          this.tokenDetailResource.reload();
        },
        // The service has shown the error; the form stays open with the chosen user.
        error: () => this.isAssigningUser.set(false)
      });
  }

  saveInfo(entries: Record<string, string>): void {
    this.tokenService
      .setTokenInfos(this.tokenSerial(), entries, this.readonlyInfoKeys(), this.settableInfoKeys())
      .subscribe({
        next: () => {
          this.isEditingInfo.set(false);
          this.tokenDetailResource.reload();
        },
        // The service has shown the error; the card stays in edit mode with the typed values.
        error: () => undefined
      });
  }

  deleteInfo(key: string): void {
    this.tokenService.deleteInfo(this.tokenSerial(), key).subscribe({
      next: () => {
        this.tokenDetailResource.reload();
      }
    });
  }

  // Resolves to false when the save failed; the service has shown the error and the card keeps the typed text.
  readonly saveDescription = (description: string): Promise<boolean> =>
    firstValueFrom(
      this.tokenService.saveTokenDetail(this.tokenSerial(), "description", description).pipe(
        map(() => {
          this.tokenDetailResource.reload();
          return true;
        }),
        catchError(() => of(false))
      )
    );

  unassignUser(): void {
    this.tokenService.unassignUser(this.tokenSerial()).subscribe({
      next: () => {
        this.tokenDetailResource.reload();
      }
    });
  }

  toggleActive(): void {
    const nowActive = !this.tokenIsActive();
    this.tokenService.toggleActive(this.tokenSerial(), this.tokenIsActive()).subscribe({
      next: () => {
        this.stateAnnouncer.tokenActiveChanged(this.tokenSerial(), nowActive);
        this.tokenDetailResource.reload();
      }
    });
  }

  deleteToken(): void {
    this.dialogService
      .openDialog({
        component: SimpleConfirmationDialogComponent,
        data: {
          title: $localize`:@@common.deleteToken:Delete Token`,
          items: [this.tokenSerial()],
          itemType: "token",
          confirmAction: { label: $localize`:@@common.delete:Delete`, value: true, type: "destruct" }
        }
      })
      .afterClosed()
      .subscribe({
        next: (result) => {
          if (result) {
            this.tokenService.deleteToken(this.tokenSerial()).subscribe({
              next: () => {
                this.router.navigateByUrl(ROUTE_PATHS.TOKENS).then();
                this.tokenSerial.set("");
              }
            });
          }
        }
      });
  }

  // A user can no longer list a token they unassigned, so the page leaves for the token list.
  unassignTokenFromSelf(): void {
    this.dialogService
      .openDialog({
        component: SimpleConfirmationDialogComponent,
        data: {
          title: $localize`:@@token.unassignToken:Unassign Token`,
          items: [this.tokenSerial()],
          itemType: "token",
          confirmAction: { label: $localize`:@@common.unassign:Unassign`, value: true, type: "destruct" }
        }
      })
      .afterClosed()
      .subscribe({
        next: (result) => {
          if (result) {
            this.tokenService.unassignUser(this.tokenSerial()).subscribe({
              next: () => {
                this.notificationService.success($localize`:@@token.tokenUnassigned:Token unassigned successfully.`);
                this.router.navigateByUrl(ROUTE_PATHS.TOKENS).then();
                this.tokenSerial.set("");
              }
            });
          }
        }
      });
  }

  revokeToken(): void {
    this.dialogService
      .openDialog({
        component: SimpleConfirmationDialogComponent,
        data: {
          title: $localize`:@@token.revokeToken:Revoke Token`,
          items: [this.tokenSerial()],
          itemType: "token",
          confirmAction: { label: $localize`:@@token.revoke:Revoke`, value: true, type: "destruct" }
        }
      })
      .afterClosed()
      .subscribe({
        next: (result) => {
          if (result) {
            this.tokenService.revokeToken(this.tokenSerial()).subscribe({
              next: () => {
                this.tokenDetailResource.reload();
              }
            });
          }
        }
      });
  }

  focusMachineActionAfterRemoval(): void {
    this.applicationsBeforeRemoval = this.machineService.tokenApplications();
    this.focusMachineActionPending.set(true);
  }

  attachSshToMachineDialog(): void {
    const data: SshMachineAssignDialogData = {
      tokenSerial: this.tokenSerial(),
      tokenType: this.tokenType(),
      tokenDetails: this.tokenDetails()
    };
    this.dialogService.openDialog({ component: TokenSshMachineAssignDialogComponent, data: data });
  }

  attachHotpToMachineDialog(): void {
    const data: HotpMachineAssignDialogData = { tokenSerial: this.tokenSerial() };
    this.dialogService.openDialog({ component: TokenHotpMachineAssignDialogComponent, data: data });
  }

  attachPasskeyToMachine(): void {
    this.machineService
      .postAssignMachineToToken({
        serial: this.tokenSerial(),
        application: "offline",
        machineid: 0,
        resolver: ""
      })
      .subscribe({
        next: () => {
          this.machineService.tokenApplicationResource.reload();
        },
        error: () => {
          // MachineService has already shown the error.
        }
      });
  }

  removePasskeyFromMachine(): void {
    const mtid = this.machineService.tokenApplications()?.[0]?.id;
    this.machineService
      .deleteAssignMachineToToken({
        serial: this.tokenSerial(),
        application: "offline",
        mtid: `${mtid}`
      })
      .subscribe({
        next: () => {
          this.machineService.tokenApplicationResource.reload();
        },
        error: () => {
          // MachineService has already shown the error.
        }
      });
  }

  openLostTokenDialog(): void {
    this.dialogService.openDialog({
      component: LostTokenComponent,
      data: { isLost: this.isLost, tokenSerial: this.tokenSerial }
    });
  }

  rolloverToken(): void {
    const token = this.tokenDetails();
    if (!token) return;
    this.dialogService.openDialog({
      component: TokenRolloverComponent,
      data: { token: token }
    });
  }

  isEditableElement(key: string) {
    const rightEntry = tokenDetailsRightsMap.find((entry) => entry.key === key);
    return !!(rightEntry && this.authService.actionAllowed(rightEntry.right as PolicyAction));
  }

  protected showTokenAuditLog() {
    this.auditService.setFilter(new FilterValue({ value: `serial: ${this.tokenSerial()}` }));
  }
}
