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
import { Component, signal } from "@angular/core";
import { ComponentFixture, TestBed } from "@angular/core/testing";
import { FieldTree, FormField, form, pattern, required } from "@angular/forms/signals";
import { MatFormFieldModule } from "@angular/material/form-field";
import { MatInputModule } from "@angular/material/input";
import { NotificationService } from "@services/notification/notification.service";
import { MockNotificationService } from "@testing/mock-services";
import {
  blurErrorStateMatcher,
  clearField,
  focusFirstInvalid,
  hasError,
  injectRevealInvalid,
  touchAll
} from "./form-state.utils";

@Component({
  selector: "app-reveal-host",
  imports: [FormField, MatFormFieldModule, MatInputModule],
  template: `
    <input
      id="skipped"
      aria-invalid="true"
      disabled />
    <mat-form-field>
      <input
        id="first"
        matInput
        [formField]="form.first" />
    </mat-form-field>
    <mat-form-field>
      <input
        id="second"
        matInput
        [formField]="form.second" />
    </mat-form-field>
    <mat-form-field>
      <input
        id="third"
        matInput
        [formField]="form.third" />
    </mat-form-field>
  `
})
class RevealHostComponent {
  readonly model = signal({ first: "", second: "", third: "" });
  readonly form = form(this.model, (f) => {
    required(f.first);
    required(f.second);
    required(f.third);
  });
  /** An empty required field next to a filled field that violates a pattern. */
  readonly mixedForm = form(signal({ empty: "", bad: "abc" }), (f) => {
    required(f.empty);
    pattern(f.bad, /^\d+$/);
  });
  /** Only a filled field that violates a pattern, no required error. */
  readonly invalidOnlyForm = form(signal({ bad: "abc" }), (f) => {
    pattern(f.bad, /^\d+$/);
  });
  readonly reveal = injectRevealInvalid();
  readonly revealSilent = injectRevealInvalid({ warning: false });
  readonly revealCustom = injectRevealInvalid({ warning: "Custom warning." });
}

