"""Container lifecycle, logs and stats routes, scoped to one project (BR-CTR-001)."""
import json
import time
from collections.abc import Iterator

from fastapi import APIRouter, Depends, Query, Request, Response
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from containers import service
from containers.spec import CreateRequest
from lib.db import get_db
from lib.exceptions import ValidationFailed

router = APIRouter(tags=["containers"])
BASE = "/api/projects/{project_id}/containers"
STATS_INTERVAL_SECONDS = 3.0
ACTIONS = ("start", "stop", "restart", "pause", "unpause", "rebuild")


class PortIn(BaseModel):
    container_port: int = Field(ge=1, le=65535)
    host_port: int = Field(ge=1, le=65535)
    protocol: str = Field(default="tcp", pattern="^(tcp|udp)$")


class VolumeIn(BaseModel):
    name: str = Field(min_length=1, max_length=100, description="Named volume starting with loom-{project_id}-")
    target: str = Field(min_length=1, max_length=200)
    read_only: bool = False


class ContainerIn(BaseModel):
    task_id: str = Field(min_length=1, max_length=64)
    worktree: str = Field(min_length=1, max_length=1024, description="Task worktree directory inside the project")
    ports: list[PortIn] = Field(default_factory=list, max_length=10)
    volumes: list[VolumeIn] = Field(default_factory=list, max_length=5)
    networks: list[str] = Field(default_factory=list, max_length=3)
    command: list[str] | None = Field(default=None, max_length=50)


class ContainerOut(BaseModel):
    id: str
    name: str
    image: str
    status: str
    project_id: str | None
    task_id: str | None
    profile_id: str | None
    pooled: bool
    subpath: str | None
    egress_mirrors: list[str]
    created_at: str | None
    started_at: str | None
    finished_at: str | None
    exit_code: int | None
    oom_killed: bool
    health: dict | None
    limits: dict
    ports: list[dict]
    mounts: list[dict]
    networks: list[str]
    config_version: int | None = None


class ContainerStats(BaseModel):
    id: str
    sampled_at: str | None
    cpu_percent: float
    memory_bytes: int
    memory_limit_bytes: int
    memory_peak_bytes: int
    pids: int | None
    disk_bytes: int | None
    ports: list[dict]


def _actor(request: Request) -> str | None:
    return getattr(request.state, "user_id", None)


def _frame(event: str, data: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(data)}\n\n"


@router.get(BASE, response_model=list[ContainerOut], summary="Containers of the project")
def list_containers(project_id: str, db: Session = Depends(get_db)) -> list[dict]:
    return service.plain_manager(db, project_id).list_project(project_id)


@router.post(BASE, response_model=ContainerOut, status_code=201,
             summary="Create a container with the project's effective profile limits")
def create_container(project_id: str, body: ContainerIn, request: Request, db: Session = Depends(get_db)) -> dict:
    spec = CreateRequest(task_id=body.task_id, worktree=body.worktree, command=body.command,
                         ports=[p.model_dump() for p in body.ports], volumes=[v.model_dump() for v in body.volumes],
                         networks=body.networks)
    return service.create(db, project_id, spec, _actor(request))


@router.get(BASE + "/{container_id}", response_model=ContainerOut,
            summary="Inspect a container, including its effective limits")
def inspect_container(project_id: str, container_id: str, db: Session = Depends(get_db)) -> dict:
    return service.plain_manager(db, project_id).inspect(project_id, container_id)


@router.post(BASE + "/{container_id}/{action}", response_model=ContainerOut,
             summary="Start, stop, restart, pause, unpause or rebuild a container")
def operate_container(project_id: str, container_id: str, action: str, request: Request,
                      db: Session = Depends(get_db)) -> dict:
    if action not in ACTIONS:
        raise ValidationFailed(f"action must be one of {', '.join(ACTIONS)}", field="action")
    return service.operate(db, project_id, container_id, action, _actor(request))


@router.delete(BASE + "/{container_id}", status_code=204, summary="Destroy a container")
def destroy_container(project_id: str, container_id: str, request: Request, db: Session = Depends(get_db)) -> Response:
    service.destroy(db, project_id, container_id, _actor(request))
    return Response(status_code=204)


@router.get(BASE + "/{container_id}/logs", summary="Tail of the container log")
def container_logs(project_id: str, container_id: str, tail: int = Query(default=200, ge=1, le=5000),
                   db: Session = Depends(get_db)) -> dict:
    return {"logs": service.plain_manager(db, project_id).logs(project_id, container_id, tail)}


@router.get(BASE + "/{container_id}/stats", response_model=ContainerStats, summary="One stats sample")
def container_stats(project_id: str, container_id: str, db: Session = Depends(get_db)) -> dict:
    return service.plain_manager(db, project_id).stats(project_id, container_id)


@router.get(
    BASE + "/{container_id}/logs/stream",
    summary="Follow the container log as Server-Sent Events",
    responses={200: {"description": "SSE container log stream", "content": {"text/event-stream": {}}}},
)
def stream_logs(project_id: str, container_id: str, tail: int = Query(default=50, ge=0, le=5000),
                db: Session = Depends(get_db)) -> StreamingResponse:
    manager = service.plain_manager(db, project_id)
    manager.inspect(project_id, container_id)

    def frames() -> Iterator[str]:
        yield ": connected\n\n"
        for chunk in manager.log_stream(project_id, container_id, tail):
            yield _frame("log", {"container_id": container_id, "text": chunk})

    return StreamingResponse(frames(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@router.get(
    BASE + "/{container_id}/stats/stream",
    summary="CPU, memory, pids, disk and ports as Server-Sent Events, refreshed at most 5 seconds apart",
    responses={200: {"description": "SSE container stats stream", "content": {"text/event-stream": {}}}},
)
def stream_stats(project_id: str, container_id: str, db: Session = Depends(get_db)) -> StreamingResponse:
    manager = service.plain_manager(db, project_id)
    manager.inspect(project_id, container_id)

    def frames() -> Iterator[str]:
        yield ": connected\n\n"
        while True:
            started = time.monotonic()
            yield _frame("stats", manager.stats(project_id, container_id))
            time.sleep(max(0.0, STATS_INTERVAL_SECONDS - (time.monotonic() - started)))

    return StreamingResponse(frames(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})
