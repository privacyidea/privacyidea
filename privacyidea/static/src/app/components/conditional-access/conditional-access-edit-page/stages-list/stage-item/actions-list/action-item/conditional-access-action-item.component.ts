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

import { Component, computed, inject, input, linkedSignal, output } from "@angular/core";
import { FieldTree } from "@angular/forms/signals";
import { MatButtonModule } from "@angular/material/button";
import { MatCheckboxModule } from "@angular/material/checkbox";
import { MatExpansionModule } from "@angular/material/expansion";
import { MatFormFieldModule } from "@angular/material/form-field";
import { MatIconModule } from "@angular/material/icon";
import { MatInputModule } from "@angular/material/input";
import { MatSelectModule } from "@angular/material/select";
import { AuthService, AuthServiceInterface } from "@services/auth/auth.service";
import { DURATION_UNIT_FACTORS, DurationUnit, largestWholeDurationUnit } from "@utils/duration-unit.utils";
import { CA_ERR } from "@services/conditional-access/conditional-access-policy-form";
import {
  ConditionalAccessPolicyService,
  ConditionalAccessPolicyServiceInterface,
  ConditionalAccessActionType,
  ConditionalAccessStageAction,
  ConditionalAccessTarget,
  parseActionDurationSeconds,
  STANDING_DECISION_ACTIONS,
  TokenTypeRestriction
} from "@services/conditional-access/conditional-access-policy.service";
import { SmtpService, SmtpServiceInterface } from "@services/smtp/smtp.service";
import { WebhookService, WebhookServiceInterface } from "@services/webhook/webhook.service";
import { InfoHintComponent } from "@components/shared/info-hint/info-hint.component";

// One-line explanation of what each action does, shown under the action select.
const ACTION_DESCRIPTIONS: Record<ConditionalAccessActionType, string> = {
  LOCK_USER: $localize`:@@conditionalAccess.temporarilyLockUserOut:Temporarily lock the user out for the duration below.`,
  PERMANENT_LOCK_USER: $localize`:@@conditionalAccess.lockUserOutUntil:Lock the user out until an administrator unlocks them.`,
  BLOCK_IP: $localize`:@@conditionalAccess.temporarilyBlockRequestS:Temporarily block the request's source IP for the duration below.`,
  PERMANENT_BLOCK_IP: $localize`:@@conditionalAccess.blockRequestSSource:Block the request's source IP until an administrator unblocks it.`,
  EMAIL_ADMIN: $localize`:@@conditionalAccess.sendNotificationEmailAdmin:Send a notification email to an admin recipient group.`,
  EMAIL_USER: $localize`:@@conditionalAccess.sendNotificationEmailAffected:Send a notification email to the affected user.`,
  DENY: $localize`:@@conditionalAccess.rejectRequestClearsItself:Reject the request; it clears itself as failures age out of the window.`,
  RESTRICT_TOKEN_TYPES: $localize`:@@conditionalAccess.restrictTokenTypesDescription:Limit the token types that take part in the authentication. Other tokens are left out before any challenge or OTP check.`,
  WEBHOOK: $localize`:@@conditionalAccess.fireConfiguredWebhook:Fire a configured webhook, to notify another system such as a SIEM.`
};

// How a given action type's action_value is edited:
// - "duration": a single integer (seconds), written as a plain number. The object form carrying
//   duration_seconds is also accepted on read, because a policy written through the API may use it.
// - "email": a JSON object with the fields listed in EMAIL_FIELDS.
// - "webhook": a JSON object naming the webhook definition to fire, plus an optional payload template.
// - "token_types": a TokenTypeRestriction, the filter mode plus the token types it names.
// - "none": the action takes no value (stored as null).
type ActionValueMode = "duration" | "email" | "webhook" | "token_types" | "none";

