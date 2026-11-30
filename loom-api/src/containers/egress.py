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
from collections.abc import Iterable
from urllib.parse import urlunsplit

PROXY_SCHEME = "http"
ALLOWED_PORTS = frozenset({80, 443})
SIGNATURE_CHARS = 32
PASSWORD = "x"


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
