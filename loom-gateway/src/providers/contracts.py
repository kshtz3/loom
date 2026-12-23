"""Request, result and capability types of the Provider protocol. No vendor-specific names here."""
from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any, Literal

Support = Literal["yes", "no", "unknown"]
Locality = Literal["local", "remote"]
SUPPORT_VALUES: tuple[str, ...] = ("yes", "no", "unknown")
LOCALITY_VALUES: tuple[str, ...] = ("local", "remote")
UNKNOWN: Support = "unknown"


@dataclass(frozen=True)
class ModelCapabilities:
    """What one model can do. Every value starts as unknown and is stated only once verified.

    A record that is not `verified` may not carry any known value, so the registry never
    holds an invented context window, feature flag or price claim as a capability.
    """

    provider: str
    model: str
    locality: Locality
    context_window: int | None = None
    tools: Support = UNKNOWN
    structured_output: Support = UNKNOWN
    vision: Support = UNKNOWN
    input_price_per_mtok: Decimal | None = None
    output_price_per_mtok: Decimal | None = None
    verified: bool = False

    def __post_init__(self) -> None:
        if not self.provider or not self.model:
            raise ValueError("provider and model are required")
        if self.locality not in LOCALITY_VALUES:
            raise ValueError(f"locality must be one of {LOCALITY_VALUES}")
        for name in ("tools", "structured_output", "vision"):
            if getattr(self, name) not in SUPPORT_VALUES:
                raise ValueError(f"{name} must be one of {SUPPORT_VALUES}")
        if self.context_window is not None and self.context_window <= 0:
            raise ValueError("context_window must be positive or unknown")
        if not self.verified and self.known_fields():
            raise ValueError("only verified capabilities may carry known values: " + ", ".join(self.known_fields()))

    def known_fields(self) -> list[str]:
        """Names of capability fields that hold a stated value instead of unknown."""
        found = [n for n in ("tools", "structured_output", "vision") if getattr(self, n) != UNKNOWN]
        return found + (["context_window"] if self.context_window is not None else [])

    def as_json(self) -> dict[str, Any]:
        def price(value: Decimal | None) -> str | None:
            return None if value is None else str(value)
        return {"provider": self.provider, "model": self.model, "locality": self.locality,
                "context_window": self.context_window, "tools": self.tools,
                "structured_output": self.structured_output, "vision": self.vision,
                "input_price_per_mtok": price(self.input_price_per_mtok),
                "output_price_per_mtok": price(self.output_price_per_mtok), "verified": self.verified}


@dataclass(frozen=True)
class Message:
    role: str
    content: str


@dataclass(frozen=True)
class Usage:
    prompt_tokens: int = 0
    completion_tokens: int = 0


@dataclass(frozen=True)
class CompletionRequest:
    model: str
    messages: tuple[Message, ...]
    max_tokens: int | None = None
    temperature: float | None = None
    response_schema: dict[str, Any] | None = None
    tools: tuple[dict[str, Any], ...] = field(default_factory=tuple)
    reasoning_effort: str | None = None


@dataclass(frozen=True)
class CompletionResult:
    model: str
    content: str
    usage: Usage = field(default_factory=Usage)
    finish_reason: str = ""
    reasoning: str = ""


@dataclass(frozen=True)
class CompletionChunk:
    delta: str
    finish_reason: str | None = None
    usage: Usage | None = None
    reasoning_delta: str = ""


@dataclass(frozen=True)
class EmbeddingRequest:
    model: str
    inputs: tuple[str, ...]


@dataclass(frozen=True)
class EmbeddingResult:
    model: str
    vectors: tuple[tuple[float, ...], ...]
    usage: Usage = field(default_factory=Usage)
