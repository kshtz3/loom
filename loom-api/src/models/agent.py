"""Agents and editable agent role definitions."""
from datetime import datetime

from sqlalchemy import JSON, Boolean, CheckConstraint, DateTime, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from lib.db import Base
from lib.timeutil import utcnow

ROLE_RISK_CEILINGS = ("low", "medium", "high")
DEFAULT_AGENT_RUNTIME = "loom_agent"
DEPRECATED_AGENT_RUNTIMES = ("ide_panel",)
AGENT_RUNTIMES = ("loom_agent", "cline_cli", "ide_panel")


class AgentRole(Base):
    """Editable default and custom agent roles with tool-group and risk-ceiling bounds."""

    __tablename__ = "agent_roles"
    __table_args__ = (
        UniqueConstraint("scope_key", "name", name="uq_agent_roles_scope_name"),
        CheckConstraint("risk_ceiling IN ('low', 'medium', 'high')", name="ck_agent_roles_risk_ceiling"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    project_id: Mapped[str | None] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), nullable=True, index=True)
    scope_key: Mapped[str] = mapped_column(String(64), default="", server_default="")
    name: Mapped[str] = mapped_column(String(80))
    description: Mapped[str] = mapped_column(Text, default="")
    allowed_tool_groups: Mapped[list] = mapped_column(JSON, default=list)
    default_model_preset: Mapped[str] = mapped_column(String(120), default="", server_default="")
    risk_ceiling: Mapped[str] = mapped_column(String(16), default="medium", server_default="medium")
    is_default: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class Agent(Base):
    """Registered IDE, CLI, and sandboxed agents including sub-agents."""

    __tablename__ = "agents"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    display_name: Mapped[str] = mapped_column(String(120))
    runtime: Mapped[str] = mapped_column(String(20), default=DEFAULT_AGENT_RUNTIME, index=True)
    ide: Mapped[str] = mapped_column(String(40), default="")
    model: Mapped[str] = mapped_column(String(120), default="")
    capabilities: Mapped[list] = mapped_column(JSON, default=list)
    home_project_id: Mapped[str | None] = mapped_column(
        ForeignKey("projects.id", ondelete="SET NULL"), nullable=True)
    project_id: Mapped[str | None] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), nullable=True, index=True)
    parent_agent_id: Mapped[str | None] = mapped_column(
        ForeignKey("agents.id", ondelete="SET NULL"), nullable=True, index=True)
    role_id: Mapped[str | None] = mapped_column(
        ForeignKey("agent_roles.id", ondelete="SET NULL"), nullable=True, index=True)
    status: Mapped[str] = mapped_column(String(24), default="idle", server_default="idle")
    credential_pool_id: Mapped[str | None] = mapped_column(
        ForeignKey("credential_pools.id", ondelete="SET NULL"), nullable=True, index=True)
    model_preset: Mapped[str] = mapped_column(String(120), default="", server_default="")
    skills: Mapped[list] = mapped_column(JSON, default=list, server_default="[]")
    budget_cents: Mapped[int | None] = mapped_column(Integer, nullable=True)
    max_children: Mapped[int | None] = mapped_column(Integer, nullable=True)
    retired_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    max_concurrency: Mapped[int] = mapped_column(Integer, default=1)
    accepting_work: Mapped[bool] = mapped_column(Boolean, default=True)
    state: Mapped[str] = mapped_column(String(20), default="offline")
    state_reason: Mapped[str] = mapped_column(String(240), default="")
    last_heartbeat: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_activity: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow,
                                                        nullable=True)
