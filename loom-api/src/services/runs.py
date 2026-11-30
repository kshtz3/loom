"""Headless runs executed by the host runner (Cline CLI)."""
from datetime import timedelta

from sqlalchemy import Select, or_, select
from sqlalchemy.orm import Session

from config import settings
from killswitch import state as killswitch
from lib.exceptions import ConflictError, NotFoundError
from lib.schemas import RunFinishIn, RunLogIn, RunnerClaim, RunnerHello, RunnerPoll
from services.serialize import run_json
from lib.timeutil import new_id, utcnow
from models.agent import Agent
from models.project import Project
from models.run import Run, RunLog, Runner
from models.work import Task
from rbac import accounts
from services import agents, claims, events, settings_store, tasks

ACTIVE = ("queued", "claimed", "running")
MAX_LOG_CHARS = 4000


def get(db: Session, run_id: str) -> Run:
    row = db.get(Run, run_id)
    if row is None:
        raise NotFoundError(f"run {run_id} not found")
    return row


def create(db: Session, task: Task, kind: str, agent: Agent, prompt: str) -> Run:
    project = db.get(Project, task.project_id)
    row = Run(id=new_id("r"), task_id=task.id, project_id=task.project_id, kind=kind,
              agent_id=agent.id, prompt=prompt, cwd=project.root_path if project else "")
    db.add(row)
    db.flush()
    events.record(db, "run.queued", f"{kind} run queued: {task.title}", actor="orchestrator",
                  project_id=task.project_id, data={"run_id": row.id, "task_id": task.id})
    return row


def list_runs(db: Session, status: str | None, project_id: str | None,
              task_id: str | None, limit: int, allowed: set[str] | None = None) -> list[dict]:
    query = select(Run).order_by(Run.created_at.desc()).limit(min(limit, 500))
    query = accounts.restrict(query, Run.project_id, allowed)
    if status:
        query = query.where(Run.status.in_(status.split(",")))
    if project_id:
        query = query.where(Run.project_id == project_id)
    if task_id:
        query = query.where(Run.task_id == task_id)
    return [run_json(r) for r in db.scalars(query)]


def logs(db: Session, run_id: str, after: int, limit: int) -> list[dict]:
    query = (select(RunLog).where(RunLog.run_id == run_id, RunLog.id > after)
             .order_by(RunLog.id).limit(min(limit, 2000)))
    return [{"id": r.id, "ts": r.ts.isoformat(), "kind": r.kind, "text": r.text} for r in db.scalars(query)]


def hello(db: Session, data: RunnerHello) -> dict:
    """Runner registration and heartbeat. Renews leases of runs it still holds."""
    row = db.get(Runner, data.runner_id)
    if row is None:
        row = Runner(id=data.runner_id)
        db.add(row)
        events.record(db, "runner.online", f"Runner {data.runner_id} online ({data.slots} slots)")
    row.hostname, row.slots, row.busy = data.hostname, data.slots, data.busy
    row.cline_version, row.last_seen = data.cline_version, utcnow()
    lease = utcnow() + timedelta(seconds=int(settings_store.get(db, "run_lease_seconds")))
    cancel: list[str] = []
    for run_id in data.active_runs:
        run = db.get(Run, run_id)
        if run is None or run.status not in ACTIVE or run.runner_id != data.runner_id:
            cancel.append(run_id)
        else:
            run.lease_until = lease
    db.commit()
    cancel += [r for r in killswitch.runs_to_stop(db, data.active_runs) if r not in cancel]
    return {"cancel": cancel, "kill_switch": killswitch.check() is not None}


def kill_poll(db: Session, data: RunnerPoll) -> dict:
    """Cheap poll the runner makes several times a second: which of its runs to stop now."""
    return {"stop": killswitch.runs_to_stop(db, data.active_runs), "kill_switch": killswitch.check() is not None}


