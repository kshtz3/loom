"""Property tests for token identity (Property 10, task 8.5) and IDE tool gating (Property 17, task 8.25).

Both run `dispatch_tool` against a local registry with recording handlers, so no network, Valkey or
database is involved.
"""
import dataclasses
import time
from typing import Any

import jwt
from hypothesis import HealthCheck, given, settings, strategies as st

from ide import exec_tools, tools as ide_tools
from lib import client as api_client
from lib.spec import TOOL_GROUPS, ToolSpec
from registry import dispatch_tool

SIGNING_KEY = "property-signing-key-not-a-real-secret-0123456789"
IDENT = st.text(alphabet="abcdefghijklmnopqrstuvwxyz0123456789-", min_size=1, max_size=12)
SETTINGS = settings(max_examples=150, deadline=None, suppress_health_check=[HealthCheck.too_slow])


class _NoRevocations:
    """Valkey stand-in that reports no revoked token."""

    def exists(self, key: str) -> int:
        return 0


def _token(agent: str, project: str, attempt: str, groups: list[str]) -> str:
    now = int(time.time())
    payload: dict[str, Any] = {
        "agent_id": agent, "project_id": project, "attempt_id": attempt, "tool_groups": groups,
        "jti": "jti-prop", "iat": now, "exp": now + 300, "purpose": "agent-session",
    }
    return jwt.encode(payload, SIGNING_KEY, algorithm="HS256")


def _call(registry: dict[str, ToolSpec], name: str, args: dict[str, Any], token: str) -> dict[str, Any]:
    return dispatch_tool(name, args, registry=registry, token=token, signing_key=SIGNING_KEY,
                         valkey_client=_NoRevocations())


# Feature: loom-platform, Property 10: Session-token identity always wins over request-body identity
@SETTINGS
@given(token_agent=IDENT, token_project=IDENT, token_attempt=IDENT,
       body_agent=IDENT, body_attempt=IDENT, body_project=IDENT)
def test_property_10_token_identity_wins_over_body_identity(
    token_agent: str, token_project: str, token_attempt: str,
    body_agent: str, body_attempt: str, body_project: str,
) -> None:
    """Feature: loom-platform, Property 10: Session-token identity always wins over request-body identity."""
    seen: list[dict[str, str]] = []

    def handler(agent_id: str, attempt_id: str, project_id: str) -> dict[str, str]:
        seen.append({"agent_id": agent_id, "attempt_id": attempt_id, "project_id": project_id})
        return seen[-1]

    spec = ToolSpec("echo.identity", "tasks", "Echo the resolved identity.", {"type": "object"}, "low", handler)
    registry = {spec.name: spec}
    token = _token(token_agent, token_project, token_attempt, ["tasks"])
    reply = _call(registry, spec.name,
                  {"agent_id": body_agent, "attempt_id": body_attempt, "project_id": body_project}, token)
    if body_project != token_project:
        assert reply["data"] is None and reply["error"]["code"] == "cross_project_forbidden"
        assert seen == []
        return
    assert reply["error"] is None
    assert seen == [{"agent_id": token_agent, "attempt_id": token_attempt, "project_id": token_project}]


def _ide_registry(calls: list[str]) -> dict[str, ToolSpec]:
    """Every IDE tool with its handler replaced by one that records that the effect ran."""
    registry: dict[str, ToolSpec] = {}
    for spec in (*ide_tools.EDITOR_QUALITY_BROWSER_TOOLS, *exec_tools.TERMINAL_TESTS_BUILD_TOOLS):
        def handler(project_id: str | None = None, _name: str = spec.name, **_rest: Any) -> dict[str, str]:
            calls.append(_name)
            return {"ran": _name}

        registry[spec.name] = dataclasses.replace(spec, handler=handler)
    return registry


# Feature: loom-platform, Property 17: IDE tool calls never bypass Session_Token project scope or Risk_Class approval gating
@SETTINGS
@given(groups=st.lists(st.sampled_from(TOOL_GROUPS), unique=True, max_size=len(TOOL_GROUPS)),
       tool_index=st.integers(min_value=0, max_value=1000), project=IDENT, other=IDENT, same_project=st.booleans())
def test_property_17_ide_tools_follow_group_and_project_scope(
    groups: list[str], tool_index: int, project: str, other: str, same_project: bool,
) -> None:
    """Feature: loom-platform, Property 17: IDE tool calls never bypass Session_Token project scope or Risk_Class approval gating."""
    calls: list[str] = []
    registry = _ide_registry(calls)
    spec = list(registry.values())[tool_index % len(registry)]
    target_project = project if same_project else f"{other}-x"
    reply = _call(registry, spec.name, {"project_id": target_project}, _token("agent-1", project, "attempt-1", groups))
    permitted = spec.group in groups and target_project == project
    assert (reply["error"] is None) == permitted
    assert (calls == [spec.name]) == permitted
    if not permitted:
        assert calls == []


# Feature: loom-platform, Property 17: IDE tool calls never bypass Session_Token project scope or Risk_Class approval gating
@SETTINGS
@given(project=IDENT, command=st.text(alphabet="abcdefgh ", min_size=1, max_size=20).filter(lambda c: c.strip()),
       port=st.integers(min_value=1, max_value=65535))
def test_property_17_high_risk_effect_waits_for_an_approval(project: str, command: str, port: int) -> None:
    """Feature: loom-platform, Property 17: IDE tool calls never bypass Session_Token project scope or Risk_Class approval gating."""
    endpoints: list[str] = []
    original = api_client.call

    def fake_call(method: str, path: str, payload: Any = None, **_rest: Any) -> dict[str, Any]:
        endpoints.append(path)
        return {"id": "apr-1", "status": "pending"}

    api_client.call = fake_call  # type: ignore[assignment]
    try:
        spec = next(s for s in exec_tools.TERMINAL_TESTS_BUILD_TOOLS if s.name == "build_run.start_app")
        registry = {spec.name: spec}
        token = _token("agent-1", project, "attempt-1", ["build_run"])
        reply = _call(registry, spec.name, {"command": command, "port": port}, token)
        assert reply["error"] is None and reply["data"]["status"] == "approval_required"
        assert "/api/build-run/start" not in endpoints
        assert endpoints == ["/api/approvals"]
        _call(registry, spec.name, {"command": command, "port": port, "approval_id": "apr-1"}, token)
        assert endpoints[-1] == "/api/build-run/start"
    finally:
        api_client.call = original  # type: ignore[assignment]