describe("form-state.utils", () => {
  interface Model {
    text: string;
    flag: boolean;
    amount: number | null;
    tags: string[];
    params: Record<string, string>;
    nested: { inner: string };
  }

  function createForm(overrides: Partial<Model> = {}) {
    const model = signal<Model>({
      text: "",
      flag: false,
      amount: null,
      tags: [],
      params: { host: "" },
      nested: { inner: "" },
      ...overrides
    });
    const tree = TestBed.runInInjectionContext(() =>
      form(model, (f) => {
        required(f.text);
        required(f.nested.inner);
      })
    );
    return { model, tree };
  }

  describe("hasError", () => {
    it("reports the kind of a string field", () => {
      const { tree } = createForm();
      expect(hasError(tree.text, "required")).toBe(true);
      expect(hasError(tree.text, "pattern")).toBe(false);
    });

    it("clears the error once the value is valid", () => {
      const { model, tree } = createForm();
      model.update((m) => ({ ...m, text: "x" }));
      expect(hasError(tree.text, "required")).toBe(false);
    });

    it("accepts boolean, number | null, string[], Record key and nested fields", () => {
      const { tree } = createForm();
      const key = "host";
      expect(hasError(tree.flag, "required")).toBe(false);
      expect(hasError(tree.amount, "required")).toBe(false);
      expect(hasError(tree.tags, "required")).toBe(false);
      expect(hasError(tree.params[key], "required")).toBe(false);
      expect(hasError(tree.nested.inner, "required")).toBe(true);
    });

    it("accepts the form root", () => {
      const { tree } = createForm();
      expect(hasError(tree, "required")).toBe(false);
    });
  });

  describe("clearField", () => {
    it("sets each field type to its empty value and marks it dirty", () => {
      const { model, tree } = createForm({
        text: "a",
        flag: true,
        amount: 5,
        tags: ["x"],
        params: { host: "h" }
      });
      const key = "host";

      clearField(tree.text, "");
      clearField(tree.flag, false);
      clearField(tree.amount, null);
      clearField(tree.tags, []);
      clearField(tree.params[key], "");

      expect(model()).toEqual(
        expect.objectContaining({ text: "", flag: false, amount: null, tags: [], params: { host: "" } })
      );
      for (const field of [tree.text, tree.flag, tree.amount, tree.tags, tree.params[key]] as FieldTree<unknown>[]) {
        expect(field().dirty()).toBe(true);
      }
    });

    it("leaves a field dirty-free when the value is written through the model", () => {
      const { model, tree } = createForm({ text: "a" });
      model.update((m) => ({ ...m, text: "" }));
      expect(tree.text().dirty()).toBe(false);
    });
  });

  describe("touchAll", () => {
    it("touches every descendant while a root markAsTouched does not", async () => {
      const { tree } = createForm();
      tree().markAsTouched();
      expect(tree().touched()).toBe(true);
      expect(tree.text().touched()).toBe(false);

      await touchAll(tree);

      expect(tree.text().touched()).toBe(true);
      expect(tree.flag().touched()).toBe(true);
      expect(tree.nested.inner().touched()).toBe(true);
      expect(tree.params["host"]().touched()).toBe(true);
    });

    it("touches synchronously and resolves false for an invalid form", async () => {
      const { tree } = createForm();
      const result = touchAll(tree);
      expect(tree.text().touched()).toBe(true);
      expect(await result).toBe(false);
    });

    it("resolves true for a valid form", async () => {
      const { tree } = createForm({ text: "a", nested: { inner: "b" } });
      expect(await touchAll(tree)).toBe(true);
    });

    it("resolves false for a call made while a previous call on the same form is running", async () => {
      const { tree } = createForm({ text: "a", nested: { inner: "b" } });
      const first = touchAll(tree);
      const second = touchAll(tree);
      expect(await second).toBe(false);
      expect(await first).toBe(true);
    });

    it("touches a subtree only", async () => {
      const { tree } = createForm();
      await touchAll(tree.nested);
      expect(tree.nested.inner().touched()).toBe(true);
      expect(tree.text().touched()).toBe(false);
    });
  });

  describe("blurErrorStateMatcher", () => {
    const control = (invalid: boolean, touched: boolean) => ({ invalid, touched }) as never;

    it("shows the error of a touched, invalid control once the field is not focused", () => {
      const matcher = blurErrorStateMatcher(() => false);
      expect(matcher.isErrorState(control(true, true), null)).toBe(true);
    });

    it("hides the error while the field has the focus", () => {
      const focused = signal(true);
      const matcher = blurErrorStateMatcher(focused);
      expect(matcher.isErrorState(control(true, true), null)).toBe(false);
      focused.set(false);
      expect(matcher.isErrorState(control(true, true), null)).toBe(true);
    });

    it("hides the error of a valid or untouched control", () => {
      const matcher = blurErrorStateMatcher(() => false);
      expect(matcher.isErrorState(control(false, true), null)).toBe(false);
      expect(matcher.isErrorState(control(true, false), null)).toBe(false);
      expect(matcher.isErrorState(null, null)).toBe(false);
    });
  });

  describe("reveal helpers", () => {
    let fixture: ComponentFixture<RevealHostComponent>;
    let host: RevealHostComponent;
    let notification: MockNotificationService;
    const input = (id: string): HTMLInputElement => fixture.nativeElement.querySelector(`#${id}`);
    const render = async (): Promise<void> => {
      fixture.detectChanges();
      await fixture.whenStable();
      fixture.detectChanges();
    };

    beforeEach(async () => {
      await TestBed.configureTestingModule({
        imports: [RevealHostComponent],
        providers: [{ provide: NotificationService, useClass: MockNotificationService }]
      }).compileComponents();
      notification = TestBed.inject(NotificationService) as unknown as MockNotificationService;
      fixture = TestBed.createComponent(RevealHostComponent);
      host = fixture.componentInstance;
      await render();
    });

    describe("focusFirstInvalid", () => {
      it("focusFirstInvalid focuses the first invalid control in DOM order and skips valid and disabled ones", async () => {
        host.model.set({ first: "ok", second: "", third: "" });
        await touchAll(host.form);
        await render();

        expect(focusFirstInvalid(fixture.nativeElement)).toBe(true);
        expect(document.activeElement).toBe(input("second"));
      });

      it("returns false and focuses nothing when no control is invalid", async () => {
        host.model.set({ first: "a", second: "b", third: "c" });
        await touchAll(host.form);
        await render();
        input("third").blur();

        expect(focusFirstInvalid(fixture.nativeElement)).toBe(false);
        expect(document.activeElement).not.toBe(input("first"));
      });

      it("skips an invalid control inside an inert ancestor and focuses the next focusable invalid control", () => {
        const root = document.createElement("div");
        root.innerHTML =
          '<div inert><div class="mat-form-field-invalid"><input id="live-check-inert" /></div></div>' +
          '<div class="mat-form-field-invalid"><input id="live-check-visible" /></div>';
        document.body.appendChild(root);

        try {
          expect(focusFirstInvalid(root)).toBe(true);
          expect(document.activeElement?.id).toBe("live-check-visible");
        } finally {
          root.remove();
        }
      });

      it("does not skip a control in a closed expansion panel, whose content is inert only until the panel opens", () => {
        const panel = document.createElement("div");
        panel.className = "mat-expansion-panel";
        panel.innerHTML =
          '<div class="mat-expansion-panel-content-wrapper" inert>' +
          '<div class="mat-form-field-invalid"><input id="live-check-panel" /></div></div>' +
          '<div class="mat-form-field-invalid"><input id="live-check-later" /></div>';
        document.body.appendChild(panel);

        try {
          expect(focusFirstInvalid(panel)).toBe(true);
          expect(document.activeElement?.id).toBe("live-check-panel");
        } finally {
          panel.remove();
        }
      });

      it("focuses the tabbable button of an invalid button toggle group", () => {
        const root = document.createElement("div");
        root.innerHTML =
          '<mat-button-toggle-group aria-invalid="true" role="group">' +
          '<button class="mat-button-toggle-button" tabindex="-1" id="live-check-t1">x</button>' +
          '<button class="mat-button-toggle-button" tabindex="0" id="live-check-t2">y</button>' +
          "</mat-button-toggle-group>";
        document.body.appendChild(root);

        try {
          expect(focusFirstInvalid(root)).toBe(true);
          expect(document.activeElement?.id).toBe("live-check-t2");
        } finally {
          root.remove();
        }
      });

      it("focuses a field in an expansion panel that is still opening once the panel has opened", () => {
        const panel = document.createElement("div");
        panel.className = "mat-expansion-panel";
        panel.innerHTML =
          '<div class="mat-expansion-panel-content"><div class="mat-form-field-invalid"><input /></div></div>';
        document.body.appendChild(panel);
        const field = panel.querySelector("input")!;
        // A browser ignores focus() while the panel content is still inert or hidden at the start of its transition.
        let opening = true;
        const realFocus = field.focus.bind(field);
        field.focus = (options?: FocusOptions) => (opening ? undefined : realFocus(options));

        try {
          expect(focusFirstInvalid(panel)).toBe(true);
          expect(document.activeElement).not.toBe(field);

          opening = false;
          const content = panel.querySelector(".mat-expansion-panel-content")!;
          content.dispatchEvent(new Event("transitionend", { bubbles: true }));

          expect(document.activeElement).toBe(field);
        } finally {
          panel.remove();
        }
      });
    });

    describe("injectRevealInvalid", () => {
      it("injectRevealInvalid touches every target and then focuses the first invalid field", async () => {
        const callback = jest.fn();
        expect(host.form.first().touched()).toBe(false);
        expect(host.form.second().touched()).toBe(false);

        host.reveal(host.form, callback, null, undefined);
        await render();

        expect(host.form.first().touched()).toBe(true);
        expect(host.form.second().touched()).toBe(true);
        expect(host.form.third().touched()).toBe(true);
        expect(callback).toHaveBeenCalledTimes(1);
        expect(document.activeElement).toBe(input("first"));
      });

      it("names the required fields in the warning when a required field is empty", () => {
        host.reveal(host.form);

        expect(notification.warning).toHaveBeenCalledTimes(1);
        expect(notification.warning).toHaveBeenCalledWith("Please fill in all required fields.", { persistent: false });
      });

      it("names both when an empty required field comes with a filled invalid one", () => {
        host.reveal(host.mixedForm);

        expect(notification.warning).toHaveBeenCalledTimes(1);
        expect(notification.warning).toHaveBeenCalledWith(
          "Please fill in all required fields or correct invalid entries.",
          { persistent: false }
        );
      });

      it("asks to correct the entries when only a filled field is invalid", () => {
        host.reveal(host.invalidOnlyForm);

        expect(notification.warning).toHaveBeenCalledTimes(1);
        expect(notification.warning).toHaveBeenCalledWith("Please correct invalid entries.", { persistent: false });
      });

      it("shows the combined warning when the only target is a callback", () => {
        host.reveal(jest.fn());

        expect(notification.warning).toHaveBeenCalledTimes(1);
        expect(notification.warning).toHaveBeenCalledWith(
          "Please fill in all required fields or correct invalid entries.",
          { persistent: false }
        );
      });

      it("shows the combined warning when there are no targets", () => {
        host.reveal();

        expect(notification.warning).toHaveBeenCalledTimes(1);
        expect(notification.warning).toHaveBeenCalledWith(
          "Please fill in all required fields or correct invalid entries.",
          { persistent: false }
        );
      });

      it("shows the combined warning when a form with only an invalid value comes with a callback", () => {
        host.reveal(host.invalidOnlyForm, jest.fn());

        expect(notification.warning).toHaveBeenCalledTimes(1);
        expect(notification.warning).toHaveBeenCalledWith(
          "Please fill in all required fields or correct invalid entries.",
          { persistent: false }
        );
      });

      it("names the required fields when a form with a required error comes with a callback", () => {
        host.reveal(host.form, jest.fn());

        expect(notification.warning).toHaveBeenCalledTimes(1);
        expect(notification.warning).toHaveBeenCalledWith("Please fill in all required fields.", { persistent: false });
      });

      it("shows no warning when the warning is turned off", () => {
        host.revealSilent(host.form);

        expect(host.form.first().touched()).toBe(true);
        expect(notification.warning).not.toHaveBeenCalled();
      });

      it("shows a custom warning text instead of the common one", () => {
        host.revealCustom(host.form);

        expect(notification.warning).toHaveBeenCalledTimes(1);
        expect(notification.warning).toHaveBeenCalledWith("Custom warning.", { persistent: false });
      });
    });
  });
});
