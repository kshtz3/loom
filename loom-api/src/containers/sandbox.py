"""Sandbox hardening that runs from the container watch (BR-CTR-001, requirements 7.2 to 7.7).

- OOM kills are recorded as a failed Attempt with the memory limit and the peak usage seen.
- The worktree volume has no kernel quota, so its size is measured against the profile disk limit and
  the container is stopped, and its Attempt failed, when the limit is exceeded.
- When an Attempt ends, its container is torn down. The log tail is stored in an event first, so the
  logs and the Evidence rows outlive the container.
"""
import os
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from containers import labels as lb
from containers import ledger as marks
from containers.manager import ContainerManager
from lib.timeutil import utcnow
from models.coordination import Attempt
from models.work import Task
from services import claims, events, tasks

ACTOR = "container-manager"
MIB = 1024 * 1024
MAX_SCAN_ENTRIES = 300_000
LOG_TAIL_LINES = 200
LOG_TAIL_CHARS = 8000
PEAK_TTL = 24 * 3600


def record_peak(manager: ContainerManager, view: dict, sample: dict) -> None:
    """Remember the highest memory usage seen, because Docker keeps no stats after an exit."""
    key = marks.peak_key(view["id"])
    seen = int(manager.ledger.get(key) or 0)
    best = max(seen, int(sample.get("memory_peak_bytes") or 0), int(sample.get("memory_bytes") or 0))
    if best > seen:
        manager.ledger.put(key, str(best), PEAK_TTL)


def oom_detail(manager: ContainerManager, view: dict) -> dict:
    limit = int((view["limits"].get("memory_mb") or 0) * MIB)
    peak = max(int(manager.ledger.get(marks.peak_key(view["id"])) or 0), limit)
    return {"limit_mb": round(limit / MIB), "peak_mb": round(peak / MIB)}


def fail_attempt(db: Session, task: Task | None, reason: str) -> bool:
    """End the open Attempt as failed (it counts), release the Claim and retry or fail the task."""
    if task is None or task.status not in claims.SETTLEABLE:
        return False
    task.result = reason[:20000]
    claims.release(db, task.id)
    claims.end_attempt(db, task, "failed", counted=True)
    task.assigned_agent_id, task.assigned_agent_name = None, ""
    if task.status == "claimed":
        tasks.set_status(db, task, "running", ACTOR, "stopped by the container manager")
    if task.attempts >= task.max_attempts:
        tasks.set_status(db, task, "failed", ACTOR, reason[:200])
        events.record(db, "attention.task_failed", f"Task failed after {task.attempts} attempts: {task.title}",
                      actor=ACTOR, project_id=task.project_id, data={"task_id": task.id, "reason": reason[:500]})
    else:
        tasks.set_status(db, task, "ready", ACTOR, f"retrying: {reason[:200]}")
    return True


def record_oom(db: Session, manager: ContainerManager, view: dict) -> bool:
    """An OOM kill fails the Attempt and records the limit and the peak. True when an Attempt was failed."""
    detail = oom_detail(manager, view)
    task = None if view["task_id"] == lb.POOL_TASK else db.get(Task, view["task_id"], with_for_update=True)
    reason = f"out of memory: limit {detail['limit_mb']} MB, peak {detail['peak_mb']} MB"
    failed = fail_attempt(db, task, reason)
    events.record(db, "container.oom", f"{view['name']} was killed: {reason}", actor=ACTOR,
                  project_id=view["project_id"],
                  data={"container_id": view["id"], "task_id": view["task_id"], "attempt_failed": failed, **detail})
    return failed


def tree_size(root: Path, limit: int) -> int:
    """Bytes under `root`, counting regular files only, stopping once `limit` is passed or the scan is too big."""
    total, seen, pending = 0, 0, [str(root)]
    while pending:
        try:
            with os.scandir(pending.pop()) as entries:
                for entry in entries:
                    seen += 1
                    if entry.is_dir(follow_symlinks=False):
                        pending.append(entry.path)
                    elif entry.is_file(follow_symlinks=False):
                        total += entry.stat(follow_symlinks=False).st_size
                    if total > limit or seen > MAX_SCAN_ENTRIES:
                        return total
        except OSError:
            continue
    return total


def check_disk(db: Session, manager: ContainerManager, view: dict) -> bool:
    """Stop a running container whose worktree is over the profile disk limit. True when it was stopped."""
    limit_mb, subpath = view["limits"].get("disk_mb"), view.get("subpath")
    if not limit_mb or not subpath or view["task_id"] == lb.POOL_TASK:
        return False
    used = tree_size(manager.root / subpath, limit_mb * MIB)
    if used <= limit_mb * MIB:
        return False
    manager.stop(view["project_id"], view["id"], timeout=5)
    reason = f"disk limit exceeded: limit {limit_mb} MB, worktree used at least {used // MIB} MB"
    task = db.get(Task, view["task_id"], with_for_update=True)
    failed = fail_attempt(db, task, reason)
    events.record(db, "container.disk_limit", f"{view['name']} stopped: {reason}", actor=ACTOR,
                  project_id=view["project_id"],
                  data={"container_id": view["id"], "task_id": view["task_id"], "attempt_failed": failed,
                        "limit_mb": limit_mb, "used_mb": used // MIB})
    return True


def _created(view: dict) -> datetime | None:
    text = str(view.get("created_at") or "")
    try:
        return datetime.fromisoformat(text.rstrip("Z")[:26]).replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def attempt_ended_after_creation(db: Session, view: dict) -> bool:
    """True when an Attempt of the container's task ended after the container was created."""
    created = _created(view)
    if created is None or view["task_id"] == lb.POOL_TASK:
        return False
    count = db.scalar(select(func.count()).select_from(Attempt).where(
        Attempt.task_id == view["task_id"], Attempt.ended_at.is_not(None), Attempt.ended_at >= created))
    return bool(count)


def tear_down(db: Session, manager: ContainerManager, view: dict) -> None:
    """Keep the log tail in an event, then destroy the container. The worktree and Evidence stay."""
    tail = manager.logs(view["project_id"], view["id"], tail=LOG_TAIL_LINES)[-LOG_TAIL_CHARS:]
    manager.destroy(view["project_id"], view["id"])
    events.record(db, "container.teardown", f"removed {view['name']} after its Attempt ended", actor=ACTOR,
                  project_id=view["project_id"],
                  data={"container_id": view["id"], "task_id": view["task_id"], "exit_code": view["exit_code"],
                        "oom_killed": view["oom_killed"], "log_tail": tail, "at": utcnow().isoformat()})
    db.commit()
