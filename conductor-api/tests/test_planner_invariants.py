"""Property and example tests for `planner.validate_plan` task invariants."""
from typing import Any

from hypothesis import given, settings
from hypothesis import strategies as st

from conductor.orchestrator.planner import validate_plan
from conductor.services import scope

COMPONENTS = ["api", "web", "cf-core", "cf-ui"]
SEGMENTS = ["src", "api", "web", "cf-core", "cf-ui", "lib", "..", ".", "", "c:", "C:", "a b"]
PREFIXES = ["", "./", "/", " ", "\\", ".\\"]

junk = st.one_of(st.none(), st.booleans(), st.integers(-5, 30), st.floats(allow_nan=False),
                 st.text(max_size=6), st.lists(st.integers(0, 3), max_size=2))

paths = st.builds(
    lambda prefix, parts, sep: prefix + sep.join(parts),
    st.sampled_from(PREFIXES), st.lists(st.sampled_from(SEGMENTS), min_size=1, max_size=4),
    st.sampled_from(["/", "\\"]))

titles = st.one_of(st.sampled_from(["", "ab", "  x ", "   ", "Fix", "Add login page"]),
                   st.text(max_size=12), junk)

components = st.one_of(
    st.sampled_from(COMPONENTS + ["root", "unknown", "", "./api/", "api\\", "../api", "web/"]),
    st.text(max_size=8), junk)

touches = st.one_of(st.lists(st.one_of(paths, st.text(max_size=8), junk), max_size=4), junk)

depends = st.one_of(
    st.lists(st.one_of(st.integers(-3, 25), st.booleans(), st.text(max_size=2), st.none()), max_size=4),
    junk)

priorities = st.one_of(st.integers(-5, 10), junk)

acceptances = st.one_of(st.lists(st.one_of(st.text(max_size=8), junk), max_size=3), junk)

valid_items = st.fixed_dictionaries({
    "title": st.sampled_from(["Add login page", "Refactor router", "Write docs"]),
    "component": st.sampled_from(COMPONENTS + ["root"]),
    "touches": st.lists(st.sampled_from(["api/src", "web/app.js", "cf-core/x.py", "README.md"]),
                        max_size=3),
    "description": st.text(max_size=10),
    "acceptance": st.lists(st.sampled_from(["tests pass", "docs updated"]), min_size=1, max_size=2),
    "depends_on": st.lists(st.integers(0, 10), max_size=3),
    "priority": st.integers(1, 5),
})

mixed_items = st.fixed_dictionaries({}, optional={
    "title": titles, "component": components, "touches": touches, "description": junk,
    "acceptance": acceptances, "depends_on": depends, "priority": priorities,
})

items = st.one_of(valid_items, mixed_items, junk)

plans = st.one_of(
    st.fixed_dictionaries({"tasks": st.lists(items, max_size=45)},
                          optional={"summary": st.one_of(st.text(max_size=8), junk)}),
    st.fixed_dictionaries({"tasks": junk}),
    junk)

comp_lists = st.lists(st.sampled_from(COMPONENTS), max_size=4, unique=True)


def _check_task(task: dict[str, Any], index: int, comps: list[str]) -> None:
    title = task["title"]
    assert isinstance(title, str) and len(title.strip()) >= 3, task
    component = task["component"]
    assert component == "root" or component in comps, task
    assert isinstance(task["touches"], list), task
    for touch in task["touches"]:
        assert isinstance(touch, str) and scope.is_safe(touch), task
        if component != "root":
            assert touch == component or touch.startswith(component + "/"), task
    for dep in task["depends_on"]:
        assert isinstance(dep, int) and not isinstance(dep, bool), task
        assert 0 <= dep < index, task
    priority = task["priority"]
    assert isinstance(priority, int) and not isinstance(priority, bool), task
    assert 1 <= priority <= 5, task
    assert isinstance(task["acceptance"], list) and task["acceptance"], task
    assert all(isinstance(a, str) and a for a in task["acceptance"]), task


# Feature: conductor-rebuild, Property 4: Validated plans satisfy every task invariant
@settings(max_examples=100, deadline=None)
@given(data=plans, comps=comp_lists, max_tasks=st.integers(1, 20))
def test_validated_plans_satisfy_every_task_invariant(data: Any, comps: list[str], max_tasks: int) -> None:
    """**Validates: Requirements 22.5, 23.2, 23.4, 23.8, 47.4**"""
    accepted, rejected = validate_plan(data, comps, max_tasks)
    assert len(accepted) <= max_tasks
    assert all(isinstance(r, str) and r for r in rejected)
    for index, task in enumerate(accepted):
        _check_task(task, index, comps)


def _item(**overrides: Any) -> dict[str, Any]:
    base = {"title": "Add login page", "component": "api", "touches": ["api/src"],
            "description": "d", "acceptance": ["tests pass"]}
    base.update(overrides)
    return base


def test_unknown_component_is_rejected() -> None:
    accepted, rejected = validate_plan({"tasks": [_item(component="nope")]}, ["api"], 5)
    assert accepted == []
    assert "unknown component 'nope'" in rejected[0]


def test_unsafe_touches_are_rejected() -> None:
    for bad in ["../etc", "/abs/path", "C:/Windows", "api/../../x"]:
        accepted, rejected = validate_plan({"tasks": [_item(touches=[bad])]}, ["api"], 5)
        assert accepted == [] and "unsafe touches" in rejected[0], bad


def test_forward_and_self_dependencies_are_dropped() -> None:
    plan = {"tasks": [_item(depends_on=[0, 1]), _item(title="Second task", depends_on=[0, 1, 2])]}
    accepted, _ = validate_plan(plan, ["api"], 5)
    assert [t["depends_on"] for t in accepted] == [[], [0]]


def test_wrong_typed_fields_fall_back_to_defaults() -> None:
    plan = {"tasks": [_item(touches="api/src", acceptance="yes", depends_on=7, priority=True), 42]}
    accepted, rejected = validate_plan(plan, ["api"], 5)
    assert len(accepted) == 1 and rejected == ["task 1: missing title"]
    task = accepted[0]
    assert task["touches"] == ["api"] and task["depends_on"] == [] and task["priority"] == 3
    assert task["acceptance"] == ["Change is verified and documented in the task result"]
