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

import {
  Component,
  computed,
  effect,
  inject,
  linkedSignal,
  OnDestroy,
  OnInit,
  signal,
  untracked,
  ViewChild,
  WritableSignal
} from "@angular/core";
import { MatPaginator } from "@angular/material/paginator";
import { MatProgressSpinner } from "@angular/material/progress-spinner";
import { MatTableDataSource } from "@angular/material/table";
import { Router } from "@angular/router";
import { ROUTE_PATHS } from "@app/route_paths";
import { ContainerDetailsActionsComponent } from "@components/container/container-details/container-details-actions/container-details-actions.component";
import { ContainerDetailsRealmsComponent } from "@components/container/container-details/container-details-realms/container-details-realms.component";
import { ContainerDetailsStatesComponent } from "@components/container/container-details/container-details-states/container-details-states.component";
import { ContainerDetailsTokenTableComponent } from "@components/container/container-details/container-details-token-table/container-details-token-table.component";
import { ContainerAddTokenComponent } from "@components/shared/container-add-token/container-add-token.component";
import { DetailFieldComponent } from "@components/shared/details-shared/detail-field/detail-field.component";
import { DetailsCardComponent } from "@components/shared/details-shared/details-card/details-card.component";
import { DetailsHeaderComponent } from "@components/shared/details-shared/details-header/details-header.component";
import { DetailsEditRegistry } from "@components/shared/details-shared/field-editing/details-edit-registry.service";
import { ScrollToTopDirective } from "@components/shared/directives/app-scroll-to-top.directive";
import { DetailsDescriptionCardComponent } from "@components/shared/details-shared/details-description-card/details-description-card.component";
import { DetailsInfoCardComponent } from "@components/shared/details-shared/details-info-card/details-info-card.component";
import { DetailsUserCardComponent } from "@components/shared/details-shared/details-user-card/details-user-card.component";
import { infoDetailsKeyMap } from "@components/token/token-details/token-details.constants";
import { FilterValue } from "@core/models/filter_value/filter_value";
import { AuditService, AuditServiceInterface } from "@services/audit/audit.service";
import { AuthService, AuthServiceInterface } from "@services/auth/auth.service";
import {
  ContainerDetailData,
  ContainerDetailToken,
  ContainerService,
  ContainerServiceInterface
} from "@services/container/container.service";
import { ContentService, ContentServiceInterface } from "@services/content/content.service";
import { PendingChangesService } from "@services/pending-changes/pending-changes.service";
import { RealmService, RealmServiceInterface } from "@services/realm/realm.service";
import { TableUtilsService, TableUtilsServiceInterface } from "@services/table-utils/table-utils.service";
import { TokenService, TokenServiceInterface } from "@services/token/token.service";
import { UserService, UserServiceInterface } from "@services/user/user.service";
import { formatLocalDateTime } from "@utils/date-format.utils";
import { StickyHeaderDirective } from "@components/shared/directives/sticky-header.directive";
import { catchError, firstValueFrom, forkJoin, map, of } from "rxjs";

type ContainerDetailGroup = "status" | "container";

export const containerDetailsKeyMap: { key: string; label: string; group: ContainerDetailGroup }[] = [
  { key: "states", label: $localize`:@@common.status:Status`, group: "status" },
  { key: "last_authentication", label: $localize`:@@common.lastAuthentication:Last Authentication`, group: "status" },
  {
    key: "last_synchronization",
    label: $localize`:@@container.lastSynchronization:Last Synchronization`,
    group: "status"
  },
  { key: "registration_state", label: $localize`:@@container.registrationState:Registration State`, group: "status" },
  { key: "type", label: $localize`:@@common.type:Type`, group: "container" },
  { key: "template", label: $localize`:@@container.template:Template`, group: "container" },
  { key: "realms", label: $localize`:@@common.realms:Realms`, group: "container" },
  { key: "description", label: $localize`:@@common.description:Description`, group: "container" }
];

const CONTAINER_TIMESTAMP_KEYS = ["last_authentication", "last_synchronization"];

export function formatContainerTimestamp(value: string | undefined): string | undefined {
  if (value === undefined || value === "") return undefined;
  return formatLocalDateTime(value);
}

