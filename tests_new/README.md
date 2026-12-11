# New test suite

This folder holds the rewritten test suite (#6368). It replaces `tests/` area by area. New tests go here, not into
`tests/`. When the old suite is gone, this folder is renamed to `tests/`.

Every test here runs on its own, in any order and in parallel.

## Running the tests

Install `tests/requirements.txt` first. `pyproject.toml` passes `--allow-unix-socket`, which needs `pytest-socket`;
without it every pytest run stops with "unrecognized arguments".

```bash
python -m pytest tests_new                                 # all
python -m pytest tests_new/api/validate/                   # one folder
python -m pytest tests_new/<path>/test_<name>.py           # one file
python -m pytest "tests_new/<path>/test_<name>.py::<test>" # one test
python -m pytest -n auto tests_new                         # parallel
python -m pytest -p randomly tests_new                     # random order, as CI runs it
python -m pytest -p randomly --randomly-seed=1234 tests_new  # repeat the order of a failed run
```

Without `TEST_DATABASE_URL`, or with an in-memory SQLite URL, each process uses a temporary SQLite file.

Always run this folder on its own, never together with `tests/` (`pytest tests tests_new`). Both suites set up the
database, the time zone and SQLAlchemy listeners for the whole process, and get in each other's way. A bare `pytest`
runs only `tests/` (`testpaths` in `pyproject.toml`).

`pytest-randomly` is off by default in `pyproject.toml`, because the old tests in `tests/` rely on their order. CI runs
this folder with `-p randomly -n <workers>`. The seed is printed at the top of each run.

CI runs this folder in its own workflow, `unit-tests-new.yml`: nightly and on pull requests that change `tests_new/`.
While the old tests stay, a pull request that changes only the product code runs only `tests/`. Run this folder locally
when you change code that it tests.

A network guard (`pytest-socket`) blocks connections to other hosts. Tests may connect to this machine only. A test
marked `@pytest.mark.integration` may connect anywhere. Markers have to be registered in `pyproject.toml`
(`--strict-markers`).

## Layout

The tests mirror the code: `privacyidea/lib/...` becomes `tests_new/lib/...`, `privacyidea/api/...` becomes
`tests_new/api/...`.

```
tests_new/
  conftest.py                  # app, app_context, clean_db, no_error_logs, make_token, make_policy, network guard
  helpers/                     # code only, its tests are in test_helpers.py
    asserts.py                 # assert_accepted, assert_rejected, assert_challenge, assert_error
    records.py                 # last_audit_entry, last_authentication_log_entry, authentication_log_reasons
    otp.py                     # HOTP and TOTP values and the RFC test vectors
    clock.py                   # NOW, the fixed moment tests set the clock to
    keys/                      # fixed key pairs for push and certificates
    directories.py             # LDAP directories
    smartphone.py              # push and passkey client
  doubles/                     # fixtures for external systems (pytest plugins), the strict SQLite
    smtp.py  http.py           # more follow: redis.py  ldap.py  radius.py  hsm.py  msca.py

  lib/                         # mirrors privacyidea/lib
    conftest.py                # fixtures only lib/ needs
    token/                     # test_auth_decision.py  test_query.py  test_failcounter.py ...
    tokens/                    # test_hotp.py  test_totp.py  push/test_enroll.py  push/test_challenge.py ...
    resolvers/                 # test_ldap_search.py  test_ldap_edit.py  test_sql.py ...
    policies/  conditional_access/  containers/  eventhandler/  auditmodules/  ...

  api/                         # one folder per module in privacyidea/api
    conftest.py                # api, admin_api, user_api, resolver1, realm1, realm2, cornelius
    validate/                  # conftest.py  test_check_user.py  test_check_serial.py  test_failcounter.py ...
    token/  policy/  auth/  container/  user/  realm/  system/  ...
    lib/                       # privacyidea/api/lib: test_prepolicy_enroll.py  test_postpolicy_*.py ...

  integration/                 # real servers: OpenLDAP, FreeRADIUS, Redis, PostgreSQL, SoftHSM2
  migrations/
  cli/                         # mirrors privacyidea/cli: pimanage/  pitokenjanitor/  tools/
```

Every folder has an `__init__.py`, so files with the same name in different folders do not collide.

- **Test path matches code path.** The tests for `privacyidea/lib/token/query.py` live in `tests_new/lib/token/`.
- **One file per group of behaviour**, at most about 500 lines. The name says what it covers: `test_failcounter.py`,
  not `test_validate_3.py`. A file that grows too large becomes a folder.
- **Fixtures as low as possible.** A fixture only `api/validate/` needs lives in its `conftest.py`. It moves up when
  a second folder needs it.
- **`lib/` tests the logic, `api/` what the request adds:** parameters, rights, policies, response format, audit.
- **Pure logic needs no app.** A test without the `app` fixture runs without database.
- **Real servers only in `integration/`.** These tests are marked `integration`. Until the first test against a real
  server exists, they run in `unit-tests-new.yml`; that test adds `-m "not integration"` there and a CI job of its own.
- **Nothing is imported from `tests/`.** Shared code lives in `helpers/` or in fixtures.

## What a good test looks like

Every test follows **F.I.R.S.T.**:

- **Fast:** only the setup it needs.
- **Independent:** builds its own state through fixtures. Runs alone and in any order. Leaves nothing behind.
- **Repeatable:** controlled clock, no network, no `sleep`. Same result on every machine, serial or parallel.
- **Self-validating:** passes or fails on its own, nobody has to read logs. Turns red when the behaviour breaks, and
  only then.
- **Timely:** written together with the code change.

In addition:

- **One behaviour:** one test checks one behaviour, and its name says which. Arrange, act, assert, with one act.
- **Readable on its own:** the values an assertion depends on are visible in the test. No loops or `if`s.
- **Through the public interface:** tests what the API or function does, not how.
- **Real before fake before mock:** real database and real code. Fakes or mocks only at system boundaries.
- **Negative and unusual cases too:** failures, refusals and unusual data are tested as carefully as the success path.
- **Side effects too:** a test that triggers an action also checks what it records: audit entry, authentication log,
  token counters, sent messages.

## Conventions

- **Names describe the behaviour**, no numbers: `test_matching_pin_increases_failcounter_of_that_token_only`.
- **Variations with `@pytest.mark.parametrize`**, no copied blocks.
- **No divider comments.** A group of tests that needs a title gets a file of its own.
- **Plain `assert`**, so pytest shows both values on failure.
- **Assert the whole result:** status code, `result.value` and the relevant `detail` fields.
- **Assert error codes and exception types**, not message texts. `pytest.raises(SpecificError)`, never `Exception`.
- **No assumptions on order or ids** unless the code sorts. Compare sets or sort explicitly.
- **Files:** `tmp_path` for temporary files, a fixture for test data paths. Never relative to the working directory,
  never written into the test data.
- **pytest only:** no `TestCase`, no `self.assert*`, no `unittest.mock`.
- **Tools:** `monkeypatch` and `mocker` (`pytest-mock`) for code, `responses` for HTTP, `time-machine`
  for the clock.
- **Empty the tables per test, do not roll back.** Audit, authentication log, metrics and resolver cache use their own
  database connections, which a SAVEPOINT rollback does not cover.

## Common mistakes

The old suite shows these again and again. Avoid them.

- Assertions that cannot fail: `assert response`, `assertTrue(x, expected)`, a truth check on a return value like
  `-1`.
- Statements after the raising call inside a `pytest.raises` block. They never run.
- Checks in a loop over a result that may be empty.
- `try`/`except` around the code under test, or errors that are only logged.
- Setup helpers that assert, so a broken setup looks like a failing test.
- A behaviour that only a test about something else catches.
- Mocks that replace our own logic instead of a fake at the system boundary.

## Test doubles

| System              | Test double                                             |
|---------------------|---------------------------------------------------------|
| Redis               | `fakeredis`                                             |
| SMTP                | `aiosmtpd` `Controller` on localhost                    |
| LDAP                | ldap3 `MOCK_SYNC`; OpenLDAP in `integration/`           |
| HSM (PKCS#11)       | SoftHSM2                                                |
| RADIUS              | `pyrad.server.Server` in a thread                       |
| Microsoft CA (gRPC) | fake servicer behind a real `grpc.server` on localhost  |
| SMPP                | `mocker.create_autospec(smpplib.client.Client)`         |
| HTTP                | `responses` (`http_service`)                            |
| Clock               | `time-machine`                                          |

`http_service` fails a request to a URL without a registered response. A registered response that is never requested
does not fail the test; a test that expects a request checks `http_service.calls`.

The fixtures live in `doubles/`. Our own mocks in `tests/` (`ldap3mock`, `smtpmock`, ...) are not used here.

## Fixtures

Each fixture is listed here with what it provides, once it exists.

| Fixture       | Scope    | Defined in    | Provides                                                                   |
|---------------|----------|---------------|----------------------------------------------------------------------------|
| `app`         | session  | `conftest.py` | The Flask app with a freshly built schema, one per process                 |
| `app_context` | function | `conftest.py` | A fresh app context with an empty `g`, app-local store and module caches   |
| `clean_db`    | function | `conftest.py` | Empty tables and sequences from 1, apart from the config timestamp         |
| `testdata`    | session  | `conftest.py` | Absolute path of the test data folder. Read only                           |
| `no_error_logs` | function, autouse | `conftest.py` | Fails a test that logs an ERROR, unless it is marked `allow_error_log` |
| `make_token`  | function | `conftest.py` | `make_token(tokentype="hotp", serial=, otpkey=OTPKEY, pin=, user=, **params)` |
| `make_policy` | function | `conftest.py` | `make_policy(scope, action, name=, **params)`, returns the name            |
| `api`         | function | `api/conftest.py` | A test client without authorization                                    |
| `admin_api`   | function | `api/conftest.py` | A test client logged in through `/auth` as the internal admin `testadmin` |
| `user_api`    | function | `api/conftest.py` | A test client logged in through `/auth` as `selfservice@realm1`        |
| `resolver1`   | function | `api/conftest.py` | A passwd resolver on `testdata/passwords`                              |
| `realm1`      | function | `api/conftest.py` | The default realm with `resolver1`                                     |
| `realm2`      | function | `api/conftest.py` | A second realm with `resolver1`, so its users exist in both realms     |
| `cornelius`   | function | `api/conftest.py` | `User("cornelius", "realm1")`                                          |
| `hotp_token`  | function | `api/validate/conftest.py` | HOTP token `HOTP1` of cornelius, counter 0, PIN `helpers.otp.PIN` |
| `spass_token` | function | `api/validate/conftest.py` | Simple pass token `SPASS1` of cornelius, PIN `helpers.otp.SPASS_PIN` |
| `controlled_clock` | function | `api/validate/conftest.py` | The clock starts at `helpers.clock.NOW` and runs                  |
| `mail_server` | function | `api/validate/conftest.py` | `smtp_server`, set up as the SMTP server of email tokens               |
| `sms_gateway` | function | `api/validate/conftest.py` | `http_service` with an HTTP SMS gateway that accepts every text        |
| `smtp_server` | function | `doubles/smtp.py` | An SMTP server on localhost; `smtp_server.mails` lists what it received      |
| `http_service` | function | `doubles/http.py` | `responses` mock: register answers, read `calls`; other URLs fail      |

A test that needs the database requests `clean_db`, directly or through another fixture. A test of pure logic requests
none of them and runs without an app. The tables are emptied before each test, so a test without `clean_db` cannot
disturb the tests that use it.

Without `TEST_DATABASE_URL`, every process gets its own temporary SQLite file. With it, every xdist worker appends its
name, as CI expects. The log file of the app goes to a temporary folder.

SQLite is made as strict as the other databases (`doubles/database.py`), so a test does not need to think of them:

- A SELECT without ORDER BY returns the rows in reverse. Compare sets, or let the code sort.
- An empty string passed as a parameter is stored and compared as NULL, as on Oracle. An empty string written into
  the SQL text is not converted. Columns made with `keep_empty_string_on_oracle` keep it, as on Oracle.
- Only the engines on the test database are changed, also those of audit and authentication log. Other SQLite
  databases in the process are not.

The clock is set with the `time_machine` fixture of `time-machine`: `time_machine.move_to(moment, tick=False)`. OTP
values come from `helpers/otp.py`, which computes them without privacyIDEA code.

The local time zone is UTC in every test process. A file whose tests depend on the date requests
`pytestmark = pytest.mark.usefixtures("controlled_clock")`. The clock then starts at `helpers.clock.NOW` before any
other fixture runs, and a test moves it forward, for example `time_machine.move_to(NOW + timedelta(minutes=31))`. The
configuration cache needs both: it does not reload while the clock is before its last check, and a stopped clock gives
every change the time of the last check. In such a file, a test requests its fixtures as arguments, not with a
`usefixtures` mark: pytest runs the marks of a test before those of the module, so they would run before the clock is
set.

pytest rewrites the assertions in `helpers/`, so a failing helper shows the compared values. Ruff checks `tests_new`
with the pytest rules `PT` and `B011` on top of the project rules (`tests_new/ruff.toml`).

## Moving tests from `tests/`

The old tests are frozen: no new tests in old files. A bug fix in an area that is not migrated yet gets its test here.

Each work area of #6368 is one sub-issue and follows these steps:

1. **Decide:** list the old files of the work area, each marked rewrite or revise. Revise only files that already
   run alone and in any order.
2. **Inventory:** list the behaviours the old tests check. Each item is covered by a new test, dropped with a reason,
   or marked as doubtful and clarified.
3. **Write or revise** the tests here. Do not copy old test code.
4. **Compare:** branch coverage of the affected modules must not drop. Lines only the old tests covered are listed
   and explained. CI uploads no coverage of this folder, so measure both suites locally with `--cov-branch`.
5. **Keep** the old tests for now. They still run on every pull request. The nightly runs of both suites are the
   comparison: a failure in only one suite points to a gap in the other suite or to a wrong test. #6368 decides later
   when the old tests go.

## Checklist for a PR

- [ ] Every test runs on its own and in random order
- [ ] Every new test was seen failing once
- [ ] Pure pytest, no `pytest.raises(Exception)`
- [ ] No `sleep`, no real clock, no network, no writes outside `tmp_path`
- [ ] Negative and unusual cases are tested
- [ ] Side effects are checked
- [ ] No unexpected `ERROR` logs
- [ ] Branch coverage of the module did not drop
