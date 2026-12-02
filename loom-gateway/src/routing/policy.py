"""Smart policy routing: latency, cost, and circuit-breaker state per route."""
from __future__ import annotations

import threading
import time
from dataclasses import dataclass
from decimal import Decimal
from typing import Any, Literal

from providers.contracts import ModelCapabilities
from registry import ModelRegistry, Route

PolicyName = Literal["default", "lowest_latency", "lowest_cost", "balanced"]
CircuitState = Literal["closed", "open", "half_open"]

VALID_POLICIES: frozenset[str] = frozenset({"default", "lowest_latency", "lowest_cost", "balanced"})
DEFAULT_FAILURE_THRESHOLD = 3
DEFAULT_RECOVERY_SECONDS = 30.0
DEFAULT_EWMA_ALPHA = 0.3
UNKNOWN_COST = Decimal("999999")
NEUTRAL_LATENCY_MS = 500.0


@dataclass
class _RouteState:
    ewma_latency_ms: float | None = None
    samples: int = 0
    failures: int = 0
    state: CircuitState = "closed"
    opened_at: float = 0.0


class PolicyEngine:
    """Thread-safe latency tracker, cost ranker, and circuit breaker for model routes."""

    def __init__(
        self,
        *,
        failure_threshold: int = DEFAULT_FAILURE_THRESHOLD,
        recovery_seconds: float = DEFAULT_RECOVERY_SECONDS,
        ewma_alpha: float = DEFAULT_EWMA_ALPHA,
    ) -> None:
        if failure_threshold < 1:
            raise ValueError("failure_threshold must be at least 1")
        if recovery_seconds < 0:
            raise ValueError("recovery_seconds must be non-negative")
        self._failure_threshold = failure_threshold
        self._recovery_seconds = recovery_seconds
        self._ewma_alpha = ewma_alpha
        self._routes: dict[Route, _RouteState] = {}
        self._lock = threading.Lock()

    def _get(self, route: Route) -> _RouteState:
        state = self._routes.get(route)
        if state is None:
            state = _RouteState()
            self._routes[route] = state
        return state

    def circuit_state(self, route: Route, *, now: float | None = None) -> CircuitState:
        """Return current circuit-breaker state, transitioning open -> half_open when recovery elapses."""
        current = time.monotonic() if now is None else now
        with self._lock:
            entry = self._routes.get(route)
            if entry is None:
                return "closed"
            if entry.state == "open" and current - entry.opened_at >= self._recovery_seconds:
                entry.state = "half_open"
            return entry.state

    def is_available(self, route: Route, *, now: float | None = None) -> bool:
        """Return True when the route circuit is closed or ready for a half-open probe."""
        return self.circuit_state(route, now=now) != "open"

    def record_latency(self, route: Route, latency_ms: float) -> None:
        """Update the EWMA latency for `route`."""
        with self._lock:
            entry = self._get(route)
            if entry.ewma_latency_ms is None:
                entry.ewma_latency_ms = latency_ms
            else:
                alpha = self._ewma_alpha
                entry.ewma_latency_ms = alpha * latency_ms + (1.0 - alpha) * entry.ewma_latency_ms
            entry.samples += 1

    def record_success(self, route: Route, latency_ms: float | None = None) -> None:
        """Close the circuit on success and optionally record observed latency."""
        if latency_ms is not None:
            self.record_latency(route, latency_ms)
        with self._lock:
            entry = self._get(route)
            entry.failures = 0
            entry.state = "closed"

    def record_failure(self, route: Route, *, now: float | None = None) -> CircuitState:
        """Record a failure and open the circuit when `failure_threshold` is reached."""
        current = time.monotonic() if now is None else now
        with self._lock:
            entry = self._get(route)
            if entry.state == "half_open":
                entry.state = "open"
                entry.opened_at = current
                entry.failures = self._failure_threshold
                return entry.state
            entry.failures += 1
            if entry.failures >= self._failure_threshold:
                entry.state = "open"
                entry.opened_at = current
            return entry.state

    def latency_of(self, route: Route) -> float | None:
        """Return the EWMA latency in ms for `route`, or None if no samples exist."""
        with self._lock:
            entry = self._routes.get(route)
            return None if entry is None else entry.ewma_latency_ms

    def rank_routes(
        self,
        routes: list[Route],
        registry: ModelRegistry,
        policy: str = "default",
        preference: Route | None = None,
    ) -> list[Route]:
        """Order `routes` according to `policy` (`default`, `lowest_latency`, `lowest_cost`, `balanced`)."""
        if policy not in VALID_POLICIES:
            raise ValueError(f"unknown routing policy: {policy}")
        if policy == "default" or len(routes) <= 1:
            return list(routes)

        def key_fn(route: Route) -> tuple[int, bool, Any, str, str]:
            caps = registry.get(route.provider, route.model)
            pref_rank = 0 if preference is not None and route == preference else 1
            if policy == "lowest_cost":
                return (pref_rank, False, _cost_score(caps), route.provider, route.model)
            if policy == "lowest_latency":
                lat = self.latency_of(route)
                return (pref_rank, lat is None, lat if lat is not None else NEUTRAL_LATENCY_MS, route.provider, route.model)
            # balanced: combine cost tier and latency
            lat = self.latency_of(route)
            lat_val = lat if lat is not None else NEUTRAL_LATENCY_MS
            cost_val = float(_cost_score(caps)) if _cost_score(caps) < UNKNOWN_COST else 100.0
            return (pref_rank, False, cost_val * 10.0 + lat_val, route.provider, route.model)

        return sorted(routes, key=key_fn)


def _cost_score(caps: ModelCapabilities | None) -> Decimal:
    if caps is None:
        return UNKNOWN_COST
    if caps.locality == "local" and caps.input_price_per_mtok is None and caps.output_price_per_mtok is None:
        return Decimal("0")
    if caps.input_price_per_mtok is None and caps.output_price_per_mtok is None:
        return UNKNOWN_COST
    in_cost = caps.input_price_per_mtok or Decimal("0")
    out_cost = caps.output_price_per_mtok or Decimal("0")
    return in_cost + out_cost
