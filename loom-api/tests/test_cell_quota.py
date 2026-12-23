"""Cell quota ledger (real Valkey), cell ACLs, worker env key refusal and proxy mTLS settings."""
import uuid

import pytest
import redis

from config import settings
from containers import engine, spec
from containers.cell_quota import CellAcl, CellLedger, CellLimits
from lib.exceptions import ValidationFailed

PROFILE: dict = {"id": "p", "image": "busybox:1.37.0", "cpu_limit": 1.0, "memory_limit_mb": 256,
                 "disk_limit_mb": 64, "egress_policy": {"mirrors": []}}


@pytest.fixture()
def ledger():
    client = redis.Redis.from_url(settings.valkey_url, socket_connect_timeout=2)
    yield CellLedger(client, clock=lambda: 1_700_000_000)
    client.close()


def _cell() -> str:
    return "t-" + uuid.uuid4().hex


def test_rpm_cap_denies_without_counting_and_cells_are_independent(ledger) -> None:
    a, b = _cell(), _cell()
    limits = CellLimits(rpm=2)
    assert ledger.reserve(a, limits) == (True, None)
    assert ledger.reserve(a, limits) == (True, None)
    assert ledger.reserve(a, limits) == (False, "rpm")
    assert ledger.usage(a)["rpm"] == 2
    assert ledger.reserve(b, limits) == (True, None)


def test_tpm_and_cost_caps_are_enforced_atomically(ledger) -> None:
    cell = _cell()
    limits = CellLimits(tpm=100, daily_cost_micro=500)
    assert ledger.reserve(cell, limits, tokens=60, cost_micro=300)[0]
    assert ledger.reserve(cell, limits, tokens=50, cost_micro=10) == (False, "tpm")
    assert ledger.reserve(cell, limits, tokens=10, cost_micro=300) == (False, "cost")
    assert ledger.usage(cell) == {"rpm": 1, "tpm": 60, "cost": 300}


def test_acl_denies_other_project_or_role_without_fallback() -> None:
    acl = CellAcl("proj-a", frozenset({"developer"}))
    acl.authorize("proj-a", "developer")
    for project, role in (("proj-b", "developer"), ("proj-a", "reviewer"), ("", "")):
        with pytest.raises(ValidationFailed):
            acl.authorize(project, role)
    with pytest.raises(ValidationFailed):
        CellAcl("proj-a").authorize("proj-a", "developer")


def test_worker_env_refuses_provider_keys() -> None:
    key = "sk-" + "A" * 24
    for env in ({"X": key}, {"LOOM_Y": "nvapi-" + "B" * 20}, {"Z": "AIza" + "C" * 30}):
        with pytest.raises(ValidationFailed):
            spec.create_kwargs("n", PROFILE, {}, [], [], ["loom-p-cell-default"], None, extra_env=env)
    kwargs = spec.create_kwargs("n", PROFILE, {}, [], [], ["loom-p-cell-default"], None, extra_env={"LOOM_TASK": "t1"})
    assert kwargs["cap_drop"] == ["ALL"] and kwargs["read_only"] is True and kwargs["user"] == "10001:10001"
    assert kwargs["tmpfs"]["/tmp"].startswith("rw,noexec,nosuid,size=")


def test_docker_mtls_requires_all_three_paths(monkeypatch) -> None:
    monkeypatch.setattr(settings, "docker_tls_ca", "")
    monkeypatch.setattr(settings, "docker_tls_cert", "")
    monkeypatch.setattr(settings, "docker_tls_key", "")
    assert engine.tls_material() is None
    monkeypatch.setattr(settings, "docker_tls_ca", "/tls/ca.pem")
    with pytest.raises(ValidationFailed):
        engine.tls_material()
    monkeypatch.setattr(settings, "docker_tls_cert", "/tls/c.pem")
    monkeypatch.setattr(settings, "docker_tls_key", "/tls/k.pem")
    assert engine.tls_material() == ("/tls/ca.pem", "/tls/c.pem", "/tls/k.pem")
