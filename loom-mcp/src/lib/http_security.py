"""Streamable HTTP security ASGI middleware for loom-mcp."""
from collections.abc import Awaitable, Callable, Iterable, Mapping
import json
from typing import Any

from lib.auth import (
    CallerIdentity,
    build_www_authenticate_header,
    extract_bearer_token,
    reject_query_token,
    reset_current_identity,
    set_current_identity,
    validate_origin,
    verify_caller_token,
)
from lib.errors import AuthenticationError, RateLimitExceededError, error_envelope
from lib.oauth_routes import PUBLIC_OAUTH_ROUTES
from lib.telemetry import reset_traceparent, set_traceparent

ASGIApp = Callable[[dict[str, Any], Callable[..., Awaitable[Any]], Callable[..., Awaitable[Any]]], Awaitable[None]]

LEGACY_SSE_PATHS: frozenset[str] = frozenset({"/sse", "/messages"})


def _decode_headers(raw_headers: Iterable[tuple[bytes, bytes]]) -> dict[str, str]:
    decoded: dict[str, str] = {}
    for raw_name, raw_value in raw_headers:
        name = raw_name.decode("latin-1").lower()
        decoded[name] = raw_value.decode("latin-1")
    return decoded


def _is_public_oauth_request(scope: Mapping[str, Any]) -> bool:
    method = str(scope.get("method", "")).upper()
    raw_path = str(scope.get("path", ""))
    return (method, raw_path) in PUBLIC_OAUTH_ROUTES


def _strip_auth_raw_headers(raw_headers: Iterable[tuple[bytes, bytes]]) -> list[tuple[bytes, bytes]]:
    return [(k, v) for k, v in raw_headers if k.decode("latin-1").lower() != "authorization"]


async def _send_json_error(
    send: Callable[..., Awaitable[Any]],
    status: int,
    code: str,
    message: str,
    *,
    field: str | None = None,
    extra_headers: Mapping[str, str] | None = None,
) -> None:
    body = json.dumps(error_envelope(code, message, field=field, retryable=False)).encode("utf-8")
    headers: list[tuple[bytes, bytes]] = [
        (b"content-type", b"application/json"),
        (b"content-length", str(len(body)).encode("ascii")),
    ]
    if extra_headers:
        for k, v in extra_headers.items():
            headers.append((k.lower().encode("latin-1"), v.encode("latin-1")))
    await send({"type": "http.response.start", "status": status, "headers": headers})
    await send({"type": "http.response.body", "body": body})


class StreamableHTTPSecurityMiddleware:
    """Enforce Origin allowlist, Bearer-only auth, RFC 8707 binding, and zero token passthrough."""

    def __init__(
        self,
        app: ASGIApp,
        *,
        signing_key: str,
        valkey_provider: Callable[[], Any],
        allowed_origins: tuple[str, ...],
        expected_resource: str,
        resource_metadata_url: str,
        tool_group_lookup: Mapping[str, str] | None = None,
        api_verifier: Callable[[str], Mapping[str, Any]] | None = None,
    ) -> None:
        self._app = app
        self._signing_key = signing_key
        self._valkey_provider = valkey_provider
        self._allowed_origins = allowed_origins
        self._expected_resource = expected_resource
        self._resource_metadata_url = resource_metadata_url
        self._tool_group_lookup = tool_group_lookup
        self._api_verifier = api_verifier

    async def _forward_public_oauth(
        self,
        scope: dict[str, Any],
        receive: Callable[..., Awaitable[Any]],
        send: Callable[..., Awaitable[Any]],
    ) -> None:
        try:
            reject_query_token(scope.get("query_string", b""))
        except AuthenticationError as err:
            www_auth = build_www_authenticate_header(self._resource_metadata_url, error="invalid_token")
            await _send_json_error(
                send,
                401,
                err.code,
                err.message,
                field=err.field,
                extra_headers={"www-authenticate": www_auth},
            )
            return
        sanitized_scope = dict(scope)
        sanitized_scope["headers"] = _strip_auth_raw_headers(scope.get("headers", ()))
        await self._app(sanitized_scope, receive, send)

    def _authenticate(self, scope: dict[str, Any], headers: dict[str, str]) -> CallerIdentity:
        reject_query_token(scope.get("query_string", b""))
        token = extract_bearer_token(headers)
        return verify_caller_token(
            token,
            signing_key=self._signing_key,
            valkey_client=self._valkey_provider(),
            expected_resource=self._expected_resource,
            tool_group_lookup=self._tool_group_lookup,
            api_verifier=self._api_verifier,
        )

    async def __call__(
        self,
        scope: dict[str, Any],
        receive: Callable[..., Awaitable[Any]],
        send: Callable[..., Awaitable[Any]],
    ) -> None:
        """Validate HTTP requests before delegating to the Streamable HTTP MCP app."""
        if scope.get("type") != "http":
            await self._app(scope, receive, send)
            return

        path = str(scope.get("path", "")).rstrip("/") or "/"
        if path in LEGACY_SSE_PATHS:
            await _send_json_error(send, 404, "not_found", "Legacy HTTP+SSE transport is disabled", field="path")
            return

        headers = _decode_headers(scope.get("headers", ()))
        if not validate_origin(headers.get("origin"), self._allowed_origins):
            await _send_json_error(send, 403, "forbidden", "Untrusted or invalid Origin header", field="origin")
            return

        if _is_public_oauth_request(scope):
            await self._forward_public_oauth(scope, receive, send)
            return

        try:
            identity = self._authenticate(scope, headers)
        except RateLimitExceededError as err:
            await _send_json_error(
                send,
                429,
                err.code,
                err.message,
                field=err.field,
                extra_headers={"retry-after": "60"},
            )
            return
        except AuthenticationError as err:
            www_auth = build_www_authenticate_header(self._resource_metadata_url, error="invalid_token")
            await _send_json_error(
                send,
                401,
                err.code,
                err.message,
                field=err.field,
                extra_headers={"www-authenticate": www_auth},
            )
            return

        sanitized_scope = dict(scope)
        sanitized_scope["headers"] = _strip_auth_raw_headers(scope.get("headers", ()))
        state = dict(scope.get("state") or {})
        state["caller_identity"] = identity
        sanitized_scope["state"] = state

        trace_token = set_traceparent(headers.get("traceparent"))
        identity_token = set_current_identity(identity)
        try:
            await self._app(sanitized_scope, receive, send)
        finally:
            reset_current_identity(identity_token)
            reset_traceparent(trace_token)


__all__ = ["LEGACY_SSE_PATHS", "StreamableHTTPSecurityMiddleware"]
