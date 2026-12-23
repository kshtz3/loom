"""Unit tests for credential-scoped execution cell wiring in manager.py and sandbox_dispatch.py."""
from __future__ import annotations

import tempfile
from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from containers import egress, labels as lb, spec
from containers.manager import ContainerManager
from lib.exceptions import ConflictError, ValidationFailed
from orchestrator import sandbox_dispatch

PROFILE: dict[str, Any] = {
    "id": "prf_cell",
    "image": "loom-agent:local",
    "cpu_limit": 1.0,
    "memory_limit_mb": 256,
    "disk_limit_mb": 64,
    "egress_policy": {"mirrors": []},
    "env": {},
}


class _NotFound(Exception):
    """Mimics docker.errors.NotFound by class name for engine_call."""


_NotFound.__name__ = "NotFound"


class _FakeNetwork:
    def __init__(self, name: str, *, internal: bool = True, labels: dict[str, str] | None = None) -> None:
        self.name = name
        self.attrs: dict[str, Any] = {"Name": name, "Internal": internal, "Labels": dict(labels or {})}
        self.connected: list[str] = []

    def connect(self, container: _FakeContainer) -> None:
        self.connected.append(container.id)
        container._networks.append(self.name)


class _FakeContainer:
    def __init__(self, cid: str, kwargs: dict[str, Any]) -> None:
        self.id = cid
        self.labels = dict(kwargs.get("labels") or {})
        self._kwargs = dict(kwargs)
        self._networks = [kwargs["network"]]
        self.attrs: dict[str, Any] = {}
        self.reload()

    def reload(self) -> None:
        self.attrs = {
            "Id": self.id,
            "Name": f"/{self._kwargs['name']}",
            "Config": {"Image": self._kwargs["image"], "Labels": self.labels},
            "State": {"Status": "created", "ExitCode": 0, "OOMKilled": False},
            "HostConfig": {
                "NanoCpus": self._kwargs["nano_cpus"],
                "Memory": 256 * 1024 * 1024,
                "PidsLimit": self._kwargs["pids_limit"],
                "ReadonlyRootfs": self._kwargs["read_only"],
                "Runtime": self._kwargs.get("runtime"),
            },
            "Mounts": [],
            "NetworkSettings": {"Networks": {net: {} for net in self._networks}, "Ports": {}},
        }

    def remove(self, force: bool = True) -> None:
        return None


class _FakeNetworks:
    def __init__(self) -> None:
        self.by_name: dict[str, _FakeNetwork] = {}
        self.created_calls: list[dict[str, Any]] = []

    def get(self, name: str) -> _FakeNetwork:
        if name not in self.by_name:
            raise _NotFound(name)
        return self.by_name[name]

    def create(self, name: str, *, driver: str = "bridge", internal: bool = False,
               labels: dict[str, str] | None = None) -> _FakeNetwork:
        self.created_calls.append({"name": name, "driver": driver, "internal": internal, "labels": dict(labels or {})})
        net = _FakeNetwork(name, internal=internal, labels=labels)
        self.by_name[name] = net
        return net


class _FakeVolumes:
    def get(self, name: str) -> Any:
        raise _NotFound(name)


class _FakeContainers:
    def __init__(self) -> None:
        self.created_kwargs: list[dict[str, Any]] = []
        self.by_id: dict[str, _FakeContainer] = {}

    def create(self, **kwargs: Any) -> _FakeContainer:
        self.created_kwargs.append(dict(kwargs))
        cid = f"cid-{len(self.created_kwargs)}"
        container = _FakeContainer(cid, kwargs)
        self.by_id[cid] = container
        return container

    def get(self, cid: str) -> _FakeContainer:
        if cid not in self.by_id:
            raise _NotFound(cid)
        return self.by_id[cid]


class _FakeApi:
    def containers(self, all: bool = True) -> list[dict]:
        return []


class FakeDockerClient:
    """In-memory Docker engine stand-in recording network and container calls."""

    def __init__(self) -> None:
        self.networks = _FakeNetworks()
        self.volumes = _FakeVolumes()
        self.containers = _FakeContainers()
        self.api = _FakeApi()


@pytest.fixture
def ws_root() -> Iterator[Path]:
    with tempfile.TemporaryDirectory() as raw:
        yield Path(raw)


def _make_manager(root: Path, project_id: str = "proj-cell") -> tuple[ContainerManager, FakeDockerClient]:
    (root / project_id / "worktrees" / "t1").mkdir(parents=True, exist_ok=True)
    client = FakeDockerClient()
    manager = ContainerManager(
        client, workspaces_root=root, volume="loom_workspaces", sandbox_network="loom_sandbox"
    )
    return manager, client


