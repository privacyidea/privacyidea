# SPDX-FileCopyrightText: 2026 NetKnights GmbH <https://netknights.it>
# SPDX-License-Identifier: AGPL-3.0-or-later
"""
The base fixtures isolate the tests from each other.

Each pair has one test that leaves something behind and one that expects nothing. Both pass in any order only if the
fixtures reset that state.
"""
import os
import socket
import sqlite3
import subprocess
import sys
from datetime import datetime
from pathlib import Path

import pytest
from flask import current_app, g, has_app_context
from pytest_socket import SocketConnectBlockedError
from sqlalchemy import create_engine, func, select

from privacyidea.lib import health
from privacyidea.lib.audit import getAudit
from privacyidea.lib.container import init_container
from privacyidea.lib.resolvers import LDAPIdResolver
from privacyidea.lib.token import get_tokens, init_token
from privacyidea.models import Audit, Config, MetricAggregate, Token, TokenContainer, db

TIMESTAMP_KEY = "__timestamp__"


def _row_counts() -> dict[str, int]:
    return {table.name: db.session.execute(select(func.count()).select_from(table)).scalar_one()
            for table in db.metadata.sorted_tables}


def test_token_written_by_a_test_is_in_the_database(clean_db):
    init_token({"type": "spass", "serial": "LEFT-BEHIND"})

    assert [token.token.serial for token in get_tokens()] == ["LEFT-BEHIND"]


def test_clean_db_starts_with_empty_tables_except_the_config_timestamp(clean_db):
    counts = _row_counts()

    assert {name: count for name, count in counts.items() if count} == {"config": 1}
    assert db.session.execute(select(Config.Key)).scalars().all() == [TIMESTAMP_KEY]


def test_ids_start_at_one(clean_db):
    token = init_token({"type": "spass", "serial": "FIRST"})

    assert token.token.id == 1


def test_container_written_by_a_test_is_in_the_database(clean_db):
    serial = init_container({"type": "generic"})["container_serial"]

    assert db.session.execute(select(TokenContainer.serial)).scalars().all() == [serial]


def test_identity_ids_start_at_one(clean_db):
    # The ids of containers come from an Identity column, not from a declared sequence
    serial = init_container({"type": "generic"})["container_serial"]

    assert db.session.execute(select(TokenContainer.id).where(TokenContainer.serial == serial)).scalar_one() == 1


def test_value_set_on_g_by_a_test(app_context):
    g.left_behind = True

    assert g.left_behind


def test_app_context_starts_with_empty_g(app_context):
    assert list(iter(g)) == []


def test_request_starts_with_empty_g_within_one_app_context(app, app_context):
    # A test keeps one app context for all its requests, so what a request leaves on g must not reach the next one
    g.left_behind = True

    with app.test_request_context("/"):
        app.preprocess_request()

        assert "left_behind" not in g


def test_value_put_into_the_app_local_store_by_a_test(app_context):
    current_app.config.setdefault("_app_local_store", {})["left_behind"] = True

    assert current_app.config["_app_local_store"]["left_behind"]


def test_app_context_starts_with_empty_app_local_store(app_context):
    assert current_app.config.get("_app_local_store", {}) == {}


def test_pure_logic_needs_no_app_context():
    assert not has_app_context()


def test_entry_put_into_the_ldap_cache_by_a_test(app_context):
    LDAPIdResolver.CACHE["left-behind"] = {}

    assert "left-behind" in LDAPIdResolver.CACHE


def test_app_context_starts_with_empty_ldap_cache(app_context):
    assert LDAPIdResolver.CACHE == {}


def test_entry_put_into_the_health_cache_by_a_test(app_context):
    health._CACHE["left-behind"] = (0, None)

    assert "left-behind" in health._CACHE


def test_app_context_starts_with_empty_health_cache(app_context):
    assert health._CACHE == {}


# TEST-NET-1 (RFC 5737): never routed, so a connection attempt cannot reach anything
OTHER_HOST = ("192.0.2.1", 389)


def test_connection_to_another_host_is_blocked():
    with socket.socket() as client, pytest.raises(SocketConnectBlockedError):
        client.connect(OTHER_HOST)


