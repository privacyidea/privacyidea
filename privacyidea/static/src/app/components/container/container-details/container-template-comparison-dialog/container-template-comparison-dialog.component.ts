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
import { Component, computed, inject, signal } from "@angular/core";
import { MatIcon } from "@angular/material/icon";
import { MatProgressSpinner } from "@angular/material/progress-spinner";
import { MatTableModule } from "@angular/material/table";
import { AbstractDialogComponent } from "@components/shared/dialog/abstract-dialog/abstract-dialog.component";
import { DialogWrapperComponent } from "@components/shared/dialog/dialog-wrapper/dialog-wrapper.component";
import {
  ContainerDetailData,
  ContainerService,
  ContainerServiceInterface,
  ContainerTemplateComparisonRow
} from "@services/container/container.service";

export interface TemplateComparisonDialogData {
  container: ContainerDetailData;
}

type ComparisonOutcome = "equal" | "additional" | "missing";

export interface TokenTypeComparison {
  type: string;
  template: number;
  container: number;
}

function countByType(types: string[]): Map<string, number> {
  const counts = new Map<string, number>();
  types.forEach((type) => counts.set(type, (counts.get(type) ?? 0) + 1));
  return counts;
}

/**
 * The template defines how many tokens of each type a container should hold, not which tokens, so the result is a
 * count per token type: an additional token of a type cannot be told apart from the others of that type.
 */
@Component({
  selector: "app-container-template-comparison-dialog",
  imports: [DialogWrapperComponent, MatIcon, MatProgressSpinner, MatTableModule],
  templateUrl: "./container-template-comparison-dialog.component.html",
  styleUrl: "./container-template-comparison-dialog.component.scss"
})
export class ContainerTemplateComparisonDialogComponent extends AbstractDialogComponent<TemplateComparisonDialogData> {
  private readonly containerService: ContainerServiceInterface = inject(ContainerService);

  protected readonly templateName = this.data.container.template ?? "";
  readonly title = $localize`:@@container.comparisonWithTemplate:Comparison with Template ${this.templateName}:NAME:`;
  protected readonly columns = ["type", "template", "container", "difference"];
  // Null while the comparison is loading.
  protected readonly comparison = signal<ContainerTemplateComparisonRow | null>(null);
  // The backend only names what is missing or additional; the template's count follows from the container's.
  protected readonly tokenTypes = computed<TokenTypeComparison[]>(() => {
    const comparison = this.comparison();
    if (!comparison || comparison.error) return [];
    const inContainer = countByType(this.data.container.tokens.map((token) => token.tokentype));
    const missing = countByType(comparison.missing);
    const additional = countByType(comparison.additional);
    return [...new Set([...inContainer.keys(), ...missing.keys()])].sort().map((type) => {
      const container = inContainer.get(type) ?? 0;
      return { type, container, template: container + (missing.get(type) ?? 0) - (additional.get(type) ?? 0) };
    });
  });

  // A missing token outweighs additional ones: the container then lacks what its template defines.
  protected readonly outcome = computed<ComparisonOutcome>(() => {
    const comparison = this.comparison();
    if (comparison?.missing.length) return "missing";
    return comparison?.additional.length ? "additional" : "equal";
  });

  constructor() {
    super();
    this.containerService
      .compareContainersWithTemplates([this.data.container])
      .then(([comparison]) => this.comparison.set(comparison));
  }

  protected difference(row: TokenTypeComparison): number {
    return row.container - row.template;
  }
}
