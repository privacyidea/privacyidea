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
import { Component, provideZonelessChangeDetection, signal } from "@angular/core";
import { ComponentFixture, TestBed } from "@angular/core/testing";
import { DetailsCardComponent } from "./details-card.component";
import { axe } from "@testing/axe";

@Component({
  standalone: true,
  imports: [DetailsCardComponent],
  template: `<app-details-card title="User"><span class="projected-content">content</span></app-details-card>`
})
class HostComponent {}

@Component({
  standalone: true,
  imports: [DetailsCardComponent],
  template: `<app-details-card
    title="Information"
    [collapsible]="true">
    <ng-container ngProjectAs="[cardActions]">
      <button
        type="button"
        class="card-action">
        Edit
      </button>
    </ng-container>
    <span class="projected-content">content</span>
  </app-details-card>`
})
class CollapsibleWithActionsHostComponent {}

@Component({
  standalone: true,
  imports: [DetailsCardComponent],
  template: `<app-details-card title="Description">
      <ng-container ngProjectAs="[cardActions]">
        @if (editing()) {
          <button
            type="button"
            class="cancel"
            (click)="editing.set(false)">
            Cancel
          </button>
        } @else {
          <button
            type="button"
            class="edit"
            (click)="editing.set(true)">
            Edit
          </button>
        }
      </ng-container>
      @if (editing()) {
        <textarea aria-label="Description"></textarea>
      }
    </app-details-card>
    <button
      type="button"
      class="outside">
      Outside
    </button>`
})
class EditingHostComponent {
  readonly editing = signal(false);
}

@Component({
  standalone: true,
  imports: [DetailsCardComponent],
  template: `<app-details-card title="User">
    <ng-container ngProjectAs="[cardActions]">
      @if (assigned()) {
        <button
          type="button"
          class="unassign"
          (click)="assigned.set(false)">
          Unassign
        </button>
      }
    </ng-container>
    @if (!assigned()) {
      <button
        type="button"
        class="assign">
        Assign
      </button>
    }
  </app-details-card>`
})
class BodyActionHostComponent {
  readonly assigned = signal(true);
}

@Component({
  standalone: true,
  imports: [DetailsCardComponent],
  template: `<app-details-card title="User">
    <ng-container ngProjectAs="[cardActions]">
      @if (assigned()) {
        <button
          type="button"
          class="unassign"
          data-no-focus-restore>
          Unassign
        </button>
      }
    </ng-container>
    @if (editing()) {
      <input
        class="user-field"
        aria-label="User" />
    }
    @if (assigned()) {
      <a
        class="user-link"
        role="button"
        tabindex="0"
        >alice</a
      >
    }
  </app-details-card>`
})
class AssignHostComponent {
  readonly editing = signal(true);
  readonly assigned = signal(false);
}

@Component({
  standalone: true,
  imports: [DetailsCardComponent],
  template: `<app-details-card title="Tokens">
      <ng-container ngProjectAs="[cardActions]">
        @if (editing()) {
          <button
            type="button"
            class="cancel">
            Cancel
          </button>
        } @else {
          <button
            type="button"
            class="edit">
            Edit
          </button>
        }
      </ng-container>
      @if (row()) {
        <button
          type="button"
          class="remove">
          Remove
        </button>
      }
    </app-details-card>
    <p class="outside">Outside</p>`
})
class RemovableRowHostComponent {
  readonly editing = signal(false);
  readonly row = signal(true);
}

// jest.setup.ts replaces MutationObserver by an inert mock. This stand-in keeps the callback, so a spec delivers the
// "actions changed" notification itself, after it has changed the DOM.
class RecordingMutationObserver {
  static instances: RecordingMutationObserver[] = [];

  constructor(private readonly callback: () => void) {
    RecordingMutationObserver.instances.push(this);
  }

  observe = jest.fn();
  disconnect = jest.fn();

  takeRecords(): MutationRecord[] {
    return [];
  }

  static notifyAll(): void {
    RecordingMutationObserver.instances.forEach((observer) => observer.callback());
  }
}

