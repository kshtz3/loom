"""Tests for OAuth 2.1 CIMD client metadata, PKCE S256 and RFC 8707 resource checks."""
import asyncio
import json

import httpx
import pytest
from hypothesis import given, settings, strategies as st
from loom_common.ssrf import FetchResult, SsrfBlocked

from lib.errors import AuthenticationError, ValidationFailed
from lib.oauth import (
    ClientMetadata,
    fetch_client_metadata,
    pkce_challenge_for,
    validate_authorization_request,
    validate_client_id_url,
    verify_pkce_s256,
)

CLIENT_ID = "https://client.example/oauth/metadata.json"
RESOURCE = "http://loom-mcp:8001/mcp"
VERIFIER = "a" * 43
RFC7636_VERIFIER = "dBjftJeZ4CVP-mB92K27uhbUJU1p1r_wW1gFWFOEjXk"
RFC7636_CHALLENGE = "E9Melhoa2OwvFrEMTJguCHaoeK1t8URWbuGJSstw-cM"


def _document(**overrides: object) -> dict[str, object]:
    document: dict[str, object] = {
        "client_id": CLIENT_ID,
        "client_name": "Test client",
        "redirect_uris": ["https://client.example/cb"],
    }
    document.update(overrides)
    return document


def _fetcher(status: int, payload: object):
    async def fetch(url: str) -> FetchResult:
        body = payload if isinstance(payload, bytes) else json.dumps(payload).encode()
        return FetchResult(status=status, headers=httpx.Headers(), body=body, url=url, redirects=0)

    return fetch


def _load(payload: object, status: int = 200) -> ClientMetadata:
    return asyncio.run(fetch_client_metadata(CLIENT_ID, _fetcher(status, payload)))


def test_pkce_matches_rfc7636_vector_and_rejects_mismatch() -> None:
    """The S256 challenge equals the RFC 7636 appendix B vector, and a wrong verifier fails."""
    assert pkce_challenge_for(RFC7636_VERIFIER) == RFC7636_CHALLENGE
    verify_pkce_s256(RFC7636_VERIFIER, RFC7636_CHALLENGE)
    with pytest.raises(AuthenticationError):
        verify_pkce_s256("b" * 43, RFC7636_CHALLENGE)
    with pytest.raises(AuthenticationError):
        verify_pkce_s256("short", RFC7636_CHALLENGE)


@settings(max_examples=100, deadline=None)
@given(st.text(alphabet="ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-._~", min_size=43, max_size=128))
def test_pkce_round_trip_property(verifier: str) -> None:
    """Feature: loom-platform, Property 10: PKCE S256 binds the code verifier to the challenge, round trip accepts it and rejects any other."""
    challenge = pkce_challenge_for(verifier)
    verify_pkce_s256(verifier, challenge)
    with pytest.raises(AuthenticationError):
        verify_pkce_s256(verifier + "x" if len(verifier) < 128 else verifier[:-1], challenge)


@pytest.mark.parametrize(
    "client_id",
    [
        "http://client.example/meta",
        "https://client.example",
        "https://client.example/",
        "https://user:pw@client.example/meta",
        "https://client.example/meta#frag",
        "https://client.example/a/../meta",
        "ftp://client.example/meta",
    ],
)
def test_client_id_url_rules(client_id: str) -> None:
    """CIMD client_id must be an https URL with a path and no credentials, fragment or dot segments."""
    with pytest.raises(ValidationFailed):
        validate_client_id_url(client_id)
    assert validate_client_id_url(CLIENT_ID) == CLIENT_ID


def test_metadata_document_accepted_and_checked() -> None:
    """A matching public-client document loads. Mismatches, secrets and bad shapes are refused."""
    meta = _load(_document())
    assert meta.redirect_uris == ("https://client.example/cb",)
    for bad in (
        _document(client_id="https://other.example/meta"),
        _document(token_endpoint_auth_method="client_secret_basic"),
        _document(client_secret="x"),
        _document(redirect_uris=[]),
        _document(redirect_uris="https://client.example/cb"),
        [1, 2],
        b"not json",
    ):
        with pytest.raises(ValidationFailed):
            _load(bad)
    with pytest.raises(ValidationFailed):
        _load(_document(), status=404)


def test_metadata_fetch_uses_ssrf_guard_for_internal_hosts() -> None:
    """The default fetcher refuses loopback, metadata and private addresses before any connection."""
    for host in ("127.0.0.1", "169.254.169.254", "10.0.0.5", "[::1]"):
        with pytest.raises(SsrfBlocked):
            asyncio.run(fetch_client_metadata(f"https://{host}/meta"))


def test_authorization_request_requires_s256_exact_redirect_and_resource() -> None:
    """redirect_uri must match exactly, the method must be S256 and resource must bind to this server."""
    meta = _load(_document())
    good = {
        "redirect_uri": "https://client.example/cb",
        "code_challenge": RFC7636_CHALLENGE,
        "code_challenge_method": "S256",
        "resource": RESOURCE,
    }
    validate_authorization_request(meta, good, RESOURCE)
    validate_authorization_request(meta, {**good, "resource": RESOURCE + "/"}, RESOURCE)
    for override in (
        {"redirect_uri": "https://client.example/cb2"},
        {"code_challenge_method": "plain"},
        {"code_challenge_method": None},
        {"code_challenge": "short"},
        {"resource": "http://other:8001/mcp"},
        {"resource": None},
    ):
        with pytest.raises(ValidationFailed):
            validate_authorization_request(meta, {**good, **override}, RESOURCE)
