"""SSRF guard: every outbound fetch resolves, validates and pins the destination (BR-INJ-001.3, .4, .6).

Rules applied to every hop of a request, including each redirect:
- Only http and https URLs without credentials, backslashes or control characters.
- The host is resolved once (numeric forms such as 2130706433, 0x7f.1 and 0177.0.0.1 are parsed as IP
  literals, never sent to DNS). Every resolved address must pass the deny rules.
- The connection goes to the validated address itself, with the original Host header and TLS server
  name. A second DNS lookup never happens, which defeats DNS rebinding.
- Redirects are followed manually, capped, and re-validated; credentials are dropped on a change of origin.
- The response body, total time and redirect count are capped.

Deny rules: any non-public address (loopback, private, shared, reserved, multicast, unspecified), link-local
addresses, cloud metadata addresses, IPv4-mapped and transition forms that embed an IPv4 address.

Allowlist: a project or deployment policy may name a host (or host:port), such as `host.docker.internal:11434`
for Ollama. A listed host may resolve to loopback or private addresses, but never to link-local, metadata,
unspecified or multicast addresses. The exemption applies to a redirect hop only when the first host in the
chain was listed too, so a public page cannot bounce the gateway onto an internal service.
"""
import asyncio
import ipaddress
import re
import socket
from collections.abc import Awaitable, Callable, Iterable, Mapping
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urljoin

import httpx

from loom_common.errors import LoomError

IPAddress = ipaddress.IPv4Address | ipaddress.IPv6Address
Resolver = Callable[[str, int], Awaitable[list[str]]]

_METADATA_ADDRESSES = frozenset(ipaddress.ip_address(item) for item in (
    "169.254.169.254", "169.254.170.2", "100.100.100.200", "168.63.129.16", "192.0.0.192",  # NOSONAR S1313: deny-list of cloud metadata addresses, never connected to
    "fd00:ec2::254", "fd00:ec2::23",  # NOSONAR S1313: deny-list of cloud metadata addresses, never connected to
))
_EMBEDDING_NETWORKS = tuple(ipaddress.ip_network(item) for item in (
    "::/96", "64:ff9b::/96", "64:ff9b:1::/48", "2002::/16", "2001::/32",
))
_NUMERIC_HOST = re.compile(r"(0[xX][0-9a-fA-F]+|\d+)(\.(0[xX][0-9a-fA-F]+|\d+)){0,3}")
_UNSAFE_URL_CHARS = re.compile(r"[\\\x00-\x20\x7f]")
_REDIRECT_STATUSES = frozenset({301, 302, 303, 307, 308})
_CROSS_ORIGIN_STRIPPED = ("authorization", "cookie", "proxy-authorization")
_BODY_HEADERS = ("content-length", "content-type", "content-encoding", "transfer-encoding")
_DEFAULT_PORTS = {"http": 80, "https": 443}


class SsrfBlocked(LoomError):
    """The destination is denied by policy. Distinct from a transient network failure."""
    status_code = 403
    code = "ssrf_blocked"

    def __init__(self, message: str, reason: str) -> None:
        super().__init__(message, retryable=False)
        self.reason = reason


class FetchLimitExceeded(LoomError):
    """A redirect, size or time cap was hit."""
    status_code = 502
    code = "fetch_limit_exceeded"

    def __init__(self, message: str, reason: str) -> None:
        super().__init__(message, retryable=reason == "timeout")
        self.reason = reason


class FetchFailed(LoomError):
    """The destination passed policy but could not be reached or resolved."""
    status_code = 502
    code = "fetch_failed"
    retryable = True


@dataclass(frozen=True)
class SsrfPolicy:
    """Limits and the allowlist for one fetch. Entries are `host` or `host:port`, lowercase."""
    allowed_hosts: frozenset[str] = field(default_factory=frozenset)
    max_redirects: int = 3
    max_bytes: int = 5 * 1024 * 1024
    total_timeout: float = 15.0
    connect_timeout: float = 5.0

    def lists(self, host: str, port: int) -> bool:
        return host in self.allowed_hosts or f"{host}:{port}" in self.allowed_hosts


