"""Unit tests for tasks, board, and files MCP tool groups, scope, and path containment."""
import tempfile
import time
from pathlib import Path
from typing import Any

import jwt
import pytest

from files.tools import clear_worktree_roots, set_worktree_root, validate_worktree_path
from hygiene.check_mcp_docs import check as check_mcp_docs
from hygiene.check_mcp_docs import inspect_tools
from hygiene.common import load_limits
from lib import client as api_client
from lib.auth import CallerIdentity
from lib.errors import ToolGroupUnauthorizedError, ValidationFailed
from registry import TOOLS, authorize_tool_call, dispatch_tool

TEST_SIGNING_KEY = "test-signing-key-tool-groups-0123456789"


class _FakeValkey:
    """Minimal Valkey stub for Session_Token revocation checks."""

    def exists(self, key: str) -> int:
        return 0


def _make_token(
    *,
    agent_id: str = "agent-1",
    project_id: str = "proj-1",
    attempt_id: str = "attempt-1",
    tool_groups: list[str] | None = None,
    jti: str = "jti-tool-groups-1",
) -> str:
    now = int(time.time())
    payload = {
        "agent_id": agent_id,
        "project_id": project_id,
        "attempt_id": attempt_id,
        "tool_groups": ["tasks", "board", "files"] if tool_groups is None else tool_groups,
        "jti": jti,
        "iat": now,
        "exp": now + 300,
        "purpose": "agent-session",
    }
    return jwt.encode(payload, TEST_SIGNING_KEY, algorithm="HS256")


def _identity(
    *,
    agent_id: str = "agent-1",
    project_id: str = "proj-1",
    attempt_id: str = "attempt-1",
    tool_groups: tuple[str, ...] = ("tasks", "board", "files"),
) -> CallerIdentity:
    return CallerIdentity(
        agent_id=agent_id,
        project_id=project_id,
        attempt_id=attempt_id,
        tool_groups=tool_groups,
        jti="jti-1",
    )


def test_tasks_group_operations_within_token_scope(monkeypatch: pytest.MonkeyPatch) -> None:
    """All nine tasks tools execute within CallerIdentity project and agent scope."""
    calls: list[tuple[str, str, Any, Any]] = []

    def fake_call(method: str, path: str, body: dict[str, Any] | None = None,
                  params: dict[str, Any] | None = None) -> Any:
        calls.append((method, path, body, params))
        if method == "GET" and path == "/api/tasks/t-1":
            return {"id": "t-1", "project_id": "proj-1", "status": "ready"}
        if method == "POST" and path == "/api/tasks":
            return {"id": "t-new", **(body or {})}
        return {"ok": True, "path": path, "body": body, "params": params}

    monkeypatch.setattr(api_client, "call", fake_call)
    token = _make_token(agent_id="real-agent", project_id="proj-1", tool_groups=["tasks"])
    valkey = _FakeValkey()

    def call_tool(name: str, args: dict[str, Any]) -> dict[str, Any]:
        return dispatch_tool(name, args, token=token, signing_key=TEST_SIGNING_KEY, valkey_client=valkey)

    res_create = call_tool("create_task", {"project_id": "proj-1", "title": "Add tests", "priority": 2})
    assert res_create["error"] is None
    assert res_create["data"]["project_id"] == "proj-1"

    res_update = call_tool("update_task", {"task_id": "t-1", "title": "Updated title"})
    assert res_update["error"] is None

    res_decompose = call_tool(
        "decompose_task",
        {"task_id": "t-1", "project_id": "proj-1", "subtasks": [{"title": "Subtask A"}, {"title": "Subtask B"}]},
    )
    assert res_decompose["error"] is None
    assert len(res_decompose["data"]["subtasks"]) == 2
    assert all(sub["parent_id"] == "t-1" and sub["project_id"] == "proj-1" for sub in res_decompose["data"]["subtasks"])

    assert call_tool("my_tasks", {"agent_id": "spoofed-agent"})["error"] is None
    assert call_tool("ready_tasks", {"project_id": "proj-1"})["error"] is None
    assert call_tool("get_task", {"task_id": "t-1"})["error"] is None
    assert call_tool("claim_task", {"agent_id": "spoofed", "task_id": "t-1"})["error"] is None
    assert call_tool("report_progress", {"agent_id": "spoofed", "task_id": "t-1", "note": "50%"})["error"] is None
    assert call_tool("complete_task", {"agent_id": "spoofed", "task_id": "t-1", "result": "done"})["error"] is None

    claim_calls = [c for c in calls if c[1] == "/api/tasks/t-1/claim"]
    assert claim_calls[0][2] == {"agent_id": "real-agent"}
    my_calls = [c for c in calls if c[1] == "/api/tasks" and c[3] and c[3].get("status") == "assigned,running"]
    assert my_calls[0][3] == {"agent_id": "real-agent", "status": "assigned,running", "project_id": "proj-1"}


