"""The model router: picks a provider and model per call and falls back on failure (Requirements 19.2 to 19.8).

Orchestrator and vision calls try Nemotron through NVIDIA first when a credential has headroom, then the Ollama
fallback. Other roles use every registered model by project preference, budget, context length and health.
Remote providers without a ready instance are served through the `Broker` (task 6.10), which resolves a pool
credential server-side per call and fails over across the pool. Ready instances and the `headroom` hook still work.
"""
from __future__ import annotations

import time
from collections import deque
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass, field, replace
from typing import Generic, TypeVar

from loom_common.errors import LoomError
from broker import NO_LEASE, Broker, CallContext, Lease
from providers.base import Provider
from providers.contracts import (
    CompletionChunk, CompletionRequest, CompletionResult, EmbeddingRequest, EmbeddingResult, Message,
)
from providers.wire_errors import ProviderError
from registry import PROVIDER_OLLAMA, ModelRegistry, Route
from routing.health import HealthTracker
from routing.planner import PRIMARY_ROLES, Need, capability_gap, need_for, ordered_routes
from routing.policy import VALID_POLICIES, PolicyEngine
from routing.telemetry import GenAISpan, TelemetryRecorder, build_genai_attributes

T = TypeVar("T")
ROLE_EMBEDDING = "embedding"
# bad_request means the call itself is wrong, so another model would fail the same way.
NOT_FALLBACK_KINDS = frozenset({"bad_request"})
# A missing credential, an empty pool or a budget stop says nothing about the model's health.
NOT_HEALTH_KINDS = frozenset({"bad_request", "no_credential", "no_headroom", "over_budget", "credential_service"})
MAX_FALLBACK_EVENTS = 200


@dataclass(frozen=True)
class Attempt:
    """One route that was skipped or tried, and why it did not serve the call."""

    provider: str
    model: str
    outcome: str


@dataclass(frozen=True)
class FallbackEvent:
    """A call served by something other than its primary route (Requirement 19.2)."""

    role: str
    primary: Route | None
    served: Route
    reason: str
    at: float

    def as_json(self) -> dict:
        primary = None if self.primary is None else {"provider": self.primary.provider, "model": self.primary.model}
        return {"role": self.role, "primary": primary, "reason": self.reason, "at": self.at,
                "served": {"provider": self.served.provider, "model": self.served.model}}


@dataclass(frozen=True)
class Routed(Generic[T]):
    result: T
    route: Route
    fallback: bool
    attempts: tuple[Attempt, ...]
    latency_ms: float = 0.0


class NoRouteAvailable(LoomError):
    """Every candidate route was skipped or failed."""

    status_code = 503
    code = "no_route_available"
    retryable = True

    def __init__(self, role: str, attempts: list[Attempt]) -> None:
        detail = ", ".join(f"{a.provider}/{a.model}={a.outcome}" for a in attempts) or "no model is configured"
        super().__init__(f"No model could serve role {role}: {detail}")
        self.attempts = tuple(attempts)


@dataclass
class RoutedStream:
    """A started stream. `route` and `fallback` are known as soon as the first chunk has arrived."""

    route: Route
    fallback: bool
    attempts: tuple[Attempt, ...]
    _first: CompletionChunk | None
    _rest: Iterator[CompletionChunk]
    _done: Callable[[bool], None] = field(repr=False, default=lambda ok: None)
    started_at: float = field(default_factory=time.monotonic)

    def __iter__(self) -> Iterator[CompletionChunk]:
        try:
            if self._first is not None:
                yield self._first
            yield from self._rest
        except LoomError:
            self._done(False)
            raise
        self._done(True)


def _kind_of(exc: LoomError) -> str:
    return getattr(exc, "kind", "unsupported")