def policy_for_endpoints(*endpoint_urls: str, extra_hosts: Iterable[str] = (), **limits: Any) -> SsrfPolicy:
    """Build a policy that allows the hosts of configured endpoints, such as Ollama and provider APIs."""
    entries = set()
    for raw in endpoint_urls:
        parsed = httpx.URL(raw)
        host = parsed.host.lower().rstrip(".")
        port = parsed.port or _DEFAULT_PORTS.get(parsed.scheme, 0)
        if host and port:
            entries.add(f"{host}:{port}")
    entries.update(item.lower().rstrip(".") for item in extra_hosts)
    return SsrfPolicy(allowed_hosts=frozenset(entries), **limits)


def parse_ip_literal(host: str) -> IPAddress | None:
    """Return the address when host is an IP literal in any accepted encoding, else None."""
    candidate = host.strip("[]").split("%", 1)[0]
    try:
        return ipaddress.ip_address(candidate)
    except ValueError:
        pass
    if _NUMERIC_HOST.fullmatch(candidate):
        try:
            return ipaddress.IPv4Address(socket.inet_aton(candidate))
        except OSError:
            raise SsrfBlocked(f"Host {host} is not a valid address", "invalid_host") from None
    return None


def _unwrap(ip: IPAddress) -> IPAddress:
    mapped = getattr(ip, "ipv4_mapped", None)
    return mapped if mapped is not None else ip


def always_denied_reason(ip: IPAddress) -> str | None:
    """Reasons that no allowlist can override."""
    ip = _unwrap(ip)
    if ip in _METADATA_ADDRESSES:
        return "metadata_address"
    if ip.is_link_local:
        return "link_local_address"
    if ip.is_unspecified or ip.is_multicast:
        return "unspecified_or_multicast_address"
    if ip.version == 6 and not ip.is_loopback and any(ip in network for network in _EMBEDDING_NETWORKS):
        return "embedded_ipv4_address"
    return None


def denied_reason(ip: IPAddress, allow_internal: bool = False) -> str | None:
    """Return why an address is denied, or None when it may be contacted."""
    fixed = always_denied_reason(ip)
    if fixed or allow_internal:
        return fixed
    return None if _unwrap(ip).is_global else "non_public_address"


async def system_resolver(host: str, port: int) -> list[str]:
    infos = await asyncio.get_running_loop().getaddrinfo(host, port, type=socket.SOCK_STREAM)
    return list(dict.fromkeys(info[4][0] for info in infos))


@dataclass(frozen=True)
class Target:
    """A validated destination: the URL, the host as the caller named it, and addresses safe to connect to."""
    url: httpx.URL
    host: str
    port: int
    addresses: tuple[IPAddress, ...]
    listed: bool


def _parse_url(raw: str) -> tuple[httpx.URL, str, int]:
    if _UNSAFE_URL_CHARS.search(raw):
        raise SsrfBlocked("URL contains unsafe characters", "invalid_url")
    try:
        url = httpx.URL(raw)
    except httpx.InvalidURL:
        raise SsrfBlocked("URL is not valid", "invalid_url") from None
    if url.scheme not in _DEFAULT_PORTS or not url.host:
        raise SsrfBlocked("Only http and https URLs with a host are allowed", "invalid_scheme")
    if url.userinfo:
        raise SsrfBlocked("URLs with embedded credentials are not allowed", "invalid_url")
    return url, url.host.lower().rstrip("."), url.port or _DEFAULT_PORTS[url.scheme]


async def validate_target(raw_url: str, policy: SsrfPolicy, resolver: Resolver = system_resolver,
                          trust_listed: bool = True) -> Target:
    """Resolve once and require every address to pass. Raises SsrfBlocked or FetchFailed."""
    url, host, port = _parse_url(raw_url)
    listed = trust_listed and policy.lists(host, port)
    literal = parse_ip_literal(host)
    if literal is not None:
        addresses = [literal]
    else:
        try:
            names = await resolver(host, port)
        except OSError:
            raise FetchFailed(f"Could not resolve host {host}") from None
        addresses = [_parse_resolved(name, host) for name in names]
    if not addresses:
        raise FetchFailed(f"Host {host} has no addresses")
    for address in addresses:
        reason = denied_reason(address, allow_internal=listed)
        if reason:
            raise SsrfBlocked(f"Outbound request to {host} was blocked ({reason})", reason)
    return Target(url, host, port, tuple(addresses), listed)


def _parse_resolved(name: str, host: str) -> IPAddress:
    try:
        return ipaddress.ip_address(name.split("%", 1)[0])
    except ValueError:
        raise SsrfBlocked(f"Host {host} resolved to an invalid address", "invalid_host") from None


