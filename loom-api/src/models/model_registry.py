"""Model registry rows. A capability is stored only when verified_at is set; otherwise it is unknown."""
from datetime import datetime
from decimal import Decimal

from sqlalchemy import CheckConstraint, DateTime, Integer, Numeric, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from lib.db import Base
from lib.timeutil import utcnow

SUPPORT = "('yes', 'no', 'unknown')"
VERIFIED_ONLY = ("verified_at IS NOT NULL OR (context_window IS NULL AND supports_tools = 'unknown' "
                 "AND supports_structured_output = 'unknown' AND supports_vision = 'unknown')")


class ModelRegistryEntry(Base):
    __tablename__ = "model_registry"
    __table_args__ = (
        UniqueConstraint("provider", "identifier", name="uq_model_registry_provider_identifier"),
        CheckConstraint("locality IN ('local', 'remote')", name="ck_model_registry_locality"),
        CheckConstraint(f"supports_tools IN {SUPPORT} AND supports_structured_output IN {SUPPORT} "
                        f"AND supports_vision IN {SUPPORT}", name="ck_model_registry_support"),
        CheckConstraint("context_window IS NULL OR context_window > 0", name="ck_model_registry_window"),
        CheckConstraint(VERIFIED_ONLY, name="ck_model_registry_verified_only"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    provider: Mapped[str] = mapped_column(String(40))
    identifier: Mapped[str] = mapped_column(String(200))
    locality: Mapped[str] = mapped_column(String(8))
    context_window: Mapped[int | None] = mapped_column(Integer, nullable=True)
    supports_tools: Mapped[str] = mapped_column(String(8), default="unknown", server_default="unknown")
    supports_structured_output: Mapped[str] = mapped_column(String(8), default="unknown", server_default="unknown")
    supports_vision: Mapped[str] = mapped_column(String(8), default="unknown", server_default="unknown")
    input_price_per_mtok: Mapped[Decimal | None] = mapped_column(Numeric(12, 6), nullable=True)
    output_price_per_mtok: Mapped[Decimal | None] = mapped_column(Numeric(12, 6), nullable=True)
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
