"""Git service on task worktrees (Task 9.2, Requirements 23.2-23.8)."""
import subprocess
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session

from approvals import service as approvals
from lib.exceptions import NotFoundError, ValidationFailed
from models.project import Project
from models.work import Task
from services import audit, events
from workspace import paths, worktrees


def _run_git(cwd: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", *args],
        cwd=str(cwd),
        capture_output=True,
        text=True,
        check=False,
    )


def _git_ok(cwd: Path, *args: str) -> str:
    proc = _run_git(cwd, *args)
    if proc.returncode != 0:
        raise ValidationFailed(proc.stderr.strip() or proc.stdout.strip() or f"git {args[0]} failed")
    return proc.stdout


def _resolve_repo_dir(db: Session, project_id: str, task_id: str | None = None) -> Path:
    project = db.get(Project, project_id)
    if project is None:
        raise NotFoundError(f"project {project_id} not found")
    root = Path(project.root_path).resolve()
    if task_id:
        wt = root / worktrees.WORKTREES_DIRNAME / task_id
        if wt.is_dir():
            return wt
    if not root.is_dir():
        raise NotFoundError(f"repository path {root} not found on disk")
    return root


def status(db: Session, project_id: str, task_id: str | None = None) -> dict[str, Any]:
    cwd = _resolve_repo_dir(db, project_id, task_id)
    branch = _git_ok(cwd, "rev-parse", "--abbrev-ref", "HEAD").strip()
    porcelain = _git_ok(cwd, "status", "--porcelain=v1")
    staged: list[str] = []
    unstaged: list[str] = []
    untracked: list[str] = []
    for line in porcelain.splitlines():
        if len(line) < 4:
            continue
        x, y, file_path = line[0], line[1], line[3:]
        if x == "?" and y == "?":
            untracked.append(file_path)
        else:
            if x != " ":
                staged.append(file_path)
            if y != " ":
                unstaged.append(file_path)
    return {"project_id": project_id, "branch": branch, "staged": staged, "unstaged": unstaged, "untracked": untracked}


def branches(db: Session, project_id: str) -> dict[str, Any]:
    cwd = _resolve_repo_dir(db, project_id)
    raw = _git_ok(cwd, "branch", "--format=%(HEAD)|%(refname:short)")
    items = []
    current = ""
    for line in raw.splitlines():
        head, _, name = line.partition("|")
        is_cur = head.strip() == "*"
        if is_cur:
            current = name
        items.append({"name": name, "current": is_cur})
    return {"project_id": project_id, "current": current, "branches": items}


def commits(db: Session, project_id: str, task_id: str | None = None, limit: int = 20) -> list[dict[str, Any]]:
    cwd = _resolve_repo_dir(db, project_id, task_id)
    proc = _run_git(cwd, "log", f"-n{max(1, min(limit, 100))}", "--format=%H|%an|%aI|%s")
    if proc.returncode != 0:
        return []
    out = []
    for line in proc.stdout.splitlines():
        parts = line.split("|", 3)
        if len(parts) == 4:
            out.append({"sha": parts[0], "author": parts[1], "timestamp": parts[2], "subject": parts[3]})
    return out


def _safe_relative(cwd: Path, raw: str) -> str:
    resolved = paths.validate_path(raw, root=cwd.parent, project_root=cwd)
    return resolved.relative_to(cwd).as_posix()


def diff(db: Session, project_id: str, task_id: str | None = None, path: str = "") -> dict[str, Any]:
    cwd = _resolve_repo_dir(db, project_id, task_id)
    args = ["diff"]
    if path.strip():
        args.extend(["--", _safe_relative(cwd, path.strip())])
    return {"project_id": project_id, "diff": _git_ok(cwd, *args)}


def stage(db: Session, project_id: str, file_paths: list[str], task_id: str | None = None) -> dict[str, Any]:
    cwd = _resolve_repo_dir(db, project_id, task_id)
    if not file_paths:
        raise ValidationFailed("paths must not be empty", field="paths")
    safe = [_safe_relative(cwd, p) for p in file_paths]
    _git_ok(cwd, "add", "--", *safe)
    return {"project_id": project_id, "staged": safe}


def unstage(db: Session, project_id: str, file_paths: list[str], task_id: str | None = None) -> dict[str, Any]:
    """Remove files from the index and keep their working tree changes."""
    cwd = _resolve_repo_dir(db, project_id, task_id)
    if not file_paths:
        raise ValidationFailed("paths must not be empty", field="paths")
    safe = [_safe_relative(cwd, p) for p in file_paths]
    proc = _run_git(cwd, "restore", "--staged", "--", *safe)
    if proc.returncode != 0:
        _git_ok(cwd, "rm", "--cached", "-r", "--", *safe)
    return {"project_id": project_id, "unstaged": safe}


