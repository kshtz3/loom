"""Model health: consecutive failures mark a model unhealthy, and only a successful probe re-admits it."""
from __future__ import annotations

import threading

from registry import Route

FAILURE_THRESHOLD = 3


class HealthTracker:
    """Thread-safe record of consecutive failures per route (Requirement 19.8)."""

    def __init__(self, threshold: int = FAILURE_THRESHOLD) -> None:
        if threshold < 1:
            raise ValueError("threshold must be at least 1")
        self._threshold = threshold
        self._failures: dict[Route, int] = {}
        self._down: set[Route] = set()
        self._lock = threading.Lock()

    def is_healthy(self, route: Route) -> bool:
        with self._lock:
            return route not in self._down

    def record_success(self, route: Route) -> None:
        """A served call resets the failure streak. It never lifts an exclusion; only a probe does."""
        with self._lock:
            if route not in self._down:
                self._failures[route] = 0

    def record_failure(self, route: Route) -> bool:
        """Count a failure. Returns True when this failure just made the route unhealthy."""
        with self._lock:
            count = self._failures.get(route, 0) + 1
            self._failures[route] = count
            if count >= self._threshold and route not in self._down:
                self._down.add(route)
                return True
            return False

    def record_probe(self, route: Route, ok: bool) -> None:
        """A successful probe clears the streak and re-admits the route. A failed probe counts as a failure."""
        if ok:
            with self._lock:
                self._failures[route] = 0
                self._down.discard(route)
        else:
            self.record_failure(route)

    def unhealthy(self) -> list[Route]:
        with self._lock:
            return sorted(self._down, key=lambda r: (r.provider, r.model))

    def snapshot(self) -> list[dict]:
        with self._lock:
            keys = sorted(set(self._failures) | self._down, key=lambda r: (r.provider, r.model))
            return [{"provider": r.provider, "model": r.model, "healthy": r not in self._down,
                     "consecutive_failures": self._failures.get(r, 0)} for r in keys]