const containerUserDetailsKeyMap = [
  { key: "user_name", label: $localize`:@@common.user:User` },
  { key: "user_realm", label: $localize`:@@common.userRealm:User Realm` },
  { key: "user_resolver", label: $localize`:@@common.resolver:Resolver` },
  { key: "user_id", label: $localize`:@@common.userId:User ID` }
];

interface TokenOption {
  serial: string;
  tokentype: string;
  active: boolean;
  username: string;
}

@Component({
  selector: "app-container-details",
  standalone: true,
  imports: [
    StickyHeaderDirective,
    DetailsInfoCardComponent,
    ContainerDetailsTokenTableComponent,
    ContainerDetailsActionsComponent,
    ScrollToTopDirective,
    DetailsHeaderComponent,
    DetailsCardComponent,
    DetailFieldComponent,
    ContainerDetailsStatesComponent,
    ContainerDetailsRealmsComponent,
    DetailsDescriptionCardComponent,
    DetailsUserCardComponent,
    ContainerAddTokenComponent,
    MatProgressSpinner
  ],
  providers: [DetailsEditRegistry],
  templateUrl: "./container-details.component.html",
  styleUrls: ["./container-details.component.scss"]
})
export class ContainerDetailsComponent implements OnInit, OnDestroy {
  protected readonly tableUtilsService: TableUtilsServiceInterface = inject(TableUtilsService);
  protected readonly realmService: RealmServiceInterface = inject(RealmService);
  protected readonly tokenService: TokenServiceInterface = inject(TokenService);
  protected readonly userService: UserServiceInterface = inject(UserService);
  protected readonly authService: AuthServiceInterface = inject(AuthService);
  protected readonly contentService: ContentServiceInterface = inject(ContentService);
  private readonly containerService: ContainerServiceInterface = inject(ContainerService);
  private readonly auditService: AuditServiceInterface = inject(AuditService);
  private readonly pendingChangesService = inject(PendingChangesService);
  private readonly editRegistry = inject(DetailsEditRegistry);
  protected readonly ROUTE_PATHS = ROUTE_PATHS;
  private previousPageSize = 10;
  private router = inject(Router);
  states = this.containerService.states;
  isEditingUser = signal(false);
  // The container details loaded when an assignment succeeded; the form stays open until the reloaded ones arrive.
  private readonly detailsBeforeAssignment = signal<unknown>(undefined);
  isEditingInfo = signal(false);
  tokenSerial = this.tokenService.tokenSerial;
  containerSerial = this.containerService.containerSerial;
  containerDetailResource = this.containerService.containerDetailsResource;
  protected readonly descriptionMaxLength = this.containerService.maxDescriptionLength;
  containerDetails: WritableSignal<ContainerDetailData> = linkedSignal({
    source: this.containerDetailResource.value,
    computation: (containerDetailResourceValue, previous) => {
      const value = containerDetailResourceValue?.result?.value;
      if (value && value.containers.length > 0) {
        return value.containers[0];
      } else if (previous?.value) {
        return previous.value;
      }

      const emptyContainerDetails: ContainerDetailData = {
        type: "",
        tokens: [],
        states: [],
        description: "",
        select: "",
        serial: "",
        users: [
          {
            user_realm: "",
            user_name: "",
            user_resolver: "",
            user_id: ""
          }
        ],
        user_realm: "",
        realms: []
      };
      return emptyContainerDetails;
    }
  });
  // True only for the first fetch, before the resource has ever resolved: a reload (e.g. after
  // editing) keeps the previous value in place instead, so the page does not blank out under the
  // user's own change.
  protected readonly showInitialLoading = computed(
    () => this.containerDetailResource.isLoading() && !this.containerDetailResource.hasValue()
  );
  containerType = computed(() => {
    return this.containerDetails()?.type ?? "";
  });
  protected readonly lastAuthenticationDisplay = computed(
    () => formatContainerTimestamp(this.containerDetails()?.last_authentication) ?? ""
  );
  protected readonly lastSynchronizationDisplay = computed(
    () => formatContainerTimestamp(this.containerDetails()?.last_synchronization) ?? ""
  );
  protected readonly registrationStateDisplay = computed(() =>
    this.str(this.containerDetails()?.info?.registration_state)
  );
  constructor() {
    // The assign form closes only once the reloaded details show the new owner, or the reload failed, so the User card
    // does not show "No user assigned" in between.
    effect(() => {
      const before = this.detailsBeforeAssignment();
      if (before === undefined) return;
      if (this.containerDetailResource.value() === before && !this.containerDetailResource.error()) return;
      untracked(() => {
        this.detailsBeforeAssignment.set(undefined);
        this.userService.selectionFilter.set("");
        this.userService.selectedUserRealm.set("");
        this.isEditingUser.set(false);
      });
    });

    this.previousPageSize = this.tokenService.pageSize();
    this.tokenService.pageSize.set(5);

    effect(() => {
      if (!this.containerDetailResource.hasValue()) return;
      const res = this.containerDetailResource.value();
      if (res && res?.result?.value?.containers.length === 0) {
        setTimeout(() => {
          this.router.navigateByUrl(ROUTE_PATHS.CONTAINERS);
        });
      }
    });
  }

