"""Git repository and worktree endpoints (Task 9.2, Task 12.2)."""
from typing import Any, Literal

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from git import conflicts
from lib.db import get_db
from models.work import Task
from workspace import clone, git_service, worktrees

router = APIRouter(prefix="/api/projects/{project_id}/git", tags=["git"])


class StageIn(BaseModel):
    paths: list[str]
    task_id: str | None = None


class CommitIn(BaseModel):
    message: str
    task_id: str | None = None
    agent_id: str | None = None
    attempt_id: str | None = None


class BranchIn(BaseModel):
    branch_name: str
    task_id: str | None = None


class MergeIn(BaseModel):
    source_branch: str
    task_id: str | None = None


class RevertIn(BaseModel):
    commit_sha: str
    approval_id: str | None = None


class GitCloneIn(BaseModel):
    """Request body to clone an external git repository into the project workspace."""

    repo_url: str = Field(min_length=1, max_length=1000)
    credential_id: str | None = Field(default=None, max_length=64)


class GitCloneOut(BaseModel):
    """Clone state returned after cloning into the project's managed repository directory."""

    project_id: str
    repo_url: str
    clone_status: str
    clone_error: str
    git_credential_id: str | None = None
    cloned_at: str | None = None


class ConflictHunkOut(BaseModel):
    """Structured conflict hunk parsed from git conflict markers."""

    base: str
    ours: str
    theirs: str
    start_line: int
    end_line: int
    ours_label: str = ""
    theirs_label: str = ""


class ConflictedFileOut(BaseModel):
    """One unmerged file and its conflict hunks."""

    path: str
    hunks: list[ConflictHunkOut]


class ConflictsOut(BaseModel):
    """Response for listing conflicted files in a project worktree."""

    project_id: str
    conflicts: list[ConflictedFileOut]


class ResolveConflictIn(BaseModel):
    """Request body to resolve a conflicted file."""

    path: str
    strategy: Literal["ours", "theirs", "both", "custom"]
    custom_text: str | None = None
    task_id: str | None = None


class ResolveConflictOut(BaseModel):
    """Response after resolving and staging a conflicted file."""

    project_id: str
    path: str
    strategy: str
    staged: bool
    remaining_hunks: int
    remaining_conflicts: int
    task_resumed: bool = False


@router.get("/status", summary="Get git status for a project worktree")
def git_status(project_id: str, task_id: str | None = None, db: Session = Depends(get_db)) -> dict:
    return git_service.status(db, project_id, task_id)


@router.get("/branches", summary="List git branches for a project")
def git_branches(project_id: str, db: Session = Depends(get_db)) -> dict:
    return git_service.branches(db, project_id)


@router.get("/commits", summary="List recent git commits for a project worktree")
def git_commits(project_id: str, task_id: str | None = None, limit: int = 20, db: Session = Depends(get_db)) -> list[dict]:
    return git_service.commits(db, project_id, task_id, limit)


@router.get("/diff", summary="Get git diff for a project worktree")
def git_diff(project_id: str, task_id: str | None = None, path: str = "", db: Session = Depends(get_db)) -> dict:
    return git_service.diff(db, project_id, task_id, path)


@router.post("/stage", summary="Stage files in a project worktree")
def git_stage(project_id: str, body: StageIn, db: Session = Depends(get_db)) -> dict:
    return git_service.stage(db, project_id, body.paths, body.task_id)


@router.post("/unstage", summary="Unstage files in a project worktree")
def git_unstage(project_id: str, body: StageIn, db: Session = Depends(get_db)) -> dict:
    return git_service.unstage(db, project_id, body.paths, body.task_id)


@router.get("/worktrees", summary="Active task worktrees of a project for the worktree switcher")
def git_worktrees(project_id: str, db: Session = Depends(get_db)) -> list[dict]:
    return worktrees.switcher(db, project_id)


@router.post("/commit", summary="Create a git commit in a project worktree")
def git_commit(project_id: str, body: CommitIn, db: Session = Depends(get_db)) -> dict:
    return git_service.commit(
        db,
        project_id,
        message=body.message,
        task_id=body.task_id,
        agent_id=body.agent_id,
        attempt_id=body.attempt_id,
    )


@router.post("/branches", summary="Create a git branch for a project")
def git_branch_create(project_id: str, body: BranchIn, db: Session = Depends(get_db)) -> dict:
    return git_service.branch_create(db, project_id, body.branch_name, body.task_id)


@router.delete("/branches/{branch_name}", summary="Delete a git branch for a project")
def git_branch_delete(project_id: str, branch_name: str, db: Session = Depends(get_db)) -> dict:
    return git_service.branch_delete(db, project_id, branch_name)


@router.post("/merge", summary="Merge a branch in a project worktree")
def git_merge(project_id: str, body: MergeIn, db: Session = Depends(get_db)) -> dict:
    return git_service.merge(db, project_id, source_branch=body.source_branch, task_id=body.task_id)


@router.post("/revert", summary="Revert a commit in a project")
def git_revert(project_id: str, body: RevertIn, db: Session = Depends(get_db)) -> dict:
    return git_service.revert(db, project_id, commit_sha=body.commit_sha, approval_id=body.approval_id)


def _invalidate_wiki_cache(project_id: str) -> None:
    try:
        from services import wiki_cache
    except ImportError:
        return
    wiki_cache.invalidate_project_cache(project_id)


@router.post(
    "/clone",
    response_model=GitCloneOut,
    summary="Clone a git repository into the project's managed directory",
)
def git_clone(
    project_id: str,
    body: GitCloneIn,
    request: Request,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Validate URL with SSRF guard, decrypt bound git credential if any, and clone."""
    actor = getattr(request.state, "user_id", None)
    result = clone.connect_repository(
        db,
        project_id,
        body.repo_url,
        body.credential_id,
        actor=actor,
    )
    _invalidate_wiki_cache(project_id)
    return result


@router.get(
    "/conflicts",
    summary="List conflicted files and parsed hunks in a project worktree",
    response_model=ConflictsOut,
)
def git_conflicts(project_id: str, task_id: str | None = None, db: Session = Depends(get_db)) -> ConflictsOut:
    """Return unmerged files and their structured conflict hunks."""
    repo_path = git_service._resolve_repo_dir(db, project_id, task_id)
    items = conflicts.list_conflicts(repo_path)
    return ConflictsOut(
        project_id=project_id,
        conflicts=[ConflictedFileOut(**item) for item in items],
    )


@router.post(
    "/conflicts/resolve",
    summary="Resolve a conflicted file, stage it, and resume blocked tasks",
    response_model=ResolveConflictOut,
)
def git_conflict_resolve(
    project_id: str,
    body: ResolveConflictIn,
    db: Session = Depends(get_db),
) -> ResolveConflictOut:
    """Resolve conflict markers in a file, stage it, and resume a blocked task if clean."""
    repo_path = git_service._resolve_repo_dir(db, project_id, body.task_id)
    outcome = conflicts.resolve_conflict_file(
        repo_path,
        body.path,
        body.strategy,
        custom_text=body.custom_text,
    )
    remaining = conflicts.list_conflicts(repo_path)
    task_resumed = False
    if body.task_id and not remaining:
        task = db.get(Task, body.task_id)
        if task is not None and task.project_id == project_id and task.status == "blocked":
            task.status = "running"
            db.commit()
            task_resumed = True
    return ResolveConflictOut(
        project_id=project_id,
        path=outcome["path"],
        strategy=outcome["strategy"],
        staged=outcome["staged"],
        remaining_hunks=outcome["remaining_hunks"],
        remaining_conflicts=len(remaining),
        task_resumed=task_resumed,
    )
