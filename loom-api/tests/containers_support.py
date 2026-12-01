"""Shared bed for the container tests that talk to a real Docker engine through the socket proxy.

Everything a test creates carries a project id unique to that test run. Cleanup removes only containers
carrying that project label, the test's own network and its own directories under the workspaces volume.
It never lists or touches any other container.
"""
import shutil
import uuid
from pathlib import Path

import pytest

from config import settings
from containers import labels as lb
from containers.engine import EngineUnavailable, connect
from containers.ledger import MemoryLedger
from containers.manager import ContainerManager

IMAGE = "busybox:1.37.0"
SLEEP = ["sleep", "120"]
PROFILE = {"id": "prf_test", "image": IMAGE, "cpu_limit": 0.5, "memory_limit_mb": 64, "disk_limit_mb": 32,
           "egress_policy": {"mirrors": []}, "env": {}}


class Bed:
    """One project with two task worktrees and a private internal sandbox network."""

    def __init__(self, client) -> None:
        tag = uuid.uuid4().hex[:8]
        self.client = client
        self.project = f"lt{tag}"
        self.network = f"loomtest-sbx-{tag}"
        self.root = Path(settings.workspaces_root)
        self.dirs = {name: self.root / self.project / "tasks" / name for name in ("t1", "t2")}
        for path in self.dirs.values():
            path.mkdir(parents=True)
            path.chmod(0o777)
        (self.dirs["t1"] / "mine.txt").write_text("worktree one", encoding="utf-8")
        (self.dirs["t2"] / "secret.txt").write_text("worktree two", encoding="utf-8")
        self.ledger = MemoryLedger()
        self.manager = ContainerManager(client, workspaces_root=self.root, volume=settings.workspaces_volume,
                                        sandbox_network=self.network, ledger=self.ledger)
        self.extra_ids: list[str] = []

    def request(self, task: str = "t1", **kwargs):
        from containers.spec import CreateRequest
        return CreateRequest(task_id=task, worktree=f"tasks/{task}", **{"command": SLEEP, **kwargs})

    def labelled(self, task: str, **kwargs):
        """A container made directly with the SDK that carries this bed's Loom labels (for watch tests)."""
        container = self.client.containers.run(IMAGE, detach=True, labels=lb.loom_labels(self.project, task),
                                               name=f"{lb.NAME_PREFIX}{self.project}-{task}-{uuid.uuid4().hex[:5]}",
                                               **kwargs)
        return container

    def cleanup(self) -> None:
        found = self.client.containers.list(all=True, filters={"label": f"{lb.PROJECT_LABEL}={self.project}"})
        for container in found:
            container.remove(force=True)
        for container_id in self.extra_ids:
            try:
                self.client.containers.get(container_id).remove(force=True)
            except Exception:  # already gone
                pass
        try:
            self.client.networks.get(self.network).remove()
        except Exception:  # never created
            pass
        for net in self.client.networks.list(filters={"label": f"{lb.PROJECT_LABEL}={self.project}"}):
            try:
                net.remove()
            except Exception:
                pass
        shutil.rmtree(self.root / self.project, ignore_errors=True)


def make_bed():
    try:
        client = connect()
        client.images.get(IMAGE)
    except EngineUnavailable as exc:
        pytest.skip(f"docker engine not reachable through the proxy: {exc.message}")
    except Exception as exc:
        pytest.skip(f"test image {IMAGE} is not available: {type(exc).__name__}")
    if not Path(settings.workspaces_root).is_dir():
        pytest.skip("the workspaces volume is not mounted")
    return Bed(client)


def exec_in(container, command: list[str]) -> tuple[int, str]:
    result = container.exec_run(command)
    return result.exit_code, result.output.decode("utf-8", errors="replace")
