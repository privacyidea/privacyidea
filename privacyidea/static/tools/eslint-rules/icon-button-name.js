// @ts-check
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

/*
 * An icon button shows only an icon, so a screen reader has no name to read for it unless the template gives one
 * (WCAG 4.1.2, 1.1.1). A matTooltip does not count: it describes the button but does not name it.
 *
 * A button counts as named when it has aria-label or aria-labelledby (static with a non-blank value, bound or [attr.]), text outside its
 * mat-icon, such as a visually-hidden span, or a mat-icon with aria-hidden="false" and an aria-label. Projected
 * content (<ng-content>) counts as named, since the template cannot know it. Text inside an element with a static
 * hidden or aria-hidden="true" attribute does not count.
 */
const { getTemplateParserServices } = require("@angular-eslint/utils");

// Floating action buttons count too: an extended fab without text shows only its icon.
const ICON_BUTTON_ATTRIBUTES = new Set([
  "mat-icon-button",
  "maticonbutton",
  "mat-mini-fab",
  "matminifab",
  "mat-fab",
  "matfab"
]);
const NAME_ATTRIBUTES = new Set(["aria-label", "aria-labelledby"]);

const attributeNames = (node) =>
  [...(node.attributes ?? []), ...(node.inputs ?? [])].map((attribute) => String(attribute.name).toLowerCase());

/** The names of the attributes that give a name: a static empty or whitespace-only value gives none. */
const nameAttributeNames = (node) => [
  ...(node.attributes ?? [])
    .filter((a) => NAME_ATTRIBUTES.has(String(a.name).toLowerCase()) && String(a.value ?? "").trim())
    .map((a) => String(a.name).toLowerCase()),
  ...(node.inputs ?? []).map((a) => String(a.name).toLowerCase()).filter((name) => NAME_ATTRIBUTES.has(name))
];

// A static hidden attribute removes the element from the accessibility tree, like aria-hidden="true". A bound
// aria-hidden can be false at runtime, so it does not hide the text here.
const isHidden = (node) =>
  (node.attributes ?? []).some((a) => (a.name === "aria-hidden" && a.value === "true") || a.name === "hidden");

/** Whether a template subtree holds content a screen reader reads as the button's name. */
const hasNameContent = (node) => {
  if (!node || typeof node !== "object") return false;
  if (typeof node.name === "string") {
    if (isHidden(node)) return false;
    // A mat-icon is hidden from screen readers unless it sets aria-hidden="false" and gets a name of its own.
    if (node.name === "mat-icon") {
      return (
        (node.attributes ?? []).some((a) => a.name === "aria-hidden" && a.value === "false") &&
        nameAttributeNames(node).length > 0
      );
    }
    if (node.name === "ng-content") return true;
  }
  // Text and BoundText nodes; an interpolation counts as text.
  if (typeof node.value === "string" && node.value.trim()) return true;
  if (node.value && typeof node.value === "object" && "ast" in node.value) return true;
  const childLists = [node.children, node.branches, node.cases, node.empty?.children].filter(Array.isArray);
  return childLists.some((list) => list.some(hasNameContent));
};

/** @type {import("eslint").Rule.RuleModule} */
const rule = {
  meta: {
    type: "problem",
    docs: {
      description:
        "[Accessibility] Icon buttons (mat-icon-button, mat-mini-fab, mat-fab) need an aria-label, aria-labelledby or " +
        "text besides their icon; a matTooltip does not name them"
    },
    schema: [],
    messages: {
      missingName:
        "Icon button without an accessible name: add aria-label (with i18n-aria-label) or visually-hidden text. " +
        "A matTooltip does not name the button."
    }
  },
  create(context) {
    const parserServices = getTemplateParserServices(/** @type {any} */ (context));
    return {
      "Element[name=/^(button|a)$/]"(node) {
        const names = attributeNames(node);
        if (!names.some((name) => ICON_BUTTON_ATTRIBUTES.has(name))) return;
        if (nameAttributeNames(node).length > 0) return;
        if ((node.children ?? []).some(hasNameContent)) return;
        context.report({
          loc: parserServices.convertNodeSourceSpanToLoc(node.startSourceSpan ?? node.sourceSpan),
          messageId: "missingName"
        });
      }
    };
  }
};

module.exports = { rules: { "icon-button-name": rule } };
