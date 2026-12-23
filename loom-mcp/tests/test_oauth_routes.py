"""Tests for OAuth 2.1 discovery, CIMD authorize, PKCE S256 token exchange, and /mcp protection."""
import asyncio
from collections.abc import Mapping
import hashlib
import importlib
import json
import sys
import time
import types
from typing import Any
from urllib.parse import parse_qs, urlencode, urlsplit

import httpx
import jwt
import pytest
from loom_common.ssrf import FetchResult, SsrfBlocked

from lib.http_security import StreamableHTTPSecurityMiddleware
from lib.oauth import pkce_challenge_for
from lib.oauth_routes import (
    ACCESS_TOKEN_TTL_SECONDS, AUTH_CODE_PREFIX, AUTH_CODE_TTL_SECONDS,
    OAUTH_AUTHORIZATION_SERVER_PATH, OAUTH_AUTHORIZE_PATH,
    OAUTH_PROTECTED_RESOURCE_PATH, OAUTH_TOKEN_PATH, OAuthASGIApp,
)
from registry import TOOLS, dispatch_tool, list_tools_for_caller

TEST_SIGNING_KEY = "test-signing-key-oauth-routes-0123456789abcdef"
RESOURCE_URI = "http://loom-mcp:8001/mcp"
ISSUER = "http://loom-mcp:8001"
METADATA_URL = f"{ISSUER}{OAUTH_PROTECTED_RESOURCE_PATH}"
ALLOWED_ORIGINS = ("http://localhost", "http://127.0.0.1", "http://loom-console")
CLIENT_ID = "https://client.example/oauth/metadata.json"
REDIRECT_URI = "https://client.example/callback"
RFC7636_VERIFIER = "dBjftJeZ4CVP-mB92K27uhbUJU1p1r_wW1gFWFOEjXk"
RFC7636_CHALLENGE = pkce_challenge_for(RFC7636_VERIFIER)


class _FakeValkey:
    """In-memory Valkey stub supporting set/getdel/exists."""

    def __init__(self) -> None:
        self.store: dict[str, str] = {}
        self.ttls: dict[str, int | None] = {}

    def exists(self, key: str) -> int:
        return 1 if key in self.store else 0

    def set(self, key: str, value: str, ex: int | None = None) -> bool:
        self.store[key] = value
        self.ttls[key] = ex
        return True

    def getdel(self, key: str) -> str | None:
        return self.store.pop(key, None)


class _FallbackValkey:
    """In-memory Valkey stub without getdel or pipeline to exercise fallback consumption."""

    def __init__(self) -> None:
        self.store: dict[str, str] = {}

    def exists(self, key: str) -> int:
        return 1 if key in self.store else 0

    def set(self, key: str, value: str, ex: int | None = None) -> bool:
        self.store[key] = value
        return True

    def get(self, key: str) -> str | None:
        return self.store.get(key)

    def delete(self, key: str) -> int:
        return 1 if self.store.pop(key, None) is not None else 0


class _FailingValkey:
    """Valkey stub that raises on read/write to verify fail-closed 503 handling."""

    def set(self, key: str, value: str, ex: int | None = None) -> bool:
        raise RuntimeError("valkey down")

    def getdel(self, key: str) -> str | None:
        raise RuntimeError("valkey down")


def _cimd_fetcher(redirect_uris: list[str] | None = None):
    doc = {"client_id": CLIENT_ID, "client_name": "Example Client", "redirect_uris": [REDIRECT_URI] if redirect_uris is None else redirect_uris}

    async def fetch(url: str) -> FetchResult:
        if "169.254.169.254" in url:
            raise SsrfBlocked("blocked metadata address", "metadata")
        return FetchResult(status=200, headers=httpx.Headers({"content-type": "application/json"}), body=json.dumps(doc).encode("utf-8"), url=url, redirects=0)

    return fetch


