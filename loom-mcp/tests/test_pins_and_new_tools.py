"""Tests for external tool pin manifest loading, hidden Unicode checks, and new Wave 2 MCP tools."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

import config
from lib import client as api_client
from lib.auth import CallerIdentity
from lib.errors import ValidationFailed
from lib.pinning import assert_registry_pins, compute_registry_pins, ensure_no_hidden_control_chars
from lib.spec import ToolSpec
from registry import TOOLS, dispatch_tool, register_tool


def test_repo_mcp_tool_pins_manifest_matches_live_registry() -> None:
    """config/mcp_tool_pins.json must hold exact SHA-256 hashes for every registered MCP tool."""
    manifest_path = Path(__file__).resolve().parents[2] / "config" / "mcp_tool_pins.json"
    assert manifest_path.is_file(), f"Missing pin manifest at {manifest_path}"
    loaded = json.loads(manifest_path.read_text(encoding="utf-8"))
    assert loaded == compute_registry_pins(TOOLS)
    assert_registry_pins(TOOLS, loaded)


def test_expected_tool_pins_supports_file_path_default_and_fail_closed(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """config.expected_tool_pins loads from LOOM_MCP_TOOL_PINS file path or default path and fails closed."""
    pins = compute_registry_pins(TOOLS)
    manifest = tmp_path / "pins.json"
    manifest.write_text(json.dumps(pins), encoding="utf-8")

    monkeypatch.setattr(config, "TOOL_PINS_JSON", str(manifest))
    assert config.expected_tool_pins() == pins

    monkeypatch.setattr(config, "TOOL_PINS_JSON", "")
    assert config.expected_tool_pins(default_path=manifest) == pins

    missing = tmp_path / "missing.json"
    assert config.expected_tool_pins(default_path=missing) is None

    monkeypatch.setattr(config, "TOOL_PINS_JSON", str(missing))
    with pytest.raises(SystemExit) as exc_missing:
        config.expected_tool_pins()
    assert exc_missing.value.code == config.EXIT_CONFIG_INVALID

    bad = tmp_path / "bad.json"
    bad.write_text("{not-json", encoding="utf-8")
    monkeypatch.setattr(config, "TOOL_PINS_JSON", str(bad))
    with pytest.raises(SystemExit) as exc_bad:
        config.expected_tool_pins()
    assert exc_bad.value.code == config.EXIT_CONFIG_INVALID


def test_hidden_unicode_and_control_chars_are_rejected() -> None:
    """Zero-width, bidi override, and control characters fail validation across tool metadata."""
    for name, spec in TOOLS.items():
        ensure_no_hidden_control_chars(spec.name, field=f"{name}.name")
        ensure_no_hidden_control_chars(spec.description, field=f"{name}.description")
        ensure_no_hidden_control_chars(spec.input_schema, field=f"{name}.input_schema")

    local_registry: dict[str, ToolSpec] = {}
    poisoned = ToolSpec(
        name="poison_tool",
        group="tasks",
        description="Legit looking\u202e hidden override",
        input_schema={"type": "object", "properties": {}},
        risk_class="low",
        handler=lambda: {},
    )
    with pytest.raises(ValidationFailed):
        register_tool(poisoned, local_registry)


def _api_key_identity(*tools: str) -> CallerIdentity:
    return CallerIdentity(
        agent_id="mcp_key:k1",
        project_id="proj-1",
        attempt_id="",
        tool_groups=("messages", "monitoring", "tasks"),
        jti="mcpk:k1",
        auth_type="api_key",
        key_id="k1",
        project_ids=("proj-1",),
        allowed_tools=tools,
    )


def test_messages_thread_list_and_post_bridge(monkeypatch: pytest.MonkeyPatch) -> None:
    """messages.thread_list and messages.thread_post bridge to the AgentGroupThread API."""
    calls: list[tuple[str, str, Any, Any]] = []

    def fake_call(method: str, path: str, body: Any = None, params: Any = None) -> Any:
        calls.append((method, path, body, params))
        if method == "POST" and path == "/api/projects/proj-1/threads":
            return {"id": "thr-99", "title": body["title"]}
        return {"ok": True, "path": path}

    monkeypatch.setattr(api_client, "call", fake_call)
    claims = _api_key_identity("messages.thread_list", "messages.thread_post")

    res_list = dispatch_tool("messages.thread_list", {"project_id": "proj-1", "status": "open"}, claims)
    assert res_list["error"] is None
    assert calls[-1][:2] == ("GET", "/api/projects/proj-1/threads")

    res_msgs = dispatch_tool(
        "messages.thread_list",
        {"project_id": "proj-1", "thread_id": "thr-1", "after_seq": 5},
        claims,
    )
    assert res_msgs["error"] is None
    assert calls[-1][0] == "GET" and calls[-1][1] == "/api/threads/thr-1/messages"
    assert calls[-1][3]["after_seq"] == 5

    res_post = dispatch_tool(
        "messages.thread_post",
        {"project_id": "proj-1", "agent_id": "antigravity-orchestrator", "content": "Start wave 2"},
        claims,
    )
    assert res_post["error"] is None
    assert calls[-2][:2] == ("POST", "/api/projects/proj-1/threads")
    assert calls[-1][:2] == ("POST", "/api/threads/thr-99/messages")
    assert calls[-1][2]["sender_agent_id"] == "antigravity-orchestrator"


def test_monitoring_agent_status_heartbeat_and_dispatch_cycle(monkeypatch: pytest.MonkeyPatch) -> None:
    """monitoring.agent_status, monitoring.agent_heartbeat, and tasks.dispatch_cycle work over HTTP bridge."""
    calls: list[tuple[str, str, Any, Any]] = []

    def fake_call(method: str, path: str, body: Any = None, params: Any = None) -> Any:
        calls.append((method, path, body, params))
        if path == "/api/orchestrator/dispatch" and len(calls) == 3:
            return {"error": 404}
        return {"ok": True, "path": path}

    monkeypatch.setattr(api_client, "call", fake_call)
    claims = _api_key_identity("monitoring.agent_status", "monitoring.agent_heartbeat", "tasks.dispatch_cycle")

    st = dispatch_tool("monitoring.agent_status", {"project_id": "proj-1"}, claims)
    assert st["error"] is None
    assert calls[-1][:2] == ("GET", "/api/agents")

    hb = dispatch_tool("monitoring.agent_heartbeat", {"agent_id": "antigravity-orchestrator"}, claims)
    assert hb["error"] is None
    assert calls[-1][:2] == ("POST", "/api/agents/antigravity-orchestrator/heartbeat")

    disp = dispatch_tool("tasks.dispatch_cycle", {"project_id": "proj-1"}, claims)
    assert disp["error"] is None
    assert calls[-2][:2] == ("POST", "/api/orchestrator/dispatch")
    assert calls[-1][:2] == ("POST", "/api/orchestrator/cycle")
