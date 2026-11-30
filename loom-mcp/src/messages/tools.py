"""MCP tool definitions for the messages group."""
import asyncio
import time
from typing import Any

from lib.spec import ToolSpec

POLL_SECONDS = 10


def _register(
    agent_id: str,
    display_name: str,
    ide: str,
    model: str = "",
    capabilities: list[str] | None = None,
    max_concurrency: int = 1,
) -> Any:
    """Register this agent with Loom at session start."""
    from lib.client import call

    return call(
        "POST",
        "/api/agents",
        {
            "id": agent_id,
            "display_name": display_name,
            "runtime": "ide_panel",
            "ide": ide,
            "model": model,
            "capabilities": capabilities or [],
            "max_concurrency": max_concurrency,
        },
    )


def _heartbeat(agent_id: str) -> Any:
    """Send an agent liveness heartbeat."""
    from lib.client import call

    return call("POST", f"/api/agents/{agent_id}/heartbeat")


def _get_inbox(agent_id: str) -> Any:
    """Fetch undelivered messages for the agent and mark them delivered."""
    from lib.client import call

    return call("GET", f"/api/agents/{agent_id}/inbox")


def _ack_message(message_id: int) -> Any:
    """Acknowledge a delivered message."""
    from lib.client import call

    return call("POST", f"/api/messages/{message_id}/ack")


def _send_message(agent_id: str, recipient: str, body: str, task_id: str = "") -> Any:
    """Send a message to another agent or operator."""
    from lib.client import call

    return call(
        "POST",
        "/api/messages",
        {"sender": agent_id, "recipient": recipient, "body": body, "task_id": task_id or None},
    )


async def _wait_for_work(agent_id: str, timeout_seconds: int = 600) -> Any:
    """Block until a message or assigned task arrives while sending heartbeats."""
    from lib.client import call

    deadline = time.monotonic() + max(30, min(timeout_seconds, 1800))
    while time.monotonic() < deadline:
        await asyncio.to_thread(call, "POST", f"/api/agents/{agent_id}/heartbeat")
        inbox = await asyncio.to_thread(call, "GET", f"/api/agents/{agent_id}/inbox")
        tasks = await asyncio.to_thread(
            call,
            "GET",
            "/api/tasks",
            None,
            {"agent_id": agent_id, "status": "assigned,running"},
        )
        if (isinstance(inbox, list) and inbox) or (isinstance(tasks, list) and tasks):
            return {"messages": inbox, "tasks": tasks}
        await asyncio.sleep(POLL_SECONDS)
    return {"messages": [], "tasks": [], "note": "no work yet; call wait_for_work again"}


GROUP_TOOLS: tuple[ToolSpec, ...] = (
    ToolSpec(
        name="register",
        group="messages",
        description="Register this agent with Loom at the start of a session.",
        input_schema={
            "type": "object",
            "properties": {
                "agent_id": {"type": "string", "description": "Agent identifier from bootstrap prompt."},
                "display_name": {"type": "string", "description": "Human-readable agent name."},
                "ide": {"type": "string", "description": "IDE or runtime name."},
                "model": {"type": "string", "default": "", "description": "Model identifier."},
                "capabilities": {"type": "array", "items": {"type": "string"}},
                "max_concurrency": {"type": "integer", "minimum": 1, "default": 1},
            },
            "required": ["agent_id", "display_name", "ide"],
            "additionalProperties": False,
        },
        risk_class="low",
        handler=_register,
    ),
    ToolSpec(
        name="heartbeat",
        group="messages",
        description="Report agent liveness to Loom while working.",
        input_schema={
            "type": "object",
            "properties": {
                "agent_id": {"type": "string", "description": "Caller agent identifier."},
            },
            "required": ["agent_id"],
            "additionalProperties": False,
        },
        risk_class="low",
        handler=_heartbeat,
    ),
    ToolSpec(
        name="get_inbox",
        group="messages",
        description="Fetch undelivered messages for the caller agent and mark them delivered.",
        input_schema={
            "type": "object",
            "properties": {
                "agent_id": {"type": "string", "description": "Caller agent identifier."},
            },
            "required": ["agent_id"],
            "additionalProperties": False,
        },
        risk_class="low",
        handler=_get_inbox,
    ),
    ToolSpec(
        name="ack_message",
        group="messages",
        description="Acknowledge a message after acting on it.",
        input_schema={
            "type": "object",
            "properties": {
                "message_id": {"type": "integer", "description": "Message identifier."},
            },
            "required": ["message_id"],
            "additionalProperties": False,
        },
        risk_class="low",
        handler=_ack_message,
    ),
    ToolSpec(
        name="send_message",
        group="messages",
        description="Send a message to another agent identifier or to the operator.",
        input_schema={
            "type": "object",
            "properties": {
                "agent_id": {"type": "string", "description": "Sender agent identifier."},
                "recipient": {"type": "string", "description": "Recipient agent id or 'operator'."},
                "body": {"type": "string", "description": "Message body."},
                "task_id": {"type": "string", "default": "", "description": "Optional related task id."},
            },
            "required": ["agent_id", "recipient", "body"],
            "additionalProperties": False,
        },
        risk_class="low",
        handler=_send_message,
    ),
    ToolSpec(
        name="wait_for_work",
        group="messages",
        description="Block until a message or assigned task arrives while sending periodic heartbeats.",
        input_schema={
            "type": "object",
            "properties": {
                "agent_id": {"type": "string", "description": "Caller agent identifier."},
                "timeout_seconds": {"type": "integer", "minimum": 30, "maximum": 1800, "default": 600},
            },
            "required": ["agent_id"],
            "additionalProperties": False,
        },
        risk_class="low",
        handler=_wait_for_work,
    ),
)
