"""MCP tool definitions for the messages group."""
import asyncio
import time
from typing import Any

from lib import client as api_client
from lib.errors import ValidationFailed
from lib.spec import ToolSpec

POLL_SECONDS = 10


def _validate_id(value: str, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValidationFailed(f"{field} must be a non-empty string", field=field)
    cleaned = value.strip()
    if "/" in cleaned or "\\" in cleaned or ".." in cleaned:
        raise ValidationFailed(f"Invalid {field}", field=field)
    return cleaned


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


def _send_message(
    agent_id: str,
    project_id: str,
    recipient: str | None,
    message_type: str,
    payload: dict[str, Any],
    task_id: str = "",
    mission_id: str = "",
) -> Any:
    """Send a typed agent message through the project-scoped agent_messages API.

    project_id and agent_id are bound from the verified Session_Token, never from
    caller arguments, guaranteeing project workspace segregation.
    """
    from lib.client import call

    return call(
        "POST",
        "/api/v1/agent-messages",
        {
            "project_id": project_id,
            "sender_agent_id": agent_id,
            "recipient_agent_id": recipient,
            "message_type": message_type,
            "payload": payload,
            "task_id": task_id or None,
            "mission_id": mission_id or None,
        },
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


def _thread_list(
    project_id: str,
    thread_id: str | None = None,
    mission_id: str | None = None,
    task_id: str | None = None,
    status: str | None = None,
    after_seq: int | None = None,
    limit: int = 50,
) -> Any:
    """List AgentGroupThreads for a project or read messages inside a specific thread."""
    proj = _validate_id(project_id, "project_id")
    capped_limit = max(1, min(int(limit), 200))
    if thread_id is not None and thread_id.strip():
        tid = _validate_id(thread_id, "thread_id")
        params: dict[str, Any] = {"project_id": proj, "limit": capped_limit}
        if after_seq is not None:
            params["after_seq"] = max(0, int(after_seq))
        return api_client.call("GET", f"/api/threads/{tid}/messages", params=params)
    params = {"limit": capped_limit}
    if mission_id:
        params["mission_id"] = mission_id.strip()
    if task_id:
        params["task_id"] = task_id.strip()
    if status:
        params["status"] = status.strip()
    return api_client.call("GET", f"/api/projects/{proj}/threads", params=params)


def _thread_post(
    project_id: str,
    agent_id: str,
    content: str,
    thread_id: str | None = None,
    title: str | None = None,
    topic: str = "general",
    message_type: str = "discussion",
    mentions: list[str] | None = None,
    parent_message_id: str | None = None,
    task_id: str | None = None,
    mission_id: str | None = None,
    metadata: dict[str, Any] | None = None,
) -> Any:
    """Post a message to an AgentGroupThread, creating a new project thread when thread_id is omitted."""
    proj = _validate_id(project_id, "project_id")
    sender = _validate_id(agent_id, "agent_id")
    if not isinstance(content, str) or not content.strip():
        raise ValidationFailed("content must be a non-empty string", field="content")
    msg_body: dict[str, Any] = {
        "project_id": proj,
        "sender_kind": "agent",
        "sender_agent_id": sender,
        "message_type": (message_type or "discussion").strip(),
        "content": content.strip(),
        "mentions": list(mentions or []),
        "parent_message_id": parent_message_id.strip() if isinstance(parent_message_id, str) and parent_message_id.strip() else None,
        "metadata": dict(metadata or {}),
    }
    if thread_id is not None and thread_id.strip():
        tid = _validate_id(thread_id, "thread_id")
        return api_client.call("POST", f"/api/threads/{tid}/messages", msg_body)
    thread_body: dict[str, Any] = {
        "title": (title or content.strip()[:80]).strip(),
        "topic": (topic or "general").strip(),
        "task_id": task_id.strip() if isinstance(task_id, str) and task_id.strip() else None,
        "mission_id": mission_id.strip() if isinstance(mission_id, str) and mission_id.strip() else None,
        "created_by": sender,
        "participants": [sender],
    }
    created = api_client.call("POST", f"/api/projects/{proj}/threads", thread_body)
    if isinstance(created, dict) and "error" in created:
        return created
    new_tid = None
    if isinstance(created, dict):
        new_tid = created.get("id") or (created.get("data") or {}).get("id")
    if not isinstance(new_tid, str) or not new_tid.strip():
        return created
    posted = api_client.call("POST", f"/api/threads/{_validate_id(new_tid, 'thread_id')}/messages", msg_body)
    return {"thread": created, "message": posted}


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
        description="Send a typed agent message to another agent, scoped to the caller's project workspace.",
        input_schema={
            "type": "object",
            "properties": {
                "agent_id": {"type": "string", "description": "Sender agent identifier (overridden by the verified session token)."},
                "recipient": {"type": "string", "description": "Recipient agent id, or null for broadcast to the project."},
                "message_type": {"type": "string", "description": "Message type: assignment, progress, finding, question, blocker, dependency, handoff, review_request, approval_request, completion, or failure."},
                "payload": {"type": "object", "description": "Typed payload validated against the message_type schema on the API."},
                "task_id": {"type": "string", "default": "", "description": "Optional related task id within the caller's project."},
                "mission_id": {"type": "string", "default": "", "description": "Optional related mission id within the caller's project."},
            },
            "required": ["message_type", "payload"],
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
    ToolSpec(
        name="messages.thread_list",
        group="messages",
        description="List AgentGroupThread discussions for a project, or read ordered messages in a specific thread.",
        input_schema={
            "type": "object",
            "properties": {
                "project_id": {"type": "string", "description": "Target project identifier."},
                "thread_id": {"type": "string", "description": "Optional thread id to read messages from."},
                "mission_id": {"type": "string", "description": "Optional mission filter when listing threads."},
                "task_id": {"type": "string", "description": "Optional task filter when listing threads."},
                "status": {"type": "string", "description": "Optional thread status filter (open, resolved, archived)."},
                "after_seq": {"type": "integer", "minimum": 0, "description": "Fetch messages with seq > after_seq."},
                "limit": {"type": "integer", "minimum": 1, "maximum": 200, "default": 50},
            },
            "required": ["project_id"],
            "additionalProperties": False,
        },
        risk_class="low",
        handler=_thread_list,
    ),
    ToolSpec(
        name="messages.thread_post",
        group="messages",
        description="Post a message to an AgentGroupThread, or create a new project thread when thread_id is omitted.",
        input_schema={
            "type": "object",
            "properties": {
                "project_id": {"type": "string", "description": "Target project identifier."},
                "agent_id": {"type": "string", "description": "Sender agent identifier."},
                "thread_id": {"type": "string", "description": "Existing thread id; omit to create a new thread."},
                "content": {"type": "string", "minLength": 1, "description": "Message body to post."},
                "title": {"type": "string", "description": "Title when creating a new thread."},
                "topic": {"type": "string", "default": "general", "description": "Topic when creating a new thread."},
                "message_type": {"type": "string", "default": "discussion", "description": "Message type."},
                "mentions": {"type": "array", "items": {"type": "string"}, "default": []},
                "parent_message_id": {"type": "string", "description": "Optional parent message id for replies."},
                "task_id": {"type": "string", "description": "Optional related task id."},
                "mission_id": {"type": "string", "description": "Optional related mission id."},
                "metadata": {"type": "object", "description": "Optional structured metadata."},
            },
            "required": ["project_id", "content"],
            "additionalProperties": False,
        },
        risk_class="low",
        handler=_thread_post,
    ),
)
