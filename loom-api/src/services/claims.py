"""Claim service: exactly one claim per task, backed by a Postgres row lock and a Valkey lease.

A claim takes the task row lock (`SELECT ... FOR UPDATE`), then the owner-checked Valkey lease named
after the task. The lease's fencing token is returned to the agent. Each claim owns one Attempt;
failures caused by the platform, the IDE or an external tool end it with `retry_counted=false` and
give the retry back (D-01). Cancelling a run settles its task and releases the lease at once (D-02).
"""
import logging
from datetime import timedelta

import redis
from sqlalchemy import select
from sqlalchemy.orm import Session

from killswitch import state as killswitch
from lib.exceptions import ConflictError, NotFoundError, ScopeViolation
from lib.leases import Lease, LeaseStore, default_store
from lib.timeutil import new_id, utcnow
from models.agent import Agent
from models.coordination import Attempt, Claim
from models.work import Task
from services import agents, events, projects, scope_plan, settings_store, tasks
from services.serialize import task_json
from workspace import attempt_db

logger = logging.getLogger(__name__)

CLAIMABLE = ("ready", "claimed")
SETTLEABLE = ("claimed", "running", "in_review")
CLAIM_ROLE = "ide_panel"
CONFLICTS = {
    "not_claimable": "task is not open for claiming",
    "assigned_elsewhere": "task is assigned to another agent",
    "leased": "task is leased by another holder",
}


class CoordinationUnavailable(ConflictError):
    """The lease store could not be reached, so no claim is granted."""

    status_code = 503
    code = "coordination_unavailable"

    def __init__(self) -> None:
        super().__init__("lease store unreachable; try again shortly", retryable=True)


def lease_name(task_id: str) -> str:
    return f"task:{task_id}"


def decide_claim(status: str, assigned_agent_id: str | None, agent_id: str, lease_held: bool) -> str | None:
    """Pure claim decision: None grants, otherwise the code of the structured conflict."""
    if status not in CLAIMABLE:
        return "not_claimable"
    if assigned_agent_id and assigned_agent_id != agent_id:
        return "assigned_elsewhere"
    if lease_held:
        return "leased"
    return None


def hold(db: Session, task: Task, agent: Agent, store: LeaseStore | None = None) -> Claim:
    """Grant the task's Claim to a sandboxed agent that the dispatcher started (BR-SBX-001.1).

    Takes the Valkey lease and records the Claim row, and leaves the task status and Attempt to the
    caller. Refused under a kill switch, and a held lease is a conflict. The container watch renews
    the lease through `heartbeat`; `release` frees it when the Attempt ends.
    """
    killswitch.require_open(task.project_id, agent.id, "dispatch")
    lease = _acquire(store or default_store(), task.id, _lease_ms(db))
    row = Claim(id=new_id("c"), task_id=task.id, agent_id=agent.id, lease_token=lease.token,
                expires_at=utcnow() + _span(lease.ttl_ms))
    db.add(row)
    db.flush()
    return row


def _lease_ms(db: Session) -> int:
    return int(settings_store.get(db, "run_lease_seconds")) * 1000


def _authorize(db: Session, task: Task, agent: Agent) -> None:
    if agent.runtime != CLAIM_ROLE:
        raise ScopeViolation(f"{agent.display_name} receives work through the runner, not by claiming")
    if not projects.is_authorized(db, task.project_id, agent.id):
        raise ScopeViolation(f"{agent.display_name} is not authorized for project {task.project_id}")


def begin_attempt(db: Session, task: Task, agent_id: str | None) -> Attempt:
    """Open the one Attempt of a claim or run and count it against the task."""
    task.attempts += 1
    row = Attempt(id=new_id("a"), task_id=task.id, agent_id=agent_id)
    db.add(row)
    db.flush()
    return row


def end_attempt(db: Session, task: Task, outcome: str, counted: bool = True) -> None:
    """Close the open Attempt. An uncounted one gives its retry back to the task."""
    row = db.scalar(select(Attempt).where(Attempt.task_id == task.id, Attempt.ended_at.is_(None))
                    .order_by(Attempt.started_at.desc()).limit(1))
    if row is None:
        return
    row.ended_at, row.outcome, row.retry_counted = utcnow(), outcome[:24], counted
    if not counted:
        task.attempts = max(0, task.attempts - 1)
    if attempt_db.is_postgresql_session(db):
        try:
            attempt_db.drop_attempt_database(row.id)
        except Exception:  # noqa: BLE001
            logger.warning("attempt database cleanup failed for %s", row.id, exc_info=True)


def _holder(store: LeaseStore, task_id: str) -> str | None:
    try:
        return store.holder(lease_name(task_id))
    except redis.RedisError as err:
        raise CoordinationUnavailable() from err


