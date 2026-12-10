# Update Notes

## Update from 3.14 to 3.15

* **The job queue has been removed.** privacyIDEA always sends emails directly. Its worker `privacyidea-queue-huey`
  could not start since privacyIDEA 3.11, so emails of an SMTP server with *Send mail from job queue* enabled were
  queued but never sent. They are delivered again now. Remove `PI_JOB_QUEUE_CLASS` and every other `PI_JOB_QUEUE_*`
  setting from your `pi.cfg`, they are ignored, and remove any service that runs `privacyidea-queue-huey`. Emails that
  are still waiting in Redis are not sent. The schema update (`pi-manage setup update_db`) removes the `enqueue_job`
  column from the `smtpserver` table, and an imported configuration that still contains the setting is accepted.

* **The Sipgate SMS provider has been removed.** It sent through Sipgate's XML-RPC API, which Sipgate shut down on
  January 1, 2022, so these gateways could not send anymore. An SMS gateway that still uses
  `privacyidea.lib.smsprovider.SipgateSMSProvider.SipgateSMSProvider` is now refused with an error. Delete it, or
  configure the gateway with another provider.

* **Certificate requests in SPKAC format are no longer accepted.** They were produced by the HTML `<keygen>` element on
  the `/certificate` enrollment page, which is removed as well. Browsers dropped `<keygen>` in 2017 (Chrome 57) and 2019
  (Firefox 69). Certificate tokens are enrolled with a PKCS#10 request (PEM), as before.

* **The `/token/init` response of HOTP and TOTP tokens no longer contains `oathurl`.** It was meant for the iOS app
  *OATH Token*, which is no longer available. A Response Mangler event handler that deletes `/detail/oathurl` keeps
  working, but logs a warning until the action is removed.

* **Settings that had no effect have been removed:** `PI_DB_SAFE_STORE` in `pi.cfg` (no effect since 3.13), and the
  token settings *Default Time Shift* of TOTP tokens (`totp.timeShift`), the U2F *AppID* (`u2f.appId`) and
  `webauthn.appid`, which nothing read. Values that are already stored stay in the database and are ignored.

* **The realm filter of `GET /token/` and `GET /container/` now tells three cases apart.** `GET /token/?tokenrealm=*`
  (also `**`) returns only tokens with at least one realm, `tokenrealm=` (empty) only tokens without any realm, and
  without the parameter all tokens as before. The same applies to `container_realm` on `GET /container/`. Scripts that
  send `tokenrealm=*` to mean "all tokens" must omit the parameter.

* **More `pi-manage config` commands exit with status 1 for an unknown name.** These commands exit with status 1 if
  the realm, event or policy does not exist. Before, they printed the error and exited with status 0.

    * `pi-manage config realm set_default`
    * `pi-manage config event enable`, `disable` and `delete`
    * `pi-manage config policy enable`, `disable` and `delete`

  A script that runs one of these commands for an object that does not exist now fails. An example is a script that
  deletes a policy on every run. Make sure that the object exists first, or accept the exit status 1.

* **Audit entries are now written in UTC and marked in the new column `entry_version`.** New entries get the value `2`.
  Older entries keep the local time of the server and the value `NULL`. `GET /audit/`, the CSV download and
  `pi-manage audit dump` return the date of new entries with `+00:00` and older ones unchanged, so scripts that read
  `pidea_audit` see both kinds. The schema update adds the column without rebuilding the table.

  **If your audit log is written to a separate database** (`PI_AUDIT_SQL_URI`), add the column yourself and restart
  the service. Until then, entries are written as before.

  ```
  ALTER TABLE pidea_audit ADD COLUMN entry_version INTEGER;  -- MySQL, MariaDB, PostgreSQL
  ALTER TABLE pidea_audit ADD (entry_version INTEGER);       -- Oracle
  ```

* **These timestamps are now UTC with the offset `+00:00`:** `valid_until` in the challenge response of email, SMS,
  4 Eyes, questionnaire and indexed secret tokens (before: local time without offset), `lastseen` of `GET /client/`
  and `last_seen` of the subscription dashboard (before: `Fri, 01 May 2026 12:34:56 GMT`), and `timestamp` and
  `startdate` of the logger audit module. Check scripts and log parsers that read them.

* **The user cache is emptied once by the schema update.** It refills with the next logins.

* **Email and SMS tokens are no longer resynchronized automatically.** privacyIDEA sends every value itself and moves
  the counter on for each, so the counter of these tokens can not fall behind. A value that matches only in the sync
  window is now refused, and the challenge no longer asks the user to resync the token (`resync_via_multichallenge`).
  The entries `otp1c` and `dueDate` that an earlier version left in the token info are ignored and removed at the next
  successful authentication.

* **The AutoResync of TOTP tokens accepts skipped codes.** The second OTP value no longer has to be the next one. It may
  be later by as many time steps as the time window of the token and the *Auto resync timeout* allow, whichever is
  smaller, six with the default time window of 180 seconds and a time step of 30 seconds. A TOTP token with a short
  time window therefore needs the next value, as before. An OTP value of a TOTP token that was used already no longer
  starts or completes an AutoResync.

* **Policy time ranges over the end of the week or over midnight now apply.** A day range such as `Sat-Mon: 8-18`
  now applies on Saturday, Sunday and Monday. A time range such as `Fri: 22-6` now applies from Friday 22:00 to
  Saturday 06:00: the hours after midnight belong to the day on which the range starts. Before, a day range over the
  end of the week never matched, and a policy whose time contained a range over midnight applied at no time at all.
  These policies take effect right after the update. To find them before the update, read the `time` values in the
  output of `pi-manage config export -t policy`. Start with the `admin` and `authz` scopes. A reversed time range is
  no longer rejected when you save a policy: `Mon-Fri: 18-8` is the night from 18:00 to 08:00, not the day from 08:00
  to 18:00.

* **A new enrollment policy action `push_key_algorithms` lets push tokens use ECDSA keys.** Push tokens can now use
  keys on the curve P-256 (`secp256r1`) in addition to RSA 4096 (`rsa_4096`). The default stays `rsa_4096`, so without
  the policy nothing changes and existing push tokens keep their RSA keys. If you allow `secp256r1`, be aware that a
  node of an older version that handles the second enrollment step creates a broken token, so allow it only after all
  privacyIDEA nodes run 3.15. A push token with an ECDSA key cannot be exported to an older privacyIDEA version. After
  you allow `secp256r1`, do not downgrade to an older version, because its push tokens with ECDSA keys stop working.
  `secp256r1` requires the privacyIDEA Authenticator 4.9.0 or higher. If the policy allows only `secp256r1`,
  older apps cannot enroll. With `passthru` or `passOnNoToken` and `enroll_via_multichallenge` set to `push`, such an
  app leaves a token in the rollout state `clientwait` that blocks the user until an administrator deletes it. Keep
  `rsa_4096` in the policy, or set `passthru_ignore_rollout_state` or `passonnotoken_ignore_rollout_state` to
  `clientwait`. With `clientwait` in one of these actions, the user can log in like a user without a token, but gets no
  new QR code until an administrator deletes the token.

* **The second enrollment step of a push token now refuses an RSA public key that does not have exactly 4096 bits.** The server
  answers with HTTP status 400 and the token stays in the rollout state `clientwait`. Before, any RSA key size was
  accepted. The privacyIDEA Authenticator generates 4096-bit keys. A third-party or custom push client that sends a
  smaller or larger RSA key can no longer enroll, so change it to send 4096 bits. Existing push tokens with other key
  sizes keep working for authentication.

* **The schema update stores the key algorithm of existing push tokens.** After the update, run the schema update
  (`privacyidea-schema-upgrade` or `pi-manage db upgrade`). It stores the token info `key_algorithm` with the value
  `rsa_4096` for each enrolled push token whose smartphone key is an RSA key of exactly 4096 bits, as the privacyIDEA
  Authenticator generates it. Push tokens with another smartphone key, for example from a custom push client, get no
  entry, and the WebUI shows no key algorithm for them. The schema update logs how many push tokens got no entry. To
  find the tokens with the entry, filter the token list with `infokey: key_algorithm infovalue: rsa_4096` or call
  `GET /token/?infokey=key_algorithm&infovalue=rsa_4096`.

* **The WebUI presets the enrollment form from the policies of the selected user.** Before, it could take the hash
  algorithm, OTP length or time step from a policy of another realm, and tokens of realms without such a policy were
  enrolled with that value. They now get the default. If all realms should use the value, set the policy for each
  realm or without a realm.

* **The authentication cache is now peppered.** The `auth_cache` policy hashes the cached credential with `PI_PEPPER`
  from your `pi.cfg` and binds it to the user, realm and resolver, in the database and in the Redis storage. With a
  secret `PI_PEPPER`, a database dump alone no longer allows an offline attack on the cached password hash, and a
  cached hash can neither be used for another user nor as the password of a local administrator. All
  existing cache entries become invalid. In the database, they stay until `pi-manage config authcache cleanup`
  removes them, and a later login of the user can remove them earlier.
  `pi-manage config authcache cleanup --minutes 0` removes all entries at once, so every user authenticates against
  the user store once more. In Redis, they go away when the cache key of the user expires, at the latest. Changing
  `PI_PEPPER` later also invalidates all cache entries.

* **Without policies, own OTP keys can be enrolled in the WebUI again.** If no admin policy exists, administrators,
  and if no user policy exists, users, can enroll HOTP, TOTP, mOTP, daypassword and application specific password
  tokens with an own OTP key. Before, the WebUI forced server-side key generation in that case, because `/auth`
  returned the rights `<type>_force_server_generate`. They are no longer part of the rights without policies. As soon
  as one policy exists in the scope, they apply as before.

  To keep the server-side key generation, set `<type>_force_server_generate` in an admin or user policy. Then the
  scope has an active policy, and administrators or users can do only what the policies of the scope allow. Add the
  other actions that they need to the policies too.

  Without policies, the rights also no longer contain the actions that take a value, like `otp_pin_set_random`,
  `hotp_hashlib` or `sms_gateways`, because only a policy gives them a value. So the WebUI no longer offers to set a
  random PIN, which the server refuses without an `otp_pin_set_random` policy anyway. The previous WebUI now shows the
  OTP length, hash algorithm and time step in the enrollment of HOTP, TOTP and daypassword tokens. Scripts that read
  `rights` from `/auth` see these changes too.

## Update from 3.14 to 3.14.1

If you update from 3.13 to 3.14.1, you can read [UPDATE_FROM_3.13_TO_3.14.1.md](UPDATE_FROM_3.13_TO_3.14.1.md)
instead of this section and the section "Update from 3.13 to 3.14". It holds the notes of both sections, sorted by
topic.

* **Passkey and WebAuthn logins now apply the token's own limits** — A login answered with a credential ID is checked
  like every other authentication: a revoked or disabled token, or one outside its validity period, over its
  failcounter or past its authentication counter limits, is refused, and a successful login increases the token's
  authentication counters. **Check your FIDO2 tokens for a validity period or an authentication limit before
  updating** — these only take effect from this version on.

* **A passkey login without a username needs an unambiguous login name** — Where a realm holds the same login name in
  several resolvers, only the user the realm's resolver order finds first can log in this way; a passkey of another
  user with that name is now refused instead of opening a session for the wrong account. The authentication log
  records `LOGIN_NAME_NOT_UNIQUE`. Logins that name the user, password logins and REMOTE_USER are unchanged.

* **Failed passkey and WebAuthn answers are logged as `CHALLENGE_ANSWERED_FAIL`.** Before, they were logged as
  `MFA_FAIL`, which means a correct first factor and a failed second one, although no first factor is checked for them.
  A conditional-access policy that counts `MFA_FAIL` no longer counts these failures, among them policies created from
  the *MFA Brute-Force* template. Count `CHALLENGE_ANSWERED_FAIL` in a policy that should.

