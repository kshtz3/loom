"""Client for loom-gateway. Talks to the configured internal URL only."""
import logging
from typing import Any

import httpx

from config import settings

logger = logging.getLogger(__name__)
TIMEOUT_SECONDS = 3.0


def _get(path: str) -> dict[str, Any]:
    response = httpx.get(settings.gateway_url.rstrip("/") + path, timeout=TIMEOUT_SECONDS,
                            headers={"Authorization": f"Bearer {settings.gateway_token}"})
    response.raise_for_status()
    return response.json()


def health() -> dict[str, Any]:
    """Gateway liveness. Never raises: an unreachable gateway reports reachable false."""
    try:
        return {"reachable": True, **_get("/health")}
    except (httpx.HTTPError, ValueError) as exc:
        logger.warning("gateway health check failed: %s", exc.__class__.__name__)
        return {"reachable": False, "status": "unreachable"}


def list_models() -> list[dict[str, Any]]:
    """Registered models as the gateway reports them. Empty when the gateway is unreachable."""
    try:
        return list(_get("/v1/models").get("models", []))
    except (httpx.HTTPError, ValueError) as exc:
        logger.warning("gateway model list failed: %s", exc.__class__.__name__)
        return []
