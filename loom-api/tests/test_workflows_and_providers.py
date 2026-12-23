"""Unit tests for M23 multi-provider routing (Gemini, Kiro, Copilot, Nemotron) and workflows."""
from __future__ import annotations

import uuid

import httpx

from lib.db import session_scope
from orchestrator import llm, llm_fallback, workflows


def test_builtin_and_workspace_workflow_expansion() -> None:
    items = workflows.list_workflows(None, None)
    ids = {w["id"] for w in items}
    assert {"spec-driven-pipeline", "swarm-parallel-build", "verify-four-gates", "bugfix-and-regression", "security-isolation-audit"} <= ids
    wf = workflows.get_workflow(None, None, "/fix")
    expanded = workflows.expand_workflow_prompt(wf, "Explorer showing flat list")
    assert "Explorer showing flat list" in expanded and "Workflow steps:" in expanded


def test_custom_workflow_save_and_delete_roundtrip() -> None:
    pid = f"p-wf-{uuid.uuid4().hex[:6]}"
    with session_scope() as db:
        saved = workflows.save_workflow(
            db,
            pid,
            workflow_id="release-gate",
            name="Release Gate",
            description="Run pre-release checks",
            slash_command="/release-gate",
            steps=["Run hygiene", "Run pytest"],
            prompt_template="Verify {input} before tagging release.",
            mode="plan",
            actor="test",
        )
        assert saved["slash_command"] == "/release-gate"
        listed = workflows.list_workflows(db, pid)
        assert any(w["id"] == "release-gate" for w in listed)
        assert workflows.delete_workflow(db, pid, "release-gate", actor="test") is True
        assert workflows.delete_workflow(db, pid, "release-gate", actor="test") is False


def test_explicit_provider_routes_gemini_kiro_and_copilot(monkeypatch) -> None:
    seen: list[tuple[str, str, dict]] = []

    def fake_post(url: str, **kwargs):
        seen.append((url, kwargs.get("params", {}).get("key", ""), dict(kwargs.get("json") or {})))
        if "generativelanguage.googleapis.com" in url:
            return httpx.Response(
                200,
                json={
                    "modelVersion": "gemini-2.5-pro",
                    "candidates": [{"content": {"parts": [{"text": "plan trace", "thought": True}, {"text": "Gemini reply"}]}}],
                    "usageMetadata": {"promptTokenCount": 10, "candidatesTokenCount": 5},
                },
                request=httpx.Request("POST", url),
            )
        if "api.anthropic.com" in url:
            return httpx.Response(
                200,
                json={
                    "model": "claude-3-7-sonnet-latest",
                    "content": [{"type": "thinking", "thinking": "Kiro chain"}, {"type": "text", "text": "Kiro reply"}],
                    "usage": {"input_tokens": 12, "output_tokens": 8},
                },
                request=httpx.Request("POST", url),
            )
        return httpx.Response(
            200,
            json={
                "model": "gpt-4.1",
                "choices": [{"message": {"content": "<think>deep thought</think>Copilot reply"}}],
                "usage": {"prompt_tokens": 11, "completion_tokens": 7},
            },
            request=httpx.Request("POST", url),
        )

    monkeypatch.setattr(httpx, "post", fake_post)
    monkeypatch.setattr(llm.killswitch, "require_open", lambda *a, **kw: None)
    monkeypatch.setattr(
        llm_fallback,
        "resolve_provider_credential",
        lambda _pid, prov: (llm_fallback.canonical_provider(prov), "secret-token-for-test-012345"),
    )

    g = llm.chat("gemini-2.5-pro", [{"role": "user", "content": "hi"}], provider="gemini", reasoning_effort="high")
    assert g.content == "Gemini reply" and g.provider == "google" and g.reasoning == "plan trace"

    k = llm.chat("claude-3-7-sonnet-latest", [{"role": "user", "content": "hi"}], provider="kiro", reasoning_effort="high")
    assert k.content == "Kiro reply" and k.provider == "kiro" and k.reasoning == "Kiro chain"

    c = llm.chat("gpt-4.1", [{"role": "user", "content": "hi"}], provider="copilot", reasoning_effort="xhigh")
    assert c.content == "Copilot reply" and c.provider == "github_copilot" and c.reasoning == "deep thought"
    assert seen[-1][2]["reasoning_effort"] == "high"


def test_gateway_credential_resolve_supports_provider_aliases(monkeypatch) -> None:
    from credentials import resolve
    from credentials.selection import Candidate

    pool = [Candidate(id="cred-google-1", provider="google", budget_cents=5000)]
    monkeypatch.setattr(resolve.service, "project_candidates", lambda _db, _pid, _now=None: pool)

    class _FakeRow:
        id = "cred-google-1"
        provider = "google"
        encrypted_secret = b"enc"

    class _FakeDb:
        def get(self, _model, _id):
            return _FakeRow()

    monkeypatch.setattr(resolve.crypto, "decrypt", lambda _raw: "AIza-fake-gemini-key")
    found = resolve.resolve(_FakeDb(), "proj-1", "gemini")
    assert found == {
        "id": "cred-google-1",
        "provider": "google",
        "secret": "AIza-fake-gemini-key",
    }
