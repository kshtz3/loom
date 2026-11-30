"""Route ordering and capability filters. Pure functions, no I/O."""
from __future__ import annotations

from dataclasses import dataclass

from providers.contracts import CompletionRequest, ModelCapabilities
from registry import ROLE_ORCHESTRATOR, ROLE_VISION, ModelRegistry, Route

# These roles always try Nemotron first; a project preference does not reorder them (Requirement 19.2).
PRIMARY_ROLES = frozenset({ROLE_ORCHESTRATOR, ROLE_VISION})
CHARS_PER_TOKEN = 4


@dataclass(frozen=True)
class Need:
    """What a call requires of the model that serves it."""

    role: str
    tokens: int = 0
    tools: bool = False
    structured: bool = False

    @property
    def vision(self) -> bool:
        return self.role == ROLE_VISION


def need_for(role: str, request: CompletionRequest) -> Need:
    """Estimate the context a completion needs from message size plus the reserved output."""
    chars = sum(len(m.content) for m in request.messages)
    tokens = chars // CHARS_PER_TOKEN + 1 + (request.max_tokens or 0)
    return Need(role, tokens, bool(request.tools), request.response_schema is not None)


def ordered_routes(role: str, role_routes: dict[str, list[Route]], registry: ModelRegistry,
                   preference: Route | None) -> list[Route]:
    """Routes for a role in trial order.
    Orchestrator and vision use their fixed Nemotron-then-Ollama order. Any other role uses every registered
    model, remote models before local ones, with the project preference moved to the front.
    """
    fixed = role_routes.get(role)
    if fixed:
        return list(fixed)
    ranked = sorted(registry.all(), key=lambda c: (c.locality == "local", c.provider, c.model))
    routes = [Route(c.provider, c.model) for c in ranked]
    if preference is not None:
        routes = [preference] + [r for r in routes if r != preference]
    return routes


def capability_gap(caps: ModelCapabilities | None, need: Need) -> str | None:
    """Reason a model cannot serve the call, from verified or stated facts only. Unknown never excludes."""
    if caps is None:
        return None
    if caps.context_window is not None and need.tokens > caps.context_window:
        return "context_too_long"
    if need.vision and caps.vision == "no":
        return "no_vision"
    if need.tools and caps.tools == "no":
        return "no_tools"
    if need.structured and caps.structured_output == "no":
        return "no_structured_output"
    return None
