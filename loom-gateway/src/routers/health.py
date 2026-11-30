"""Liveness endpoint for the gateway."""
from fastapi import APIRouter

router = APIRouter()


@router.get("/health", summary="Gateway liveness", response_model=dict)
def health() -> dict:
    return {"status": "ok", "service": "loom-gateway"}