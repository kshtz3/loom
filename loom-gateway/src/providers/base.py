"""The Provider protocol. One adapter module per vendor implements it (ADR-007)."""
from __future__ import annotations

from collections.abc import Iterator
from typing import Protocol, runtime_checkable

from providers.contracts import (
    CompletionChunk, CompletionRequest, CompletionResult, EmbeddingRequest, EmbeddingResult, ModelCapabilities,
)


@runtime_checkable
class Provider(Protocol):
    """Everything the router may ask of a model provider."""

    name: str

    def complete(self, request: CompletionRequest) -> CompletionResult: ...

    def stream(self, request: CompletionRequest) -> Iterator[CompletionChunk]: ...

    def embed(self, request: EmbeddingRequest) -> EmbeddingResult: ...

    def capabilities(self, model: str) -> ModelCapabilities: ...
