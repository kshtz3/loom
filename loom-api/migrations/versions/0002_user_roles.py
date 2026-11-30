"""Add the global role to users.

Revision ID: 0002
Revises: 0001

Existing users become viewers, and the public schema keeps the USAGE grant the audit writer needs. The bootstrap owner is created at API start. Downgrade drops
the column, which loses only the role values.
"""
import sqlalchemy as sa
from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("users", sa.Column("role", sa.String(length=20), nullable=False, server_default="viewer"))
    if op.get_bind().dialect.name == "postgresql":
        # A recreated public schema has no default USAGE grant; the restricted audit role needs it.
        op.execute("GRANT USAGE ON SCHEMA public TO PUBLIC")


def downgrade() -> None:
    op.drop_column("users", "role")
