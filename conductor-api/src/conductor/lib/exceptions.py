"""Typed domain exceptions mapped to HTTP status codes."""


class ConductorError(Exception):
    """Base class for all Conductor domain errors."""

    status_code = 400
    code = "conductor_error"

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


class NotFoundError(ConductorError):
    status_code = 404
    code = "not_found"


class ConflictError(ConductorError):
    status_code = 409
    code = "conflict"


class ValidationFailed(ConductorError):
    status_code = 422
    code = "validation_failed"


class ScopeViolation(ConductorError):
    status_code = 403
    code = "scope_violation"


class EmergencyStopActive(ConductorError):
    status_code = 423
    code = "emergency_stop"


class OrchestratorUnavailable(ConductorError):
    status_code = 503
    code = "orchestrator_unavailable"
