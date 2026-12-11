# SPDX-FileCopyrightText: 2026 NetKnights GmbH <https://netknights.it>
# SPDX-License-Identifier: AGPL-3.0-or-later
"""
Base fixtures of the new test suite: ``app``, ``app_context`` and ``clean_db``.

A test that needs the database requests ``clean_db``, directly or through another fixture. A test of pure logic
requests none of them and runs without an app.
"""
import atexit
import logging
import os
import shutil
import tempfile
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

# The local time is UTC on every machine. time_machine gives a stopped clock in UTC; with another local time the clock
# would jump back by the offset, and caches that compare the local time, like the configuration, would not reload.
os.environ["TZ"] = "UTC"
time.tzset()

# The database has to be chosen before privacyidea is imported: TestingConfig reads TEST_DATABASE_URL when its class
# is defined.
from sqlalchemy.engine.url import make_url  # noqa: E402

_worker = os.environ.get("PYTEST_XDIST_WORKER")
_url = os.environ.get("TEST_DATABASE_URL")
# An in-memory SQLite database exists once per engine, so the audit and authentication log engines would not see the
# tables of the app. It gets a temporary file instead, like an unset URL.
if not _url or (_url.startswith("sqlite") and make_url(_url).database in (None, "", ":memory:")):
    # A fresh file per process, so no stale schema and no other process can get in the way
    _database_directory = tempfile.mkdtemp(prefix="pi-tests-new-")
    atexit.register(shutil.rmtree, _database_directory, ignore_errors=True)
    os.environ["TEST_DATABASE_URL"] = f"sqlite:///{Path(_database_directory) / 'test.sqlite'}"
elif _worker:
    # CI creates one database per xdist worker, named after the worker
    _parsed = make_url(_url)
    if _url.startswith("sqlite"):
        # Only the file name gets the suffix, not a directory that happens to contain ".sqlite"
        _file = Path(_parsed.database)
        os.environ["TEST_DATABASE_URL"] = _parsed.set(
            database=str(_file.with_name(f"{_file.stem}-{_worker}{_file.suffix}"))).render_as_string(hide_password=False)
    elif _url.startswith("oracle"):
        # On Oracle the schema is the user, so the user gets the suffix
        os.environ["TEST_DATABASE_URL"] = _parsed.set(
            username=f"{_parsed.username}_{_worker}").render_as_string(hide_password=False)
    else:
        # The database name gets the suffix, not the end of the URL, which may be a query like ?charset=utf8mb4
        os.environ["TEST_DATABASE_URL"] = _parsed.set(
            database=f"{_parsed.database}_{_worker}").render_as_string(hide_password=False)

# TestingConfig reads the Redis settings from the environment as well. The suite runs without Redis, so a Redis of the
# shell can not carry challenges or cache entries from one test or worker to another.
for _name in [name for name in os.environ if name.startswith("PI_REDIS_")]:
    del os.environ[_name]

import pytest  # noqa: E402

# The assertions in the helpers show the compared values like the assertions in the tests
pytest.register_assert_rewrite("tests_new.helpers")
from flask import Flask, g, request  # noqa: E402
from sqlalchemy import Sequence, event, text  # noqa: E402
from sqlalchemy.engine import Engine  # noqa: E402

from privacyidea.api import healthcheck  # noqa: E402
from privacyidea.app import create_app  # noqa: E402
from privacyidea.lib import health  # noqa: E402
from privacyidea.lib.conditional_access.request_context import reset_ca_context  # noqa: E402
from privacyidea.lib.conditional_access.session import close_ca_session  # noqa: E402
from privacyidea.lib.lifecycle import call_finalizers  # noqa: E402
from privacyidea.lib.policy import set_policy  # noqa: E402
from privacyidea.lib.resolvers import LDAPIdResolver  # noqa: E402
from privacyidea.lib.token import init_token  # noqa: E402
from privacyidea.lib.tokenclass import TokenClass  # noqa: E402
from privacyidea.lib.user import User  # noqa: E402
from privacyidea.models import db, save_config_timestamp  # noqa: E402
from privacyidea.models.db import build_restart_sequence_sql  # noqa: E402

