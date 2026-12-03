"""Shared tool specification types and constants for loom-mcp."""
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

TOOL_GROUPS: tuple[str, ...] = (
    "tasks",
    "board",
    "knowledge",
    "git",
    "files",
    "spawn",
    "messages",
    "skills",
    "editor",
    "terminal",
    "tests",
    "quality",
    "build_run",
    "browser",
    "monitoring",
)

RISK_LEVELS: tuple[str, ...] = ("low", "medium", "high")


@dataclass(frozen=True)
class ToolSpec:
    """Metadata, JSON schema, risk class, and handler for one MCP tool."""

    name: str
    group: str
    description: str
    input_schema: dict[str, Any]
    risk_class: str = "low"
    handler: Callable[..., Any] | None = None
