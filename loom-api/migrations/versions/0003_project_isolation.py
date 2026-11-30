"""Add per-project isolation fields.

Revision ID: 0003
Revises: 0002

Each project gets its own worktree root, container network name, environment variables,
knowledge partition, board and budget. Existing rows are backfilled from their id.
"""
import sqlalchemy as sa
from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None

_TEXT_COLUMNS = (("worktree_root", 500), ("network_name", 120), ("knowledge_partition", 120))
_JSON_COLUMNS = ("env_vars", "board")
_DROP_ORDER = ("budget_spent_cents", "budget_cents", "board", "env_vars",
               "knowledge_partition", "network_name", "worktree_root")


def upgrade() -> None:
    for name, length in _TEXT_COLUMNS:
        op.add_column("projects", sa.Column(name, sa.String(length=length), nullable=False, server_default=""))
    for name in _JSON_COLUMNS:
        op.add_column("projects", sa.Column(name, sa.JSON(), nullable=False, server_default="{}"))
    op.add_column("projects", sa.Column("budget_cents", sa.Integer(), nullable=True))
    op.add_column("projects", sa.Column("budget_spent_cents", sa.Integer(), nullable=False, server_default="0"))
    op.execute("UPDATE projects SET worktree_root = '/workspaces/' || id, "
               "network_name = 'loom-net-' || id, knowledge_partition = 'project:' || id")


def downgrade() -> None:
    for name in _DROP_ORDER:
        op.drop_column("projects", name)