from .doubles.database import make_sqlite_strict  # noqa: E402
from .helpers.otp import OTPKEY  # noqa: E402

# The test doubles of the external systems, see doubles/
pytest_plugins = ["tests_new.doubles.http", "tests_new.doubles.smtp"]

TESTS_NEW = Path(__file__).resolve().parent
REPOSITORY = TESTS_NEW.parent
TESTDATA = REPOSITORY / "tests" / "testdata"
CONFIG_FILE = TESTDATA / "test_pi.cfg"
LOCAL_HOSTS = ["127.0.0.1", "::1", "localhost"]
# The test database may run on another host, such as a container or the Oracle server
ALLOWED_HOSTS = LOCAL_HOSTS + [host for host in [make_url(os.environ["TEST_DATABASE_URL"]).host] if host]


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    """
    Network guard: a test in tests_new may only connect to this machine and the host of the test database, unless it
    is marked ``integration``.

    The rules are pytest-socket markers, set here so they only apply to tests_new and not to the old tests.
    """
    for item in items:
        # Resolved like TESTS_NEW, so a checkout reached through a symlink is guarded as well
        if TESTS_NEW not in Path(item.path).resolve().parents:
            continue
        if item.get_closest_marker("integration"):
            item.add_marker(pytest.mark.enable_socket)
        else:
            item.add_marker(pytest.mark.allow_hosts(ALLOWED_HOSTS))


@event.listens_for(Engine, "connect")
def _read_committed_on_mysql(dbapi_connection, connection_record):
    """
    Use READ COMMITTED on MySQL and MariaDB.

    All requests of a test run share one connection pool. Under the default REPEATABLE READ, a pooled connection keeps
    the snapshot of its first read and misses rows committed later. In production every request has its own
    connection, so this only concerns the tests.
    """
    # The drivers pymysql, MySQLdb (mysqlclient) and mariadb (MariaDB Connector/Python)
    driver = (type(dbapi_connection).__module__ or "").lower()
    if "mysql" in driver or driver.startswith("mariadb"):
        cursor = dbapi_connection.cursor()
        try:
            cursor.execute("SET SESSION TRANSACTION ISOLATION LEVEL READ COMMITTED")
        finally:
            cursor.close()


def _start_request_with_empty_g() -> None:
    """
    Empty ``g`` before the first request of a request context, as every production request starts with an empty one.

    A test keeps one app context for all its requests, so without this a request would see what an earlier request
    of the same test left on ``g``.
    """
    if request.environ.get("privacyidea.tests.g_emptied"):
        return
    request.environ["privacyidea.tests.g_emptied"] = True
    for key in list(iter(g)):
        g.pop(key)


def _reset_global_state() -> None:
    """
    Empty the caches that production code keeps at module level. They outlive app contexts.

    - ``LDAPIdResolver.CACHE``: users found per resolver, keyed on the resolver configuration
    - ``health._CACHE``: results of the certificate and endpoint checks
    - ``healthcheck._resolver_probe_cache``: the last result of the resolver probe

    The app-local store (configuration, client write throttle, subscription user count) is emptied in ``app_context``.
    """
    LDAPIdResolver.CACHE.clear()
    with health._CACHE_LOCK:
        health._CACHE.clear()
    healthcheck._resolver_probe_cache["snapshot"] = None


def _declared_sequences() -> list[str]:
    """The names of the sequences behind the primary keys."""
    return sorted({column.default.name
                   for table in db.metadata.tables.values()
                   for column in table.columns
                   if isinstance(getattr(column, "default", None), Sequence)})


def _identity_columns() -> list[tuple[str, str]]:
    """The tables and columns whose ids come from an ``Identity``, not from a declared sequence."""
    return sorted((table.name, column.name)
                  for table in db.metadata.tables.values()
                  for column in table.columns
                  if column.identity is not None)


