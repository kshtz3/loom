"""Move tasks to the registry status set and enforce it.
Revision ID: 0005
Revises: 0004
Renames the legacy statuses (assigned to claimed, review to in_review) on existing rows and adds
the ck_tasks_status check constraint.
"""
import sqlalchemy as sa
from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None

_STATUSES = ("backlog", "ready", "claimed", "running", "blocked",
             "in_review", "verifying", "done", "failed", "cancelled")
_CONSTRAINT = "ck_tasks_status"
_FORWARD = (("assigned", "claimed"), ("review", "in_review"))
_BACKWARD = (("claimed", "assigned"), ("in_review", "review"), ("verifying", "review"), ("backlog", "ready"))


def _rename(pairs: tuple[tuple[str, str], ...]) -> None:
    for old, new in pairs:
        op.execute(sa.text("UPDATE tasks SET status = :new WHERE status = :old").bindparams(old=old, new=new))


def upgrade() -> None:
    _rename(_FORWARD)
    condition = "status IN (" + ", ".join(f"'{s}'" for s in _STATUSES) + ")"
    with op.batch_alter_table("tasks") as batch:
        batch.create_check_constraint(_CONSTRAINT, condition)


def downgrade() -> None:
    with op.batch_alter_table("tasks") as batch:
        batch.drop_constraint(_CONSTRAINT, type_="check")
    _rename(_BACKWARD)
