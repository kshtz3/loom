"""OAuth 2.1 discovery, CIMD authorization code, and PKCE token ASGI routes for loom-mcp."""
from collections.abc import Awaitable, Callable, Iterable, Mapping
import hashlib
import hmac
import json
import logging
import re
import secrets
import time
from typing import Any
from urllib.parse import parse_qs, parse_qsl, urlencode, urlsplit, urlunsplit

import httpx
import jwt
from loom_common.ssrf import SsrfBlocked

from lib.auth import ALGORITHM, TOKEN_PURPOSE
from lib.errors import AuthenticationError, ValidationFailed
from lib.oauth import PKCE_METHOD, Fetcher, fetch_client_metadata, validate_authorization_request, verify_pkce_s256

logger = logging.getLogger(__name__)

ASGIApp = Callable[[dict[str, Any], Callable[..., Awaitable[Any]], Callable[..., Awaitable[Any]]], Awaitable[None]]
OAUTH_PROTECTED_RESOURCE_PATH = "/.well-known/oauth-protected-resource"
OAUTH_AUTHORIZATION_SERVER_PATH = "/.well-known/oauth-authorization-server"
OAUTH_AUTHORIZE_PATH = "/oauth/authorize"
OAUTH_TOKEN_PATH = "/oauth/token"
PUBLIC_OAUTH_ROUTES: frozenset[tuple[str, str]] = frozenset({("GET", OAUTH_PROTECTED_RESOURCE_PATH), ("GET", OAUTH_AUTHORIZATION_SERVER_PATH), ("GET", OAUTH_AUTHORIZE_PATH), ("POST", OAUTH_TOKEN_PATH)})
AUTH_CODE_PREFIX = "loom:oauth:code:"
AUTH_CODE_TTL_SECONDS = 300
ACCESS_TOKEN_TTL_SECONDS = 3600
MAX_TOKEN_BODY_BYTES = 16 * 1024
MAX_PARAM_LENGTH = 512
LOOPBACK_HTTP_HOSTS: frozenset[str] = frozenset({"127.0.0.1", "localhost", "::1"})
_SCOPE_TOKEN_RE = re.compile(r"^[\x21\x23-\x5B\x5D-\x7E]+$")
_TOKEN_FIELDS = ("grant_type", "code", "code_verifier", "redirect_uri", "client_id", "resource")


class _PayloadTooLargeError(Exception):
    """Raised when an incoming token request body exceeds MAX_TOKEN_BODY_BYTES."""


def _has_control_chars(value: str) -> bool:
    return any(ord(ch) < 0x20 or ord(ch) == 0x7F for ch in value)


def _normalize_resource(uri: str) -> str:
    return uri.strip().rstrip("/")


def _hash_code(code: str) -> str:
    return hashlib.sha256(code.encode("utf-8")).hexdigest()


def derive_issuer(expected_resource: str) -> str:
    """Derive the OAuth authorization server issuer origin from the canonical MCP resource URI."""
    cleaned = expected_resource.strip()
    parts = urlsplit(cleaned)
    if parts.scheme not in {"http", "https"} or not parts.netloc:
        raise ValueError("expected_resource must be an http or https URL")
    if parts.username or parts.password or parts.fragment or "#" in cleaned:
        raise ValueError("expected_resource must not contain credentials or fragments")
    return f"{parts.scheme}://{parts.netloc}"


def _validate_safe_redirect_uri(redirect_uri: str) -> str:
    if not isinstance(redirect_uri, str) or not redirect_uri or _has_control_chars(redirect_uri):
        raise ValidationFailed("redirect_uri contains invalid characters", field="redirect_uri")
    if "#" in redirect_uri:
        raise ValidationFailed("redirect_uri must not contain a fragment", field="redirect_uri")
    parts = urlsplit(redirect_uri)
    if parts.username or parts.password or not parts.hostname:
        raise ValidationFailed("redirect_uri must not contain credentials", field="redirect_uri")
    if parts.scheme == "https" or (parts.scheme == "http" and parts.hostname.lower() in LOOPBACK_HTTP_HOSTS):
        return redirect_uri
    raise ValidationFailed("redirect_uri must use https or loopback http", field="redirect_uri")


def _validate_state(state: str | None) -> str | None:
    if state is None:
        return None
    if len(state) > MAX_PARAM_LENGTH or _has_control_chars(state):
        raise ValidationFailed("state parameter is invalid", field="state")
    return state


