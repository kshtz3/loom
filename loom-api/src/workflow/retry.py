"""Bounded retry policy: counted attempt limit with a per-project override, and exponential backoff."""
from datetime import datetime, timedelta

DEFAULT_BACKOFF_SECONDS = 30
MAX_BACKOFF_SECONDS = 3600
MAX_EXPONENT = 16


def attempt_limit(project_override: int | None, platform_default: int) -> int:
    """The project's own limit when set, otherwise the platform default. Never below one attempt."""
    chosen = project_override if project_override else platform_default
    return max(1, int(chosen))


def backoff_seconds(counted_attempts: int, base: int = DEFAULT_BACKOFF_SECONDS,
                    cap: int = MAX_BACKOFF_SECONDS) -> int:
    """Wait before the next try: base after the first failure, then doubling, never above cap."""
    if counted_attempts < 1:
        return 0
    exponent = min(counted_attempts - 1, MAX_EXPONENT)
    return min(cap, max(0, base) * (2 ** exponent))


def platform_backoff_seconds(streak: int, base: int, cap: int) -> int:
    """Wait after `streak` uncounted platform failures in a row: none for the first, then base, doubling, up to cap."""
    return backoff_seconds(streak - 1, base, cap)


def hits_platform_cap(streak: int, base: int, cap: int) -> bool:
    """True on the failure where the wait first reaches the cap, so the operator is told once."""
    wait = platform_backoff_seconds(streak, base, cap)
    return wait > 0 and wait >= cap and platform_backoff_seconds(streak - 1, base, cap) < cap


def not_before(now: datetime, counted_attempts: int, base: int = DEFAULT_BACKOFF_SECONDS) -> datetime | None:
    """Earliest time the task may run again, or None when no wait applies."""
    wait = backoff_seconds(counted_attempts, base)
    return now + timedelta(seconds=wait) if wait else None


def is_due(not_before_at: datetime | None, now: datetime) -> bool:
    return not_before_at is None or not_before_at <= now
