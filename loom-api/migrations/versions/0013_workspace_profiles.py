"""Execution profiles and versioned workspace configuration.
Revision ID: 0013
Revises: 0012
Adds execution_profiles and workspace_configs. The task text calls this migration 0004_workspace;
that number was taken long ago, so it is the next free revision.

On PostgreSQL a trigger keeps only the 10 most recent workspace_configs versions of each project,
the same pattern as presets.
"""
import sqlalchemy as sa
from alembic import op

revision = "0013"
down_revision = "0012"
branch_labels = None
depends_on = None

RETAINED = 10
PRUNE_FUNCTION = f"""
CREATE FUNCTION loom_prune_workspace_configs() RETURNS trigger AS $$
BEGIN
    DELETE FROM workspace_configs
    WHERE project_id = NEW.project_id AND version <= NEW.version - {RETAINED};
    RETURN NULL;
END;
$$ LANGUAGE plpgsql
"""


def _is_postgres() -> bool:
    return op.get_bind().dialect.name == "postgresql"


def upgrade() -> None:
    op.create_table(
        "execution_profiles",
        sa.Column("id", sa.String(length=64), nullable=False),
        sa.Column("project_id", sa.String(length=64), nullable=True),
        sa.Column("scope_key", sa.String(length=64), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("description", sa.String(length=500), nullable=False, server_default=""),
        sa.Column("image", sa.String(length=300), nullable=False),
        sa.Column("cpu_limit", sa.Float(), nullable=False),
        sa.Column("memory_limit_mb", sa.Integer(), nullable=False),
        sa.Column("disk_limit_mb", sa.Integer(), nullable=False),
        sa.Column("egress_policy_json", sa.JSON(), nullable=False),
        sa.Column("env_json", sa.JSON(), nullable=False),
        sa.Column("tools_json", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("scope_key", "name", name="uq_execution_profiles_scope_name"),
        sa.CheckConstraint("cpu_limit > 0", name="ck_execution_profiles_cpu"),
        sa.CheckConstraint("memory_limit_mb > 0 AND disk_limit_mb > 0", name="ck_execution_profiles_limits"),
    )
    op.create_index("ix_execution_profiles_project_id", "execution_profiles", ["project_id"])
    op.create_table(
        "workspace_configs",
        sa.Column("id", sa.String(length=64), nullable=False),
        sa.Column("project_id", sa.String(length=64), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("profile_id", sa.String(length=64), nullable=True),
        sa.Column("execution_profile_json", sa.JSON(), nullable=False),
        sa.Column("docker_host", sa.String(length=300), nullable=True),
        sa.Column("created_by", sa.String(length=64), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("project_id", "version", name="uq_workspace_configs_project_version"),
        sa.CheckConstraint("version >= 1", name="ck_workspace_configs_version"),
    )
    op.create_index("ix_workspace_configs_project_id", "workspace_configs", ["project_id"])
    if _is_postgres():
        op.execute(PRUNE_FUNCTION)
        op.execute("CREATE TRIGGER workspace_configs_prune AFTER INSERT ON workspace_configs "
                   "FOR EACH ROW EXECUTE FUNCTION loom_prune_workspace_configs()")


def downgrade() -> None:
    if _is_postgres():
        op.execute("DROP TRIGGER workspace_configs_prune ON workspace_configs")
        op.execute("DROP FUNCTION loom_prune_workspace_configs()")
    op.drop_table("workspace_configs")
    op.drop_table("execution_profiles")
