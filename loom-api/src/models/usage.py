"""Per-call usage ledger and budget counters.

Costs are stored in microcents (one millionth of a cent) so per-call costs below a cent still add
up exactly. A NULL cost means the model price was unknown; it is never stored as zero.
"""
from datetime import datetime

from sqlalchemy import BigInteger, CheckConstraint, DateTime, ForeignKey, Index, Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from lib.db import Base
from lib.timeutil import utcnow

BUDGET_SCOPES = ("project", "mission", "credential", "attempt")


class UsageLedger(Base):
    """One row per model call, attributed to project, Task, Mission, Attempt, agent and credential."""

    __tablename__ = "usage_ledger"
    __table_args__ = (
        UniqueConstraint("call_id", name="uq_usage_ledger_call_id"),
        CheckConstraint("input_tokens >= 0 AND output_tokens >= 0 AND latency_ms >= 0",
                        name="ck_usage_ledger_non_negative"),
        CheckConstraint("cost_microcents IS NULL OR cost_microcents >= 0", name="ck_usage_ledger_cost"),
        Index("ix_usage_ledger_credential_created", "credential_id", "created_at"),
        Index("ix_usage_ledger_project_created", "project_id", "created_at"),
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    call_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"))
    task_id: Mapped[str | None] = mapped_column(String(32), nullable=True, index=True)
    mission_id: Mapped[str | None] = mapped_column(String(32), nullable=True, index=True)
    attempt_id: Mapped[str | None] = mapped_column(String(32), nullable=True, index=True)
    agent_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    agent_lineage: Mapped[str] = mapped_column(String(1200), default="", server_default="")
    credential_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    provider: Mapped[str] = mapped_column(String(40), default="", server_default="")
    model: Mapped[str] = mapped_column(String(200), default="", server_default="")
    input_tokens: Mapped[int] = mapped_column(BigInteger, default=0)
    output_tokens: Mapped[int] = mapped_column(BigInteger, default=0)
    latency_ms: Mapped[int] = mapped_column(Integer, default=0)
    cost_microcents: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Budget(Base):
    """Spend counter and alert state for one scope. A credential counter covers one usage window."""

    __tablename__ = "budgets"
    __table_args__ = (
        CheckConstraint("scope IN ('project', 'mission', 'credential', 'attempt')", name="ck_budgets_scope"),
        CheckConstraint("warn_percent BETWEEN 1 AND 100", name="ck_budgets_warn_percent"),
        CheckConstraint("limit_cents IS NULL OR limit_cents >= 0", name="ck_budgets_limit"),
    )

    scope: Mapped[str] = mapped_column(String(16), primary_key=True)
    scope_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    limit_cents: Mapped[int | None] = mapped_column(Integer, nullable=True)
    warn_percent: Mapped[int] = mapped_column(Integer, default=80, server_default="80")
    spent_microcents: Mapped[int] = mapped_column(BigInteger, default=0, server_default="0")
    window_start: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    warned_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    stopped_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)
