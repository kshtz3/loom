"""Kill-switch stop handling and the exit code taxonomy.\n\nA stop ends the run at the next safe point and is never retried. Exit codes tell the orchestrator who is to\nblame: only EXIT_FAILED counts as a task attempt, every other non-zero code is a platform condition.\n"""
from __future__ import annotations

import threading

EXIT_DONE = 0
EXIT_FAILED = 1
EXIT_STOPPED = 3
EXIT_TEMPORARY = 75
EXIT_AUTH = 77
EXIT_CONFIG_INVALID = 78

STOP_STATUSES = frozenset({423})
STOP_CODES = frozenset({"kill_switch_active"})
AUTH_STATUSES = frozenset({401, 403})
AUTH_CODES = frozenset({"unauthorized", "forbidden", "token_revoked", "session_revoked", "invalid_token",
                        "token_expired"})


class StopRequested(Exception):
    """The platform or the container runtime told this agent to stop."""


class AuthRejected(Exception):
    """The platform refused the Session_Token (invalid, expired or revoked). Retrying cannot help."""


class StopFlag:
    """Thread-safe flag set by a signal handler or by a revoked-token reply."""

    def __init__(self) -> None:
        self._event = threading.Event()
        self.reason = ""

    def set(self, reason: str) -> None:
        if not self._event.is_set():
            self.reason = reason
            self._event.set()

    def is_set(self) -> bool:
        return self._event.is_set()

    def raise_if_set(self) -> None:
        if self._event.is_set():
            raise StopRequested(self.reason)


def is_stop_reply(status: int, code: str = "") -> bool:
    """True when an HTTP status or an error code means the session was revoked or the kill switch is on."""
    return status in STOP_STATUSES or code in STOP_CODES


def is_auth_reply(status: int, code: str = "") -> bool:
    """True when an HTTP status or an error code means the Session_Token was refused."""
    return status in AUTH_STATUSES or code in AUTH_CODES
