"""Unit tests for fail-closed runner node mTLS and token authentication (15.3b)."""
from __future__ import annotations

from scheduler.node_auth import verify_runner_node_auth


def test_mtls_trusted_fingerprint_allows_access() -> None:
    res = verify_runner_node_auth(
        bearer_token=None,
        expected_token="secret-token",
        mtls_verified="SUCCESS",
        mtls_fingerprint="AA:BB:CC:DD",
        trusted_fingerprints=frozenset({"aabbccdd"}),
    )
    assert res.authenticated is True
    assert res.method == "mtls"


def test_mtls_untrusted_fingerprint_fails_closed() -> None:
    res = verify_runner_node_auth(
        bearer_token="secret-token",
        expected_token="secret-token",
        mtls_verified="SUCCESS",
        mtls_fingerprint="DE:AD:BE:EF",
        trusted_fingerprints=frozenset({"aabbccdd"}),
    )
    assert res.authenticated is False
    assert res.method == "mtls"


def test_bearer_token_matches_constant_time_and_rejects_mismatch() -> None:
    ok = verify_runner_node_auth(bearer_token="tok-123", expected_token="tok-123")
    bad = verify_runner_node_auth(bearer_token="tok-wrong", expected_token="tok-123")
    empty = verify_runner_node_auth(bearer_token="", expected_token="")
    assert ok.authenticated is True and ok.method == "token"
    assert bad.authenticated is False
    assert empty.authenticated is False
