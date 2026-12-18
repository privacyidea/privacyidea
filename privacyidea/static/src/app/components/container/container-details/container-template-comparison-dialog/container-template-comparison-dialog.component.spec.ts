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
import { provideZonelessChangeDetection } from "@angular/core";
import { ComponentFixture, TestBed } from "@angular/core/testing";
import { MAT_DIALOG_DATA, MatDialogRef } from "@angular/material/dialog";
import {
  ContainerDetailData,
  ContainerDetailToken,
  ContainerService,
  ContainerTemplateComparisonRow
} from "@services/container/container.service";
import { MockContainerService } from "@testing/mock-services/mock-container-service";
import { MockMatDialogRef } from "@testing/mock-mat-dialog-ref";
import { axe } from "@testing/axe";
import { ContainerTemplateComparisonDialogComponent } from "./container-template-comparison-dialog.component";

describe("ContainerTemplateComparisonDialogComponent", () => {
  let fixture: ComponentFixture<ContainerTemplateComparisonDialogComponent>;
  let containerService: MockContainerService;

  const tokens = (...types: string[]) => types.map((tokentype) => ({ tokentype }) as ContainerDetailToken);
  const container = (...types: string[]) =>
    ({ serial: "CONT-1", template: "tpl", tokens: tokens(...types) }) as unknown as ContainerDetailData;
  const comparison = (row: Partial<ContainerTemplateComparisonRow>): ContainerTemplateComparisonRow => ({
    additional: [],
    containerSerial: "CONT-1",
    equal: true,
    missing: [],
    templateName: "tpl",
    ...row
  });

  const open = async (
    data: ContainerDetailData,
    result: Promise<ContainerTemplateComparisonRow>,
    configure?: () => void
  ) => {
    TestBed.configureTestingModule({
      imports: [ContainerTemplateComparisonDialogComponent],
      providers: [
        provideZonelessChangeDetection(),
        { provide: MAT_DIALOG_DATA, useValue: { container: data } },
        { provide: MatDialogRef, useValue: new MockMatDialogRef() },
        { provide: ContainerService, useClass: MockContainerService }
      ]
    });
    containerService = TestBed.inject(ContainerService) as unknown as MockContainerService;
    containerService.compareContainersWithTemplates.mockReturnValue(result.then((row) => [row]));
    configure?.();
    fixture = TestBed.createComponent(ContainerTemplateComparisonDialogComponent);
    fixture.detectChanges();
    // Lets the comparison's promise settle before the result is rendered.
    await new Promise((resolve) => setTimeout(resolve));
    fixture.detectChanges();
  };
  // The text without the icon ligatures, which are only decoration.
  const visibleText = (element: Element): string => {
    const copy = element.cloneNode(true) as HTMLElement;
    copy.querySelectorAll("mat-icon").forEach((icon) => icon.remove());
    return copy.textContent!.replace(/\s+/g, " ").trim();
  };
  const text = (selector: string): string => {
    const element = fixture.nativeElement.querySelector(selector);
    return element ? visibleText(element) : "";
  };
  const rows = (): string[][] =>
    Array.from<HTMLTableRowElement>(fixture.nativeElement.querySelectorAll("tbody tr")).map((row) =>
      Array.from(row.cells).map(visibleText)
    );

  const headers = (): string[] =>
    Array.from<HTMLElement>(fixture.nativeElement.querySelectorAll("thead th")).map(visibleText);

  it("compares the container it was opened for", async () => {
    const data = container("hotp");
    await open(data, Promise.resolve(comparison({})));

    expect(containerService.compareContainersWithTemplates).toHaveBeenCalledWith([data]);
    expect(text("[mat-dialog-title]")).toContain("Comparison with Template tpl");
  });

  it("shows a loading state until the comparison arrives", async () => {
    await open(container("hotp"), new Promise(() => undefined));

    expect(fixture.nativeElement.querySelector("mat-progress-spinner")).not.toBeNull();
    expect(fixture.nativeElement.querySelector("table")).toBeNull();
  });

  it("says so when the container holds the tokens its template defines", async () => {
    await open(container("hotp", "totp"), Promise.resolve(comparison({})));

    expect(text(".comparison-summary")).toBe("The container holds the tokens its template defines.");
    expect(rows()).toEqual([
      ["hotp", "1", "1", "As in the template"],
      ["totp", "1", "1", "As in the template"]
    ]);
  });

  it("counts the tokens of the container as it was reloaded when the dialog opened", async () => {
    await open(container(), Promise.resolve(comparison({ equal: false, additional: ["totp"] })), () =>
      containerService.containerDetail.set(container("totp"))
    );

    expect(containerService.containerDetailsResource.reload).toHaveBeenCalled();
    expect(rows()).toEqual([["totp", "0", "1", "1 more than in the template"]]);
  });

  it("compares only once the container has been reloaded", async () => {
    await open(container(), Promise.resolve(comparison({})), () =>
      containerService.containerDetailsResource.isLoading.set(true)
    );
    expect(containerService.compareContainersWithTemplates).not.toHaveBeenCalled();

    const reloaded = container("hotp");
    containerService.containerDetail.set(reloaded);
    containerService.containerDetailsResource.isLoading.set(false);
    fixture.detectChanges();

    expect(containerService.compareContainersWithTemplates).toHaveBeenCalledWith([reloaded]);
  });

  it("counts per token type what is missing and what the container holds beyond the template", async () => {
    await open(
      container("hotp", "hotp", "hotp", "push"),
      Promise.resolve(comparison({ equal: false, additional: ["hotp", "hotp"], missing: ["totp"] }))
    );

    expect(text(".comparison-summary")).toBe("Tokens of the template are missing from the container.");
    expect(rows()).toEqual([
      ["hotp", "1", "3", "2 more than in the template"],
      ["push", "1", "1", "As in the template"],
      ["totp", "1", "0", "1 missing"]
    ]);
  });

  it("says so when the container holds all tokens of its template and additional ones", async () => {
    await open(container("hotp", "hotp"), Promise.resolve(comparison({ equal: false, additional: ["hotp"] })));

    expect(text(".comparison-summary")).toBe("The container holds all tokens of its template and additional ones.");
  });

  it("shows only the differences and an unknown type row when tokens are hidden from the viewer", async () => {
    const data = container("hotp");
    data.tokens.push({ serial: "HIDDEN-1" } as ContainerDetailToken);
    await open(data, Promise.resolve(comparison({ equal: false, additional: ["hotp", "hotp", "push"] })));

    expect(headers()).toEqual(["Type", "Difference"]);
    expect(rows()).toEqual([
      ["hotp", "2 more than in the template"],
      ["push", "1 more than in the template"],
      ["Unknown Type", "1 hidden token"]
    ]);
    expect(text(".comparison-hidden-note")).toBe(
      "The container holds tokens that are hidden from you, so their type is unknown. The differences include them, " +
        "the token counts are not shown."
    );
  });

  it("announces the result in the region that announced the loading", async () => {
    let finish!: (row: ContainerTemplateComparisonRow) => void;
    await open(container("hotp"), new Promise((resolve) => (finish = resolve)));
    const region: HTMLElement = fixture.nativeElement.querySelector("[role=status]");
    expect(region.querySelector("mat-progress-spinner")).not.toBeNull();

    finish(comparison({}));
    await new Promise((resolve) => setTimeout(resolve));
    fixture.detectChanges();

    expect(fixture.nativeElement.querySelector("[role=status]")).toBe(region);
    expect(visibleText(region)).toBe("The container holds the tokens its template defines.");
  });

  it("shows why the comparison failed instead of a result", async () => {
    await open(container("hotp"), Promise.resolve(comparison({ equal: null, error: "Template not found" })));

    expect(text("[role=alert]")).toBe("The comparison failed: Template not found");
    expect(fixture.nativeElement.querySelector("table")).toBeNull();
  });

  it("passes the axe accessibility checks", async () => {
    await open(container("hotp"), Promise.resolve(comparison({ equal: false, missing: ["totp"] })));

    expect(await axe(fixture.nativeElement)).toHaveNoViolations();
  });
});