def _claimable_query(snap: killswitch.Snapshot, limit: int) -> Select:
    """Queued runs outside every kill switch scope, oldest first, locked for this claim."""
    query = select(Run).where(Run.status == "queued")
    projects = [ident for ident, _ in snap.active("project")]
    agents_blocked = [ident for ident, _ in snap.active("agent")]
    if projects:
        query = query.where(Run.project_id.notin_(projects))
    if agents_blocked:
        query = query.where(or_(Run.agent_id.is_(None), Run.agent_id.notin_(agents_blocked)))
    return query.order_by(Run.created_at).limit(limit).with_for_update(skip_locked=True)


def claim(db: Session, data: RunnerClaim) -> list[dict]:
    """Hand queued runs to a runner. A kill switch refuses the spawn; an unready Valkey fails closed."""
    if not settings.legacy_host_runner_enabled:
        return []
    try:
        snap = killswitch.load_snapshot(db)
    except killswitch.CoordinationNotReady:
        return []
    if snap.block_for() is not None:
        return []
    lease = utcnow() + timedelta(seconds=int(settings_store.get(db, "run_lease_seconds")))
    claimed = list(db.scalars(_claimable_query(snap, data.max_runs)))
    timeout = int(settings_store.get(db, "run_timeout_seconds"))
    for run in claimed:
        run.status, run.runner_id, run.lease_until = "claimed", data.runner_id, lease
        task = db.get(Task, run.task_id)
        if task is not None:
            agents.touch(db, run.agent_id, "working", f"{run.kind}: {task.title[:80]}")
            if run.kind == "implement" and task.status == "claimed":
                tasks.set_status(db, task, "running", data.runner_id, "headless run started")
        events.record(db, "run.claimed", f"{run.kind} run started by runner",
                      actor=data.runner_id, project_id=run.project_id, data={"run_id": run.id})
    db.commit()
    return [{**run_json(r, include_prompt=True), "timeout_seconds": timeout} for r in claimed]


def _owned(db: Session, run_id: str, runner_id: str) -> Run:
    run = get(db, run_id)
    if run.runner_id != runner_id:
        raise ConflictError("run is held by another runner")
    return run


def append_logs(db: Session, run_id: str, data: RunLogIn) -> dict:
    run = _owned(db, run_id, data.runner_id)
    if run.status == "claimed":
        run.status, run.started_at = "running", utcnow()
    for line in data.lines[:200]:
        text = str(line.get("text", ""))[:MAX_LOG_CHARS]
        db.add(RunLog(run_id=run.id, kind=str(line.get("kind", "log"))[:40], text=text))
    agents.touch(db, run.agent_id)
    tail = [str(x.get("text", ""))[:300] for x in data.lines[-5:]]
    events.signal(db, "run.log", {"run_id": run.id, "task_id": run.task_id, "tail": tail})
    db.commit()
    return {"status": run.status}


def finish(db: Session, run_id: str, data: RunFinishIn) -> dict:
    from orchestrator import lifecycle

    run = _owned(db, run_id, data.runner_id)
    if run.status not in ACTIVE:
        return run_json(run)
    ok = data.finish_reason == "completed" and (data.exit_code in (0, None)) and not data.error
    run.status = "succeeded" if ok else "failed"
    run.finished_at, run.exit_code = utcnow(), data.exit_code
    run.finish_reason, run.result_text = data.finish_reason, data.result_text[:20000]
    run.usage, run.error, run.lease_until = data.usage, data.error[:4000], None
    events.record(db, f"run.{run.status}", f"{run.kind} run {run.status}: {data.result_text[:160]}",
                  actor=data.runner_id, project_id=run.project_id, data={"run_id": run.id})
    lifecycle.on_run_finished(db, run)
    db.commit()
    return run_json(run)


def cancel(db: Session, run_id: str, actor: str = "operator", requeue: bool = False) -> dict:
    """Cancel a run and settle its task: cancelled, or ready again when `requeue` (D-02)."""
    run = get(db, run_id)
    if run.status in ACTIVE:
        run.status, run.error, run.finished_at = "cancelled", f"cancelled by {actor}", utcnow()
        events.record(db, "run.cancelled", "Run cancelled", actor=actor, project_id=run.project_id)
        task = db.get(Task, run.task_id, with_for_update=True)
        if task is not None:
            claims.settle(db, task, requeue, actor)
        db.commit()
    return run_json(run)

