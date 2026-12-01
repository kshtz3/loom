"""Egress allowlist tokens and decisions for the sandbox forward proxy (ADR-006, BR-CTR-001.7).

A sandbox is on an internal Docker network and has no route out. Its only way to reach a package
mirror is the egress proxy, and it proves which mirrors its profile allows with a signed token carried
in the proxy credentials. The manager signs the token when it creates the container. The proxy checks
the signature, so a container cannot widen its own list. Pure functions, no network access.
"""
import base64
import hashlib
import hmac
import ipaddress
import re
from collections.abc import Iterable
from urllib.parse import urlunsplit

from lib.exceptions import ValidationFailed

PROXY_SCHEME = "http"
ALLOWED_PORTS = frozenset({80, 443})
SIGNATURE_CHARS = 32
PASSWORD = "x"
CELL_NETWORK_PREFIX = "loom-"
CELL_NETWORK_SEGMENT = "-cell-"
_SAFE_SEGMENT = re.compile(r"[^A-Za-z0-9_.-]+")


def _sanitize_segment(raw: str, label: str) -> str:
    cleaned = _SAFE_SEGMENT.sub("-", raw.strip()).strip("-.")
    if not cleaned:
        raise ValidationFailed(f"{label} must contain at least one alphanumeric character", field="networks")
    return cleaned


def cell_network_name(project_id: str, credential_key_id: str | None = None) -> str:
    """Return the isolated internal Docker network name for a project/credential execution cell.

    Refuses empty project identifiers so callers never silently fall back to a shared network.
    """
    if not isinstance(project_id, str) or not project_id.strip():
        raise ValidationFailed("project_id is required for isolated cell network naming", field="networks")
    project_part = _sanitize_segment(project_id, "project_id")[:40]
    if credential_key_id is not None:
        if not isinstance(credential_key_id, str) or not credential_key_id.strip():
            raise ValidationFailed("credential_key_id must be a non-empty string when provided", field="networks")
        key_digest = hashlib.sha256(credential_key_id.strip().encode()).hexdigest()[:12]
        cell_part = f"{_sanitize_segment(credential_key_id, 'credential_key_id')[:24]}-{key_digest}"
    else:
        cell_part = "default"
    return f"{CELL_NETWORK_PREFIX}{project_part}{CELL_NETWORK_SEGMENT}{cell_part}"


def _sign(secret: str, payload: str) -> str:
    return hmac.new(secret.encode(), payload.encode(), hashlib.sha256).hexdigest()[:SIGNATURE_CHARS]


def make_token(secret: str, mirrors: Iterable[str]) -> str:
    """`base64url(host,host,...).signature`. Safe to place in a proxy URL user name."""
    payload = ",".join(sorted({m.lower() for m in mirrors}))
    encoded = base64.urlsafe_b64encode(payload.encode()).decode().rstrip("=")
    return f"{encoded}.{_sign(secret, payload)}"


def read_token(secret: str, token: str) -> frozenset[str] | None:
    """The mirror set when the signature is valid, otherwise None."""
    encoded, _, signature = token.partition(".")
    try:
        payload = base64.urlsafe_b64decode(encoded + "=" * (-len(encoded) % 4)).decode()
    except ValueError:
        return None
    if not secret or not hmac.compare_digest(signature, _sign(secret, payload)):
        return None
    return frozenset(item for item in payload.split(",") if item)


def proxy_url(host: str, port: int, secret: str, mirrors: Iterable[str]) -> str:
    # The proxy listens only on the internal loom_sandbox network, which has no route out.
    netloc = f"{make_token(secret, mirrors)}:{PASSWORD}@{host}:{port}"
    return urlunsplit((PROXY_SCHEME, netloc, "", "", ""))


def basic_user(header: str | None) -> str:
    """User name of a `Basic` Proxy-Authorization header, or an empty string."""
    scheme, _, value = (header or "").partition(" ")
    if scheme.lower() != "basic":
        return ""
    try:
        return base64.b64decode(value.strip()).decode().partition(":")[0]
    except ValueError:
        return ""


def decide(secret: str, auth_header: str | None, host: str, port: int) -> tuple[int, str]:
    """HTTP status and reason for a request to host:port. 200 means the tunnel may be opened."""
    mirrors = read_token(secret, basic_user(auth_header))
    if mirrors is None:
        return 407, "proxy credentials required"
    if port not in ALLOWED_PORTS:
        return 403, f"port {port} is not allowed"
    if host.lower().rstrip(".") not in mirrors:
        return 403, f"{host} is not a mirror of this profile"
    return 200, "ok"


def is_public_address(address: str) -> bool:
    """False for loopback, private, link-local and other non-global addresses (blocks DNS rebinding to the LAN)."""
    try:
        return ipaddress.ip_address(address).is_global
    except ValueError:
        return False
