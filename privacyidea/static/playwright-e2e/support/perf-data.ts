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

// Table rows that make cells expensive, for the render cost checks (render-cost.spec.ts): long values without a space
// that overflow their cell, long values with spaces that wrap, about 20 realms, links to users and containers, mixed
// types and states, some empty and null fields and umlauts. Row i is always the same row, so two runs draw the same
// table. The field names follow the response types of the WebUI services (named at each builder); the types themselves
// are not imported, because they pull the Angular services into the e2e build.

type Row = Record<string, unknown>;

// The rows of a list answer: a list, or a dictionary keyed by name for the endpoints that answer with one.
export type ListRows = Row[] | Record<string, unknown>;

const LETTERS = "abcdefghijklmnopqrstuvwxyzäöüßÄÖÜ0123456789";
const WORDS = ["Prüfung", "Schlüssel", "token", "Größe", "überlang", "realm", "Zugriff", "Ausnahme", "Ölfeld", "login"];

// A value of `length` characters without a space, different per row.
export function longWord(i: number, length = 120): string {
  let word = `row${i}-`;
  for (let k = 0; word.length < length; k++) {
    word += LETTERS[(i * 7 + k * 13) % LETTERS.length];
  }
  return word.slice(0, length);
}

// A sentence of about `length` characters with spaces, different per row.
export function longText(i: number, length = 120): string {
  const words: string[] = [`Zeile ${i}:`];
  for (let k = 0; words.join(" ").length < length; k++) {
    words.push(WORDS[(i + k * 3) % WORDS.length]);
  }
  return words.join(" ");
}

// About 20 realm names, the first one the default realm of the e2e instance.
export function realms(i: number, count = 20): string[] {
  return Array.from({ length: count }, (_, k) => (k === 0 ? "e2e-realm" : `realm-${(i + k) % 40}-${longWord(k, 24)}`));
}

function pick<T>(i: number, values: readonly T[]): T {
  return values[i % values.length];
}

// Every fifth row is short or empty, so the table also draws the empty cells.
function sometimes<T>(i: number, value: T, empty: T): T {
  return i % 5 === 4 ? empty : value;
}

function date(i: number): string {
  const day = String((i % 28) + 1).padStart(2, "0");
  const minute = String(i % 60).padStart(2, "0");
  return `2026-11-${day}T10:${minute}:00.000000+01:00`;
}

function many(n: number, row: (i: number) => Row): Row[] {
  return Array.from({ length: n }, (_, i) => row(i));
}

function byName(n: number, key: (i: number) => string, row: (i: number) => Row): Record<string, Row> {
  return Object.fromEntries(Array.from({ length: n }, (_, i) => [key(i), row(i)]));
}

const TOKEN_TYPES = ["hotp", "totp", "spass", "sms", "email", "push", "webauthn", "passkey", "certificate", "yubikey"];
const ROLLOUT_STATES = ["", "", "clientwait", "enrolled", "pending", "verify", "broken", "failed", "denied"];

export function tokenSerial(i: number): string {
  return `E2EPERF${String(i).padStart(6, "0")}${"0123456789ABCDEF".repeat(6)}`;
}

export function containerSerial(i: number): string {
  return `CONT${String(i).padStart(6, "0")}${"FEDCBA9876543210".repeat(5)}`;
}

// TokenDetails (services/token/token.service.ts), the rows of token/.
export function tokenRow(i: number): Row {
  const assigned = i % 3 !== 2;
  return {
    active: i % 4 !== 3,
    container_serial: sometimes(i, containerSerial(i % 50), ""),
    count: i,
    count_window: 10,
    description: i % 2 === 0 ? longWord(i) : sometimes(i, longText(i), ""),
    failcount: i % 11,
    id: i + 1,
    info: { hashlib: "sha1", tokenkind: "software" },
    locked: i % 9 === 8,
    maxfail: 10,
    otplen: 6,
    realms: realms(i),
    resolver: assigned ? "e2e-users" : "",
    revoked: i % 13 === 12,
    rollout_state: pick(i, ROLLOUT_STATES),
    serial: tokenSerial(i),
    sync_window: 1000,
    tokengroup: [],
    tokentype: pick(i, TOKEN_TYPES),
    user_id: assigned ? String(1000 + (i % 30)) : "",
    user_realm: assigned ? "e2e-realm" : "",
    username: assigned ? `benutzer-${i % 30}-${longWord(i, 40)}` : ""
  };
}

