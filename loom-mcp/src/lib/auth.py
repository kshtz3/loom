"""Caller Session_Token verification, HTTP auth helpers, and Valkey revocation checks for loom-mcp."""
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any
from urllib.parse import parse_qs, urlparse

import jwt

from lib.errors import AuthenticationError

ALGORITHM = "HS256"
TOKEN_PURPOSE = "agent-session"
REVOKED_JTI_PREFIX = "loom:revoked:jti:"
QUERY_TOKEN_PARAMS: frozenset[str] = frozenset(
    {"token", "access_token", "auth", "bearer", "api_key", "session_token"}
)
REQUIRED_CLAIMS = (
    "agent_id",
    "project_id",
    "attempt_id",
    "tool_groups",
    "jti",
    "iat",
    "exp",
    "purpose",
)


@dataclass(frozen=True)
class CallerIdentity:
    """Immutable verified caller identity extracted from an agent Session_Token."""

    agent_id: str
    project_id: str
    attempt_id: str
    tool_groups: tuple[str, ...]
    jti: str
    resource: str | None = None


def revoked_jti_key(jti: str) -> str:
    """Return the Valkey revocation key for a token jti."""
    return f"{REVOKED_JTI_PREFIX}{jti}"


def _require_claim_str(raw: Mapping[str, Any], name: str) -> str:
    value = raw.get(name)
    if not isinstance(value, str) or not value.strip():
        raise AuthenticationError(f"invalid session token {name}", field=name)
    return value.strip()


def _require_tool_groups(raw: Mapping[str, Any]) -> tuple[str, ...]:
    groups = raw.get("tool_groups")
    if not isinstance(groups, list):
        raise AuthenticationError("invalid session token tool_groups", field="tool_groups")
    seen: list[str] = []
    for item in groups:
        if not isinstance(item, str) or not item.strip():
            raise AuthenticationError("invalid session token tool_groups", field="tool_groups")
        name = item.strip()
        if name not in seen:
            seen.append(name)
    return tuple(seen)


def _check_not_revoked(jti: str, valkey_client: Any) -> None:
    if valkey_client is None:
        raise AuthenticationError("token revocation store unavailable", retryable=True)
    key = revoked_jti_key(jti)
    try:
        is_revoked = bool(valkey_client.exists(key))
    except Exception as err:
        raise AuthenticationError("token revocation store unavailable", retryable=True) from err
    if is_revoked:
        raise AuthenticationError("session token has been revoked", field="jti")


def _normalize_resource_uri(uri: str) -> str:
    return uri.strip().rstrip("/")


def _extract_audiences(raw: Mapping[str, Any]) -> tuple[str, ...]:
    aud = raw.get("aud")
    if aud is None:
        return ()
    if isinstance(aud, str):
        cleaned = aud.strip()
        if not cleaned:
            raise AuthenticationError("invalid session token aud", field="aud")
        return (_normalize_resource_uri(cleaned),)
    if isinstance(aud, list):
        values: list[str] = []
        for item in aud:
            if not isinstance(item, str) or not item.strip():
                raise AuthenticationError("invalid session token aud", field="aud")
            values.append(_normalize_resource_uri(item))
        return tuple(values)
    raise AuthenticationError("invalid session token aud", field="aud")


def _validate_resource_binding(
    raw: Mapping[str, Any],
    expected_resource: str | None,
) -> str | None:
    """Enforce RFC 8707 resource and aud binding when expected_resource is configured."""
    audiences = _extract_audiences(raw)
    resource_val = raw.get("resource")
    normalized_res: str | None = None
    if resource_val is not None:
        if not isinstance(resource_val, str) or not resource_val.strip():
            raise AuthenticationError("invalid session token resource", field="resource")
        normalized_res = _normalize_resource_uri(resource_val)

    if not expected_resource:
        return normalized_res or (audiences[0] if audiences else None)

    expected = _normalize_resource_uri(expected_resource)
    if not audiences and normalized_res is None:
        raise AuthenticationError("missing token resource or audience binding", field="aud")
    if audiences and expected not in audiences:
        raise AuthenticationError("token audience does not match MCP resource", field="aud")
    if normalized_res is not None and normalized_res != expected:
        raise AuthenticationError("token resource does not match MCP resource", field="resource")
    return expected


