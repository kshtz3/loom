"""Agent profile columns: model preset, skills, budget, spawn limit and retirement.

Revision ID: 0022
Revises: 0021
"""
import sqlalchemy as sa
from alembic import op

revision = "0022"
down_revision = "0021"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("agents", sa.Column("model_preset", sa.String(length=120), nullable=False, server_default=""))
    op.add_column("agents", sa.Column("skills", sa.JSON(), nullable=False, server_default="[]"))
    op.add_column("agents", sa.Column("budget_cents", sa.Integer(), nullable=True))
    op.add_column("agents", sa.Column("max_children", sa.Integer(), nullable=True))
    op.add_column("agents", sa.Column("retired_at", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    op.drop_column("agents", "retired_at")
    op.drop_column("agents", "max_children")
    op.drop_column("agents", "budget_cents")
    op.drop_column("agents", "skills")
    op.drop_column("agents", "model_preset")
