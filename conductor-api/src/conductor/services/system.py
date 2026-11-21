"""System status and the needs-attention list for the Command Center."""
import time
from collections import Counter
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from conductor.config import settings
from conductor.lib.serialize import task_json
from conductor.models import Agent, Job, Mission, Run, Task
from conductor.orchestrator import capacity, llm
from conductor.services import events, settings_store

_OLLAMA_CACHE: dict[str, Any] = {"at": 0.0, "value": {}}
OLLAMA_CACHE_SECONDS = 15


def ollama_status(model: str) -> dict[str, Any]:
    if time.monotonic() - _OLLAMA_CACHE["at"] > OLLAMA_CACHE_SECONDS or _OLLAMA_CACHE["value"].get("model") != model:
        _OLLAMA_CACHE.update(at=time.monotonic(), value=llm.health(model))
    return _OLLAMA_CACHE["value"]


def _db_ok(db: Session) -> bool:
    return db.execute(text("SELECT 1")).scalar() == 1


def attention(db: Session) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    for task in db.scalars(select(Task).where(Task.status.in_(("failed", "blocked"))).limit(20)):
        items.append({"kind": f"task_{task.status}", "title": task.title, "project_id": task.project_id,
                      "detail": task.review_notes or task.result[-200:], "task": task_json(task)})
    for mission in db.scalars(select(Mission).where(Mission.status == "failed").limit(5)):
        items.append({"kind": "mission_failed", "title": mission.goal[:120], "project_id": mission.project_id,
                      "detail": mission.error[:300], "mission_id": mission.id})
    for job in db.scalars(select(Job).where(Job.failure_count > 0)):
        items.append({"kind": "job_failing", "title": f"Job {job.name} failing", "detail": job.last_detail[:300]})
    queued = db.scalar(select(Run.id).where(Run.status == "queued").limit(1))
    if queued and not capacity.online_runners(db):
        items.append({"kind": "runner_offline", "title": "Headless runs are queued but no host runner is online",
                      "detail": "Start it with scripts/automation/start-runner.ps1"})
    for agent in db.scalars(select(Agent).where(Agent.runtime == "ide_panel", Agent.state == "offline")):
        if db.scalar(select(Task.id).where(Task.assigned_agent_id == agent.id, Task.status == "assigned").limit(1)):
            items.append({"kind": "agent_offline", "title": f"{agent.display_name} is offline with assigned work",
                          "detail": "Paste its bootstrap prompt in the IDE, or wait for the watchdog to reassign."})
    return items


def status(db: Session, scheduler_tick_age: float | None) -> dict[str, Any]:
    model = str(settings_store.get(db, "orchestrator_model"))
    task_counts = Counter(db.scalars(select(Task.status)))
    run_counts = Counter(db.scalars(select(Run.status).where(Run.status.in_(("queued", "claimed", "running")))))
    runners = capacity.online_runners(db)
    return {
        "version": settings.version, "database": _db_ok(db), "ollama": ollama_status(model),
        "scheduler": {"last_tick_age_seconds": scheduler_tick_age,
                      "stale": scheduler_tick_age is None or scheduler_tick_age > settings.scheduler_tick_seconds * 4},
        "runners": [{"id": r.id, "hostname": r.hostname, "slots": r.slots, "busy": r.busy,
                     "cline_version": r.cline_version} for r in runners],
        "capacity": capacity.snapshot(db), "emergency_stop": bool(settings_store.get(db, "emergency_stop")),
        "tasks": dict(task_counts), "runs": dict(run_counts), "ws_clients": events.hub.subscribers,
        "attention": attention(db),
    }


def set_emergency_stop(db: Session, active: bool, actor: str = "operator") -> dict[str, Any]:
    settings_store.update(db, {"emergency_stop": active}, actor=actor)
    state = "ACTIVATED" if active else "released"
    events.record(db, "system.emergency_stop", f"Emergency stop {state}", actor=actor, data={"active": active})
    db.commit()
    return {"emergency_stop": active}
