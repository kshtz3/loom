"""Execution_Profile store: shipped editable defaults plus operator and per-project profiles.

A profile is read when a container is created, so an edit reaches containers created afterward and
never touches running ones (BR-WS-001.4).
"""
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from lib.exceptions import ConflictError, NotFoundError
from lib.timeutil import iso, new_id
from models.execution_profile import GLOBAL_SCOPE, ExecutionProfile
from models.project import Project
from profiles.defaults import SHIPPED_PROFILES
from profiles.spec import clean_spec
from services import audit


def profile_view(row: ExecutionProfile) -> dict:
    return {
        "id": row.id, "name": row.name, "project_id": row.project_id, "description": row.description,
        "image": row.image, "cpu_limit": row.cpu_limit, "memory_limit_mb": row.memory_limit_mb,
        "disk_limit_mb": row.disk_limit_mb, "egress_policy": row.egress_policy_json, "env": row.env_json,
        "tools": row.tools_json, "created_at": iso(row.created_at), "updated_at": iso(row.updated_at),
    }


def _shipped_row(item: dict) -> ExecutionProfile:
    spec = clean_spec({**item, "egress_policy": {"mirrors": item["mirrors"]}})
    return ExecutionProfile(id=item["id"], project_id=None, scope_key=GLOBAL_SCOPE, name=item["name"], **spec)


def ensure_defaults(db: Session) -> None:
    """Insert the shipped profiles when no global profile exists. Later edits and deletes stay."""
    if db.scalars(select(ExecutionProfile.id).where(ExecutionProfile.scope_key == GLOBAL_SCOPE).limit(1)).first():
        return
    try:
        db.add_all(_shipped_row(item) for item in SHIPPED_PROFILES)
        db.commit()
    except IntegrityError:
        db.rollback()


def get_profile(db: Session, profile_id: str) -> ExecutionProfile:
    row = db.get(ExecutionProfile, profile_id)
    if row is None:
        ensure_defaults(db)
        row = db.get(ExecutionProfile, profile_id)
    if row is None:
        raise NotFoundError(f"execution profile {profile_id} not found")
    return row


def list_profiles(db: Session, project_id: str | None = None) -> list[dict]:
    """Global profiles, plus the project's own when `project_id` is given."""
    ensure_defaults(db)
    scopes = [GLOBAL_SCOPE] + ([project_id] if project_id else [])
    rows = db.scalars(select(ExecutionProfile).where(ExecutionProfile.scope_key.in_(scopes))
                      .order_by(ExecutionProfile.scope_key, ExecutionProfile.name))
    return [profile_view(row) for row in rows]


def _save(db: Session, row: ExecutionProfile, actor: str | None, action: str) -> dict:
    try:
        db.add(row)
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise ConflictError(f"execution profile {row.name} already exists in this scope", field="name") from exc
    audit.record(action, actor_user_id=actor, project_id=row.project_id, target=f"execution-profile:{row.id} {row.name}")
    return profile_view(row)


def create_profile(db: Session, *, name: str, values: dict, project_id: str | None = None,
                   actor: str | None = None) -> dict:
    """Create a profile. `values` holds image, cpu_limit, memory_limit_mb, disk_limit_mb and optional extras."""
    if project_id is not None and db.get(Project, project_id) is None:
        raise NotFoundError(f"project {project_id} not found")
    ensure_defaults(db)
    row = ExecutionProfile(id=new_id("prf"), project_id=project_id, scope_key=project_id or GLOBAL_SCOPE,
                           name=name, **clean_spec(values))
    return _save(db, row, actor, "execution_profile.create")


def update_profile(db: Session, profile_id: str, changes: dict, actor: str | None = None) -> dict:
    """Edit a profile in place. Unset keys keep their value; the name cannot change."""
    row = get_profile(db, profile_id)
    current = profile_view(row)
    merged = clean_spec({**current, **{key: value for key, value in changes.items() if value is not None}})
    for key, value in merged.items():
        setattr(row, key, value)
    return _save(db, row, actor, "execution_profile.update")


def delete_profile(db: Session, profile_id: str, actor: str | None = None) -> None:
    row = get_profile(db, profile_id)
    project_id, name = row.project_id, row.name
    db.delete(row)
    db.commit()
    audit.record("execution_profile.delete", actor_user_id=actor, project_id=project_id,
                 target=f"execution-profile:{profile_id} {name}")
