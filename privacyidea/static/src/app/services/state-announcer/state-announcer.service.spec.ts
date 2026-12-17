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
import { LiveAnnouncer } from "@angular/cdk/a11y";
import { TestBed } from "@angular/core/testing";
import { StateAnnouncerService } from "./state-announcer.service";

describe("StateAnnouncerService", () => {
  let service: StateAnnouncerService;
  let announce: jest.SpyInstance;

  beforeEach(() => {
    TestBed.configureTestingModule({});
    announce = jest.spyOn(TestBed.inject(LiveAnnouncer), "announce").mockResolvedValue();
    service = TestBed.inject(StateAnnouncerService);
  });

  it.each([
    ["tokenActiveChanged", true, "Token S-1 is now active."],
    ["tokenActiveChanged", false, "Token S-1 is now deactivated."],
    ["containerActiveChanged", true, "Container S-1 is now active."],
    ["containerActiveChanged", false, "Container S-1 is now deactivated."]
  ] as const)("%s(%s) announces politely", (method, nowActive, message) => {
    service[method]("S-1", nowActive);
    expect(announce).toHaveBeenCalledWith(message, "polite");
  });

  it("announces a reset fail counter", () => {
    service.failCountReset("S-1");
    expect(announce).toHaveBeenCalledWith("Fail counter of token S-1 reset.", "polite");
  });

  it.each([
    [1, "The active state of 1 container was toggled."],
    [3, "The active state of 3 containers was toggled."]
  ])("announces a bulk state toggle of %i containers", (count, message) => {
    service.containersActiveToggled(count);
    expect(announce).toHaveBeenCalledWith(message, "polite");
  });

  it.each([
    [1, true, "Successfully activated 1 token."],
    [3, true, "Successfully activated 3 tokens."],
    [1, false, "Successfully deactivated 1 token."],
    [3, false, "Successfully deactivated 3 tokens."]
  ])("announces that %i tokens were set to active %s", (count, nowActive, message) => {
    service.tokensActiveChanged(count, nowActive);
    expect(announce).toHaveBeenCalledWith(message, "polite");
  });

  it.each([
    ["tokensActiveToggled", 1, "The active state of 1 token was toggled."],
    ["tokensActiveToggled", 3, "The active state of 3 tokens was toggled."],
    ["tokensFailCountReset", 1, "The fail counter of 1 token was reset."],
    ["tokensFailCountReset", 3, "The fail counters of 3 tokens were reset."]
  ] as const)("%s(%i) announces the bulk result", (method, count, message) => {
    service[method](count);
    expect(announce).toHaveBeenCalledWith(message, "polite");
  });
});
