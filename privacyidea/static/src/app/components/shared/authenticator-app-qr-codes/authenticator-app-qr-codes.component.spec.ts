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
  const figures = () => Array.from<HTMLElement>(fixture.nativeElement.querySelectorAll("ul > li"));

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
    expect(fixture.nativeElement.querySelector("ul")).toBeNull();
    expect(fixture.nativeElement.textContent.trim()).toBe("");
  });

  it("renders only the android entry with its image", () => {
    setAuth({ qr_image_android: "data:image/png;base64,AAA", qr_url_android: "https://example.com/android" });
    fixture.detectChanges();

    expect(figures().length).toBe(1);
    const img = figures()[0].querySelector("img")!;
    expect(img.getAttribute("src")).toBe("data:image/png;base64,AAA");
    expect(img.getAttribute("alt")).toBe("QR code: privacyIDEA Authenticator in Google Play");
  });

  it("introduces the codes with a sentence", () => {
    setAuth({ qr_image_android: "data:image/png;base64,AAA" });
    fixture.detectChanges();

    expect(fixture.nativeElement.querySelector("p")!.textContent.trim()).toBe(
      "Scan a QR code with your phone or open a link to get the authenticator app."
    );
  });

  it("lists one item per app in the order android, ios, custom", () => {
    setAuth({
      qr_image_custom: "data:image/png;base64,CCC",
      qr_url_custom: "https://apps.example.com/get?x=1",
      qr_image_ios: "data:image/png;base64,III",
      qr_url_ios: "https://example.com/ios",
      qr_image_android: "data:image/png;base64,AAA",
      qr_url_android: "https://example.com/android"
    });
    fixture.detectChanges();

    const lists = fixture.nativeElement.querySelectorAll("ul");
    expect(lists.length).toBe(1);
    expect(lists[0].getAttribute("role")).toBe("list");
    const items = Array.from<HTMLElement>(lists[0].querySelectorAll(":scope > li"));
    expect(items.length).toBe(3);
    expect(fixture.nativeElement.querySelector("figure, figcaption")).toBeNull();
    expect(items.map((item) => item.querySelector("a span:not(.visually-hidden)")!.textContent!.trim())).toEqual([
      "Google Play",
      "App Store",
      "apps.example.com"
    ]);
    // Each entry is read once: the link keeps its name and the new tab hint, the item has no second name.
    const links = items.map((item) => item.querySelector("a")!);
    expect(links[0].textContent).toContain("Google Play");
    expect(links[1].textContent).toContain("App Store");
    links.forEach((link) => expect(link.textContent).toContain("(opens in a new tab)"));
    items.forEach((item) => expect(item.hasAttribute("aria-label")).toBe(false));
  });

  it("puts a platform icon before the store links and the new tab icon after every link", () => {
    setAuth({
      qr_image_android: "data:image/png;base64,AAA",
      qr_url_android: "https://example.com/android",
      qr_image_ios: "data:image/png;base64,III",
      qr_url_ios: "https://example.com/ios",
      qr_image_custom: "data:image/png;base64,CCC",
      qr_url_custom: "https://example.com/custom"
    });
    fixture.detectChanges();

    const icons = figures().map((figure) =>
      Array.from<HTMLElement>(figure.querySelectorAll("a mat-icon")).map((icon) => icon.textContent!.trim())
    );
    expect(icons).toEqual([["android", "open_in_new"], ["apple", "open_in_new"], ["open_in_new"]]);
    figures().forEach((figure) =>
      figure.querySelectorAll("a mat-icon").forEach((icon) => expect(icon.getAttribute("aria-hidden")).toBe("true"))
    );
  });

  it("shows only the host of the custom url as link and in the alt text", () => {
    setAuth({ qr_image_custom: "data:image/png;base64,CCC", qr_url_custom: "https://apps.example.com/get" });
    fixture.detectChanges();

    const entry = figures()[0];
    const link = entry.querySelector("a")!;
    expect(link.textContent).toContain("apps.example.com");
    expect(link.textContent).not.toContain("https://");
    expect(entry.textContent).not.toContain("Authenticator app");
    expect(entry.querySelector("img")!.getAttribute("alt")).toBe("QR code: apps.example.com");
  });

  it("falls back to the url as link text when it has no host", () => {
    setAuth({ qr_image_custom: "data:image/png;base64,CCC", qr_url_custom: "not a url" });
    fixture.detectChanges();

    expect(figures()[0].querySelector("a")!.textContent).toContain("not a url");
  });

  it("puts the given heading above the codes and none without codes", () => {
    fixture.componentRef.setInput("heading", "Authenticator App");
    fixture.detectChanges();
    expect(fixture.nativeElement.querySelector("h4")).toBeNull();

    setAuth({ qr_image_android: "data:image/png;base64,AAA", qr_url_android: "https://example.com/android" });
    fixture.detectChanges();
    const first = fixture.nativeElement.firstElementChild as HTMLElement;
    expect(first.tagName).toBe("H4");
    expect(first.textContent!.trim()).toBe("Authenticator App");

    fixture.componentRef.setInput("heading", "");
    fixture.detectChanges();
    expect(fixture.nativeElement.querySelector("h4")).toBeNull();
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
    expect(custom.querySelector("img")!.getAttribute("alt")).toBe("QR code: example.com");
  });

  it("renders the image without a link when the url is missing", () => {
    setAuth({ qr_image_android: "data:image/png;base64,AAA", qr_url_android: null });
    fixture.detectChanges();

    expect(figures().length).toBe(1);
    expect(figures()[0].querySelector("img")).not.toBeNull();
    expect(fixture.nativeElement.querySelector("a")).toBeNull();
    expect(figures()[0].querySelector(".authenticator-app-qr-caption")!.textContent).toContain("Google Play");
  });

  it("makes the caption the link to its url and leaves the image unlinked", () => {
    setAuth({
      qr_image_android: "data:image/png;base64,AAA",
      qr_url_android: "https://example.com/android",
      qr_image_ios: "data:image/png;base64,III",
      qr_url_ios: "https://example.com/ios",
      qr_image_custom: "data:image/png;base64,CCC",
      qr_url_custom: "https://example.com/custom"
    });
    fixture.detectChanges();

    const links = figures().map((figure) => figure.querySelector("a")!);
    expect(links.map((link) => link.getAttribute("href"))).toEqual([
      "https://example.com/android",
      "https://example.com/ios",
      "https://example.com/custom"
    ]);
    figures().forEach((figure) => {
      expect(figure.querySelector("a img")).toBeNull();
      expect(figure.querySelector("img")!.closest("a")).toBeNull();
      expect(figure.querySelector("a")!.closest(".authenticator-app-qr-caption")).not.toBeNull();
    });
    links.forEach((link) => {
      expect(link.querySelector(".visually-hidden")!.textContent).toContain("(opens in a new tab)");
      expect(link.getAttribute("target")).toBe("_blank");
      expect(link.getAttribute("rel")).toBe("noopener noreferrer");
    });
  });

  it("renders no link for an entry without url but links the others", () => {
    setAuth({
      qr_image_android: "data:image/png;base64,AAA",
      qr_url_android: null,
      qr_image_ios: "data:image/png;base64,III",
      qr_url_ios: "https://example.com/ios"
    });
    fixture.detectChanges();

    expect(figures()[0].querySelector("a[href]")).toBeNull();
    expect(figures()[1].querySelector("a")!.getAttribute("href")).toBe("https://example.com/ios");
  });
});
