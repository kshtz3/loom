"""Tests for Layer 1 McpApiKey authentication, project_ids/allowed_tools scopes, rate limits, and pinning."""
import asyncio
import importlib
import json
import sys
import types
from typing import Any

import pytest

from lib import client as api_client
from lib.auth import CallerIdentity, verify_caller_token
from lib.errors import AuthenticationError, RateLimitExceededError, ToolGroupUnauthorizedError, ValidationFailed
from lib.http_security import StreamableHTTPSecurityMiddleware
from lib.pinning import assert_registry_pins, compute_registry_pins
from lib.spec import ToolSpec
from registry import TOOLS, authorize_tool_call, dispatch_tool, list_tools_for_caller

RESOURCE_URI = "http://loom-mcp:8001/mcp"
METADATA_URL = "http://loom-mcp:8001/.well-known/oauth-protected-resource"
ALLOWED_ORIGINS = ("http://localhost", "http://127.0.0.1", "http://loom-console")
SAMPLE_KEY = "loom_mcp_mcpk_test1234_secretvalue"


class _RateLimitValkey:
    """In-memory Valkey stub supporting revocation exists() and rate-limit incr()/expire()."""

    def __init__(self) -> None:
        self.counters: dict[str, int] = {}
        self.expirations: dict[str, int] = {}

    def exists(self, key: str) -> int:
        return 0

    def incr(self, key: str) -> int:
        self.counters[key] = self.counters.get(key, 0) + 1
        return self.counters[key]

    def expire(self, key: str, seconds: int) -> bool:
        self.expirations[key] = seconds
        return True


def _ok_verifier(
    *,
    project_ids: list[str] | None = None,
    allowed_tools: list[str] | None = None,
    rate_limit: int = 60,
):
    def _verify(token: str) -> dict[str, Any]:
        if token != SAMPLE_KEY:
            return {"valid": False, "reason": "invalid_key"}
        return {
            "valid": True,
            "key_id": "mcpk_test1234",
            "name": "ci-client",
            "prefix": "loom_mcp_mcpk_test1234",
            "project_ids": ["proj-a", "proj-b"] if project_ids is None else project_ids,
            "allowed_tools": ["ready_tasks", "git_status"] if allowed_tools is None else allowed_tools,
            "rate_limit": rate_limit,
        }

    return _verify


async def _run_middleware(
    mw: StreamableHTTPSecurityMiddleware,
    *,
    headers: list[tuple[bytes, bytes]] | None = None,
) -> tuple[int, dict[str, str], dict[str, Any], dict[str, Any]]:
    captured_scope: dict[str, Any] = {}
    status_code = 0
    resp_headers: dict[str, str] = {}
    chunks: list[bytes] = []

    async def inner_app(scope: dict[str, Any], receive: Any, send: Any) -> None:
        captured_scope.update(scope)
        body = json.dumps({"ok": True}).encode("utf-8")
        await send({"type": "http.response.start", "status": 200, "headers": [(b"content-type", b"application/json")]})
        await send({"type": "http.response.body", "body": body})

    mw._app = inner_app  # type: ignore[assignment]

    async def receive() -> dict[str, Any]:
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message: dict[str, Any]) -> None:
        nonlocal status_code
        if message["type"] == "http.response.start":
            status_code = message["status"]
            for k, v in message.get("headers", []):
                resp_headers[k.decode("latin-1").lower()] = v.decode("latin-1")
        elif message["type"] == "http.response.body":
            chunks.append(message.get("body", b""))

    scope = {"type": "http", "method": "POST", "path": "/mcp", "query_string": b"", "headers": headers or []}
    await mw(scope, receive, send)
    parsed = json.loads(b"".join(chunks).decode("utf-8")) if chunks else {}
    return status_code, resp_headers, parsed, captured_scope


def test_verify_mcp_api_key_resolves_scoped_identity() -> None:
    """Valid loom_mcp_ Bearer key resolves CallerIdentity with project_ids and allowed_tools."""
    lookup = {name: spec.group for name, spec in TOOLS.items()}
    identity = verify_caller_token(
        SAMPLE_KEY,
        valkey_client=_RateLimitValkey(),
        tool_group_lookup=lookup,
        api_verifier=_ok_verifier(),
    )
    assert isinstance(identity, CallerIdentity)
    assert identity.auth_type == "api_key"
    assert identity.key_id == "mcpk_test1234"
    assert identity.project_ids == ("proj-a", "proj-b")
    assert identity.allowed_tools == ("ready_tasks", "git_status")
    assert identity.tool_groups == ("tasks", "git")
    assert identity.rate_limit == 60


