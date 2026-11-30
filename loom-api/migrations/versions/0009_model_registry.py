"""Model registry: one row per provider model with verified capabilities only.
Revision ID: 0009
Revises: 0008
A capability (context window, tool, structured-output or vision support) is stored only when
verified_at is set; an unverified row keeps every capability unknown. Prices are nullable because
a price is never guessed. The task text calls this migration 0003_model_registry; 0003 was already
taken, so it is the next free revision.
"""
import sqlalchemy as sa
from alembic import op

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None

SUPPORT = "('yes', 'no', 'unknown')"
VERIFIED_ONLY = ("verified_at IS NOT NULL OR (context_window IS NULL AND supports_tools = 'unknown' "
                 "AND supports_structured_output = 'unknown' AND supports_vision = 'unknown')")


def _support(name: str) -> sa.Column:
    return sa.Column(name, sa.String(length=8), nullable=False, server_default="unknown")


def upgrade() -> None:
    op.create_table(
        "model_registry",
        sa.Column("id", sa.String(length=64), nullable=False),
        sa.Column("provider", sa.String(length=40), nullable=False),
        sa.Column("identifier", sa.String(length=200), nullable=False),
        sa.Column("locality", sa.String(length=8), nullable=False),
        sa.Column("context_window", sa.Integer(), nullable=True),
        _support("supports_tools"),
        _support("supports_structured_output"),
        _support("supports_vision"),
        sa.Column("input_price_per_mtok", sa.Numeric(12, 6), nullable=True),
        sa.Column("output_price_per_mtok", sa.Numeric(12, 6), nullable=True),
        sa.Column("verified_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("provider", "identifier", name="uq_model_registry_provider_identifier"),
        sa.CheckConstraint("locality IN ('local', 'remote')", name="ck_model_registry_locality"),
        sa.CheckConstraint(f"supports_tools IN {SUPPORT} AND supports_structured_output IN {SUPPORT} "
                           f"AND supports_vision IN {SUPPORT}", name="ck_model_registry_support"),
        sa.CheckConstraint("context_window IS NULL OR context_window > 0", name="ck_model_registry_window"),
        sa.CheckConstraint(VERIFIED_ONLY, name="ck_model_registry_verified_only"),
    )


def downgrade() -> None:
    op.drop_table("model_registry")
