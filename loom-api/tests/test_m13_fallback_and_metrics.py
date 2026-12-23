"""Tests for preset fallback_chain, project daily_spend_cap_cents, and provider metrics."""
from datetime import datetime, timezone
import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from types import SimpleNamespace
from typing import Any
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy import delete

from config import settings
from lib.db import SessionLocal
from lib.exceptions import ValidationFailed
from lib.schemas import ProjectIn, ProjectPatch
from main import app
from models.credential import Credential, CredentialPool, CredentialPoolMember, CredentialUsage
from models.identity import User
from models.preset import Preset
from models.project import Project
from rbac import accounts
from services.serialize import project_json
from skills import presets

PASSWORD = "correct-horse-battery"
MAX_CAP = 2_000_000_000


def _cleanup(db, prefix: str) -> None:
    like = f"{prefix}-%"
    db.execute(delete(CredentialUsage).where(CredentialUsage.credential_id.like(like)))
    db.execute(delete(CredentialPoolMember).where(CredentialPoolMember.pool_id.like(like)))
    db.execute(delete(CredentialPool).where(CredentialPool.id.like(like)))
    db.execute(delete(Credential).where(Credential.id.like(like)))
    db.execute(delete(Preset).where(Preset.name.like(like)))
    db.execute(delete(User).where(User.email.like(like)))
    db.execute(delete(Project).where(Project.id.like(like)))
    db.commit()


@pytest.fixture
def world():
    prefix = f"fm{uuid4().hex[:6]}"
    proj_a = f"{prefix}-alpha"
    proj_b = f"{prefix}-bravo"
    session = SessionLocal()
    _cleanup(session, prefix)
    client = TestClient(app)
    accounts.create_user(session, email=f"{prefix}-admin@example.com", password=PASSWORD, role="admin")
    member = accounts.create_user(session, email=f"{prefix}-member@example.com", password=PASSWORD, role="maintainer")
    admin_tok = client.post("/api/auth/login", json={"email": f"{prefix}-admin@example.com", "password": PASSWORD}).json()
    member_tok = client.post("/api/auth/login", json={"email": f"{prefix}-member@example.com", "password": PASSWORD}).json()
    admin = {"Authorization": "Bearer " + admin_tok["access_token"]}
    member_hdr = {"Authorization": "Bearer " + member_tok["access_token"]}
    for pid in (proj_a, proj_b):
        resp = client.post("/api/projects", json={"id": pid, "name": pid.title(), "root_path": f"/tmp/{pid}"},
                           headers=admin)
        assert resp.status_code == 201, resp.text
    accounts.set_membership(session, member.id, proj_a, "maintainer")
    yield {"db": session, "client": client, "admin": admin, "member": member_hdr,
           "prefix": prefix, "proj_a": proj_a, "proj_b": proj_b}
    session.rollback()
    _cleanup(session, prefix)
    session.close()