  protected str(value: unknown): string {
    return value === null || value === undefined ? "" : String(value);
  }
  containerDetailData = linkedSignal({
    source: this.containerDetails,
    computation: (containerDetails) => {
      if (!containerDetails) {
        return containerDetailsKeyMap.map((detail) => ({
          keyMap: detail,
          value: "",
          isEditing: signal(false)
        }));
      }
      return containerDetailsKeyMap
        .map((detail) => {
          let value: unknown;
          if (detail.key === "registration_state") {
            value = containerDetails.info?.registration_state;
          } else if (CONTAINER_TIMESTAMP_KEYS.includes(detail.key)) {
            value = formatContainerTimestamp(
              containerDetails[detail.key as "last_authentication" | "last_synchronization"]
            );
          } else {
            value = containerDetails[detail.key as keyof ContainerDetailData];
          }
          return {
            keyMap: detail,
            value,
            isEditing: signal(false)
          };
        })
        .filter((detail) => detail.value !== undefined);
    }
  });
  infoData = linkedSignal({
    source: this.containerDetails,
    computation: (containerDetails) => {
      if (containerDetails.serial === "") {
        return infoDetailsKeyMap.map((detail) => ({
          keyMap: detail,
          value: "",
          isEditing: signal(false)
        }));
      }
      return infoDetailsKeyMap
        .map((detail) => ({
          keyMap: detail,
          value: containerDetails[detail.key as keyof ContainerDetailData],
          isEditing: signal(false)
        }))
        .filter((detail) => detail.value !== undefined);
    }
  });
  // The container info, for the Information card; empty until the container has loaded.
  protected readonly containerInfo = computed(
    () => (this.infoData()[0]?.value || undefined) as Record<string, string> | undefined
  );
  // Entries of type PI_INTERNAL: the server neither changes nor deletes them.
  protected readonly internalInfoKeys = computed(() => this.containerDetails().internal_info_keys ?? []);
  // The registration state is shown in the Status card.
  protected readonly hiddenInfoKeys: readonly string[] = ["registration_state"];
  containerTokenData: WritableSignal<MatTableDataSource<ContainerDetailToken, MatPaginator>> = linkedSignal({
    source: this.containerDetails,
    computation: (containerDetails, previous) => {
      if (!containerDetails) {
        return previous?.value ?? new MatTableDataSource<ContainerDetailToken, MatPaginator>([]);
      }
      return new MatTableDataSource<ContainerDetailToken, MatPaginator>(containerDetails.tokens ?? []);
    }
  });
  selectedRealms = linkedSignal({
    source: this.containerDetails,
    computation: (containerDetails) => containerDetails?.realms || []
  });

  selectedStates = linkedSignal({
    source: this.containerDetails,
    computation: (containerDetails) => containerDetails?.states || []
  });

