"""Add nullable fallback_chain to presets and daily_spend_cap_cents to projects.

Revision ID: 0028
Revises: 0027
"""
import sqlalchemy as sa
from alembic import op

revision = "0028"
down_revision = "0027"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Add nullable fallback_chain to presets and daily_spend_cap_cents to projects."""
    op.add_column("presets", sa.Column("fallback_chain", sa.JSON(), nullable=True))
    op.add_column("projects", sa.Column("daily_spend_cap_cents", sa.Integer(), nullable=True))


def downgrade() -> None:
    """Remove fallback_chain from presets and daily_spend_cap_cents from projects."""
    op.drop_column("projects", "daily_spend_cap_cents")
    op.drop_column("presets", "fallback_chain")
