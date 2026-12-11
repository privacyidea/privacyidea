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
import { Component, computed, input, linkedSignal, signal } from "@angular/core";
import { form, FormField, maxLength } from "@angular/forms/signals";
import { MatFormFieldModule } from "@angular/material/form-field";
import { MatInput } from "@angular/material/input";
import { DetailsCardComponent } from "@components/shared/details-shared/details-card/details-card.component";
import { injectEditableField } from "@components/shared/details-shared/field-editing/editable-field";
import { AutofocusDirective } from "@components/shared/directives/app-autofocus.directive";
import { EditButtonsComponent } from "@components/shared/edit-buttons/edit-buttons.component";
import { ERR } from "@utils/form-rules.utils";
import { hasError } from "@utils/form-state.utils";

// The Description card of the token and container details. It shows and edits the text; the page saves it.
@Component({
  selector: "app-details-description-card",
  standalone: true,
  imports: [MatInput, MatFormFieldModule, FormField, AutofocusDirective, EditButtonsComponent, DetailsCardComponent],
  templateUrl: "./details-description-card.component.html",
  styleUrl: "./details-description-card.component.scss"
})
export class DetailsDescriptionCardComponent {
  protected readonly hasError = hasError;
  protected readonly ERR = ERR;

  readonly description = input<string | undefined>("");
  // The name of the text field, e.g. "Token Description".
  readonly label = input.required<string>();
  // The length of the description column of the object.
  readonly maxLength = input.required<number>();
  readonly editable = input(false);
  // True while any field of the page is edited, this card included, or the object is locked.
  readonly blockEditing = input(false);

  // Sends the text to the server and reloads the object. It resolves to false when the save failed; the field then
  // stays open with the typed text.
  readonly save = input.required<(description: string) => Promise<boolean>>();

  // The text being edited; the shown description stays untouched until the save succeeded.
  protected readonly draft = signal("");
  // The shown text: after a successful save the saved text, until the reloaded description replaces it.
  protected readonly shownDescription = linkedSignal(() => this.description() ?? "");
  protected readonly descriptionForm = form(this.draft, (f) => {
    maxLength(f, () => this.maxLength());
  });

  protected readonly field = injectEditableField({
    valid: computed(() => this.descriptionForm().valid()),
    onOpen: () => this.descriptionForm().reset(this.shownDescription()),
    onInvalid: () => this.descriptionForm().markAsTouched(),
    onCommit: async () => {
      const text = this.draft();
      const saved = await this.save()(text);
      if (saved) {
        this.shownDescription.set(text);
      }
      return saved;
    }
  });
}
