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
  afterNextRender,
  Component,
  computed,
  effect,
  ElementRef,
  inject,
  Injector,
  input,
  linkedSignal,
  model,
  output,
  signal,
  viewChild,
  WritableSignal
} from "@angular/core";
import { form, FormField } from "@angular/forms/signals";
import { MatIconButton } from "@angular/material/button";
import { MatDivider } from "@angular/material/divider";
import { MatFormFieldModule } from "@angular/material/form-field";
import { MatIcon } from "@angular/material/icon";
import { MatInput } from "@angular/material/input";
import { DetailsCardComponent } from "@components/shared/details-shared/details-card/details-card.component";
import {
  INFO_KEY_EXISTS,
  InfoEntry,
  infoEntryRules
} from "@components/shared/details-shared/field-editing/info-entry.rules";
import { EditableElement, EditButtonsComponent } from "@components/shared/edit-buttons/edit-buttons.component";
import { ERR } from "@utils/form-rules.utils";
import { hasError, injectRevealInvalid } from "@utils/form-state.utils";

// The Information card of the token and container details. It shows and edits the info entries; the page saves and
// deletes them. The server names the entries it maintains itself, which the card shows but does not offer to change.
@Component({
  selector: "app-details-info-card",
  standalone: true,
  imports: [
    MatFormFieldModule,
    MatInput,
    FormField,
    MatIconButton,
    MatIcon,
    MatDivider,
    EditButtonsComponent,
    DetailsCardComponent
  ],
  templateUrl: "./details-info-card.component.html",
  styleUrl: "./details-info-card.component.scss"
})
export class DetailsInfoCardComponent {
  private static nextId = 0;

  protected readonly hasError = hasError;
  protected readonly ERR = ERR;
  protected readonly INFO_KEY_EXISTS = INFO_KEY_EXISTS;

  // The stored entries; without them the card shows no entries and offers no editing.
  readonly info = input<Record<string, string> | undefined>(undefined);
  // Entries the page does not show at all, e.g. timestamps it shows elsewhere.
  readonly hiddenKeys = input<readonly string[]>([]);
  // Entries the server maintains itself: shown, but read only unless they are settable.
  readonly readonlyKeys = input<readonly string[]>([]);
  // Read-only entries the server accepts a new value for through their own endpoint.
  readonly settableKeys = input<readonly string[]>([]);
  readonly undeletableKeys = input<readonly string[]>([]);
  readonly editable = input(false);
  // Only the settable entries may be changed, e.g. with the right to set them but not to change the info itself: then
  // the other entries are read only and none can be added or deleted.
  readonly settableOnly = input(false);
  // True while any field of the page is edited, this card included, or the object is locked.
  readonly blockEditing = input(false);
  readonly isEditing = model(false);

  // The changed and added entries. The page sends them and, once they are stored, ends the editing and reloads the
  // object; after a failed save the card stays in edit mode with the typed values.
  readonly save = output<Record<string, string>>();
  readonly deleteEntry = output<string>();

  private readonly card = viewChild.required(DetailsCardComponent);
  private readonly host: HTMLElement = inject<ElementRef<HTMLElement>>(ElementRef).nativeElement;
  private readonly injector = inject(Injector);
  private readonly revealInvalid = injectRevealInvalid({ warning: false });
  // The key and position of an entry being deleted. Its row takes the focus with it when the reloaded entries no
  // longer hold it.
  private readonly deletedEntry = signal<{ key: string; index: number } | undefined>(undefined);

