"""Scoped agent Session_Token issuance, sub-agent narrowing, verification, and Valkey revocation."""
import hashlib
import secrets
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any

import jwt
import redis

from config import settings
from lib.exceptions import AuthenticationError, AuthorizationError, ValidationFailed
from lib.leases import default_store
from lib.timeutil import utcnow

ALGORITHM = "HS256"
TOKEN_PURPOSE = "agent-session"
REVOKED_JTI_PREFIX = "loom:revoked:jti:"
ATTEMPT_JTIS_PREFIX = "loom:attempt:jtis:"
ATTEMPT_TRACKING_GRACE_SECONDS = 60
REQUIRED_CLAIMS = ("agent_id", "project_id", "attempt_id", "tool_groups", "jti", "iat", "exp")


@dataclass(frozen=True)
class SessionClaims:
    """Verified claims extracted from an agent Session_Token."""

    agent_id: str
    project_id: str
    attempt_id: str
    tool_groups: tuple[str, ...]
    jti: str
    iat: int
    exp: int


def revoked_key(jti: str) -> str:
    """Valkey key for a revoked token ID."""
    return f"{REVOKED_JTI_PREFIX}{jti}"


def attempt_jtis_key(attempt_id: str) -> str:
    """Valkey set key tracking issued token IDs for an Attempt."""
    return f"{ATTEMPT_JTIS_PREFIX}{attempt_id}"


def _secret() -> str:
    """Domain-separated HS256 signing secret derived from server-side config."""
    base = settings.signing_key or settings.api_token
    return hashlib.sha256(f"loom-agent-session|{base}".encode()).hexdigest()


def _valkey(client: redis.Redis | None) -> redis.Redis:
    return client if client is not None else default_store().client


