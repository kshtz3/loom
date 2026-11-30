"""Task 6.15: Property 13 - Skill enablement follows the license gate exactly.

`licenses.is_enableable` is pure: in-house skills are always enableable; third-party skills
are enableable only when they declare a license on the approved list. No database.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "loom-api" / "src"))
from skills.licenses import is_enableable, parse_approved  # noqa: E402


def test_in_house_skill_is_always_enableable() -> None:
    assert is_enableable(True, None, frozenset()) is True
    assert is_enableable(True, "MIT", frozenset()) is True
    assert is_enableable(True, "proprietary", frozenset()) is True


def test_third_party_skill_needs_approved_license() -> None:
    approved = parse_approved("MIT\nApache-2.0\n# comment\n\nBSD\n")
    assert is_enableable(False, "MIT", approved) is True
    assert is_enableable(False, "apache-2.0", approved) is True  # lower-cased
    assert is_enableable(False, "GPL-3.0", approved) is False
    assert is_enableable(False, None, approved) is False  # no license declared
    assert is_enableable(False, "", approved) is False


def test_empty_approved_list_enables_only_in_house() -> None:
    assert is_enableable(False, "MIT", frozenset()) is False
    assert is_enableable(True, None, frozenset()) is True


def test_parse_approved_ignores_blanks_and_comments() -> None:
    text = "MIT\n\n# a comment\n  Apache-2.0  \n\t\nBSD"
    assert parse_approved(text) == frozenset({"mit", "apache-2.0", "bsd"})