interface EmailField {
  key: string;
  label: string;
  // "smtp" is a select over the configured SMTP server identifiers fetched from the backend;
  // "select" is one over the field's own fixed options.
  kind: "text" | "textarea" | "select" | "smtp";
  options?: readonly string[];
  onlyAdmin?: boolean;
  rows?: number;
  hint?: string;
  // Renders the hint in the error colour, for a hint that reports a problem rather than explaining the field.
  hintWarn?: boolean;
}

// Shown for the identifier when it must stay a free-text input because this admin lacks the right
// to list configured servers (see emailFields).
const SMTP_TEXT_HINT = $localize`:@@conditionalAccess.typeNameListingServers:Type the name: listing the servers needs the smtpserver_read right.`;

// The same fallback for the webhook identifier; /webhook/ requires webhook_read.
const WEBHOOK_TEXT_HINT = $localize`:@@conditionalAccess.typeNameListingWebhooks:Type the name: listing the webhooks needs the webhook_read right.`;

// Order matters for layout: the three short fields come first to share one wrapping row, then the
// wide subject/body textareas flow onto their own rows.
const EMAIL_FIELDS: readonly EmailField[] = [
  {
    key: "smtp_identifier",
    label: $localize`:@@conditionalAccess.smtpServer:SMTP Server`,
    kind: "smtp",
    hint: $localize`:@@conditionalAccess.configuredSmtpServerSends:The configured SMTP server that sends the email.`
  },
  {
    key: "recipient_group",
    label: $localize`:@@conditionalAccess.recipientGroup:Recipient Group`,
    kind: "text",
    onlyAdmin: true,
    hint: $localize`:@@conditionalAccess.adminGroupNotifyE:Admin group to notify, e.g. internal_admins.`
  },
  {
    key: "mimetype",
    label: $localize`:@@conditionalAccess.mimeType:MIME Type`,
    kind: "select",
    options: ["plain", "html"]
  },
  {
    key: "subject",
    label: $localize`:@@conditionalAccess.subject:Subject`,
    kind: "textarea",
    rows: 2,
    hint: $localize`:@@conditionalAccess.plainTextPlaceholdersSee:Plain text with {placeholders}. See the list below.`
  },
  {
    key: "body",
    label: $localize`:@@conditionalAccess.body:Body`,
    kind: "textarea",
    rows: 4,
    hint: $localize`:@@conditionalAccess.supportsPlaceholdersSeeList:Supports {placeholders}. See the list below.`
  }
];

// The {tag} substitutions available in the subject/body, matching the render context the engine
// builds (privacyidea/lib/conditional_access/engine.py).
export interface EmailPlaceholder {
  tag: string;
  description: string;
}

const EMAIL_PLACEHOLDERS: readonly EmailPlaceholder[] = [
  {
    tag: "{username}",
    description: $localize`:@@conditionalAccess.loginNameAffectedUser:Login name of the affected user`
  },
  { tag: "{realm}", description: $localize`:@@conditionalAccess.realmUser:Realm of the user` },
  { tag: "{resolver}", description: $localize`:@@conditionalAccess.resolverUser:Resolver of the user` },
  {
    tag: "{client_ip}",
    description: $localize`:@@conditionalAccess.ipAddressRequestCame:IP address the request came from`
  },
  {
    tag: "{count}",
    description: $localize`:@@conditionalAccess.numberMatchingEventsTime:Number of matching events in the time window`
  },
  {
    tag: "{threshold}",
    description: $localize`:@@conditionalAccess.stageSFailureThreshold:The stage's failure threshold`
  },
  {
    tag: "{event_type}",
    description: $localize`:@@conditionalAccess.trackedEventTypeTripped:The tracked event type that tripped the stage`
  },
  { tag: "{stage_id}", description: $localize`:@@conditionalAccess.idStageTriggered:ID of the stage that triggered` },
  { tag: "{policy}", description: $localize`:@@conditionalAccess.namePolicy:Name of the policy` },
  { tag: "{time}", description: $localize`:@@conditionalAccess.timePolicyTrippedUtc:Time the policy tripped (UTC)` },
  { tag: "{email}", description: $localize`:@@conditionalAccess.emailAddressUser:Email address of the user` },
  { tag: "{givenname}", description: $localize`:@@conditionalAccess.givenNameUser:Given name of the user` },
  { tag: "{surname}", description: $localize`:@@conditionalAccess.surnameUser:Surname of the user` }
];

