"""Fills free capacity with ready, dependency-satisfied, non-overlapping tasks.

Work goes to a loom-agent Sandbox first (worktree, container, Attempt: `orchestrator.sandbox_dispatch`), then to
the legacy host runner when `legacy_host_runner_enabled` is set, then to an IDE agent. Nothing is dispatched
while a kill switch covers the platform or the project, while the coordination store is rebuilding, or when
the project budget is spent. Tasks that find no free slot stay `ready`, which is the queue.
"""
import logging

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from config import settings
from credentials import resolve as credential_resolve
from killswitch import state as killswitch
from lib.timeutil import utcnow
from loom_common.metrics import shared_metrics
from models.agent import Agent

from models.project import Project, ProjectAgent
from models.run import Run

from models.work import Task
from orchestrator import capacity, prompts, sandbox_dispatch, task_guard
from services import agents, claims, events, messages, runs, scope, scope_plan, tasks

logger = logging.getLogger(__name__)


def _candidates(db: Session, project: Project) -> list[Task]:
    now = utcnow()
    query = (select(Task).where(Task.project_id == project.id, Task.status == "ready",
                                or_(Task.not_before.is_(None), Task.not_before <= now))
             .order_by(Task.priority, Task.created_at))
    return [t for t in db.scalars(query) if tasks.deps_done(db, t)]


def _team(db: Session, project: Project, switches: killswitch.Snapshot | None = None) -> list[Agent]:
    """Agents that accept work in the project, are not retired, and are not covered by a kill switch."""
    query = (select(Agent).join(ProjectAgent, ProjectAgent.agent_id == Agent.id)
             .where(ProjectAgent.project_id == project.id,
                    Agent.accepting_work.is_(True),
                    Agent.retired_at.is_(None)))
    team = list(db.scalars(query))
    if switches is None:
        return team
    return [a for a in team if switches.block_for(project.id, a.id) is None]


def _free_slots(db: Session, agent: Agent) -> int:
    return max(0, agent.max_concurrency - agents.active_count(db, agent))


def _assign_ide(db: Session, project: Project, task: Task, agent: Agent) -> None:
    task.assigned_agent_id, task.assigned_agent_name = agent.id, agent.display_name
    claims.begin_attempt(db, task, agent.id)
    tasks.set_status(db, task, "claimed", "orchestrator", f"assigned to {agent.display_name}")
    body = (f"Loom assigned you task {task.id}.\nCall claim_task('{task.id}') to start, then "
            f"complete_task when done.\n\n{prompts.implement_prompt(project, task)}")
    messages.post(db, agent.id, body, kind="assignment", sender="orchestrator",
                  project_id=project.id, task_id=task.id)


def _start_headless(db: Session, project: Project, task: Task, agent: Agent) -> None:
    task.assigned_agent_id, task.assigned_agent_name = agent.id, agent.display_name
    claims.begin_attempt(db, task, agent.id)
    runs.create(db, task, "implement", agent, prompts.implement_prompt(project, task))
    tasks.set_status(db, task, "claimed", "orchestrator", f"headless run queued on {agent.display_name}")


def _pick(
    db: Session,
    team: list[Agent],
    runtime: str,
    *,
    project_id: str | None = None,
    task_id: str | None = None,
) -> Agent | None:
    pool = [a for a in team if a.runtime == runtime and _free_slots(db, a) > 0]
    if runtime == "ide_panel":
        pool = [a for a in pool if capacity.ide_online(db, a)]
    if project_id is not None:
        pool = [
            a for a in pool
            if credential_resolve.ensure_agent_pool_headroom(db, project_id, a, task_id=task_id) is not None
        ]
    return min(pool, key=lambda a: agents.active_count(db, a)) if pool else None


def _busy_running_count(db: Session, agent: Agent) -> int:
    """Count actively running or claimed runs for `agent`, ignoring queued review runs awaiting dispatch."""
    return int(
        db.scalar(
            select(func.count())
            .select_from(Run)
            .where(Run.agent_id == agent.id, Run.status.in_(("claimed", "running")))
        )
        or 0
    )


