"""Headless runs: operator views plus the host runner protocol."""
from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from conductor.lib.db import get_db
from conductor.lib.schemas import RunFinishIn, RunLogIn, RunnerClaim, RunnerHello
from conductor.lib.serialize import run_json
from conductor.services import runs

router = APIRouter(tags=["runs"])


@router.get("/api/runs")
def list_runs(status: str | None = None, project_id: str | None = None, task_id: str | None = None,
              limit: int = 100, db: Session = Depends(get_db)) -> list[dict]:
    return runs.list_runs(db, status, project_id, task_id, limit)


@router.get("/api/runs/{run_id}")
def get_run(run_id: str, db: Session = Depends(get_db)) -> dict:
    return run_json(runs.get(db, run_id), include_prompt=True)


@router.get("/api/runs/{run_id}/logs")
def run_logs(run_id: str, after: int = 0, limit: int = 500, db: Session = Depends(get_db)) -> list[dict]:
    return runs.logs(db, run_id, after, limit)


@router.post("/api/runs/{run_id}/cancel")
def cancel_run(run_id: str, db: Session = Depends(get_db)) -> dict:
    return runs.cancel(db, run_id)


@router.post("/api/runner/hello")
def runner_hello(body: RunnerHello, db: Session = Depends(get_db)) -> dict:
    return runs.hello(db, body)


@router.post("/api/runner/claim")
def runner_claim(body: RunnerClaim, db: Session = Depends(get_db)) -> list[dict]:
    return runs.claim(db, body)


@router.post("/api/runner/runs/{run_id}/logs")
def runner_logs(run_id: str, body: RunLogIn, db: Session = Depends(get_db)) -> dict:
    return runs.append_logs(db, run_id, body)


@router.post("/api/runner/runs/{run_id}/finish")
def runner_finish(run_id: str, body: RunFinishIn, db: Session = Depends(get_db)) -> dict:
    return runs.finish(db, run_id, body)