  rawUserData = linkedSignal({
    source: this.containerDetails,
    computation: (containerDetails) => {
      if (!containerDetails || !Array.isArray(containerDetails.users) || containerDetails.users.length === 0) {
        return {
          user_realm: "",
          user_name: "",
          user_resolver: "",
          user_id: ""
        };
      }
      return containerDetails.users[0];
    }
  });
  userData = linkedSignal({
    source: this.rawUserData,
    computation: (user) => {
      return containerUserDetailsKeyMap
        .map((detail) => ({
          keyMap: detail,
          value: user[detail.key as keyof typeof user],
          isEditing: signal(false)
        }))
        .filter((detail) => detail.value !== undefined);
    }
  });
  userRealm = linkedSignal({
    source: this.rawUserData,
    computation: (user) => user.user_realm || ""
  });
  // Without the not-yet-loaded term of isAnyEditing: a page still loading has nothing to save or discard.
  private readonly isUserEditing = computed(() => {
    return this.isEditingUser() || this.isEditingInfo() || this.editRegistry.anyEditing();
  });
  isAnyEditing = computed(() => {
    return (
      // Block editing until the container details have loaded for the first time.
      !this.containerDetailResource.hasValue() || this.isUserEditing()
    );
  });
  saveUser() {
    this.containerService
      .assignUser({
        containerSerial: this.containerSerial(),
        username: this.userService.selectionUsernameFilter(),
        userRealm: this.userService.selectedUserRealm()
      })
      .subscribe({
        next: () => {
          this.detailsBeforeAssignment.set(this.containerDetailResource.value());
          this.containerDetailResource.reload();
        },
        // The service has shown the error; the form stays open with the chosen user.
        error: () => undefined
      });
  }

  saveInfo(entries: Record<string, string>): void {
    // One request per entry; without changed entries there is nothing to send.
    const requests = this.containerService.setContainerInfos(this.containerSerial(), entries);
    if (requests.length === 0) {
      this.isEditingInfo.set(false);
      return;
    }
    forkJoin(requests).subscribe({
      next: () => {
        this.isEditingInfo.set(false);
        this.containerDetailResource.reload();
      },
      // The service has shown the error; the card stays in edit mode with the typed values.
      error: () => undefined
    });
  }

  deleteInfo(key: string): void {
    this.containerService.deleteInfo(this.containerSerial(), key).subscribe({
      next: () => {
        this.containerDetailResource.reload();
      }
    });
  }

  // Resolves to false when the save failed; the service has shown the error and the card keeps the typed text.
  readonly saveDescription = (description: string): Promise<boolean> =>
    firstValueFrom(
      this.containerService.setContainerDescription(this.containerSerial(), description).pipe(
        map(() => {
          this.containerDetailResource.reload();
          return true;
        }),
        catchError(() => of(false))
      )
    );

  unassignUser() {
    const userName = this.userData().find((d) => d.keyMap.key === "user_name")?.value;
    const userRealm = this.userData().find((d) => d.keyMap.key === "user_realm")?.value;
    this.containerService.unassignUser(this.containerSerial(), userName ?? "", userRealm ?? "").subscribe({
      next: () => {
        this.containerDetailResource.reload();
      }
    });
  }

  addTokenToContainer(option: TokenOption) {
    this.containerService.addTokenToContainer(this.containerSerial(), option["serial"]).subscribe({
      next: () => {
        this.containerDetailResource.reload();
        this.tokenService.tokenResource.reload();
      }
    });
  }

  @ViewChild(DetailsInfoCardComponent) infoChild?: DetailsInfoCardComponent;
  @ViewChild(DetailsUserCardComponent) userChild?: DetailsUserCardComponent;

  ngOnInit(): void {
    this.pendingChangesService.registerHasChanges(() => this.isUserEditing());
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
      if (this.containerInfo()) {
        this.infoChild?.saveInfo();
      } else {
        this.isEditingInfo.set(false);
      }
    }
    return true;
  }

  ngOnDestroy(): void {
    this.tokenService.pageSize.set(this.previousPageSize);
    this.pendingChangesService.clearAllRegistrations();
  }

  protected showContainerAuditLog() {
    this.auditService.setFilter(new FilterValue({ value: `container_serial: ${this.containerSerial()}` }));
  }
}
