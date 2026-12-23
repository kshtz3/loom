"""Gateway app: health, the model registry, and model calls routed Nemotron first with an Ollama fallback."""
import asyncio
import json
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from loom_common.errors import LoomError, exception_to_response
from broker import ApiClient, Broker
from config import settings
from gatehouse.proxy import AuditRecord
from providers.factory import build_providers
from registry import PROVIDER_NVIDIA, PROVIDER_OPENROUTER, build_registry, role_routes
from router import ModelRouter
from routers import health, inference, metrics, models
from loom_common.tracing import ObservabilityMiddleware
from security.inbound import InboundAuthMiddleware

audit_logger = logging.getLogger("loom.gateway.audit")


def _gateway_audit_hook(record: AuditRecord) -> bool:
    """Immutable pre-log audit hook for brokered provider calls (redacted metadata only)."""
    payload = {
        "provider": record.provider,
        "method": record.method,
        "url": record.url,
        "caller_subject": record.caller_subject,
        "project_id": record.project_id,
        "agent_id": record.agent_id,
    }
    audit_logger.info("gateway.outbound.prelog %s", json.dumps(payload, sort_keys=True))
    return True


async def _probe_loop(router: ModelRouter, interval: float) -> None:
    while True:
        await asyncio.sleep(interval)
        await asyncio.to_thread(router.run_probes)


@asynccontextmanager
async def lifespan(app: FastAPI):
    task = None
    if settings.health_interval_seconds > 0:
        task = asyncio.create_task(_probe_loop(app.state.router, settings.health_interval_seconds))
    try:
        yield
    finally:
        if task is not None:
            task.cancel()


app = FastAPI(title="Loom Gateway", description="Model routing gateway", lifespan=lifespan)
app.state.registry = build_registry(settings)
app.state.routes = role_routes(settings)
# Remote credentials are resolved server-side per call by the broker (task 6.10). Without a gateway token only
# Ollama serves calls and the skipped Nemotron route is recorded.
_broker = (
    Broker(
        ApiClient(settings.api_url, settings.gateway_token),
        audit_hook=_gateway_audit_hook,
        require_audit_hook=True,
        base_urls={
            PROVIDER_NVIDIA: settings.nvidia_base_url,
            PROVIDER_OPENROUTER: settings.openrouter_base_url,
        },
    )
    if settings.gateway_token
    else None
)
app.state.router = ModelRouter(build_providers(settings), app.state.registry, app.state.routes, broker=_broker)
app.include_router(health.router)
app.include_router(models.router)
app.include_router(inference.router)
app.include_router(metrics.router)
app.add_middleware(InboundAuthMiddleware, settings=settings)
app.add_middleware(ObservabilityMiddleware)


@app.exception_handler(LoomError)
async def loom_error_handler(_: Request, exc: LoomError) -> JSONResponse:
    status, envelope = exception_to_response(exc)
    return JSONResponse(envelope, status_code=status)
