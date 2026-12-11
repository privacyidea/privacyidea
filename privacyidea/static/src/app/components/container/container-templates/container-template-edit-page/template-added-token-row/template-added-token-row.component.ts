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

import { isTrue } from "@utils/parse-boolean-value";
import {
  afterNextRender,
  Component,
  computed,
  ElementRef,
  inject,
  Injector,
  input,
  linkedSignal,
  output,
  viewChild
} from "@angular/core";
import { form, FormField } from "@angular/forms/signals";
import { MatButtonModule } from "@angular/material/button";
import { MatCheckboxModule } from "@angular/material/checkbox";
import { MatExpansionModule, MatExpansionPanel } from "@angular/material/expansion";
import { MatIconModule } from "@angular/material/icon";
import { TokenEnrollmentData, TokenEnrollmentPayload } from "@app/mappers/token-api-payload/_token-api-payload.mapper";
import { getTokenApiPayloadMapper } from "@app/mappers/token-api-payload/token-api-payload-mapper-registry";
import {
  EnrollTokenTypeSwitchComponent
} from "@components/shared/enroll-token-type-switch/enroll-token-type-switch.component";
import { ENROLL_FORM_FIELD_OPTIONS } from "@components/token/token-enrollment/token-enrollment.constants";
import { focusFirstInvalid } from "@utils/form-state.utils";
import { tokenTypes } from "@utils/token.utils";

@Component({
  selector: "app-template-added-token-row",
  standalone: true,
  imports: [
    MatIconModule,
    MatButtonModule,
    MatCheckboxModule,
    MatExpansionModule,
    FormField,
    EnrollTokenTypeSwitchComponent
  ],
  templateUrl: "./template-added-token-row.component.html",
  styleUrls: ["./template-added-token-row.component.scss"],
  providers: [ENROLL_FORM_FIELD_OPTIONS]
})
export class TemplateAddedTokenRowComponent {
  readonly tokenEnrollmentPayload = input.required<TokenEnrollmentPayload>();
  readonly index = input.required<number>();
  readonly removeToken = output<number>();

  protected readonly enrollSwitch = viewChild(EnrollTokenTypeSwitchComponent);
  private readonly expansionPanel = viewChild(MatExpansionPanel);
  private readonly elementRef = inject(ElementRef);
  private readonly injector = inject(Injector);

  readonly userAssign = linkedSignal(() => isTrue(this.tokenEnrollmentPayload().user));
  readonly userAssignField = form(this.userAssign);
  readonly changePinOnFirstUse = linkedSignal(() => this.tokenEnrollmentPayload().change_pin_on_first_use === true);
  readonly changePinOnFirstUseField = form(this.changePinOnFirstUse);
  // The checkboxes reach the template only at save time, so the page asks the rows for unsaved changes.
  readonly hasCheckboxChanges = computed(() => {
    const payload = this.tokenEnrollmentPayload();
    return (
      this.userAssign() !== isTrue(payload.user) ||
      this.changePinOnFirstUse() !== (payload.change_pin_on_first_use === true)
    );
  });

  readonly tokenTypeDescription = computed(() => {
    const type = this.tokenEnrollmentPayload().type;
    return tokenTypes.find((t) => t.key === type)?.text ?? "";
  });

  readonly tokenEnrollmentData = linkedSignal<TokenEnrollmentPayload, Partial<TokenEnrollmentData> | null>({
    source: this.tokenEnrollmentPayload,
    computation: (payload) => {
      const mapper = getTokenApiPayloadMapper(payload?.type);
      if (!mapper) return null;
      return mapper.fromApiPayload(payload);
    }
  });

  // Pulled by the parent at save time.
  getCurrentPayload(): TokenEnrollmentPayload | null {
    const payload = this.tokenEnrollmentPayload();
    const strategy = this.enrollSwitch()?.currentStrategy();
    const data = this.tokenEnrollmentData();

    if (!strategy || !data) {
      return { ...payload, ...this.templateFlags() };
    }
    const args = strategy.buildEnrollmentArgs({ type: payload.type, ...data });
    if (!args) return null;
    return { ...args.mapper.toApiPayload(args.data), ...this.templateFlags() };
  }

  private templateFlags(): Pick<TokenEnrollmentPayload, "user" | "change_pin_on_first_use"> {
    return { user: this.userAssign(), change_pin_on_first_use: this.changePinOnFirstUse() };
  }

  // Called by the parent body when a save attempt fails:
  // The fields of the token type are touched so that each shows its error, and the first invalid one gets the focus
  // once the panel is open. The focus does not scroll, the smooth scroll below does.
  scrollIntoView(): void {
    const payload = this.tokenEnrollmentPayload();
    const data = this.tokenEnrollmentData();
    this.enrollSwitch()
      ?.currentStrategy()
      ?.markFieldsTouched({ type: payload.type, ...data } as TokenEnrollmentData);
    this.expansionPanel()?.open();
    afterNextRender(
      { read: () => focusFirstInvalid(this.elementRef.nativeElement, { preventScroll: true }) },
      { injector: this.injector }
    );
    this.elementRef.nativeElement.scrollIntoView({ behavior: "smooth", block: "center" });
  }

  emitRemoveToken() {
    if (this.index() >= 0) {
      this.removeToken.emit(this.index());
    }
  }
}
