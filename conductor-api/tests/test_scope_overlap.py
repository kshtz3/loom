"""Property 3: scope.overlap agrees with an independent segment-prefix model.

Also covers the `effective_touches` fallback chain: declared touches, then the
component directory, then the whole repository `""`.
"""
from hypothesis import given, settings
from hypothesis import strategies as st

from conductor.services import scope

# Segment names deliberately share string prefixes so a naive
# `startswith` comparison without a "/" boundary would be caught.
SEGMENTS = ["cf", "cf-api", "cf-api2", "src", "srcs", "a"]

paths = st.lists(st.sampled_from(SEGMENTS), min_size=0, max_size=3).map("/".join)
path_lists = st.lists(paths, min_size=0, max_size=5)


def _segments(path: str) -> list[str]:
    return [] if path == "" else path.split("/")


def _is_prefix(short: list[str], long: list[str]) -> bool:
    return len(short) <= len(long) and long[: len(short)] == short


def _model_overlap(first: list[str], second: list[str]) -> list[str]:
    hits = set()
    for x in first:
        sx = _segments(x)
        for y in second:
            sy = _segments(y)
            if _is_prefix(sx, sy) or _is_prefix(sy, sx):
                hits.add(x)
                break
    return sorted(hits)


# Feature: conductor-rebuild, Property 3: Overlap matches the segment-prefix model
@settings(max_examples=100)
@given(first=path_lists, second=path_lists)
def test_overlap_matches_segment_prefix_model(first, second):
    """**Validates: Requirements 23.7, 28.6, 29.8, 47.5**"""
    result = scope.overlap(first, second)
    assert result == _model_overlap(first, second)
    assert (not result) == (not scope.overlap(second, first))


def test_sibling_names_with_shared_prefix_do_not_overlap():
    assert scope.overlap(["cf-api"], ["cf-api2"]) == []
    assert scope.overlap(["cf-api2/src"], ["cf-api"]) == []


def test_nested_and_whole_repo_paths_overlap():
    assert scope.overlap(["cf-api"], ["cf-api/src"]) == ["cf-api"]
    assert scope.overlap([""], ["cf-api2"]) == [""]
    assert scope.overlap(["cf-api", "src"], [""]) == ["cf-api", "src"]


def test_effective_touches_uses_declared_touches():
    assert scope.effective_touches(["./cf-api/src/", "  "], "cf-web") == ["cf-api/src"]


def test_effective_touches_falls_back_to_component():
    assert scope.effective_touches([], "cf-api") == ["cf-api"]
    assert scope.effective_touches(["", "/"], "cf-api") == ["cf-api"]


def test_effective_touches_falls_back_to_whole_repo():
    assert scope.effective_touches([], "") == [""]
    assert scope.effective_touches([], "root") == [""]
