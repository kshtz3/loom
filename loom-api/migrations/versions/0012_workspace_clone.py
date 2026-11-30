"""Repository clone state on projects.
Revision ID: 0012
Revises: 0011
git_credential_id names the stored Credential used for clone authentication (the secret never
leaves the credentials table). It is a plain id without a foreign key so credential maintenance
that truncates or deletes credentials never touches projects; a dangling id fails the next clone. clone_status, clone_error and cloned_at record the last clone.
repo_url keeps the sanitized URL without any userinfo.
"""
import sqlalchemy as sa
from alembic import op

revision = "0012"
down_revision = "0011"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("projects", sa.Column("git_credential_id", sa.String(length=64), nullable=True))
    op.add_column("projects", sa.Column("clone_status", sa.String(length=20), nullable=False,
                                        server_default="none"))
    op.add_column("projects", sa.Column("clone_error", sa.String(length=500), nullable=False,
                                        server_default=""))
    op.add_column("projects", sa.Column("cloned_at", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    op.drop_column("projects", "cloned_at")
    op.drop_column("projects", "clone_error")
    op.drop_column("projects", "clone_status")
    op.drop_column("projects", "git_credential_id")
