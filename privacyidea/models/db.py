# SPDX-FileCopyrightText: (C) 2025 NetKnights GmbH <https://netknights.it>
# SPDX-FileCopyrightText: (C) 2025 Paul Lettich <paul.lettich@netknights.it>
#
# SPDX-License-Identifier: AGPL-3.0-or-later
#
# This code is free software; you can redistribute it and/or
# modify it under the terms of the GNU AFFERO GENERAL PUBLIC LICENSE
# as published by the Free Software Foundation; either
# version 3 of the License, or any later version.
#
# This code is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the
# GNU AFFERO GENERAL PUBLIC LICENSE for more details.
#
# You should have received a copy of the GNU Affero General Public
# License along with this program.  If not, see <http://www.gnu.org/licenses/>.

import json
from typing import TYPE_CHECKING, Any

from flask_sqlalchemy import SQLAlchemy
from sqlalchemy import Column, Integer, Sequence, event, inspect, select, text, types as sqltypes
from sqlalchemy.dialects.oracle.base import OracleDialect
from sqlalchemy.engine import Connection, Engine, URL, make_url
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.schema import CreateSequence, DropSequence

if TYPE_CHECKING:
    from alembic.operations import Operations

db = SQLAlchemy()

#: The bind key of the secondary engine, see :func:`get_secondary_engine`.
SECONDARY_BIND_KEY = "privacyidea_secondary"


def get_secondary_engine() -> Engine:
    """
    Return the engine of the sessions that run their own transaction beside ``db.session``: the
    conditional-access session and the metric session.

    These sessions read and write while the request still holds the connection of ``db.session``. A request
    must never wait for a connection of a pool while it holds a connection of the same pool: if every thread holds
    one connection and waits for a second one, the pool runs empty and no thread continues. So the secondary engine
    connects to the same database with the same options, but it has a connection pool of its own.

    An in-memory SQLite database exists only on the connection that created it, and a second engine would open an
    empty database. For such a database (see :func:`is_in_memory_sqlite`) ``create_app`` configures no secondary
    engine, and this returns ``db.engine``.

    :return: the secondary engine of the current app
    """
    return db.engines.get(SECONDARY_BIND_KEY, db.engine)


def is_in_memory_sqlite(database_uri: str | URL) -> bool:
    """
    Check whether the URI names an in-memory SQLite database, which exists only on the connection that created it.

    Besides ``sqlite://`` and ``sqlite:///:memory:``, this covers the URI form with ``mode=memory``, for example
    ``sqlite:///file:name?mode=memory&uri=true``. With ``cache=shared``, the connections of one process share such a
    database, but one engine serves it as well.

    :param database_uri: the value of ``SQLALCHEMY_DATABASE_URI``, or the URL of an engine
    :return: True for an in-memory SQLite database
    """
    url = make_url(database_uri)
    if url.get_backend_name() != "sqlite":
        return False
    return url.database in (None, "", ":memory:") or url.query.get("mode") == "memory"


# Add fractions to the MySQL DataTime column type
@compiles(db.DateTime, "mysql")
def compile_datetime_mysql(type_, compiler, **kw):  # pragma: no cover
    return "DATETIME(6)"


# Oracle maps DateTime to DATE, which only resolves to whole seconds and silently
# drops the fraction. TIMESTAMP keeps it, like DATETIME(6) does on MySQL.
@compiles(db.DateTime, "oracle")
def compile_datetime_oracle(type_, compiler, **kw):  # pragma: no cover
    return "TIMESTAMP"


@event.listens_for(Engine, "do_setinputsizes")
def bind_datetime_as_timestamp_on_oracle(inputsizes, cursor, statement, parameters, context):  # pragma: no cover
    """
    The column type alone does not keep the fraction: the driver binds a Python
    datetime as DB_TYPE_DATE, which rounds to whole seconds before the value ever
    reaches a TIMESTAMP column. Bind those parameters as DB_TYPE_TIMESTAMP instead.

    Only Oracle sets input sizes this way, and only datetime binds are touched.
    """
    if context is None or context.dialect.name != "oracle":
        return
    timestamp_type = getattr(context.dialect.dbapi, "DB_TYPE_TIMESTAMP", None)
    if timestamp_type is None:
        return
    for bind_parameter in inputsizes:
        bind_type = bind_parameter.type
        if isinstance(bind_type, sqltypes.DateTime) and not isinstance(bind_type, sqltypes.Date):
            inputsizes[bind_parameter] = timestamp_type