def _dispatch_queued_reviews(
    db: Session,
    project: Project,
    team: list[Agent],
    room: int,
) -> int:
    """Launch queued sandbox review runs for tasks waiting in `in_review`."""
    if room <= 0:
        return 0
    by_id = {agent.id: agent for agent in team if agent.runtime == agents.SANDBOX_RUNTIME}
    queued_reviews = list(
        db.scalars(
            select(Run)
            .where(Run.project_id == project.id, Run.kind == "review", Run.status == "queued")
            .order_by(Run.created_at)
        )
    )
    started = 0
    for run in queued_reviews:
        if started >= room:
            break
        reviewer = by_id.get(run.agent_id or "")
        if reviewer is None or _busy_running_count(db, reviewer) >= reviewer.max_concurrency:
            continue
        task = db.get(Task, run.task_id)
        if task is None or task.status != "in_review":
            continue
        if sandbox_dispatch.start_review(db, project, task, run, reviewer):
            started += 1
        db.flush()
    return started


def dispatch_project(db: Session, project: Project, headless_free: int,
                     switches: killswitch.Snapshot | None = None,
                     sandbox_free: int = 0) -> tuple[int, int, int]:
    """Returns (headless runs started, IDE assignments, sandbox attempts started)."""
    team = _team(db, project, switches)
    chosen: list[list[str]] = []
    started = assigned = 0
    room = sandbox_dispatch.allowance(db, project, max(0, sandbox_free))
    boxed = _dispatch_queued_reviews(db, project, team, room)
    graph = scope_plan.plan(db, project.id)
    if graph is not None:
        scope_plan.announce(db, graph, project.id)
    for task in _candidates(db, project):
        mine = scope.effective_touches(task.touches or [], task.component)
        if graph is not None and graph.waiting_on(task.id):
            continue
        if tasks.busy_conflict(db, task) is not None or any(scope.overlap(mine, c) for c in chosen):
            continue
        boxer = _pick(db, team, agents.SANDBOX_RUNTIME, project_id=project.id, task_id=task.id) if boxed < room else None
        if boxer is not None:
            complexity = task_guard.assess_task_complexity(task.title, task.description, task.acceptance or [])
            if complexity["recommend_decompose"]:
                shared_metrics.inc("loom_oversized_tasks_dispatched_total")
                logger.warning(
                    "dispatching oversized task %s without decomposition: %s",
                    task.id,
                    "; ".join(complexity["reasons"]),
                )
            if sandbox_dispatch.start(db, project, task, boxer):
                boxed += 1
                chosen.append(mine)
            db.flush()
            continue
        legacy = settings.legacy_host_runner_enabled and headless_free - started > 0
        cli = _pick(db, team, "cline_cli", project_id=project.id, task_id=task.id) if legacy else None
        if cli is not None:
            _start_headless(db, project, task, cli)
            started += 1
        else:
            ide = _pick(db, team, "ide_panel", project_id=project.id, task_id=task.id)
            if ide is None:
                continue
            _assign_ide(db, project, task, ide)
            assigned += 1
        chosen.append(mine)
        db.flush()
    return started, assigned, boxed


def dispatch_all(db: Session) -> str:
    try:
        switches = killswitch.load_snapshot(db)
    except killswitch.CoordinationNotReady as err:
        return f"dispatch refused: {err.message}"
    platform = switches.block_for()
    if platform is not None:
        return f"kill switch {platform.mode} active: no dispatch"
    projects = db.scalars(select(Project).where(Project.status == "active", Project.autonomous.is_(True)))
    free = capacity.snapshot(db)["headless_free"]
    boxes = capacity.sandbox_free(db)
    total_runs = total_ide = total_boxed = 0
    for project in projects:
        if switches.block_for(project.id) is not None:
            continue
        started, assigned, boxed = dispatch_project(db, project, free - total_runs, switches, boxes - total_boxed)
        total_runs += started
        total_ide += assigned
        total_boxed += boxed
    if total_runs or total_ide or total_boxed:
        events.record(db, "orchestrator.dispatch",
                      f"Dispatched {total_runs} headless runs, {total_ide} IDE assignments and "
                      f"{total_boxed} sandbox attempts", actor="orchestrator", stream="topology_flow")
        events.emit(db, "topology_flow", {
            "source": "orchestrator:aide",
            "target": "specialists",
            "headless": total_runs,
            "ide": total_ide,
            "sandbox": total_boxed,
        }, event_type="topology_flow.dispatch")
    db.commit()
    return f"runs={total_runs} ide={total_ide} sandbox={total_boxed} free_before={free} sandbox_free={boxes}"
