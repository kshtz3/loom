"""Worker capacity: how many agents can run at once and what limits it."""
from datetime import timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from conductor.lib.timeutil import aware, utcnow
from conductor.models import Agent, Run, Runner
from conductor.services import agents, settings_store

RUNNER_FRESH_SECONDS = 60


def online_runners(db: Session) -> list[Runner]:
    cutoff = utcnow() - timedelta(seconds=RUNNER_FRESH_SECONDS)
    return [r for r in db.scalars(select(Runner)) if (aware(r.last_seen) or cutoff) >= cutoff]


def ide_online(db: Session, agent: Agent) -> bool:
    limit = int(settings_store.get(db, "heartbeat_timeout_seconds"))
    beat = aware(agent.last_heartbeat)
    return beat is not None and beat >= utcnow() - timedelta(seconds=limit)


def active_runs(db: Session) -> int:
    return int(db.scalar(select(func.count()).select_from(Run).where(Run.status.in_(agents.ACTIVE_RUN))) or 0)


def snapshot(db: Session) -> dict[str, Any]:
    """Headless run capacity = min(setting, runner slots, sum of CLI agent concurrency)."""
    limit = int(settings_store.get(db, "max_parallel_runs"))
    runner_slots = sum(r.slots for r in online_runners(db))
    cli = [a for a in db.scalars(select(Agent).where(Agent.runtime == "cline_cli", Agent.accepting_work.is_(True)))]
    cli_slots = sum(a.max_concurrency for a in cli)
    ide = [a for a in db.scalars(select(Agent).where(Agent.runtime == "ide_panel", Agent.accepting_work.is_(True)))]
    ide_ready = sum(a.max_concurrency for a in ide if ide_online(db, a))
    factors = {"max_parallel_runs setting": limit, "host runner slots": runner_slots,
               "headless agent concurrency": cli_slots}
    headless = min(factors.values())
    limiting = min(factors, key=lambda k: factors[k])
    in_use = active_runs(db)
    return {"headless_capacity": headless, "limiting_factor": limiting, "factors": factors,
            "headless_in_use": in_use, "headless_free": max(0, headless - in_use),
            "ide_capacity": ide_ready, "total_capacity": headless + ide_ready}
