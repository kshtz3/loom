"""Load and reliability suite (task 11.4): API latency, SSE delay and state durability across an app restart.

Run inside the loom-api container against loom_test: see docs/performance.md.
"""
import asyncio
import json
import time
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, func, select

from load import (
    API_P95_SECONDS, CONCURRENT_AGENTS, PROJECTS, SSE_CLIENTS, SSE_P95_DELAY_SECONDS, fan_out, percentile,
)

REQUESTS_PER_AGENT = 30
EVENTS_PER_CLIENT = 20
PREFIX = f"perf{uuid.uuid4().hex[:6]}-"


@pytest.fixture
def world():
    from config import settings
    from lib.db import SessionLocal
    from models.project import Project
    from models.work import Mission
    import models
    models.register_all_tables()
    db = SessionLocal()
    db.execute(delete(Project).where(Project.id.like(f"{PREFIX}%")))
    for p in range(PROJECTS):
        db.add(Project(id=f"{PREFIX}{p}", name=f"Perf {p}", root_path=f"/projects/perf-{p}"))
    db.flush()
    for p in range(PROJECTS):
        for m in range(4):
            db.add(Mission(id=f"{PREFIX}m{p}{m}", project_id=f"{PREFIX}{p}", goal="load goal"))
    db.commit()
    yield {"headers": {"x-loom-token": settings.api_token}, "db": db}
    db.execute(delete(Project).where(Project.id.like(f"{PREFIX}%")))
    db.commit()
    db.close()


def test_api_p95_under_500ms_for_ten_agents_across_five_projects(world) -> None:
    from main import app
    client = TestClient(app)

    def agent(index: int) -> list[float]:
        project = f"{PREFIX}{index % PROJECTS}"
        paths = [f"/api/projects/{project}", f"/api/tasks?project_id={project}", "/api/meta", "/api/projects"]
        samples = []
        for n in range(REQUESTS_PER_AGENT):
            started = time.perf_counter()
            reply = client.get(paths[n % len(paths)], headers=world["headers"])
            samples.append(time.perf_counter() - started)
            assert reply.status_code == 200, reply.text
        return samples

    samples = fan_out(CONCURRENT_AGENTS, agent)
    assert len(samples) == CONCURRENT_AGENTS * REQUESTS_PER_AGENT
    assert percentile(samples, 0.95) < API_P95_SECONDS


def test_fifty_sse_clients_see_events_with_p95_delay_under_two_seconds(world) -> None:
    from routers.stream import sse_stream
    from services import events
    from services.event_bus import EventBus
    from config import settings

    async def scenario() -> list[float]:
        bus = EventBus(settings.valkey_url)
        await bus.start()
        assert await bus.wait_ready()
        delays: list[float] = []

        async def client() -> None:
            seen = 0
            async for frame in sse_stream(bus, None, keepalive=5.0):
                if not frame.startswith("event: perf"):
                    if "data: " not in frame:
                        continue
                for line in frame.splitlines():
                    if line.startswith("data: "):
                        body = json.loads(line[6:])
                        sent = (body.get("payload") or {}).get("data", {}).get("sent")
                        if sent is not None:
                            delays.append(time.time() - sent)
                            seen += 1
                if seen >= EVENTS_PER_CLIENT:
                    return

        tasks = [asyncio.create_task(client()) for _ in range(SSE_CLIENTS)]
        await asyncio.sleep(0.5)
        for n in range(EVENTS_PER_CLIENT):
            payload = {"type": "signal", "kind": "perf", "data": {"project_id": f"{PREFIX}0", "sent": time.time(), "n": n}}
            await asyncio.to_thread(bus.publish, events.envelope(payload))
            await asyncio.sleep(0.02)
        await asyncio.wait_for(asyncio.gather(*tasks), timeout=30)
        await bus.stop()
        return delays

    delays = asyncio.run(scenario())
    assert len(delays) == SSE_CLIENTS * EVENTS_PER_CLIENT
    assert percentile(delays, 0.95) < SSE_P95_DELAY_SECONDS


def test_state_survives_an_application_restart(world) -> None:
    from lib.db import SessionLocal, engine
    from main import create_app
    from models.work import Mission

    def count() -> int:
        with SessionLocal() as check:
            return check.scalar(select(func.count()).select_from(Mission).where(Mission.id.like(f"{PREFIX}m%")))

    before = count()
    assert before == PROJECTS * 4
    engine.dispose()
    restarted = TestClient(create_app())
    assert count() == before
    reply = restarted.get(f"/api/projects/{PREFIX}2", headers=world["headers"])
    assert reply.status_code == 200 and reply.json()["id"] == f"{PREFIX}2"
