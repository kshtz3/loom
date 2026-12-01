"""MCP server entrypoint registering grouped Loom tools with Streamable HTTP security."""
from collections.abc import Callable
from typing import Any

from mcp.server.fastmcp import FastMCP
import redis
import uvicorn

import config
from lib.http_security import ASGIApp, StreamableHTTPSecurityMiddleware
from registry import TOOLS, ToolSpec

mcp = FastMCP("loom", host="0.0.0.0", port=8001)

_valkey_client: Any = None


def _get_valkey_client() -> Any:
    global _valkey_client
    if _valkey_client is None:
        _valkey_client = redis.from_url(config.VALKEY_URL, decode_responses=True)
    return _valkey_client


def _bind_tool(spec: ToolSpec) -> None:
    if spec.handler is None:
        return
    handler: Callable[..., Any] = spec.handler
    mcp.tool(name=spec.name, description=spec.description)(handler)


for _spec in TOOLS.values():
    _bind_tool(_spec)


def create_app() -> ASGIApp:
    """Build the hardened Streamable HTTP ASGI app with Origin, Bearer, and RFC 8707 checks."""
    return StreamableHTTPSecurityMiddleware(
        mcp.streamable_http_app(),
        signing_key=config.session_signing_key(),
        valkey_provider=_get_valkey_client,
        allowed_origins=config.ALLOWED_ORIGINS,
        expected_resource=config.MCP_RESOURCE_URI,
        resource_metadata_url=config.MCP_RESOURCE_METADATA_URL,
    )


if __name__ == "__main__":
    uvicorn.run(create_app(), host="0.0.0.0", port=8001)
