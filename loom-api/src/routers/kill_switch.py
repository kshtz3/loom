"""Kill switch: pause and stop at agent, project and platform scope (admin and owner only)."""
from typing import Literal

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from killswitch import service
from lib.db import get_db

router = APIRouter(prefix="/api/system/kill-switch", tags=["kill-switch"])

Scope = Literal["agent", "project", "platform"]


class ActivateIn(BaseModel):
    scope: Scope = "platform"
    scope_id: str | None = Field(default=None, max_length=64)
    mode: Literal["pause", "stop"] = "stop"


class ReleaseIn(BaseModel):
    scope: Scope = "platform"
    scope_id: str | None = Field(default=None, max_length=64)


def _actor(request: Request) -> str:
    return request.state.principal.user_id


@router.get("", summary="Active kill switches at platform, project and agent scope")
def current(db: Session = Depends(get_db)) -> dict:
    return service.summary(db)


@router.post("/activate", summary="Pause or stop an agent, a project or the whole platform")
def activate(body: ActivateIn, request: Request, db: Session = Depends(get_db)) -> dict:
    return service.activate(db, body.scope, body.scope_id, body.mode, _actor(request))


@router.post("/release", summary="Release a kill switch and resume dispatch")
def release(body: ReleaseIn, request: Request, db: Session = Depends(get_db)) -> dict:
    return service.release(db, body.scope, body.scope_id, _actor(request))