class ModelRouter:
    """Chooses routes and runs calls against ready provider instances."""

    def __init__(self, providers: Mapping[str, Provider], registry: ModelRegistry,
                 role_routes: dict[str, list[Route]], *, health: HealthTracker | None = None,
                 headroom: Callable[[str], bool] = lambda provider: True,
                 budget_ok: Callable[[Route], bool] = lambda route: True,
                 on_fallback: Callable[[FallbackEvent], None] | None = None,
                 broker: Broker | None = None,
                 policy: str = "default",
                 policy_engine: PolicyEngine | None = None,
                 telemetry: TelemetryRecorder | None = None) -> None:
        if policy not in VALID_POLICIES:
            raise ValueError(f"unknown routing policy: {policy}")
        self.providers = dict(providers)
        self.broker = broker
        self.registry = registry
        self.role_routes = role_routes
        self.health = health or HealthTracker()
        self.policy = policy
        self.policy_engine = policy_engine or PolicyEngine()
        self.telemetry = telemetry or TelemetryRecorder()
        self._headroom = headroom
        self._budget_ok = budget_ok
        self._on_fallback = on_fallback
        self.fallbacks: deque[FallbackEvent] = deque(maxlen=MAX_FALLBACK_EVENTS)

    # planning
    def _brokered(self, route: Route, ctx: CallContext | None) -> bool:
        """True when a pool credential may serve this route: a broker, a project and a supported provider."""
        return (route.provider not in self.providers and self.broker is not None and ctx is not None
                and bool(ctx.project_id) and self.broker.supports(route.provider))

    def _skip_reason(self, route: Route, need: Need, ctx: CallContext | None = None) -> str | None:
        brokered = self._brokered(route, ctx)
        if route.provider not in self.providers and not brokered:
            return "no_credential" if route.provider != PROVIDER_OLLAMA else "no_provider"
        if not self.health.is_healthy(route):
            return "unhealthy"
        if not self.policy_engine.is_available(route):
            return "circuit_open"
        if not brokered and route.provider != PROVIDER_OLLAMA and not self._headroom(route.provider):
            return "no_headroom"
        if not self._budget_ok(route):
            return "over_budget"
        return capability_gap(self.registry.get(route.provider, route.model), need)

    def plan(self, role: str, need: Need, preference: Route | None = None,
             ctx: CallContext | None = None, *, policy: str | None = None) -> tuple[list[Route], list[Route], list[Attempt]]:
        """Return the ordered routes, the usable ones among them, and a skip record for the rest."""
        active_policy = policy or self.policy
        ordered = ordered_routes(role, self.role_routes, self.registry,
                                 None if role in PRIMARY_ROLES else preference)
        if active_policy != "default":
            ordered = self.policy_engine.rank_routes(ordered, self.registry, active_policy, preference)
        usable: list[Route] = []
        skipped: list[Attempt] = []
        for route in ordered:
            reason = self._skip_reason(route, need, ctx)
            if reason is None:
                usable.append(route)
            else:
                skipped.append(Attempt(route.provider, route.model, reason))
        return ordered, usable, skipped

    # execution
    def _execute(self, route: Route, ctx: CallContext | None, op: Callable[[Provider, Route, Lease], T]) -> T:
        provider = self.providers.get(route.provider)
        if provider is not None:
            return op(provider, route, NO_LEASE)
        return self.broker.run(route.provider, route.model, ctx or CallContext(),
                               lambda built, lease: op(built, route, lease))

    def _run(self, role: str, need: Need, preference: Route | None,
             op: Callable[[Provider, Route, Lease], T], ctx: CallContext | None = None,
             *, operation: str = "chat", policy: str | None = None) -> Routed[T]:
        ordered, usable, attempts = self.plan(role, need, preference, ctx, policy=policy)
        for route in usable:
            started = time.monotonic()
            try:
                result = self._execute(route, ctx, op)
            except LoomError as exc:
                latency_ms = (time.monotonic() - started) * 1000
                kind = _kind_of(exc)
                attempts.append(Attempt(route.provider, route.model, kind))
                self._count_failure(route, kind)
                self._record_telemetry(role, route, operation, None, False, latency_ms, error_kind=kind)
                if kind in NOT_FALLBACK_KINDS:
                    raise
                continue
            latency_ms = (time.monotonic() - started) * 1000
            self.health.record_success(route)
            self.policy_engine.record_success(route, latency_ms)
            routed = self._routed(result, role, ordered, route, attempts, latency_ms=round(latency_ms, 2))
            self._record_telemetry(role, route, operation, result, routed.fallback, latency_ms)
            return routed
        raise NoRouteAvailable(role, attempts)

    def _count_failure(self, route: Route, kind: str) -> None:
        if kind not in NOT_HEALTH_KINDS:
            self.health.record_failure(route)
            self.policy_engine.record_failure(route)

    def _record_telemetry(
        self,
        role: str,
        route: Route,
        operation: str,
        result: object,
        fallback: bool,
        latency_ms: float,
        *,
        error_kind: str | None = None,
    ) -> None:
        usage = getattr(result, "usage", None)
        response_model = getattr(result, "model", "") if isinstance(getattr(result, "model", None), str) else ""
        finish_reason = getattr(result, "finish_reason", "") if isinstance(getattr(result, "finish_reason", None), str) else ""
        attrs = build_genai_attributes(
            route.provider,
            route.model,
            operation,
            usage=usage,
            response_model=response_model,
            finish_reason=finish_reason,
            role=role,
            fallback=fallback,
            latency_ms=latency_ms,
        )
        status = "error" if error_kind else "ok"
        self.telemetry.record(GenAISpan(operation=operation, attributes=attrs, status=status,
                                        latency_ms=latency_ms, error_kind=error_kind))

    def _routed(self, result: T, role: str, ordered: list[Route], served: Route,
                attempts: list[Attempt], *, latency_ms: float = 0.0) -> Routed[T]:
        primary = ordered[0] if ordered else None
        fallback = primary is not None and served != primary
        if fallback:
            self._record_fallback(role, primary, served, attempts)
        return Routed(result, served, fallback, tuple(attempts), latency_ms=latency_ms)

    def _record_fallback(self, role: str, primary: Route | None, served: Route, attempts: list[Attempt]) -> None:
        first = next((a for a in attempts if primary and (a.provider, a.model) == (primary.provider, primary.model)),
                     None)
        event = FallbackEvent(role, primary, served, first.outcome if first else "primary_unavailable", time.time())
        self.fallbacks.append(event)
        if self._on_fallback is not None:
            self._on_fallback(event)

    def complete(self, role: str, request: CompletionRequest, preference: Route | None = None,
                 ctx: CallContext | None = None, *, policy: str | None = None) -> Routed[CompletionResult]:
        def op(provider: Provider, route: Route, lease: Lease) -> CompletionResult:
            result = provider.complete(replace(request, model=route.model))
            lease.record(result.usage, result.model)
            return result

        return self._run(role, need_for(role, request), preference, op, ctx, operation="chat", policy=policy)

    def embed(self, request: EmbeddingRequest, preference: Route | None = None,
              ctx: CallContext | None = None, *, policy: str | None = None) -> Routed[EmbeddingResult]:
        need = Need(ROLE_EMBEDDING, sum(len(t) for t in request.inputs) // 4 + 1)

        def op(provider: Provider, route: Route, lease: Lease) -> EmbeddingResult:
            result = provider.embed(replace(request, model=route.model))
            lease.record(result.usage, result.model)
            return result

        return self._run(ROLE_EMBEDDING, need, preference, op, ctx, operation="embeddings", policy=policy)

    def stream(self, role: str, request: CompletionRequest, preference: Route | None = None,
               ctx: CallContext | None = None, *, policy: str | None = None) -> RoutedStream:
        """Start a stream. Failure before the first chunk falls back; after it the error reaches the caller."""
        started_at = time.monotonic()

        def start(provider: Provider, route: Route,
                  lease: Lease) -> tuple[CompletionChunk | None, Iterator[CompletionChunk]]:
            chunks = iter(provider.stream(replace(request, model=route.model)))
            first = next(chunks, None)
            return first, _metered(first, chunks, lease)

        routed = self._run(role, need_for(role, request), preference, start, ctx, operation="stream", policy=policy)
        first, rest = routed.result
        route = routed.route

        def done(ok: bool) -> None:
            if not ok:
                self.health.record_failure(route)

        return RoutedStream(route, routed.fallback, routed.attempts, first, rest, done, started_at=started_at)

    # background health checks
    def run_probes(self, probe: Callable[[Provider, Route], bool] | None = None) -> None:
        """Probe every unhealthy route (to re-admit it) and every local route (cheap). Remote models that are
        healthy are tracked through real calls, so health checks never spend tokens on them."""
        check = probe or default_probe
        seen: set[Route] = set()
        for routes in self.role_routes.values():
            seen.update(routes)
        seen.update(Route(c.provider, c.model) for c in self.registry.all())
        for route in sorted(seen, key=lambda r: (r.provider, r.model)):
            provider = self.providers.get(route.provider)
            if provider is None:
                continue
            if route.provider != PROVIDER_OLLAMA and self.health.is_healthy(route) and self.policy_engine.is_available(route):
                continue
            try:
                ok = bool(check(provider, route))
            except LoomError:
                ok = False
            self.health.record_probe(route, ok)
            if ok:
                self.policy_engine.record_success(route)
            else:
                self.policy_engine.record_failure(route)


def _metered(first: CompletionChunk | None, rest: Iterator[CompletionChunk], lease: Lease) -> Iterator[CompletionChunk]:
    """Pass chunks through and record the usage the provider reported once the stream ends."""
    usage = None if first is None else first.usage
    try:
        for chunk in rest:
            usage = chunk.usage or usage
            yield chunk
    finally:
        lease.record(usage)


def default_probe(provider: Provider, route: Route) -> bool:
    """Use the adapter's own health check when it has one, else a one-token completion."""
    check = getattr(provider, "is_healthy", None)
    if callable(check):
        return bool(check())
    request = CompletionRequest(model=route.model, messages=(Message("user", "ping"),), max_tokens=1)
    provider.complete(request)
    return True
