"""Durable inbox with delivery and acknowledgement tracking."""
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from lib.exceptions import NotFoundError
from lib.schemas import MessageIn
from services.serialize import message_json
from lib.timeutil import utcnow
from models.comms import Message
from rbac import accounts
from services import events, isolation


def send(db: Session, data: MessageIn, commit: bool = True) -> dict:
    isolation.check_message_references(db, data.project_id, data.task_id)
    row = Message(**data.model_dump())
    db.add(row)
    db.flush()
    events.signal(db, "message.new", {"recipient": row.recipient, "id": row.id})
    if commit:
        db.commit()
    return message_json(row)


def post(db: Session, recipient: str, body: str, *, kind: str = "message", sender: str = "loom",
         project_id: str | None = None, task_id: str | None = None) -> None:
    """Queue a message inside the caller's transaction."""
    send(db, MessageIn(recipient=recipient, body=body, kind=kind, sender=sender,
                       project_id=project_id, task_id=task_id), commit=False)


def list_messages(db: Session, recipient: str | None, project_id: str | None,
                  status: str | None, limit: int, allowed: set[str] | None = None) -> list[dict]:
    query = select(Message).order_by(Message.id.desc()).limit(min(limit, 500))
    query = accounts.restrict(query, Message.project_id, allowed)
    if recipient:
        query = query.where(Message.recipient == recipient)
    if project_id:
        query = query.where(Message.project_id == project_id)
    if status:
        query = query.where(Message.status == status)
    return [message_json(m) for m in db.scalars(query)]


def inbox(db: Session, agent_id: str) -> list[dict]:
    """Undelivered messages for an agent; marks them delivered."""
    query = select(Message).where(
        or_(Message.recipient == agent_id, Message.recipient == "all"),
        Message.status == "queued").order_by(Message.id)
    rows = list(db.scalars(query))
    now = utcnow()
    for row in rows:
        row.status, row.delivered_at = "delivered", now
    db.commit()
    return [message_json(m) for m in rows]


def acknowledge(db: Session, message_id: int) -> dict:
    row = db.get(Message, message_id)
    if row is None:
        raise NotFoundError(f"message {message_id} not found")
    row.status, row.acked_at = "acknowledged", utcnow()
    db.commit()
    return message_json(row)