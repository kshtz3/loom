"""Caller Session_Token and Layer 1 McpApiKey verification, HTTP auth helpers, and Valkey checks."""
from collections.abc import Callable, Iterable, Mapping
from contextvars import ContextVar, Token
from dataclasses import dataclass
import time
from typing import Any
from urllib.parse import parse_qs, urlparse

import jwt

from lib.errors import AuthenticationError, RateLimitExceededError
from lib.spec import TOOL_GROUPS

ALGORITHM = "HS256"
TOKEN_PURPOSE = "agent-session"
REVOKED_JTI_PREFIX = "loom:revoked:jti:"
MCP_API_KEY_PREFIX = "loom_mcp_"
RATE_LIMIT_KEY_PREFIX = "loom:mcp_key:rl:"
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
    """Immutable verified caller identity extracted from an agent Session_Token or McpApiKey."""

    agent_id: str
    project_id: str
    attempt_id: str
    tool_groups: tuple[str, ...]
    jti: str
    resource: str | None = None
    auth_type: str = "session"
    key_id: str | None = None
    project_ids: tuple[str, ...] = ()
    allowed_tools: tuple[str, ...] | None = None
    rate_limit: int | None = None


def revoked_jti_key(jti: str) -> str:
    """Return the Valkey revocation key for a token jti."""
    return f"{REVOKED_JTI_PREFIX}{jti}"


def _require_claim_str(raw: Mapping[str, Any], name: str) -> str:
    value = raw.get(name)
    if not isinstance(value, str) or not value.strip():
        raise AuthenticationError(f"invalid session token {name}", field=name)
    return value.strip()


def _require_str_tuple(raw: Mapping[str, Any], name: str) -> tuple[str, ...]:
    items = raw.get(name)
    if not isinstance(items, list):
        raise AuthenticationError(f"invalid token {name}", field=name)
    seen: list[str] = []
    for item in items:
        if not isinstance(item, str) or not item.strip():
            raise AuthenticationError(f"invalid token {name}", field=name)
        cleaned = item.strip()
        if cleaned not in seen:
            seen.append(cleaned)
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


