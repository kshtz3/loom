"""Loom container labels and the ownership guard (BR-CTR-001).

Every container the manager creates carries `loom.project` and `loom.task`. The manager refuses to
inspect, change or destroy any container that lacks both labels, so legacy `cf-*` containers and the
Loom platform's own services are never touched. A route scoped to one project also refuses
containers that belong to another project.
"""
from collections.abc import Mapping

from lib.exceptions import ScopeViolation

PROJECT_LABEL = "loom.project"
TASK_LABEL = "loom.task"
PROFILE_LABEL = "loom.profile"
POOL_LABEL = "loom.pool"
MANAGED_LABEL = "loom.managed"
NAME_PREFIX = "loom-sbx-"
POOL_TASK = "pool"


def loom_labels(project_id: str, task_id: str, profile_id: str | None = None, pooled: bool = False,
                extra: Mapping[str, str] | None = None) -> dict[str, str]:
    """Labels for a new managed container."""
    labels = {MANAGED_LABEL: "true", PROJECT_LABEL: project_id, TASK_LABEL: task_id}
    if profile_id:
        labels[PROFILE_LABEL] = profile_id
    if pooled:
        labels[POOL_LABEL] = "true"
    labels.update(extra or {})
    return labels


def is_loom_container(labels: Mapping[str, str] | None) -> bool:
    """True only when both the project and task labels are present and non-empty."""
    labels = labels or {}
    return bool(labels.get(PROJECT_LABEL)) and bool(labels.get(TASK_LABEL))


def require_loom_container(labels: Mapping[str, str] | None, project_id: str | None = None) -> dict[str, str]:
    """Return the labels, or raise ScopeViolation when the container is not Loom's or not this project's."""
    if not is_loom_container(labels):
        raise ScopeViolation("container is not managed by Loom and cannot be touched")
    if project_id is not None and labels[PROJECT_LABEL] != project_id:
        raise ScopeViolation("container belongs to another project")
    return dict(labels)


def container_name(project_id: str, task_id: str, suffix: str) -> str:
    """A docker-safe name that always starts with the Loom sandbox prefix."""
    safe = "".join(ch if ch.isalnum() or ch in "_.-" else "-" for ch in f"{project_id}-{task_id}")[:60]
    return f"{NAME_PREFIX}{safe}-{suffix}"