def test_manager_creates_and_attaches_per_key_internal_bridge(ws_root: Path) -> None:
    manager, client = _make_manager(ws_root)
    req_a = spec.CreateRequest(task_id="t1", worktree="worktrees/t1", credential_key_id="key-alpha")
    req_b = spec.CreateRequest(task_id="t1", worktree="worktrees/t1", credential_key_id="key-beta")

    view_a = manager.create("proj-cell", PROFILE, req_a)
    view_b = manager.create("proj-cell", PROFILE, req_b)

    expected_a = egress.cell_network_name("proj-cell", "key-alpha")
    expected_b = egress.cell_network_name("proj-cell", "key-beta")
    assert expected_a != expected_b
    assert view_a["networks"] == [expected_a]
    assert view_b["networks"] == [expected_b]
    assert "loom_sandbox" not in client.networks.by_name

    created = {call["name"]: call for call in client.networks.created_calls}
    assert created[expected_a]["driver"] == "bridge"
    assert created[expected_a]["internal"] is True
    assert created[expected_a]["labels"] == {lb.MANAGED_LABEL: "true", lb.PROJECT_LABEL: "proj-cell"}
    assert created[expected_b]["internal"] is True
    assert client.containers.created_kwargs[0]["network"] == expected_a
    assert client.containers.created_kwargs[1]["network"] == expected_b


def test_manager_uses_project_default_cell_network_and_rejects_non_internal(ws_root: Path) -> None:
    manager, client = _make_manager(ws_root)
    req = spec.CreateRequest(task_id="t1", worktree="worktrees/t1")
    view = manager.create("proj-cell", PROFILE, req)
    default_cell = egress.cell_network_name("proj-cell")
    assert view["networks"] == [default_cell]
    assert client.networks.by_name[default_cell].attrs["Internal"] is True

    # An existing non-internal bridge with the same name must be refused before container creation.
    client.networks.by_name["loom-proj-cell-cell-bad"] = _FakeNetwork(
        "loom-proj-cell-cell-bad", internal=False, labels={lb.PROJECT_LABEL: "proj-cell"}
    )
    bad_req = spec.CreateRequest(task_id="t1", worktree="worktrees/t1", networks=["loom-proj-cell-cell-bad"])
    with pytest.raises(ConflictError, match="not internal"):
        manager.create("proj-cell", PROFILE, bad_req)


def test_manager_joins_explicit_multi_cell_networks(ws_root: Path) -> None:
    manager, client = _make_manager(ws_root)
    req = spec.CreateRequest(
        task_id="t1",
        worktree="worktrees/t1",
        networks=["loom-proj-cell-primary", "loom-proj-cell-secondary"],
    )
    view = manager.create("proj-cell", PROFILE, req)
    assert view["networks"] == ["loom-proj-cell-primary", "loom-proj-cell-secondary"]
    assert client.networks.by_name["loom-proj-cell-secondary"].connected == ["cid-1"]


def test_manager_resolves_and_validates_runtime(ws_root: Path) -> None:
    manager, client = _make_manager(ws_root)
    req = spec.CreateRequest(task_id="t1", worktree="worktrees/t1", credential_key_id="key-1")

    manager.create("proj-cell", PROFILE, req)
    assert "runtime" not in client.containers.created_kwargs[0]

    manager.create("proj-cell", {**PROFILE, "runtime": "runsc"}, req)
    assert client.containers.created_kwargs[1]["runtime"] == "runsc"

    manager.create("proj-cell", {**PROFILE, "gvisor": True}, req)
    assert client.containers.created_kwargs[2]["runtime"] == "runsc"

    with pytest.raises(ValidationFailed, match="runtime"):
        manager.create("proj-cell", {**PROFILE, "runtime": "kata"}, req)
    assert len(client.containers.created_kwargs) == 3


def _stub_dispatch_env(
    monkeypatch: pytest.MonkeyPatch, manager: ContainerManager, worktree_dir: Path
) -> tuple[SimpleNamespace, SimpleNamespace, SimpleNamespace]:
    monkeypatch.setattr(manager, "start", lambda pid, cid: {
        "id": cid, "name": "loom-sbx-t1", "image": PROFILE["image"]
    })
    monkeypatch.setattr(sandbox_dispatch.budgets, "check_call", lambda *a, **kw: SimpleNamespace(allowed=True))
    monkeypatch.setattr(sandbox_dispatch.worktrees, "create_worktree", lambda *a, **kw: {"path": str(worktree_dir)})
    monkeypatch.setattr(sandbox_dispatch.container_service, "manager_for", lambda *a, **kw: (manager, {"profile": PROFILE}))
    monkeypatch.setattr(sandbox_dispatch.claims, "hold", lambda *a, **kw: None)
    monkeypatch.setattr(sandbox_dispatch.claims, "begin_attempt", lambda *a, **kw: SimpleNamespace(id="att-1"))
    monkeypatch.setattr(
        sandbox_dispatch.runs, "create", lambda *a, **kw: SimpleNamespace(id="run-1", cwd="", status="queued")
    )
    monkeypatch.setattr(sandbox_dispatch.settings_store, "get", lambda *a, **kw: 60)
    monkeypatch.setattr(sandbox_dispatch.session_token, "issue", lambda **kw: "tok-test-123")
    monkeypatch.setattr(sandbox_dispatch.tasks, "set_status", lambda *a, **kw: None)
    monkeypatch.setattr(sandbox_dispatch.agents, "touch", lambda *a, **kw: None)
    monkeypatch.setattr(sandbox_dispatch.events, "record", lambda *a, **kw: None)
    project = SimpleNamespace(id="proj-disp", name="Proj Disp", root_path="/projects/proj-disp", quality_rules=[])
    task = SimpleNamespace(
        id="t1", project_id="proj-disp", mission_id=None, title="Wire cells",
        touches=["src/app.py"], component="loom-api", description="Wire cell", acceptance=[], review_notes="",
    )
    agent = SimpleNamespace(id="ag-1", display_name="Sandboxer", credential_pool_id="pool-1")
    return project, task, agent


