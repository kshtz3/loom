"""Initial Conductor 1.0.0 schema.

Revision ID: 0001
Revises:
"""
from alembic import op

import conductor.models  # noqa: F401  registers tables
from conductor.lib.db import Base

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    Base.metadata.create_all(bind=op.get_bind())


def downgrade() -> None:
    Base.metadata.drop_all(bind=op.get_bind())