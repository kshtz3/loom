"""MCP tools for team leads. Every tool maps to one Conductor API operation."""
import asyncio
import time
from typing import Any

from mcp.server.fastmcp import FastMCP

from conductor_mcp.client import call

mcp = FastMCP("conductor", host="0.0.0.0", port=8001)
POLL_SECONDS = 10


@mcp.tool()
def register(agent_id: str, display_name: str, ide: str, model: str = "",
             capabilities: list[str] | None = None, max_concurrency: int = 1) -> Any:
    """Register this agent with Conductor. Call once at the start of every session.
    agent_id must be the id given in your bootstrap prompt (for example "kiro")."""
    return call("POST", "/api/agents", {"id": agent_id, "display_name": display_name, "runtime": "ide_panel",
                                        "ide": ide, "model": model, "capabilities": capabilities or [],
                                        "max_concurrency": max_concurrency})


@mcp.tool()
def heartbeat(agent_id: str) -> Any:
    """Tell Conductor you are still connected. Call at least every 2 minutes while working."""
    return call("POST", f"/api/agents/{agent_id}/heartbeat")


@mcp.tool()
def get_inbox(agent_id: str) -> Any:
    """Undelivered messages for you (assignments, directives, review feedback). Marks them delivered."""
    return call("GET", f"/api/agents/{agent_id}/inbox")


@mcp.tool()
def ack_message(message_id: int) -> Any:
    """Acknowledge a message after acting on it."""
    return call("POST", f"/api/messages/{message_id}/ack")


@mcp.tool()
def send_message(agent_id: str, recipient: str, body: str, task_id: str = "") -> Any:
    """Send a message to another agent id, or to "operator"."""
    return call("POST", "/api/messages", {"sender": agent_id, "recipient": recipient, "body": body,
                                          "task_id": task_id or None})


@mcp.tool()
def my_tasks(agent_id: str) -> Any:
    """Tasks currently assigned to you or running under you."""
    return call("GET", "/api/tasks", params={"agent_id": agent_id, "status": "assigned,running"})


@mcp.tool()
def ready_tasks(project_id: str) -> Any:
    """Unassigned ready tasks in a project you are authorized for."""
    return call("GET", "/api/tasks", params={"project_id": project_id, "status": "ready"})


@mcp.tool()
def get_task(task_id: str) -> Any:
    """Full task detail: description, acceptance criteria, touches, review notes and runs."""
    return call("GET", f"/api/tasks/{task_id}")


@mcp.tool()
def claim_task(agent_id: str, task_id: str) -> Any:
    """Start a task. Fails if you are not authorized, dependencies are open or paths overlap."""
    return call("POST", f"/api/tasks/{task_id}/claim", {"agent_id": agent_id})


@mcp.tool()
def report_progress(agent_id: str, task_id: str, note: str) -> Any:
    """Record a progress note on your running task (also counts as activity)."""
    return call("POST", f"/api/tasks/{task_id}/progress", {"agent_id": agent_id, "note": note})


@mcp.tool()
def complete_task(agent_id: str, task_id: str, result: str, success: bool = True) -> Any:
    """Finish your running task. result must list files changed, what you did and how you verified it.
    Conductor then queues an independent review."""
    return call("POST", f"/api/tasks/{task_id}/complete", {"agent_id": agent_id, "result": result,
                                                           "success": success})


@mcp.tool()
def create_subtask(agent_id: str, parent_task_id: str, title: str, description: str,
                   acceptance: list[str], touches: list[str], priority: int = 3) -> Any:
    """Split work into a subagent task. Conductor runs it on a free worker (often a headless Cline)
    and reports the result back on the parent task. touches must stay inside the parent's paths."""
    parent = call("GET", f"/api/tasks/{parent_task_id}")
    if not isinstance(parent, dict) or "project_id" not in parent:
        return parent
    return call("POST", "/api/tasks", {
        "project_id": parent["project_id"], "mission_id": parent.get("mission_id"), "parent_id": parent_task_id,
        "title": title, "description": f"{description}\n\nRequested by {agent_id} for {parent_task_id}.",
        "acceptance": acceptance, "component": parent.get("component", ""), "touches": touches,
        "priority": priority})


@mcp.tool()
def list_projects() -> Any:
    """Registered projects with their root path, autonomy and authorized agents."""
    return call("GET", "/api/projects")


@mcp.tool()
def project_context(project_id: str) -> Any:
    """Components, git state and key documents of a project, as the Orchestrator sees them."""
    return call("GET", f"/api/projects/{project_id}/context")


@mcp.tool()
def mission_status(mission_id: str) -> Any:
    """Plan progress for a mission: tasks by status, component and agent, blockers and active runs."""
    return call("GET", f"/api/missions/{mission_id}")


@mcp.tool()
async def wait_for_work(agent_id: str, timeout_seconds: int = 600) -> Any:
    """Block until a message or an assigned task arrives, sending heartbeats meanwhile.
    Call this whenever you are idle so Conductor can hand you work without the operator."""
    deadline = time.monotonic() + max(30, min(timeout_seconds, 1800))
    while time.monotonic() < deadline:
        await asyncio.to_thread(call, "POST", f"/api/agents/{agent_id}/heartbeat")
        inbox = await asyncio.to_thread(call, "GET", f"/api/agents/{agent_id}/inbox")
        tasks = await asyncio.to_thread(call, "GET", "/api/tasks", None,
                                        {"agent_id": agent_id, "status": "assigned,running"})
        if (isinstance(inbox, list) and inbox) or (isinstance(tasks, list) and tasks):
            return {"messages": inbox, "tasks": tasks}
        await asyncio.sleep(POLL_SECONDS)
    return {"messages": [], "tasks": [], "note": "no work yet; call wait_for_work again"}


if __name__ == "__main__":
    mcp.run(transport="streamable-http")