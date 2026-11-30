"""Skill registry and Model_Preset tables.
Revision ID: 0010
Revises: 0009
Adds skills, skill_versions, skill_resources, presets, preset_skills, skill_activations and
skill_outcomes. The task text calls this migration 0009_skills; 0009 was already taken by the model
registry, so it is the next free revision.

On PostgreSQL two triggers back the rules the application also enforces: skill_versions and
skill_resources reject UPDATE (a Skill_Version is immutable), and presets keeps only the 10 most
recent versions of each named preset per scope, as workspace_configs does.
"""
import sqlalchemy as sa
from alembic import op

revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None

NAME_RULE = ("length(name) BETWEEN 1 AND 64 AND name = lower(name) AND name NOT LIKE '-%' "
             "AND name NOT LIKE '%-' AND name NOT LIKE '%--%' AND name NOT LIKE '% %'")
RETAINED = 10

IMMUTABLE_FUNCTION = """
CREATE FUNCTION loom_reject_update() RETURNS trigger AS $$
BEGIN
    RAISE EXCEPTION '% rows are immutable', TG_TABLE_NAME USING ERRCODE = 'integrity_constraint_violation';
END;
$$ LANGUAGE plpgsql
"""
PRUNE_FUNCTION = f"""
CREATE FUNCTION loom_prune_presets() RETURNS trigger AS $$
BEGIN
    DELETE FROM presets
    WHERE scope_key = NEW.scope_key AND name = NEW.name AND version <= NEW.version - {RETAINED};
    RETURN NULL;
END;
$$ LANGUAGE plpgsql
"""


def _is_postgres() -> bool:
    return op.get_bind().dialect.name == "postgresql"


