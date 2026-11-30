"""Registry and coordination tables: claims, attempts, evidence, checkpoints, kill switch, approvals, risk classes."""
from datetime import datetime

from sqlalchemy import (BigInteger, Boolean, DateTime, ForeignKey, Index, Integer, JSON, String, Text)
from sqlalchemy.orm import Mapped, mapped_column

from lib.db import Base
from lib.timeutil import utcnow


class Claim(Base):
    """Audit mirror of a Valkey lease. The lease is authoritative for liveness, this row for history."""

    __tablename__ = "claims"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    task_id: Mapped[str] = mapped_column(ForeignKey("tasks.id", ondelete="CASCADE"), index=True)
    agent_id: Mapped[str] = mapped_column(ForeignKey("agents.id", ondelete="CASCADE"), index=True)
    lease_token: Mapped[str] = mapped_column(String(64))
    acquired_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class Attempt(Base):
    """One execution try. Platform and tooling failures set retry_counted to false."""

    __tablename__ = "attempts"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    task_id: Mapped[str] = mapped_column(ForeignKey("tasks.id", ondelete="CASCADE"), index=True)
    agent_id: Mapped[str | None] = mapped_column(ForeignKey("agents.id", ondelete="SET NULL"), nullable=True)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    outcome: Mapped[str] = mapped_column(String(24), default="")
    retry_counted: Mapped[bool] = mapped_column(Boolean, default=True)


class Evidence(Base):
    __tablename__ = "evidence"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    task_id: Mapped[str] = mapped_column(ForeignKey("tasks.id", ondelete="CASCADE"), index=True)
    attempt_id: Mapped[str | None] = mapped_column(ForeignKey("attempts.id", ondelete="SET NULL"), nullable=True)
    acceptance_criterion_id: Mapped[str] = mapped_column(String(64))
    checksum: Mapped[str] = mapped_column(String(128))
    evidence_type: Mapped[str] = mapped_column(String(40))
    storage_ref: Mapped[str] = mapped_column(String(500), default="")
    creator: Mapped[str] = mapped_column(String(120))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class WorkflowCheckpoint(Base):
    __tablename__ = "workflow_checkpoints"
    __table_args__ = (
        Index("ix_workflow_checkpoints_workflow", "workflow_type", "workflow_key"),
        Index("uq_workflow_checkpoints_step", "workflow_type", "workflow_key", "step_key", unique=True),
    )

    id: Mapped[int] = mapped_column(BigInteger().with_variant(Integer, "sqlite"), primary_key=True, autoincrement=True)
    workflow_type: Mapped[str] = mapped_column(String(60))
    workflow_key: Mapped[str] = mapped_column(String(120))
    phase: Mapped[str] = mapped_column(String(60))
    step_key: Mapped[str | None] = mapped_column(String(160), nullable=True)
    state_json: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class KillSwitchState(Base):
    """One row per scope. scope_id is an empty string for the platform scope so it can sit in the key."""

    __tablename__ = "kill_switch_state"

    scope: Mapped[str] = mapped_column(String(16), primary_key=True)
    scope_id: Mapped[str] = mapped_column(String(64), primary_key=True, default="")
    active: Mapped[bool] = mapped_column(Boolean, default=False)
    mode: Mapped[str] = mapped_column(String(8), default="stop", server_default="stop")
    activated_by: Mapped[str] = mapped_column(String(120), default="")
    activated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class Approval(Base):
    __tablename__ = "approvals"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    task_id: Mapped[str | None] = mapped_column(ForeignKey("tasks.id", ondelete="SET NULL"), nullable=True)
    operation: Mapped[str] = mapped_column(String(80), default="", server_default="")
    target: Mapped[str] = mapped_column(String(240), default="", server_default="")
    risk_class: Mapped[str] = mapped_column(String(10))
    requested_by: Mapped[str] = mapped_column(String(120))
    decided_by: Mapped[str | None] = mapped_column(String(120), nullable=True)
    decision: Mapped[str | None] = mapped_column(String(10), nullable=True)
    reason: Mapped[str] = mapped_column(Text, default="")
    requested_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class RiskClass(Base):
    """Editable classification table keyed by operation type (BR-APPR-001.1)."""

    __tablename__ = "risk_classes"

    operation: Mapped[str] = mapped_column(String(80), primary_key=True)
    risk_class: Mapped[str] = mapped_column(String(10))
    description: Mapped[str] = mapped_column(String(240), default="")
