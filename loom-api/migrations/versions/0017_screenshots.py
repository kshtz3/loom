"""Screenshots collection, annotations, vision analysis and comparison diffs.

Revision ID: 0017
Revises: 0016
"""
import sqlalchemy as sa
from alembic import op

revision = "0017"
down_revision = "0016"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "screenshots",
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column("project_id", sa.String(length=64), nullable=False),
        sa.Column("task_id", sa.String(length=32), nullable=True),
        sa.Column("attempt_id", sa.String(length=64), nullable=True),
        sa.Column("source", sa.String(length=64), nullable=False, server_default="manual"),
        sa.Column("storage_ref", sa.String(length=500), nullable=False),
        sa.Column("annotations", sa.JSON(), nullable=False),
        sa.Column("analysis", sa.Text(), nullable=False, server_default=""),
        sa.Column("diff_ratio", sa.Float(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["task_id"], ["tasks.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_screenshots_project_id", "screenshots", ["project_id"])
    op.create_index("ix_screenshots_task_id", "screenshots", ["task_id"])


def downgrade() -> None:
    op.drop_index("ix_screenshots_task_id", table_name="screenshots")
    op.drop_index("ix_screenshots_project_id", table_name="screenshots")
    op.drop_table("screenshots")
