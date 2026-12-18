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
import { Component, computed, effect, inject, signal, untracked } from "@angular/core";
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

// A token type with its difference to the template (container minus template), and its counts when every token's
// type is known; or the tokens the viewer may not see, whose type only the server knows.
export type TokenTypeComparison =
  | { kind: "type"; type: string; difference: number; template?: number; container?: number }
  | { kind: "hidden"; count: number };

function countByType(types: string[]): Map<string, number> {
  const counts = new Map<string, number>();
  types.forEach((type) => counts.set(type, (counts.get(type) ?? 0) + 1));
  return counts;
}

/**
 * The container does not record which of its tokens were enrolled from the template, so the comparison can only count
 * the tokens of each token type: an additional token of a type cannot be told apart from the others of that type.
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
  // Null while the comparison is loading.
  protected readonly comparison = signal<ContainerTemplateComparisonRow | null>(null);
  // The container as it was reloaded when the dialog opened, so its counts match the differences the server compares.
  private readonly comparedContainer = signal<ContainerDetailData>(this.data.container);
  private comparisonStarted = false;
  // Tokens the viewer may not see come without a type. The server still compares them by their real type, so the
  // differences stay exact, but counts per type cannot be derived from the visible tokens.
  protected readonly hiddenTokenCount = computed(
    () => this.comparedContainer().tokens.filter((token) => !token.tokentype).length
  );
  protected readonly columns = computed(() =>
    this.hiddenTokenCount() ? ["type", "difference"] : ["type", "template", "container", "difference"]
  );
  // The backend only names what is missing or additional; the template's count follows from the container's.
  protected readonly tokenTypes = computed<TokenTypeComparison[]>(() => {
    const comparison = this.comparison();
    if (!comparison || comparison.error) return [];
    const hiddenTokenCount = this.hiddenTokenCount();
    const visibleTypes = this.comparedContainer()
      .tokens.map((token) => token.tokentype)
      .filter((type) => !!type);
    const inContainer = countByType(visibleTypes);
    const missing = countByType(comparison.missing);
    const additional = countByType(comparison.additional);
    const types = [...new Set([...inContainer.keys(), ...missing.keys(), ...additional.keys()])].sort();
    const rows: TokenTypeComparison[] = types.map((type) => {
      const difference = (additional.get(type) ?? 0) - (missing.get(type) ?? 0);
      if (hiddenTokenCount) return { kind: "type", type, difference };
      const container = inContainer.get(type) ?? 0;
      return { kind: "type", type, difference, container, template: container - difference };
    });
    if (hiddenTokenCount) rows.push({ kind: "hidden", count: hiddenTokenCount });
    return rows;
  });

  // A missing token outweighs additional ones: the container then lacks what its template defines.
  protected readonly outcome = computed<ComparisonOutcome>(() => {
    const comparison = this.comparison();
    if (comparison?.missing.length) return "missing";
    return comparison?.additional.length ? "additional" : "equal";
  });

  // The page may show the container as it was some time ago. It is loaded again first and then compared, so the counts
  // and the differences describe the same tokens, apart from a change in the moment between the two requests.
  constructor() {
    super();
    const details = this.containerService.containerDetailsResource;
    details.reload();
    effect(() => {
      if (this.comparisonStarted || details.isLoading()) return;
      this.comparisonStarted = true;
      const reloaded = untracked(() => this.containerService.containerDetail());
      const container = reloaded?.serial === this.data.container.serial ? reloaded : this.data.container;
      this.comparedContainer.set(container);
      this.containerService
        .compareContainersWithTemplates([container])
        .then(([comparison]) => this.comparison.set(comparison));
    });
  }
}
