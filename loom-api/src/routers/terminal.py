"""Terminal session routes scoped to a project and container (Task 9.8)."""
from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from lib.db import get_db
from services import terminal as terminal_service

router = APIRouter(prefix="/api/projects/{project_id}/terminal", tags=["terminal"])


class CreateTerminalIn(BaseModel):
    container_id: str = Field(min_length=1, max_length=128)
    cwd: str = Field(default="", max_length=500)


class ExecTerminalIn(BaseModel):
    command: str = Field(min_length=1, max_length=4000)


def _actor(request: Request) -> str | None:
    return getattr(request.state, "user_id", None)


@router.get("/sessions", summary="List terminal sessions for a project")
def list_sessions(project_id: str, include_closed: bool = False, db: Session = Depends(get_db)) -> list[dict]:
    return terminal_service.list_sessions(db, project_id, include_closed=include_closed)


@router.post("/sessions", summary="Create a terminal session in a container")
def create_session(
    project_id: str, body: CreateTerminalIn, request: Request, db: Session = Depends(get_db)
) -> dict:
    return terminal_service.create_session(
        db, project_id, container_id=body.container_id, cwd=body.cwd, actor=_actor(request)
    )


@router.get("/sessions/{session_id}", summary="Get terminal session details")
def get_session(project_id: str, session_id: str, db: Session = Depends(get_db)) -> dict:
    return terminal_service.get_session(db, project_id, session_id)


@router.post("/sessions/{session_id}/exec", summary="Execute a command in a terminal session")
def exec_command(
    project_id: str,
    session_id: str,
    body: ExecTerminalIn,
    request: Request,
    db: Session = Depends(get_db),
) -> dict:
    return terminal_service.exec_command(
        db, project_id, session_id, body.command, actor=_actor(request)
    )


@router.get("/sessions/{session_id}/logs", summary="Tail the output buffer and command history of a session")
def session_logs(project_id: str, session_id: str, tail: int = Query(default=200, ge=1, le=5000),
                 db: Session = Depends(get_db)) -> dict:
    return terminal_service.session_logs(db, project_id, session_id, tail)


@router.post("/sessions/{session_id}/disconnect", summary="Disconnect a terminal session")
def disconnect_session(project_id: str, session_id: str, db: Session = Depends(get_db)) -> dict:
    return terminal_service.disconnect_session(db, project_id, session_id)


@router.post("/sessions/{session_id}/close", summary="Close a terminal session")
def close_session(
    project_id: str, session_id: str, request: Request, db: Session = Depends(get_db)
) -> dict:
    return terminal_service.close_session(db, project_id, session_id, actor=_actor(request))
