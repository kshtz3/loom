"""Typed agent-to-agent messages, multi-agent group threads, and live topology routes."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from lib.db import get_db
from lib.exceptions import NotFoundError
from loom_common.errors import success_envelope
from models.project import Project
from rbac.sessions import Principal
from services import agent_messages, group_threads

router = APIRouter(tags=["agent-messages"])
_v1_router = APIRouter(prefix="/api/v1/agent-messages", tags=["agent-messages"])
_threads_router = APIRouter(tags=["threads"])


class AgentMessageIn(BaseModel):
    """Request body for sending a typed agent message."""

    project_id: str = Field(min_length=1, max_length=64)
    sender_agent_id: str = Field(min_length=1, max_length=64)
    recipient_agent_id: str | None = Field(default=None, max_length=64)
    message_type: str = Field(min_length=1, max_length=32)
    payload: dict[str, Any]
    task_id: str | None = Field(default=None, max_length=64)
    mission_id: str | None = Field(default=None, max_length=64)


class AgentMessageOut(BaseModel):
    """Serialized typed agent message."""

    id: str
    project_id: str
    task_id: str | None = None
    mission_id: str | None = None
    sender_agent_id: str
    recipient_agent_id: str | None = None
    message_type: str
    payload: dict[str, Any]
    status: str
    created_at: str | None = None
    acked_at: str | None = None


class AgentMessageEnvelope(BaseModel):
    """Standard response envelope for a single agent message."""

    data: AgentMessageOut
    error: None = None


class AgentMessageListEnvelope(BaseModel):
    """Standard response envelope for a list of agent messages."""

    data: list[AgentMessageOut]
    error: None = None


class GroupThreadCreateIn(BaseModel):
    """Request body for creating a multi-agent and operator discussion thread."""

    title: str = Field(min_length=1, max_length=240)
    topic: str = Field(default="general", min_length=1, max_length=120)
    status: str = Field(default="open", pattern="^(open|resolved|archived)$")
    participants: list[str] = Field(default_factory=list, max_length=64)
    mission_id: str | None = Field(default=None, max_length=32)
    run_id: str | None = Field(default=None, max_length=32)
    task_id: str | None = Field(default=None, max_length=32)


class GroupThreadOut(BaseModel):
    """Serialized multi-agent discussion thread."""

    id: str
    project_id: str
    mission_id: str | None = None
    run_id: str | None = None
    task_id: str | None = None
    title: str
    topic: str
    status: str
    participants: list[str]
    created_by: str
    next_seq: int
    message_count: int
    created_at: str | None = None
    updated_at: str | None = None


class ThreadMessageCreateIn(BaseModel):
    """Request body for posting a message into a group thread."""

    content: str = Field(min_length=1, max_length=20000)
    sender_kind: str = Field(default="user", pattern="^(agent|user|system|orchestrator)$")
    sender_agent_id: str | None = Field(default=None, max_length=64)
    sender_user_id: str | None = Field(default=None, max_length=64)
    sender_label: str = Field(default="", max_length=120)
    message_type: str = Field(default="discussion", min_length=1, max_length=32)
    mentions: list[str] = Field(default_factory=list, max_length=64)
    metadata: dict[str, Any] = Field(default_factory=dict)
    parent_message_id: str | None = Field(default=None, max_length=64)


class ThreadMessageOut(BaseModel):
    """Serialized ordered message in a group thread."""

    id: str
    thread_id: str
    project_id: str
    seq: int
    sender_kind: str
    sender_agent_id: str | None = None
    sender_user_id: str | None = None
    sender_label: str
    message_type: str
    mentions: list[str]
    content: str
    metadata: dict[str, Any]
    parent_message_id: str | None = None
    created_at: str | None = None


class TopologyOut(BaseModel):
    """Live 4-tier agent architecture topology snapshot."""

    model_config = ConfigDict(extra="allow")

    project_id: str
    tiers: list[str] = Field(default_factory=list)
    nodes: list[dict[str, Any]] = Field(default_factory=list)
    edges: list[dict[str, Any]] = Field(default_factory=list)
    summary: dict[str, Any] = Field(default_factory=dict)


def _principal(request: Request) -> Principal | None:
    return getattr(request.state, "principal", None)


def _actor(request: Request) -> str:
    principal = _principal(request)
    return principal.user_id if principal is not None else "operator"


@_v1_router.post(
    "",
    status_code=201,
    response_model=AgentMessageEnvelope,
    summary="Validate and send a typed agent message",
)
def send_agent_message(body: AgentMessageIn, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Validate and store a typed agent message scoped to a project."""
    record = agent_messages.send_agent_message(
        db,
        project_id=body.project_id,
        sender_agent_id=body.sender_agent_id,
        recipient_agent_id=body.recipient_agent_id,
        message_type=body.message_type,
        payload=body.payload,
        task_id=body.task_id,
        mission_id=body.mission_id,
    )
    return success_envelope(record)


