"""Full Task detail for the drawer: relations, evidence, gate results, Git links, screenshots and message trail."""
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from lib.timeutil import iso
from models.comms import AgentMessage, Message
from models.coordination import Attempt
from models.ide import Screenshot
from models.work import Mission, Task
from models.worktree import Worktree
from registry import service as registry
from services import runs
from services.serialize import task_json

GATE_PREFIX = "gate:"
TRAIL_LIMIT = 200


def _brief(row: Task) -> dict[str, Any]:
    return {"id": row.id, "title": row.title, "status": row.status}


def _relations(db: Session, task: Task) -> dict[str, Any]:
    deps = list(db.scalars(select(Task).where(Task.id.in_(task.depends_on or []), Task.project_id == task.project_id)))
    subs = db.scalars(select(Task).where(Task.parent_id == task.id, Task.project_id == task.project_id)
                      .order_by(Task.priority, Task.created_at))
    parent = db.get(Task, task.parent_id) if task.parent_id else None
    mission = db.get(Mission, task.mission_id) if task.mission_id else None
    return {
        "dependencies": [_brief(row) for row in deps],
        "subtasks": [_brief(row) for row in subs],
        "parent": _brief(parent) if parent is not None and parent.project_id == task.project_id else None,
        "mission": None if mission is None else {"id": mission.id, "goal": mission.goal, "status": mission.status},
    }


def _evidence_views(db: Session, task: Task) -> tuple[list[dict], list[dict]]:
    """Split evidence into acceptance evidence and quality gate results."""
    evidence, gates = [], []
    for row in registry.list_evidence(db, task.id):
        view = registry.evidence_json(row)
        if row.acceptance_criterion_id.startswith(GATE_PREFIX):
            gates.append({"stage": row.acceptance_criterion_id[len(GATE_PREFIX):],
                          "passed": row.evidence_type == "gate_pass", "summary": row.storage_ref,
                          "created_at": view["created_at"]})
        else:
            evidence.append(view)
    return evidence, gates


def _git_links(db: Session, task: Task) -> dict[str, Any]:
    tree = db.scalar(select(Worktree).where(Worktree.task_id == task.id))
    if tree is None:
        return {"branch": None, "head_commit": None, "base_commit": None, "worktree_status": None}
    return {"branch": tree.branch, "head_commit": tree.head_commit or None, "base_commit": tree.base_commit,
            "worktree_status": tree.status}


def _screenshots(db: Session, task: Task) -> list[dict[str, Any]]:
    rows = db.scalars(select(Screenshot).where(Screenshot.task_id == task.id, Screenshot.project_id == task.project_id)
                      .order_by(Screenshot.created_at))
    return [{"id": s.id, "source": s.source, "storage_ref": s.storage_ref, "created_at": iso(s.created_at)}
            for s in rows]


def _trail(db: Session, task: Task) -> list[dict[str, Any]]:
    plain = db.scalars(select(Message).where(Message.task_id == task.id).limit(TRAIL_LIMIT))
    typed = db.scalars(select(AgentMessage).where(AgentMessage.task_id == task.id,
                                                  AgentMessage.project_id == task.project_id).limit(TRAIL_LIMIT))
    trail = [{"at": iso(m.created_at), "from": m.sender, "to": m.recipient, "kind": m.kind, "body": m.body}
             for m in plain]
    trail += [{"at": iso(m.created_at), "from": m.sender_agent_id, "to": m.recipient_agent_id,
               "kind": m.message_type, "body": m.payload} for m in typed]
    return sorted(trail, key=lambda item: item["at"] or "")[:TRAIL_LIMIT]


def _attempts(db: Session, task: Task) -> list[dict[str, Any]]:
    rows = db.scalars(select(Attempt).where(Attempt.task_id == task.id).order_by(Attempt.started_at))
    return [{"id": a.id, "agent_id": a.agent_id, "started_at": iso(a.started_at), "ended_at": iso(a.ended_at),
             "outcome": a.outcome, "retry_counted": a.retry_counted} for a in rows]


def detail(db: Session, task: Task) -> dict[str, Any]:
    """Task fields plus everything the detail drawer shows. Every related row belongs to the task's project."""
    evidence, gates = _evidence_views(db, task)
    return {**task_json(task), "runs": runs.list_runs(db, None, None, task.id, 50), **_relations(db, task),
            "evidence": evidence, "gates": gates, "missing_criteria": registry.missing_criteria(db, task),
            "git": _git_links(db, task), "screenshots": _screenshots(db, task), "messages": _trail(db, task),
            "attempts_log": _attempts(db, task)}
