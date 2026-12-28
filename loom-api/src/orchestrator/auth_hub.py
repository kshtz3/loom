"""Sanctioned multi-provider auth hub (BYO keys, official Device Flow, MCP bridge, CLI detection).

Never reads, extracts, or spoofs private OAuth tokens from external IDEs.
"""
from __future__ import annotations

import os
import shutil
from typing import Any

import httpx
from sqlalchemy.orm import Session

from orchestrator import llm_fallback

_GITHUB_DEVICE_CODE_URL = "https://github.com/login/device/code"
_GITHUB_OAUTH_TOKEN_URL = "https://github.com/login/oauth/access_token"
_GITHUB_OAUTH_TIMEOUT = 10.0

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
        "github_device_flow_configured": bool(os.getenv("LOOM_GITHUB_OAUTH_CLIENT_ID", "").strip()),
        "policy": "sanctioned_auth_only",
    }


def start_github_device_flow(client_id: str | None = None, scope: str = "read:user") -> dict[str, Any]:
    """Start the official GitHub OAuth Device Flow using an operator-registered client ID."""
    resolved_id = (client_id if client_id is not None else os.getenv("LOOM_GITHUB_OAUTH_CLIENT_ID", "")).strip()
    if not resolved_id:
        return {
            "ok": False,
            "error": "missing_client_id",
            "message": "Set LOOM_GITHUB_OAUTH_CLIENT_ID to enable official GitHub OAuth Device Flow.",
        }
    resp = httpx.post(
        _GITHUB_DEVICE_CODE_URL,
        data={"client_id": resolved_id, "scope": scope},
        headers={"Accept": "application/json"},
        timeout=_GITHUB_OAUTH_TIMEOUT,
    )
    resp.raise_for_status()
    payload = resp.json()
    return {
        "ok": True,
        "device_code": payload.get("device_code", ""),
        "user_code": payload.get("user_code", ""),
        "verification_uri": payload.get("verification_uri", "https://github.com/login/device"),
        "expires_in": payload.get("expires_in", 900),
        "interval": payload.get("interval", 5),
    }


def poll_github_device_token(device_code: str, client_id: str | None = None) -> dict[str, Any]:
    """Poll GitHub's official OAuth token endpoint; reports status without echoing raw tokens."""
    resolved_id = (client_id if client_id is not None else os.getenv("LOOM_GITHUB_OAUTH_CLIENT_ID", "")).strip()
    if not resolved_id:
        return {
            "ok": False,
            "status": "missing_client_id",
            "message": "Set LOOM_GITHUB_OAUTH_CLIENT_ID to poll GitHub OAuth Device Flow.",
        }
    code = device_code.strip()
    if not code:
        return {"ok": False, "status": "invalid_device_code", "message": "device_code is required."}
    resp = httpx.post(
        _GITHUB_OAUTH_TOKEN_URL,
        data={
            "client_id": resolved_id,
            "device_code": code,
            "grant_type": "urn:ietf:params:oauth:grant-type:device_code",
        },
        headers={"Accept": "application/json"},
        timeout=_GITHUB_OAUTH_TIMEOUT,
    )
    resp.raise_for_status()
    payload = resp.json()
    if payload.get("access_token"):
        return {
            "ok": True,
            "status": "authorized",
            "token_type": payload.get("token_type", "bearer"),
            "scope": payload.get("scope", ""),
            "note": "Store the resulting token in Governance -> Credential Cells or OS keychain.",
        }
    return {
        "ok": False,
        "status": str(payload.get("error") or "authorization_pending"),
        "message": str(payload.get("error_description") or "Waiting for operator approval on GitHub."),
    }