def _build_stack(valkey: Any = None, *, redirect_uris: list[str] | None = None, captured: list[dict[str, Any]] | None = None) -> tuple[StreamableHTTPSecurityMiddleware, Any]:
    store = _FakeValkey() if valkey is None else valkey

    async def inner_mcp(scope: dict[str, Any], receive: Any, send: Any) -> None:
        if captured is not None:
            captured.append(dict(scope))
        payload = json.dumps({"mcp_ok": True}).encode("utf-8")
        await send({"type": "http.response.start", "status": 200, "headers": [(b"content-type", b"application/json")]})
        await send({"type": "http.response.body", "body": payload})

    oauth_app = OAuthASGIApp(inner_mcp, signing_key=TEST_SIGNING_KEY, valkey_provider=lambda: store, expected_resource=RESOURCE_URI, metadata_fetcher=_cimd_fetcher(redirect_uris))
    mw = StreamableHTTPSecurityMiddleware(
        oauth_app, signing_key=TEST_SIGNING_KEY, valkey_provider=lambda: store,
        allowed_origins=ALLOWED_ORIGINS, expected_resource=RESOURCE_URI,
        resource_metadata_url=METADATA_URL, tool_group_lookup={name: spec.group for name, spec in TOOLS.items()},
    )
    return mw, store


async def _call_asgi(
    app: Any, method: str, path: str, *, query: Mapping[str, str] | str = "", body: bytes = b"", headers: list[tuple[bytes, bytes]] | None = None
) -> tuple[int, dict[str, str], bytes]:
    query_str = urlencode(query) if isinstance(query, dict) else str(query)
    status_code, resp_headers, chunks, sent_body = 0, {}, [], False

    async def receive() -> dict[str, Any]:
        nonlocal sent_body
        if sent_body:
            return {"type": "http.disconnect"}
        sent_body = True
        return {"type": "http.request", "body": body, "more_body": False}

    async def send(message: dict[str, Any]) -> None:
        nonlocal status_code
        if message["type"] == "http.response.start":
            status_code = message["status"]
            for k, v in message.get("headers", []):
                resp_headers[k.decode("latin-1").lower()] = v.decode("latin-1")
        elif message["type"] == "http.response.body":
            chunks.append(message.get("body", b""))

    scope = {"type": "http", "method": method, "path": path, "query_string": query_str.encode("latin-1"), "headers": headers or []}
    await app(scope, receive, send)
    return status_code, resp_headers, b"".join(chunks)


def _auth_params(**overrides: str) -> dict[str, str]:
    params = {"response_type": "code", "client_id": CLIENT_ID, "redirect_uri": REDIRECT_URI, "code_challenge_method": "S256",
              "code_challenge": RFC7636_CHALLENGE, "resource": RESOURCE_URI, "state": "xyz-state-1", "scope": "tasks"}
    params.update(overrides)
    return params


def _token_params(code: str, **overrides: str) -> dict[str, str]:
    params = {"grant_type": "authorization_code", "code": code, "code_verifier": RFC7636_VERIFIER,
              "redirect_uri": REDIRECT_URI, "client_id": CLIENT_ID, "resource": RESOURCE_URI}
    params.update(overrides)
    return params


def test_metadata_endpoints_are_public_and_rfc_compliant() -> None:
    """RFC 9728 and RFC 8414 metadata endpoints respond 200 without Bearer auth."""
    mw, _ = _build_stack()
    st_res, hdr_res, body_res = asyncio.run(_call_asgi(mw, "GET", OAUTH_PROTECTED_RESOURCE_PATH))
    assert st_res == 200 and hdr_res["x-content-type-options"] == "nosniff"
    assert json.loads(body_res) == {"resource": RESOURCE_URI, "authorization_servers": [ISSUER], "bearer_methods_supported": ["header"]}
    st_as, _, body_as = asyncio.run(_call_asgi(mw, "GET", OAUTH_AUTHORIZATION_SERVER_PATH))
    assert st_as == 200
    assert json.loads(body_as) == {
        "issuer": ISSUER, "authorization_endpoint": f"{ISSUER}{OAUTH_AUTHORIZE_PATH}", "token_endpoint": f"{ISSUER}{OAUTH_TOKEN_PATH}",
        "response_types_supported": ["code"], "grant_types_supported": ["authorization_code"],
        "code_challenge_methods_supported": ["S256"], "client_id_metadata_document_supported": True,
    }


