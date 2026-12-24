"""Extend runners table with federation capability and drain status columns.

Revision ID: 0029
Revises: 0028
"""
import sqlalchemy as sa
from alembic import op

revision = "0029"
down_revision = "0028"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Add runner federation capability, drain status, and telemetry columns."""
    op.add_column("runners", sa.Column("arch", sa.String(length=32), nullable=False, server_default="x86_64"))
    op.add_column("runners", sa.Column("gpu", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.add_column("runners", sa.Column("tags", sa.JSON(), nullable=True))
    op.add_column("runners", sa.Column("status", sa.String(length=16), nullable=False, server_default="ready"))
    op.add_column("runners", sa.Column("cpu_percent", sa.Integer(), nullable=True))
    op.add_column("runners", sa.Column("memory_percent", sa.Integer(), nullable=True))


def downgrade() -> None:
    """Remove runner federation columns added in 0029."""
    op.drop_column("runners", "memory_percent")
    op.drop_column("runners", "cpu_percent")
    op.drop_column("runners", "status")
    op.drop_column("runners", "tags")
    op.drop_column("runners", "gpu")
    op.drop_column("runners", "arch")
