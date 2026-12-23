"""Model_Preset tables. Each save is a new row; earlier versions stay (up to the retention limit)."""
from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Integer, JSON, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from lib.db import Base
from lib.timeutil import utcnow

GLOBAL_SCOPE = ""
PRESET_VERSIONS_RETAINED = 10


class Preset(Base):
    """One version of a named preset. `scope_key` is the project id, or empty for a global preset."""

    __tablename__ = "presets"
    __table_args__ = (
        UniqueConstraint("scope_key", "name", "version", name="uq_presets_scope_name_version"),
        CheckConstraint("version >= 1", name="ck_presets_version"),
        CheckConstraint("token_budget > 0", name="ck_presets_token_budget"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    project_id: Mapped[str | None] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), nullable=True, index=True)
    scope_key: Mapped[str] = mapped_column(String(64), default=GLOBAL_SCOPE)
    name: Mapped[str] = mapped_column(String(120))
    role_id: Mapped[str] = mapped_column(String(64))
    model_route_json: Mapped[dict] = mapped_column(JSON)
    fallback_chain: Mapped[list[dict] | None] = mapped_column(JSON, nullable=True)
    token_budget: Mapped[int] = mapped_column(Integer)
    version: Mapped[int] = mapped_column(Integer)
    created_by: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class PresetSkill(Base):
    """The default Skill set of one preset version."""

    __tablename__ = "preset_skills"

    preset_id: Mapped[str] = mapped_column(ForeignKey("presets.id", ondelete="CASCADE"), primary_key=True)
    skill_id: Mapped[str] = mapped_column(ForeignKey("skills.id", ondelete="RESTRICT"), primary_key=True,
                                          index=True)
