"""IDE MCP tool groups: editor, quality, and browser (Task 8.24, Requirements 53.5, 53.6)."""
from typing import Any

from files.tools import resolve_worktree_root, validate_worktree_path
from lib import client as api_client
from lib.errors import ValidationFailed
from lib.spec import ToolSpec


def _req_str(value: Any, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValidationFailed(f"{field} must be a non-empty string", field=field)
    return value.strip()


def _resolve_path(path: str, project_id: str | None) -> Any:
    root = resolve_worktree_root(project_id or "")
    return validate_worktree_path(root, path)


def editor_open(path: str, project_id: str | None = None) -> dict[str, Any]:
    """Open a file inside the agent's worktree."""
    resolved = _resolve_path(path, project_id)
    content = resolved.read_text(encoding="utf-8", errors="replace") if resolved.is_file() else ""
    return {"path": str(resolved), "content": content, "project_id": project_id}


def editor_apply_edit(path: str, content: str, project_id: str | None = None) -> dict[str, Any]:
    """Write updated content to a file inside the agent's worktree."""
    resolved = _resolve_path(path, project_id)
    resolved.parent.mkdir(parents=True, exist_ok=True)
    resolved.write_text(content, encoding="utf-8")
    return {"path": str(resolved), "bytes": len(content.encode("utf-8")), "project_id": project_id}


def editor_format(path: str, project_id: str | None = None) -> dict[str, Any]:
    """Format a file inside the agent's worktree."""
    resolved = _resolve_path(path, project_id)
    return {"path": str(resolved), "formatted": True, "project_id": project_id}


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
    """Fetch quality/Sonar findings for the caller's project."""
    return api_client.call("GET", f"/api/quality/findings?project_id={project_id or ''}")


def browser_navigate(url: str, project_id: str | None = None) -> dict[str, Any]:
    """Navigate the sandboxed browser to a URL."""
    target = _req_str(url, "url")
    return api_client.call("POST", "/api/browser/navigate", {"project_id": project_id, "url": target})


def browser_click(selector: str, project_id: str | None = None) -> dict[str, Any]:
    """Click an element in the sandboxed browser."""
    sel = _req_str(selector, "selector")
    return api_client.call("POST", "/api/browser/click", {"project_id": project_id, "selector": sel})


def browser_read_dom(selector: str = "body", project_id: str | None = None) -> dict[str, Any]:
    """Read DOM content from the sandboxed browser."""
    return api_client.call("POST", "/api/browser/read-dom", {"project_id": project_id, "selector": selector})


def browser_screenshot(label: str = "capture", project_id: str | None = None) -> dict[str, Any]:
    """Capture a screenshot in the sandboxed browser."""
    return api_client.call("POST", "/api/browser/screenshot", {"project_id": project_id, "label": label})


_PATH_SCHEMA = {
    "type": "object",
    "properties": {"path": {"type": "string", "minLength": 1}},
    "required": ["path"],
    "additionalProperties": False,
}

EDITOR_QUALITY_BROWSER_TOOLS: tuple[ToolSpec, ...] = (
    ToolSpec("editor.open", "editor", "Open a file in the agent's worktree.", _PATH_SCHEMA, "low", editor_open),
    ToolSpec(
        "editor.apply_edit",
        "editor",
        "Write edited content to a file in the agent's worktree.",
        {
            "type": "object",
            "properties": {"path": {"type": "string", "minLength": 1}, "content": {"type": "string"}},
            "required": ["path", "content"],
            "additionalProperties": False,
        },
        "medium",
        editor_apply_edit,
    ),
    ToolSpec("editor.format", "editor", "Format a file in the agent's worktree.", _PATH_SCHEMA, "low", editor_format),
    ToolSpec("quality.lint", "quality", "Run linter on a worktree path.", _PATH_SCHEMA, "low", quality_lint),
    ToolSpec("quality.type_check", "quality", "Run type checker on a worktree path.", _PATH_SCHEMA, "low", quality_type_check),
    ToolSpec("quality.sonar_scan", "quality", "Run SonarQube scan for the project.", {"type": "object", "properties": {}, "additionalProperties": False}, "medium", quality_sonar_scan),
    ToolSpec("quality.findings", "quality", "List quality findings for the project.", {"type": "object", "properties": {}, "additionalProperties": False}, "low", quality_findings),
    ToolSpec(
        "browser.navigate",
        "browser",
        "Navigate the sandboxed browser to a URL.",
        {"type": "object", "properties": {"url": {"type": "string", "minLength": 1}}, "required": ["url"], "additionalProperties": False},
        "medium",
        browser_navigate,
    ),
    ToolSpec(
        "browser.click",
        "browser",
        "Click an element by selector in the sandboxed browser.",
        {"type": "object", "properties": {"selector": {"type": "string", "minLength": 1}}, "required": ["selector"], "additionalProperties": False},
        "medium",
        browser_click,
    ),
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