  protected readonly newInfo: WritableSignal<InfoEntry> = linkedSignal({
    source: () => this.isEditing(),
    computation: () => ({ key: "", value: "" })
  });
  // The entries as they are edited. It starts from the stored values when the editing starts. A reload during the
  // editing, e.g. after deleting an entry, keeps the typed values of the entries that are still there and takes the
  // reloaded value of the others.
  protected readonly infoDraft: WritableSignal<Record<string, string>> = linkedSignal({
    source: () => ({ editing: this.isEditing(), info: this.info() ?? {} }),
    computation: ({ editing, info }, previous) => {
      const draft = { ...info };
      if (!editing || !previous?.source.editing) {
        return draft;
      }
      const storedBefore = previous.source.info;
      for (const [key, value] of Object.entries(previous.value)) {
        if (key in info && value !== storedBefore[key]) {
          draft[key] = value;
        }
      }
      return draft;
    }
  });
  protected readonly infoForm = form(this.infoDraft);
  protected readonly newInfoForm = form(this.newInfo, (path) => {
    infoEntryRules(path, () => Object.keys(this.infoDraft()));
  });
  // Whether the entries may be saved: the "add" row is empty or complete and names a new key.
  readonly canSave = computed(() => !this.isEditing() || this.newInfoForm().valid());
  // The info element for the edit buttons. A save while the "add" row is incomplete reveals its missing fields.
  protected readonly editButtonsElement = computed<EditableElement>(() => ({
    keyMap: { key: "info" },
    isEditing: this.isEditing,
    value: this.info(),
    valid: this.canSave
  }));

  constructor() {
    // The focus goes to the next entry with a field or delete button, or to the add row after the last one. If the user
    // has moved the focus elsewhere meanwhile, it stays there.
    effect(() => {
      const deleted = this.deletedEntry();
      const info = this.info();
      if (!deleted) return;
      if (!this.isEditing()) {
        this.deletedEntry.set(undefined);
        return;
      }
      if (!info || deleted.key in info) return;
      this.deletedEntry.set(undefined);
      afterNextRender(
        () => {
          const active = document.activeElement;
          if (active && active !== document.body) return;
          const values = Array.from(this.host.querySelectorAll<HTMLElement>(".info-grid dd")).slice(deleted.index);
          const target =
            values.map((value) => value.querySelector<HTMLElement>("textarea, button")).find((element) => !!element) ??
            this.host.querySelector<HTMLElement>(".info-add-row input");
          target?.focus();
        },
        { injector: this.injector }
      );
    });
  }

  protected deleteEntryAt(key: string, index: number): void {
    this.deletedEntry.set({ key, index });
    this.deleteEntry.emit(key);
  }

  // The key labels its field; keys are free text, so the id is built from the position instead.
  private readonly idPrefix = `details-info-${DetailsInfoCardComponent.nextId++}`;

  protected keyId(index: number): string {
    return `${this.idPrefix}-key-${index}`;
  }

  // Every entry has a delete button, so each names the entry it removes.
  protected deleteLabel(key: string): string {
    return $localize`:@@common.deleteInfoEntry:Delete ${key}:KEY:`;
  }

  protected visibleKeys(info: Record<string, string>): string[] {
    return Object.keys(info).filter((key) => !this.hiddenKeys().includes(key));
  }

  protected isKeyEditable(key: string): boolean {
    if (this.settableKeys().includes(key)) {
      return true;
    }
    return !this.settableOnly() && !this.readonlyKeys().includes(key);
  }

  protected isKeyDeletable(key: string): boolean {
    return !this.settableOnly() && !this.undeletableKeys().includes(key);
  }

  protected toggleEdit(): void {
    if (!this.isEditing()) {
      // The edit button stays in the header of a collapsed card, so editing opens the card.
      this.card().expanded.set(true);
    }
    this.newInfoForm().reset({ key: "", value: "" });
    this.isEditing.update((editing) => !editing);
  }

  // Save comes before the fields in the focus order, so the fields also save on Ctrl+Enter and cancel on Escape.
  protected saveByKeys(): void {
    if (this.isEditing()) {
      this.saveInfo();
    }
  }

  protected cancelByKeys(): void {
    if (this.isEditing()) {
      this.toggleEdit();
    }
  }

  saveInfo(): void {
    if (!this.canSave()) {
      this.revealInvalid(this.newInfoForm);
      return;
    }
    const entries = { ...this.infoDraft() };
    const { key, value } = this.newInfo();
    if (key.trim() !== "" && value.trim() !== "") {
      entries[key.trim()] = value;
    }
    // Only the entries that were really changed are sent, so that a concurrent change to another entry is not
    // overwritten with the value this view happened to start with.
    const stored = this.info() ?? {};
    const changed = Object.fromEntries(
      Object.entries(entries).filter(([entryKey, entryValue]) => entryValue !== stored[entryKey])
    );
    this.save.emit(changed);
  }
}
