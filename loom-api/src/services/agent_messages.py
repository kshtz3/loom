"""Typed agent-to-agent messages: schema validation, project-scoped storage and time-ordered retrieval."""
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from lib.timeutil import iso, new_id, utcnow
from loom_common.errors import NotFoundError, ValidationFailed
from models.agent import Agent
from models.comms import AgentMessage
from services import events, isolation


class _StrictPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")


class AssignmentPayload(_StrictPayload):
    """Task assignment message payload."""

    task_id: str = Field(min_length=1)
    instructions: str = Field(min_length=1)
    role: str | None = None
    priority: int | None = None


class ProgressPayload(_StrictPayload):
    """Task progress update message payload."""

    summary: str = Field(min_length=1)
    percent_complete: int = Field(ge=0, le=100)
    step: str | None = None


class FindingPayload(_StrictPayload):
    """Discovery or diagnostic finding message payload."""

    title: str = Field(min_length=1)
    details: str = Field(min_length=1)
    severity: Literal["info", "low", "medium", "high", "critical"] = "info"
    evidence: list[str] = Field(default_factory=list)


class QuestionPayload(_StrictPayload):
    """Clarification question message payload."""

    question: str = Field(min_length=1)
    context: str | None = None
    options: list[str] = Field(default_factory=list)


class BlockerPayload(_StrictPayload):
    """Execution blocker message payload."""

    reason: str = Field(min_length=1)
    blocking_resource: str | None = None
    needs_human: bool = False


class DependencyPayload(_StrictPayload):
    """Task dependency declaration message payload."""

    depends_on_task_id: str = Field(min_length=1)
    reason: str = Field(min_length=1)
    blocking: bool = True


class HandoffPayload(_StrictPayload):
    """Agent-to-agent work handoff message payload."""

    target_agent_id: str = Field(min_length=1)
    summary: str = Field(min_length=1)
    artifacts: list[str] = Field(default_factory=list)


class ReviewRequestPayload(_StrictPayload):
    """Code or artifact review request message payload."""

    artifact_ref: str = Field(min_length=1)
    summary: str = Field(min_length=1)
    checklist: list[str] = Field(default_factory=list)


class ApprovalRequestPayload(_StrictPayload):
    """Operator or orchestrator approval request message payload."""

    action: str = Field(min_length=1)
    reason: str = Field(min_length=1)
    risk_class: Literal["low", "medium", "high"] = "medium"
    approval_id: str | None = None


class CompletionPayload(_StrictPayload):
    """Task or subtask completion message payload."""

    summary: str = Field(min_length=1)
    artifacts: list[str] = Field(default_factory=list)
    outcome: Literal["success", "partial"] = "success"


class FailurePayload(_StrictPayload):
    """Task or execution failure message payload."""

    error: str = Field(min_length=1)
    retryable: bool = False
    details: str | None = None


MESSAGE_SCHEMAS: dict[str, type[BaseModel]] = {
    "assignment": AssignmentPayload,
    "progress": ProgressPayload,
    "finding": FindingPayload,
    "question": QuestionPayload,
    "blocker": BlockerPayload,
    "dependency": DependencyPayload,
    "handoff": HandoffPayload,
    "review_request": ReviewRequestPayload,
    "approval_request": ApprovalRequestPayload,
    "completion": CompletionPayload,
    "failure": FailurePayload,
}
MESSAGE_TYPES: tuple[str, ...] = tuple(MESSAGE_SCHEMAS.keys())


def message_json_schemas() -> dict[str, dict[str, Any]]:
    """Return JSON Schema definitions keyed by agent message type."""
    return {name: model.model_json_schema() for name, model in MESSAGE_SCHEMAS.items()}


def validate_agent_message(message_type: str, payload: Any) -> dict[str, Any]:
    """Validate message_type and payload against its schema, raising ValidationFailed on error."""
    model_cls = MESSAGE_SCHEMAS.get(message_type)
    if model_cls is None:
        allowed = ", ".join(MESSAGE_TYPES)
        raise ValidationFailed(
            f"unsupported message_type {message_type!r}; expected one of: {allowed}",
            field="message_type",
            retryable=False,
        )
    if not isinstance(payload, dict):
        raise ValidationFailed("payload must be a JSON object", field="payload", retryable=False)
    try:
        validated = model_cls.model_validate(payload)
    except ValidationError as exc:
        errors = exc.errors()
        failing_fields = [".".join(str(part) for part in err.get("loc", ())) for err in errors]
        named = [name for name in failing_fields if name]
        field = f"payload.{named[0]}" if named else "payload"
        details = "; ".join(
            f"{name or 'payload'}: {err.get('msg', 'invalid value')}"
            for name, err in zip(failing_fields, errors)
        )
        raise ValidationFailed(
            f"invalid payload for {message_type}: {details}",
            field=field,
            retryable=False,
        ) from exc
    return validated.model_dump()