@dataclass(frozen=True)
class FetchResult:
    status: int
    headers: httpx.Headers
    body: bytes
    url: str
    redirects: int


async def _read_limited(response: httpx.Response, max_bytes: int) -> bytes:
    declared = response.headers.get("content-length", "")
    if declared.isdigit() and int(declared) > max_bytes:
        raise FetchLimitExceeded("Response is larger than the allowed size", "response_too_large")
    chunks, total = [], 0
    async for chunk in response.aiter_bytes():
        total += len(chunk)
        if total > max_bytes:
            raise FetchLimitExceeded("Response is larger than the allowed size", "response_too_large")
        chunks.append(chunk)
    return b"".join(chunks)


def _host_header(target: Target) -> str:
    name = f"[{target.host}]" if ":" in target.host else target.host
    default = _DEFAULT_PORTS[target.url.scheme]
    return name if target.port == default else f"{name}:{target.port}"


async def _send_pinned(client: httpx.AsyncClient, target: Target, method: str, headers: Mapping[str, str],
                       content: bytes | None, max_bytes: int) -> tuple[int, httpx.Headers, bytes]:
    """Connect to a validated address; try the next one only when the connection itself fails."""
    literal = parse_ip_literal(target.host) is not None
    failure: Exception | None = None
    for address in target.addresses:
        request = client.build_request(
            method, target.url.copy_with(host=str(address)), content=content,
            headers={**headers, "Host": _host_header(target)},
            extensions={} if literal else {"sni_hostname": target.host})
        try:
            response = await client.send(request, stream=True)
        except httpx.ConnectError as exc:
            failure = exc
            continue
        try:
            return response.status_code, response.headers, await _read_limited(response, max_bytes)
        finally:
            await response.aclose()
    raise FetchFailed(f"Could not connect to {target.host}") from failure


def _next_hop(status: int, method: str, headers: dict[str, str], content: bytes | None,
              current: str, location: str) -> tuple[str, str, dict[str, str], bytes | None]:
    nxt = urljoin(current, location)
    if status == 303 or (status in (301, 302) and method == "POST"):
        method, content = ("HEAD" if method == "HEAD" else "GET"), None
        headers = {k: v for k, v in headers.items() if k.lower() not in _BODY_HEADERS}
    if httpx.URL(nxt).netloc != httpx.URL(current).netloc or httpx.URL(nxt).scheme != httpx.URL(current).scheme:
        headers = {k: v for k, v in headers.items() if k.lower() not in _CROSS_ORIGIN_STRIPPED}
    return nxt, method, headers, content


async def _follow(url: str, policy: SsrfPolicy, method: str, headers: dict[str, str], content: bytes | None,
                  resolver: Resolver, transport: httpx.AsyncBaseTransport | None) -> FetchResult:
    timeout = httpx.Timeout(policy.total_timeout, connect=policy.connect_timeout)
    first_listed, current = False, url
    async with httpx.AsyncClient(transport=transport, timeout=timeout, follow_redirects=False,
                                 trust_env=False) as client:
        for hop in range(policy.max_redirects + 1):
            target = await validate_target(current, policy, resolver, trust_listed=(hop == 0 or first_listed))
            first_listed = target.listed if hop == 0 else first_listed
            status, response_headers, body = await _send_pinned(
                client, target, method, headers, content, policy.max_bytes)
            location = response_headers.get("location")
            if status not in _REDIRECT_STATUSES or not location:
                return FetchResult(status, response_headers, body, current, hop)
            current, method, headers, content = _next_hop(status, method, headers, content, current, location)
    raise FetchLimitExceeded("Too many redirects", "too_many_redirects")


async def safe_fetch(url: str, *, policy: SsrfPolicy | None = None, method: str = "GET",
                     headers: Mapping[str, str] | None = None, content: bytes | None = None,
                     resolver: Resolver = system_resolver,
                     transport: httpx.AsyncBaseTransport | None = None) -> FetchResult:
    """Fetch a URL under the SSRF policy. Raises SsrfBlocked, FetchLimitExceeded or FetchFailed."""
    active = policy or SsrfPolicy()
    try:
        async with asyncio.timeout(active.total_timeout):
            return await _follow(url, active, method.upper(), dict(headers or {}), content, resolver, transport)
    except (TimeoutError, httpx.TimeoutException):
        raise FetchLimitExceeded("The request timed out", "timeout") from None
    except httpx.HTTPError as exc:
        raise FetchFailed(f"The request failed: {type(exc).__name__}") from None
