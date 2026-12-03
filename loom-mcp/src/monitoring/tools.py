"""MCP tool definitions for the monitoring group - live status of Loom's control plane.

Exposed over Streamable HTTP loom-mcp so external IDEs (VS Code, Antigravity, Cursor,
Claude Code, Kiro) can observe Loom's capacity, runners, agents, tasks, kill switch,
and recent runs in real time - all project-scoped and authenticated via Layer-1 API keys.
"""
from typing import Any

from lib import client as api_client
from lib.spec import ToolSpec


def _system_status(project_id: str | None = None) -> Any:
    """Return Loom system status: capacity, runners, kill switch, task counts."""
    return api_client.call("GET", "/api/system/status")


def _agents_status(project_id: str | None = None) -> Any:
    """Return all registered agents with their state, role, model, and concurrency."""
    params: dict[str, Any] = {}
    if project_id:
        params["project_id"] = project_id
    return api_client.call("GET", "/api/agents", params=params or None)


def _tasks_status(project_id: str | None = None) -> Any:
    """Return tasks for the project grouped by status."""
    params: dict[str, Any] = {}
    if project_id:
        params["project_id"] = project_id
    return api_client.call("GET", "/api/tasks", params=params or None)


def _runs_status(project_id: str | None = None) -> Any:
    """Return recent headless runs for visibility into dispatch and execution."""
    params: dict[str, Any] = {"limit": 50}
    if project_id:
        params["project_id"] = project_id
    return api_client.call("GET", "/api/runs", params=params or None)


MONITORING_TOOLS: tuple[ToolSpec, ...] = (
    ToolSpec(
        name="system.status",
        group="monitoring",
        description="Loom system status: capacity, host runner slots, kill switch, task counts.",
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
        risk_class="low",
        handler=_system_status,
    ),
    ToolSpec(
        name="agents.status",
        group="monitoring",
        description="Registered agents: id, display name, state, role, model, concurrency.",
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
        risk_class="low",
        handler=_agents_status,
    ),
    ToolSpec(
        name="tasks.status",
        group="monitoring",
        description="Tasks for the project grouped by status (backlog, ready, running, done, failed).",
        input_schema={
            "type": "object",
            "properties": {
                "project_id": {
                    "type": "string",
                    "description": "Target project identifier.",
                },
            },
            "additionalProperties": False,
        },
        risk_class="low",
        handler=_tasks_status,
    ),
    ToolSpec(
        name="runs.status",
        group="monitoring",
        description="Recent headless runs: dispatch, execution, and finish state.",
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
        risk_class="low",
        handler=_runs_status,
    ),
)