// Challenge (services/token/challenges/challenges.service.ts), the rows of token/challenges/.
export function challengeRow(i: number): Row {
  return {
    challenge: longWord(i, 64),
    data: sometimes(i, longText(i), ""),
    expiration: date(i + 1),
    id: i + 1,
    otp_received: i % 2 === 0,
    otp_valid: i % 3 === 0,
    received_count: i % 4,
    serial: tokenSerial(i % 200),
    timestamp: date(i),
    transaction_id: `${String(i).padStart(20, "0")}`
  };
}

// ContainerDetailData (services/container/container.service.ts), the rows of container/.
export function containerRow(i: number): Row {
  const user = i % 3 !== 2;
  return {
    description: i % 2 === 0 ? longWord(i) : sometimes(i, longText(i), ""),
    info: { registration_state: pick(i, ["registered", "client_wait", undefined]) },
    internal_info_keys: [],
    last_authentication: sometimes(i, date(i), undefined),
    last_synchronization: sometimes(i, date(i + 1), undefined),
    realms: realms(i),
    serial: containerSerial(i),
    states: pick(i, [["active"], ["disabled"], ["active", "lost"], ["damaged"]]),
    template: sometimes(i, `template-${i % 7}`, ""),
    tokens: Array.from({ length: i % 4 }, (_, k) => ({ ...tokenRow(i + k), container_serial: containerSerial(i) })),
    type: pick(i, ["generic", "smartphone", "yubikey"]),
    users: user
      ? [{ user_name: `benutzer-${i % 30}`, user_realm: "e2e-realm", user_resolver: "e2e-users", user_id: "1000" }]
      : [],
    user_name: user ? `benutzer-${i % 30}` : "",
    user_realm: user ? "e2e-realm" : ""
  };
}

// AuditData (services/audit/audit.service.ts), the rows of audit/.
export function auditRow(i: number): Row {
  return {
    action: pick(i, ["POST /validate/check", "GET /token/", "POST /auth", "DELETE /realm/<realm>"]),
    action_detail: sometimes(i, longWord(i), ""),
    administrator: sometimes(i, "admin", ""),
    authentication: pick(i, ["ACCEPT", "REJECT", "CHALLENGE", ""]),
    client: `192.168.${i % 256}.${(i * 7) % 256}`,
    container_serial: sometimes(i, containerSerial(i % 50), ""),
    container_type: sometimes(i, "generic", ""),
    date: date(i),
    duration: (i % 100) / 10,
    info: i % 2 === 0 ? longWord(i) : longText(i),
    log_level: "INFO",
    number: i + 1,
    policies: realms(i, 5).join(","),
    privacyidea_server: "pi.example.com",
    realm: "e2e-realm",
    resolver: "e2e-users",
    serial: sometimes(i, tokenSerial(i), ""),
    sig_check: "OK",
    startdate: date(i),
    success: i % 3 !== 0,
    thread_id: String(140000000 + i),
    token_type: pick(i, TOKEN_TYPES),
    user: sometimes(i, `benutzer-${i % 30}`, ""),
    user_agent: sometimes(i, "privacyidea-cp", ""),
    user_agent_version: sometimes(i, "3.14", "")
  };
}

