"""Gateway integration: real HTTP adapters against local fake providers, with the credential broker in front.

**Validates: Requirements 16.5, 16.7, 19.3, 19.7, 19.8**
"""
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

import broker as broker_module
from broker import Broker
from config import Settings
from providers import nvidia
from providers.factory import build_providers
from registry import ROLE_ORCHESTRATOR, Route, build_registry, role_routes
from router import ModelRouter
from test_broker import CTX, REQ, SECRETS, FakeApi
from test_router import NEMO, FakeOllama

FAILOVER_SECONDS = 2.0
REVOKE_SECONDS = 10.0


class RemoteProvider(BaseHTTPRequestHandler):
    """An OpenAI-style endpoint that answers 429 for credentials listed in `limited`."""

    limited: set[str] = set()
    seen: list[str] = []

    def log_message(self, *args) -> None:
        pass

    def do_POST(self) -> None:
        self.rfile.read(int(self.headers["Content-Length"]))
        key = self.headers.get("Authorization", "").removeprefix("Bearer ")
        type(self).seen.append(key)
        throttled = key in type(self).limited
        payload = {"error": "slow down"} if throttled else {
            "model": NEMO, "choices": [{"message": {"content": "remote"}, "finish_reason": "stop"}]}
        raw = json.dumps(payload).encode()
        self.send_response(429 if throttled else 200)
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)


def _serve(handler: type[BaseHTTPRequestHandler]) -> tuple[ThreadingHTTPServer, str]:
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, f"http://127.0.0.1:{server.server_address[1]}"


@pytest.fixture()
def stack(monkeypatch: pytest.MonkeyPatch):
    RemoteProvider.limited, RemoteProvider.seen = set(), []
    remote_srv, remote_url = _serve(RemoteProvider)
    ollama_srv, ollama_url = _serve(FakeOllama)
    cfg = Settings(ollama_model="qwen2.5", ollama_url=ollama_url)
    monkeypatch.setattr(broker_module, "build_remote", lambda name, cred: nvidia.build(cred.api_key, remote_url + "/v1"))

    def make(api: FakeApi) -> ModelRouter:
        providers = build_providers(cfg)
        return ModelRouter(providers, build_registry(cfg), role_routes(cfg), broker=Broker(api.client()))

    yield make, cfg, ollama_url
    remote_srv.shutdown()
    ollama_srv.shutdown()


def test_a_429_fails_over_to_another_credential_within_two_seconds(stack) -> None:
    make, _cfg, _url = stack
    RemoteProvider.limited = {SECRETS["cred-a"]}
    router = make(FakeApi(["cred-a", "cred-b"]))
    started = time.monotonic()
    routed = router.complete(ROLE_ORCHESTRATOR, REQ, ctx=CTX)
    assert time.monotonic() - started < FAILOVER_SECONDS
    assert routed.result.content == "remote" and not routed.fallback
    assert RemoteProvider.seen == [SECRETS["cred-a"], SECRETS["cred-b"]]


def test_operation_continues_offline_with_only_ollama(stack) -> None:
    make, cfg, _url = stack
    assert list(build_providers(cfg)) == ["ollama"]
    router = make(FakeApi([]))
    routed = router.complete(ROLE_ORCHESTRATOR, REQ, ctx=CTX)
    assert routed.route == Route("ollama", "qwen2.5") and routed.fallback and routed.result.content == "qwen"
    assert RemoteProvider.seen == []


def test_a_model_with_three_failures_is_excluded_without_resolving_a_credential(stack) -> None:
    make, _cfg, _url = stack
    RemoteProvider.limited = set(SECRETS.values())
    api = FakeApi(["cred-a", "cred-b"])
    router = make(api)
    for _ in range(3):
        assert router.complete(ROLE_ORCHESTRATOR, REQ, ctx=CTX).fallback
    resolved_before = len(api.resolved)
    again = router.complete(ROLE_ORCHESTRATOR, REQ, ctx=CTX)
    assert again.attempts[0].outcome == "unhealthy" and len(api.resolved) == resolved_before


def test_a_revoked_credential_is_never_used_again_within_ten_seconds(stack) -> None:
    make, _cfg, _url = stack
    api = FakeApi(["cred-a"])
    router = make(api)
    assert router.complete(ROLE_ORCHESTRATOR, REQ, ctx=CTX).result.content == "remote"
    api.pool = []
    revoked_at = time.monotonic()
    after = router.complete(ROLE_ORCHESTRATOR, REQ, ctx=CTX)
    assert time.monotonic() - revoked_at < REVOKE_SECONDS
    assert after.fallback and after.attempts[0].outcome == "no_headroom"
    assert RemoteProvider.seen == [SECRETS["cred-a"]]
