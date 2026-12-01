"""Unit and integration tests for AST codebase graph indexing, project_id isolation, and ADR extraction."""
from pathlib import Path
from typing import Any
from uuid import uuid4

from fastapi.testclient import TestClient
from hypothesis import given, settings
from hypothesis import strategies as st
import pytest
from sqlalchemy import delete

from knowledge import adr_extractor, ast_indexer
from lib.db import SessionLocal
from lib.exceptions import ValidationFailed
from main import app
from models.identity import User
from models.knowledge import KnowledgeRecord
from models.project import Project
from rbac import accounts

PASSWORD = "correct-horse-battery"
PROJECT_A = "ast-alpha"
PROJECT_B = "ast-beta"


def _cleanup(session: Any, project_ids: list[str]) -> None:
    session.execute(delete(KnowledgeRecord).where(KnowledgeRecord.project_id.in_(project_ids)))
    session.execute(delete(Project).where(Project.id.in_(project_ids)))
    session.commit()


@pytest.fixture
def api_client(tmp_path: Path):
    suffix = uuid4().hex[:8]
    proj_a = f"{PROJECT_A}-{suffix}"
    proj_b = f"{PROJECT_B}-{suffix}"
    email = f"ast-admin-{suffix}@example.com"

    session = SessionLocal()
    _cleanup(session, [proj_a, proj_b])
    session.execute(delete(User).where(User.email == email))
    session.commit()

    accounts.create_user(session, email=email, password=PASSWORD, role="admin")
    session.commit()

    dir_a = tmp_path / "repo_a"
    dir_b = tmp_path / "repo_b"
    dir_a.mkdir()
    dir_b.mkdir()
    (dir_a / "service.py").write_text(
        "import json\n"
        "from utils import helper\n\n"
        "class OrderService:\n"
        "    def process(self) -> None:\n"
        "        helper()\n\n"
        "async def run_job() -> None:\n"
        "    svc = OrderService()\n"
        "    svc.process()\n",
        encoding="utf-8",
    )
    (dir_b / "secret_mod.py").write_text(
        "class SecretVault:\n"
        "    def unlock(self) -> None:\n"
        "        pass\n",
        encoding="utf-8",
    )

    client = TestClient(app)
    reply = client.post("/api/auth/login", json={"email": email, "password": PASSWORD})
    assert reply.status_code == 200, reply.text
    headers = {"Authorization": "Bearer " + reply.json()["access_token"]}

    for pid, root in ((proj_a, dir_a), (proj_b, dir_b)):
        resp = client.post("/api/projects", json={"id": pid, "name": pid, "root_path": str(root)}, headers=headers)
        assert resp.status_code == 201, resp.text

    yield client, headers, session, proj_a, proj_b

    session.rollback()
    _cleanup(session, [proj_a, proj_b])
    session.execute(delete(User).where(User.email == email))
    session.commit()
    session.close()


def test_extract_python_ast_symbols_and_edges() -> None:
    source = (
        "import os\n"
        "from pathlib import Path\n\n"
        "class Worker:\n"
        "    def run(self) -> None:\n"
        "        self.step()\n"
        "    async def step(self) -> None:\n"
        "        helper()\n\n"
        "def helper() -> None:\n"
        "    Path('.')\n"
    )
    graph = ast_indexer.extract_python_ast(source, file_path="pkg/worker.py", project_id="proj-1")
    assert graph["project_id"] == "proj-1"

    symbols = {n["symbol"]: n["kind"] for n in graph["nodes"]}
    assert symbols["pkg.worker.Worker"] == "class"
    assert symbols["pkg.worker.Worker.run"] == "method"
    assert symbols["pkg.worker.Worker.step"] == "async_method"
    assert symbols["pkg.worker.helper"] == "function"
    assert all(n["project_id"] == "proj-1" for n in graph["nodes"])

    edge_pairs = {(e["source"], e["target"], e["kind"]) for e in graph["edges"]}
    assert ("pkg.worker", "os", "import") in edge_pairs
    assert ("pkg.worker", "pathlib.Path", "import") in edge_pairs
    assert ("pkg.worker.Worker.run", "self.step", "call") in edge_pairs
    assert ("pkg.worker.Worker.step", "helper", "call") in edge_pairs
    assert all(e["project_id"] == "proj-1" for e in graph["edges"])


def test_extract_python_ast_handles_syntax_error_and_empty_project_id() -> None:
    bad = ast_indexer.extract_python_ast("def broken(:\n", file_path="bad.py", project_id="proj-1")
    assert bad == {"project_id": "proj-1", "nodes": [], "edges": []}

    with pytest.raises(ValidationFailed):
        ast_indexer.extract_python_ast("x = 1\n", file_path="ok.py", project_id="   ")


def test_query_graph_neighbors_depth_and_isolation() -> None:
    source = (
        "def alpha() -> None:\n"
        "    beta()\n\n"
        "def beta() -> None:\n"
        "    gamma()\n\n"
        "def gamma() -> None:\n"
        "    pass\n"
    )
    graph = ast_indexer.extract_python_ast(source, file_path="mod.py", project_id="proj-a")

    depth1 = ast_indexer.query_graph_neighbors(graph, project_id="proj-a", symbol="mod.alpha", depth=1)
    assert [n["symbol"] for n in depth1["matched_nodes"]] == ["mod.alpha"]
    assert {e["target"] for e in depth1["edges"]} == {"beta"}

    depth2 = ast_indexer.query_graph_neighbors(graph, project_id="proj-a", symbol="alpha", depth=2)
    assert [n["symbol"] for n in depth2["matched_nodes"]] == ["mod.alpha"]
    assert len(depth2["edges"]) >= 1

    # Strict cross-project isolation: querying with a different project_id returns nothing.
    leaked = ast_indexer.query_graph_neighbors(graph, project_id="proj-b", symbol="mod.alpha", depth=2)
    assert leaked["matched_nodes"] == []
    assert leaked["neighbor_nodes"] == []
    assert leaked["edges"] == []


