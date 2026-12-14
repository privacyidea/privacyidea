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
import { DetailsEditRegistry } from "./details-edit-registry.service";
import { EditableField, EditableFieldOptions, injectEditableField } from "./editable-field";

let currentOptions: EditableFieldOptions;

@Component({ standalone: true, template: "" })
class HostComponent {
  readonly field = injectEditableField(currentOptions);
}

@Component({
  standalone: true,
  template: `
    <div class="mat-form-field-invalid"><input id="invalid-control" /></div>
  `
})
class InvalidControlHostComponent {
  readonly field = injectEditableField(currentOptions);
}

describe("injectEditableField", () => {
  let registry: DetailsEditRegistry;

  beforeEach(() => {
    TestBed.configureTestingModule({
      imports: [HostComponent],
      providers: [DetailsEditRegistry]
    });
    registry = TestBed.inject(DetailsEditRegistry);
  });

  function createField(options: EditableFieldOptions): {
    fixture: ComponentFixture<HostComponent>;
    field: EditableField;
  } {
    currentOptions = options;
    const fixture = TestBed.createComponent(HostComponent);
    return { fixture, field: fixture.componentInstance.field };
  }

  it("registers with the registry on creation and starts not editing", () => {
    const { field } = createField({ onCommit: async () => undefined });
    expect(field.isEditing()).toBe(false);
    expect(registry.anyEditing()).toBe(false);

    field.toggle();
    expect(field.isEditing()).toBe(true);
    expect(registry.anyEditing()).toBe(true);
  });

  it("unregisters from the registry on destroy", () => {
    const { fixture, field } = createField({ onCommit: async () => undefined });
    field.toggle();
    expect(registry.anyEditing()).toBe(true);

    fixture.destroy();
    expect(registry.anyEditing()).toBe(false);
  });

  it("runs onOpen only when entering edit mode", () => {
    const onOpen = jest.fn();
    const { field } = createField({ onOpen, onCommit: async () => undefined });

    field.toggle();
    expect(onOpen).toHaveBeenCalledTimes(1);

    field.toggle();
    expect(onOpen).toHaveBeenCalledTimes(1);
  });

  it("keeps edit mode open when onCommit returns false", async () => {
    const { field } = createField({ onCommit: async () => false });
    field.toggle();

    await field.commit();
    expect(field.isEditing()).toBe(true);
  });

  it("closes edit mode when onCommit returns void", async () => {
    const onCommit = jest.fn(async () => undefined);
    const { field } = createField({ onCommit });
    field.toggle();

    await field.commit();
    expect(onCommit).toHaveBeenCalledTimes(1);
    expect(field.isEditing()).toBe(false);
  });

  it("closes edit mode when onCommit returns true", async () => {
    const { field } = createField({ onCommit: async () => true });
    field.toggle();

    await field.commit();
    expect(field.isEditing()).toBe(false);
  });

  it("keeps edit mode open when onCommit resolves to false", async () => {
    const { field } = createField({ onCommit: () => Promise.resolve(false) });
    field.toggle();

    field.commit();
    await Promise.resolve();
    expect(field.isEditing()).toBe(true);
  });

  it("closes edit mode when onCommit resolves to void", async () => {
    const { field } = createField({ onCommit: () => Promise.resolve() });
    field.toggle();

    field.commit();
    await Promise.resolve();
    expect(field.isEditing()).toBe(false);
  });

  it("cancel always closes edit mode and calls onCancel", () => {
    const onCancel = jest.fn();
    const { field } = createField({ onCancel, onCommit: async () => undefined });
    field.toggle();

    field.cancel();
    expect(field.isEditing()).toBe(false);
    expect(onCancel).toHaveBeenCalledTimes(1);
  });

  describe("validity", () => {
    it("is valid and exposes the channel on the edit buttons element by default", () => {
      const { field } = createField({ onCommit: async () => undefined });
      expect(field.valid()).toBe(true);
      expect(field.editButtonsElement.valid?.()).toBe(true);
    });

    it("reports a field that is editing an invalid value through the registry", () => {
      const valid = signal(false);
      const { field } = createField({ valid, onCommit: async () => undefined });
      expect(registry.anyInvalid()).toBe(false);

      field.toggle();
      expect(field.editButtonsElement.valid?.()).toBe(false);
      expect(registry.anyInvalid()).toBe(true);

      valid.set(true);
      expect(registry.anyInvalid()).toBe(false);
    });

    it("refuses to commit an invalid value, keeps edit mode open and calls onInvalid", async () => {
      const onCommit = jest.fn(async () => undefined);
      const onInvalid = jest.fn();
      const { field } = createField({ valid: signal(false), onInvalid, onCommit });
      field.toggle();

      await field.commit();

      expect(onCommit).not.toHaveBeenCalled();
      expect(onInvalid).toHaveBeenCalledTimes(1);
      expect(field.isEditing()).toBe(true);
    });

    it("focuses the first invalid control after onInvalid when committing an invalid field", async () => {
      const onInvalid = jest.fn();
      currentOptions = { valid: signal(false), onInvalid, onCommit: async () => undefined };
      const fixture = TestBed.createComponent(InvalidControlHostComponent);
      fixture.detectChanges();
      fixture.componentInstance.field.toggle();

      await fixture.componentInstance.field.commit();
      fixture.detectChanges();
      await fixture.whenStable();

      expect(onInvalid).toHaveBeenCalledTimes(1);
      expect(document.activeElement).toBe(fixture.nativeElement.querySelector("#invalid-control"));
    });

    it("refuses to commit an invalid value without an onInvalid hook", async () => {
      const onCommit = jest.fn(async () => undefined);
      const { field } = createField({ valid: signal(false), onCommit });
      field.toggle();

      await field.commit();

      expect(onCommit).not.toHaveBeenCalled();
      expect(field.isEditing()).toBe(true);
    });

    it("commits once the value is valid", async () => {
      const valid = signal(false);
      const onCommit = jest.fn(async () => undefined);
      const { field } = createField({ valid, onCommit });
      field.toggle();
      valid.set(true);

      await field.commit();

      expect(onCommit).toHaveBeenCalledTimes(1);
      expect(field.isEditing()).toBe(false);
    });
  });
});
