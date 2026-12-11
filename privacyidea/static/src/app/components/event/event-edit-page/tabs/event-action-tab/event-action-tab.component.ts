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
import { HttpErrorResponse } from "@angular/common/http";
import {
  afterNextRender,
  Component,
  computed,
  effect,
  inject,
  Injector,
  input,
  output,
  signal,
  untracked,
  viewChild
} from "@angular/core";
import { applyEach, FieldTree, form, FormField, metadata, REQUIRED, required, validate } from "@angular/forms/signals";
import { MatButton } from "@angular/material/button";
import { MatCheckbox } from "@angular/material/checkbox";
import { MatError, MatFormField, MatHint, MatLabel } from "@angular/material/form-field";
import { MatIcon } from "@angular/material/icon";
import { MatInput } from "@angular/material/input";
import { MatOption, MatSelect } from "@angular/material/select";
import {
  ActionOptionDetails,
  CONFIG_ADMIN_ERROR_CODE,
  EventService,
  withBooleanOptions
} from "@services/event/event.service";
import { ERR } from "@utils/form-rules.utils";
import { hasError, touchAll } from "@utils/form-state.utils";
import { valueDisplayLabel } from "@utils/value-label.utils";

/**
 * Value type for a single action option. The eventhandler backend supports
 * "str", "int", "bool", "text", "regexp" and "multi" option types. In the
 * action tab, "multi" renders as a single-select dropdown (the option's
 * `value` array defines the choices), so all variants map to primitive
 * form values here. Event *conditions* (different component) treat "multi"
 * as `string[]`.
 */
export type EventActionOptionValue = string | number | boolean | null;

/** Map of option name to its current user-entered value. */
export type EventActionOptionValues = Record<string, EventActionOptionValue>;

@Component({
  selector: "app-event-action-tab",
  standalone: true,
  imports: [
    MatButton,
    MatFormField,
    MatHint,
    MatIcon,
    MatLabel,
    MatOption,
    MatSelect,
    MatInput,
    MatCheckbox,
    MatError,
    NgClass,
    FormField
  ],
  templateUrl: "./event-action-tab.component.html",
  styleUrl: "./event-action-tab.component.scss"
})
export class EventActionTabComponent {
  protected readonly eventService = inject(EventService);
  private readonly injector = inject(Injector);
  protected readonly Object = Object;
  protected readonly hasError = hasError;
  protected readonly ERR = ERR;
  action = input.required<string>();
  options = input.required<EventActionOptionValues>();
  newAction = output<string>();
  newOptions = output<EventActionOptionValues>();
  optionsValid = output<boolean>();
  selectedAction = signal<string>("");
  private readonly actionSelect = viewChild(MatSelect);
  private readonly awaitingReload = signal(false);
  selectedActionForm = form(this.selectedAction, (f) => {
    required(f);
  });

  selectedOptions = signal<EventActionOptionValues>({});
  optionsForm = form(this.selectedOptions, (f) => {
    applyEach(f, (option) => {
      metadata(option, REQUIRED, (ctx) => this.isOptionRequired(ctx.key()));
      validate(option, (ctx) =>
        this.isOptionRequired(ctx.key()) && this.isEmpty(ctx.value()) ? { kind: ERR.required } : undefined
      );
    });
  });

  /**
   * The Script handler offers each file in its script directory as an action. If the directory is empty, or if the
   * server answers that it cannot open the directory, the tab explains where the scripts go instead of showing an
   * empty dropdown. The server reads the directory on each request, so new scripts show up after a reload of the
   * actions. A reload keeps the hint visible. During the first load, after any other failed request and if the
   * request does not run (for example without eventhandling_read), the tab shows the dropdown.
   */
  noScriptsFound = computed(() => {
    if (this.eventService.selectedHandlerModule() !== "Script") {
      return false;
    }
    const resource = this.eventService.moduleActionsResource;
    const status = resource.status();
    if (status === "error") {
      const error = resource.error() as HttpErrorResponse | undefined;
      return error?.error?.result?.error?.code === CONFIG_ADMIN_ERROR_CODE;
    }
    return (
      (status === "resolved" || status === "reloading") && Object.keys(this.eventService.moduleActions()).length === 0
    );
  });

  actionOptions = computed(() => {
    const action = this.selectedAction();
    if (action) {
      return this.eventService.moduleActions()[action] || {};
    }
    if (this.action()) {
      return this.eventService.moduleActions()[this.action()] || {};
    }
    return {};
  });

