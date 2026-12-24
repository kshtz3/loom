"""Unit tests for SSRF-hardened remote plugin catalog URL validation (15.1b)."""
from __future__ import annotations

import pytest

from plugins.catalog_sync import CatalogUrlError, validate_catalog_url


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
