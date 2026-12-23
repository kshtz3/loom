"""Kiro adapter supporting Anthropic Messages API by default or OpenAI-compatible proxies."""
from __future__ import annotations

from typing import Any

from providers.anthropic import AnthropicProvider
from providers.base import Provider
from providers.openai_style import OpenAIStyleProvider

NAME = "kiro"
DEFAULT_BASE_URL = "https://api.anthropic.com"


def _is_openai_proxy(base_url: str) -> bool:
    """Return True when base_url targets an OpenAI-compatible Kiro proxy."""
    normalized = base_url.strip().rstrip("/").lower()
    if not normalized or "anthropic" in normalized:
        return False
    return (
        normalized.endswith("/v1")
        or "/openai" in normalized
        or "openai." in normalized
        or "kiro" in normalized
        or normalized.endswith("/chat/completions")
    )


def build(api_key: str, base_url: str = DEFAULT_BASE_URL, **options: Any) -> Provider:
    """Build a Kiro provider backed by AnthropicProvider or OpenAIStyleProvider."""
    target_url = (base_url or DEFAULT_BASE_URL).strip()
    if _is_openai_proxy(target_url):
        return OpenAIStyleProvider(NAME, target_url, api_key, **options)
    return AnthropicProvider(api_key, target_url, name=NAME, **options)
