"""Token-derived identity and project scope enforcement for MCP tool arguments."""
import inspect
from collections.abc import Callable
from typing import Any

from lib.auth import CallerIdentity
from lib.errors import CrossProjectAccessError, ValidationFailed

PROJECT_SCOPE_FIELDS: tuple[str, ...] = (
    "project_id",
    "target_project_id",
    "resource_project_id",
)


def _allowed_projects(identity: CallerIdentity) -> set[str]:
    if identity.auth_type == "api_key":
        return set(identity.project_ids)
    return {identity.project_id} if identity.project_id else set()


def resolve_scoped_args(
    identity: CallerIdentity,
    arguments: dict[str, Any] | None,
) -> dict[str, Any]:
    """Enforce project scope and overwrite identity fields from verified CallerIdentity."""
    if arguments is not None and not isinstance(arguments, dict):
        raise ValidationFailed("Tool arguments must be a JSON object", field="arguments")

    scoped = dict(arguments or {})
    allowed_projects = _allowed_projects(identity)
    for key in PROJECT_SCOPE_FIELDS:
        if key in scoped and scoped[key] not in allowed_projects:
            raise CrossProjectAccessError(
                f"Requested {key} does not match caller project scope",
                field=key,
                retryable=False,
            )

    if identity.auth_type != "api_key":
        if "agent_id" in scoped:
            scoped["agent_id"] = identity.agent_id
        if "attempt_id" in scoped:
            scoped["attempt_id"] = identity.attempt_id

    return scoped


def bind_execution_context(
    handler: Callable[..., Any],
    identity: CallerIdentity,
    scoped_args: dict[str, Any],
) -> dict[str, Any]:
    """Bind token-derived identity fields into handler arguments when accepted by its signature."""
    params = inspect.signature(handler).parameters
    bound = dict(scoped_args)
    if "agent_id" in params:
        if identity.auth_type == "api_key":
            if not (isinstance(bound.get("agent_id"), str) and bound["agent_id"].strip()):
                bound["agent_id"] = identity.agent_id
        else:
            bound["agent_id"] = identity.agent_id
    if "attempt_id" in params:
        bound["attempt_id"] = identity.attempt_id
    if "project_id" in params:
        if identity.auth_type == "api_key":
            if "project_id" not in bound and identity.project_id:
                bound["project_id"] = identity.project_id
        else:
            bound["project_id"] = identity.project_id
    return bound


__all__ = [
    "PROJECT_SCOPE_FIELDS",
    "bind_execution_context",
    "resolve_scoped_args",
]