def test_tasks_and_board_reject_cross_project_access(monkeypatch: pytest.MonkeyPatch) -> None:
    """Tasks and board tools reject cross-project arguments and cross-project API resources."""
    def fake_call(method: str, path: str, body: dict[str, Any] | None = None,
                  params: dict[str, Any] | None = None) -> Any:
        if path == "/api/tasks/t-other":
            return {"id": "t-other", "project_id": "proj-2", "status": "ready"}
        if path == "/api/missions/m-other":
            return {"id": "m-other", "project_id": "proj-2"}
        return {}

    monkeypatch.setattr(api_client, "call", fake_call)
    identity = _identity(project_id="proj-1")

    for tool_name, args in (
        ("ready_tasks", {"project_id": "proj-2"}),
        ("create_task", {"project_id": "proj-2", "title": "Cross project"}),
        ("project_context", {"project_id": "proj-2"}),
    ):
        reply = dispatch_tool(tool_name, args, claims=identity)
        assert reply["data"] is None
        assert reply["error"]["code"] == "cross_project_forbidden"

    for tool_name, args in (
        ("get_task", {"task_id": "t-other"}),
        ("move_task", {"task_id": "t-other", "status": "done"}),
        ("mission_status", {"mission_id": "m-other"}),
    ):
        reply = dispatch_tool(tool_name, args, claims=identity)
        assert reply["data"] is None
        assert reply["error"]["code"] == "cross_project_forbidden"


def test_board_group_operations_within_token_scope(monkeypatch: pytest.MonkeyPatch) -> None:
    """Board tools operate within token scope and filter list_projects to caller project."""
    def fake_call(method: str, path: str, body: dict[str, Any] | None = None,
                  params: dict[str, Any] | None = None) -> Any:
        if path == "/api/projects":
            return [{"id": "proj-1", "name": "One"}, {"id": "proj-2", "name": "Two"}]
        if path == "/api/projects/proj-1/context":
            return {"project_id": "proj-1", "components": ["loom-mcp"]}
        if path == "/api/tasks/t-1":
            return {"id": "t-1", "project_id": "proj-1", "status": "running"}
        if path == "/api/tasks/t-1/transition":
            return {"id": "t-1", "status": (body or {})["status"]}
        if path == "/api/missions/m-1":
            return {"id": "m-1", "project_id": "proj-1", "status": "active"}
        return {}

    monkeypatch.setattr(api_client, "call", fake_call)
    identity = _identity(project_id="proj-1", tool_groups=("board",))

    listed = dispatch_tool("list_projects", {}, claims=identity)
    assert listed == {"data": [{"id": "proj-1", "name": "One"}], "error": None}

    ctx = dispatch_tool("project_context", {"project_id": "proj-1"}, claims=identity)
    assert ctx == {"data": {"project_id": "proj-1", "components": ["loom-mcp"]}, "error": None}

    moved = dispatch_tool("move_task", {"task_id": "t-1", "status": "in_review", "note": "ready"}, claims=identity)
    assert moved == {"data": {"id": "t-1", "status": "in_review"}, "error": None}

    mission = dispatch_tool("mission_status", {"mission_id": "m-1"}, claims=identity)
    assert mission == {"data": {"id": "m-1", "project_id": "proj-1", "status": "active"}, "error": None}


def test_role_token_tool_group_restriction_rejects_unlisted_tools() -> None:
    """Unlisted tool groups are rejected with ToolGroupUnauthorizedError and tool_group_forbidden."""
    with pytest.raises(ToolGroupUnauthorizedError):
        authorize_tool_call("write_file", ["tasks", "board"])

    with pytest.raises(ToolGroupUnauthorizedError):
        authorize_tool_call("move_task", ["tasks"])

    token = _make_token(tool_groups=["board"])
    reply = dispatch_tool(
        "create_task",
        {"project_id": "proj-1", "title": "Should fail"},
        token=token,
        signing_key=TEST_SIGNING_KEY,
        valkey_client=_FakeValkey(),
    )
    assert reply["data"] is None
    assert reply["error"]["code"] == "tool_group_forbidden"
    assert reply["error"]["field"] == "tool_groups"


