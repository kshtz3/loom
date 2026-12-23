"""Model registry and role routes. Capabilities are recorded only when verified, otherwise unknown."""
from __future__ import annotations

from dataclasses import dataclass

from providers.contracts import ModelCapabilities

ROLE_ORCHESTRATOR = "orchestrator"
ROLE_VISION = "vision"
ROLES = (ROLE_ORCHESTRATOR, ROLE_VISION)
PROVIDER_NVIDIA = "nvidia"
PROVIDER_OPENROUTER = "openrouter"
PROVIDER_OLLAMA = "ollama"
PROVIDER_OPENAI = "openai"
PROVIDER_ANTHROPIC = "anthropic"
PROVIDER_GEMINI = "gemini"
PROVIDER_GITHUB_COPILOT = "github_copilot"
PROVIDER_KIRO = "kiro"


@dataclass(frozen=True)
class Route:
    """One provider and model that may serve a role."""

    provider: str
    model: str


class ModelRegistry:
    """In-memory view of the known models, keyed by provider and model identifier."""

    def __init__(self) -> None:
        self._models: dict[tuple[str, str], ModelCapabilities] = {}

    def register(self, caps: ModelCapabilities) -> None:
        self._models[(caps.provider, caps.model)] = caps

    def get(self, provider: str, model: str) -> ModelCapabilities | None:
        return self._models.get((provider, model))

    def all(self) -> list[ModelCapabilities]:
        return [self._models[key] for key in sorted(self._models)]


def declared_models(cfg) -> list[ModelCapabilities]:
    """Configured models with every capability unknown. Nothing is assumed about a model by name."""
    openrouter_model = getattr(cfg, "openrouter_model", "")
    openrouter_vision = getattr(cfg, "openrouter_vision_model", "")
    wanted = (
        (PROVIDER_NVIDIA, cfg.nvidia_model, "remote"),
        (PROVIDER_NVIDIA, cfg.nvidia_vision_model, "remote"),
        (PROVIDER_OPENROUTER, openrouter_model, "remote"),
        (PROVIDER_OPENROUTER, openrouter_vision, "remote"),
        (PROVIDER_OLLAMA, cfg.ollama_model, "local"),
        (PROVIDER_OLLAMA, cfg.ollama_vision_model, "local"),
    )
    return [ModelCapabilities(provider=p, model=m, locality=loc) for p, m, loc in wanted if m]


def build_registry(cfg) -> ModelRegistry:
    registry = ModelRegistry()
    for caps in declared_models(cfg):
        registry.register(caps)
    return registry


def role_routes(cfg) -> dict[str, list[Route]]:
    """Ordered routes per role: Nemotron through NVIDIA first, optional OpenRouter, then Ollama fallback.

    A route is listed only when its model is configured, so an unset vision fallback is absent
    rather than guessed.
    """
    openrouter_model = getattr(cfg, "openrouter_model", "")
    openrouter_vision = getattr(cfg, "openrouter_vision_model", "")
    pairs = {
        ROLE_ORCHESTRATOR: (
            (PROVIDER_NVIDIA, cfg.nvidia_model),
            (PROVIDER_OPENROUTER, openrouter_model),
            (PROVIDER_OLLAMA, cfg.ollama_model),
        ),
        ROLE_VISION: (
            (PROVIDER_NVIDIA, cfg.nvidia_vision_model or cfg.nvidia_model),
            (PROVIDER_OPENROUTER, openrouter_vision),
            (PROVIDER_OLLAMA, cfg.ollama_vision_model),
        ),
    }
    return {role: [Route(p, m) for p, m in order if m] for role, order in pairs.items()}
