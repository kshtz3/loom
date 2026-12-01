"""Operator controls and live telemetry for one agent: pause, resume, restart, reassign, context and stop."""
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from containers import service as container_service
from killswitch import service as killswitch
from lib.exceptions import ConflictError, LoomError, NotFoundError, ScopeViolation
from lib.schemas import MessageIn
from lib.timeutil import iso, utcnow
from metering import ledger
from models.agent import Agent, AgentRole
from models.audit_log import AuditLog
from models.coordination import Attempt, KillSwitchState
from models.credential import Credential, CredentialPool
from models.run import Run
from models.usage import UsageLedger
from models.work import Task
from services import agents, claims, events, messages, projects
from services.serialize import task_json

RECENT_CALLS = 20
REASSIGNABLE = ("ready", "claimed", "running", "in_review", "blocked")
PAUSED = "paused"
IDLE = "idle"


def project_of(agent: Agent) -> str | None:
    """The project an agent works in: its own, or the home project of an IDE agent."""
    return agent.project_id or agent.home_project_id


def _current_task(db: Session, agent: Agent) -> Task | None:
    query = select(Task).where(Task.assigned_agent_id == agent.id, Task.status.in_(agents.ACTIVE_TASK))
    return db.scalar(query.order_by(Task.updated_at.desc()).limit(1))


def _credential_label(db: Session, agent: Agent) -> dict[str, Any]:
    pool = db.get(CredentialPool, agent.credential_pool_id) if agent.credential_pool_id else None
    last = db.scalar(select(UsageLedger.credential_id).where(UsageLedger.agent_id == agent.id,
                                                             UsageLedger.credential_id.is_not(None))
                     .order_by(UsageLedger.created_at.desc()).limit(1))
    cred = db.get(Credential, last) if last else None
    return {"pool_id": agent.credential_pool_id, "pool_name": pool.name if pool else None,
            "last_credential": None if cred is None else {"id": cred.id, "provider": cred.provider,
                                                          "masked": cred.masked_display}}


def _container_id(db: Session, agent: Agent, task: Task | None) -> str | None:
    project_id = project_of(agent)
    if task is None or project_id is None:
        return None
    try:
        rows = container_service.plain_manager(db, project_id).list_project(project_id)
    except (LoomError, OSError):
        return None
    return next((row["id"] for row in rows if row.get("task_id") == task.id), None)


def _duration_seconds(db: Session, agent: Agent) -> int | None:
    started = db.scalar(select(Attempt.started_at).where(Attempt.agent_id == agent.id, Attempt.ended_at.is_(None))
                        .order_by(Attempt.started_at).limit(1))
    return None if started is None else max(0, int((utcnow() - started).total_seconds()))


def _recent_calls(db: Session, agent: Agent) -> list[dict[str, Any]]:
    rows = db.scalars(select(AuditLog).where(AuditLog.actor_agent_id == agent.id)
                      .order_by(AuditLog.id.desc()).limit(RECENT_CALLS))
    return [{"id": r.id, "action": r.action, "target": r.target, "outcome": r.outcome,
             "at": iso(r.created_at)} for r in rows]


def _blockers(db: Session, agent: Agent) -> list[str]:
    found = [f"task {t.id} is blocked: {t.title}" for t in db.scalars(
        select(Task).where(Task.assigned_agent_id == agent.id, Task.status == "blocked"))]
    switch = db.get(KillSwitchState, ("agent", agent.id))
    if switch is not None and switch.active:
        found.append(f"kill switch {switch.mode} is active for this agent")
    if not agent.accepting_work:
        found.append("agent is paused and accepts no new work")
    return found


def telemetry(db: Session, agent: Agent) -> dict[str, Any]:
    """Identity, role, project, task, model, credential, container, duration, tokens, recent calls and blockers."""
    task = _current_task(db, agent)
    role = db.get(AgentRole, agent.role_id) if agent.role_id else None
    usage = ledger.totals(db, "agent", agent.id)
    return {
        "identity": agents.view(db, agent), "role": None if role is None else {"id": role.id, "name": role.name},
        "project_id": project_of(agent), "task": None if task is None else task_json(task),
        "model": agent.model, "credential": _credential_label(db, agent),
        "container_id": _container_id(db, agent, task), "duration_seconds": _duration_seconds(db, agent),
        "tokens": {"input": usage["input_tokens"], "output": usage["output_tokens"],
                   "total": usage["input_tokens"] + usage["output_tokens"], "cost_cents": usage["cost_cents"]},
        "recent_tool_calls": _recent_calls(db, agent), "blockers": _blockers(db, agent),
    }


