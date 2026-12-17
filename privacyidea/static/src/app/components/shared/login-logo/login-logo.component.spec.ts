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
import { ConfigService } from "@services/config/config.service";
import { MockConfigService } from "@testing/mock-services/mock-config-service";
import { LoginLogoComponent } from "./login-logo.component";
import { axe } from "@testing/axe";

describe("LoginLogoComponent", () => {
  let fixture: ComponentFixture<LoginLogoComponent>;
  let configService: MockConfigService;

  beforeEach(async () => {
    await TestBed.configureTestingModule({
      imports: [LoginLogoComponent],
      providers: [{ provide: ConfigService, useClass: MockConfigService }]
    }).compileComponents();
    configService = TestBed.inject(ConfigService) as unknown as MockConfigService;
    fixture = TestBed.createComponent(LoginLogoComponent);
  });

  it("shows the privacyIDEA logo by default", () => {
    fixture.detectChanges();
    const element: HTMLElement = fixture.nativeElement;
    expect(element.querySelector(".logo")).toBeTruthy();
    expect(element.querySelector(".custom-logo")).toBeNull();
  });

  it("shows the configured logo instead", () => {
    configService.config.update((config) => ({ ...config, logo: "custom.png" }));
    fixture.detectChanges();
    const element: HTMLElement = fixture.nativeElement;
    expect(element.querySelector(".custom-logo")).toBeTruthy();
    expect(element.querySelector(".logo")).toBeNull();
  });

  it("names a custom logo after the configured page title", () => {
    configService.config.update((config) => ({ ...config, logo: "custom.png", page_title: "Example Corp Login" }));
    fixture.detectChanges();

    expect(fixture.nativeElement.querySelector(".custom-logo").getAttribute("alt")).toBe("Example Corp Login");
  });

  it("names a custom logo privacyIDEA without a configured page title", () => {
    configService.config.update((config) => ({ ...config, logo: "custom.png", page_title: "" }));
    fixture.detectChanges();

    expect(fixture.nativeElement.querySelector(".custom-logo").getAttribute("alt")).toBe("privacyIDEA");
  });

  it("names a custom logo privacyIDEA when the page title holds only spaces", () => {
    configService.config.update((config) => ({ ...config, logo: "custom.png", page_title: "   " }));
    fixture.detectChanges();

    expect(fixture.nativeElement.querySelector(".custom-logo").getAttribute("alt")).toBe("privacyIDEA");
  });

  it("passes the axe accessibility checks with a custom logo", async () => {
    configService.config.update((config) => ({ ...config, logo: "custom.png" }));
    fixture.detectChanges();

    expect(await axe(fixture.nativeElement)).toHaveNoViolations();
  });

  it("passes the axe accessibility checks", async () => {
    fixture.detectChanges();

    expect(await axe(fixture.nativeElement)).toHaveNoViolations();
  });
});
