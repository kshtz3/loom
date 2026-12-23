"""Multi-provider API-key routing and fallback for the AIDE Orchestrator (Gemini, Kiro, Copilot, Nemotron, etc.)."""
from __future__ import annotations

import json
import logging
import re
import time
from dataclasses import dataclass
from typing import Any

import httpx
from sqlalchemy import select

from config import settings
from credentials import crypto
from lib.db import SessionLocal
from models.credential import Credential, CredentialPool, CredentialPoolMember

logger = logging.getLogger(__name__)

PROVIDER_ALIASES: dict[str, str] = {
    "gemini": "google",
    "copilot": "github_copilot",
    "github-copilot": "github_copilot",
    "claude": "anthropic",
}

PROVIDER_PRIORITY = (
    "nvidia",
    "google",
    "github_copilot",
    "kiro",
    "anthropic",
    "openrouter",
    "openai",
)

OPENAI_COMPAT_URLS = {
    "nvidia": "https://integrate.api.nvidia.com/v1/chat/completions",
    "openrouter": "https://openrouter.ai/api/v1/chat/completions",
    "openai": "https://api.openai.com/v1/chat/completions",
    "github_copilot": "https://models.inference.ai.azure.com/chat/completions",
}

PROVIDER_CATALOG: dict[str, dict[str, Any]] = {
    "nvidia": {
        "label": "NVIDIA Nemotron",
        "models": (
            getattr(settings, "nvidia_model", None) or "nvidia/nemotron-3.5-super-vl-120b-a12b",
            "nvidia/llama-3.3-nemotron-super-49b-v1",
            "nvidia/llama-3.1-nemotron-70b-instruct",
        ),
        "supports_reasoning": True,
    },
    "google": {
        "label": "Google Gemini",
        "models": ("gemini-2.5-flash", "gemini-2.5-pro", "gemini-2.5-flash-lite"),
        "supports_reasoning": True,
    },
    "github_copilot": {
        "label": "GitHub Copilot",
        "models": ("gpt-4.1", "gpt-4o", "o3-mini", "DeepSeek-R1"),
        "supports_reasoning": True,
    },
    "kiro": {
        "label": "Kiro (Claude / Bedrock)",
        "models": ("claude-3-7-sonnet-latest", "claude-3-5-sonnet-latest", "claude-3-5-haiku-latest"),
        "supports_reasoning": True,
    },
    "anthropic": {
        "label": "Anthropic Claude",
        "models": ("claude-3-7-sonnet-latest", "claude-3-5-sonnet-latest", "claude-3-5-haiku-latest"),
        "supports_reasoning": True,
    },
    "openai": {
        "label": "OpenAI",
        "models": ("gpt-4.1", "gpt-4o-mini", "o3-mini"),
        "supports_reasoning": True,
    },
    "openrouter": {
        "label": "OpenRouter",
        "models": (
            "nvidia/nemotron-3-super-120b-a12b:free",
            "google/gemini-2.5-pro-exp-03-25",
            "anthropic/claude-3.7-sonnet",
        ),
        "supports_reasoning": True,
    },
    "ollama": {
        "label": "Local Ollama",
        "models": (settings.ollama_model or "qwen2.5:7b", "deepseek-r1:8b", "codellama:7b"),
        "supports_reasoning": False,
    },
}

DEFAULT_MODELS = {
    "nvidia": getattr(settings, "nvidia_model", None) or "nvidia/nemotron-3.5-super-vl-120b-a12b",
    "google": "gemini-2.5-flash",
    "github_copilot": "gpt-4.1",
    "kiro": "claude-3-7-sonnet-latest",
    "anthropic": "claude-3-5-sonnet-latest",
    "openai": "gpt-4o-mini",
    "openrouter": "nvidia/nemotron-3-super-120b-a12b:free",
}

_THINK_RE = re.compile(r"<think>(.*?)</think>", re.DOTALL)
_GEMINI_BUDGETS = {"low": 1024, "medium": 4096, "high": 8192, "xhigh": 16384}
_ANTHROPIC_BUDGETS = {"high": 6000, "xhigh": 12000}


@dataclass(frozen=True)
class FallbackReply:
    """Structured result from a remote provider inference call."""

    content: str
    latency_ms: int
    model: str
    provider: str = ""
    reasoning: str = ""
    input_tokens: int = 0
    output_tokens: int = 0