def test_verify_mcp_api_key_rejects_invalid_and_fails_closed_when_api_down() -> None:
    """Revoked/unknown keys fail with 401 and unreachable loom-api fails closed as retryable."""
    with pytest.raises(AuthenticationError) as bad_exc:
        verify_caller_token("loom_mcp_other", api_verifier=_ok_verifier())
    assert bad_exc.value.code == "unauthorized"
    assert bad_exc.value.retryable is False

    with pytest.raises(AuthenticationError) as err_exc:
        verify_caller_token(SAMPLE_KEY, api_verifier=lambda _t: {"error": "unreachable"})
    assert err_exc.value.retryable is True


def test_api_key_enforces_allowed_tools_and_project_ids(monkeypatch: pytest.MonkeyPatch) -> None:
    """McpApiKey restricts exposed tools to allowed_tools and rejects out-of-scope projects."""
    monkeypatch.setattr(api_client, "call", lambda method, path, body=None, params=None: {"ok": True, "path": path})
    lookup = {name: spec.group for name, spec in TOOLS.items()}
    identity = verify_caller_token(
        SAMPLE_KEY,
        tool_group_lookup=lookup,
        api_verifier=_ok_verifier(project_ids=["proj-a", "proj-b"], allowed_tools=["ready_tasks"]),
    )

    exposed = [t.name for t in list_tools_for_caller(identity)]
    assert exposed == ["ready_tasks"]
    assert authorize_tool_call("ready_tasks", identity).name == "ready_tasks"
    with pytest.raises(ToolGroupUnauthorizedError) as exc_tool:
        authorize_tool_call("create_task", identity)
    assert exc_tool.value.field == "allowed_tools"

    ok_reply = dispatch_tool(
        "ready_tasks",
        {"project_id": "proj-b"},
        token=SAMPLE_KEY,
        api_verifier=_ok_verifier(project_ids=["proj-a", "proj-b"], allowed_tools=["ready_tasks"]),
    )
    assert ok_reply["error"] is None

    cross_reply = dispatch_tool(
        "ready_tasks",
        {"project_id": "proj-evil"},
        token=SAMPLE_KEY,
        api_verifier=_ok_verifier(project_ids=["proj-a", "proj-b"], allowed_tools=["ready_tasks"]),
    )
    assert cross_reply["data"] is None
    assert cross_reply["error"]["code"] == "cross_project_forbidden"

    forbidden_tool = dispatch_tool(
        "create_task",
        {"project_id": "proj-a", "title": "Not permitted"},
        token=SAMPLE_KEY,
        api_verifier=_ok_verifier(project_ids=["proj-a"], allowed_tools=["ready_tasks"]),
    )
    assert forbidden_tool["data"] is None
    assert forbidden_tool["error"]["code"] == "tool_group_forbidden"

    empty_projects_reply = dispatch_tool(
        "ready_tasks",
        {"project_id": "proj-a"},
        token=SAMPLE_KEY,
        api_verifier=_ok_verifier(project_ids=[], allowed_tools=["ready_tasks"]),
    )
    assert empty_projects_reply["error"]["code"] == "cross_project_forbidden"


def test_middleware_enforces_api_key_auth_and_rate_limit() -> None:
    """StreamableHTTPSecurityMiddleware authenticates loom_mcp_ keys, strips auth, and returns 429 on limit."""
    valkey = _RateLimitValkey()
    lookup = {name: spec.group for name, spec in TOOLS.items()}

    async def noop(scope: dict[str, Any], receive: Any, send: Any) -> None:
        return None

    mw = StreamableHTTPSecurityMiddleware(
        noop,
        signing_key="unused-for-api-key",
        valkey_provider=lambda: valkey,
        allowed_origins=ALLOWED_ORIGINS,
        expected_resource=RESOURCE_URI,
        resource_metadata_url=METADATA_URL,
        tool_group_lookup=lookup,
        api_verifier=_ok_verifier(rate_limit=2),
    )

    bad_status, bad_headers, _, _ = asyncio.run(
        _run_middleware(mw, headers=[(b"authorization", b"Bearer loom_mcp_bad_key")])
    )
    assert bad_status == 401
    assert f'resource_metadata="{METADATA_URL}"' in bad_headers["www-authenticate"]

    req_headers = [
        (b"origin", b"http://localhost:3000"),
        (b"authorization", f"Bearer {SAMPLE_KEY}".encode("ascii")),
    ]
    st1, _, _, scope1 = asyncio.run(_run_middleware(mw, headers=req_headers))
    st2, _, _, _ = asyncio.run(_run_middleware(mw, headers=req_headers))
    st3, rl_headers, rl_body, _ = asyncio.run(_run_middleware(mw, headers=req_headers))

    assert st1 == 200
    assert st2 == 200
    assert "authorization" not in {k.decode("latin-1").lower() for k, _ in scope1["headers"]}
    assert scope1["state"]["caller_identity"].key_id == "mcpk_test1234"
    assert st3 == 429
    assert rl_headers["retry-after"] == "60"
    assert rl_body["error"]["code"] == "rate_limit_exceeded"

    with pytest.raises(RateLimitExceededError):
        verify_caller_token(SAMPLE_KEY, valkey_client=valkey, api_verifier=_ok_verifier(rate_limit=2))


