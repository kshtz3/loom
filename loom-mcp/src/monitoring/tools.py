"""MCP tool definitions for the monitoring group - live status of Loom's control plane.

Exposed over Streamable HTTP loom-mcp so external IDEs (VS Code, Antigravity, Cursor,
Claude Code, Kiro) can observe Loom's capacity, runners, agents, tasks, kill switch,
and recent runs in real time - all project-scoped and authenticated via Layer-1 API keys.
"""
from typing import Any

from lib import client as api_client
from lib.errors import ValidationFailed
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


def _agent_status(project_id: str | None = None) -> Any:
    """Query live status of all registered agents in the project."""
    params: dict[str, Any] = {}
    if project_id:
        params["project_id"] = project_id
    return api_client.call("GET", "/api/agents", params=params or None)


def _agent_heartbeat(agent_id: str, project_id: str | None = None) -> Any:
    """Send a live liveness heartbeat so an agent (e.g. external IDE orchestrator) stays online."""
    if not isinstance(agent_id, str) or not agent_id.strip():
        raise ValidationFailed("agent_id must be a non-empty string", field="agent_id")
    cleaned = agent_id.strip()
    if "/" in cleaned or "\\" in cleaned or ".." in cleaned:
        raise ValidationFailed("Invalid agent_id", field="agent_id")
    return api_client.call("POST", f"/api/agents/{cleaned}/heartbeat")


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
    ToolSpec(
        name="monitoring.agent_status",
        group="monitoring",
        description="Query live status, state, role, model, and concurrency for all project agents.",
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
        handler=_agent_status,
    ),
    ToolSpec(
        name="monitoring.agent_heartbeat",
        group="monitoring",
        description="Send a live heartbeat for an agent so external IDE orchestrators remain online and assignable.",
        input_schema={
            "type": "object",
            "properties": {
                "agent_id": {
                    "type": "string",
                    "description": "Agent identifier to mark online.",
                },
                "project_id": {
                    "type": "string",
                    "description": "Optional project scope identifier.",
                },
            },
            "required": ["agent_id"],
            "additionalProperties": False,
        },
        risk_class="low",
        handler=_agent_heartbeat,
    ),
)