def test_files_tools_and_path_containment(monkeypatch: pytest.MonkeyPatch) -> None:
    """Files tools work inside worktree_root and reject traversal, outside absolute paths, and symlinks."""
    with tempfile.TemporaryDirectory() as tmp_dir:
        base = Path(tmp_dir)
        worktree = base / "worktree"
        worktree.mkdir()
        outside_dir = base / "outside"
        outside_dir.mkdir()
        outside_file = outside_dir / "secret.txt"
        outside_file.write_text("top-secret", encoding="utf-8")

        clear_worktree_roots()
        set_worktree_root("proj-1", worktree)
        try:
            identity = _identity(project_id="proj-1", tool_groups=("files",))

            written = dispatch_tool(
                "write_file",
                {"project_id": "proj-1", "path": "src/hello.py", "content": "line1\nline2\nline3\n"},
                claims=identity,
            )
            assert written == {"data": {"path": "src/hello.py", "bytes_written": 18}, "error": None}

            read_res = dispatch_tool(
                "read_file",
                {"project_id": "proj-1", "path": "src/hello.py", "start_line": 2, "end_line": 3},
                claims=identity,
            )
            assert read_res["error"] is None
            assert read_res["data"]["content"] == "line2\nline3"

            list_res = dispatch_tool("list_files", {"project_id": "proj-1", "directory": "."}, claims=identity)
            assert list_res == {"data": {"directory": ".", "entries": [{"name": "src", "type": "dir"}]}, "error": None}

            for bad_path in (
                "../outside/secret.txt",
                "src/../../outside/secret.txt",
                "..\\outside\\secret.txt",
                str(outside_file),
                ".git/config",
                "sub/.git/HEAD",
                "var/run/docker.sock",
            ):
                with pytest.raises(ValidationFailed):
                    validate_worktree_path(worktree, bad_path)
                bad_reply = dispatch_tool("read_file", {"project_id": "proj-1", "path": bad_path}, claims=identity)
                assert bad_reply["data"] is None
                assert bad_reply["error"]["code"] == "validation_failed"
                assert bad_reply["error"]["field"] == "path"

            link_path = worktree / "escape.txt"
            try:
                link_path.symlink_to(outside_file)
            except OSError:
                real_resolve = Path.resolve

                def fake_resolve(self: Path, strict: bool = False) -> Path:
                    if self.name == "escape.txt":
                        return outside_file.resolve()
                    return real_resolve(self, strict=strict)

                monkeypatch.setattr(Path, "resolve", fake_resolve)

            with pytest.raises(ValidationFailed):
                validate_worktree_path(worktree, "escape.txt")
            symlink_reply = dispatch_tool("read_file", {"project_id": "proj-1", "path": "escape.txt"}, claims=identity)
            assert symlink_reply["data"] is None
            assert symlink_reply["error"]["code"] == "validation_failed"
            assert symlink_reply["error"]["field"] == "path"
        finally:
            clear_worktree_roots()


def test_git_group_operations_within_token_scope(monkeypatch: pytest.MonkeyPatch) -> None:
    """Git tools call the expected API routes and bind caller agent/attempt attribution."""
    calls: list[tuple[str, str, Any, Any]] = []

    def fake_call(method: str, path: str, body: dict[str, Any] | None = None,
                  params: dict[str, Any] | None = None) -> Any:
        calls.append((method, path, body, params))
        return {"ok": True, "method": method, "path": path, "body": body, "params": params}

    monkeypatch.setattr(api_client, "call", fake_call)
    identity = _identity(agent_id="agent-git", project_id="proj-1", attempt_id="att-9", tool_groups=("git",))

    assert dispatch_tool("git_status", {"project_id": "proj-1", "task_id": "t-1"}, claims=identity)["error"] is None
    assert dispatch_tool("git_diff", {"project_id": "proj-1", "path": "a.py"}, claims=identity)["error"] is None
    assert dispatch_tool("git_branch", {"project_id": "proj-1", "branch_name": "task/t-1"}, claims=identity)["error"] is None
    assert dispatch_tool("git_stage", {"project_id": "proj-1", "paths": ["a.py"]}, claims=identity)["error"] is None
    commit_res = dispatch_tool(
        "git_commit",
        {"project_id": "proj-1", "message": "Implement feature", "task_id": "t-1"},
        claims=identity,
    )
    assert commit_res["error"] is None

    assert calls == [
        ("GET", "/api/projects/proj-1/git/status", None, {"task_id": "t-1"}),
        ("GET", "/api/projects/proj-1/git/diff", None, {"path": "a.py"}),
        ("POST", "/api/projects/proj-1/git/branches", {"branch_name": "task/t-1"}, None),
        ("POST", "/api/projects/proj-1/git/stage", {"paths": ["a.py"]}, None),
        (
            "POST",
            "/api/projects/proj-1/git/commit",
            {"message": "Implement feature", "task_id": "t-1", "agent_id": "agent-git", "attempt_id": "att-9"},
            None,
        ),
    ]

    cross = dispatch_tool("git_status", {"project_id": "proj-2"}, claims=identity)
    assert cross["data"] is None
    assert cross["error"]["code"] == "cross_project_forbidden"


def test_hygiene_check_mcp_docs_passes_with_zero_findings() -> None:
    """All registered MCP tools pass hygiene/check_mcp_docs.py with zero findings."""
    assert inspect_tools(TOOLS) == []
    root = Path(__file__).resolve().parents[2]
    assert check_mcp_docs(root, load_limits()) == []
