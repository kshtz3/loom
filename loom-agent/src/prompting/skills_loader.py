"""Progressive-disclosure skill loading for loom-agent (Task 8.19, Requirements 44.5, 49.1)."""
from __future__ import annotations

import json
from typing import Any

from prompting.untrusted import wrap_untrusted


def format_activations(activations: list[dict[str, Any]] | None) -> str:
    """Format only skill_activations metadata (name, description, signed_body_ref) for Attempt start."""
    if not activations:
        return ""
    lines = ["Activated Skills (metadata only; call skills.describe_skill on first use):"]
    for item in activations:
        if not isinstance(item, dict):
            continue
        name = str(item.get("name", "")).strip()
        desc = str(item.get("description", "")).strip()
        ref = str(item.get("signed_body_ref", item.get("body_ref", ""))).strip()
        if name:
            lines.append(f"- {name}: {desc} [ref: {ref or 'n/a'}]")
    return "\n".join(lines) if len(lines) > 1 else ""


class ProgressiveSkillLoader:
    """Lazy per-Attempt loader that fetches skill bodies and resources on demand as untrusted data."""

    def __init__(self, mcp_client: Any, output_limit: int = 20000) -> None:
        self._mcp = mcp_client
        self._output_limit = output_limit
        self._described: dict[str, str] = {}
        self._resources: dict[tuple[str, str], str] = {}

    def _invoke(self, tool: str, arguments: dict[str, Any]) -> Any:
        if hasattr(self._mcp, "call"):
            return self._mcp.call(tool, arguments)
        return self._mcp.call_tool(tool, arguments)

    def describe(self, skill_name: str) -> str:
        """Fetch full Skill body on first use via skills.describe_skill, wrapped as untrusted data."""
        if skill_name in self._described:
            return self._described[skill_name]
        raw = self._invoke("skills.describe_skill", {"skill_name": skill_name})
        text = raw if isinstance(raw, str) else json.dumps(raw, indent=2)
        wrapped = wrap_untrusted(f"skill:{skill_name}", text, self._output_limit)
        self._described[skill_name] = wrapped
        return wrapped

    def load_resource(self, skill_name: str, resource_path: str) -> str:
        """Fetch one named resource via skills.load_resource, wrapped as untrusted data."""
        key = (skill_name, resource_path)
        if key in self._resources:
            return self._resources[key]
        raw = self._invoke(
            "skills.load_resource",
            {"skill_name": skill_name, "resource_path": resource_path},
        )
        text = raw if isinstance(raw, str) else json.dumps(raw, indent=2)
        wrapped = wrap_untrusted(f"skill_resource:{skill_name}/{resource_path}", text, self._output_limit)
        self._resources[key] = wrapped
        return wrapped
