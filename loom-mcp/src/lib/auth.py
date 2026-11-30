"""Caller Session_Token verification and Valkey revocation checks for loom-mcp."""
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

import jwt

from lib.errors import AuthenticationError

ALGORITHM = "HS256"
TOKEN_PURPOSE = "agent-session"
REVOKED_JTI_PREFIX = "loom:revoked:jti:"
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


def verify_caller_token(
    token: str | None,
    *,
    signing_key: str,
    valkey_client: Any,
) -> CallerIdentity:
    """Verify HS256 Session_Token signature, claims, expiration, and Valkey revocation."""
    if not isinstance(token, str) or not token.strip():
        raise AuthenticationError("missing session token")
    if not isinstance(signing_key, str) or not signing_key.strip():
        raise AuthenticationError("missing signing key")
    try:
        raw = jwt.decode(
            token,
            signing_key,
            algorithms=[ALGORITHM],
            options={"require": list(REQUIRED_CLAIMS)},
        )
    except jwt.PyJWTError as err:
        raise AuthenticationError("invalid or expired session token") from err

    if raw.get("purpose") != TOKEN_PURPOSE:
        raise AuthenticationError("invalid session token purpose", field="purpose")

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
    )


__all__ = [
    "ALGORITHM",
    "REQUIRED_CLAIMS",
    "REVOKED_JTI_PREFIX",
    "TOKEN_PURPOSE",
    "CallerIdentity",
    "revoked_jti_key",
    "verify_caller_token",
]