* **Authentication by serial or FIDO2 credential applies the policies of the token owner** — A request to
  `/validate/check` that names a token instead of a user, by `serial` or by the `credential_id` of a passkey or
  WebAuthn token, is matched for the owner of the token, like a request that names the user. Policies restricted to a
  realm, resolver or user apply to these requests as well:

    * By serial: `last_auth`, `disabled_token_types`, `increase_failcounter_on_challenge`, `challenge_text`,
      `push_wait`, the WebAuthn and passkey settings, `auth_max_fail` and `auth_max_success`. The two limits also
      apply to the answer to a challenge and to `otponly`.
    * By FIDO2 credential: `last_auth`, `auth_max_fail` and `auth_max_success`, the limits also for the registration
      that completes an enrollment via multichallenge. A passkey login at `/auth` without a username matches
      `last_auth` for the owner as well.

* **Request header, environment and request data conditions work on the WebUI start page and the push poll** — Before,
  these conditions had no data on the WebUI start page. Header and environment conditions also had no data on the
  poll of the smartphone (`GET /ttype/push`). *Handle Missing Data* decided the result: a policy applied to every
  request (*Condition is true*) or to none (*Condition is false*). With *Raise an error*, the start page and every
  poll returned 403. Now these conditions read the data of the request. The WebUI reads its policies with a request
  to `/config`. It adds the parameters of its start URL to this request. **Check WebUI policies and policies for the
  push poll, like `push_allow_polling`, that have such a condition before the update.**

* **A user store error is no longer an unknown user** — When the SQL, LDAP, Keycloak, HTTP or Entra ID user store
  returns an error for the lookup of a login name, the request now fails with an error instead of treating the user
  as one that does not exist. Policies for unknown users (`passOnNoUser`) do not apply, and a realm does not continue
  with its next resolver. The authentication log records `USER_STORE_UNAVAILABLE`. An HTTP resolver treats only a
  `404` or a successful response that matches its *Special Error Handling* as an unknown user. Every other error status
  and every response that is not JSON is an error. **Make sure that your HTTP resolvers answer an unknown user with
  `404`** or with a response that matches *Special Error Handling*.

* **Own audit modules** (`PI_AUDIT_MODULE`): `search`, `search_query`, `get_total` and `get_count` now get the keyword
  argument `exact_params`, a dict of audit columns and values. Accept it and return only the entries whose columns equal
  these values, without applying the `!` and `*` search operators.

* **Resolvers and realms are configured within the realms and resolvers of the admin policy** — An admin policy that
  grants `resolverread`, `resolverwrite` or `resolverdelete` for named realms or resolvers now also decides which
  resolvers and realms the administrator configures:

    * `resolverread` lists the resolvers of these realms, the resolvers the policy names and the resolvers that are
      part of no realm.
    * Changing, testing or deleting a resolver requires the action for every realm the resolver is part of, so a
      resolver that is shared with a realm outside the policy is refused.
    * Changing a realm - its resolvers, their priorities or their nodes - or deleting it requires the action for every
      resolver the realm contains, before and after the change. A resolver of a realm outside the policy can not be
      added. Creating a resolver and adding it, or a resolver that is part of no realm, to a realm of the policy stays
      possible.
    * Setting the default realm (`resolverwrite`) or removing it (`resolverdelete`) requires the action for the whole
      current and the whole new default realm, i.e. in a policy for these realms without `resolver` and `user`. A realm
      also becomes the default realm on its own when it is the only realm: when it is created or changed as the only
      realm, or when it is the only realm left after another realm is deleted. This requires `resolverwrite` for the
      whole realm as well.

  Apart from the default realm, the `user` field of a policy does not limit these actions. `realm` set to `*` names no
  realm, `*, !realm_b` names every realm but `realm_b`. The rights the WebUI receives at login still contain the
  actions, so the WebUI offers them and shows the error the server answers with. Nothing changes for installations
  without admin policies or for policies that name no realm and no resolver. If an administrator manages resolvers or
  realms that are shared with other realms, or the default realm, grant the actions for all of these realms or in a
  policy without `realm` and `resolver`.

* **HTTP API change** - `POST /defaultrealm/<realm>` and `DELETE /realm/<realm>` read the realm name the way
  `POST /realm/<realm>` stores it: lowercase, with `-` for every space. `DELETE /realm/<realm>` deletes the realm in
  any spelling of its name. `POST /defaultrealm/` with an empty realm name is refused with a 400; remove the default
  realm with `DELETE /defaultrealm`.

* **Boolean policy actions with a false value are stored as excluded actions.** Saving a boolean action with the
  value `false` (in any case) or `0`, like `policywrite=false`, stores the excluded action `-policywrite`. This applies
  to the WebUI, the API, `pi-manage` and the policy import. Applying a policy template in the WebUI leaves out the
  actions the template sets to `false`.
  The schema update (`privacyidea-schema-upgrade`) removes the value of every stored boolean action whose value is not
  `true`, `True`, `TRUE` or `1`, like `policywrite=False` or `triggerchallenge=hotp`, and the earlier occurrences of an
  action given more than once. **The policies grant the same rights as before.** A container policy with
  `disable_client_token_deletion` set to `false` or `0` is stored as `-disable_client_token_deletion`, since the
  authenticator app applies this action itself and treats it as disabled. For the other container client actions, the
  authenticator app then offers the container rollover and unregistering as the server allows them. The schema update
  prints a warning for every policy it changes, so check these policies and exclude the actions that are meant to be
  disabled, like `-policywrite`. Boolean actions of token types that privacyIDEA does not ship keep their value until
  the policy is saved again.

* **The schema update stops on a database without schema revision stamp** — `privacyidea-schema-upgrade`, which
  `privacyidea-pip-update` and the Ubuntu packages run, and `pi-manage db upgrade` stop with an error and leave the
  database unchanged if its `alembic_version` table holds no revision. Stamp such a database with the newest revision
  of the version that created its tables, then run the update again. For tables that the installed version created
  with `pi-manage setup create_tables --no-stamp`, use `pi-manage db stamp head`. Versions before 3.10 created the
  tables without a stamp by default. The upgrade documentation lists their revisions, for example
  `pi-manage db stamp 5cb310101a1f` for 3.9. Set up an empty database with `pi-manage setup create_tables`.
  `privacyidea-schema-upgrade` prints the database and its schema revision before and after the update. Keep this
  output. `privacyidea-pip-update` ends with the exit code of the step that failed. The option `-s`/`--skipstamp` of
  both scripts is accepted and has no effect.

* **`pi-manage setup create_tables` stops on an existing database.** If the database holds privacyIDEA tables or a
  schema revision stamp, the command exits with an error and changes nothing. Update an existing database with
  `pi-manage db upgrade`. If a script runs `create_tables` on every start, run it only on an empty database.
  `--force` keeps the previous behavior.

* **Entra ID resolvers apply their TLS settings to the sign-in as well** — "Verify TLS" and the CA file of an Entra ID
  resolver now also apply to the requests that fetch the access token from the authority (by default
  `login.microsoftonline.com`), not only to the Graph API requests. A configured CA file has to cover both hosts.

* **`PI_CHECK_RELOAD_CONFIG` limits the configuration check to once per interval** — With a value above 0, each
  process reads the configuration timestamp from the database at most once per interval, also while the
  configuration does not change. A configuration change can take up to that many seconds to apply in a process,
  also on the node where it was saved.

* **Tokens whose owner has no resolver** — A token whose user assignment names no resolver was left out of every token
  list, so it could neither be found nor deleted through the WebUI, the API or the token janitors. Such a token belongs
  to no node and is now listed on every node, so the token lists can show tokens that were not visible before. Its
  user is shown as `**resolver error**`; unassign or delete the token. With node-specific resolvers, a token whose
  owner's resolver is in no realm any more, e.g. because it was deleted, is now listed on every node as well. It was
  only listed on the nodes that serve the realm of its owner.

* **The OTP validity time of Email and SMS tokens applies to every login with the sent value** — A sent Email or SMS
  OTP value is refused once its validity time (`email.validtime`, `sms.providerTimeout`) has passed, also when OTP PIN
  and OTP value are sent together or the OTP value is sent alone (`otponly`), without the `transaction_id`. A refused
  value counts like a wrong one and increases the failcounter. The validity time starts before the value is sent, so it
  includes the time the SMTP server or SMS gateway takes. **Check that these validity times leave your users enough
  time to log in**, in particular with clients that send OTP PIN and OTP value in one request, e.g. RADIUS. Values sent
  by `emailautosend` or `smsautosend` and values sent to verify an enrollment have no time limit; they stay valid until
  they are used or a later value is sent or used.

* **More event handlers fail the request when they fail.** The schema update sets *Abort on error* for the existing
  **request mangler** and **response mangler** handlers and for the **Script** handlers that are configured to raise an
  error, also where the option was cleared in 3.14. Before, it was only set for **Federation** handlers. A request
  mangler changes the parameters the endpoint works with and a response mangler the response the client receives, so
  the request must not go on without them, and *raise error* makes the script decide whether the request may go on. New
  request mangler and response mangler bindings start with the option enabled. Clear the option after the update for a
  handler whose failure should not fail the request.

  A handler that could not do what it is configured for now records `success=False` and the reason in the `info` column
  of its audit entry instead of being audited as successful, e.g. a notification without a recipient, a script that
  exits with an error, a webhook that is answered with an HTTP error, or a token action with a misconfigured option such
  as a token group that does not exist. With *Abort on error* such a handler also fails the request, not only one that
  raises an error, e.g. a response mangler with a JSON pointer it does not support or a request mangler whose value
  names more groups than its match pattern has. **Check the audit entries of your manglers** after the update: one with
  such an error in its configuration never changed anything and now fails every request it matches.

* **The token event handler and the command line tools write every token info entry again.** Before, the
  *set tokeninfo*, *increase tokeninfo* and *delete tokeninfo* actions of the token event handler,
  `pi-tokenjanitor find ... set_tokeninfo` / `remove_tokeninfo`, `privacyidea-token-janitor` and
  `privacyidea-get-unused-tokens mark` skipped the entries a token type maintains itself, e.g. `next_pin_change`. They
  write them again, as in 3.13. Only the token info endpoints of the API keep refusing these entries.

* **Request mangler with *reset user* and a `user@realm` login name** — The login name is split according to the
  Split@Sign setting and the user is looked up in that realm, unless the client sent a `realm` parameter or a handler
  set one; a login name without a realm stays in the realm of the original request. Before, the user was looked up in
  the realm of the original request.

* **Webhook tags `{serial}` and `{token_serial}` name the token of the event.** With *replace* enabled they are taken
  from the request, the response or the audit entry, and are empty if the event has no token. Before, they named all
  tokens of the user if the request did not name a serial.

* **Event conditions `challenge_session` and `challenge_expired` need a challenge.** A definition with one of them
  fires only if exactly one challenge of the token matches the request; without a challenge it no longer fires -
  for example not on a normal successful login, and not after a successful answer, which removes the challenge.
  To act on a declined PUSH in `push_wait` mode use the condition `result_authentication` `DECLINED`. Event
  definitions without these conditions fire again for tokens with several open challenges.

* **Rolling a token over and continuing its enrollment are matched against the existing token.** `POST /token/init` with
  the serial of a token that already exists matches the admin or user policy against that token - its owner or one of
  its realms, as for the other token actions - not against a realm passed in the request. This applies to the
  `token_rollover` action and, for the second request of an enrollment, e.g. of a two-step or a FIDO2 enrollment, to the
  `enroll<TOKENTYPE>` action. Before, the rollover was only matched against the realm of the token's owner, and the
  second request of an enrollment not against the token. A user can only name a token they own.

* **`/validate/check` with `otponly=1` checks the token like any other authentication.** This is the *test OTP*
  action of the WebUI. A disabled, expired or revoked token, or one past its fail counter, is refused, and a
  wrong value increases the fail counter of the token. The request also needs a session token from `/auth` in the
  `PI-Authorization` or `Authorization` header: of an administrator with the admin right `tokenlist` for the token,
  or of the owner of the token. Other requests with `otponly` are refused. If a script or another client sends
  `otponly`, change it to send the OTP PIN with the OTP value and without `otponly`, or to send the session token of
  such an administrator.

* **Users assign only tokens and containers of their own realm.** As documented for the user actions `assign` and
  `container_assign_user`, the token or container has to be in the user's realm or in no realm. A pool of spare
  tokens kept in a separate realm can no longer be assigned by the users themselves; put such tokens into no
  realm or into the users' realm.

