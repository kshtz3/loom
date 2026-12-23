"""Tests for multi-provider routing, workflows CRUD/run, extended ChatIn, and open-local projects."""
from __future__ import annotations

import uuid
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete

from config import settings
from credentials import crypto
from lib.db import SessionLocal
from lib.schemas import ChatIn
from main import app
from models.comms import ChatMessage, Event
from models.credential import Credential
from models.identity import User
from models.project import Project
from models.system import Setting
from orchestrator import chat, llm, llm_fallback
from rbac import accounts

PASSWORD = "correct-horse-battery"


@pytest.fixture
def world(monkeypatch: pytest.MonkeyPatch):
    """Create an isolated admin session, clean records created by this test module."""
    monkeypatch.setattr(settings, "encryption_key", "test-key-M23-0123456789abcdef")
    if hasattr(settings, "nvidia_api_key"):
        monkeypatch.setattr(settings, "nvidia_api_key", "")
    monkeypatch.setattr(llm.killswitch, "require_open", lambda *args, **kwargs: None)
    llm.reset_ollama_cooldown()
    tag = uuid.uuid4().hex[:8]
    email = f"m23-{tag}@example.com"
    session = SessionLocal()
    user = accounts.create_user(session, email=email, password=PASSWORD, role="admin")
    client = TestClient(app)
    login = client.post("/api/auth/login", json={"email": email, "password": PASSWORD})
    assert login.status_code == 200, login.text
    headers = {"Authorization": f"Bearer {login.json()['access_token']}"}
    created_projects: list[str] = []
    created_creds: list[str] = []
    created_settings: list[str] = []
    try:
        yield {
            "db": session,
            "client": client,
            "headers": headers,
            "user": user,
            "tag": tag,
            "projects": created_projects,
            "creds": created_creds,
            "settings": created_settings,
        }
    finally:
        session.rollback()
        for pid in created_projects:
            session.execute(delete(ChatMessage).where(ChatMessage.project_id == pid))
            session.execute(delete(Event).where(Event.project_id == pid))
            session.execute(delete(Setting).where(Setting.key == f"workflows:{pid}"))
            session.execute(delete(Project).where(Project.id == pid))
        session.execute(delete(ChatMessage).where(ChatMessage.project_id.is_(None)))
        for cid in created_creds:
            session.execute(delete(Credential).where(Credential.id == cid))
        for skey in created_settings:
            session.execute(delete(Setting).where(Setting.key == skey))
        session.execute(delete(User).where(User.id == user.id))
        session.commit()
        session.close()
        llm.reset_ollama_cooldown()


def _seed_credential(world: dict[str, Any], provider: str, fake_secret: str) -> str:
    cid = f"m23-cred-{provider}-{world['tag']}"
    db = world["db"]
    db.add(Credential(
        id=cid,
        provider=provider,
        encrypted_secret=crypto.encrypt(fake_secret),
        masked_display="****0000",
    ))
    db.commit()
    world["creds"].append(cid)
    return cid


def _seed_project(world: dict[str, Any], root_path: Path, suffix: str = "main") -> str:
    pid = f"m23-{suffix}-{world['tag']}"
    db = world["db"]
    db.add(Project(id=pid, name=f"M23 {suffix}", root_path=str(root_path), status="active"))
    db.commit()
    world["projects"].append(pid)
    return pid


