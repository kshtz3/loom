"""Fills free capacity with ready, dependency-satisfied, non-overlapping tasks."""
import logging

from sqlalchemy import select
from sqlalchemy.orm import Session

from conductor.models import Agent, Project, ProjectAgent, Task
from conductor.orchestrator import capacity, prompts
from conductor.services import agents, events, messages, runs, scope, settings_store, tasks

logger = logging.getLogger(__name__)


def _candidates(db: Session, project: Project) -> list[Task]:
    query = (select(Task).where(Task.project_id == project.id, Task.status == "ready")
             .order_by(Task.priority, Task.created_at))
    return [t for t in db.scalars(query) if tasks.deps_done(db, t)]


def _team(db: Session, project: Project) -> list[Agent]:
    query = (select(Agent).join(ProjectAgent, ProjectAgent.agent_id == Agent.id)
             .where(ProjectAgent.project_id == project.id, Agent.accepting_work.is_(True)))
    return list(db.scalars(query))


def _free_slots(db: Session, agent: Agent) -> int:
    return max(0, agent.max_concurrency - agents.active_count(db, agent))


def _assign_ide(db: Session, project: Project, task: Task, agent: Agent) -> None:
    task.assigned_agent_id, task.assigned_agent_name = agent.id, agent.display_name
    task.attempts += 1
    tasks.set_status(db, task, "assigned", "orchestrator", f"assigned to {agent.display_name}")
    body = (f"Conductor assigned you task {task.id}.\nCall claim_task('{task.id}') to start, then "
            f"complete_task when done.\n\n{prompts.implement_prompt(project, task)}")
    messages.post(db, agent.id, body, kind="assignment", sender="orchestrator",
                  project_id=project.id, task_id=task.id)


def _start_headless(db: Session, project: Project, task: Task, agent: Agent) -> None:
    task.assigned_agent_id, task.assigned_agent_name = agent.id, agent.display_name
    task.attempts += 1
    runs.create(db, task, "implement", agent, prompts.implement_prompt(project, task))
    tasks.set_status(db, task, "assigned", "orchestrator", f"headless run queued on {agent.display_name}")


def _pick(db: Session, team: list[Agent], runtime: str) -> Agent | None:
    pool = [a for a in team if a.runtime == runtime and _free_slots(db, a) > 0]
    if runtime == "ide_panel":
        pool = [a for a in pool if capacity.ide_online(db, a)]
    return min(pool, key=lambda a: agents.active_count(db, a)) if pool else None


def dispatch_project(db: Session, project: Project, headless_free: int) -> tuple[int, int]:
    team = _team(db, project)
    chosen: list[list[str]] = []
    started = assigned = 0
    for task in _candidates(db, project):
        mine = scope.effective_touches(task.touches or [], task.component)
        if tasks.busy_conflict(db, task) is not None or any(scope.overlap(mine, c) for c in chosen):
            continue
        cli = _pick(db, team, "cline_cli") if headless_free - started > 0 else None
        if cli is not None:
            _start_headless(db, project, task, cli)
            started += 1
        else:
            ide = _pick(db, team, "ide_panel")
            if ide is None:
                break
            _assign_ide(db, project, task, ide)
            assigned += 1
        chosen.append(mine)
        db.flush()
    return started, assigned


def dispatch_all(db: Session) -> str:
    if settings_store.get(db, "emergency_stop"):
        return "emergency stop active: no dispatch"
    projects = db.scalars(select(Project).where(Project.status == "active", Project.autonomous.is_(True)))
    free = capacity.snapshot(db)["headless_free"]
    total_runs = total_ide = 0
    for project in projects:
        started, assigned = dispatch_project(db, project, free - total_runs)
        total_runs += started
        total_ide += assigned
    if total_runs or total_ide:
        events.record(db, "orchestrator.dispatch",
                      f"Dispatched {total_runs} headless runs and {total_ide} IDE assignments",
                      actor="orchestrator")
    db.commit()
    return f"runs={total_runs} ide={total_ide} free_before={free}"
