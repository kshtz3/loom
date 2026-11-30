"""Approvals: operation and target columns, and the per-project separation-of-duties option.

Revision ID: 0007
Revises: 0006

An Approval must say which operation it guards and on what, so a granted approval can be carried
out. projects.separation_of_duties makes the project reject a decision by the identity that asked.
"""
import sqlalchemy as sa
from alembic import op

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("approvals") as batch:
        batch.add_column(sa.Column("operation", sa.String(length=80), nullable=False, server_default=""))
        batch.add_column(sa.Column("target", sa.String(length=240), nullable=False, server_default=""))
    with op.batch_alter_table("projects") as batch:
        batch.add_column(sa.Column("separation_of_duties", sa.Boolean(), nullable=False,
                                   server_default=sa.false()))


def downgrade() -> None:
    with op.batch_alter_table("projects") as batch:
        batch.drop_column("separation_of_duties")
    with op.batch_alter_table("approvals") as batch:
        batch.drop_column("target")
        batch.drop_column("operation")