// What a WEBHOOK payload can substitute: the base tags only. {email}, {givenname} and {surname} are
// resolver-backed and fetched lazily by the email action alone (_send_action_email), so a webhook
// payload referencing them would render them unsubstituted.
const WEBHOOK_PLACEHOLDERS: readonly EmailPlaceholder[] = EMAIL_PLACEHOLDERS.filter(
  (placeholder) => !["{email}", "{givenname}", "{surname}"].includes(placeholder.tag)
);

@Component({
  selector: "app-conditional-access-action-item",
  standalone: true,
  imports: [
    MatButtonModule,
    MatCheckboxModule,
    MatExpansionModule,
    MatFormFieldModule,
    MatIconModule,
    MatInputModule,
    MatSelectModule,
    InfoHintComponent
  ],
  templateUrl: "./conditional-access-action-item.component.html",
  styleUrl: "./conditional-access-action-item.component.scss"
})
export class ConditionalAccessActionItemComponent {
  protected readonly policyService: ConditionalAccessPolicyServiceInterface = inject(ConditionalAccessPolicyService);
  private readonly authService: AuthServiceInterface = inject(AuthService);
  private readonly smtpService: SmtpServiceInterface = inject(SmtpService);
  readonly webhookPlaceholders = WEBHOOK_PLACEHOLDERS;

  // The fields of this action in the policy form. The rules that judge it (allowed for the target, in conflict with
  // another action, a value it can act on) live in the form and show here as its errors.
  readonly action = input.required<FieldTree<ConditionalAccessStageAction>>();
  // The whole stage's action list plus this action's place in it, so the picker can grey out the types
  // another action already occupies and this action can say why it collides with one of them.
  readonly siblingActions = input<ConditionalAccessStageAction[]>([]);
  readonly actionIndex = input<number>(0);
  readonly target = input<ConditionalAccessTarget>("user");
  readonly removeAction = output<void>();

  readonly emailPlaceholders = EMAIL_PLACEHOLDERS;
  // Whether the configured webhooks can be listed: /webhook/ requires webhook_read, so without it
  // the list is never fetched (see WebhookService) and the identifier falls back to a free-text input
  // carrying WEBHOOK_TEXT_HINT - the same treatment the SMTP identifier gets.
  readonly webhooksListable = computed<boolean>(() => this.authService.actionAllowed("webhook_read"));

  // The action as stored; its edits go through patch(), which writes the same model the form rules read.
  protected readonly current = computed(() => this.action()().value());
  private readonly errors = computed(() => this.action()().errors());

  readonly actionDescription = computed<string>(() => ACTION_DESCRIPTIONS[this.current().action_type] ?? "");

  // Whether the configured SMTP servers can be listed for the identifier field: /smtpserver/ requires
  // smtpserver_read, so without it the list is never fetched (see SmtpService); the email actions stay
  // offered either way, with the identifier falling back to a free-text input carrying
  // SMTP_TEXT_HINT so the admin sees why there is nothing to pick from.
  readonly smtpServersListable = computed<boolean>(() => this.authService.actionAllowed("smtpserver_read"));

  // Action types offered for the current target (see /targets); the currently-selected type is
  // always included so a stale, now-incompatible action stays visible in the select instead of
  // being dropped on the next save.
  readonly allowedActionTypes = computed<ConditionalAccessActionType[]>(() => {
    const allowed = this.policyService.actionsForTarget(this.target());
    const current = this.current().action_type;
    return allowed.includes(current) ? allowed : [...allowed, current];
  });

