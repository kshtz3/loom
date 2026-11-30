"""File-scope dependency graph construction (D-05, requirements 8.6 and 15.5)."""
import pytest

from services.scope_graph import ScopeGraphError, TaskScope, build, conflict_messages


def _acyclic(deps: dict[str, list[str]]) -> bool:
    state: dict[str, int] = {}

    def visit(node: str) -> bool:
        if state.get(node) == 1:
            return False
        if state.get(node) == 2:
            return True
        state[node] = 1
        ok = all(visit(d) for d in deps.get(node, ()))
        state[node] = 2
        return ok

    return all(visit(n) for n in deps)


def test_child_inherits_parent_scope_without_edge():
    graph = build([TaskScope("p", touches=("src/a",)), TaskScope("c", parent_id="p")])
    assert graph.scopes == {"p": ["src/a"], "c": ["src/a"]}
    assert graph.dependencies == {"c": [], "p": []}
    assert graph.conflicts == []


def test_declared_child_scope_overrides_inheritance_and_nested_chain():
    graph = build([TaskScope("p", touches=("src",)), TaskScope("c", parent_id="p", touches=("./lib/",)),
                   TaskScope("g", parent_id="c")])
    assert graph.scopes["c"] == ["lib"]
    assert graph.scopes["g"] == ["lib"]


def test_root_without_touches_uses_component_then_whole_repo():
    graph = build([TaskScope("a", component="api"), TaskScope("b")])
    assert graph.scopes == {"a": ["api"], "b": [""]}
    assert [c.second for c in graph.conflicts] == ["b"]


def test_sibling_overlap_is_serialized_by_rank_then_id():
    graph = build([TaskScope("p", touches=("src",)), TaskScope("b", "p", ("src/x",), rank=1),
                   TaskScope("a", "p", ("src",), rank=1), TaskScope("c", "p", ("docs",), rank=0)])
    assert graph.dependencies["b"] == ["a"]
    assert graph.dependencies["a"] == [] and graph.dependencies["c"] == []
    conflict = graph.conflicts[0]
    assert (conflict.first, conflict.second, conflict.resolution) == ("a", "b", "serialized")
    assert conflict.as_dict() == {"kind": "scope_conflict", "first": "a", "second": "b",
                                  "paths": ["src"], "resolution": "serialized", "reversed": False}
    assert conflict_messages(graph) == ["File scope conflict on src: task b now waits for task a."]


def test_whole_repo_scope_conflicts_with_all_root_siblings():
    graph = build([TaskScope("a", touches=("x",)), TaskScope("b", component="root", rank=1)])
    assert graph.dependencies["b"] == ["a"]
    assert "<whole repository>" not in conflict_messages(graph)[0]
    graph = build([TaskScope("a"), TaskScope("b", touches=("x",), rank=1)])
    assert graph.conflicts[0].paths == ("",)
    graph = build([TaskScope("a", touches=("x",)), TaskScope("b", rank=1)])
    assert graph.conflicts[0].paths == ("x",)


def test_message_names_whole_repository_when_both_are_global():
    graph = build([TaskScope("a"), TaskScope("b", rank=1)])
    assert "<whole repository>" in conflict_messages(graph)[0]


def test_existing_dependency_already_orders_siblings():
    graph = build([TaskScope("a", touches=("x",), rank=0, depends_on=("b",)),
                   TaskScope("b", touches=("x",), rank=1)])
    assert graph.dependencies == {"a": ["b"], "b": []}
    conflict = graph.conflicts[0]
    assert (conflict.first, conflict.second) == ("b", "a")
    assert conflict.resolution == "already_ordered" and conflict.reversed
    assert "already waits for" in conflict.message() and "existing order kept" in conflict.message()


def test_transitive_dependency_in_scope_order_adds_no_edge():
    graph = build([TaskScope("a", touches=("x",), rank=0), TaskScope("m", touches=("y",), rank=5, depends_on=("a",)),
                   TaskScope("b", touches=("x",), rank=1, depends_on=("m",))])
    assert graph.dependencies["b"] == ["m"]
    assert graph.conflicts[0].resolution == "already_ordered" and not graph.conflicts[0].reversed


def test_graph_is_acyclic_for_mixed_overlaps():
    tasks = [TaskScope(f"t{i}", touches=("s",), rank=(7 * i) % 5) for i in range(6)]
    assert _acyclic(build(tasks).dependencies)


@pytest.mark.parametrize("tasks, text", [
    ([TaskScope("a"), TaskScope("a")], "duplicate"),
    ([TaskScope("a", parent_id="zz")], "unknown ancestor"),
    ([TaskScope("a", parent_id="b"), TaskScope("b", parent_id="a")], "parent cycle"),
    ([TaskScope("a", depends_on=("q",))], "unknown task"),
    ([TaskScope("a", depends_on=("b",)), TaskScope("b", depends_on=("a",))], "dependency cycle"),
])
def test_invalid_inputs_are_rejected(tasks, text):
    with pytest.raises(ScopeGraphError, match=text):
        build(tasks)
