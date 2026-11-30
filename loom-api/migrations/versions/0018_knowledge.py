"""Project-scoped knowledge records with embedding storage and source links.

Revision ID: 0018
Revises: 0017
"""
import sqlalchemy as sa
from alembic import op

revision = "0018"
down_revision = "0017"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "knowledge_records",
        sa.Column("id", sa.String(length=64), nullable=False),
        sa.Column("project_id", sa.String(length=64), nullable=False),
        sa.Column("kind", sa.String(length=32), nullable=False),
        sa.Column("title", sa.String(length=240), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("source_task_id", sa.String(length=64), nullable=True),
        sa.Column("source_path", sa.String(length=500), nullable=True),
        sa.Column("source_links", sa.JSON(), nullable=False),
        sa.Column("content_hash", sa.String(length=64), nullable=False),
        sa.Column("embedding", sa.JSON(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_knowledge_records_project_id", "knowledge_records", ["project_id"])
    op.create_index("ix_knowledge_records_source_task_id", "knowledge_records", ["source_task_id"])
    op.create_index("ix_knowledge_records_content_hash", "knowledge_records", ["content_hash"])


def downgrade() -> None:
    op.drop_index("ix_knowledge_records_content_hash", table_name="knowledge_records")
    op.drop_index("ix_knowledge_records_source_task_id", table_name="knowledge_records")
    op.drop_index("ix_knowledge_records_project_id", table_name="knowledge_records")
    op.drop_table("knowledge_records")