def _empty_all_tables() -> None:
    """
    Delete every row and restart the sequences, so each test starts with empty tables and ids from 1.

    The tables are emptied instead of rolled back: audit, authentication log, metrics and resolver cache write through
    their own connections, which a rollback of the test's transaction does not reach.
    """
    connection = db.session.connection()
    dialect = db.engine.dialect.name
    is_mysql = dialect in ("mysql", "mariadb")
    if is_mysql:
        # privacyIDEA has foreign key cycles that no order of deletes satisfies
        connection.execute(text("SET FOREIGN_KEY_CHECKS=0"))
    try:
        if dialect == "postgresql":
            # TRUNCATE also gives back the physical row order a fresh table has
            tables = ", ".join(f'"{table.name}"' for table in db.metadata.sorted_tables)
            connection.execute(text(f"TRUNCATE TABLE {tables} RESTART IDENTITY CASCADE"))
        else:
            for table in reversed(db.metadata.sorted_tables):
                connection.execute(table.delete())
        if db.engine.dialect.supports_sequences:
            # In the syntax each database accepts, as the migrations do
            for sequence_name in _declared_sequences():
                connection.execute(text(build_restart_sequence_sql(sequence_name, 1, dialect)))
        if dialect == "oracle":
            # Oracle backs each Identity column with a sequence of its own (ISEQ$$_...), which is not declared
            quote = db.engine.dialect.identifier_preparer.quote
            for table_name, column_name in _identity_columns():
                connection.execute(text(
                    f"ALTER TABLE {quote(table_name)} "
                    f"MODIFY ({quote(column_name)} GENERATED BY DEFAULT AS IDENTITY (START WITH 1))"))
        if is_mysql:
            # MySQL has no sequences, and MariaDB turns an Identity column into AUTO_INCREMENT as well. A DELETE does
            # not reset AUTO_INCREMENT. MySQL 8 caches the values of information_schema, so the cache is turned off
            # for this session; MariaDB has no such cache.
            if not db.engine.dialect.is_mariadb:
                connection.execute(text("SET SESSION information_schema_stats_expiry = 0"))
            used = connection.execute(text(
                "SELECT table_name FROM information_schema.tables "
                "WHERE table_schema = DATABASE() AND auto_increment > 1")).scalars().all()
            for table_name in used:
                connection.execute(text(f"ALTER TABLE `{table_name}` AUTO_INCREMENT = 1"))
        # SQLite has neither, an empty table starts at rowid 1 again by itself
    finally:
        if is_mysql:
            connection.execute(text("SET FOREIGN_KEY_CHECKS=1"))
    db.session.commit()


# Environment variables with which create_app chooses another database than TEST_DATABASE_URL
_OVERRIDING_VARIABLES = ["PRIVACYIDEA_SQLALCHEMY_DATABASE_URI", "PRIVACYIDEA_CONFIGFILE", "PI_CONFIG_NAME"]


@pytest.fixture(scope="session")
def app(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Flask]:
    """
    One app per process, with a freshly built schema. Building it costs more than any single test.

    The log file goes to a temporary folder instead of the working directory. pytest captures the log records anyway.
    """
    # create_app lets these override TestingConfig, and it already writes to the database it chose
    overriding = [name for name in _OVERRIDING_VARIABLES if os.environ.get(name)]
    if overriding:
        pytest.exit(f"Unset {', '.join(overriding)}: the tests must only use TEST_DATABASE_URL.", returncode=3)
    make_sqlite_strict(os.environ["TEST_DATABASE_URL"])
    with pytest.MonkeyPatch.context() as monkeypatch:
        # create_app reads settings from PRIVACYIDEA_* environment variables
        monkeypatch.setenv("PRIVACYIDEA_PI_LOGFILE", str(tmp_path_factory.mktemp("log") / "privacyidea.log"))
        application = create_app("testing", CONFIG_FILE)
    # A last check for any other way to the database. drop_all below must never hit another database than the test
    # database.
    if make_url(application.config["SQLALCHEMY_DATABASE_URI"]) != make_url(os.environ["TEST_DATABASE_URL"]):
        pytest.exit("The app does not use TEST_DATABASE_URL. Unset PRIVACYIDEA_SQLALCHEMY_DATABASE_URI, "
                    "PRIVACYIDEA_CONFIGFILE and PI_CONFIG_NAME.", returncode=3)
    # First in the list, so it runs before the handlers of the app put their values on g
    application.before_request_funcs.setdefault(None, []).insert(0, _start_request_with_empty_g)
    with application.app_context():
        db.drop_all()
        db.create_all()
    yield application
    with application.app_context():
        db.session.remove()
        db.engine.dispose()


