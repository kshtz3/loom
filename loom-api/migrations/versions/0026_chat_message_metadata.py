"""Add nullable metadata_json column to chat_messages.

Revision ID: 0026
Revises: 0025
"""
import sqlalchemy as sa
from alembic import op

revision = "0026"
down_revision = "0025"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Add nullable metadata_json column to chat_messages."""
    op.add_column("chat_messages", sa.Column("metadata_json", sa.JSON(), nullable=True))


def downgrade() -> None:
    """Remove metadata_json column from chat_messages."""
    op.drop_column("chat_messages", "metadata_json")