// AuthenticationLogEntry (services/authentication-log/authentication-log.service.ts), the rows of authenticationlog/.
export function authenticationLogRow(i: number): Row {
  return {
    id: i + 1,
    resolver: sometimes(i, "e2e-users", null),
    uid: sometimes(i, String(1000 + (i % 30)), null),
    realm: sometimes(i, "e2e-realm", null),
    username: sometimes(i, `benutzer-${i % 30}-${longWord(i, 40)}`, null),
    user_role: "user",
    event_type: pick(i, ["LOGIN_SUCCESS", "PASSWORD_FAIL", "PIN_FAIL", "CHALLENGE_TRIGGERED", "USER_UNKNOWN"]),
    reasons: i % 2 === 0 ? [] : [longText(i, 60), longWord(i, 60)],
    timestamp: date(i),
    source_ip: `10.0.${i % 256}.${(i * 3) % 256}`,
    peer_ip: `10.0.${i % 256}.1`,
    source_ip_source: sometimes(i, "REMOTE_ADDR", null),
    ip_chain: [{ ip: `10.0.${i % 256}.1`, source: "REMOTE_ADDR", effective: true }],
    client_label: sometimes(i, longWord(i, 60), null),
    client_label_source: sometimes(i, "user_agent", null),
    endpoint: "/validate/check",
    serial: sometimes(i, tokenSerial(i), null),
    transaction_id: sometimes(i, String(i).padStart(20, "0"), null),
    attempt_id: String(i),
    other_info: i % 2 === 0 ? { info: longText(i) } : null,
    conditional_access_outcomes: null
  };
}

// LockedUserEntry (services/conditional-access-state/conditional-access-state.service.ts), the rows of
// conditionalaccess/lock/users.
export function lockedUserRow(i: number): Row {
  const permanent = i % 3 === 0;
  return {
    resolver: "e2e-users",
    uid: String(1000 + i),
    realm: "e2e-realm",
    username: `benutzer-${i}-${longWord(i, 60)}`,
    permanent,
    lock_expires_at: permanent ? null : date(i + 1),
    seconds_remaining: permanent ? null : 3600 + i,
    lock_cause: pick(i, ["POLICY", "MANUAL"]),
    locked_at: date(i),
    user_role: "user",
    error_message: sometimes(i, longText(i), null)
  };
}

// BlocklistEntry (services/conditional-access-state/conditional-access-state.service.ts), conditionalaccess/blocklist.
export function blocklistRow(i: number): Row {
  const permanent = i % 3 === 0;
  return {
    identifier: `10.${i % 256}.${(i * 5) % 256}.${(i * 11) % 256}`,
    permanent,
    block_expires_at: permanent ? null : date(i + 1),
    seconds_remaining: permanent ? null : 3600 + i,
    block_cause: pick(i, ["POLICY", "MANUAL"]),
    blocked_at: date(i),
    error_message: sometimes(i, longWord(i), null)
  };
}

// Realms (services/realm/realm.service.ts), the dictionary of realm/.
export function realmsByName(n: number): Record<string, Row> {
  return byName(
    n,
    (i) => (i === 0 ? "e2e-realm" : `realm-${i}-${longWord(i, 60)}`),
    (i) => ({
      default: i === 0,
      id: i + 1,
      option: "",
      resolver: Array.from({ length: (i % 4) + 1 }, (_, k) => ({
        name: k === 0 ? "e2e-users" : `resolver-${k}-${longWord(i + k, 40)}`,
        node: "",
        type: pick(k, ["passwdresolver", "ldapresolver", "sqlresolver"]),
        priority: k === 0 ? null : k
      }))
    })
  );
}

// Resolvers (services/resolver/resolver.service.ts), the dictionary of resolver/.
export function resolversByName(n: number): Record<string, Row> {
  const name = (i: number) => `resolver-${i}-${longWord(i, 60)}`;
  return byName(n, name, (i) => ({
    censor_keys: [],
    data: { fileName: `/etc/${longWord(i, 80)}`, Editable: i % 2 === 0 },
    resolvername: name(i),
    type: pick(i, ["passwdresolver", "ldapresolver", "sqlresolver", "scimresolver", "httpresolver"])
  }));
}

