"""Deterministic task lifecycle after implementation and review."""
import logging
import re
from datetime import timedelta
from pathlib import Path

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from config import settings
from git.merge_queue import MergeQueue, MergeQueueItem
from lib.leases import default_store
from lib.timeutil import utcnow
from models.agent import Agent, AgentRole
from models.coordination import Attempt

from models.project import Project, ProjectAgent

from models.run import Run

from models.work import Task
from models.worktree import Worktree
from orchestrator import prompts
from registry import service as registry
from services import agents, claims, events, runs, settings_store, tasks
from workflow import retry as retry_policy
from workspace import worktrees
from workspace.schema_lock import SchemaLock

logger = logging.getLogger(__name__)

VERDICT = re.compile(r"VERDICT:\s*(APPROVE|CHANGES)\b:?[ \t]*(.*)", re.IGNORECASE)
MAX_REVIEW_FAILURES = 2
STREAK_WINDOW = 40
PLATFORM_REASONS = frozenset({"expired", "runner_lost", "spawn_failed", "tool_error", "platform_error", "ide_error"})
_REVIEWER_ROLES = frozenset({
    "reviewer",
    "code_reviewer",
    "challenger",
    "critic_challenger",
    "appsec_reviewer",
    "security_reviewer",
    "independent_verifier",
    "integrity_auditor",
})


def _is_reviewer_agent(db: Session, agent: Agent) -> bool:
    role_id = (agent.role_id or "").strip().lower()
    if role_id in _REVIEWER_ROLES:
        return True
    if role_id:
        role_row = db.get(AgentRole, agent.role_id)
        if role_row is not None and (role_row.name or "").strip().lower() in _REVIEWER_ROLES:
            return True
    caps = {str(c).strip().lower() for c in (agent.capabilities or [])}
    return bool(caps & _REVIEWER_ROLES)


def _pick_reviewer(db: Session, pool: list[Agent], exclude_agent_id: str | None) -> Agent | None:
    """Choose an independent reviewer other than the implementer, preferring specialist reviewer roles."""
    others = [agent for agent in pool if agent.id != exclude_agent_id]
    if not others:
        return None
    specialists = [agent for agent in others if _is_reviewer_agent(db, agent)]
    return (specialists or others)[0]


def _reviewer(db: Session, task: Task) -> Agent | None:
    """Choose an independent authorized reviewer (`loom_agent` first, then `cline_cli` if opted in)."""
    sandbox_query = (
        select(Agent)
        .join(ProjectAgent, ProjectAgent.agent_id == Agent.id)
        .where(
            ProjectAgent.project_id == task.project_id,
            Agent.runtime == agents.SANDBOX_RUNTIME,
            Agent.accepting_work.is_(True),
            Agent.retired_at.is_(None),
        )
        .order_by(Agent.id)
    )
    chosen = _pick_reviewer(db, list(db.scalars(sandbox_query)), task.assigned_agent_id)
    if chosen is not None or not settings.legacy_host_runner_enabled:
        return chosen
    legacy_query = (
        select(Agent)
        .join(ProjectAgent, ProjectAgent.agent_id == Agent.id)
        .where(
            ProjectAgent.project_id == task.project_id,
            Agent.runtime == "cline_cli",
            Agent.accepting_work.is_(True),
            Agent.retired_at.is_(None),
        )
        .order_by(Agent.id)
    )
    return _pick_reviewer(db, list(db.scalars(legacy_query)), task.assigned_agent_id)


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


def _default_branch(repo_dir: Path) -> str:
    """Detect HEAD branch name of the managed clone, falling back to main."""
    head_file = repo_dir / ".git" / "HEAD"
    try:
        ref = head_file.read_text(encoding="utf-8").strip()
    except OSError:
        return "main"
    prefix = "ref: refs/heads/"
    return ref[len(prefix):].strip() if ref.startswith(prefix) and ref[len(prefix):].strip() else "main"


def _schema_lock_or_none() -> SchemaLock | None:
    """Return Valkey-backed SchemaLock when Valkey is reachable, otherwise None."""
    try:
        store = default_store()
        store.client.ping()
        return SchemaLock(store)
    except Exception:  # noqa: BLE001
        logger.debug("schema lock Valkey connection unavailable during merge", exc_info=True)
        return None


def _merge_task_worktree(db: Session, task: Task, actor: str) -> bool:
    """Merge verified task branch commits via MergeQueue before marking task done."""
    wt = db.scalar(select(Worktree).where(Worktree.task_id == task.id))
    if wt is None or wt.status == "removed" or not wt.branch or not wt.head_commit or wt.head_commit == wt.base_commit:
        return True
    project = db.get(Project, task.project_id)
    if project is None:
        return True
    try:
        repo_dir = worktrees.managed_directory(db, project, settings.workspaces_root)
    except Exception:  # noqa: BLE001
        return True
    if not (repo_dir / ".git").exists():
        return True
    wt_path = Path(wt.path) if wt.path and Path(wt.path).is_dir() else None
    queue = MergeQueue(schema_lock=_schema_lock_or_none())
    queue.enqueue(MergeQueueItem(
        task_id=task.id,
        branch=wt.branch,
        repo_path=repo_dir,
        target_branch=_default_branch(repo_dir),
        worktree_path=wt_path,
    ))
    result = queue.process_next()
    if result is None or result.merged:
        wt.status = "removed"
        wt.removed_at = utcnow()
        events.record(
            db,
            "task.merged",
            f"Merged branch {wt.branch} into {result.target_branch if result else 'main'}",
            actor=actor,
            project_id=task.project_id,
            data={"task_id": task.id, "branch": wt.branch, "commit": result.rebased_commit if result else wt.head_commit},
        )
        return True
    err = result.error or "merge queue rejected branch"
    if "rebase" in err.lower():
        wt.status = "conflicted"
    task.review_notes = err[:2000]
    events.record(
        db,
        "attention.merge_failed",
        f"Merge queue failed for {task.title}: {err[:240]}",
        actor=actor,
        project_id=task.project_id,
        data={"task_id": task.id, "branch": wt.branch, "error": err[:500]},
    )
    failed_attempt(db, task, f"merge queue failed: {err[:200]}", actor)
    return False


def _close(db: Session, task: Task, actor: str, evidence_type: str, content: str, note: str) -> None:
    """in_review to done through verifying after merging verified worktree changes."""
    if not _merge_task_worktree(db, task, actor):
        return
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