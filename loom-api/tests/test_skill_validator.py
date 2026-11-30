"""Skill frontmatter parser and validator (Open Agent Skills format).

**Validates: Requirements 44.1, 44.2**
"""
import re

import pytest
from hypothesis import given, strategies as st

from skills.frontmatter import FrontmatterError, parse_skill_file
from skills.validator import SkillValidationError, validate_frontmatter, validate_skill_text

GOOD = "---\nname: code-review\ndescription: Review a change. Use when asked to review code.\n---\n# Body\nSteps.\n"
NAME_RULE = re.compile(r"[a-z0-9]+(-[a-z0-9]+)*")


def _fail(data: dict, directory: str = "code-review") -> SkillValidationError:
    with pytest.raises(SkillValidationError) as caught:
        validate_frontmatter(data, directory)
    return caught.value


def test_valid_document_is_accepted_with_body() -> None:
    skill, body = validate_skill_text(GOOD, "code-review")
    assert skill.name == "code-review" and skill.license is None and body.startswith("# Body")


def test_optional_fields_parse_including_metadata_map_and_block_description() -> None:
    text = ("---\nname: x1\ndescription: >\n  Folded text\n  on two lines.\nlicense: MIT\n"
            "compatibility: 'Needs git'\nmetadata:\n  author: \"Ann\"\n  tags: a b\nallowed-tools: Bash(git:*) Read\n"
            "---\nbody")
    skill, _ = validate_skill_text(text, "x1")
    assert skill.description == "Folded text on two lines."
    assert (skill.license, skill.compatibility, skill.allowed_tools) == ("MIT", "Needs git", "Bash(git:*) Read")
    assert skill.metadata == {"author": "Ann", "tags": "a b"}


def test_crlf_and_bom_are_accepted() -> None:
    assert parse_skill_file("\ufeff" + GOOD.replace("\n", "\r\n")).fields["name"] == "code-review"


@pytest.mark.parametrize("text", ["no fence\n", "---\nname: a\n", "---\nname: a\nname: b\n---\n",
                                  "---\nname: [a, b]\n---\n", "---\n  indented: x\n---\n"])
def test_unreadable_frontmatter_is_rejected(text: str) -> None:
    with pytest.raises(FrontmatterError):
        parse_skill_file(text)


@pytest.mark.parametrize("name", ["", "Code", "-a", "a-", "a--b", "a_b", "a b", "é", "x" * 65])
def test_bad_names_fail_on_name(name: str) -> None:
    assert _fail({"name": name, "description": "d"}, name).field == "name"


def test_name_must_equal_directory() -> None:
    assert _fail({"name": "code-review", "description": "d"}, "other").field == "name"


@pytest.mark.parametrize("description", ["", "   ", "x" * 1025, 5])
def test_bad_descriptions_fail_on_description(description) -> None:
    assert _fail({"name": "code-review", "description": description}).field == "description"


def test_boundary_lengths_are_accepted() -> None:
    name = "a" * 64
    validate_frontmatter({"name": name, "description": "d" * 1024, "compatibility": "c" * 500}, name)


@pytest.mark.parametrize("extra,field", [({"compatibility": "c" * 501}, "compatibility"),
                                         ({"metadata": {"k": 1}}, "metadata"),
                                         ({"metadata": "text"}, "metadata"),
                                         ({"allowed-tools": ["a"]}, "allowed-tools"),
                                         ({"license": ""}, "license"),
                                         ({"version": "1"}, "version")])
def test_optional_field_failures_name_the_field(extra: dict, field: str) -> None:
    assert _fail({"name": "code-review", "description": "d", **extra}).field == field


def test_first_failing_field_is_reported() -> None:
    assert _fail({"name": "BAD", "description": ""}, "BAD").field == "name"


NAMES = st.one_of(st.text(max_size=80), st.from_regex(NAME_RULE, fullmatch=True),
                  st.text(alphabet="ab-0", max_size=70))


@given(NAMES, st.one_of(st.text(max_size=80), st.none()))
def test_validator_accepts_exactly_the_rule(name: str, other: str | None) -> None:
    """**Validates: Requirements 44.1** Acceptance matches the published name rule."""
    directory = name if other is None else other
    try:
        validate_frontmatter({"name": name, "description": "d"}, directory)
        accepted = True
    except SkillValidationError:
        accepted = False
    expected = bool(NAME_RULE.fullmatch(name)) and len(name) <= 64 and name == directory
    assert accepted == expected
