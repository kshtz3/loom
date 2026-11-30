"""Gateway client and status route against a real local HTTP server."""
import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest
from fastapi.testclient import TestClient

from config import settings
from main import app
from services import gateway_client

MODELS = [{"provider": "ollama", "model": "qwen2.5:7b", "tools": "unknown"}]


class _Handler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:  # noqa: N802
        bodies = {"/health": {"status": "ok", "service": "loom-gateway"}, "/v1/models": {"models": MODELS}}
        body = bodies.get(self.path)
        self.send_response(200 if body is not None else 404)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(json.dumps(body or {}).encode())

    def log_message(self, *args) -> None:
        return


@pytest.fixture
def fake_gateway(monkeypatch):
    server = HTTPServer(("127.0.0.1", 0), _Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    monkeypatch.setattr(settings, "gateway_url", f"http://127.0.0.1:{server.server_port}")
    yield server
    server.shutdown()
    server.server_close()


def test_health_and_models_from_a_running_gateway(fake_gateway) -> None:
    assert gateway_client.health() == {"reachable": True, "status": "ok", "service": "loom-gateway"}
    assert gateway_client.list_models() == MODELS


def test_unreachable_gateway_reports_instead_of_raising(monkeypatch) -> None:
    monkeypatch.setattr(settings, "gateway_url", "http://127.0.0.1:1")
    assert gateway_client.health() == {"reachable": False, "status": "unreachable"}
    assert gateway_client.list_models() == []


def test_status_route_requires_a_login() -> None:
    assert TestClient(app).get("/api/gateway/status").status_code == 401
