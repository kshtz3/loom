"""Skill registry routes for loom-console: list, import, enable and disable, version history."""
from pathlib import Path
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, Field, field_validator
from sqlalchemy.orm import Session

from config import settings
from lib.db import get_db
from lib.exceptions import ValidationFailed
from skills import activations, learning, outcomes, registry
from skills.validator import SkillValidationError

router = APIRouter(tags=["skills"])

_DIRECTORY_NAME = r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$"


class SkillOut(BaseModel):
    id: str
    name: str
    description: str
    license: str | None
    in_house: bool
    source_url: str | None
    enabled: bool
    latest_version: int | None
    created_at: str | None


class SkillVersionOut(BaseModel):
    id: str
    skill_id: str
    version: int
    checksum: str
    body_tokens_estimate: int
    frontmatter: dict
    imported_at: str | None


class ActivationOut(BaseModel):
    id: str
    attempt_id: str
    task_id: str
    agent_id: str | None
    skill_id: str
    skill_name: str
    skill_version: int
    reasoning: str
    used_fallback: bool
    created_at: str | None


class ImportIn(BaseModel):
    directory: str = Field(pattern=_DIRECTORY_NAME, description="Skill folder name under the skills directory")
    source_url: str | None = Field(default=None, max_length=500)
    in_house: bool = False

    @field_validator("source_url")
    @classmethod
    def _http_url(cls, value: str | None) -> str | None:
        if value is None:
            return value
        parts = urlsplit(value)
        if parts.scheme not in ("http", "https") or not parts.netloc:
            raise ValueError("source_url must be an http or https URL")
        return value


class ImportOut(BaseModel):
    skill: SkillOut
    version: SkillVersionOut
    created: bool


class EnabledIn(BaseModel):
    enabled: bool


class ProposalDecisionIn(BaseModel):
    reason: str = Field(default="", max_length=2000)
    project_id: str | None = Field(default=None, max_length=64)


class ProposalDecisionOut(BaseModel):
    id: str
    skill_id: str
    version: int
    status: str
    approval_id: str | None = None


class ProposalOut(BaseModel):
    id: str
    skill_id: str
    skill_name: str
    version: int
    status: str
    checksum: str
    frontmatter: dict
    imported_at: str | None


class LearningIn(BaseModel):
    role_tag: str = Field(min_length=1, max_length=64)
    attempt_id: str = Field(min_length=1, max_length=64)
    outcome_passed: bool
    lesson_learned: str = Field(min_length=1, max_length=4000)
    skill_id: str | None = Field(default=None, max_length=64)
    failure_category: str | None = Field(default=None, max_length=64)
    tokens_saved: int = Field(default=0, ge=0)


class LearningOut(BaseModel):
    id: str
    role_tag: str
    skill_id: str | None
    attempt_id: str
    outcome_passed: bool
    failure_category: str | None
    lesson_learned: str
    tokens_saved: int
    created_at: str | None


class LearningBriefOut(BaseModel):
    role_tag: str
    total_lessons: int
    passes: int
    failures: int
    tokens_saved: int
    brief: str
    lessons: list[LearningOut]


def _actor(request: Request) -> str | None:
    return getattr(request.state, "user_id", None)


def _skill_directory(name: str) -> Path:
    root = Path(settings.skills_dir).resolve()
    candidate = root / name
    if candidate.is_symlink() or candidate.resolve().parent != root:
        raise ValidationFailed("directory must be a plain folder inside the skills directory",
                               field="directory")
    return candidate


@router.get("/api/skills", response_model=list[SkillOut], summary="List imported Skills")
def list_skills(db: Session = Depends(get_db)) -> list[dict]:
    return registry.list_skills(db)


@router.post("/api/skills/import", response_model=ImportOut, status_code=201,
             summary="Import a Skill directory as a new immutable version")
def import_skill(body: ImportIn, request: Request, db: Session = Depends(get_db)) -> dict:
    try:
        result = registry.import_skill(db, _skill_directory(body.directory), source_url=body.source_url,
                                       in_house=body.in_house, actor=_actor(request))
    except SkillValidationError as exc:
        raise ValidationFailed(exc.message, field=exc.field) from exc
    latest = registry.version_view(result.version)
    return {"skill": registry.skill_view(result.skill, result.version), "version": latest,
            "created": result.created}


@router.get("/api/skills/proposals", response_model=list[ProposalOut],
            summary="List pending Skill proposals")
