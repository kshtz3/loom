"""Structured domain errors and the single exception-to-envelope mapping."""
from typing import Any

INTERNAL_CODE = "internal_error"
INTERNAL_MESSAGE = "Internal server error"


class LoomError(Exception):
    """Base class for all Loom domain errors."""

    status_code = 400
    code = "loom_error"
    retryable = False

    def __init__(self, message: str, field: str | None = None, retryable: bool | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.field = field
        if retryable is not None:
            self.retryable = retryable


class NotFoundError(LoomError):
    """The requested record does not exist."""

    status_code = 404
    code = "not_found"


class AuthenticationError(LoomError):
    """The caller is not authenticated or the session is no longer valid."""

    status_code = 401
    code = "unauthorized"


class AuthorizationError(LoomError):
    """The caller is authenticated but lacks the role or membership for the action."""

    status_code = 403
    code = "forbidden"


class ConflictError(LoomError):
    """The request conflicts with current state."""

    status_code = 409
    code = "conflict"


class ValidationFailed(LoomError):
    """The request payload failed validation."""

    status_code = 422
    code = "validation_failed"


class ScopeViolation(LoomError):
    """The action falls outside the permitted scope."""

    status_code = 403
    code = "scope_violation"


class KillSwitchActive(LoomError):
    """A kill switch covers the agent, project or platform, so new work is refused."""

    status_code = 423
    code = "kill_switch_active"


class NotImplementedYet(LoomError):
    """The route exists but its behavior waits on another component."""

    status_code = 501
    code = "not_implemented"


class OrchestratorUnavailable(LoomError):
    """The orchestrator model could not be reached."""

    status_code = 503
    code = "orchestrator_unavailable"
    retryable = True


def success_envelope(data: Any) -> dict[str, Any]:
    """Wrap a successful payload as `{"data": ..., "error": None}`."""
    return {"data": data, "error": None}


def error_envelope(code: str, message: str, field: str | None = None,
                   retryable: bool = False) -> dict[str, Any]:
    """Build the failure envelope with the four structured error fields."""
    error = {"code": code, "message": message, "field": field, "retryable": retryable}
    return {"data": None, "error": error}


def exception_to_response(exc: BaseException) -> tuple[int, dict[str, Any]]:
    """Map any exception to an HTTP status and envelope. Unknown errors never leak details."""
    if isinstance(exc, LoomError):
        return exc.status_code, error_envelope(exc.code, exc.message, exc.field, exc.retryable)
    return 500, error_envelope(INTERNAL_CODE, INTERNAL_MESSAGE)