def _create_skill_tables() -> None:
    op.create_table(
        "skills",
        sa.Column("id", sa.String(length=64), nullable=False),
        sa.Column("name", sa.String(length=64), nullable=False),
        sa.Column("in_house", sa.Boolean(), nullable=False),
        sa.Column("source_url", sa.String(length=500), nullable=True),
        sa.Column("license", sa.String(length=200), nullable=True),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("name"),
        sa.CheckConstraint(NAME_RULE, name="ck_skills_name"),
    )
    op.create_table(
        "skill_versions",
        sa.Column("id", sa.String(length=64), nullable=False),
        sa.Column("skill_id", sa.String(length=64), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("frontmatter_json", sa.JSON(), nullable=False),
        sa.Column("body_text", sa.Text(), nullable=False),
        sa.Column("body_tokens_estimate", sa.Integer(), nullable=False),
        sa.Column("checksum", sa.String(length=64), nullable=False),
        sa.Column("embedding", sa.JSON(), nullable=False),
        sa.Column("embedding_model", sa.String(length=40), nullable=False),
        sa.Column("imported_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["skill_id"], ["skills.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("skill_id", "version", name="uq_skill_versions_skill_version"),
        sa.CheckConstraint("version >= 1", name="ck_skill_versions_version"),
    )
    op.create_index("ix_skill_versions_skill_id", "skill_versions", ["skill_id"])
    op.create_table(
        "skill_resources",
        sa.Column("id", sa.String(length=64), nullable=False),
        sa.Column("skill_version_id", sa.String(length=64), nullable=False),
        sa.Column("relative_path", sa.String(length=300), nullable=False),
        sa.Column("kind", sa.String(length=12), nullable=False),
        sa.Column("size_bytes", sa.Integer(), nullable=False),
        sa.Column("storage_ref", sa.String(length=100), nullable=False),
        sa.Column("content", sa.LargeBinary(), nullable=False),
        sa.ForeignKeyConstraint(["skill_version_id"], ["skill_versions.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("skill_version_id", "relative_path", name="uq_skill_resources_path"),
        sa.CheckConstraint("kind IN ('script', 'reference', 'asset')", name="ck_skill_resources_kind"),
    )
    op.create_index("ix_skill_resources_skill_version_id", "skill_resources", ["skill_version_id"])


def _create_preset_tables() -> None:
    op.create_table(
        "presets",
        sa.Column("id", sa.String(length=64), nullable=False),
        sa.Column("project_id", sa.String(length=64), nullable=True),
        sa.Column("scope_key", sa.String(length=64), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("role_id", sa.String(length=64), nullable=False),
        sa.Column("model_route_json", sa.JSON(), nullable=False),
        sa.Column("token_budget", sa.Integer(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("created_by", sa.String(length=64), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("scope_key", "name", "version", name="uq_presets_scope_name_version"),
        sa.CheckConstraint("version >= 1", name="ck_presets_version"),
        sa.CheckConstraint("token_budget > 0", name="ck_presets_token_budget"),
    )
    op.create_index("ix_presets_project_id", "presets", ["project_id"])
    op.create_table(
        "preset_skills",
        sa.Column("preset_id", sa.String(length=64), nullable=False),
        sa.Column("skill_id", sa.String(length=64), nullable=False),
        sa.ForeignKeyConstraint(["preset_id"], ["presets.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["skill_id"], ["skills.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("preset_id", "skill_id"),
    )
    op.create_index("ix_preset_skills_skill_id", "preset_skills", ["skill_id"])


def _create_activation_tables() -> None:
    op.create_table(
        "skill_activations",
        sa.Column("id", sa.String(length=64), nullable=False),
        sa.Column("attempt_id", sa.String(length=32), nullable=False),
        sa.Column("agent_id", sa.String(length=64), nullable=True),
        sa.Column("skill_version_id", sa.String(length=64), nullable=False),
        sa.Column("reasoning_text", sa.Text(), nullable=False),
        sa.Column("used_fallback", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["attempt_id"], ["attempts.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["agent_id"], ["agents.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["skill_version_id"], ["skill_versions.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_skill_activations_attempt_id", "skill_activations", ["attempt_id"])
    op.create_index("ix_skill_activations_skill_version_id", "skill_activations", ["skill_version_id"])
    op.create_table(
        "skill_outcomes",
        sa.Column("id", sa.String(length=64), nullable=False),
        sa.Column("skill_activation_id", sa.String(length=64), nullable=False),
        sa.Column("quality_gate_passed", sa.Boolean(), nullable=False),
        sa.Column("tokens_consumed", sa.Integer(), nullable=False),
        sa.Column("cost_cents", sa.Integer(), nullable=False),
        sa.Column("retry_count", sa.Integer(), nullable=False),
        sa.Column("recorded_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["skill_activation_id"], ["skill_activations.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_skill_outcomes_skill_activation_id", "skill_outcomes", ["skill_activation_id"])


def _create_triggers() -> None:
    op.execute(IMMUTABLE_FUNCTION)
    for table in ("skill_versions", "skill_resources"):
        op.execute(f"CREATE TRIGGER {table}_immutable BEFORE UPDATE ON {table} "
                   "FOR EACH ROW EXECUTE FUNCTION loom_reject_update()")
    op.execute(PRUNE_FUNCTION)
    op.execute("CREATE TRIGGER presets_prune AFTER INSERT ON presets "
               "FOR EACH ROW EXECUTE FUNCTION loom_prune_presets()")


def upgrade() -> None:
    _create_skill_tables()
    _create_preset_tables()
    _create_activation_tables()
    if _is_postgres():
        _create_triggers()


def downgrade() -> None:
    if _is_postgres():
        op.execute("DROP TRIGGER presets_prune ON presets")
        op.execute("DROP FUNCTION loom_prune_presets()")
        op.execute("DROP TRIGGER skill_resources_immutable ON skill_resources")
        op.execute("DROP TRIGGER skill_versions_immutable ON skill_versions")
        op.execute("DROP FUNCTION loom_reject_update()")
    for table in ("skill_outcomes", "skill_activations", "preset_skills", "presets",
                  "skill_resources", "skill_versions", "skills"):
        op.drop_table(table)
