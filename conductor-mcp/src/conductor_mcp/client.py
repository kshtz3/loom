"""Thin HTTP client for the Conductor API. Errors come back as JSON, never as exceptions."""
import json
import os
from typing import Any

import httpx

API_URL = os.environ.get("CONDUCTOR_API_URL", "http://conductor-api:8000").rstrip("/")
API_TOKEN = os.environ.get("CONDUCTOR_API_TOKEN", "")
TIMEOUT = 30.0


def call(method: str, path: str, body: dict[str, Any] | None = None,
         params: dict[str, Any] | None = None) -> Any:
    try:
        response = httpx.request(method, f"{API_URL}{path}", json=body, params=params, timeout=TIMEOUT,
                                 headers={"X-Conductor-Token": API_TOKEN})
    except httpx.HTTPError as exc:
        return {"error": "unreachable", "detail": str(exc)}
    try:
        data = response.json()
    except json.JSONDecodeError:
        data = {"detail": response.text[:500]}
    if response.status_code >= 400:
        return {"error": response.status_code, **(data if isinstance(data, dict) else {"detail": data})}
    return data
