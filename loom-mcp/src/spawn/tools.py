"""MCP tool definitions for the spawn group."""
from typing import Any

from loom_common.errors import NotImplementedYet

from lib.spec import ToolSpec


def _create_subtask(
    agent_id: str,
    parent_task_id: str,
    title: str,
    description: str,
    acceptance: list[str],
    touches: list[str],
    priority: int = 3,
) -> Any:
    """Create a child subtask under a parent task."""
    from lib.client import call

    parent = call("GET", f"/api/tasks/{parent_task_id}")
    if not isinstance(parent, dict) or "project_id" not in parent:
        return parent
    return call(
        "POST",
        "/api/tasks",
        {
            "project_id": parent["project_id"],
            "mission_id": parent.get("mission_id"),
            "parent_id": parent_task_id,
            "title": title,
            "description": f"{description}\n\nRequested by {agent_id} for {parent_task_id}.",
            "acceptance": acceptance,
            "component": parent.get("component", ""),
            "touches": touches,
            "priority": priority,
        },
    )


def _spawn_status(task_id: str) -> Any:
    """Check the status of spawned subtasks under a parent task."""
    raise NotImplementedYet("spawn.status is not wired yet", field="tool")


GROUP_TOOLS: tuple[ToolSpec, ...] = (
    ToolSpec(
        name="create_subtask",
        group="spawn",
        description="Split work into a subagent task whose touched paths stay inside the parent task paths.",
        input_schema={
            "type": "object",
            "properties": {
                "agent_id": {"type": "string", "description": "Caller agent identifier."},
                "parent_task_id": {"type": "string", "description": "Parent task identifier."},
                "title": {"type": "string", "description": "Short subtask title."},
                "description": {"type": "string", "description": "Subtask instructions."},
                "acceptance": {"type": "array", "items": {"type": "string"}},
                "touches": {"type": "array", "items": {"type": "string"}},
                "priority": {"type": "integer", "minimum": 1, "maximum": 5, "default": 3},
            },
            "required": ["agent_id", "parent_task_id", "title", "description", "acceptance", "touches"],
            "additionalProperties": False,
        },
        risk_class="medium",
        handler=_create_subtask,
    ),
    ToolSpec(
        name="spawn_status",
        group="spawn",
        description="Inspect execution status of subtasks spawned from a parent task.",
        input_schema={
            "type": "object",
            "properties": {
                "task_id": {"type": "string", "description": "Parent task identifier."},
            },
            "required": ["task_id"],
            "additionalProperties": False,
        },
        risk_class="low",
        handler=_spawn_status,
    ),
)
