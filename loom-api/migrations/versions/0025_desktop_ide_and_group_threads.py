"""Desktop IDE sessions, workspace tabs, terminal audit logs, and agent group threads.

Revision ID: 0025
Revises: 0024
"""
import sqlalchemy as sa
from alembic import op

revision = "0025"
down_revision = "0024"
branch_labels = None
depends_on = None

AUDIT_ROLE = "loom_audit_writer"


def _is_postgres() -> bool:
    return op.get_bind().dialect.name == "postgresql"


def _create_ide_sessions() -> None:
    op.create_table(
        "ide_sessions",
        sa.Column("id", sa.String(length=64), nullable=False),
        sa.Column("project_id", sa.String(length=64), nullable=False),
        sa.Column("user_id", sa.String(length=64), nullable=True),
        sa.Column("worktree_id", sa.String(length=32), nullable=True),
        sa.Column("mission_id", sa.String(length=32), nullable=True),
        sa.Column("client_kind", sa.String(length=24), nullable=False, server_default="desktop"),
        sa.Column("host_os", sa.String(length=32), nullable=False, server_default=""),
        sa.Column("workspace_root", sa.String(length=500), nullable=False, server_default=""),
        sa.Column("active_view", sa.String(length=64), nullable=False, server_default="workbench"),
        sa.Column("active_tab_id", sa.String(length=64), nullable=True),
        sa.Column("layout_json", sa.JSON(), nullable=False, server_default="{}"),
        sa.Column("status", sa.String(length=24), nullable=False, server_default="active"),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("closed_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["worktree_id"], ["worktrees.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["mission_id"], ["missions.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.CheckConstraint("status IN ('active', 'disconnected', 'closed')", name="ck_ide_sessions_status"),
    )
    for col in ("project_id", "user_id", "worktree_id", "mission_id", "status"):
        op.create_index(f"ix_ide_sessions_{col}", "ide_sessions", [col], unique=False)


def _create_workspace_tabs() -> None:
    op.create_table(
        "workspace_tabs",
        sa.Column("id", sa.String(length=64), nullable=False),
        sa.Column("ide_session_id", sa.String(length=64), nullable=False),
        sa.Column("project_id", sa.String(length=64), nullable=False),
        sa.Column("worktree_id", sa.String(length=32), nullable=True),
        sa.Column("tab_kind", sa.String(length=24), nullable=False, server_default="editor"),
        sa.Column("title", sa.String(length=240), nullable=False, server_default=""),
        sa.Column("file_path", sa.String(length=500), nullable=False, server_default=""),
        sa.Column("view_id", sa.String(length=64), nullable=False, server_default=""),
        sa.Column("position", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("pinned", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("dirty", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("state_json", sa.JSON(), nullable=False, server_default="{}"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["ide_session_id"], ["ide_sessions.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["worktree_id"], ["worktrees.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    for col in ("ide_session_id", "project_id", "worktree_id"):
        op.create_index(f"ix_workspace_tabs_{col}", "workspace_tabs", [col], unique=False)


def _extend_terminal_sessions() -> None:
    with op.batch_alter_table("terminal_sessions") as batch_op:
        batch_op.add_column(sa.Column("ide_session_id", sa.String(length=64), nullable=True))
        batch_op.add_column(sa.Column("user_id", sa.String(length=64), nullable=True))
        batch_op.add_column(sa.Column("agent_id", sa.String(length=64), nullable=True))
        batch_op.add_column(sa.Column("task_id", sa.String(length=32), nullable=True))
        batch_op.add_column(
            sa.Column("host_kind", sa.String(length=24), nullable=False, server_default="container")
        )
        batch_op.add_column(sa.Column("elevation_approved_by", sa.String(length=120), nullable=True))
        batch_op.create_foreign_key(
            "fk_terminal_sessions_ide_session_id",
            "ide_sessions",
            ["ide_session_id"],
            ["id"],
            ondelete="SET NULL",
        )
        batch_op.create_foreign_key(
            "fk_terminal_sessions_user_id", "users", ["user_id"], ["id"], ondelete="SET NULL"
        )
        batch_op.create_foreign_key(
            "fk_terminal_sessions_agent_id", "agents", ["agent_id"], ["id"], ondelete="SET NULL"
        )
        batch_op.create_foreign_key(
            "fk_terminal_sessions_task_id", "tasks", ["task_id"], ["id"], ondelete="SET NULL"
        )
        for col in ("ide_session_id", "user_id", "agent_id", "task_id"):
            batch_op.create_index(f"ix_terminal_sessions_{col}", [col], unique=False)


def _revert_terminal_sessions() -> None:
    with op.batch_alter_table("terminal_sessions") as batch_op:
        for col in ("task_id", "agent_id", "user_id", "ide_session_id"):
            batch_op.drop_index(f"ix_terminal_sessions_{col}")
        batch_op.drop_constraint("fk_terminal_sessions_task_id", type_="foreignkey")
        batch_op.drop_constraint("fk_terminal_sessions_agent_id", type_="foreignkey")
        batch_op.drop_constraint("fk_terminal_sessions_user_id", type_="foreignkey")
        batch_op.drop_constraint("fk_terminal_sessions_ide_session_id", type_="foreignkey")
        for col in ("elevation_approved_by", "host_kind", "task_id", "agent_id", "user_id", "ide_session_id"):
            batch_op.drop_column(col)


def _create_terminal_audit_logs() -> None:
    op.create_table(
        "terminal_audit_logs",
        sa.Column(
            "id",
            sa.BigInteger().with_variant(sa.Integer(), "sqlite"),
            autoincrement=True,
            nullable=False,
        ),
        sa.Column("project_id", sa.String(length=64), nullable=True),
        sa.Column("terminal_session_id", sa.String(length=32), nullable=True),
        sa.Column("ide_session_id", sa.String(length=64), nullable=True),
        sa.Column("user_id", sa.String(length=64), nullable=True),
        sa.Column("agent_id", sa.String(length=64), nullable=True),
        sa.Column("host_kind", sa.String(length=24), nullable=False, server_default="container"),
        sa.Column("action", sa.String(length=80), nullable=False),
        sa.Column("command", sa.Text(), nullable=False, server_default=""),
        sa.Column("cwd", sa.String(length=500), nullable=False, server_default=""),
        sa.Column("exit_code", sa.Integer(), nullable=True),
        sa.Column("elevated", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("approved_by", sa.String(length=120), nullable=True),
        sa.Column("outcome", sa.String(length=20), nullable=False, server_default="success"),
        sa.Column("metadata_json", sa.JSON(), nullable=False, server_default="{}"),
        sa.Column("request_id", sa.String(length=64), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.CheckConstraint(
            "outcome IN ('success', 'denied', 'failure')", name="ck_terminal_audit_logs_outcome"
        ),
    )
    for col in (
        "project_id",
        "terminal_session_id",
        "ide_session_id",
        "user_id",
        "agent_id",
        "action",
        "created_at",
    ):
        op.create_index(f"ix_terminal_audit_logs_{col}", "terminal_audit_logs", [col], unique=False)


def _restrict_terminal_audit_logs() -> None:
    if not _is_postgres():
        return
    op.execute(
        f"DO $$ BEGIN IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = '{AUDIT_ROLE}') "
        f"THEN CREATE ROLE {AUDIT_ROLE} NOLOGIN; END IF; END $$"
    )
    op.execute(f"GRANT SELECT, INSERT ON terminal_audit_logs TO {AUDIT_ROLE}")
    op.execute(f"GRANT USAGE ON SEQUENCE terminal_audit_logs_id_seq TO {AUDIT_ROLE}")
    op.execute("REVOKE UPDATE, DELETE, TRUNCATE ON terminal_audit_logs FROM PUBLIC")
    op.execute(
        "CREATE OR REPLACE FUNCTION terminal_audit_logs_reject_change() RETURNS trigger LANGUAGE plpgsql AS "
        "$$ BEGIN RAISE EXCEPTION 'terminal_audit_logs is append-only'; END $$"
    )
    op.execute(
        "CREATE TRIGGER terminal_audit_logs_append_only "
        "BEFORE UPDATE OR DELETE OR TRUNCATE ON terminal_audit_logs "
        "FOR EACH STATEMENT EXECUTE FUNCTION terminal_audit_logs_reject_change()"
    )


def _release_terminal_audit_logs() -> None:
    if not _is_postgres():
        return
    op.execute("DROP TRIGGER IF EXISTS terminal_audit_logs_append_only ON terminal_audit_logs")
    op.execute("DROP FUNCTION IF EXISTS terminal_audit_logs_reject_change()")


def _create_agent_group_threads() -> None:
    op.create_table(
        "agent_group_threads",
        sa.Column("id", sa.String(length=64), nullable=False),
        sa.Column("project_id", sa.String(length=64), nullable=False),
        sa.Column("mission_id", sa.String(length=32), nullable=True),
        sa.Column("run_id", sa.String(length=32), nullable=True),
        sa.Column("task_id", sa.String(length=32), nullable=True),
        sa.Column("title", sa.String(length=240), nullable=False, server_default=""),
        sa.Column("topic", sa.String(length=120), nullable=False, server_default="general"),
        sa.Column("status", sa.String(length=24), nullable=False, server_default="open"),
        sa.Column("participants_json", sa.JSON(), nullable=False, server_default="[]"),
        sa.Column("created_by", sa.String(length=120), nullable=False, server_default="operator"),
        sa.Column("next_seq", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["mission_id"], ["missions.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["run_id"], ["mission_runs.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["task_id"], ["tasks.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.CheckConstraint("status IN ('open', 'resolved', 'archived')", name="ck_agent_group_threads_status"),
        sa.CheckConstraint("next_seq >= 1", name="ck_agent_group_threads_next_seq"),
    )
    for col in ("project_id", "mission_id", "run_id", "task_id", "topic", "status", "created_at"):
        op.create_index(f"ix_agent_group_threads_{col}", "agent_group_threads", [col], unique=False)


def _create_agent_thread_messages() -> None:
    op.create_table(
        "agent_thread_messages",
        sa.Column("id", sa.String(length=64), nullable=False),
        sa.Column("thread_id", sa.String(length=64), nullable=False),
        sa.Column("project_id", sa.String(length=64), nullable=False),
        sa.Column("seq", sa.Integer(), nullable=False),
        sa.Column("sender_kind", sa.String(length=24), nullable=False, server_default="agent"),
        sa.Column("sender_agent_id", sa.String(length=64), nullable=True),
        sa.Column("sender_user_id", sa.String(length=64), nullable=True),
        sa.Column("sender_label", sa.String(length=120), nullable=False, server_default=""),
        sa.Column("message_type", sa.String(length=32), nullable=False, server_default="discussion"),
        sa.Column("mentions_json", sa.JSON(), nullable=False, server_default="[]"),
        sa.Column("content", sa.Text(), nullable=False, server_default=""),
        sa.Column("metadata_json", sa.JSON(), nullable=False, server_default="{}"),
        sa.Column("parent_message_id", sa.String(length=64), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["thread_id"], ["agent_group_threads.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["sender_agent_id"], ["agents.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["sender_user_id"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["parent_message_id"], ["agent_thread_messages.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("thread_id", "seq", name="uq_agent_thread_messages_thread_seq"),
        sa.CheckConstraint("seq >= 1", name="ck_agent_thread_messages_seq"),
        sa.CheckConstraint(
            "sender_kind IN ('agent', 'user', 'system', 'orchestrator')",
            name="ck_agent_thread_messages_sender_kind",
        ),
    )
    for col in (
        "thread_id",
        "project_id",
        "sender_kind",
        "sender_agent_id",
        "sender_user_id",
        "message_type",
        "parent_message_id",
        "created_at",
    ):
        op.create_index(f"ix_agent_thread_messages_{col}", "agent_thread_messages", [col], unique=False)


def upgrade() -> None:
    """Create desktop IDE tables, extend terminal_sessions, and add group thread tables."""
    _create_ide_sessions()
    _create_workspace_tabs()
    _extend_terminal_sessions()
    _create_terminal_audit_logs()
    _restrict_terminal_audit_logs()
    _create_agent_group_threads()
    _create_agent_thread_messages()
    op.create_index("ix_agents_runtime", "agents", ["runtime"], unique=False)


def downgrade() -> None:
    """Revert Wave 25 desktop IDE, terminal audit, and group thread schema changes."""
    op.drop_index("ix_agents_runtime", table_name="agents")
    for col in (
        "created_at",
        "parent_message_id",
        "message_type",
        "sender_user_id",
        "sender_agent_id",
        "sender_kind",
        "project_id",
        "thread_id",
    ):
        op.drop_index(f"ix_agent_thread_messages_{col}", table_name="agent_thread_messages")
    op.drop_table("agent_thread_messages")
    for col in ("created_at", "status", "topic", "task_id", "run_id", "mission_id", "project_id"):
        op.drop_index(f"ix_agent_group_threads_{col}", table_name="agent_group_threads")
    op.drop_table("agent_group_threads")
    _release_terminal_audit_logs()
    for col in (
        "created_at",
        "action",
        "agent_id",
        "user_id",
        "ide_session_id",
        "terminal_session_id",
        "project_id",
    ):
        op.drop_index(f"ix_terminal_audit_logs_{col}", table_name="terminal_audit_logs")
    op.drop_table("terminal_audit_logs")
    _revert_terminal_sessions()
    for col in ("worktree_id", "project_id", "ide_session_id"):
        op.drop_index(f"ix_workspace_tabs_{col}", table_name="workspace_tabs")
    op.drop_table("workspace_tabs")
    for col in ("status", "mission_id", "worktree_id", "user_id", "project_id"):
        op.drop_index(f"ix_ide_sessions_{col}", table_name="ide_sessions")
    op.drop_table("ide_sessions")
