"""Property 4: Overlapping file scope never produces a scheduling cycle (task 5.9).

`scope_graph.build` serializes overlapping siblings with a fixed (rank, id) edge order
and rejects cyclic declared dependencies, so the resulting graph is always acyclic.
Pure function: no database.
"""
from __future__ import annotations

import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "loom-api" / "src"))
from services.scope_graph import ScopeGraphError, build, conflict_messages  # noqa: E402
from services.scope_graph import TaskScope  # noqa: E402


def _is_acyclic(deps: dict[str, list[str]]) -> bool:
    color: dict[str, int] = {}  # 0=visiting, 1=done

    def visit(node: str) -> bool:
        state = color.get(node)
        if state == 0:
            return False
        if state == 1:
            return True
        color[node] = 0
        ok = all(visit(d) for d in deps.get(node, ()))
        color[node] = 1
        return ok

    return all(visit(n) for n in deps)


def _random_tasks(rng: random.Random, n: int) -> list[TaskScope]:
    tasks: list[TaskScope] = []
    pool = ["src/a.py", "src/b.py", "src/c.py", "lib/x.py", "lib/y.py", "config.toml"]
    for i in range(n):
        pid = rng.choice([None] + [f"t{j}" for j in range(i)]) if i else None
        touches = tuple(rng.sample(pool, k=rng.randint(0, min(3, len(pool)))))
        prior = [f"t{j}" for j in range(i)]
        deps = tuple(rng.sample(prior, k=rng.randint(0, min(2, len(prior))))) if prior else ()
        tasks.append(
            TaskScope(
                id=f"t{i}",
                parent_id=pid,
                touches=touches,
                component="loom-api",
                rank=i,
                depends_on=deps,
            )
        )
    return tasks


def test_built_graph_is_always_acyclic() -> None:
    rng = random.Random(20260601)
    for trial in range(200):
        tasks = _random_tasks(rng, rng.randint(1, 12))
        graph = build(tasks)
        assert _is_acyclic(graph.dependencies), conflict_messages(graph)


def test_overlapping_siblings_are_serialized_not_cyclic() -> None:
    tasks = [
        TaskScope(id="a", touches=("src/shared.py",), rank=0),
        TaskScope(id="b", parent_id=None, touches=("src/shared.py",), rank=1),
        TaskScope(id="c", touches=("src/shared.py",), rank=2),
    ]
    graph = build(tasks)
    assert _is_acyclic(graph.dependencies)
    # At least one conflict recorded because all three touch src/shared.py.
    assert graph.conflicts, "expected sibling overlap conflicts"
