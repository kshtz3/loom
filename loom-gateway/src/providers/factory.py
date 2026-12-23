"""Build ready provider instances for the router. Ollama needs no credential; every remote provider is built
only from a credential handed in by the caller. Resolving credentials is task 6.10, not done here."""
from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

from providers import (
    anthropic,
    gemini,
    github_copilot,
    kiro,
    nvidia,
    ollama,
    openai,
    openai_compatible,
    openrouter,
)
from providers.base import Provider

_PROVIDER_ALIASES: dict[str, str] = {
    "copilot": github_copilot.NAME,
    "github-copilot": github_copilot.NAME,
    "github_copilot": github_copilot.NAME,
    "google": "gemini",
    "google-gemini": "gemini",
    "google_gemini": "gemini",
    "gemini": "gemini",
}


def normalize_provider_name(name: str) -> str:
    """Normalize provider aliases to canonical gateway provider names."""
    cleaned = name.strip().lower()
    return _PROVIDER_ALIASES.get(cleaned, cleaned)


@dataclass(frozen=True)
class ProviderCredential:
    """A resolved secret for one provider. Never logged and never returned by any route."""

    api_key: str
    base_url: str = ""

    def __repr__(self) -> str:
        return f"ProviderCredential(base_url={self.base_url!r})"


def _build_remote(name: str, cred: ProviderCredential) -> Provider | None:
    canonical = normalize_provider_name(name)
    url = {"base_url": cred.base_url} if cred.base_url else {}
    if canonical == nvidia.NAME:
        return nvidia.build(cred.api_key, **url)
    if canonical == openai.NAME:
        return openai.build(cred.api_key, **url)
    if canonical == openrouter.NAME:
        return openrouter.build(cred.api_key, **url)
    if canonical == github_copilot.NAME:
        return github_copilot.build(cred.api_key, **url)
    if canonical == kiro.NAME:
        return kiro.build(cred.api_key, **url)
    if canonical == openai_compatible.NAME:
        return openai_compatible.build(cred.base_url, cred.api_key)
    if canonical == "anthropic":
        return anthropic.AnthropicProvider(cred.api_key, **url)
    if canonical == "gemini":
        return gemini.GeminiProvider(cred.api_key, **url)
    return None


REMOTE_PROVIDERS = frozenset({
    nvidia.NAME,
    openai.NAME,
    openrouter.NAME,
    github_copilot.NAME,
    kiro.NAME,
    "anthropic",
    "gemini",
})


def build_remote(name: str, cred: ProviderCredential) -> Provider | None:
    """One provider instance for one call, from a credential the broker just resolved."""
    return _build_remote(name, cred)


def build_providers(cfg, credentials: Mapping[str, ProviderCredential] | None = None) -> dict[str, Provider]:
    """Ollama always, plus one adapter per credential that names a known provider."""
    providers: dict[str, Provider] = {ollama.PROVIDER_NAME: ollama.OllamaProvider(cfg.ollama_url)}
    for name, cred in (credentials or {}).items():
        provider = _build_remote(name, cred)
        if provider is not None:
            providers[name] = provider
    return providers
