"""Property 11 & integration tests for Knowledge_Store isolation, token budget, consolidation, and MCP wiring."""
import sys
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from hypothesis import given, settings
from hypothesis import strategies as st
from sqlalchemy import delete

from knowledge import store
from lib.db import SessionLocal
from lib.exceptions import NotFoundError
from main import app
from models.identity import User
from models.knowledge import KnowledgeRecord
from models.project import Project
from rbac import accounts

PASSWORD = "correct-horse-battery"
PROJECT_A = "kn-alpha"
PROJECT_B = "kn-beta"


def _cleanup_projects(session, project_ids: list[str]) -> None:
    session.execute(delete(KnowledgeRecord).where(KnowledgeRecord.project_id.in_(project_ids)))
    session.execute(delete(Project).where(Project.id.in_(project_ids)))
    session.commit()


@pytest.fixture
def api_client():
    session = SessionLocal()
    _cleanup_projects(session, [PROJECT_A, PROJECT_B])
    session.execute(delete(User).where(User.email == "kn-admin@example.com"))
    session.commit()

    accounts.create_user(session, email="kn-admin@example.com", password=PASSWORD, role="admin")
    session.commit()

    client = TestClient(app)
    reply = client.post("/api/auth/login", json={"email": "kn-admin@example.com", "password": PASSWORD})
    headers = {"Authorization": "Bearer " + reply.json()["access_token"]}
    for pid in (PROJECT_A, PROJECT_B):
        resp = client.post("/api/projects", json={"id": pid, "name": pid, "root_path": f"/tmp/{pid}"}, headers=headers)
        assert resp.status_code == 201, resp.text

    yield client, headers, session

    session.rollback()
    _cleanup_projects(session, [PROJECT_A, PROJECT_B])
    session.execute(delete(User).where(User.email == "kn-admin@example.com"))
    session.commit()
    session.close()


@settings(max_examples=20, deadline=None)
@given(
    suffixes=st.lists(
        st.text(alphabet="abcdefghijklmnopqrstuvwxyz0123456789", min_size=4, max_size=8),
        min_size=2,
        max_size=4,
        unique=True,
    ),
    query_word=st.text(alphabet="abcdefghijklmnopqrstuvwxyz", min_size=3, max_size=10),
)
def test_property_11_knowledge_never_crosses_project_boundaries(
    suffixes: list[str],
    query_word: str,
) -> None:
    """Property 11: Knowledge retrieval never crosses project boundaries."""
    session = SessionLocal()
    pids = [f"prop11-{s}" for s in suffixes]
    try:
        _cleanup_projects(session, pids)
        for pid in pids:
            session.add(Project(id=pid, name=pid, root_path=f"/tmp/{pid}"))
        session.commit()

        for idx, pid in enumerate(pids):
            store.index_record(
                session,
                project_id=pid,
                kind="finding",
                title=f"{query_word} finding {idx}",
                content=f"Shared token {query_word} secret-for-{pid}",
                source_task_id=f"task-{idx}",
            )

        target_pid = pids[0]
        results = store.search_knowledge(session, project_id=target_pid, query=query_word, limit=50)
        assert results, "Expected at least one result for target project"
        assert all(item["project_id"] == target_pid for item in results)
        other_pids = set(pids[1:])
        assert not any(item["project_id"] in other_pids for item in results)
    finally:
        session.rollback()
        _cleanup_projects(session, pids)
        session.close()


def test_token_budget_truncation(api_client) -> None:
    _, _, session = api_client
    for i in range(5):
        store.index_record(
            session,
            project_id=PROJECT_A,
            kind="document",
            title=f"Architecture doc {i}",
            content=("alpha beta gamma delta " * 40).strip(),
        )

    budget = 60
    results = store.search_knowledge(session, project_id=PROJECT_A, query="alpha", token_budget=budget, limit=10)
    assert len(results) >= 1
    total_tokens = sum(store.estimate_tokens(r["title"]) + store.estimate_tokens(r["content"]) for r in results)
    assert total_tokens <= budget + 1


