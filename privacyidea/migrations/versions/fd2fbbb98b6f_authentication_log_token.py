"""v3.15: Record the tokens an authentication-log row names, with their type.

Conditional-access policies can be scoped to the token type an authentication used. The type is recorded when the
row is written, in a table of its own, so a count does not change when a token is deleted later.

Revision ID: fd2fbbb98b6f
Revises: e1f2a3b4c5d6
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import mysql

from privacyidea.models.utils import BigIntegerType

revision = "fd2fbbb98b6f"
down_revision = "e1f2a3b4c5d6"
branch_labels = None
depends_on = None

TABLE = "authentication_log_token"
INDEXES = (
    ("ix_authlog_token_authlog", ["auth_log_id"]),
    ("ix_authlog_token_type", ["token_type", "auth_log_id"]),
)


def _unicode_case_sensitive(length):
    """A case-sensitive string column (mirrors models.utils.case_sensitive_unicode), kept here as a stable snapshot."""
    return sa.Unicode(length).with_variant(mysql.VARCHAR(length, charset="utf8mb4", collation="utf8mb4_bin"),
                                           "mysql", "mariadb")


def upgrade():
    inspector = sa.inspect(op.get_bind())
    if TABLE not in {name.lower() for name in inspector.get_table_names()}:
        op.create_table(
            TABLE,
            sa.Column("id", BigIntegerType, sa.Identity(always=False), nullable=False),
            sa.Column("auth_log_id", BigIntegerType, nullable=False),
            sa.Column("serial", _unicode_case_sensitive(40), nullable=False),
            sa.Column("token_type", _unicode_case_sensitive(30), nullable=False),
            sa.ForeignKeyConstraint(["auth_log_id"], ["authentication_log.id"], ondelete="CASCADE"),
            sa.PrimaryKeyConstraint("id"),
        )
        existing_indexes = set()
    else:
        existing_indexes = {(index["name"] or "").lower() for index in inspector.get_indexes(TABLE)}
    # Indexes by statements of their own, so a run that failed after creating the table still gets them.
    for name, columns in INDEXES:
        if name not in existing_indexes:
            op.create_index(name, TABLE, columns)


def downgrade():
    if TABLE in {name.lower() for name in sa.inspect(op.get_bind()).get_table_names()}:
        op.drop_table(TABLE)