  // Whether the selected action is valid for the current target. Changing the target can leave a stale,
  // now-incompatible action (e.g. LOCK_USER after switching to source_ip); it is flagged so it's fixed before the
  // backend 400s. While the allowed list is still loading the form cannot judge and lets the action pass.
  readonly isActionAllowedForTarget = computed<boolean>(
    () => !this.errors().some((error) => error.kind === CA_ERR.stageActionNotAllowed)
  );

  // The types this action may not switch to: taken by another action on the same stage, or mutually
  // exclusive with one. This action's own index is excluded, so its current type is never disabled.
  readonly disabledActionTypes = computed<Set<ConditionalAccessActionType>>(() =>
    this.policyService.unavailableActionTypes(this.siblingActions(), this.target(), this.actionIndex())
  );

  // Why this action collides with an earlier one on the same stage, or empty when it does not. The backend rejects both
  // shapes (_validate_stage_action_combination), so it is flagged here rather than left to the save.
  readonly conflictMessage = computed<string>(
    () => this.errors().find((error) => error.kind === CA_ERR.stageActionConflict)?.message ?? ""
  );

  // Effective checkbox state; when the action carries no explicit value, the display mirrors the
  // server's action-aware default, where the standing verdicts (DENY, RESTRICT_TOKEN_TYPES) re-trigger and the
  // lock/email/block effects fire once at the threshold.
  readonly retriggerChecked = computed<boolean>(() => {
    const action = this.current();
    if (action.retrigger_above_threshold != null) {
      return action.retrigger_above_threshold;
    }
    return STANDING_DECISION_ACTIONS.includes(action.action_type);
  });

  readonly valueMode = computed<ActionValueMode>(() =>
    ConditionalAccessActionItemComponent.modeFor(this.current().action_type)
  );

  // What is missing from this action's value, or null when the backend would accept it. Shown next to the
  // field so the admin fixes it here rather than reading a 400 after saving; the edit page gates Save on the
  // same rule (see actionValuesValid).
  readonly actionValueError = computed<string | null>(
    () => this.errors().find((error) => error.kind === CA_ERR.stageActionValue)?.message ?? null
  );

  readonly emailFields = computed<EmailField[]>(() => {
    const isAdmin = this.current().action_type === "EMAIL_ADMIN";
    const fields = EMAIL_FIELDS.filter((field) => isAdmin || !field.onlyAdmin);
    if (this.smtpServersListable()) {
      return fields;
    }
    // With no list to pick from, the identifier stays a plain input the admin can type a server
    // name into, and the hint explains why the configured ones are not offered.
    return fields.map((field) =>
      field.kind === "smtp" ? { ...field, kind: "text", hint: SMTP_TEXT_HINT, hintWarn: true } : field
    );
  });

  // The identifiers of the configured SMTP servers, from /smtpserver/ (see SmtpService).
  readonly smtpIdentifiers = computed<string[]>(() =>
    this.smtpService.smtpServers().map((server) => server.identifier)
  );

  // Nothing can be said about the servers while the request is in flight; since a template prefills
  // its email action expanded, without this the "none configured" hint flashes on the create page.
  readonly smtpServersLoading = computed<boolean>(() => this.smtpService.smtpServerResource.isLoading());

  // Options of the SMTP server select: the configured identifiers plus the one the action already
  // carries when not among them, so mat-select does not render a blank trigger for an option-less
  // value the admin needs to see.
  readonly smtpOptions = computed<string[]>(() => {
    const identifiers = this.smtpIdentifiers();
    const current = this.emailFieldValue("smtp_identifier");
    return current && !identifiers.includes(current) ? [...identifiers, current] : identifiers;
  });

