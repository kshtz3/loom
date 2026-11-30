"""MCP tool definitions for the board group."""
from typing import Any

from lib import client as api_client
from lib.errors import CrossProjectAccessError, ValidationFailed
from lib.spec import ToolSpec


def _move_task(
    task_id: str,
    status: str,
    note: str = "",
    project_id: str | None = None,
) -> Any:
    """Move a task to another status along the state machine."""
    if not isinstance(status, str) or not status.strip():
        raise ValidationFailed("status must be a non-empty string", field="status")
    if project_id:
        task_data = api_client.call("GET", f"/api/tasks/{task_id}")
        if isinstance(task_data, dict):
            owner_project = task_data.get("project_id")
            if owner_project and owner_project != project_id:
                raise CrossProjectAccessError(
                    "Task belongs to another project outside caller scope",
                    field="task_id",
                    retryable=False,
                )
    return api_client.call(
        "POST",
        f"/api/tasks/{task_id}/transition",
        {"status": status.strip(), "note": note},
    )


def _list_projects(project_id: str | None = None) -> Any:
    """List registered projects visible within the caller's token scope."""
    data = api_client.call("GET", "/api/projects")
    if project_id and isinstance(data, list):
        return [item for item in data if isinstance(item, dict) and item.get("id") == project_id]
    return data


def _project_context(project_id: str) -> Any:
    """Fetch components, git state, and key documents for a project."""
    return api_client.call("GET", f"/api/projects/{project_id}/context")


def _mission_status(mission_id: str, project_id: str | None = None) -> Any:
    """Fetch mission progress across tasks, components, and blockers."""
    data = api_client.call("GET", f"/api/missions/{mission_id}")
    if project_id and isinstance(data, dict):
        owner_project = data.get("project_id")
        if owner_project and owner_project != project_id:
            raise CrossProjectAccessError(
                "Mission belongs to another project outside caller scope",
                field="mission_id",
                retryable=False,
            )
    return data


GROUP_TOOLS: tuple[ToolSpec, ...] = (
    ToolSpec(
        name="move_task",
        group="board",
        description="Transition a task to a target status on the project board.",
        input_schema={
            "type": "object",
            "properties": {
                "task_id": {"type": "string", "description": "Task identifier."},
                "status": {"type": "string", "description": "Target task status."},
                "note": {"type": "string", "default": "", "description": "Optional transition note."},
                "project_id": {"type": "string", "description": "Optional project scope identifier."},
            },
            "required": ["task_id", "status"],
            "additionalProperties": False,
        },
        risk_class="medium",
        handler=_move_task,
    ),
    ToolSpec(
        name="list_projects",
        group="board",
        description="List registered projects visible within the caller's token scope.",
        input_schema={
            "type": "object",
            "properties": {
                "project_id": {"type": "string", "description": "Optional project scope identifier."},
            },
            "additionalProperties": False,
        },
        risk_class="low",
        handler=_list_projects,
    ),
    ToolSpec(
        name="project_context",
        group="board",
        description="Inspect project components, git state, and key documents.",
        input_schema={
            "type": "object",
            "properties": {
                "project_id": {"type": "string", "description": "Target project identifier."},
            },
            "required": ["project_id"],
            "additionalProperties": False,
        },
        risk_class="low",
        handler=_project_context,
    ),
    ToolSpec(
        name="mission_status",
        group="board",
        description="Get plan progress for a mission including tasks by status, blockers, and active runs.",
        input_schema={
            "type": "object",
            "properties": {
                "mission_id": {"type": "string", "description": "Mission identifier."},
                "project_id": {"type": "string", "description": "Optional project scope identifier."},
            },
            "required": ["mission_id"],
            "additionalProperties": False,
        },
        risk_class="low",
        handler=_mission_status,
    ),
)