def test_provider_catalog_and_models_offline_fallback(world: dict[str, Any], monkeypatch: pytest.MonkeyPatch) -> None:
    fake_nvidia = "fake-nvidia-token-value-1"
    fake_google = "fake-google-token-value-2"
    fake_copilot = "fake-copilot-token-value-3"
    fake_kiro = "fake-kiro-token-value-4"
    _seed_credential(world, "nvidia", fake_nvidia)
    _seed_credential(world, "gemini", fake_google)
    _seed_credential(world, "github_copilot", fake_copilot)
    _seed_credential(world, "kiro", fake_kiro)

    res = world["client"].get("/api/orchestrator/providers", headers=world["headers"])
    assert res.status_code == 200, res.text
    body = res.json()
    raw_text = res.text
    for secret in (fake_nvidia, fake_google, fake_copilot, fake_kiro):
        assert secret not in raw_text

    by_id = {p["id"]: p for p in body["providers"]}
    assert {"nvidia", "google", "github_copilot", "kiro", "ollama"} <= set(by_id)
    for pid in ("nvidia", "google", "github_copilot", "kiro"):
        assert by_id[pid]["configured"] is True
        assert by_id[pid]["credential_count"] >= 1
        assert by_id[pid]["models"]
    assert by_id["ollama"]["default_model"]
    assert body["active_model"]
    assert body["active_provider"] in by_id

    def offline_get(url: str, **kwargs):
        raise httpx.ConnectError("Ollama offline")

    monkeypatch.setattr(httpx, "get", offline_get)
    models_res = world["client"].get("/api/orchestrator/models", headers=world["headers"])
    assert models_res.status_code == 200, models_res.text
    model_rows = models_res.json()
    assert model_rows
    providers_seen = {m.get("provider") for m in model_rows}
    assert {"nvidia", "google", "github_copilot", "kiro"} <= providers_seen


