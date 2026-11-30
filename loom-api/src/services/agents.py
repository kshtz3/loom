"""Agent registry: registration, heartbeat, controls and full removal."""
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from lib.exceptions import NotFoundError
from lib.schemas import AgentIn, AgentPatch
from services.serialize import agent_json
from lib.timeutil import utcnow
from models.agent import Agent
from models.comms import Message
from models.run import Run
from models.work import Task
from registry import service as registry
from services import events

ACTIVE_RUN = ("queued", "claimed", "running")
ACTIVE_TASK = ("claimed", "running")
SANDBOX_RUNTIME = "loom_agent"
SANDBOX_RUN_PREFIX = "sandbox:"
RUN_RUNTIMES = ("cline_cli", SANDBOX_RUNTIME)


def get(db: Session, agent_id: str) -> Agent:
    row = db.get(Agent, agent_id)
    if row is None:
        raise NotFoundError(f"agent {agent_id} not registered")
    return row


def active_count(db: Session, agent: Agent) -> int:
    if agent.runtime in RUN_RUNTIMES:
        query = select(func.count()).select_from(Run).where(
            Run.agent_id == agent.id, Run.status.in_(ACTIVE_RUN))
    else:
        query = select(func.count()).select_from(Task).where(
            Task.assigned_agent_id == agent.id, Task.status.in_(ACTIVE_TASK))
    return int(db.scalar(query) or 0)


def view(db: Session, row: Agent) -> dict:
    return agent_json(row, active_count(db, row))


def list_all(db: Session) -> list[dict]:
    return [view(db, a) for a in db.scalars(select(Agent).order_by(Agent.runtime, Agent.display_name))]


def register(db: Session, data: AgentIn, actor: str | None = None) -> dict:
    row = db.get(Agent, data.id)
    created = row is None
    if created:
        row = Agent(id=data.id)
        db.add(row)
    for key, value in data.model_dump().items():
        if key != "id":
            setattr(row, key, value)
    now = utcnow()
    row.last_heartbeat = now
    if row.runtime == "ide_panel":
        row.state, row.state_reason = "connected", "registered through MCP"
    verb = "registered" if created else "reconnected"
    events.record(db, "agent.registered", f"{row.display_name} {verb}", actor=actor or row.id)
    db.commit()
    return view(db, row)


def heartbeat(db: Session, agent_id: str) -> dict:
    row = get(db, agent_id)
    row.last_heartbeat = utcnow()
    if row.state in ("offline", "stalled", "error"):
        row.state, row.state_reason = "connected", "heartbeat received"
        events.signal(db, "agent.state", {"agent_id": row.id, "state": row.state})
    db.commit()
    return view(db, row)


def touch(db: Session, agent_id: str | None, state: str | None = None, reason: str = "") -> None:
    """Record agent activity without committing (caller owns the transaction)."""
    if not agent_id:
        return
    row = db.get(Agent, agent_id)
    if row is None:
        return
    row.last_activity = utcnow()
    if state and row.state != state:
        row.state, row.state_reason = state, reason
        events.signal(db, "agent.state", {"agent_id": row.id, "state": state})


def update(db: Session, agent_id: str, patch: AgentPatch, actor: str = "operator") -> dict:
    row = get(db, agent_id)
    changes = patch.model_dump(exclude_none=True)
    for key, value in changes.items():
        setattr(row, key, value)
    events.record(db, "agent.updated", f"{row.display_name}: {', '.join(sorted(changes))} changed",
                  actor=actor, data=changes)
    db.commit()
    return view(db, row)


def remove(db: Session, agent_id: str, actor: str = "operator") -> None:
    """Delete the agent. History keeps its name as text; live work returns to ready."""
    from services import claims

    row = get(db, agent_id)
    for run in db.scalars(select(Run).where(Run.agent_id == agent_id, Run.status.in_(ACTIVE_RUN))):
        run.status, run.error = "cancelled", "agent removed"
    for task in db.scalars(select(Task).where(Task.assigned_agent_id == agent_id)):
        if task.status in ACTIVE_TASK + ("in_review",):
            claims.end_attempt(db, task, "agent_removed", counted=False)
            claims.release(db, task.id)
            registry.transition(db, task, "ready", "system", "agent removed")
        task.assigned_agent_id = None
    for msg in db.scalars(select(Message).where(Message.recipient == agent_id, Message.status == "queued")):
        msg.status = "dead"
    name = row.display_name
    db.delete(row)
    events.record(db, "agent.removed", f"{name} removed", actor=actor, data={"agent_id": agent_id})
    db.commit()
