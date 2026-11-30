"""Scheduler entrypoint: `python -m scheduler`.

Runs the job loop without the HTTP server, so the loom-api-scheduler service can run it
as its own process from the same image as loom-api.

A heartbeat file is touched every few seconds so the container health check can tell a
live loop from a hung process.
"""
import asyncio
import logging
from pathlib import Path

import models
from scheduler import engine

# Private run directory created by the image (owned by the service user, not world-writable like /tmp).
HEARTBEAT_FILE = Path("/app/run/scheduler.heartbeat")
HEARTBEAT_SECONDS = 5.0
logger = logging.getLogger("loom.scheduler")


async def _heartbeat() -> None:
    HEARTBEAT_FILE.parent.mkdir(mode=0o750, parents=True, exist_ok=True)
    while True:
        HEARTBEAT_FILE.touch()
        await asyncio.sleep(HEARTBEAT_SECONDS)


async def _run() -> None:
    beat = asyncio.create_task(_heartbeat())
    try:
        await engine.run_forever()
    finally:
        beat.cancel()


def main() -> None:
    models.register_all_tables()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    logger.info("Loom scheduler process starting")
    asyncio.run(_run())


if __name__ == "__main__":
    main()
