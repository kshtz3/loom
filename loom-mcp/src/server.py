"""MCP server entrypoint registering grouped Loom tools from the central registry."""
from collections.abc import Callable
from typing import Any

from mcp.server.fastmcp import FastMCP

from registry import TOOLS, ToolSpec

mcp = FastMCP("loom", host="0.0.0.0", port=8001)


def _bind_tool(spec: ToolSpec) -> None:
    if spec.handler is None:
        return
    handler: Callable[..., Any] = spec.handler
    mcp.tool(name=spec.name, description=spec.description)(handler)


for _spec in TOOLS.values():
    _bind_tool(_spec)


if __name__ == "__main__":
    mcp.run(transport="streamable-http")