# Fix creation of sequences on MariaDB (and MySQL, which does not support
# sequences anyway) with galera by adding INCREMENT BY 0 to CREATE SEQUENCE
@compiles(CreateSequence, 'mysql')
@compiles(CreateSequence, 'mariadb')
def increment_by_zero(element, compiler, **kw):  # pragma: no cover
    text = compiler.visit_create_sequence(element, **kw)
    text = text + " INCREMENT BY 0"
    return text


def build_restart_sequence_sql(name, restart_with, dialect_name):
    """Build an ``ALTER SEQUENCE`` statement that restarts ``name`` at
    ``restart_with``, using each dialect's accepted syntax.

    SQLAlchemy has no DDL construct for ``ALTER SEQUENCE ... RESTART``, so
    migrations build the statement through this helper instead of a raw string
    that would only be correct on one backend:

    * **MariaDB/MySQL** use ``RESTART WITH n`` and additionally require
      ``INCREMENT BY 0`` — a Galera cluster otherwise rejects ``RESTART`` on a
      cached sequence with "CACHE without INCREMENT BY 0 in Galera cluster", the
      same constraint the :func:`increment_by_zero` hook handles for
      ``CREATE SEQUENCE``. (MySQL has no sequences and never reaches this path.)
    * **Oracle** (19c+) uses ``RESTART START WITH n``; ``RESTART WITH n`` is a
      syntax error there, and ``INCREMENT BY 0`` is invalid.
    * **PostgreSQL** uses plain ``RESTART WITH n``.

    ``name`` must be a trusted, code-defined sequence identifier — it is
    interpolated verbatim.
    """
    if dialect_name == "oracle":
        return f"ALTER SEQUENCE {name} RESTART START WITH {restart_with}"
    sql = f"ALTER SEQUENCE {name} RESTART WITH {restart_with}"
    if dialect_name in ("mysql", "mariadb"):
        sql += " INCREMENT BY 0"
    return sql


def build_create_sequence_ddl(sequence_name: str, dialect_name: str, start: int | None = None) -> CreateSequence:
    """Return the :class:`~sqlalchemy.schema.CreateSequence` construct that creates
    ``sequence_name``, with the ``IF NOT EXISTS`` guard only where it is understood.

    ``IF NOT EXISTS`` is a MariaDB/PostgreSQL spelling. Oracle accepts it from 23c
    on only, so on the supported 19c+ baseline it fails with "ORA-00933: SQL command
    not properly ended" — there, absence has to be established by reflection instead
    (see :func:`sequence_exists`).

    A construct rather than a raw string because it is rewritten by the
    :func:`increment_by_zero` hook, which appends ``INCREMENT BY 0`` on MariaDB so a
    Galera cluster accepts the cached sequence.
    """
    return CreateSequence(Sequence(sequence_name, start=start), if_not_exists=dialect_name != "oracle")


def build_drop_sequence_ddl(sequence_name: str, dialect_name: str) -> DropSequence:
    """Return the :class:`~sqlalchemy.schema.DropSequence` construct that drops
    ``sequence_name``, with the ``IF EXISTS`` guard only where it is understood.

    The Oracle counterpart of :func:`build_create_sequence_ddl`: ``DROP SEQUENCE IF
    EXISTS`` is equally 23c-only, so on 19c+ the sequence has to be reflected first.
    """
    return DropSequence(Sequence(sequence_name), if_exists=dialect_name != "oracle")


def sequence_exists(bind: Connection, sequence_name: str) -> bool:  # pragma: no cover
    """Return True if ``sequence_name`` already exists in the database ``bind``
    is connected to.

    Oracle folds unquoted identifiers to upper case and reflects them that way,
    so the comparison is case-insensitive.
    """
    existing = {name.lower() for name in inspect(bind).get_sequence_names()}
    return sequence_name.lower() in existing


def create_sequence_if_supported(op: "Operations", sequence_name: str,
                                 start: int | None = None) -> None:  # pragma: no cover
    """Create ``sequence_name`` on backends that support sequences (PostgreSQL,
    MariaDB 10.3+, Oracle); a no-op elsewhere. Safe to re-run.

    On Oracle the sequence is reflected first because it has no ``IF NOT EXISTS``
    guard to lean on; see :func:`build_create_sequence_ddl`.

    Pairs with :func:`sequence_id_column`, :func:`restart_sequence_past_max` and
    :func:`drop_sequence_if_supported` so migrations adding a sequence-backed table
    do not each re-implement the cross-dialect dance.
    """
    bind = op.get_bind()
    if not bind.dialect.supports_sequences:
        return
    if bind.dialect.name == "oracle" and sequence_exists(bind, sequence_name):
        return
    op.execute(build_create_sequence_ddl(sequence_name, bind.dialect.name, start=start))


