"""Evidence-gated Task transitions. The only code that changes `tasks.status`.

The API, MCP tools, orchestrator and scheduler all call `transition()`. The `verifying` to `done`
guard lives here once, so no code path can close a Task without evidence for every acceptance criterion.
"""
import hashlib

from sqlalchemy import select
from sqlalchemy.orm import Session

from lib.exceptions import ConflictError, ValidationFailed
from lib.timeutil import iso, new_id
from models.coordination import Evidence
from models.work import Task
from registry import transitions
from services import events
from workflow import checkpoints


class IllegalTransition(ConflictError):
    """The design's state machine does not allow the requested move."""

    code = "illegal_transition"

    def __init__(self, current: str, target: str) -> None:
        allowed = ", ".join(transitions.allowed_targets(current)) or "none"
        super().__init__(f"task cannot move from {current} to {target}; allowed: {allowed}", field="status")
        self.current, self.target = current, target


class MissingEvidence(ConflictError):
    """A move to done was refused because acceptance criteria have no linked Evidence."""

    code = "missing_evidence"

    def __init__(self, missing: list[str]) -> None:
        super().__init__(f"acceptance criteria without evidence: {', '.join(missing)}", field="evidence")
        self.missing = missing


def criterion_ids(task: Task) -> list[str]:
    """Stable ids for the task's acceptance criteria: ac-1, ac-2, ... in list order."""
    return [f"ac-{i}" for i, _ in enumerate(task.acceptance or [], 1)]


def evidenced_criteria(db: Session, task_id: str) -> set[str]:
    return set(db.scalars(select(Evidence.acceptance_criterion_id).where(Evidence.task_id == task_id)))


def missing_criteria(db: Session, task: Task) -> list[str]:
    done = evidenced_criteria(db, task.id)
    return [c for c in criterion_ids(task) if c not in done]


def checksum(content: str) -> str:
    return "sha256:" + hashlib.sha256((content or "").encode("utf-8")).hexdigest()


def attach_evidence(db: Session, task: Task, criterion_id: str, evidence_type: str, content: str,
                    creator: str, storage_ref: str = "", attempt_id: str | None = None) -> Evidence:
    """Store one Evidence row (checksum, creator, timestamp) linked to the task and criterion."""
    if criterion_id not in criterion_ids(task):
        raise ValidationFailed(f"unknown acceptance criterion {criterion_id}", field="acceptance_criterion_id")
    row = Evidence(id=new_id("ev"), task_id=task.id, attempt_id=attempt_id, acceptance_criterion_id=criterion_id,
                   checksum=checksum(content), evidence_type=evidence_type[:40], storage_ref=storage_ref[:500],
                   creator=creator[:120])
    db.add(row)
    db.flush()
    events.record(db, "task.evidence_added", f"{task.title}: evidence for {criterion_id}", actor=creator,
                  project_id=task.project_id,
                  data={"task_id": task.id, "evidence_id": row.id, "acceptance_criterion_id": criterion_id})
    return row


def list_evidence(db: Session, task_id: str) -> list[Evidence]:
    """Evidence rows of one task, oldest first."""
    return list(db.scalars(select(Evidence).where(Evidence.task_id == task_id)
                           .order_by(Evidence.created_at, Evidence.id)))


def evidence_json(row: Evidence) -> dict:
    return {"id": row.id, "task_id": row.task_id, "attempt_id": row.attempt_id,
            "acceptance_criterion_id": row.acceptance_criterion_id, "checksum": row.checksum,
            "evidence_type": row.evidence_type, "storage_ref": row.storage_ref, "creator": row.creator,
            "created_at": iso(row.created_at)}


def attach_for_all(db: Session, task: Task, evidence_type: str, content: str, creator: str) -> int:
    """Evidence for every criterion that has none yet. Returns the number of rows added."""
    todo = missing_criteria(db, task)
    for criterion in todo:
        attach_evidence(db, task, criterion, evidence_type, content, creator)
    return len(todo)


def transition(db: Session, task: Task, target: str, actor: str, note: str = "") -> Task:
    """Move `task` to `target`, or raise IllegalTransition or MissingEvidence without changing it."""
    current = task.status
    if not transitions.is_legal(current, target):
        raise IllegalTransition(current, target)
    if target == "done":
        missing = missing_criteria(db, task)
        if missing:
            raise MissingEvidence(missing)
    task.status = target
    checkpoints.record(db, checkpoints.TASK, task.id, target, {"from": current, "actor": actor[:120]})
    summary = f"{task.title}: {current} -> {target}" + (f" ({note[:120]})" if note else "")
    events.record(db, "task.transitioned", summary, actor=actor, project_id=task.project_id,
                  data={"task_id": task.id, "from": current, "to": target, "note": note[:120]})
    return task
