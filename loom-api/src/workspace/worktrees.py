"""Per-task Worktree manager (BR-SBX-001.1, design "Container and Worktree Lifecycle" and "Git Safety").

Each granted Claim gets one Worktree on a new `task/{task_id}` branch, checked out under
`{worktree_root}/worktrees/{task_id}` next to the project's clone at `{worktree_root}/repo`.
Every path goes through `validate_path` from 7.1. The manager never overwrites an existing
directory or branch it did not create, never force-removes a Worktree that holds uncommitted
work unless asked, never resets or rewrites history, and rolls back only by adding revert commits.
Git runs with hooks disabled, because a repository's own hooks are untrusted input.
"""
import re
import shutil
import subprocess
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from config import settings
from git.merge_queue import cleanup_stale_index_locks
from lib.exceptions import ConflictError, LoomError, NotFoundError, ValidationFailed
from lib.timeutil import iso, new_id, utcnow
from models.agent import Agent
from models.project import Project
from models.work import Task
from models.worktree import Worktree
from services import audit
from workspace.clone import GitRunner, _git_env, _run_git, _scrub, managed_directory
from workspace.paths import validate_path

WORKTREES_DIRNAME = "worktrees"
BRANCH_PREFIX = "task/"
TASK_ID_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,31}$")
GIT_TIMEOUT = 120.0
MAX_LISTED = 200
MAX_MESSAGE = 2000
COMMITTER = ["-c", "user.name=Loom", "-c", "user.email=loom@localhost"]
NO_HOOKS = ["-c", "core.hooksPath=/dev/null"]
REVERT_MARK = re.compile(r"This reverts commit ([0-9a-f]{7,64})")


class WorktreeError(LoomError):
    """A git command in the worktree manager failed. The message is redacted."""

    status_code = 502
    code = "worktree_failed"


def branch_name(task_id: str) -> str:
    """The branch for a task. Raises ValidationFailed for an id that is unsafe in a ref or a path."""
    if not isinstance(task_id, str) or not TASK_ID_PATTERN.match(task_id):
        raise ValidationFailed("task id is not usable as a branch name", field="task_id")
    return f"{BRANCH_PREFIX}{task_id}"


def _git(cwd: Path, args: list[str], runner: GitRunner, *, check: bool = True,
         timeout: float = GIT_TIMEOUT) -> subprocess.CompletedProcess:
    full = [*NO_HOOKS, "-C", str(cwd), *args]
    try:
        result = runner(full, _git_env(None), timeout)
    except subprocess.TimeoutExpired:
        raise WorktreeError(f"git {args[0]} timed out", retryable=True) from None
    except OSError as exc:
        raise WorktreeError(f"git could not be started: {type(exc).__name__}") from None
    if check and result.returncode != 0:
        detail = _scrub(result.stderr or result.stdout or "", None)
        raise WorktreeError(f"git {args[0]} failed: {detail or 'unknown error'}")
    return result


def _out(result: subprocess.CompletedProcess) -> str:
    return (result.stdout or "").strip()


def _task_and_project(db: Session, task_id: str) -> tuple[Task, Project]:
    branch_name(task_id)
    task = db.get(Task, task_id)
    if task is None:
        raise NotFoundError(f"task {task_id} not found")
    project = db.get(Project, task.project_id)
    if project is None:
        raise NotFoundError(f"project {task.project_id} not found")
    return task, project


def _locations(db: Session, project: Project, task_id: str, root: Path | str | None) -> tuple[Path, Path]:
    """Return the validated clone directory and the validated Worktree directory for the task."""
    base_root = root or settings.workspaces_root
    repo = managed_directory(db, project, base_root)
    others = [r for r in db.scalars(select(Project.worktree_root).where(Project.id != project.id)) if r]
    target = validate_path(f"{WORKTREES_DIRNAME}/{task_id}", root=base_root, project_root=repo.parent,
                           other_project_roots=others)
    return repo, target


def _require_clone(project: Project, repo: Path) -> None:
    if project.clone_status != "cloned" or not (repo / ".git").exists():
        raise ConflictError("the project's repository has not been cloned", field="project_id")


