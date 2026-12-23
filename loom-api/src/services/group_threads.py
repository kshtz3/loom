"""Multi-agent and operator group discussion threads backed by Valkey SSE."""
from __future__ import annotations

import re
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from lib.exceptions import AuthorizationError, NotFoundError, ValidationFailed
from lib.timeutil import iso, new_id, utcnow
from models.agent import Agent
from models.comms import AgentGroupThread, AgentThreadMessage, THREAD_SENDER_KINDS, THREAD_STATUSES
from models.durable import MissionRun
from models.identity import User
from models.project import Project
from rbac.policy import PRIVILEGED_ROLES, is_allowed
from rbac import accounts
from rbac.sessions import Principal
from services import events, isolation

MENTION_RE = re.compile(r"@([A-Za-z0-9][A-Za-z0-9._-]{0,63})")


def _require_project(db: Session, project_id: str) -> Project:
    project = db.get(Project, project_id)
    if project is None:
        raise NotFoundError(f"project {project_id} not found", field="project_id")
    return project


def _require_thread(
    db: Session,
    thread_id: str,
    principal: Principal | None,
    *,
    write: bool = False,
    lock: bool = False,
) -> AgentGroupThread:
    stmt = select(AgentGroupThread).where(AgentGroupThread.id == thread_id)
    if lock and db.get_bind() is not None and db.get_bind().dialect.name != "sqlite":
        stmt = stmt.with_for_update()
    row = db.scalar(stmt)
    if row is None:
        raise NotFoundError(f"thread {thread_id} not found", field="thread_id")
    if principal is None or principal.service or principal.role in PRIVILEGED_ROLES:
        return row
    member_role = accounts.membership_role(db, principal.user_id, row.project_id)
    required = "maintainer" if write else "viewer"
    if not is_allowed(principal.role, member_role, row.project_id, required):
        raise AuthorizationError(f"role {required} is required for project {row.project_id}")
    return row


def thread_json(row: AgentGroupThread) -> dict[str, Any]:
    """Serialize an AgentGroupThread ORM row."""
    return {
        "id": row.id,
        "project_id": row.project_id,
        "mission_id": row.mission_id,
        "run_id": row.run_id,
        "task_id": row.task_id,
        "title": row.title,
        "topic": row.topic,
        "status": row.status,
        "participants": list(row.participants_json or []),
        "created_by": row.created_by,
        "next_seq": row.next_seq,
        "message_count": max(0, int(row.next_seq) - 1),
        "created_at": iso(row.created_at),
        "updated_at": iso(row.updated_at),
    }


def thread_message_json(row: AgentThreadMessage) -> dict[str, Any]:
    """Serialize an AgentThreadMessage ORM row."""
    return {
        "id": row.id,
        "thread_id": row.thread_id,
        "project_id": row.project_id,
        "seq": row.seq,
        "sender_kind": row.sender_kind,
        "sender_agent_id": row.sender_agent_id,
        "sender_user_id": row.sender_user_id,
        "sender_label": row.sender_label,
        "message_type": row.message_type,
        "mentions": list(row.mentions_json or []),
        "content": row.content,
        "metadata": dict(row.metadata_json or {}),
        "parent_message_id": row.parent_message_id,
        "created_at": iso(row.created_at),
    }


def list_threads(
    db: Session,
    project_id: str,
    *,
    status: str | None = None,
    topic: str | None = None,
    mission_id: str | None = None,
    run_id: str | None = None,
    task_id: str | None = None,
    limit: int = 100,
) -> list[dict[str, Any]]:
    """List group threads scoped to a project, newest activity first."""
    _require_project(db, project_id)
    stmt = (
        select(AgentGroupThread)
        .where(AgentGroupThread.project_id == project_id)
        .order_by(AgentGroupThread.updated_at.desc(), AgentGroupThread.created_at.desc())
        .limit(max(1, min(limit, 500)))
    )
    if status:
        stmt = stmt.where(AgentGroupThread.status == status)
    if topic:
        stmt = stmt.where(AgentGroupThread.topic == topic)
    if mission_id:
        stmt = stmt.where(AgentGroupThread.mission_id == mission_id)
    if run_id:
        stmt = stmt.where(AgentGroupThread.run_id == run_id)
    if task_id:
        stmt = stmt.where(AgentGroupThread.task_id == task_id)
    return [thread_json(row) for row in db.scalars(stmt)]


