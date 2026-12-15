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

// An icon-only button or link with a matTooltip has no accessible name unless the component imports
// TooltipAriaLabelDirective, which copies the tooltip into aria-label. A missing import changes nothing at build
// time, so this rule reads each component's template and fails when such an element is not named another way
// (aria-label, aria-labelledby or visible text) and the directive is not imported.
const { existsSync, readFileSync } = require("node:fs");
const { dirname, basename, resolve } = require("node:path");
const { parseForESLint } = require("@angular-eslint/template-parser");

const DIRECTIVE = "TooltipAriaLabelDirective";
const NAMING = ["aria-label", "aria-labelledby", "ariaLabel", "ariaLabelledby"];

const hasTooltip = (element) =>
  element.attributes.some((attribute) => attribute.name === "matTooltip") ||
  element.inputs.some((input) => input.name === "matTooltip");

// Text of the element itself, ignoring subtrees hidden from assistive technology (an icon's ligature).
// Control-flow blocks and ng-template are walked through their visitor keys.
const hasVisibleText = (node, visitorKeys) => {
  if (node.type === "Text") {
    return node.value.trim().length > 0;
  }
  if (node.type === "BoundText") {
    return true;
  }
  if (node.type === "Element") {
    const hidden = node.attributes.some((attribute) => attribute.name === "aria-hidden" && attribute.value === "true");
    if (hidden || node.name === "mat-icon") {
      return false;
    }
  }
  return childNodes(node, visitorKeys).some((child) => hasVisibleText(child, visitorKeys));
};

const hasOwnName = (element, visitorKeys) =>
  element.attributes.some((attribute) => NAMING.includes(attribute.name)) ||
  element.inputs.some((input) => NAMING.includes(input.name)) ||
  element.children.some((child) => hasVisibleText(child, visitorKeys));

// Nested template nodes only: the visitor keys of Element also list inputs and attributes, which are no content.
const childNodes = (node, visitorKeys) =>
  (visitorKeys[node.type] ?? [])
    .filter((key) => !["inputs", "outputs", "attributes", "templateAttrs", "expression"].includes(key))
    .flatMap((key) => [node[key]].flat())
    .filter((child) => child && typeof child.type === "string");

const collectUnnamed = (nodes, visitorKeys, found = []) => {
  for (const node of nodes) {
    if (node.type === "Element" && (node.name === "button" || node.name === "a") && hasTooltip(node)) {
      if (!hasOwnName(node, visitorKeys)) {
        found.push({ element: node.name, line: node.sourceSpan.start.line + 1 });
      }
    }
    collectUnnamed(childNodes(node, visitorKeys), visitorKeys, found);
  }
  return found;
};

const propertyOf = (object, name) =>
  object.properties.find((property) => property.key && (property.key.name ?? property.key.value) === name);

const importsDirective = (decorator) => {
  const imports = propertyOf(decorator, "imports");
  return (
    imports?.value.type === "ArrayExpression" &&
    imports.value.elements.some((element) => element?.type === "Identifier" && element.name === DIRECTIVE)
  );
};

// The template text and the name shown in the message, or undefined when there is nothing to check.
const readTemplate = (decorator, filename) => {
  const templateUrl = propertyOf(decorator, "templateUrl")?.value;
  if (templateUrl?.type === "Literal" && typeof templateUrl.value === "string") {
    const file = resolve(dirname(filename), templateUrl.value);
    return existsSync(file) ? { text: readFileSync(file, "utf8"), file, name: basename(file) } : undefined;
  }
  const template = propertyOf(decorator, "template")?.value;
  if (template?.type === "Literal" && typeof template.value === "string") {
    return { text: template.value, file: filename, name: "inline template" };
  }
  if (template?.type === "TemplateLiteral" && template.expressions.length === 0) {
    return { text: template.quasis[0].value.cooked, file: filename, name: "inline template" };
  }
  return undefined;
};

module.exports = {
  meta: {
    type: "problem",
    schema: [],
    messages: {
      unnamed:
        "<{{element}} matTooltip> at {{file}}:{{line}} has no accessible name: import " +
        `${DIRECTIVE} or give it aria-label`
    }
  },
  create(context) {
    return {
      Decorator(node) {
        const call = node.expression;
        if (call.type !== "CallExpression" || call.callee.name !== "Component") {
          return;
        }
        const decorator = call.arguments[0];
        if (decorator?.type !== "ObjectExpression" || importsDirective(decorator)) {
          return;
        }
        const template = readTemplate(decorator, context.filename);
        if (!template) {
          return;
        }
        const { ast, visitorKeys } = parseForESLint(template.text, { filePath: template.file });
        for (const { element, line } of collectUnnamed(ast.templateNodes, visitorKeys)) {
          context.report({ node, messageId: "unnamed", data: { element, file: template.name, line: String(line) } });
        }
      }
    };
  }
};