def _row(db: Session, task_id: str) -> Worktree | None:
    return db.scalar(select(Worktree).where(Worktree.task_id == task_id))


def _view(row: Worktree) -> dict:
    return {"id": row.id, "project_id": row.project_id, "task_id": row.task_id, "agent_id": row.agent_id,
            "branch": row.branch, "path": row.path, "base_commit": row.base_commit,
            "head_commit": row.head_commit, "status": row.status, "created_at": iso(row.created_at),
            "removed_at": iso(row.removed_at) if row.removed_at else None}


def _branch_exists(repo: Path, branch: str, runner: GitRunner) -> bool:
    return _git(repo, ["rev-parse", "--verify", "--quiet", f"refs/heads/{branch}"], runner,
                check=False).returncode == 0


def _check_agent(db: Session, agent_id: str | None) -> None:
    if agent_id is not None and db.get(Agent, agent_id) is None:
        raise NotFoundError(f"agent {agent_id} not found")


def create_worktree(db: Session, task_id: str, agent_id: str | None = None, actor: str | None = None, *,
                    root: Path | str | None = None, runner: GitRunner = _run_git) -> dict:
    """Create the task's Worktree on `task/{task_id}`. A live Worktree is returned unchanged.

    An existing directory, or a branch that this manager did not create, is a conflict and is left alone.
    """
    task, project = _task_and_project(db, task_id)
    _check_agent(db, agent_id)
    row = _row(db, task_id)
    repo, target = _locations(db, project, task_id, root)
    if row is not None and row.status != "removed":
        if not target.is_dir():
            raise ConflictError("the recorded worktree directory is missing; clean it up first", field="task_id")
        return _view(row)
    _require_clone(project, repo)
    # Pre-flight: a crashed git process leaves index.lock behind and every later git call would fail.
    cleanup_stale_index_locks(repo)
    if target.exists():
        raise ConflictError("the worktree directory already exists and was not created for this task", field="task_id")
    branch = branch_name(task_id)
    exists = _branch_exists(repo, branch, runner)
    if exists and row is None:
        raise ConflictError(f"branch {branch} already exists and was not created by Loom", field="task_id")
    target.parent.mkdir(parents=True, exist_ok=True)
    if exists:
        _git(repo, ["worktree", "add", str(target), branch], runner)
        base = row.base_commit if row else _out(_git(repo, ["rev-parse", "HEAD"], runner))
    else:
        base = _out(_git(repo, ["rev-parse", "HEAD"], runner))
        _git(repo, ["worktree", "add", "-b", branch, str(target), base], runner)
    row = row or Worktree(id=new_id("wt"), project_id=project.id, task_id=task.id, branch=branch)
    row.agent_id, row.path, row.base_commit = agent_id, str(target), base
    row.head_commit, row.status, row.removed_at = _out(_git(target, ["rev-parse", "HEAD"], runner)), "active", None
    db.add(row)
    db.commit()
    audit.record("worktree.create", actor_user_id=actor, actor_agent_id=agent_id, project_id=project.id,
                 target=branch)
    return _view(row)


def get_worktree(db: Session, task_id: str) -> dict:
    row = _row(db, task_id) if TASK_ID_PATTERN.match(task_id or "") else None
    if row is None:
        raise NotFoundError(f"no worktree for task {task_id}")
    return _view(row)


def switcher(db: Session, project_id: str) -> list[dict]:
    """Active and conflicted worktrees of one project with task title and status, newest first."""
    if db.get(Project, project_id) is None:
        raise NotFoundError(f"project {project_id} not found")
    rows = db.execute(select(Worktree, Task.title, Task.status).join(Task, Task.id == Worktree.task_id)
                      .where(Worktree.project_id == project_id, Worktree.status != "removed")
                      .order_by(Worktree.created_at.desc()).limit(MAX_LISTED))
    return [{**_view(tree), "task_title": title, "task_status": status} for tree, title, status in rows]


