"""Application factory: auto-included routers, auth, error mapping and console. The scheduler runs only in loom-api-scheduler."""
import asyncio
import importlib
import logging
import pkgutil
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from config import settings
from lib.db import session_scope
from lib.error_handlers import register_error_handlers
from lib.request_id import RequestIdMiddleware
from loom_common.logging_setup import configure_logging
from loom_common.tracing import ObservabilityMiddleware
import models
from rbac import accounts
from rbac.middleware import RbacMiddleware
from registry import roles
import routers
from services import events

configure_logging("loom-api")
models.register_all_tables()
logger = logging.getLogger("loom")


def _bootstrap_operator() -> None:
    """Create the first owner account from LOOM_API_TOKEN and seed default SDLC roles."""
    with session_scope() as db:
        accounts.ensure_bootstrap_admin(db)
        roles.seed_default_roles(db)


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    await asyncio.to_thread(_bootstrap_operator)
    await events.bus.start()
    logger.info("Loom %s started", settings.version)
    yield
    await events.bus.stop()


def _router_modules() -> list:
    """Import every module under routers/ that defines `router`, in name order."""
    found = []
    for info in sorted(pkgutil.iter_modules(routers.__path__), key=lambda item: item.name):
        module = importlib.import_module(f"{routers.__name__}.{info.name}")
        if hasattr(module, "router"):
            found.append(module)
    return found


def create_app() -> FastAPI:
    app = FastAPI(title="Loom", version=settings.version, lifespan=lifespan,
                  description="Local AI engineering command center")
    app.add_middleware(RbacMiddleware)
    app.add_middleware(RequestIdMiddleware)
    app.add_middleware(ObservabilityMiddleware)
    register_error_handlers(app)

    for module in _router_modules():
        app.include_router(module.router)
    console = Path(settings.console_dir)
    if console.is_dir():
        app.mount("/", StaticFiles(directory=console, html=True), name="console")
    return app


app = create_app()