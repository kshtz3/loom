"""Property 6: Runtime_Setting coercion enforces types and ranges (settings_store._coerce)."""
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from conductor.lib.exceptions import ValidationFailed
from conductor.services.settings_store import DEFAULTS, RANGES, _coerce

INT_KEYS = sorted(RANGES)
BOOL_KEYS = sorted(k for k, v in DEFAULTS.items() if isinstance(v, bool))

non_bool_values = st.one_of(
    st.none(),
    st.integers(),
    st.floats(allow_nan=False),
    st.text(max_size=10),
    st.lists(st.integers(), max_size=3),
    st.dictionaries(st.text(max_size=3), st.integers(), max_size=2),
)


@st.composite
def key_and_value_near_bounds(draw) -> tuple[str, int]:
    """A ranged key and an integer within a small distance of one of its bounds."""
    key = draw(st.sampled_from(INT_KEYS))
    low, high = RANGES[key]
    bound = draw(st.sampled_from([low, high]))
    return key, bound + draw(st.integers(min_value=-3, max_value=3))


def _assert_range(key: str, value: int) -> None:
    low, high = RANGES[key]
    if low <= value <= high:
        assert _coerce(key, value) == value
    else:
        with pytest.raises(ValidationFailed) as info:
            _coerce(key, value)
        assert str(low) in info.value.message
        assert str(high) in info.value.message


# Feature: conductor-rebuild, Property 6: Runtime_Setting coercion enforces types and ranges
@settings(max_examples=100)
@given(case=key_and_value_near_bounds())
def test_int_keys_near_bounds(case):
    """**Validates: Requirements 5.4, 5.5**"""
    _assert_range(*case)


# Feature: conductor-rebuild, Property 6: Runtime_Setting coercion enforces types and ranges
@settings(max_examples=100)
@given(key=st.sampled_from(INT_KEYS), value=st.integers(min_value=-10**6, max_value=10**6))
def test_int_keys_any_integer(key, value):
    """**Validates: Requirements 5.4, 5.5**"""
    _assert_range(key, value)


# Feature: conductor-rebuild, Property 6: Runtime_Setting coercion enforces types and ranges
@settings(max_examples=100)
@given(key=st.sampled_from(INT_KEYS), value=st.booleans())
def test_int_keys_reject_bools(key, value):
    """**Validates: Requirements 5.4, 5.5**"""
    with pytest.raises(ValidationFailed):
        _coerce(key, value)


# Feature: conductor-rebuild, Property 6: Runtime_Setting coercion enforces types and ranges
@settings(max_examples=100)
@given(key=st.sampled_from(BOOL_KEYS), value=non_bool_values)
def test_bool_keys_reject_non_bools(key, value):
    """**Validates: Requirements 5.4, 5.5**"""
    with pytest.raises(ValidationFailed):
        _coerce(key, value)


# Feature: conductor-rebuild, Property 6: Runtime_Setting coercion enforces types and ranges
@settings(max_examples=100)
@given(key=st.sampled_from(BOOL_KEYS), value=st.booleans())
def test_bool_keys_accept_bools(key, value):
    """**Validates: Requirements 5.4, 5.5**"""
    assert _coerce(key, value) is value


def test_bool_keys_present():
    assert BOOL_KEYS == ["emergency_stop", "review_enabled"]


def test_orchestrator_model_rejects_blank():
    for blank in ("", "   ", "\t\n"):
        with pytest.raises(ValidationFailed):
            _coerce("orchestrator_model", blank)


def test_orchestrator_model_rejects_non_string():
    for value in (None, 7, True, ["qwen"]):
        with pytest.raises(ValidationFailed):
            _coerce("orchestrator_model", value)


def test_orchestrator_model_strips_value():
    assert _coerce("orchestrator_model", "  qwen3:14b \n") == "qwen3:14b"
