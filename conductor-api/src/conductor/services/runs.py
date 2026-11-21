"""Headless runs executed by the host runner (Cline CLI)."""
from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from conductor.lib.exceptions import ConflictError, NotFoundError
from conductor.lib.schemas import RunFinishIn, RunLogIn, RunnerClaim, RunnerHello
from conductor.lib.serialize import run_json
from conductor.lib.timeutil import new_id, utcnow
from conductor.models import Agent, Project, Run, RunLog, Runner, Task
from conductor.services import agents, events, settings_store, tasks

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
              task_id: str | None, limit: int) -> list[dict]:
    query = select(Run).order_by(Run.created_at.desc()).limit(min(limit, 500))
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
    return {"cancel": cancel, "emergency_stop": bool(settings_store.get(db, "emergency_stop"))}


def claim(db: Session, data: RunnerClaim) -> list[dict]:
    if settings_store.get(db, "emergency_stop"):
        return []
    lease = utcnow() + timedelta(seconds=int(settings_store.get(db, "run_lease_seconds")))
    query = (select(Run).where(Run.status == "queued").order_by(Run.created_at)
             .limit(data.max_runs).with_for_update(skip_locked=True))
    claimed = list(db.scalars(query))
    timeout = int(settings_store.get(db, "run_timeout_seconds"))
    for run in claimed:
        run.status, run.runner_id, run.lease_until = "claimed", data.runner_id, lease
        task = db.get(Task, run.task_id)
        if task is not None:
            agents.touch(db, run.agent_id, "working", f"{run.kind}: {task.title[:80]}")
            if run.kind == "implement" and task.status == "assigned":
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
    from conductor.orchestrator import lifecycle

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


def cancel(db: Session, run_id: str, actor: str = "operator") -> dict:
    run = get(db, run_id)
    if run.status in ACTIVE:
        run.status, run.error, run.finished_at = "cancelled", f"cancelled by {actor}", utcnow()
        events.record(db, "run.cancelled", "Run cancelled", actor=actor, project_id=run.project_id)
        db.commit()
    return run_json(run)

