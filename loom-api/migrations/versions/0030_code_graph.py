"""Create code_graph_nodes and code_graph_edges tables for persisted AST graph (14.1b).

Revision ID: 0030
Revises: 0029
"""
import sqlalchemy as sa
from alembic import op

revision = "0030"
down_revision = "0029"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Create persisted code graph node and edge tables."""
    op.create_table(
        "code_graph_nodes",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("project_id", sa.String(length=64), nullable=False),
        sa.Column("symbol", sa.String(length=300), nullable=False),
        sa.Column("kind", sa.String(length=32), nullable=False, server_default="function"),
        sa.Column("file_path", sa.String(length=500), nullable=False),
        sa.Column("line", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("docstring", sa.Text(), nullable=False, server_default=""),
        sa.Column("file_sha256", sa.String(length=64), nullable=False, server_default=""),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_code_graph_nodes_project_id", "code_graph_nodes", ["project_id"])
    op.create_index("ix_cg_nodes_proj_symbol", "code_graph_nodes", ["project_id", "symbol"])
    op.create_index("ix_cg_nodes_proj_file", "code_graph_nodes", ["project_id", "file_path"])

    op.create_table(
        "code_graph_edges",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("project_id", sa.String(length=64), nullable=False),
        sa.Column("source_symbol", sa.String(length=300), nullable=False),
        sa.Column("target_symbol", sa.String(length=300), nullable=False),
        sa.Column("kind", sa.String(length=32), nullable=False, server_default="calls"),
        sa.Column("file_path", sa.String(length=500), nullable=False),
    )
    op.create_index("ix_code_graph_edges_project_id", "code_graph_edges", ["project_id"])
    op.create_index("ix_cg_edges_proj_src", "code_graph_edges", ["project_id", "source_symbol"])
    op.create_index("ix_cg_edges_proj_file", "code_graph_edges", ["project_id", "file_path"])


def downgrade() -> None:
    """Drop persisted code graph tables."""
    op.drop_index("ix_cg_edges_proj_file", table_name="code_graph_edges")
    op.drop_index("ix_cg_edges_proj_src", table_name="code_graph_edges")
    op.drop_index("ix_code_graph_edges_project_id", table_name="code_graph_edges")
    op.drop_table("code_graph_edges")

    op.drop_index("ix_cg_nodes_proj_file", table_name="code_graph_nodes")
    op.drop_index("ix_cg_nodes_proj_symbol", table_name="code_graph_nodes")
    op.drop_index("ix_code_graph_nodes_project_id", table_name="code_graph_nodes")
    op.drop_table("code_graph_nodes")
