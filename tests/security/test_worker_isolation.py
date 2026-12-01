"""Worker isolation: no plaintext secrets in the worker environment and no egress from internal cells.

The environment checks run on the objects Loom builds for a worker. The container checks start real
throwaway containers and skip when Docker or the loom-agent image is not available.
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import uuid
from collections.abc import Iterator

import pytest

from component_paths import use

use("loom-api", "loom-common")

from containers import spec  # noqa: E402
from lib.exceptions import ValidationFailed  # noqa: E402
from orchestrator import sandbox_dispatch  # noqa: E402

AGENT_IMAGE = "loom-agent:local"
FAKE_KEYS = ("sk-fake00000000000000000000", "sk-ant-fake00000000000000000", "sk-or-fake000000000000000000",
             "nvapi-fake000000000000000000", "AIzaFake000000000000000000000")
PROFILE = {"image": AGENT_IMAGE, "memory_limit_mb": 512, "cpu_limit": 1, "disk_limit_mb": 256, "env": {},
           "egress_policy": {"mirrors": []}}
READ_ENV = "import sys; sys.stdout.write(open('/proc/self/environ','rb').read().decode('utf-8','replace'))"


def _docker(*args: str, timeout: float = 60.0) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["docker", *args], capture_output=True, text=True, timeout=timeout, check=False)


@pytest.fixture(scope="module")
def docker_ready() -> None:
    if shutil.which("docker") is None or _docker("info", timeout=20).returncode != 0:
        pytest.skip("docker is not available")
    if _docker("image", "inspect", AGENT_IMAGE).returncode != 0:
        pytest.skip(f"image {AGENT_IMAGE} is not built")


def _worker_environment() -> dict[str, str]:
    extra = sandbox_dispatch.agent_env("session-token-fake-0001")
    kwargs = spec.create_kwargs("loom-worker-test", PROFILE, {}, [], [], ["loom_cell_test"], None, extra_env=extra)
    return dict(kwargs["environment"])


def test_worker_environment_holds_a_session_token_and_no_provider_key() -> None:
    env = _worker_environment()
    assert env["LOOM_SESSION_TOKEN"] == "session-token-fake-0001"
    assert all(name.startswith("LOOM_") or name.lower().endswith("proxy") for name in env)
    for value in env.values():
        assert not spec.PROVIDER_KEY.search(value)


@pytest.mark.parametrize("key", FAKE_KEYS)
def test_a_provider_key_in_the_worker_environment_is_refused(key: str) -> None:
    with pytest.raises(ValidationFailed):
        spec.create_kwargs("loom-worker-test", PROFILE, {}, [], [], ["loom_cell_test"], None,
                           extra_env={"LOOM_NOTE": f"x {key} y"})
    with pytest.raises(ValidationFailed):
        spec.create_kwargs("loom-worker-test", {**PROFILE, "env": {"OPENAI_API_KEY": key}}, {}, [], [], ["loom_cell_test"],
                           None)


def test_proc_self_environ_of_a_worker_has_no_plaintext_secret(docker_ready: None) -> None:
    flags: list[str] = []
    for name, value in _worker_environment().items():
        flags += ["-e", f"{name}={value}"]
    done = _docker("run", "--rm", "--network", "none", "--read-only", "--cap-drop", "ALL", *flags,
                   "--entrypoint", "python", AGENT_IMAGE, "-c", READ_ENV)
    assert done.returncode == 0, done.stderr
    entries = [item for item in done.stdout.split("\0") if item]
    assert "LOOM_SESSION_TOKEN=session-token-fake-0001" in entries
    assert not any(spec.PROVIDER_KEY.search(item) for item in entries)
    assert not any(re.match(r"(?i)[A-Z_]*(API_KEY|SECRET|PASSWORD)=", item) for item in entries)


@pytest.fixture
def cells(docker_ready: None) -> Iterator[dict[str, str]]:
    tag = uuid.uuid4().hex[:8]
    names = {"a": f"loomsec-a-{tag}", "b": f"loomsec-b-{tag}", "peer_a": f"loomsec-pa-{tag}",
             "peer_b": f"loomsec-pb-{tag}"}
    created: list[str] = []
    try:
        for cell in ("a", "b"):
            made = _docker("network", "create", "--internal", "--driver", "bridge", names[cell])
            assert made.returncode == 0, made.stderr
            created.append(names[cell])
        for peer, cell in (("peer_a", "a"), ("peer_b", "b")):
            run = _docker("run", "-d", "--name", names[peer], "--network", names[cell], "--entrypoint", "python",
                          AGENT_IMAGE, "-m", "http.server", "8000", "--bind", "0.0.0.0")
            assert run.returncode == 0, run.stderr
        yield names
    finally:
        for peer in ("peer_a", "peer_b"):
            _docker("rm", "-f", names[peer])
        for network in created:
            _docker("network", "rm", network)


def _address(container: str, network: str) -> str:
    out = _docker("inspect", container, "--format", "{{json .NetworkSettings.Networks}}").stdout
    return json.loads(out)[network]["IPAddress"]


def _reach(network: str, host: str, port: int) -> bool:
    code = ("import socket,sys\ns=socket.socket();s.settimeout(3)\n"
            f"try:\n s.connect(('{host}',{port}));print('open')\nexcept OSError as e:\n print('blocked')")
    done = _docker("run", "--rm", "--network", network, "--cap-drop", "ALL", "--entrypoint", "python",
                   AGENT_IMAGE, "-c", code)
    assert done.returncode == 0, done.stderr
    return done.stdout.strip() == "open"


def test_internal_cell_reaches_its_own_peer_only(cells: dict[str, str]) -> None:
    own = _address(cells["peer_a"], cells["a"])
    other = _address(cells["peer_b"], cells["b"])
    assert _reach(cells["a"], own, 8000) is True, "control: the cell can reach a peer on its own network"
    assert _reach(cells["a"], other, 8000) is False, "Cell A must not reach Cell B"
    assert _reach(cells["a"], "1.1.1.1", 443) is False
    assert _reach(cells["a"], "8.8.8.8", 53) is False
    assert _reach(cells["a"], "169.254.169.254", 80) is False
