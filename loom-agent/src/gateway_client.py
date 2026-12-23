"""Client for loom-gateway `/v1/complete`. Models are reached only here, and only with the Session_Token.

The gateway resolves provider credentials server-side, so the agent never holds or sees one.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from runtime.http import Unreachable, check_url, make_traceparent, post_json
from runtime.stop import AuthRejected, StopRequested, is_auth_reply, is_stop_reply


class GatewayError(Exception):
    """The gateway could not complete the call."""

    def __init__(self, message: str, retryable: bool = False, misconfigured: bool = False) -> None:
        super().__init__(message)
        self.retryable = retryable
        self.misconfigured = misconfigured


@dataclass(frozen=True)
class Completion:
    content: str
    model: str
    finish_reason: str | None
    reasoning: str = ""
    usage: dict[str, Any] | None = None
    latency_ms: float | None = None
    route: dict[str, Any] | None = None


class GatewayClient:
    def __init__(self, base_url: str, token: str, role: str, timeout: float = 120.0,
                 attribution: dict[str, str] | None = None, traceparent: str | None = None) -> None:
        self._url = check_url(f"{base_url.rstrip('/')}/v1/complete")
        self._token = token
        self._role = role
        self._timeout = timeout
        self.attribution = dict(attribution or {})
        self.traceparent = make_traceparent(traceparent)

    def complete(self, messages: list[dict[str, str]], max_tokens: int | None = None) -> Completion:
        body: dict[str, Any] = {"role": self._role, "messages": messages, **self.attribution}
        if max_tokens:
            body["max_tokens"] = max_tokens
        headers = {"traceparent": make_traceparent(self.traceparent)}
        try:
            reply = post_json(self._url, body, self._token, self._timeout, headers)
        except Unreachable as err:
            raise GatewayError(f"loom-gateway unreachable: {err}", retryable=True) from None
        data = reply.json()
        error = data.get("error") if isinstance(data, dict) and isinstance(data.get("error"), dict) else {}
        if is_auth_reply(reply.status, str(error.get("code", ""))):
            raise AuthRejected(str(error.get("code") or f"http {reply.status}"))
        if is_stop_reply(reply.status, str(error.get("code", ""))):
            raise StopRequested(str(error.get("code") or f"http {reply.status}"))
        if 300 <= reply.status < 400:
            where = reply.headers.get("location", "elsewhere")
            raise GatewayError(f"loom-gateway redirected to {where}; check LOOM_GATEWAY_URL", misconfigured=True)
        if reply.status >= 400 or not isinstance(data, dict) or "content" not in data:
            message = str(error.get("message") or f"http {reply.status}")
            raise GatewayError(message, bool(error.get("retryable")) or reply.status >= 500)
        usage = data.get("usage") if isinstance(data.get("usage"), dict) else None
        raw_latency = data.get("latency_ms")
        latency_ms = float(raw_latency) if isinstance(raw_latency, (int, float)) else None
        route = data.get("route") if isinstance(data.get("route"), dict) else None
        return Completion(
            str(data["content"]),
            str(data.get("model", "")),
            data.get("finish_reason"),
            reasoning=str(data.get("reasoning") or ""),
            usage=usage,
            latency_ms=latency_ms,
            route=route,
        )