def commit(
    db: Session,
    project_id: str,
    *,
    message: str,
    task_id: str | None = None,
    agent_id: str | None = None,
    attempt_id: str | None = None,
) -> dict[str, Any]:
    if not message.strip():
        raise ValidationFailed("commit message must be non-empty", field="message")
    cwd = _resolve_repo_dir(db, project_id, task_id)
    trailers = []
    if agent_id:
        trailers.append(f"Loom-Agent: {agent_id}")
    if task_id:
        trailers.append(f"Loom-Task: {task_id}")
    if attempt_id:
        trailers.append(f"Loom-Attempt: {attempt_id}")
    full_msg = message.strip() + ("\n\n" + "\n".join(trailers) if trailers else "")
    _git_ok(cwd, "commit", "-m", full_msg)
    sha = _git_ok(cwd, "rev-parse", "HEAD").strip()
    return {"project_id": project_id, "sha": sha, "message": message.strip()}


def branch_create(db: Session, project_id: str, branch_name: str, task_id: str | None = None) -> dict[str, Any]:
    if not branch_name.strip():
        raise ValidationFailed("branch_name must be non-empty", field="branch_name")
    cwd = _resolve_repo_dir(db, project_id, task_id)
    _git_ok(cwd, "checkout", "-b", branch_name.strip())
    return {"project_id": project_id, "branch": branch_name.strip()}


def branch_delete(db: Session, project_id: str, branch_name: str) -> dict[str, Any]:
    if not branch_name.strip():
        raise ValidationFailed("branch_name must be non-empty", field="branch_name")
    cwd = _resolve_repo_dir(db, project_id)
    _git_ok(cwd, "branch", "-d", branch_name.strip())
    return {"project_id": project_id, "deleted": branch_name.strip()}


def merge(
    db: Session,
    project_id: str,
    *,
    source_branch: str,
    task_id: str | None = None,
    actor: str = "operator",
) -> dict[str, Any]:
    """Merge source_branch into HEAD; abort on conflict, mark Task blocked, and report conflicting files."""
    cwd = _resolve_repo_dir(db, project_id, task_id)
    proc = _run_git(cwd, "merge", "--no-ff", "--no-edit", source_branch)
    if proc.returncode == 0:
        sha = _git_ok(cwd, "rev-parse", "HEAD").strip()
        return {"project_id": project_id, "merged": True, "sha": sha, "conflicts": []}

    conflict_out = _run_git(cwd, "diff", "--name-only", "--diff-filter=U").stdout.splitlines()
    conflicts = [c.strip() for c in conflict_out if c.strip()]
    _run_git(cwd, "merge", "--abort")
    if task_id:
        task = db.get(Task, task_id)
        if task is not None:
            task.status = "blocked"
            events.record(
                db,
                "git.merge_conflict",
                f"Merge of {source_branch} conflicted on {len(conflicts)} file(s)",
                actor=actor,
                project_id=project_id,
                data={"task_id": task_id, "source_branch": source_branch, "conflicts": conflicts},
            )
            db.commit()
    return {
        "project_id": project_id,
        "merged": False,
        "aborted": True,
        "conflicts": conflicts,
        "source_branch": source_branch,
    }


def revert(
    db: Session,
    project_id: str,
    *,
    commit_sha: str,
    approval_id: str | None = None,
    actor: str = "operator",
) -> dict[str, Any]:
    """Revert a commit; requires a granted Approval per policy."""
    if not approval_id:
        ap = approvals.request(
            db,
            project_id=project_id,
            operation="git.revert",
            requested_by=actor,
            target=commit_sha,
            reason=f"Revert commit {commit_sha}",
        )
        return {"status": "approval_required", "approval_id": ap.id}
    ap = approvals.get(db, approval_id)
    if ap.decision != approvals.GRANTED or ap.project_id != project_id:
        raise ValidationFailed("revert requires a granted approval for this project", field="approval_id")
    cwd = _resolve_repo_dir(db, project_id)
    _git_ok(cwd, "revert", "--no-edit", commit_sha)
    sha = _git_ok(cwd, "rev-parse", "HEAD").strip()
    audit.record("git.revert", actor_user_id=actor, project_id=project_id, target=f"{commit_sha}->{sha}")
    return {"project_id": project_id, "reverted": commit_sha, "sha": sha}
