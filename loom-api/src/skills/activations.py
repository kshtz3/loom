"""Recent Skill activations of one project, with the Router's reasoning and fallback flag."""
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from lib.timeutil import iso
from models.coordination import Attempt
from models.skill import Skill, SkillActivation, SkillVersion
from models.work import Task

MAX_LIMIT = 200


def list_for_project(db: Session, project_id: str, limit: int = 50) -> list[dict[str, Any]]:
    """Newest first. A row belongs to the project of the Task its Attempt ran for."""
    query = (select(SkillActivation, Skill.id, Skill.name, SkillVersion.version, Attempt.task_id)
             .join(SkillVersion, SkillVersion.id == SkillActivation.skill_version_id)
             .join(Skill, Skill.id == SkillVersion.skill_id)
             .join(Attempt, Attempt.id == SkillActivation.attempt_id)
             .join(Task, Task.id == Attempt.task_id)
             .where(Task.project_id == project_id)
             .order_by(SkillActivation.created_at.desc()).limit(max(1, min(limit, MAX_LIMIT))))
    return [{"id": row.id, "attempt_id": row.attempt_id, "task_id": task_id, "agent_id": row.agent_id,
             "skill_id": skill_id, "skill_name": name, "skill_version": version,
             "reasoning": row.reasoning_text, "used_fallback": row.used_fallback,
             "created_at": iso(row.created_at)}
            for row, skill_id, name, version, task_id in db.execute(query)]
