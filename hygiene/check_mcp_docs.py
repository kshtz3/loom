"""Fail when an MCP tool lacks a description or a JSON schema."""
from __future__ import annotations

from pathlib import Path
from typing import Any

from hygiene.common import Finding, run_main
from hygiene.target_loader import TargetMissing, load_target

CHECK = "mcp-docs"
SCHEMA_KEYS = ("input_schema", "inputSchema", "schema", "parameters")


def _field(tool: Any, *names: str) -> Any:
    for name in names:
        value = tool.get(name) if isinstance(tool, dict) else getattr(tool, name, None)
        if value:
            return value
    return None


def _tools(registry: Any) -> list[tuple[str, Any]]:
    if callable(registry):
        registry = registry()
    if isinstance(registry, dict):
        return [(str(name), tool) for name, tool in registry.items()]
    return [(str(_field(tool, "name") or "<unnamed>"), tool) for tool in (registry or [])]


def inspect_tools(registry: Any) -> list[tuple[str, str]]:
    problems: list[tuple[str, str]] = []
    for name, tool in _tools(registry):
        description = _field(tool, "description")
        if not isinstance(description, str) or not description.strip():
            problems.append((name, "tool has no description"))
        schema = _field(tool, *SCHEMA_KEYS)
        if not isinstance(schema, dict) or not schema:
            problems.append((name, "tool has no JSON schema"))
    return problems


def check(root: Path, limits: dict) -> list[Finding]:
    cfg = limits["mcp_docs"]
    try:
        registry = load_target(root, cfg["registry_target"], cfg["source_dirs"])
    except TargetMissing:
        return []
    except Exception as exc:
        return [Finding(CHECK, cfg["registry_target"], 1, f"cannot import tool registry: {exc!r}")]
    return [Finding(CHECK, cfg["registry_target"], 1, f"{name}: {problem}")
            for name, problem in inspect_tools(registry)]


if __name__ == "__main__":
    raise SystemExit(run_main(CHECK, check))
