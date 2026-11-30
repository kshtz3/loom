"""Versioned per-project workspace configuration (BR-WS-001.3, 4.5).

Each save appends a row naming the chosen Execution_Profile and optional remote Docker host, with a
snapshot of the profile as it was. The database trigger keeps the latest `WORKSPACE_VERSIONS_RETAINED`
versions per project. Container creation calls `effective_settings`, which reads the live profile, so
profile edits reach only containers created afterward.
"""
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from lib.exceptions import ConflictError, NotFoundError, ValidationFailed
from lib.timeutil import iso, new_id
from models.execution_profile import GLOBAL_SCOPE, ExecutionProfile, WorkspaceConfig
from models.project import Project
from profiles.defaults import DEFAULT_PROFILE_NAME
from profiles.spec import clean_docker_host
from profiles.store import ensure_defaults, get_profile, profile_view
from services import audit


def config_view(row: WorkspaceConfig) -> dict:
    return {
        "id": row.id, "project_id": row.project_id, "version": row.version, "profile_id": row.profile_id,
        "docker_host": row.docker_host, "profile_snapshot": row.execution_profile_json,
        "created_by": row.created_by, "created_at": iso(row.created_at),
    }


def _latest(db: Session, project_id: str) -> WorkspaceConfig | None:
    return db.scalars(select(WorkspaceConfig).where(WorkspaceConfig.project_id == project_id)
                      .order_by(WorkspaceConfig.version.desc()).limit(1)).first()


def save_config(db: Session, project_id: str, profile_id: str, docker_host: str | None = None,
                actor: str | None = None) -> dict:
    """Append a new workspace config version for the project."""
    if db.get(Project, project_id) is None:
        raise NotFoundError(f"project {project_id} not found")
    profile = get_profile(db, profile_id)
    if profile.project_id not in (None, project_id):
        raise ValidationFailed("profile belongs to another project", field="profile_id")
    previous = _latest(db, project_id)
    row = WorkspaceConfig(id=new_id("wsc"), project_id=project_id, profile_id=profile.id,
                          version=(previous.version if previous else 0) + 1,
                          execution_profile_json=profile_view(profile), docker_host=clean_docker_host(docker_host),
                          created_by=actor)
    try:
        db.add(row)
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise ConflictError("workspace config was saved concurrently; retry", retryable=True) from exc
    audit.record("workspace_config.save", actor_user_id=actor, project_id=project_id,
                 target=f"workspace-config:{row.id} v{row.version}")
    return config_view(row)


def current_config(db: Session, project_id: str) -> dict | None:
    row = _latest(db, project_id)
    return config_view(row) if row else None


def config_history(db: Session, project_id: str) -> list[dict]:
    """Retained versions, newest first."""
    rows = db.scalars(select(WorkspaceConfig).where(WorkspaceConfig.project_id == project_id)
                      .order_by(WorkspaceConfig.version.desc()))
    return [config_view(row) for row in rows]


def _default_profile(db: Session) -> ExecutionProfile | None:
    ensure_defaults(db)
    return db.scalars(select(ExecutionProfile).where(ExecutionProfile.scope_key == GLOBAL_SCOPE,
                                                     ExecutionProfile.name == DEFAULT_PROFILE_NAME)).first()


def effective_settings(db: Session, project_id: str) -> dict:
    """Profile and Docker host a new container for `project_id` should use, read at creation time.

    Without a saved config the shipped general-development profile on the local host applies. If the
    configured profile was deleted, the snapshot saved with the config is used.
    """
    config = _latest(db, project_id)
    if config is None:
        default = _default_profile(db)
        return {"config_version": None, "docker_host": None, "profile": profile_view(default) if default else None}
    live = db.get(ExecutionProfile, config.profile_id) if config.profile_id else None
    return {"config_version": config.version, "docker_host": config.docker_host,
            "profile": profile_view(live) if live else config.execution_profile_json}
