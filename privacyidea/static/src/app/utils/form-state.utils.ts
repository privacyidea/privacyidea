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

import { afterNextRender, ElementRef, inject, Injector } from "@angular/core";
import { FieldState, FieldTree, submit } from "@angular/forms/signals";
import { ErrorStateMatcher } from "@angular/material/core";
import { NotificationService } from "@services/notification/notification.service";
import { ERR } from "./form-rules.utils";

/**
 * True when `field` currently has an error of the given kind. Works for every field type
 * (string, boolean, `number | null`, `string[]`, a key of a `Record` model).
 * A `mat-error` inside a `mat-form-field` renders only once the bound field is touched, so templates that wrap this
 * in `@if` there need no extra `touched()` check. Error text outside a `mat-form-field` (for example next to a
 * `mat-checkbox`) needs `field().touched()` in its own condition.
 */
export function hasError(field: FieldTree<unknown>, kind: string): boolean {
  return field()
    .errors()
    .some((error) => error.kind === kind);
}

/**
 * Sets the value of a field the way a bound control does: through `controlValue`, which marks the field dirty.
 * A programmatic `model.update(...)` never marks a field dirty, so clear buttons call this instead.
 * `FieldTree<T>` is a conditional type, so the state is cast to `FieldState<T>` to write a generic `T`.
 */
export function clearField<T>(field: FieldTree<T>, empty: T): void {
  (field() as FieldState<T>).controlValue.set(empty);
}

/**
 * Marks `form` and every non-disabled descendant touched, so each `mat-error` renders.
 * `markAsTouched()` on the root only touches the root. The recursive marking is internal to `submit()`, which is
 * called here with an empty action. The action runs only when the form is valid, so the result tells whether
 * the form has no blocking errors (a pending async validator does not block). Touching happens synchronously,
 * before the returned promise settles. A call made while a previous call on the same form is still running
 * returns `false`; the fields are already touched by then.
 */
export function touchAll(form: FieldTree<unknown>): Promise<boolean> {
  return submit(form, { action: async () => undefined });
}

/**
 * An error state matcher for a field the user fills by typing and picking from an autocomplete list. The field shows
 * its error once it is invalid, touched and no longer focused, so the error stays out of the way while the user types
 * and the list is open.
 */
export function blurErrorStateMatcher(focused: () => boolean): ErrorStateMatcher {
  return { isErrorState: (control) => !!control && control.invalid && control.touched && !focused() };
}

const INVALID_CONTROLS = [
  ".mat-form-field-invalid input:not([type=hidden])",
  ".mat-form-field-invalid textarea",
  ".mat-form-field-invalid mat-select",
  '[aria-invalid="true"]'
].join(", ");

const SKIPPED_ANCESTORS = "[hidden], [aria-hidden=true], [inert]:not(.mat-expansion-panel-content-wrapper)";

/**
 * Focuses the first invalid control inside `host` in DOM order and tells whether there was one. The marker is the
 * class `mat-form-field-invalid`, because `matInput` sets no `aria-invalid` on an empty required field. Disabled and
 * hidden controls are skipped, and so are inert ones, except in a closed expansion panel: Material makes its content
 * inert only until the panel opens. A button toggle group is mapped to its tabbable button.
 * `options` goes to `focus()`, for example `preventScroll` next to a scroll of its own.
 * A control in an expansion panel that is still opening cannot take the focus yet, because the panel content is
 * hidden until its transition has started. The focus is then tried again when the first transition in the panel ends.
 */
export function focusFirstInvalid(host: HTMLElement, options?: FocusOptions): boolean {
  const match = Array.from(host.querySelectorAll<HTMLElement>(INVALID_CONTROLS)).find(
    (element) => !(element as HTMLInputElement).disabled && !element.closest(SKIPPED_ANCESTORS)
  );
  // A button toggle group takes no focus itself, its tabbable button does.
  const target = match?.matches("mat-button-toggle-group")
    ? (match.querySelector<HTMLElement>('.mat-button-toggle-button[tabindex="0"]') ??
      match.querySelector<HTMLElement>(".mat-button-toggle-button"))
    : match;
  target?.focus(options);
  const focused = target?.ownerDocument.activeElement;
  if (target && focused !== target) {
    // The retry does not take the focus from a control the user has moved to in the meantime.
    const retry = () => target.ownerDocument.activeElement === focused && target.focus(options);
    target.closest(".mat-expansion-panel")?.addEventListener("transitionend", retry, { once: true });
  }
  return !!target;
}

/** A target `injectRevealInvalid` touches: a form tree, a callback for hand-bound fields, or nothing. */
export type RevealTarget = FieldTree<unknown> | (() => void) | null | undefined;

/**
 * Returns a function that touches every target and then focuses the first invalid field of the calling component.
 * A form tree is touched with `touchAll`, a callback is called for fields that are bound by hand. Whether the form
 * may go on stays the caller's decision, so blockers that are no fields stay with the form.
 * Unless `warning` is false, it also shows a warning. By default it names what the form trees report: only `required`
 * errors ask to fill in the required fields, only other errors ask to correct the entries, both kinds name both.
 * A callback hides its fields' errors, so without a `required` error in a form tree the warning names both.
 */
export function injectRevealInvalid(
  options: { warning?: string | false } = {}
): (...targets: RevealTarget[]) => void {
  const host = inject<ElementRef<HTMLElement>>(ElementRef).nativeElement;
  const injector = inject(Injector);
  const notification = inject(NotificationService);
  return (...targets) => {
    let missing = false;
    let invalid = false;
    let unknown = false;
    for (const target of targets) {
      if (!target) {
        continue;
      }
      // A form tree is a function as well. Calling it only reads its state, a callback runs once here.
      const result: unknown = target();
      if (typeof (result as FieldState<unknown> | undefined)?.markAsTouched === "function") {
        void touchAll(target as FieldTree<unknown>);
        const errors = (result as FieldState<unknown>).errorSummary();
        missing ||= errors.some((error) => error.kind === ERR.required);
        invalid ||= errors.some((error) => error.kind !== ERR.required);
      } else {
        unknown = true;
      }
    }
    if (options.warning !== false) {
      notification.warning(
        options.warning ??
          (missing && !invalid
            ? $localize`:@@common.pleaseFillAll:Please fill in all required fields.`
            : invalid && !missing && !unknown
              ? $localize`:@@common.pleaseCorrectInvalid:Please correct invalid entries.`
              : $localize`:@@common.pleaseFillAllOrCorrect:Please fill in all required fields or correct invalid entries.`),
        // The warning is feedback on this attempt only. It times out, so a later notification is not merged into it.
        { persistent: false }
      );
    }
    afterNextRender({ read: () => focusFirstInvalid(host) }, { injector });
  };
}
