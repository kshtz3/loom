"""Out-of-band caller verification for Gatehouse: container network origin and signed Session Token."""
from __future__ import annotations

import base64
import hashlib
import hmac
import ipaddress
import json
import time
from dataclasses import dataclass

from loom_common.errors import LoomError

DEFAULT_ALLOWED_CIDRS: tuple[str, ...] = (
    "127.0.0.0/8",
    "::1/128",
    "10.0.0.0/8",
    "172.16.0.0/12",
    "192.168.0.0/16",
    "fc00::/7",
)


class GatehouseDenied(LoomError):
    """Caller failed out-of-band origin or session token verification."""

    status_code = 403
    code = "gatehouse_denied"

    def __init__(self, message: str) -> None:
        super().__init__(message, retryable=False)


@dataclass(frozen=True)
class VerifiedCaller:
    """Identity extracted from a verified Session Token and network origin."""

    subject: str
    project_id: str | None = None
    agent_id: str | None = None
    source_ip: str | None = None


def _b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64url_decode(text: str) -> bytes:
    padding = "=" * (-len(text) % 4)
    return base64.urlsafe_b64decode(text + padding)


def sign_session_token(payload: dict[str, object], signing_key: str) -> str:
    """Create an HMAC-SHA256 signed session token for tests and internal callers."""
    if not signing_key:
        raise ValueError("signing_key must not be empty")
    raw = json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
    body = _b64url_encode(raw)
    sig = hmac.new(signing_key.encode("utf-8"), body.encode("ascii"), hashlib.sha256).digest()
    return f"{body}.{_b64url_encode(sig)}"


def verify_origin(source_ip: str | None, allowed_cidrs: tuple[str, ...] = DEFAULT_ALLOWED_CIDRS) -> None:
    """Verify that `source_ip` belongs to an allowed container or loopback network."""
    if not source_ip:
        raise GatehouseDenied("missing caller network origin")
    try:
        addr = ipaddress.ip_address(source_ip.strip())
    except ValueError as exc:
        raise GatehouseDenied("invalid caller network origin") from exc
    for cidr in allowed_cidrs:
        if addr in ipaddress.ip_network(cidr, strict=False):
            return
    raise GatehouseDenied("caller network origin is not in allowed container subnets")


def verify_session_token(
    token: str | None,
    signing_key: str,
    *,
    now: float | None = None,
    expected_project_id: str | None = None,
) -> VerifiedCaller:
    """Verify an HMAC-SHA256 signed Session Token (`payload_b64.sig_b64`) fail-closed."""
    if not signing_key:
        raise GatehouseDenied("session token signing key is not configured")
    if not token or "." not in token:
        raise GatehouseDenied("missing or malformed session token")
    body, sig_part = token.split(".", 1)
    expected_sig = hmac.new(signing_key.encode("utf-8"), body.encode("ascii"), hashlib.sha256).digest()
    try:
        actual_sig = _b64url_decode(sig_part)
    except ValueError as exc:
        raise GatehouseDenied("malformed session token signature") from exc
    if not hmac.compare_digest(actual_sig, expected_sig):
        raise GatehouseDenied("invalid session token signature")
    payload = _decode_payload(body)
    _check_expiry(payload, now=now)
    project_id = _opt_str(payload.get("project_id"))
    if expected_project_id and project_id and project_id != expected_project_id:
        raise GatehouseDenied("session token project mismatch")
    subject = _opt_str(payload.get("sub")) or _opt_str(payload.get("agent_id")) or "unknown"
    return VerifiedCaller(subject=subject, project_id=project_id, agent_id=_opt_str(payload.get("agent_id")))


def _decode_payload(body: str) -> dict[str, object]:
    try:
        parsed = json.loads(_b64url_decode(body).decode("utf-8"))
    except (ValueError, UnicodeDecodeError) as exc:
        raise GatehouseDenied("malformed session token payload") from exc
    if not isinstance(parsed, dict):
        raise GatehouseDenied("session token payload must be a JSON object")
    return parsed


def _check_expiry(payload: dict[str, object], *, now: float | None) -> None:
    exp = payload.get("exp")
    if exp is None:
        return
    if not isinstance(exp, (int, float)):
        raise GatehouseDenied("invalid session token expiration")
    current = time.time() if now is None else now
    if current >= float(exp):
        raise GatehouseDenied("session token expired")


def _opt_str(value: object) -> str | None:
    return value if isinstance(value, str) and value else None


def verify_caller(
    *,
    source_ip: str | None,
    session_token: str | None,
    signing_key: str,
    allowed_cidrs: tuple[str, ...] = DEFAULT_ALLOWED_CIDRS,
    expected_project_id: str | None = None,
    now: float | None = None,
) -> VerifiedCaller:
    """Run both network origin and signed Session Token checks out of band."""
    verify_origin(source_ip, allowed_cidrs)
    caller = verify_session_token(
        session_token,
        signing_key,
        now=now,
        expected_project_id=expected_project_id,
    )
    return VerifiedCaller(
        subject=caller.subject,
        project_id=caller.project_id,
        agent_id=caller.agent_id,
        source_ip=source_ip,
    )