  // Stored identifier when it names a server that is no longer configured (deleted or renamed), in
  // which case the engine finds no server and skips the email (_send_action_email), so it is
  // flagged rather than left looking valid; judged only against a non-empty list, since until
  // /smtpserver/ has answered, calling the stored one gone would be a guess.
  readonly staleSmtpIdentifier = computed<string>(() => {
    const identifiers = this.smtpIdentifiers();
    const current = this.emailFieldValue("smtp_identifier");
    return identifiers.length > 0 && !identifiers.includes(current) ? current : "";
  });
  // Options of the webhook select: the configured identifiers plus the one the action already carries
  // when not among them, so mat-select does not render a blank trigger for a value the admin needs to see.
  readonly webhookOptions = computed<string[]>(() => {
    const identifiers = this.webhookIdentifiers();
    const current = this.webhookFieldValue("webhook");
    return current && !identifiers.includes(current) ? [...identifiers, current] : identifiers;
  });

  // Stored identifier naming a webhook that is no longer configured, in which case fire_webhook() finds
  // nothing and the action is skipped with a log line; judged only against a non-empty list, since until
  // /webhook/ has answered, calling the stored one gone would be a guess.
  readonly staleWebhookIdentifier = computed<string>(() => {
    const identifiers = this.webhookIdentifiers();
    const current = this.webhookFieldValue("webhook");
    return identifiers.length > 0 && !identifiers.includes(current) ? current : "";
  });
  readonly webhookTextHint = WEBHOOK_TEXT_HINT;
  private readonly webhookService: WebhookServiceInterface = inject(WebhookService);

  readonly webhookIdentifiers = computed<string[]>(() => this.webhookService.webhookIdentifiers());

  // Nothing can be said about the webhooks while the request is in flight.
  readonly webhooksLoading = computed<boolean>(() => this.webhookService.webhookResource.isLoading());

  private static modeFor(actionType: ConditionalAccessActionType): ActionValueMode {
    if (actionType === "LOCK_USER" || actionType === "BLOCK_IP") {
      return "duration";
    }
    if (actionType === "EMAIL_ADMIN" || actionType === "EMAIL_USER") {
      return "email";
    }
    if (actionType === "WEBHOOK") {
      return "webhook";
    }
    if (actionType === "RESTRICT_TOKEN_TYPES") {
      return "token_types";
    }
    return "none";
  }

  private emailValue(): Record<string, unknown> {
    const value = this.current().action_value;
    return value && typeof value === "object" && !Array.isArray(value) ? (value as Record<string, unknown>) : {};
  }

  // Starts in the coarsest unit the stored duration is a whole number of, and keeps the unit the admin works in while
  // the duration is the one this item emitted - so typing "60" in seconds does not flip the field to "1" minute.
  // Any other duration, e.g. once the list (tracked by index) reuses this item for another action, picks the unit
  // afresh.
  readonly durationUnit = linkedSignal<number | null, DurationUnit>({
    source: () => this.durationSeconds(),
    computation: (seconds, previous) => {
      const unit = previous?.value;
      if (unit && (seconds == null || seconds === this.emittedDurationSeconds)) {
        return unit;
      }
      return seconds == null ? "seconds" : largestWholeDurationUnit(seconds);
    }
  });
  private emittedDurationSeconds: number | null = null;

  // The raw stored duration in seconds, or null if unset/invalid. Every shape the backend accepts is read,
  // not just the bare number this editor writes, so a duration set through the API renders in the field
  // instead of looking empty.
  private durationSeconds(): number | null {
    return parseActionDurationSeconds(this.current().action_value);
  }

  // Display value in the currently selected unit.
  durationValue(): string {
    const seconds = this.durationSeconds();
    if (seconds == null) {
      return "";
    }
    return String(seconds / DURATION_UNIT_FACTORS[this.durationUnit()]);
  }

  emailFieldValue(key: string): string {
    const value = this.emailValue()[key];
    if (value == null) {
      return key === "mimetype" ? "plain" : "";
    }
    return String(value);
  }

  private patch(partial: Partial<ConditionalAccessStageAction>): void {
    this.action()().value.update((action) => ({ ...action, ...partial }));
  }

