"""Prometheus scrape endpoint for loom-api."""
from fastapi import APIRouter
from fastapi.responses import PlainTextResponse

from loom_common.metrics import shared_metrics

router = APIRouter(tags=["observability"])


@router.get(
    "/api/metrics",
    summary="Prometheus metrics for loom-api",
    response_class=PlainTextResponse,
    response_model=None,
    responses={
        200: {
            "description": "Prometheus text exposition format metrics",
            "content": {"text/plain": {"schema": {"type": "string"}}},
        }
    },
)
def metrics() -> PlainTextResponse:
    """Return Prometheus exposition metrics for loom-api."""
    return PlainTextResponse(shared_metrics.render(), media_type="text/plain; version=0.0.4")
