"""OAuth 2.1 helpers for loom-mcp: Client ID Metadata Documents (CIMD), PKCE S256 and RFC 8707 resource checks."""
import asyncio
import base64
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
import hashlib
import hmac
import json
import re
from typing import Any
from urllib.parse import urlsplit

from loom_common.ssrf import FetchResult, SsrfPolicy, safe_fetch

from lib.errors import AuthenticationError, ValidationFailed

PKCE_METHOD = "S256"
PKCE_VERIFIER_PATTERN = re.compile(r"^[A-Za-z0-9\-._~]{43,128}$")
PKCE_CHALLENGE_PATTERN = re.compile(r"^[A-Za-z0-9\-_]{43}$")
CIMD_MAX_BYTES = 16 * 1024
CIMD_TIMEOUT_SECONDS = 5.0
SECRET_AUTH_METHODS: frozenset[str] = frozenset({"client_secret_basic", "client_secret_post", "client_secret_jwt"})

Fetcher = Callable[[str], Awaitable[FetchResult]]


@dataclass(frozen=True)
class ClientMetadata:
    """Validated public-client metadata published at a CIMD client_id URL."""

    client_id: str
    redirect_uris: tuple[str, ...]
    client_name: str


def pkce_challenge_for(verifier: str) -> str:
    """Return the S256 code_challenge (unpadded base64url SHA-256) for a code_verifier."""
    if not isinstance(verifier, str) or not PKCE_VERIFIER_PATTERN.match(verifier):
        raise ValidationFailed("invalid PKCE code_verifier", field="code_verifier")
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")


def verify_pkce_s256(code_verifier: str, code_challenge: str) -> None:
    """Raise AuthenticationError unless code_verifier hashes to code_challenge under S256."""
    try:
        expected = pkce_challenge_for(code_verifier)
    except ValidationFailed as err:
        raise AuthenticationError("invalid PKCE code_verifier", field="code_verifier") from err
    if not isinstance(code_challenge, str) or not hmac.compare_digest(expected, code_challenge):
        raise AuthenticationError("PKCE verification failed", field="code_verifier")


def validate_client_id_url(client_id: str) -> str:
    """Require a CIMD client_id: an https URL with a path, no credentials, no fragment, no dot segments."""
    parts = urlsplit(client_id) if isinstance(client_id, str) else None
    if parts is None or parts.scheme != "https" or not parts.hostname:
        raise ValidationFailed("client_id must be an https URL", field="client_id")
    if parts.username or parts.password or parts.fragment or parts.path in {"", "/"}:
        raise ValidationFailed("client_id must have a path and no credentials or fragment", field="client_id")
    if any(seg in {".", ".."} for seg in parts.path.split("/")):
        raise ValidationFailed("client_id must not contain dot segments", field="client_id")
    return client_id


def _parse_metadata(client_id: str, body: bytes) -> ClientMetadata:
    try:
        document = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as err:
        raise ValidationFailed("client metadata is not valid JSON", field="client_id") from err
    if not isinstance(document, dict) or document.get("client_id") != client_id:
        raise ValidationFailed("client metadata client_id does not match its URL", field="client_id")
    if document.get("token_endpoint_auth_method") in SECRET_AUTH_METHODS or "client_secret" in document:
        raise ValidationFailed("client metadata must describe a public client", field="client_id")
    uris = document.get("redirect_uris")
    if not isinstance(uris, list) or not uris or not all(isinstance(u, str) and u for u in uris):
        raise ValidationFailed("client metadata needs redirect_uris", field="redirect_uris")
    name = document.get("client_name")
    return ClientMetadata(client_id, tuple(uris), name if isinstance(name, str) else "")


async def _default_fetch(url: str) -> FetchResult:
    policy = SsrfPolicy(max_bytes=CIMD_MAX_BYTES, max_redirects=0, total_timeout=CIMD_TIMEOUT_SECONDS)
    return await safe_fetch(url, policy=policy, headers={"accept": "application/json"})


async def fetch_client_metadata(client_id: str, fetcher: Fetcher | None = None) -> ClientMetadata:
    """Fetch and validate the client's metadata document through the shared SSRF guard (no redirects)."""
    validate_client_id_url(client_id)
    result = await (fetcher or _default_fetch)(client_id)
    if result.status != 200:
        raise ValidationFailed("client metadata fetch failed", field="client_id")
    return _parse_metadata(client_id, result.body)


def fetch_client_metadata_sync(client_id: str, fetcher: Fetcher | None = None) -> ClientMetadata:
    """Blocking wrapper around fetch_client_metadata for synchronous callers."""
    return asyncio.run(fetch_client_metadata(client_id, fetcher))


def validate_authorization_request(
    metadata: ClientMetadata,
    params: Mapping[str, Any],
    expected_resource: str,
) -> None:
    """Check redirect_uri (exact match), PKCE S256 challenge and RFC 8707 resource of an authorization request."""
    if params.get("redirect_uri") not in metadata.redirect_uris:
        raise ValidationFailed("redirect_uri is not registered for this client", field="redirect_uri")
    if params.get("code_challenge_method") != PKCE_METHOD:
        raise ValidationFailed("code_challenge_method must be S256", field="code_challenge_method")
    challenge = params.get("code_challenge")
    if not isinstance(challenge, str) or not PKCE_CHALLENGE_PATTERN.match(challenge):
        raise ValidationFailed("code_challenge is missing or malformed", field="code_challenge")
    resource = params.get("resource")
    if not isinstance(resource, str) or resource.rstrip("/") != expected_resource.rstrip("/"):
        raise ValidationFailed("resource does not match this MCP server", field="resource")


__all__ = [
    "ClientMetadata",
    "fetch_client_metadata",
    "fetch_client_metadata_sync",
    "pkce_challenge_for",
    "validate_authorization_request",
    "validate_client_id_url",
    "verify_pkce_s256",
]
