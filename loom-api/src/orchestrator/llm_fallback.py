"""Provider API-key fallback when local Ollama is unreachable for the Global Orchestrator."""
from __future__ import annotations

import json
import logging
import re
import time
from typing import Any

import httpx
from sqlalchemy import select

from config import settings
from credentials import crypto
from lib.db import SessionLocal
from models.credential import Credential, CredentialPool, CredentialPoolMember

logger = logging.getLogger(__name__)

PROVIDER_PRIORITY = ("nvidia", "openrouter", "openai", "anthropic", "google")
OPENAI_COMPAT_URLS = {
    "nvidia": "https://integrate.api.nvidia.com/v1/chat/completions",
    "openrouter": "https://openrouter.ai/api/v1/chat/completions",
    "openai": "https://api.openai.com/v1/chat/completions",
}
DEFAULT_MODELS = {
    "nvidia": getattr(settings, "nvidia_model", None) or "nvidia/nemotron-3.5-super-vl-120b-a12b",
    "openrouter": "nvidia/nemotron-3-super-120b-a12b:free",
    "openai": "gpt-4o-mini",
    "anthropic": "claude-3-5-sonnet-latest",
    "google": "gemini-2.5-flash",
}


def resolve_fallback_credential(project_id: str | None) -> tuple[str, str] | None:
    """Return (provider, decrypted_secret) from project pool or global credentials."""
    with SessionLocal() as db:
        candidates: list[Credential] = []
        if project_id:
            pool_ids = list(db.scalars(select(CredentialPool.id).where(CredentialPool.project_id == project_id)))
            if pool_ids:
                cred_ids = list(
                    db.scalars(
                        select(CredentialPoolMember.credential_id).where(CredentialPoolMember.pool_id.in_(pool_ids))
                    )
                )
                if cred_ids:
                    candidates.extend(
                        db.scalars(select(Credential).where(Credential.id.in_(cred_ids)).order_by(Credential.created_at.asc()))
                    )
        if not candidates:
            candidates = list(db.scalars(select(Credential).order_by(Credential.created_at.asc())))
        by_rank = sorted(
            candidates,
            key=lambda c: PROVIDER_PRIORITY.index(c.provider) if c.provider in PROVIDER_PRIORITY else 99,
        )
        for cred in by_rank:
            if cred.provider in DEFAULT_MODELS:
                return cred.provider, crypto.decrypt(cred.encrypted_secret)
    if settings.nvidia_api_key:
        return "nvidia", settings.nvidia_api_key
    return None


def _strip_json_fences(text: str) -> str:
    cleaned = re.sub(r"<think>.*?</think>", "", text, flags=re.DOTALL).strip()
    m = re.match(r"^```(?:json)?\s*\n?(.*?)\n?```\s*$", cleaned, flags=re.DOTALL)
    return m.group(1).strip() if m else cleaned


def _schema_instruction(schema: dict[str, Any]) -> str:
    return (
        "Return a single valid JSON object matching this JSON schema. "
        f"No markdown fences or extra text.\n{json.dumps(schema)}"
    )


def _call_openai_compat(
    provider: str, secret: str, messages: list[dict[str, str]],
    schema: dict[str, Any] | None, temperature: float, timeout: float,
) -> tuple[str, str]:
    model = DEFAULT_MODELS[provider]
    msgs = list(messages)
    if schema is not None:
        msgs.append({"role": "system", "content": _schema_instruction(schema)})
    body: dict[str, Any] = {"model": model, "messages": msgs, "temperature": temperature, "max_tokens": 4096}
    if schema is not None and provider in ("openai", "openrouter"):
        body["response_format"] = {"type": "json_object"}
    headers = {"Authorization": f"Bearer {secret}", "Content-Type": "application/json"}
    resp = httpx.post(OPENAI_COMPAT_URLS[provider], json=body, headers=headers, timeout=timeout)
    resp.raise_for_status()
    content = resp.json()["choices"][0]["message"]["content"]
    return (_strip_json_fences(content) if schema is not None else content), model


def _call_anthropic(
    secret: str, messages: list[dict[str, str]],
    schema: dict[str, Any] | None, temperature: float, timeout: float,
) -> tuple[str, str]:
    model = DEFAULT_MODELS["anthropic"]
    sys_parts = [m["content"] for m in messages if m.get("role") == "system"]
    if schema is not None:
        sys_parts.append(_schema_instruction(schema))
    chat_msgs = [m for m in messages if m.get("role") != "system"]
    body: dict[str, Any] = {"model": model, "max_tokens": 4096, "temperature": temperature, "messages": chat_msgs}
    if sys_parts:
        body["system"] = "\n\n".join(sys_parts)
    headers = {"x-api-key": secret, "anthropic-version": "2023-06-01", "Content-Type": "application/json"}
    resp = httpx.post("https://api.anthropic.com/v1/messages", json=body, headers=headers, timeout=timeout)
    resp.raise_for_status()
    content = "".join(b.get("text", "") for b in resp.json().get("content", []) if b.get("type") == "text")
    return (_strip_json_fences(content) if schema is not None else content), model


def _call_google(
    secret: str, messages: list[dict[str, str]],
    schema: dict[str, Any] | None, temperature: float, timeout: float,
) -> tuple[str, str]:
    model = DEFAULT_MODELS["google"]
    prompt = "\n".join(f"{m['role']}: {m['content']}" for m in messages)
    if schema is not None:
        prompt += "\n" + _schema_instruction(schema)
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
    body = {"contents": [{"parts": [{"text": prompt}]}], "generationConfig": {"temperature": temperature}}
    resp = httpx.post(url, params={"key": secret}, json=body, timeout=timeout)
    resp.raise_for_status()
    content = resp.json()["candidates"][0]["content"]["parts"][0]["text"]
    return (_strip_json_fences(content) if schema is not None else content), model


def chat_via_credential(
    messages: list[dict[str, str]], *, schema: dict[str, Any] | None = None,
    temperature: float = 0.2, timeout: float = 120.0, project_id: str | None = None,
) -> tuple[str, int, str] | None:
    """Invoke the first available configured provider API key. Returns (content, latency_ms, model) or None."""
    resolved = resolve_fallback_credential(project_id)
    if resolved is None:
        return None
    provider, secret = resolved
    started = time.monotonic()
    if provider in OPENAI_COMPAT_URLS:
        content, model = _call_openai_compat(provider, secret, messages, schema, temperature, timeout)
    elif provider == "anthropic":
        content, model = _call_anthropic(secret, messages, schema, temperature, timeout)
    elif provider == "google":
        content, model = _call_google(secret, messages, schema, temperature, timeout)
    else:
        return None
    latency = int((time.monotonic() - started) * 1000)
    logger.info("orchestrator fallback provider=%s model=%s latency_ms=%d", provider, model, latency)
    return content, latency, model
