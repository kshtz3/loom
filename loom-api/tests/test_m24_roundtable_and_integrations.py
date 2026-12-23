"""Tests for live multi-agent roundtable and integrations readiness endpoints."""
from datetime import timedelta
import json
from typing import Any
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, select

from lib.db import SessionLocal
from lib.exceptions import OrchestratorUnavailable
from lib.timeutil import utcnow
from main import app
from models.comms import AgentGroupThread, AgentThreadMessage
from models.credential import Credential
from models.identity import User
from models.mcp_api_key import McpApiKey
from models.project import Project
from orchestrator import llm, roundtable
from rbac import accounts
from services import events

PASSWORD = "correct-horse-battery"
EXPECTED_PROVIDERS = {
    "nvidia", "google", "github_copilot", "kiro", "anthropic", "openai", "openrouter", "ollama",
}


def _cleanup(db, prefix: str) -> None:
    like = f"{prefix}-%"
    db.execute(delete(AgentThreadMessage).where(AgentThreadMessage.project_id.like(like)))
    db.execute(delete(AgentGroupThread).where(AgentGroupThread.project_id.like(like)))
    db.execute(delete(McpApiKey).where(McpApiKey.id.like(like)))
    db.execute(delete(Credential).where(Credential.id.like(like)))
    db.execute(delete(User).where(User.email.like(like)))
    db.execute(delete(Project).where(Project.id.like(like)))
    db.commit()


@pytest.fixture
def world():
    prefix = f"rt{uuid4().hex[:6]}"
    proj_a = f"{prefix}-alpha"
    proj_b = f"{prefix}-bravo"
    session = SessionLocal()
    _cleanup(session, prefix)
    client = TestClient(app)
    accounts.create_user(session, email=f"{prefix}-admin@example.com", password=PASSWORD, role="admin")
    viewer = accounts.create_user(session, email=f"{prefix}-viewer@example.com", password=PASSWORD, role="viewer")
    admin_tok = client.post(
        "/api/auth/login", json={"email": f"{prefix}-admin@example.com", "password": PASSWORD}
    ).json()
    viewer_tok = client.post(
        "/api/auth/login", json={"email": f"{prefix}-viewer@example.com", "password": PASSWORD}
    ).json()
    admin = {"Authorization": "Bearer " + admin_tok["access_token"]}
    viewer_hdr = {"Authorization": "Bearer " + viewer_tok["access_token"]}
    for pid in (proj_a, proj_b):
        resp = client.post(
            "/api/projects",
            json={"id": pid, "name": pid.title(), "root_path": f"/tmp/{pid}"},
            headers=admin,
        )
        assert resp.status_code == 201, resp.text
    accounts.set_membership(session, viewer.id, proj_a, "viewer")
    yield {
        "db": session, "client": client, "admin": admin, "viewer": viewer_hdr,
        "prefix": prefix, "proj_a": proj_a, "proj_b": proj_b,
    }
    session.rollback()
    _cleanup(session, prefix)
    session.close()


def _fake_roundtable_llm(calls: list[list[dict[str, str]]]):
    def _fake_chat(model: str, messages: list[dict[str, str]], **kwargs: Any) -> llm.LLMResult:
        calls.append(messages)
        idx = len(calls)
        return llm.LLMResult(
            content=f"Turn {idx} recommendation for @next step.",
            latency_ms=10 + idx, model="fake-model-v1", provider="google",
            input_tokens=20, output_tokens=15,
        )
    return _fake_chat


def _thread_messages(db, thread_id: str) -> list[AgentThreadMessage]:
    db.expire_all()
    return list(db.scalars(
        select(AgentThreadMessage)
        .where(AgentThreadMessage.thread_id == thread_id)
        .order_by(AgentThreadMessage.seq.asc())
    ))


