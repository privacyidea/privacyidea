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

import { TestBed } from "@angular/core/testing";
import { PageTitleStrategy } from "@core/page-title";
import { PageHeadingComponent } from "./page-heading.component";

describe("PageHeadingComponent", () => {
  it("renders the page name as a visually hidden h1", () => {
    const fixture = TestBed.createComponent(PageHeadingComponent);
    TestBed.inject(PageTitleStrategy).heading.set("Tokens");
    fixture.detectChanges();

    const h1 = fixture.nativeElement.querySelector("h1.visually-hidden") as HTMLElement;
    expect(h1.textContent).toBe("Tokens");
  });

  it("renders no h1 on a page that names itself with its own", () => {
    const fixture = TestBed.createComponent(PageHeadingComponent);
    const pageTitle = TestBed.inject(PageTitleStrategy);
    pageTitle.heading.set("Tokens - Details");
    pageTitle.pageHasOwnHeading.set(true);
    fixture.detectChanges();

    expect(fixture.nativeElement.querySelector("h1")).toBeNull();
  });
});