def _require_non_empty(value: Any, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValidationFailed(f"{field} must be a non-empty string", field=field)
    return value.strip()


def _normalize_tool_groups(tool_groups: Sequence[str], field: str = "tool_groups") -> list[str]:
    if isinstance(tool_groups, (str, bytes)):
        raise ValidationFailed(f"{field} must be a sequence of strings", field=field)
    seen: set[str] = set()
    result: list[str] = []
    for item in tool_groups:
        name = _require_non_empty(item, field)
        if name not in seen:
            seen.add(name)
            result.append(name)
    return result


def _track_attempt_jti(client: redis.Redis, attempt_id: str, jti: str, ttl_seconds: int) -> None:
    key = attempt_jtis_key(attempt_id)
    pipe = client.pipeline(transaction=True)
    pipe.sadd(key, jti)
    pipe.expire(key, max(1, ttl_seconds + ATTEMPT_TRACKING_GRACE_SECONDS))
    pipe.execute()


def _normalize_aud(aud: str | Sequence[str] | None) -> str | list[str] | None:
    if aud is None:
        return None
    if isinstance(aud, str):
        cleaned = aud.strip().rstrip("/")
        return cleaned or None
    if isinstance(aud, Sequence):
        items = [str(item).strip().rstrip("/") for item in aud if isinstance(item, str) and item.strip()]
        return items or None
    raise ValidationFailed("aud must be a string or sequence of strings", field="aud")


def issue_session_token(
    *,
    agent_id: str,
    project_id: str,
    attempt_id: str,
    tool_groups: Sequence[str],
    attempt_timeout_seconds: int,
    ttl_seconds: int | None = None,
    now: datetime | None = None,
    client: redis.Redis | None = None,
    aud: str | Sequence[str] | None = None,
    resource: str | None = None,
    extra_claims: dict[str, Any] | None = None,
) -> str:
    """Issue a signed Session_Token capped no later than the Attempt timeout."""
    clean_agent = _require_non_empty(agent_id, "agent_id")
    clean_project = _require_non_empty(project_id, "project_id")
    clean_attempt = _require_non_empty(attempt_id, "attempt_id")
    groups = _normalize_tool_groups(tool_groups)
    if attempt_timeout_seconds <= 0:
        raise ValidationFailed("attempt_timeout_seconds must be positive", field="attempt_timeout_seconds")
    if ttl_seconds is not None and ttl_seconds <= 0:
        raise ValidationFailed("ttl_seconds must be positive", field="ttl_seconds")

    effective_ttl = min(ttl_seconds, attempt_timeout_seconds) if ttl_seconds is not None else attempt_timeout_seconds
    moment = now or utcnow()
    iat = int(moment.timestamp())
    exp = iat + effective_ttl
    jti = secrets.token_hex(16)
    claims: dict[str, Any] = {
        "agent_id": clean_agent,
        "project_id": clean_project,
        "attempt_id": clean_attempt,
        "tool_groups": groups,
        "jti": jti,
        "iat": iat,
        "exp": exp,
        "purpose": TOKEN_PURPOSE,
    }
    norm_aud = _normalize_aud(aud)
    if norm_aud is not None:
        claims["aud"] = norm_aud
    if isinstance(resource, str) and resource.strip():
        claims["resource"] = resource.strip().rstrip("/")
    if extra_claims:
        for k, v in extra_claims.items():
            if k not in claims:
                claims[k] = v
    token = jwt.encode(claims, _secret(), algorithm=ALGORITHM)
    if client is not None:
        _track_attempt_jti(client, clean_attempt, jti, effective_ttl)
    return token


def issue_sub_agent_token(
    parent_token: str,
    *,
    sub_agent_id: str,
    tool_groups: Sequence[str],
    ttl_seconds: int | None = None,
    now: datetime | None = None,
    client: redis.Redis | None = None,
) -> str:
    """Issue a sub-agent Session_Token whose tool_groups and exp do not exceed the parent's."""
    parent = verify_session_token(parent_token, now=now, client=client)
    clean_sub_agent = _require_non_empty(sub_agent_id, "sub_agent_id")
    requested = _normalize_tool_groups(tool_groups)
    allowed = set(parent.tool_groups)
    extra = [group for group in requested if group not in allowed]
    if extra:
        raise AuthorizationError(
            f"requested tool_groups exceed parent scope: {', '.join(extra)}",
            field="tool_groups",
        )

    moment = now or utcnow()
    remaining = parent.exp - int(moment.timestamp())
    if remaining <= 0:
        raise AuthenticationError("parent session token has expired")
    if ttl_seconds is not None:
        if ttl_seconds <= 0:
            raise ValidationFailed("ttl_seconds must be positive", field="ttl_seconds")
        if ttl_seconds > remaining:
            raise AuthorizationError(
                "requested ttl_seconds exceeds parent token expiration",
                field="ttl_seconds",
            )
        effective_ttl = ttl_seconds
    else:
        effective_ttl = remaining

    return issue_session_token(
        agent_id=clean_sub_agent,
        project_id=parent.project_id,
        attempt_id=parent.attempt_id,
        tool_groups=requested,
        attempt_timeout_seconds=effective_ttl,
        now=moment,
        client=client,
    )


def revoke_jti(jti: str, ttl_seconds: int, *, client: redis.Redis | None = None) -> None:
    """Record a revoked token ID in Valkey with a TTL matching its remaining lifetime."""
    clean_jti = _require_non_empty(jti, "jti")
    _valkey(client).set(revoked_key(clean_jti), "1", ex=max(1, int(ttl_seconds)))


def revoke_token(token: str, *, now: datetime | None = None, client: redis.Redis | None = None) -> str:
    """Revoke a Session_Token immediately by storing its jti in Valkey."""
    if not isinstance(token, str) or not token.strip():
        raise AuthenticationError("missing session token")
    try:
        claims = jwt.decode(
            token,
            _secret(),
            algorithms=[ALGORITHM],
            options={"verify_exp": False, "require": ["jti", "exp"]},
        )
    except jwt.PyJWTError as err:
        raise AuthenticationError("invalid session token") from err
    jti = claims.get("jti")
    if not isinstance(jti, str) or not jti.strip():
        raise AuthenticationError("invalid session token jti")
    remaining = int(claims["exp"]) - int((now or utcnow()).timestamp())
    revoke_jti(jti, max(1, remaining), client=client)
    return jti


def revoke_attempt(attempt_id: str, *, ttl_seconds: int = 3600, client: redis.Redis | None = None) -> int:
    """Revoke all tracked Session_Tokens for an Attempt."""
    clean_attempt = _require_non_empty(attempt_id, "attempt_id")
    conn = _valkey(client)
    key = attempt_jtis_key(clean_attempt)
    raw_jtis = conn.smembers(key)
    if not raw_jtis:
        return 0
    ttl = max(1, int(ttl_seconds))
    pipe = conn.pipeline(transaction=True)
    count = 0
    for raw in raw_jtis:
        jti = raw.decode() if isinstance(raw, bytes) else str(raw)
        if jti:
            pipe.set(revoked_key(jti), "1", ex=ttl)
            count += 1
    pipe.delete(key)
    pipe.execute()
    return count


def _parse_claims(raw: dict[str, Any], now: datetime | None) -> SessionClaims:
    if raw.get("purpose") != TOKEN_PURPOSE:
        raise AuthenticationError("invalid session token purpose")
    if now is not None:
        ts = int(now.timestamp())
        if int(raw["iat"]) > ts:
            raise AuthenticationError("session token not yet valid")
        if int(raw["exp"]) <= ts:
            raise AuthenticationError("session token expired")
    groups = raw.get("tool_groups")
    if not isinstance(groups, list) or not all(isinstance(g, str) and g.strip() for g in groups):
        raise AuthenticationError("invalid session token tool_groups")
    for name in ("agent_id", "project_id", "attempt_id", "jti"):
        val = raw.get(name)
        if not isinstance(val, str) or not val.strip():
            raise AuthenticationError(f"invalid session token {name}")
    return SessionClaims(
        agent_id=raw["agent_id"],
        project_id=raw["project_id"],
        attempt_id=raw["attempt_id"],
        tool_groups=tuple(groups),
        jti=raw["jti"],
        iat=int(raw["iat"]),
        exp=int(raw["exp"]),
    )


def verify_session_token(
    token: str | None,
    *,
    now: datetime | None = None,
    client: redis.Redis | None = None,
) -> SessionClaims:
    """Verify signature, expiration, required claims, and Valkey revocation (fail closed)."""
    if not isinstance(token, str) or not token.strip():
        raise AuthenticationError("missing session token")
    decode_options: dict[str, Any] = {"require": list(REQUIRED_CLAIMS)}
    if now is not None:
        decode_options["verify_exp"] = False
        decode_options["verify_iat"] = False
    try:
        raw = jwt.decode(
            token,
            _secret(),
            algorithms=[ALGORITHM],
            options=decode_options,
        )
    except jwt.PyJWTError as err:
        raise AuthenticationError("invalid or expired session token") from err

    claims = _parse_claims(raw, now)
    try:
        is_revoked = bool(_valkey(client).exists(revoked_key(claims.jti)))
    except redis.RedisError as err:
        raise AuthenticationError("token revocation store unavailable", retryable=True) from err
    if is_revoked:
        raise AuthenticationError("session token has been revoked")
    return claims
