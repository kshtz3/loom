"""Git repository and worktree endpoints (Task 9.2)."""
from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from lib.db import get_db
from workspace import git_service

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


@router.get("/status")
def git_status(project_id: str, task_id: str | None = None, db: Session = Depends(get_db)) -> dict:
    return git_service.status(db, project_id, task_id)


@router.get("/branches")
def git_branches(project_id: str, db: Session = Depends(get_db)) -> dict:
    return git_service.branches(db, project_id)


@router.get("/commits")
def git_commits(project_id: str, task_id: str | None = None, limit: int = 20, db: Session = Depends(get_db)) -> list[dict]:
    return git_service.commits(db, project_id, task_id, limit)


@router.get("/diff")
def git_diff(project_id: str, task_id: str | None = None, path: str = "", db: Session = Depends(get_db)) -> dict:
    return git_service.diff(db, project_id, task_id, path)


@router.post("/stage")
def git_stage(project_id: str, body: StageIn, db: Session = Depends(get_db)) -> dict:
    return git_service.stage(db, project_id, body.paths, body.task_id)


@router.post("/commit")
def git_commit(project_id: str, body: CommitIn, db: Session = Depends(get_db)) -> dict:
    return git_service.commit(
        db,
        project_id,
        message=body.message,
        task_id=body.task_id,
        agent_id=body.agent_id,
        attempt_id=body.attempt_id,
    )


@router.post("/branches")
def git_branch_create(project_id: str, body: BranchIn, db: Session = Depends(get_db)) -> dict:
    return git_service.branch_create(db, project_id, body.branch_name, body.task_id)


@router.delete("/branches/{branch_name}")
def git_branch_delete(project_id: str, branch_name: str, db: Session = Depends(get_db)) -> dict:
    return git_service.branch_delete(db, project_id, branch_name)


@router.post("/merge")
def git_merge(project_id: str, body: MergeIn, db: Session = Depends(get_db)) -> dict:
    return git_service.merge(db, project_id, source_branch=body.source_branch, task_id=body.task_id)


@router.post("/revert")
def git_revert(project_id: str, body: RevertIn, db: Session = Depends(get_db)) -> dict:
    return git_service.revert(db, project_id, commit_sha=body.commit_sha, approval_id=body.approval_id)
