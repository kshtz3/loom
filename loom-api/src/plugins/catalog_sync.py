"""Safe remote plugin catalog URL validation (SSRF guard for 15.1b)."""
from __future__ import annotations

import ipaddress
from urllib.parse import urlparse

DEFAULT_ALLOWED_CATALOG_HOSTS: frozenset[str] = frozenset({
    "open-vsx.org",
    "raw.githubusercontent.com",
    "plugins.loom.dev",
})


class CatalogUrlError(ValueError):
    """Raised when a remote plugin catalog URL violates SSRF or TLS rules."""


def validate_catalog_url(
    url: str,
    *,
    allowed_hosts: frozenset[str] = DEFAULT_ALLOWED_CATALOG_HOSTS,
) -> str:
    """Require HTTPS, no embedded creds, no literal IP/loopback, and an allowlisted host."""
    raw = url.strip()
    parsed = urlparse(raw)
    if parsed.scheme != "https":
        raise CatalogUrlError("remote plugin catalog URL must use https")
    if parsed.username or parsed.password:
        raise CatalogUrlError("remote plugin catalog URL must not contain embedded credentials")
    host = (parsed.hostname or "").lower()
    if not host:
        raise CatalogUrlError("remote plugin catalog URL is missing hostname")
    try:
        ipaddress.ip_address(host)
    except ValueError:
        pass
    else:
        raise CatalogUrlError("literal IP addresses are not permitted for plugin catalogs")
    if host not in {h.lower() for h in allowed_hosts}:
        raise CatalogUrlError(f"host '{host}' is not in the allowed plugin catalog allowlist")
    return raw