* **Realm-scoped WebAuthn and passkey policies apply to their realm only.** The enrollment actions
  `webauthn_user_verification_requirement`, `webauthn_authenticator_attestation_form`,
  `webauthn_authenticator_attestation_level` and the WebAuthn and passkey challenge texts are matched with the
  user again, as documented: a policy restricted to a realm, resolver or user no longer applies to the users of
  other realms, who get their own policy or the default. Check such policies if they were meant for everybody.

* **The `remote_user` WebUI policy is matched against the account REMOTE_USER names.** Its realm, resolver and
  user apply to that account, so a policy restricted to a resolver now admits only users of that resolver. A
  login request whose `realm` parameter names another realm than REMOTE_USER does not use the REMOTE_USER
  login. Check `remote_user` policies that name a resolver.

* **Updating an existing policy keeps the fields that are not sent.** `POST /policy/<name>` and
  `pi-manage config policy create` with the name of an existing policy keep the stored value of every field the request
  leaves out, e.g. a disabled policy stays disabled and its priority and description are kept. Before, these fields
  were reset and the policy was enabled again. A script that relies on leaving a field out to reset it has to send the
  value.

* **The policy actions of the `u2f` token type are removed.** The schema update removes `enrollU2F` and the actions
  that start with `u2f_` from the policies. It deletes a policy that holds only these actions, together with the
  conditions and the description of the policy. The update prints the names of the changed and the deleted policies.

  The update keeps such a policy if it is the last active policy of the admin or the user scope. Without an active
  policy, every administrator or user gets all rights of that scope. The update names these policies in a warning.
  They allow nothing. Replace their actions with other actions, or add another active policy to the scope and then
  delete them. Do not save them without actions. A policy without actions allows every action of its scope.

  `pi-manage config import --skip-invalid` imports a configuration that an earlier version exported with these
  actions. The option drops the actions and skips a policy that holds only these actions. Without the option, the
  import refuses such a policy.

* **A policy without actions applies to every action only in the `admin`, `user` and `container` scopes.** In the
  other scopes, a policy without actions has no effect. Before, such a policy made authentication, login and token
  enrollment requests fail.

* **`pi-manage config realm delete`** exits with status 1 if the realm does not exist or can not be deleted, e.g.
  because tokens are still assigned to it, or if the deletion of its custom user attributes is not confirmed. Before, it
  exited with status 0.

* **`pi-manage setup encrypt_enckey -o` creates the file readable only by its owner.** A new output file gets the
  permissions `0600`. Before, it got the default permissions of the system, for example `0644`. If you run the command
  as root, change the owner of the new file to the user that privacyIDEA runs as. `-o` can not name the key file itself
  anymore.

* **Token janitor `update` writes only the secrets of an export entry.** `privacyidea-token-janitor update` and
  `pi-tokenjanitor update` store the OTP key, the OTP length, the description and the encrypted token info of
  each entry, encrypted with the current key, and keep everything else of the token. Other values in the file,
  e.g. hand-edited token settings, are no longer written. The PIN of mOTP tokens and PINs stored encrypted are
  not re-encrypted; set them again after a key change.

* **Local CA: file names of requests and certificates.** The local CA connector stores each certificate request
  and certificate in `CSRDir`/`CertificateDir` under a name chosen by the server, a readable part of the subject
  plus a random suffix (e.g. `DE_Hessen_privacyidea_usercert_3f2a9c1e0b7d5a64.pem`). The certificate itself is
  stored with the token as before. Scripts that look for these files by the subject alone need to be adapted.

* **A stored SMTP password or RADIUS secret is used only with the settings it was saved with.** A request that sends
  the placeholder `__CENSORED__` instead of the password keeps the stored value only if it does not change the server
  and the port, for SMTP also the user name and the TLS setting. Otherwise, the request fails. This applies to saving
  a server, to the test request and to `pi-manage config import`. To change these settings, send the password or the
  secret again, also in the WebUI.

* **The audit log download contains the realms that both audit policies grant** — The audit log download
  (`GET /audit/<file>.csv`) contains the entries of the realms that both the `auditlog_download` and the `auditlog`
  policies of an administrator grant, plus the entries the administrator caused. An administrator with
  `auditlog_download` but no matching `auditlog` policy downloads only their own entries; with `auditlog` for every
  realm and `auditlog_download` for some realms, the download contains these realms. A `realm` parameter filters the
  download within the granted realms. Nothing changes without admin policies or for administrators with both actions
  for the same realms. Grant `auditlog_download` together with an `auditlog` policy for the same realms.

* **`hide_tokeninfo` and `hide_audit_columns` with realms, resolvers or users apply in every list** — Such a policy
  hides its token info keys for the tokens whose owner or token realm it names and its audit columns for the entries
  of the users and realms it names, also in the token list, the container list and the audit log without a filter.
  Administrators with such a policy see fewer token info entries and audit columns in these lists. Policies without
  realm, resolver and user work as before.

* **The dashboard panels *Certificate Health*, *Resolver Timing* and *Notification Delivery* require `configread`.**
  Their endpoints `GET /system/health/...` check the admin action `configread`, and the WebUI shows these panels only
  to administrators with this action. Before, every administrator saw them. If you use admin policies, grant
  `configread` to the administrators who use these panels.

* **Policies that name users apply to tokens and containers in more than one realm.** Such a policy matches the
  owner of these tokens and containers by the same rules as for a token in one realm. A policy without a realm
  matches the owner in every realm, and `*`, regular expressions and case-insensitive user names match the owner.
  The user still matches only together with the realm of the user. Admin policies of this kind allow their actions
  on more tokens and containers. The `change_pin_on_first_use` and `change_pin_every` policies of this kind apply to
  more tokens. Check the admin policies that name users and have no realm or use `*`, regular expressions or
  case-insensitive names.

* **Tokens from a container template are checked with their own user and realm** — When a container is created from
  a template, the enrollment policies are checked for each token as for a single token enrollment: against the user
  and the realm the token gets, not against the user of the container. A token without *Assign to user* gets neither a
  user nor a realm, so an administrator whose admin policies are restricted to certain realms can no longer create it
  from a template. Such a token is skipped, and the container is created with the remaining tokens. The response of
  `POST /container/init` lists each skipped token in `tokens_not_created`, and the WebUI shows them. **Review the
  container templates your realm administrators use** and select *Assign to user* for the tokens they need to create.

* **Container conditions of PIN change and resync policies are checked against the container of the token.** The
  policies `change_pin_on_first_use`, `change_pin_every`, `change_pin_via_validate` and `resync_via_multichallenge`
  now compare a `container` or `container_info` condition with the container that holds the token. Before,
  these conditions never got container data, so the *Handle Missing Data* option alone decided whether the policy
  applied. For a token without a container, the option still decides. **Check these policies for container
  conditions.** For example, a policy with *Condition is true* no longer applies to tokens in a container that does
  not match the condition. A policy with *Condition is false* now applies to tokens in a container that matches the
  condition.

* **Policies with `check_all_resolvers` match only users contained in one of their resolvers.** Such a policy now
  applies to a user only if the user was found in one of the resolvers it names or is also contained in one of them as
  a lower-priority resolver of the realm, as documented. To check this, privacyIDEA asks the named resolvers that are
  ranked below the user's resolver in the realm. If one of them can not be reached, the request fails with an error,
  and the log names the policy and the resolver.

* **`date_within_last` does not match a date in the future.** Before, a condition with `date_within_last`
  matched every date in the future, and `!date_within_last` matched none. Now a date in the future is not within the
  past duration. A negative duration such as `-1d` is an error. A policy with such a condition fails the request with
  "Invalid comparison". An event handler condition with it is always false. **Check the conditions with
  `date_within_last` and `!date_within_last` in policies and event handlers.** Look for values that can lie in the
  future, for example the token info `validity_period_end`. Replace each negative duration.

