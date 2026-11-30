"""Durable workflow checkpoints: idempotent step keys, retry backoff and a per-project attempt limit.

Revision ID: 0008
Revises: 0007

workflow_checkpoints.step_key names a step that must happen once per workflow; a unique index makes a
replayed step a no-op. tasks.not_before holds the exponential backoff deadline of a retry.
projects.max_task_attempts overrides the platform default number of counted attempts.
"""
import sqlalchemy as sa
from alembic import op

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None

STEP_INDEX = "uq_workflow_checkpoints_step"


def upgrade() -> None:
    with op.batch_alter_table("workflow_checkpoints") as batch:
        batch.add_column(sa.Column("step_key", sa.String(length=160), nullable=True))
    op.create_index(STEP_INDEX, "workflow_checkpoints", ["workflow_type", "workflow_key", "step_key"],
                    unique=True)
    with op.batch_alter_table("tasks") as batch:
        batch.add_column(sa.Column("not_before", sa.DateTime(timezone=True), nullable=True))
    with op.batch_alter_table("projects") as batch:
        batch.add_column(sa.Column("max_task_attempts", sa.Integer(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("projects") as batch:
        batch.drop_column("max_task_attempts")
    with op.batch_alter_table("tasks") as batch:
        batch.drop_column("not_before")
    op.drop_index(STEP_INDEX, table_name="workflow_checkpoints")
    with op.batch_alter_table("workflow_checkpoints") as batch:
        batch.drop_column("step_key")