def test_end_to_end_authorize_token_and_mcp_auth_acceptance() -> None:
    """Full authorize -> token (form) -> /mcp Bearer flow succeeds with least-privilege claims."""
    captured: list[dict[str, Any]] = []
    mw, store = _build_stack(captured=captured)
    st_a, hdr_a, body_a = asyncio.run(_call_asgi(mw, "GET", OAUTH_AUTHORIZE_PATH, query=_auth_params()))
    assert st_a == 200 and hdr_a["cache-control"] == "no-store"
    auth_doc = json.loads(body_a)
    code = auth_doc["code"]
    assert auth_doc["state"] == "xyz-state-1" and auth_doc["redirect_uri"] == REDIRECT_URI
    hkey = f"{AUTH_CODE_PREFIX}{hashlib.sha256(code.encode('utf-8')).hexdigest()}"
    assert hkey in store.store and code not in store.store and store.ttls[hkey] == AUTH_CODE_TTL_SECONDS

    tok_headers = [(b"content-type", b"application/x-www-form-urlencoded"), (b"authorization", b"Bearer strip-me")]
    st_t, hdr_t, body_t = asyncio.run(_call_asgi(mw, "POST", OAUTH_TOKEN_PATH, body=urlencode(_token_params(code)).encode(), headers=tok_headers))
    assert st_t == 200 and hdr_t["cache-control"] == "no-store" and hkey not in store.store
    tok = json.loads(body_t)
    assert (tok["token_type"], tok["expires_in"], tok["scope"], tok["resource"]) == ("Bearer", ACCESS_TOKEN_TTL_SECONDS, "tasks", RESOURCE_URI)
    claims = jwt.decode(tok["access_token"], TEST_SIGNING_KEY, algorithms=["HS256"], options={"verify_aud": False})
    assert claims["aud"] == RESOURCE_URI and claims["resource"] == RESOURCE_URI and claims["sub"] == CLIENT_ID
    assert claims["exp"] - claims["iat"] == ACCESS_TOKEN_TTL_SECONDS and claims["jti"]
    assert claims["tool_groups"] == [] and claims["project_id"].startswith("oauth-unbound:")

    mcp_headers = [(b"origin", b"http://localhost:3000"), (b"authorization", f"Bearer {tok['access_token']}".encode("ascii"))]
    st_m, _, body_m = asyncio.run(_call_asgi(mw, "POST", "/mcp", headers=mcp_headers))
    assert st_m == 200 and json.loads(body_m) == {"mcp_ok": True}
    assert "authorization" not in {k.decode("latin-1").lower() for k, _ in captured[0]["headers"]}
    identity = captured[0]["state"]["caller_identity"]
    assert identity.agent_id == f"oauth:{CLIENT_ID}" and identity.resource == RESOURCE_URI and identity.tool_groups == ()
    assert list_tools_for_caller(identity, TOOLS) == []
    assert dispatch_tool("ready_tasks", {"project_id": identity.project_id}, claims=identity)["error"]["code"] == "tool_group_forbidden"


def test_authorize_redirect_mode_and_unsafe_redirect_uri_rejection() -> None:
    """redirect=1 returns a 302 with code, state, and iss; unsafe redirect URIs are rejected."""
    existing_cb = "https://client.example/callback?foo=bar"
    bad_uris = ("javascript:alert(1)", "http://evil.example/cb", "https://client.example/cb#frag")
    mw, _ = _build_stack(redirect_uris=[existing_cb, *bad_uris])
    st, hdrs, body = asyncio.run(_call_asgi(mw, "GET", OAUTH_AUTHORIZE_PATH, query=_auth_params(redirect_uri=existing_cb, redirect="1")))
    assert st == 302 and body == b"" and hdrs["cache-control"] == "no-store"
    parts = urlsplit(hdrs["location"])
    qs = parse_qs(parts.query)
    assert parts.scheme == "https" and parts.netloc == "client.example"
    assert qs["foo"] == ["bar"] and qs["state"] == ["xyz-state-1"] and qs["iss"] == [ISSUER] and qs["code"][0]
    for bad_uri in bad_uris:
        assert asyncio.run(_call_asgi(mw, "GET", OAUTH_AUTHORIZE_PATH, query=_auth_params(redirect_uri=bad_uri)))[0] == 400


def test_token_json_body_replay_denial_and_fallback_valkey() -> None:
    """JSON token exchange succeeds once; replay fails on both getdel and fallback stores."""
    for store in (_FakeValkey(), _FallbackValkey()):
        mw, _ = _build_stack(store)
        code = json.loads(asyncio.run(_call_asgi(mw, "GET", OAUTH_AUTHORIZE_PATH, query=_auth_params()))[2])["code"]
        payload = json.dumps(_token_params(code)).encode("utf-8")
        headers = [(b"content-type", b"application/json")]
        assert asyncio.run(_call_asgi(mw, "POST", OAUTH_TOKEN_PATH, body=payload, headers=headers))[0] == 200
        st_2, _, body_2 = asyncio.run(_call_asgi(mw, "POST", OAUTH_TOKEN_PATH, body=payload, headers=headers))
        assert st_2 == 400 and json.loads(body_2)["error"] == "invalid_grant"


