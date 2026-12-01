"""MCP server entrypoint registering grouped Loom tools with Streamable HTTP security."""
from collections.abc import Callable, Mapping
from typing import Any

from mcp.server.fastmcp import FastMCP
import redis
import uvicorn

import config
from lib.http_security import ASGIApp, StreamableHTTPSecurityMiddleware
from lib.pinning import assert_registry_pins, compute_registry_pins
from registry import TOOLS, ToolSpec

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
    pinned = expected_pins if expected_pins is not None else (config.expected_tool_pins() or STARTUP_TOOL_PINS)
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
    """Verify SHA-256 tool schema pins before returning the MCP tool list."""
    verify_startup_pins()
    return await _orig_list_tools()


mcp.list_tools = _verified_list_tools  # type: ignore[method-assign]
mcp._mcp_server.list_tools()(_verified_list_tools)


def create_app() -> ASGIApp:
    """Build the hardened Streamable HTTP ASGI app with Origin, Bearer, and RFC 8707 checks."""
    verify_startup_pins()
    tool_group_lookup = {name: spec.group for name, spec in TOOLS.items()}
    return StreamableHTTPSecurityMiddleware(
        mcp.streamable_http_app(),
        signing_key=config.session_signing_key(),
        valkey_provider=_get_valkey_client,
        allowed_origins=config.ALLOWED_ORIGINS,
        expected_resource=config.MCP_RESOURCE_URI,
        resource_metadata_url=config.MCP_RESOURCE_METADATA_URL,
        tool_group_lookup=tool_group_lookup,
    )


if __name__ == "__main__":
    uvicorn.run(create_app(), host="0.0.0.0", port=8001)
