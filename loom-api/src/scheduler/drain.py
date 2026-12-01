"""Drain a runner node and move its queued tasks onto healthy nodes without losing any of them."""
from collections.abc import Iterable
from dataclasses import dataclass, field
from scheduler.federation import FederationRegistry
@dataclass(frozen=True)
class QueuedTask:
    """A task waiting on a node, with the capabilities it needs from its next node."""
    task_id: str
    required_arch: str | None = None
    requires_gpu: bool = False
    required_tags: frozenset[str] = frozenset()
@dataclass
class DrainResult:
    """Where each queued task went. A stranded task has no eligible node yet and stays queued."""
    moved: dict[str, str] = field(default_factory=dict)
    stranded: list[str] = field(default_factory=list)
def drain_and_migrate(registry: FederationRegistry, node_id: str, queued: Iterable[QueuedTask]) -> DrainResult:
    """Cordon `node_id`, then reserve a slot on the best eligible node for every queued task.
    Every input task appears in exactly one of `moved` and `stranded`. The drained node is never a target
    because draining runs first and only ready nodes are eligible.
    """
    registry.drain_node(node_id)
    result = DrainResult()
    for task in queued:
        target = registry.select_node(task.required_arch, task.requires_gpu, task.required_tags)
        if target is None:
            result.stranded.append(task.task_id)
            continue
        target.active_sandboxes += 1
        result.moved[task.task_id] = target.node_id
    return result
