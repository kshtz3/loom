"""Agent learning table: distilled cross-project skill outcomes per role tag.

Revision ID: 0024
Revises: 0023
"""
import sqlalchemy as sa
from alembic import op

revision = "0024"
down_revision = "0023"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "agent_learning",
        sa.Column("id", sa.String(length=64), primary_key=True),
        sa.Column("role_tag", sa.String(length=64), nullable=False, index=True),
        sa.Column("skill_id", sa.String(length=64), sa.ForeignKey("skills.id"), nullable=True, index=True),
        sa.Column("attempt_id", sa.String(length=64), nullable=False, index=True),
        sa.Column("outcome_passed", sa.Boolean(), nullable=False),
        sa.Column("failure_category", sa.String(length=64), nullable=True),
        sa.Column("lesson_learned", sa.Text(), nullable=False, server_default=""),
        sa.Column("tokens_saved", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint(
            "length(lesson_learned) > 0",
            name="ck_agent_learning_lesson_non_empty",
        ),
    )
    op.create_index(
        "ix_agent_learning_role_skill",
        "agent_learning",
        ["role_tag", "skill_id"],
    )


def downgrade() -> None:
    op.drop_index("ix_agent_learning_role_skill", table_name="agent_learning")
    op.drop_table("agent_learning")
