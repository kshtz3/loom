"""Multi-node runner federation registry and capability-aware node selection."""
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import datetime, timezone
import logging
from typing import Literal

logger = logging.getLogger(__name__)

NodeStatus = Literal["ready", "draining", "offline"]
VALID_STATUSES: frozenset[str] = frozenset({"ready", "draining", "offline"})


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


@dataclass
class RunnerNode:
    """Metadata and live capacity state for a federated sandbox runner node."""

    node_id: str
    arch: str = "x86_64"
    gpu: bool = False
    tags: set[str] = field(default_factory=set)
    max_sandboxes: int = 10
    active_sandboxes: int = 0
    status: NodeStatus = "ready"
    last_heartbeat: datetime = field(default_factory=_utcnow)

    def __post_init__(self) -> None:
        if not self.node_id:
            raise ValueError("node_id must be non-empty")
        if self.status not in VALID_STATUSES:
            raise ValueError(f"Invalid runner status: {self.status}")
        if self.max_sandboxes < 0:
            raise ValueError("max_sandboxes must be non-negative")
        if self.active_sandboxes < 0:
            raise ValueError("active_sandboxes must be non-negative")
        self.tags = set(self.tags)

    @property
    def load_ratio(self) -> float:
        """Return normalized sandbox utilization in [0.0, 1.0+], or inf when capacity is 0."""
        if self.max_sandboxes <= 0:
            return float("inf")
        return self.active_sandboxes / self.max_sandboxes

    @property
    def has_capacity(self) -> bool:
        """Return True when the node can accept at least one more sandbox."""
        return self.max_sandboxes > 0 and self.active_sandboxes < self.max_sandboxes


class FederationRegistry:
    """In-memory registry of runner nodes with health, drain, and load-balanced selection."""

    def __init__(self, heartbeat_timeout_seconds: float | None = None) -> None:
        self._nodes: dict[str, RunnerNode] = {}
        self._heartbeat_timeout_seconds = heartbeat_timeout_seconds

    def register_node(
        self,
        node: RunnerNode | None = None,
        *,
        node_id: str | None = None,
        arch: str = "x86_64",
        gpu: bool = False,
        tags: Iterable[str] | None = None,
        max_sandboxes: int = 10,
        active_sandboxes: int = 0,
        status: NodeStatus = "ready",
        last_heartbeat: datetime | None = None,
    ) -> RunnerNode:
        """Register or update a runner node in the federation."""
        if node is None:
            if node_id is None:
                raise ValueError("Either node or node_id must be provided")
            node = RunnerNode(
                node_id=node_id,
                arch=arch,
                gpu=gpu,
                tags=set(tags or ()),
                max_sandboxes=max_sandboxes,
                active_sandboxes=active_sandboxes,
                status=status,
                last_heartbeat=last_heartbeat or _utcnow(),
            )
        self._nodes[node.node_id] = node
        logger.info(
            "Registered runner node %s (arch=%s, gpu=%s, status=%s, max=%d)",
            node.node_id,
            node.arch,
            node.gpu,
            node.status,
            node.max_sandboxes,
        )
        return node

    def get_node(self, node_id: str) -> RunnerNode | None:
        """Return the registered node for node_id, or None if absent."""
        return self._nodes.get(node_id)

    def list_nodes(self) -> list[RunnerNode]:
        """Return all registered runner nodes."""
        return list(self._nodes.values())

    def heartbeat(
        self,
        node_id: str,
        active_sandboxes: int | None = None,
        timestamp: datetime | None = None,
    ) -> RunnerNode:
        """Record a node heartbeat, optionally updating active sandbox count."""
        node = self._require_node(node_id)
        if active_sandboxes is not None:
            if active_sandboxes < 0:
                raise ValueError("active_sandboxes must be non-negative")
            node.active_sandboxes = active_sandboxes
        node.last_heartbeat = timestamp or _utcnow()
        if node.status == "offline":
            node.status = "ready"
            logger.info("Runner node %s recovered from offline to ready", node_id)
        return node

    def drain_node(self, node_id: str) -> RunnerNode:
        """Place a node in draining mode so no new sandboxes are scheduled onto it."""
        node = self._require_node(node_id)
        node.status = "draining"
        logger.info("Draining runner node %s", node_id)
        return node

    def uncordon_node(self, node_id: str) -> RunnerNode:
        """Restore a drained or offline node back to ready status."""
        node = self._require_node(node_id)
        node.status = "ready"
        logger.info("Uncordoned runner node %s to ready", node_id)
        return node

    def mark_offline(self, node_id: str) -> RunnerNode:
        """Mark a node as offline."""
        node = self._require_node(node_id)
        node.status = "offline"
        logger.warning("Marked runner node %s offline", node_id)
        return node

    def sweep_stale_nodes(self, now: datetime | None = None) -> list[str]:
        """Mark nodes whose last heartbeat exceeded the timeout as offline."""
        if self._heartbeat_timeout_seconds is None:
            return []
        current = now or _utcnow()
        offlined: list[str] = []
        for node in self._nodes.values():
            if node.status == "offline":
                continue
            elapsed = (current - node.last_heartbeat).total_seconds()
            if elapsed > self._heartbeat_timeout_seconds:
                node.status = "offline"
                offlined.append(node.node_id)
                logger.warning("Runner node %s timed out after %.1fs", node.node_id, elapsed)
        return offlined

    def select_node(
        self,
        required_arch: str | None = None,
        requires_gpu: bool = False,
        required_tags: Iterable[str] | None = None,
    ) -> RunnerNode | None:
        """Select the least-loaded ready node matching all capability constraints."""
        tag_set = set(required_tags) if required_tags is not None else set()
        candidates = [
            node
            for node in self._nodes.values()
            if self._is_eligible(node, required_arch, requires_gpu, tag_set)
        ]
        if not candidates:
            return None
        return min(candidates, key=lambda n: (n.load_ratio, n.active_sandboxes, n.node_id))

    def _require_node(self, node_id: str) -> RunnerNode:
        node = self._nodes.get(node_id)
        if node is None:
            raise KeyError(f"Unknown runner node: {node_id}")
        return node

    @staticmethod
    def _is_eligible(
        node: RunnerNode,
        required_arch: str | None,
        requires_gpu: bool,
        required_tags: set[str],
    ) -> bool:
        if node.status != "ready":
            return False
        if not node.has_capacity:
            return False
        if required_arch is not None and node.arch != required_arch:
            return False
        if requires_gpu and not node.gpu:
            return False
        if required_tags and not required_tags.issubset(node.tags):
            return False
        return True
