"""Detects expired leases, stale agents and unclaimed IDE assignments."""
from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from lib.timeutil import aware, utcnow
from models.agent import Agent
from models.run import Run
from models.work import Task
from orchestrator import capacity, lifecycle
from services import agents, claims, events, settings_store, tasks


def _expire_runs(db: Session) -> int:
    now = utcnow()
    count = 0
    for run in db.scalars(select(Run).where(Run.status.in_(("claimed", "running")))):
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


def sweep(db: Session) -> str:
    expired = _expire_runs(db)
    offline = _ide_states(db)
    _cli_states(db)
    unclaimed = _unclaimed(db)
    db.commit()
    return f"expired_runs={expired} ide_offline={offline} unclaimed={unclaimed}"
