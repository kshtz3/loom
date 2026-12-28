"""Tasks: list, read, create, claim, transition and evidence, plus the report flow used by IDE agents over MCP.

Every state change goes through the registry `transition()`, which records the `task.transitioned`
event; the event bus publishes it after the request commits. Failures use the structured error envelope.
"""
from typing import Any

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from lib.db import get_db
from lib.schemas import AgentAction, TaskIn, TaskPatch
from orchestrator.task_guard import assess_task_complexity
from rbac import accounts
from registry import service as registry
from registry.transitions import STATUSES
from services import claims, task_detail, tasks
from services.serialize import task_json

router = APIRouter(prefix="/api", tags=["tasks"])

STATUS_PATTERN = "^(" + "|".join(STATUSES) + ")$"


class CompleteIn(BaseModel):
    agent_id: str
    result: str
    success: bool = True


class TransitionIn(BaseModel):
    status: str = Field(pattern=STATUS_PATTERN)
    note: str = Field(default="", max_length=240)


class EvidenceIn(BaseModel):
    acceptance_criterion_id: str = Field(min_length=1, max_length=64)
    evidence_type: str = Field(default="note", min_length=1, max_length=40)
    content: str = Field(default="", max_length=200_000)
    storage_ref: str = Field(default="", max_length=500)


class TaskOut(BaseModel):
    id: str
    project_id: str
    mission_id: str | None = None
    parent_id: str | None = None
    title: str
    description: str = ""
    acceptance: list[str] = []
    component: str = ""
    touches: list[str] = []
    depends_on: list[str] = []
    priority: int
    status: str
    assigned_agent_id: str | None = None
    assigned_agent_name: str = ""
    attempts: int = 0
    max_attempts: int = 0
    result: str = ""
    review_verdict: str = ""
    review_notes: str = ""
    created_by: str = ""
    created_at: str | None = None
    updated_at: str | None = None


class ClaimOut(TaskOut):
    lease_token: str
    fence: int


class TaskDetailOut(TaskOut):
    runs: list[dict[str, Any]] = []
    dependencies: list[dict[str, Any]] = []
    subtasks: list[dict[str, Any]] = []
    parent: dict[str, Any] | None = None
    mission: dict[str, Any] | None = None
    evidence: list[dict[str, Any]] = []
    gates: list[dict[str, Any]] = []
    missing_criteria: list[str] = []
    git: dict[str, Any] = {}
    screenshots: list[dict[str, Any]] = []
    messages: list[dict[str, Any]] = []
    attempts_log: list[dict[str, Any]] = []


class EvidenceOut(BaseModel):
    id: str
    task_id: str
    attempt_id: str | None = None
    acceptance_criterion_id: str
    checksum: str
    evidence_type: str
    storage_ref: str = ""
    creator: str
    created_at: str | None = None


class AttemptContextOut(BaseModel):
    attempt_id: str
    task_id: str
    project_id: str
    agent_id: str = ""
    task: dict[str, Any]
    skill_activations: list[dict[str, Any]] = []


class AttemptReportIn(BaseModel):
    kind: str = Field(pattern="^(progress|evidence|complete|fail)$")
    note: str = Field(default="", max_length=2000)
    step: int = Field(default=0, ge=0)
    evidence_kind: str = Field(default="", max_length=80)
    summary: str = Field(default="", max_length=20000)
    data: dict[str, Any] = Field(default_factory=dict)
    reason: str = Field(default="", max_length=4000)


class AttemptReportOut(BaseModel):
    ok: bool = True
    stop: bool = False


def _actor(request: Request) -> str:
    return request.state.principal.user_id


@router.get("/tasks", summary="List tasks, filtered by project, status, agent or mission")
def list_tasks(request: Request, project_id: str | None = None, status: str | None = None,
               agent_id: str | None = None, mission_id: str | None = None, limit: int = 500,
               db: Session = Depends(get_db)) -> list[TaskOut]:
    allowed = accounts.visible_project_ids(db, request.state.principal)
    return tasks.list_tasks(db, project_id, status, agent_id, mission_id, limit, allowed)


@router.get("/projects/{project_id}/tasks", summary="List the tasks of one project")
def list_project_tasks(project_id: str, request: Request, status: str | None = None, limit: int = 500,
                       db: Session = Depends(get_db)) -> list[TaskOut]:
    allowed = accounts.visible_project_ids(db, request.state.principal)
    return tasks.list_tasks(db, project_id, status, None, None, limit, allowed)


