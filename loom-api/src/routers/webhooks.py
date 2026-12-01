"""Inbound webhook endpoints for self-healing CI failure triggers."""
from __future__ import annotations

import json
import logging
from typing import Any

from fastapi import APIRouter, Query, Request
from pydantic import BaseModel

from config import settings
from loom_common.errors import AuthenticationError, ValidationFailed
from orchestrator.ci_healer import RepairMissionSpec, parse_ci_failure_payload, verify_webhook_signature

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/webhooks", tags=["webhooks"])


class CiWebhookOut(BaseModel):
    """Response schema for a validated CI failure webhook."""

    accepted: bool = True
    mission_spec: RepairMissionSpec


def _signature_header(request: Request) -> str | None:
    return request.headers.get("x-hub-signature-256") or request.headers.get("x-loom-signature")


def _resolve_provider(request: Request, explicit: str | None, payload: dict[str, Any]) -> str:
    if explicit:
        return explicit
    if request.headers.get("x-github-event"):
        return "github"
    if request.headers.get("x-gitlab-event") or "object_kind" in payload:
        return "gitlab"
    return "github"


@router.post(
    "/ci",
    summary="Validate a CI failure webhook and return a scoped repair mission spec",
    response_model=CiWebhookOut,
)
async def receive_ci_webhook(
    request: Request,
    provider: str | None = Query(default=None, description="CI provider name (github or gitlab)"),
) -> CiWebhookOut:
    """Verify the HMAC webhook signature and normalize the CI failure payload."""
    raw_body = await request.body()
    sig = _signature_header(request)
    if not verify_webhook_signature(raw_body, sig, settings.signing_key):
        raise AuthenticationError("invalid or missing webhook signature")

    try:
        payload = json.loads(raw_body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValidationFailed("invalid JSON webhook payload", field="body") from exc

    if not isinstance(payload, dict):
        raise ValidationFailed("webhook payload must be a JSON object", field="body")

    resolved_provider = _resolve_provider(request, provider, payload)
    spec = parse_ci_failure_payload(resolved_provider, payload)
    logger.info(
        "Validated CI failure webhook provider=%s repo=%s branch=%s",
        spec.provider,
        spec.repo,
        spec.branch,
    )
    return CiWebhookOut(accepted=True, mission_spec=spec)