def test_sandbox_dispatch_passes_credential_key_id_into_create_request(
    ws_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    manager, client = _make_manager(ws_root, project_id="proj-disp")
    worktree_dir = ws_root / "proj-disp" / "worktrees" / "t1"
    recorded_requests: list[spec.CreateRequest] = []
    orig_create = manager.create

    def capture_create(project_id: str, profile: dict, request: spec.CreateRequest, pooled: bool = False) -> dict:
        recorded_requests.append(request)
        return orig_create(project_id, profile, request, pooled=pooled)

    monkeypatch.setattr(manager, "create", capture_create)
    project, task, agent = _stub_dispatch_env(monkeypatch, manager, worktree_dir)
    monkeypatch.setattr(
        sandbox_dispatch.credential_resolve,
        "ensure_agent_pool_headroom",
        lambda *a, **kw: {"pool_id": "pool-1", "credential": {"id": "cred-abc-99", "provider": "openai"}},
    )

    assert sandbox_dispatch.start(None, project, task, agent) is True
    assert len(recorded_requests) == 1
    assert recorded_requests[0].credential_key_id == "cred-abc-99"
    expected_net = egress.cell_network_name("proj-disp", "cred-abc-99")
    assert client.containers.created_kwargs[0]["network"] == expected_net
    assert client.networks.by_name[expected_net].attrs["Internal"] is True


def test_sandbox_dispatch_respects_missing_headroom_and_unbound_agent(
    ws_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    manager, client = _make_manager(ws_root, project_id="proj-disp")
    worktree_dir = ws_root / "proj-disp" / "worktrees" / "t1"
    project, task, agent = _stub_dispatch_env(monkeypatch, manager, worktree_dir)

    monkeypatch.setattr(sandbox_dispatch.credential_resolve, "ensure_agent_pool_headroom", lambda *a, **kw: None)
    assert sandbox_dispatch.start(None, project, task, agent) is False
    assert client.containers.created_kwargs == []

    monkeypatch.setattr(
        sandbox_dispatch.credential_resolve,
        "ensure_agent_pool_headroom",
        lambda *a, **kw: {"pool_id": None, "credential": None},
    )
    assert sandbox_dispatch.start(None, project, task, agent) is True
    default_net = egress.cell_network_name("proj-disp")
    assert client.containers.created_kwargs[0]["network"] == default_net


def test_sandbox_dispatch_enforces_valkey_cell_ledger_quota(
    ws_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from containers.cell_quota import CellLedger

    class _MemRedis:
        def __init__(self) -> None:
            self.counts: dict[str, int] = {}

        def register_script(self, _lua: str):
            def _run(keys: list[str], args: list[int]) -> list[object]:
                tokens, cost_micro, rpm_cap, tpm_cap, cost_cap = [int(a) for a in args]
                checks = ((keys[0], 1, rpm_cap, "rpm"), (keys[1], tokens, tpm_cap, "tpm"), (keys[2], cost_micro, cost_cap, "cost"))
                for key, add, cap, dim in checks:
                    if cap > 0 and self.counts.get(key, 0) + add > cap:
                        return [0, dim]
                self.counts[keys[0]] = self.counts.get(keys[0], 0) + 1
                self.counts[keys[1]] = self.counts.get(keys[1], 0) + tokens
                self.counts[keys[2]] = self.counts.get(keys[2], 0) + cost_micro
                return [1]
            return _run

        def get(self, key: str) -> int | None:
            return self.counts.get(key)

    manager, _ = _make_manager(ws_root, project_id="proj-disp")
    project, task, agent = _stub_dispatch_env(monkeypatch, manager, ws_root / "proj-disp" / "worktrees" / "t1")
    monkeypatch.setattr(
        sandbox_dispatch.credential_resolve,
        "ensure_agent_pool_headroom",
        lambda *a, **kw: {"pool_id": "pool-1", "credential": {"id": "cred-q1", "provider": "nvidia", "rpm": 1}},
    )
    ledger = CellLedger(_MemRedis(), clock=lambda: 1_700_000_000)
    assert sandbox_dispatch.start(None, project, task, agent, ledger=ledger) is True
    assert sandbox_dispatch.start(None, project, task, agent, ledger=ledger) is False
    assert ledger.usage("proj-disp_cred-q1")["rpm"] == 1
