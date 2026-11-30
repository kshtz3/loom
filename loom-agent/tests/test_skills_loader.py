"""Tests for Task 8.19: progressive-disclosure skill loading in loom-agent."""
from typing import Any

from prompting.skills_loader import ProgressiveSkillLoader, format_activations
from prompting.untrusted import TAG


class _FakeMcp:
    def __init__(self) -> None:
        self.calls: list[tuple[str, dict[str, Any]]] = []

    def call_tool(self, name: str, arguments: dict[str, Any] | None = None) -> dict[str, Any]:
        args = dict(arguments or {})
        self.calls.append((name, args))
        if name == "skills.describe_skill":
            return {"name": args["skill_name"], "body": "# Full body\nUse references/check.md"}
        if name == "skills.load_resource":
            return {"content": "resource content"}
        return {}


def test_format_activations_includes_only_metadata_and_signed_ref() -> None:
    text = format_activations(
        [
            {
                "name": "code-review",
                "description": "Review checklist",
                "signed_body_ref": "sha256:abc123",
                "body": "SHOULD NOT APPEAR AT START",
            }
        ]
    )
    assert "code-review" in text
    assert "Review checklist" in text
    assert "sha256:abc123" in text
    assert "SHOULD NOT APPEAR AT START" not in text


def test_progressive_loader_fetches_on_first_use_and_wraps_as_untrusted() -> None:
    mcp = _FakeMcp()
    loader = ProgressiveSkillLoader(mcp)

    first = loader.describe("code-review")
    second = loader.describe("code-review")
    assert first == second
    assert len(mcp.calls) == 1
    assert mcp.calls[0] == ("skills.describe_skill", {"skill_name": "code-review"})
    assert f"<{TAG} " in first
    assert f"</{TAG} " in first

    res = loader.load_resource("code-review", "references/check.md")
    assert len(mcp.calls) == 2
    assert mcp.calls[1] == (
        "skills.load_resource",
        {"skill_name": "code-review", "resource_path": "references/check.md"},
    )
    assert f"<{TAG} " in res
