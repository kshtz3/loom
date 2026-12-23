"""Ends Attempts that ran in a Sandbox and keeps their Claims alive (task 7.8; BR-SBX-001.6, BR-SWARM-001.3).

`settle` runs from the container watch job every few seconds, before the container sweep. For each active
sandbox Run (`runner_id` starts with `sandbox:`) it:
- renews the Claim lease and the Run lease while the container runs;
- stops the container when a kill switch covers it or the Attempt timeout passes;
- when the container has ended, commits the Worktree changes on a success, closes the Run and settles the
  Task through `lifecycle.on_run_finished` (release the Claim, end the Attempt, record Evidence, queue review).
The sweep that follows destroys the container once the Attempt has ended, so an agent is gone within one
job interval of its Task finishing. Logs are kept as an event by `containers.sandbox.tear_down`.

Exit codes of loom-agent: 0 done, 1 failed, 3 stopped (kill switch), 75 platform temporarily unavailable,
77 Session_Token refused, 78 bad configuration. Only exit 1 together with a failure report from the agent (an
`agent.failure_reported` event for the Task, written by the MCP `reporting.report_failure` tool) counts as an
attempt. Every other exit (platform codes, a crash, an unknown code, exit 1 without a report) and a vanished
container is a platform fault that never consumes a retry (BR-REG-001.3).
"""
import logging
from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from containers import ledger as marks
from containers import sandbox
from containers import service as container_service
from containers.manager import ContainerManager
from killswitch import state as killswitch
from lib.exceptions import ConflictError, LoomError
from lib.timeutil import aware, utcnow
from models.comms import Event
from models.run import Run
from models.work import Task
from orchestrator import lifecycle
from services import agents, claims, events, settings_store
from workspace import worktrees

logger = logging.getLogger(__name__)

EXITED = ("exited", "dead")
EXIT_DONE, EXIT_FAILED = 0, 1
FAILURE_REPORTED = "agent.failure_reported"
LOG_CHARS = 1200
ACTOR = "sandbox"


def outcome_for(exit_code: int | None, intentional: bool, failure_reported: bool = False) -> tuple[bool, str]:
    """(success, finish reason) for an ended container. `platform_error` does not count against the Task."""
    if intentional:
        return False, "platform_error"
    if exit_code == EXIT_DONE:
        return True, "completed"
    if exit_code == EXIT_FAILED and failure_reported:
        return False, "error"
    return False, "platform_error"


def failure_reported(db: Session, run: Run) -> bool:
    """True when the agent reported a failure for this Run's Task since the Run started."""
    query = select(Event).where(Event.kind == FAILURE_REPORTED, Event.project_id == run.project_id)
    if run.started_at is not None:
        query = query.where(Event.ts >= run.started_at)
    return any((row.data or {}).get("task_id") == run.task_id for row in db.scalars(query))


def _logs(manager: ContainerManager, view: dict) -> str:
    try:
        return manager.logs(view["project_id"], view["id"], tail=40)[-LOG_CHARS:]
    except LoomError:
        return ""


def _commit(db: Session, task_id: str, title: str) -> str:
    """Commit the Worktree changes as the Task's agent. Returns the new head commit or an empty string."""
    try:
        return worktrees.commit_changes(db, task_id, title[:200] or task_id, ACTOR)["commit"]
    except ConflictError:
        return ""
    except LoomError as exc:
        logger.warning("worktree commit failed for %s: %s", task_id, exc.message)
        return ""


def _close_run(run: Run, success: bool, reason: str, exit_code: int | None, text: str) -> None:
    run.status = "succeeded" if success else "failed"
    run.finished_at, run.exit_code, run.finish_reason = utcnow(), exit_code, reason
    run.result_text = text[:20000]
    run.error = "" if success else text[:4000]
    run.lease_until = None


