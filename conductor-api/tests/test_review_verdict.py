"""Property 7: the last review verdict decides (lifecycle.parse_verdict)."""
import re

from hypothesis import given, settings
from hypothesis import strategies as st

from conductor.orchestrator.lifecycle import parse_verdict

# Python's IGNORECASE also folds a few non-ASCII letters onto i/I, so filter with the regex engine.
_HAS_VERDICT = re.compile("verdict", re.IGNORECASE)


def _no_verdict(text: str) -> bool:
    return _HAS_VERDICT.search(text) is None


noise_text = st.text(max_size=200).filter(_no_verdict)
single_line_notes = st.text(
    alphabet=st.characters(blacklist_characters="\n", blacklist_categories=("Cs",)),
    max_size=60,
).filter(_no_verdict)


@st.composite
def mixed_case(draw, word: str) -> str:
    flags = draw(st.lists(st.booleans(), min_size=len(word), max_size=len(word)))
    return "".join(c.upper() if up else c.lower() for c, up in zip(word, flags))


@st.composite
def verdict_line(draw) -> tuple[str, str, str]:
    """A (line, expected_verdict, expected_notes) triple."""
    tag = draw(mixed_case("VERDICT"))
    if draw(st.booleans()):
        return f"{tag}: {draw(mixed_case('APPROVE'))}", "APPROVE", ""
    notes = draw(single_line_notes)
    return f"{tag}: {draw(mixed_case('CHANGES'))}: {notes}", "CHANGES", notes.strip()


# Feature: conductor-rebuild, Property 7: The last review verdict decides
@settings(max_examples=100)
@given(noise=noise_text, lines=st.lists(verdict_line(), min_size=1, max_size=5))
def test_last_verdict_line_decides(noise, lines):
    """**Validates: Requirements 29.9, 30.4**"""
    text = noise + "\n" + "\n".join(line for line, _, _ in lines)
    _, verdict, notes = lines[-1]
    assert parse_verdict(text) == (verdict, notes)


# Feature: conductor-rebuild, Property 7: The last review verdict decides
@settings(max_examples=100)
@given(noise=noise_text)
def test_text_without_verdict_returns_empty(noise):
    """**Validates: Requirements 29.9, 30.4**"""
    assert parse_verdict(noise) == ("", "")


def test_no_verdict_example():
    assert parse_verdict("Looks fine overall, nothing to add.") == ("", "")
    assert parse_verdict("") == ("", "")


def test_lowercase_verdict_example():
    assert parse_verdict("verdict: changes: add a test") == ("CHANGES", "add a test")


def test_approve_then_changes_on_next_line():
    text = "VERDICT: APPROVE\nVERDICT: changes: redo tests"
    assert parse_verdict(text) == ("CHANGES", "redo tests")
