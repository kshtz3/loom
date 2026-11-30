"""Property 5: Lock compare-and-swap only succeeds for the matching holder token (task 5.5).

`decide_cas(current_token, supplied_token)` returns true only when a holder exists
(current_token truthy) and the tokens are identical. Pure function: no Valkey.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "loom-api" / "src"))
from lib.leases import decide_cas, new_token  # noqa: E402


def test_cas_succeeds_only_for_matching_holder_token() -> None:
    token = new_token()
    assert decide_cas(token, token) is True
    assert decide_cas(token, new_token()) is False  # different holder
    assert decide_cas(token, "") is False  # empty supplied
    assert decide_cas(token, None) is False  # missing supplied


def test_cas_fails_when_no_holder_exists() -> None:
    assert decide_cas(None, new_token()) is False
    assert decide_cas(None, None) is False
    assert decide_cas("", "") is False
