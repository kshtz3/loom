"""Add durable execution tables (mission_runs, mission_events, execution_outbox) and mcp_api_keys.

Revision ID: 0020
Revises: 0019
"""
import sqlalchemy as sa
from alembic import op

revision = "0020"
down_revision = "0019"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Create durable mission execution and scoped MCP API key tables."""
    op.create_table(
        "mission_runs",
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column("mission_id", sa.String(length=32), nullable=False),
        sa.Column("project_id", sa.String(length=64), nullable=False),
        sa.Column("status", sa.String(length=24), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("policy_hash", sa.String(length=128), nullable=False),
        sa.Column("budget_ceiling_usd", sa.Float(), nullable=True),
        sa.Column("approval_deadline", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["mission_id"], ["missions.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_mission_runs_mission_id", "mission_runs", ["mission_id"], unique=False)
    op.create_index("ix_mission_runs_project_id", "mission_runs", ["project_id"], unique=False)
    op.create_index("ix_mission_runs_status", "mission_runs", ["status"], unique=False)

    op.create_table(
        "mission_events",
        sa.Column("event_id", sa.String(length=64), nullable=False),
        sa.Column("run_id", sa.String(length=32), nullable=False),
        sa.Column("seq", sa.Integer(), nullable=False),
        sa.Column("fingerprint", sa.String(length=128), nullable=False),
        sa.Column("payload_json", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["run_id"], ["mission_runs.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("event_id"),
        sa.UniqueConstraint("run_id", "seq", name="uq_mission_events_run_seq"),
    )
    op.create_index("ix_mission_events_run_id", "mission_events", ["run_id"], unique=False)
    op.create_index("ix_mission_events_fingerprint", "mission_events", ["fingerprint"], unique=False)

    op.create_table(
        "execution_outbox",
        sa.Column("action_key", sa.String(length=128), nullable=False),
        sa.Column("run_id", sa.String(length=32), nullable=False),
        sa.Column("digest", sa.String(length=128), nullable=False),
        sa.Column("status", sa.String(length=24), nullable=False),
        sa.Column("lease_owner", sa.String(length=120), nullable=True),
        sa.Column("lease_expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["run_id"], ["mission_runs.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("action_key"),
    )
    op.create_index("ix_execution_outbox_run_id", "execution_outbox", ["run_id"], unique=False)
    op.create_index("ix_execution_outbox_status", "execution_outbox", ["status"], unique=False)
    op.create_index(
        "ix_execution_outbox_pending",
        "execution_outbox",
        ["status", "lease_expires_at"],
        unique=False,
        postgresql_where=sa.text("status = 'pending'"),
        sqlite_where=sa.text("status = 'pending'"),
    )

    op.create_table(
        "mcp_api_keys",
        sa.Column("id", sa.String(length=64), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("key_hash", sa.String(length=128), nullable=False),
        sa.Column("project_ids", sa.JSON(), nullable=False),
        sa.Column("allowed_tools", sa.JSON(), nullable=False),
        sa.Column("rate_limit", sa.Integer(), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("key_hash"),
    )


def downgrade() -> None:
    """Drop mcp_api_keys and durable mission execution tables."""
    op.drop_table("mcp_api_keys")

    op.drop_index("ix_execution_outbox_pending", table_name="execution_outbox")
    op.drop_index("ix_execution_outbox_status", table_name="execution_outbox")
    op.drop_index("ix_execution_outbox_run_id", table_name="execution_outbox")
    op.drop_table("execution_outbox")

    op.drop_index("ix_mission_events_fingerprint", table_name="mission_events")
    op.drop_index("ix_mission_events_run_id", table_name="mission_events")
    op.drop_table("mission_events")

    op.drop_index("ix_mission_runs_status", table_name="mission_runs")
    op.drop_index("ix_mission_runs_project_id", table_name="mission_runs")
    op.drop_index("ix_mission_runs_mission_id", table_name="mission_runs")
    op.drop_table("mission_runs")