// PolicyDetail (services/policies/policies.service.ts), the rows of policy/.
export function policyRow(i: number): Row {
  return {
    action: { [longWord(i, 40)]: true, otppin: "userstore", [`hinweis_${i}`]: longText(i) },
    active: i % 4 !== 3,
    adminrealm: sometimes(i, realms(i, 3), []),
    adminuser: [],
    check_all_resolvers: false,
    client: sometimes(i, [`10.0.${i % 256}.0/24`], []),
    conditions: [],
    description: i % 2 === 0 ? longWord(i) : sometimes(i, longText(i), null),
    name: `policy-${i}-${longWord(i, 50)}`,
    pinode: [],
    priority: (i % 10) + 1,
    realm: realms(i),
    resolver: sometimes(i, ["e2e-users"], []),
    scope: pick(i, ["admin", "user", "authentication", "enrollment", "webui", "authorization"]),
    time: "",
    user: sometimes(i, [`benutzer-${i % 30}`], []),
    user_agents: [],
    user_case_insensitive: false
  };
}

// ConditionalAccessPolicy (services/conditional-access/conditional-access-policy.service.ts), conditionalaccess/policy.
export function conditionalAccessRow(i: number): Row {
  return {
    id: i + 1,
    name: `ca-policy-${i}-${longWord(i, 60)}`,
    time_window_seconds: 600,
    enabled: i % 3 !== 2,
    dry_run: i % 2 === 0,
    priority: (i % 10) + 1,
    target: pick(i, ["user", "source_ip"]),
    count_mode: pick(i, ["PER_REQUEST", "PER_ATTEMPT", "DISTINCT_USERS"]),
    reset_on_success: i % 2 === 1,
    enforced_since: null,
    counter_types_to_track: ["PASSWORD_FAIL", "PIN_FAIL", "MFA_FAIL"],
    stages: [
      {
        id: i * 2 + 1,
        name: sometimes(i, longText(i, 60), null),
        error_message: sometimes(i, longWord(i), null),
        failure_threshold: 5,
        actions: [{ id: i * 2 + 1, action_type: pick(i, ["LOCK_USER", "BLOCK_IP", "DENY"]), action_value: 600 }]
      }
    ],
    conditions: [{ condition_type: "USER_REALM", operator: "IN", value: realms(i) }]
  };
}

// MachineResolvers (services/machine-resolver/machine-resolver.service.ts), the dictionary of machineresolver/.
export function machineResolversByName(n: number): Record<string, Row> {
  const name = (i: number) => `machines-${i}-${longWord(i, 60)}`;
  return byName(n, name, (i) => ({
    resolvername: name(i),
    type: pick(i, ["hosts", "ldap"]),
    data: { resolver: name(i), type: pick(i, ["hosts", "ldap"]), filename: `/etc/${longWord(i, 80)}` }
  }));
}

// PeriodicTask (services/periodic-task/periodic-task.service.ts), the rows of periodictask/.
export function periodicTaskRow(i: number): Row {
  return {
    id: i + 1,
    name: `task-${i}-${longWord(i, 60)}`,
    active: i % 3 !== 2,
    interval: "*/5 * * * *",
    nodes: [`node-${i % 3}`, longWord(i, 30)],
    taskmodule: pick(i, ["SimpleStats", "EventCounter"]),
    retry_if_failed: i % 2 === 0,
    last_update: date(i),
    ordering: i % 10,
    options: { total_tokens: "True", [`hinweis_${i}`]: longText(i) },
    last_runs: { [`node-${i % 3}`]: date(i) }
  };
}

// ClientsDict (services/clients/clients.service.ts), client/: `n` clients in groups of up to five per application.
export function clientsByApplication(n: number): Record<string, Row[]> {
  const dict: Record<string, Row[]> = {};
  for (let i = 0; i < n; i++) {
    const application = `application-${Math.floor(i / 5)}-${longWord(Math.floor(i / 5), 40)}`;
    (dict[application] ??= []).push({
      hostname: sometimes(i, `host-${i}-${longWord(i, 60)}`, null),
      ip: `172.16.${i % 256}.${(i * 3) % 256}`,
      lastseen: sometimes(i, date(i), null),
      application
    });
  }
  return dict;
}

