"""Projects and their authorized agents."""
from datetime import datetime

from sqlalchemy import false as sa_false
from sqlalchemy import JSON, Boolean, DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from lib.db import Base
from lib.timeutil import utcnow


class Project(Base):
    __tablename__ = "projects"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    name: Mapped[str] = mapped_column(String(160))
    description: Mapped[str] = mapped_column(Text, default="")
    root_path: Mapped[str] = mapped_column(String(500))
    mount_path: Mapped[str] = mapped_column(String(500), default="")
    status: Mapped[str] = mapped_column(String(20), default="active")
    repo_url: Mapped[str] = mapped_column(String(500), default="")
    autonomy_mode: Mapped[str] = mapped_column(String(20), default="supervised")
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    autonomous: Mapped[bool] = mapped_column(Boolean, default=False)
    separation_of_duties: Mapped[bool] = mapped_column(Boolean, default=False, server_default=sa_false())
    max_task_attempts: Mapped[int | None] = mapped_column(Integer, nullable=True)
    quality_rules: Mapped[list] = mapped_column(JSON, default=list)
    context_files: Mapped[list] = mapped_column(JSON, default=list)
    worktree_root: Mapped[str] = mapped_column(String(500), default="", server_default="")
    network_name: Mapped[str] = mapped_column(String(120), default="", server_default="")
    knowledge_partition: Mapped[str] = mapped_column(String(120), default="", server_default="")
    env_vars: Mapped[dict] = mapped_column(JSON, default=dict, server_default="{}")
    board: Mapped[dict] = mapped_column(JSON, default=dict, server_default="{}")
    budget_cents: Mapped[int | None] = mapped_column(Integer, nullable=True)
    budget_spent_cents: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    daily_spend_cap_cents: Mapped[int | None] = mapped_column(Integer, nullable=True)
    git_credential_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    clone_status: Mapped[str] = mapped_column(String(20), default="none", server_default="none")
    clone_error: Mapped[str] = mapped_column(String(500), default="", server_default="")
    cloned_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class ProjectAgent(Base):
    __tablename__ = "project_agents"

    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), primary_key=True)
    agent_id: Mapped[str] = mapped_column(ForeignKey("agents.id", ondelete="CASCADE"), primary_key=True)