@router.post("/tasks", summary="Create a task in a project")
def create_task(body: TaskIn, request: Request, db: Session = Depends(get_db)) -> TaskOut:
    return task_json(tasks.create(db, body, _actor(request)))


@router.get("/tasks/{task_id}", summary="Read one task with relations, evidence, gates, Git links and message trail")
def get_task(task_id: str, db: Session = Depends(get_db)) -> TaskDetailOut:
    return task_detail.detail(db, tasks.get(db, task_id))


@router.get("/tasks/{task_id}/complexity", summary="Estimate whether a task fits within a single 20-turn attempt")
def get_task_complexity(task_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    row = tasks.get(db, task_id)
    return {
        "task_id": row.id,
        **assess_task_complexity(row.title, row.description, row.acceptance or []),
    }


@router.patch("/tasks/{task_id}", summary="Update the editable fields of a task")
def update_task(task_id: str, body: TaskPatch, request: Request, db: Session = Depends(get_db)) -> TaskOut:
    return tasks.update(db, task_id, body, _actor(request))


@router.post("/tasks/{task_id}/claim", summary="Claim a task for an agent and receive its lease")
def claim(task_id: str, body: AgentAction, db: Session = Depends(get_db)) -> ClaimOut:
    return claims.claim(db, task_id, body.agent_id)


@router.patch("/tasks/{task_id}/transition", summary="Move a task to another status; refusals carry a structured code")
@router.post("/tasks/{task_id}/transition", summary="Move a task to another status along the state machine")
def transition(task_id: str, body: TransitionIn, request: Request, db: Session = Depends(get_db)) -> TaskOut:
    return tasks.move(db, task_id, body.status, _actor(request), body.note)


@router.get("/tasks/{task_id}/evidence", summary="List the evidence recorded for a task")
def list_evidence(task_id: str, db: Session = Depends(get_db)) -> list[EvidenceOut]:
    tasks.get(db, task_id)
    return [registry.evidence_json(row) for row in registry.list_evidence(db, task_id)]


@router.post("/tasks/{task_id}/evidence", status_code=201,
             summary="Upload evidence for one acceptance criterion of a task")
def add_evidence(task_id: str, body: EvidenceIn, request: Request, db: Session = Depends(get_db)) -> EvidenceOut:
    row = registry.attach_evidence(db, tasks.get(db, task_id), body.acceptance_criterion_id, body.evidence_type,
                                   body.content, _actor(request), body.storage_ref)
    db.commit()
    return registry.evidence_json(row)


@router.post("/tasks/{task_id}/progress", summary="Report progress on a claimed task")
def progress(task_id: str, body: AgentAction, db: Session = Depends(get_db)) -> TaskOut:
    return tasks.progress(db, task_id, body.agent_id, body.note)


@router.post("/tasks/{task_id}/complete", summary="Report the outcome of a claimed task")
def complete(task_id: str, body: CompleteIn, db: Session = Depends(get_db)) -> TaskOut:
    return tasks.complete(db, task_id, body.agent_id, body.result, body.success)


@router.post("/tasks/{task_id}/cancel", summary="Cancel a task and release its lease")
def cancel(task_id: str, request: Request, db: Session = Depends(get_db)) -> TaskOut:
    return tasks.cancel(db, task_id, _actor(request))


@router.post("/tasks/{task_id}/retry", summary="Return a failed or blocked task to ready")
def retry(task_id: str, request: Request, db: Session = Depends(get_db)) -> TaskOut:
    return tasks.retry(db, task_id, _actor(request))


@router.get("/attempts/{attempt_id}", response_model=AttemptContextOut,
            summary="Resolve task and skill activation context for an active Attempt")
def get_attempt_context(attempt_id: str, db: Session = Depends(get_db)) -> AttemptContextOut:
    return AttemptContextOut(**tasks.attempt_context(db, attempt_id))


@router.post("/attempts/{attempt_id}/report", response_model=AttemptReportOut,
             summary="Record progress, evidence, completion, or explicit failure for an Attempt")
def post_attempt_report(attempt_id: str, body: AttemptReportIn, db: Session = Depends(get_db)) -> AttemptReportOut:
    result = tasks.report_attempt(
        db,
        attempt_id,
        kind=body.kind,
        note=body.note,
        step=body.step,
        evidence_kind=body.evidence_kind,
        summary=body.summary,
        data=body.data,
        reason=body.reason,
    )
    return AttemptReportOut(**result)
