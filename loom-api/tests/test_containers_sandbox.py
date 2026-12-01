"""Sandbox hardening: egress allowlist and proxy, OOM recording, disk limit and teardown on a real Docker engine.

**Validates: Requirements 7.2, 7.3, 7.4, 7.6, 7.7**
"""
import asyncio
import time
import uuid

import pytest
import redis
from hypothesis import given, settings as hsettings, strategies as st
from sqlalchemy import delete, select

from config import settings
from containers import egress, egress_proxy, spec, watch
from containers.manager import ContainerManager
from lib.db import session_scope
from lib.leases import LeaseStore
from models.agent import Agent
from models.comms import Event
from models.coordination import Attempt
from models.project import Project, ProjectAgent
from models.work import Task
from services import claims
from tests.containers_support import PROFILE, SLEEP, make_bed

SECRET = "unit-test-secret-0123456789"
HOSTS = st.from_regex(r"[a-z][a-z0-9-]{0,12}\.[a-z]{2,6}", fullmatch=True)


@given(mirrors=st.lists(HOSTS, max_size=6), other=HOSTS)
@hsettings(max_examples=50, deadline=None)
def test_token_allows_exactly_its_mirrors(mirrors, other) -> None:
    token = egress.make_token(SECRET, mirrors)
    assert egress.read_token(SECRET, token) == frozenset(mirrors)
    assert egress.read_token("another-secret", token) is None
    auth = "Basic " + __import__("base64").b64encode(f"{token}:x".encode()).decode()
    for host in mirrors:
        assert egress.decide(SECRET, auth, host, 443)[0] == 200
    assert egress.decide(SECRET, auth, other, 443)[0] == (200 if other in mirrors else 403)


def test_decide_refuses_missing_forged_and_odd_port_requests() -> None:
    auth = "Basic " + __import__("base64").b64encode(f"{egress.make_token(SECRET, ['pypi.org'])}:x".encode()).decode()
    assert egress.decide(SECRET, None, "pypi.org", 443)[0] == 407
    assert egress.decide(SECRET, "Basic bm9wZTp4", "pypi.org", 443)[0] == 407
    assert egress.decide(SECRET, auth, "pypi.org", 22)[0] == 403
    assert egress.decide(SECRET, auth, "PyPI.org.", 80)[0] == 200
    tampered = egress.make_token(SECRET, ["pypi.org"]).split(".")[0] + ".0"
    assert egress.read_token(SECRET, tampered) is None


def test_only_public_addresses_are_reachable() -> None:
    assert egress.is_public_address("8.8.8.8")
    assert not any(egress.is_public_address(a) for a in ("127.0.0.1", "10.1.2.3", "172.18.0.2", "169.254.169.254", "::1", "x"))


def test_no_proxy_settings_without_mirrors_and_signed_ones_with_mirrors() -> None:
    bare = spec.egress_env({"egress_policy": {"mirrors": []}}, "http://t:x@p:3128")
    assert bare == {"LOOM_EGRESS_MIRRORS": ""}
    url = egress.proxy_url("loom-egress-proxy", 3128, SECRET, ["pypi.org"])
    env = spec.egress_env({"egress_policy": {"mirrors": ["pypi.org"]}}, url)
    assert env["HTTPS_PROXY"] == url and "loom-gateway" in env["NO_PROXY"]


def _proxy_request(raw: bytes, monkeypatch) -> bytes:
    monkeypatch.setattr(egress_proxy, "secret", lambda: SECRET)

    async def run() -> bytes:
        server = await asyncio.start_server(egress_proxy.handle, "127.0.0.1", 0)
        port = server.sockets[0].getsockname()[1]
        async with server:
            reader, writer = await asyncio.open_connection("127.0.0.1", port)
            writer.write(raw)
            data = await asyncio.wait_for(reader.read(2000), 10)
            writer.close()
            return data
    return asyncio.run(run())


