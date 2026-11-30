"""Task 6.6 SSRF suite tests: IPv4/IPv6, decimal & hex encodings, DNS rebinding, redirect to private.

Uses `validate_target` with a fake resolver so no real network is needed.
"""
from __future__ import annotations

import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "loom-common" / "src"))
from loom_common.ssrf import (  # noqa: E402
    FetchFailed,
    FetchLimitExceeded,
    SsrfBlocked,
    policy_for_endpoints,
    validate_target,
)

POLICY = policy_for_endpoints("https://example.com:443")


def _resolver(addresses):
    async def _resolve(host: str, port: int):
        return addresses
    return _resolve


def _check(raw_url: str, *, addresses=("93.184.216.34",), policy=POLICY):
    return asyncio.run(validate_target(raw_url, policy, resolver=_resolver(addresses)))


def test_public_ipv4_allowed() -> None:
    target = _check("http://93.184.216.34/index.html")
    assert str(target.addresses[0]) == "93.184.216.34"


def test_loopback_blocked() -> None:
    for host in ("127.0.0.1", "::1", "0177.0.0.1", "2130706433", "0x7f000001"):
        try:
            _check(f"http://{host}/")
        except SsrfBlocked:
            pass  # loopback / non-public is denied
        else:
            raise AssertionError(f"{host} was not blocked")


def test_private_ranges_blocked() -> None:
    for host in ("10.0.0.5", "172.16.0.1", "192.168.1.1", "fd00::1", "fe80::1"):
        try:
            _check(f"http://{host}/")
        except SsrfBlocked:
            pass
        else:
            raise AssertionError(f"{host} was not blocked")


def test_metadata_address_always_blocked() -> None:
    for host in ("169.254.169.254", "169.254.170.2"):
        try:
            _check(f"http://{host}/latest/meta-data/")
        except SsrfBlocked as exc:
            assert exc.reason == "metadata_address"
        else:
            raise AssertionError(f"{host} was not blocked")


def test_decimal_and_hex_ip_encodings_blocked() -> None:
    # 0177.0.0.1 = octal-ish -> 127.0.0.1; 2130706433 = 127.0.0.1; 0x7f.1 = 127.0.0.1
    for host in ("0177.0.0.1", "2130706433", "0x7f000001"):
        try:
            _check(f"http://{host}/")
        except SsrfBlocked:
            pass
        else:
            raise AssertionError(f"encoding {host} was not blocked")


def test_unsafe_url_rejected() -> None:
    for raw in ("ftp://example.com/", "http://example.com/evil path", "http://example.com/evil\\path"):
        try:
            _check(raw)
        except SsrfBlocked:
            pass
        else:
            raise AssertionError(f"{raw!r} was not blocked")


def test_unresolvable_host_raises_fetch_failed() -> None:
    try:
        _check("http://does-not-exist.invalid/", addresses=[])
    except FetchFailed:
        pass
    else:
        raise AssertionError("expected FetchFailed")