* **For Oracle operators:** The [Oracle section of the database documentation](https://privacyidea.readthedocs.io/en/stable/faq/mysqldb.html#oracledb)
  describes the columns of `user_lock_state` and `metric_aggregate` that store `chr(0)` instead of an empty string.

* **An authentication answered with an error is audited as a failure** — An authentication that succeeds or
  triggers a challenge but is then answered with an error, e.g. because a policy refuses it, is now recorded in the
  audit log with `success` false and `authentication` `REJECT`. The authentication that starts an enrollment via
  multichallenge is recorded as a challenge. The `auth_max_success` and `auth_max_fail` policies, which count the
  requests to `/validate/check` and `/auth`, count these requests accordingly: as a failed authentication, and the
  enrollment start not as a successful one.

* **An authentication answered with an error is logged as `POST_AUTHENTICATION_FAIL`.** An authentication that
  succeeds or triggers a challenge can still get an error response, for example because of policies with conflicting
  actions. The authentication log records such a request as `POST_AUTHENTICATION_FAIL`, with the error message. With
  3.14 it was logged as `LOGIN_SUCCESS` or `CHALLENGE_TRIGGERED`. A conditional-access policy that counts
  `LOGIN_SUCCESS` or `CHALLENGE_TRIGGERED` no longer counts these requests. This includes policies created from the
  *Per-User Rate Limit* and *Per-IP Rate Limit (Distinct Accounts)* templates. To count the requests, add
  `POST_AUTHENTICATION_FAIL` to the policy. Policies that you create from these templates after the update count it.

* **A conditional access policy resets its count only on a successful login that its conditions cover.** For example,
  a login to the WebUI no longer resets a policy for `/validate/check` with *Reset the count on a successful login*.
  Before, this applied only to the count mode `PER_REQUEST`. In the count mode `PER_ATTEMPT`, every successful login of
  the user reset the count. Such a policy can now reach its thresholds sooner. Check the `PER_ATTEMPT` policies that
  have conditions and reset on a successful login.

* **The PIN change via `/validate/check`** (policy `change_pin_via_validate`) has the checks of any other
  authentication. Each of its two challenges can be answered once, and only while it is valid. The token has to be
  usable, that is not disabled, below its fail counter and within its validity period. The authorization policies,
  for example `tokentype`, have to allow the token. A confirmation that does not match the new PIN counts as a failed
  authentication and ends the PIN change. The PIN change starts again with the next login.
  The authentication that starts the PIN change does not count for the authentication counters of the token
  (`count_auth`, `count_auth_success`). The confirmation of the new PIN counts it. In the authentication log, the
  steps of a PIN change are `CHALLENGE_TRIGGERED`, `CHALLENGE_CONTINUED` and `LOGIN_SUCCESS`. A refused answer has
  the event type and the reason of its failure, for example `CHALLENGE_ANSWERED_FAIL` with
  `CHALLENGE_WRONG_RESPONSE` for a confirmation that does not match.

* **The PIN policies check the PIN that is stored.** `otp_pin_minlength`, `otp_pin_maxlength` and `otp_pin_contents`
  check `pin` for `/token/init`, `/token/assign` and container templates, and `otppin` for `/token/setpin`. A PIN
  sent together with `rollover` or `verify` is checked as well, and the token type-specific PIN policies apply
  whatever the case of the `type` parameter. Requests whose PIN does not match the policies are refused.

* **Simple pass tokens under `otppin=none`.** The authentication policy `otppin=none` drops the PIN in front of an OTP
  value. A simple pass (SPASS) token has no OTP value, its PIN is the whole password, so its PIN is checked as usual.
  SPASS tokens with `otppin=userstore` work as before.

* **`POST /container/init` with a template returns the PIN of the template only.** A PIN the server generates (policy
  `otp_pin_random`) is not part of the `init_params` of a token, as with `/token/init`.

* **The base PIN handler does not write the PIN to the log.** `privacyidea.lib.pinhandling.base.PinHandler`
  logs the token and the user that a random PIN (policy `otp_pin_random`) was set for. To give random PINs
  to users, use a PIN handler class that sends them (policy `pinhandling`).

* **PIN handler classes get the token type in lower case.** `PinHandler.send` gets the type as privacyIDEA
  stores it, for example `hotp`. If the request has no type, the PIN handler gets `hotp`.

* **Two-step enrollment for every token rollover.** If a `hotp_2step` or `totp_2step` policy has the value `force`,
  every rollover of an enrolled token uses the two-step enrollment. This applies to each request to `/token/init` for
  such a token, with or without the `rollover` parameter. The policy is matched for the owner of the token. Before, an
  admin policy for a realm, resolver or user did not apply to a request that names only the serial of the token. The
  rollover in the WebUI sends such a request, so under such a policy it now uses the two-step enrollment as well. If a
  script rolls over such tokens through the API, make sure that it sends the client component in a second request.
  The server refuses a request that sends its own key (`otpkey`) for such a token, as for a new token.

* **A push token that could not create a challenge is no longer offered as one** — If no push gateway is configured
  for the token, or the push gateway fails while polling is not allowed, no challenge is created for the push token.
  It is now left out of `multi_challenge` and of the serials in the audit and authentication log, instead of being
  offered with a challenge that does not exist. If it was the only token to trigger a challenge, the response is
  `authentication` `REJECT` instead of `CHALLENGE`, in the audit log as well. Event handler conditions on
  `result_authentication` are matched accordingly.

* **A challenge trigger that creates no challenge is logged as a failure** — At `/validate/check` and `/auth`, a request
  whose PIN matched but for which no token got a challenge is logged as `CHALLENGE_TRIGGER_FAIL` instead of
  `CHALLENGE_TRIGGERED`. The reasons name why: `CHALLENGE_NOT_DELIVERED` if the SMS, email or push message could not be
  sent, or the token state if the trigger itself made the token unusable, e.g. `TOKEN_FAILCOUNT_EXCEEDED` with
  `increase_failcounter_on_challenge`. With `push_wait`, a request no longer waits if the push token creates no
  challenge. It fails at once, and the response message is "The PIN was correct, but the push notification was not
  sent." The fail counter of the push token increases only with `increase_failcounter_on_challenge`. At
  `/validate/triggerchallenge` such a request was logged as `NO_TOKEN` and is now logged as `CHALLENGE_TRIGGER_FAIL` as
  well. A trigger there for a user whose tokens are all unusable is logged as `NO_USABLE_TOKEN` instead of `NO_TOKEN`,
  with a reason for each token, among them `TOKEN_NO_CHALLENGE_MODE` for a token type without challenge-response such as
  a simple pass token, and `TOKEN_NOT_APPLICABLE` for a passkey without `passkey_trigger_by_pin`. A conditional-access
  policy counts these requests only if `CHALLENGE_TRIGGER_FAIL` is one of its *Tracked Event Types*. Policies from the
  *Per-User Failed-Attempt Rate Limit* and *Per-IP Failed-Attempt Rate Limit (Distinct Accounts)* templates do not track
  it. These policies track `NO_TOKEN`, so they no longer count a trigger at `/validate/triggerchallenge` that creates no
  challenge. To count these requests, add `CHALLENGE_TRIGGER_FAIL` to the *Tracked Event Types* of the policy.

* **`/validate/triggerchallenge` checks the token state before raising the failcounter** — Like `/validate/check`, it
  now only uses tokens that pass the usual checks: below the failcounter, within the authentication counters and the
  validity period, and fully enrolled. It also applies `disabled_token_types` and does not challenge a token of a
  disabled type. Before, the trigger sent the challenge, and `/validate/check` refused the answer. With
  `increase_failcounter_on_challenge`, only the failcounter of these tokens is raised; a token that can not get a
  challenge anyway is no longer counted. A failcounter whose reset timeout (`failcounter_clear_timeout`) has passed is
  reset before the check, as at `/validate/check`. Also as there, why a token was refused (e.g. "Failcounter exceeded")
  is only the response message if no token got a challenge; it is no longer listed in `detail.messages` next to the
  challenge texts. At `/validate/check` and `/auth` this now also holds for a token whose failcounter the trigger itself
  raised to the maximum.

* **A proxy entry without a mapping target now also maps IPv6 clients.** An
  [*Override Authorization Client*](https://privacyidea.readthedocs.io/en/latest/configuration/system_config.html#override-client)
  entry such as `172.16.0.1` allowed the proxy to report any IPv4 client only. It now covers IPv6 clients as well, as
  documented. To keep a proxy restricted to IPv4 clients, write the entry as `172.16.0.1 > 0.0.0.0/0`.

* **An X-Forwarded-For entry that is not an IP address, such as `unknown`, now ends the proxy path.** The entries
  after it are recorded in the authentication log but never become the client IP. If your proxy writes such a value,
  the client IP of these requests is the proxy's address, so configure the proxy to write the client address
  instead. Entries with a port (`192.0.2.43:51234`) or in brackets (`[2001:db8::1]`) are now read as addresses. How
  privacyIDEA determines the client IP and how to configure your proxies for it is described in
  [Override Authorization Client](https://privacyidea.readthedocs.io/en/latest/configuration/system_config.html#override-client).

* **The client IP of an IPv4 client is now always its IPv4 address.** A dual-stack listener reports an IPv4 client
  as `::ffff:10.0.0.5`. privacyIDEA now uses `10.0.0.5` as the client IP, with and without
  *Override Authorization Client*. The authentication log keeps the reported address in `peer_ip` and `ip_chain`.
  IPv4 networks in *Override Authorization Client* now also contain the mapped form of a proxy address. Policies and
  event handler conditions with an IPv6 network such as `::/0` no longer contain these clients. If your audit log
  shows client IPs that start with `::ffff:`, check these policies and event handlers. IP blocks of addresses that
  start with `::ffff:` no longer apply. Block the IPv4 address instead. Per-IP counts of conditional-access policies
  start again for these clients.

* **Policy nodes and user agents that can never match are rejected when you save a policy.** A node is compared
  exactly with the node name, so a wildcard (`*`) or a negation (`!node1`, `-node1`) never matched. A user agent must
  be a plain name like `privacyidea-cp`; a version (`privacyidea-cp/1.0`), a space, `*` or `!` never matched. Such
  values are now rejected. To apply a policy on every node, leave the node field empty.

  A stored policy with such a value keeps working as before: the rejected entries never matched, while the other
  entries of the list still do. `pinode: node1, -node2` still applies on *node1*, and
  `user_agents: PAM, privacyidea-cp/1.0` still applies to requests from PAM. You can only save, copy or import such a
  policy again after you correct the value. Correct these values before you export your policies, or in the file
  before you import it.

## Update from 3.13 to 3.14

* **The new WebUI is now the default.** It moved from `static_new/` into `static/`, and the previous WebUI moved to
  `static_old/`. Nothing has to be configured to get the new WebUI, it is what a fresh installation serves.

  **If you enabled the preview**, remove these two lines from your `pi.cfg`:

  ```
  PI_STATIC_FOLDER = "static_new/"
  PI_TEMPLATE_FOLDER = "static_new/dist/privacyidea-webui/browser/"
  ```

  A configuration that still names `static_new` keeps working: the paths are remapped to the new location and a warning
  is written to the log. **A future version will stop honoring these paths**, so remove the lines during the update.

  **To keep the previous WebUI**, put this in your `pi.cfg`:

  ```
  PI_STATIC_FOLDER = "static_old/"
  ```

  The templates the server renders itself are read from `static_old/templates/` by default; set
  `PI_TEMPLATE_FOLDER = "static_old/templates/"` as well only if your `pi.cfg` points it to a folder of your own. The
  previous WebUI will be **removed in a future version**, so treat this as a way to buy time for a problem report, not
  as a permanent setting.

* **The WebUI sources are no longer part of a release.** The Python packages ship the compiled WebUI
  (`static/dist/`) and the assets it is served with (`static/public/`), but not the Angular sources it is built from.
  Build the WebUI from the repository if you need to modify it. This also means the sources are no longer reachable
  over HTTP under `/static/`.

* **privacyIDEA checks `PI_HASH_ALGO_LIST` and `PI_HASH_ALGO_PARAMS` at start** — An unknown algorithm or parameter,
  a parameter for an algorithm that is not in the list, or a value PassLib would adjust stops the server and
  `pi-manage`, and with it the schema update. Check both settings before updating.

* **SSH key integrity checksum** — SSH key tokens now store an integrity checksum of the SSH key data (serial, key type,
  public key and comment) in the encrypted OTP key field of the token. The checksum is verified whenever the public SSH
  key is fetched (e.g. by `privacyidea-authorizedkeys`), so manipulations of the database entries are detected and the
  key is refused. The database migration computes the checksum for all existing SSH key tokens — **run the schema
  update** (`privacyidea-schema-upgrade`; `privacyidea-pip-update` runs it for you), otherwise existing SSH key tokens
  will refuse to hand out their keys. Tokens whose encrypted key cannot be decrypted are skipped by the migration and
  must be re-enrolled.

* **Challenge table cleared** — The database migration deletes all rows from the `challenge` table. Challenge data is
  now stored in a new format (encrypted JSON dict) that is incompatible with previous versions. If you use long
  challenge validity times, make sure no important challenge-response authentications are still pending before starting
  the update.

* **Audit `serial` column widened to 200 characters** — An audit entry names every token that was involved in a
  request, for example all tokens that were challenged in a challenge-response authentication. Three tokens with
  default serials already filled the previous 40 characters. Beyond that, the entry was either shortened per serial
  (with `PI_AUDIT_SQL_TRUNCATE`) or rejected by the database, in which case the whole audit entry was rolled back and
  lost with only an error in the log. The database migration widens the column, so a user's tokens fit.

  **On MySQL and MariaDB this migration rebuilds the whole `pidea_audit` table**, because neither of them can extend
  the column in place: they have to copy the table (`ALGORITHM=COPY`), and writes to it are blocked while the copy
  runs. How long this takes grows with the size of the audit log: on local SSD storage, count roughly 20 seconds per
  million entries that hold a signature, so ten million entries take about three minutes. Slow or network-attached
  storage can be several times slower, so take the size of your audit log into account when you plan the update
  window. Only the entries that are still there are copied, so trimming the log first shortens the migration, e.g.
  with `pi-manage audit rotate --age 365` to delete everything older than a year (`--dryrun` shows what would go, and
  `--chunksize` deletes in batches on a large log). PostgreSQL only changes the column definition and is done
  immediately.

  **If your audit log is written to a separate database** (`PI_AUDIT_SQL_URI`), the migration does **not** reach it: it
  runs against the token database only. Apply the change to the audit database yourself, e.g.
  `ALTER TABLE pidea_audit MODIFY serial VARCHAR(200);` (MySQL/MariaDB) or
  `ALTER TABLE pidea_audit ALTER COLUMN serial TYPE VARCHAR(200);` (PostgreSQL). Do this **before** or together with the
  upgrade, so that the audit log can hold the serials of all tokens of a user. It is not required for privacyIDEA to
  work: entry values are shortened to the length the audit table really has, so a database that still has the
  40-character column keeps logging shortened serial lists instead of losing entries.

* **Audit entries are always shortened to fit their column** — Values that are longer than their audit column, e.g. a
  long user name or user agent sent by a client, are shortened so that the entry is written. Previously this required
  `PI_AUDIT_SQL_TRUNCATE = True`; without it, the database rejected the entry and it was lost. **The setting is now
  ignored** and shortening is always applied, which also closes the possibility to suppress one's own audit entries by
  sending over-long request data. `PI_AUDIT_SQL_COLUMN_LENGTH` still works and is only needed if you widened columns
  beyond what privacyIDEA ships.

* **Search wildcard change** — Audit-log, token, and user (SQL resolver) searches now treat `*` as the **only**
  wildcard. Literal `%` and `_` in a search value are now matched literally instead of acting as SQL `LIKE`/`ILIKE`
  wildcards. If you have saved filters, integrations, or scripts that used `%` as a wildcard — for example an audit
  filter `action="%/token/init"` or `serial="OATH%"`, or a token search
  `serial="OATH%"` — replace the `%` with `*` (`action="*/token/init"`, `serial="OATH*"`). Queries that relied on `%` or
  `_` as wildcards will otherwise return no results, because those characters now only match themselves. This makes
  search behaviour consistent (`*` everywhere) and prevents user-supplied input from unintentionally broadening a query.

* A new admin policy action `cancelchallenge` has been added. Cancelling an active challenge via
  `DELETE /token/challenges/transaction/<transaction_id>` previously required the `getchallenges`
  right; it now requires the new, write-scoped `cancelchallenge` right. Admins who should only be able to *inspect* open
  challenges will lose the ability to cancel them after the upgrade unless you explicitly grant the new action. Review
  your admin policies that reference `getchallenges`
  and decide whether each admin should also get `cancelchallenge`.

* **Self-registration is deprecated.** The `register` policy scope and the anonymous
  `GET`/`POST /register` endpoints — which let a visitor create their own account in an editable
  resolver and have the registration key mailed to them — are deprecated and will be removed in a
  future release. Its only user interface is the "Register" link of the old WebUI, which is being
  removed, and the new WebUI does not offer registration at all.

  Nothing stops working in this release: if you have a `register` policy, registration keeps
  behaving exactly as before. Both endpoints now write one warning to the log per process when
  they are used **and the feature is configured** — probing the endpoint of an installation that
  never enabled registration leaves no line, so the warning really does mean "this installation
  uses self-registration". Grep your logs for `is deprecated` if you are unsure. **If your installation relies on self-registration, tell us before it is removed** —
  we have had no reports about it, which is the reason for retiring it rather than extending it.

  These endpoints are anonymous by design. For the remainder of their life, treat them like any
  other anonymous endpoint you expose, and set the `requiredemail` action so that the
  registration mail can only go to addresses you accept.

* **A python class named by configuration is checked against an allowlist, which only warns by
  default.** Two pieces of configuration name a python class for privacyIDEA to import: the
  `module` of an SMS gateway definition and the value of the `pinhandling` policy action. Both are
  now checked against the classes that ship with privacyIDEA before the class is imported.

  **Nothing changes for you on this upgrade.** The default mode is `warn`: a class that is on
  neither list is used exactly as before, and a line is written to the log naming it and the
  setting to declare it in. So an installation that runs its own SMS provider or its own pin
  handler — which is a supported thing to do — keeps working without any configuration change.

  If you want the check to actually refuse an undeclared class, declare the classes you use and
  then switch the mode on::

      PI_SMS_PROVIDER_MODULES = ["mycompany.smsprovider.MyProvider"]
      PI_PIN_HANDLER_MODULES = ["mycompany.pinhandler.LetterPinHandler"]
      PI_MODULE_ALLOWLIST_MODE = "enforce"

  The recommended order is to leave the default in place for a while first, read the log for the
  warnings, declare what appears there, and only then set `enforce` — that way the strict mode
  cannot take a working gateway or pin handler out of service. Note that the classes privacyIDEA
  ships never need declaring, and that `privacyidea.lib.smsprovider.SMSProvider.ISMSProvider` is
  the abstract base class rather than a usable provider, so a gateway pointing at it needs
  declaring like any other non-shipped class.

* **The action and the position of an event handler definition are now checked when it is
  saved.** `POST /event` previously accepted any string for `action` and `position` and stored
  the binding, which then failed when its event occurred. Both are now checked against the
  actions and positions the chosen handler module defines, and a definition naming something else
  is refused with an error that lists the valid values. The WebUI only ever offers valid values,
  so this is only visible to a script or an integration that posts event definitions itself.
  Importing an event configuration (`pi-manage config import`) is **not** affected — it does not
  go through this endpoint.

  Updating an existing definition with `POST /event` keeps the conditions and the options that the request does not
  send, and a changed `name` is stored. Previously a request without `conditions` or without any `option.*` cleared
  them, and a rename was ignored. A script that cleared them by leaving them out has to send an empty dictionary as
  `conditions`, or `clear_options=True` for the options.

* **A new policy action `token_rollover` is required to roll a token over.** `POST /token/init` updates a token when it
  is called with the serial of a token that already exists. While the enrollment of that token is still under way — the
  second request of a two-step or a FIDO2 enrollment, a token waiting to be verified — that is part of the enrollment
  and keeps working with the `enroll<TOKENTYPE>` action alone. Once the token is in use, the same request gives it a
  new secret, and that now additionally requires the new `token_rollover` action in the `admin` or `user` scope. The
  policy is matched against the realm of the **existing token**, not against a realm passed in the request, so a
  realm-restricted admin can only roll over tokens of the realms they administrate.

  **If you have any admin or user policies defined**, rolling a token over will be refused after the upgrade until you
  grant the new action — review the policies of the administrators and of the self-service users who roll tokens over
  and add `token_rollover` where needed. Installations without any policies in that scope are unaffected. Enrolling a
  *new* token is unaffected in every case.

  Note that an action of the same name already exists in the `webui` scope. That one only decides for which token types
  the WebUI offers a rollover button; the new one decides whether the request is carried out. The WebUI now checks both,
  so an administrator who does not hold the new action no longer sees a button that would fail.

* **Application specific password tokens can be enrolled in self-service, which needs the new user policy action
  `serviceid_list`.** The enrollment offers the service IDs defined on the server as a choice, and reading them through
  `GET /serviceid/` was reserved for administrators — a user who held `enrollAPPLSPEC` got an empty choice and could
  never submit the enrollment. The endpoint now answers users as well, gated by `serviceid_list` in the `user` scope.
  Defining, changing and deleting a service ID stays with the administrator.

  **If you have any user policies defined**, grant `serviceid_list` alongside `enrollAPPLSPEC` to the users who should
  enroll such a token; without it the WebUI keeps reporting that the service IDs are unavailable. Installations without
  any policy in the `user` scope need no configuration: an unconfigured scope allows every action, so the enrollment
  works right away — and there, as with every other user-scope action, the names and descriptions of your service IDs
  are readable by every self-service user.

* **An application specific password token is only enrolled with a service ID that is defined.** `POST /token/init`
  with `type=applspec` stored whatever `service_id` was sent, including a name that no service ID definition carries.
  Such a token could never authenticate, because a service sends the service ID it belongs to and only a token with
  the same one answers for it. The service ID is now looked up among the defined ones — case-insensitively, the way
  the authentication compares it — and the request is refused with a 400 if it does not exist. **If you enroll these
  tokens through a script or a token event handler** (*additional parameters* of the *enroll* action), make sure the
  service IDs it passes are defined under *Config -> Service IDs*. A handler that names an undefined one enrolls no
  token and records the failure in its audit entry. Rolling such a token over needs a defined service ID as well.
  Existing tokens keep the service ID they were enrolled with.

  **Review your container templates** under *Config -> Container Templates* for an application specific password
  token: a container is created without any token that could not be initialized, and the reason is only written to
  the log, so a template naming a service ID that is no longer defined silently produces a container with one token
  missing.

* **A RADIUS token needs a RADIUS user.** `POST /token/init` refuses a RADIUS token with an empty `radius.user`
  with ERR905. Add the RADIUS user to scripts that enroll RADIUS tokens.

* **Token info that a token type maintains itself is no longer writable through the generic token info endpoints.** A
  token info entry can hold what a token authenticates with — the public key of a passkey, the server a RADIUS token
  forwards to, the answers of a questionnaire token — next to the free-form metadata an administrator keeps there.
  Every token type now declares the entries it maintains, and `POST` / `DELETE /token/info/<serial>/<key>` answer with
  a 403 for those. The `settokeninfo` action keeps working for free-form entries, and the values stay readable and
  usable in policy conditions.

  Only the entries a token type really maintains are affected. A per-token switch that privacyIDEA never writes
  itself, e.g. `multichallenge` of an indexed secret token or `polling_allowed` of a push token, stays free-form and
  keeps being set through the token info endpoint as before.

  The entries that do change over the lifetime of a token keep a way to be set, all of them through
  `POST /token/set` and its `set` action:

    * `count_auth_max`, `count_auth_success_max`, `hashlib`, `validity_period_start` and `validity_period_end`, as
      before.
    * the ones a token type declares settable, passed under their own name, e.g. `timeWindow` and `timeStep` of a
      TOTP token, `phone` of an SMS token, `email` of an email token, or `remote.user` and `radius.server`. Such an
      entry is only written to a token of a type that declares it, so a parameter cannot reach a different token
      type.
    * an offline refill token of an HOTP, WebAuthn or passkey token can still be deleted, which revokes the ability
      to refill offline OTP values, but it can no longer be set to a given value.

  The entries that have no way to be set are the ones that carry what a token authenticates with, e.g. the public key
  of a passkey, the TANs of a TAN token, the public id a Yubikey is recognized by, the answers of a questionnaire
  token or the public key of an SSH key token. Those change by enrolling or rolling the token over.

  The `set tokeninfo`, `increase tokeninfo` and `delete tokeninfo` actions of the token **event handler** are not
  affected, and neither are `pi-tokenjanitor find ... set_tokeninfo` / `remove_tokeninfo`, `privacyidea-token-janitor`
  and `privacyidea-get-unused-tokens mark`. They are configured or run by whoever operates the server and keep writing
  every entry, e.g. `next_pin_change` to have a user change the PIN. **Review your scripts** that call the token info
  endpoints if any of them writes an entry a token type maintains.

  Two further consequences: the SSH key of an SSH key token can no longer be changed through the token info endpoint —
  re-enroll the token with the new key instead — and a repeated `POST /token/init` for an already enrolled token no
  longer rewrites its `<tokentype>.*` entries, which is what `POST /token/set` is now for.

  `GET /token/` reports the affected entries per token as `readonly_info_keys`, `undeletable_info_keys` and
  `settable_info_keys`, which is what the WebUI uses to decide which entries it offers to edit and to delete.

* The optional Redis challenge cache (`PI_REDIS_CACHE_CHALLENGES`) is new in this release. If you enable it, be aware
  that authentications that are mid-flight at the moment of any subsequent upgrade may need to be restarted by the
  user - same expectation we already set for the SQL schema upgrade. See the "Redis cache" section of the documentation
  for the full payload-compatibility policy.

* Three further optional Redis caches are new in this release, each behind its own flag and **off by default**:
  `PI_REDIS_CACHE_USERS` (user store lookups), `PI_REDIS_CACHE_AUTH` (the entries of the `auth_cache` policy) and
  `PI_REDIS_CACHE_HEALTH` (the certificate health results behind the dashboard panel). Enabling them changes where the
  data lives, not what it means. Two consequences are worth knowing before you switch them on: with
  `PI_REDIS_CACHE_AUTH` the `authcache` table stays empty and `pi-manage config authcache cleanup` has nothing left to
  do, and with `PI_REDIS_CACHE_USERS` a resolver's own `CACHE_TIMEOUT` still bounds how quickly a user change is
  noticed, because that per-process cache sits in front of the shared one. See the "Redis cache" section of the
  documentation.

* **The `auth_cache` policy no longer covers challenge-response, push, `passOnNoToken` and `passOnNoUser`.** The cache
  exists so that a client which authenticates again at short intervals — a VPN gateway reconnecting every hour, for
  example — may present the same credential instead of obtaining a new OTP. It now only holds a complete credential that
  was really verified, which means the credential of a single `/validate/check` request. Three kinds of successful
  authentication are no longer stored in the cache, and no longer answered from it:

    * **Requests carrying a `transaction_id`** (or its alias `state`), i.e. the response to a challenge. Such a request
      contains only part of the credential — the PIN was sent in the request that triggered the challenge — and a push
      token is confirmed on the phone and sends no credential at all, previously caching an *empty* credential that
      then authenticated on its own. **If you use `auth_cache` together with a challenge-response token type (including
      email, SMS and push, or HOTP/TOTP with the `challenge_response` policy), those users now authenticate against
      their token on every login.** Expect the corresponding load — LDAP binds, SMS and email dispatch — to return to
      one per authentication. The combination cannot be made to work: the PIN and the response arrive in two separate
      requests, so a complete credential to cache never exists.
    * **Requests with an empty or absent `pass`.** This also removes a `TypeError` (an HTTP 500 on an authentication
      that had already succeeded) when a client confirmed a push token and then omitted the `pass` parameter instead of
      sending an empty one.
    * **Authentications decided by `passOnNoToken` or `passOnNoUser`.** These succeed because the user has no token or
      does not exist, not because the credential was checked, so an entry kept authenticating after the policy was
      withdrawn or the user was given a token.

  **Clear the cache after the update if you used any of these combinations.** Entries written by the previous version
  are not touched by the update, and an entry holding the response to a challenge keeps authenticating on its own until
  it expires — the new rules decide what is written and what is looked up, they do not remove what is already there.
  Empty credentials are refused outright, so the push case is closed either way, but the remaining entries are only
  gone once you run:

      pi-manage config authcache cleanup --minutes 0

  With `PI_REDIS_CACHE_AUTH` the entries carry the policy's interval as their TTL and expire on their own, at the
  latest after the first interval of the policy that wrote them.

  `passthru` against a RADIUS server is unchanged and still caches what the remote server accepted, which means the
  remote system's replay protection does not apply for the duration of the policy. Keep the interval short if you
  combine the two.

* **Admin policies with `userlist`: `user` and `resolver` now limit the user list** — An administrator only sees
  the users and resolvers named in these fields. They name the users, not the administrator, who is set with
  `adminuser`. If you entered an administrator's own login name in `user`, move it to `adminuser`, otherwise that
  administrator only sees the user with that name. Such a policy never applied to that administrator alone: with
  `adminuser` left empty, it gave the user list to every administrator.

* **Admin policies with `auditlog` that name users or resolvers now grant no realm** — The audit log can only be
  restricted by realm, so such a policy showed every entry of its realms, or of every realm. Now the administrator
  only sees their own entries, unless another policy grants realms. To keep the previous visibility, grant the
  realms in a policy without users or resolvers. If `user` holds the administrator's own login name, move it to
  `adminuser`, as above.

* **Excluded resolvers in policies are enforced** — A resolver written with a leading `!` or `-`, for example
  `*, !ldap`, was ignored when policies were matched, so the policy still applied to that resolver. It is now left
  out, as an excluded realm or user always was. Check your policies with such resolver exclusions: they now apply to
  fewer users.

* **`clientapplication.lastseen` is written again.** Since 3.13 the column was only ever set when a client's row was
  first created: the update path assigned an attribute that is not the column, so the client list in the WebUI and the
  metering of plugin traffic showed when each client was *first* seen rather than last. This is fixed. Expect the
  timestamps in that list to start moving again, which may look like new activity where there is none.

* **Two write reductions are active by default** and change behaviour without any configuration. Both are intervals in
  seconds that can be set to `0` in `pi.cfg` to restore the previous per-request behaviour:

  * `PI_CLIENTAPPLICATION_WRITE_INTERVAL` (default `60`) - a client's `lastseen` is refreshed at most once per interval
    per worker process instead of on every request, so it can be up to a minute behind.
  * `PI_SUBSCRIPTION_COUNT_INTERVAL` (default `60`) - the number of users with active tokens is reused between
    subscription checks, so a user who is given a token may take up to a minute to count towards the subscription. The
    number is always recounted before a subscription can be declared exceeded, so no authentication is ever refused on
    the strength of a stale count, and the subscription overview and the statistics task keep counting exactly.

* **HTTP API change** - `GET /token/challenges/...` no longer returns the `id` field for each challenge. The integer ID
  was the SQL primary key, never a stable cross-deployment identifier, and it was incompatible with the new Redis-backed
  challenges which have no SQL row. Use
  `transaction_id` (already present, identical across both backends) instead. The change affects
  `GET /token/challenges/`, `GET /token/challenges/<serial>`, and the new
  `GET /token/challenges/user` endpoint. Integrations that indexed responses by `id` need to be updated to use
  `transaction_id`.

* A new `hide_version` policy action (scope `hardening`) lets you suppress the privacyIDEA version (`version` /
  `versionnumber`) from API responses and the WebUI for unauthenticated requests. Authenticated requests still receive
  it:
  an admin or user with a valid token (e.g. the WebUI's `/config` call after login) sees the version as before, so the
  WebUI keeps showing it.

* When the `hide_version` policy is active, `version`/`versionnumber` are also removed from API responses to
  unauthenticated callers such as
  `/validate/check`. This is intentional (defense in depth). Do not rely on the version field to decide whether the
  server supports an operation — use the relevant capability flags in the response instead.

* Independently of that policy, the health-check endpoints (`/healthz`,
  `/healthz/livez`, `/healthz/readyz`, `/healthz/startupz`) **no longer return the `version`/`versionnumber` fields at
  all**. These probes are unauthenticated and the version is not needed for liveness/readiness; evaluating the policy is
  deliberately avoided here so the checks stay dependency-free and keep answering even when the database is unavailable
  (policy evaluation reads the cached configuration, whose freshness check still touches the database). If you relied on
  scraping the privacyIDEA version from a health endpoint, read it from an authenticated endpoint instead.

* Sensitive configuration values (passwords, secrets) are no longer returned in plaintext by the REST API. Affected
  endpoints: CA connectors (`GET /caconnector`), machine resolvers (`GET /machineresolver`), RADIUS servers
  (`GET /radiusserver`), SMS gateways (`GET /smsgateway`), and SMTP servers (`GET /smtpserver`). Secret fields are now
  replaced with a censored placeholder (`__CENSORED__`) in API responses. **If you have external tools or scripts** that
  read configuration via these API endpoints and rely on retrieving the actual secret values, they will now receive the
  placeholder instead. Sending the placeholder back in a PUT/POST request preserves the existing stored value (it is not
  overwritten). To set a new secret, supply the actual new value.

  The schema update also stores the options of an SMS gateway whose name contains `PASSWORD` or `SECRET` encrypted.
  In a multi-node setup, do not keep a node of an earlier version serving the updated database: it would send the
  encrypted value to the SMS gateway instead of the secret.

* A new pre-aggregated `metric_aggregate` table backs the *Resolver Timing* and *Notification Delivery*
  dashboard panels. The schema migration creates the table empty. Without a cleanup the table grows unbounded, so
  `pi-manage config metrics cleanup` has to run regularly: it deletes the rows older than 24 hours, the most the
  dashboard panels show. The Ubuntu packages and the Docker image schedule it daily; on an installation from PyPI add
  it to your crontab. If you prefer not to record metrics at all, set `PI_NO_INTERNAL_METRICS = True` in `pi.cfg` - the
  dashboard panels will show no data and the table stays empty.

* The `/validate/samlcheck` endpoint has been removed (deprecated in 3.11). The
  `ReturnSamlAttributes` and `ReturnSamlAttributesOnFail` system configuration options are removed along with it; the
  corresponding WebUI controls are gone and stored values become inert. Switch any clients to `/validate/check` with the
  authorization policies `add_user_in_response` and/or
  `add_resolver_in_response`; user attributes are then returned under
  `detail.user` (and resolver/realm under `detail.user-resolver` /
  `detail.user-realm`) instead of inside `result.value.attributes`.

  **No direct replacement for `ReturnSamlAttributesOnFail`**: the
  `add_user_in_response` policy only fires when authentication succeeds, so applications that relied on receiving user
  attributes on a failed authentication need to be reworked (e.g. look the user up via the user API on the relying-party
  side).

* A new admin policy action `get_user_internal_attributes` controls who may read the privacyIDEA-internal user
  attributes (e.g. `fido2_user_id`, `last_used_token`) via the new `GET /user/internal_attribute` endpoint and the
  *Internal attributes* panel in the user details view. **If you have any admin policies defined**, your administrators
  will not be able to read these attributes until you grant them this action — review your superuser/helpdesk policies
  and add `get_user_internal_attributes` where needed. Installations without any admin policies are unaffected (all
  actions remain allowed).

* Internal user state (the `fido2_user_id` value and `last_used_token_*` entries) is moved out of the
  `customuserattribute` table into a new `internaluserattribute` table during the schema update, and the original rows
  are then deleted from `customuserattribute`. Because the migration both moves and deletes these rows, run the schema
  update with the privacyIDEA service stopped. In a multi-node setup, do not keep an old version serving while the
  upgrade runs: a concurrent old-version node could write these values back into `customuserattribute` and have them
  dropped by the cleanup. (Single-node / offline upgrades are unaffected.)

* The `u2f` token has been removed. It no longer functions. If you have any tokens of this type left, the schema update
  will flip them to `tokentype='deprecated'` and disable them, preserving the original type in
  `tokeninfo['original_tokentype']`. The migration logs a loud warning with the count at upgrade time. Existing u2f
  tokens remain visible in the token list but can no longer be used to authenticate. Clean them up when you are ready
  with:

      pi-tokenjanitor deprecated delete u2f

* The `rollout_state` of fully enrolled tokens has changed. Previously, tokens that completed enrollment could have an
  empty string (`""`) as their `rollout_state`. Now, fully enrolled tokens have the `rollout_state` set to `enrolled`. A
  database migration script updates all existing tokens with an empty or `NULL` `rollout_state` to `enrolled`. If you
  have custom code or external tools that check the `rollout_state` of tokens (e.g. by comparing against an empty
  string), you need to update those checks to also handle the value `enrolled`.

  For the `rollout_state` condition of an **event handler**, an empty string (`""`) and `enrolled` are treated alike,
  so a condition that uses either one to mean "fully enrolled" keeps matching after the migration. Previously only
  push, WebAuthn, passkey and certificate tokens were set to `enrolled`, now every token type is. A condition
  `rollout_state` = `enrolled` therefore also matches HOTP, TOTP, SMS, email and all other tokens now, and a condition
  with an empty string also matches the push, WebAuthn, passkey and certificate tokens. Add a `tokentype` condition to
  a handler that is meant for particular token types. You can find these handlers under *Config -> Events* by
  reviewing the handlers whose conditions reference `rollout_state`.

* `GET /user/` now honours the `resolver` parameter. Previously, combining `realm` and `resolver`
  ignored the resolver and returned every user of the realm, and a `resolver`-only query fanned out
  to every sibling resolver in the realms containing it (so the `resolver` field of a returned user
  could be a different, higher-priority resolver). Now `realm` + `resolver` returns only that
  resolver's users within the realm (an empty result if the resolver is not part of the realm), and
  a `resolver`-only query returns only that resolver's users. If you have scripts or integrations
  that call `GET /user/` with a `resolver` parameter and relied on the old behaviour, review them.

* Realm-restricted admins with the `userlist` right now see users from **all** realms granted to them, not just one.
  Previously, when such an admin called `GET /user/` without an explicit `realm`
  parameter, only the users of a single realm were returned (the first realm of the first matching
  `userlist` policy), even when the admin was authorized for several realms — whether through one policy listing
  multiple realms or through multiple policies. The endpoint now returns the union of users across every granted realm.
  If you have admins that should stay scoped to a single realm, review their `userlist` policies to confirm they grant
  only the intended realms.

* Resolvers within a realm that share the same priority are now sorted **alphabetically by name**. Previously, the order
  was undefined and depended on the database insertion order, which could differ between SQLite, PostgreSQL and MariaDB.
  If you rely on a specific resolver ordering within a realm, make sure each resolver has an explicit, distinct
  priority.

* **A failing event handler no longer aborts the request.** Previously any exception raised by an event handler ended
  the request with an error, so a single unreachable SMTP server or a broken script could make token enrollment or
  authentication fail. A failing handler is now best-effort: the failure is written to the audit log (`success=False`,
  with the exception class in the `info` column), the remaining handlers still run, and the request continues. The
  exception text itself only goes to the privacyIDEA log, not into the audit database, because it can contain the
  parameters of the forwarded request.

  This is configurable per event handler binding with the new **Abort on error** option (API parameter
  `abort_on_error`, new column in the `eventhandler` table). Enable it for a binding whose result the request itself
  consumes — otherwise the handler silently not running changes what the client receives. The clearest cases are a
  **response mangler** that removes data from a response (if it does not run, the data is sent to the client) and a
  **request mangler** that overwrites request parameters (if it does not run, the endpoint uses the values the client
  sent). Review your handlers under *Config -> Events* and decide for each whether a failure should fail the request.

  The schema update sets `abort_on_error` for existing **Federation** handlers, because a federation handler replaces
  the response with the one of the remote privacyIDEA: continuing without it would answer the client with the locally
  generated response as if the remote server had produced it. All other existing handlers keep the new best-effort
  behaviour. If you would rather have a failed federation request answered locally, clear the option for those handlers
  after the update.

  A handler whose conditions can not be evaluated, e.g. because the user store can not be reached, counts as failed
  the same way.

  Note that a post-event handler runs after the API function has already done its work, so aborting the request there
  reports an error for an operation that partly happened — the local token was created, only the forwarded request
  failed.

* **Request mangler with *reset user*** — The option now also takes effect when the handler sets a fixed value, i.e.
  without a match parameter. Previously only the match pattern branch reset the user. A pre-event handler on
  `/validate/check` that sets `realm` with *reset user* now authenticates the user in that realm, so the policies and
  the tokens of that realm apply. Review such handlers.

* **Tags of the event handlers** — The texts of the event handlers render some tags differently:

    * `{ua_browser}` is the name of the client application, e.g. `privacyidea-cp`. It rendered `None` before.
    * A tag without a value renders an empty string instead of `None`, e.g. `{serial}` for an event without a token.
    * In *set description* and *set tokeninfo* of the token handler, `{username}` and `{userrealm}` name the owner of
      the token and `{admin}` and `{realm}` the acting administrator, so `{realm}` is empty for a `/validate/check`
      request. `{username}` and `{realm}` rendered `N/A` before.
    * The webhook handler sends JSON data with *replace* enabled completely. Previously only the first key of every
      level was sent. A stored *replace* value of `False` no longer enables the replacement.
    * The value of the custom user attributes handler and the description and info values of the container handler are
      tag-rendered as well. Write `{{` and `}}` for a literal brace.

* **`POST /token/lost` is restricted to administrators**, like its `losttoken` policy action. A user can no longer mark
  a token as lost, and a token event handler bound to `token_lost` only runs for a request of an administrator.

* **Machine `hostname` in `GET /machine/` is always a list.** The LDAP machine resolver previously returned a single
  string (e.g. `"dc01.example.test"`); it now returns a list (e.g. `["dc01.example.test"]`), consistent with the hosts
  resolver and the documented API.

* **HTTP API change** - `GET /container/` now filters by the realm of the assigned user when `realm`
  is given without `user`, listing the containers of all users of that realm. Previously such a request returned an
  empty list, because the realm was only ever applied together with a resolved user id. Note that `realm` (the realm of
  the assigned user) and `container_realm` (the realm of the container itself) are still two distinct filters. A realm
  that does not exist matches nothing, like any other filter value that does not exist. A `user` that can not be
  resolved to a user id is now rejected with a 400 instead of being answered with an empty list, because the request
  would otherwise be filtered by the realm and the resolver alone and return the containers of other users. Scripts that
  pass a stale or misspelled user name to `GET /container/` and relied on getting an empty result need to handle the
  error.

* **The initial token transfer of a smartphone container only takes over related tokens.** During the first
  synchronization of a registered smartphone container, the policy `initially_add_tokens_to_container` lets the server
  add the tokens the client reports to the container. Which of them are taken over is now restricted: a token that is
  assigned to a user is only added if the user is an owner of the container, and an unassigned token is only added if it
  shares a realm with the container. The realm rule preserves the main use case of the policy: tokens that are
  prepared in advance for a user that is not known yet. A token that has neither an owner nor a realm can not be related
  to the container and is no longer taken over; if you prepare tokens that way, put the tokens and the container into a
  realm. A token that is already part of another container is no longer taken over either — moving a container with
  all its tokens to a new device is what a container rollover is for.

* **HTTP API change** - the `resolver` and `userid` filters of `GET /token/` are now applied. Both parameters have
  always been accepted and documented, but they never became a condition of the query, so a request carrying one of them
  returned *all* tokens instead of the tokens of that resolver or of that user id. `resolver` is matched
  case-insensitively and `*` acts as a wildcard in both, consistent with `GET /container/`. Since only a token that is
  assigned to a user can match either filter, tokens without an owner are no longer part of such a result. Saved
  filters, scripts and integrations that pass `resolver` or `userid` will therefore receive fewer tokens than before -
  namely the ones they asked for.

* **HTTP API change** - `GET /token/?realm=<name>` now returns an empty list if the realm does not exist, instead of
  answering with a 404 `ResourceNotFoundError`. An unknown value matches nothing, the way every other filter of the
  endpoint (including `tokenrealm`) already behaves. A `user` that can not be resolved to a user id is still rejected
  with a 400, because the request would otherwise be filtered by the realm and the resolver alone and return the tokens
  of other users.

* **Policies with a User Agent condition are no longer dropped when no user agent is known.** Listing the policies
  without a user agent - which is the case for `pi-manage config export`, for the configuration report of
  `GET /system/documentation`, and for the internal check whether a scope contains any policy at all - previously
  omitted every policy that carries a `User Agent` condition. Such a policy was therefore missing from a configuration
  export (#5683), and a scope whose policies all carry a User Agent condition was treated as if it had no policies. All
  of these now see the complete set of policies.

  **This changes who is allowed what** in the `admin` and `user` scopes. Those scopes allow everything as long as they
  contain no policy at all, and deny everything that is not explicitly granted as soon as they contain one. A scope
  whose only policies carry a User Agent condition was therefore treated as empty and allowed everything; it now counts
  as configured, and a request arriving with a different user agent is denied unless a policy grants the action to it.
  For example, if your only `user` scope policy grants `enrollpin` limited to `privacyIDEA-WebUI`, users can still set
  their PIN through the WebUI, but a request from another client is refused.

  **WARNING**: in the `admin` scope this can lock you out. If **every** policy in your `admin` scope carries a User
  Agent condition, then before the update administrators kept full rights no matter which client they used, and after
  the update they only have the rights of the policies that match their user agent - none, if no policy names it. An
  admin policy limited to, say, `privacyIDEA-CP` will leave you unable to administrate through the WebUI, including
  unable to edit the very policy causing it.

  **Before updating**, check your `admin` scope policies under *Config -> Policies* for a User Agent condition. If any
  are present, make sure that at least one **active** `admin` policy grants your administrators their rights either with
  no User Agent condition at all or with a condition that includes the client they administrate with
  (`privacyIDEA-WebUI` for the WebUI). The same review applies to the `user` scope, where the consequence is users
  losing self-service rights rather than a lockout.

  If you are already locked out after the update, the policy can be disabled from the command line on the server, which
  does not go through the policy check:

      pi-manage config policy list
      pi-manage config policy disable <name>

  Installations that do not use the User Agent condition are unaffected.

* **HTTP API change** - `POST /container/<serial>/realms` now returns the status of each realm in a `realms`
  sub-dictionary instead of putting the realm names next to the `deleted` flag. The response was
  `{"realm1": true, "realm2": false, "deleted": true}` and is now
  `{"realms": {"realm1": true, "realm2": false}, "deleted": true}`. The `deleted` entry keeps its place and its
  meaning. The old shape reserved the key `deleted` in the same dictionary that carries the realm names, so a realm
  that is actually named `deleted` had its status overwritten by the flag: attaching it was reported as a failure, and
  detaching it was reported as the realm still being attached. Scripts and integrations that read
  `result.value.<realm>` have to read `result.value.realms.<realm>` instead; the WebUI does not read the response and
  is unaffected. `pi-token-janitor find ... set_realm` no longer omits a realm named `deleted` from what it reports.

* **`/auth` failure message change** — A failed login at `POST /auth` now reports
  `"Authentication failed."` instead of `"Authentication failure. Wrong credentials"`. The old wording was returned for
  *every* kind of failed login, not only for wrong credentials: a missing `password` parameter, a user who exists in no
  resolver, a user with no tokens assigned, a disabled or revoked token, and failures nothing classified at all.
  The error id is **unchanged** (`4031`), as is the HTTP status (`401`), so integrations that branch on the error
  code or status are unaffected. Only clients that match on the literal message string need updating — and the specific
  reason is still available where it always was: in `detail.message` (unless the `hide_specific_error_message` policy
  masks it) and, for an admin, in the authentication log's event type.

* **`pi-manage config export`** — The password entries of the global configuration are now exported decrypted, like
  every other secret in the export, so the importing instance can encrypt them with its own key. `--censor` now also
  censors the client secret of a SCIM resolver. An export written by an earlier version contains the password entries
  encrypted with the key of its instance, and importing it stores them unusable: set them again after importing such
  a file.

* **`pi-manage config import`** exits with status 1 if a type of configuration in the file could not be imported
  completely. Previously it reported the error and exited with status 0. Every policy is imported on its own, so a
  refused policy no longer stops the import of the policies after it. `--skip-invalid` drops the policy actions that
  do not exist (any more) instead of refusing the policy.

* **`pi-manage config realm delete`** asks for a confirmation to delete the custom user attributes of a realm that still
  has some. Without a terminal this ends the command with status 1; pass `--delete-custom-attributes` in a script.

* **Token janitors** — `privacyidea-token-janitor find --orphaned-on-error` now defaults to `False`: a token whose
  user lookup fails with an error, e.g. because the LDAP server cannot be reached, no longer counts as orphaned
  unless you pass `--orphaned-on-error True`. In both token janitors `--orphaned`, `--active` and `--assigned` accept
  `true`/`false`, `1`/`0`, `yes`/`no` and `on`/`off` and reject any other value instead of reading it as false.
  `update` keeps the OTP counter, the fail counter and the token kind of each token.

  **Check your scripts and cron jobs that call `privacyidea-token-janitor`**: it read `1`, `yes` and `on` as **false**
  for `--active` and `--assigned`, now they mean true. `find --assigned 1 --orphaned 1 --action delete` used to select
  no token and now deletes the assigned orphaned tokens. `None` is refused now. Its banner is written to stderr, so the
  output of `--action listuser` or `--action export` no longer starts with it, and `--action export --csv` writes the
  time step of a TOTP token as a sixth column. In the output of `pi-tokenjanitor find ... list`, `realms` is a list.

* **`pi-manage audit rotate`** with watermarks now keeps exactly `--lowwatermark` entries. It used to count back from
  the id of the newest entry, which kept one entry more, and on Galera, which increments the ids by more than one,
  only a fraction of them, e.g. a third with an increment of 3: there the audit table keeps more entries after the
  update. A negative `--lowwatermark` is rejected.

* **`privacyidea-pip-update -f`** only skips the confirmation question and runs the database schema upgrade as well;
  pass `-n` to skip the schema upgrade.

* **Tokens of a deleted resolver** — A token whose owner belongs to a resolver that is in no realm any more, e.g.
  because the resolver was deleted, was left out of every token list and could neither be found nor deleted through
  the WebUI, the API or the token janitors, while the subscription still counted it. Such a token belongs to no node
  and is now listed on every node, so the token lists can show tokens that were not visible before. The token janitors
  find them as orphaned, e.g. `pi-tokenjanitor find --orphaned true list`.

* **Removed scripts** — `reset-privacyidea`, `privacyidea-create-certificate`, `privacyidea-export-linotp-counter.py`,
  `privacyidea-export-privacyidea-counter.py`, `privacyidea-migrate-linotp.py`, `privacyidea-sync-owncloud.py`,
  `creategoogleauthenticator-file` and `getgooglecodes` are no longer installed. They did not work with the current
  dependencies, and `reset-privacyidea` deleted the encryption key and dropped the database without asking.

## Update from 3.12 to 3.13

* `enrollpin` right enforcement has been made stricter. If you try to enroll a token with a PIN but do not have the the
  right, the enrollment will be denied with a PolicyError.

* Database changes:

    * In the `pidea_audit` table the size of the signature column is increased to support 4096 Bit RSA signatures.
    * The size of the `id` column in the `pidea_audit` table is enhanced from int to bigint.
    * The table `smtpserver` gets a new boolean SMIME column.
    * On existing installations the missing `tokencredentialidhash_seq` is created

## Update from 3.11 to 3.12

* To enable the preview of the new WebUI, edit `pi.cfg` and add the following two lines:

  `PI_STATIC_FOLDER = "static_new/"`

  `PI_TEMPLATE_FOLDER = "static_new/dist/privacyidea-webui/browser/"`

  If you are updating to 3.14 or later, skip this: the new WebUI is served by default there and these two lines are
  not needed any more. See "Update from 3.13 to 3.14".

* The behaviour of the Certificate Token changes when the certificate key-pair is created by privacyIDEA. The secret key
  will not be saved to the tokeninfo anymore. Instead, only the PKCS12 container will contain the secret key. The PKCS12
  container will be available in the tokeninfo and will be encrypted either with the token PIN or a generated password
  which is shown to the user during rollout, but only once!
* The directory containing the database schema update scripts moved into the `privacyidea` package. The parameter `-d`
  is not required anymore to run database migration commands.
* The `u2f` token has been added to the list of non-enrollable token types because it is no longer supported by most
  browsers. Existing tokens can still be used. The enrollment can be enabled by adding the type `u2f` to the
  configuration option list `PI_ENABLE_TOKEN_TYPE_ENROLLMENT`.
* Some migration scripts for the database schema update have been identified to cause problems in some cases when
  upgrading from a version smaller than privacyIDEA v3.9. Please check the output of the migration steps for potential
  problems.

## Update from 3.10 to 3.11

* To improve consistency of conditions for policies and eventhandlers, tokens that are not in any realm will not be
  listed for users with access restricted to a realm (i.e. helpdesk admins). The user with access restricted to a realm
  will now only be able to see the token that are in that realm. Users whose access is not restricted to any realm will
  still see all tokens. This restriction is currently for all token and container operations except for the user
  assignment. So for example, a helpdesk admin of realm A can still assign a token without a realm to a user in realm A,
  but the serial of the token is required.
* The webauthn JavaScript submodule was removed and replaced with a static file. When using a Git-Checkout you probably
  need to remove the directory/submodule before updating.
* Deprecation:
    * `/validate/samlcheck`: The endpoint will be removed in the future version **3.12**. This also removes the
      `Include SAML attributes in the authentication response` configuration option. If you are using that endpoint for
      one of your applications, please start using `validate/check` with the policies
      `add_user_in_response` and/or `add_resolver_in_response`.
    * Authorization Policies `no_detail_on_fail` and `no_detail_on_success` since they break challenge-response
      authentication.

## Update from 3.9 to 3.10

* Due to stability and performance reasons, unanswered challenges will remain in the database table and are not cleaned
  up automatically. This can be achieved with the command `pi-manage config challenge cleanup`. A commented line in the
  privacyIDEA crontab-file is added as an example to perform this cleanup regularly.
* The `PI_NODES` configuration option is not used anymore. The nodes will be added to the database with a unique
  identifier for each installation.
* The columns *user_agent*, *version*, *container_serial* and *container_type*
  were added to the table `pidea_audit`. If you are running the Audit table on a different database, then you need to
  add these columns manually!
* Due to the rewrite of the CLI tools, some commands have been removed or changed. For `pi-manage` these changes can be
  found here:
  https://github.com/privacyidea/privacyidea/wiki/concept:-Migrate-to-click-framework#changes-of-the-commands

## Update from 3.8 to 3.9

* The response of the API `POST /auth` has changed if the WebUI policy action
  `login_mode` is set `privacyIDEA` and the user has a challenge-response token. Until version 3.8 an error-response was
  returned which contained the necessary data for the WebUI to ask for the corresponding response. Since version 3.9 the
  initial request now returns a valid response with the challenge-data but without the authentication token (#3436)
* To enhance the functionality of SSH key assignment, the REST API for GET /application has changed. The options of an
  application are now returned like:
  ```json
   {"luks": {"options": {"slot": {"type": "int"},
                         "partition": {"type": "str"}},
      "ssh": {"options": {"user": {"type": "str"}},
      "otherapplication": {"options": {"optionA": {"type": "int",
                                                   "required": True}}
   }
  ```
  Unless you are using this API call directly, this is not relevant for normal operation.

* The database table `serviceid` is added, there is no data migration necessary.

* The SQL ORM SQLAlchemy is updated to version 1.4 which makes some changes under the hood (i.e. Sequences are now
  supported with MariaDB > 10.3).

Be sure to run the schema update script!

## Update from 3.7 to 3.8

* The algorithms for WebAuthn tokens have been enhanced. This is why it was necessary to change the policy definition
  for WebAuthn Token enrollment. The enrollment policy action name `webauthn_public_key_credential_algorithm_preference`
  will be changed to `webauthn_public_key_credential_algorithms`. The values will also be adapted from
    * `ecdsa_preferred` -> `ecdsa rsassa-pss`
    * `ecdsa_only` -> `ecdsa`
    * `rsassa-pss_preferred` -> `rsassa-pss ecdsa`
    * `rsassa-pss_only` -> `rsassa-pss`
      Existing policies are changed in the schema update script.

Several database changes have been added. These are all *adds* without data migration.

* Several datatime columns get an index.
* New tables "tokengroup" and "tokentokengroup".
* Sequence for the tables "customuserattribute" has been added.
* The size of the "key_enc" column in the table "token" has been increased.
* The "pidea_audit" table gets a new column "thread_id". If you are running the Audit table on a different database,
  then you need to add this column manually!

Be sure to run the schema update script!

## Update from 3.6 to 3.7

* The database schema in table "machinetoken" was changed to support a new way of handling offline tokens.
* The notification handler can contain more complex reply_to emails. The handler options were adapted in the database.

Be sure to run the schema update script!

## Update from 3.5 to 3.6

* Up to version 3.5 TLS autonegotiation was used for LDAP resolvers, if no specific TLS_VERSION was specified. For
  security reasons this is not supported anymore, thus the migration script sets resolvers without a configured
  TLS_VERSION to 1.2.

  **WARNING**: On Ubuntu 20.04 using TLS 1.0 will fail and users will not be found. Either change to TLS 1.2 before
  running the update or use a local admin to change the TLS version after the update.

Be sure to run the schema update script!

## Update from 3.4 to 3.5

* The audit log table now also records the start date and the duration of a request. If you are running the Audit table
  on a different database, then you need to add this column manually!

* The authcache database table gets a longer column "authentication"
  to cope with the longer Argon2 hashes.

Be sure to run the schema update script. The current database schema now is d5870fd2f2a4.

## Update from 3.3 to 3.4

* Policies can now contain the privacyIDEA node as condition.

  Be sure to run the schema updates in you pip installation. Ubuntu or CentOS installations will run the schema update
  automatically.

* The SMS Gateway database tables have been enhanced with an additional constraint on the type of the options.

  The data in the column "Type" of the database table "smsgatewayoption"
  will be migrated by the schema update script. If you are using SMS Gateways, check your gateway configuration after
  the update.

## Update from 3.2 to 3.3

* Admin policies now do have a destinct admin username field.

  The normal username field will not be used for the admin user anymore but can be used for normal users. The SQL
  migration script migrates existing admin policies by moving the usernames of administrators to the new username field.

* PostgreSQL database adapter removed from default installation

  When installing privacyIDEA from github or via Pypi, the ``psycopg2`` package won't be installed anymore. Instead one
  can use
  ``pip install privacyIDEA[postgres]`` to also install the required packages.

* Internal signature of the tokenclass method

  ``get_default_settings`` changed. If you added your own tokenclass, please assure to update your function signature.

* Output of Logger Audit changed

  The log-message of the Logger Audit is now converted to a JSON-encoded string sorted by keywords. This could
  potentially mess up subsequent reporting configurations.

* Update of some HTML templates due to update of UI components

  Several HTML templates have changed and might render custom templates unusable. Please check your custom templates and
  compare to these changes:
    - File upload component changed
    - Switch ``pattern`` to ``ng-pattern`` to avoid error message in console
    - Accordion component changed
    - Pagination component changed
    - Tooltip component changed

## Update from 3.1 to 3.2

* Change to Python 3

  The built Ubuntu und CentOS packages are now built with Python 3. The virtual environments thus have changed. If you
  have any changes like customizations under /opt/privacyidea/lib/python2.7/ these will not be found anymore and the
  WebUI could result in not being accessible. This could be relevant when using ``PI_CUSTOM_CSS = True``
  or ``PI_CUSTOMIZATION`` in your pi.cfg file.

  You will have to move the corresponding files to /opt/privacyidea/lib/python3.x/...

* MySQL-python obsolete

  With the change to Python 3 the MySQL DB driver has become obsolete since it is not supported under Python 3 anymore.
  If your current DB URI starts with "mysql://", the update script will automatically change this to
  "mysql+pymysql://" to assure further operation under Python 3.

* REST API

  The endpoints "GET /event" has been changed to "GET /event/"
  since it returns a list of events. The endpoints "GET /smsgateway" has been changed to
  "GET /smsgateway/"  since it returns a list of events.

## Update from 3.0 to 3.1

* Policies

  In the scope admin a new action "tokenlist" was added. This action assures, that admins can only list tokens in
  certain realms. Without this action, and administrator can not view any tokens. To allow all administrators to still
  list tokens, during migration from 3.0 to 3.1 a new policy **pi-update-policy-b9131d0686eb** is automatically created.

  After the update you might want to review this policy and the token list rights of your administrators.

  **Note**, that due to the naming of this auto-generated policy, it is not possible to modify this policy. You can
  still disable and enable or delete this policy.

## Update from 2.23 to 3.0

* Database

  **WARNING**: Be sure to run a backup of your database before upgrading!
  The database schema in regards to the token assignment is changed. The token assignment is moved from the table
  "token" to the table
  "tokenowner". The user columns in the "token" table are deleted and migrated to the "tokenowner" table.

* The packaging for ubuntu has changed. While privacyIDEA 2.23 was installed into the system environment, the ubuntu
  packages starting with privacyIDEA 3.0 will install the software in the Python virtual environment at
  /opt/privacyidea. However, the debian package update process will take care of this.

  But this also means that the apache configuration was changed slightly. In
  /etc/apache2/sites-available/privacyidea.conf a line
  "WSGIPythonHome /opt/privacyidea"
  was added. Unless you modified the file privacyidea.conf, the update process will take care of this automatically.

* Package dependencies:

  A lot of changes will be introduced in privacyIDEA 3.0, most notably the Python 3 compatibility.

    * Removed packages:
        * matplotlib
        * pandas
        * PyCrypto
    * Added packages:
        * cryptography (2.4.2)
    * Updated packages:
        * smpplib (0.1 -> 2.0)
        * pytest (3.6.0 -> 3.6.1)
        * requests (2.18.4 -> 2.20.0)
        * PyYAML (3.12 -> 5.1)

* Due to the switch from PyCrypto to cryptography, the calculation of signatures changed. In order to be able to verify
  old audit entry signatures, PI_CHECK_OLD_SIGNATURES must be set to "True" in your pi.cfg.

## Update from 2.22 to 2.23

* An additional dependency python-croniter was added. Thus you need to run "apt dist-upgrade" on Ubuntu systems, to also
  install this new dependency.

* When upgrading on Ubuntu using apt, you will be notified, that pi.cfg was changed by the maintainer. This is fine. You
  must keep your pi.cfg, so press "N"!
  This is due to the PI_ENGINE_REGISTRY_CLASS which is set to "shared" on new installations. If you want to, you can set
  PI_ENGINE_REGISTRY_CLASS = "shared"
  in your pi.cfg manually.

* The database schema was changed. The meta packages on Ubuntu privacyidea-apache2 and privacyidea-nginx should take
  care of this. The last version of the DB schema will be 1a0710df148b

## Update from 2.21 to 2.22

* There are currently version conflicts with the packages of ldap3 and pyasn1 that privacyIDEA depends on.

  **Our recommendations**:
    * Use either **ldap3 2.1.1** and **pyasn1 0.1.9**
      or **ldap3 2.1.1** and **pyasn1 0.4.2**.
        * The Ubuntu installation comes with ldap3 2.1.1 and pyasn1 0.1.9.
        * Virtualenv installation comes with ldap3 2.1.1 and pyasn1 0.4.2. With ldap3 2.1.1 and pyasn1 0.4.2, StartTLS
          will not work! LDAPS will work.
    * We added pull requests to ldap3 and also added workarounds in privacyIDEA 2.22. With the next release of ldap3 all
      version conflicts should be solved.
    * Here are some of the issues resulting from the version conflicts:
        * ldap3 2.1.1, pyasn1 0.4.2: Attempts to use STARTTLS fail with an exception (Issue #885)
        * ldap3 >= 2.4: User attributes are not retrieved properly (Issue #911)
        * ldap3 == 2.4.1: UnicodeError on authentication, token view displays resolver errors (Issue #911)
        * ldap3 == 2.4.1: Cannot search for non-ASCII characters in user view (#980)
* The size of the ``serial`` column in the ``pidea_audit`` database table was increased from 20 to 40 characters. Please
  verify that your database can handle this increasing of the table size!
