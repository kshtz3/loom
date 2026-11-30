"""MCP tool definitions for the knowledge group, scoped strictly to project_id."""
from typing import Any

from lib import client as api_client
from lib.errors import CrossProjectAccessError, ValidationFailed
from lib.spec import ToolSpec


def _require_project_id(project_id: str) -> str:
    if not isinstance(project_id, str) or not project_id.strip():
        raise ValidationFailed("project_id must be a non-empty string", field="project_id")
    return project_id.strip()


def _validate_safe_id(value: str, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValidationFailed(f"{field} must be a non-empty string", field=field)
    cleaned = value.strip()
    if "/" in cleaned or "\\" in cleaned or ".." in cleaned:
        raise CrossProjectAccessError(f"invalid {field}", field=field)
    return cleaned


def search_knowledge(
    project_id: str,
    query: str,
    token_budget: int = 2000,
    limit: int = 10,
    kind: str | None = None,
) -> Any:
    """Search indexed project knowledge entries scoped to project_id."""
    pid = _require_project_id(project_id)
    params: dict[str, Any] = {
        "project_id": pid,
        "query": query or "",
        "token_budget": token_budget,
        "limit": limit,
    }
    if kind:
        params["kind"] = kind
    return api_client.call("GET", "/api/knowledge/search", params=params)


def write_finding(
    project_id: str,
    task_id: str,
    title: str,
    content: str,
    source_path: str | None = None,
    kind: str = "finding",
) -> Any:
    """Write a task finding into the project-scoped knowledge store."""
    pid = _require_project_id(project_id)
    clean_task_id = _validate_safe_id(task_id, "task_id")
    if not isinstance(title, str) or not title.strip():
        raise ValidationFailed("title must be a non-empty string", field="title")
    if not isinstance(content, str) or not content.strip():
        raise ValidationFailed("content must be a non-empty string", field="content")
    body: dict[str, Any] = {
        "project_id": pid,
        "task_id": clean_task_id,
        "title": title.strip(),
        "content": content.strip(),
        "kind": kind,
    }
    if source_path is not None:
        body["source_path"] = source_path
    return api_client.call("POST", "/api/knowledge/findings", body=body)


def get_knowledge_entry(project_id: str, entry_id: str) -> Any:
    """Retrieve a single knowledge entry by ID within project_id."""
    pid = _require_project_id(project_id)
    eid = _validate_safe_id(entry_id, "entry_id")
    return api_client.call("GET", f"/api/knowledge/{eid}", params={"project_id": pid})


GROUP_TOOLS: tuple[ToolSpec, ...] = (
    ToolSpec(
        name="search_knowledge",
        group="knowledge",
        description="Search indexed project knowledge, ADRs, findings, and notes scoped to the caller project.",
        input_schema={
            "type": "object",
            "properties": {
                "project_id": {"type": "string", "description": "Target project identifier."},
                "query": {"type": "string", "description": "Search query text."},
                "token_budget": {"type": "integer", "minimum": 1, "maximum": 32000, "default": 2000},
                "limit": {"type": "integer", "minimum": 1, "maximum": 50, "default": 10},
                "kind": {
                    "type": "string",
                    "enum": ["file", "document", "decision", "finding", "defect", "test_result"],
                },
            },
            "required": ["project_id", "query"],
            "additionalProperties": False,
        },
        risk_class="low",
        handler=search_knowledge,
    ),
    ToolSpec(
        name="write_finding",
        group="knowledge",
        description="Write a task finding, decision, defect, or test result into the project knowledge store.",
        input_schema={
            "type": "object",
            "properties": {
                "project_id": {"type": "string", "description": "Target project identifier."},
                "task_id": {"type": "string", "description": "Source task identifier."},
                "title": {"type": "string", "description": "Short finding title."},
                "content": {"type": "string", "description": "Detailed finding content."},
                "source_path": {"type": "string", "description": "Optional related file path."},
                "kind": {
                    "type": "string",
                    "enum": ["finding", "defect", "decision", "test_result", "document"],
                    "default": "finding",
                },
            },
            "required": ["project_id", "task_id", "title", "content"],
            "additionalProperties": False,
        },
        risk_class="low",
        handler=write_finding,
    ),
    ToolSpec(
        name="get_knowledge_entry",
        group="knowledge",
        description="Fetch a single project knowledge entry by identifier.",
        input_schema={
            "type": "object",
            "properties": {
                "project_id": {"type": "string", "description": "Target project identifier."},
                "entry_id": {"type": "string", "description": "Knowledge entry identifier."},
            },
            "required": ["project_id", "entry_id"],
            "additionalProperties": False,
        },
        risk_class="low",
        handler=get_knowledge_entry,
    ),
)
