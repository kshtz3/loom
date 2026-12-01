"""Project worktree file browser and viewer scoped via workspace.paths.safe_relative (Task 9.8)."""
from pathlib import Path

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from lib.db import get_db
from lib.exceptions import NotFoundError, ValidationFailed
from models.project import Project
from services import audit
from workspace import paths, worktrees

router = APIRouter(prefix="/api/projects/{project_id}/files", tags=["files"])
MAX_READ_BYTES = 1_000_000


class WriteFileIn(BaseModel):
    path: str = Field(min_length=1, max_length=1024)
    content: str
    task_id: str | None = Field(default=None, max_length=32)


def _actor(request: Request) -> str | None:
    return getattr(request.state, "user_id", None)


def _resolve_worktree_root(db: Session, project_id: str, task_id: str | None = None) -> Path:
    project = db.get(Project, project_id)
    if project is None:
        raise NotFoundError(f"project {project_id} not found")
    root = Path(project.root_path).resolve()
    if task_id:
        wt = root / worktrees.WORKTREES_DIRNAME / task_id
        if wt.is_dir():
            return wt.resolve()
    if not root.is_dir():
        raise NotFoundError(f"project worktree {root} not found on disk")
    return root


def _resolve_target(base: Path, raw_path: str) -> tuple[Path, Path]:
    rel = paths.safe_relative(base, raw_path)
    target = (base / rel).resolve()
    if target != base and base not in target.parents:
        raise ValidationFailed("path must resolve inside the project worktree", field="path")
    return rel, target


@router.get("", summary="List files and directories in a project worktree")
def list_files(
    project_id: str, path: str = ".", task_id: str | None = None, db: Session = Depends(get_db)
) -> dict:
    base = _resolve_worktree_root(db, project_id, task_id)
    rel, target = _resolve_target(base, path.strip() or ".")
    if not target.is_dir():
        raise NotFoundError(f"directory {rel} not found")
    entries = []
    for child in sorted(target.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower())):
        if child.name == ".git":
            continue
        child_rel = child.relative_to(base).as_posix()
        entries.append(
            {
                "name": child.name,
                "path": child_rel,
                "is_dir": child.is_dir(),
                "size": child.stat().st_size if child.is_file() else None,
            }
        )
    return {"project_id": project_id, "path": rel.as_posix(), "entries": entries}


@router.get("/content", summary="Read a file from a project worktree")
def read_file(
    project_id: str, path: str, task_id: str | None = None, db: Session = Depends(get_db)
) -> dict:
    base = _resolve_worktree_root(db, project_id, task_id)
    rel, target = _resolve_target(base, path)
    if not target.is_file():
        raise NotFoundError(f"file {rel} not found")
    raw = target.read_bytes()
    if len(raw) > MAX_READ_BYTES:
        raise ValidationFailed("file exceeds maximum readable size", field="path")
    return {
        "project_id": project_id,
        "path": rel.as_posix(),
        "size": len(raw),
        "content": raw.decode("utf-8", errors="replace"),
    }


@router.put("/content", summary="Write a file in a project worktree")
def write_file(
    project_id: str, body: WriteFileIn, request: Request, db: Session = Depends(get_db)
) -> dict:
    base = _resolve_worktree_root(db, project_id, body.task_id)
    rel, target = _resolve_target(base, body.path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(body.content, encoding="utf-8")
    audit.record(
        "file.write",
        actor_user_id=_actor(request),
        project_id=project_id,
        target=rel.as_posix(),
    )
    return {"project_id": project_id, "path": rel.as_posix(), "size": target.stat().st_size}