def _live(db: Session, task_id: str, root: Path | str | None) -> tuple[Worktree, Path, Path]:
    """Return the live row, the clone and the validated Worktree directory, or raise."""
    task, project = _task_and_project(db, task_id)
    row = _row(db, task_id)
    if row is None or row.status == "removed":
        raise NotFoundError(f"no live worktree for task {task_id}")
    repo, target = _locations(db, project, task_id, root)
    if Path(row.path).resolve() != target or not target.is_dir():
        raise ConflictError("the worktree directory does not match its record", field="task_id")
    return row, repo, target


def _status_entries(target: Path, runner: GitRunner) -> list[dict]:
    raw = _git(target, ["status", "--porcelain=v1", "-z", "--no-renames", "--untracked-files=all"], runner).stdout
    entries = []
    for item in (raw or "").split("\0"):
        if len(item) > 3:
            entries.append({"status": item[:2].strip() or "?", "path": item[3:]})
    return entries[:MAX_LISTED]


def _commits(target: Path, base: str, runner: GitRunner) -> list[dict]:
    sep = "\x1f"
    raw = _git(target, ["log", "--no-merges", f"--format=%H{sep}%an{sep}%s", f"{base}..HEAD"], runner).stdout
    commits = []
    for line in (raw or "").splitlines():
        sha, author, subject = (line.split(sep) + ["", ""])[:3]
        commits.append({"sha": sha, "author": author, "subject": subject})
    return commits[:MAX_LISTED]


def changes(db: Session, task_id: str, *, root: Path | str | None = None,
            runner: GitRunner = _run_git) -> dict:
    """Uncommitted files and commits on the task branch, each attributed to the task and its agent."""
    row, _, target = _live(db, task_id, root)
    return {"task_id": task_id, "agent_id": row.agent_id, "branch": row.branch, "base_commit": row.base_commit,
            "files": _status_entries(target, runner), "commits": _commits(target, row.base_commit, runner)}


def commit_changes(db: Session, task_id: str, message: str, actor: str | None = None, *,
                   root: Path | str | None = None, runner: GitRunner = _run_git) -> dict:
    """Commit the Worktree's changes. The author is the task's agent and trailers name the task."""
    text = (message or "").strip()
    if not text or len(text) > MAX_MESSAGE:
        raise ValidationFailed(f"commit message must be 1 to {MAX_MESSAGE} characters", field="message")
    row, _, target = _live(db, task_id, root)
    if not _status_entries(target, runner):
        raise ConflictError("there is nothing to commit", field="task_id")
    author = row.agent_id or "loom-agent"
    trailer = f"Loom-Task: {task_id}\nLoom-Agent: {row.agent_id or 'none'}"
    _git(target, ["add", "-A"], runner)
    _git(target, [*COMMITTER, "commit", "--quiet", "--no-verify", f"--author={author} <{author}@loom.local>",
                  "-m", text, "-m", trailer], runner)
    row.head_commit = _out(_git(target, ["rev-parse", "HEAD"], runner))
    db.commit()
    audit.record("worktree.commit", actor_user_id=actor, actor_agent_id=row.agent_id,
                 project_id=row.project_id, target=f"{row.branch}@{row.head_commit[:12]}")
    return {"task_id": task_id, "commit": row.head_commit, "author": author}


def check_conflicts(db: Session, task_id: str, *, root: Path | str | None = None,
                    runner: GitRunner = _run_git) -> dict:
    """Trial merge of the task branch into the clone's HEAD without touching any checkout.

    Returns the conflicting files. The Worktree is marked `conflicted` while conflicts exist.
    """
    row, repo, _ = _live(db, task_id, root)
    target_commit = _out(_git(repo, ["rev-parse", "HEAD"], runner))
    result = _git(repo, ["merge-tree", "--write-tree", "--name-only", "--no-messages", "HEAD", row.branch],
                  runner, check=False)
    if result.returncode not in (0, 1):
        detail = _scrub(result.stderr or "", None)
        raise WorktreeError(f"git merge-tree failed: {detail or 'unknown error'}")
    lines = (result.stdout or "").splitlines()
    conflicts = sorted({ln for ln in lines[1:] if ln}) if result.returncode == 1 else []
    row.status = "conflicted" if conflicts else "active"
    db.commit()
    return {"task_id": task_id, "mergeable": not conflicts, "conflicts": conflicts,
            "base_moved": target_commit != row.base_commit, "target_commit": target_commit}