def test_write_task_finding_and_consolidate_duplicates(api_client) -> None:
    _, _, session = api_client
    r1 = store.write_task_finding(
        session,
        project_id=PROJECT_A,
        task_id="task_101",
        title="Cache miss on empty key",
        content="Empty string keys bypass LRU cache lookup.",
        source_path="src/cache.py",
    )
    r2 = store.write_task_finding(
        session,
        project_id=PROJECT_A,
        task_id="task_202",
        title="Cache miss on empty key",
        content="Empty string keys bypass LRU cache lookup.",
        source_path="src/other_cache.py",
    )
    assert r1.id != r2.id

    summary = store.consolidate_duplicates(session, project_id=PROJECT_A)
    assert summary["merged_groups"] == 1
    assert summary["removed_count"] == 1

    remaining = store.search_knowledge(session, project_id=PROJECT_A, query="LRU cache", limit=10)
    assert len(remaining) == 1
    task_ids = {link.get("task_id") for link in remaining[0]["source_links"]}
    assert task_ids == {"task_101", "task_202"}


def test_knowledge_api_routes_and_isolation(api_client) -> None:
    client, headers, _ = api_client
    resp_a = client.post(
        "/api/knowledge/findings",
        json={
            "project_id": PROJECT_A,
            "task_id": "t-1",
            "title": "Alpha finding",
            "content": "Unique alpha finding details",
        },
        headers=headers,
    )
    assert resp_a.status_code == 201, resp_a.text
    rec_a_id = resp_a.json()["id"]

    resp_b = client.post(
        "/api/knowledge/index",
        json={
            "project_id": PROJECT_B,
            "kind": "decision",
            "title": "Beta decision",
            "content": "Unique alpha keyword in beta",
        },
        headers=headers,
    )
    assert resp_b.status_code == 201, resp_b.text

    search_a = client.get(
        "/api/knowledge/search",
        params={"project_id": PROJECT_A, "query": "alpha", "token_budget": 1000},
        headers=headers,
    )
    assert search_a.status_code == 200
    items_a = search_a.json()["items"]
    assert len(items_a) == 1
    assert items_a[0]["project_id"] == PROJECT_A

    cross_get = client.get(
        f"/api/knowledge/{rec_a_id}",
        params={"project_id": PROJECT_B},
        headers=headers,
    )
    assert cross_get.status_code == 404


def test_get_record_rejects_wrong_project(api_client) -> None:
    _, _, session = api_client
    rec = store.index_record(
        session,
        project_id=PROJECT_A,
        kind="defect",
        title="Isolated defect",
        content="Only visible in project A",
    )
    with pytest.raises(NotFoundError):
        store.get_record(session, project_id=PROJECT_B, record_id=rec.id)


def test_mcp_knowledge_tools_wire_to_api(monkeypatch) -> None:
    mcp_src_path = Path(__file__).resolve().parents[2] / "loom-mcp" / "src"
    if not mcp_src_path.is_dir():
        pytest.skip("loom-mcp/src not mounted in loom-api container")
    mcp_src = str(mcp_src_path)
    if mcp_src not in sys.path:
        sys.path.insert(0, mcp_src)
    from knowledge import tools as mcp_knowledge  # noqa: E402
    from lib import client as mcp_client  # noqa: E402

    calls: list[tuple[str, str, Any, Any]] = []

    def fake_call(method: str, path: str, body: Any = None, params: Any = None) -> dict[str, Any]:
        calls.append((method, path, body, params))
        return {"ok": True}

    monkeypatch.setattr(mcp_client, "call", fake_call)

    mcp_knowledge.search_knowledge(project_id="proj-1", query="auth", token_budget=500, limit=5)
    mcp_knowledge.write_finding(
        project_id="proj-1",
        task_id="task-9",
        title="Token check",
        content="Verified bearer header",
    )

    assert calls[0] == (
        "GET",
        "/api/knowledge/search",
        None,
        {"project_id": "proj-1", "query": "auth", "token_budget": 500, "limit": 5},
    )
    assert calls[1] == (
        "POST",
        "/api/knowledge/findings",
        {
            "project_id": "proj-1",
            "task_id": "task-9",
            "title": "Token check",
            "content": "Verified bearer header",
            "kind": "finding",
        },
        None,
    )
