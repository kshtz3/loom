"""Model_Preset store: named, versioned bindings of role, model route, default Skills and token budget.

Each save appends a row with the next version number (BR-PRESET-001.2). A preset is global or bound
to one project (BR-PRESET-001.3). A save naming a Skill that is not enabled is rejected
(BR-PRESET-001.5). The database trigger keeps the latest `PRESET_VERSIONS_RETAINED` versions.
"""
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from lib.exceptions import ConflictError, NotFoundError, ValidationFailed
from lib.timeutil import iso, new_id
from models.preset import GLOBAL_SCOPE, Preset, PresetSkill
from models.project import Project
from models.skill import Skill
from services import audit


def _skill_ids(db: Session, preset_id: str) -> list[str]:
    return list(db.scalars(select(PresetSkill.skill_id).where(PresetSkill.preset_id == preset_id)
                           .order_by(PresetSkill.skill_id)))


def preset_view(db: Session, row: Preset) -> dict:
    return {
        "id": row.id, "name": row.name, "project_id": row.project_id, "role_id": row.role_id,
        "model_route": row.model_route_json, "token_budget": row.token_budget, "version": row.version,
        "skill_ids": _skill_ids(db, row.id), "created_by": row.created_by,
        "created_at": iso(row.created_at),
    }


def get_preset(db: Session, preset_id: str) -> Preset:
    row = db.get(Preset, preset_id)
    if row is None:
        raise NotFoundError(f"preset {preset_id} not found")
    return row


def _latest(db: Session, scope_key: str, name: str) -> Preset | None:
    return db.scalars(select(Preset).where(Preset.scope_key == scope_key, Preset.name == name)
                      .order_by(Preset.version.desc()).limit(1)).first()


def check_skills_enabled(db: Session, skill_ids: list[str]) -> list[str]:
    """Return the de-duplicated ids, or raise naming every unknown or disabled Skill."""
    unique = sorted(set(skill_ids))
    rows = {row.id: row for row in db.scalars(select(Skill).where(Skill.id.in_(unique)))} if unique else {}
    missing = [item for item in unique if item not in rows]
    if missing:
        raise NotFoundError("unknown skill: " + ", ".join(missing))
    disabled = [rows[item].name for item in unique if not rows[item].enabled]
    if disabled:
        raise ConflictError("skill is not enabled: " + ", ".join(disabled), field="skill_ids")
    return unique


def _append(db: Session, scope_key: str, project_id: str | None, name: str, values: dict, skill_ids: list[str],
            actor: str | None) -> Preset:
    previous = _latest(db, scope_key, name)
    row = Preset(id=new_id("pre"), project_id=project_id, scope_key=scope_key, name=name,
                 version=(previous.version if previous else 0) + 1, created_by=actor, **values)
    try:
        db.add(row)
        db.flush()
        db.add_all(PresetSkill(preset_id=row.id, skill_id=item) for item in skill_ids)
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise ConflictError(f"preset {name} was saved concurrently; retry", retryable=True) from exc
    audit.record("preset.save", actor_user_id=actor, project_id=project_id,
                 target=f"preset:{row.id} {name} v{row.version}")
    return row


def create_preset(db: Session, *, name: str, role_id: str, model_route: dict, token_budget: int,
                  skill_ids: list[str], project_id: str | None = None, actor: str | None = None) -> dict:
    """Create version 1 of a new preset. The name must be unused in its scope."""
    if project_id is not None and db.get(Project, project_id) is None:
        raise NotFoundError(f"project {project_id} not found")
    scope_key = project_id or GLOBAL_SCOPE
    if _latest(db, scope_key, name) is not None:
        raise ConflictError(f"preset {name} already exists in this scope", field="name")
    chosen = check_skills_enabled(db, skill_ids)
    values = {"role_id": role_id, "model_route_json": model_route, "token_budget": token_budget}
    return preset_view(db, _append(db, scope_key, project_id, name, values, chosen, actor))


def update_preset(db: Session, preset_id: str, changes: dict, actor: str | None = None) -> dict:
    """Append a new version of the preset `preset_id` belongs to. Unset keys keep the latest value.

    `changes` may hold role_id, model_route, token_budget and skill_ids.
    """
    row = get_preset(db, preset_id)
    latest = _latest(db, row.scope_key, row.name) or row
    skills = changes.get("skill_ids")
    chosen = check_skills_enabled(db, skills) if skills is not None else _skill_ids(db, latest.id)
    if skills is None and chosen:
        chosen = check_skills_enabled(db, chosen)
    values = {
        "role_id": changes.get("role_id") or latest.role_id,
        "model_route_json": changes["model_route"] if changes.get("model_route") is not None
        else latest.model_route_json,
        "token_budget": changes["token_budget"] if changes.get("token_budget") is not None
        else latest.token_budget,
    }
    if values["token_budget"] < 1:
        raise ValidationFailed("token_budget must be at least 1", field="token_budget")
    return preset_view(db, _append(db, row.scope_key, row.project_id, row.name, values, chosen, actor))


def list_presets(db: Session, project_id: str | None = None) -> list[dict]:
    """Latest version of every preset visible to `project_id`: global ones plus that project's own."""
    scopes = [GLOBAL_SCOPE] + ([project_id] if project_id else [])
    rows = db.scalars(select(Preset).where(Preset.scope_key.in_(scopes))
                      .order_by(Preset.scope_key, Preset.name, Preset.version.desc()))
    latest: dict[tuple[str, str], Preset] = {}
    for row in rows:
        latest.setdefault((row.scope_key, row.name), row)
    return [preset_view(db, item) for item in latest.values()]


def version_history(db: Session, preset_id: str) -> list[dict]:
    row = get_preset(db, preset_id)
    rows = db.scalars(select(Preset).where(Preset.scope_key == row.scope_key, Preset.name == row.name)
                      .order_by(Preset.version.desc()))
    return [preset_view(db, item) for item in rows]