def canonical_provider(provider: str | None) -> str:
    clean = (provider or "").strip().lower().replace(" ", "_")
    return PROVIDER_ALIASES.get(clean, clean)


def _match_provider_variants(canon: str) -> tuple[str, ...]:
    variants = [canon] + [alias for alias, target in PROVIDER_ALIASES.items() if target == canon]
    return tuple(dict.fromkeys(variants))


def _project_and_global_credentials(db, project_id: str | None) -> list[Credential]:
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
    return candidates


def resolve_fallback_credential(project_id: str | None) -> tuple[str, str] | None:
    """Return (provider, decrypted_secret) from project pool or global credentials."""
    with SessionLocal() as db:
        candidates = _project_and_global_credentials(db, project_id)
        by_rank = sorted(
            candidates,
            key=lambda c: (
                PROVIDER_PRIORITY.index(canonical_provider(c.provider))
                if canonical_provider(c.provider) in PROVIDER_PRIORITY
                else 99
            ),
        )
        for cred in by_rank:
            canon = canonical_provider(cred.provider)
            if canon in DEFAULT_MODELS:
                return canon, crypto.decrypt(cred.encrypted_secret)
    env_nvidia = getattr(settings, "nvidia_api_key", "")
    if env_nvidia:
        return "nvidia", env_nvidia
    return None


def resolve_provider_credential(project_id: str | None, preferred_provider: str | None) -> tuple[str, str] | None:
    """Resolve credential matching explicit `preferred_provider`, falling back to priority resolution when unset."""
    canon = canonical_provider(preferred_provider)
    if not canon:
        return resolve_fallback_credential(project_id)
    variants = _match_provider_variants(canon)
    with SessionLocal() as db:
        candidates = _project_and_global_credentials(db, project_id)
        for cred in candidates:
            if canonical_provider(cred.provider) == canon or cred.provider.strip().lower() in variants:
                return canon, crypto.decrypt(cred.encrypted_secret)
        # Try global credentials when project pool omitted this provider explicitly selected by operator.
        global_rows = list(db.scalars(select(Credential).order_by(Credential.created_at.asc())))
        for cred in global_rows:
            if canonical_provider(cred.provider) == canon or cred.provider.strip().lower() in variants:
                return canon, crypto.decrypt(cred.encrypted_secret)
    if canon == "nvidia" and getattr(settings, "nvidia_api_key", ""):
        return "nvidia", str(getattr(settings, "nvidia_api_key"))
    return None


def provider_catalog(db, project_id: str | None = None) -> list[dict[str, Any]]:
    """Return all supported AI providers with masked availability and model lists (zero secrets)."""
    creds = list(db.scalars(select(Credential).order_by(Credential.created_at.asc()))) if db is not None else []
    counts: dict[str, int] = {}
    for cred in creds:
        canon = canonical_provider(cred.provider)
        counts[canon] = counts.get(canon, 0) + 1
    out: list[dict[str, Any]] = []
    for pid, meta in PROVIDER_CATALOG.items():
        if pid == "ollama":
            configured = bool(settings.ollama_url)
            count = 1 if configured else 0
        else:
            count = counts.get(pid, 0)
            if pid == "nvidia" and getattr(settings, "nvidia_api_key", ""):
                count = max(count, 1)
            configured = count > 0
        models = list(dict.fromkeys(str(m) for m in meta["models"] if m))
        out.append({
            "id": pid,
            "label": meta["label"],
            "configured": configured,
            "credential_count": count,
            "default_model": models[0] if models else "",
            "models": models,
            "supports_reasoning": bool(meta.get("supports_reasoning")),
        })
    return out


def _strip_json_fences(text: str) -> str:
    cleaned = _THINK_RE.sub("", text).strip()
    m = re.match(r"^```(?:json)?\s*\n?(.*?)\n?```\s*$", cleaned, flags=re.DOTALL)
    return m.group(1).strip() if m else cleaned


def _split_think(text: str) -> tuple[str, str]:
    thoughts = [part.strip() for part in _THINK_RE.findall(text or "") if part.strip()]
    cleaned = _THINK_RE.sub("", text or "").strip() if thoughts else (text or "")
    return cleaned, "\n\n".join(thoughts)


