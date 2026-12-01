"""Read-only inspector backend for Project Autopilot: quality findings and test discovery, runs and results."""
from typing import Any, Literal

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from lib.db import get_db
from lib.exceptions import NotFoundError
from models.project import Project
from services import quality_findings, test_runs, worktree_files

router = APIRouter(prefix="/api/projects/{project_id}", tags=["ide"])

Severity = Literal["blocker", "critical", "major", "minor", "info"]
Tool = Literal["lint", "type_check", "sonar_scan"]


class FindingIn(BaseModel):
    file: str = Field(min_length=1, max_length=500)
    line: int = Field(default=0, ge=0)
    severity: Severity
    rule: str = Field(default="", max_length=120)
    message: str = Field(default="", max_length=500)


class FindingsIn(BaseModel):
    tool: Tool
    findings: list[FindingIn] = Field(max_length=quality_findings.MAX_FINDINGS)
    task_id: str | None = Field(default=None, max_length=32)


class DiscoverIn(BaseModel):
    path: str = Field(default=".", max_length=1024)
    task_id: str | None = Field(default=None, max_length=32)


class RunTestsIn(BaseModel):
    container_id: str = Field(min_length=1, max_length=128)
    framework: Literal["pytest", "vitest"] = "pytest"
    target: str = Field(default=".", max_length=1024)
    task_id: str | None = Field(default=None, max_length=32)


def _actor(request: Request) -> str:
    return request.state.principal.user_id


def _require_project(db: Session, project_id: str) -> None:
    if db.get(Project, project_id) is None:
        raise NotFoundError(f"project {project_id} not found")


@router.get("/quality/findings", response_model=dict,
            summary="Lint, type check and Sonar findings of a project grouped by file and severity")
def get_findings(project_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    _require_project(db, project_id)
    return quality_findings.findings(db, project_id)


@router.post("/quality/findings", response_model=dict, status_code=201,
             summary="Record the findings of one lint, type check or Sonar run")
def post_findings(project_id: str, body: FindingsIn, request: Request, db: Session = Depends(get_db)) -> dict[str, Any]:
    _require_project(db, project_id)
    items = [item.model_dump() for item in body.findings]
    return quality_findings.record(db, project_id, body.tool, items, _actor(request), body.task_id)


@router.post("/tests/discover", response_model=dict, summary="Discover test files in a project worktree")
def discover_tests(project_id: str, body: DiscoverIn, db: Session = Depends(get_db)) -> dict[str, Any]:
    return worktree_files.discover_tests(db, project_id, body.path, body.task_id)


@router.post("/tests/run", response_model=dict, status_code=201,
             summary="Run tests in a container of the project and record the result")
def run_tests(project_id: str, body: RunTestsIn, request: Request, db: Session = Depends(get_db)) -> dict[str, Any]:
    _require_project(db, project_id)
    return test_runs.run(db, project_id, body.container_id, body.framework, body.target, _actor(request),
                         body.task_id)


@router.get("/tests/results", response_model=list[dict],
            summary="Recorded test runs of a project, newest first, or one run by id")
def test_results(project_id: str, run_id: str | None = None, limit: int = Query(default=10, ge=1, le=100),
                 db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    _require_project(db, project_id)
    return test_runs.results(db, project_id, run_id, limit)
