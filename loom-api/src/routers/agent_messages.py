"""Typed agent-to-agent messages: send, list in time order and acknowledge."""
from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from lib.db import get_db
from loom_common.errors import success_envelope
from services import agent_messages

router = APIRouter(prefix="/api/v1/agent-messages", tags=["agent-messages"])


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


@router.post(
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


@router.get(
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


@router.post(
    "/{message_id}/ack",
    response_model=AgentMessageEnvelope,
    summary="Acknowledge a typed agent message",
)
def ack_agent_message(message_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Mark a typed agent message as acknowledged."""
    record = agent_messages.ack_agent_message(db, message_id)
    return success_envelope(record)