def _schema_instruction(schema: dict[str, Any]) -> str:
    return (
        "Return a single valid JSON object matching this JSON schema. "
        f"No markdown fences or extra text.\n{json.dumps(schema)}"
    )


def _call_openai_compat(
    provider: str,
    secret: str,
    messages: list[dict[str, str]],
    schema: dict[str, Any] | None,
    temperature: float,
    timeout: float,
    *,
    model_override: str | None = None,
    max_tokens: int = 4096,
    reasoning_effort: str | None = None,
) -> FallbackReply:
    model = (model_override or "").strip() or DEFAULT_MODELS[provider]
    msgs = list(messages)
    if schema is not None:
        msgs.append({"role": "system", "content": _schema_instruction(schema)})
    body: dict[str, Any] = {"model": model, "messages": msgs, "temperature": temperature, "max_tokens": max_tokens}
    if reasoning_effort and provider in ("openai", "github_copilot", "openrouter"):
        body["reasoning_effort"] = "high" if reasoning_effort == "xhigh" else reasoning_effort
    if schema is not None and provider in ("openai", "openrouter", "github_copilot"):
        body["response_format"] = {"type": "json_object"}
    headers = {"Authorization": f"Bearer {secret}", "Content-Type": "application/json"}
    started = time.monotonic()
    resp = httpx.post(OPENAI_COMPAT_URLS[provider], json=body, headers=headers, timeout=timeout)
    resp.raise_for_status()
    data = resp.json()
    choice = (data.get("choices") or [{}])[0]
    msg = choice.get("message") or {}
    raw_content = str(msg.get("content") or "")
    cleaned, inline_think = _split_think(raw_content)
    reasoning = str(msg.get("reasoning_content") or msg.get("reasoning") or inline_think or "")
    content = _strip_json_fences(raw_content) if schema is not None else cleaned
    usage = data.get("usage") or {}
    return FallbackReply(
        content=content,
        latency_ms=int((time.monotonic() - started) * 1000),
        model=str(data.get("model") or model),
        provider=provider,
        reasoning=reasoning,
        input_tokens=int(usage.get("prompt_tokens") or 0),
        output_tokens=int(usage.get("completion_tokens") or 0),
    )


def _call_anthropic_or_kiro(
    provider: str,
    secret: str,
    messages: list[dict[str, str]],
    schema: dict[str, Any] | None,
    temperature: float,
    timeout: float,
    *,
    model_override: str | None = None,
    max_tokens: int = 4096,
    reasoning_effort: str | None = None,
) -> FallbackReply:
    model = (model_override or "").strip() or DEFAULT_MODELS.get(provider, DEFAULT_MODELS["anthropic"])
    sys_parts = [m["content"] for m in messages if m.get("role") == "system"]
    if schema is not None:
        sys_parts.append(_schema_instruction(schema))
    chat_msgs = [m for m in messages if m.get("role") != "system"]
    body: dict[str, Any] = {"model": model, "max_tokens": max_tokens, "temperature": temperature, "messages": chat_msgs}
    if sys_parts:
        body["system"] = "\n\n".join(sys_parts)
    if reasoning_effort in _ANTHROPIC_BUDGETS and schema is None:
        body["thinking"] = {"type": "enabled", "budget_tokens": _ANTHROPIC_BUDGETS[reasoning_effort]}
        body["temperature"] = 1.0
    headers = {"x-api-key": secret, "anthropic-version": "2023-06-01", "Content-Type": "application/json"}
    started = time.monotonic()
    resp = httpx.post("https://api.anthropic.com/v1/messages", json=body, headers=headers, timeout=timeout)
    resp.raise_for_status()
    data = resp.json()
    blocks = data.get("content", [])
    raw_content = "".join(b.get("text", "") for b in blocks if b.get("type") == "text")
    reasoning = "\n\n".join(b.get("thinking", "") for b in blocks if b.get("type") == "thinking" and b.get("thinking"))
    usage = data.get("usage") or {}
    return FallbackReply(
        content=_strip_json_fences(raw_content) if schema is not None else raw_content,
        latency_ms=int((time.monotonic() - started) * 1000),
        model=str(data.get("model") or model),
        provider=provider,
        reasoning=reasoning,
        input_tokens=int(usage.get("input_tokens") or 0),
        output_tokens=int(usage.get("output_tokens") or 0),
    )


