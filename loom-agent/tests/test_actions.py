"""Parsing model replies into actions. Model output is untrusted."""
import pytest
from hypothesis import given, strategies as st

from prompting.actions import ActionError, parse_action
from prompting.system import build_system_prompt


def test_plain_json_action():
    action = parse_action('{"action": "shell", "command": "ls"}')
    assert action.name == "shell" and action.args == {"command": "ls"}


def test_json_inside_prose_and_fence():
    action = parse_action('Sure.\n```json\n{"action": "file_read", "path": "a.txt"}\n```')
    assert action.name == "file_read"


def test_skips_a_leading_non_action_object():
    action = parse_action('{not json} [1] {"action": "finish", "summary": "done"}')
    assert action.name == "finish"


@pytest.mark.parametrize("reply", [
    "no json here", '{"action": "rm_rf"}', '{"action": "shell"}', '{"action": "shell", "command": " "}',
    '{"action": "git", "args": []}', '{"action": "git", "args": [1]}', '{"action": "file_read"}',
    '{"action": "file_write", "path": "a"}', '{"action": "finish", "summary": 3}', "[1, 2]",
])
def test_invalid_replies_are_rejected(reply):
    with pytest.raises(ActionError):
        parse_action(reply)


@given(st.text(max_size=200))
def test_arbitrary_text_never_raises_anything_but_action_error(text):
    try:
        parse_action(text)
    except ActionError:
        pass


def test_system_prompt_lists_only_enabled_tools():
    prompt = build_system_prompt("/work", ["shell"])
    assert '"action": "shell"' in prompt and '"action": "file_write"' not in prompt and "/work" in prompt
    assert "no working tools" in build_system_prompt("/work", [])
