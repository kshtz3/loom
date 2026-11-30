"""Per-task Worktree records (BR-SBX-001.1). One row per task; the row is reused when a task is retried."""
from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from lib.db import Base
from lib.timeutil import utcnow

WORKTREE_STATUSES = ("active", "conflicted", "removed")


class Worktree(Base):
    __tablename__ = "worktrees"
    __table_args__ = (
        UniqueConstraint("task_id", name="uq_worktrees_task"),
        CheckConstraint("status IN ('" + "', '".join(WORKTREE_STATUSES) + "')", name="ck_worktrees_status"),
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    task_id: Mapped[str] = mapped_column(ForeignKey("tasks.id", ondelete="CASCADE"))
    agent_id: Mapped[str | None] = mapped_column(ForeignKey("agents.id", ondelete="SET NULL"), nullable=True)
    branch: Mapped[str] = mapped_column(String(120))
    path: Mapped[str] = mapped_column(String(500))
    base_commit: Mapped[str] = mapped_column(String(64))
    head_commit: Mapped[str] = mapped_column(String(64), default="", server_default="")
    status: Mapped[str] = mapped_column(String(16), default="active", server_default="active")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    removed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