def build_www_authenticate_header(resource_metadata_url: str, error: str | None = None) -> str:
    """Build an RFC 9728 / RFC 6750 WWW-Authenticate Bearer challenge header."""
    header = f'Bearer resource_metadata="{resource_metadata_url}"'
    if error:
        safe_error = error.replace('"', "")
        header = f'{header}, error="{safe_error}"'
    return header


def reject_query_token(query_string: str | bytes | None) -> None:
    """Reject requests that pass credentials in URL query parameters."""
    if not query_string:
        return
    raw_qs = query_string.decode("latin-1") if isinstance(query_string, bytes) else query_string
    params = parse_qs(raw_qs, keep_blank_values=True)
    for name in params:
        if name.strip().lower() in QUERY_TOKEN_PARAMS:
            raise AuthenticationError(
                "bearer tokens in URL query parameters are forbidden",
                field=name.strip(),
            )


def extract_bearer_token(headers: Mapping[str, str]) -> str:
    """Extract a Bearer token strictly from the Authorization header."""
    auth_value: str | None = None
    for key, value in headers.items():
        if key.lower() == "authorization":
            auth_value = value
            break
    if not auth_value or not auth_value.strip():
        raise AuthenticationError("missing Authorization Bearer header", field="authorization")
    parts = auth_value.strip().split(None, 1)
    if len(parts) != 2 or parts[0].lower() != "bearer" or not parts[1].strip():
        raise AuthenticationError("Authorization header must use Bearer scheme", field="authorization")
    return parts[1].strip()


def validate_origin(origin: str | None, allowed_origins: Iterable[str]) -> bool:
    """Validate an HTTP Origin header against the trusted origin allowlist."""
    if origin is None:
        return True
    cleaned = origin.strip().rstrip("/")
    if not cleaned or cleaned.lower() == "null":
        return False
    parsed = urlparse(cleaned)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        return False
    origin_host_port = f"{parsed.scheme}://{parsed.netloc.lower()}"
    origin_host_only = f"{parsed.scheme}://{parsed.hostname.lower()}"
    for allowed in allowed_origins:
        norm = allowed.strip().rstrip("/").lower()
        if not norm:
            continue
        allowed_parsed = urlparse(norm)
        if allowed_parsed.port is not None:
            if origin_host_port == norm:
                return True
        elif origin_host_only == norm:
            return True
    return False


def strip_caller_auth_headers(headers: Mapping[str, str]) -> dict[str, str]:
    """Return a copy of headers with Authorization removed to prevent token passthrough."""
    return {k: v for k, v in headers.items() if k.lower() != "authorization"}


def verify_caller_token(
    token: str | None,
    *,
    signing_key: str,
    valkey_client: Any,
    expected_resource: str | None = None,
) -> CallerIdentity:
    """Verify HS256 Session_Token signature, claims, RFC 8707 binding, and Valkey revocation."""
    if not isinstance(token, str) or not token.strip():
        raise AuthenticationError("missing session token")
    if not isinstance(signing_key, str) or not signing_key.strip():
        raise AuthenticationError("missing signing key")
    try:
        raw = jwt.decode(
            token,
            signing_key,
            algorithms=[ALGORITHM],
            options={"require": list(REQUIRED_CLAIMS), "verify_aud": False},
        )
    except jwt.PyJWTError as err:
        raise AuthenticationError("invalid or expired session token") from err

    if raw.get("purpose") != TOKEN_PURPOSE:
        raise AuthenticationError("invalid session token purpose", field="purpose")

    bound_resource = _validate_resource_binding(raw, expected_resource)
    agent_id = _require_claim_str(raw, "agent_id")
    project_id = _require_claim_str(raw, "project_id")
    attempt_id = _require_claim_str(raw, "attempt_id")
    jti = _require_claim_str(raw, "jti")
    tool_groups = _require_tool_groups(raw)

    _check_not_revoked(jti, valkey_client)

    return CallerIdentity(
        agent_id=agent_id,
        project_id=project_id,
        attempt_id=attempt_id,
        tool_groups=tool_groups,
        jti=jti,
        resource=bound_resource,
    )


__all__ = [
    "ALGORITHM",
    "QUERY_TOKEN_PARAMS",
    "REQUIRED_CLAIMS",
    "REVOKED_JTI_PREFIX",
    "TOKEN_PURPOSE",
    "CallerIdentity",
    "build_www_authenticate_header",
    "extract_bearer_token",
    "reject_query_token",
    "revoked_jti_key",
    "strip_caller_auth_headers",
    "validate_origin",
    "verify_caller_token",
]