def test_wrong_pkce_verifier_burns_code_and_rejects_retry() -> None:
    """Wrong PKCE verifier returns invalid_grant and consumes the single-use code."""
    mw, _ = _build_stack()
    code = json.loads(asyncio.run(_call_asgi(mw, "GET", OAUTH_AUTHORIZE_PATH, query=_auth_params()))[2])["code"]
    headers = [(b"content-type", b"application/x-www-form-urlencoded")]
    st_bad, _, err_body = asyncio.run(_call_asgi(mw, "POST", OAUTH_TOKEN_PATH, body=urlencode(_token_params(code, code_verifier="b" * 43)).encode(), headers=headers))
    st_retry, _, _ = asyncio.run(_call_asgi(mw, "POST", OAUTH_TOKEN_PATH, body=urlencode(_token_params(code)).encode(), headers=headers))
    assert st_bad == 400 and json.loads(err_body)["error"] == "invalid_grant" and st_retry == 400


def test_rejects_plain_pkce_wrong_redirect_wrong_resource_and_bad_code() -> None:
    """Non-S256 PKCE, wrong redirect_uri, wrong resource, client_id mismatch, and stale codes fail."""
    mw, store = _build_stack()
    for override in ({"code_challenge_method": "plain"}, {"code_challenge_method": ""}, {"redirect_uri": "https://evil.example/cb"}, {"response_type": "token"}):
        assert asyncio.run(_call_asgi(mw, "GET", OAUTH_AUTHORIZE_PATH, query=_auth_params(**override)))[0] == 400
    st_res, _, body_res = asyncio.run(_call_asgi(mw, "GET", OAUTH_AUTHORIZE_PATH, query=_auth_params(resource="http://other:8001/mcp")))
    assert st_res == 400 and json.loads(body_res)["error"] == "invalid_target"

    headers = [(b"content-type", b"application/json")]
    code1 = json.loads(asyncio.run(_call_asgi(mw, "GET", OAUTH_AUTHORIZE_PATH, query=_auth_params()))[2])["code"]
    for override in ({"resource": "http://other/mcp"}, {"redirect_uri": "https://other/cb"}):
        assert asyncio.run(_call_asgi(mw, "POST", OAUTH_TOKEN_PATH, body=json.dumps(_token_params(code1, **override)).encode(), headers=headers))[0] == 400
    code2 = json.loads(asyncio.run(_call_asgi(mw, "GET", OAUTH_AUTHORIZE_PATH, query=_auth_params()))[2])["code"]
    assert asyncio.run(_call_asgi(mw, "POST", OAUTH_TOKEN_PATH, body=json.dumps(_token_params(code2, client_id="https://other.example/meta")).encode(), headers=headers))[0] == 400
    code3 = json.loads(asyncio.run(_call_asgi(mw, "GET", OAUTH_AUTHORIZE_PATH, query=_auth_params()))[2])["code"]
    hkey = f"{AUTH_CODE_PREFIX}{hashlib.sha256(code3.encode('utf-8')).hexdigest()}"
    rec = json.loads(store.store[hkey])
    rec["issued_at"] = int(time.time()) - AUTH_CODE_TTL_SECONDS - 10
    store.store[hkey] = json.dumps(rec)
    assert asyncio.run(_call_asgi(mw, "POST", OAUTH_TOKEN_PATH, body=json.dumps(_token_params(code3)).encode(), headers=headers))[0] == 400
    assert asyncio.run(_call_asgi(mw, "POST", OAUTH_TOKEN_PATH, body=json.dumps(_token_params("nonexistent")).encode(), headers=headers))[0] == 400


