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
import { MatAutocompleteTrigger } from "@angular/material/autocomplete";
import { MatSelect, MatSelectChange } from "@angular/material/select";
import { By } from "@angular/platform-browser";
import { EditEnvironmentConditionsComponent } from "@components/policies/policy-edit-page/policy-panels/edit-conditions-tab/edit-environment-conditions/edit-environment-conditions.component";
import { ChipListInputComponent } from "@components/shared/chip-list-input/chip-list-input.component";
import { InfoHintComponent } from "@components/shared/info-hint/info-hint.component";
import { ClientsDict, ClientsService } from "@services/clients/clients.service";
import { IntegrationsService } from "@services/integrations/integrations.service";
import { PolicyService } from "@services/policies/policies.service";
import { SystemService } from "@services/system/system.service";
import { AXE_TIMEOUT, axe } from "@testing/axe";
import {
  MockClientsService,
  MockIntegrationsService,
  MockPolicyService,
  MockSystemService
} from "@testing/mock-services";

describe("EditEnvironmentConditionsComponent", () => {
  let component: EditEnvironmentConditionsComponent;
  let fixture: ComponentFixture<EditEnvironmentConditionsComponent>;
  let clientsMock: MockClientsService;

  beforeEach(async () => {
    await TestBed.configureTestingModule({
      imports: [EditEnvironmentConditionsComponent],
      providers: [
        { provide: PolicyService, useClass: MockPolicyService },
        { provide: SystemService, useClass: MockSystemService },
        { provide: ClientsService, useClass: MockClientsService },
        { provide: IntegrationsService, useClass: MockIntegrationsService }
      ]
    }).compileComponents();

    clientsMock = TestBed.inject(ClientsService) as unknown as MockClientsService;

    fixture = TestBed.createComponent(EditEnvironmentConditionsComponent);
    component = fixture.componentInstance;
    fixture.componentRef.setInput("policy", {
      name: "test-policy",
      user_agents: ["PAM"],
      time: "Mon-Fri: 9-18",
      client: ["10.0.0.0/8"]
    });
    fixture.detectChanges();
  });

  it("should create", () => {
    expect(component).toBeTruthy();
  });

  it("should initialize form controls with policy values", () => {
    expect(component.validTimeSignal()).toBe("Mon-Fri: 9-18");
    expect(component.clientSignal()).toBe("10.0.0.0/8");
  });

  it("falls back to empty strings when policy has no time or client", () => {
    const freshFixture = TestBed.createComponent(EditEnvironmentConditionsComponent);
    freshFixture.componentRef.setInput("policy", { name: "no-env-policy" });
    freshFixture.detectChanges();
    const fresh = freshFixture.componentInstance;
    expect(fresh.validTimeSignal()).toBe("");
    expect(fresh.clientSignal()).toBe("");
  });

  it("should validate client format correctly", () => {
    component.clientSignal.set("invalid-ip");
    expect(component.clientField().valid()).toBe(false);

    component.clientSignal.set("192.168.1.1");
    expect(component.clientField().valid()).toBe(true);
  });

  describe("user agent chips", () => {
    const chipList = () => fixture.debugElement.query(By.directive(ChipListInputComponent));
    const chipTexts = () =>
      Array.from((fixture.nativeElement as HTMLElement).querySelectorAll(".mat-mdc-chip-action-label")).map((row) =>
        row.textContent!.trim()
      );

    it("should emit only the user agents when an entry is added", () => {
      const spy = jest.spyOn(component.policyEdit, "emit");
      chipList().triggerEventHandler("valuesChange", ["PAM", "NewAgent"]);
      expect(spy).toHaveBeenCalledWith({ user_agents: ["PAM", "NewAgent"] });
    });

    it("should emit only the user agents when an entry is removed", () => {
      const spy = jest.spyOn(component.policyEdit, "emit");
      chipList().triggerEventHandler("valuesChange", []);
      expect(spy).toHaveBeenCalledWith({ user_agents: [] });
    });

    it("should show the raw value of a custom user agent that has no preset label", () => {
      fixture.componentRef.setInput("policy", { name: "test-policy", user_agents: ["MyCustomAgent"] });
      fixture.detectChanges();
      expect(chipTexts()).toEqual(["MyCustomAgent"]);
    });

    it("should show the label of a preset user agent", () => {
      const labelFor = jest.spyOn(TestBed.inject(IntegrationsService), "displayForPolicyValue");
      labelFor.mockImplementation((value: string) => (value === "PAM" ? "PAM Module" : value));
      fixture.componentRef.setInput("policy", { name: "test-policy", user_agents: ["PAM"] });
      fixture.detectChanges();
      expect(chipTexts()).toEqual(["PAM Module"]);
    });

    it("should offer the clear button only while user agents exist", () => {
      const clearButton = () => (fixture.nativeElement as HTMLElement).querySelectorAll(".chip-list-extras button");
      expect(clearButton()).toHaveLength(1);
      fixture.componentRef.setInput("policy", { name: "test-policy", user_agents: [] });
      fixture.detectChanges();
      expect(clearButton()).toHaveLength(0);
    });

    it("should space the preset select from the chip field below it", () => {
      const root = fixture.nativeElement as HTMLElement;
      const select = root.querySelector(".user-agent-select")!;
      expect(select.querySelector("mat-select")).not.toBeNull();
      expect(select.compareDocumentPosition(root.querySelector("app-chip-list-input")!)).toBe(
        Node.DOCUMENT_POSITION_FOLLOWING
      );
    });

    it("should clear the user agents", () => {
      const spy = jest.spyOn(component.policyEdit, "emit");
      component.clearUserAgents();
      expect(spy).toHaveBeenCalledWith({ user_agents: [] });
    });
  });

  it("should show a selected preset with its label and stored value, and a custom value as it is", () => {
    expect(component.getUserAgentDisplay("privacyIDEA-Shibboleth")).toBe("Shibboleth (privacyIDEA-Shibboleth)");
    expect(component.getUserAgentDisplay("Shibboleth")).toBe("Shibboleth");
  });

  it("should clear valid time control", () => {
    component.clearValidTimeControl();
    expect(component.validTimeSignal()).toBe("");
  });

  describe("valid time validation", () => {
    it.each([
      "Mon-Fri: 9-18",
      "Mon-Fri: 09:00-17:30",
      "Mon - Fri : 09:00- 17:30",
      "Sat-Sun:10:00-15:00, Mon - Fri : 09:00- 17:30",
      "Tue: 9-15:1",
      "tue: 0-23:59",
      "Wed: 12-12"
    ])("accepts the time range %p the server accepts", (value) => {
      component.validTimeSignal.set(value);
      expect(component.validTimeField().valid()).toBe(true);
    });

    it.each([
      "Mon-Fri",
      "Mon-Fri: 9",
      "Mon-Xyz: 9-18",
      "Mon-Fri: 24-24",
      "Mon-Fri: 9:60-18",
      "Mon-Fri: 22-6",
      "Mon-Fri: 9-18,",
      "Mon-Fri: 9-18Tue: 9-18"
    ])("rejects the time range %p the server rejects", (value) => {
      component.validTimeSignal.set(value);
      expect(component.validTimeField().valid()).toBe(false);
    });
  });

  describe("knownClients", () => {
    it("aggregates clients across applications, dedupes apps, and sorts by IP", () => {
      clientsMock.setClients({
        "App B": [{ ip: "10.0.0.2" }, { ip: "10.0.0.1", hostname: "host-one" }, { ip: "10.0.0.1" }],
        "App A": [{ ip: "10.0.0.1" }, { ip: "10.0.0.3", hostname: "host-three" }]
      });

      const result = component.knownClients();

      expect(result.map((c) => c.ip)).toEqual(["10.0.0.1", "10.0.0.2", "10.0.0.3"]);
      const first = result[0];
      expect(first.hostname).toBe("host-one");
      expect(first.applications).toEqual(["App B", "App A"]);
    });

    it("skips entries without an IP", () => {
      clientsMock.setClients({
        App: [{ ip: "10.0.0.1" }, { hostname: "ghost" }]
      });

      expect(component.knownClients()).toHaveLength(1);
    });

    it("backfills hostname from a later entry if the first entry has none", () => {
      clientsMock.setClients({
        "App A": [{ ip: "10.0.0.1" }],
        "App B": [{ ip: "10.0.0.1", hostname: "filled-later" }]
      });

      expect(component.knownClients()[0].hostname).toBe("filled-later");
    });

    it("returns an empty list when no clients data is available", () => {
      expect(component.knownClients()).toEqual([]);
    });
  });

  describe("filteredKnownClients", () => {
    beforeEach(() => {
      clientsMock.setClients({
        MyApp: [
          { ip: "10.0.0.1", hostname: "server-one.example.com" },
          { ip: "192.168.1.1", hostname: "router.local" },
          { ip: "172.16.0.5" }
        ],
        OtherApp: [{ ip: "10.0.0.1" }]
      });
    });

    it("returns all clients when no search term is entered", () => {
      component.clientSignal.set("");
      expect(component.filteredKnownClients()).toHaveLength(3);
    });

    it("filters by IP substring", () => {
      component.clientSignal.set("192.168");
      expect(component.filteredKnownClients().map((c) => c.ip)).toEqual(["192.168.1.1"]);
    });

    it("filters by hostname case-insensitively", () => {
      component.clientSignal.set("ROUTER");
      expect(component.filteredKnownClients().map((c) => c.ip)).toEqual(["192.168.1.1"]);
    });

    it("filters by application name", () => {
      component.clientSignal.set("otherapp");
      expect(component.filteredKnownClients().map((c) => c.ip)).toEqual(["10.0.0.1"]);
    });

    it("strips a leading exclamation mark from the search term", () => {
      component.clientSignal.set("!192.168");
      expect(component.filteredKnownClients().map((c) => c.ip)).toEqual(["192.168.1.1"]);
    });

    it("uses only the segment after the last comma", () => {
      component.clientSignal.set("10.0.0.0/8, !192");
      expect(component.filteredKnownClients().map((c) => c.ip)).toEqual(["192.168.1.1"]);
    });

    it("limits the result to at most 20 entries", () => {
      const dict: ClientsDict = { App: [] };
      for (let i = 0; i < 30; i++) {
        dict["App"].push({ ip: `10.0.0.${i}` });
      }
      clientsMock.setClients(dict);
      component.clientSignal.set("");
      expect(component.filteredKnownClients()).toHaveLength(20);
    });
  });

  describe("addUserAgentFromSelect", () => {
    beforeEach(() => jest.useFakeTimers());
    afterEach(() => jest.useRealTimers());

    it("emits the selected value and clears the MatSelect after the timer flushes", () => {
      const spy = jest.spyOn(component.policyEdit, "emit");
      const selectRef = { value: "Keycloak" } as unknown as MatSelect;

      component.addUserAgentFromSelect({ value: "Keycloak" } as MatSelectChange, selectRef);

      expect(spy).toHaveBeenCalledWith({ user_agents: ["PAM", "Keycloak"] });
      expect(selectRef.value).toBe("Keycloak");
      jest.runAllTimers();
      expect(selectRef.value).toBeNull();
    });

    it("does not emit when the selected value is empty but still clears the select", () => {
      const spy = jest.spyOn(component.policyEdit, "emit");
      const selectRef = { value: "" } as unknown as MatSelect;

      component.addUserAgentFromSelect({ value: "" } as MatSelectChange, selectRef);
      jest.runAllTimers();

      expect(spy).not.toHaveBeenCalled();
      expect(selectRef.value).toBeNull();
    });

    it("does not re-emit when the user agent is already selected", () => {
      const spy = jest.spyOn(component.policyEdit, "emit");
      const selectRef = { value: "PAM" } as unknown as MatSelect;

      component.addUserAgentFromSelect({ value: "PAM" } as MatSelectChange, selectRef);
      jest.runAllTimers();

      expect(spy).not.toHaveBeenCalled();
    });
  });

  describe("setClients", () => {
    it("does not emit when the client value is invalid", () => {
      const spy = jest.spyOn(component.policyEdit, "emit");
      component.clientSignal.set("not-an-ip");
      expect(spy).not.toHaveBeenCalled();
    });

    it("emits an empty client array when the model is cleared", () => {
      const spy = jest.spyOn(component.policyEdit, "emit");
      component.clientSignal.set("");
      fixture.detectChanges();
      expect(spy).toHaveBeenCalledWith({ client: [] });
    });

    it("splits, trims, and drops empty segments when emitting", () => {
      const spy = jest.spyOn(component.policyEdit, "emit");
      component.clientSignal.set("10.0.0.1 ,  192.168.1.1 , ");
      fixture.detectChanges();
      expect(spy).toHaveBeenCalledWith({ client: ["10.0.0.1", "192.168.1.1"] });
    });
  });

  describe("clearClientControl", () => {
    it("resets the client model to an empty string", () => {
      component.clientSignal.set("10.0.0.1");
      component.clearClientControl();
      expect(component.clientSignal()).toBe("");
    });
  });

  describe("clientSignal effect", () => {
    it("does not emit a client edit during initialization from policy.client", () => {
      const freshFixture = TestBed.createComponent(EditEnvironmentConditionsComponent);
      const fresh = freshFixture.componentInstance;
      const spy = jest.spyOn(fresh.policyEdit, "emit");
      freshFixture.componentRef.setInput("policy", {
        name: "init-policy",
        client: ["10.0.0.1", "192.168.1.1"]
      });
      freshFixture.detectChanges();
      expect(spy).not.toHaveBeenCalledWith(expect.objectContaining({ client: expect.anything() }));
      expect(fresh.clientSignal()).toBe("10.0.0.1, 192.168.1.1");
    });

    it("re-emits on every subsequent clientSignal change", () => {
      const spy = jest.spyOn(component.policyEdit, "emit");
      component.clientSignal.set("10.0.0.1");
      fixture.detectChanges();
      component.clientSignal.set("192.168.1.1");
      fixture.detectChanges();
      const clientCalls = spy.mock.calls.filter((c) => "client" in (c[0] as object));
      expect(clientCalls).toEqual([[{ client: ["10.0.0.1"] }], [{ client: ["192.168.1.1"] }]]);
    });
  });

  describe("buildClientSelection", () => {
    it("returns the IP with a trailing ', ' when the form control is empty", () => {
      component.clientSignal.set("");
      expect(component.buildClientSelection("10.0.0.1")).toBe("10.0.0.1, ");
    });

    it("replaces the current incomplete segment when there is no comma", () => {
      component.clientSignal.set("10.0");
      expect(component.buildClientSelection("10.0.0.1")).toBe("10.0.0.1, ");
    });

    it("appends the IP after the last comma with a leading space", () => {
      component.clientSignal.set("10.0.0.0/8,");
      expect(component.buildClientSelection("192.168.1.1")).toBe("10.0.0.0/8, 192.168.1.1, ");
    });

    it("preserves a leading '!' negation marker on the current segment", () => {
      component.clientSignal.set("10.0.0.0/8, !19");
      expect(component.buildClientSelection("192.168.1.1")).toBe("10.0.0.0/8, !192.168.1.1, ");
    });

    it("preserves a '!' negation marker when it is the first character", () => {
      component.clientSignal.set("!19");
      expect(component.buildClientSelection("192.168.1.1")).toBe("!192.168.1.1, ");
    });

    it("keeps the space after the comma when a partial IP has already been typed", () => {
      component.clientSignal.set("127.0.0.1, 10");
      expect(component.buildClientSelection("10.0.0.1")).toBe("127.0.0.1, 10.0.0.1, ");
    });

    it("clears the autocomplete filter so all known clients show again", () => {
      clientsMock.setClients({
        App: [{ ip: "10.0.0.1" }, { ip: "10.0.0.2" }, { ip: "192.168.1.1" }]
      });
      component.clientSignal.set(component.buildClientSelection("10.0.0.1"));
      expect(component.clientSearchTerm()).toBe("");
      expect(component.filteredKnownClients()).toHaveLength(3);
    });
  });

  describe("info hints", () => {
    const hintTexts = (): string[] =>
      fixture.debugElement.queryAll(By.directive(InfoHintComponent)).map((hint) => hint.componentInstance.text());

    it("explains nodes, time, client, user agent and custom user agent", () => {
      expect(hintTexts()).toEqual([
        expect.stringContaining("The node that handles the request"),
        expect.stringContaining("The local time of the privacyIDEA server"),
        expect.stringContaining("The IP address that sends the request to privacyIDEA"),
        expect.stringContaining("The name at the start of the User-Agent header"),
        expect.stringContaining("Enter only the name")
      ]);
    });

    it("explains the nodes without the general rules", () => {
      expect(hintTexts()[0]).toBe(
        "The node that handles the request. Enter exact node names, without wildcards or exclusions."
      );
    });

    it("explains the valid time with one example", () => {
      expect(hintTexts()[1]).toBe(
        "The local time of the privacyIDEA server. Both ends of a range count: 8-18 includes 18:00. For " +
        "a whole day, use 0:00-23:59."
      );
    });

    it("explains where to configure the original client and how to exclude one client", () => {
      expect(hintTexts()[2]).toBe(
        "The IP address that sends the request to privacyIDEA. Behind a reverse proxy or a RADIUS " +
        "server, this is the proxy or the server. To use the original client, set Override Authorization " +
        "Clients in the system configuration. A field of only exclusions, like !10.2.0.1, matches no " +
        "client. For every client except one, use 0.0.0.0/0, ::/0, !10.2.0.1."
      );
    });

    it("explains the user agent without the plugin sentence", () => {
      expect(hintTexts()[3]).toBe(
        "The name at the start of the User-Agent header: PAM.module/1.0 has the name PAM. Case does not " +
        "matter. A request without a user agent matches only policies without one."
      );
    });

    it("does not open the user agent select when its hint is clicked", () => {
      const select = fixture.debugElement.query(By.directive(MatSelect)).componentInstance as MatSelect;
      const hint = (fixture.nativeElement as HTMLElement).querySelector<HTMLElement>(
        ".user-agent-select app-info-hint button"
      )!;
      hint.click();
      fixture.detectChanges();
      expect(select.panelOpen).toBe(false);
    });

    it("does not open the client suggestions or focus the client input when its hint is clicked", async () => {
      const triggerElement = fixture.debugElement.query(By.directive(MatAutocompleteTrigger));
      const trigger = triggerElement.injector.get(MatAutocompleteTrigger);
      const input = triggerElement.nativeElement as HTMLInputElement;
      const hint = input.closest("mat-form-field")!.querySelector<HTMLElement>("app-info-hint button")!;

      hint.click();
      fixture.detectChanges();
      await fixture.whenStable();

      expect(trigger.panelOpen).toBe(false);
      expect(document.activeElement).not.toBe(input);
    });
  });

  it(
    "passes the axe accessibility checks",
    async () => {
      fixture.detectChanges();
      await fixture.whenStable();
      // axe only sees the clear buttons while a value is set
      expect(fixture.nativeElement.querySelectorAll("app-clear-button button").length).toBeGreaterThanOrEqual(2);
      expect(await axe(fixture.nativeElement)).toHaveNoViolations();
    },
    AXE_TIMEOUT
  );
});