def _check_api_key_rate_limit(key_id: str, rate_limit: int | None, valkey_client: Any) -> None:
    if rate_limit is None or rate_limit <= 0 or valkey_client is None or not hasattr(valkey_client, "incr"):
        return
    bucket = int(time.time() // 60)
    rl_key = f"{RATE_LIMIT_KEY_PREFIX}{key_id}:{bucket}"
    try:
        count = int(valkey_client.incr(rl_key))
        if count == 1 and hasattr(valkey_client, "expire"):
            valkey_client.expire(rl_key, 60)
    except Exception as err:
        raise AuthenticationError("rate limit store unavailable", retryable=True) from err
    if count > rate_limit:
        raise RateLimitExceededError("MCP API key rate limit exceeded", field="rate_limit")


def _normalize_resource_uri(uri: str) -> str:
    return uri.strip().rstrip("/")


def _extract_audiences(raw: Mapping[str, Any]) -> list[str]:
    aud = raw.get("aud")
    if aud is None:
        return []
    if isinstance(aud, str):
        cleaned = aud.strip()
        if not cleaned:
            raise AuthenticationError("invalid session token aud", field="aud")
        return [_normalize_resource_uri(cleaned)]
    if isinstance(aud, list):
        values: list[str] = []
        for item in aud:
            if not isinstance(item, str) or not item.strip():
                raise AuthenticationError("invalid session token aud", field="aud")
            values.append(_normalize_resource_uri(item))
        return values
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


def _default_api_key_verifier(token: str) -> Mapping[str, Any]:
    from lib import client as api_client

    return api_client.call("POST", "/api/mcp-keys/verify", {"token": token})


def _derive_tool_groups(
    allowed_tools: tuple[str, ...],
    tool_group_lookup: Mapping[str, str] | None,
) -> tuple[str, ...]:
    if not allowed_tools:
        return ()
    if tool_group_lookup is None:
        return TOOL_GROUPS
    groups: list[str] = []
    for tool_name in allowed_tools:
        group = tool_group_lookup.get(tool_name)
        if group and group not in groups:
            groups.append(group)
    return tuple(groups)


def verify_mcp_api_key(
    token: str | None,
    *,
    valkey_client: Any = None,
    tool_group_lookup: Mapping[str, str] | None = None,
    api_verifier: Callable[[str], Mapping[str, Any]] | None = None,
    expected_resource: str | None = None,
) -> CallerIdentity:
    """Verify a Layer 1 loom_mcp_ Bearer API key via loom-api and enforce scopes/rate limit."""
    if not isinstance(token, str) or not token.strip().startswith(MCP_API_KEY_PREFIX):
        raise AuthenticationError("invalid MCP API key format")
    cleaned = token.strip()
    verifier = api_verifier or _default_api_key_verifier
    try:
        result = verifier(cleaned)
    except Exception as err:
        raise AuthenticationError("MCP API key verification unavailable", retryable=True) from err

    if not isinstance(result, Mapping) or "error" in result:
        raise AuthenticationError("MCP API key verification unavailable", retryable=True)
    if not result.get("valid"):
        reason = result.get("reason") or "invalid"
        raise AuthenticationError(f"invalid, expired, or revoked MCP API key ({reason})")

    key_id = _require_claim_str(result, "key_id")
    project_ids = _require_str_tuple(result, "project_ids")
    allowed_tools = _require_str_tuple(result, "allowed_tools")
    raw_rate = result.get("rate_limit")
    rate_limit = int(raw_rate) if isinstance(raw_rate, int) and raw_rate > 0 else None

    _check_api_key_rate_limit(key_id, rate_limit, valkey_client)

    return CallerIdentity(
        agent_id=f"mcp_key:{key_id}",
        project_id=project_ids[0] if len(project_ids) == 1 else "",
        attempt_id="",
        tool_groups=_derive_tool_groups(allowed_tools, tool_group_lookup),
        jti=f"mcpk:{key_id}",
        resource=expected_resource,
        auth_type="api_key",
        key_id=key_id,
        project_ids=project_ids,
        allowed_tools=allowed_tools,
        rate_limit=rate_limit,
    )


def verify_caller_token(
    token: str | None,
    *,
    signing_key: str = "",
    valkey_client: Any = None,
    expected_resource: str | None = None,
    tool_group_lookup: Mapping[str, str] | None = None,
    api_verifier: Callable[[str], Mapping[str, Any]] | None = None,
) -> CallerIdentity:
    """Verify either a Layer 1 McpApiKey (loom_mcp_...) or an HS256 Session_Token."""
    if not isinstance(token, str) or not token.strip():
        raise AuthenticationError("missing session token")
    if token.strip().startswith(MCP_API_KEY_PREFIX):
        return verify_mcp_api_key(
            token,
            valkey_client=valkey_client,
            tool_group_lookup=tool_group_lookup,
            api_verifier=api_verifier,
            expected_resource=expected_resource,
        )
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
    tool_groups = _require_str_tuple(raw, "tool_groups")

    _check_not_revoked(jti, valkey_client)

    return CallerIdentity(
        agent_id=agent_id,
        project_id=project_id,
        attempt_id=attempt_id,
        tool_groups=tool_groups,
        jti=jti,
        resource=bound_resource,
    )


_CURRENT_IDENTITY: ContextVar[CallerIdentity | None] = ContextVar(
    "loom_mcp_caller_identity",
    default=None,
)


def get_current_identity() -> CallerIdentity | None:
    """Return the verified CallerIdentity bound to the active HTTP request, if any."""
    return _CURRENT_IDENTITY.get()


def set_current_identity(identity: CallerIdentity) -> Token[CallerIdentity | None]:
    """Bind the verified CallerIdentity for the duration of an ASGI request."""
    return _CURRENT_IDENTITY.set(identity)


def reset_current_identity(token: Token[CallerIdentity | None]) -> None:
    """Restore the previous CallerIdentity context after an ASGI request completes."""
    _CURRENT_IDENTITY.reset(token)


__all__ = [
    "ALGORITHM",
    "MCP_API_KEY_PREFIX",
    "QUERY_TOKEN_PARAMS",
    "RATE_LIMIT_KEY_PREFIX",
    "REQUIRED_CLAIMS",
    "REVOKED_JTI_PREFIX",
    "TOKEN_PURPOSE",
    "CallerIdentity",
    "build_www_authenticate_header",
    "extract_bearer_token",
    "get_current_identity",
    "reject_query_token",
    "reset_current_identity",
    "revoked_jti_key",
    "set_current_identity",
    "strip_caller_auth_headers",
    "validate_origin",
    "verify_caller_token",
    "verify_mcp_api_key",
]
