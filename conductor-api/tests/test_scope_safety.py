"""Property 2: scope.is_safe rejects absolute, drive-letter and `..` paths.

Unsafe inputs: a leading `/` or `\\`, a drive letter followed by `:`, or a
`..` segment joined with either separator. Plain relative paths built only
from ordinary segments must be accepted. The planner must also reject any
plan item whose touches contain an unsafe value.
"""
import string

from hypothesis import given, settings
from hypothesis import strategies as st

from conductor.orchestrator import planner
from conductor.services import scope

segment = st.text(
    alphabet="abcxyz019-_.", min_size=1, max_size=6
).filter(lambda s: s not in (".", ".."))
separator = st.sampled_from(["/", "\\"])
whitespace = st.text(alphabet=" \t", max_size=2)


@st.composite
def relative_paths(draw, min_size: int = 1) -> str:
    segments = draw(st.lists(segment, min_size=min_size, max_size=4))
    body = ""
    for i, seg in enumerate(segments):
        body += (draw(separator) if i else "") + seg
    return body


@st.composite
def leading_slash_paths(draw) -> str:
    lead = draw(st.sampled_from(["/", "\\", "//", "\\\\"]))
    return draw(whitespace) + lead + draw(relative_paths(min_size=0)) + draw(whitespace)


@st.composite
def drive_letter_paths(draw) -> str:
    letter = draw(st.sampled_from(string.ascii_letters))
    sep = draw(st.sampled_from(["", "/", "\\"]))
    return draw(whitespace) + letter + ":" + sep + draw(relative_paths(min_size=0))


@st.composite
def parent_traversal_paths(draw) -> str:
    segments = draw(st.lists(segment, min_size=0, max_size=4))
    position = draw(st.integers(min_value=0, max_value=len(segments)))
    segments.insert(position, "..")
    body = ""
    for i, seg in enumerate(segments):
        body += (draw(separator) if i else "") + seg
    return draw(whitespace) + body + draw(whitespace)


unsafe_paths = st.one_of(leading_slash_paths(), drive_letter_paths(), parent_traversal_paths())


def _plan_with_touches(touches: list[str]) -> dict:
    return {"summary": "s", "tasks": [{
        "title": "Edit files", "component": "root", "touches": touches,
        "description": "d", "acceptance": ["done"],
    }]}


# Feature: conductor-rebuild, Property 2: Unsafe touches are always rejected
@settings(max_examples=100)
@given(path=unsafe_paths)
def test_unsafe_paths_are_rejected(path):
    """**Validates: Requirements 9.3, 23.12**"""
    assert scope.is_safe(path) is False


# Feature: conductor-rebuild, Property 2: Unsafe touches are always rejected
@settings(max_examples=100)
@given(path=relative_paths())
def test_plain_relative_paths_are_accepted(path):
    """**Validates: Requirements 9.3, 23.12**"""
    assert scope.is_safe(path) is True


# Feature: conductor-rebuild, Property 2: Unsafe touches are always rejected
@settings(max_examples=100)
@given(bad=unsafe_paths, good=st.lists(relative_paths(), max_size=2))
def test_planner_rejects_items_with_unsafe_touches(bad, good):
    """**Validates: Requirements 9.3, 23.12**"""
    accepted, rejected = planner.validate_plan(_plan_with_touches(good + [bad]), [], 5)
    assert accepted == []
    assert len(rejected) == 1
    assert "unsafe touches" in rejected[0]


def test_planner_accepts_plain_relative_touches():
    accepted, rejected = planner.validate_plan(_plan_with_touches(["src\\a.py", "docs/b"]), [], 5)
    assert rejected == []
    assert accepted[0]["touches"] == ["src/a.py", "docs/b"]


def test_is_safe_examples():
    assert scope.is_safe("C:\\repo") is False
    assert scope.is_safe("/etc/passwd") is False
    assert scope.is_safe("a\\..\\b") is False
    assert scope.is_safe("cf-api/src/main.py") is True
