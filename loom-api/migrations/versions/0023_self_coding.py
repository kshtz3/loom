"""Self-coding platform tables: generated tools, audit reports, 4-gate verdicts, meta-skill proposals.

Revision ID: 0023
Revises: 0022
"""
import sqlalchemy as sa
from alembic import op

revision = "0023"
down_revision = "0022"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "self_coding_tools",
        sa.Column("id", sa.String(length=64), primary_key=True),
        sa.Column("name", sa.String(length=120), nullable=False, index=True),
        sa.Column("kind", sa.String(length=40), nullable=False),
        sa.Column("source", sa.String(length=200), nullable=False),
        sa.Column("generated_by", sa.String(length=120), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False, server_default="pending"),
        sa.Column("project_id", sa.String(length=64), nullable=False, index=True),
        sa.Column("evidence_checksum", sa.String(length=64), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint(
            "status IN ('pending', 'verifying', 'verified', 'rejected', 'merged')",
            name="ck_self_coding_tools_status",
        ),
    )

    op.create_table(
        "self_audit_reports",
        sa.Column("id", sa.String(length=64), primary_key=True),
        sa.Column("scope", sa.String(length=80), nullable=False),
        sa.Column("findings", sa.JSON(), nullable=False, server_default="[]"),
        sa.Column("risk_level", sa.String(length=20), nullable=False),
        sa.Column("auditor", sa.String(length=120), nullable=False),
        sa.Column("project_id", sa.String(length=64), nullable=False, index=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint(
            "risk_level IN ('low', 'medium', 'high', 'critical')",
            name="ck_self_audit_reports_risk_level",
        ),
    )

    op.create_table(
        "four_gate_verdicts",
        sa.Column("id", sa.String(length=64), primary_key=True),
        sa.Column("artifact_id", sa.String(length=64), nullable=False, index=True),
        sa.Column("artifact_type", sa.String(length=40), nullable=False),
        sa.Column("gate", sa.String(length=20), nullable=False),
        sa.Column("verdict", sa.String(length=20), nullable=False),
        sa.Column("reasoning", sa.Text(), nullable=False, server_default=""),
        sa.Column("reviewer", sa.String(length=120), nullable=False),
        sa.Column("project_id", sa.String(length=64), nullable=False, index=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint(
            "gate IN ('critic', 'challenger', 'auditor', 'success_auditor')",
            name="ck_four_gate_verdicts_gate",
        ),
        sa.CheckConstraint(
            "verdict IN ('pass', 'fail', 'conditional')",
            name="ck_four_gate_verdicts_verdict",
        ),
    )

    op.create_table(
        "meta_skill_proposals",
        sa.Column("id", sa.String(length=64), primary_key=True),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("description", sa.Text(), nullable=False, server_default=""),
        sa.Column("status", sa.String(length=20), nullable=False, server_default="pending"),
        sa.Column("proposed_by", sa.String(length=120), nullable=False),
        sa.Column("approved_by", sa.String(length=120), nullable=True),
        sa.Column("approved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("project_id", sa.String(length=64), nullable=False, index=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint(
            "status IN ('pending', 'approved', 'rejected')",
            name="ck_meta_skill_proposals_status",
        ),
    )


def downgrade() -> None:
    op.drop_table("meta_skill_proposals")
    op.drop_table("four_gate_verdicts")
    op.drop_table("self_audit_reports")
    op.drop_table("self_coding_tools")
