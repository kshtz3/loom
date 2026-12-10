"""Skill registry tables: skills, immutable versions, version resources, activations and outcomes."""
from datetime import datetime

from sqlalchemy import (Boolean, CheckConstraint, DateTime, ForeignKey, Index, Integer, JSON, LargeBinary, String,
                        Text, UniqueConstraint, text)
from sqlalchemy.orm import Mapped, mapped_column

from lib.db import Base
from lib.timeutil import utcnow

NAME_RULE = ("length(name) BETWEEN 1 AND 64 AND name = lower(name) AND name NOT LIKE '-%' "
             "AND name NOT LIKE '%-' AND name NOT LIKE '%--%' AND name NOT LIKE '% %'")
RESOURCE_KINDS = ("script", "reference", "asset")


class Skill(Base):
    __tablename__ = "skills"
    __table_args__ = (CheckConstraint(NAME_RULE, name="ck_skills_name"),)

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    name: Mapped[str] = mapped_column(String(64), unique=True)
    in_house: Mapped[bool] = mapped_column(Boolean, default=False)
    source_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    license: Mapped[str | None] = mapped_column(String(200), nullable=True)
    enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class SkillVersion(Base):
    """One immutable, checksummed revision of a Skill. The database rejects UPDATE on this table."""

    __tablename__ = "skill_versions"
    __table_args__ = (
        UniqueConstraint("skill_id", "version", name="uq_skill_versions_skill_version"),
        CheckConstraint("version >= 1", name="ck_skill_versions_version"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    skill_id: Mapped[str] = mapped_column(ForeignKey("skills.id", ondelete="CASCADE"), index=True)
    version: Mapped[int] = mapped_column(Integer)
    frontmatter_json: Mapped[dict] = mapped_column(JSON)
    body_text: Mapped[str] = mapped_column(Text)
    body_tokens_estimate: Mapped[int] = mapped_column(Integer)
    checksum: Mapped[str] = mapped_column(String(64))
    embedding: Mapped[list] = mapped_column(JSON)
    embedding_model: Mapped[str] = mapped_column(String(40))
    imported_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    status: Mapped[str] = mapped_column(String(16), default="active", nullable=False)


class SkillResource(Base):
    """A file under scripts/, references/ or assets/ of one Skill_Version. Content is untrusted."""

    __tablename__ = "skill_resources"
    __table_args__ = (
        UniqueConstraint("skill_version_id", "relative_path", name="uq_skill_resources_path"),
        CheckConstraint("kind IN ('script', 'reference', 'asset')", name="ck_skill_resources_kind"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    skill_version_id: Mapped[str] = mapped_column(
        ForeignKey("skill_versions.id", ondelete="CASCADE"), index=True)
    relative_path: Mapped[str] = mapped_column(String(300))
    kind: Mapped[str] = mapped_column(String(12))
    size_bytes: Mapped[int] = mapped_column(Integer)
    storage_ref: Mapped[str] = mapped_column(String(100))
    content: Mapped[bytes] = mapped_column(LargeBinary)


class SkillActivation(Base):
    """One Skill_Version selected for one Attempt (BR-ROUTE-001.2). Written by the Skill_Router."""

    __tablename__ = "skill_activations"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    attempt_id: Mapped[str] = mapped_column(ForeignKey("attempts.id", ondelete="CASCADE"), index=True)
    agent_id: Mapped[str | None] = mapped_column(ForeignKey("agents.id", ondelete="SET NULL"), nullable=True)
    skill_version_id: Mapped[str] = mapped_column(ForeignKey("skill_versions.id", ondelete="RESTRICT"),
                                                  index=True)
    reasoning_text: Mapped[str] = mapped_column(Text, default="")
    used_fallback: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class SkillOutcome(Base):
    """Result data for one activation, used for routing and effectiveness learning."""

    __tablename__ = "skill_outcomes"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    skill_activation_id: Mapped[str] = mapped_column(
        ForeignKey("skill_activations.id", ondelete="CASCADE"), index=True)
    quality_gate_passed: Mapped[bool] = mapped_column(Boolean)
    tokens_consumed: Mapped[int] = mapped_column(Integer, default=0)
    cost_cents: Mapped[int] = mapped_column(Integer, default=0)
    retry_count: Mapped[int] = mapped_column(Integer, default=0)
    recorded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class AgentLearning(Base):
    """Distilled cross-project skill and attempt outcomes per role tag (Migration 0024)."""

    __tablename__ = "agent_learning"
    __table_args__ = (
        CheckConstraint("length(lesson_learned) > 0", name="ck_agent_learning_lesson_non_empty"),
        Index("ix_agent_learning_role_skill", "role_tag", "skill_id"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    role_tag: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    skill_id: Mapped[str | None] = mapped_column(ForeignKey("skills.id"), nullable=True, index=True)
    attempt_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    outcome_passed: Mapped[bool] = mapped_column(Boolean, nullable=False)
    failure_category: Mapped[str | None] = mapped_column(String(64), nullable=True)
    lesson_learned: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    tokens_saved: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=text("now()"), nullable=False)
