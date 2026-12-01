"""Tests for ADR-011 De-IDE pruning, worktree containment, and High-risk approval gating."""
from pathlib import Path
from unittest.mock import patch

import pytest

from files.tools import clear_worktree_roots, set_worktree_root
from ide.exec_tools import build_run_start_app
from ide.tools import PRUNED_IDE_TOOLS, editor_open
from lib.auth import CallerIdentity
from lib.errors import LoomError, ToolGroupUnauthorizedError
from registry import TOOLS, authorize_tool_call, list_tools_for_caller


def _identity(groups: tuple[str, ...]) -> CallerIdentity:
    return CallerIdentity(
        agent_id="ag-ide",
        project_id="proj-ide",
        attempt_id="att-ide",
        tool_groups=groups,
        jti="jti-ide",
    )


def test_de_ide_pruning_removes_external_mutation_tools() -> None:
    """ADR-011: external IDE/browser mutation tools are pruned while read-only inspection remains."""
    for pruned in PRUNED_IDE_TOOLS:
        assert pruned not in TOOLS
    for retained in (
        "editor.open",
        "quality.lint",
        "quality.type_check",
        "quality.findings",
        "browser.read_dom",
        "browser.screenshot",
    ):
        assert retained in TOOLS


def test_ide_tool_groups_respect_role_permissions() -> None:
    allowed = {t.name for t in list_tools_for_caller(_identity(("editor", "tests")))}
    assert {"editor.open", "tests.run"}.issubset(allowed)
    assert "editor.apply_edit" not in allowed
    assert "terminal.exec" not in allowed
    assert "build_run.start_app" not in allowed

    with pytest.raises(ToolGroupUnauthorizedError):
        authorize_tool_call("build_run.start_app", _identity(("editor",)))


def test_editor_open_enforces_worktree_containment(tmp_path: Path) -> None:
    wt = tmp_path / "wt"
    wt.mkdir()
    target = wt / "src" / "app.py"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text("print('hi')\n", encoding="utf-8")
    set_worktree_root("proj-ide", wt)
    try:
        opened = editor_open("src/app.py", project_id="proj-ide")
        assert "print('hi')" in opened["content"]

        with pytest.raises(LoomError):
            editor_open("../outside.txt", project_id="proj-ide")
    finally:
        clear_worktree_roots()


def test_high_risk_build_run_start_app_creates_approval_before_running() -> None:
    with patch("ide.exec_tools.api_client.call") as mock_call:
        mock_call.return_value = {"id": "ap_123", "decision": None}
        res = build_run_start_app("uvicorn app:app", port=8000, project_id="proj-ide")
        assert res["status"] == "approval_required"
        assert res["approval"]["id"] == "ap_123"
        mock_call.assert_called_once()
        assert mock_call.call_args[0][0] == "POST"
        assert mock_call.call_args[0][1] == "/api/approvals"
