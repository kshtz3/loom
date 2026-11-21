"""Application factory: routers, auth, error mapping, scheduler and console."""
import asyncio
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from conductor.config import settings
from conductor.lib.auth import TokenAuth
from conductor.lib.exceptions import ConductorError
from conductor.routers import agents, missions, operations, orchestrator, projects, runs, stream, system, tasks
from conductor.scheduler import engine
from conductor.services import events

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
logger = logging.getLogger("conductor")


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    events.hub.bind(asyncio.get_running_loop())
    task = asyncio.create_task(engine.run_forever())
    logger.info("Conductor %s started", settings.version)
    yield
    task.cancel()


def create_app() -> FastAPI:
    app = FastAPI(title="Conductor", version=settings.version, lifespan=lifespan,
                  description="Local AI engineering command center")
    app.add_middleware(TokenAuth)

    @app.exception_handler(ConductorError)
    async def domain_error(_: Request, exc: ConductorError) -> JSONResponse:
        return JSONResponse({"error": exc.code, "detail": exc.message}, status_code=exc.status_code)

    for module in (system, projects, agents, tasks, runs, missions, orchestrator, operations, stream):
        app.include_router(module.router)
    console = Path(settings.console_dir)
    if console.is_dir():
        app.mount("/", StaticFiles(directory=console, html=True), name="console")
    return app


app = create_app()