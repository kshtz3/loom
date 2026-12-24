"""ORM models for the persisted project-scoped AST code graph (14.1b)."""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import DateTime, Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from lib.db import Base
from lib.timeutil import utcnow


class CodeGraphNode(Base):
    """Persisted symbol definition (class, function, method, module) scoped by project."""

    __tablename__ = "code_graph_nodes"
    __table_args__ = (
        Index("ix_cg_nodes_proj_symbol", "project_id", "symbol"),
        Index("ix_cg_nodes_proj_file", "project_id", "file_path"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    project_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    symbol: Mapped[str] = mapped_column(String(300), nullable=False)
    kind: Mapped[str] = mapped_column(String(32), nullable=False, default="function")
    file_path: Mapped[str] = mapped_column(String(500), nullable=False)
    line: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    docstring: Mapped[str] = mapped_column(Text, nullable=False, default="")
    file_sha256: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=True)


class CodeGraphEdge(Base):
    """Persisted call/import edge between symbols scoped by project."""

    __tablename__ = "code_graph_edges"
    __table_args__ = (
        Index("ix_cg_edges_proj_src", "project_id", "source_symbol"),
        Index("ix_cg_edges_proj_file", "project_id", "file_path"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    project_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    source_symbol: Mapped[str] = mapped_column(String(300), nullable=False)
    target_symbol: Mapped[str] = mapped_column(String(300), nullable=False)
    kind: Mapped[str] = mapped_column(String(32), nullable=False, default="calls")
    file_path: Mapped[str] = mapped_column(String(500), nullable=False)
