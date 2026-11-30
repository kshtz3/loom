"""Read-only smoke test against the running Loom stack.

Reads LOOM_API_TOKEN and LOOM_URL from the repository .env file
(environment variables with the LOOM_ prefix override it). Sends only GET
requests, prints one PASS or FAIL line per check and exits 1 on any failure.
The token is never printed.
"""
from __future__ import annotations

import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
DEFAULT_URL = "http://127.0.0.1:7060"
MCP_PORT = 7051
TIMEOUT = 10.0
LIST_PATHS = (
    "/api/projects", "/api/agents", "/api/tasks?limit=5", "/api/missions",
    "/api/scheduler/jobs", "/api/settings", "/api/orchestrator/status", "/api/events?limit=5",
)


class Response:
    """Status code plus raw body of one HTTP response."""

    def __init__(self, status: int, body: bytes) -> None:
        self.status = status
        self.body = body

    def json(self) -> object:
        return json.loads(self.body.decode("utf-8"))


def load_env() -> dict[str, str]:
    """Read KEY=VALUE pairs from .env, then apply LOOM_ environment overrides."""
    values: dict[str, str] = {}
    env_file = REPO / ".env"
    if env_file.is_file():
        for line in env_file.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                key, _, value = line.partition("=")
                values[key.strip()] = value.strip().strip('"').strip("'")
    # Legacy keys already in .env keep working until the owner renames them. The old URL
    # points at the legacy stack, so it is not carried over.
    for key in [k for k in values if k.startswith("CONDUCTOR_") and k != "CONDUCTOR_URL"]:
        values.setdefault("LOOM_" + key[len("CONDUCTOR_"):], values[key])
    values.update({k: v for k, v in os.environ.items() if k.startswith("LOOM_")})
    return values


def fetch(url: str, token: str | None) -> Response:
    """GET url and return its response; HTTP error statuses are returned, not raised."""
    request = urllib.request.Request(url, method="GET")
    if token:
        request.add_header("X-Loom-Token", token)
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT) as resp:
            return Response(resp.status, resp.read())
    except urllib.error.HTTPError as exc:
        return Response(exc.code, exc.read())


class Smoke:
    """Runs named checks and records their outcomes."""

    def __init__(self, base: str, token: str) -> None:
        self.base = base.rstrip("/")
        self.token = token
        self.failures: list[str] = []

    def check(self, name: str, test: Callable[[], str | None]) -> None:
        """Run test; None means pass, a string is the failure reason."""
        try:
            reason = test()
        except (urllib.error.URLError, OSError, ValueError) as exc:
            reason = f"{type(exc).__name__}: {exc}"
        if reason is None:
            print(f"PASS {name}")
        else:
            print(f"FAIL {name}: {reason}")
            self.failures.append(f"{name}: {reason}")

    def get(self, path: str, auth: bool = True) -> Response:
        return fetch(self.base + path, self.token if auth else None)

    def expect_status(self, path: str, status: int, auth: bool = True) -> str | None:
        resp = self.get(path, auth)
        return None if resp.status == status else f"status {resp.status}, expected {status}"


def check_health(smoke: Smoke) -> str | None:
    resp = smoke.get("/health", auth=False)
    if resp.status != 200:
        return f"status {resp.status}"
    body = resp.json()
    status = body.get("status") if isinstance(body, dict) else None
    return None if status == "ok" else f"status field is {status!r}"


def check_meta(smoke: Smoke) -> str | None:
    expected = (REPO / "VERSION").read_text(encoding="utf-8").strip()
    resp = smoke.get("/api/meta")
    if resp.status != 200:
        return f"status {resp.status}"
    body = resp.json()
    version = body.get("version") if isinstance(body, dict) else None
    return None if version == expected else f"version {version!r}, VERSION file has {expected!r}"


def check_system_status(smoke: Smoke) -> str | None:
    resp = smoke.get("/api/system/status")
    if resp.status != 200:
        return f"status {resp.status}"
    body = resp.json()
    if not isinstance(body, dict):
        return "body is not an object"
    problems = []
    if body.get("database") is not True:
        problems.append(f"database is {body.get('database')!r}")
    scheduler = body.get("scheduler") or {}
    if scheduler.get("stale") is not False:
        age = scheduler.get("last_tick_age_seconds")
        problems.append(f"scheduler stale={scheduler.get('stale')!r} (last tick age {age})")
    return "; ".join(problems) or None


def check_not_found(smoke: Smoke) -> str | None:
    resp = smoke.get("/api/tasks/does-not-exist")
    if resp.status != 404:
        return f"status {resp.status}, expected 404"
    body = resp.json()
    error = body.get("error") if isinstance(body, dict) else None
    return None if error == "not_found" else f"error field is {error!r}"


def console_paths() -> list[str]:
    """Return '/' plus the URL path of every file under the console js and css folders."""
    console = REPO / "loom-console"
    paths = ["/"]
    for folder in ("js", "css"):
        root = console / folder
        if not root.is_dir():
            continue
        for file in sorted(p for p in root.rglob("*") if p.is_file()):
            rel = file.relative_to(console).as_posix()
            paths.append("/" + urllib.parse.quote(rel))
    return paths


def mcp_url(base: str) -> str:
    """Build the MCP endpoint URL on the same host as the API, port 7051."""
    parts = urllib.parse.urlsplit(base)
    host = parts.hostname or "127.0.0.1"
    return f"{parts.scheme or 'http'}://{host}:{MCP_PORT}/mcp"


def check_mcp(base: str) -> str | None:
    """Any HTTP response (406 included) means the MCP server answers.

    The body is not read, so a streaming response cannot hold the check open.
    """
    request = urllib.request.Request(mcp_url(base), method="GET")
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT):
            return None
    except urllib.error.HTTPError:
        return None


def run_checks(smoke: Smoke) -> None:
    smoke.check("GET /health is ok", lambda: check_health(smoke))
    smoke.check("GET /api/meta version equals VERSION", lambda: check_meta(smoke))
    smoke.check("GET /api/system/status database and scheduler", lambda: check_system_status(smoke))
    for path in LIST_PATHS:
        smoke.check(f"GET {path} returns 200", lambda p=path: smoke.expect_status(p, 200))
    smoke.check("GET /api/agents without token returns 401",
                lambda: smoke.expect_status("/api/agents", 401, auth=False))
    smoke.check("GET /api/tasks/does-not-exist returns 404 not_found", lambda: check_not_found(smoke))
    for path in console_paths():
        smoke.check(f"GET {path} (console) returns 200",
                    lambda p=path: smoke.expect_status(p, 200, auth=False))
    smoke.check(f"MCP port {MCP_PORT} answers on /mcp", lambda: check_mcp(smoke.base))


def main() -> int:
    env = load_env()
    token = env.get("LOOM_API_TOKEN", "")
    base = env.get("LOOM_URL") or DEFAULT_URL
    if not token:
        print("FAIL LOOM_API_TOKEN is not set (see .env.example)")
        return 1
    print(f"Smoke testing {base}")
    smoke = Smoke(base, token)
    run_checks(smoke)
    if smoke.failures:
        print(f"\n{len(smoke.failures)} check(s) failed:")
        for failure in smoke.failures:
            print(f"  - {failure}")
        return 1
    print("\nAll checks passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
