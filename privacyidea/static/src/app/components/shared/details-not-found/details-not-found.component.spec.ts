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
import { Component } from "@angular/core";
import { ComponentFixture, TestBed } from "@angular/core/testing";
import { LiveAnnouncer } from "@angular/cdk/a11y";
import { DetailsNotFoundComponent } from "./details-not-found.component";

@Component({
  imports: [DetailsNotFoundComponent],
  template: `<app-details-not-found>Nothing here.</app-details-not-found>`
})
class HostComponent {}

@Component({
  imports: [DetailsNotFoundComponent],
  template: `<app-details-not-found>  </app-details-not-found>`
})
class EmptyHostComponent {}

describe("DetailsNotFoundComponent", () => {
  let fixture: ComponentFixture<HostComponent>;
  const announce = jest.fn().mockResolvedValue(undefined);

  beforeEach(async () => {
    announce.mockClear();
    await TestBed.configureTestingModule({
      imports: [HostComponent],
      providers: [{ provide: LiveAnnouncer, useValue: { announce } }]
    }).compileComponents();
    fixture = TestBed.createComponent(HostComponent);
    fixture.detectChanges();
  });

  it("shows the projected sentence in a paragraph, not a heading", () => {
    const el: HTMLElement = fixture.nativeElement;
    expect(el.querySelector("p")!.textContent!.trim()).toBe("Nothing here.");
    expect(el.querySelector("h1, h2, h3")).toBeNull();
  });

  it("uses the disabled_visible icon", () => {
    expect(fixture.nativeElement.querySelector("mat-icon").textContent.trim()).toBe("disabled_visible");
  });

  it("announces the sentence politely when it is shown, and holds no role=status of its own", () => {
    expect(announce).toHaveBeenCalledTimes(1);
    expect(announce).toHaveBeenCalledWith("Nothing here.", "polite");
    expect(fixture.nativeElement.querySelector("[role=status]")).toBeNull();
  });

  it("announces nothing when no sentence is projected", () => {
    announce.mockClear();
    TestBed.createComponent(EmptyHostComponent).detectChanges();

    expect(announce).not.toHaveBeenCalled();
  });
});