def _revertable(target: Path, base: str, runner: GitRunner) -> list[str]:
    """Newest-first commits on the branch that are neither revert commits nor already reverted."""
    sep = "\x1e"
    raw = _git(target, ["log", "--no-merges", f"--format=%H%n%B{sep}", f"{base}..HEAD"], runner).stdout or ""
    shas, reverted = [], set()
    for block in raw.split(sep):
        parts = block.strip().split("\n", 1)
        if not parts[0]:
            continue
        marks = REVERT_MARK.findall(parts[1] if len(parts) > 1 else "")
        reverted.update(marks)
        if not marks:
            shas.append(parts[0])
    return [s for s in shas if not any(s.startswith(m) for m in reverted)]


def rollback(db: Session, task_id: str, actor: str | None = None, *, root: Path | str | None = None,
             runner: GitRunner = _run_git) -> dict:
    """Undo the task's commits with revert commits. History is never reset or rewritten.

    Callers gate this behind an Approval where the project's policy requires one (BR-GIT-001.7).
    """
    row, _, target = _live(db, task_id, root)
    if _status_entries(target, runner):
        raise ConflictError("commit or discard the uncommitted changes before rolling back", field="task_id")
    shas = _revertable(target, row.base_commit, runner)
    if not shas:
        raise ConflictError("there are no commits to roll back", field="task_id")
    result = _git(target, [*COMMITTER, "revert", "--no-edit", *shas], runner, check=False)
    if result.returncode != 0:
        _git(target, ["revert", "--abort"], runner, check=False)
        raise ConflictError("rollback conflicts with later changes and was aborted", field="task_id")
    row.head_commit = _out(_git(target, ["rev-parse", "HEAD"], runner))
    db.commit()
    audit.record("worktree.rollback", actor_user_id=actor, actor_agent_id=row.agent_id,
                 project_id=row.project_id, target=f"{row.branch}@{row.head_commit[:12]}")
    return {"task_id": task_id, "reverted": shas, "head_commit": row.head_commit}


def cleanup_worktree(db: Session, task_id: str, actor: str | None = None, *, force: bool = False,
                     delete_branch: bool = False, root: Path | str | None = None,
                     runner: GitRunner = _run_git) -> dict:
    """Remove the Worktree directory. Uncommitted work blocks removal unless `force` is set.

    The branch is kept so its commits survive, unless `delete_branch` is set and git agrees that
    it is fully merged (`branch -d`, never `-D`).
    """
    _, project = _task_and_project(db, task_id)
    row = _row(db, task_id)
    if row is None or row.status == "removed":
        return _view(row) if row else {"task_id": task_id, "status": "removed"}
    repo, target = _locations(db, project, task_id, root)
    if Path(row.path).resolve() != target:
        raise ConflictError("the worktree directory does not match its record", field="task_id")
    if target.is_dir():
        _remove_directory(repo, target, force, runner)
    _git(repo, ["worktree", "prune"], runner, check=False)
    if target.exists():
        shutil.rmtree(target, ignore_errors=True)
    branch_deleted = delete_branch and _git(repo, ["branch", "-d", row.branch], runner,
                                            check=False).returncode == 0
    row.status, row.removed_at = "removed", utcnow()
    db.commit()
    audit.record("worktree.remove", actor_user_id=actor, project_id=row.project_id, target=row.branch)
    return {**_view(row), "branch_deleted": bool(branch_deleted)}


def _remove_directory(repo: Path, target: Path, force: bool, runner: GitRunner) -> None:
    if not force:
        dirty = _status_entries(target, runner)
        if dirty:
            names = ", ".join(e["path"] for e in dirty[:10])
            raise ConflictError(f"the worktree has uncommitted changes: {names}", field="task_id")
    args = ["worktree", "remove", *(["--force"] if force else []), str(target)]
    _git(repo, args, runner)
