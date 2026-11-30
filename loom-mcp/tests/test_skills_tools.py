"""Tests for Task 8.17: skills MCP tool group and scope-checked resource loading."""
from pathlib import Path

import pytest

from lib.auth import CallerIdentity
from lib.errors import CrossProjectAccessError, ToolGroupUnauthorizedError
from registry import authorize_tool_call, list_tools_for_caller
from skills.tools import clear_skill_roots, load_resource, resolve_skill_resource_path, set_skill_root


def _identity(groups: tuple[str, ...] = ("skills",)) -> CallerIdentity:
    return CallerIdentity(
        agent_id="ag-1",
        project_id="proj-1",
        attempt_id="att-1",
        tool_groups=groups,
        jti="jti-1",
    )


def test_skills_tools_only_exposed_when_group_permitted() -> None:
    allowed = {t.name for t in list_tools_for_caller(_identity(("skills",)))}
    assert {"list_skills", "describe_skill", "load_resource"}.issubset(allowed)

    denied = {t.name for t in list_tools_for_caller(_identity(("tasks",)))}
    assert "list_skills" not in denied
    assert "load_resource" not in denied


def test_resolve_skill_resource_path_enforces_one_level_and_rejects_traversal(tmp_path: Path) -> None:
    skill_dir = tmp_path / "code-review"
    refs = skill_dir / "references"
    refs.mkdir(parents=True)
    target = refs / "checklist.md"
    target.write_text("# Checklist", encoding="utf-8")

    assert resolve_skill_resource_path(skill_dir, "references/checklist.md") == target.resolve()

    for bad in (
        "../secret.txt",
        "references/../SKILL.md",
        "references/sub/nested.md",
        "other/file.txt",
        "/etc/passwd",
        "references\\checklist.md",
    ):
        with pytest.raises(CrossProjectAccessError):
            resolve_skill_resource_path(skill_dir, bad)


def test_load_resource_reads_local_skill_file_and_blocks_unauthorized_group(tmp_path: Path) -> None:
    skill_dir = tmp_path / "tdd-loop"
    (skill_dir / "scripts").mkdir(parents=True)
    (skill_dir / "scripts" / "run.sh").write_text("echo ok", encoding="utf-8")
    set_skill_root("tdd-loop", skill_dir)
    try:
        spec = authorize_tool_call("load_resource", _identity(("skills",)))
        res = load_resource(skill_name="tdd-loop", resource_path="scripts/run.sh", project_id="proj-1")
        assert spec.name == "load_resource"
        assert res["content"] == "echo ok"

        with pytest.raises(ToolGroupUnauthorizedError):
            authorize_tool_call("load_resource", _identity(("tasks",)))
    finally:
        clear_skill_roots()
