"""IDE models: desktop sessions, workspace tabs, terminal sessions, terminal audit logs, and screenshots."""
from datetime import datetime

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    false as sa_false,
)
from sqlalchemy.orm import Mapped, mapped_column

from lib.db import Base
from lib.timeutil import utcnow

_BIGINT = BigInteger().with_variant(Integer, "sqlite")
IDE_SESSION_STATUSES = ("active", "disconnected", "closed")
TERMINAL_STATUSES = ("active", "disconnected", "closed")
TERMINAL_AUDIT_OUTCOMES = ("success", "denied", "failure")


class IdeSession(Base):
    """Persistent desktop or browser IDE workbench session scoped to a project."""

    __tablename__ = "ide_sessions"
    __table_args__ = (
        CheckConstraint(
            "status IN ('" + "', '".join(IDE_SESSION_STATUSES) + "')",
            name="ck_ide_sessions_status",
        ),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    project_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("projects.id", ondelete="CASCADE"), index=True
    )
    user_id: Mapped[str | None] = mapped_column(
        String(64), ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True
    )
    worktree_id: Mapped[str | None] = mapped_column(
        String(32), ForeignKey("worktrees.id", ondelete="SET NULL"), nullable=True, index=True
    )
    mission_id: Mapped[str | None] = mapped_column(
        String(32), ForeignKey("missions.id", ondelete="SET NULL"), nullable=True, index=True
    )
    client_kind: Mapped[str] = mapped_column(String(24), default="desktop", server_default="desktop")
    host_os: Mapped[str] = mapped_column(String(32), default="", server_default="")
    workspace_root: Mapped[str] = mapped_column(String(500), default="", server_default="")
    active_view: Mapped[str] = mapped_column(String(64), default="workbench", server_default="workbench")
    active_tab_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    layout_json: Mapped[dict] = mapped_column(JSON, default=dict, server_default="{}")
    status: Mapped[str] = mapped_column(String(24), default="active", server_default="active", index=True)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class WorkspaceTab(Base):
    """Persistent open editor, diff, terminal, or view tab inside an IDE session."""

    __tablename__ = "workspace_tabs"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    ide_session_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("ide_sessions.id", ondelete="CASCADE"), index=True
    )
    project_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("projects.id", ondelete="CASCADE"), index=True
    )
    worktree_id: Mapped[str | None] = mapped_column(
        String(32), ForeignKey("worktrees.id", ondelete="SET NULL"), nullable=True, index=True
    )
    tab_kind: Mapped[str] = mapped_column(String(24), default="editor", server_default="editor")
    title: Mapped[str] = mapped_column(String(240), default="", server_default="")
    file_path: Mapped[str] = mapped_column(String(500), default="", server_default="")
    view_id: Mapped[str] = mapped_column(String(64), default="", server_default="")
    position: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    pinned: Mapped[bool] = mapped_column(Boolean, default=False, server_default=sa_false())
    dirty: Mapped[bool] = mapped_column(Boolean, default=False, server_default=sa_false())
    state_json: Mapped[dict] = mapped_column(JSON, default=dict, server_default="{}")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class TerminalSession(Base):
    """Persistent terminal session bound to a project container or desktop PTY host."""

    __tablename__ = "terminal_sessions"
    __table_args__ = (
        CheckConstraint(
            "status IN ('" + "', '".join(TERMINAL_STATUSES) + "')",
            name="ck_terminal_sessions_status",
        ),
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    ide_session_id: Mapped[str | None] = mapped_column(
        String(64), ForeignKey("ide_sessions.id", ondelete="SET NULL"), nullable=True, index=True
    )
    user_id: Mapped[str | None] = mapped_column(
        String(64), ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True
    )
    agent_id: Mapped[str | None] = mapped_column(
        String(64), ForeignKey("agents.id", ondelete="SET NULL"), nullable=True, index=True
    )
    task_id: Mapped[str | None] = mapped_column(
        String(32), ForeignKey("tasks.id", ondelete="SET NULL"), nullable=True, index=True
    )
    container_id: Mapped[str] = mapped_column(String(128))
    host_kind: Mapped[str] = mapped_column(String(24), default="container", server_default="container")
    elevation_approved_by: Mapped[str | None] = mapped_column(String(120), nullable=True)
    cwd: Mapped[str] = mapped_column(String(500), default="", server_default="")
    status: Mapped[str] = mapped_column(String(24), default="active", server_default="active")
    command_history: Mapped[list] = mapped_column(JSON, default=list)
    buffer: Mapped[str] = mapped_column(Text, default="", server_default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class TerminalAuditLog(Base):
    """Append-only audit trail for container, local PTY, and elevated host terminal actions."""

    __tablename__ = "terminal_audit_logs"
    __table_args__ = (
        CheckConstraint(
            "outcome IN ('" + "', '".join(TERMINAL_AUDIT_OUTCOMES) + "')",
            name="ck_terminal_audit_logs_outcome",
        ),
    )

    id: Mapped[int] = mapped_column(_BIGINT, primary_key=True, autoincrement=True)
    project_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    terminal_session_id: Mapped[str | None] = mapped_column(String(32), nullable=True, index=True)
    ide_session_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    user_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    agent_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    host_kind: Mapped[str] = mapped_column(String(24), default="container", server_default="container")
    action: Mapped[str] = mapped_column(String(80), index=True)
    command: Mapped[str] = mapped_column(Text, default="", server_default="")
    cwd: Mapped[str] = mapped_column(String(500), default="", server_default="")
    exit_code: Mapped[int | None] = mapped_column(Integer, nullable=True)
    elevated: Mapped[bool] = mapped_column(Boolean, default=False, server_default=sa_false())
    approved_by: Mapped[str | None] = mapped_column(String(120), nullable=True)
    outcome: Mapped[str] = mapped_column(String(20), default="success", server_default="success")
    metadata_json: Mapped[dict] = mapped_column(JSON, default=dict, server_default="{}")
    request_id: Mapped[str] = mapped_column(String(64), default="", server_default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)


class Screenshot(Base):
    """Project screenshot asset with optional task link, annotations, vision analysis and diff ratio."""

    __tablename__ = "screenshots"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    task_id: Mapped[str | None] = mapped_column(
        ForeignKey("tasks.id", ondelete="SET NULL"), nullable=True, index=True
    )
    attempt_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    source: Mapped[str] = mapped_column(String(64), default="manual", server_default="manual")
    storage_ref: Mapped[str] = mapped_column(String(500))
    annotations: Mapped[list] = mapped_column(JSON, default=list)
    analysis: Mapped[str] = mapped_column(Text, default="", server_default="")
    diff_ratio: Mapped[float | None] = mapped_column(Float, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
