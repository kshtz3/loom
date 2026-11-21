"""Deterministic task lifecycle after implementation and review."""
import re

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from conductor.models import Agent, Project, ProjectAgent, Run, Task
from conductor.orchestrator import prompts
from conductor.services import events, runs, settings_store, tasks

VERDICT = re.compile(r"VERDICT:\s*(APPROVE|CHANGES)\b:?[ \t]*(.*)", re.IGNORECASE)
MAX_REVIEW_FAILURES = 2


def _reviewer(db: Session, task: Task) -> Agent | None:
    """A headless worker authorized for the project, preferring one other than the implementer."""
    query = (select(Agent).join(ProjectAgent, ProjectAgent.agent_id == Agent.id)
             .where(ProjectAgent.project_id == task.project_id, Agent.runtime == "cline_cli",
                    Agent.accepting_work.is_(True)).order_by(Agent.id))
    pool = list(db.scalars(query))
    others = [a for a in pool if a.id != task.assigned_agent_id]
    return (others or pool or [None])[0]


def _queue_review(db: Session, task: Task) -> bool:
    reviewer = _reviewer(db, task)
    project = db.get(Project, task.project_id)
    if reviewer is None or project is None:
        return False
    runs.create(db, task, "review", reviewer, prompts.review_prompt(project, task))
    return True


def failed_attempt(db: Session, task: Task, reason: str, actor: str) -> None:
    task.assigned_agent_id = None
    if task.attempts >= task.max_attempts:
        tasks.set_status(db, task, "failed", actor, reason)
        events.record(db, "attention.task_failed", f"Task failed after {task.attempts} attempts: {task.title}",
                      actor=actor, project_id=task.project_id, data={"task_id": task.id, "reason": reason[:500]})
    else:
        tasks.set_status(db, task, "ready", actor, f"retrying: {reason}")


def after_implementation(db: Session, task: Task, result: str, success: bool, actor: str) -> None:
    task.result = (result or "")[:20000]
    if not success:
        failed_attempt(db, task, task.result[:300] or "implementation failed", actor)
        return
    if settings_store.get(db, "review_enabled") and _queue_review(db, task):
        tasks.set_status(db, task, "review", actor, "independent review queued")
        return
    task.review_verdict = "not reviewed"
    tasks.set_status(db, task, "done", actor, "completed without review (no reviewer available)")


def _review_failures(db: Session, task: Task) -> int:
    return int(db.scalar(select(func.count()).select_from(Run).where(
        Run.task_id == task.id, Run.kind == "review", Run.status.in_(("failed", "expired")))) or 0)


def parse_verdict(text: str) -> tuple[str, str]:
    """The upper-cased verdict and stripped notes of the last VERDICT line, or ("", "")."""
    matches = VERDICT.findall(text or "")
    if not matches:
        return "", ""
    verdict, notes = matches[-1]
    return verdict.upper(), notes.strip()


def apply_review(db: Session, task: Task, run: Run) -> None:
    actor = run.agent_id or "reviewer"
    if run.status != "succeeded":
        if _review_failures(db, task) < MAX_REVIEW_FAILURES and _queue_review(db, task):
            events.record(db, "task.review_retry", f"Review run failed, retrying: {task.title}",
                          actor=actor, project_id=task.project_id)
            return
        tasks.set_status(db, task, "blocked", actor, "review could not be completed")
        events.record(db, "attention.review_blocked", f"Review blocked: {task.title}", actor=actor,
                      project_id=task.project_id, data={"task_id": task.id})
        return
    verdict, notes = parse_verdict(run.result_text or "")
    if verdict == "APPROVE":
        task.review_verdict, task.review_notes = "approved", notes
        tasks.set_status(db, task, "done", actor, "review approved")
        return
    task.review_verdict = "changes"
    task.review_notes = notes or "Reviewer gave no explicit verdict. Re-check the acceptance criteria."
    failed_attempt(db, task, f"review requested changes: {task.review_notes[:200]}", actor)


def on_run_finished(db: Session, run: Run) -> None:
    task = db.get(Task, run.task_id)
    if task is None or task.status in tasks.TERMINAL:
        return
    if run.kind == "implement":
        after_implementation(db, task, run.result_text or run.error, run.status == "succeeded",
                             actor=run.agent_id or "runner")
    elif run.kind == "review":
        apply_review(db, task, run)