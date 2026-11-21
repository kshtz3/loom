"""Tasks, including the claim and report flow used by IDE agents over MCP."""
from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from conductor.lib.db import get_db
from conductor.lib.schemas import AgentAction, TaskIn, TaskPatch
from conductor.lib.serialize import task_json
from conductor.services import runs, tasks

router = APIRouter(prefix="/api/tasks", tags=["tasks"])


class CompleteIn(BaseModel):
    agent_id: str
    result: str
    success: bool = True


@router.get("")
def list_tasks(project_id: str | None = None, status: str | None = None, agent_id: str | None = None,
               mission_id: str | None = None, limit: int = 500, db: Session = Depends(get_db)) -> list[dict]:
    return tasks.list_tasks(db, project_id, status, agent_id, mission_id, limit)


@router.post("")
def create_task(body: TaskIn, db: Session = Depends(get_db)) -> dict:
    return task_json(tasks.create(db, body))


@router.get("/{task_id}")
def get_task(task_id: str, db: Session = Depends(get_db)) -> dict:
    row = tasks.get(db, task_id)
    return {**task_json(row), "runs": runs.list_runs(db, None, None, task_id, 50)}


@router.patch("/{task_id}")
def update_task(task_id: str, body: TaskPatch, db: Session = Depends(get_db)) -> dict:
    return tasks.update(db, task_id, body)


@router.post("/{task_id}/claim")
def claim(task_id: str, body: AgentAction, db: Session = Depends(get_db)) -> dict:
    return tasks.claim(db, task_id, body.agent_id)


@router.post("/{task_id}/progress")
def progress(task_id: str, body: AgentAction, db: Session = Depends(get_db)) -> dict:
    return tasks.progress(db, task_id, body.agent_id, body.note)


@router.post("/{task_id}/complete")
def complete(task_id: str, body: CompleteIn, db: Session = Depends(get_db)) -> dict:
    return tasks.complete(db, task_id, body.agent_id, body.result, body.success)


@router.post("/{task_id}/cancel")
def cancel(task_id: str, db: Session = Depends(get_db)) -> dict:
    return tasks.cancel(db, task_id)


@router.post("/{task_id}/retry")
def retry(task_id: str, db: Session = Depends(get_db)) -> dict:
    return tasks.retry(db, task_id)