def list_proposals(status: str = "pending", db: Session = Depends(get_db)) -> list[dict]:
    return outcomes.list_proposals(db, status=status)


@router.post("/api/skills/proposals/{proposal_id}/approve", response_model=ProposalDecisionOut,
             summary="Approve a pending Skill proposal and promote it to active")
def approve_proposal(proposal_id: str, body: ProposalDecisionIn, request: Request,
                     db: Session = Depends(get_db)) -> dict:
    actor = _actor(request) or "operator"
    return outcomes.approve_proposal(
        db, proposal_id, actor=actor, project_id=body.project_id, reason=body.reason
    )


@router.post("/api/skills/proposals/{proposal_id}/reject", response_model=ProposalDecisionOut,
             summary="Reject a pending Skill proposal")
def reject_proposal(proposal_id: str, body: ProposalDecisionIn, request: Request,
                    db: Session = Depends(get_db)) -> dict:
    actor = _actor(request) or "operator"
    return outcomes.reject_proposal(
        db, proposal_id, actor=actor, project_id=body.project_id, reason=body.reason
    )


@router.get("/api/projects/{project_id}/skill-activations", response_model=list[ActivationOut],
            summary="Recent Skill activations of a project with reasoning and fallback flag")
def project_activations(project_id: str, limit: int = Query(default=50, ge=1, le=activations.MAX_LIMIT),
                        db: Session = Depends(get_db)) -> list[dict]:
    return activations.list_for_project(db, project_id, limit)


@router.get("/api/skills/learnings", response_model=list[LearningOut],
            summary="List distilled agent learnings filtered by role, skill, or outcome")
def list_learnings(
    role_tag: str | None = None,
    skill_id: str | None = None,
    outcome_passed: bool | None = None,
    limit: int = Query(default=20, ge=1, le=learning.MAX_LESSONS_LIMIT),
    db: Session = Depends(get_db),
) -> list[dict]:
    return learning.list_lessons(
        db, role_tag=role_tag, skill_id=skill_id, outcome_passed=outcome_passed, limit=limit
    )


@router.post("/api/skills/learnings", response_model=LearningOut, status_code=201,
             summary="Record a distilled lesson learned for cross-attempt orchestrator learning")
def record_learning(body: LearningIn, db: Session = Depends(get_db)) -> dict:
    row = learning.record_lesson(
        db,
        role_tag=body.role_tag,
        attempt_id=body.attempt_id,
        outcome_passed=body.outcome_passed,
        lesson_learned=body.lesson_learned,
        skill_id=body.skill_id,
        failure_category=body.failure_category,
        tokens_saved=body.tokens_saved,
    )
    return {
        "id": row.id,
        "role_tag": row.role_tag,
        "skill_id": row.skill_id,
        "attempt_id": row.attempt_id,
        "outcome_passed": bool(row.outcome_passed),
        "failure_category": row.failure_category,
        "lesson_learned": row.lesson_learned,
        "tokens_saved": int(row.tokens_saved or 0),
        "created_at": row.created_at.isoformat() if row.created_at else None,
    }


@router.get("/api/skills/learnings/brief/{role_tag}", response_model=LearningBriefOut,
            summary="Summarize role learnings into a compact brief for fresh-context attempts")
def role_learning_brief(
    role_tag: str,
    limit: int = Query(default=5, ge=1, le=20),
    max_chars: int = Query(default=learning.DEFAULT_BRIEF_MAX_CHARS, ge=100, le=4000),
    db: Session = Depends(get_db),
) -> dict:
    return learning.summarize_role_learnings(db, role_tag, limit=limit, max_chars=max_chars)


@router.get("/api/skills/{skill_id}", response_model=SkillOut, summary="Show one Skill")
def show_skill(skill_id: str, db: Session = Depends(get_db)) -> dict:
    return registry.skill_detail(db, skill_id)


@router.get("/api/skills/{skill_id}/versions", response_model=list[SkillVersionOut],
            summary="Version history of a Skill, newest first")
def skill_versions(skill_id: str, db: Session = Depends(get_db)) -> list[dict]:
    return registry.version_history(db, skill_id)


@router.put("/api/skills/{skill_id}/enabled", response_model=SkillOut,
            summary="Enable or disable a Skill; enabling is license gated")
def set_enabled(skill_id: str, body: EnabledIn, request: Request, db: Session = Depends(get_db)) -> dict:
    return registry.set_enabled(db, skill_id, body.enabled, _actor(request))
