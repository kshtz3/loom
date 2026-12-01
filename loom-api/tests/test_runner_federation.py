"""Unit tests for multi-node runner federation and capability-aware scheduling."""
from datetime import datetime, timedelta, timezone

import pytest

from scheduler.drain import QueuedTask, drain_and_migrate
from scheduler.federation import FederationRegistry, RunnerNode
def test_drain_migrates_every_queued_task_to_healthy_nodes() -> None:
    registry = FederationRegistry()
    registry.register_node(node_id="old", max_sandboxes=4)
    registry.register_node(node_id="cpu", max_sandboxes=2)
    registry.register_node(node_id="gpu", gpu=True, max_sandboxes=1)
    queued = [QueuedTask("g1", requires_gpu=True), QueuedTask("c1"), QueuedTask("c2"), QueuedTask("c3")]
    result = drain_and_migrate(registry, "old", queued)
    assert registry.get_node("old").status == "draining"
    assert result.moved == {"g1": "gpu", "c1": "cpu", "c2": "cpu"}
    assert result.stranded == ["c3"]


def test_capability_matching_arch_gpu_and_tags() -> None:
    registry = FederationRegistry()
    registry.register_node(
        RunnerNode(
            node_id="cpu-x86",
            arch="x86_64",
            gpu=False,
            tags={"ssd", "eu-west"},
            max_sandboxes=10,
            active_sandboxes=0,
        )
    )
    registry.register_node(
        RunnerNode(
            node_id="gpu-x86",
            arch="x86_64",
            gpu=True,
            tags={"ssd", "cuda", "us-east"},
            max_sandboxes=10,
            active_sandboxes=2,
        )
    )
    registry.register_node(
        RunnerNode(
            node_id="arm-worker",
            arch="arm64",
            gpu=False,
            tags={"ssd", "low-power"},
            max_sandboxes=8,
            active_sandboxes=1,
        )
    )

    arm_choice = registry.select_node(required_arch="arm64")
    assert arm_choice is not None
    assert arm_choice.node_id == "arm-worker"

    gpu_choice = registry.select_node(requires_gpu=True)
    assert gpu_choice is not None
    assert gpu_choice.node_id == "gpu-x86"

    tag_choice = registry.select_node(required_tags=["ssd", "cuda"])
    assert tag_choice is not None
    assert tag_choice.node_id == "gpu-x86"

    no_match = registry.select_node(required_arch="arm64", requires_gpu=True)
    assert no_match is None

    missing_tag = registry.select_node(required_tags=["nvme", "tpu"])
    assert missing_tag is None


def test_load_balancing_skips_full_and_picks_lowest_load() -> None:
    registry = FederationRegistry()
    registry.register_node(
        RunnerNode(node_id="full-node", max_sandboxes=4, active_sandboxes=4)
    )
    registry.register_node(
        RunnerNode(node_id="busy-node", max_sandboxes=4, active_sandboxes=3)
    )
    registry.register_node(
        RunnerNode(node_id="light-node", max_sandboxes=8, active_sandboxes=2)
    )

    selected = registry.select_node()
    assert selected is not None
    assert selected.node_id == "light-node"

    registry.heartbeat("light-node", active_sandboxes=8)
    selected_after_fill = registry.select_node()
    assert selected_after_fill is not None
    assert selected_after_fill.node_id == "busy-node"

    registry.heartbeat("busy-node", active_sandboxes=4)
    assert registry.select_node() is None


def test_drain_excludes_node_and_uncordon_restores_it() -> None:
    registry = FederationRegistry()
    registry.register_node(
        RunnerNode(node_id="node-a", max_sandboxes=10, active_sandboxes=1)
    )
    registry.register_node(
        RunnerNode(node_id="node-b", max_sandboxes=10, active_sandboxes=5)
    )

    assert registry.select_node().node_id == "node-a"

    drained = registry.drain_node("node-a")
    assert drained.status == "draining"
    assert registry.select_node().node_id == "node-b"

    # Heartbeat while draining must keep draining status.
    registry.heartbeat("node-a", active_sandboxes=0)
    assert registry.get_node("node-a").status == "draining"
    assert registry.select_node().node_id == "node-b"

    restored = registry.uncordon_node("node-a")
    assert restored.status == "ready"
    assert registry.select_node().node_id == "node-a"


def test_offline_exclusion_and_heartbeat_recovery() -> None:
    now = datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc)
    registry = FederationRegistry(heartbeat_timeout_seconds=30.0)
    registry.register_node(
        RunnerNode(
            node_id="stale-node",
            max_sandboxes=10,
            active_sandboxes=0,
            last_heartbeat=now - timedelta(seconds=60),
        )
    )
    registry.register_node(
        RunnerNode(
            node_id="fresh-node",
            max_sandboxes=10,
            active_sandboxes=4,
            last_heartbeat=now - timedelta(seconds=5),
        )
    )

    offlined = registry.sweep_stale_nodes(now=now)
    assert offlined == ["stale-node"]
    assert registry.get_node("stale-node").status == "offline"
    assert registry.select_node().node_id == "fresh-node"

    # Fresh heartbeat brings an offline node back to ready.
    registry.heartbeat("stale-node", active_sandboxes=0, timestamp=now)
    assert registry.get_node("stale-node").status == "ready"
    assert registry.select_node().node_id == "stale-node"


def test_unknown_node_operations_raise_key_error() -> None:
    registry = FederationRegistry()
    with pytest.raises(KeyError):
        registry.heartbeat("missing")
    with pytest.raises(KeyError):
        registry.drain_node("missing")
    with pytest.raises(KeyError):
        registry.uncordon_node("missing")
