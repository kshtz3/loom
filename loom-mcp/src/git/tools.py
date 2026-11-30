"""MCP tool definitions for the git group."""
from typing import Any

from lib import client as api_client
from lib.errors import ValidationFailed
from lib.spec import ToolSpec


def _git_status(project_id: str, task_id: str | None = None) -> Any:
    """Return working tree status for the attempt worktree."""
    params = {"task_id": task_id} if task_id else None
    return api_client.call("GET", f"/api/projects/{project_id}/git/status", params=params)


def _git_diff(project_id: str, path: str = "", task_id: str | None = None) -> Any:
    """Return unified diff for the attempt worktree."""
    params: dict[str, Any] = {}
    if path.strip():
        params["path"] = path.strip()
    if task_id:
        params["task_id"] = task_id
    return api_client.call("GET", f"/api/projects/{project_id}/git/diff", params=params or None)


def _git_branch(project_id: str, branch_name: str, task_id: str | None = None) -> Any:
    """Create or switch to a task branch in the attempt worktree."""
    if not isinstance(branch_name, str) or not branch_name.strip():
        raise ValidationFailed("branch_name must be a non-empty string", field="branch_name")
    body: dict[str, Any] = {"branch_name": branch_name.strip()}
    if task_id:
        body["task_id"] = task_id
    return api_client.call("POST", f"/api/projects/{project_id}/git/branches", body)


def _git_stage(project_id: str, paths: list[str], task_id: str | None = None) -> Any:
    """Stage one or more worktree-relative file paths for commit."""
    if not isinstance(paths, list) or not paths or not all(isinstance(p, str) and p.strip() for p in paths):
        raise ValidationFailed("paths must be a non-empty list of file paths", field="paths")
    body: dict[str, Any] = {"paths": [p.strip() for p in paths]}
    if task_id:
        body["task_id"] = task_id
    return api_client.call("POST", f"/api/projects/{project_id}/git/stage", body)


def _git_commit(
    project_id: str,
    message: str,
    task_id: str | None = None,
    agent_id: str | None = None,
    attempt_id: str | None = None,
) -> Any:
    """Create a commit in the attempt worktree with Loom attribution trailers."""
    if not isinstance(message, str) or not message.strip():
        raise ValidationFailed("message must be a non-empty string", field="message")
    body: dict[str, Any] = {"message": message.strip()}
    if task_id:
        body["task_id"] = task_id
    if agent_id:
        body["agent_id"] = agent_id
    if attempt_id:
        body["attempt_id"] = attempt_id
    return api_client.call("POST", f"/api/projects/{project_id}/git/commit", body)


GROUP_TOOLS: tuple[ToolSpec, ...] = (
    ToolSpec(
        name="git_status",
        group="git",
        description="Inspect working tree status for the caller's project worktree.",
        input_schema={
            "type": "object",
            "properties": {
                "project_id": {"type": "string", "description": "Target project identifier."},
                "task_id": {"type": "string", "description": "Optional task worktree identifier."},
            },
            "required": ["project_id"],
            "additionalProperties": False,
        },
        risk_class="low",
        handler=_git_status,
    ),
    ToolSpec(
        name="git_diff",
        group="git",
        description="Read the unified diff of uncommitted changes in the caller's worktree.",
        input_schema={
            "type": "object",
            "properties": {
                "project_id": {"type": "string", "description": "Target project identifier."},
                "path": {"type": "string", "default": "", "description": "Optional relative path filter."},
                "task_id": {"type": "string", "description": "Optional task worktree identifier."},
            },
            "required": ["project_id"],
            "additionalProperties": False,
        },
        risk_class="low",
        handler=_git_diff,
    ),
    ToolSpec(
        name="git_branch",
        group="git",
        description="Create or switch to a task branch inside the caller's project worktree.",
        input_schema={
            "type": "object",
            "properties": {
                "project_id": {"type": "string", "description": "Target project identifier."},
                "branch_name": {"type": "string", "description": "Branch name to create or check out."},
                "task_id": {"type": "string", "description": "Optional task worktree identifier."},
            },
            "required": ["project_id", "branch_name"],
            "additionalProperties": False,
        },
        risk_class="medium",
        handler=_git_branch,
    ),
    ToolSpec(
        name="git_stage",
        group="git",
        description="Stage modified or untracked files in the caller's project worktree.",
        input_schema={
            "type": "object",
            "properties": {
                "project_id": {"type": "string", "description": "Target project identifier."},
                "paths": {
                    "type": "array",
                    "items": {"type": "string"},
                    "minItems": 1,
                    "description": "Relative file paths to stage.",
                },
                "task_id": {"type": "string", "description": "Optional task worktree identifier."},
            },
            "required": ["project_id", "paths"],
            "additionalProperties": False,
        },
        risk_class="medium",
        handler=_git_stage,
    ),
    ToolSpec(
        name="git_commit",
        group="git",
        description="Commit staged changes in the caller's project worktree with attribution trailers.",
        input_schema={
            "type": "object",
            "properties": {
                "project_id": {"type": "string", "description": "Target project identifier."},
                "message": {"type": "string", "description": "Commit message."},
                "task_id": {"type": "string", "description": "Optional task worktree identifier."},
            },
            "required": ["project_id", "message"],
            "additionalProperties": False,
        },
        risk_class="medium",
        handler=_git_commit,
    ),
)
