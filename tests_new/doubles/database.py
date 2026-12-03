# SPDX-FileCopyrightText: 2026 NetKnights GmbH <https://netknights.it>
# SPDX-License-Identifier: AGPL-3.0-or-later
"""
SQLite behaves like the strictest database where it costs nothing, so a test that only passes on SQLite fails on
every run, not only in the nightly run on Oracle.

- **No order without ORDER BY.** SQLite returns the rows of a SELECT without ORDER BY in reverse. A test or code that
  relies on the order rows were written in fails at once. PostgreSQL and Oracle give no order either.
- **An empty string is NULL,** as on Oracle. An empty string written or compared on SQLite becomes NULL. Columns made
  with ``keep_empty_string_on_oracle`` get their Oracle type on SQLite as well, so they keep the empty string.

Other databases are not touched.
"""
from collections.abc import Iterable, Mapping
from typing import Any

from sqlalchemy import event
from sqlalchemy.engine import Engine

from privacyidea.models import db
from privacyidea.models.utils import _OracleEmptyString


def _is_sqlite(connection: Any) -> bool:
    return type(connection).__module__.startswith("sqlite3")


@event.listens_for(Engine, "connect")
def _no_order_without_order_by(dbapi_connection, connection_record):
    if _is_sqlite(dbapi_connection):
        dbapi_connection.execute("PRAGMA reverse_unordered_selects = ON")


def _null_for_empty_string(parameters: Any) -> Any:
    if isinstance(parameters, Mapping):
        return {key: None if value == "" else value for key, value in parameters.items()}
    if isinstance(parameters, (list, tuple)):
        return type(parameters)(None if value == "" else value for value in parameters)
    return parameters


@event.listens_for(Engine, "before_cursor_execute", retval=True)
def _empty_string_is_null(connection, cursor, statement: str, parameters: Any, context, executemany: bool):
    if connection.dialect.name != "sqlite":
        return statement, parameters
    if executemany:
        return statement, [_null_for_empty_string(row) for row in parameters]
    return statement, _null_for_empty_string(parameters)


def _oracle_types_on_sqlite(columns: Iterable) -> None:
    """Give the columns that keep the empty string on Oracle the same type on SQLite."""
    for column in columns:
        oracle_type = getattr(column.type, "_variant_mapping", {}).get("oracle")
        if isinstance(oracle_type, _OracleEmptyString):
            column.type = column.type.with_variant(oracle_type, "sqlite")


_oracle_types_on_sqlite(column for table in db.metadata.tables.values() for column in table.columns)