  optionValueOptions = computed<Record<string, { value: string; label: string }[]>>(() => {
    const optionMap: Record<string, { value: string; label: string }[]> = {};
    for (const [name, definition] of Object.entries(this.actionOptions())) {
      const values = definition.value;
      if (!values) continue;
      optionMap[name] = values.map((value) => ({ value, label: valueDisplayLabel(value, values) }));
    }
    return optionMap;
  });

  optionNames = computed(() => Object.keys(this.selectedOptions()).filter((name) => name in this.actionOptions()));

  constructor() {
    effect(() => {
      const status = this.eventService.moduleActionsResource.status();
      if (!this.awaitingReload() || status === "loading" || status === "reloading") {
        return;
      }
      untracked(() => this.finishReload());
    });

    // Sync the selectedAction signal with the input
    effect(() => {
      this.selectedAction.set(this.action());
    });

    // Rebuild option defaults when action or options input changes
    effect(() => {
      const optionDefinitions = this.actionOptions();
      const incoming = withBooleanOptions(this.options(), optionDefinitions);
      const rebuilt: EventActionOptionValues = {};
      for (const name of Object.keys(optionDefinitions)) {
        const definition = optionDefinitions[name] as ActionOptionDetails & {
          default?: EventActionOptionValue;
        };
        if (incoming[name] !== undefined) {
          rebuilt[name] = incoming[name];
        } else if (definition.default !== undefined) {
          rebuilt[name] = definition.default;
        } else {
          rebuilt[name] = "";
        }
      }
      this.selectedOptions.set(rebuilt);
      untracked(() => this.optionsForm().reset());
    });

    // Emit options + validity to the parent whenever they change
    effect(() => {
      const values = this.selectedOptions();
      this.optionsValid.emit(this.optionsForm().valid());
      this.newOptions.emit(this.optionsToDict(values));
    });
  }

  // The model holds text, numbers and booleans, so the native inputs take the field of an option as a typed view
  textField(name: string): FieldTree<string> {
    return this.optionsForm[name] as unknown as FieldTree<string>;
  }

  numberField(name: string): FieldTree<string | number | null> {
    return this.optionsForm[name] as unknown as FieldTree<string | number | null>;
  }

  showOptionError(name: string): boolean {
    const field = this.optionsForm[name];
    return !!field && field().touched() && field().invalid();
  }

  /** Touches the action and its options, so their errors show. Resolves to whether both are valid. */
  async touchAll(): Promise<boolean> {
    const [actionValid, optionsValid] = await Promise.all([
      touchAll(this.selectedActionForm),
      touchAll(this.optionsForm)
    ]);
    return actionValid && optionsValid;
  }

  onActionSelectionChange(value: string): void {
    this.newAction.emit(value);
  }

  reloadScripts(): void {
    if (this.eventService.moduleActionsResource.isLoading()) {
      return;
    }
    this.awaitingReload.set(this.eventService.moduleActionsResource.reload());
  }

  /**
   * The reload button leaves the page together with the hint, so focus moves to the action dropdown. If the hint
   * stays, the button keeps focus.
   */
  private finishReload(): void {
    this.awaitingReload.set(false);
    if (!this.noScriptsFound()) {
      afterNextRender({ read: () => this.actionSelect()?.focus() }, { injector: this.injector });
    }
  }

  checkOptionVisibility(optionName: string): boolean {
    const optionDetails = this.actionOptions()[optionName];
    if (!optionDetails || !optionDetails.visibleIf) return true;
    if (optionDetails.visibleValue === undefined) return true;
    const dependent = this.selectedOptions()[optionDetails.visibleIf];
    return dependent === optionDetails.visibleValue;
  }

  private isOptionRequired(name: string): boolean {
    const definition = this.actionOptions()[name];
    // A checkbox always has a value, so a required bool option never blocks saving.
    return !!definition?.required && definition.type !== "bool" && this.checkOptionVisibility(name);
  }

  private isEmpty(value: EventActionOptionValue | undefined): boolean {
    return value === null || value === undefined || value === "";
  }

  private optionsToDict(values: EventActionOptionValues): EventActionOptionValues {
    const result: EventActionOptionValues = {};
    for (const key of Object.keys(values)) {
      const value = values[key];
      if (value === null || value === undefined) continue;
      result[key] = value;
    }
    return result;
  }
}