def test_models_returns_empty_when_ollama_down_and_no_remote_keys(
    world: dict[str, Any], monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(httpx, "get", lambda *a, **kw: (_ for _ in ()).throw(httpx.ConnectError("offline")))
    monkeypatch.setattr(llm_fallback, "provider_catalog", lambda db, pid=None: [
        {"id": "ollama", "label": "Local Ollama", "configured": True, "models": ["qwen2.5:7b"]},
    ])
    res = world["client"].get("/api/orchestrator/models", headers=world["headers"])
    assert res.status_code == 200
    assert res.json() == []


def test_workflows_crud_and_run_route(
    world: dict[str, Any], tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    wf_dir = tmp_path / ".agents" / "workflows"
    wf_dir.mkdir(parents=True)
    (wf_dir / "release-check.md").write_text(
        "---\nname: Release Check\nslash: /release\nmode: plan\ndescription: Pre-release checks\n---\n"
        "1. Run unit tests\n2. Verify OpenAPI\n",
        encoding="utf-8",
    )
    pid = _seed_project(world, tmp_path, "wf")
    _seed_credential(world, "nvidia", "fake-wf-nvidia-token")

    listed = world["client"].get(f"/api/orchestrator/workflows?project_id={pid}", headers=world["headers"])
    assert listed.status_code == 200, listed.text
    wf_ids = {w["id"] for w in listed.json()}
    assert {"spec-driven-pipeline", "bugfix-and-regression", "release-check"} <= wf_ids

    saved = world["client"].post(
        "/api/orchestrator/workflows",
        headers=world["headers"],
        json={
            "project_id": pid,
            "name": "API Smoke Check",
            "description": "Check all API routes",
            "prompt_template": "Smoke check target: {input}",
            "steps": ["Hit /health", "Verify status codes"],
            "mode": "plan",
        },
    )
    assert saved.status_code == 200, saved.text
    wf_id = saved.json()["id"]
    assert wf_id == "api-smoke-check"
    assert saved.json()["source"] == "custom"

    captured: dict[str, Any] = {}

    def fake_post(url: str, **kwargs):
        captured["url"] = url
        captured["json"] = kwargs.get("json", {})
        return httpx.Response(
            200,
            json={
                "model": "nvidia/nemotron-3.5-super-vl-120b-a12b",
                "choices": [{"message": {"content": "Plan ready."}}],
                "usage": {"prompt_tokens": 22, "completion_tokens": 11},
            },
            request=httpx.Request("POST", url),
        )

    monkeypatch.setattr(httpx, "post", fake_post)
    ran = world["client"].post(
        f"/api/orchestrator/workflows/{wf_id}/run",
        headers=world["headers"],
        json={"project_id": pid, "input": "payments router", "provider": "nvidia"},
    )
    assert ran.status_code == 200, ran.text
    payload = ran.json()
    assert payload["reply"] == "Plan ready."
    assert payload["workflow_triggered"] == wf_id
    assert payload["mode"] == "plan"
    assert payload["provider"] == "nvidia"
    assert payload["usage"] == {"input_tokens": 22, "output_tokens": 11, "total_tokens": 33}
    user_turn = captured["json"]["messages"][-1]["content"]
    assert "Smoke check target: payments router" in user_turn
    assert "Hit /health" in user_turn

    deleted = world["client"].delete(
        f"/api/orchestrator/workflows/{wf_id}?project_id={pid}",
        headers=world["headers"],
    )
    assert deleted.status_code == 200 and deleted.json()["deleted"] is True
    missing = world["client"].delete(
        f"/api/orchestrator/workflows/does-not-exist?project_id={pid}",
        headers=world["headers"],
    )
    assert missing.status_code == 200 and missing.json()["deleted"] is False


def _write_mention_fixtures(tmp_path: Path) -> None:
    src = tmp_path / "src"
    src.mkdir()
    (src / "safe.py").write_text("VALUE = 42\n" + ("# pad\n" * 600), encoding="utf-8")
    (tmp_path / ".env").write_text("TOP_SECRET=do-not-leak\n", encoding="utf-8")
    (tmp_path / "huge.txt").write_text("A" * 300_000, encoding="utf-8")
    (tmp_path / "bin.dat").write_bytes(b"abc\x00def")


def _gemini_fake_post(captured: dict[str, Any]):
    def _post(url: str, **kwargs):
        captured["url"] = url
        captured["json"] = kwargs.get("json", {})
        return httpx.Response(
            200,
            json={
                "modelVersion": "gemini-2.5-pro",
                "candidates": [{"content": {"parts": [
                    {"thought": True, "text": "Checking workspace context."},
                    {"text": "Safe answer."},
                ]}}],
                "usageMetadata": {"promptTokenCount": 40, "candidatesTokenCount": 12},
            },
            request=httpx.Request("POST", url),
        )
    return _post


def test_extended_chat_in_gemini_reasoning_and_safe_file_mentions(
    world: dict[str, Any], tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    _write_mention_fixtures(tmp_path)
    pid = _seed_project(world, tmp_path, "chat")
    _seed_credential(world, "google", "fake-gemini-key-m23")

    backward = ChatIn(project_id=pid, message="hello")
    assert backward.mode == "agent" and backward.max_tokens == 4096
    bad = world["client"].post(
        "/api/orchestrator/chat",
        headers=world["headers"],
        json={"project_id": pid, "message": "hi", "mode": "invalid-mode"},
    )
    assert bad.status_code == 422

    captured: dict[str, Any] = {}
    monkeypatch.setattr(httpx, "post", _gemini_fake_post(captured))
    res = world["client"].post(
        "/api/orchestrator/chat",
        headers=world["headers"],
        json={
            "project_id": pid,
            "message": "Inspect @file:src/safe.py @file:.env @file:../outside.txt @file:huge.txt @file:bin.dat",
            "provider": "gemini",
            "model": "gemini-2.5-pro",
            "mode": "plan",
            "reasoning_effort": "high",
            "temperature": 0.2,
            "max_tokens": 1024,
            "mentions": ["@architect", "@file:src/safe.py"],
            "attachments": [{"name": "note.txt", "content": "inline hint"}],
            "ai_settings": {"num_ctx": 16384},
        },
    )
    assert res.status_code == 200, res.text
    out = res.json()
    assert out["reply"] == "Safe answer." and out["provider"] == "google" and out["model"] == "gemini-2.5-pro"
    assert out["reasoning"] == "Checking workspace context." and out["mode"] == "plan"
    assert out["reasoning_effort"] == "high"
    assert out["usage"] == {"input_tokens": 40, "output_tokens": 12, "total_tokens": 52}
    assert any(t["name"] == "workspace.read_mention" and t["path"] == "src/safe.py" for t in out["tool_calls"])
    assert "generativelanguage.googleapis.com" in captured["url"]
    assert captured["json"]["generationConfig"]["thinkingConfig"] == {"thinkingBudget": 8192}
    assert captured["json"]["generationConfig"]["maxOutputTokens"] == 1024
    sys_text = captured["json"]["systemInstruction"]["parts"][0]["text"]
    assert "MODE=plan:" in sys_text and "VALUE = 42" in sys_text and "inline hint" in sys_text
    assert "do-not-leak" not in sys_text and "AAAA" not in sys_text

    hist = world["client"].get(f"/api/orchestrator/chat?project_id={pid}", headers=world["headers"])
    assert hist.status_code == 200, hist.text
    rows = hist.json()
    assert len(rows) == 2
    for key in ("metadata", "provider", "model", "reasoning", "tool_calls", "workflow_id", "latency_ms", "mode"):
        assert key in rows[-1]


def test_slash_command_workflow_expansion_and_kiro_copilot_passthrough(
    world: dict[str, Any], tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    pid = _seed_project(world, tmp_path, "slash")
    _seed_credential(world, "nvidia", "fake-nv-slash-token")
    _seed_credential(world, "kiro", "fake-kiro-token")
    _seed_credential(world, "github_copilot", "fake-gh-token")
    calls: list[tuple[str, dict[str, Any]]] = []

    def fake_post(url: str, **kwargs):
        calls.append((url, kwargs.get("json", {})))
        if "anthropic.com" in url:
            return httpx.Response(
                200,
                json={
                    "model": "claude-3-7-sonnet-latest",
                    "content": [
                        {"type": "thinking", "thinking": "Inspecting auth flow"},
                        {"type": "text", "text": "Kiro reply"},
                    ],
                    "usage": {"input_tokens": 10, "output_tokens": 5},
                },
                request=httpx.Request("POST", url),
            )
        return httpx.Response(
            200,
            json={
                "model": kwargs["json"]["model"],
                "choices": [{"message": {"content": "<think>Step 1</think>\nFinal fix"}}],
                "usage": {"prompt_tokens": 12, "completion_tokens": 6},
            },
            request=httpx.Request("POST", url),
        )

    monkeypatch.setattr(httpx, "post", fake_post)
    nv = chat.reply(world["db"], pid, "/fix broken login", provider="nvidia")
    assert nv["workflow_triggered"] == "bugfix-and-regression"
    assert nv["reasoning"] == "Step 1"
    assert nv["reply"] == "Final fix"
    assert "Diagnose and fix root cause" in calls[0][1]["messages"][-1]["content"]

    kiro = chat.reply(world["db"], pid, "audit gates", provider="kiro", reasoning_effort="high")
    assert kiro["provider"] == "kiro"
    assert kiro["reasoning"] == "Inspecting auth flow"
    assert calls[1][1]["thinking"]["type"] == "enabled"

    gh = chat.reply(world["db"], pid, "check diff", provider="github_copilot", reasoning_effort="xhigh")
    assert gh["provider"] == "github_copilot"
    assert calls[2][1]["reasoning_effort"] == "high"
    assert "models.inference.ai.azure.com" in calls[2][0]


def test_open_local_project_creates_matches_and_validates(world: dict[str, Any], tmp_path: Path) -> None:
    repo_dir = tmp_path / f"LocalApp-{world['tag']}"
    (repo_dir / ".git").mkdir(parents=True)
    dup_dir = tmp_path / "nested" / f"LocalApp-{world['tag']}"
    dup_dir.mkdir(parents=True)
    file_path = tmp_path / "not-a-dir.txt"
    file_path.write_text("hi", encoding="utf-8")

    empty_res = world["client"].post("/api/projects/open-local", headers=world["headers"], json={"path": "   "})
    assert empty_res.status_code == 422
    file_res = world["client"].post("/api/projects/open-local", headers=world["headers"], json={"path": str(file_path)})
    assert file_res.status_code == 422

    first = world["client"].post(
        "/api/projects/open-local", headers=world["headers"], json={"path": str(repo_dir)},
    )
    assert first.status_code == 200, first.text
    f_body = first.json()
    assert f_body["created"] is True
    assert f_body["readiness"]["workspace_ready"] is True
    assert f_body["readiness"]["git_ready"] is True
    pid_1 = f_body["project"]["id"]
    world["projects"].append(pid_1)

    again = world["client"].post(
        "/api/projects/open-local", headers=world["headers"], json={"path": f"{repo_dir}/"},
    )
    assert again.status_code == 200, again.text
    assert again.json()["created"] is False
    assert again.json()["project"]["id"] == pid_1

    second = world["client"].post(
        "/api/projects/open-local", headers=world["headers"], json={"path": str(dup_dir)},
    )
    assert second.status_code == 200, second.text
    pid_2 = second.json()["project"]["id"]
    world["projects"].append(pid_2)
    assert second.json()["created"] is True
    assert pid_2 != pid_1
    assert pid_2.startswith(pid_1)
