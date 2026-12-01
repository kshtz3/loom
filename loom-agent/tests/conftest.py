"""Test bootstrap: import path, a fake loom-mcp server, a fake loom-gateway and a throwaway git worktree."""
import json
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
from hypothesis import settings

# The image root is read-only for the agent user, so the example database stays in memory.
settings.register_profile("loom-agent", database=None)
settings.load_profile("loom-agent")

SRC_DIR = Path(__file__).resolve().parents[1] / "src"
COMMON_SRC = Path(__file__).resolve().parents[2] / "loom-common" / "src"
for folder in (SRC_DIR, COMMON_SRC):
    if folder.is_dir() and str(folder) not in sys.path:
        sys.path.insert(0, str(folder))

from config import Settings  # noqa: E402

TOKEN = "session-token-for-tests-0001"


class FakeServer:
    """A real HTTP server on localhost whose behaviour tests script through attributes."""

    def __init__(self) -> None:
        self.requests: list[dict] = []
        self.status = 200
        self.responder = lambda body, headers: (200, {}, {})
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):  # noqa: N802
                body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
                outer.requests.append({"path": self.path, "body": body, "auth": self.headers.get("Authorization"),
                                       "session": self.headers.get("Mcp-Session-Id"),
                                       "traceparent": self.headers.get("traceparent")})
                status, headers, payload = outer.responder(body, self.headers)
                if payload is None:
                    raw = b""
                else:
                    raw = payload.encode() if isinstance(payload, str) else json.dumps(payload).encode()
                self.send_response(status)
                self.send_header("Content-Type", headers.pop("Content-Type", "application/json"))
                for key, value in headers.items():
                    self.send_header(key, value)
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def log_message(self, *_args):
                return

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.httpd.server_address[1]}"
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def close(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()

    def tool_calls(self) -> list[tuple[str, dict]]:
        return [(r["body"]["params"]["name"], r["body"]["params"]["arguments"]) for r in self.requests
                if r["body"].get("method") == "tools/call"]


def tool_result(data: dict, is_error: bool = False) -> dict:
    return {"content": [{"type": "text", "text": json.dumps(data)}], "isError": is_error}


class FakeMcp(FakeServer):
    """Speaks the MCP handshake and answers tools/call from `tools`, a name to callable map."""

    def __init__(self) -> None:
        super().__init__()
        self.tools = {"identity.whoami": lambda args: {"agent_id": "a1", "project_id": "p1", "attempt_id": "t1",
                                                      "task": {"title": "demo"}}}
        self.responder = self._respond

    def _respond(self, body, _headers):
        method = body.get("method")
        if method == "initialize":
            return 200, {"Mcp-Session-Id": "sess-1"}, {"jsonrpc": "2.0", "id": body["id"], "result": {}}
        if method == "notifications/initialized":
            return 202, {}, None
        handler = self.tools.get(body["params"]["name"], lambda args: {})
        return 200, {}, {"jsonrpc": "2.0", "id": body["id"], "result": tool_result(handler(body["params"]["arguments"]))}


class FakeGateway(FakeServer):
    """Returns scripted model replies in order."""

    def __init__(self) -> None:
        super().__init__()
        self.replies: list[str] = []
        self.responder = self._respond

    def _respond(self, _body, _headers):
        content = self.replies.pop(0) if self.replies else '{"action": "finish", "success": false, "summary": "none"}'
        return 200, {}, {"content": content, "model": "fake", "finish_reason": "stop"}


@pytest.fixture
def mcp():
    server = FakeMcp()
    yield server
    server.close()


@pytest.fixture
def gateway():
    server = FakeGateway()
    yield server
    server.close()


@pytest.fixture
def workdir(tmp_path):
    root = tmp_path / "work"
    root.mkdir()
    for args in (["init", "-q"], ["config", "user.email", "t@t"], ["config", "user.name", "t"]):
        subprocess.run(["git", *args], cwd=root, check=True, capture_output=True)
    (root / "hello.txt").write_text("hello\n", encoding="utf-8")
    subprocess.run(["git", "add", "."], cwd=root, check=True, capture_output=True)
    subprocess.run(["git", "commit", "-qm", "init"], cwd=root, check=True, capture_output=True)
    return root


@pytest.fixture
def make_settings(workdir, mcp, gateway):
    def build(**overrides) -> Settings:
        env = {"LOOM_SESSION_TOKEN": TOKEN, "LOOM_MCP_URL": mcp.url, "LOOM_GATEWAY_URL": gateway.url,
               "LOOM_WORKDIR": str(workdir), "LOOM_AGENT_COMMAND_TIMEOUT": "5", "LOOM_AGENT_HOME": str(workdir.parent)}
        env.update(overrides)
        return Settings.from_env(env)
    return build
