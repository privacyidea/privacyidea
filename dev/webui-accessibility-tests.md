# WebUI accessibility

## Rules for templates

The WebUI aims at WCAG 2.2 Level A. These rules cover the mistakes that come up most often in the templates.

**Name every control; a tooltip is not a name.** A button that shows only an icon (`mat-icon-button`,
`mat-mini-fab`, a `mat-fab` without text) needs an `aria-label`. `matTooltip` only describes the button
(`aria-describedby`); a screen reader still announces it as "button" without a name. Give the button the tooltip text
as its `aria-label`, with the same i18n id:

```html
<button
  (click)="deleteToken(serial)"
  aria-label="Delete Token"
  i18n-aria-label="@@common.deleteToken"
  mat-icon-button
  matTooltip="Delete Token"
  i18n-matTooltip="@@common.deleteToken">
  <mat-icon>delete</mat-icon>
</button>
```

If the tooltip is bound (`[matTooltip]="tooltip()"`), bind the label as well (`[attr.aria-label]="tooltip()"`). The
ESLint rule `pi-a11y/icon-button-name` (`privacyidea/static/tools/eslint-rules/icon-button-name.js`) reports icon
buttons without a name. Visually-hidden text in the button names it as well.

**Don't override visible text.** A control with visible text is named by that text. An `aria-label` replaces it, so
speech-input users who say what they see no longer hit the control (WCAG 2.5.3), and the label easily drifts from the
text. Leave `aria-label` off buttons, links and table cells that have text. If the text alone is not enough, put the
context into the name and keep the visible text at its start: `aria-label="Token OATH0001B2C3"`, not
`aria-label="Link"`.

**Translate every name.** A static `aria-label` needs `i18n-aria-label`. Angular cannot extract a bound expression, so
a label that changes with the state comes from `$localize` in the component.

**Use Material components, not hand-rolled ones.** `mat-button`, `mat-menu`, `mat-tab`, `matSort` with
`mat-sort-header`, `mat-checkbox` and `mat-slide-toggle` bring their role, keyboard handling and state (`aria-sort`,
`aria-expanded`, `aria-checked`). A `div` with a `(click)` has none of these. Navigate with `routerLink` or a
`<button>`, never with `<a href="#">`.

**Colour is not the only cue.** A state shown by colour (the active page, an error, a link in running text) needs a
second cue: a bar, an icon, text or an underline.

## Accessibility checks in the component tests

The WebUI component tests (Jest) can run [axe-core](https://github.com/dequelabs/axe-core) on a rendered component. axe
checks the names, roles and ARIA attributes of the elements against the WCAG 2.2 Level A and AA rules. A check fails the
test if it finds a violation.

The checks run with `npm test` in `privacyidea/static`, like every other component test. They need no browser and no
backend.

### Adding a check

```ts
import { axe } from "@testing/axe";

it("passes the axe accessibility checks", async () => {
  fixture.detectChanges();

  expect(await axe(fixture.nativeElement)).toHaveNoViolations();
});
```

Add a check:

- to every new component with interactive elements (buttons, links, form fields, toggles)
- when a change adds or removes names, roles or ARIA attributes

One check per component is enough. Add another one only for a state that renders different controls, for example a table
with an expanded row, or a view for admins and one for users.

Material overlays (dialogs, menus, tooltips) are not rendered inside the component, but in the overlay container at the
end of the document. To check an open dialog or menu, pass that container to `axe`, not `fixture.nativeElement`.

The helper is `src/testing/axe.ts`. It registers nothing globally; the `toHaveNoViolations` matcher is registered in
`src/jest.setup.ts`.

### How it works

1. The test renders the component into the jsdom document, with mocked services and test data.
2. `axe(element)` runs axe-core on that element and its children. For each element, axe determines what assistive
   technology would get: the role (button, link, textbox, ...), the accessible name (from `aria-labelledby`,
   `aria-label`, `<label>`, the text content, `alt`, ...) and the ARIA attributes.
3. axe compares this with its rules. `toHaveNoViolations()` fails if a rule is violated. The message names the rule, the
   element and what is missing.

The helper runs the rules tagged as WCAG 2.0, 2.1 and 2.2, Level A and AA, about 60 on a component. axe does not run its
experimental rules this way.

### What it finds

Examples:

| Rule | Finds |
|---|---|
| `button-name`, `link-name`, `aria-command-name` | a button or link without a name, e.g. an unlabelled icon button |
| `label` | a form field without a label, e.g. a field with only a placeholder |
| `aria-allowed-attr`, `aria-prohibited-attr` | an ARIA attribute the role forbids, e.g. `aria-label` on a plain `div` |
| `aria-valid-attr-value` | `aria-labelledby`, `aria-describedby` or `aria-controls` with an id that does not exist |
| `nested-interactive` | an interactive element inside another one, e.g. a button inside an expansion panel header |
| `aria-required-children`, `aria-required-parent` | wrong structure, e.g. a `role="row"` outside a table |
| `aria-hidden-focus` | a focusable element inside `aria-hidden="true"` |
| `image-alt` | an image without `alt` |

### What it does not find

- **Behaviour.** axe does not press keys or move the focus. Whether Space triggers a toggle, whether the focus stays
  after a reload, or in which order Tab moves, needs a normal test assertion or a browser test.
- **Layout.** jsdom does not lay out the page. Colour contrast, a visible focus ring, zoom and reflow, and sticky
  headers covering the focus are not checked. The colour rules are turned off for this reason. `target-size` runs, but
  cannot measure anything without a layout.
- **Label in Name.** The rule for WCAG 2.5.3, `label-content-name-mismatch` (an `aria-label` that does not contain the
  visible text), is experimental in axe and does not run. Turned on, it still cannot decide in jsdom which text is
  visible, so it never reports a violation. Check it in the review.
- **The page around the component.** Landmarks and the heading order of a page are not checked. axe tags these rules as
  best practice, not as WCAG, so the helper does not run them.
- **States the test does not render.** A dialog that never opens in the test is not checked.
- **What a screen reader really says.** A passing check means that axe found no errors, not that the component is
  accessible.

These parts need a real browser. They are to be covered by Playwright tests on the real pages, which are not part of
the WebUI tests yet. Until then, only a manual keyboard and screen-reader test covers them.

### Pitfalls

- **Empty mocks.** If a mocked service returns no text, a component can look unnamed to axe, e.g. a state toggle whose
  text comes from a mocked `TableUtilsService`. Give the mock a realistic value in the test
  (`mockReturnValue("Active")`); don't turn off the rule.
- **Timeout.** axe can take more than a second on a large form, and two to three times longer when all Jest workers
  are busy, which can exceed the default timeout of 5 seconds. If the check takes more than half a second when the
  spec runs alone, pass `AXE_TIMEOUT` from the helper as the third argument of its `it`.
- **Fake timers.** axe needs real timers. A test that calls `jest.useFakeTimers()` must switch back with
  `jest.useRealTimers()` (e.g. in `afterEach`). Otherwise the axe check in a later test of the same file hangs until the
  test timeout.

### Known violations

If a component has a violation that is not fixed yet, turn off only that one rule for this check, and say why and which
issue fixes it:

```ts
// Buttons inside the panel header; fixed by #1234.
expect(await axe(element, { rules: { "nested-interactive": { enabled: false } } })).toHaveNoViolations();
```

Turn the rule on again in the change that fixes it.
