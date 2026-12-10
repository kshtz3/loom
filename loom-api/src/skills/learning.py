"""Distilled cross-project agent learning service for fresh-context loop handoffs."""
from __future__ import annotations

from sqlalchemy import Integer, case, func, select
from sqlalchemy.orm import Session

from lib.exceptions import ValidationFailed
from lib.timeutil import iso, new_id
from models.skill import AgentLearning

MAX_LESSONS_LIMIT = 100
DEFAULT_BRIEF_MAX_CHARS = 1200


def _clean_required(value: str, field: str, max_len: int | None = None) -> str:
    cleaned = (value or "").strip()
    if not cleaned:
        raise ValidationFailed(f"{field} must not be empty", field=field)
    if max_len is not None and len(cleaned) > max_len:
        return cleaned[:max_len]
    return cleaned


def _lesson_view(row: AgentLearning) -> dict:
    return {
        "id": row.id,
        "role_tag": row.role_tag,
        "skill_id": row.skill_id,
        "attempt_id": row.attempt_id,
        "outcome_passed": bool(row.outcome_passed),
        "failure_category": row.failure_category,
        "lesson_learned": row.lesson_learned,
        "tokens_saved": int(row.tokens_saved or 0),
        "created_at": iso(row.created_at),
    }


def record_lesson(
    db: Session,
    *,
    role_tag: str,
    attempt_id: str,
    outcome_passed: bool,
    lesson_learned: str,
    skill_id: str | None = None,
    failure_category: str | None = None,
    tokens_saved: int = 0,
) -> AgentLearning:
    """Persist one distilled lesson learned from an attempt or verification gate."""
    role = _clean_required(role_tag, "role_tag", 64).lower()
    attempt = _clean_required(attempt_id, "attempt_id", 64)
    lesson = _clean_required(lesson_learned, "lesson_learned")
    category = (failure_category or "").strip()[:64] or None
    row = AgentLearning(
        id=new_id("lrn"),
        role_tag=role,
        skill_id=(skill_id or "").strip()[:64] or None,
        attempt_id=attempt,
        outcome_passed=bool(outcome_passed),
        failure_category=category,
        lesson_learned=lesson,
        tokens_saved=max(0, int(tokens_saved)),
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


def list_lessons(
    db: Session,
    *,
    role_tag: str | None = None,
    skill_id: str | None = None,
    outcome_passed: bool | None = None,
    limit: int = 20,
) -> list[dict]:
    """Return recent distilled lessons ordered newest first."""
    bounded = max(1, min(int(limit), MAX_LESSONS_LIMIT))
    query = select(AgentLearning).order_by(AgentLearning.created_at.desc(), AgentLearning.id.desc())
    if role_tag is not None and role_tag.strip():
        query = query.where(AgentLearning.role_tag == role_tag.strip().lower())
    if skill_id is not None and skill_id.strip():
        query = query.where(AgentLearning.skill_id == skill_id.strip())
    if outcome_passed is not None:
        query = query.where(AgentLearning.outcome_passed.is_(bool(outcome_passed)))
    return [_lesson_view(row) for row in db.scalars(query.limit(bounded))]


def format_learning_brief(lessons: list[dict], *, max_chars: int = DEFAULT_BRIEF_MAX_CHARS) -> str:
    """Format compact high-signal lessons within a strict character budget for fresh context."""
    if not lessons or max_chars <= 0:
        return ""
    lines: list[str] = []
    used = 0
    for item in lessons:
        tag = "PASS" if item.get("outcome_passed") else f"FAIL:{item.get('failure_category') or 'general'}"
        text = " ".join(str(item.get("lesson_learned") or "").split())
        if not text:
            continue
        entry = f"[{tag}] {text}"
        cost = len(entry) + (1 if lines else 0)
        if used + cost > max_chars:
            break
        lines.append(entry)
        used += cost
    return "\n".join(lines)


def summarize_role_learnings(
    db: Session,
    role_tag: str,
    *,
    limit: int = 5,
    max_chars: int = DEFAULT_BRIEF_MAX_CHARS,
) -> dict:
    """Aggregate role outcome totals and format a compact fresh-context lesson brief."""
    role = _clean_required(role_tag, "role_tag", 64).lower()
    passed_expr = func.coalesce(
        func.sum(case((AgentLearning.outcome_passed.is_(True), 1), else_=0).cast(Integer)), 0
    )
    total_runs, total_passes, total_tokens_saved = db.execute(
        select(
            func.count(AgentLearning.id),
            passed_expr,
            func.coalesce(func.sum(AgentLearning.tokens_saved), 0),
        ).where(AgentLearning.role_tag == role)
    ).one()
    lessons = list_lessons(db, role_tag=role, limit=limit)
    runs = int(total_runs or 0)
    passes = int(total_passes or 0)
    return {
        "role_tag": role,
        "total_lessons": runs,
        "passes": passes,
        "failures": runs - passes,
        "tokens_saved": int(total_tokens_saved or 0),
        "brief": format_learning_brief(lessons, max_chars=max_chars),
        "lessons": lessons,
    }