// UserData (services/user/user.service.ts), the rows of user/.
export function userRow(i: number): Row {
  return {
    description: i % 2 === 0 ? longWord(i) : sometimes(i, longText(i), ""),
    editable: false,
    email: sometimes(i, `benutzer.${i}@${longWord(i, 40)}.example.com`, ""),
    givenname: pick(i, ["Jürgen", "Ölaf", "Anna", "Zoë", ""]),
    mobile: sometimes(i, `+49 170 ${String(i).padStart(7, "0")}`, ""),
    phone: sometimes(i, `+49 30 ${String(i).padStart(7, "0")}`, ""),
    resolver: "e2e-users",
    surname: pick(i, ["Müller", "Groß", longWord(i, 60), ""]),
    userid: String(1000 + i),
    username: `benutzer-${i}-${longWord(i, 40)}`
  };
}

// EventHandler (services/event/event.service.ts), the rows of event/.
export function eventRow(i: number): Row {
  return {
    id: i + 1,
    name: `event-${i}-${longWord(i, 60)}`,
    active: i % 3 !== 2,
    handlermodule: pick(i, ["UserNotification", "Token", "Script", "Federation", "Logging"]),
    ordering: i % 10,
    position: pick(i, ["post", "pre"]),
    abort_on_error: i % 2 === 0,
    event: [pick(i, ["validate_check", "token_init", "auth"]), longWord(i, 40)],
    action: pick(i, ["sendmail", "delete", "set description"]),
    options: i % 5 === 4 ? null : { body: longText(i), subject: longWord(i, 80) },
    conditions: { realm: realms(i, 5).join(","), [`hinweis_${i}`]: longWord(i, 60) }
  };
}

// Machine (services/machine/machine.service.ts), the rows of machine/.
export function machineRow(i: number): Row {
  return {
    hostname: [`host-${i}-${longWord(i, 60)}`, `alias-${i}.example.com`],
    id: i + 1,
    ip: `192.168.${i % 256}.${(i * 7) % 256}`,
    resolver_name: `machines-${i % 5}`
  };
}

// ApiClient (services/api-client/api-client.service.ts), the rows of clients/.
export function apiClientRow(i: number): Row {
  return {
    id: `client-${i}-${longWord(i, 40)}`,
    display_name: i % 2 === 0 ? longWord(i) : longText(i),
    client_type: pick(i, ["credential_provider", "keycloak", "generic"]),
    key_id: longWord(i + 1, 32),
    status: pick(i, ["active", "suspended"]),
    created_at: date(i),
    last_used_at: sometimes(i, date(i + 1), null)
  };
}

// SmtpServers (services/smtp/smtp.service.ts), the dictionary of smtpserver/.
export function smtpServersByName(n: number): Record<string, Row> {
  const name = (i: number) => `smtp-${i}-${longWord(i, 60)}`;
  return byName(n, name, (i) => ({
    identifier: name(i),
    server: `mail-${i}.${longWord(i, 40)}.example.com`,
    port: 587,
    timeout: 10,
    sender: `privacyidea-${i}@example.com`,
    username: sometimes(i, `smtp-${i}`, ""),
    description: i % 2 === 0 ? longWord(i) : sometimes(i, longText(i), ""),
    tls: i % 2 === 0,
    enqueue_job: false,
    smime: false,
    dont_send_on_error: false
  }));
}

// RadiusServers (services/radius-server/radius-server.service.ts), the dictionary of radiusserver/.
export function radiusServersByName(n: number): Record<string, Row> {
  const name = (i: number) => `radius-${i}-${longWord(i, 60)}`;
  return byName(n, name, (i) => ({
    identifier: name(i),
    server: `radius-${i}.${longWord(i, 40)}.example.com`,
    port: 1812,
    timeout: 5,
    retries: 3,
    secret: "",
    description: i % 2 === 0 ? longWord(i) : sometimes(i, longText(i), ""),
    options: { message_authenticator: i % 2 === 0 }
  }));
}

// SmsGateway (services/sms-gateway/sms-gateway.service.ts), the rows of smsgateway/.
export function smsGatewayRow(i: number): Row {
  return {
    id: i + 1,
    name: `sms-${i}-${longWord(i, 60)}`,
    description: i % 2 === 0 ? longWord(i) : sometimes(i, longText(i), ""),
    providermodule: pick(i, [
      "privacyidea.lib.smsprovider.HttpSMSProvider.HttpSMSProvider",
      "privacyidea.lib.smsprovider.SmtpSMSProvider.SmtpSMSProvider"
    ]),
    options: { URL: `https://${longWord(i, 80)}.example.com/send`, HTTP_METHOD: "POST" },
    headers: {},
    secret_options: [],
    secret_headers: []
  };
}

