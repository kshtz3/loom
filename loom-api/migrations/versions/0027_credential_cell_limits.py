"""Add nullable cell limit and role ACL columns to credentials.

Revision ID: 0027
Revises: 0026
"""
import sqlalchemy as sa
from alembic import op

revision = "0027"
down_revision = "0026"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Add nullable cell rate, token, cost limits and allowed_roles to credentials."""
    op.add_column("credentials", sa.Column("rpm_limit", sa.Integer(), nullable=True))
    op.add_column("credentials", sa.Column("tpm_limit", sa.BigInteger(), nullable=True))
    op.add_column("credentials", sa.Column("daily_cost_micro", sa.BigInteger(), nullable=True))
    op.add_column("credentials", sa.Column("allowed_roles", sa.JSON(), nullable=True))


def downgrade() -> None:
    """Remove cell rate, token, cost limits and allowed_roles from credentials."""
    op.drop_column("credentials", "allowed_roles")
    op.drop_column("credentials", "daily_cost_micro")
    op.drop_column("credentials", "tpm_limit")
    op.drop_column("credentials", "rpm_limit")
