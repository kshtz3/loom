"""Usage ledger and budget counters.
Revision ID: 0011
Revises: 0010
usage_ledger holds one row per model call; cost_microcents is NULL when the model price is unknown.
budgets holds the spend counter, warning threshold and alert state per project, mission,
credential and attempt scope.
"""
import sqlalchemy as sa
from alembic import op

revision = "0011"
down_revision = "0010"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "usage_ledger",
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column("call_id", sa.String(length=64), nullable=True),
        sa.Column("project_id", sa.String(length=64), nullable=False),
        sa.Column("task_id", sa.String(length=32), nullable=True),
        sa.Column("mission_id", sa.String(length=32), nullable=True),
        sa.Column("attempt_id", sa.String(length=32), nullable=True),
        sa.Column("agent_id", sa.String(length=64), nullable=True),
        sa.Column("agent_lineage", sa.String(length=1200), nullable=False, server_default=""),
        sa.Column("credential_id", sa.String(length=64), nullable=True),
        sa.Column("provider", sa.String(length=40), nullable=False, server_default=""),
        sa.Column("model", sa.String(length=200), nullable=False, server_default=""),
        sa.Column("input_tokens", sa.BigInteger(), nullable=False),
        sa.Column("output_tokens", sa.BigInteger(), nullable=False),
        sa.Column("latency_ms", sa.Integer(), nullable=False),
        sa.Column("cost_microcents", sa.BigInteger(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("call_id", name="uq_usage_ledger_call_id"),
        sa.CheckConstraint("input_tokens >= 0 AND output_tokens >= 0 AND latency_ms >= 0",
                           name="ck_usage_ledger_non_negative"),
        sa.CheckConstraint("cost_microcents IS NULL OR cost_microcents >= 0", name="ck_usage_ledger_cost"),
    )
    for column in ("task_id", "mission_id", "attempt_id", "agent_id"):
        op.create_index(f"ix_usage_ledger_{column}", "usage_ledger", [column])
    op.create_index("ix_usage_ledger_credential_created", "usage_ledger", ["credential_id", "created_at"])
    op.create_index("ix_usage_ledger_project_created", "usage_ledger", ["project_id", "created_at"])
    op.create_table(
        "budgets",
        sa.Column("scope", sa.String(length=16), nullable=False),
        sa.Column("scope_id", sa.String(length=64), nullable=False),
        sa.Column("limit_cents", sa.Integer(), nullable=True),
        sa.Column("warn_percent", sa.Integer(), nullable=False, server_default="80"),
        sa.Column("spent_microcents", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("window_start", sa.DateTime(timezone=True), nullable=True),
        sa.Column("warned_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("stopped_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("scope", "scope_id"),
        sa.CheckConstraint("scope IN ('project', 'mission', 'credential', 'attempt')", name="ck_budgets_scope"),
        sa.CheckConstraint("warn_percent BETWEEN 1 AND 100", name="ck_budgets_warn_percent"),
        sa.CheckConstraint("limit_cents IS NULL OR limit_cents >= 0", name="ck_budgets_limit"),
    )


def downgrade() -> None:
    op.drop_table("budgets")
    op.drop_table("usage_ledger")
