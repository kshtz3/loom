"""Terminal sessions metadata and command history.

Revision ID: 0016
Revises: 0015
"""
import sqlalchemy as sa
from alembic import op

revision = "0016"
down_revision = "0015"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "terminal_sessions",
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column("project_id", sa.String(length=64), nullable=False),
        sa.Column("container_id", sa.String(length=128), nullable=False),
        sa.Column("cwd", sa.String(length=500), nullable=False, server_default=""),
        sa.Column("status", sa.String(length=24), nullable=False, server_default="active"),
        sa.Column("command_history", sa.JSON(), nullable=False),
        sa.Column("buffer", sa.Text(), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("closed_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.CheckConstraint("status IN ('active', 'disconnected', 'closed')", name="ck_terminal_sessions_status"),
    )
    op.create_index("ix_terminal_sessions_project_id", "terminal_sessions", ["project_id"])


def downgrade() -> None:
    op.drop_index("ix_terminal_sessions_project_id", table_name="terminal_sessions")
    op.drop_table("terminal_sessions")
