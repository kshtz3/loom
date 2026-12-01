"""Screenshot intelligence routes scoped to a project (Task 9.9)."""
import base64
from typing import Any

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from lib.db import get_db
from lib.exceptions import ValidationFailed
from services import screenshots as screenshot_service

router = APIRouter(prefix="/api/projects/{project_id}/screenshots", tags=["screenshots"])


class StoreScreenshotIn(BaseModel):
    image_base64: str = Field(min_length=1)
    filename: str = Field(default="screenshot.png", max_length=200)
    source: str = Field(default="manual", max_length=64)
    task_id: str | None = Field(default=None, max_length=32)
    attempt_id: str | None = Field(default=None, max_length=64)
    annotations: list[dict[str, Any]] = Field(default_factory=list)


class AnnotateScreenshotIn(BaseModel):
    annotations: list[dict[str, Any]] = Field(default_factory=list)


class AnalyzeScreenshotIn(BaseModel):
    prompt: str = Field(default="", max_length=2000)


class CreateTaskFromFindingIn(BaseModel):
    title: str = Field(min_length=1, max_length=240)
    description: str = Field(default="", max_length=4000)
    acceptance: list[str] = Field(default_factory=list)


class CompareScreenshotsIn(BaseModel):
    before_id: str = Field(min_length=1, max_length=32)
    after_id: str = Field(min_length=1, max_length=32)


def _actor(request: Request) -> str | None:
    return getattr(request.state, "user_id", None)


@router.get("", summary="List screenshots for a project")
def list_screenshots(
    project_id: str, task_id: str | None = None, source: str | None = None, db: Session = Depends(get_db)
) -> list[dict]:
    return screenshot_service.list_screenshots(db, project_id, task_id=task_id, source=source)


@router.post("", summary="Store a new screenshot for a project")
def store_screenshot(
    project_id: str, body: StoreScreenshotIn, request: Request, db: Session = Depends(get_db)
) -> dict:
    try:
        raw = base64.b64decode(body.image_base64, validate=True)
    except Exception as exc:
        raise ValidationFailed("image_base64 must be valid base64", field="image_base64") from exc
    return screenshot_service.store_screenshot(
        db,
        project_id,
        image_bytes=raw,
        filename=body.filename,
        source=body.source,
        task_id=body.task_id,
        attempt_id=body.attempt_id,
        annotations=body.annotations,
        actor=_actor(request),
    )


@router.get("/{screenshot_id}", summary="Get screenshot details")
def get_screenshot(project_id: str, screenshot_id: str, db: Session = Depends(get_db)) -> dict:
    return screenshot_service.get_screenshot(db, project_id, screenshot_id)


@router.put("/{screenshot_id}/annotations", summary="Update annotations on a screenshot")
def annotate_screenshot(
    project_id: str,
    screenshot_id: str,
    body: AnnotateScreenshotIn,
    request: Request,
    db: Session = Depends(get_db),
) -> dict:
    return screenshot_service.annotate_screenshot(
        db, project_id, screenshot_id, body.annotations, actor=_actor(request)
    )


@router.post("/{screenshot_id}/analyze", summary="Analyze a screenshot with vision")
def analyze_screenshot(
    project_id: str,
    screenshot_id: str,
    body: AnalyzeScreenshotIn,
    request: Request,
    db: Session = Depends(get_db),
) -> dict:
    return screenshot_service.analyze_screenshot(
        db, project_id, screenshot_id, prompt=body.prompt, actor=_actor(request)
    )


@router.post("/{screenshot_id}/create-task", summary="Create a task from a screenshot finding")
def create_task_from_finding(
    project_id: str,
    screenshot_id: str,
    body: CreateTaskFromFindingIn,
    request: Request,
    db: Session = Depends(get_db),
) -> dict:
    return screenshot_service.create_task_from_finding(
        db,
        project_id,
        screenshot_id,
        title=body.title,
        description=body.description,
        acceptance=body.acceptance,
        actor=_actor(request),
    )


@router.post("/compare", summary="Compare two screenshots")
def compare_screenshots(
    project_id: str, body: CompareScreenshotsIn, request: Request, db: Session = Depends(get_db)
) -> dict:
    return screenshot_service.compare_screenshots(
        db, project_id, body.before_id, body.after_id, actor=_actor(request)
    )
