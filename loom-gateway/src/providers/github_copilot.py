"""GitHub Copilot / GitHub Models adapter (OpenAI-compatible at models.inference.ai.azure.com)."""
from __future__ import annotations

from typing import Any

from providers.openai_style import OpenAIStyleProvider

NAME = "github_copilot"
DEFAULT_BASE_URL = "https://models.inference.ai.azure.com"


def build(api_key: str, base_url: str = DEFAULT_BASE_URL, **options: Any) -> OpenAIStyleProvider:
    """Build an OpenAI-style provider configured for GitHub Copilot."""
    return OpenAIStyleProvider(NAME, base_url or DEFAULT_BASE_URL, api_key, **options)
