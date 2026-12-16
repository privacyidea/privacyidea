#  2018-10-02 Friedrich Weber <friedrich.weber@netknights.it>
#             Add chunked deletions
#
# This code is free software; you can redistribute it and/or
# modify it under the terms of the GNU AFFERO GENERAL PUBLIC LICENSE
# License as published by the Free Software Foundation; either
# version 3 of the License, or any later version.
#
# This code is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
# GNU AFFERO GENERAL PUBLIC LICENSE for more details.
#
# You should have received a copy of the GNU Affero General Public
# License along with this program.  If not, see <http://www.gnu.org/licenses/>.
#
#

from sqlalchemy import func, or_, select
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import InstrumentedAttribute
from sqlalchemy.sql import ColumnElement
from sqlalchemy.sql.expression import ClauseElement, Delete


class DeleteLimit(Delete, ClauseElement):
    """
    A modified DELETE clause element that allows to specify a limit
    for the number of rows that should be deleted.

    Deleting a large number of rows via just one SQL statement
    may cause deadlocks in a replicated setup. This clause can
    be used to split the one big DELETE statement into multiple
    smaller statements ("chunks") which reduces the probability
    of deadlocks.

    A dedicated clause element is needed because different
    databases use different notation for limits on DELETE statements.
    """
    inherit_cache = False

    def __init__(self, table, filter, limit=1000):
        Delete.__init__(self, table)
        self.table = table
        self.filter = filter
        if not isinstance(limit, int):
            raise RuntimeError('limit must be an integer')
        if limit <= 0:
            raise RuntimeError('limit must be positive')
        self.limit = limit
        primary_key_columns = list(table.primary_key.columns)
        if len(primary_key_columns) != 1:
            raise RuntimeError(f'table {table.name} must have a primary key of one column')
        self.primary_key_column = primary_key_columns[0]


@compiles(DeleteLimit)
def visit_delete_limit(element, compiler, **kw):
    """
    Default compiler for the DeleteLimit clause element.
    This compiles to a DELETE statement with a SELECT subquery on the
    primary key which has a limit set::

        DELETE FROM ... WHERE id IN
        (SELECT id FROM ... WHERE ... LIMIT ...)

    However, this syntax is not supported by MySQL.
    """
    select_stmt = select(element.primary_key_column).where(element.filter).limit(element.limit)
    delete_stmt = element.table.delete().where(element.primary_key_column.in_(select_stmt))
    return compiler.process(delete_stmt)


@compiles(DeleteLimit, 'mysql')
def visit_delete_limit_mysql(element, compiler, **kw):
    """
    Special compiler for the DeleteLimit clause element
    for MySQL dialects. This compiles to a DELETE element
    with a LIMIT::

        DELETE FROM pidea_audit WHERE ... LIMIT ...
    """
    table = compiler.process(element.table, asfrom=True, **kw)
    where = compiler.process(element.filter)
    return f'DELETE FROM {table} WHERE {where} LIMIT {element.limit:d}'  # nosec B608 # no user input used in query construction  # noqa: E501


def delete_chunked(session, table, filter, limit=1000):
    """
    Delete all rows matching a given filter criterion from a table,
    but only delete *limit* rows at a time. Commit after each DELETE.

    :param session: SQLAlchemy session object
    :param table: SQLAlchemy table object (e.g. ``LogEntry.__table__``)
    :param filter: A filter criterion (e.g. ``LogEntry.age < now``)
    :param limit: Number of rows to delete in one chunk
    :return: total number of deleted rows
    """
    deleted = 0
    statement = DeleteLimit(table, filter, limit)
    while True:
        result = session.execute(statement)
        deleted += result.rowcount
        session.commit()
        if result.rowcount < limit:
            return deleted


def delete_matching_rows(session, table, filter, chunksize=None):
    """
    Delete all rows matching a given filter criterion from a table,
    using chunked deletes if *chunksize* is not None.

    :param session: session object
    :param table: table object
    :param filter: filter criterion
    :param chunksize: An integer (a chunksize), or None.
    :return: total number of deleted rows
    """
    if chunksize is None:
        result = session.execute(table.delete().where(filter))
        session.commit()
        return result.rowcount
    else:
        return delete_chunked(session, table, filter, chunksize)


def _wildcard_pattern(value: str) -> str:
    """
    Turn a filter value into a SQL ``LIKE`` pattern in which only ``*`` is a wildcard. The ``LIKE`` special
    characters ``%`` and ``_`` (and the ``\\`` escape character itself) are escaped so they match literally -- e.g.
    the ``_`` in an event type like ``MFA_FAIL`` is not treated as a single-character wildcard -- and only ``*`` is
    then mapped to the wildcard ``%``. Used with ``like(..., escape="\\")``.
    """
    escaped = value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return escaped.replace("*", "%")


def match_condition(column: InstrumentedAttribute, value: str | list[str] | None,
                     case_insensitive: bool = False) -> ColumnElement[bool] | None:
    """
    Build the match condition for one column from a single value or a list of values, or ``None`` for no filter on
    that field. An entry matches if it equals any plain value, or matches any value containing a ``*`` wildcard;
    ``*`` is the only wildcard (see :func:`_wildcard_pattern`). Plain values are batched into a single ``IN``; only
    wildcard values cost a ``LIKE`` each, so a list without wildcards stays a single indexed ``IN``.

    Plain values are matched with a plain ``IN`` so an index on the column can still be used. The match is
    **case-sensitive on every backend** only for a column pinned with
    :func:`~privacyidea.models.utils.case_sensitive_unicode`; any other column follows the collation the database was
    set up with, which on MySQL/MariaDB usually ignores case. Setting *case_insensitive* lowers both sides to match
    case-insensitively instead -- note this defeats the column index (the ``LOWER()`` wrapper prevents an index seek),
    so it is the slower path. Wildcard values always match case-insensitively (via ``ILIKE``), since the DB-default
    ``LIKE`` case semantics differ per backend.
    """
    if value is None:
        return None
    values = [str(item) for item in value] if isinstance(value, (list, tuple)) else [str(value)]
    if not values:
        return None
    exact = [v for v in values if "*" not in v]
    terms = [column.ilike(_wildcard_pattern(v), escape="\\") for v in values if "*" in v]
    if exact:
        if case_insensitive:
            terms.append(func.lower(column).in_([v.lower() for v in exact]))
        else:
            terms.append(column.in_(exact))
    return or_(*terms) if len(terms) > 1 else terms[0]
