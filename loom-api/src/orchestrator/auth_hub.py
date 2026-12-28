"""Sanctioned multi-provider auth hub (BYO keys, official Device Flow, MCP bridge, CLI detection).

Never reads, extracts, or spoofs private OAuth tokens from external IDEs.
"""
from __future__ import annotations

import shutil
from typing import Any

from sqlalchemy.orm import Session

from orchestrator import llm_fallback

_AUTH_GUIDES: dict[str, dict[str, Any]] = {
    "nvidia": {
        "auth_method": "api_key",
        "cli_binary": None,
        "connect_hint": "Configured via Credential Cells (NVIDIA API key).",
    },
    "github_copilot": {
        "auth_method": "oauth_device_flow",
        "cli_binary": "gh",
        "connect_hint": "Use official GitHub OAuth Device Flow (`gh auth login`) or add a scoped token in Credential Cells.",
    },
    "google": {
        "auth_method": "api_key_or_mcp",
        "cli_binary": "gemini",
        "connect_hint": "Add a Google AI Studio / Gemini API key in Credential Cells, or connect Antigravity via Streamable HTTP loom-mcp.",
    },
    "kiro": {
        "auth_method": "cli_or_api_key",
        "cli_binary": "kiro",
        "connect_hint": "Use your official Kiro CLI / AWS Bedrock / Anthropic API key in Credential Cells (Loom never copies Kiro private session tokens).",
    },
    "openrouter": {
        "auth_method": "api_key",
        "cli_binary": None,
        "connect_hint": "Add an OpenRouter API key in Credential Cells and set LOOM_OPENROUTER_MODEL.",
    },
    "openai": {
        "auth_method": "api_key",
        "cli_binary": None,
        "connect_hint": "Add an OpenAI API key in Credential Cells.",
    },
    "anthropic": {
        "auth_method": "api_key",
        "cli_binary": "claude",
        "connect_hint": "Add an Anthropic API key in Credential Cells.",
    },
    "ollama": {
        "auth_method": "local_endpoint",
        "cli_binary": "ollama",
        "connect_hint": "Run Ollama locally on port 11434 for zero-key offline inference.",
    },
}


def auth_hub_status(db: Session, project_id: str | None = None) -> dict[str, Any]:
    """Return sanctioned connection methods, credential status, and local CLI detection per provider."""
    catalog = llm_fallback.provider_catalog(db, project_id)
    entries: list[dict[str, Any]] = []
    for item in catalog:
        pid = str(item.get("id") or "")
        guide = _AUTH_GUIDES.get(pid, {"auth_method": "api_key", "cli_binary": None, "connect_hint": "Configure in Credential Cells."})
        cli = guide["cli_binary"]
        cli_detected = bool(cli and shutil.which(cli))
        entries.append({
            **item,
            "auth_method": guide["auth_method"],
            "cli_binary": cli,
            "cli_detected": cli_detected,
            "connect_hint": guide["connect_hint"],
            "external_token_scraping": False,
        })
    return {
        "project_id": project_id,
        "providers": entries,
        "policy": "sanctioned_auth_only",
    }
