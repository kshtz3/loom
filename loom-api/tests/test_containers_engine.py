"""Container manager against a real Docker engine (busybox:1.37.0, through the socket proxy).

Skipped when the proxy or the image is unavailable. Each test works only on containers it created.

**Validates: Requirements 6.1, 6.2, 6.6, 6.7, 7.1**
"""
import uuid
from pathlib import Path

import pytest

from containers import egress, labels as lb
from containers.pool import WarmPool
from lib.exceptions import ConflictError, ScopeViolation, ValidationFailed
from tests.containers_support import IMAGE, PROFILE, SLEEP, exec_in, make_bed


@pytest.fixture
def bed():
    bed = make_bed()
    yield bed
    bed.cleanup()


def _free_port() -> int:
    import socket
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def test_lifecycle_shows_effective_limits_and_mounts_only_the_worktree(bed):
    manager, project = bed.manager, bed.project
    view = manager.create(project, PROFILE, bed.request())
    assert view["status"] == "created" and view["project_id"] == project and view["task_id"] == "t1"
    assert view["limits"] == {"cpu": 0.5, "memory_mb": 64, "pids": 256, "disk_mb": 32, "read_only_root": True}
    expected_net = egress.cell_network_name(project)
    assert view["networks"] == [expected_net]
    assert [m["target"] for m in view["mounts"]] == ["/work"]
    assert manager.client.networks.get(expected_net).attrs["Internal"] is True

    started = manager.start(project, view["id"])
    assert started["status"] == "running"
    container = manager.get(project, view["id"])
    assert exec_in(container, ["id", "-u"])[1].strip() == "10001"
    assert exec_in(container, ["cat", "/work/mine.txt"]) == (0, "worktree one")
    assert exec_in(container, ["ls", "/work"])[1].split() == ["mine.txt"]
    assert exec_in(container, ["touch", "/work/created.txt"])[0] == 0
    assert (bed.dirs["t1"] / "created.txt").exists() and not (bed.dirs["t2"] / "created.txt").exists()
    assert exec_in(container, ["touch", "/etc/blocked"])[0] != 0
    assert exec_in(container, ["ls", "/var/run/docker.sock"])[0] != 0
    assert exec_in(container, ["cat", "/work/secret.txt"])[0] != 0

    assert manager.pause(project, view["id"])["status"] == "paused"
    assert manager.unpause(project, view["id"])["status"] == "running"
    assert manager.restart(project, view["id"])["status"] == "running"
    assert [v["id"] for v in manager.list_project(project)] == [view["id"]]
    assert manager.stop(project, view["id"])["status"] == "exited"
    assert "Error" not in manager.logs(project, view["id"], 10)
    manager.destroy(project, view["id"])
    assert manager.list_project(project) == []


def test_stats_sample_reports_cpu_memory_pids_disk_and_ports(bed):
    view = bed.manager.create(bed.project, PROFILE, bed.request())
    bed.manager.start(bed.project, view["id"])
    sample = bed.manager.stats(bed.project, view["id"])
    assert sample["memory_limit_bytes"] == 64 * 1024 * 1024 and sample["memory_bytes"] > 0
    assert sample["pids"] >= 1 and sample["disk_bytes"] is not None and sample["ports"] == []
    assert sample["cpu_percent"] >= 0


def test_manager_refuses_containers_without_loom_labels_or_of_another_project(bed):
    plain = bed.client.containers.run(IMAGE, SLEEP, detach=True, name=f"loomtest-plain-{uuid.uuid4().hex[:6]}")
    bed.extra_ids.append(plain.id)
    foreign = bed.client.containers.run(IMAGE, SLEEP, detach=True, labels=lb.loom_labels("other-project", "t9"),
                                        name=f"loomtest-foreign-{uuid.uuid4().hex[:6]}")
    bed.extra_ids.append(foreign.id)
    for target in (plain, foreign):
        for call in (bed.manager.stop, bed.manager.restart, bed.manager.pause, bed.manager.start,
                     bed.manager.destroy, bed.manager.inspect, bed.manager.logs, bed.manager.stats):
            with pytest.raises(ScopeViolation):
                call(bed.project, target.id)
        with pytest.raises(ScopeViolation):
            bed.manager.rebuild(bed.project, target.id, PROFILE)
        target.reload()
        assert target.status == "running"
    assert bed.manager.list_project(bed.project) == []


def test_port_conflicts_are_rejected_across_projects(bed):
    port = _free_port()
    first = bed.manager.create(bed.project, PROFILE, bed.request(ports=[{"container_port": 80, "host_port": port}]))
    assert first["ports"][0]["host_port"] == port and first["ports"][0]["host_ip"] == "127.0.0.1"
    with pytest.raises(ConflictError, match=f"project {bed.project}"):
        bed.manager.create(bed.project, PROFILE, bed.request("t2", ports=[{"container_port": 81, "host_port": port}]))
    assert bed.manager.ports_in_use()[port] == f"project {bed.project}"


def test_mount_volume_and_network_requests_outside_policy_are_rejected(bed):
    for worktree in ("../x", f"{bed.root}", "/", "tasks/missing"):
        request = bed.request()
        request.worktree = worktree
        with pytest.raises(ValidationFailed):
            bed.manager.create(bed.project, PROFILE, request)
    with pytest.raises(ValidationFailed):
        bed.manager.create(bed.project, PROFILE, bed.request(volumes=[{"name": "/var/run/docker.sock", "target": "/s"}]))
    with pytest.raises(ValidationFailed):
        bed.manager.create(bed.project, PROFILE, bed.request(networks=["host"]))
    assert bed.manager.list_project(bed.project) == []


def test_rebuild_recreates_from_the_current_profile_with_the_same_worktree(bed):
    old = bed.manager.create(bed.project, PROFILE, bed.request())
    bed.manager.start(bed.project, old["id"])
    smaller = {**PROFILE, "memory_limit_mb": 48, "cpu_limit": 0.25}
    new = bed.manager.rebuild(bed.project, old["id"], smaller)
    assert new["id"] != old["id"] and new["subpath"] == old["subpath"] == f"{bed.project}/tasks/t1"
    assert new["limits"]["memory_mb"] == 48 and new["limits"]["cpu"] == 0.25
    assert [v["id"] for v in bed.manager.list_project(bed.project)] == [new["id"]]
    assert PROFILE["memory_limit_mb"] == 64


def test_warm_pool_reuses_within_the_project_and_resets_the_worktree(bed):
    pool, resets = WarmPool(bed.manager), []
    first = pool.acquire(bed.project, PROFILE, bed.request(), resets.append)
    assert first["pooled"] and first["status"] == "running" and first["task_id"] == lb.POOL_TASK and resets == []
    with pytest.raises(ConflictError):
        pool.acquire(bed.project, PROFILE, bed.request(), resets.append)
    pool.release(bed.project, first["id"])
    again = pool.acquire(bed.project, PROFILE, bed.request(), resets.append)
    assert again["id"] == first["id"] and resets == [Path(bed.root / bed.project / "tasks" / "t1")]
    other_task = pool.acquire(bed.project, PROFILE, bed.request("t2"), resets.append)
    assert other_task["id"] != first["id"]
    with pytest.raises(ValidationFailed):
        plain = bed.manager.create(bed.project, PROFILE, bed.request("t2"))
        pool.release(bed.project, plain["id"])
