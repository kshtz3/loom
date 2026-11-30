"""Agent roles, agent hierarchy fields, mission autonomy/budget, plan versions, and agent messages.

Revision ID: 0015
Revises: 0014
"""
import sqlalchemy as sa
from alembic import op

revision = "0015"
down_revision = "0014"
branch_labels = None
depends_on = None


def _create_agent_roles() -> None:
    op.create_table(
        "agent_roles",
        sa.Column("id", sa.String(length=64), nullable=False),
        sa.Column("project_id", sa.String(length=64), nullable=True),
        sa.Column("scope_key", sa.String(length=64), nullable=False, server_default=""),
        sa.Column("name", sa.String(length=80), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("allowed_tool_groups", sa.JSON(), nullable=False),
        sa.Column("default_model_preset", sa.String(length=120), nullable=False, server_default=""),
        sa.Column("risk_ceiling", sa.String(length=16), nullable=False, server_default="medium"),
        sa.Column("is_default", sa.Boolean(), nullable=False, server_default="0"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("scope_key", "name", name="uq_agent_roles_scope_name"),
        sa.CheckConstraint("risk_ceiling IN ('low', 'medium', 'high')", name="ck_agent_roles_risk_ceiling"),
    )
    op.create_index("ix_agent_roles_project_id", "agent_roles", ["project_id"])


def _alter_agents() -> None:
    with op.batch_alter_table("agents") as batch_op:
        batch_op.add_column(sa.Column("project_id", sa.String(length=64), nullable=True))
        batch_op.add_column(sa.Column("parent_agent_id", sa.String(length=64), nullable=True))
        batch_op.add_column(sa.Column("role_id", sa.String(length=64), nullable=True))
        batch_op.add_column(sa.Column("status", sa.String(length=24), nullable=False, server_default="idle"))
        batch_op.add_column(sa.Column("credential_pool_id", sa.String(length=64), nullable=True))
        batch_op.add_column(sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True))
        batch_op.create_foreign_key("fk_agents_project_id", "projects", ["project_id"], ["id"], ondelete="CASCADE")
        batch_op.create_foreign_key(
            "fk_agents_parent_agent_id", "agents", ["parent_agent_id"], ["id"], ondelete="SET NULL"
        )
        batch_op.create_foreign_key("fk_agents_role_id", "agent_roles", ["role_id"], ["id"], ondelete="SET NULL")
        batch_op.create_foreign_key(
            "fk_agents_credential_pool_id", "credential_pools", ["credential_pool_id"], ["id"], ondelete="SET NULL"
        )
        batch_op.create_index("ix_agents_project_id", ["project_id"])
        batch_op.create_index("ix_agents_parent_agent_id", ["parent_agent_id"])
        batch_op.create_index("ix_agents_role_id", ["role_id"])
        batch_op.create_index("ix_agents_credential_pool_id", ["credential_pool_id"])


def _create_plan_versions() -> None:
    op.create_table(
        "plan_versions",
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column("mission_id", sa.String(length=32), nullable=False),
        sa.Column("project_id", sa.String(length=64), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("model", sa.String(length=120), nullable=False),
        sa.Column("inputs_summary", sa.Text(), nullable=False),
        sa.Column("plan_json", sa.JSON(), nullable=False),
        sa.Column("rationale", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["mission_id"], ["missions.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("mission_id", "version", name="uq_plan_versions_mission_version"),
        sa.CheckConstraint("version >= 1", name="ck_plan_versions_version"),
    )
    op.create_index("ix_plan_versions_mission_id", "plan_versions", ["mission_id"])
    op.create_index("ix_plan_versions_project_id", "plan_versions", ["project_id"])


def _create_agent_messages() -> None:
    op.create_table(
        "agent_messages",
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column("project_id", sa.String(length=64), nullable=False),
        sa.Column("task_id", sa.String(length=32), nullable=True),
        sa.Column("mission_id", sa.String(length=32), nullable=True),
        sa.Column("sender_agent_id", sa.String(length=64), nullable=False),
        sa.Column("recipient_agent_id", sa.String(length=64), nullable=True),
        sa.Column("message_type", sa.String(length=32), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("acked_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["task_id"], ["tasks.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["mission_id"], ["missions.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["sender_agent_id"], ["agents.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["recipient_agent_id"], ["agents.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    for col in (
        "project_id", "task_id", "mission_id", "sender_agent_id",
        "recipient_agent_id", "message_type", "status", "created_at",
    ):
        op.create_index(f"ix_agent_messages_{col}", "agent_messages", [col])


def upgrade() -> None:
    _create_agent_roles()
    _alter_agents()
    op.add_column("missions", sa.Column("autonomy_mode", sa.String(length=20), nullable=False,
                                        server_default="supervised"))
    op.add_column("missions", sa.Column("budget_limit_usd", sa.Float(), nullable=True))
    op.add_column("missions", sa.Column("created_by", sa.String(length=120), nullable=False,
                                        server_default="operator"))
    _create_plan_versions()
    _create_agent_messages()


def downgrade() -> None:
    for col in (
        "created_at", "status", "message_type", "recipient_agent_id",
        "sender_agent_id", "mission_id", "task_id", "project_id",
    ):
        op.drop_index(f"ix_agent_messages_{col}", table_name="agent_messages")
    op.drop_table("agent_messages")
    op.drop_index("ix_plan_versions_project_id", table_name="plan_versions")
    op.drop_index("ix_plan_versions_mission_id", table_name="plan_versions")
    op.drop_table("plan_versions")
    op.drop_column("missions", "created_by")
    op.drop_column("missions", "budget_limit_usd")
    op.drop_column("missions", "autonomy_mode")
    with op.batch_alter_table("agents") as batch_op:
        batch_op.drop_index("ix_agents_credential_pool_id")
        batch_op.drop_index("ix_agents_role_id")
        batch_op.drop_index("ix_agents_parent_agent_id")
        batch_op.drop_index("ix_agents_project_id")
        batch_op.drop_constraint("fk_agents_credential_pool_id", type_="foreignkey")
        batch_op.drop_constraint("fk_agents_role_id", type_="foreignkey")
        batch_op.drop_constraint("fk_agents_parent_agent_id", type_="foreignkey")
        batch_op.drop_constraint("fk_agents_project_id", type_="foreignkey")
        batch_op.drop_column("updated_at")
        batch_op.drop_column("credential_pool_id")
        batch_op.drop_column("status")
        batch_op.drop_column("role_id")
        batch_op.drop_column("parent_agent_id")
        batch_op.drop_column("project_id")
    op.drop_index("ix_agent_roles_project_id", table_name="agent_roles")
    op.drop_table("agent_roles")
