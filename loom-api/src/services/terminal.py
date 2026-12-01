"""Terminal session management bound to project containers (Task 9.8)."""
import uuid
from collections.abc import Callable
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from containers import service as container_service
from lib.exceptions import ConflictError, NotFoundError, ValidationFailed
from lib.timeutil import utcnow
from models.ide import TerminalSession
from models.project import Project
from services import audit

MAX_BUFFER_CHARS = 200_000
RunnerFn = Callable[[str, str, str], tuple[int, str]]


def _require_project(db: Session, project_id: str) -> Project:
    project = db.get(Project, project_id)
    if project is None:
        raise NotFoundError(f"project {project_id} not found")
    return project


def _require_session(db: Session, project_id: str, session_id: str) -> TerminalSession:
    row = db.get(TerminalSession, session_id)
    if row is None or row.project_id != project_id:
        raise NotFoundError(f"terminal session {session_id} not found")
    return row


def _serialize(row: TerminalSession, project_name: str = "") -> dict[str, Any]:
    return {
        "id": row.id,
        "project_id": row.project_id,
        "project_name": project_name,
        "container_id": row.container_id,
        "cwd": row.cwd,
        "status": row.status,
        "command_history": list(row.command_history or []),
        "buffer": row.buffer,
        "created_at": row.created_at.isoformat() if row.created_at else None,
        "closed_at": row.closed_at.isoformat() if row.closed_at else None,
    }


def _run_in_container(db: Session, project_id: str, container_id: str, cwd: str, command: str) -> tuple[int, str]:
    manager = container_service.plain_manager(db, project_id)
    try:
        container = manager.client.containers.get(container_id)
        exec_res = container.exec_run(["/bin/sh", "-c", command], workdir=cwd or None)
        exit_code = int(getattr(exec_res, "exit_code", 0) or 0)
        raw_out = getattr(exec_res, "output", b"")
        output = raw_out.decode("utf-8", errors="replace") if isinstance(raw_out, (bytes, bytearray)) else str(raw_out)
        return exit_code, output
    except Exception as exc:
        raise ValidationFailed(f"container exec failed: {exc}") from exc


def run_in_container(db: Session, project_id: str, container_id: str, cwd: str, command: str) -> tuple[int, str]:
    """Run one command in a container of this project. A container of another project is refused."""
    container_service.plain_manager(db, project_id).get(project_id, container_id)
    return _run_in_container(db, project_id, container_id, cwd, command)


def session_logs(db: Session, project_id: str, session_id: str, tail: int = 200) -> dict[str, Any]:
    """The last `tail` lines of a session's replay buffer and its command history."""
    _require_project(db, project_id)
    row = _require_session(db, project_id, session_id)
    lines = (row.buffer or "").splitlines()[-max(1, min(tail, 5000)):]
    return {"session_id": row.id, "project_id": project_id, "container_id": row.container_id,
            "status": row.status, "lines": lines, "command_history": list(row.command_history or [])[-100:]}


def create_session(
    db: Session,
    project_id: str,
    *,
    container_id: str,
    cwd: str = "",
    actor: str | None = None,
) -> dict[str, Any]:
    """Create and persist a new terminal session bound to one container and cwd."""
    project = _require_project(db, project_id)
    cid = container_id.strip()
    if not cid:
        raise ValidationFailed("container_id is required", field="container_id")
    row = TerminalSession(
        id=uuid.uuid4().hex[:32],
        project_id=project_id,
        container_id=cid,
        cwd=cwd.strip(),
        status="active",
        command_history=[],
        buffer="",
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    audit.record(
        "terminal.create",
        actor_user_id=actor,
        project_id=project_id,
        target=f"{cid}:{row.id}",
    )
    return _serialize(row, project.name)


def list_sessions(db: Session, project_id: str, *, include_closed: bool = False) -> list[dict[str, Any]]:
    """List terminal sessions for a project, newest first."""
    project = _require_project(db, project_id)
    stmt = (
        select(TerminalSession)
        .where(TerminalSession.project_id == project_id)
        .order_by(TerminalSession.created_at.desc())
    )
    if not include_closed:
        stmt = stmt.where(TerminalSession.status != "closed")
    return [_serialize(row, project.name) for row in db.scalars(stmt)]


def get_session(db: Session, project_id: str, session_id: str) -> dict[str, Any]:
    """Return a single terminal session including buffered output."""
    project = _require_project(db, project_id)
    row = _require_session(db, project_id, session_id)
    return _serialize(row, project.name)


def exec_command(
    db: Session,
    project_id: str,
    session_id: str,
    command: str,
    *,
    runner: RunnerFn | None = None,
    actor: str | None = None,
) -> dict[str, Any]:
    """Execute a command inside the session's container, appending to history and replay buffer."""
    project = _require_project(db, project_id)
    row = _require_session(db, project_id, session_id)
    if row.status == "closed":
        raise ConflictError("terminal session is closed")
    cmd = command.strip()
    if not cmd:
        raise ValidationFailed("command must not be empty", field="command")

    if runner is not None:
        exit_code, output = runner(row.container_id, row.cwd, cmd)
    else:
        exit_code, output = _run_in_container(db, project_id, row.container_id, row.cwd, cmd)

    if row.status == "disconnected":
        row.status = "active"
    entry = {"command": cmd, "exit_code": exit_code, "timestamp": utcnow().isoformat()}
    row.command_history = [*list(row.command_history or []), entry]
    chunk = f"$ {cmd}\n{output}"
    if not chunk.endswith("\n"):
        chunk += "\n"
    combined = (row.buffer or "") + chunk
    row.buffer = combined[-MAX_BUFFER_CHARS:]
    db.commit()
    db.refresh(row)
    audit.record(
        "terminal.exec",
        actor_user_id=actor,
        project_id=project_id,
        target=f"{row.id}:{cmd[:120]}",
    )
    return {
        "session_id": row.id,
        "project_id": project_id,
        "project_name": project.name,
        "container_id": row.container_id,
        "command": cmd,
        "exit_code": exit_code,
        "output": output,
        "buffer": row.buffer,
    }


def disconnect_session(db: Session, project_id: str, session_id: str) -> dict[str, Any]:
    """Mark an active session as disconnected so its buffer remains available for replay."""
    project = _require_project(db, project_id)
    row = _require_session(db, project_id, session_id)
    if row.status == "closed":
        raise ConflictError("terminal session is closed")
    row.status = "disconnected"
    db.commit()
    db.refresh(row)
    return _serialize(row, project.name)


def close_session(
    db: Session,
    project_id: str,
    session_id: str,
    *,
    actor: str | None = None,
) -> dict[str, Any]:
    """Terminate a terminal session and record its closed_at timestamp."""
    project = _require_project(db, project_id)
    row = _require_session(db, project_id, session_id)
    if row.status != "closed":
        row.status = "closed"
        row.closed_at = utcnow()
        db.commit()
        db.refresh(row)
        audit.record(
            "terminal.close",
            actor_user_id=actor,
            project_id=project_id,
            target=f"{row.container_id}:{row.id}",
        )
    return _serialize(row, project.name)
