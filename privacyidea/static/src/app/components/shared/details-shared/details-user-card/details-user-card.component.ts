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
import { NgClass } from "@angular/common";
import {
  afterNextRender,
  Component,
  computed,
  ElementRef,
  inject,
  Injector,
  input,
  model,
  output,
  viewChild
} from "@angular/core";
import { MatAutocomplete, MatAutocompleteTrigger } from "@angular/material/autocomplete";
import { MatButton, MatIconButton } from "@angular/material/button";
import { MatFormFieldModule } from "@angular/material/form-field";
import { MatIcon } from "@angular/material/icon";
import { MatInput } from "@angular/material/input";
import { MatSelectModule } from "@angular/material/select";
import { MatTableModule } from "@angular/material/table";
import { ClearableInputComponent } from "@components/shared/clearable-input/clearable-input.component";
import { CopyableComponent } from "@components/shared/copyable/copyable.component";
import { DetailsCardComponent } from "@components/shared/details-shared/details-card/details-card.component";
import { AutofocusDirective } from "@components/shared/directives/app-autofocus.directive";
import { TruncationTooltipDirective } from "@components/shared/directives/truncation-tooltip.directive";
import { EditableElement } from "@components/shared/edit-buttons/edit-buttons.component";
import { ContentService, ContentServiceInterface } from "@services/content/content.service";
import { RealmService, RealmServiceInterface } from "@services/realm/realm.service";
import { TableUtilsService, TableUtilsServiceInterface } from "@services/table-utils/table-utils.service";
import { UserService, UserServiceInterface } from "@services/user/user.service";

// The User card of the token and container details. It shows the owner, or that there is none with the action to
// choose one; the page sends the assign and unassign requests, so the card works for any object a user can own.
@Component({
  selector: "app-details-user-card",
  standalone: true,
  imports: [
    AutofocusDirective,
    ClearableInputComponent,
    CopyableComponent,
    DetailsCardComponent,
    MatAutocomplete,
    MatAutocompleteTrigger,
    MatFormFieldModule,
    MatIcon,
    MatButton,
    MatIconButton,
    MatInput,
    MatSelectModule,
    MatTableModule,
    NgClass,
    TruncationTooltipDirective
  ],
  templateUrl: "./details-user-card.component.html",
  styleUrl: "./details-user-card.component.scss"
})
export class DetailsUserCardComponent {
  protected readonly tableUtilsService: TableUtilsServiceInterface = inject(TableUtilsService);
  protected readonly userService: UserServiceInterface = inject(UserService);
  protected readonly contentService: ContentServiceInterface = inject(ContentService);
  protected readonly realmService: RealmServiceInterface = inject(RealmService);
  private readonly injector = inject(Injector);
  private readonly userTrigger = viewChild(MatAutocompleteTrigger);
  private readonly assignButton = viewChild("assignButton", { read: ElementRef });
  // Whether the user list was open, and whether an option in it was highlighted, when the current key went down; read
  // before the list's trigger handles the key.
  private userListOpenAtKeydown = false;
  private optionActiveAtKeydown = false;

  readonly userData = input.required<EditableElement[]>();
  // The key of the row holding the user name; the realm row is "user_realm" on every page.
  readonly userKey = input.required<string>();
  // Rows that keep their value after an unassignment, such as the date of the last assignment.
  readonly historyKeys = input<readonly string[]>([]);
  readonly assignAllowed = input(false);
  readonly unassignAllowed = input(false);
  // True while any field of the page is edited, this card included, or the object is locked.
  readonly blockEditing = input(false);
  readonly isEditing = model(false);
  // True while the page assigns the chosen user, until the form closes; Save then does nothing.
  readonly saving = input(false);

  // The page assigns the user from UserService.selectionUsernameFilter and selectedUserRealm.
  readonly assign = output<void>();
  readonly unassign = output<void>();

  protected readonly userRealm = computed(
    () => (this.userData().find((detail) => detail.keyMap.key === "user_realm")?.value as string) ?? ""
  );
  // Saving needs both: the realm and the user to search in it. Without an open form there is nothing to save.
  readonly canSave = computed(
    () =>
      !this.isEditing() ||
      (this.userService.selectedUserRealm() !== "" && this.userService.selectionUsernameFilter().trim() !== "")
  );
  // Any owner row with a value, not only the user name: an owner the user store no longer knows has no name, but still
  // its resolver and user ID.
  protected readonly assigned = computed(() =>
    this.userData().some((detail) => !this.historyKeys().includes(detail.keyMap.key) && !!detail.value)
  );

  protected startEdit(): void {
    this.isEditing.set(true);
    this.realmService.defaultRealmResource.reload();
  }

  protected cancelEdit(): void {
    this.isEditing.set(false);
    this.userService.selectionFilter.set("");
    // The form took the focus with it; it goes back to the button that opened it.
    afterNextRender(() => (this.assignButton()?.nativeElement as HTMLElement | undefined)?.focus(), {
      injector: this.injector
    });
  }

  protected saveEdit(): void {
    if (this.saving()) {
      return;
    }
    this.assign.emit();
  }

  constructor() {
    // The users of the realm are offered only in the assignment form.
    this.userService.useUserListWhile(this.isEditing);
    // A capture listener on the card runs before the trigger on the input, which closes the list on Escape or Enter
    // and prevents the default of every Escape, so only here the state before the key is still known.
    inject<ElementRef<HTMLElement>>(ElementRef).nativeElement.addEventListener(
      "keydown",
      () => {
        const trigger = this.userTrigger();
        this.userListOpenAtKeydown = trigger?.panelOpen ?? false;
        this.optionActiveAtKeydown = this.userListOpenAtKeydown && !!trigger?.activeOption;
      },
      { capture: true }
    );
  }

  // The user field also saves on Enter and cancels on Escape. While the user list is open, Escape belongs to the list,
  // which closes; Enter belongs to it only while an option is highlighted, which it picks.
  protected saveOnEnter(event: Event): void {
    if (this.optionActiveAtKeydown) {
      return;
    }
    event.preventDefault();
    if (this.canSave()) {
      this.saveEdit();
    }
  }

  protected cancelOnEscape(): void {
    if (this.userListOpenAtKeydown) {
      return;
    }
    this.cancelEdit();
  }
}
