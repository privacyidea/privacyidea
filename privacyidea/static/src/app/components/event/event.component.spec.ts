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

import { ComponentFixture, TestBed } from "@angular/core/testing";

import { provideHttpClient } from "@angular/common/http";
import { Sort } from "@angular/material/sort";
import { provideRouter, Router } from "@angular/router";
import { ROUTE_PATHS } from "@app/route_paths";
import { AuthService } from "@services/auth/auth.service";
import { DialogService } from "@services/dialog/dialog.service";
import { EventHandler, EventService } from "@services/event/event.service";
import { NotificationService } from "@services/notification/notification.service";
import { TableUtilsService } from "@services/table-utils/table-utils.service";
import { MockDialogService, MockNotificationService, MockTableUtilsService } from "@testing/mock-services";
import { MockAuthService } from "@testing/mock-services/mock-auth-service";
import { MockEventService } from "@testing/mock-services/mock-event-service";
import { expectsTableStateGating } from "@testing/table-state-gating";
import { of } from "rxjs";
import { EventComponent } from "./event.component";
import { setRights, toolbarAction } from "@testing/toolbar-actions";
import { axe } from "@testing/axe";
import { expectsFocusAfterRowRemoval, rowButtonWithIcon } from "@testing/focus-after-row-removal";

describe("EventComponent", () => {
  let component: EventComponent;
  let fixture: ComponentFixture<EventComponent>;
  let mockEventService: MockEventService;

  beforeEach(async () => {
    await TestBed.configureTestingModule({
      imports: [EventComponent],
      providers: [
        { provide: AuthService, useClass: MockAuthService },
        provideHttpClient(),
        provideRouter([]),
        { provide: EventService, useClass: MockEventService },
        { provide: TableUtilsService, useClass: MockTableUtilsService },
        { provide: NotificationService, useClass: MockNotificationService },
        { provide: DialogService, useClass: MockDialogService }
      ]
    }).compileComponents();

    fixture = TestBed.createComponent(EventComponent);
    component = fixture.componentInstance;
    mockEventService = TestBed.inject(EventService) as unknown as MockEventService;
    fixture.detectChanges();
  });

  it("gates the table on its read right, row count and filter", () => {
    expectsTableStateGating({
      state: component.tableState,
      right: "eventhandling_read"
    });
  });

  it("should create", () => {
    expect(component).toBeTruthy();
  });

  it("should format conditions as string", () => {
    expect(component.formatConditions({ foo: "bar", baz: 42 })).toBe("foo: bar, baz: 42");
    expect(component.formatConditions({})).toBe("");
    expect(component.formatConditions(null)).toBe("");
    expect(component.formatConditions(undefined)).toBe("");
    expect(component.formatConditions("not-an-object")).toBe("");
  });

  it("should return event array if input is array, else empty array", () => {
    expect(component.getEventArray(["a", "b"])).toEqual(["a", "b"]);
    expect(component.getEventArray("not-an-array")).toEqual([]);
    expect(component.getEventArray(null)).toEqual([]);
    expect(component.getEventArray(undefined)).toEqual([]);
  });

  it("should toggle detailedView", () => {
    const initial = component.detailedView();
    component.toggleDetailedView();
    expect(component.detailedView()).toBe(!initial);
    component.toggleDetailedView();
    expect(component.detailedView()).toBe(initial);
  });

  it("should clear filter and call onFilterInput", () => {
    const spy = jest.spyOn(component, "onFilterInput");
    component.filterString.set("something");
    component.onClearFilter();
    expect(component.filterString()).toBe("");
    expect(spy).toHaveBeenCalledWith("");
  });

  it("should set filterString and update eventHandlerDataSource filter", () => {
    const ds = component.eventHandlerDataSource();
    component.onFilterInput("test");
    expect(component.filterString()).toBe("test");
    expect(ds.filter).toBe("test");
  });

  it("filterByEvent matches the clicked event in full and highlights it without the prefix", () => {
    const ds = component.eventHandlerDataSource();
    const handler = {
      name: "handler",
      event: ["token_init_done"],
      handlermodule: "",
      position: "",
      action: "",
      conditions: {},
      options: {}
    } as unknown as EventHandler;

    component.filterByEvent("token_init");

    expect(ds.filter).toBe("=token_init");
    expect(ds.filterPredicate(handler, ds.filter)).toBe(false);
    expect(ds.filterPredicate({ ...handler, event: ["token_init"] }, ds.filter)).toBe(true);
    expect(component.highlightTerm()).toBe("token_init");
  });

  it("links each event handler name to its details page", () => {
    const handler = {
      id: 1,
      name: "foo",
      event: [],
      handlermodule: "",
      position: "",
      action: "",
      conditions: {},
      options: {},
      active: true,
      ordering: 1,
      abort_on_error: false
    };
    mockEventService.eventHandlers.set([handler]);
    setRights(fixture, ["eventhandling_read", "eventhandling_write"]);

    const link = Array.from<HTMLAnchorElement>(fixture.nativeElement.querySelectorAll("td a[href]")).find(
      (anchor) => anchor.textContent?.trim() === handler.name
    );
    expect(link?.getAttribute("href")).toBe(ROUTE_PATHS.EVENTS_DETAILS + handler.id);
  });

  it("should navigate to create new event handler route", () => {
    const router = TestBed.inject(Router);
    const spy = jest.spyOn(router, "navigateByUrl").mockResolvedValue(true);
    component.onCreateNewEventHandler();
    expect(spy).toHaveBeenCalled();
  });

  it("should call eventService.deleteWithConfirmDialog on delete", () => {
    const spy = jest.spyOn(component["eventService"], "deleteWithConfirmDialog");
    const handler: EventHandler = {
      id: null,
      name: "foo",
      event: [],
      handlermodule: "",
      position: "",
      action: "",
      conditions: {},
      options: {},
      active: true,
      ordering: 1,
      abort_on_error: false
    };
    component.onDeleteEventHandler(handler);
    expect(spy).toHaveBeenCalled();
  });

  it("should filter eventHandlerDataSource by name", () => {
    const ds = component.eventHandlerDataSource();
    const handler: EventHandler = {
      id: null,
      name: "SpecialName",
      handlermodule: "mod",
      position: "pos",
      action: "act",
      options: {},
      event: [],
      conditions: {},
      active: true,
      ordering: 1,
      abort_on_error: false
    };
    expect(ds.filterPredicate(handler, "specialname")).toBe(true);
    expect(ds.filterPredicate(handler, "notfound")).toBe(false);
  });

  it("should filter eventHandlerDataSource by handlermodule", () => {
    const ds = component.eventHandlerDataSource();
    const handler: EventHandler = {
      id: null,
      name: "n",
      handlermodule: "ModuleX",
      position: "p",
      action: "a",
      options: {},
      event: [],
      conditions: {},
      active: true,
      ordering: 1,
      abort_on_error: false
    };
    expect(ds.filterPredicate(handler, "modulex")).toBe(true);
    expect(ds.filterPredicate(handler, "notfound")).toBe(false);
  });

  it("should filter eventHandlerDataSource by position", () => {
    const ds = component.eventHandlerDataSource();
    const handler: EventHandler = {
      id: null,
      name: "n",
      handlermodule: "m",
      position: "PosY",
      action: "a",
      options: {},
      event: [],
      conditions: {},
      active: true,
      ordering: 1,
      abort_on_error: false
    };
    expect(ds.filterPredicate(handler, "posy")).toBe(true);
    expect(ds.filterPredicate(handler, "notfound")).toBe(false);
  });

  it("should filter eventHandlerDataSource by action", () => {
    const ds = component.eventHandlerDataSource();
    const handler: EventHandler = {
      id: null,
      name: "n",
      handlermodule: "m",
      position: "p",
      action: "ActionZ",
      options: {},
      event: [],
      conditions: {},
      active: true,
      ordering: 1,
      abort_on_error: false
    };
    expect(ds.filterPredicate(handler, "actionz")).toBe(true);
    expect(ds.filterPredicate(handler, "notfound")).toBe(false);
  });

  it("should filter eventHandlerDataSource by options", () => {
    const ds = component.eventHandlerDataSource();
    const handler: EventHandler = {
      id: null,
      name: "n",
      handlermodule: "m",
      position: "p",
      action: "a",
      options: { foo: "BarOpt" },
      event: [],
      conditions: {},
      active: true,
      ordering: 1,
      abort_on_error: false
    };
    expect(ds.filterPredicate(handler, "foo: baropt")).toBe(true);
    expect(ds.filterPredicate(handler, "foo")).toBe(true);
    expect(ds.filterPredicate(handler, "baropt")).toBe(true);
    expect(ds.filterPredicate(handler, "notfound")).toBe(false);
  });

  it("should filter eventHandlerDataSource by events", () => {
    const ds = component.eventHandlerDataSource();
    const handler: EventHandler = {
      id: null,
      name: "n",
      handlermodule: "m",
      position: "p",
      action: "a",
      options: {},
      event: ["EventA"],
      conditions: {},
      active: true,
      ordering: 1,
      abort_on_error: false
    };
    expect(ds.filterPredicate(handler, "eventa")).toBe(true);
    expect(ds.filterPredicate(handler, "notfound")).toBe(false);
  });

  it("should filter eventHandlerDataSource by conditions", () => {
    const ds = component.eventHandlerDataSource();
    const handler: EventHandler = {
      id: null,
      name: "n",
      handlermodule: "m",
      position: "p",
      action: "a",
      options: {},
      event: [],
      conditions: { cond: "CondVal" },
      active: true,
      ordering: 1,
      abort_on_error: false
    };
    expect(ds.filterPredicate(handler, "cond: condval")).toBe(true);
    expect(ds.filterPredicate(handler, "cond")).toBe(true);
    expect(ds.filterPredicate(handler, "condval")).toBe(true);
    expect(ds.filterPredicate(handler, "notfound")).toBe(false);
  });

  it("should return true for empty filter in filterPredicate", () => {
    const ds = component.eventHandlerDataSource();
    const handler: EventHandler = {
      id: null,
      name: "n",
      handlermodule: "m",
      position: "p",
      action: "a",
      options: {},
      event: [],
      conditions: {},
      active: true,
      ordering: 1,
      abort_on_error: false
    };
    expect(ds.filterPredicate(handler, "")).toBe(true);
    expect(ds.filterPredicate(handler, "   ")).toBe(true);
  });

  it("should update totalLength when eventHandlers changes", () => {
    // Simulate eventHandlers signal update
    const eventHandlers: EventHandler[] = [
      {
        id: 1,
        name: "a",
        event: [],
        handlermodule: "",
        position: "",
        action: "",
        options: {},
        conditions: {},
        active: true,
        ordering: 1,
        abort_on_error: false
      },
      {
        id: 2,
        name: "b",
        event: [],
        handlermodule: "",
        position: "",
        action: "",
        options: {},
        conditions: {},
        active: true,
        ordering: 2,
        abort_on_error: false
      }
    ];
    mockEventService.eventHandlers.set(eventHandlers);
    expect(component.totalLength()).toBe(2);
    mockEventService.eventHandlers.set([]);
    expect(component.totalLength()).toBe(0);
  });

  it("should return previous value for totalLength if eventHandlers is null/undefined", () => {
    const eventHandlers: EventHandler[] = [
      {
        id: 1,
        name: "a",
        event: [],
        handlermodule: "",
        position: "",
        action: "",
        options: {},
        conditions: {},
        active: true,
        ordering: 1,
        abort_on_error: false
      }
    ];
    mockEventService.eventHandlers.set(eventHandlers);
    expect(component.totalLength()).toBe(1);
    mockEventService.eventHandlers.set(undefined);
    expect(component.totalLength()).toBe(1); // stays at previous value
  });

  it("should sort event handlers by name ascending", () => {
    const data = [
      {
        name: "Charlie",
        handlermodule: "",
        position: "",
        action: "",
        options: {},
        event: [],
        conditions: {},
        active: true,
        ordering: 3
      },
      {
        name: "Alice",
        handlermodule: "",
        position: "",
        action: "",
        options: {},
        event: [],
        conditions: {},
        active: true,
        ordering: 1
      },
      {
        name: "Bob",
        handlermodule: "",
        position: "",
        action: "",
        options: {},
        event: [],
        conditions: {},
        active: true,
        ordering: 2
      }
    ];
    const sorted = (
      component as unknown as { clientsideSortEventData: (data: EventHandler[], s: Sort) => EventHandler[] }
    ).clientsideSortEventData([...data] as unknown as EventHandler[], { active: "name", direction: "asc" });
    expect(sorted.map((e: EventHandler) => e.name)).toEqual(["Alice", "Bob", "Charlie"]);
  });

  it("should sort event handlers by name descending", () => {
    const data = [
      {
        name: "Charlie",
        handlermodule: "",
        position: "",
        action: "",
        options: {},
        event: [],
        conditions: {},
        active: true,
        ordering: 3
      },
      {
        name: "Alice",
        handlermodule: "",
        position: "",
        action: "",
        options: {},
        event: [],
        conditions: {},
        active: true,
        ordering: 1
      },
      {
        name: "Bob",
        handlermodule: "",
        position: "",
        action: "",
        options: {},
        event: [],
        conditions: {},
        active: true,
        ordering: 2
      }
    ];
    const sorted = (
      component as unknown as { clientsideSortEventData: (data: EventHandler[], s: Sort) => EventHandler[] }
    ).clientsideSortEventData([...data] as unknown as EventHandler[], { active: "name", direction: "desc" });
    expect(sorted.map((e: EventHandler) => e.name)).toEqual(["Charlie", "Bob", "Alice"]);
  });

  it("should sort event handlers by ordering ascending", () => {
    const data = [
      {
        name: "Charlie",
        handlermodule: "",
        position: "",
        action: "",
        options: {},
        event: [],
        conditions: {},
        active: true,
        ordering: 3
      },
      {
        name: "Alice",
        handlermodule: "",
        position: "",
        action: "",
        options: {},
        event: [],
        conditions: {},
        active: true,
        ordering: 1
      },
      {
        name: "Bob",
        handlermodule: "",
        position: "",
        action: "",
        options: {},
        event: [],
        conditions: {},
        active: true,
        ordering: 2
      }
    ];
    const sorted = (
      component as unknown as { clientsideSortEventData: (data: EventHandler[], s: Sort) => EventHandler[] }
    ).clientsideSortEventData([...data] as unknown as EventHandler[], { active: "ordering", direction: "asc" });
    expect(sorted.map((e: EventHandler) => e.ordering)).toEqual([1, 2, 3]);
  });

  it("should sort event handlers by ordering descending", () => {
    const data = [
      {
        name: "Charlie",
        handlermodule: "",
        position: "",
        action: "",
        options: {},
        event: [],
        conditions: {},
        active: true,
        ordering: 3
      },
      {
        name: "Alice",
        handlermodule: "",
        position: "",
        action: "",
        options: {},
        event: [],
        conditions: {},
        active: true,
        ordering: 1
      },
      {
        name: "Bob",
        handlermodule: "",
        position: "",
        action: "",
        options: {},
        event: [],
        conditions: {},
        active: true,
        ordering: 2
      }
    ];
    const sorted = (
      component as unknown as { clientsideSortEventData: (data: EventHandler[], s: Sort) => EventHandler[] }
    ).clientsideSortEventData([...data] as unknown as EventHandler[], { active: "ordering", direction: "desc" });
    expect(sorted.map((e: EventHandler) => e.ordering)).toEqual([3, 2, 1]);
  });

  it("should return original array if no direction is set", () => {
    const data = [
      {
        name: "Charlie",
        handlermodule: "",
        position: "",
        action: "",
        options: {},
        event: [],
        conditions: {},
        active: true,
        ordering: 3
      },
      {
        name: "Alice",
        handlermodule: "",
        position: "",
        action: "",
        options: {},
        event: [],
        conditions: {},
        active: true,
        ordering: 1
      }
    ];
    const sorted = (
      component as unknown as { clientsideSortEventData: (data: EventHandler[], s: Sort) => EventHandler[] }
    ).clientsideSortEventData([...data] as unknown as EventHandler[], { active: "name", direction: "" });
    expect(sorted).toEqual(data);
  });

  it("should handle empty array", () => {
    const sorted = (
      component as unknown as { clientsideSortEventData: (data: EventHandler[], s: Sort) => EventHandler[] }
    ).clientsideSortEventData([], { active: "name", direction: "asc" });
    expect(sorted).toEqual([]);
  });

  it("should handle missing sort key gracefully", () => {
    const data = [
      { name: "Charlie", ordering: 3 },
      { name: "Alice" },
      { name: "Bob", ordering: 2 }
    ] as unknown as EventHandler[];
    const sorted = (
      component as unknown as { clientsideSortEventData: (data: EventHandler[], s: Sort) => EventHandler[] }
    ).clientsideSortEventData([...data] as unknown as EventHandler[], { active: "ordering", direction: "asc" });
    expect(sorted.map((e: EventHandler) => e.ordering)).toEqual([undefined, 2, 3]);
  });

  it("should call eventService.disableEvent if eventHandler is active", () => {
    const handler = {
      id: "123",
      name: "Test",
      event: [],
      handlermodule: "",
      position: "",
      action: "",
      options: {},
      conditions: {},
      active: true,
      ordering: 1
    };
    const spy = jest.spyOn(component["eventService"], "disableEvent");
    component.toggleActive(handler as unknown as EventHandler);
    expect(spy).toHaveBeenCalledWith("123");
  });

  it("should call eventService.enableEvent if eventHandler is inactive", () => {
    const handler = {
      id: "456",
      name: "Test",
      event: [],
      handlermodule: "",
      position: "",
      action: "",
      options: {},
      conditions: {},
      active: false,
      ordering: 1
    };
    const spy = jest.spyOn(component["eventService"], "enableEvent");
    component.toggleActive(handler as unknown as EventHandler);
    expect(spy).toHaveBeenCalledWith("456");
  });

  describe("ordering in the list view", () => {
    const makeHandler = (
      id: number,
      name: string,
      ordering: number,
      overrides: Partial<EventHandler> = {}
    ): EventHandler => ({
      id,
      name,
      active: true,
      handlermodule: "UserNotification",
      ordering,
      position: "post",
      abort_on_error: false,
      event: ["token_init"],
      action: "sendmail",
      options: {},
      conditions: {},
      ...overrides
    });
    const inputWith = (value: string): HTMLInputElement => {
      const input = document.createElement("input");
      input.value = value;
      return input;
    };
    const grantRights = (rights: string[]) => {
      const authService = TestBed.inject(AuthService) as unknown as MockAuthService;
      authService.authData.set({ ...MockAuthService.MOCK_AUTH_DATA, rights });
      fixture.detectChanges();
    };
    let notificationService: MockNotificationService;
    let dialogService: MockDialogService;
    let first: EventHandler;
    let second: EventHandler;

    beforeEach(() => {
      notificationService = TestBed.inject(NotificationService) as unknown as MockNotificationService;
      dialogService = TestBed.inject(DialogService) as unknown as MockDialogService;
      first = makeHandler(1, "first", 1);
      second = makeHandler(2, "second", 2);
      mockEventService.eventHandlers.set([first, second]);
      fixture.detectChanges();
    });

    it("saves the ordering that was entered", () => {
      component.commitOrdering(first, inputWith("5"));

      expect(mockEventService.updateOrdering).toHaveBeenCalledWith(first, 5);
      expect(notificationService.success).toHaveBeenCalledWith("Updated the ordering of first.");
    });

    it("lets two handlers share an ordering, without asking", () => {
      component.commitOrdering(first, inputWith(String(second.ordering)));

      expect(dialogService.openDialog).not.toHaveBeenCalled();
      expect(mockEventService.updateOrdering).toHaveBeenCalledWith(first, second.ordering);
      expect(notificationService.warning).not.toHaveBeenCalled();
    });

    it("never touches another handler", () => {
      component.commitOrdering(first, inputWith("5"));

      expect(mockEventService.updateOrdering).toHaveBeenCalledTimes(1);
      expect(mockEventService.updateOrdering).toHaveBeenCalledWith(first, 5);
    });

    it("reloads the list after saving", () => {
      const reload = jest.spyOn(mockEventService.allEventsResource, "reload");

      component.commitOrdering(first, inputWith("5"));

      expect(reload).toHaveBeenCalled();
    });

    it("restores the field and reports the failure when the backend rejects the write", () => {
      mockEventService.updateOrdering.mockReturnValueOnce(of(undefined));
      const input = inputWith("5");

      component.commitOrdering(first, input);

      expect(notificationService.success).not.toHaveBeenCalled();
      expect(input.value).toBe("1");
      expect(notificationService.error).toHaveBeenCalledWith(
        "The new ordering was not saved. The event handlers are unchanged."
      );
    });

    it.each([
      ["a negative number", "-1"],
      ["a fraction", "1.5"],
      ["an empty field", "   "],
      ["text", "abc"],
      ["a value the ordering column cannot hold", "2147483648"],
      ["exponent notation", "1e21"]
    ])("rejects %s and restores the previous ordering", (_label, typed) => {
      const input = inputWith(typed);

      component.commitOrdering(first, input);

      expect(mockEventService.updateOrdering).not.toHaveBeenCalled();
      expect(input.value).toBe("1");
      // The input is reset and not marked, so the warning is the only place that shows the error and stays until closed
      expect(notificationService.warning).toHaveBeenCalledWith(
        "The ordering has to be a whole number between 0 and 2147483647."
      );
    });

    it("accepts the largest ordering the column can hold", () => {
      component.commitOrdering(first, inputWith("2147483647"));

      expect(mockEventService.updateOrdering).toHaveBeenCalledWith(first, 2147483647);
    });

    it("accepts zero as an ordering", () => {
      component.commitOrdering(first, inputWith("0"));

      expect(mockEventService.updateOrdering).toHaveBeenCalledWith(first, 0);
    });

    it("saves nothing when the ordering did not change", () => {
      component.commitOrdering(first, inputWith("1"));

      expect(mockEventService.updateOrdering).not.toHaveBeenCalled();
      expect(notificationService.warning).not.toHaveBeenCalled();
    });

    it("sorts the ordering by number, not as text", () => {
      mockEventService.eventHandlers.set([
        makeHandler(1, "ten", 10),
        makeHandler(2, "two", 2),
        makeHandler(3, "one", 1)
      ]);
      component.sort.set({ active: "ordering", direction: "asc" });

      expect(component.eventHandlerDataSource().data.map((handler) => handler.ordering)).toEqual([1, 2, 10]);

      component.sort.set({ active: "ordering", direction: "desc" });

      expect(component.eventHandlerDataSource().data.map((handler) => handler.ordering)).toEqual([10, 2, 1]);
    });

    describe("driven through the rendered cell", () => {
      const orderingInputs = (): HTMLInputElement[] =>
        Array.from(fixture.nativeElement.querySelectorAll('input[aria-label="Ordering"]'));

      beforeEach(() => {
        grantRights(["eventhandling_read", "eventhandling_write"]);
      });

      it("shows the ordering of every row in a field of its own", () => {
        expect(orderingInputs().map((input) => input.value)).toEqual(["1", "2"]);
      });

      it("saves the row that was changed once it is left", () => {
        const input = orderingInputs()[1];
        input.value = "0";

        input.dispatchEvent(new Event("blur", { bubbles: true }));

        expect(mockEventService.updateOrdering).toHaveBeenCalledWith(second, 0);
      });

      it("does not save while the spinner is being stepped", () => {
        const input = orderingInputs()[0];

        // What a browser fires for each click on a spinner arrow.
        for (const value of ["2", "3", "4"]) {
          input.value = value;
          input.dispatchEvent(new Event("input", { bubbles: true }));
          input.dispatchEvent(new Event("change", { bubbles: true }));
        }

        expect(mockEventService.updateOrdering).not.toHaveBeenCalled();

        input.dispatchEvent(new Event("blur", { bubbles: true }));

        expect(mockEventService.updateOrdering).toHaveBeenCalledTimes(1);
        expect(mockEventService.updateOrdering).toHaveBeenCalledWith(first, 4);
      });

      it("does not save while digits are being typed", () => {
        const input = orderingInputs()[0];
        input.value = "1";
        input.dispatchEvent(new Event("input", { bubbles: true }));
        input.value = "12";
        input.dispatchEvent(new Event("input", { bubbles: true }));

        expect(mockEventService.updateOrdering).not.toHaveBeenCalled();

        input.dispatchEvent(new Event("blur", { bubbles: true }));

        expect(mockEventService.updateOrdering).toHaveBeenCalledWith(first, 12);
      });

      it("saves a value committed with Enter exactly once", () => {
        const input = orderingInputs()[0];
        input.focus();
        input.value = "7";

        input.dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", bubbles: true }));

        expect(document.activeElement).not.toBe(input);
        expect(mockEventService.updateOrdering).toHaveBeenCalledTimes(1);
        expect(mockEventService.updateOrdering).toHaveBeenCalledWith(first, 7);
      });

      it("saves nothing when the field is left untouched", () => {
        orderingInputs()[0].dispatchEvent(new Event("blur", { bubbles: true }));

        expect(mockEventService.updateOrdering).not.toHaveBeenCalled();
      });
    });

    it("renders plain numbers without a field for read-only admins", () => {
      grantRights(["eventhandling_read"]);

      expect(fixture.nativeElement.querySelector('input[aria-label="Ordering"]')).toBeNull();
      expect(fixture.nativeElement.textContent).toContain("first");
    });
  });

  describe("toolbar actions", () => {
    const showRows = () => {
      mockEventService.eventHandlers.set([
        {
          id: 1,
          name: "handler",
          event: ["token_init"],
          handlermodule: "Token",
          position: "post",
          action: "",
          conditions: {},
          options: {},
          active: true,
          ordering: 1,
          abort_on_error: false
        }
      ]);
    };

    it("lists the create action and the detailed-view toggle in order", () => {
      expect(component["toolbarActions"]().map((a) => a.id)).toEqual(["create", "detailed-view"]);
    });

    it("shows create only with the eventhandling_write right", () => {
      setRights(fixture, []);
      expect(toolbarAction(component, "create").visible).toBe(false);
      setRights(fixture, ["eventhandling_read"]);
      expect(toolbarAction(component, "create").visible).toBe(false);
      setRights(fixture, ["eventhandling_write"]);
      expect(toolbarAction(component, "create").visible).toBe(true);
    });

    it("never disables create", () => {
      setRights(fixture, ["eventhandling_write"]);
      expect(toolbarAction(component, "create").disabled).toBeFalsy();
    });

    it("navigates to the new-handler route when the create action runs", () => {
      const router = TestBed.inject(Router);
      const spy = jest.spyOn(router, "navigateByUrl").mockResolvedValue(true);
      setRights(fixture, ["eventhandling_write"]);
      toolbarAction(component, "create").run!();
      expect(spy).toHaveBeenCalledWith(ROUTE_PATHS.EVENTS_NEW);
    });

    it("keeps the detailed-view toggle visible whatever the rights", () => {
      setRights(fixture, []);
      expect(toolbarAction(component, "detailed-view").visible).toBeUndefined();
      expect(toolbarAction(component, "detailed-view").kind).toBe("toggle");
    });

    it("reflects the detailed view in the toggle and flips it when the action runs", () => {
      const navigate = jest.spyOn(TestBed.inject(Router), "navigateByUrl").mockResolvedValue(true);
      expect(toolbarAction(component, "detailed-view").checked).toBe(false);
      toolbarAction(component, "detailed-view").run!();
      expect(component.detailedView()).toBe(true);
      expect(toolbarAction(component, "detailed-view").checked).toBe(true);
      toolbarAction(component, "detailed-view").run!();
      expect(component.detailedView()).toBe(false);
      expect(toolbarAction(component, "detailed-view").checked).toBe(false);
      expect(navigate).not.toHaveBeenCalled();
    });

    it("renders the toolbar and wires the create button and the toggle to the handlers", () => {
      const router = TestBed.inject(Router);
      const spy = jest.spyOn(router, "navigateByUrl").mockResolvedValue(true);
      showRows();
      setRights(fixture, ["eventhandling_read", "eventhandling_write"]);
      const root = fixture.nativeElement as HTMLElement;
      const create = root.querySelector<HTMLButtonElement>("app-table-actions button.action-button-primary")!;
      expect(create).toBeTruthy();
      create.click();
      expect(spy).toHaveBeenCalledWith(ROUTE_PATHS.EVENTS_NEW);

      const toggle = root.querySelector<HTMLButtonElement>("app-table-actions mat-slide-toggle button")!;
      expect(toggle).toBeTruthy();
      toggle.click();
      expect(component.detailedView()).toBe(true);
    });

    it("reports a sort state only on the columns that have a sort button", () => {
      showRows();
      setRights(fixture, ["eventhandling_read", "eventhandling_write"]);
      fixture.detectChanges();
      const headers = Array.from(
        (fixture.nativeElement as HTMLElement).querySelectorAll<HTMLElement>("th[mat-header-cell]")
      );
      const sortable = headers.filter((th) => th.querySelector("button.sort-button"));
      const unsortable = headers.filter((th) => !th.querySelector("button.sort-button"));
      expect(sortable.length).toBeGreaterThan(0);
      expect(unsortable.length).toBeGreaterThan(0);
      sortable.forEach((th) => expect(th.getAttribute("aria-sort")).toBe("none"));
      unsortable.forEach((th) => expect(th.hasAttribute("aria-sort")).toBe(false));
    });

    it("renders no create button without the write right", () => {
      showRows();
      setRights(fixture, ["eventhandling_read"]);
      const root = fixture.nativeElement as HTMLElement;
      expect(root.querySelector("app-table-actions")).toBeTruthy();
      expect(root.querySelector("app-table-actions button.action-button-primary")).toBeNull();
    });
  });

  it("moves the focus to the next event handler when one is deleted with the keyboard", () => {
    setRights(fixture, ["eventhandling_read", "eventhandling_write"]);
    expectsFocusAfterRowRemoval({
      fixture,
      load: (ids) =>
        mockEventService.eventHandlers.set(
          ids.map((id) => ({
            id,
            name: `handler-${id}`,
            event: [],
            handlermodule: "",
            position: "",
            action: "",
            conditions: {},
            options: {},
            active: true,
            ordering: id,
            abort_on_error: false
          }))
        ),
      deleteButton: (row) => rowButtonWithIcon(row, "delete")
    });
  });

  it("passes the axe accessibility checks", async () => {
    fixture.detectChanges();

    expect(await axe(fixture.nativeElement)).toHaveNoViolations();
  });
});
