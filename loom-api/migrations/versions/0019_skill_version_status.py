"""Add approval gating status to Skill_Version (task 10.9).

New versions imported by a meta-skill proposal start as `pending` and are never
returned by the skill router until an operator Approval promotes them to `active`.
Existing versions default to `active` so current behaviour is unchanged.

The `skill_versions` table is otherwise immutable (UPDATE rejected by trigger);
this migration relaxes the trigger so only the `status` column may change.
"""
import sqlalchemy as sa
from alembic import op

revision = "0019"
down_revision = "0018"
branch_labels = None
depends_on = None

STATUS_VALUES = ("pending", "active")

# Relaxed trigger: skill_versions may only have `status` changed; every other
# column (and every column of skill_resources) stays immutable.
RELAXED_IMMUTABLE_FUNCTION = """
CREATE OR REPLACE FUNCTION loom_reject_update() RETURNS trigger AS $$
BEGIN
    IF TG_TABLE_NAME = 'skill_versions' THEN
        IF (OLD.status IS DISTINCT FROM NEW.status) AND
           (OLD.body_text IS NOT DISTINCT FROM NEW.body_text) AND
           (OLD.checksum IS NOT DISTINCT FROM NEW.checksum) THEN
            RETURN NEW;
        END IF;
    END IF;
    RAISE EXCEPTION '% rows are immutable', TG_TABLE_NAME USING ERRCODE = 'integrity_constraint_violation';
END;
$$ LANGUAGE plpgsql
"""

ORIGINAL_IMMUTABLE_FUNCTION = """
CREATE OR REPLACE FUNCTION loom_reject_update() RETURNS trigger AS $$
BEGIN
    RAISE EXCEPTION '% rows are immutable', TG_TABLE_NAME USING ERRCODE = 'integrity_constraint_violation';
END;
$$ LANGUAGE plpgsql
"""


def _is_postgres() -> bool:
    return op.get_bind().dialect.name == "postgresql"


def upgrade() -> None:
    op.add_column(
        "skill_versions",
        sa.Column(
            "status",
            sa.String(length=16),
            nullable=False,
            server_default="active",
        ),
    )
    op.create_check_constraint(
        "ck_skill_versions_status",
        "skill_versions",
        f"status IN ({', '.join(repr(v) for v in STATUS_VALUES)})",
    )
    if _is_postgres():
        op.execute(RELAXED_IMMUTABLE_FUNCTION)


def downgrade() -> None:
    op.drop_constraint("ck_skill_versions_status", "skill_versions", type_="check")
    op.drop_column("skill_versions", "status")
    if _is_postgres():
        op.execute(ORIGINAL_IMMUTABLE_FUNCTION)