def _validate_scope(scope: str | None) -> str:
    if not scope:
        return ""
    if len(scope) > MAX_PARAM_LENGTH or _has_control_chars(scope):
        raise ValidationFailed("scope parameter is invalid", field="scope")
    deduped: list[str] = []
    for token in scope.split(" "):
        if not token or not _SCOPE_TOKEN_RE.match(token):
            raise ValidationFailed("scope parameter contains invalid token", field="scope")
        if token not in deduped:
            deduped.append(token)
    return " ".join(deduped)


def _parse_single_query_params(raw_query: bytes | str) -> dict[str, str]:
    text = raw_query.decode("latin-1") if isinstance(raw_query, bytes) else raw_query
    parsed = parse_qs(text, keep_blank_values=True)
    result: dict[str, str] = {}
    for key, values in parsed.items():
        if len(values) != 1:
            raise ValidationFailed("duplicate query parameter is not permitted", field=key)
        result[key] = values[0]
    return result


def _decode_headers(raw_headers: Iterable[tuple[bytes, bytes]]) -> dict[str, str]:
    return {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in raw_headers}


async def _read_bounded_body(receive: Callable[..., Awaitable[Any]], max_bytes: int) -> bytes:
    chunks: list[bytes] = []
    total = 0
    while True:
        message = await receive()
        if message.get("type") == "http.disconnect":
            return b""
        chunk = message.get("body", b"")
        if chunk:
            total += len(chunk)
            if total > max_bytes:
                raise _PayloadTooLargeError("request body exceeds maximum size")
            chunks.append(chunk)
        if not message.get("more_body", False):
            return b"".join(chunks)


def _parse_json_token_body(text: str) -> dict[str, str]:
    try:
        payload = json.loads(text)
    except json.JSONDecodeError as err:
        raise ValidationFailed("request body is not valid JSON", field="body") from err
    if not isinstance(payload, dict):
        raise ValidationFailed("JSON body must be an object", field="body")
    result: dict[str, str] = {}
    for key in _TOKEN_FIELDS:
        if key in payload:
            if not isinstance(payload[key], str):
                raise ValidationFailed("token parameter must be a string", field=key)
            result[key] = payload[key]
    return result


def _parse_token_params(headers: Mapping[str, str], raw_body: bytes) -> dict[str, str]:
    media_type = headers.get("content-type", "").split(";", 1)[0].strip().lower()
    try:
        text = raw_body.decode("utf-8")
    except UnicodeDecodeError as err:
        raise ValidationFailed("request body must be valid UTF-8", field="body") from err
    if media_type == "application/json":
        return _parse_json_token_body(text)
    if media_type == "application/x-www-form-urlencoded":
        return _parse_single_query_params(text)
    raise ValidationFailed("unsupported content-type for token request", field="content-type")


def _build_redirect_location(redirect_uri: str, *, code: str, state: str | None, issuer: str) -> str:
    parts = urlsplit(_validate_safe_redirect_uri(redirect_uri))
    query_items = [(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True) if k not in {"code", "state", "iss"}]
    query_items.append(("code", code))
    if state is not None:
        query_items.append(("state", state))
    query_items.append(("iss", issuer))
    location = urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(query_items), ""))
    if _has_control_chars(location):
        raise ValidationFailed("redirect location contains invalid characters", field="redirect_uri")
    try:
        location.encode("ascii")
    except UnicodeEncodeError as err:
        raise ValidationFailed("redirect location must be ASCII-safe", field="redirect_uri") from err
    return location


def _consume_auth_code(valkey_client: Any, key: str) -> str | None:
    if hasattr(valkey_client, "getdel"):
        raw = valkey_client.getdel(key)
    elif hasattr(valkey_client, "pipeline"):
        pipe = valkey_client.pipeline(transaction=True)
        pipe.get(key)
        pipe.delete(key)
        raw, _ = pipe.execute()
    else:
        raw = valkey_client.get(key)
        if raw is not None:
            valkey_client.delete(key)
    if raw is None:
        return None
    return raw.decode("utf-8") if isinstance(raw, bytes) else str(raw)


