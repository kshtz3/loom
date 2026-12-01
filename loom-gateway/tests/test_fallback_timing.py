"""Circuit-breaker fallback switches provider within the 2 second budget (task 14.5).

Feature: loom-platform, Property 19: Provider fallback completes within two seconds on 429, 5xx and timeout
"""
import time

import pytest
from hypothesis import given, settings, strategies as st

from config import Settings
from providers.wire_errors import WireError
from registry import ROLE_ORCHESTRATOR, build_registry, role_routes
from router import ModelRouter
from routing.policy import PolicyEngine
from test_router import NVIDIA, OLLAMA, REQ, Fake

FALLBACK_BUDGET_SECONDS = 2.0
SIMULATED_TIMEOUT_SECONDS = 0.05


class SlowFailure(Fake):
    """A provider that burns a short delay and then fails, like a timed-out upstream."""

    def complete(self, request):
        time.sleep(SIMULATED_TIMEOUT_SECONDS)
        return super().complete(request)


def _router(primary: Fake, engine: PolicyEngine | None = None) -> ModelRouter:
    cfg = Settings(ollama_model="qwen2.5")
    return ModelRouter({"nvidia": primary, "ollama": Fake("ollama", "local")}, build_registry(cfg),
                       role_routes(cfg), policy_engine=engine)


FAILURES = [("rate_limited", 429), ("server_error", 500), ("server_error", 503), ("timeout", 0)]


@pytest.mark.parametrize(("kind", "status"), FAILURES)
def test_fallback_serves_from_the_next_provider_within_budget(kind: str, status: int) -> None:
    router = _router(SlowFailure("nvidia", WireError("nvidia", kind, "simulated", status)))
    started = time.monotonic()
    routed = router.complete(ROLE_ORCHESTRATOR, REQ)
    elapsed = time.monotonic() - started
    assert routed.route == OLLAMA and routed.fallback and routed.result.content == "local"
    assert elapsed < FALLBACK_BUDGET_SECONDS


def test_open_circuit_skips_the_failing_provider_without_waiting() -> None:
    engine = PolicyEngine(failure_threshold=1, recovery_seconds=60.0)
    primary = SlowFailure("nvidia", WireError("nvidia", "rate_limited", "simulated", 429))
    router = _router(primary, engine)
    router.complete(ROLE_ORCHESTRATOR, REQ)
    started = time.monotonic()
    routed = router.complete(ROLE_ORCHESTRATOR, REQ)
    assert time.monotonic() - started < SIMULATED_TIMEOUT_SECONDS
    assert routed.route == OLLAMA and len(primary.calls) == 1
    assert any(a.outcome == "circuit_open" for a in routed.attempts)


@settings(max_examples=100, deadline=None)
@given(failure=st.sampled_from(FAILURES), delay=st.floats(min_value=0.0, max_value=0.02))
def test_property_fallback_always_lands_on_the_next_route_within_budget(failure: tuple[str, int],
                                                                        delay: float) -> None:
    kind, status = failure
    primary = Fake("nvidia", WireError("nvidia", kind, "simulated", status))
    router = _router(primary)
    started = time.monotonic()
    time.sleep(delay)
    routed = router.complete(ROLE_ORCHESTRATOR, REQ)
    assert routed.route != NVIDIA and routed.fallback
    assert routed.attempts[0].outcome == kind
    assert time.monotonic() - started < FALLBACK_BUDGET_SECONDS


def test_provider_outage_is_a_retryable_refusal_and_the_next_call_recovers() -> None:
    """With every provider down the gateway refuses with a retryable 503, so callers keep the work queued."""
    from router import NoRouteAvailable
    from providers.ollama import OllamaError
    primary = Fake("nvidia", WireError("nvidia", "timeout", "simulated", 0), "back")
    local = Fake("ollama", OllamaError("down", True), "local-back")
    cfg = Settings(ollama_model="qwen2.5")
    router = ModelRouter({"nvidia": primary, "ollama": local}, build_registry(cfg), role_routes(cfg))
    with pytest.raises(NoRouteAvailable) as caught:
        router.complete(ROLE_ORCHESTRATOR, REQ)
    assert caught.value.retryable and caught.value.status_code == 503
    assert router.complete(ROLE_ORCHESTRATOR, REQ).result.content == "back"
