"""Detects expired leases, stale sandboxes, orphaned working agents and unclaimed IDE assignments."""
from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from containers import service as container_service
from lib.exceptions import LoomError
from lib.timeutil import aware, utcnow
from models.agent import Agent
from models.run import Run
from models.work import Task
from orchestrator import capacity, lifecycle
from services import agents, claims, events, settings_store, tasks

SANDBOX_LEASE_GRACE_SECONDS = 30


def _live_sandbox_ids() -> set[str] | None:
    """Return short container IDs currently known to Docker, or None if the engine is unreachable."""
    try:
        views = container_service.manager_factory(None).list_all()
    except (LoomError, OSError):
        return None
    live: set[str] = set()
    for view in views:
        cid = str(view.get("id") or "")
        if cid:
            live.add(cid)
            live.add(cid[:12])
    return live


def _stale_sandbox_reason(
    run: Run,
    live_containers: set[str] | None,
    now: datetime,
    grace_seconds: int,
) -> str | None:
    cid = run.runner_id[len(agents.SANDBOX_RUN_PREFIX):]
    if live_containers is not None and cid and cid not in live_containers and cid[:12] not in live_containers:
        return f"sandbox container {cid[:12]} no longer exists"
    lease = aware(run.lease_until)
    if lease is not None and lease + timedelta(seconds=grace_seconds) < now:
        return "sandbox lease expired beyond grace period"
    return None


def _requeue_stale_task(db: Session, task: Task | None, run: Run | None, reason: str) -> None:
    if task is None or task.status not in ("claimed", "running"):
        return
    claims.release(db, task.id)
    claims.end_attempt(db, task, "stale_sandbox", counted=False)
    task.assigned_agent_id = None
    task.assigned_agent_name = ""
    tasks.set_status(db, task, "ready", "watchdog", f"stale sandbox recovered: {reason}")
    events.record(
        db,
        "watchdog.stale_sandbox_recovered",
        f"Recovered stale sandbox task {task.id}: {reason}",
        actor="watchdog",
        project_id=run.project_id if run is not None else task.project_id,
        data={
            "run_id": run.id if run is not None else None,
            "task_id": task.id,
            "runner_id": run.runner_id if run is not None else "",
            "reason": reason,
        },
        stream="trajectory",
    )


def _recover_stale_sandboxes(
    db: Session,
    *,
    live_containers: set[str] | None,
    grace_seconds: int = SANDBOX_LEASE_GRACE_SECONDS,
) -> int:
    now = utcnow()
    recovered = 0
    query = select(Run).where(
        Run.status.in_(("claimed", "running")),
        Run.runner_id.like(f"{agents.SANDBOX_RUN_PREFIX}%"),
    )
    for run in db.scalars(query):
        reason = _stale_sandbox_reason(run, live_containers, now, grace_seconds)
        if reason is None:
            continue
        run.status = "expired"
        run.finish_reason = "platform_error"
        run.error = reason
        run.finished_at = now
        run.lease_until = None
        events.record(
            db,
            "run.expired",
            f"Stale sandbox run expired: {reason}",
            actor="watchdog",
            project_id=run.project_id,
            data={"run_id": run.id, "runner_id": run.runner_id},
        )
        _requeue_stale_task(db, db.get(Task, run.task_id), run, reason)
        recovered += 1
    db.flush()
    return recovered


def _recover_orphaned_sandbox_tasks(
    db: Session,
    *,
    grace_seconds: int = SANDBOX_LEASE_GRACE_SECONDS,
) -> int:
    now = utcnow()
    stale_cutoff = now - timedelta(seconds=grace_seconds)
    ide_cutoff = now - timedelta(seconds=int(settings_store.get(db, "ide_claim_timeout_seconds")))
    recovered = 0
    for task in db.scalars(select(Task).where(Task.status == "running")):
        active_run = db.scalar(
            select(Run.id).where(Run.task_id == task.id, Run.status.in_(agents.ACTIVE_RUN)).limit(1)
        )
        if active_run is not None:
            continue
        latest_run = db.scalar(
            select(Run).where(Run.task_id == task.id).order_by(Run.created_at.desc()).limit(1)
        )
        if latest_run is not None:
            if not latest_run.runner_id.startswith(agents.SANDBOX_RUN_PREFIX):
                continue
            _requeue_stale_task(db, task, latest_run, "no active sandbox run remains")
            recovered += 1
            continue
        agent = db.get(Agent, task.assigned_agent_id) if task.assigned_agent_id else None
        updated = aware(task.updated_at) or now
        if (agent is None or agent.runtime == agents.SANDBOX_RUNTIME) and updated <= stale_cutoff:
            _requeue_stale_task(db, task, None, "orphaned running sandbox task with no run record")
            recovered += 1
        elif (
            agent is not None
            and agent.runtime == "ide_panel"
            and not capacity.ide_online(db, agent)
            and updated <= ide_cutoff
        ):
            _requeue_stale_task(db, task, None, "offline ide agent left running task without run record")
            recovered += 1
    return recovered


