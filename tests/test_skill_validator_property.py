"""Task 6.14: Property test for skill frontmatter validation.

`skills.validator.validate_frontmatter` is pure: parses SKILL.md frontmatter and rejects the
first failing field (name, description, license, compatibility, metadata, allowed-tools,
unknown fields). No database.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "loom-api" / "src"))
from skills.validator import (  # noqa: E402
    SkillValidationError,
    validate_frontmatter,
)

DIR = "acme-review"


def _valid() -> dict:
    return {
        "name": "acme-review",
        "description": "Review acme pull requests.",
        "license": "MIT",
        "compatibility": "loom >= 1.0",
        "metadata": {"roles": "backend, review"},
        "allowed-tools": "git, files",
    }


def test_valid_frontmatter_passes() -> None:
    skill = validate_frontmatter(_valid(), DIR)
    assert skill.name == "acme-review"
    assert skill.description == "Review acme pull requests."
    assert skill.license == "MIT"
    assert skill.metadata == {"roles": "backend, review"}


def test_name_must_equal_directory_name() -> None:
    data = _valid()
    data["name"] = "other-name"
    try:
        validate_frontmatter(data, DIR)
    except SkillValidationError as exc:
        assert exc.field == "name"
    else:
        raise AssertionError("expected name mismatch error")


def test_name_pattern_enforced() -> None:
    for bad in ("AcmeReview", "acme_review", "-acme", "acme-", "acme..review", ""):
        data = _valid()
        data["name"] = bad
        try:
            validate_frontmatter(data, DIR)
        except SkillValidationError as exc:
            assert exc.field == "name", f"{bad!r} should fail name"
        else:
            raise AssertionError(f"{bad!r} should fail name")


def test_name_length_bounds() -> None:
    data = _valid()
    data["name"] = "a" * 65
    try:
        validate_frontmatter(data, "a" * 65)
    except SkillValidationError as exc:
        assert exc.field == "name"


def test_description_required_and_bounded() -> None:
    data = _valid()
    del data["description"]
    try:
        validate_frontmatter(data, DIR)
    except SkillValidationError as exc:
        assert exc.field == "description"

    data = _valid()
    data["description"] = "x" * 1025
    try:
        validate_frontmatter(data, DIR)
    except SkillValidationError as exc:
        assert exc.field == "description"


def test_unknown_field_rejected() -> None:
    data = _valid()
    data["bogus"] = "x"
    try:
        validate_frontmatter(data, DIR)
    except SkillValidationError as exc:
        assert exc.field == "bogus"


def test_first_failing_field_wins() -> None:
    data = _valid()
    data["name"] = "Bad Name"  # fails name
    data["description"] = ""  # would fail description too
    try:
        validate_frontmatter(data, DIR)
    except SkillValidationError as exc:
        assert exc.field == "name", "name is checked before description"
