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
import { AuthService } from "@services/auth/auth.service";
import { MockAuthService } from "@testing/mock-services/mock-auth-service";
import { AuthenticatorAppPanelComponent } from "./authenticator-app-panel.component";

describe("AuthenticatorAppPanelComponent", () => {
  let fixture: ComponentFixture<AuthenticatorAppPanelComponent>;
  let authService: MockAuthService;

  const render = (tokenType: string, withImage = true) => {
    if (withImage) {
      authService.authData.set({ ...authService.authData()!, qr_image_android: "data:image/png;base64,AAA" });
    }
    fixture = TestBed.createComponent(AuthenticatorAppPanelComponent);
    fixture.componentRef.setInput("tokenType", tokenType);
    fixture.detectChanges();
  };
  const panel = () => fixture.nativeElement.querySelector("mat-expansion-panel") as HTMLElement | null;

  beforeEach(async () => {
    await TestBed.configureTestingModule({
      imports: [AuthenticatorAppPanelComponent],
      providers: [{ provide: AuthService, useClass: MockAuthService }]
    }).compileComponents();
    authService = TestBed.inject(AuthService) as unknown as MockAuthService;
  });

  it.each(["hotp", "totp", "daypassword", "push"])("is a collapsed panel with the codes for %s", (tokenType) => {
    render(tokenType);

    expect(panel()).not.toBeNull();
    expect(panel()!.classList).not.toContain("mat-expanded");
    expect(panel()!.querySelector("mat-expansion-panel-header")!.textContent).toContain("No authenticator app yet?");
    expect(panel()!.querySelector("app-authenticator-app-qr-codes img")).not.toBeNull();
    expect(panel()!.querySelector(".mat-expansion-panel-content p")!.textContent).toContain(
      "Scan a QR code with your phone or open a link"
    );
  });

  it("is not there for other token types", () => {
    render("spass");
    expect(panel()).toBeNull();
  });

  it("is not there without an image", () => {
    render("hotp", false);
    expect(panel()).toBeNull();
  });
});
