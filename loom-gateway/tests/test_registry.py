"""Provider contract types, model registry and role routes."""
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from hypothesis import given, strategies as st

from config import Settings
from providers.base import Provider
from providers.contracts import (
    CompletionRequest, CompletionResult, EmbeddingRequest, EmbeddingResult, Message, ModelCapabilities,
)
from registry import ROLE_ORCHESTRATOR, ROLE_VISION, Route, build_registry, role_routes


def _cfg(**values) -> Settings:
    base = {"nvidia_model": "", "nvidia_vision_model": "", "ollama_model": "qwen2.5:7b", "ollama_vision_model": ""}
    return Settings(**{**base, **values})


def test_new_capabilities_are_unknown() -> None:
    caps = ModelCapabilities(provider="ollama", model="qwen2.5:7b", locality="local")
    assert (caps.tools, caps.structured_output, caps.vision) == ("unknown", "unknown", "unknown")
    assert caps.context_window is None and caps.verified is False and caps.known_fields() == []


def test_unverified_record_cannot_state_a_capability() -> None:
    with pytest.raises(ValueError, match="verified"):
        ModelCapabilities(provider="p", model="m", locality="remote", vision="yes")
    with pytest.raises(ValueError, match="context_window"):
        ModelCapabilities(provider="p", model="m", locality="remote", context_window=8192)


def test_verified_record_may_state_capabilities_and_price() -> None:
    caps = ModelCapabilities(provider="p", model="m", locality="remote", context_window=8192, tools="yes",
                             vision="no", input_price_per_mtok=Decimal("0.5"), verified=True)
    assert caps.as_json()["input_price_per_mtok"] == "0.5" and caps.as_json()["output_price_per_mtok"] is None


@pytest.mark.parametrize("bad", [{"locality": "cloud"}, {"tools": "maybe"}, {"model": ""}])
def test_invalid_values_are_rejected(bad: dict) -> None:
    args = {"provider": "p", "model": "m", "locality": "local", **bad}
    with pytest.raises(ValueError):
        ModelCapabilities(**args)


def test_context_window_must_be_positive() -> None:
    with pytest.raises(ValueError, match="positive"):
        ModelCapabilities(provider="p", model="m", locality="local", context_window=0, verified=True)


def test_routes_put_nemotron_first_and_ollama_second() -> None:
    routes = role_routes(_cfg(nvidia_model="nvidia/nemotron-x"))
    assert routes[ROLE_ORCHESTRATOR] == [Route("nvidia", "nvidia/nemotron-x"), Route("ollama", "qwen2.5:7b")]
    assert routes[ROLE_VISION] == [Route("nvidia", "nvidia/nemotron-x")]


def test_routes_skip_unconfigured_models() -> None:
    routes = role_routes(_cfg())
    assert routes[ROLE_ORCHESTRATOR] == [Route("ollama", "qwen2.5:7b")]
    assert routes[ROLE_VISION] == []


def test_vision_prefers_a_dedicated_model_and_ollama_vision_when_named() -> None:
    routes = role_routes(_cfg(nvidia_model="n", nvidia_vision_model="nv", ollama_vision_model="llava"))
    assert routes[ROLE_VISION] == [Route("nvidia", "nv"), Route("ollama", "llava")]


def test_registry_lists_configured_models_with_unknown_capabilities() -> None:
    registry = build_registry(_cfg(nvidia_model="n"))
    items = registry.all()
    assert [(c.provider, c.model, c.locality) for c in items] == [("nvidia", "n", "remote"),
                                                                  ("ollama", "qwen2.5:7b", "local")]
    assert all(c.known_fields() == [] and not c.verified for c in items)
    assert registry.get("nvidia", "n") is items[0] and registry.get("x", "y") is None


@given(st.text(min_size=1, max_size=20), st.text(min_size=1, max_size=20))
def test_registry_returns_what_was_registered(provider: str, model: str) -> None:
    registry = build_registry(_cfg())
    caps = ModelCapabilities(provider=provider, model=model, locality="remote")
    registry.register(caps)
    assert registry.get(provider, model) == caps


class _Echo:
    name = "echo"

    def complete(self, request: CompletionRequest) -> CompletionResult:
        return CompletionResult(model=request.model, content=request.messages[-1].content)

    def stream(self, request: CompletionRequest):
        yield from ()

    def embed(self, request: EmbeddingRequest) -> EmbeddingResult:
        return EmbeddingResult(model=request.model, vectors=())

    def capabilities(self, model: str) -> ModelCapabilities:
        return ModelCapabilities(provider=self.name, model=model, locality="local")


def test_provider_protocol_accepts_a_conforming_adapter() -> None:
    provider = _Echo()
    assert isinstance(provider, Provider) and not isinstance(object(), Provider)
    request = CompletionRequest(model="m", messages=(Message("user", "hi"),))
    assert provider.complete(request).content == "hi"


def test_http_endpoints_expose_registry_and_routes() -> None:
    from main import app
    from conftest import AUTH
    client = TestClient(app, headers=AUTH)
    assert client.get("/health").json() == {"status": "ok", "service": "loom-gateway"}
    models = client.get("/v1/models").json()["models"]
    assert models and all(m["tools"] == "unknown" and m["verified"] is False for m in models)
    assert ROLE_ORCHESTRATOR in client.get("/v1/routes").json()["roles"]
    assert ROLE_VISION in client.get("/v1/routes").json()["roles"]
