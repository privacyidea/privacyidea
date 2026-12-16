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
  ElementRef,
  inject,
  input,
  linkedSignal,
  output,
  QueryList,
  ViewChildren
} from "@angular/core";
import { MatIconButton } from "@angular/material/button";
import { MatError, MatFormField, MatLabel, MatSuffix } from "@angular/material/form-field";
import { MatIcon } from "@angular/material/icon";
import { MatInput } from "@angular/material/input";
import { MatOption, MatSelect } from "@angular/material/select";
import { MatTooltip } from "@angular/material/tooltip";
import { ClearButtonComponent } from "@components/shared/clear-button/clear-button.component";
import { EventConditionMultiValue, EventService } from "@services/event/event.service";
import { labeledOptions, LabeledValue } from "@utils/value-label.utils";
import { TooltipAriaLabelDirective } from "@components/shared/directives/tooltip-aria-label.directive";
import { ErrorStateDirective } from "@components/shared/directives/error-state.directive";

// These conditions keep their raw values: they are literally "True"/"False", not a yes/no or on/off.
const RAW_VALUE_CONDITIONS: readonly string[] = ["result_value", "result_status"];

@Component({
  selector: "app-event-condition-list",
  imports: [
    TooltipAriaLabelDirective,
    MatFormField,
    MatIcon,
    MatLabel,
    MatIconButton,
    MatInput,
    MatOption,
    MatSelect,
    MatTooltip,
    MatError,
    MatSuffix,
    ClearButtonComponent,
    ErrorStateDirective
  ],
  templateUrl: "./event-condition-list.component.html",
  styleUrl: "./event-condition-list.component.scss"
})
export class EventConditionListComponent {
  private static nextInstanceId = 0;
  private readonly instanceId = EventConditionListComponent.nextInstanceId++;
  protected readonly eventService = inject(EventService);
  protected readonly Object = Object;
  protected conditionLabelId(conditionName: string): string {
    return `condition-label-${this.instanceId}-${conditionName}`;
  }
  conditions = input.required<Record<string, string | string[]>>();
  action = input<string>();
  emitOnConditionValueChange = input<boolean>(false);
  inputRequired = input<boolean>(false);
  actionOnEnter = input<boolean>(false);
  inputName = input<string>("");
  focusConditionName = input<string | null>(null);
  toolTipText = input<string>("");
  /** Set after a refused save: an empty value then shows its error, also when the user has not touched it. */
  revealEmpty = input<boolean>(false);
  newConditionValue = output<{ conditionName: string; conditionValue: string | string[] }>();
  actionButtonClicked = output<{ conditionName: string; conditionValue: string | string[] }>();
  editConditions = linkedSignal(() => {
    return this.conditions();
  });
  multiValueConditions = linkedSignal(() => {
    const multiValues: Record<string, string[]> = {};
    for (const [name, value] of Object.entries(this.editConditions())) {
      const details = this.eventService.moduleConditions()[name];
      if (details.type == "multi") {
        multiValues[name] = this.getMultiValues(value);
      }
    }
    return multiValues;
  });
  showDescription: Record<string, boolean> = {};
  @ViewChildren("selectedConditionInput") selectedConditionInput!: QueryList<ElementRef | MatSelect>;
  availableConditionValues = computed<Record<string, string[]>>(() => {
    const valueMap: Record<string, string[]> = {};
    for (const [name, details] of Object.entries(this.eventService.moduleConditions())) {
      if (details.type == "multi") {
        const multiValues = (details.value ?? []) as EventConditionMultiValue[];
        valueMap[name] = multiValues.map((entry) => entry.name);
      } else if (details.value) {
        valueMap[name] = details.value as string[];
      }
    }
    return valueMap;
  });
  conditionValueOptions = computed<Record<string, LabeledValue<string>[]>>(() => {
    const optionMap: Record<string, LabeledValue<string>[]> = {};
    for (const [name, values] of Object.entries(this.availableConditionValues())) {
      optionMap[name] = RAW_VALUE_CONDITIONS.includes(name)
        ? values.map((value) => ({ value, label: value }))
        : labeledOptions(values, { preset: "predicate" });
    }
    return optionMap;
  });
  protected focusEffect = effect(() => {
    const conditionName = this.focusConditionName();
    if (conditionName) {
      this.focusInputByConditionName(conditionName);
    }
  });

  /** True while the condition has no value, a multi condition also with an empty list. */
  isConditionEmpty(conditionName: string): boolean {
    const value = this.editConditions()[conditionName];
    return Array.isArray(value) ? value.length === 0 : (value ?? "") === "";
  }

  getMultiValues(value: string | string[]): string[] {
    if (typeof value === "string") {
      return value
        .split(",")
        .map((value) => value.trim())
        .filter((value) => value.length > 0);
    } else if (Array.isArray(value)) {
      return value;
    }
    return [];
  }

  onConditionValueChange(conditionName: string, value: string | string[]) {
    this.editConditions()[conditionName] = value;
    if (this.emitOnConditionValueChange()) {
      if (Array.isArray(value)) {
        value = value.join(",");
      }
      this.newConditionValue.emit({ conditionName, conditionValue: value });
    }
  }

  clearConditionValue(conditionName: string) {
    this.editConditions.update((conditions) => ({ ...conditions, [conditionName]: "" }));
    if (this.emitOnConditionValueChange()) {
      this.newConditionValue.emit({ conditionName, conditionValue: "" });
    }
  }

  onActionButtonClicked(conditionName: string) {
    const conditionValue = this.editConditions()[conditionName];
    this.actionButtonClicked.emit({ conditionName, conditionValue });
  }

  disableShowDescription(conditionName: string) {
    this.showDescription[conditionName] = false;
  }

  enableShowDescription(conditionName: string) {
    this.showDescription[conditionName] = true;
  }

  private focusInputByConditionName(conditionName: string) {
    setTimeout(() => {
      const inputs = this.selectedConditionInput.toArray();
      // Try to find the input by name attribute or index
      for (const input of inputs) {
        if (input instanceof ElementRef) {
          if (input.nativeElement && input.nativeElement.name === `conditionInput_${conditionName}`) {
            input.nativeElement.focus();
            break;
          }
        } else if (input instanceof MatSelect) {
          // For MatSelect, try to match by a custom property if needed
          // (Assume order matches for now)
          // Optionally, add logic to match by conditionName if possible
        }
      }
    });
  }
}