def drop_sequence_if_supported(op: "Operations", sequence_name: str) -> None:  # pragma: no cover
    """Drop ``sequence_name`` on backends that support sequences; a no-op elsewhere.
    Safe to re-run. The :func:`create_sequence_if_supported` counterpart for
    ``downgrade()``.
    """
    bind = op.get_bind()
    if not bind.dialect.supports_sequences:
        return
    if bind.dialect.name == "oracle" and not sequence_exists(bind, sequence_name):
        return
    op.execute(build_drop_sequence_ddl(sequence_name, bind.dialect.name))


def sequence_id_column(op, sequence_name):  # pragma: no cover
    """Return the primary-key ``id`` :class:`~sqlalchemy.Column` for a table
    backed by ``sequence_name``.

    On PostgreSQL and Oracle the column default is wired to the sequence so raw
    INSERTs (e.g. a data migration) still get an id — neither derives one from
    ``autoincrement`` alone, and on Oracle the insert would otherwise fail with
    "ORA-01400: cannot insert NULL into". MariaDB/MySQL use plain
    ``autoincrement``. Pass the result into :func:`alembic.op.create_table`.

    ``sequence_name`` must be a trusted, code-defined identifier — it is
    interpolated verbatim.
    """
    dialect_name = op.get_bind().dialect.name
    if dialect_name == "postgresql":
        return Column('id', Integer(), nullable=False,
                      server_default=text(f"nextval('{sequence_name}')"))
    if dialect_name == "oracle":
        return Column('id', Integer(), nullable=False,
                      server_default=text(f"{sequence_name}.nextval"))
    return Column('id', Integer(), nullable=False, autoincrement=True)


def restart_sequence_past_max(op, table_name, sequence_name):  # pragma: no cover
    """Advance ``sequence_name`` past ``MAX(id)`` in ``table_name`` on backends
    that support sequences; a no-op elsewhere, and for a sequence that does not exist.

    Covers the table-already-exists case where the sequence (newly created or
    pre-existing) would otherwise hand out a value ``<= MAX(id)`` and cause a
    duplicate-PK error on the next insert, and rows that took their id from the
    column default instead of the sequence. Uses :func:`build_restart_sequence_sql`
    so MariaDB gets the Galera-required ``INCREMENT BY 0``.

    The sequence is only restarted when its next value is not above ``MAX(id)``,
    which uses up one value of the sequence. A sequence that is in step or ahead
    keeps its position, so the ids that a writer which still runs during the
    upgrade took from it are not handed out again. ``MAX(id)`` is read first: a
    row that such a writer inserts in between has an id below that next value.

    ``table_name`` and ``sequence_name`` must be trusted, code-defined
    identifiers — they are interpolated verbatim.
    """
    bind = op.get_bind()
    if not bind.dialect.supports_sequences or not sequence_exists(bind, sequence_name):
        return
    max_id = bind.execute(text(f"SELECT COALESCE(MAX(id), 0) FROM {table_name}")).scalar() or 0  # nosec B608
    next_id = bind.execute(select(Sequence(sequence_name).next_value())).scalar()
    if next_id <= max_id:
        op.execute(build_restart_sequence_sql(sequence_name, max_id + 1, bind.dialect.name))


# Compile JSON type to CLOB for Oracle
@compiles(db.JSON, 'oracle')
def compile_json_oracle(type_, compiler, **kw):  # pragma: no cover
    return "CLOB"


def serialize_json_for_oracle(value: Any) -> str:
    """
    Serialize the value of a JSON column for the CLOB it is stored in on Oracle, keeping non-ASCII characters as
    they are.
    """
    return json.dumps(value, ensure_ascii=False)


def deserialize_json_from_oracle(value: Any) -> Any:
    """
    Deserialize the value of a JSON column read from Oracle. python-oracledb already decodes a column with an
    ``IS JSON`` check constraint (``radiusserver.options``), so only text is parsed and a decoded value is returned
    as it is.
    """
    if isinstance(value, (str, bytes)):
        return json.loads(value)
    return value


# The hook above only settles the column type. SQLAlchemy's Oracle dialect implements
# no generic JSON support at all, so unlike every JSON-capable dialect it never sets
# the _json_serializer/_json_deserializer attributes that sqlalchemy.types.JSON reads
# when binding and fetching a value — writing to a JSON column raises
# "AttributeError: 'OracleDialect_oracledb' object has no attribute _json_serializer".
# Set on the class, they apply to every Oracle engine. Guarded so a future SQLAlchemy
# that does support JSON on Oracle keeps its own implementation.
if not hasattr(OracleDialect, "_json_serializer"):
    OracleDialect._json_serializer = staticmethod(serialize_json_for_oracle)
    OracleDialect._json_deserializer = staticmethod(deserialize_json_from_oracle)
