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

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class LLMResult:
    content: str
    latency_ms: int
    model: str


def _base() -> str:
    return settings.ollama_url.rstrip("/")


def chat(model: str, messages: list[dict[str, str]], *, schema: dict[str, Any] | None = None,
         timeout: float = 600.0, num_ctx: int = 8192, temperature: float = 0.2,
         project_id: str | None = None) -> LLMResult:
    """One non-streaming chat completion. Refused with KillSwitchActive while a switch covers it."""
    killswitch.require_open(project_id, None, "model call")
    payload: dict[str, Any] = {
        "model": model, "messages": messages, "stream": False, "keep_alive": "30m",
        "options": {"temperature": temperature, "num_ctx": num_ctx},
    }
    if schema is not None:
        payload["format"] = schema
    started = time.monotonic()
    try:
        response = httpx.post(f"{_base()}/api/chat", json=payload, timeout=timeout)
        response.raise_for_status()
    except httpx.HTTPError as exc:
        raise OrchestratorUnavailable(f"Ollama request failed: {exc}") from exc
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
        raise OrchestratorUnavailable(f"Ollama unreachable: {exc}") from exc
    models = response.json().get("models", [])
    return [{"name": m.get("name"), "size": m.get("size", 0),
             "family": (m.get("details") or {}).get("family", ""),
             "parameters": (m.get("details") or {}).get("parameter_size", "")} for m in models]


def health(model: str) -> dict[str, Any]:
    try:
        names = [m["name"] for m in list_models()]
    except OrchestratorUnavailable as exc:
        return {"reachable": False, "model": model, "model_available": False, "error": exc.message}
    return {"reachable": True, "model": model, "model_available": model in names, "models": names}
