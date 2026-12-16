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
import { Component, provideZonelessChangeDetection } from "@angular/core";
import { TestBed } from "@angular/core/testing";
import { provideRouter } from "@angular/router";
import { axe } from "@testing/axe";
import { DetailsHeaderComponent } from "./details-header.component";

@Component({
  standalone: true,
  imports: [DetailsHeaderComponent],
  template: `<app-details-header
    serial="HOTP0001"
    entityLabel="Token"
    [showAuditButton]="true">
    <ng-container headerExtra><span class="offline-state">(Offline)</span></ng-container>
  </app-details-header>`
})
class HostComponent {}

describe("DetailsHeaderComponent", () => {
  beforeEach(async () => {
    await TestBed.configureTestingModule({
      imports: [HostComponent],
      providers: [provideZonelessChangeDetection(), provideRouter([])]
    }).compileComponents();
  });

  function render(): HTMLElement {
    const fixture = TestBed.createComponent(HostComponent);
    fixture.detectChanges();
    return fixture.nativeElement;
  }

  it("renders the title and the serial as the page's one h1", () => {
    const host = render();
    const headings = host.querySelectorAll("h1, h2, h3, h4, h5, h6");

    expect(headings).toHaveLength(1);
    expect(headings[0].tagName).toBe("H1");
    expect(headings[0].textContent?.replace(/\s+/g, " ").trim()).toBe("Details for Token HOTP0001");
  });

  it("keeps the copy button and the projected state outside the heading", () => {
    const host = render();
    const heading = host.querySelector("h1")!;

    expect(heading.querySelector("button")).toBeNull();
    expect(host.querySelector(".offline-state")?.closest("h1")).toBeNull();
  });

  it("names the audit button by its translated default tooltip", () => {
    const host = render();
    const auditButton = Array.from(host.querySelectorAll("button")).find(
      (button) => button.querySelector("mat-icon")?.textContent?.trim() === "receipt_long"
    );

    expect(auditButton?.getAttribute("aria-label")).toBe("Show in audit log");
  });

  it("passes the axe accessibility checks", async () => {
    expect(await axe(render())).toHaveNoViolations();
  });
});