describe("DetailsCardComponent", () => {
  let fixture: ComponentFixture<DetailsCardComponent>;
  let component: DetailsCardComponent;

  beforeEach(async () => {
    await TestBed.configureTestingModule({
      imports: [
        DetailsCardComponent,
        HostComponent,
        CollapsibleWithActionsHostComponent,
        EditingHostComponent,
        BodyActionHostComponent,
        AssignHostComponent
      ],
      providers: [provideZonelessChangeDetection()]
    }).compileComponents();

    fixture = TestBed.createComponent(DetailsCardComponent);
    component = fixture.componentInstance;
  });

  it("should create", () => {
    expect(component).toBeTruthy();
  });

  it("should render the title when provided", () => {
    fixture.componentRef.setInput("title", "Status");
    fixture.detectChanges();
    expect(fixture.nativeElement.querySelector(".details-card-title")?.textContent?.trim()).toBe("Status");
  });

  it("should not render a title element when no title is set", () => {
    fixture.detectChanges();
    expect(fixture.nativeElement.querySelector(".details-card-title")).toBeNull();
  });

  it("should project content and render the title (host usage)", () => {
    const hostFixture = TestBed.createComponent(HostComponent);
    hostFixture.detectChanges();
    expect(hostFixture.nativeElement.querySelector(".details-card-title")?.textContent?.trim()).toBe("User");
    expect(hostFixture.nativeElement.querySelector(".projected-content")?.textContent).toBe("content");
  });

  it("should render the collapse button inside an h2 heading", () => {
    fixture.componentRef.setInput("title", "Status");
    fixture.componentRef.setInput("collapsible", true);
    fixture.detectChanges();
    const heading: HTMLElement = fixture.nativeElement.querySelector("h2");
    const button = heading.querySelector("button");
    expect(button).not.toBeNull();
    expect(button?.getAttribute("aria-expanded")).not.toBeNull();
    expect(button?.getAttribute("aria-controls")).toBeTruthy();
    expect(button?.closest("h2")).toBe(heading);
    expect(fixture.nativeElement.querySelector("button h2, button h4")).toBeNull();
    expect(Array.from(fixture.nativeElement.querySelectorAll("h1,h2,h3,h4,h5,h6,[role=heading]"))).toEqual([heading]);
    expect(heading.textContent).toContain("Status");
  });

  it("should render a non-collapsible title as an h2 heading", () => {
    fixture.componentRef.setInput("title", "Status");
    fixture.detectChanges();
    const headings: HTMLElement[] = Array.from(
      fixture.nativeElement.querySelectorAll("h1,h2,h3,h4,h5,h6,[role=heading]")
    );
    expect(headings.map((h) => h.tagName)).toEqual(["H2"]);
    expect(headings[0].textContent?.trim()).toBe("Status");
  });

  describe("card actions", () => {
    function render(): HTMLElement {
      const hostFixture = TestBed.createComponent(CollapsibleWithActionsHostComponent);
      hostFixture.detectChanges();
      return hostFixture.nativeElement;
    }

    it("projects the actions into the header, after the title and not into the body", () => {
      const host = render();
      const action = host.querySelector(".card-action")!;

      expect(action.closest(".details-card-actions")).not.toBeNull();
      expect(action.closest(".details-card-body")).toBeNull();
      expect(host.querySelector(".details-card-header")!.lastElementChild).toBe(action.parentElement);
    });

    it("places the actions next to the collapse toggle, not inside it", () => {
      const host = render();
      const toggle = host.querySelector(".details-card-toggle")!;

      expect(toggle.querySelector(".card-action")).toBeNull();
      expect(toggle.closest("h2")?.querySelector(".card-action")).toBeNull();
      expect(toggle.closest("h2")?.nextElementSibling?.classList).toContain("details-card-actions");
    });

    it("keeps the actions available while the card is collapsed", () => {
      const host = render();

      expect(host.querySelector(".details-card-body")!.getAttribute("inert")).not.toBeNull();
      expect(host.querySelector(".card-action")!.closest("[inert]")).toBeNull();
    });

    it("passes the axe accessibility checks with actions", async () => {
      expect(await axe(render())).toHaveNoViolations();
    });
  });

  describe("focus when the header actions change", () => {
    const mockedMutationObserver = globalThis.MutationObserver;

    beforeEach(() => {
      RecordingMutationObserver.instances = [];
      globalThis.MutationObserver = RecordingMutationObserver as unknown as typeof MutationObserver;
    });

    afterEach(() => {
      globalThis.MutationObserver = mockedMutationObserver;
    });

    const settle = async (hostFixture: ComponentFixture<unknown>): Promise<void> => {
      hostFixture.detectChanges();
      await hostFixture.whenStable();
      await new Promise<void>((resolve) => setTimeout(resolve));
      RecordingMutationObserver.notifyAll();
    };

    async function render(): Promise<ComponentFixture<EditingHostComponent>> {
      const hostFixture = TestBed.createComponent(EditingHostComponent);
      await settle(hostFixture);
      return hostFixture;
    }

    it("moves the focus to the new header action when the focused field disappears", async () => {
      const hostFixture = await render();
      const host: HTMLElement = hostFixture.nativeElement;
      hostFixture.componentInstance.editing.set(true);
      await settle(hostFixture);
      host.querySelector<HTMLTextAreaElement>("textarea")!.focus();

      hostFixture.componentInstance.editing.set(false);
      await settle(hostFixture);

      expect(document.activeElement).toBe(host.querySelector("button.edit"));
    });

    it("falls back to the first button of the body when the header has no action left", async () => {
      const hostFixture = TestBed.createComponent(BodyActionHostComponent);
      await settle(hostFixture);
      const host: HTMLElement = hostFixture.nativeElement;
      host.querySelector<HTMLButtonElement>("button.unassign")!.focus();

      hostFixture.componentInstance.assigned.set(false);
      await settle(hostFixture);

      expect(document.activeElement).toBe(host.querySelector("button.assign"));
    });

    it("never moves the focus to a destructive header action, but to the next link of the body", async () => {
      const hostFixture = TestBed.createComponent(AssignHostComponent);
      await settle(hostFixture);
      const host: HTMLElement = hostFixture.nativeElement;
      host.querySelector<HTMLInputElement>("input.user-field")!.focus();

      // The form closes before the assignment is reloaded, then the user and Unassign appear.
      hostFixture.componentInstance.editing.set(false);
      await settle(hostFixture);
      hostFixture.componentInstance.assigned.set(true);
      await settle(hostFixture);

      expect(document.activeElement).toBe(host.querySelector("a.user-link"));
    });

    it("does not take the focus on the first render", async () => {
      const hostFixture = await render();
      hostFixture.componentInstance.editing.set(true);
      await settle(hostFixture);

      expect(document.activeElement).not.toBe(hostFixture.nativeElement.querySelector("button.cancel"));
    });

    it("leaves the focus where the user moved it", async () => {
      const hostFixture = await render();
      const host: HTMLElement = hostFixture.nativeElement;
      host.querySelector<HTMLButtonElement>("button.edit")!.focus();
      host.querySelector<HTMLButtonElement>("button.outside")!.focus();

      hostFixture.componentInstance.editing.set(true);
      await settle(hostFixture);

      expect(document.activeElement).toBe(host.querySelector("button.outside"));
    });

    describe("after a body element with the focus was removed", () => {
      async function removeFocusedRow(): Promise<ComponentFixture<RemovableRowHostComponent>> {
        const hostFixture = TestBed.createComponent(RemovableRowHostComponent);
        await settle(hostFixture);
        hostFixture.nativeElement.querySelector("button.remove").focus();
        hostFixture.componentInstance.row.set(false);
        await settle(hostFixture);
        return hostFixture;
      }

      it("restores the focus on the next header change", async () => {
        const hostFixture = await removeFocusedRow();

        hostFixture.componentInstance.editing.set(true);
        await settle(hostFixture);

        expect(document.activeElement).toBe(hostFixture.nativeElement.querySelector("button.cancel"));
      });

      it("does not restore it once the user has clicked outside the card", async () => {
        const hostFixture = await removeFocusedRow();
        hostFixture.nativeElement.querySelector("p.outside").dispatchEvent(new Event("pointerdown", { bubbles: true }));

        hostFixture.componentInstance.editing.set(true);
        await settle(hostFixture);

        expect(document.activeElement).toBe(document.body);
      });
    });
  });

  it("passes the axe accessibility checks", async () => {
    fixture.detectChanges();

    expect(await axe(fixture.nativeElement)).toHaveNoViolations();
  });
});
