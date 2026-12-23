"""MCP server entrypoint registering grouped Loom tools with Streamable HTTP security."""
from collections.abc import Callable, Mapping
import json
from typing import Any

from mcp.server.fastmcp import FastMCP
from mcp.server.fastmcp.server import _convert_to_content
import redis

import config
from lib.auth import get_current_identity
from lib.errors import AuthenticationError
from lib.http_security import ASGIApp, StreamableHTTPSecurityMiddleware
from lib.oauth_routes import OAuthASGIApp
from lib.pinning import assert_registry_pins, compute_registry_pins
from registry import TOOLS, ToolSpec, dispatch_tool, list_tools_for_caller

mcp = FastMCP("loom", host="0.0.0.0", port=8001)

_valkey_client: Any = None
STARTUP_TOOL_PINS: dict[str, str] = compute_registry_pins(TOOLS)


def _get_valkey_client() -> Any:
    global _valkey_client
    if _valkey_client is None:
        _valkey_client = redis.from_url(config.VALKEY_URL, decode_responses=True)
    return _valkey_client


def verify_startup_pins(
    registry: Mapping[str, ToolSpec] | None = None,
    expected_pins: Mapping[str, str] | None = None,
) -> dict[str, str]:
    """Verify every registered tool schema and description matches its SHA-256 pin hash."""
    target_registry = TOOLS if registry is None else registry
    configured = config.expected_tool_pins() if expected_pins is None else expected_pins
    pinned = configured if configured is not None else STARTUP_TOOL_PINS
    assert_registry_pins(target_registry, pinned)
    return dict(pinned)


def _bind_tool(spec: ToolSpec) -> None:
    if spec.handler is None:
        return
    handler: Callable[..., Any] = spec.handler
    mcp.tool(name=spec.name, description=spec.description)(handler)


for _spec in TOOLS.values():
    _bind_tool(_spec)

verify_startup_pins()

_orig_list_tools = mcp.list_tools


async def _verified_list_tools() -> list[Any]:
    """Verify SHA-256 tool schema pins and filter exposed tools to the caller's token scope."""
    verify_startup_pins()
    tools = await _orig_list_tools()
    identity = get_current_identity()
    if identity is None:
        return tools
    allowed = {spec.name for spec in list_tools_for_caller(identity, TOOLS)}
    return [tool for tool in tools if getattr(tool, "name", "") in allowed]


async def _verified_call_tool(name: str, arguments: dict[str, Any]) -> Any:
    """Authorize, scope-bind, trace, and dispatch an MCP tool call using CallerIdentity."""
    verify_startup_pins()
    identity = get_current_identity()
    if identity is None:
        err = AuthenticationError("missing caller identity")
        raise RuntimeError(json.dumps({"code": err.code, "message": err.message, "field": err.field, "retryable": False}))
    reply = dispatch_tool(name, arguments, claims=identity)
    if reply.get("error") is not None:
        raise RuntimeError(json.dumps(reply["error"]))
    return _convert_to_content(reply["data"])


mcp.list_tools = _verified_list_tools  # type: ignore[method-assign]
mcp._mcp_server.list_tools()(_verified_list_tools)
mcp._mcp_server.call_tool()(_verified_call_tool)


def create_app() -> ASGIApp:
    """Build the hardened Streamable HTTP ASGI app with Origin, Bearer, and RFC 8707 checks."""
    verify_startup_pins()
    tool_group_lookup = {name: spec.group for name, spec in TOOLS.items()}
    signing_key = config.session_signing_key()
    oauth_app = OAuthASGIApp(
        mcp.streamable_http_app(),
        signing_key=signing_key,
        valkey_provider=_get_valkey_client,
        expected_resource=config.MCP_RESOURCE_URI,
    )
    return StreamableHTTPSecurityMiddleware(
        oauth_app,
        signing_key=signing_key,
        valkey_provider=_get_valkey_client,
        allowed_origins=config.ALLOWED_ORIGINS,
        expected_resource=config.MCP_RESOURCE_URI,
        resource_metadata_url=config.MCP_RESOURCE_METADATA_URL,
        tool_group_lookup=tool_group_lookup,
    )
