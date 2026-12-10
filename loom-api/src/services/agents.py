"""Agent registry: registration, heartbeat, controls and full removal."""
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from lib.exceptions import ConflictError, NotFoundError, ScopeViolation
from lib.schemas import AgentCloneIn, AgentIn, AgentPatch
from services.serialize import agent_json
from lib.timeutil import utcnow
from models.agent import Agent, AgentRole
from models.credential import CredentialPool
from models.project import Project, ProjectAgent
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
CLEARABLE_KEYS = ("role_id", "credential_pool_id", "budget_cents", "max_children", "home_project_id")
PROFILE_KEYS = ("project_id", "role_id", "credential_pool_id", "model_preset", "skills", "budget_cents", "max_children")


def _ensure_project_membership(db: Session, project_id: str | None, agent_id: str) -> None:
    if not project_id or db.get(Project, project_id) is None:
        return
    if db.get(ProjectAgent, (project_id, agent_id)) is None:
        db.add(ProjectAgent(project_id=project_id, agent_id=agent_id))


def _check_profile(db: Session, project_id: str | None, values: dict) -> None:
    """Reject a role or credential pool that does not exist or belongs to another project."""
    role_id, pool_id = values.get("role_id"), values.get("credential_pool_id")
    if role_id:
        role = db.get(AgentRole, role_id)
        if role is None:
            raise NotFoundError(f"role {role_id} not found")
        if role.project_id and role.project_id != project_id:
            raise ScopeViolation(f"role {role_id} belongs to another project", field="role_id")
    if pool_id:
        pool = db.get(CredentialPool, pool_id)
        if pool is None:
            raise NotFoundError(f"credential pool {pool_id} not found")
        if project_id and pool.project_id != project_id:
            raise ScopeViolation(f"credential pool {pool_id} does not belong to project {project_id}",
                                 field="credential_pool_id")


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
    _check_profile(db, data.project_id if "project_id" in data.model_fields_set else row.project_id,
                   data.model_dump(exclude_unset=True))
    for key, value in data.model_dump().items():
        if key != "id" and (key not in PROFILE_KEYS or key in data.model_fields_set):
            setattr(row, key, value)
    now = utcnow()
    row.last_heartbeat = now
    if row.runtime == "ide_panel":
        row.state, row.state_reason = "connected", "registered through MCP"
    _ensure_project_membership(db, row.project_id, row.id)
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
    changes = {k: v for k, v in patch.model_dump(exclude_unset=True).items()
               if v is not None or k in CLEARABLE_KEYS}
    _check_profile(db, row.project_id, changes)
    for key, value in changes.items():
        setattr(row, key, value)
    _ensure_project_membership(db, row.project_id, row.id)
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

def clone(db: Session, agent_id: str, data: AgentCloneIn, actor: str = "operator") -> dict:
    """Create a new agent with the profile of an existing one."""
    source = get(db, agent_id)
    if db.get(Agent, data.id) is not None:
        raise ConflictError(f"agent {data.id} already exists")
    row = Agent(
        id=data.id, display_name=data.display_name, runtime=source.runtime, ide=source.ide, model=source.model,
        capabilities=list(source.capabilities or []), home_project_id=source.home_project_id,
        project_id=source.project_id, role_id=source.role_id, credential_pool_id=source.credential_pool_id,
        model_preset=source.model_preset, skills=list(source.skills or []), budget_cents=source.budget_cents,
        max_children=source.max_children, max_concurrency=source.max_concurrency)
    db.add(row)
    _ensure_project_membership(db, row.project_id, row.id)
    events.record(db, "agent.cloned", f"{row.display_name} cloned from {source.display_name}",
                  actor=actor, data={"agent_id": row.id, "source_id": source.id})
    db.commit()
    return view(db, row)


def retire(db: Session, agent_id: str, actor: str = "operator") -> dict:
    """Stop offering work to an agent and mark it retired. History and records stay."""
    row = get(db, agent_id)
    if active_count(db, row):
        raise ConflictError(f"agent {agent_id} has active work; stop or reassign it first")
    row.accepting_work, row.retired_at = False, utcnow()
    row.state, row.state_reason = "offline", "retired"
    events.record(db, "agent.retired", f"{row.display_name} retired", actor=actor, data={"agent_id": agent_id})
    db.commit()
    return view(db, row)