def test_proxy_answers_health_and_refuses_unsigned_and_local_destinations(monkeypatch) -> None:
    assert _proxy_request(b"GET /health HTTP/1.1\r\n\r\n", monkeypatch).startswith(b"HTTP/1.1 200")
    assert b" 407 " in _proxy_request(b"CONNECT pypi.org:443 HTTP/1.1\r\n\r\n", monkeypatch)
    token = egress.make_token(SECRET, ["localhost", "pypi.org"])
    auth = "Proxy-Authorization: Basic " + __import__("base64").b64encode(f"{token}:x".encode()).decode()
    local = _proxy_request(f"CONNECT localhost:443 HTTP/1.1\r\n{auth}\r\n\r\n".encode(), monkeypatch)
    assert b" 403 " in local and b"public" in local
    other = _proxy_request(f"CONNECT example.com:443 HTTP/1.1\r\n{auth}\r\n\r\n".encode(), monkeypatch)
    assert b" 403 " in other and b"not a mirror" in other


@pytest.fixture
def bed():
    bed = make_bed()
    try:
        with session_scope() as db:
            db.add(Project(id=bed.project, name="Sandbox", root_path=f"/projects/{bed.project}"))
            db.add(Agent(id=f"ag-{bed.project}", display_name="Claimer", runtime="ide_panel"))
            db.flush()
            db.add(ProjectAgent(project_id=bed.project, agent_id=f"ag-{bed.project}"))
        yield bed
    finally:
        bed.cleanup()
        with session_scope() as db:
            db.execute(delete(Event).where(Event.project_id == bed.project))
            db.execute(delete(Project).where(Project.id == bed.project))
            db.execute(delete(Agent).where(Agent.id == f"ag-{bed.project}"))


@pytest.fixture
def lease_store():
    client = redis.Redis.from_url(settings.valkey_url, socket_connect_timeout=2)
    yield LeaseStore(client)
    client.close()


def _claimed(bed, store) -> str:
    task_id = "t-" + uuid.uuid4().hex[:10]
    with session_scope() as db:
        db.add(Task(id=task_id, project_id=bed.project, title="Work item", status="ready", touches=["src/x"]))
    with session_scope() as db:
        claims.claim(db, task_id, f"ag-{bed.project}", store)
    return task_id


def _wait(check, seconds: float = 30.0) -> None:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if check():
            return
        time.sleep(0.4)
    raise AssertionError("condition not reached in time")


def _sweep(bed) -> watch.SweepResult:
    with session_scope() as db:
        return watch.sweep(db, bed.manager)


def _events(bed, kind: str) -> list[Event]:
    with session_scope() as db:
        rows = list(db.scalars(select(Event).where(Event.project_id == bed.project, Event.kind == kind)))
        for row in rows:
            db.expunge(row)
        return rows


def _task(task_id: str) -> tuple[str, str | None]:
    with session_scope() as db:
        task = db.get(Task, task_id)
        attempt = db.scalar(select(Attempt).where(Attempt.task_id == task_id).order_by(Attempt.started_at.desc()))
        return task.status, attempt.outcome if attempt else None


def test_oom_kill_fails_the_attempt_and_records_limit_and_peak(bed, lease_store) -> None:
    task_id = _claimed(bed, lease_store)
    view = bed.manager.create(bed.project, PROFILE, spec.CreateRequest(
        task_id=task_id, worktree="tasks/t1", command=["tail", "/dev/zero"]))
    bed.manager.start(bed.project, view["id"])
    _wait(lambda: bed.manager.inspect(bed.project, view["id"])["status"] == "exited")
    result = _sweep(bed)
    assert result.released == [task_id] and result.errors == 0
    assert _task(task_id) == ("ready", "failed")
    data = _events(bed, "container.oom")[0].data
    assert data["limit_mb"] == 64 and data["peak_mb"] >= 64 and data["attempt_failed"] is True
    again = _sweep(bed)
    assert again.torn_down == [view["id"]] and not bed.client.containers.list(
        all=True, filters={"id": view["id"]})
    assert "log_tail" in _events(bed, "container.teardown")[0].data


