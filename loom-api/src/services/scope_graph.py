"""File-scope dependency graph: parent inheritance and serialized sibling overlap (D-05).

Pure logic. Subtasks inherit the parent scope when they declare none, and a
parent never waits on its own subtasks because of scope. Siblings whose scopes
overlap are serialized with a dependency edge. The edge runs from the earlier
task to the later one in a fixed (rank, id) order, so scope edges alone can
never form a cycle. If declared dependencies already order a pair (either
way), no edge is added; the outcome is deterministic and recorded.
Cyclic declared dependencies or parent chains are rejected.
"""
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field

from services import scope


class ScopeGraphError(ValueError):
    """The task tree or declared dependencies are structurally invalid."""


@dataclass(frozen=True)
class TaskScope:
    id: str
    parent_id: str | None = None
    touches: tuple[str, ...] = ()
    component: str = ""
    rank: int = 0
    depends_on: tuple[str, ...] = ()


@dataclass(frozen=True)
class Conflict:
    """Agent-visible record of one sibling overlap and how it was resolved."""
    first: str
    second: str
    paths: tuple[str, ...]
    resolution: str
    reversed: bool = False

    def as_dict(self) -> dict:
        return {"kind": "scope_conflict", "first": self.first, "second": self.second,
                "paths": list(self.paths), "resolution": self.resolution, "reversed": self.reversed}

    def message(self) -> str:
        where = ", ".join(p or "<whole repository>" for p in self.paths)
        verb = "now waits for" if self.resolution == "serialized" else "already waits for"
        note = " (existing order kept to avoid a dependency cycle)" if self.reversed else ""
        return f"File scope conflict on {where}: task {self.second} {verb} task {self.first}{note}."


@dataclass
class ScopeGraph:
    scopes: dict[str, list[str]] = field(default_factory=dict)
    dependencies: dict[str, list[str]] = field(default_factory=dict)
    conflicts: list[Conflict] = field(default_factory=list)


def _index(tasks: Iterable[TaskScope]) -> dict[str, TaskScope]:
    by_id: dict[str, TaskScope] = {}
    for task in tasks:
        if task.id in by_id:
            raise ScopeGraphError(f"duplicate task id {task.id}")
        by_id[task.id] = task
    return by_id


def _check_parents(by_id: Mapping[str, TaskScope]) -> None:
    for task in by_id.values():
        seen = {task.id}
        cursor = task.parent_id
        while cursor is not None:
            if cursor not in by_id:
                raise ScopeGraphError(f"task {task.id} has unknown ancestor {cursor}")
            if cursor in seen:
                raise ScopeGraphError(f"parent cycle through task {cursor}")
            seen.add(cursor)
            cursor = by_id[cursor].parent_id


def _inherited(task: TaskScope, by_id: Mapping[str, TaskScope], memo: dict[str, list[str]]) -> list[str]:
    if task.id in memo:
        return memo[task.id]
    declared = [scope.normalize(t) for t in task.touches if scope.normalize(t)]
    if declared:
        result = sorted(set(declared))
    elif task.parent_id is not None:
        result = _inherited(by_id[task.parent_id], by_id, memo)
    else:
        result = sorted(set(scope.effective_touches([], task.component)))
    memo[task.id] = result
    return result


def _reaches(deps: Mapping[str, set[str]], start: str, target: str) -> bool:
    stack, seen = [start], set()
    while stack:
        node = stack.pop()
        if node == target:
            return True
        if node not in seen:
            seen.add(node)
            stack.extend(deps.get(node, ()))
    return False


def _declared_dependencies(by_id: Mapping[str, TaskScope]) -> dict[str, set[str]]:
    deps: dict[str, set[str]] = {}
    for task in by_id.values():
        for target in task.depends_on:
            if target not in by_id:
                raise ScopeGraphError(f"task {task.id} depends on unknown task {target}")
        deps[task.id] = set(task.depends_on)
    for task_id in sorted(deps):
        if any(_reaches(deps, d, task_id) for d in deps[task_id]):
            raise ScopeGraphError(f"dependency cycle through task {task_id}")
    return deps


def _serialize(deps: dict[str, set[str]], early: str, late: str, paths: list[str]) -> Conflict:
    """Make `late` wait for `early`, unless an existing path already orders them.

    When `early` already waits for `late` (directly or transitively), adding the
    edge would close a cycle, so the existing order stands and is recorded.
    """
    if _reaches(deps, late, early):
        return Conflict(early, late, tuple(paths), "already_ordered")
    if _reaches(deps, early, late):
        return Conflict(late, early, tuple(paths), "already_ordered", reversed=True)
    deps[late].add(early)
    return Conflict(early, late, tuple(paths), "serialized")


def _sibling_groups(by_id: Mapping[str, TaskScope]) -> list[list[TaskScope]]:
    groups: dict[str | None, list[TaskScope]] = {}
    for task in by_id.values():
        groups.setdefault(task.parent_id, []).append(task)
    ordered = []
    for key in sorted(groups, key=lambda k: (k is not None, k or "")):
        ordered.append(sorted(groups[key], key=lambda t: (t.rank, t.id)))
    return ordered


def build(tasks: Iterable[TaskScope]) -> ScopeGraph:
    """Construct the acyclic dependency graph, or raise ScopeGraphError."""
    by_id = _index(tasks)
    _check_parents(by_id)
    memo: dict[str, list[str]] = {}
    scopes = {tid: _inherited(t, by_id, memo) for tid, t in by_id.items()}
    deps = _declared_dependencies(by_id)
    conflicts: list[Conflict] = []
    for group in _sibling_groups(by_id):
        for i, early in enumerate(group):
            for late in group[i + 1:]:
                paths = scope.overlap(scopes[early.id], scopes[late.id])
                if paths:
                    conflicts.append(_serialize(deps, early.id, late.id, paths))
    return ScopeGraph(scopes=scopes, dependencies={k: sorted(v) for k, v in sorted(deps.items())},
                      conflicts=conflicts)


def conflict_messages(graph: ScopeGraph) -> list[str]:
    """Agent-visible text for each conflict, ready for messages.post."""
    return [c.message() for c in graph.conflicts]
