"""Unit tests for OTel GenAI telemetry attributes and smart policy routing."""
from __future__ import annotations

from decimal import Decimal

import pytest

from config import Settings
from providers.contracts import CompletionRequest, EmbeddingRequest, Message, ModelCapabilities, Usage
from providers.wire_errors import WireError
from registry import ROLE_ORCHESTRATOR, ModelRegistry, Route, build_registry, role_routes
from router import ModelRouter
from routing.policy import PolicyEngine
from routing.telemetry import (
    GEN_AI_OPERATION_NAME,
    GEN_AI_REQUEST_MODEL,
    GEN_AI_SYSTEM,
    GEN_AI_USAGE_INPUT_TOKENS,
    GEN_AI_USAGE_OUTPUT_TOKENS,
    TelemetryRecorder,
    build_genai_attributes,
)
from test_router import Fake

REQ = CompletionRequest(model="", messages=(Message("user", "hello"),))


def test_genai_attributes_and_router_telemetry_recording() -> None:
    attrs = build_genai_attributes(
        "nvidia",
        "nemotron",
        "chat",
        usage=Usage(prompt_tokens=12, completion_tokens=34),
        response_model="nemotron-v1",
        finish_reason="stop",
    )
    assert attrs[GEN_AI_SYSTEM] == "nvidia"
    assert attrs[GEN_AI_OPERATION_NAME] == "chat"
    assert attrs[GEN_AI_REQUEST_MODEL] == "nemotron"
    assert attrs[GEN_AI_USAGE_INPUT_TOKENS] == 12
    assert attrs[GEN_AI_USAGE_OUTPUT_TOKENS] == 34

    recorder = TelemetryRecorder()
    cfg = Settings(ollama_model="qwen2.5")
    router = ModelRouter(
        {"nvidia": Fake("nvidia", "ok"), "ollama": Fake("ollama", "local")},
        build_registry(cfg),
        role_routes(cfg),
        telemetry=recorder,
    )
    router.complete(ROLE_ORCHESTRATOR, REQ)
    router.embed(EmbeddingRequest(model="", inputs=("abc",)))
    spans = recorder.snapshot()
    assert len(spans) == 2
    assert spans[0].attributes[GEN_AI_REQUEST_MODEL] == cfg.nvidia_model
    assert spans[0].attributes[GEN_AI_USAGE_INPUT_TOKENS] == 1
    assert spans[0].attributes[GEN_AI_USAGE_OUTPUT_TOKENS] == 1
    assert spans[1].attributes[GEN_AI_OPERATION_NAME] == "embeddings"


def test_lowest_cost_policy_prefers_cheaper_route() -> None:
    registry = ModelRegistry()
    expensive = Route("openai", "gpt-4o")
    cheap = Route("openai", "gpt-4o-mini")
    local = Route("ollama", "qwen2.5")

    registry.register(ModelCapabilities(
        provider="openai", model="gpt-4o", locality="remote",
        input_price_per_mtok=Decimal("5.00"), output_price_per_mtok=Decimal("15.00"), verified=True,
    ))
    registry.register(ModelCapabilities(
        provider="openai", model="gpt-4o-mini", locality="remote",
        input_price_per_mtok=Decimal("0.15"), output_price_per_mtok=Decimal("0.60"), verified=True,
    ))
    registry.register(ModelCapabilities(provider="ollama", model="qwen2.5", locality="local"))

    engine = PolicyEngine()
    ranked = engine.rank_routes([expensive, cheap, local], registry, policy="lowest_cost")
    assert ranked == [local, cheap, expensive]


def test_lowest_latency_and_balanced_policy_ranking() -> None:
    registry = ModelRegistry()
    fast = Route("nvidia", "fast-model")
    slow = Route("openai", "slow-model")
    registry.register(ModelCapabilities(
        provider="nvidia", model="fast-model", locality="remote",
        input_price_per_mtok=Decimal("1.00"), output_price_per_mtok=Decimal("1.00"), verified=True,
    ))
    registry.register(ModelCapabilities(
        provider="openai", model="slow-model", locality="remote",
        input_price_per_mtok=Decimal("1.00"), output_price_per_mtok=Decimal("1.00"), verified=True,
    ))

    engine = PolicyEngine()
    engine.record_latency(slow, 900.0)
    engine.record_latency(fast, 45.0)
    assert engine.rank_routes([slow, fast], registry, policy="lowest_latency") == [fast, slow]
    assert engine.rank_routes([slow, fast], registry, policy="balanced") == [fast, slow]


def test_circuit_breaker_opens_blocks_route_and_recovers() -> None:
    engine = PolicyEngine(failure_threshold=2, recovery_seconds=10.0)
    nvidia_route = Route("nvidia", "nemotron")
    assert engine.circuit_state(nvidia_route, now=0.0) == "closed"
    assert engine.record_failure(nvidia_route, now=1.0) == "closed"
    assert engine.record_failure(nvidia_route, now=2.0) == "open"
    assert not engine.is_available(nvidia_route, now=5.0)
    assert engine.circuit_state(nvidia_route, now=12.5) == "half_open"
    assert engine.is_available(nvidia_route, now=12.5)
    engine.record_success(nvidia_route, latency_ms=50.0)
    assert engine.circuit_state(nvidia_route, now=13.0) == "closed"


def test_router_skips_route_when_circuit_breaker_is_open() -> None:
    cfg = Settings(ollama_model="qwen2.5")
    engine = PolicyEngine(failure_threshold=2, recovery_seconds=60.0)
    nvidia_fail = Fake("nvidia", WireError("nvidia", "server_error", "boom", 500))
    ollama = Fake("ollama", "from-local")
    router = ModelRouter(
        {"nvidia": nvidia_fail, "ollama": ollama},
        build_registry(cfg),
        role_routes(cfg),
        policy_engine=engine,
    )
    # Two calls fail on nvidia -> fallback to ollama, and circuit opens on nvidia.
    router.complete(ROLE_ORCHESTRATOR, REQ)
    router.complete(ROLE_ORCHESTRATOR, REQ)
    assert len(nvidia_fail.calls) == 2

    # Third call skips nvidia with circuit_open without calling nvidia again.
    routed = router.complete(ROLE_ORCHESTRATOR, REQ)
    assert routed.result.content == "from-local"
    assert len(nvidia_fail.calls) == 2
    assert any(a.outcome == "circuit_open" for a in routed.attempts)
