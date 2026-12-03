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

``make_sqlite_strict`` changes only the engine it is given, and nothing on other databases.
"""
from typing import Any

from sqlalchemy import Engine, event

from privacyidea.models import db
from privacyidea.models.utils import _OracleEmptyString


def _no_order_without_order_by(dbapi_connection, connection_record):
    dbapi_connection.execute("PRAGMA reverse_unordered_selects = ON")


def _null_for_empty_string(parameters: Any) -> Any:
    if isinstance(parameters, dict):
        return {key: None if value == "" else value for key, value in parameters.items()}
    if isinstance(parameters, (list, tuple)):
        return type(parameters)(None if value == "" else value for value in parameters)
    return parameters


def _empty_string_is_null(connection, cursor, statement: str, parameters: Any, context, executemany: bool):
    if executemany:
        return statement, [_null_for_empty_string(row) for row in parameters]
    return statement, _null_for_empty_string(parameters)


def _oracle_types_on_sqlite() -> None:
    """Give the columns that keep the empty string on Oracle the same type on SQLite."""
    for table in db.metadata.tables.values():
        for column in table.columns:
            oracle_type = getattr(column.type, "_variant_mapping", {}).get("oracle")
            if isinstance(oracle_type, _OracleEmptyString):
                column.type = column.type.with_variant(oracle_type, "sqlite")


def make_sqlite_strict(engine: Engine) -> None:
    """Make *engine* strict, if it is SQLite."""
    if engine.dialect.name != "sqlite":
        return
    _oracle_types_on_sqlite()
    event.listen(engine, "connect", _no_order_without_order_by)
    event.listen(engine, "before_cursor_execute", _empty_string_is_null, retval=True)
    # Connections opened before, for example by create_app, would keep the order. The pool opens new ones.
    engine.dispose()
