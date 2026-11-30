"""Per-project warm container pool (BR-CTR-001.6).

A pooled container is labelled `loom.pool=true` and `loom.task=pool`. It is reused only inside the
project that owns it, only for the same profile and the same worktree mount, and its worktree is reset
before it is handed out again. A Valkey mark records which pooled containers are busy.
"""
from collections.abc import Callable
from pathlib import Path

from containers import labels as lb
from containers import ledger as marks
from containers.manager import ContainerManager
from containers.spec import CreateRequest
from lib.exceptions import ConflictError, ValidationFailed

WorktreeReset = Callable[[Path], None]


class WarmPool:
    """Reuse of idle containers within one project."""

    def __init__(self, manager: ContainerManager) -> None:
        self.manager = manager

    def _matching(self, project_id: str, profile_id: str | None, subpath: str) -> list[dict]:
        return [view for view in self.manager.list_project(project_id)
                if view["pooled"] and view["profile_id"] == profile_id and view.get("subpath") == subpath]

    def acquire(self, project_id: str, profile: dict, request: CreateRequest, reset: WorktreeReset) -> dict:
        """Hand out an idle container after resetting its worktree, or create and start a new pooled one."""
        subpath = self.manager.worktree_subpath(project_id, request.worktree)
        pooled_request = CreateRequest(task_id=lb.POOL_TASK, worktree=request.worktree, ports=request.ports,
                                       volumes=request.volumes, networks=request.networks, command=request.command)
        matching = self._matching(project_id, profile.get("id"), subpath)
        for view in matching:
            if self.manager.ledger.set_nx(marks.busy_key(view["id"]), marks.BUSY_TTL):
                reset(self.manager.root / subpath)
                return self.manager.start(project_id, view["id"]) if view["status"] != "running" else view
        if matching:
            raise ConflictError("the pooled container for this worktree is in use", field="worktree")
        created = self.manager.create(project_id, profile, pooled_request, pooled=True)
        self.manager.ledger.set(marks.busy_key(created["id"]), marks.BUSY_TTL)
        return self.manager.start(project_id, created["id"])

    def release(self, project_id: str, container_id: str) -> None:
        """Return a container to the pool. It stays running and warm."""
        view = self.manager.inspect(project_id, container_id)
        if not view["pooled"]:
            raise ValidationFailed("container is not pooled", field="container_id")
        self.manager.ledger.delete(marks.busy_key(view["id"]))
