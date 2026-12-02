"""Tests for Global Orchestrator API-key fallback when Ollama is unreachable."""
from __future__ import annotations

from types import SimpleNamespace

import httpx

from orchestrator import llm, llm_fallback


def test_llm_chat_falls_back_to_nvidia_credential(monkeypatch) -> None:
    def fake_post(url: str, **kwargs):
        if "/api/chat" in url:
            raise httpx.ConnectError("Network is unreachable")
        assert url == "https://integrate.api.nvidia.com/v1/chat/completions"
        assert kwargs["headers"]["Authorization"] == "Bearer nvapi-test-secret"
        resp = httpx.Response(
            200,
            json={"choices": [{"message": {"content": "BRD generated via Nemotron"}}]},
            request=httpx.Request("POST", url),
        )
        return resp

    monkeypatch.setattr(llm_fallback, "resolve_fallback_credential", lambda pid: ("nvidia", "nvapi-test-secret"))
    monkeypatch.setattr(httpx, "post", fake_post)
    monkeypatch.setattr(llm.killswitch, "require_open", lambda *args, **kwargs: None)

    result = llm.chat("qwen2.5:7b", [{"role": "user", "content": "/brd"}], project_id="proj-1")
    assert result.content == "BRD generated via Nemotron"
    assert result.model == llm_fallback.DEFAULT_MODELS["nvidia"]


def test_llm_chat_json_strips_fences_from_fallback(monkeypatch) -> None:
    def fake_post(url: str, **kwargs):
        if "/api/chat" in url:
            raise httpx.ConnectError("Ollama offline")
        return httpx.Response(
            200,
            json={"choices": [{"message": {"content": "```json\n{\"summary\": \"ok\", \"tasks\": []}\n```"}}]},
            request=httpx.Request("POST", url),
        )

    monkeypatch.setattr(llm_fallback, "resolve_fallback_credential", lambda pid: ("nvidia", "nvapi-test-secret"))
    monkeypatch.setattr(httpx, "post", fake_post)
    monkeypatch.setattr(llm.killswitch, "require_open", lambda *args, **kwargs: None)

    data, result = llm.chat_json("qwen2.5:7b", [{"role": "user", "content": "plan"}], {"type": "object"})
    assert data == {"summary": "ok", "tasks": []}
    assert result.model == llm_fallback.DEFAULT_MODELS["nvidia"]


def test_llm_health_reports_fallback_provider_when_ollama_down(monkeypatch) -> None:
    monkeypatch.setattr(llm, "list_models", lambda: (_ for _ in ()).throw(llm.OrchestratorUnavailable("down")))
    monkeypatch.setattr(llm_fallback, "resolve_fallback_credential", lambda pid: ("nvidia", "nvapi-test-secret"))

    status = llm.health("qwen2.5:7b")
    assert status["reachable"] is True
    assert status["fallback_provider"] == "nvidia"
    assert status["model"] == llm_fallback.DEFAULT_MODELS["nvidia"]
