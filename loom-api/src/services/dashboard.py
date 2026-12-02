"""Aggregated Command Center payload: runs, agents, approvals, failures, health, usage, commits and screenshots."""
from datetime import timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from containers import service as container_service
from lib.exceptions import LoomError
from lib.timeutil import iso, utcnow
from metering import cost
from models.agent import Agent
from models.coordination import Approval
from models.ide import Screenshot
from models.project import Project
from models.run import Run
from models.usage import UsageLedger
from models.work import Task
from models.worktree import Worktree
from rbac import accounts
from workspace import git_service

ACTIVE_RUN = ("queued", "claimed", "running")
WINDOW = timedelta(hours=24)
LIST_LIMIT = 10
COMMIT_PROJECT_LIMIT = 20
COMMITS_PER_PROJECT = 3
RECENT_COMMIT_LIMIT = 15


def _visible_projects(db: Session, allowed: set[str] | None) -> list[Project]:
    query = select(Project).where(Project.archived_at.is_(None), Project.deleted_at.is_(None))
    query = accounts.restrict(query, Project.id, allowed).order_by(Project.updated_at.desc())
    return list(db.scalars(query))


def _active_runs(db: Session, allowed: set[str] | None) -> dict[str, Any]:
    query = select(Run).where(Run.status.in_(ACTIVE_RUN))
    query = accounts.restrict(query, Run.project_id, allowed)
    rows = list(db.scalars(query.order_by(Run.created_at.desc()).limit(LIST_LIMIT)))
    total = db.scalar(accounts.restrict(
        select(func.count()).select_from(Run).where(Run.status.in_(ACTIVE_RUN)), Run.project_id, allowed))
    items = [{"id": r.id, "task_id": r.task_id, "project_id": r.project_id, "agent_id": r.agent_id,
              "status": r.status, "started_at": iso(r.started_at)} for r in rows]
    return {"count": int(total or 0), "items": items}


def _failed_runs(db: Session, allowed: set[str] | None, since: Any) -> dict[str, Any]:
    base = select(Run).where(Run.status == "failed", Run.created_at >= since)
    base = accounts.restrict(base, Run.project_id, allowed)
    rows = list(db.scalars(base.order_by(Run.created_at.desc()).limit(LIST_LIMIT)))
    total = db.scalar(accounts.restrict(
        select(func.count()).select_from(Run).where(Run.status == "failed", Run.created_at >= since),
        Run.project_id, allowed))
    items = [{"id": r.id, "task_id": r.task_id, "project_id": r.project_id, "error": (r.error or "")[:200],
              "finished_at": iso(r.finished_at)} for r in rows]
    return {"count": int(total or 0), "items": items}


def _agent_map(db: Session, allowed: set[str] | None) -> list[dict[str, Any]]:
    owner = func.coalesce(Agent.project_id, Agent.home_project_id)
    agents = list(db.scalars(accounts.restrict(select(Agent), owner, allowed).order_by(Agent.display_name)))
    trees = db.scalars(select(Worktree).where(Worktree.status == "active").order_by(Worktree.created_at))
    by_agent = {w.agent_id: w for w in trees if w.agent_id}
    result = []
    for agent in agents:
        tree = by_agent.get(agent.id)
        result.append({"agent_id": agent.id, "name": agent.display_name, "role_id": agent.role_id,
                       "project_id": agent.project_id or agent.home_project_id, "state": agent.state,
                       "worktree": None if tree is None else {"task_id": tree.task_id, "branch": tree.branch}})
    return result


def _pending_approvals(db: Session, allowed: set[str] | None) -> int:
    query = select(func.count()).select_from(Approval).where(Approval.decision.is_(None))
    return int(db.scalar(accounts.restrict(query, Approval.project_id, allowed)) or 0)


def _usage(db: Session, allowed: set[str] | None, since: Any) -> dict[str, Any]:
    query = select(func.count(UsageLedger.id), func.coalesce(func.sum(UsageLedger.input_tokens), 0),
                   func.coalesce(func.sum(UsageLedger.output_tokens), 0),
                   func.coalesce(func.sum(UsageLedger.cost_microcents), 0)).where(UsageLedger.created_at >= since)
    calls, tokens_in, tokens_out, micro = db.execute(accounts.restrict(query, UsageLedger.project_id, allowed)).one()
    return {"since": iso(since), "calls": int(calls), "input_tokens": int(tokens_in),
            "output_tokens": int(tokens_out), "cost_cents": cost.to_cents(int(micro))}


def _container_health(db: Session, projects: list[Project]) -> dict[str, Any]:
    counts: dict[str, int] = {}
    unavailable = 0
    for project in projects[:COMMIT_PROJECT_LIMIT]:
        try:
            rows = container_service.plain_manager(db, project.id).list_project(project.id)
        except (LoomError, OSError):
            unavailable += 1
            continue
        for row in rows:
            counts[row["status"]] = counts.get(row["status"], 0) + 1
    return {"by_status": counts, "unreachable_projects": unavailable}


def _recent_commits(db: Session, projects: list[Project]) -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = []
    for project in projects[:COMMIT_PROJECT_LIMIT]:
        try:
            rows = git_service.commits(db, project.id, None, COMMITS_PER_PROJECT)
        except (LoomError, OSError):
            continue
        found.extend({**row, "project_id": project.id} for row in rows)
    found.sort(key=lambda row: row["timestamp"], reverse=True)
    return found[:RECENT_COMMIT_LIMIT]


def _recent_screenshots(db: Session, allowed: set[str] | None) -> list[dict[str, Any]]:
    query = accounts.restrict(select(Screenshot), Screenshot.project_id, allowed)
    try:
        rows = db.scalars(query.order_by(Screenshot.created_at.desc()).limit(LIST_LIMIT))
        return [{"id": s.id, "project_id": s.project_id, "task_id": s.task_id, "source": s.source,
                 "created_at": iso(s.created_at)} for s in rows]
    except SQLAlchemyError:
        db.rollback()
        return []


def _brief(db: Session, allowed: set[str] | None, since: Any, pending: int) -> dict[str, int]:
    closed = select(func.count()).select_from(Task).where(Task.status == "done", Task.updated_at >= since)
    stalled = select(func.count()).select_from(Agent).where(Agent.state == "stalled")
    owner = func.coalesce(Agent.project_id, Agent.home_project_id)
    return {"closed": int(db.scalar(accounts.restrict(closed, Task.project_id, allowed)) or 0),
            "stalled_agents": int(db.scalar(accounts.restrict(stalled, owner, allowed)) or 0),
            "pending_approvals": pending}


def summary(db: Session, allowed: set[str] | None) -> dict[str, Any]:
    """One payload for the Command Center, limited to the projects in `allowed` (None means all)."""
    since = utcnow() - WINDOW
    projects = _visible_projects(db, allowed)
    pending = _pending_approvals(db, allowed)
    return {
        "generated_at": iso(utcnow()),
        "projects": {"count": len(projects)},
        "active_runs": _active_runs(db, allowed),
        "agent_map": _agent_map(db, allowed),
        "pending_approvals": pending,
        "failed_executions": _failed_runs(db, allowed, since),
        "container_health": _container_health(db, projects),
        "usage": _usage(db, allowed, since),
        "recent_commits": _recent_commits(db, projects),
        "recent_screenshots": _recent_screenshots(db, allowed),
        "daily_brief": _brief(db, allowed, since, pending),
    }
