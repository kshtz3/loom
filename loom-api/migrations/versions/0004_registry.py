"""Add the registry and coordination schema.

Revision ID: 0004
Revises: 0003

Creates claims, attempts, evidence, workflow_checkpoints, kill_switch_state, approvals and risk_classes,
and seeds the default risk classification from BR-APPR-001.1. The existing tasks table is not altered.
"""
import sqlalchemy as sa
from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None

_DEFAULT_RISK = (
    ("read_files", "low", "Reading files"),
    ("research", "low", "Research"),
    ("planning", "low", "Planning"),
    ("source_change", "medium", "Source changes"),
    ("branch_create", "medium", "Branch creation"),
    ("dependency_install", "medium", "Approved dependency installs"),
    ("config_change", "medium", "Configuration changes"),
    ("deployment", "high", "Deployments"),
    ("delete_persistent_data", "high", "Deleting persistent data"),
    ("credential_change", "high", "Credential changes"),
    ("security_policy_change", "high", "Security policy changes"),
    ("destructive_infrastructure", "high", "Destructive infrastructure operations"),
    ("external_publish", "high", "External publishing"),
)
_DROP_ORDER = ("risk_classes", "approvals", "kill_switch_state", "workflow_checkpoints",
               "evidence", "attempts", "claims")


def _tz() -> sa.DateTime:
    return sa.DateTime(timezone=True)


def _create_task_tables() -> None:
    op.create_table(
        "claims",
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column("task_id", sa.String(length=32), nullable=False),
        sa.Column("agent_id", sa.String(length=64), nullable=False),
        sa.Column("lease_token", sa.String(length=64), nullable=False),
        sa.Column("acquired_at", _tz(), nullable=False),
        sa.Column("expires_at", _tz(), nullable=False),
        sa.ForeignKeyConstraint(["agent_id"], ["agents.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["task_id"], ["tasks.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_claims_agent_id"), "claims", ["agent_id"], unique=False)
    op.create_index(op.f("ix_claims_task_id"), "claims", ["task_id"], unique=False)
    op.create_table(
        "attempts",
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column("task_id", sa.String(length=32), nullable=False),
        sa.Column("agent_id", sa.String(length=64), nullable=True),
        sa.Column("started_at", _tz(), nullable=False),
        sa.Column("ended_at", _tz(), nullable=True),
        sa.Column("outcome", sa.String(length=24), nullable=False),
        sa.Column("retry_counted", sa.Boolean(), nullable=False),
        sa.ForeignKeyConstraint(["agent_id"], ["agents.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["task_id"], ["tasks.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_attempts_task_id"), "attempts", ["task_id"], unique=False)
    op.create_table(
        "evidence",
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column("task_id", sa.String(length=32), nullable=False),
        sa.Column("attempt_id", sa.String(length=32), nullable=True),
        sa.Column("acceptance_criterion_id", sa.String(length=64), nullable=False),
        sa.Column("checksum", sa.String(length=128), nullable=False),
        sa.Column("evidence_type", sa.String(length=40), nullable=False),
        sa.Column("storage_ref", sa.String(length=500), nullable=False),
        sa.Column("creator", sa.String(length=120), nullable=False),
        sa.Column("created_at", _tz(), nullable=False),
        sa.ForeignKeyConstraint(["attempt_id"], ["attempts.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["task_id"], ["tasks.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_evidence_task_id"), "evidence", ["task_id"], unique=False)


def _create_control_tables() -> None:
    op.create_table(
        "workflow_checkpoints",
        sa.Column("id", sa.BigInteger().with_variant(sa.Integer(), "sqlite"), autoincrement=True, nullable=False),
        sa.Column("workflow_type", sa.String(length=60), nullable=False),
        sa.Column("workflow_key", sa.String(length=120), nullable=False),
        sa.Column("phase", sa.String(length=60), nullable=False),
        sa.Column("state_json", sa.JSON(), nullable=False),
        sa.Column("created_at", _tz(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_workflow_checkpoints_workflow", "workflow_checkpoints",
                    ["workflow_type", "workflow_key"], unique=False)
    op.create_table(
        "kill_switch_state",
        sa.Column("scope", sa.String(length=16), nullable=False),
        sa.Column("scope_id", sa.String(length=64), nullable=False),
        sa.Column("active", sa.Boolean(), nullable=False),
        sa.Column("activated_by", sa.String(length=120), nullable=False),
        sa.Column("activated_at", _tz(), nullable=True),
        sa.PrimaryKeyConstraint("scope", "scope_id"),
    )
    op.create_table(
        "approvals",
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column("project_id", sa.String(length=64), nullable=False),
        sa.Column("task_id", sa.String(length=32), nullable=True),
        sa.Column("risk_class", sa.String(length=10), nullable=False),
        sa.Column("requested_by", sa.String(length=120), nullable=False),
        sa.Column("decided_by", sa.String(length=120), nullable=True),
        sa.Column("decision", sa.String(length=10), nullable=True),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("requested_at", _tz(), nullable=False),
        sa.Column("decided_at", _tz(), nullable=True),
        sa.Column("expires_at", _tz(), nullable=True),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["task_id"], ["tasks.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_approvals_project_id"), "approvals", ["project_id"], unique=False)


def _create_risk_classes() -> None:
    table = op.create_table(
        "risk_classes",
        sa.Column("operation", sa.String(length=80), nullable=False),
        sa.Column("risk_class", sa.String(length=10), nullable=False),
        sa.Column("description", sa.String(length=240), nullable=False),
        sa.PrimaryKeyConstraint("operation"),
    )
    op.bulk_insert(table, [{"operation": o, "risk_class": r, "description": d} for o, r, d in _DEFAULT_RISK])


def upgrade() -> None:
    _create_task_tables()
    _create_control_tables()
    _create_risk_classes()


def downgrade() -> None:
    for name in _DROP_ORDER:
        op.drop_table(name)
