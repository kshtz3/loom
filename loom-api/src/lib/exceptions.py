"""Typed domain exceptions mapped to HTTP status codes. Defined in loom-common."""
from loom_common.errors import (
    AuthenticationError,
    AuthorizationError,
    ConflictError,
    KillSwitchActive,
    LoomError,
    NotFoundError,
    NotImplementedYet,
    OrchestratorUnavailable,
    ScopeViolation,
    ValidationFailed,
)

__all__ = [
    "AuthenticationError",
    "AuthorizationError",
    "ConflictError",
    "KillSwitchActive",
    "LoomError",
    "NotFoundError",
    "NotImplementedYet",
    "OrchestratorUnavailable",
    "ScopeViolation",
    "ValidationFailed",
]
