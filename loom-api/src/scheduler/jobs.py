"""Job handlers. Each runs in a worker thread and returns a short outcome detail."""
import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import timedelta

import redis
from sqlalchemy import delete, select

from approvals import service as approvals
from containers import service as container_service
from killswitch import state as killswitch
from lib.db import session_scope
from lib.exceptions import KillSwitchActive, LoomError
from lib.timeutil import utcnow
from models.coordination import WorkflowCheckpoint
from models.project import Project
from models.run import RunLog
from models.work import Task
from orchestrator import dispatcher, loop_engine, missions, plan_flow, planner, sandbox_runs, watchdog
from services import settings_store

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
        summary = watchdog.sweep(db)
        if "stale_sandboxes=0" not in summary or "idle_reset=0" not in summary:
            logger.info("watchdog recovery: %s", summary)
        return summary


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
        picked = plan_flow.begin(db, int(settings_store.get(db, "inference_timeout_seconds")))
        if picked is None:
            return "idle"
        mission, kind = picked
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
            created = plan_flow.apply_result(db, mission_id, kind, data, result, comps)
        if created is None:
            return f"{kind} {mission_id} discarded: mission is no longer planning"
        return f"{kind} {mission_id}: {created} tasks"
    except KillSwitchActive as exc:
        _release_plan(mission_id, kind)
        return f"{kind} {mission_id} deferred: {exc.message}"
    except LoomError as exc:
        with session_scope() as db:
            plan_flow.fail(db, mission_id, kind, model, exc.message)
        return f"{kind} {mission_id} failed: {exc.message[:200]}"


def _release_plan(mission_id: str, kind: str) -> None:
    with session_scope() as db:
        plan_flow.release(db, mission_id, kind)


def run_coordination() -> str:
    """Rebuild Valkey kill state and leases from Postgres after a Valkey restart, and repair drift."""
    try:
        with session_scope() as db:
            return killswitch.reconcile(db)
    except redis.RedisError as exc:
        logger.warning("coordination reconcile skipped; Valkey unreachable", exc_info=True)
        return f"valkey unreachable: {type(exc).__name__}"


def run_approval_expiry() -> str:
    """Expire approvals that nobody decided within the timeout, which aborts their operations."""
    with session_scope() as db:
        return f"expired={approvals.expire_due(db)}"


def run_container_watch() -> str:
    """Restart containers after 3 failed health checks, release Claims of crashed containers, publish stats."""
    with session_scope() as db:
        settled = sandbox_runs.run_settle(db)
        return f"{settled}; {container_service.run_watch(db)}"


def run_retention() -> str:
    cutoff = utcnow() - timedelta(days=LOG_RETENTION_DAYS)
    with session_scope() as db:
        result = db.execute(delete(RunLog).where(RunLog.ts < cutoff))
        return f"pruned_run_logs={result.rowcount or 0}"


def run_loop_runner() -> str:
    """Advance active autonomous loops one phase per tick when status is running."""
    advanced = 0
    with session_scope() as db:
        keys = list(
            db.scalars(
                select(WorkflowCheckpoint.workflow_key)
                .where(WorkflowCheckpoint.workflow_type == loop_engine.LOOP_WORKFLOW)
                .distinct()
            )
        )
        for key in keys:
            latest = db.scalar(
                select(WorkflowCheckpoint)
                .where(
                    WorkflowCheckpoint.workflow_type == loop_engine.LOOP_WORKFLOW,
                    WorkflowCheckpoint.workflow_key == key,
                )
                .order_by(WorkflowCheckpoint.id.desc())
                .limit(1)
            )
            state = (latest.state_json or {}) if latest is not None else {}
            project_id = str(state.get("project_id") or "")
            if not project_id or state.get("status") != "running":
                continue
            loop_engine.step(db, project_id, loop_id=key)
            advanced += 1
    return f"loops_advanced={advanced}"


JOBS: tuple[JobSpec, ...] = (
    JobSpec("dispatcher", 15, "Fill free agent capacity with ready, non-overlapping tasks", run_dispatcher),
    JobSpec("watchdog", 20, "Expire dead leases, mark stale agents, reclaim unclaimed work", run_watchdog),
    JobSpec("mission_planner", 10, "Ask the Orchestrator model to plan or replan missions", run_planner),
    JobSpec("mission_monitor", 30, "Close finished missions or send them back for replanning", run_monitor),
    JobSpec("loop_runner", 15, "Advance active autonomous loop workflows one phase per tick", run_loop_runner),
    JobSpec("coordination_rebuild", 10, "Rebuild Valkey kill switch state and leases from Postgres", run_coordination),
    JobSpec("approval_expiry", 60, "Expire approvals not decided within the timeout", run_approval_expiry),
    JobSpec("container_watch", 10, "Restart unhealthy containers, release Claims of crashed ones, publish stats",
            run_container_watch),
    JobSpec("log_retention", 3600, "Prune run logs older than three days", run_retention),
)
HANDLERS: dict[str, Callable[[], str]] = {spec.name: spec.handler for spec in JOBS}
