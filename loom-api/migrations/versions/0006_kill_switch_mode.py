"""Kill switch mode, and fold the legacy emergency_stop setting into the platform scope.
Revision ID: 0006
Revises: 0005
Adds kill_switch_state.mode (pause or stop). A legacy emergency_stop setting that was active becomes an
active platform stop row, so an upgrade never silently releases a stop. The setting row is then removed.
"""
import json

import sqlalchemy as sa
from alembic import op

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None

_LEGACY_KEY = "emergency_stop"


def _legacy_active() -> bool:
    value = op.get_bind().execute(sa.text("SELECT value FROM settings WHERE key = :k"),
                                  {"k": _LEGACY_KEY}).scalar()
    if isinstance(value, str):
        value = json.loads(value)
    return bool(isinstance(value, dict) and value.get("v"))


def upgrade() -> None:
    with op.batch_alter_table("kill_switch_state") as batch:
        batch.add_column(sa.Column("mode", sa.String(length=8), nullable=False, server_default="stop"))
    if _legacy_active():
        op.execute(sa.text(
            "INSERT INTO kill_switch_state (scope, scope_id, active, mode, activated_by, activated_at) "
            "VALUES ('platform', '', true, 'stop', 'legacy-migration', CURRENT_TIMESTAMP)"))
    op.execute(sa.text("DELETE FROM settings WHERE key = :k").bindparams(k=_LEGACY_KEY))


def downgrade() -> None:
    with op.batch_alter_table("kill_switch_state") as batch:
        batch.drop_column("mode")
