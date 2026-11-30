"""Durable workflow checkpoints (BR-WF-001).

Every function writes into the caller's transaction and never commits, so a checkpoint is stored
atomically with the state change it describes. A step with a step key is recorded once: replaying a
completed step returns its stored result and runs nothing. A cancelled marker is a checkpoint too,
and late writers check it under the workflow's row lock so cancel always wins.
"""
from collections.abc import Callable
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from models.coordination import WorkflowCheckpoint

TASK, MISSION = "task", "mission"
CANCELLED, PAUSED, RESUMED, ABORTED = "cancelled", "paused", "resumed", "aborted"
FINISHED_PHASES = frozenset({CANCELLED, "completed", "completed_with_failures", "failed", "done"})
GRANTED = "granted"
MAX_KEY = 120
MAX_STEP = 160


def _row(workflow_type: str, key: str, phase: str, state: dict[str, Any] | None,
         step: str | None) -> WorkflowCheckpoint:
    return WorkflowCheckpoint(workflow_type=workflow_type[:60], workflow_key=key[:MAX_KEY], phase=phase[:60],
                              step_key=step[:MAX_STEP] if step else None, state_json=state or {})


def record(db: Session, workflow_type: str, key: str, phase: str,
           state: dict[str, Any] | None = None) -> WorkflowCheckpoint:
    """Append a checkpoint for a phase edge or Task state change. The caller commits."""
    row = _row(workflow_type, key, phase, state, None)
    db.add(row)
    db.flush()
    return row


def get_step(db: Session, workflow_type: str, key: str, step: str) -> WorkflowCheckpoint | None:
    return db.scalar(select(WorkflowCheckpoint).where(
        WorkflowCheckpoint.workflow_type == workflow_type, WorkflowCheckpoint.workflow_key == key[:MAX_KEY],
        WorkflowCheckpoint.step_key == step[:MAX_STEP]))


def once(db: Session, workflow_type: str, key: str, phase: str, step: str,
         state: dict[str, Any] | None = None) -> tuple[WorkflowCheckpoint, bool]:
    """Record the step if it is new. Returns the checkpoint and whether this call created it."""
    existing = get_step(db, workflow_type, key, step)
    if existing is not None:
        return existing, False
    row = _row(workflow_type, key, phase, state, step)
    try:
        with db.begin_nested():
            db.add(row)
            db.flush()
    except IntegrityError:
        found = get_step(db, workflow_type, key, step)
        if found is None:
            raise
        return found, False
    return row, True


def run_step(db: Session, workflow_type: str, key: str, step: str, action: Callable[[], Any],
             phase: str | None = None) -> Any:
    """Run `action` once per workflow step and store its JSON result in the same transaction.

    A replay returns the stored result without calling `action`, so no side effect repeats. If a
    concurrent worker stores the step first, this call's own side effects are rolled back."""
    existing = get_step(db, workflow_type, key, step)
    if existing is not None:
        return (existing.state_json or {}).get("result")
    result: Any = None
    try:
        with db.begin_nested():
            result = action()
            db.add(_row(workflow_type, key, phase or step, {"result": result}, step))
            db.flush()
    except IntegrityError:
        found = get_step(db, workflow_type, key, step)
        if found is None:
            raise
        return (found.state_json or {}).get("result")
    return result


def latest(db: Session, workflow_type: str, key: str) -> WorkflowCheckpoint | None:
    return db.scalar(select(WorkflowCheckpoint).where(
        WorkflowCheckpoint.workflow_type == workflow_type, WorkflowCheckpoint.workflow_key == key[:MAX_KEY])
        .order_by(WorkflowCheckpoint.id.desc()).limit(1))


def completed_steps(db: Session, workflow_type: str, key: str) -> set[str]:
    rows = db.scalars(select(WorkflowCheckpoint.step_key).where(
        WorkflowCheckpoint.workflow_type == workflow_type, WorkflowCheckpoint.workflow_key == key[:MAX_KEY],
        WorkflowCheckpoint.step_key.is_not(None)))
    return set(rows)


def resume_point(db: Session, workflow_type: str, key: str) -> dict[str, Any]:
    """Where a restarted worker continues: the last phase and the steps that must not repeat."""
    last = latest(db, workflow_type, key)
    return {"phase": last.phase if last else None, "state": dict(last.state_json or {}) if last else {},
            "steps": completed_steps(db, workflow_type, key), "finished": bool(last and last.phase in FINISHED_PHASES)}


def is_cancelled(db: Session, workflow_type: str, key: str) -> bool:
    return get_step(db, workflow_type, key, CANCELLED) is not None


def cancel(db: Session, workflow_type: str, key: str, actor: str) -> bool:
    """Store the cancelled marker. True when this call set it, False when it was already set."""
    return once(db, workflow_type, key, CANCELLED, CANCELLED, {"actor": actor})[1]


def accepts_late_write(db: Session, workflow_type: str, key: str) -> bool:
    """False once the workflow is cancelled: planner and runner results arriving later are discarded."""
    return not is_cancelled(db, workflow_type, key)


def pause(db: Session, workflow_type: str, key: str, approval_id: str) -> bool:
    """Persist an approval pause. True when new."""
    return once(db, workflow_type, key, PAUSED, f"{PAUSED}:{approval_id}", {"approval_id": approval_id})[1]


def paused_on(db: Session, workflow_type: str, key: str) -> list[str]:
    """Approval ids the workflow is paused on and has not yet settled."""
    steps = completed_steps(db, workflow_type, key)
    waiting = [s.partition(":")[2] for s in steps if s.startswith(f"{PAUSED}:")]
    return sorted(a for a in waiting if f"{RESUMED}:{a}" not in steps and f"{ABORTED}:{a}" not in steps)


def settle_pause(db: Session, workflow_type: str, key: str, approval_id: str, outcome: str) -> str:
    """Resume after a granted Approval, abort after a denial or expiry. Replays return the first result."""
    resumed = outcome == GRANTED
    phase = RESUMED if resumed else ABORTED
    row, _ = once(db, workflow_type, key, phase, f"{phase}:{approval_id}",
                  {"approval_id": approval_id, "outcome": outcome})
    return row.phase
