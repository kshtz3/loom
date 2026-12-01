"""Scoped read-only workspace, quality, and artifact inspection tools (ADR-011 De-IDE)."""
from typing import Any

from files.tools import resolve_worktree_root, validate_worktree_path
from lib import client as api_client
from lib.spec import ToolSpec

PRUNED_IDE_TOOLS: frozenset[str] = frozenset(
    {
        "editor.apply_edit",
        "editor.format",
        "browser.navigate",
        "browser.click",
    }
)


def _resolve_path(path: str, project_id: str | None) -> Any:
    root = resolve_worktree_root(project_id or "")
    return validate_worktree_path(root, path)


def editor_open(path: str, project_id: str | None = None) -> dict[str, Any]:
    """Read a file inside the agent's worktree (read-only)."""
    resolved = _resolve_path(path, project_id)
    content = resolved.read_text(encoding="utf-8", errors="replace") if resolved.is_file() else ""
    return {"path": str(resolved), "content": content, "project_id": project_id}


def quality_lint(path: str = ".", project_id: str | None = None) -> dict[str, Any]:
    """Run static lint checks on a worktree path."""
    resolved = _resolve_path(path, project_id)
    return api_client.call("POST", "/api/quality/lint", {"project_id": project_id, "path": str(resolved)})


def quality_type_check(path: str = ".", project_id: str | None = None) -> dict[str, Any]:
    """Run static type checks on a worktree path."""
    resolved = _resolve_path(path, project_id)
    return api_client.call("POST", "/api/quality/type-check", {"project_id": project_id, "path": str(resolved)})


def quality_sonar_scan(project_id: str | None = None) -> dict[str, Any]:
    """Trigger a SonarQube scan for the caller's project."""
    return api_client.call("POST", "/api/quality/sonar-scan", {"project_id": project_id})


def quality_findings(project_id: str | None = None) -> dict[str, Any]:
    """Fetch quality and Sonar findings for the caller's project."""
    return api_client.call("GET", f"/api/quality/findings?project_id={project_id or ''}")


def browser_read_dom(selector: str = "body", project_id: str | None = None) -> dict[str, Any]:
    """Read DOM content from a captured sandboxed browser artifact."""
    return api_client.call("POST", "/api/browser/read-dom", {"project_id": project_id, "selector": selector})


def browser_screenshot(label: str = "capture", project_id: str | None = None) -> dict[str, Any]:
    """Capture a read-only screenshot artifact from the sandboxed browser."""
    return api_client.call("POST", "/api/browser/screenshot", {"project_id": project_id, "label": label})


_PATH_SCHEMA = {
    "type": "object",
    "properties": {"path": {"type": "string", "minLength": 1}},
    "required": ["path"],
    "additionalProperties": False,
}

EDITOR_QUALITY_BROWSER_TOOLS: tuple[ToolSpec, ...] = (
    ToolSpec("editor.open", "editor", "Read a file in the agent's worktree.", _PATH_SCHEMA, "low", editor_open),
    ToolSpec("quality.lint", "quality", "Run linter on a worktree path.", _PATH_SCHEMA, "low", quality_lint),
    ToolSpec("quality.type_check", "quality", "Run type checker on a worktree path.", _PATH_SCHEMA, "low", quality_type_check),
    ToolSpec("quality.sonar_scan", "quality", "Run SonarQube scan for the project.", {"type": "object", "properties": {}, "additionalProperties": False}, "medium", quality_sonar_scan),
    ToolSpec("quality.findings", "quality", "List quality findings for the project.", {"type": "object", "properties": {}, "additionalProperties": False}, "low", quality_findings),
    ToolSpec(
        "browser.read_dom",
        "browser",
        "Read DOM text from the sandboxed browser.",
        {"type": "object", "properties": {"selector": {"type": "string"}}, "additionalProperties": False},
        "low",
        browser_read_dom,
    ),
    ToolSpec(
        "browser.screenshot",
        "browser",
        "Capture a screenshot in the sandboxed browser.",
        {"type": "object", "properties": {"label": {"type": "string"}}, "additionalProperties": False},
        "low",
        browser_screenshot,
    ),
)
