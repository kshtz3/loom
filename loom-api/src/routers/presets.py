"""Model_Preset routes for loom-console: list, create, update (new version) and version history."""
from typing import Any

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field, field_validator
from sqlalchemy.orm import Session

from lib.db import get_db
from skills import presets

router = APIRouter(tags=["presets"])

MAX_SKILLS = 50
MAX_ROUTE_KEYS = 20


def _check_route(value: dict | None) -> dict | None:
    if value is not None and not 0 < len(value) <= MAX_ROUTE_KEYS:
        raise ValueError(f"model_route must hold 1 to {MAX_ROUTE_KEYS} entries")
    return value


class PresetIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    role_id: str = Field(min_length=1, max_length=64)
    model_route: dict = Field(description="Model and Credential route, for example provider and model")
    fallback_chain: list[dict[str, Any]] | None = None
    token_budget: int = Field(ge=1, le=10_000_000)
    skill_ids: list[str] = Field(default=[], max_length=MAX_SKILLS)
    project_id: str | None = Field(default=None, description="Omit for a global preset")

    _route = field_validator("model_route")(_check_route)
    _fallback = field_validator("fallback_chain")(presets.validate_fallback_chain)


class PresetPatch(BaseModel):
    role_id: str | None = Field(default=None, min_length=1, max_length=64)
    model_route: dict | None = None
    fallback_chain: list[dict[str, Any]] | None = None
    token_budget: int | None = Field(default=None, ge=1, le=10_000_000)
    skill_ids: list[str] | None = Field(default=None, max_length=MAX_SKILLS)

    _route = field_validator("model_route")(_check_route)
    _fallback = field_validator("fallback_chain")(presets.validate_fallback_chain)


class PresetOut(BaseModel):
    id: str
    name: str
    project_id: str | None
    role_id: str
    model_route: dict
    fallback_chain: list[dict[str, Any]] | None = None
    token_budget: int
    version: int
    skill_ids: list[str]
    created_by: str | None
    created_at: str | None


def _actor(request: Request) -> str | None:
    return getattr(request.state, "user_id", None)


@router.get("/api/presets", response_model=list[PresetOut],
            summary="Latest version of each preset: global ones, plus the project's when project_id is given")
def list_presets(project_id: str | None = None, db: Session = Depends(get_db)) -> list[dict]:
    return presets.list_presets(db, project_id)


@router.post("/api/presets", response_model=PresetOut, status_code=201,
             summary="Create a preset; every named Skill must be enabled")
def create_preset(body: PresetIn, request: Request, db: Session = Depends(get_db)) -> dict:
    return presets.create_preset(
        db, name=body.name, role_id=body.role_id, model_route=body.model_route,
        token_budget=body.token_budget, skill_ids=body.skill_ids, project_id=body.project_id,
        actor=_actor(request), fallback_chain=body.fallback_chain)


@router.get("/api/presets/{preset_id}", response_model=PresetOut, summary="Show one preset version")
def show_preset(preset_id: str, db: Session = Depends(get_db)) -> dict:
    return presets.preset_view(db, presets.get_preset(db, preset_id))


@router.put("/api/presets/{preset_id}", response_model=PresetOut,
            summary="Save a new version of a preset; every named Skill must be enabled")
def update_preset(preset_id: str, body: PresetPatch, request: Request, db: Session = Depends(get_db)) -> dict:
    return presets.update_preset(db, preset_id, body.model_dump(exclude_unset=True), _actor(request))


@router.get("/api/presets/{preset_id}/versions", response_model=list[PresetOut],
            summary="Retained versions of a preset, newest first")
def preset_versions(preset_id: str, db: Session = Depends(get_db)) -> list[dict]:
    return presets.version_history(db, preset_id)