def _reset_orphaned_working_agents(db: Session) -> int:
    reset = 0
    for agent in db.scalars(select(Agent).where(Agent.retired_at.is_(None), Agent.state == "working")):
        if agents.active_count(db, agent) > 0:
            continue
        agent.state = "idle"
        agent.state_reason = "no active run"
        events.signal(
            db,
            "agent.state",
            {"agent_id": agent.id, "state": "idle", "project_id": agent.project_id},
            stream="topology_flow",
        )
        reset += 1
    return reset


def _expire_runs(db: Session) -> int:
    now = utcnow()
    count = 0
    query = select(Run).where(
        Run.status.in_(("claimed", "running")),
        Run.runner_id.not_like(f"{agents.SANDBOX_RUN_PREFIX}%"),
    )
    for run in db.scalars(query):
        if (aware(run.lease_until) or now) >= now:
            continue
        run.status, run.error, run.finished_at = "expired", "lease expired (runner stopped reporting)", now
        events.record(db, "run.expired", "Run lease expired", project_id=run.project_id,
                      data={"run_id": run.id})
        lifecycle.on_run_finished(db, run)
        count += 1
    return count


def _ide_states(db: Session) -> int:
    changed = 0
    for agent in db.scalars(select(Agent).where(Agent.runtime == "ide_panel")):
        online = capacity.ide_online(db, agent)
        if not online and agent.state != "offline":
            agent.state, agent.state_reason = "offline", "no heartbeat within timeout"
            events.record(db, "agent.offline", f"{agent.display_name} went offline")
            changed += 1
    return changed


def _cli_states(db: Session) -> None:
    online = bool(capacity.online_runners(db))
    for agent in db.scalars(select(Agent).where(Agent.runtime == "cline_cli")):
        busy = agents.active_count(db, agent)
        state = ("working" if busy else "idle") if online else "offline"
        reason = f"{busy} active runs" if online else "host runner not running"
        if agent.state != state or agent.state_reason != reason:
            agent.state, agent.state_reason = state, reason
            events.signal(db, "agent.state", {"agent_id": agent.id, "state": state})


def _unclaimed(db: Session) -> int:
    limit = timedelta(seconds=int(settings_store.get(db, "ide_claim_timeout_seconds")))
    cutoff = utcnow() - limit
    count = 0
    for task in db.scalars(select(Task).where(Task.status == "claimed")):
        agent = db.get(Agent, task.assigned_agent_id) if task.assigned_agent_id else None
        if agent is None or agent.runtime != "ide_panel" or (aware(task.updated_at) or cutoff) > cutoff:
            continue
        task.assigned_agent_id = None
        claims.end_attempt(db, task, "unclaimed", counted=False)
        tasks.set_status(db, task, "ready", "watchdog", f"{agent.display_name} did not claim in time")
        count += 1
    return count


def sweep(
    db: Session,
    *,
    live_containers: set[str] | None = None,
    grace_seconds: int = SANDBOX_LEASE_GRACE_SECONDS,
) -> str:
    containers = _live_sandbox_ids() if live_containers is None else live_containers
    expired = _expire_runs(db)
    stale_sandboxes = _recover_stale_sandboxes(db, live_containers=containers, grace_seconds=grace_seconds)
    stale_sandboxes += _recover_orphaned_sandbox_tasks(db, grace_seconds=grace_seconds)
    idle_reset = _reset_orphaned_working_agents(db)
    offline = _ide_states(db)
    _cli_states(db)
    unclaimed = _unclaimed(db)
    db.commit()
    return (
        f"expired_runs={expired} stale_sandboxes={stale_sandboxes} "
        f"idle_reset={idle_reset} ide_offline={offline} unclaimed={unclaimed}"
    )