def _call_google(
    secret: str,
    messages: list[dict[str, str]],
    schema: dict[str, Any] | None,
    temperature: float,
    timeout: float,
    *,
    model_override: str | None = None,
    max_tokens: int = 4096,
    reasoning_effort: str | None = None,
) -> FallbackReply:
    model = (model_override or "").strip() or DEFAULT_MODELS["google"]
    sys_parts = [m["content"] for m in messages if m.get("role") == "system"]
    contents = [
        {"role": "model" if m["role"] == "assistant" else "user", "parts": [{"text": m["content"]}]}
        for m in messages if m.get("role") != "system"
    ]
    if schema is not None:
        sys_parts.append(_schema_instruction(schema))
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
    gen_cfg: dict[str, Any] = {"temperature": temperature, "maxOutputTokens": max_tokens}
    if reasoning_effort in _GEMINI_BUDGETS and schema is None:
        gen_cfg["thinkingConfig"] = {"thinkingBudget": _GEMINI_BUDGETS[reasoning_effort]}
    body: dict[str, Any] = {"contents": contents, "generationConfig": gen_cfg}
    if sys_parts:
        body["systemInstruction"] = {"parts": [{"text": "\n\n".join(sys_parts)}]}
    started = time.monotonic()
    resp = httpx.post(url, params={"key": secret}, json=body, timeout=timeout)
    resp.raise_for_status()
    data = resp.json()
    candidate = (data.get("candidates") or [{}])[0]
    parts = (candidate.get("content") or {}).get("parts", [])
    thoughts = [p.get("text", "") for p in parts if p.get("thought")]
    text = "".join(p.get("text", "") for p in parts if not p.get("thought"))
    meta = data.get("usageMetadata") or {}
    return FallbackReply(
        content=_strip_json_fences(text) if schema is not None else text,
        latency_ms=int((time.monotonic() - started) * 1000),
        model=str(data.get("modelVersion") or model),
        provider="google",
        reasoning="\n\n".join(t for t in thoughts if t),
        input_tokens=int(meta.get("promptTokenCount") or 0),
        output_tokens=int(meta.get("candidatesTokenCount") or 0),
    )


def chat_detailed_via_credential(
    messages: list[dict[str, str]],
    *,
    schema: dict[str, Any] | None = None,
    temperature: float = 0.2,
    timeout: float = 120.0,
    project_id: str | None = None,
    provider: str | None = None,
    model: str | None = None,
    max_tokens: int = 4096,
    reasoning_effort: str | None = None,
) -> FallbackReply | None:
    """Invoke the selected (or highest-priority) configured API credential and return rich reply metadata."""
    resolved = resolve_provider_credential(project_id, provider)
    if resolved is None:
        return None
    chosen_provider, secret = resolved
    if chosen_provider in OPENAI_COMPAT_URLS:
        out = _call_openai_compat(
            chosen_provider, secret, messages, schema, temperature, timeout,
            model_override=model, max_tokens=max_tokens, reasoning_effort=reasoning_effort,
        )
    elif chosen_provider in ("anthropic", "kiro"):
        out = _call_anthropic_or_kiro(
            chosen_provider, secret, messages, schema, temperature, timeout,
            model_override=model, max_tokens=max_tokens, reasoning_effort=reasoning_effort,
        )
    elif chosen_provider == "google":
        out = _call_google(
            secret, messages, schema, temperature, timeout,
            model_override=model, max_tokens=max_tokens, reasoning_effort=reasoning_effort,
        )
    else:
        return None
    logger.info("orchestrator provider=%s model=%s latency_ms=%d", out.provider, out.model, out.latency_ms)
    return out


def chat_via_credential(
    messages: list[dict[str, str]], *, schema: dict[str, Any] | None = None,
    temperature: float = 0.2, timeout: float = 120.0, project_id: str | None = None,
) -> tuple[str, int, str] | None:
    """Backward-compatible wrapper returning (content, latency_ms, model) or None."""
    out = chat_detailed_via_credential(
        messages, schema=schema, temperature=temperature, timeout=timeout, project_id=project_id,
    )
    return (out.content, out.latency_ms, out.model) if out is not None else None
