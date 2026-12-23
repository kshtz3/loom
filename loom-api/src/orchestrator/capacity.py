"""Worker capacity: how many agents can run at once and what limits it."""
from datetime import timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from config import settings
from lib.timeutil import aware, utcnow
from models.agent import Agent
from models.run import Run, Runner
from services import agents, settings_store

RUNNER_FRESH_SECONDS = 60


def online_runners(db: Session) -> list[Runner]:
    cutoff = utcnow() - timedelta(seconds=RUNNER_FRESH_SECONDS)
    return [r for r in db.scalars(select(Runner)) if (aware(r.last_seen) or cutoff) >= cutoff]


def ide_online(db: Session, agent: Agent) -> bool:
    limit = int(settings_store.get(db, "heartbeat_timeout_seconds"))
    beat = aware(agent.last_heartbeat)
    return beat is not None and beat >= utcnow() - timedelta(seconds=limit)


def active_runs(db: Session) -> int:
    """Active host-runner runs. Sandbox runs are counted separately by `sandbox_in_use`."""
    query = select(func.count()).select_from(Run).where(
        Run.status.in_(agents.ACTIVE_RUN), Run.runner_id.not_like(f"{agents.SANDBOX_RUN_PREFIX}%"))
    return int(db.scalar(query) or 0)


def sandbox_in_use(db: Session, project_id: str | None = None) -> int:
    """Sandbox runs that are starting or running, platform-wide or in one project."""
    query = select(func.count()).select_from(Run).where(
        Run.status.in_(agents.ACTIVE_RUN), Run.runner_id.like(f"{agents.SANDBOX_RUN_PREFIX}%"))
    if project_id is not None:
        query = query.where(Run.project_id == project_id)
    return int(db.scalar(query) or 0)


def sandbox_free(db: Session) -> int:
    """Free Sandbox slots: min(max_parallel_runs, loom_agent concurrency) minus the Sandboxes running."""
    limit = int(settings_store.get(db, "max_parallel_runs"))
    team = db.scalars(select(Agent).where(Agent.runtime == agents.SANDBOX_RUNTIME, Agent.accepting_work.is_(True)))
    slots = sum(a.max_concurrency for a in team)
    return max(0, min(limit, slots) - sandbox_in_use(db))


def project_sandbox_room(db: Session, project_id: str) -> int:
    """How many more Sandboxes the project may start under `max_agents_per_project`."""
    quota = int(settings_store.get(db, "max_agents_per_project"))
    return max(0, quota - sandbox_in_use(db, project_id))


def snapshot(db: Session) -> dict[str, Any]:
    """Return sandbox, IDE, and optional legacy headless execution capacity."""
    limit = int(settings_store.get(db, "max_parallel_runs"))
    runner_slots = sum(r.slots for r in online_runners(db))
    cli = [a for a in db.scalars(select(Agent).where(Agent.runtime == "cline_cli", Agent.accepting_work.is_(True)))]
    cli_slots = sum(a.max_concurrency for a in cli)
    sbx_team = sum(
        a.max_concurrency
        for a in db.scalars(
            select(Agent).where(Agent.runtime == agents.SANDBOX_RUNTIME, Agent.accepting_work.is_(True))
        )
    )
    ide = [a for a in db.scalars(select(Agent).where(Agent.runtime == "ide_panel", Agent.accepting_work.is_(True)))]
    ide_ready = sum(a.max_concurrency for a in ide if ide_online(db, a))
    in_use = active_runs(db)
    sbx_in_use = sandbox_in_use(db)
    sbx_free = sandbox_free(db)
    if settings.legacy_host_runner_enabled:
        factors = {
            "max_parallel_runs setting": limit,
            "host runner slots": runner_slots,
            "headless agent concurrency": cli_slots,
        }
        headless = min(factors.values())
        limiting = min(factors, key=lambda k: factors[k])
    else:
        factors = {
            "max_parallel_runs setting": limit,
            "sandbox agent concurrency": sbx_team,
            "free sandbox slots": sbx_free,
        }
        headless = 0
        limiting = "none (sandbox active)" if sbx_free > 0 else min(factors, key=lambda k: factors[k])
    return {
        "headless_capacity": headless,
        "limiting_factor": limiting,
        "factors": factors,
        "headless_in_use": in_use,
        "headless_free": max(0, headless - in_use),
        "ide_capacity": ide_ready,
        "sandbox_in_use": sbx_in_use,
        "sandbox_free": sbx_free,
        "sandbox_capacity": sbx_in_use + sbx_free,
        "total_capacity": headless + ide_ready + sbx_free,
        "legacy_host_runner_enabled": settings.legacy_host_runner_enabled,
    }