def test_connection_to_localhost_is_allowed():
    with socket.socket() as server, socket.socket() as client:
        server.bind(("127.0.0.1", 0))
        server.listen()

        client.connect(server.getsockname())

        assert client.getpeername() == server.getsockname()


@pytest.mark.integration
def test_integration_test_may_connect_to_another_host():
    with socket.socket() as client:
        client.settimeout(0.01)
        # The connection itself fails, but it is attempted instead of blocked. Whether it times out or the host is
        # unreachable depends on the network, so any OSError counts; the guard would raise a RuntimeError.
        with pytest.raises(OSError):  # noqa: PT011
            client.connect(OTHER_HOST)


only_on_sqlite = pytest.mark.skipif(not os.environ["TEST_DATABASE_URL"].startswith("sqlite"),
                                    reason="the emulation only changes SQLite")


@only_on_sqlite
def test_sqlite_returns_rows_without_order_by_in_reverse(clean_db):
    init_token({"type": "spass", "serial": "WRITTEN-FIRST"})
    init_token({"type": "spass", "serial": "WRITTEN-SECOND"})

    rows = db.session.execute(select(Token)).unique().scalars().all()

    assert [token.serial for token in rows] == ["WRITTEN-SECOND", "WRITTEN-FIRST"]


@only_on_sqlite
def test_sqlite_stores_an_empty_string_as_null(clean_db):
    db.session.add(Config(Key="empty", Value=""))
    db.session.commit()
    db.session.expire_all()

    assert db.session.get(Config, "empty").Value is None


@only_on_sqlite
def test_sqlite_finds_no_row_by_an_empty_string(clean_db):
    db.session.add(Config(Key="empty", Value=""))
    db.session.commit()

    assert db.session.execute(select(Config.Key).where(Config.Value == "")).scalars().all() == []


@only_on_sqlite
def test_sqlite_stores_an_empty_string_as_null_also_through_the_audit_engine(clean_db):
    # The audit writes through an engine of its own
    audit = getAudit(current_app.config)
    audit.log({"action": "strict", "serial": ""})
    audit.finalize_log()

    assert db.session.execute(select(Audit.serial).where(Audit.action == "strict")).scalars().all() == [None]


def test_column_that_keeps_the_empty_string_on_oracle_keeps_it(clean_db):
    db.session.add(MetricAggregate(metric_name="metric", labels_key="", labels_hash="hash", node="",
                                   window_start=datetime(2026, 1, 1)))
    db.session.commit()
    db.session.expire_all()

    found = db.session.execute(select(MetricAggregate).where(MetricAggregate.node == "")).scalars().all()
    assert [(row.labels_key, row.node) for row in found] == [("", "")]


def test_session_stops_before_it_writes_to_another_database(tmp_path):
    # A PRIVACYIDEA_* variable in the shell points create_app to another database, here one with the schema of
    # privacyIDEA. create_app would write the node name into it, drop_all would empty it.
    other = tmp_path / "other.sqlite"
    engine = create_engine(f"sqlite:///{other}")
    db.metadata.create_all(engine)
    engine.dispose()
    with sqlite3.connect(other) as connection:
        tables = connection.execute("SELECT name FROM sqlite_master WHERE type = 'table'").fetchall()
    environment = {name: value for name, value in os.environ.items()
                   if not name.startswith(("PYTEST_", "PRIVACYIDEA_"))}
    environment |= {"TEST_DATABASE_URL": f"sqlite:///{tmp_path / 'test.sqlite'}",
                    "PRIVACYIDEA_SQLALCHEMY_DATABASE_URI": f"sqlite:///{other}"}

    result = subprocess.run(
        [sys.executable, "-m", "pytest", "-p", "no:cacheprovider", "-q", f"{__file__}::test_value_set_on_g_by_a_test"],
        cwd=Path(__file__).parents[1], env=environment, capture_output=True, text=True, timeout=120)

    # The return code that the app fixture passes to pytest.exit
    assert result.returncode == 3, result.stdout
    with sqlite3.connect(other) as connection:
        assert (connection.execute("SELECT name FROM sqlite_master WHERE type = 'table'").fetchall(),
                connection.execute("SELECT count(*) FROM nodename").fetchone()) == (tables, (0,))
