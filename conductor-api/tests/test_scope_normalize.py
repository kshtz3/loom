"""Property 1: scope.normalize output is canonical and idempotent.

Inputs are built from plain segments joined by forward or back slashes, with
any mix of `./` prefixes and leading slashes, optional trailing slashes and
surrounding whitespace.
"""
from hypothesis import given, settings
from hypothesis import strategies as st

from conductor.services import scope

segment = st.text(
    alphabet="abcxyz019-_.", min_size=1, max_size=6
).filter(lambda s: s not in (".", ".."))
separator = st.sampled_from(["/", "\\", "//", "\\\\"])
prefix_token = st.sampled_from(["./", ".\\", "/", "\\"])
suffix_token = st.sampled_from(["/", "\\"])
whitespace = st.text(alphabet=" \t\n", max_size=3)


@st.composite
def raw_paths(draw) -> str:
    segments = draw(st.lists(segment, min_size=0, max_size=4))
    body = ""
    for i, seg in enumerate(segments):
        body += (draw(separator) if i else "") + seg
    prefix = "".join(draw(st.lists(prefix_token, max_size=3)))
    suffix = "".join(draw(st.lists(suffix_token, max_size=2)))
    return draw(whitespace) + prefix + body + suffix + draw(whitespace)


# Feature: conductor-rebuild, Property 1: Touches normalization is canonical and idempotent
@settings(max_examples=100)
@given(path=raw_paths())
def test_normalize_is_canonical_and_idempotent(path):
    """**Validates: Requirements 9.3**"""
    result = scope.normalize(path)
    assert "\\" not in result
    assert not result.startswith("./")
    assert not result.startswith("/")
    assert not result.endswith("/")
    assert scope.normalize(result) == result


def test_normalize_examples():
    assert scope.normalize("  ./cf-api\\src/  ") == "cf-api/src"
    assert scope.normalize("./././a/b") == "a/b"
    assert scope.normalize("/") == ""
    assert scope.normalize("") == ""
