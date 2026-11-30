"""Database-aware entry points for the container routes and the scheduler job.

The manager itself never reads the database. This module reads the project's `effective_settings`
(profile limits, egress and optional remote Docker host) at the moment a container is created, so a
profile edit reaches only containers created afterward, and records audit rows and events.
"""
from collections.abc import Callable
from typing import Any

from sqlalchemy.orm import Session

from config import settings
from containers import ledger as marks
from containers import watch
from containers.engine import connect
from containers.manager import ContainerManager
from containers.spec import CreateRequest
from lib.exceptions import LoomError, NotFoundError, ValidationFailed
from models.project import Project
from profiles.workspace_config import effective_settings
from services import audit, events


def _default_factory(docker_host: str | None = None) -> ContainerManager:
    return ContainerManager(connect(docker_host), workspaces_root=settings.workspaces_root,
                            volume=settings.workspaces_volume, sandbox_network=settings.sandbox_network,
                            ledger=marks.default_ledger(),
                            egress_proxy=(settings.egress_proxy_host, settings.egress_proxy_port,
                                          settings.egress_secret or settings.runner_token))


# Tests replace this with a factory bound to their own engine objects.
manager_factory: Callable[[str | None], ContainerManager] = _default_factory


def _require_project(db: Session, project_id: str) -> None:
    if db.get(Project, project_id) is None:
        raise NotFoundError(f"project {project_id} not found")


def manager_for(db: Session, project_id: str) -> tuple[ContainerManager, dict[str, Any]]:
    """The manager for the project's Docker host and the effective settings used for new containers."""
    _require_project(db, project_id)
    effective = effective_settings(db, project_id)
    if effective["profile"] is None:
        raise ValidationFailed("no execution profile is available for this project", field="profile")
    return manager_factory(effective["docker_host"]), effective


def plain_manager(db: Session, project_id: str) -> ContainerManager:
    return manager_for(db, project_id)[0]


def _note(db: Session, actor: str | None, project_id: str, action: str, view: dict, summary: str) -> None:
    audit.record(f"container.{action}", actor_user_id=actor, project_id=project_id,
                 target=f"container:{view.get('id', '')[:12]} {view.get('name', '')}")
    events.record(db, f"container.{action}", summary, actor=actor or "system", project_id=project_id,
                  data={"container_id": view.get("id"), "task_id": view.get("task_id")})
    db.commit()


def create(db: Session, project_id: str, request: CreateRequest, actor: str | None) -> dict:
    manager, effective = manager_for(db, project_id)
    view = manager.create(project_id, effective["profile"], request)
    view["config_version"] = effective["config_version"]
    _note(db, actor, project_id, "created", view, f"created container {view['name']}")
    return view


def operate(db: Session, project_id: str, container_id: str, action: str, actor: str | None) -> dict:
    """Run start, stop, restart, pause, unpause or rebuild and record the change."""
    manager, effective = manager_for(db, project_id)
    if action == "rebuild":
        view = manager.rebuild(project_id, container_id, effective["profile"])
    elif action in ("start", "stop", "restart", "pause", "unpause"):
        view = getattr(manager, action)(project_id, container_id)
    else:
        raise ValidationFailed(f"unknown container action {action}", field="action")
    _note(db, actor, project_id, action, view, f"{action} container {view['name']}")
    return view


def destroy(db: Session, project_id: str, container_id: str, actor: str | None) -> None:
    manager = plain_manager(db, project_id)
    view = manager.inspect(project_id, container_id)
    manager.destroy(project_id, container_id)
    _note(db, actor, project_id, "destroyed", view, f"destroyed container {view['name']}")


def run_watch(db: Session) -> str:
    """Scheduler entry. A missing engine is reported, not raised, so the scheduler keeps running."""
    try:
        manager = manager_factory(None)
        return watch.sweep(db, manager).summary()
    except LoomError as exc:  # engine down, SDK missing or proxy refusing
        return f"docker unavailable: {exc.code}"