def test_mixed_graph_drops_foreign_project_items() -> None:
    g_a = ast_indexer.extract_python_ast("def fn_a():\n    fn_b()\n", "a.py", project_id="proj-a")
    g_b = ast_indexer.extract_python_ast("def fn_b():\n    pass\n", "b.py", project_id="proj-b")
    mixed = {
        "project_id": "proj-a",
        "nodes": [*g_a["nodes"], *g_b["nodes"]],
        "edges": [*g_a["edges"], *g_b["edges"]],
    }

    merged = ast_indexer.merge_project_graphs("proj-a", [mixed])
    assert all(n["project_id"] == "proj-a" for n in merged["nodes"])
    assert all(e["project_id"] == "proj-a" for e in merged["edges"])
    assert not any(n["name"] == "fn_b" for n in merged["nodes"])

    neighbors = ast_indexer.query_graph_neighbors(mixed, project_id="proj-a", symbol="a.fn_a", depth=2)
    assert all(n["project_id"] == "proj-a" for n in neighbors["matched_nodes"])
    assert all(n["project_id"] == "proj-a" for n in neighbors["neighbor_nodes"])
    assert all(e["project_id"] == "proj-a" for e in neighbors["edges"])


@settings(max_examples=20, deadline=None)
@given(
    proj_a=st.text(alphabet="abcdefghijklmnopqrstuvwxyz0123456789", min_size=4, max_size=10),
    proj_b=st.text(alphabet="abcdefghijklmnopqrstuvwxyz0123456789", min_size=4, max_size=10),
    fn_name=st.from_regex(r"[a-z][a-z0-9_]{2,10}", fullmatch=True),
)
def test_property_ast_graph_never_crosses_project_boundaries(
    proj_a: str,
    proj_b: str,
    fn_name: str,
) -> None:
    """Task 14.5: AST graph queries never cross project_id boundaries."""
    if proj_a == proj_b:
        proj_b = f"{proj_b}_other"
    graph_a = ast_indexer.extract_python_ast(f"def {fn_name}():\n    pass\n", "m.py", project_id=proj_a)
    res_b = ast_indexer.query_graph_neighbors(graph_a, project_id=proj_b, symbol=fn_name, depth=2)
    assert res_b["matched_nodes"] == []
    assert res_b["neighbor_nodes"] == []
    assert res_b["edges"] == []


def test_project_knowledge_graph_endpoint_and_isolation(api_client) -> None:
    client, headers, _, proj_a, _ = api_client

    resp_a = client.get(f"/api/projects/{proj_a}/knowledge/graph", headers=headers)
    assert resp_a.status_code == 200, resp_a.text
    body_a = resp_a.json()
    assert body_a["project_id"] == proj_a
    assert body_a["total_nodes"] >= 3
    names_a = {n["name"] for n in body_a["nodes"]}
    assert "OrderService" in names_a
    assert "SecretVault" not in names_a
    assert all(n["project_id"] == proj_a for n in body_a["nodes"])
    assert all(e["project_id"] == proj_a for e in body_a["edges"])

    resp_sym = client.get(
        f"/api/projects/{proj_a}/knowledge/graph",
        params={"symbol": "OrderService.process", "depth": 1},
        headers=headers,
    )
    assert resp_sym.status_code == 200, resp_sym.text
    body_sym = resp_sym.json()
    assert body_sym["symbol"] == "OrderService.process"
    assert any(e["target"] == "helper" for e in body_sym["edges"])

    resp_missing = client.get("/api/projects/nonexistent-proj/knowledge/graph", headers=headers)
    assert resp_missing.status_code == 404


def test_adr_extractor_synthesizes_clean_ascii_markdown() -> None:
    md = adr_extractor.extract_adr_markdown(
        mission_title="M13 Semantic Codebase Graph \u2014 AST Indexing",
        design_choices=["Use stdlib ast \u2013 zero external parser deps", "Scope every node by project_id"],
        schema_changes=["Add code_graph_nodes table"],
        tradeoffs=["Python AST only in v1 \u2014 TypeScript deferred"],
        context="Agents need fast symbol neighbor lookups.",
        adr_id="ADR-013",
    )
    assert "\u2014" not in md
    assert "\u2013" not in md
    assert "# ADR-013: M13 Semantic Codebase Graph - AST Indexing" in md
    assert "## Context" in md
    assert "## Design Choices" in md
    assert "- Use stdlib ast - zero external parser deps" in md
    assert "## Schema Changes" in md
    assert "- Add code_graph_nodes table" in md
    assert "## Tradeoffs" in md
    assert "- Python AST only in v1 - TypeScript deferred" in md


def test_adr_extractor_persists_to_knowledge_store(api_client) -> None:
    _, _, session, proj_a, _ = api_client
    saved = adr_extractor.persist_mission_adr(
        session,
        project_id=proj_a,
        mission_id="mission-m13",
        mission_title="Semantic Codebase Graph",
        design_choices=["Store project_id on every AST node and edge"],
        schema_changes=[],
        tradeoffs=["In-memory traversal for single-repo graphs"],
    )
    assert saved["project_id"] == proj_a
    assert saved["kind"] == "decision"
    assert saved["source_task_id"] == "mission-m13"
    assert saved["source_path"] == "docs/adr/semantic-codebase-graph.md"
    assert "- None recorded." in saved["content"]
    assert "\u2014" not in saved["content"]
    assert "\u2013" not in saved["content"]