def _make_gateway_server(status: int, payload: Any):
    class _Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802
            if self.path == "/v1/metrics":
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(json.dumps(payload).encode())
                return
            self.send_response(404)
            self.end_headers()

        def log_message(self, *args: Any) -> None:
            return

    server = HTTPServer(("127.0.0.1", 0), _Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server


def test_fallback_chain_validation_rules(world) -> None:
    """Validate non-empty provider/model strings, dict shape, and max 10 entries."""
    client, admin, prefix, proj_a = world["client"], world["admin"], world["prefix"], world["proj_a"]
    base = {"name": f"{prefix}-val", "role_id": "developer", "model_route": {"provider": "nvidia", "model": "m1"},
            "token_budget": 100, "skill_ids": [], "project_id": proj_a}
    bad_chains = [
        [{"provider": "openai"}],
        [{"model": "gpt-4o"}],
        [{"provider": "   ", "model": "gpt-4o"}],
        [{"provider": "openai", "model": "  "}],
        [{"provider": 123, "model": "gpt-4o"}],
        [{"provider": "openai", "model": None}],
        ["not-an-object"],
        [{"provider": "openai", "model": f"m-{i}"} for i in range(11)],
    ]
    for chain in bad_chains:
        reply = client.post("/api/presets", json={**base, "fallback_chain": chain}, headers=admin)
        assert reply.status_code == 422, f"expected 422 for {chain}, got {reply.status_code}: {reply.text}"
        patch = client.put("/api/presets/pre_missing", json={"fallback_chain": chain}, headers=admin)
        assert patch.status_code == 422
    assert presets.validate_fallback_chain(None) is None
    assert presets.validate_fallback_chain([]) == []
    trimmed = presets.validate_fallback_chain([{"provider": " openai ", "model": " gpt-4o ", "tier": 2}])
    assert trimmed == [{"provider": "openai", "model": "gpt-4o", "tier": 2}]
    with pytest.raises(ValidationFailed):
        presets.create_preset(world["db"], name=f"{prefix}-svc-bad", role_id="dev", model_route={"model": "m"},
                              token_budget=10, skill_ids=[], project_id=proj_a,
                              fallback_chain=[{"provider": "", "model": "x"}])


def test_fallback_chain_preset_routes_and_view(world) -> None:
    """Presets expose fallback_chain forward-compatibly and persist it when column exists."""
    client, admin, prefix, proj_a = world["client"], world["admin"], world["prefix"], world["proj_a"]
    chain = [{"provider": "openai", "model": f"gpt-4o-{i}"} for i in range(10)]
    created = client.post("/api/presets", json={
        "name": f"{prefix}-chain", "role_id": "developer", "model_route": {"provider": "nvidia", "model": "nemotron"},
        "fallback_chain": chain, "token_budget": 500, "skill_ids": [], "project_id": proj_a,
    }, headers=admin)
    assert created.status_code == 201, created.text
    body = created.json()
    assert "fallback_chain" in body
    expected = chain if hasattr(Preset, "fallback_chain") else None
    assert body["fallback_chain"] == expected
    new_chain = [{"provider": "anthropic", "model": "claude-3-5-sonnet-latest"}]
    updated = client.put(f"/api/presets/{body['id']}", json={"fallback_chain": new_chain}, headers=admin)
    assert updated.status_code == 200 and updated.json()["version"] == 2
    assert updated.json()["fallback_chain"] == (new_chain if hasattr(Preset, "fallback_chain") else None)
    shown = client.get(f"/api/presets/{updated.json()['id']}", headers=admin)
    assert shown.status_code == 200 and "fallback_chain" in shown.json()
    history = client.get(f"/api/presets/{body['id']}/versions", headers=admin)
    assert history.status_code == 200 and len(history.json()) == 2
    fake_row = SimpleNamespace(
        id="pre_fake", name="fake", project_id=proj_a, role_id="dev",
        model_route_json={"provider": "nvidia"}, fallback_chain=new_chain,
        token_budget=100, version=1, created_by="op", created_at=datetime.now(timezone.utc),
    )
    assert presets.preset_view(world["db"], fake_row)["fallback_chain"] == new_chain


def test_daily_spend_cap_cents_schema_and_crud(world) -> None:
    """Validate daily_spend_cap_cents bounds and verify CRUD plus forward-compatible serialization."""
    assert ProjectIn(id="ok-1", name="Ok", root_path="/tmp/ok", daily_spend_cap_cents=0).daily_spend_cap_cents == 0
    assert ProjectPatch(daily_spend_cap_cents=MAX_CAP).daily_spend_cap_cents == MAX_CAP
    with pytest.raises(ValidationError):
        ProjectIn(id="bad-1", name="Bad", root_path="/tmp/bad", daily_spend_cap_cents=-1)
    with pytest.raises(ValidationError):
        ProjectPatch(daily_spend_cap_cents=MAX_CAP + 1)
    client, admin, prefix, proj_a = world["client"], world["admin"], world["prefix"], world["proj_a"]
    cap_id = f"{prefix}-cap"
    assert client.patch(f"/api/projects/{proj_a}", json={"daily_spend_cap_cents": -5},
                        headers=admin).status_code == 422
    assert client.patch(f"/api/projects/{proj_a}", json={"daily_spend_cap_cents": MAX_CAP + 1},
                        headers=admin).status_code == 422
    created = client.post("/api/projects", json={
        "id": cap_id, "name": "Cap", "root_path": f"/tmp/{cap_id}", "daily_spend_cap_cents": 2500,
    }, headers=admin)
    assert created.status_code == 201, created.text
    has_col = hasattr(Project, "daily_spend_cap_cents")
    assert "daily_spend_cap_cents" in created.json()
    assert created.json()["daily_spend_cap_cents"] == (2500 if has_col else None)
    patched = client.patch(f"/api/projects/{cap_id}", json={"daily_spend_cap_cents": 5000}, headers=admin)
    assert patched.status_code == 200
    assert patched.json()["daily_spend_cap_cents"] == (5000 if has_col else None)
    row = SimpleNamespace(
        id="p1", name="P1", description="", root_path="/tmp", mount_path="", status="active",
        autonomous=False, autonomy_mode="supervised", separation_of_duties=False, max_task_attempts=None,
        quality_rules=[], context_files=[], worktree_root="", network_name="", knowledge_partition="",
        env_vars={}, board={}, budget_cents=100, daily_spend_cap_cents=999, budget_spent_cents=0,
        archived_at=None, created_at=None, updated_at=None,
    )
    assert project_json(row, [])["daily_spend_cap_cents"] == 999


def _seed_usage(world: dict[str, Any]) -> None:
    db, p, proj_a, proj_b = world["db"], world["prefix"], world["proj_a"], world["proj_b"]
    t1 = datetime(2026, 1, 1, 10, 0, tzinfo=timezone.utc)
    t2 = datetime(2026, 1, 1, 11, 0, tzinfo=timezone.utc)
    db.add_all([
        Credential(id=f"{p}-c-nv", provider="nvidia", encrypted_secret="enc", masked_display="nv***"),
        Credential(id=f"{p}-c-gem", provider="gemini", encrypted_secret="enc", masked_display="gm***"),
        Credential(id=f"{p}-c-goo", provider="google", encrypted_secret="enc", masked_display="gg***"),
        CredentialPool(id=f"{p}-p1", project_id=proj_a, name="p1"),
        CredentialPool(id=f"{p}-p2", project_id=proj_a, name="p2"),
        CredentialPool(id=f"{p}-pb", project_id=proj_b, name="pb"),
    ])
    db.flush()
    db.add_all([
        CredentialPoolMember(pool_id=f"{p}-p1", credential_id=f"{p}-c-nv"),
        CredentialPoolMember(pool_id=f"{p}-p2", credential_id=f"{p}-c-nv"),
        CredentialPoolMember(pool_id=f"{p}-pb", credential_id=f"{p}-c-goo"),
        CredentialUsage(credential_id=f"{p}-c-nv", window_start=t1, requests=4, tokens=400, cost_cents=5),
        CredentialUsage(credential_id=f"{p}-c-nv", window_start=t2, requests=6, tokens=600, cost_cents=7),
        CredentialUsage(credential_id=f"{p}-c-gem", window_start=t1, requests=2, tokens=200, cost_cents=3),
        CredentialUsage(credential_id=f"{p}-c-goo", window_start=t1, requests=3, tokens=300, cost_cents=4),
    ])
    db.commit()


def test_provider_metrics_without_gateway_and_with_project_scope(world, monkeypatch) -> None:
    """Fall back cleanly to DB usage when gateway is unreachable or returns 404."""
    _seed_usage(world)
    client, admin, member = world["client"], world["admin"], world["member"]
    proj_a, proj_b = world["proj_a"], world["proj_b"]
    assert client.get("/api/orchestrator/provider-metrics").status_code == 401
    monkeypatch.setattr(settings, "gateway_url", "http://127.0.0.1:1")
    resp = client.get("/api/orchestrator/provider-metrics", headers=admin)
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["gateway_reachable"] is False
    by_prov = {item["provider"]: item for item in data["providers"]}
    assert by_prov["nvidia"] == {
        "provider": "nvidia", "requests": 10, "tokens": 1000, "cost_cents": 12,
        "avg_latency_ms": 0.0, "error_rate": 0.0, "latency_series": [], "error_series": [],
    }
    assert by_prov["google"]["requests"] == 5 and by_prov["google"]["tokens"] == 500
    assert by_prov["google"]["cost_cents"] == 7
    assert data["totals"] == {"requests": 15, "tokens": 1500, "cost_cents": 19}
    scoped = client.get(f"/api/orchestrator/provider-metrics?project_id={proj_a}", headers=member)
    assert scoped.status_code == 200
    scoped_map = {item["provider"]: item for item in scoped.json()["providers"]}
    assert list(scoped_map) == ["nvidia"] and scoped_map["nvidia"]["requests"] == 10
    assert client.get(f"/api/orchestrator/provider-metrics?project_id={proj_b}", headers=member).status_code == 403
    missing = _make_gateway_server(404, {"detail": "not found"})
    try:
        monkeypatch.setattr(settings, "gateway_url", f"http://127.0.0.1:{missing.server_port}")
        fb = client.get("/api/orchestrator/provider-metrics", headers=admin)
        assert fb.status_code == 200 and fb.json()["gateway_reachable"] is False
    finally:
        missing.shutdown()
        missing.server_close()


def test_provider_metrics_merges_gateway_list_and_dict_formats(world, monkeypatch) -> None:
    """Merge live gateway latency/error series in both list and dict payload shapes."""
    _seed_usage(world)
    client, admin = world["client"], world["admin"]
    list_payload = {
        "providers": [
            {"provider": "nvidia", "avg_latency_ms": 142.567, "error_rate": 0.05,
             "latency_series": [120, 165.1, "bad", True], "error_series": [0, 0.1]},
            {"provider": "openrouter", "requests": 7, "tokens": 700, "cost_cents": 2,
             "latency_series": [90, 110], "error_series": [0.0, 0.0]},
        ]
    }
    server_list = _make_gateway_server(200, list_payload)
    try:
        monkeypatch.setattr(settings, "gateway_url", f"http://127.0.0.1:{server_list.server_port}")
        resp = client.get("/api/orchestrator/provider-metrics", headers=admin)
        assert resp.status_code == 200, resp.text
        data = resp.json()
        assert data["gateway_reachable"] is True
        by_prov = {item["provider"]: item for item in data["providers"]}
        assert by_prov["nvidia"]["requests"] == 10
        assert by_prov["nvidia"]["avg_latency_ms"] == 142.57
        assert by_prov["nvidia"]["latency_series"] == [120.0, 165.1]
        assert by_prov["nvidia"]["error_series"] == [0.0, 0.1]
        assert by_prov["openrouter"]["requests"] == 7
        assert by_prov["openrouter"]["avg_latency_ms"] == 100.0
    finally:
        server_list.shutdown()
        server_list.server_close()
    dict_payload = {
        "providers": {
            "anthropic": {"latency_series": [100, 200], "error_series": [0.0, 0.2]},
        }
    }
    server_dict = _make_gateway_server(200, dict_payload)
    try:
        monkeypatch.setattr(settings, "gateway_url", f"http://127.0.0.1:{server_dict.server_port}")
        resp = client.get("/api/orchestrator/provider-metrics", headers=admin)
        assert resp.status_code == 200
        by_prov = {item["provider"]: item for item in resp.json()["providers"]}
        assert by_prov["anthropic"]["avg_latency_ms"] == 150.0
        assert by_prov["anthropic"]["error_rate"] == 0.1
    finally:
        server_dict.shutdown()
        server_dict.server_close()
