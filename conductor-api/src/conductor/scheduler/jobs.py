"""Job handlers. Each runs in a worker thread and returns a short outcome detail."""
import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import timedelta

from sqlalchemy import delete, select

from conductor.lib.db import session_scope
from conductor.lib.exceptions import ConductorError
from conductor.lib.timeutil import new_id, utcnow
from conductor.models import Decision, Mission, Project, RunLog, Task
from conductor.orchestrator import dispatcher, missions, planner, watchdog
from conductor.services import events, settings_store

logger = logging.getLogger(__name__)
LOG_RETENTION_DAYS = 3


@dataclass(frozen=True)
class JobSpec:
    name: str
    interval_seconds: int
    description: str
    handler: Callable[[], str]


def run_dispatcher() -> str:
    with session_scope() as db:
        return dispatcher.dispatch_all(db)


def run_watchdog() -> str:
    with session_scope() as db:
        return watchdog.sweep(db)


def run_monitor() -> str:
    with session_scope() as db:
        return missions.monitor(db)


def _replan_brief(db_tasks: list[Task]) -> str:
    lines = ["Previous attempts at this mission ended with these failed tasks. Propose follow-up "
             "tasks that fix the root cause or take a different approach:"]
    for task in db_tasks:
        reason = task.review_notes or task.result[-600:]
        lines.append(f"- [{task.component}] {task.title}: {reason}")
    return "\n".join(lines)


def run_planner() -> str:
    with session_scope() as db:
        mission = db.scalars(select(Mission).where(Mission.status.in_(("planning", "replanning")))
                             .order_by(Mission.created_at)).first()
        if mission is None:
            return "idle"
        kind = "replan" if mission.status == "replanning" else "plan"
        project = db.get(Project, mission.project_id)
        failed = list(db.scalars(select(Task).where(Task.mission_id == mission.id, Task.status == "failed")))
        extra = _replan_brief(failed) if kind == "replan" else ""
        model = str(settings_store.get(db, "orchestrator_model"))
        max_tasks = int(settings_store.get(db, "max_plan_tasks"))
        timeout = int(settings_store.get(db, "inference_timeout_seconds"))
        mission_id, goal = mission.id, mission.goal
        if kind == "replan":
            max_tasks = min(max_tasks, 4)
    try:
        data, result, comps = planner.plan(project, goal, model, max_tasks, timeout, extra)
        with session_scope() as db:
            mission = db.get(Mission, mission_id)
            created = planner.apply_plan(db, mission, data, result, comps, kind)
            mission.status = "running"
            if kind == "replan":
                mission.replans += 1
        return f"{kind} {mission_id}: {created} tasks"
    except ConductorError as exc:
        _plan_failed(mission_id, kind, model, exc.message)
        return f"{kind} {mission_id} failed: {exc.message[:200]}"


def _plan_failed(mission_id: str, kind: str, model: str, reason: str) -> None:
    with session_scope() as db:
        mission = db.get(Mission, mission_id)
        if mission is None:
            return
        mission.error = reason[:4000]
        mission.status = "failed" if kind == "plan" else "completed_with_failures"
        db.add(Decision(id=new_id("d"), project_id=mission.project_id, kind=kind, model=model,
                        error=reason[:4000]))
        events.record(db, "attention.plan_failed", f"Orchestrator could not {kind} mission: {reason[:200]}",
                      actor="orchestrator", project_id=mission.project_id, data={"mission_id": mission_id})


def run_retention() -> str:
    cutoff = utcnow() - timedelta(days=LOG_RETENTION_DAYS)
    with session_scope() as db:
        result = db.execute(delete(RunLog).where(RunLog.ts < cutoff))
        return f"pruned_run_logs={result.rowcount or 0}"


JOBS: tuple[JobSpec, ...] = (
    JobSpec("dispatcher", 15, "Fill free agent capacity with ready, non-overlapping tasks", run_dispatcher),
    JobSpec("watchdog", 20, "Expire dead leases, mark stale agents, reclaim unclaimed work", run_watchdog),
    JobSpec("mission_planner", 10, "Ask the Orchestrator model to plan or replan missions", run_planner),
    JobSpec("mission_monitor", 30, "Close finished missions or send them back for replanning", run_monitor),
    JobSpec("log_retention", 3600, "Prune run logs older than three days", run_retention),
)
HANDLERS: dict[str, Callable[[], str]] = {spec.name: spec.handler for spec in JOBS}
