"""Deterministic task lifecycle after implementation and review."""
import re
from datetime import timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from config import settings
from models.agent import Agent
from models.coordination import Attempt

from models.project import Project, ProjectAgent

from models.run import Run

from models.work import Task
from orchestrator import prompts
from registry import service as registry
from lib.timeutil import utcnow
from services import claims, events, runs, settings_store, tasks
from workflow import retry as retry_policy

VERDICT = re.compile(r"VERDICT:\s*(APPROVE|CHANGES)\b:?[ \t]*(.*)", re.IGNORECASE)
MAX_REVIEW_FAILURES = 2
STREAK_WINDOW = 40
PLATFORM_REASONS = frozenset({"expired", "runner_lost", "spawn_failed", "tool_error", "platform_error", "ide_error"})


def _reviewer(db: Session, task: Task) -> Agent | None:
    """A headless worker authorized for the project, preferring one other than the implementer.

    Review runs are served only by the legacy host runner, so there is no reviewer unless it is enabled.
    """
    if not settings.legacy_host_runner_enabled:
        return None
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


def _ensure_running(db: Session, task: Task, actor: str) -> None:
    """A run that ends before the runner reported its start still passes through running."""
    if task.status == "claimed":
        tasks.set_status(db, task, "running", actor, "run ended before start was reported")


def _close(db: Session, task: Task, actor: str, evidence_type: str, content: str, note: str) -> None:
    """in_review to done through verifying, recording Evidence for each acceptance criterion."""
    registry.attach_for_all(db, task, evidence_type, content, actor)
    tasks.set_status(db, task, "verifying", actor, note)
    tasks.set_status(db, task, "done", actor, note)


def failed_attempt(db: Session, task: Task, reason: str, actor: str, counted: bool = True) -> None:
    """Return the task for a retry or fail it. Uncounted attempts (platform, IDE or tool faults) keep the budget."""
    task.assigned_agent_id = None
    claims.end_attempt(db, task, "failed" if counted else "uncounted", counted)
    _ensure_running(db, task, actor)
    if task.attempts >= task.max_attempts:
        tasks.set_status(db, task, "failed", actor, reason)
        events.record(db, "attention.task_failed", f"Task failed after {task.attempts} attempts: {task.title}",
                      actor=actor, project_id=task.project_id, data={"task_id": task.id, "reason": reason[:500]})
    else:
        if counted:
            base = int(settings_store.get(db, "retry_backoff_seconds"))
            task.not_before = retry_policy.not_before(utcnow(), task.attempts, base)
        else:
            _platform_backoff(db, task, reason, actor)
        tasks.set_status(db, task, "ready", actor, f"retrying: {reason}")


def uncounted_streak(db: Session, task: Task) -> int:
    """How many of the task's latest ended Attempts in a row did not count against it."""
    flags = db.scalars(select(Attempt.retry_counted).where(Attempt.task_id == task.id, Attempt.ended_at.is_not(None))
                       .order_by(Attempt.ended_at.desc(), Attempt.started_at.desc()).limit(STREAK_WINDOW))
    streak = 0
    for counted in flags:
        if counted:
            break
        streak += 1
    return streak


def _platform_backoff(db: Session, task: Task, reason: str, actor: str) -> None:
    """Delay a task that keeps failing for platform reasons: exponential, capped, and reported once at the cap."""
    base = int(settings_store.get(db, "platform_backoff_seconds"))
    cap = int(settings_store.get(db, "platform_backoff_max_seconds"))
    streak = uncounted_streak(db, task)
    wait = retry_policy.platform_backoff_seconds(streak, base, cap)
    if wait:
        task.not_before = utcnow() + timedelta(seconds=wait)
    if retry_policy.hits_platform_cap(streak, base, cap):
        events.record(db, "attention.platform_backoff_capped",
                      f"Task keeps failing for platform reasons, retries now every {cap}s: {task.title}",
                      actor=actor, project_id=task.project_id,
                      data={"task_id": task.id, "failures": streak, "wait_seconds": wait, "reason": reason[:300]})


def after_implementation(db: Session, task: Task, result: str, success: bool, actor: str,
                         counted: bool = True) -> None:
    task.result = (result or "")[:20000]
    claims.release(db, task.id)
    _ensure_running(db, task, actor)
    if not success:
        failed_attempt(db, task, task.result[:300] or "implementation failed", actor, counted)
        return
    claims.end_attempt(db, task, "succeeded")
    tasks.set_status(db, task, "in_review", actor, "implementation finished")
    if settings_store.get(db, "review_enabled") and _queue_review(db, task):
        return
    task.review_verdict = "not reviewed"
    _close(db, task, actor, "unreviewed_completion", task.result,
           "completed without review (no reviewer available)")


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
        _close(db, task, actor, "review", notes or run.result_text or "", "review approved")
        return
    task.review_verdict = "changes"
    task.review_notes = notes or "Reviewer gave no explicit verdict. Re-check the acceptance criteria."
    failed_attempt(db, task, f"review requested changes: {task.review_notes[:200]}", actor)


def platform_failure(run: Run) -> bool:
    """True when the run ended for a reason the task is not to blame for (BR-REG-001.3)."""
    return run.status in ("expired", "cancelled") or run.finish_reason in PLATFORM_REASONS


def on_run_finished(db: Session, run: Run) -> None:
    task = db.get(Task, run.task_id)
    if task is None or task.status in tasks.TERMINAL:
        return
    if run.kind == "implement":
        after_implementation(db, task, run.result_text or run.error, run.status == "succeeded",
                             actor=run.agent_id or "runner", counted=not platform_failure(run))
    elif run.kind == "review" and task.status == "in_review":
        apply_review(db, task, run)