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

import { RuleTester } from "eslint";
import { join } from "node:path";

// eslint-disable-next-line @typescript-eslint/no-require-imports
const rule = require("./tooltip-button-name.cjs");
// eslint-disable-next-line @typescript-eslint/no-require-imports
const parser = require("typescript-eslint").parser;

const FIXTURES = join(__dirname, "fixtures");
const fixture = (name: string) => join(FIXTURES, name);
const inline = (html: string, imports = "") =>
  `@Component({ selector: "app-x", template: \`${html}\`${imports} }) export class X {}`;
const withDirective = ", imports: [MatIcon, TooltipAriaLabelDirective]";
const unnamed = (element: string, line: number, file = "inline template") => ({
  messageId: "unnamed",
  data: { element, file, line: String(line) }
});

const tester = new RuleTester({ languageOptions: { parser, ecmaVersion: 2022, sourceType: "module" } });

tester.run("tooltip-button-name", rule, {
  valid: [
    inline('<button matTooltip="Add" aria-label="Add item"><mat-icon>add</mat-icon></button>'),
    inline('<button matTooltip="Add" [attr.aria-label]="label"><mat-icon>add</mat-icon></button>'),
    inline('<button matTooltip="Add" [ariaLabel]="label"><mat-icon>add</mat-icon></button>'),
    inline('<button matTooltip="Add" aria-labelledby="x"><mat-icon>add</mat-icon></button>'),
    inline('<button matTooltip="Add"><mat-icon>add</mat-icon> Add</button>'),
    inline('<button matTooltip="Add"><span>{{ label }}</span></button>'),
    inline('<button matTooltip="Add">@if (show) {<span>Add</span>}</button>'),
    inline('<span matTooltip="Add"><mat-icon>add</mat-icon></span>'),
    inline("<button><mat-icon>add</mat-icon></button>"),
    // The directive names the element, so an icon-only button is fine.
    inline('<button matTooltip="Add"><mat-icon>add</mat-icon></button>', withDirective),
    { code: "export class Plain {}", filename: fixture("plain.ts") },
    // templateUrl whose file is missing: nothing to check, no crash.
    { code: `@Component({ templateUrl: "./missing.html" }) export class X {}`, filename: fixture("x.component.ts") },
    { code: `@Component({ templateUrl: "./named.html" }) export class X {}`, filename: fixture("x.component.ts") },
    {
      code: `@Component({ templateUrl: "./shared.html", imports: [TooltipAriaLabelDirective] }) export class A {}`,
      filename: fixture("a.component.ts")
    }
  ],
  invalid: [
    {
      code: inline('<button matTooltip="Add"><mat-icon>add</mat-icon></button>'),
      errors: [unnamed("button", 1)]
    },
    {
      code: inline('<a [matTooltip]="tip" href="/x"><mat-icon aria-hidden="true">add</mat-icon></a>'),
      errors: [unnamed("a", 1)]
    },
    {
      // the text of an aria-hidden element gives no accessible name
      code: inline('<button matTooltip="Add"><span aria-hidden="true">add</span></button>'),
      errors: [unnamed("button", 1)]
    },
    {
      // template given as a plain string literal instead of a template literal
      code:
        '@Component({ selector: "app-x", template: \'<button matTooltip="Add"><mat-icon>add</mat-icon></button>\' }) ' +
        "export class X {}",
      errors: [unnamed("button", 1)]
    },
    {
      code: inline('<div>\n<button matTooltip="a"><mat-icon>a</mat-icon></button>\n<a matTooltip="b"></a>\n</div>'),
      errors: [unnamed("button", 2), unnamed("a", 3)]
    },
    {
      code: inline('@if (show) {<button matTooltip="Add"><mat-icon>add</mat-icon></button>}'),
      errors: [unnamed("button", 1)]
    },
    {
      code: inline(
        '@switch (x) {@case (1) {<button matTooltip="A"><mat-icon>a</mat-icon></button>}' +
          '@default {<a matTooltip="B"></a>}}'
      ),
      errors: [unnamed("button", 1), unnamed("a", 1)]
    },
    {
      code: inline(
        '@for (i of items; track i) {<span>{{ i }}</span>} @empty {<button matTooltip="A"><mat-icon>a</mat-icon></button>}'
      ),
      errors: [unnamed("button", 1)]
    },
    {
      code: inline('<ng-template><button matTooltip="A"><mat-icon>a</mat-icon></button></ng-template>'),
      errors: [unnamed("button", 1)]
    },
    {
      code: `@Component({ templateUrl: "./icon-only.html" }) export class X {}`,
      filename: fixture("x.component.ts"),
      errors: [unnamed("button", 2, "icon-only.html")]
    },
    // Two components share one template: only the one without the directive is reported.
    {
      code: `@Component({ templateUrl: "./shared.html", imports: [] }) export class B {}`,
      filename: fixture("b.component.ts"),
      errors: [unnamed("button", 1, "shared.html")]
    }
  ]
});
