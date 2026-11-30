"""Carry out an approved Skill_Version promotion from `pending` to `active`.

A version proposed by a meta-skill starts as `pending` and is invisible to the
skill router until an operator Approval grants the promotion.
"""
import logging
from typing import Any

from sqlalchemy.orm import Session

from lib.exceptions import ConflictError, NotFoundError
from models.skill import SkillVersion
from services import audit, events

logger = logging.getLogger(__name__)

OPERATION = "promote_skill_version"
KIND = "skill_version"


def target_for(version_id: str) -> str:
    return f"{KIND}:{version_id}"


def execute(db: Session, approval: Any) -> dict[str, Any]:
    """Executor registered for a granted skill-version promotion."""
    version_id = approval.target.partition(":")[2]
    version = db.get(SkillVersion, version_id)
    if version is None:
        raise NotFoundError(f"skill version {version_id} not found")
    if version.status != "pending":
        raise ConflictError(f"skill version {version_id} is not pending (status {version.status})")
    version.status = "active"
    db.commit()
    events.record(db, "skill_version.promoted", f"Skill version {version_id} promoted to active",
                  actor=approval.decided_by or "system",
                  project_id=approval.project_id,
                  data={"approval_id": approval.id, "skill_version_id": version_id})
    audit.record("skill_version.promoted", actor_user_id=approval.decided_by or "system",
                 project_id=approval.project_id,
                 target=f"{approval.id}:{approval.operation}:{version_id}")
    return {"promoted": version_id}