def create_thread(
    db: Session,
    project_id: str,
    *,
    title: str,
    topic: str = "general",
    status: str = "open",
    participants: list[str] | None = None,
    mission_id: str | None = None,
    run_id: str | None = None,
    task_id: str | None = None,
    created_by: str = "operator",
) -> dict[str, Any]:
    """Create a project-scoped multi-agent discussion thread and emit an SSE event."""
    _require_project(db, project_id)
    if mission_id is not None:
        isolation.require_mission_in(db, project_id, mission_id)
    if task_id is not None:
        isolation.require_task_in(db, project_id, task_id)
    if run_id is not None:
        run_row = db.get(MissionRun, run_id)
        if run_row is None or run_row.project_id != project_id:
            raise ValidationFailed(f"mission run {run_id} is not a run of {project_id}", field="run_id")
    clean_status = (status or "open").strip()
    if clean_status not in THREAD_STATUSES:
        raise ValidationFailed(f"status must be one of: {', '.join(THREAD_STATUSES)}", field="status")
    clean_participants = list(dict.fromkeys(str(p).strip() for p in (participants or []) if str(p).strip()))
    now = utcnow()
    row = AgentGroupThread(
        id=new_id("thr"),
        project_id=project_id,
        mission_id=mission_id,
        run_id=run_id,
        task_id=task_id,
        title=title.strip()[:240],
        topic=(topic or "general").strip()[:120] or "general",
        status=clean_status,
        participants_json=clean_participants,
        created_by=(created_by or "operator")[:120],
        next_seq=1,
        created_at=now,
        updated_at=now,
    )
    db.add(row)
    db.flush()
    events.record(
        db,
        "thread.created",
        f"Group thread opened: {row.title or row.topic}",
        actor=row.created_by,
        project_id=project_id,
        data={"thread_id": row.id, "topic": row.topic, "mission_id": mission_id, "task_id": task_id},
        stream="thread",
    )
    events.emit(
        db,
        "thread",
        {"project_id": project_id, "thread_id": row.id, "action": "created", "title": row.title},
        event_type="thread.created",
        project_id=project_id,
    )
    db.commit()
    db.refresh(row)
    return thread_json(row)


def list_messages(
    db: Session,
    thread_id: str,
    *,
    principal: Principal | None = None,
    after_seq: int = 0,
    limit: int = 200,
) -> list[dict[str, Any]]:
    """List ordered messages inside a group thread."""
    row = _require_thread(db, thread_id, principal, write=False)
    stmt = (
        select(AgentThreadMessage)
        .where(AgentThreadMessage.thread_id == row.id, AgentThreadMessage.seq > max(0, after_seq))
        .order_by(AgentThreadMessage.seq.asc())
        .limit(max(1, min(limit, 500)))
    )
    return [thread_message_json(msg) for msg in db.scalars(stmt)]


def _extract_mentions(content: str, explicit: list[str] | None) -> list[str]:
    found = [str(m).strip().lstrip("@") for m in (explicit or []) if str(m).strip()]
    found.extend(MENTION_RE.findall(content or ""))
    return list(dict.fromkeys(m for m in found if m))


