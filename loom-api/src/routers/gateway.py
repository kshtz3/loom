"""Gateway status for the console."""
from fastapi import APIRouter

from services import gateway_client

router = APIRouter(prefix="/api/gateway", tags=["gateway"])


@router.get("/status", summary="Gateway reachability and registered models", response_model=dict)
def status() -> dict:
    health = gateway_client.health()
    models = gateway_client.list_models() if health["reachable"] else []
    return {"gateway": health, "models": models}