def finish(db: Session, manager: ContainerManager, run: Run, view: dict | None, *, success: bool,
           reason: str) -> None:
    """Close one sandbox Run and settle its Task. `view` is None when the container is gone."""
    is_impl = run.kind == "implement"
    task = db.get(Task, run.task_id)
    sha = _commit(db, run.task_id, task.title) if task is not None and success and is_impl else ""
    task = db.get(Task, run.task_id, with_for_update=True)
    code = view["exit_code"] if view else None
    name = view["name"] if view else "(removed)"
    reported = (run.result_text or "").strip()
    summary = f"loom-agent {reason}; exit {code}; branch task/{run.task_id}; commit {sha or 'none'}; container {name}"
    tail = _logs(manager, view) if view else ""
    combined = "\n\n".join(part for part in (summary, tail, reported) if part)
    _close_run(run, success, reason, code, combined)
    events.record(db, f"run.{run.status}", f"sandbox run {run.status}: {summary[:160]}", actor=ACTOR,
                  project_id=run.project_id, data={"run_id": run.id, "container_id": view["id"] if view else None})
    if task is not None and run.kind == "review":
        claims.end_attempt(db, task, "reviewed" if success else "review_failed", counted=True)
    if task is not None and (
        (is_impl and task.status in ("claimed", "running"))
        or (run.kind == "review" and task.status == "in_review")
    ):
        lifecycle.on_run_finished(db, run)
    agents.touch(db, run.agent_id, "idle", "")
    db.commit()


def _oom(db: Session, manager: ContainerManager, run: Run, view: dict) -> None:
    sandbox.record_oom(db, manager, view)
    manager.ledger.set(marks.seen_key(view["id"], str(view["finished_at"])), marks.SEEN_TTL)
    _close_run(run, False, "oom", view["exit_code"], f"out of memory in {view['name']}")
    events.record(db, "run.failed", "sandbox run failed: out of memory", actor=ACTOR, project_id=run.project_id,
                  data={"run_id": run.id, "container_id": view["id"]})
    db.commit()


def _keep_alive(db: Session, run: Run) -> None:
    claims.heartbeat(db, run.task_id, run.agent_id or "")
    run.lease_until = utcnow() + timedelta(seconds=int(settings_store.get(db, "run_lease_seconds")))
    db.commit()


def _timed_out(db: Session, run: Run) -> bool:
    started = aware(run.started_at)
    limit = timedelta(seconds=int(settings_store.get(db, "run_timeout_seconds")))
    return started is not None and utcnow() - started > limit


def _running(db: Session, manager: ContainerManager, run: Run, view: dict, kill_stop: set[str]) -> str:
    if run.id in kill_stop:
        manager.stop(view["project_id"], view["id"], timeout=2)
        return "stopped"
    if _timed_out(db, run):
        manager.stop(view["project_id"], view["id"], timeout=5)
        finish(db, manager, run, view, success=False, reason="timeout")
        return "timeout"
    _keep_alive(db, run)
    return "renewed"


def settle_one(db: Session, manager: ContainerManager, run: Run, view: dict | None, kill_stop: set[str]) -> str:
    """Handle one sandbox Run against its container state. Returns a short label for the summary."""
    if view is None:
        finish(db, manager, run, None, success=False, reason="platform_error")
        return "lost"
    if view["status"] == "running":
        return _running(db, manager, run, view, kill_stop)
    if view["status"] not in EXITED:
        return "waiting"
    if view["oom_killed"]:
        _oom(db, manager, run, view)
        return "oom"
    intentional = manager.ledger.exists(marks.intent_key(view["id"]))
    success, reason = outcome_for(view["exit_code"], intentional, failure_reported(db, run))
    finish(db, manager, run, view, success=success, reason=reason)
    manager.ledger.set(marks.seen_key(view["id"], str(view["finished_at"])), marks.SEEN_TTL)
    return "finished" if success else "failed"


def _active_runs(db: Session) -> list[Run]:
    return list(db.scalars(select(Run).where(Run.status.in_(agents.ACTIVE_RUN),
                                             Run.runner_id.like(f"{agents.SANDBOX_RUN_PREFIX}%"))))


def settle(db: Session, manager: ContainerManager) -> str:
    """One pass over every active sandbox Run."""
    active = _active_runs(db)
    if not active:
        return "sandbox runs=0"
    views = {v["id"][:12]: v for v in manager.list_all()}
    kill_stop = set(killswitch.runs_to_stop(db, [r.id for r in active]))
    counts: dict[str, int] = {}
    for run in active:
        try:
            label = settle_one(db, manager, run, views.get(run.runner_id[len(agents.SANDBOX_RUN_PREFIX):]), kill_stop)
        except LoomError as exc:
            db.rollback()
            label = f"error:{exc.code}"
        counts[label] = counts.get(label, 0) + 1
    return "sandbox runs=" + str(len(active)) + " " + " ".join(f"{k}={v}" for k, v in sorted(counts.items()))


def run_settle(db: Session) -> str:
    """Scheduler entry. A missing Docker engine is reported, not raised."""
    try:
        return settle(db, container_service.manager_factory(None))
    except LoomError as exc:
        return f"sandbox settle skipped: {exc.code}"

