"""Execution_Profile and versioned workspace configuration tables (BR-WS-001)."""
from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, Float, ForeignKey, Integer, JSON, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from lib.db import Base
from lib.timeutil import utcnow

GLOBAL_SCOPE = ""
WORKSPACE_VERSIONS_RETAINED = 10


class ExecutionProfile(Base):
    """A named container environment. `project_id` is empty for the shipped, editable defaults."""

    __tablename__ = "execution_profiles"
    __table_args__ = (
        UniqueConstraint("scope_key", "name", name="uq_execution_profiles_scope_name"),
        CheckConstraint("cpu_limit > 0", name="ck_execution_profiles_cpu"),
        CheckConstraint("memory_limit_mb > 0 AND disk_limit_mb > 0", name="ck_execution_profiles_limits"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    project_id: Mapped[str | None] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), nullable=True, index=True)
    scope_key: Mapped[str] = mapped_column(String(64), default=GLOBAL_SCOPE)
    name: Mapped[str] = mapped_column(String(120))
    description: Mapped[str] = mapped_column(String(500), default="", server_default="")
    image: Mapped[str] = mapped_column(String(300))
    cpu_limit: Mapped[float] = mapped_column(Float)
    memory_limit_mb: Mapped[int] = mapped_column(Integer)
    disk_limit_mb: Mapped[int] = mapped_column(Integer)
    egress_policy_json: Mapped[dict] = mapped_column(JSON, default=dict)
    env_json: Mapped[dict] = mapped_column(JSON, default=dict)
    tools_json: Mapped[list] = mapped_column(JSON, default=list)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class WorkspaceConfig(Base):
    """One saved version of a project's workspace configuration. Append-only; the latest 10 are kept."""

    __tablename__ = "workspace_configs"
    __table_args__ = (
        UniqueConstraint("project_id", "version", name="uq_workspace_configs_project_version"),
        CheckConstraint("version >= 1", name="ck_workspace_configs_version"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    version: Mapped[int] = mapped_column(Integer)
    profile_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    execution_profile_json: Mapped[dict] = mapped_column(JSON)
    docker_host: Mapped[str | None] = mapped_column(String(300), nullable=True)
    created_by: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
