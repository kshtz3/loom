"""Fail-closed runner node authentication verifier supporting bearer token and mTLS proxy headers (15.3b)."""
from __future__ import annotations

import hmac
from dataclasses import dataclass


@dataclass(frozen=True)
class NodeAuthResult:
    """Authentication verdict for an inbound federated runner request."""

    authenticated: bool
    method: str
    reason: str


def verify_runner_node_auth(
    *,
    bearer_token: str | None,
    expected_token: str | None,
    mtls_verified: str | None = None,
    mtls_fingerprint: str | None = None,
    trusted_fingerprints: frozenset[str] = frozenset(),
) -> NodeAuthResult:
    """Verify a runner node using either an allowlisted mTLS cert fingerprint or a constant-time token.

    Fails closed when neither valid mTLS client verification nor a matching bearer token is present.
    """
    verified_flag = (mtls_verified or "").strip().upper()
    norm_fp = (mtls_fingerprint or "").strip().lower().replace(":", "")
    trusted = {fp.strip().lower().replace(":", "") for fp in trusted_fingerprints if fp.strip()}

    if verified_flag == "SUCCESS" and norm_fp:
        if norm_fp in trusted:
            return NodeAuthResult(authenticated=True, method="mtls", reason="trusted client certificate")
        return NodeAuthResult(authenticated=False, method="mtls", reason="client certificate fingerprint not trusted")

    tok = (bearer_token or "").strip()
    expected = (expected_token or "").strip()
    if tok and expected and hmac.compare_digest(tok, expected):
        return NodeAuthResult(authenticated=True, method="token", reason="bearer token matched")

    return NodeAuthResult(authenticated=False, method="none", reason="missing or invalid runner credentials")