  onActionTypeChange(actionType: ConditionalAccessActionType): void {
    // A value shaped for the previous mode is meaningless in a different one, so it resets when the
    // mode changes (e.g. switching an email object to a duration).
    const mode = ConditionalAccessActionItemComponent.modeFor(actionType);
    if (mode === "token_types" && mode !== this.valueMode()) {
      this.patch({ action_type: actionType, action_value: this.defaultRestriction("allow") });
    } else if (mode !== this.valueMode()) {
      this.patch({ action_type: actionType, action_value: null });
    } else {
      this.patch({ action_type: actionType });
    }
  }

  onDurationInput(text: string): void {
    const trimmed = text.trim();
    if (!trimmed) {
      this.patch({ action_value: null });
      return;
    }
    const parsed = parseInt(trimmed, 10);
    const seconds = Number.isNaN(parsed) ? null : parsed * DURATION_UNIT_FACTORS[this.durationUnit()];
    this.emitDuration(seconds);
  }

  onDurationUnitChange(unit: DurationUnit): void {
    // Keeps the entered number and re-interprets it in the new unit, matching the policy
    // time-window selector.
    const current = this.durationValue();
    this.durationUnit.set(unit);
    const parsed = parseInt(current, 10);
    if (!Number.isNaN(parsed)) {
      this.emitDuration(parsed * DURATION_UNIT_FACTORS[unit]);
    }
  }

  private emitDuration(seconds: number | null): void {
    this.emittedDurationSeconds = seconds;
    this.patch({ action_value: seconds });
  }

  webhookFieldValue(key: string): string {
    const value = this.emailValue()[key];
    return value == null ? "" : String(value);
  }

  onWebhookFieldInput(key: string, value: string): void {
    const next = { ...this.emailValue() };
    // An emptied field is dropped so the stored object stays minimal; an absent payload means
    // "send the webhook's own default_payload".
    if (value === "") {
      delete next[key];
    } else {
      next[key] = value;
    }
    this.patch({ action_value: Object.keys(next).length > 0 ? next : null });
  }

  onEmailFieldInput(key: string, value: string): void {
    const next = { ...this.emailValue() };
    // mimetype always carries a value (defaults to "plain"); other empty fields are dropped so the
    // stored object stays minimal.
    if (value === "" && key !== "mimetype") {
      delete next[key];
    } else {
      next[key] = value;
    }
    this.patch({ action_value: Object.keys(next).length > 0 ? next : null });
  }

  // The stored restriction, with "allow" and no token types for a value that is not one yet.
  readonly restriction = computed<TokenTypeRestriction>(() => {
    const value = this.emailValue();
    return {
      mode: value["mode"] === "exclude" ? "exclude" : "allow",
      token_types: Array.isArray(value["token_types"]) ? (value["token_types"] as string[]) : []
    };
  });

  // The registered token types, plus any stored type that is no longer registered, so it stays visible.
  readonly tokenTypeOptions = computed<string[]>(() => [
    ...new Set([...this.policyService.tokenTypes(), ...this.restriction().token_types])
  ]);

  // "Allow only selected types" starts with every token type selected, "Exclude selected types" with none.
  private defaultRestriction(mode: TokenTypeRestriction["mode"]): TokenTypeRestriction {
    return { mode, token_types: mode === "allow" ? [...this.policyService.tokenTypes()] : [] };
  }

  onRestrictionModeChange(mode: TokenTypeRestriction["mode"]): void {
    this.patch({ action_value: this.defaultRestriction(mode) });
  }

  onRestrictionTokenTypesChange(tokenTypes: string[]): void {
    this.patch({ action_value: { mode: this.restriction().mode, token_types: tokenTypes } });
  }

  onRetriggerChange(checked: boolean): void {
    this.patch({ retrigger_above_threshold: checked });
  }

  onRemoveAction(): void {
    this.removeAction.emit();
  }
}
