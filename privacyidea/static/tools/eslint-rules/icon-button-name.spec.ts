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
import * as templateParser from "@angular-eslint/template-parser";
// eslint-disable-next-line @typescript-eslint/no-require-imports
const plugin = require("./icon-button-name");

const ruleTester = new RuleTester({ languageOptions: { parser: templateParser } });
const missingName = [{ messageId: "missingName" }];

// RuleTester registers one Jest test per case through the global describe/it.
ruleTester.run("icon-button-name", plugin.rules["icon-button-name"], {
  valid: [
    `<button mat-icon-button aria-label="Delete" i18n-aria-label="@@common.delete">` +
      `<mat-icon>delete</mat-icon></button>`,
    `<button matIconButton [attr.aria-label]="label()"><mat-icon>delete</mat-icon></button>`,
    `<button mat-icon-button [aria-label]="label()"><mat-icon>delete</mat-icon></button>`,
    `<button mat-icon-button aria-labelledby="title"><mat-icon>delete</mat-icon></button>`,
    `<button mat-icon-button><mat-icon>delete</mat-icon><span class="cdk-visually-hidden">Delete</span></button>`,
    `<button mat-icon-button>@if (a) {<span>{{ label }}</span>}</button>`,
    `<button mat-icon-button><mat-icon aria-hidden="false" aria-label="Show PIN">visibility</mat-icon></button>`,
    `<button mat-icon-button [attr.aria-label]="label"><mat-icon>delete</mat-icon></button>`,
    `<button mat-icon-button aria-label="Delete" aria-labelledby=""><mat-icon>delete</mat-icon></button>`,
    `<button mat-icon-button><mat-icon>delete</mat-icon><span [hidden]="x">Delete</span></button>`,
    `<button mat-icon-button><mat-icon>delete</mat-icon><span [aria-hidden]="false">Delete</span></button>`,
    `<button mat-icon-button><mat-icon>delete</mat-icon><span [attr.aria-hidden]="hidden">Delete</span></button>`,
    `<button mat-icon-button><ng-content /></button>`,
    `<button mat-flat-button><mat-icon>add</mat-icon></button>`,
    `<button mat-icon-button>Close</button>`,
    `<button mat-fab extended><mat-icon>filter_alt</mat-icon>{{ option.label }}</button>`,
    `<button matFab extended><span>Log In</span><mat-icon>login</mat-icon></button>`
  ],
  invalid: [
    {
      code: `<button mat-icon-button><mat-icon>x</mat-icon><span hidden>Delete</span></button>`,
      errors: missingName
    },
    { code: `<button mat-icon-button aria-label=""><mat-icon>x</mat-icon></button>`, errors: missingName },
    { code: `<button mat-icon-button aria-label="  "><mat-icon>x</mat-icon></button>`, errors: missingName },
    { code: `<button mat-icon-button aria-labelledby=""><mat-icon>x</mat-icon></button>`, errors: missingName },
    { code: `<button mat-icon-button matTooltip="Delete"><mat-icon>delete</mat-icon></button>`, errors: missingName },
    { code: `<a mat-mini-fab routerLink="/x"><mat-icon>add</mat-icon></a>`, errors: missingName },
    { code: `<button matMiniFab><mat-icon>add</mat-icon></button>`, errors: missingName },
    { code: `<button mat-fab extended><mat-icon>expand_more</mat-icon></button>`, errors: missingName },
    { code: `<a matFab routerLink="/x"><mat-icon>add</mat-icon></a>`, errors: missingName },
    {
      code: `<button mat-icon-button>@if (a) {<mat-icon>a</mat-icon>} @else {<mat-icon>b</mat-icon>}</button>`,
      errors: missingName
    },
    {
      code: `<button mat-icon-button><mat-icon>x</mat-icon><span aria-hidden="true">X</span></button>`,
      errors: missingName
    },
    {
      code: `<button mat-icon-button><mat-icon aria-label="Show PIN">visibility</mat-icon></button>`,
      errors: missingName
    }
  ]
});
