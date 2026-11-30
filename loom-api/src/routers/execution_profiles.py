"""Execution_Profile routes and per-project versioned workspace configuration."""
from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from lib.db import get_db
from profiles import store, workspace_config

router = APIRouter(tags=["workspace"])


class ProfileIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    description: str = Field(default="", max_length=500)
    image: str = Field(min_length=1, max_length=300)
    cpu_limit: float = Field(gt=0, le=64)
    memory_limit_mb: int = Field(ge=64, le=262_144)
    disk_limit_mb: int = Field(ge=64, le=2_097_152)
    egress_policy: dict = Field(default_factory=dict, description="Only a list named mirrors is allowed")
    env: dict[str, str] = Field(default_factory=dict)
    tools: list[str] = Field(default_factory=list)
    project_id: str | None = Field(default=None, description="Omit for a global profile")


class ProfilePatch(BaseModel):
    description: str | None = Field(default=None, max_length=500)
    image: str | None = Field(default=None, min_length=1, max_length=300)
    cpu_limit: float | None = Field(default=None, gt=0, le=64)
    memory_limit_mb: int | None = Field(default=None, ge=64, le=262_144)
    disk_limit_mb: int | None = Field(default=None, ge=64, le=2_097_152)
    egress_policy: dict | None = None
    env: dict[str, str] | None = None
    tools: list[str] | None = None


class ProfileOut(BaseModel):
    id: str
    name: str
    project_id: str | None
    description: str
    image: str
    cpu_limit: float
    memory_limit_mb: int
    disk_limit_mb: int
    egress_policy: dict
    env: dict
    tools: list[str]
    created_at: str | None
    updated_at: str | None


class WorkspaceConfigIn(BaseModel):
    profile_id: str = Field(min_length=1, max_length=64)
    docker_host: str | None = Field(default=None, max_length=300,
                                    description="Remote host such as tcp://host:2376 or ssh://user@host")


class WorkspaceConfigOut(BaseModel):
    id: str
    project_id: str
    version: int
    profile_id: str | None
    docker_host: str | None
    profile_snapshot: dict
    created_by: str | None
    created_at: str | None


def _actor(request: Request) -> str | None:
    return getattr(request.state, "user_id", None)


@router.get("/api/execution-profiles", response_model=list[ProfileOut],
            summary="Global execution profiles, plus the project's own when project_id is given")
def list_profiles(project_id: str | None = None, db: Session = Depends(get_db)) -> list[dict]:
    return store.list_profiles(db, project_id)


@router.post("/api/execution-profiles", response_model=ProfileOut, status_code=201,
             summary="Create an execution profile")
def create_profile(body: ProfileIn, request: Request, db: Session = Depends(get_db)) -> dict:
    values = body.model_dump(exclude={"name", "project_id"})
    return store.create_profile(db, name=body.name, values=values, project_id=body.project_id,
                                actor=_actor(request))


@router.get("/api/execution-profiles/{profile_id}", response_model=ProfileOut,
            summary="Show one execution profile")
def show_profile(profile_id: str, db: Session = Depends(get_db)) -> dict:
    return store.profile_view(store.get_profile(db, profile_id))


@router.put("/api/execution-profiles/{profile_id}", response_model=ProfileOut,
            summary="Edit a profile; only containers created afterward use the change")
def update_profile(profile_id: str, body: ProfilePatch, request: Request, db: Session = Depends(get_db)) -> dict:
    return store.update_profile(db, profile_id, body.model_dump(exclude_unset=True), _actor(request))


@router.delete("/api/execution-profiles/{profile_id}", status_code=204,
               summary="Delete an execution profile")
def delete_profile(profile_id: str, request: Request, db: Session = Depends(get_db)) -> Response:
    store.delete_profile(db, profile_id, _actor(request))
    return Response(status_code=204)


@router.get("/api/projects/{project_id}/workspace-config", response_model=WorkspaceConfigOut | None,
            summary="Latest workspace config of a project, or null when none was saved")
def show_config(project_id: str, db: Session = Depends(get_db)) -> dict | None:
    return workspace_config.current_config(db, project_id)


@router.put("/api/projects/{project_id}/workspace-config", response_model=WorkspaceConfigOut,
            summary="Save a new workspace config version; the latest 10 versions are kept")
def save_config(project_id: str, body: WorkspaceConfigIn, request: Request,
                db: Session = Depends(get_db)) -> dict:
    return workspace_config.save_config(db, project_id, body.profile_id, body.docker_host, _actor(request))


@router.get("/api/projects/{project_id}/workspace-config/versions", response_model=list[WorkspaceConfigOut],
            summary="Retained workspace config versions, newest first")
def config_versions(project_id: str, db: Session = Depends(get_db)) -> list[dict]:
    return workspace_config.config_history(db, project_id)
