"""Database wiring for the file-scope graph: dispatch gating and agent-visible conflict messages."""
import logging
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from models.comms import Message
from models.work import Task
from services import messages
from services.scope_graph import ScopeGraph, ScopeGraphError, TaskScope, build, conflict_messages

logger = logging.getLogger(__name__)

SATISFIED = ("done", "cancelled")
SETTLED = ("done", "cancelled", "failed")
CONFLICT_KIND = "scope_conflict"
CONFLICT_RECIPIENT = "all"


@dataclass
class ScopePlan:
    """The serialized dependency graph of one project and the current status of its tasks."""

    graph: ScopeGraph
    statuses: dict[str, str]

    def waiting_on(self, task_id: str) -> list[str]:
        """Scope-edge predecessors that are not finished yet."""
        return [d for d in self.graph.dependencies.get(task_id, []) if self.statuses.get(d) not in SATISFIED]


def plan(db: Session, project_id: str) -> ScopePlan | None:
    """Build the graph for a project, or None when the declared tasks form a cycle (logged)."""
    rows = list(db.scalars(select(Task).where(Task.project_id == project_id)))
    known = {r.id for r in rows}
    scopes = [TaskScope(r.id, r.parent_id if r.parent_id in known else None, tuple(r.touches or ()),
                        r.component or "", r.priority, tuple(d for d in (r.depends_on or []) if d in known))
              for r in rows]
    try:
        graph = build(scopes)
    except ScopeGraphError as err:
        logger.warning("scope graph rejected for project %s: %s", project_id, err)
        return None
    return ScopePlan(graph, {r.id: r.status for r in rows})


def announce(db: Session, current: ScopePlan, project_id: str) -> int:
    """Post each live conflict once as a message agents receive. Returns the number posted."""
    posted = 0
    for conflict, text in zip(current.graph.conflicts, conflict_messages(current.graph)):
        if current.statuses.get(conflict.first) in SETTLED or current.statuses.get(conflict.second) in SETTLED:
            continue
        known = db.scalar(select(Message.id).where(Message.kind == CONFLICT_KIND, Message.task_id == conflict.second,
                                                   Message.body == text).limit(1))
        if known is None:
            messages.post(db, CONFLICT_RECIPIENT, text, kind=CONFLICT_KIND, sender="orchestrator",
                          project_id=project_id, task_id=conflict.second)
            posted += 1
    return posted
