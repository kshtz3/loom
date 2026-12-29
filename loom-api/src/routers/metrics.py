"""Prometheus scrape endpoint for loom-api (HTTP + live domain gauges)."""
from fastapi import APIRouter, Depends
from fastapi.responses import PlainTextResponse
from sqlalchemy.orm import Session

from lib.db import get_db
from loom_common.metrics import shared_metrics
from services import domain_metrics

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
def metrics(db: Session = Depends(get_db)) -> PlainTextResponse:
    """Return Prometheus exposition metrics including queue depth, claims, attempts, and usage."""
    domain_metrics.collect_domain_metrics(db, shared_metrics)
    return PlainTextResponse(shared_metrics.render(), media_type="text/plain; version=0.0.4")