def _resolve_sender_refs(
    db: Session,
    *,
    sender_kind: str,
    sender_agent_id: str | None,
    sender_user_id: str | None,
    sender_label: str,
    principal: Principal | None,
) -> tuple[str | None, str | None, str]:
    agent_id = sender_agent_id
    user_id = sender_user_id
    if agent_id is not None and db.get(Agent, agent_id) is None:
        raise ValidationFailed(f"agent {agent_id} not found", field="sender_agent_id")
    if user_id is None and sender_kind == "user" and principal is not None and not principal.service:
        user_id = principal.user_id
    if user_id is not None and db.get(User, user_id) is None:
        fallback_label = sender_label or user_id
        user_id = None
    else:
        fallback_label = sender_label
    label = (fallback_label or agent_id or user_id or (principal.user_id if principal else sender_kind))[:120]
    return agent_id, user_id, label


def _record_thread_message_events(
    db: Session,
    thread: AgentGroupThread,
    msg: AgentThreadMessage,
    *,
    label: str,
    kind: str,
    clean_mentions: list[str],
    content: str,
) -> None:
    events.record(
        db,
        "thread.message",
        f"[{thread.topic}] {label}: {content[:160]}",
        actor=label,
        project_id=thread.project_id,
        data={
            "thread_id": thread.id,
            "message_id": msg.id,
            "seq": msg.seq,
            "sender_kind": kind,
            "mentions": clean_mentions,
        },
        stream="thread",
    )
    events.emit(
        db,
        "thread",
        {
            "project_id": thread.project_id,
            "thread_id": thread.id,
            "message_id": msg.id,
            "seq": msg.seq,
            "sender_kind": kind,
            "sender_label": label,
            "mentions": clean_mentions,
            "message_type": msg.message_type,
        },
        event_type="thread.message",
        project_id=thread.project_id,
    )


def post_message(
    db: Session,
    thread_id: str,
    *,
    principal: Principal | None = None,
    sender_kind: str = "user",
    sender_agent_id: str | None = None,
    sender_user_id: str | None = None,
    sender_label: str = "",
    message_type: str = "discussion",
    mentions: list[str] | None = None,
    content: str = "",
    metadata: dict[str, Any] | None = None,
    parent_message_id: str | None = None,
) -> dict[str, Any]:
    """Append an ordered message to a group thread and publish Valkey SSE updates."""
    thread = _require_thread(db, thread_id, principal, write=True, lock=True)
    kind = (sender_kind or "user").strip()
    if kind not in THREAD_SENDER_KINDS:
        raise ValidationFailed(
            f"sender_kind must be one of: {', '.join(THREAD_SENDER_KINDS)}",
            field="sender_kind",
        )
    if parent_message_id is not None:
        parent = db.get(AgentThreadMessage, parent_message_id)
        if parent is None or parent.thread_id != thread.id:
            raise ValidationFailed(
                f"parent message {parent_message_id} not found in thread {thread.id}",
                field="parent_message_id",
            )
    agent_id, user_id, label = _resolve_sender_refs(
        db,
        sender_kind=kind,
        sender_agent_id=sender_agent_id,
        sender_user_id=sender_user_id,
        sender_label=sender_label,
        principal=principal,
    )
    clean_mentions = _extract_mentions(content, mentions)
    seq = int(thread.next_seq)
    thread.next_seq = seq + 1
    participants = list(thread.participants_json or [])
    participant_id = agent_id or user_id or label
    if participant_id and participant_id not in participants:
        participants.append(participant_id)
        thread.participants_json = participants
    now = utcnow()
    thread.updated_at = now
    msg = AgentThreadMessage(
        id=new_id("tmsg"),
        thread_id=thread.id,
        project_id=thread.project_id,
        seq=seq,
        sender_kind=kind,
        sender_agent_id=agent_id,
        sender_user_id=user_id,
        sender_label=label,
        message_type=(message_type or "discussion").strip()[:32] or "discussion",
        mentions_json=clean_mentions,
        content=content,
        metadata_json=dict(metadata or {}),
        parent_message_id=parent_message_id,
        created_at=now,
    )
    db.add(msg)
    db.flush()
    _record_thread_message_events(
        db,
        thread,
        msg,
        label=label,
        kind=kind,
        clean_mentions=clean_mentions,
        content=content,
    )
    db.commit()
    db.refresh(msg)
    return thread_message_json(msg)