async def _send_json(send: Callable[..., Awaitable[Any]], status: int, payload: Mapping[str, Any], *, no_store: bool = False) -> None:
    body = json.dumps(payload).encode("utf-8")
    headers = [(b"content-type", b"application/json"), (b"content-length", str(len(body)).encode("ascii")), (b"x-content-type-options", b"nosniff")]
    if no_store:
        headers.extend([(b"cache-control", b"no-store"), (b"pragma", b"no-cache")])
    await send({"type": "http.response.start", "status": status, "headers": headers})
    await send({"type": "http.response.body", "body": body})


async def _send_oauth_error(send: Callable[..., Awaitable[Any]], status: int, error: str, description: str) -> None:
    await _send_json(send, status, {"error": error, "error_description": description}, no_store=True)


async def _send_redirect(send: Callable[..., Awaitable[Any]], location: str) -> None:
    headers = [(b"location", location.encode("ascii")), (b"content-length", b"0"), (b"cache-control", b"no-store"), (b"pragma", b"no-cache")]
    await send({"type": "http.response.start", "status": 302, "headers": headers})
    await send({"type": "http.response.body", "body": b""})


def _oauth_error_code(field: str | None) -> str:
    if field == "resource":
        return "invalid_target"
    if field == "client_id":
        return "invalid_client"
    return "invalid_request"


def _validate_token_fields(params: Mapping[str, str], expected_resource: str) -> dict[str, str]:
    values: dict[str, str] = {}
    for field in ("code", "code_verifier", "redirect_uri", "client_id", "resource"):
        raw = params.get(field)
        if not isinstance(raw, str) or not raw or _has_control_chars(raw) or len(raw) > MAX_PARAM_LENGTH:
            raise ValidationFailed(f"{field} is missing or invalid", field=field)
        values[field] = raw
    if values["resource"] != values["resource"].strip() or _normalize_resource(values["resource"]) != expected_resource:
        raise ValidationFailed("resource does not match this MCP server", field="resource")
    values["resource"] = expected_resource
    return values


def _verify_stored_code(record: Any, fields: Mapping[str, str]) -> str:
    if not isinstance(record, dict):
        raise AuthenticationError("invalid authorization code record", field="code")
    str_keys = ("client_id", "redirect_uri", "code_challenge", "resource")
    if not all(isinstance(record.get(k), str) and record.get(k) for k in str_keys):
        raise AuthenticationError("invalid authorization code record", field="code")
    issued_at = record.get("issued_at")
    scope_val = record.get("scope", "")
    if record.get("code_challenge_method") != PKCE_METHOD or not isinstance(scope_val, str):
        raise AuthenticationError("invalid authorization code record", field="code")
    if not isinstance(issued_at, int) or isinstance(issued_at, bool):
        raise AuthenticationError("invalid authorization code record", field="code")
    if int(time.time()) - issued_at > AUTH_CODE_TTL_SECONDS:
        raise AuthenticationError("authorization code has expired", field="code")
    if not hmac.compare_digest(fields["client_id"], record["client_id"]):
        raise AuthenticationError("client_id does not match authorization code", field="client_id")
    if not hmac.compare_digest(fields["redirect_uri"], record["redirect_uri"]):
        raise AuthenticationError("redirect_uri does not match authorization code", field="redirect_uri")
    if not hmac.compare_digest(fields["resource"], record["resource"]):
        raise ValidationFailed("resource does not match authorization code", field="resource")
    verify_pkce_s256(fields["code_verifier"], record["code_challenge"])
    return scope_val