def test_security_invariants_401_403_exact_paths_and_valkey_fail_closed() -> None:
    """Preserves /mcp 401, Origin 403, exact-path bypass, query-token rejection, SSRF, HPP, and 503."""
    mw, _ = _build_stack()
    st_mcp, hdr_mcp, _ = asyncio.run(_call_asgi(mw, "POST", "/mcp"))
    assert st_mcp == 401 and f'resource_metadata="{METADATA_URL}"' in hdr_mcp["www-authenticate"]
    for path in (OAUTH_PROTECTED_RESOURCE_PATH, OAUTH_AUTHORIZATION_SERVER_PATH, OAUTH_AUTHORIZE_PATH, OAUTH_TOKEN_PATH, "/mcp"):
        assert asyncio.run(_call_asgi(mw, "GET", path, headers=[(b"origin", b"https://evil.example")]))[0] == 403
    for method, path in (
        ("POST", OAUTH_PROTECTED_RESOURCE_PATH), ("GET", f"{OAUTH_PROTECTED_RESOURCE_PATH}/mcp"),
        ("GET", f"{OAUTH_AUTHORIZE_PATH}/"), ("POST", OAUTH_AUTHORIZE_PATH),
        ("GET", OAUTH_TOKEN_PATH), ("POST", f"{OAUTH_TOKEN_PATH}/"),
    ):
        assert asyncio.run(_call_asgi(mw, method, path))[0] == 401
    assert asyncio.run(_call_asgi(mw, "GET", OAUTH_AUTHORIZE_PATH, query="token=abc"))[0] == 401
    assert asyncio.run(_call_asgi(mw, "GET", OAUTH_AUTHORIZE_PATH, query=f"{urlencode(_auth_params())}&client_id=https://evil.example/meta"))[0] == 400
    st_ssrf, _, body_ssrf = asyncio.run(_call_asgi(mw, "GET", OAUTH_AUTHORIZE_PATH, query=_auth_params(client_id="https://169.254.169.254/meta")))
    assert st_ssrf == 400 and "169.254.169.254" not in body_ssrf.decode("utf-8")
    assert asyncio.run(_call_asgi(mw, "POST", OAUTH_TOKEN_PATH, body=b"a" * (16 * 1024 + 1), headers=[(b"content-type", b"application/x-www-form-urlencoded")]))[0] == 413
    assert asyncio.run(_call_asgi(mw, "POST", OAUTH_TOKEN_PATH, body=b"x=1", headers=[(b"content-type", b"text/plain")]))[0] == 400
    mw_down, _ = _build_stack(_FailingValkey())
    assert asyncio.run(_call_asgi(mw_down, "GET", OAUTH_AUTHORIZE_PATH, query=_auth_params()))[0] == 503
    assert asyncio.run(_call_asgi(mw_down, "POST", OAUTH_TOKEN_PATH, body=json.dumps(_token_params("abc")).encode(), headers=[(b"content-type", b"application/json")]))[0] == 503


def test_server_create_app_mounts_oauth_routes(monkeypatch: pytest.MonkeyPatch) -> None:
    """server.create_app() wraps OAuthASGIApp inside StreamableHTTPSecurityMiddleware."""
    if "mcp" not in sys.modules:
        class _FakeFastMCP:
            def __init__(self, *args: Any, **kwargs: Any) -> None:
                self._mcp_server = types.SimpleNamespace(list_tools=lambda: (lambda fn: fn), call_tool=lambda: (lambda fn: fn))

            def tool(self, *, name: str, description: str):
                return lambda fn: fn

            async def list_tools(self) -> list[Any]:
                return []

            def streamable_http_app(self) -> Any:
                async def _app(scope: dict[str, Any], receive: Any, send: Any) -> None:
                    return None
                return _app

        mcp_fast = types.ModuleType("mcp.server.fastmcp")
        mcp_fast_srv = types.ModuleType("mcp.server.fastmcp.server")
        mcp_fast.FastMCP = _FakeFastMCP  # type: ignore[attr-defined]
        mcp_fast_srv._convert_to_content = lambda data: data  # type: ignore[attr-defined]
        monkeypatch.setitem(sys.modules, "mcp", types.ModuleType("mcp"))
        monkeypatch.setitem(sys.modules, "mcp.server", types.ModuleType("mcp.server"))
        monkeypatch.setitem(sys.modules, "mcp.server.fastmcp", mcp_fast)
        monkeypatch.setitem(sys.modules, "mcp.server.fastmcp.server", mcp_fast_srv)

    sys.modules.pop("server", None)
    server = importlib.import_module("server")
    try:
        app = server.create_app()
        assert isinstance(app, StreamableHTTPSecurityMiddleware) and isinstance(app._app, OAuthASGIApp)
        assert asyncio.run(_call_asgi(app, "GET", OAUTH_PROTECTED_RESOURCE_PATH))[0] == 200
        assert asyncio.run(_call_asgi(app, "POST", "/mcp"))[0] == 401
    finally:
        sys.modules.pop("server", None)
