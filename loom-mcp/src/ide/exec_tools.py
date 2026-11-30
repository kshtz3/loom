"""IDE MCP tool groups: terminal, tests, and build_run with High-risk approval gating."""
from typing import Any

from lib import client as api_client
from lib.errors import ValidationFailed
from lib.spec import ToolSpec


def _require_approval(project_id: str | None, operation: str, target: str) -> dict[str, Any]:
    """Create a pending human Approval before performing a High-risk effect."""
    return api_client.call(
        "POST",
        "/api/approvals",
        {
            "project_id": project_id,
            "operation": operation,
            "target": target,
            "reason": f"High-risk IDE tool {operation} requested",
        },
    )


def terminal_create(cwd: str = ".", project_id: str | None = None) -> dict[str, Any]:
    """Create a scoped terminal session in the project's container."""
    return api_client.call("POST", "/api/terminal/sessions", {"project_id": project_id, "cwd": cwd})


def terminal_exec(session_id: str, command: str, project_id: str | None = None) -> dict[str, Any]:
    """Execute a command in a scoped terminal session."""
    if not command.strip():
        raise ValidationFailed("command must be non-empty", field="command")
    return api_client.call(
        "POST",
        f"/api/terminal/sessions/{session_id}/exec",
        {"project_id": project_id, "command": command},
    )


def terminal_read_output(session_id: str, project_id: str | None = None) -> dict[str, Any]:
    """Read buffered output from a terminal session."""
    return api_client.call("GET", f"/api/terminal/sessions/{session_id}/output?project_id={project_id or ''}")


def terminal_kill(session_id: str, project_id: str | None = None) -> dict[str, Any]:
    """Terminate a terminal session."""
    return api_client.call("POST", f"/api/terminal/sessions/{session_id}/kill", {"project_id": project_id})


def tests_discover(path: str = ".", project_id: str | None = None) -> dict[str, Any]:
    """Discover tests in the project's worktree."""
    return api_client.call("POST", "/api/tests/discover", {"project_id": project_id, "path": path})


def tests_run(target: str = ".", project_id: str | None = None) -> dict[str, Any]:
    """Run tests in the project's container."""
    return api_client.call("POST", "/api/tests/run", {"project_id": project_id, "target": target})


def tests_results(run_id: str = "", project_id: str | None = None) -> dict[str, Any]:
    """Read test results for a run or latest project run."""
    return api_client.call("GET", f"/api/tests/results?project_id={project_id or ''}&run_id={run_id}")


def build_run_start_app(
    command: str,
    port: int = 8000,
    approval_id: str | None = None,
    project_id: str | None = None,
) -> dict[str, Any]:
    """Start an app server in the sandbox (High-risk: creates a pending Approval if unapproved)."""
    if not command.strip():
        raise ValidationFailed("command must be non-empty", field="command")
    if not approval_id:
        approval = _require_approval(project_id, "build_run.start_app", f"{command}:{port}")
        return {"status": "approval_required", "approval": approval, "project_id": project_id}
    return api_client.call(
        "POST",
        "/api/build-run/start",
        {"project_id": project_id, "command": command, "port": port, "approval_id": approval_id},
    )


def build_run_logs(app_id: str, project_id: str | None = None) -> dict[str, Any]:
    """Fetch logs for a running sandbox app."""
    return api_client.call("GET", f"/api/build-run/{app_id}/logs?project_id={project_id or ''}")


def build_run_health(app_id: str, project_id: str | None = None) -> dict[str, Any]:
    """Check health of a running sandbox app."""
    return api_client.call("GET", f"/api/build-run/{app_id}/health?project_id={project_id or ''}")


TERMINAL_TESTS_BUILD_TOOLS: tuple[ToolSpec, ...] = (
    ToolSpec("terminal.create", "terminal", "Create a scoped terminal session.", {"type": "object", "properties": {"cwd": {"type": "string"}}, "additionalProperties": False}, "medium", terminal_create),
    ToolSpec("terminal.exec", "terminal", "Execute a command in a terminal session.", {"type": "object", "properties": {"session_id": {"type": "string"}, "command": {"type": "string"}}, "required": ["session_id", "command"], "additionalProperties": False}, "medium", terminal_exec),
    ToolSpec("terminal.read_output", "terminal", "Read output from a terminal session.", {"type": "object", "properties": {"session_id": {"type": "string"}}, "required": ["session_id"], "additionalProperties": False}, "low", terminal_read_output),
    ToolSpec("terminal.kill", "terminal", "Terminate a terminal session.", {"type": "object", "properties": {"session_id": {"type": "string"}}, "required": ["session_id"], "additionalProperties": False}, "medium", terminal_kill),
    ToolSpec("tests.discover", "tests", "Discover tests in the workspace.", {"type": "object", "properties": {"path": {"type": "string"}}, "additionalProperties": False}, "low", tests_discover),
    ToolSpec("tests.run", "tests", "Run tests in the workspace container.", {"type": "object", "properties": {"target": {"type": "string"}}, "additionalProperties": False}, "medium", tests_run),
    ToolSpec("tests.results", "tests", "Fetch test run results.", {"type": "object", "properties": {"run_id": {"type": "string"}}, "additionalProperties": False}, "low", tests_results),
    ToolSpec("build_run.start_app", "build_run", "Start an app server in the sandbox (High-risk; requires Approval).", {"type": "object", "properties": {"command": {"type": "string"}, "port": {"type": "integer"}, "approval_id": {"type": "string"}}, "required": ["command"], "additionalProperties": False}, "high", build_run_start_app),
    ToolSpec("build_run.logs", "build_run", "Fetch logs for a running sandbox app.", {"type": "object", "properties": {"app_id": {"type": "string"}}, "required": ["app_id"], "additionalProperties": False}, "low", build_run_logs),
    ToolSpec("build_run.health", "build_run", "Check health of a running sandbox app.", {"type": "object", "properties": {"app_id": {"type": "string"}}, "required": ["app_id"], "additionalProperties": False}, "low", build_run_health),
)