def agent_message_json(row: AgentMessage) -> dict[str, Any]:
    """Serialize an AgentMessage row into an API-ready dictionary."""
    return {
        "id": row.id,
        "project_id": row.project_id,
        "task_id": row.task_id,
        "mission_id": row.mission_id,
        "sender_agent_id": row.sender_agent_id,
        "recipient_agent_id": row.recipient_agent_id,
        "message_type": row.message_type,
        "payload": row.payload or {},
        "status": row.status,
        "created_at": iso(row.created_at),
        "acked_at": iso(row.acked_at),
    }


def _require_agent(db: Session, agent_id: str, field: str) -> Agent:
    agent = db.get(Agent, agent_id)
    if agent is None:
        raise ValidationFailed(f"agent {agent_id} not found", field=field, retryable=False)
    return agent


def send_agent_message(
    db: Session,
    *,
    project_id: str,
    sender_agent_id: str,
    recipient_agent_id: str | None,
    message_type: str,
    payload: Any,
    task_id: str | None = None,
    mission_id: str | None = None,
) -> dict[str, Any]:
    """Validate and persist a typed agent message scoped to a project."""
    normalized = validate_agent_message(message_type, payload)
    isolation.require_project(db, project_id)
    if task_id is not None:
        isolation.require_task_in(db, project_id, task_id)
    if mission_id is not None:
        isolation.require_mission_in(db, project_id, mission_id)
    _require_agent(db, sender_agent_id, "sender_agent_id")
    if recipient_agent_id is not None:
        _require_agent(db, recipient_agent_id, "recipient_agent_id")

    row = AgentMessage(
        id=new_id("amsg"),
        project_id=project_id,
        task_id=task_id,
        mission_id=mission_id,
        sender_agent_id=sender_agent_id,
        recipient_agent_id=recipient_agent_id,
        message_type=message_type,
        payload=normalized,
        status="queued",
        created_at=utcnow(),
    )
    db.add(row)
    db.flush()
    events.emit(
        db,
        "agent_message",
        {
            "id": row.id,
            "project_id": project_id,
            "task_id": task_id,
            "mission_id": mission_id,
            "message_type": message_type,
            "sender_agent_id": sender_agent_id,
            "recipient_agent_id": recipient_agent_id,
        },
        event_type="agent_message.new",
        project_id=project_id,
    )
    if message_type == "handoff":
        events.emit(
            db,
            "topology_flow",
            {
                "project_id": project_id,
                "source": sender_agent_id,
                "target": recipient_agent_id or "swarm",
                "message_type": message_type,
                "status": row.status,
            },
            event_type="topology_flow.handoff",
            project_id=project_id,
        )
    db.commit()
    db.refresh(row)
    return agent_message_json(row)


def list_agent_messages(
    db: Session,
    *,
    project_id: str,
    task_id: str | None = None,
    mission_id: str | None = None,
    recipient_agent_id: str | None = None,
) -> list[dict[str, Any]]:
    """List agent messages for a project in ascending created_at order."""
    query = (
        select(AgentMessage)
        .where(AgentMessage.project_id == project_id)
        .order_by(AgentMessage.created_at.asc(), AgentMessage.id.asc())
    )
    if task_id is not None:
        query = query.where(AgentMessage.task_id == task_id)
    if mission_id is not None:
        query = query.where(AgentMessage.mission_id == mission_id)
    if recipient_agent_id is not None:
        query = query.where(AgentMessage.recipient_agent_id == recipient_agent_id)
    return [agent_message_json(row) for row in db.scalars(query)]


def ack_agent_message(db: Session, message_id: str) -> dict[str, Any]:
    """Acknowledge an agent message by id."""
    row = db.get(AgentMessage, message_id)
    if row is None:
        raise NotFoundError(f"agent message {message_id} not found", field="message_id")
    if row.acked_at is None:
        row.status = "acknowledged"
        row.acked_at = utcnow()
        events.emit(
            db,
            "agent_message",
            {
                "id": row.id,
                "project_id": row.project_id,
                "message_type": row.message_type,
                "status": row.status,
            },
            event_type="agent_message.acked",
            project_id=row.project_id,
        )
        db.commit()
        db.refresh(row)
    return agent_message_json(row)
