"""Ollama client with JSON-schema structured output."""
import json
import logging
import time
from dataclasses import dataclass
from typing import Any

import httpx

from config import settings
from killswitch import state as killswitch
from lib.exceptions import OrchestratorUnavailable, ValidationFailed
from orchestrator import llm_fallback

logger = logging.getLogger(__name__)

OLLAMA_COOLDOWN_SECONDS = 60.0
_ollama_down_until: float | None = None


@dataclass(frozen=True)
class LLMResult:
    content: str
    latency_ms: int
    model: str


def _base() -> str:
    return settings.ollama_url.rstrip("/")


def reset_ollama_cooldown() -> None:
    """Clear the Ollama negative-cache cooldown so subsequent calls probe Ollama again."""
    global _ollama_down_until
    _ollama_down_until = None


def _ollama_in_cooldown() -> bool:
    return _ollama_down_until is not None and time.monotonic() < _ollama_down_until


def _mark_ollama_down() -> None:
    global _ollama_down_until
    _ollama_down_until = time.monotonic() + OLLAMA_COOLDOWN_SECONDS


def _try_fallback_chat(
    messages: list[dict[str, str]], *, schema: dict[str, Any] | None,
    temperature: float, timeout: float, project_id: str | None,
) -> LLMResult | None:
    try:
        fallback = llm_fallback.chat_via_credential(
            messages, schema=schema, temperature=temperature, timeout=timeout, project_id=project_id,
        )
    except httpx.HTTPError as fb_exc:
        raise OrchestratorUnavailable(f"Ollama and API-key fallback failed: {fb_exc}") from fb_exc
    if fallback is None:
        return None
    fb_content, fb_latency, fb_model = fallback
    return LLMResult(content=fb_content, latency_ms=fb_latency, model=fb_model)


def _fallback_health(model: str) -> dict[str, Any] | None:
    resolved = llm_fallback.resolve_fallback_credential(None)
    if resolved is None:
        return None
    provider, _ = resolved
    fb_model = llm_fallback.DEFAULT_MODELS.get(provider, model)
    return {
        "reachable": True, "model": fb_model, "model_available": True,
        "models": [fb_model], "fallback_provider": provider,
    }


def chat(model: str, messages: list[dict[str, str]], *, schema: dict[str, Any] | None = None,
         timeout: float = 600.0, num_ctx: int = 8192, temperature: float = 0.2,
         project_id: str | None = None) -> LLMResult:
    """One non-streaming chat completion. Refused with KillSwitchActive while a switch covers it."""
    killswitch.require_open(project_id, None, "model call")
    if _ollama_in_cooldown():
        fb_result = _try_fallback_chat(
            messages, schema=schema, temperature=temperature, timeout=min(timeout, 120.0), project_id=project_id,
        )
        if fb_result is not None:
            return fb_result
    payload: dict[str, Any] = {
        "model": model, "messages": messages, "stream": False, "keep_alive": "30m",
        "options": {"temperature": temperature, "num_ctx": num_ctx},
    }
    if schema is not None:
        payload["format"] = schema
    started = time.monotonic()
    try:
        response = httpx.post(f"{_base()}/api/chat", json=payload, timeout=httpx.Timeout(timeout, connect=3.0))
        response.raise_for_status()
    except httpx.HTTPError as exc:
        _mark_ollama_down()
        fb_result = _try_fallback_chat(
            messages, schema=schema, temperature=temperature, timeout=min(timeout, 120.0), project_id=project_id,
        )
        if fb_result is not None:
            return fb_result
        raise OrchestratorUnavailable(f"Ollama request failed: {exc}") from exc
    reset_ollama_cooldown()
    content = response.json().get("message", {}).get("content", "")
    latency = int((time.monotonic() - started) * 1000)
    logger.info("ollama chat model=%s latency_ms=%d chars=%d", model, latency, len(content))
    return LLMResult(content=content, latency_ms=latency, model=model)


def chat_json(model: str, messages: list[dict[str, str]], schema: dict[str, Any],
              timeout: float = 600.0, project_id: str | None = None) -> tuple[dict[str, Any], LLMResult]:
    """Structured completion parsed as a JSON object."""
    result = chat(model, messages, schema=schema, timeout=timeout, project_id=project_id)
    try:
        data = json.loads(result.content)
    except json.JSONDecodeError as exc:
        raise ValidationFailed(f"model returned invalid JSON: {exc}") from exc
    if not isinstance(data, dict):
        raise ValidationFailed("model output is not a JSON object")
    return data, result


def list_models() -> list[dict[str, Any]]:
    try:
        response = httpx.get(f"{_base()}/api/tags", timeout=5.0)
        response.raise_for_status()
    except httpx.HTTPError as exc:
        _mark_ollama_down()
        raise OrchestratorUnavailable(f"Ollama unreachable: {exc}") from exc
    reset_ollama_cooldown()
    models = response.json().get("models", [])
    return [{"name": m.get("name"), "size": m.get("size", 0),
             "family": (m.get("details") or {}).get("family", ""),
             "parameters": (m.get("details") or {}).get("parameter_size", "")} for m in models]


def health(model: str) -> dict[str, Any]:
    if _ollama_in_cooldown():
        fb = _fallback_health(model)
        if fb is not None:
            return fb
    try:
        names = [m["name"] for m in list_models()]
    except OrchestratorUnavailable as exc:
        fb = _fallback_health(model)
        if fb is not None:
            return fb
        return {"reachable": False, "model": model, "model_available": False, "error": exc.message}
    return {"reachable": True, "model": model, "model_available": model in names, "models": names}
