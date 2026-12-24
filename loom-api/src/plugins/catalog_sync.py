"""Safe remote plugin catalog URL validation (SSRF guard for 15.1b)."""
from __future__ import annotations

import ipaddress
from collections.abc import Callable
from typing import Any
from urllib.parse import urlparse

import httpx

MAX_CATALOG_BYTES = 1_048_576  # 1 MiB cap for remote plugin catalog JSON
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


def fetch_remote_catalog(
    url: str,
    *,
    allowed_hosts: frozenset[str] = DEFAULT_ALLOWED_CATALOG_HOSTS,
    timeout_seconds: float = 10.0,
    getter: Callable[..., httpx.Response] | None = None,
) -> list[dict[str, Any]]:
    """Fetch a remote JSON catalog of signed plugin manifests without following redirects."""
    safe_url = validate_catalog_url(url, allowed_hosts=allowed_hosts)
    http_get = getter or httpx.get
    resp = http_get(safe_url, timeout=timeout_seconds, follow_redirects=False)
    if resp.status_code != 200:
        raise CatalogUrlError(f"catalog fetch failed with HTTP {resp.status_code}")
    raw_bytes = resp.content
    if len(raw_bytes) > MAX_CATALOG_BYTES:
        raise CatalogUrlError(f"catalog payload exceeds {MAX_CATALOG_BYTES} bytes")
    data = resp.json()
    manifests = data.get("manifests") if isinstance(data, dict) else data
    if not isinstance(manifests, list):
        raise CatalogUrlError("catalog payload must be a JSON list or {'manifests': [...]}")
    return [item for item in manifests if isinstance(item, dict)]
