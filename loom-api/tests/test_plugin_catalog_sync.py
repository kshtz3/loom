"""Unit tests for SSRF-hardened remote plugin catalog URL validation (15.1b)."""
from __future__ import annotations

import httpx
import pytest

from plugins.catalog_sync import CatalogUrlError, fetch_remote_catalog, validate_catalog_url


def test_validate_catalog_url_accepts_allowlisted_https() -> None:
    url = "https://open-vsx.org/api/v1/extensions.json"
    assert validate_catalog_url(url) == url


@pytest.mark.parametrize("bad_url", [
    "http://open-vsx.org/catalog.json",
    "https://user:pass@open-vsx.org/catalog.json",
    "https://169.254.169.254/latest/meta-data/",
    "https://127.0.0.1/catalog.json",
    "https://evil.example/catalog.json",
])
def test_validate_catalog_url_rejects_unsafe_urls(bad_url: str) -> None:
    with pytest.raises(CatalogUrlError):
        validate_catalog_url(bad_url)


def test_fetch_remote_catalog_disables_redirects_and_parses_manifests() -> None:
    captured: dict[str, object] = {}

    def fake_get(url: str, *, timeout: float, follow_redirects: bool) -> httpx.Response:
        captured["url"] = url
        captured["follow_redirects"] = follow_redirects
        return httpx.Response(200, json={"manifests": [{"name": "demo", "version": "1.0.0"}]})

    items = fetch_remote_catalog("https://open-vsx.org/catalog.json", getter=fake_get)
    assert captured["follow_redirects"] is False
    assert items == [{"name": "demo", "version": "1.0.0"}]

    def fake_redirect(url: str, *, timeout: float, follow_redirects: bool) -> httpx.Response:
        return httpx.Response(302, headers={"Location": "https://evil.example/x"})

    with pytest.raises(CatalogUrlError, match="HTTP 302"):
        fetch_remote_catalog("https://open-vsx.org/catalog.json", getter=fake_redirect)