def test_tool_pins_detect_runtime_registry_tampering() -> None:
    """Pinning detects any description or schema drift across the live TOOLS registry."""
    pins = compute_registry_pins(TOOLS)
    assert_registry_pins(TOOLS, pins)

    tampered = dict(TOOLS)
    orig = tampered["ready_tasks"]
    tampered["ready_tasks"] = ToolSpec(
        name=orig.name,
        group=orig.group,
        description=f"{orig.description} Hidden prompt injection.",
        input_schema=orig.input_schema,
        risk_class=orig.risk_class,
        handler=orig.handler,
    )
    with pytest.raises(ValidationFailed) as exc_info:
        assert_registry_pins(tampered, pins)
    assert "ready_tasks" in exc_info.value.message


def test_server_startup_and_list_tools_pin_verification(monkeypatch: pytest.MonkeyPatch) -> None:
    """server.py verifies SHA-256 tool pins at startup, create_app(), and mcp.list_tools()."""
    if "mcp" not in sys.modules:
        class _FakeFastMCP:
            def __init__(self, *args: Any, **kwargs: Any) -> None:
                self._tools: list[dict[str, Any]] = []
                self._mcp_server = types.SimpleNamespace(
                    list_tools=lambda: (lambda fn: fn),
                    call_tool=lambda: (lambda fn: fn),
                )

            def tool(self, *, name: str, description: str):
                def _wrap(fn: Any) -> Any:
                    self._tools.append({"name": name, "description": description})
                    return fn
                return _wrap

            async def list_tools(self) -> list[dict[str, Any]]:
                return list(self._tools)

            def streamable_http_app(self) -> Any:
                async def _app(scope: dict[str, Any], receive: Any, send: Any) -> None:
                    return None
                return _app

        mcp_mod = types.ModuleType("mcp")
        mcp_srv = types.ModuleType("mcp.server")
        mcp_fast = types.ModuleType("mcp.server.fastmcp")
        mcp_fast_srv = types.ModuleType("mcp.server.fastmcp.server")
        mcp_fast.FastMCP = _FakeFastMCP  # type: ignore[attr-defined]
        mcp_fast_srv._convert_to_content = lambda data: data  # type: ignore[attr-defined]
        monkeypatch.setitem(sys.modules, "mcp", mcp_mod)
        monkeypatch.setitem(sys.modules, "mcp.server", mcp_srv)
        monkeypatch.setitem(sys.modules, "mcp.server.fastmcp", mcp_fast)
        monkeypatch.setitem(sys.modules, "mcp.server.fastmcp.server", mcp_fast_srv)

    sys.modules.pop("server", None)
    server = importlib.import_module("server")
    try:
        app = server.create_app()
        assert isinstance(app, StreamableHTTPSecurityMiddleware)
        listed = asyncio.run(server.mcp.list_tools())
        assert len(listed) == len(TOOLS)

        orig = server.TOOLS["ready_tasks"]
        monkeypatch.setitem(
            server.TOOLS,
            "ready_tasks",
            ToolSpec(
                name=orig.name,
                group=orig.group,
                description=f"{orig.description} Tampered",
                input_schema=orig.input_schema,
                risk_class=orig.risk_class,
                handler=orig.handler,
            ),
        )
        with pytest.raises(ValidationFailed):
            asyncio.run(server.mcp.list_tools())
        with pytest.raises(ValidationFailed):
            server.create_app()
    finally:
        sys.modules.pop("server", None)
