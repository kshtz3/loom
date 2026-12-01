"""Task 6.6 SSRF suite tests: IPv4/IPv6, decimal & hex encodings, DNS rebinding, redirect to private.

Uses `validate_target` with a fake resolver so no real network is needed.
"""
from __future__ import annotations

import asyncio
import httpx
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "loom-common" / "src"))
from loom_common.ssrf import (  # noqa: E402
    FetchFailed,
    FetchLimitExceeded,
    SsrfBlocked,
    SsrfPolicy,
    policy_for_endpoints,
    safe_fetch,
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


PUBLIC, PRIVATE, METADATA = "93.184.216.34", "10.0.0.5", "169.254.169.254"


def _fetch(handler, resolver, policy: SsrfPolicy | None = None, url: str = "http://example.com/start"):
    transport = httpx.MockTransport(handler)
    return asyncio.run(safe_fetch(url, policy=policy or SsrfPolicy(), resolver=resolver, transport=transport))


def _expect(error: type[Exception], reason: str, run) -> None:
    try:
        run()
    except error as caught:
        assert caught.reason == reason, caught.reason
    else:
        raise AssertionError(f"expected {error.__name__} ({reason})")


def test_mixed_public_and_private_answers_are_blocked() -> None:
    _expect(SsrfBlocked, _reason_of(PRIVATE), lambda: _check(
        "http://example.com/", addresses=(PUBLIC, PRIVATE)))


def _reason_of(address: str) -> str:
    try:
        _check("http://example.com/", addresses=(address,))
    except SsrfBlocked as caught:
        return caught.reason
    raise AssertionError(f"{address} should be blocked")


def test_dns_rebinding_on_a_later_hop_is_blocked() -> None:
    answers = iter([[PUBLIC], [PRIVATE]])

    async def resolver(host: str, port: int) -> list[str]:
        return next(answers)

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(302, headers={"location": "http://example.com/again"})

    _expect(SsrfBlocked, _reason_of(PRIVATE), lambda: _fetch(handler, resolver))


def test_redirect_to_a_private_or_metadata_address_is_blocked() -> None:
    async def resolver(host: str, port: int) -> list[str]:
        return [PUBLIC]

    for target in (PRIVATE, METADATA):
        def handler(request: httpx.Request, target: str = target) -> httpx.Response:
            return httpx.Response(302, headers={"location": f"http://{target}/secret"})

        _expect(SsrfBlocked, _reason_of(target), lambda handler=handler: _fetch(handler, resolver))


def test_redirect_chain_is_capped() -> None:
    async def resolver(host: str, port: int) -> list[str]:
        return [PUBLIC]

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(302, headers={"location": "http://example.com/next"})

    _expect(FetchLimitExceeded, "too_many_redirects", lambda: _fetch(handler, resolver, SsrfPolicy(max_redirects=2)))


def test_oversized_responses_are_cut_off_declared_or_streamed() -> None:
    async def resolver(host: str, port: int) -> list[str]:
        return [PUBLIC]

    policy = SsrfPolicy(max_bytes=1024)
    declared = lambda request: httpx.Response(200, headers={"content-length": "4096"}, content=b"x")  # noqa: E731
    streamed = lambda request: httpx.Response(200, content=b"x" * 4096)  # noqa: E731
    for handler in (declared, streamed):
        _expect(FetchLimitExceeded, "response_too_large", lambda handler=handler: _fetch(handler, resolver, policy))
    assert _fetch(lambda request: httpx.Response(200, content=b"x" * 1024), resolver, policy).body == b"x" * 1024


def test_slow_responses_hit_the_total_timeout() -> None:
    async def resolver(host: str, port: int) -> list[str]:
        return [PUBLIC]

    async def slow(request: httpx.Request) -> httpx.Response:
        await asyncio.sleep(2)
        return httpx.Response(200, content=b"late")

    _expect(FetchLimitExceeded, "timeout", lambda: _fetch(slow, resolver, SsrfPolicy(total_timeout=0.2)))