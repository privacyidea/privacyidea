# SPDX-FileCopyrightText: 2026 NetKnights GmbH <https://netknights.it>
# SPDX-License-Identifier: AGPL-3.0-or-later
"""
SQLite behaves like the strictest database where it costs nothing, so a test that only passes on SQLite fails on
every run, not only in the nightly run on Oracle.

- **No order without ORDER BY.** SQLite returns the rows of a SELECT without ORDER BY in reverse. A test or code that
  relies on the order rows were written in fails at once. PostgreSQL and Oracle give no order either.
- **An empty string is NULL,** as on Oracle. An empty string passed as a parameter becomes NULL, when written and when
  compared. An empty string in the SQL text itself is not converted. Columns made with ``keep_empty_string_on_oracle``
  get their Oracle type on SQLite as well, so they keep the empty string.

``make_sqlite_strict`` changes only the engines on the test database, and nothing on other databases.
"""
from typing import Any

from sqlalchemy import Connection, Engine, event
from sqlalchemy.engine import make_url

from privacyidea.models import db
from privacyidea.models.utils import _OracleEmptyString


def _null_for_empty_string(parameters: Any) -> Any:
    if isinstance(parameters, dict):
        return {key: None if value == "" else value for key, value in parameters.items()}
    if isinstance(parameters, (list, tuple)):
        return type(parameters)(None if value == "" else value for value in parameters)
    return parameters


def _oracle_types_on_sqlite() -> None:
    """Give the columns that keep the empty string on Oracle the same type on SQLite."""
    for table in db.metadata.tables.values():
        for column in table.columns:
            oracle_type = getattr(column.type, "_variant_mapping", {}).get("oracle")
            if isinstance(oracle_type, _OracleEmptyString):
                column.type = column.type.with_variant(oracle_type, "sqlite")


def make_sqlite_strict(database_url: str) -> None:
    """
    Make every engine on *database_url* strict, if it is SQLite. Audit and authentication log have engines of their
    own on the same database, so the engines are matched by their URL. Other SQLite databases are not touched.
    """
    url = make_url(database_url)
    if url.get_backend_name() != "sqlite":
        return
    _oracle_types_on_sqlite()

    def is_test_database(engine: Engine) -> bool:
        return engine.url.get_backend_name() == "sqlite" and engine.url.database == url.database

    @event.listens_for(Engine, "engine_connect")
    def _no_order_without_order_by(connection: Connection) -> None:
        # On every checkout, so connections opened before, for example by create_app, are strict as well
        if is_test_database(connection.engine):
            # On the driver connection, so SQLAlchemy does not begin a transaction
            connection.connection.driver_connection.execute("PRAGMA reverse_unordered_selects = ON")

    @event.listens_for(Engine, "before_cursor_execute", retval=True)
    def _empty_string_is_null(connection, cursor, statement: str, parameters: Any, context, executemany: bool):
        if not is_test_database(connection.engine):
            return statement, parameters
        if executemany:
            return statement, [_null_for_empty_string(row) for row in parameters]
        return statement, _null_for_empty_string(parameters)