@_v1_router.get(
    "",
    response_model=AgentMessageListEnvelope,
    summary="List typed agent messages in ascending time order",
)
def list_agent_messages(
    project_id: str,
    task_id: str | None = None,
    mission_id: str | None = None,
    recipient_agent_id: str | None = None,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """List typed agent messages for a project ordered by created_at ascending."""
    records = agent_messages.list_agent_messages(
        db,
        project_id=project_id,
        task_id=task_id,
        mission_id=mission_id,
        recipient_agent_id=recipient_agent_id,
    )
    return success_envelope(records)


@_v1_router.post(
    "/{message_id}/ack",
    response_model=AgentMessageEnvelope,
    summary="Acknowledge a typed agent message",
)
def ack_agent_message(message_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Mark a typed agent message as acknowledged."""
    record = agent_messages.ack_agent_message(db, message_id)
    return success_envelope(record)


@_threads_router.get(
    "/api/projects/{project_id}/threads",
    response_model=list[GroupThreadOut],
    summary="List multi-agent discussion threads for a project",
)
def list_project_threads(
    project_id: str,
    status: str | None = None,
    topic: str | None = None,
    mission_id: str | None = None,
    run_id: str | None = None,
    task_id: str | None = None,
    limit: int = Query(default=100, ge=1, le=500),
    db: Session = Depends(get_db),
) -> list[dict[str, Any]]:
    """List group threads scoped to a project."""
    return group_threads.list_threads(
        db,
        project_id,
        status=status,
        topic=topic,
        mission_id=mission_id,
        run_id=run_id,
        task_id=task_id,
        limit=limit,
    )


@_threads_router.post(
    "/api/projects/{project_id}/threads",
    status_code=201,
    response_model=GroupThreadOut,
    summary="Create a multi-agent discussion thread for a project",
)
def create_project_thread(
    project_id: str,
    body: GroupThreadCreateIn,
    request: Request,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Create a new group thread scoped to a project."""
    return group_threads.create_thread(
        db,
        project_id,
        title=body.title,
        topic=body.topic,
        status=body.status,
        participants=body.participants,
        mission_id=body.mission_id,
        run_id=body.run_id,
        task_id=body.task_id,
        created_by=_actor(request),
    )


@_threads_router.get(
    "/api/threads/{thread_id}/messages",
    response_model=list[ThreadMessageOut],
    summary="List ordered messages inside a group thread",
)
def list_thread_messages(
    thread_id: str,
    request: Request,
    after_seq: int = Query(default=0, ge=0),
    limit: int = Query(default=200, ge=1, le=500),
    db: Session = Depends(get_db),
) -> list[dict[str, Any]]:
    """Return messages of a thread in ascending sequence order."""
    return group_threads.list_messages(
        db,
        thread_id,
        principal=_principal(request),
        after_seq=after_seq,
        limit=limit,
    )


@_threads_router.post(
    "/api/threads/{thread_id}/messages",
    status_code=201,
    response_model=ThreadMessageOut,
    summary="Post a message to a group thread and emit Valkey SSE updates",
)
def post_thread_message(
    thread_id: str,
    body: ThreadMessageCreateIn,
    request: Request,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Append an ordered message to a group thread."""
    return group_threads.post_message(
        db,
        thread_id,
        principal=_principal(request),
        sender_kind=body.sender_kind,
        sender_agent_id=body.sender_agent_id,
        sender_user_id=body.sender_user_id,
        sender_label=body.sender_label,
        message_type=body.message_type,
        mentions=body.mentions,
        content=body.content,
        metadata=body.metadata,
        parent_message_id=body.parent_message_id,
    )


def _build_topology_snapshot(db: Session, project_id: str) -> dict[str, Any]:
    try:
        from services import proof_ledger
    except ImportError:
        if db.get(Project, project_id) is None:
            raise NotFoundError(f"project {project_id} not found", field="project_id")
        return {
            "project_id": project_id,
            "tiers": ["incoming", "orchestrator", "specialists", "checkers_gates"],
            "nodes": [],
            "edges": [],
            "summary": {"node_count": 0, "edge_count": 0},
        }
    return proof_ledger.build_topology(db, project_id)


@_threads_router.get(
    "/api/projects/{project_id}/topology",
    response_model=TopologyOut,
    summary="Return the live 4-tier agent architecture topology snapshot for a project",
)
def get_project_topology(project_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Return live 4-tier nodes, animated edges, and proof-ledger summary for a project."""
    return _build_topology_snapshot(db, project_id)


router.include_router(_v1_router)
router.include_router(_threads_router)
