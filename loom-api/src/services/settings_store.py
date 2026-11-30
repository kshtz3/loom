"""Runtime settings editable from the console, with defaults and ranges."""
from typing import Any

from sqlalchemy.orm import Session

from config import settings as static
from lib.exceptions import ValidationFailed
from models.system import Setting
from services import events

DEFAULTS: dict[str, Any] = {
    "orchestrator_model": static.ollama_model,
    "max_parallel_runs": 6,
    "max_agents_per_project": 4,
    "run_timeout_seconds": 1800,
    "run_lease_seconds": 180,
    "max_task_attempts": 3,
    "retry_backoff_seconds": 30,
    "platform_backoff_seconds": 15,
    "platform_backoff_max_seconds": 900,
    "review_enabled": True,
    "ide_claim_timeout_seconds": 900,
    "heartbeat_timeout_seconds": 180,
    "inference_timeout_seconds": 900,
    "max_plan_tasks": 10,
    "max_replans": 2,
    "approval_timeout_hours": 24,
}

RANGES: dict[str, tuple[int, int]] = {
    "max_parallel_runs": (1, 16),
    "max_agents_per_project": (1, 16),
    "run_timeout_seconds": (120, 7200),
    "run_lease_seconds": (60, 1800),
    "max_task_attempts": (1, 5),
    "retry_backoff_seconds": (0, 3600),
    "platform_backoff_seconds": (0, 3600),
    "platform_backoff_max_seconds": (1, 86400),
    "ide_claim_timeout_seconds": (60, 7200),
    "heartbeat_timeout_seconds": (30, 3600),
    "inference_timeout_seconds": (30, 3600),
    "max_plan_tasks": (1, 20),
    "max_replans": (0, 5),
    "approval_timeout_hours": (1, 720),
}


def get_all(db: Session) -> dict[str, Any]:
    stored = {row.key: row.value.get("v") for row in db.query(Setting).all()}
    return {key: stored.get(key, default) for key, default in DEFAULTS.items()}


def get(db: Session, key: str) -> Any:
    row = db.get(Setting, key)
    return row.value.get("v") if row else DEFAULTS[key]


def _coerce(key: str, value: Any) -> Any:
    default = DEFAULTS[key]
    if isinstance(default, bool):
        if not isinstance(value, bool):
            raise ValidationFailed(f"{key} must be true or false")
        return value
    if isinstance(default, int):
        if isinstance(value, bool) or not isinstance(value, int):
            raise ValidationFailed(f"{key} must be an integer")
        low, high = RANGES[key]
        if not low <= value <= high:
            raise ValidationFailed(f"{key} must be between {low} and {high}")
        return value
    if not isinstance(value, str) or not value.strip():
        raise ValidationFailed(f"{key} must be a non-empty string")
    return value.strip()


def update(db: Session, changes: dict[str, Any], actor: str = "operator") -> dict[str, Any]:
    unknown = set(changes) - set(DEFAULTS)
    if unknown:
        raise ValidationFailed(f"unknown settings: {sorted(unknown)}")
    for key, raw in changes.items():
        value = _coerce(key, raw)
        row = db.get(Setting, key)
        if row is None:
            db.add(Setting(key=key, value={"v": value}))
        else:
            row.value = {"v": value}
    events.record(db, "settings.updated", f"Settings changed: {', '.join(sorted(changes))}",
                  actor=actor, data={"changes": changes})
    db.commit()
    return get_all(db)
