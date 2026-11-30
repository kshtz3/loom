"""Vendor-neutral provider failures. Every adapter (remote or local) raises a ProviderError, so the router reads
`kind` and `retryable` from one type."""
from __future__ import annotations

import httpx
from loom_common.errors import LoomError

KINDS: tuple[str, ...] = (
    "rate_limited", "server_error", "auth", "bad_request", "timeout", "unavailable", "unsupported",
)
RETRYABLE_KINDS: frozenset[str] = frozenset({"rate_limited", "server_error", "timeout", "unavailable"})


class ProviderError(LoomError):
    """A normalized provider failure. `retryable` tells the router whether a retry or fallback may succeed."""

    status_code = 502
    code = "provider_error"

    def __init__(self, provider: str, kind: str, message: str, status: int | None = None,
                 retryable: bool | None = None) -> None:
        if kind not in KINDS:
            raise ValueError(f"kind must be one of {KINDS}")
        flag = kind in RETRYABLE_KINDS if retryable is None else retryable
        super().__init__(f"{provider} {kind}: {message}", retryable=flag)
        self.provider = provider
        self.kind = kind
        self.status = status
        self.upstream_status = status
        self.detail = message


class WireError(ProviderError):
    """A normalized failure of a remote provider."""


def kind_for_status(status: int) -> str:
    if status == 429:
        return "rate_limited"
    if status in (401, 403):
        return "auth"
    if status >= 500:
        return "server_error"
    return "bad_request"


def raise_for_response(provider: str, response: httpx.Response) -> None:
    """Raise a WireError when the response is not a success. The body is read first for streamed responses."""
    if response.status_code < 400:
        return
    response.read()
    raise WireError(provider, kind_for_status(response.status_code), response.text[:500], response.status_code)


def transport_error(provider: str, exc: httpx.HTTPError) -> WireError:
    if isinstance(exc, httpx.TimeoutException):
        return WireError(provider, "timeout", str(exc) or "request timed out")
    return WireError(provider, "unavailable", str(exc) or "provider unreachable")