// PrivacyideaServers (services/privacyidea-server/privacyidea-server.service.ts), the dictionary of privacyideaserver/.
export function privacyideaServersByName(n: number): Record<string, Row> {
  const name = (i: number) => `pi-${i}-${longWord(i, 60)}`;
  return byName(n, name, (i) => ({
    identifier: name(i),
    id: String(i + 1),
    name: name(i),
    url: `https://${longWord(i, 80)}.example.com/`,
    tls: i % 2 === 0,
    description: i % 2 === 0 ? longWord(i) : sometimes(i, longText(i), "")
  }));
}

// CaConnector (services/ca-connector/ca-connector.service.ts), the rows of caconnector/.
export function caConnectorRow(i: number): Row {
  return {
    connectorname: `ca-${i}-${longWord(i, 60)}`,
    type: pick(i, ["local", "microsoft"]),
    data: { cakey: `/etc/ca/${longWord(i, 80)}.pem`, cacert: `/etc/ca/${longWord(i + 1, 80)}.pem`, port: 8080 }
  };
}

// Tokengroups (services/tokengroup/tokengroup.service.ts), the dictionary of tokengroup/.
export function tokengroupsByName(n: number): Record<string, Row> {
  return byName(
    n,
    (i) => `group-${i}-${longWord(i, 60)}`,
    (i) => ({ description: i % 2 === 0 ? longWord(i) : sometimes(i, longText(i), ""), id: i + 1 })
  );
}

// ServiceIds (services/service-id/service-id.service.ts), the dictionary of serviceid/.
export function serviceIdsByName(n: number): Record<string, Row> {
  return byName(
    n,
    (i) => `service-${i}-${longWord(i, 60)}`,
    (i) => ({ description: i % 2 === 0 ? longWord(i) : sometimes(i, longText(i), ""), id: i + 1 })
  );
}

// ContainerTemplate (services/container/container.service.ts), the rows of container/templates.
export function containerTemplateRow(i: number): Row {
  return {
    container_type: pick(i, ["generic", "smartphone", "yubikey"]),
    default: i === 0,
    name: `template-${i}-${longWord(i, 60)}`,
    template_options: {
      tokens: Array.from({ length: i % 4 }, (_, k) => ({ type: pick(i + k, ["hotp", "totp", "push"]), user: k === 0 }))
    }
  };
}

// The rows of each table page (the names of routes.ts) for `n` entries.
export const TABLE_ROWS_FOR: Record<string, (n: number) => ListRows> = {
  tokens: (n) => many(n, tokenRow),
  challenges: (n) => many(n, challengeRow),
  containers: (n) => many(n, containerRow),
  "container templates": (n) => many(n, containerTemplateRow),
  users: (n) => many(n, userRow),
  realms: (n) => realmsByName(n),
  resolvers: (n) => resolversByName(n),
  policies: (n) => many(n, policyRow),
  "conditional access": (n) => many(n, conditionalAccessRow),
  "api clients": (n) => many(n, apiClientRow),
  events: (n) => many(n, eventRow),
  machines: (n) => many(n, machineRow),
  "machine resolvers": (n) => machineResolversByName(n),
  "periodic tasks": (n) => many(n, periodicTaskRow),
  audit: (n) => many(n, auditRow),
  "authentication log": (n) => many(n, authenticationLogRow),
  clients: (n) => clientsByApplication(n),
  "locked users": (n) => many(n, lockedUserRow),
  blocklist: (n) => many(n, blocklistRow),
  "smtp servers": (n) => smtpServersByName(n),
  "radius servers": (n) => radiusServersByName(n),
  "sms gateways": (n) => many(n, smsGatewayRow),
  "privacyidea servers": (n) => privacyideaServersByName(n),
  "ca connectors": (n) => many(n, caConnectorRow),
  tokengroups: (n) => tokengroupsByName(n),
  "service ids": (n) => serviceIdsByName(n)
};
