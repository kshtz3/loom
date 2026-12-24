"""Tests for migration 0030 and persisted code graph store (14.1b)."""
from __future__ import annotations

from pathlib import Path
from typing import Any
from uuid import uuid4

from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import create_engine, delete, inspect

from knowledge.graph_store import neighbors_from_db, search_symbols_bm25, upsert_file_graph
from lib.db import SessionLocal
from models.code_graph import CodeGraphEdge, CodeGraphNode

API_DIR = Path(__file__).resolve().parents[1]


def _alembic_config(connection: Any | None = None) -> Config:
    cfg = Config(str(API_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(API_DIR / "migrations"))
    cfg.set_main_option("prepend_sys_path", str(API_DIR / "src"))
    if connection is not None:
        cfg.attributes["connection"] = connection
    return cfg


def test_migration_0030_single_linear_head_and_roundtrip(tmp_path: Path) -> None:
    """Migration 0030 creates and drops code_graph tables cleanly."""
    script = ScriptDirectory.from_config(_alembic_config())
    assert script.get_heads() == ["0030"]
    assert script.get_revision("0030").down_revision == "0029"

    engine = create_engine(f"sqlite:///{(tmp_path / 'cg_0030.sqlite').as_posix()}")
    try:
        with engine.begin() as conn:
            cfg = _alembic_config(conn)
            command.upgrade(cfg, "0030")
            tables = set(inspect(conn).get_table_names())
            assert {"code_graph_nodes", "code_graph_edges"}.issubset(tables)

            command.downgrade(cfg, "0029")
            tables_after = set(inspect(conn).get_table_names())
            assert "code_graph_nodes" not in tables_after
            assert "code_graph_edges" not in tables_after
    finally:
        engine.dispose()


def test_incremental_indexing_bm25_search_and_project_isolation() -> None:
    """Upsert skips unchanged files, BM25 ranks matches, and queries stay project-scoped."""
    prefix = f"cg{uuid4().hex[:6]}"
    proj_a, proj_b = f"{prefix}-a", f"{prefix}-b"
    sample = (
        "def compute_invoice_total(items):\n"
        '    """Calculate invoice total with tax."""\n'
        "    return apply_tax(sum(items))\n\n"
        "def apply_tax(amount):\n"
        "    return amount * 1.1\n"
    )
    with SessionLocal() as db:
        try:
            r1 = upsert_file_graph(db, project_id=proj_a, file_path="billing/calc.py", source_text=sample)
            assert r1["skipped"] is False and r1["nodes"] >= 2

            # Second upsert with identical content skips DB rewrite.
            r2 = upsert_file_graph(db, project_id=proj_a, file_path="billing/calc.py", source_text=sample)
            assert r2["skipped"] is True

            hits_a = search_symbols_bm25(db, project_id=proj_a, query="invoice")
            assert len(hits_a) >= 1
            assert "compute_invoice_total" in hits_a[0]["symbol"]

            # Project B sees zero symbols from Project A.
            assert search_symbols_bm25(db, project_id=proj_b, query="invoice tax") == []
            assert neighbors_from_db(db, project_id=proj_b, symbol="billing.calc.compute_invoice_total") == []

            edges_a = neighbors_from_db(db, project_id=proj_a, symbol="billing.calc.compute_invoice_total")
            assert any(e["target"] == "apply_tax" for e in edges_a)
        finally:
            db.execute(delete(CodeGraphEdge).where(CodeGraphEdge.project_id.like(f"{prefix}-%")))
            db.execute(delete(CodeGraphNode).where(CodeGraphNode.project_id.like(f"{prefix}-%")))
            db.commit()


def test_code_graph_router_contracts() -> None:
    """Router exposes index-file and BM25 search endpoints with project isolation."""
    from routers.knowledge import _project_knowledge_router

    paths = {route.path for route in _project_knowledge_router.routes}
    assert "/api/projects/{project_id}/knowledge/graph/index-file" in paths
    assert "/api/projects/{project_id}/knowledge/graph/search" in paths
