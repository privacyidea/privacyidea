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
import { Component, computed, inject, OnDestroy, OnInit, signal } from "@angular/core";
import { MatButtonModule } from "@angular/material/button";
import { MatIcon } from "@angular/material/icon";
import { Router } from "@angular/router";
import { ROUTE_PATHS } from "@app/route_paths";
import { DetailFieldComponent } from "@components/shared/details-shared/detail-field/detail-field.component";
import { DetailsCardComponent } from "@components/shared/details-shared/details-card/details-card.component";
import {
  DetailFieldRowComponent
} from "@components/shared/details-shared/field-editing/detail-field-row/detail-field-row.component";
import { DetailsEditRegistry } from "@components/shared/details-shared/field-editing/details-edit-registry.service";
import { ScrollToTopDirective } from "@components/shared/directives/app-scroll-to-top.directive";
import { CustomAttributeDraft } from "@components/user/user-custom-attributes/custom-attribute-draft";
import {
  UserCustomAttributesComponent
} from "@components/user/user-custom-attributes/user-custom-attributes.component";
import { AuthService, AuthServiceInterface } from "@services/auth/auth.service";
import { PendingChangesService } from "@services/pending-changes/pending-changes.service";
import { UserDetailsEditComponent } from "@components/user/user-details-edit/user-details-edit.component";
import { EditUserData, UserService, UserServiceInterface } from "@services/user/user.service";
import { firstValueFrom } from "rxjs";

@Component({
  selector: "app-user-details-self-service",
  standalone: true,
  imports: [
    ScrollToTopDirective,
    MatIcon,
    MatButtonModule,
    DetailsCardComponent,
    DetailFieldComponent,
    DetailFieldRowComponent,
    UserCustomAttributesComponent,
    UserDetailsEditComponent
  ],
  providers: [DetailsEditRegistry],
  templateUrl: "./user-details.self-service.component.html",
  styleUrl: "./user-details.component.scss"
})
export class UserDetailsSelfServiceComponent implements OnInit, OnDestroy {
  protected readonly ROUTE_PATHS = ROUTE_PATHS;
  protected readonly userService: UserServiceInterface = inject(UserService);
  protected readonly authService: AuthServiceInterface = inject(AuthService);
  private readonly router = inject(Router);
  private readonly pendingChangesService = inject(PendingChangesService);
  readonly attributeDraft = new CustomAttributeDraft();

  ngOnInit(): void {
    this.pendingChangesService.registerHasChanges(() => this.editIsDirty() || this.attributeDraft.hasChanges());
    this.pendingChangesService.registerValidChanges(
      () => !this.attributeDraft.hasChanges() || this.attributeDraft.hasValidChanges()
    );
    this.pendingChangesService.registerSave(async () => {
      if (this.editMode() && !(await this.saveEdit())) return false;
      return !this.attributeDraft.hasChanges() || this.attributeDraft.save();
    });
  }

  ngOnDestroy(): void {
    this.pendingChangesService.clearAllRegistrations();
  }

  expandedKeys = signal<Set<string>>(new Set<string>());

  isExpanded(key: string): boolean {
    return this.expandedKeys().has(key);
  }

  toggleExpanded(key: string): void {
    const next = new Set(this.expandedKeys());
    if (next.has(key)) {
      next.delete(key);
    } else {
      next.add(key);
    }
    this.expandedKeys.set(next);
  }

  readonly labels: Record<string, string> = {
    username: $localize`:@@common.username:Username`,
    givenname: $localize`:@@user.givenNameLabel:Given Name`,
    surname: $localize`:@@user.surname:Surname`,
    email: $localize`:@@common.email:Email`,
    phone: $localize`:@@user.phone:Phone`,
    mobile: $localize`:@@user.mobile:Mobile`,
    description: $localize`:@@common.description:Description`,
    userid: $localize`:@@common.userId:User ID`,
    resolver: $localize`:@@common.resolver:Resolver`
  };

  readonly excludedKeys = new Set<string>(["editable"]);
  readonly detailOrder: string[] = [
    "username",
    "givenname",
    "surname",
    "description",
    "email",
    "phone",
    "mobile",
    "userid",
    "resolver"
  ];

  userData = this.userService.user;

  // The standard user attributes a user may change through PUT /user/. Users cannot read the resolver mapping,
  // so other attributes of the record (identifiers, raw columns of the user store) are not offered.
  private readonly userFields = ["givenname", "surname", "email", "phone", "mobile", "description"];
  editableFields = computed(() => this.userFields.filter((key) => key in (this.userData() ?? {})));
  canEdit = computed(() => this.authService.actionAllowed("updateuser") && !!this.userData()?.editable);
  editMode = signal(false);
  editedUserData = signal<EditUserData>({ username: "" });
  editIsDirty = computed(() => Object.keys(this.changedFields()).length > 0);

  detailsEntries = computed(() => {
    const data: Record<string, unknown> = this.userData() ?? {};
    const result: { key: string; label: string; value: unknown }[] = [];

    for (const key of this.detailOrder) {
      if (!(key in data)) continue;
      if (this.excludedKeys.has(key)) continue;
      result.push({
        key,
        label: this.labels[key] ?? key,
        value: this.normalizeValue(data[key])
      });
    }

    for (const [key, raw] of Object.entries(data)) {
      if (this.excludedKeys.has(key)) continue;
      if (this.detailOrder.includes(key)) continue;
      result.push({
        key,
        label: this.labels[key] ?? key,
        value: this.normalizeValue(raw)
      });
    }

    return result;
  });

  protected readonly Array = Array;

  editUser() {
    const data = this.userData() as Record<string, unknown>;
    const edited: EditUserData = { username: this.userData().username };
    for (const field of this.editableFields()) {
      edited[field] = this.str(data[field]);
    }
    this.editedUserData.set(edited);
    this.editMode.set(true);
  }

  cancelEdit() {
    this.editMode.set(false);
  }

  onUpdateEditedUser(data: EditUserData) {
    this.editedUserData.set(data);
  }

  // Only changed fields are sent: an unchanged multi-value attribute would otherwise replace its values with one
  // joined string.
  private readonly changedFields = computed(() => {
    if (!this.editMode()) return {};
    const original = (this.userData() ?? {}) as Record<string, unknown>;
    const changed: Record<string, unknown> = {};
    for (const [field, value] of Object.entries(this.editedUserData())) {
      if (field !== "username" && this.str(value) !== this.str(original[field])) {
        changed[field] = value;
      }
    }
    return changed;
  });

  async saveEdit(): Promise<boolean> {
    if (!this.editIsDirty()) {
      this.editMode.set(false);
      return true;
    }
    const data: EditUserData = { ...this.changedFields(), username: this.userData().username };
    const success = await firstValueFrom(this.userService.editUser(this.userData().resolver, data));
    if (success) {
      this.userService.userResource.reload();
      this.editMode.set(false);
    }
    return !!success;
  }

  enrollNewToken() {
    this.router.navigateByUrl(ROUTE_PATHS.TOKENS_ENROLLMENT).then();
  }

  createNewContainer() {
    this.router.navigateByUrl(ROUTE_PATHS.CONTAINERS_CREATE).then();
  }

  private normalizeValue(value: unknown): unknown {
    if (value === null || value === undefined) return "-";
    if (typeof value === "string" && value.trim() === "") return "-";
    return value;
  }

  protected str(value: unknown): string {
    return value === null || value === undefined ? "" : String(value);
  }
}
