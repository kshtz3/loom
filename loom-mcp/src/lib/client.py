"""Thin HTTP client for the Loom API. Errors come back as JSON, never as exceptions."""
import json
from typing import Any

import httpx

from config import API_TOKEN, API_URL
from lib.telemetry import get_traceparent

TIMEOUT = 30.0


def call(method: str, path: str, body: dict[str, Any] | None = None,
         params: dict[str, Any] | None = None) -> Any:
    headers = {"X-Loom-Token": API_TOKEN}
    traceparent = get_traceparent()
    if traceparent:
        headers["traceparent"] = traceparent
    try:
        response = httpx.request(method, f"{API_URL}{path}", json=body, params=params, timeout=TIMEOUT,
                                 headers=headers)
    except httpx.HTTPError as exc:
        return {"error": "unreachable", "detail": str(exc)}
    try:
        data = response.json()
    except json.JSONDecodeError:
        data = {"detail": response.text[:500]}
    if response.status_code >= 400:
        return {"error": response.status_code, **(data if isinstance(data, dict) else {"detail": data})}
    return data
