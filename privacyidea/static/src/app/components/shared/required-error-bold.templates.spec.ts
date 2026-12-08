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

import { parseTemplate, TmplAstBoundText, TmplAstElement, TmplAstRecursiveVisitor, TmplAstText } from "@angular/compiler";
import { readdirSync, readFileSync } from "node:fs";
import { join, relative, resolve } from "node:path";

// A required error reads "X is required." or "X are required." with "required" in bold, so the reason of the error
// stands out in every form. This spec finds every such mat-error in the templates under src/app and fails when the
// word "required" is not inside a <strong>. Sentences that only contain "required" somewhere else are left alone.
const APP_DIR = resolve(__dirname, "../..");
const REQUIRED_SENTENCE = /\b(is|are) required\.?$/i;

interface Finding {
  file: string;
  line: number;
  text: string;
}

class RequiredErrorVisitor extends TmplAstRecursiveVisitor {
  requiredErrors = 0;
  readonly plain: { line: number; text: string }[] = [];

  override visitElement(element: TmplAstElement): void {
    if (element.name === "mat-error") {
      const text = RequiredErrorVisitor.textOf(element.children).replace(/\s+/g, " ").trim();
      if (REQUIRED_SENTENCE.test(text)) {
        this.requiredErrors++;
        if (!RequiredErrorVisitor.hasBoldRequired(element.children)) {
          this.plain.push({ line: element.sourceSpan.start.line + 1, text });
        }
      }
    }
    super.visitElement(element);
  }

  // The text of the nodes, an interpolation counts as a word.
  private static textOf(nodes: unknown[]): string {
    return nodes
      .map((node) => {
        if (node instanceof TmplAstText) {
          return node.value;
        }
        if (node instanceof TmplAstBoundText) {
          return " value ";
        }
        return RequiredErrorVisitor.textOf(RequiredErrorVisitor.childrenOf(node));
      })
      .join("");
  }

  private static hasBoldRequired(nodes: unknown[]): boolean {
    return nodes.some((node) => {
      if (node instanceof TmplAstElement && node.name === "strong") {
        return /\brequired\b/i.test(RequiredErrorVisitor.textOf(node.children));
      }
      return RequiredErrorVisitor.hasBoldRequired(RequiredErrorVisitor.childrenOf(node));
    });
  }

  // Elements, ng-template and control-flow blocks (@if branches, @for, @switch cases) hold their content
  // in one of these.
  private static childrenOf(node: unknown): unknown[] {
    const block = node as { children?: unknown[]; branches?: unknown[]; cases?: unknown[]; empty?: unknown };
    return [
      ...(block.children ?? []),
      ...(block.branches ?? []),
      ...(block.cases ?? []),
      ...(block.empty ? [block.empty] : [])
    ];
  }
}

function templateFiles(dir: string): string[] {
  return readdirSync(dir, { withFileTypes: true }).flatMap((entry) => {
    const path = join(dir, entry.name);
    if (entry.isDirectory()) {
      return templateFiles(path);
    }
    return entry.name.endsWith(".html") ? [path] : [];
  });
}

function scan(template: string, file: string): { requiredErrors: number; plain: Finding[] } {
  const visitor = new RequiredErrorVisitor();
  const parsed = parseTemplate(template, file, { preserveWhitespaces: false });
  parsed.nodes.forEach((node) => node.visit(visitor));
  return { requiredErrors: visitor.requiredErrors, plain: visitor.plain.map((hit) => ({ file, ...hit })) };
}

describe("required errors in the templates", () => {
  const templates = templateFiles(APP_DIR).map((file): [string, string] => [file, readFileSync(file, "utf8")]);

  describe("scan", () => {
    const plain = (template: string): number => scan(template, "inline.html").plain.length;

    it("reports a required error without a bold required", () => {
      expect(plain("<mat-error>Name is required.</mat-error>")).toBe(1);
      expect(plain("<mat-error>Name and type are required</mat-error>")).toBe(1);
      expect(plain("<mat-error><strong>Name</strong> is required.</mat-error>")).toBe(1);
    });

    it("accepts a required error with a bold required", () => {
      expect(plain("<mat-error>Name is <strong>required</strong>.</mat-error>")).toBe(0);
      expect(plain("<mat-error>{{ label }} are <strong>required</strong></mat-error>")).toBe(0);
    });

    it("ignores a sentence that does not end in is or are required", () => {
      expect(plain("<mat-error>At least one event type is required. A policy that counts nothing never trips.</mat-error>")).toBe(0);
      expect(plain("<mat-error>Required when the recursive search is enabled.</mat-error>")).toBe(0);
      expect(plain("<mat-hint>Name is required.</mat-hint>")).toBe(0);
    });

    it("finds a required error inside a control-flow block", () => {
      expect(plain("@if (invalid) {<mat-error>Name is required.</mat-error>}")).toBe(1);
    });
  });

  it("finds the templates", () => {
    expect(templates.length).toBeGreaterThan(100);
  });

  it("accepts the bold required errors of a template that follows the rule", () => {
    const [file, template] = templates.find(([path]) => path.endsWith("new-sms-gateway.component.html"))!;
    const result = scan(template, file);

    expect(result.requiredErrors).toBeGreaterThan(0);
    expect(result.plain).toEqual([]);
  });

  it("puts required in bold in every required error", () => {
    const plain = templates
      .flatMap(([file, template]) => scan(template, file).plain)
      .map((hit) => `${relative(APP_DIR, hit.file)}:${hit.line} "${hit.text}"`);

    expect(plain).toEqual([]);
  });
});