def test_roundtable_creates_thread_persists_turns_and_emits_sse(world, monkeypatch) -> None:
    """POST /api/orchestrator/team-roundtable persists sequential turns and emits SSE events."""
    client, admin, viewer, db = world["client"], world["admin"], world["viewer"], world["db"]
    proj_a, topic = world["proj_a"], "Zero-credential gateway rollout checklist"

    assert client.post("/api/orchestrator/team-roundtable",
                       json={"project_id": proj_a, "topic": topic}).status_code == 401
    assert client.post("/api/orchestrator/team-roundtable",
                       json={"project_id": proj_a, "topic": topic}, headers=viewer).status_code == 403
    assert client.post("/api/orchestrator/team-roundtable",
                       json={"project_id": proj_a, "topic": topic, "max_turns": 7},
                       headers=admin).status_code == 422

    calls: list[list[dict[str, str]]] = []
    emitted: list[tuple[str, dict[str, Any], str | None, str | None]] = []
    orig_emit = events.emit

    def _spy_emit(session, stream: str, data: dict[str, Any], *,
                  event_type: str | None = None, project_id: str | None = None) -> None:
        emitted.append((stream, dict(data), event_type, project_id))
        orig_emit(session, stream, data, event_type=event_type, project_id=project_id)

    monkeypatch.setattr(llm, "chat", _fake_roundtable_llm(calls))
    monkeypatch.setattr(events, "emit", _spy_emit)

    resp = client.post(
        "/api/orchestrator/team-roundtable",
        json={"project_id": proj_a, "topic": topic, "provider": "gemini"},
        headers=admin,
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    expected_roles = ["architect", "backend", "frontend", "challenger"]
    assert body["topic"] == topic and body["total_turns"] == 4
    assert [t["role"] for t in body["turns"]] == expected_roles
    assert [t["sender_label"] for t in body["turns"]] == [f"@{r}" for r in expected_roles]
    assert all(t["status"] == "ok" and t["provider"] == "google" for t in body["turns"])
    assert all(t["model"] == "fake-model-v1" and t["latency_ms"] > 0 for t in body["turns"])

    assert "LIVE PROJECT SUMMARY" in calls[0][0]["content"] and proj_a in calls[0][0]["content"]
    assert "[@architect]: Turn 1 recommendation" in calls[1][1]["content"]
    assert "[@frontend]: Turn 3 recommendation" in calls[3][1]["content"]

    rows = _thread_messages(db, body["thread_id"])
    thread = db.get(AgentGroupThread, body["thread_id"])
    assert thread is not None and thread.title == f"Roundtable: {topic[:80]}"
    assert thread.topic == "roundtable" and thread.next_seq == 5
    assert [r.seq for r in rows] == [1, 2, 3, 4]
    assert all(r.sender_kind == "agent" and r.message_type == "handoff" for r in rows)
    assert rows[0].parent_message_id is None and rows[1].parent_message_id == rows[0].id
    assert rows[2].parent_message_id == rows[1].id and "backend" in rows[0].mentions_json

    thread_events = [ev for ev in emitted if ev[0] == "thread"]
    assert thread_events[0][2] == "thread.created"
    msg_events = [ev for ev in thread_events if ev[2] == "thread.message"]
    assert [ev[1]["seq"] for ev in msg_events] == [1, 2, 3, 4]
    assert all(ev[3] == proj_a for ev in thread_events)


def test_roundtable_reuses_open_thread_and_normalizes_roles(world, monkeypatch) -> None:
    """Reusing an open roundtable topic continues seq and normalizes requested roles."""
    client, admin, db, proj_a = world["client"], world["admin"], world["db"], world["proj_a"]
    topic = "Reuse roundtable thread verification"
    monkeypatch.setattr(llm, "chat", _fake_roundtable_llm([]))

    first = client.post(
        "/api/orchestrator/team-roundtable",
        json={"project_id": proj_a, "topic": topic, "max_turns": 2},
        headers=admin,
    )
    assert first.status_code == 200, first.text
    thread_id = first.json()["thread_id"]

    second = client.post(
        "/api/orchestrator/team-roundtable",
        json={
            "project_id": proj_a, "topic": topic,
            "roles": ["@Security", "backend", "security", ""], "max_turns": 3,
        },
        headers=admin,
    )
    assert second.status_code == 200, second.text
    assert second.json()["thread_id"] == thread_id
    assert [t["role"] for t in second.json()["turns"]] == ["security", "backend"]
    assert [r.seq for r in _thread_messages(db, thread_id)] == [1, 2, 3, 4]


def test_roundtable_handles_llm_unavailable_without_500(world, monkeypatch) -> None:
    """OrchestratorUnavailable records a structured unavailable note instead of raising 500."""
    client, admin, db, proj_a = world["client"], world["admin"], world["db"], world["proj_a"]
    attempt = 0

    def _flaky_chat(model: str, messages: list[dict[str, str]], **kwargs: Any) -> llm.LLMResult:
        nonlocal attempt
        attempt += 1
        if attempt == 2:
            raise OrchestratorUnavailable("provider offline for test")
        return llm.LLMResult(
            content="Proceed with strict schema checks.", latency_ms=5, model=model, provider="ollama"
        )

    monkeypatch.setattr(llm, "chat", _flaky_chat)
    resp = client.post(
        "/api/orchestrator/team-roundtable",
        json={"project_id": proj_a, "topic": "Fallback handling test", "roles": ["architect", "backend"]},
        headers=admin,
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["total_turns"] == 2
    assert body["turns"][0]["status"] == "ok"
    assert body["turns"][1]["status"] == "unavailable"
    assert "provider offline for test" in body["turns"][1]["content"]
    assert body["turns"][1]["latency_ms"] == 0

    db.expire_all()
    rows = list(db.scalars(
        select(AgentThreadMessage)
        .where(AgentThreadMessage.thread_id == body["thread_id"])
        .order_by(AgentThreadMessage.seq.asc())
    ))
    assert len(rows) == 2
    assert rows[1].metadata_json["status"] == "unavailable"
    assert rows[1].metadata_json["error"] == "provider offline for test"

    missing = client.post(
        "/api/orchestrator/team-roundtable",
        json={"project_id": f"{world['prefix']}-missing", "topic": "No project"},
        headers=admin,
    )
    assert missing.status_code == 404
    assert roundtable.normalize_roles(None, 20) == list(roundtable.DEFAULT_ROLES)


def _seed_mcp_keys(db, prefix: str, proj_a: str, proj_b: str, hash_marker: str) -> None:
    now = utcnow()
    db.add_all([
        McpApiKey(
            id=f"{prefix}-active", name="active-a", key_hash=hash_marker,
            project_ids=[proj_a], allowed_tools=["list_tasks"], rate_limit=60, created_at=now,
        ),
        McpApiKey(
            id=f"{prefix}-revoked", name="revoked-a", key_hash=f"{hash_marker}-rev",
            project_ids=[proj_a], allowed_tools=[], revoked_at=now, created_at=now,
        ),
        McpApiKey(
            id=f"{prefix}-expired", name="expired-a", key_hash=f"{hash_marker}-exp",
            project_ids=[proj_a], allowed_tools=[], expires_at=now - timedelta(minutes=5), created_at=now,
        ),
        McpApiKey(
            id=f"{prefix}-other", name="other-b", key_hash=f"{hash_marker}-oth",
            project_ids=[proj_b], allowed_tools=[], created_at=now,
        ),
    ])
    db.commit()


def test_integrations_status_reports_providers_mcp_cdp_and_antigravity(world) -> None:
    """GET /api/orchestrator/integrations returns readiness status with zero secrets."""
    client, admin, viewer, db = world["client"], world["admin"], world["viewer"], world["db"]
    prefix, proj_a, proj_b = world["prefix"], world["proj_a"], world["proj_b"]
    fake_secret_marker = f"do-not-expose-{prefix}-encrypted"
    fake_hash_marker = f"do-not-expose-{prefix}-hash"

    assert client.get("/api/orchestrator/integrations").status_code == 401
    assert client.get(f"/api/orchestrator/integrations?project_id={proj_b}",
                      headers=viewer).status_code == 403

    base = client.get(f"/api/orchestrator/integrations?project_id={proj_a}", headers=viewer)
    assert base.status_code == 200, base.text
    data = base.json()
    assert EXPECTED_PROVIDERS.issubset({p["id"] for p in data["providers"]})

    mcp = data["mcp_endpoint"]
    assert mcp["url"] == "http://127.0.0.1:7061/mcp/" and mcp["transport"] == "streamable-http"
    assert "${LOOM_MCP_API_KEY}" in mcp["client_config_json"]
    parsed_cfg = json.loads(mcp["client_config_json"])
    assert parsed_cfg["mcpServers"]["loom-mcp"]["headers"]["Authorization"] == "Bearer ${LOOM_MCP_API_KEY}"

    cdp = data["chrome_cdp"]
    assert cdp["enabled"] is False and cdp["port"] == 9222 and "9222" in cdp["launch_hint"]

    baseline_gemini = bool(data["antigravity_link"]["gemini_configured"])
    assert data["antigravity_link"]["mcp_key_count"] == 0
    assert data["antigravity_link"]["status"] == ("partial" if baseline_gemini else "unconfigured")

    _seed_mcp_keys(db, prefix, proj_a, proj_b, fake_hash_marker)
    with_mcp = client.get(f"/api/orchestrator/integrations?project_id={proj_a}", headers=admin)
    assert with_mcp.status_code == 200
    assert with_mcp.json()["mcp_endpoint"]["active_key_count"] == 1
    assert with_mcp.json()["mcp_endpoint"]["configured"] is True
    assert with_mcp.json()["antigravity_link"]["status"] == ("ready" if baseline_gemini else "partial")

    db.add(Credential(
        id=f"{prefix}-cred-gem", provider="gemini",
        encrypted_secret=fake_secret_marker, masked_display="fake***",
    ))
    db.commit()

    ready = client.get(f"/api/orchestrator/integrations?project_id={proj_a}", headers=admin)
    assert ready.status_code == 200, ready.text
    assert fake_secret_marker not in ready.text and fake_hash_marker not in ready.text
    link = ready.json()["antigravity_link"]
    assert link["gemini_configured"] is True and link["mcp_key_count"] == 1
    assert link["connected"] is True and link["status"] == "ready"
