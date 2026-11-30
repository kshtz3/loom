"""IDE models: persistent terminal sessions and screenshot intelligence records."""
from datetime import datetime

from sqlalchemy import JSON, CheckConstraint, DateTime, Float, ForeignKey, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from lib.db import Base
from lib.timeutil import utcnow

TERMINAL_STATUSES = ("active", "disconnected", "closed")


class TerminalSession(Base):
    """Persistent terminal session bound to a project container and working directory."""

    __tablename__ = "terminal_sessions"
    __table_args__ = (
        CheckConstraint(
            "status IN ('" + "', '".join(TERMINAL_STATUSES) + "')",
            name="ck_terminal_sessions_status",
        ),
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    container_id: Mapped[str] = mapped_column(String(128))
    cwd: Mapped[str] = mapped_column(String(500), default="", server_default="")
    status: Mapped[str] = mapped_column(String(24), default="active", server_default="active")
    command_history: Mapped[list] = mapped_column(JSON, default=list)
    buffer: Mapped[str] = mapped_column(Text, default="", server_default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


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
