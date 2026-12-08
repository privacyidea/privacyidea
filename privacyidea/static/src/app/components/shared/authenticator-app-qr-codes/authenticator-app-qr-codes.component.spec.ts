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
import { AuthenticatorAppQrCodesComponent } from "./authenticator-app-qr-codes.component";

describe("AuthenticatorAppQrCodesComponent", () => {
  let fixture: ComponentFixture<AuthenticatorAppQrCodesComponent>;
  let authServiceMock: MockAuthService;

  const setAuth = (values: Record<string, string | null>) =>
    authServiceMock.authData.set({ ...authServiceMock.authData()!, ...values });
  const figures = () => Array.from<HTMLElement>(fixture.nativeElement.querySelectorAll("figure"));

  beforeEach(async () => {
    await TestBed.configureTestingModule({
      imports: [AuthenticatorAppQrCodesComponent],
      providers: [{ provide: AuthService, useClass: MockAuthService }]
    }).compileComponents();
    authServiceMock = TestBed.inject(AuthService) as unknown as MockAuthService;
    fixture = TestBed.createComponent(AuthenticatorAppQrCodesComponent);
  });

  it("renders nothing without images", () => {
    fixture.detectChanges();
    expect(fixture.nativeElement.querySelector("figure")).toBeNull();
    expect(fixture.nativeElement.textContent.trim()).toBe("");
  });

  it("renders only the android entry with its image, no link and no button", () => {
    setAuth({ qr_image_android: "data:image/png;base64,AAA", qr_url_android: "https://example.com/android" });
    fixture.detectChanges();

    expect(figures().length).toBe(1);
    const img = figures()[0].querySelector("img")!;
    expect(img.getAttribute("src")).toBe("data:image/png;base64,AAA");
    expect(img.getAttribute("alt")).toBe("QR code: privacyIDEA Authenticator in Google Play");
    expect(fixture.nativeElement.querySelector("a")).toBeNull();
    expect(fixture.nativeElement.querySelector("[mat-stroked-button]")).toBeNull();
    expect(fixture.nativeElement.textContent).not.toContain("Get the");
  });

  it("captions the images above them in the order android, ios, custom", () => {
    setAuth({
      qr_image_custom: "data:image/png;base64,CCC",
      qr_image_ios: "data:image/png;base64,III",
      qr_image_android: "data:image/png;base64,AAA"
    });
    fixture.detectChanges();

    const captions = figures().map((figure) => figure.querySelector("figcaption")!);
    expect(captions.map((caption) => caption.textContent!.trim())).toEqual(["Android", "iOS", "Authenticator app"]);
    figures().forEach((figure) => expect(figure.firstElementChild?.tagName).toBe("FIGCAPTION"));
  });

  it("renders android and ios entries in this order", () => {
    setAuth({
      qr_image_ios: "data:image/png;base64,III",
      qr_url_ios: "https://example.com/ios",
      qr_image_android: "data:image/png;base64,AAA",
      qr_url_android: "https://example.com/android"
    });
    fixture.detectChanges();

    expect(figures().length).toBe(2);
    expect(figures()[0].querySelector("img")!.getAttribute("alt")).toBe(
      "QR code: privacyIDEA Authenticator in Google Play"
    );
    expect(figures()[1].querySelector("img")!.getAttribute("alt")).toBe(
      "QR code: privacyIDEA Authenticator in the App Store"
    );
  });

  it("renders all three entries including the custom one", () => {
    setAuth({
      qr_image_android: "data:image/png;base64,AAA",
      qr_url_android: "https://example.com/android",
      qr_image_ios: "data:image/png;base64,III",
      qr_url_ios: "https://example.com/ios",
      qr_image_custom: "data:image/png;base64,CCC",
      qr_url_custom: "https://example.com/custom"
    });
    fixture.detectChanges();

    expect(figures().length).toBe(3);
    const custom = figures()[2];
    expect(custom.querySelector("img")!.getAttribute("alt")).toBe("QR code: authenticator app");
  });

  it("renders the image without a link when the url is missing", () => {
    setAuth({ qr_image_android: "data:image/png;base64,AAA", qr_url_android: null });
    fixture.detectChanges();

    expect(figures().length).toBe(1);
    expect(figures()[0].querySelector("img")).not.toBeNull();
    expect(fixture.nativeElement.querySelector("a")).toBeNull();
  });

  describe("in a mobile view", () => {
    beforeEach(() => {
      (window.matchMedia as jest.Mock).mockImplementation((query: string) => ({
        matches: true,
        media: query,
        addEventListener: jest.fn(),
        removeEventListener: jest.fn()
      }));
      fixture = TestBed.createComponent(AuthenticatorAppQrCodesComponent);
    });

    afterEach(() =>
      (window.matchMedia as jest.Mock).mockImplementation((query: string) => ({
        matches: false,
        media: query,
        addEventListener: jest.fn(),
        removeEventListener: jest.fn()
      }))
    );

    it("shows the buttons with their links and no images", () => {
      setAuth({
        qr_image_android: "data:image/png;base64,AAA",
        qr_url_android: "https://example.com/android",
        qr_image_ios: "data:image/png;base64,III",
        qr_url_ios: "https://example.com/ios",
        qr_image_custom: "data:image/png;base64,CCC",
        qr_url_custom: "https://example.com/custom"
      });
      fixture.detectChanges();

      expect(fixture.nativeElement.querySelector("img")).toBeNull();
      expect(fixture.nativeElement.querySelector("figcaption")).toBeNull();
      const links = Array.from<HTMLAnchorElement>(fixture.nativeElement.querySelectorAll("a[mat-stroked-button]"));
      expect(links.map((link) => link.getAttribute("href"))).toEqual([
        "https://example.com/android",
        "https://example.com/ios",
        "https://example.com/custom"
      ]);
      expect(links.map((link) => link.textContent!.trim())).toEqual([
        "downloadGet the Android app",
        "downloadGet the iOS app",
        "downloadGet the authenticator app"
      ]);
      links.forEach((link) => {
        expect(link.getAttribute("target")).toBe("_blank");
        expect(link.getAttribute("rel")).toBe("noopener noreferrer");
      });
    });

    it("shows no button for an entry without url", () => {
      setAuth({ qr_image_android: "data:image/png;base64,AAA", qr_url_android: null });
      fixture.detectChanges();

      expect(fixture.nativeElement.querySelector("a")).toBeNull();
      expect(fixture.nativeElement.querySelector("img")).toBeNull();
    });
  });
});
