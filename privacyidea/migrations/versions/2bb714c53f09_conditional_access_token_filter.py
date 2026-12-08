"""v3.15: Add stateless token filters to conditional access policies.

Revision ID: 2bb714c53f09
Revises: e1f2a3b4c5d6
"""
import sqlalchemy as sa
from alembic import op

revision = "2bb714c53f09"
down_revision = "e1f2a3b4c5d6"
branch_labels = None
depends_on = None


def _has_filter_column():
    columns = sa.inspect(op.get_bind()).get_columns("conditional_access_policies")
    return any(col["name"] == "token_filter" for col in columns)


def upgrade():
    if not _has_filter_column():
        op.add_column("conditional_access_policies",
                      sa.Column("token_filter", sa.JSON(none_as_null=True), nullable=True))


def downgrade():
    # A previous version cannot represent stateless policies. Never leave a target
    # it cannot read behind, nor turn a filter into an unrelated counter policy.
    op.execute("DELETE FROM conditional_access_policy_conditions WHERE policy_id IN "
               "(SELECT id FROM conditional_access_policies WHERE target = 'token_filter')")
    op.execute("DELETE FROM conditional_access_policies WHERE target = 'token_filter'")
    if _has_filter_column():
        op.drop_column("conditional_access_policies", "token_filter")
