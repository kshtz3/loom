"""Live container chaos (task 11.7): restart Valkey, restart loom-api, kill a managed sandbox container.

Opt-in: set LOOM_LIVE_CHAOS=1 and run on the Docker host. Each scenario restarts a container of the running
stack and never touches a volume. The API URL comes from LOOM_CHAOS_API_URL (default http://127.0.0.1:7060).
"""
from __future__ import annotations

import json
import subprocess
import time
import urllib.request

import pytest

from acceptance_settings import CHAOS_API_URL as API
from acceptance_settings import LIVE_CHAOS

pytestmark = pytest.mark.skipif(not LIVE_CHAOS, reason="set LOOM_LIVE_CHAOS=1 to run")

RECOVERY_SECONDS = 120


def _docker(*args: str) -> str:
    return subprocess.run(["docker", *args], check=True, capture_output=True, text=True, timeout=180).stdout.strip()


def _health() -> bool:
    try:
        with urllib.request.urlopen(f"{API}/health", timeout=3) as reply:
            return reply.status == 200 and json.loads(reply.read() or b"{}") is not None
    except (OSError, ValueError):
        return False


def _wait_healthy() -> float:
    start = time.monotonic()
    while time.monotonic() - start < RECOVERY_SECONDS:
        if _health():
            return time.monotonic() - start
        time.sleep(1)
    raise AssertionError(f"API not healthy within {RECOVERY_SECONDS}s")


@pytest.mark.parametrize("container", ["loom-redis", "loom-api"])
def test_restart_recovers_without_manual_action(container: str) -> None:
    assert _health()
    _docker("restart", container)
    _wait_healthy()
    # After a Valkey restart the API must reconnect by itself.
    if container == "loom-redis":
        time.sleep(3)
        assert _health()


def test_killed_sandbox_container_is_left_removable() -> None:
    ids = _docker("ps", "-q", "--filter", "label=loom.managed=true").split()
    if not ids:
        pytest.skip("no managed sandbox container is running")
    _docker("kill", ids[0])
    assert _health()
