"""SSRF guard: address rules, encodings, allowlist, rebinding, redirects, size and time caps."""
import asyncio
import ipaddress

import httpx
import pytest
from hypothesis import given, strategies as st

from loom_common.errors import exception_to_response
from loom_common.ssrf import (
    FetchFailed, FetchLimitExceeded, SsrfBlocked, SsrfPolicy, denied_reason, parse_ip_literal,
    policy_for_endpoints, safe_fetch, validate_target,
)

PUBLIC = "93.184.216.34"


def resolver_for(table: dict[str, list[str]], calls: list[str] | None = None):
    async def resolve(host: str, port: int) -> list[str]:
        if calls is not None:
            calls.append(host)
        if host not in table:
            raise OSError("no such host")
        return table[host]
    return resolve


def serve(handler):
    seen: list[httpx.Request] = []

    async def wrapped(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return await handler(request) if asyncio.iscoroutinefunction(handler) else handler(request)
    return httpx.MockTransport(wrapped), seen


def fetch(url, table=None, handler=None, policy=None, **kwargs):
    transport, seen = serve(handler or (lambda request: httpx.Response(200, content=b"ok")))
    result = asyncio.run(safe_fetch(url, policy=policy, resolver=resolver_for(table or {}),
                                    transport=transport, **kwargs))
    return result, seen


def blocked(url, table=None, policy=None) -> SsrfBlocked:
    with pytest.raises(SsrfBlocked) as caught:
        fetch(url, table, policy=policy)
    return caught.value


@pytest.mark.parametrize("address", [
    "127.0.0.1", "10.1.2.3", "172.16.0.1", "192.168.1.1", "169.254.169.254", "169.254.1.1", "100.100.100.200",
    "168.63.129.16", "0.0.0.0", "100.64.0.1", "224.0.0.1", "::1", "fe80::1", "fc00::1", "fd00:ec2::254",
    "::ffff:127.0.0.1", "::ffff:169.254.169.254", "64:ff9b::7f00:1", "2002:7f00:1::1", "::",
])
def test_denies_internal_addresses(address):
    assert denied_reason(ipaddress.ip_address(address)) is not None


def test_allows_public_addresses():
    assert denied_reason(ipaddress.ip_address(PUBLIC)) is None
    assert denied_reason(ipaddress.ip_address("2606:4700:4700::1111")) is None


@pytest.mark.parametrize("literal", [
    "http://127.0.0.1/", "http://[::1]/", "http://2130706433/", "http://0x7f.0.0.1/", "http://0x7f000001/",
    "http://0177.0.0.1/", "http://127.1/", "http://[::ffff:7f00:1]/", "http://[::ffff:127.0.0.1]/",
    "http://0/", "http://169.254.169.254/latest/meta-data/", "http://2852039166/",
])
def test_ip_encodings_are_blocked_without_dns(literal):
    assert blocked(literal).code == "ssrf_blocked"


@pytest.mark.parametrize("raw", [
    "ftp://example.com/", "file:///etc/passwd", "http://user:pw@example.com/", "http://example.com\\@10.0.0.1/",
    "http://exa mple.com/", "http:///path", "http://999999999999/",
])
def test_rejects_unsafe_urls(raw):
    assert isinstance(blocked(raw, {"example.com": [PUBLIC]}), SsrfBlocked)


def test_parse_ip_literal_handles_names_and_forms():
    assert parse_ip_literal("example.com") is None
    assert str(parse_ip_literal("2130706433")) == "127.0.0.1"
    assert str(parse_ip_literal("[fe80::1%eth0]")) == "fe80::1"


def test_hostname_resolving_to_private_address_is_blocked():
    assert blocked("http://evil.test/", {"evil.test": [PUBLIC, "10.0.0.5"]}).reason == "non_public_address"


def test_public_fetch_connects_to_validated_address_with_original_host():
    result, seen = fetch("https://api.test:8443/v1?q=1", {"api.test": [PUBLIC]})
    assert (result.status, result.body) == (200, b"ok")
    assert seen[0].url.host == PUBLIC
    assert seen[0].headers["host"] == "api.test:8443"
    assert seen[0].extensions["sni_hostname"] == "api.test"


def test_dns_rebinding_cannot_swap_address_after_validation():
    calls: list[str] = []
    table = {"rebind.test": [PUBLIC]}
    transport, seen = serve(lambda request: httpx.Response(200))

    async def run():
        resolver = resolver_for(table, calls)
        result = await safe_fetch("http://rebind.test/", resolver=resolver, transport=transport)
        table["rebind.test"] = ["127.0.0.1"]
        return result
    asyncio.run(run())
    assert calls == ["rebind.test"]
    assert [request.url.host for request in seen] == [PUBLIC]


def test_ipv6_destination_is_pinned_and_host_header_bracketed():
    result, seen = fetch("http://v6.test/", {"v6.test": ["2606:4700:4700::1111"]})
    assert result.status == 200
    assert seen[0].url.host == "2606:4700:4700::1111"
    assert seen[0].headers["host"] == "v6.test"


def test_next_address_is_tried_only_after_connect_error():
    attempts: list[str] = []

    def handler(request):
        attempts.append(request.url.host)
        if request.url.host == PUBLIC:
            raise httpx.ConnectError("refused")
        return httpx.Response(200, content=b"second")
    result, _ = fetch("http://multi.test/", {"multi.test": [PUBLIC, "93.184.216.35"]}, handler)
    assert result.body == b"second" and attempts == [PUBLIC, "93.184.216.35"]


def test_connect_failure_on_every_address_is_a_fetch_failure():
    def handler(request):
        raise httpx.ConnectError("refused")
    with pytest.raises(FetchFailed):
        fetch("http://down.test/", {"down.test": [PUBLIC]}, handler)


def test_unresolvable_host_is_not_reported_as_policy_denial():
    with pytest.raises(FetchFailed) as caught:
        fetch("http://nowhere.test/")
    assert caught.value.retryable and not isinstance(caught.value, SsrfBlocked)


def test_resolver_returning_garbage_or_nothing():
    assert blocked("http://odd.test/", {"odd.test": ["not-an-ip"]}).reason == "invalid_host"
    with pytest.raises(FetchFailed):
        fetch("http://empty.test/", {"empty.test": []})


def test_listed_host_may_use_private_address_but_not_metadata():
    policy = policy_for_endpoints("http://host.docker.internal:11434", "https://integrate.api.test")
    result, seen = fetch("http://host.docker.internal:11434/api/tags", {"host.docker.internal": ["192.168.65.254"]},
                         policy=policy)
    assert result.status == 200 and seen[0].url.host == "192.168.65.254"
    assert blocked("http://host.docker.internal:11434/", {"host.docker.internal": ["169.254.169.254"]},
                   policy).reason == "metadata_address"
    assert blocked("http://host.docker.internal:11434/", {"host.docker.internal": ["169.254.10.1"]},
                   policy).reason == "link_local_address"


def test_allowlist_is_port_specific_and_host_specific():
    policy = policy_for_endpoints("http://host.docker.internal:11434")
    table = {"host.docker.internal": ["192.168.65.254"], "other.test": ["10.0.0.9"]}
    assert blocked("http://host.docker.internal:22/", table, policy).reason == "non_public_address"
    assert blocked("http://other.test:11434/", table, policy).reason == "non_public_address"
    named = SsrfPolicy(allowed_hosts=frozenset({"intranet.test"}))
    assert fetch("http://intranet.test:8080/", {"intranet.test": ["10.0.0.9"]}, policy=named)[0].status == 200


def redirect_to(location: str, status: int = 302):
    return lambda request: (httpx.Response(status, headers={"location": location}) if request.url.host != "10.9.9.9"
                            else httpx.Response(200, content=b"internal"))


def test_redirect_to_private_address_is_blocked_and_never_requested():
    transport, seen = serve(redirect_to("http://10.9.9.9/admin"))
    with pytest.raises(SsrfBlocked) as caught:
        asyncio.run(safe_fetch("http://start.test/", resolver=resolver_for({"start.test": [PUBLIC]}),
                               transport=transport))
    assert caught.value.reason == "non_public_address" and len(seen) == 1


def test_redirect_to_hostname_that_resolves_privately_is_blocked():
    transport, _ = serve(redirect_to("http://inner.test/"))
    table = {"start.test": [PUBLIC], "inner.test": ["127.0.0.1"]}
    with pytest.raises(SsrfBlocked):
        asyncio.run(safe_fetch("http://start.test/", resolver=resolver_for(table), transport=transport))


def test_public_redirect_cannot_reach_listed_internal_host():
    policy = policy_for_endpoints("http://host.docker.internal:11434")
    transport, _ = serve(redirect_to("http://host.docker.internal:11434/api/tags"))
    table = {"start.test": [PUBLIC], "host.docker.internal": ["192.168.65.254"]}
    with pytest.raises(SsrfBlocked):
        asyncio.run(safe_fetch("http://start.test/", policy=policy, resolver=resolver_for(table), transport=transport))


def test_listed_host_redirecting_to_metadata_is_blocked():
    policy = policy_for_endpoints("http://host.docker.internal:11434")
    transport, _ = serve(redirect_to("http://169.254.169.254/latest"))
    with pytest.raises(SsrfBlocked) as caught:
        asyncio.run(safe_fetch("http://host.docker.internal:11434/", policy=policy, transport=transport,
                               resolver=resolver_for({"host.docker.internal": ["192.168.65.254"]})))
    assert caught.value.reason == "metadata_address"


def test_redirect_is_followed_with_relative_location_and_cross_origin_header_strip():
    def handler(request):
        if request.url.path == "/start":
            return httpx.Response(307, headers={"location": "/next"})
        if request.url.path == "/next":
            return httpx.Response(302, headers={"location": "http://b.test/final"})
        return httpx.Response(200, content=request.headers.get("authorization", "none").encode())
    result, seen = fetch("http://a.test/start", {"a.test": [PUBLIC], "b.test": ["93.184.216.36"]}, handler,
                         headers={"authorization": "Bearer x"})
    assert result.redirects == 2 and result.body == b"none" and result.url == "http://b.test/final"
    assert seen[1].headers["authorization"] == "Bearer x"


def test_post_becomes_get_on_303_and_redirect_cap_applies():
    methods: list[str] = []

    def handler(request):
        methods.append(request.method)
        return httpx.Response(303, headers={"location": "/loop"})
    policy = SsrfPolicy(max_redirects=2)
    with pytest.raises(FetchLimitExceeded) as caught:
        fetch("http://loop.test/", {"loop.test": [PUBLIC]}, handler, policy, method="post", content=b"x")
    assert caught.value.reason == "too_many_redirects" and methods == ["POST", "GET", "GET"]


def test_redirect_without_location_is_returned_as_is():
    result, _ = fetch("http://a.test/", {"a.test": [PUBLIC]}, lambda request: httpx.Response(302))
    assert result.status == 302


def test_oversized_declared_and_streamed_bodies_are_rejected():
    policy = SsrfPolicy(max_bytes=10)
    table = {"big.test": [PUBLIC]}
    with pytest.raises(FetchLimitExceeded) as declared:
        fetch("http://big.test/", table, lambda request: httpx.Response(200, content=b"x" * 50), policy)
    assert declared.value.reason == "response_too_large"

    async def chunks():
        for _ in range(5):
            yield b"xxxx"
    with pytest.raises(FetchLimitExceeded) as streamed:
        fetch("http://big.test/", table, lambda request: httpx.Response(200, content=chunks()), policy)
    assert streamed.value.reason == "response_too_large"


def test_slow_response_hits_total_timeout():
    async def slow(request):
        await asyncio.sleep(1)
        return httpx.Response(200)
    with pytest.raises(FetchLimitExceeded) as caught:
        fetch("http://slow.test/", {"slow.test": [PUBLIC]}, slow, SsrfPolicy(total_timeout=0.05))
    assert caught.value.reason == "timeout" and caught.value.retryable


def test_httpx_timeout_and_transport_errors_are_mapped():
    def timing_out(request):
        raise httpx.ReadTimeout("slow")

    def broken(request):
        raise httpx.ReadError("reset")
    with pytest.raises(FetchLimitExceeded):
        fetch("http://t.test/", {"t.test": [PUBLIC]}, timing_out)
    with pytest.raises(FetchFailed):
        fetch("http://t.test/", {"t.test": [PUBLIC]}, broken)


def test_errors_map_to_distinct_envelopes():
    status, body = exception_to_response(blocked("http://127.0.0.1/"))
    assert (status, body["error"]["code"], body["error"]["retryable"]) == (403, "ssrf_blocked", False)
    assert exception_to_response(FetchFailed("x"))[1]["error"]["code"] == "fetch_failed"


def test_validate_target_trust_flag_ignores_allowlist():
    policy = policy_for_endpoints("http://host.docker.internal:11434")
    resolver = resolver_for({"host.docker.internal": ["192.168.65.254"]})
    assert asyncio.run(validate_target("http://host.docker.internal:11434/", policy, resolver)).listed
    with pytest.raises(SsrfBlocked):
        asyncio.run(validate_target("http://host.docker.internal:11434/", policy, resolver, trust_listed=False))


@given(st.ip_addresses(v=4).filter(lambda ip: not ip.is_global))
def test_property_every_non_public_ipv4_is_denied_in_all_encodings(ip):
    assert denied_reason(ip) is not None
    assert denied_reason(ipaddress.IPv6Address(f"::ffff:{ip}")) is not None
    assert parse_ip_literal(str(int(ip))) == ip
    assert parse_ip_literal(hex(int(ip))) == ip


@given(st.ip_addresses(v=4))
def test_property_listing_never_unblocks_link_local_or_metadata(ip):
    if ip.is_link_local or ip.is_unspecified or ip.is_multicast:
        assert denied_reason(ip, allow_internal=True) is not None


def test_system_resolver_blocks_localhost_by_name():
    transport = httpx.MockTransport(lambda request: httpx.Response(200))
    with pytest.raises(SsrfBlocked):
        asyncio.run(safe_fetch("http://localhost/", transport=transport))