def _acquire(store: LeaseStore, task_id: str, ttl_ms: int) -> Lease:
    try:
        lease = store.acquire(lease_name(task_id), ttl_ms)
    except redis.RedisError as err:
        raise CoordinationUnavailable() from err
    if lease is None:
        raise ConflictError(CONFLICTS["leased"], field="task_id")
    return lease


def _check_ready_to_run(db: Session, task: Task) -> None:
    if not tasks.deps_done(db, task):
        raise ConflictError("task dependencies are not done")
    current = scope_plan.plan(db, task.project_id)
    waiting = current.waiting_on(task.id) if current else []
    if waiting:
        raise ConflictError(f"task waits for overlapping file scope of {', '.join(waiting)}")
    other = tasks.busy_conflict(db, task)
    if other is not None:
        raise ConflictError(f"touches overlap with in-flight task {other.id}: {other.title}")


def claim(db: Session, task_id: str, agent_id: str, store: LeaseStore | None = None) -> dict:
    """Grant the task to one agent. Concurrent requests get a structured conflict."""
    store = store or default_store()
    task = db.get(Task, task_id, with_for_update=True)
    if task is None:
        raise NotFoundError(f"task {task_id} not found")
    agent = agents.get(db, agent_id)
    killswitch.require_open(task.project_id, agent_id, "claim")
    _authorize(db, task, agent)
    reason = decide_claim(task.status, task.assigned_agent_id, agent_id, _holder(store, task.id) is not None)
    if reason:
        raise ConflictError(f"{CONFLICTS[reason]} (status {task.status})", field="task_id")
    _check_ready_to_run(db, task)
    lease = _acquire(store, task.id, _lease_ms(db))
    try:
        _grant(db, task, agent, lease)
    except Exception:
        _release_lease(store, lease)
        raise
    db.commit()
    return {**task_json(task), "lease_token": lease.token, "fence": lease.fence}


def _grant(db: Session, task: Task, agent: Agent, lease: Lease) -> None:
    if task.status == "ready":
        task.assigned_agent_id, task.assigned_agent_name = agent.id, agent.display_name
        begin_attempt(db, task, agent.id)
        tasks.set_status(db, task, "claimed", agent.id, "claimed through MCP")
    tasks.set_status(db, task, "running", agent.id, "claimed through MCP")
    expires = utcnow() + _span(lease.ttl_ms)
    db.add(Claim(id=new_id("c"), task_id=task.id, agent_id=agent.id, lease_token=lease.token,
                 expires_at=expires))
    agents.touch(db, agent.id, "working", f"working on {task.title[:80]}")
    events.record(db, "task.claimed", f"{agent.display_name} claimed {task.title}", actor=agent.id,
                  project_id=task.project_id, data={"task_id": task.id, "fence": lease.fence})


def _span(ms: int) -> timedelta:
    return timedelta(milliseconds=ms)


def _release_lease(store: LeaseStore, lease: Lease) -> None:
    try:
        store.release(lease)
    except redis.RedisError:
        logger.warning("lease %s not released; it expires on its own", lease.name, exc_info=True)


def release(db: Session, task_id: str, store: LeaseStore | None = None) -> int:
    """Release every live lease of the task and close its Claim rows. Returns how many were live."""
    now = utcnow()
    live = list(db.scalars(select(Claim).where(Claim.task_id == task_id, Claim.expires_at > now)))
    if not live:
        return 0
    store = store or default_store()
    for row in live:
        _release_lease(store, Lease(lease_name(task_id), row.lease_token, 0, 0))
        row.expires_at = now
    return len(live)


def heartbeat(db: Session, task_id: str, agent_id: str, store: LeaseStore | None = None) -> bool:
    """Renew the agent's live lease. False means it was lost or never held."""
    now = utcnow()
    row = db.scalar(select(Claim).where(Claim.task_id == task_id, Claim.agent_id == agent_id,
                                        Claim.expires_at > now).order_by(Claim.acquired_at.desc()).limit(1))
    if row is None:
        return False
    ttl = _lease_ms(db)
    try:
        renewed = (store or default_store()).renew(Lease(lease_name(task_id), row.lease_token, 0, ttl))
    except redis.RedisError:
        logger.warning("lease heartbeat failed for %s", task_id, exc_info=True)
        return False
    if renewed:
        row.expires_at = now + _span(ttl)
    return renewed


def settle(db: Session, task: Task, requeue: bool, actor: str, store: LeaseStore | None = None) -> None:
    """After a run is cancelled: free the lease, give the retry back, then return the task to ready
    (`requeue`) or cancel it. Leaves tasks that are not mid-flight untouched."""
    if task.status not in SETTLEABLE:
        return
    end_attempt(db, task, "cancelled", counted=False)
    release(db, task.id, store)
    task.assigned_agent_id, task.assigned_agent_name = None, ""
    tasks.set_status(db, task, "ready" if requeue else "cancelled", actor, "run cancelled")
