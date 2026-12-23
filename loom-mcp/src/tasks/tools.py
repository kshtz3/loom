"""MCP tool definitions for the tasks group."""
from typing import Any

from lib import client as api_client
from lib.errors import CrossProjectAccessError, ValidationFailed
from lib.spec import ToolSpec
from tasks.reporting import REPORTING_TOOLS


def _check_project_match(data: Any, project_id: str | None, field: str = "task_id") -> Any:
    """Verify a returned task belongs to the caller's project when project_id is bound."""
    if project_id and isinstance(data, dict):
        owner_project = data.get("project_id")
        if owner_project and owner_project != project_id:
            raise CrossProjectAccessError(
                "Task belongs to another project outside caller scope",
                field=field,
                retryable=False,
            )
    return data


def _my_tasks(agent_id: str, project_id: str | None = None) -> Any:
    """Fetch tasks currently assigned to or running under the agent."""
    params: dict[str, Any] = {"agent_id": agent_id, "status": "assigned,running"}
    if project_id:
        params["project_id"] = project_id
    return api_client.call("GET", "/api/tasks", params=params)


def _ready_tasks(project_id: str) -> Any:
    """Fetch unassigned ready tasks in a project."""
    return api_client.call("GET", "/api/tasks", params={"project_id": project_id, "status": "ready"})


def _get_task(task_id: str, project_id: str | None = None) -> Any:
    """Fetch full details for a single task."""
    data = api_client.call("GET", f"/api/tasks/{task_id}")
    return _check_project_match(data, project_id, field="task_id")


def _create_task(
    project_id: str,
    title: str,
    description: str = "",
    acceptance: list[str] | None = None,
    component: str = "",
    touches: list[str] | None = None,
    depends_on: list[str] | None = None,
    priority: int = 3,
    parent_id: str | None = None,
    mission_id: str | None = None,
) -> Any:
    """Create a new task inside the caller's project."""
    if not isinstance(title, str) or len(title.strip()) < 3:
        raise ValidationFailed("title must be at least 3 characters", field="title")
    body: dict[str, Any] = {
        "project_id": project_id,
        "title": title.strip(),
        "description": description,
        "acceptance": list(acceptance or []),
        "component": component,
        "touches": list(touches or []),
        "depends_on": list(depends_on or []),
        "priority": priority,
        "parent_id": parent_id,
        "mission_id": mission_id,
    }
    return api_client.call("POST", "/api/tasks", body)


def _update_task(
    task_id: str,
    title: str | None = None,
    description: str | None = None,
    acceptance: list[str] | None = None,
    touches: list[str] | None = None,
    priority: int | None = None,
    project_id: str | None = None,
) -> Any:
    """Update editable fields on an existing task."""
    patch: dict[str, Any] = {}
    if title is not None:
        patch["title"] = title
    if description is not None:
        patch["description"] = description
    if acceptance is not None:
        patch["acceptance"] = acceptance
    if touches is not None:
        patch["touches"] = touches
    if priority is not None:
        patch["priority"] = priority
    if not patch:
        raise ValidationFailed("At least one editable field is required", field="arguments")
    if project_id:
        _check_project_match(api_client.call("GET", f"/api/tasks/{task_id}"), project_id, field="task_id")
    return api_client.call("PATCH", f"/api/tasks/{task_id}", patch)


def _decompose_task(
    task_id: str,
    project_id: str,
    subtasks: list[dict[str, Any]],
) -> Any:
    """Decompose a parent task into child subtasks within the caller's project."""
    if not isinstance(subtasks, list) or not subtasks:
        raise ValidationFailed("subtasks must be a non-empty list", field="subtasks")
    created: list[Any] = []
    for idx, item in enumerate(subtasks):
        if not isinstance(item, dict) or not isinstance(item.get("title"), str) or len(item["title"].strip()) < 3:
            raise ValidationFailed(f"subtasks[{idx}].title must be at least 3 characters", field="subtasks")
        created.append(
            _create_task(
                project_id=project_id,
                title=item["title"],
                description=str(item.get("description", "")),
                acceptance=item.get("acceptance"),
                component=str(item.get("component", "")),
                touches=item.get("touches"),
                depends_on=item.get("depends_on"),
                priority=int(item.get("priority", 3)),
                parent_id=task_id,
                mission_id=item.get("mission_id"),
            )
        )
    return {"parent_id": task_id, "project_id": project_id, "subtasks": created}