class OAuthASGIApp:
    """ASGI wrapper exposing the four OAuth 2.1 metadata, authorize, and token endpoints."""

    def __init__(
        self, app: ASGIApp, *, signing_key: str, valkey_provider: Callable[[], Any],
        expected_resource: str, issuer: str | None = None, metadata_fetcher: Fetcher | None = None,
    ) -> None:
        self._app = app
        self._signing_key = signing_key
        self._valkey_provider = valkey_provider
        self._expected_resource = _normalize_resource(expected_resource)
        self._issuer = issuer.strip().rstrip("/") if issuer else derive_issuer(self._expected_resource)
        self._metadata_fetcher = metadata_fetcher

    def protected_resource_metadata(self) -> dict[str, Any]:
        """Return RFC 9728 OAuth protected resource metadata for this MCP server."""
        return {"resource": self._expected_resource, "authorization_servers": [self._issuer], "bearer_methods_supported": ["header"]}

    def authorization_server_metadata(self) -> dict[str, Any]:
        """Return RFC 8414 OAuth authorization server metadata with CIMD and PKCE S256."""
        return {
            "issuer": self._issuer,
            "authorization_endpoint": f"{self._issuer}{OAUTH_AUTHORIZE_PATH}",
            "token_endpoint": f"{self._issuer}{OAUTH_TOKEN_PATH}",
            "response_types_supported": ["code"],
            "grant_types_supported": ["authorization_code"],
            "code_challenge_methods_supported": [PKCE_METHOD],
            "client_id_metadata_document_supported": True,
        }

    def _mint_access_token(self, client_id: str, scope: str) -> str:
        now = int(time.time())
        jti = secrets.token_urlsafe(24)
        client_hash = hashlib.sha256(client_id.encode("utf-8")).hexdigest()[:16]
        claims: dict[str, Any] = {
            "iss": self._issuer,
            "sub": client_id,
            "aud": self._expected_resource,
            "resource": self._expected_resource,
            "scope": scope,
            "iat": now,
            "exp": now + ACCESS_TOKEN_TTL_SECONDS,
            "jti": jti,
            "purpose": TOKEN_PURPOSE,
            "agent_id": f"oauth:{client_id}",
            "project_id": f"oauth-unbound:{client_hash}",
            "attempt_id": f"oauth:{jti[:16]}",
            "tool_groups": [],
        }
        return jwt.encode(claims, self._signing_key, algorithm=ALGORITHM)

    async def _validate_authorize(
        self, params: Mapping[str, str], send: Callable[..., Awaitable[Any]]
    ) -> dict[str, Any] | None:
        client_id = params.get("client_id", "")
        if not client_id:
            await _send_oauth_error(send, 400, "invalid_request", "client_id is required")
            return None
        try:
            metadata = await fetch_client_metadata(client_id, fetcher=self._metadata_fetcher)
            validate_authorization_request(metadata, params, self._expected_resource)
            redirect_uri = _validate_safe_redirect_uri(params["redirect_uri"])
            state = _validate_state(params.get("state"))
            scope_val = _validate_scope(params.get("scope"))
        except SsrfBlocked:
            await _send_oauth_error(send, 400, "invalid_request", "client metadata URL blocked by SSRF policy")
            return None
        except ValidationFailed as err:
            await _send_oauth_error(send, 400, _oauth_error_code(err.field), err.message)
            return None
        except (httpx.HTTPError, OSError, TimeoutError) as err:
            logger.warning("CIMD metadata fetch failed: %s", type(err).__name__)
            await _send_oauth_error(send, 502, "temporarily_unavailable", "client metadata fetch unavailable")
            return None
        return {"client_id": metadata.client_id, "redirect_uri": redirect_uri, "code_challenge": params["code_challenge"],
                "code_challenge_method": PKCE_METHOD, "resource": self._expected_resource, "scope": scope_val,
                "state": state, "issued_at": int(time.time())}

    async def _handle_authorize(self, scope: dict[str, Any], send: Callable[..., Awaitable[Any]]) -> None:
        try:
            params = _parse_single_query_params(scope.get("query_string", b""))
        except ValidationFailed as err:
            await _send_oauth_error(send, 400, "invalid_request", err.message)
            return
        if params.get("response_type") != "code":
            await _send_oauth_error(send, 400, "unsupported_response_type", "response_type must be code")
            return
        redirect_flag = params.get("redirect", "")
        if redirect_flag not in {"", "0", "1"}:
            await _send_oauth_error(send, 400, "invalid_request", "redirect parameter must be 0 or 1")
            return
        record = await self._validate_authorize(params, send)
        if record is None:
            return
        valkey = self._valkey_provider()
        if valkey is None:
            await _send_oauth_error(send, 503, "temporarily_unavailable", "authorization code store unavailable")
            return
        code = secrets.token_urlsafe(32)
        try:
            valkey.set(f"{AUTH_CODE_PREFIX}{_hash_code(code)}", json.dumps(record), ex=AUTH_CODE_TTL_SECONDS)
        except Exception as err:
            logger.warning("Failed storing OAuth authorization code: %s", type(err).__name__)
            await _send_oauth_error(send, 503, "temporarily_unavailable", "authorization code store unavailable")
            return
        if redirect_flag == "1":
            try:
                loc = _build_redirect_location(record["redirect_uri"], code=code, state=record["state"], issuer=self._issuer)
            except ValidationFailed as err:
                await _send_oauth_error(send, 400, "invalid_request", err.message)
                return
            await _send_redirect(send, loc)
            return
        await _send_json(send, 200, {"code": code, "state": record["state"], "redirect_uri": record["redirect_uri"]}, no_store=True)

    async def _exchange_code(self, fields: Mapping[str, str], send: Callable[..., Awaitable[Any]]) -> str | None:
        valkey = self._valkey_provider()
        if valkey is None:
            await _send_oauth_error(send, 503, "temporarily_unavailable", "authorization code store unavailable")
            return None
        try:
            raw_record = _consume_auth_code(valkey, f"{AUTH_CODE_PREFIX}{_hash_code(fields['code'])}")
        except Exception as err:
            logger.warning("Failed consuming OAuth authorization code: %s", type(err).__name__)
            await _send_oauth_error(send, 503, "temporarily_unavailable", "authorization code store unavailable")
            return None
        if raw_record is None:
            await _send_oauth_error(send, 400, "invalid_grant", "invalid, expired, or already used authorization code")
            return None
        try:
            return _verify_stored_code(json.loads(raw_record), fields)
        except json.JSONDecodeError:
            await _send_oauth_error(send, 400, "invalid_grant", "invalid authorization code record")
        except ValidationFailed as err:
            await _send_oauth_error(send, 400, _oauth_error_code(err.field), err.message)
        except AuthenticationError:
            await _send_oauth_error(send, 400, "invalid_grant", "authorization code verification failed")
        return None

    async def _handle_token(
        self, receive: Callable[..., Awaitable[Any]], headers: Mapping[str, str], send: Callable[..., Awaitable[Any]]
    ) -> None:
        try:
            params = _parse_token_params(headers, await _read_bounded_body(receive, MAX_TOKEN_BODY_BYTES))
        except _PayloadTooLargeError as err:
            await _send_oauth_error(send, 413, "invalid_request", str(err))
            return
        except ValidationFailed as err:
            await _send_oauth_error(send, 400, "invalid_request", err.message)
            return
        if params.get("grant_type") != "authorization_code":
            await _send_oauth_error(send, 400, "unsupported_grant_type", "grant_type must be authorization_code")
            return
        try:
            fields = _validate_token_fields(params, self._expected_resource)
        except ValidationFailed as err:
            await _send_oauth_error(send, 400, _oauth_error_code(err.field), err.message)
            return
        if not self._signing_key.strip():
            await _send_oauth_error(send, 503, "server_error", "token signing key unavailable")
            return
        scope_val = await self._exchange_code(fields, send)
        if scope_val is None:
            return
        token = self._mint_access_token(fields["client_id"], scope_val)
        body = {"access_token": token, "token_type": "Bearer", "expires_in": ACCESS_TOKEN_TTL_SECONDS, "scope": scope_val, "resource": fields["resource"]}
        await _send_json(send, 200, body, no_store=True)

    async def __call__(
        self, scope: dict[str, Any], receive: Callable[..., Awaitable[Any]], send: Callable[..., Awaitable[Any]]
    ) -> None:
        """Dispatch the four exact OAuth 2.1 endpoints and delegate all other traffic downstream."""
        if scope.get("type") != "http":
            await self._app(scope, receive, send)
            return
        route = (str(scope.get("method", "")).upper(), str(scope.get("path", "")))
        if route == ("GET", OAUTH_PROTECTED_RESOURCE_PATH):
            await _send_json(send, 200, self.protected_resource_metadata())
            return
        if route == ("GET", OAUTH_AUTHORIZATION_SERVER_PATH):
            await _send_json(send, 200, self.authorization_server_metadata())
            return
        if route == ("GET", OAUTH_AUTHORIZE_PATH):
            await self._handle_authorize(scope, send)
            return
        if route == ("POST", OAUTH_TOKEN_PATH):
            await self._handle_token(receive, _decode_headers(scope.get("headers", ())), send)
            return
        await self._app(scope, receive, send)


__all__ = [
    "ACCESS_TOKEN_TTL_SECONDS", "AUTH_CODE_PREFIX", "AUTH_CODE_TTL_SECONDS",
    "OAUTH_AUTHORIZATION_SERVER_PATH", "OAUTH_AUTHORIZE_PATH",
    "OAUTH_PROTECTED_RESOURCE_PATH", "OAUTH_TOKEN_PATH",
    "PUBLIC_OAUTH_ROUTES", "OAuthASGIApp", "derive_issuer",
]