@pytest.fixture
def app_context(app: Flask) -> Iterator[None]:
    """
    A fresh app context, and with it a fresh ``g``, for one test.

    The app-local store and the module-level caches survive app contexts, so they are emptied as well.
    """
    with app.app_context():
        app.config.get("_app_local_store", {}).clear()
        _reset_global_state()
        yield
        close_ca_session()
        reset_ca_context()
        db.session.rollback()
        db.session.remove()
        call_finalizers()


@pytest.fixture
def clean_db(app_context: None) -> None:
    """Empty tables, apart from the configuration timestamp every request reads."""
    _empty_all_tables()
    save_config_timestamp()
    db.session.commit()


@pytest.fixture(scope="session")
def testdata() -> Path:
    """The folder with the test data files, as an absolute path. Tests read from it and never write to it."""
    return TESTDATA


@pytest.fixture(autouse=True)
def no_error_logs(request: pytest.FixtureRequest, caplog: pytest.LogCaptureFixture) -> Iterator[None]:
    """
    Fail a test that logs an ERROR, unless it is marked ``allow_error_log``.

    An error log is often the only trace of a failure that the code catches. A test that expects one says so with the
    marker and checks the record itself. The fixtures count as well: setup, the test and the teardown of the fixtures
    set up after this one.
    """
    yield
    if request.node.get_closest_marker("allow_error_log"):
        return
    errors = [record for phase in ("setup", "call", "teardown") for record in caplog.get_records(phase)
              if record.levelno >= logging.ERROR]
    if errors:
        pytest.fail("Unexpected ERROR log: " + "; ".join(f"{record.name}: {record.getMessage()}" for record in errors),
                    pytrace=False)


@pytest.fixture
def make_token(clean_db: None) -> Callable[..., TokenClass]:
    """
    Create a token through the library. Without arguments it is an HOTP token with the RFC 4226 key and counter 0.

    ``make_token("spass", pin="test", user=cornelius)``. Further keyword arguments are passed to ``init_token``.
    """
    def make(tokentype: str = "hotp", *, serial: str | None = None, otpkey: str | None = OTPKEY,
             pin: str | None = None, user: User | None = None, **params: Any) -> TokenClass:
        token_params = {"type": tokentype, **params}
        if serial is not None:
            token_params["serial"] = serial
        if otpkey is not None:
            token_params["otpkey"] = otpkey
        if pin is not None:
            token_params["pin"] = pin
        return init_token(token_params, user=user)
    return make


@pytest.fixture
def make_policy(clean_db: None) -> Callable[..., str]:
    """
    Create a policy and return its name: ``make_policy(SCOPE.AUTH, {PolicyAction.PASSTHRU: True})``.

    Further keyword arguments are passed to ``set_policy``. Without a name, the policies are named policy1, policy2, ...
    """
    count = 0

    def make(scope: str, action: str | dict, *, name: str | None = None, **params: Any) -> str:
        nonlocal count
        count += 1
        name = name or f"policy{count}"
        set_policy(name=name, scope=scope, action=action, **params)
        return name
    return make