def _note(db: Session, agent: Agent, action: str, actor: str) -> None:
    events.record(db, f"agent.{action}", f"{agent.display_name} {action} by {actor}", actor=actor,
                  project_id=project_of(agent), data={"agent_id": agent.id})


def pause(db: Session, agent: Agent, actor: str) -> dict[str, Any]:
    """Stop offering new work to the agent. Work already claimed continues."""
    agent.accepting_work, agent.status = False, PAUSED
    agent.state_reason = f"paused by {actor}"[:240]
    _note(db, agent, "paused", actor)
    db.commit()
    return agents.view(db, agent)


def resume(db: Session, agent: Agent, actor: str) -> dict[str, Any]:
    """Offer work again and release the agent-scope kill switch when one is active."""
    switch = db.get(KillSwitchState, ("agent", agent.id))
    if switch is not None and switch.active:
        killswitch.release(db, "agent", agent.id, actor)
    agent.accepting_work, agent.status = True, IDLE
    agent.state_reason = f"resumed by {actor}"[:240]
    _note(db, agent, "resumed", actor)
    db.commit()
    return agents.view(db, agent)


def stop(db: Session, agent: Agent, actor: str) -> dict[str, Any]:
    """Activate the agent-scope stop switch: cancels its runs and refuses claims, spawns and model calls."""
    result = killswitch.activate(db, "agent", agent.id, "stop", actor)
    agent.accepting_work = False
    db.commit()
    return {"agent": agents.view(db, agent), "kill_switch": result}


def restart(db: Session, agent: Agent, actor: str) -> dict[str, Any]:
    """Return live work to ready and mark the agent offline so it reconnects with a clean state."""
    for run in db.scalars(select(Run).where(Run.agent_id == agent.id, Run.status.in_(agents.ACTIVE_RUN))):
        run.status, run.error = "cancelled", "agent restarted"
    for task in db.scalars(select(Task).where(Task.assigned_agent_id == agent.id)):
        if task.status in claims.SETTLEABLE:
            claims.settle(db, task, True, actor)
    agent.state, agent.state_reason, agent.accepting_work, agent.status = "offline", f"restarted by {actor}"[:240], True, IDLE
    _note(db, agent, "restarted", actor)
    db.commit()
    return agents.view(db, agent)


def reassign(db: Session, agent: Agent, task_id: str, target_id: str, actor: str) -> dict[str, Any]:
    """Free the task from this agent and offer it only to `target_id`, which must belong to the same project."""
    task = db.get(Task, task_id, with_for_update=True)
    if task is None or task.assigned_agent_id != agent.id:
        raise NotFoundError(f"task {task_id} is not assigned to agent {agent.id}", field="task_id")
    if task.status not in REASSIGNABLE:
        raise ConflictError(f"task is {task.status}; it cannot be reassigned", field="task_id")
    target = agents.get(db, target_id)
    if not projects.is_authorized(db, task.project_id, target.id):
        raise ScopeViolation(f"{target.display_name} is not authorized for project {task.project_id}")
    if not target.accepting_work:
        raise ConflictError(f"{target.display_name} accepts no new work", field="target_agent_id")
    claims.settle(db, task, True, actor)
    task.assigned_agent_id, task.assigned_agent_name = target.id, target.display_name
    events.record(db, "agent.reassigned", f"{task.title}: {agent.display_name} to {target.display_name}", actor=actor,
                  project_id=task.project_id, data={"task_id": task.id, "from": agent.id, "to": target.id})
    db.commit()
    return task_json(task)


def send_context(db: Session, agent: Agent, note: str, task_id: str | None, actor: str) -> dict[str, Any]:
    """Put an operator note in the agent's inbox."""
    data = MessageIn(recipient=agent.id, body=note, kind="context", sender=actor,
                     project_id=project_of(agent), task_id=task_id)
    return messages.send(db, data)