def test_worktree_over_the_disk_limit_stops_the_container_and_fails_the_attempt(bed, lease_store) -> None:
    task_id = _claimed(bed, lease_store)
    profile = {**PROFILE, "disk_limit_mb": 1}
    view = bed.manager.create(bed.project, profile, spec.CreateRequest(task_id=task_id, worktree="tasks/t1",
                                                                        command=SLEEP))
    bed.manager.start(bed.project, view["id"])
    (bed.dirs["t1"] / "big.bin").write_bytes(b"0" * (3 * 1024 * 1024))
    result = _sweep(bed)
    assert result.disk_stopped == [view["id"]]
    assert bed.manager.inspect(bed.project, view["id"])["status"] == "exited"
    assert _task(task_id) == ("ready", "failed")
    assert _events(bed, "container.disk_limit")[0].data["limit_mb"] == 1


def test_container_is_torn_down_when_its_attempt_ends_and_logs_are_kept(bed, lease_store) -> None:
    task_id = _claimed(bed, lease_store)
    view = bed.manager.create(bed.project, PROFILE, spec.CreateRequest(
        task_id=task_id, worktree="tasks/t1", command=["sh", "-c", "echo kept-log-line; sleep 120"]))
    bed.manager.start(bed.project, view["id"])
    assert _sweep(bed).torn_down == []
    _wait(lambda: "kept-log-line" in bed.manager.logs(bed.project, view["id"]))
    with session_scope() as db:
        task = db.get(Task, task_id)
        claims.end_attempt(db, task, "succeeded")
    assert _sweep(bed).torn_down == [view["id"]]
    assert "kept-log-line" in _events(bed, "container.teardown")[0].data["log_tail"]
    assert (bed.dirs["t1"] / "mine.txt").exists()


def _exec(container, command: list[str]) -> tuple[int, str]:
    result = container.exec_run(command)
    return result.exit_code, result.output.decode("utf-8", errors="replace")


def test_sandbox_has_no_direct_internet_and_only_the_proxy_decides_what_a_mirror_is(bed) -> None:
    manager = ContainerManager(bed.client, workspaces_root=bed.root, volume=settings.workspaces_volume,
                               sandbox_network=settings.sandbox_network, ledger=bed.ledger,
                               egress_proxy=(settings.egress_proxy_host, settings.egress_proxy_port,
                                             settings.egress_secret or settings.runner_token))
    profile = {**PROFILE, "egress_policy": {"mirrors": ["pypi.org"]}}
    view = manager.create(bed.project, profile, bed.request(networks=[settings.sandbox_network]))
    manager.start(bed.project, view["id"])
    container = bed.client.containers.get(view["id"])
    assert view["networks"] == [settings.sandbox_network] and view["limits"]["read_only_root"]
    direct, _ = _exec(container, ["env", "-u", "http_proxy", "-u", "HTTP_PROXY", "wget", "-q", "-T", "4", "-O", "/dev/null",
                                  "http://1.1.1.1/"])
    assert direct != 0
    code, output = _exec(container, ["wget", "-q", "-T", "8", "-O", "/dev/null", "http://example.com/"])
    assert code != 0
    code, output = _exec(container, ["sh", "-c", "wget -S -T 8 -O /dev/null http://example.com/ 2>&1"])
    assert "403" in output
    code, output = _exec(container, ["sh", "-c", "wget -S -T 8 -O /dev/null http://example.com:8080/ 2>&1"])
    assert "403" in output
    gateway = _exec(container, ["sh", "-c", "unset http_proxy HTTP_PROXY; wget -q -T 5 -O /dev/null http://loom-gateway:8002/health 2>&1"])
    assert gateway[0] == 0
