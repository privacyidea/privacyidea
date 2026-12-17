// @ts-check
const eslint = require("@eslint/js");
const { defineConfig } = require("eslint/config");
const tseslint = require("typescript-eslint");
const angular = require("angular-eslint");
const stylistic = require("@stylistic/eslint-plugin");
const tooltipButtonName = require("./tools/eslint-rules/tooltip-button-name.cjs");

module.exports = defineConfig([
  {
    files: ["**/*.ts"],
    extends: [
      eslint.configs.recommended,
      tseslint.configs.recommended,
      tseslint.configs.stylistic,
      angular.configs.tsRecommended
    ],
    plugins: { "@stylistic": stylistic, local: { rules: { "tooltip-button-name": tooltipButtonName } } },
    processor: angular.processInlineTemplates,
    rules: {
      "local/tooltip-button-name": "error",
      "@angular-eslint/directive-selector": [
        "error",
        {
          type: "attribute",
          prefix: "app",
          style: "camelCase"
        }
      ],
      "@angular-eslint/component-selector": [
        "error",
        {
          type: "element",
          prefix: "app",
          style: "kebab-case"
        }
      ],
      "@typescript-eslint/no-unused-vars": [
        "error",
        {
          argsIgnorePattern: "^_+$",
          varsIgnorePattern: "^_+$",
          caughtErrorsIgnorePattern: "^_+$",
          destructuredArrayIgnorePattern: "^_+$"
        }
      ],
      "@stylistic/max-len": [
        "error",
        {
          code: 120,
          ignoreUrls: true,
          // $localize texts must stay one literal for extraction;
          // Prettier keeps single-name imports on one line however long
          ignorePattern: "\\$localize`|^import \\{ [\\w$]+ \\} from "
        }
      ]
    }
  },
  {
    files: ["**/*.html"],
    extends: [angular.configs.templateRecommended, angular.configs.templateAccessibility],
    rules: {}
  }
]);