def _claim_task(agent_id: str, task_id: str) -> Any:
    """Claim a ready task for execution."""
    return api_client.call("POST", f"/api/tasks/{task_id}/claim", {"agent_id": agent_id})


def _report_progress(agent_id: str, task_id: str, note: str) -> Any:
    """Record a progress note on a running task."""
    return api_client.call("POST", f"/api/tasks/{task_id}/progress", {"agent_id": agent_id, "note": note})


def _complete_task(agent_id: str, task_id: str, result: str, success: bool = True) -> Any:
    """Mark a running task complete and queue review."""
    return api_client.call(
        "POST",
        f"/api/tasks/{task_id}/complete",
        {"agent_id": agent_id, "result": result, "success": success},
    )


def _dispatch_cycle(project_id: str | None = None) -> Any:
    """Trigger an immediate orchestrator and task dispatch cycle."""
    body: dict[str, Any] = {"project_id": project_id} if project_id else {}
    reply = api_client.call("POST", "/api/orchestrator/dispatch", body)
    if isinstance(reply, dict) and reply.get("error") == 404:
        return api_client.call("POST", "/api/orchestrator/cycle")
    return reply


GROUP_TOOLS: tuple[ToolSpec, ...] = (
    ToolSpec(
        name="my_tasks",
        group="tasks",
        description="List tasks currently assigned to or running under the caller agent.",
        input_schema={
            "type": "object",
            "properties": {
                "agent_id": {"type": "string", "description": "Caller agent identifier."},
                "project_id": {"type": "string", "description": "Optional project scope identifier."},
            },
            "required": ["agent_id"],
            "additionalProperties": False,
        },
        risk_class="low",
        handler=_my_tasks,
    ),
    ToolSpec(
        name="ready_tasks",
        group="tasks",
        description="List unassigned ready tasks in an authorized project.",
        input_schema={
            "type": "object",
            "properties": {
                "project_id": {"type": "string", "description": "Target project identifier."},
            },
            "required": ["project_id"],
            "additionalProperties": False,
        },
        risk_class="low",
        handler=_ready_tasks,
    ),
    ToolSpec(
        name="get_task",
        group="tasks",
        description="Retrieve full task detail including description, acceptance criteria, touches, and runs.",
        input_schema={
            "type": "object",
            "properties": {
                "task_id": {"type": "string", "description": "Task identifier."},
                "project_id": {"type": "string", "description": "Optional project scope identifier."},
            },
            "required": ["task_id"],
            "additionalProperties": False,
        },
        risk_class="low",
        handler=_get_task,
    ),
    ToolSpec(
        name="create_task",
        group="tasks",
        description="Create a new task inside the caller's authorized project.",
        input_schema={
            "type": "object",
            "properties": {
                "project_id": {"type": "string", "description": "Target project identifier."},
                "title": {"type": "string", "minLength": 3, "maxLength": 240, "description": "Short task title."},
                "description": {"type": "string", "default": "", "description": "Detailed task instructions."},
                "acceptance": {
                    "type": "array",
                    "items": {"type": "string"},
                    "default": [],
                    "description": "Acceptance criteria list.",
                },
                "component": {"type": "string", "default": "", "description": "Owning component name."},
                "touches": {
                    "type": "array",
                    "items": {"type": "string"},
                    "default": [],
                    "description": "Files or modules touched by the task.",
                },
                "depends_on": {
                    "type": "array",
                    "items": {"type": "string"},
                    "default": [],
                    "description": "Prerequisite task identifiers.",
                },
                "priority": {"type": "integer", "minimum": 1, "maximum": 5, "default": 3},
                "parent_id": {"type": ["string", "null"], "default": None, "description": "Optional parent task id."},
                "mission_id": {"type": ["string", "null"], "default": None, "description": "Optional mission id."},
            },
            "required": ["project_id", "title"],
            "additionalProperties": False,
        },
        risk_class="medium",
        handler=_create_task,
    ),
    ToolSpec(
        name="update_task",
        group="tasks",
        description="Update editable fields of an existing task within the caller's project.",
        input_schema={
            "type": "object",
            "properties": {
                "task_id": {"type": "string", "description": "Task identifier to update."},
                "project_id": {"type": "string", "description": "Optional project scope identifier."},
                "title": {"type": "string", "minLength": 3, "maxLength": 240},
                "description": {"type": "string"},
                "acceptance": {"type": "array", "items": {"type": "string"}},
                "touches": {"type": "array", "items": {"type": "string"}},
                "priority": {"type": "integer", "minimum": 1, "maximum": 5},
            },
            "required": ["task_id"],
            "additionalProperties": False,
        },
        risk_class="medium",
        handler=_update_task,
    ),
    ToolSpec(
        name="decompose_task",
        group="tasks",
        description="Decompose a parent task into one or more child subtasks in the same project.",
        input_schema={
            "type": "object",
            "properties": {
                "task_id": {"type": "string", "description": "Parent task identifier."},
                "project_id": {"type": "string", "description": "Target project identifier."},
                "subtasks": {
                    "type": "array",
                    "minItems": 1,
                    "items": {
                        "type": "object",
                        "properties": {
                            "title": {"type": "string", "minLength": 3, "maxLength": 240},
                            "description": {"type": "string", "default": ""},
                            "acceptance": {"type": "array", "items": {"type": "string"}},
                            "component": {"type": "string", "default": ""},
                            "touches": {"type": "array", "items": {"type": "string"}},
                            "depends_on": {"type": "array", "items": {"type": "string"}},
                            "priority": {"type": "integer", "minimum": 1, "maximum": 5, "default": 3},
                            "mission_id": {"type": ["string", "null"], "default": None},
                        },
                        "required": ["title"],
                        "additionalProperties": False,
                    },
                    "description": "Child subtask specifications.",
                },
            },
            "required": ["task_id", "project_id", "subtasks"],
            "additionalProperties": False,
        },
        risk_class="medium",
        handler=_decompose_task,
    ),
    ToolSpec(
        name="claim_task",
        group="tasks",
        description="Claim and start a ready task if authorized and dependencies are satisfied.",
        input_schema={
            "type": "object",
            "properties": {
                "agent_id": {"type": "string", "description": "Caller agent identifier."},
                "task_id": {"type": "string", "description": "Task identifier to claim."},
            },
            "required": ["agent_id", "task_id"],
            "additionalProperties": False,
        },
        risk_class="medium",
        handler=_claim_task,
    ),
    ToolSpec(
        name="report_progress",
        group="tasks",
        description="Record a progress note on a running task.",
        input_schema={
            "type": "object",
            "properties": {
                "agent_id": {"type": "string", "description": "Caller agent identifier."},
                "task_id": {"type": "string", "description": "Running task identifier."},
                "note": {"type": "string", "description": "Progress summary note."},
            },
            "required": ["agent_id", "task_id", "note"],
            "additionalProperties": False,
        },
        risk_class="low",
        handler=_report_progress,
    ),
    ToolSpec(
        name="complete_task",
        group="tasks",
        description="Complete a running task with a summary of changed files and verification results.",
        input_schema={
            "type": "object",
            "properties": {
                "agent_id": {"type": "string", "description": "Caller agent identifier."},
                "task_id": {"type": "string", "description": "Running task identifier."},
                "result": {"type": "string", "description": "Summary of changes and verification."},
                "success": {"type": "boolean", "default": True, "description": "Whether the task succeeded."},
            },
            "required": ["agent_id", "task_id", "result"],
            "additionalProperties": False,
        },
        risk_class="medium",
        handler=_complete_task,
    ),
    ToolSpec(
        name="tasks.dispatch_cycle",
        group="tasks",
        description="Trigger an immediate orchestrator and task dispatch cycle across ready tasks and online agents.",
        input_schema={
            "type": "object",
            "properties": {
                "project_id": {
                    "type": "string",
                    "description": "Optional project scope identifier.",
                },
            },
            "additionalProperties": False,
        },
        risk_class="medium",
        handler=_dispatch_cycle,
    ),
) + REPORTING_TOOLS
