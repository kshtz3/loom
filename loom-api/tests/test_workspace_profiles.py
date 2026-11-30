"""Execution_Profiles and versioned workspace configuration.

**Validates: Requirements 4.1, 4.2, 4.3, 4.4, 4.5**
"""
import pytest
from fastapi.testclient import TestClient
from hypothesis import HealthCheck, given, settings as hsettings, strategies as st
from sqlalchemy import delete, text

from lib.db import SessionLocal
from lib.exceptions import ConflictError, ValidationFailed
from main import app
from models.identity import User
from models.project import Project
from profiles import spec, store, workspace_config
from rbac import accounts

PROJECT = "wsprof-proj"
OTHER = "wsprof-other"
TABLES = "workspace_configs, execution_profiles"
SHIPPED = {"research", "general-development", "full-stack", "heavy-build-test", "browser-automation",
           "documentation"}
SPEC = {"image": "loom-agent:custom", "cpu_limit": 2, "memory_limit_mb": 1024, "disk_limit_mb": 2048}


@pytest.fixture
def db():
    session = SessionLocal()
    session.execute(text(f"TRUNCATE {TABLES} CASCADE"))
    for pid in (PROJECT, OTHER):
        if session.get(Project, pid) is None:
            session.add(Project(id=pid, name=pid, root_path=f"/projects/{pid}"))
    session.commit()
    yield session
    session.rollback()
    session.execute(text(f"TRUNCATE {TABLES} CASCADE"))
    session.commit()
    session.close()


def _profile(db, name="custom", **kwargs):
    return store.create_profile(db, name=name, values={**SPEC, **kwargs.pop("values", {})}, **kwargs)


def test_shipped_example_profiles_exist_and_are_editable(db) -> None:
    names = {p["name"] for p in store.list_profiles(db)}
    assert names == SHIPPED
    target = next(p for p in store.list_profiles(db) if p["name"] == "research")
    changed = store.update_profile(db, target["id"], {"cpu_limit": 3, "egress_policy": {"mirrors": ["Example.org"]}})
    assert changed["cpu_limit"] == 3 and changed["egress_policy"] == {"mirrors": ["example.org"]}
    store.delete_profile(db, target["id"])
    assert "research" not in {p["name"] for p in store.list_profiles(db)}


def test_profile_holds_all_required_fields_and_scopes(db) -> None:
    mine = _profile(db, project_id=PROJECT, values={"env": {"MODE": "ci"}, "tools": ["git", "git", "run_command"]})
    assert mine["env"] == {"MODE": "ci"} and mine["tools"] == ["git", "run_command"]
    assert mine["egress_policy"] == {"mirrors": []} and mine["disk_limit_mb"] == 2048
    assert mine["id"] in {p["id"] for p in store.list_profiles(db, PROJECT)}
    assert mine["id"] not in {p["id"] for p in store.list_profiles(db, OTHER)}
    with pytest.raises(ConflictError):
        _profile(db, project_id=PROJECT)


@pytest.mark.parametrize("values", [
    {"image": "bad image"}, {"cpu_limit": 0}, {"memory_limit_mb": 10}, {"env": {"1BAD": "x"}},
    {"egress_policy": {"allow_all": True}}, {"egress_policy": {"mirrors": ["a b"]}}, {"tools": ["Bad Tool"]},
])
def test_invalid_profile_fields_are_rejected(db, values) -> None:
    with pytest.raises(ValidationFailed):
        _profile(db, values=values)


@pytest.mark.parametrize("host", ["unix:///var/run/docker.sock", "npipe:////./pipe/docker_engine", "tcp://",
                                  "tcp://host:99999", "/var/run/docker.sock", "tcp://h;rm -rf"])
def test_local_socket_and_malformed_docker_hosts_are_rejected(host) -> None:
    with pytest.raises(ValidationFailed):
        spec.clean_docker_host(host)


def test_remote_docker_host_is_stored_and_blank_means_local(db) -> None:
    profile = _profile(db)
    saved = workspace_config.save_config(db, PROJECT, profile["id"], "ssh://ops@build.example.org")
    assert saved["docker_host"] == "ssh://ops@build.example.org"
    assert workspace_config.save_config(db, PROJECT, profile["id"], "  ")["docker_host"] is None


def test_profile_change_reaches_only_containers_created_afterward(db) -> None:
    profile = _profile(db)
    workspace_config.save_config(db, PROJECT, profile["id"])
    before = workspace_config.effective_settings(db, PROJECT)
    store.update_profile(db, profile["id"], {"memory_limit_mb": 4096})
    after = workspace_config.effective_settings(db, PROJECT)
    assert before["profile"]["memory_limit_mb"] == 1024 and after["profile"]["memory_limit_mb"] == 4096
    snapshot = workspace_config.current_config(db, PROJECT)["profile_snapshot"]
    assert snapshot["memory_limit_mb"] == 1024


def test_default_profile_applies_without_config_and_snapshot_survives_delete(db) -> None:
    assert workspace_config.effective_settings(db, PROJECT)["profile"]["name"] == "general-development"
    profile = _profile(db)
    workspace_config.save_config(db, PROJECT, profile["id"])
    store.delete_profile(db, profile["id"])
    assert workspace_config.effective_settings(db, PROJECT)["profile"]["name"] == "custom"


def test_profile_of_another_project_cannot_be_selected(db) -> None:
    theirs = _profile(db, project_id=OTHER)
    with pytest.raises(ValidationFailed):
        workspace_config.save_config(db, PROJECT, theirs["id"])


def test_only_the_latest_ten_config_versions_are_retained(db) -> None:
    profile = _profile(db)
    for _ in range(13):
        workspace_config.save_config(db, PROJECT, profile["id"])
    workspace_config.save_config(db, OTHER, profile["id"])
    versions = [c["version"] for c in workspace_config.config_history(db, PROJECT)]
    assert versions == list(range(13, 3, -1))
    assert [c["version"] for c in workspace_config.config_history(db, OTHER)] == [1]


@given(cpu=st.floats(min_value=0.01, max_value=64, allow_nan=False), memory=st.integers(64, 262_144),
       disk=st.integers(64, 2_097_152), mirrors=st.lists(st.from_regex(r"[a-z][a-z0-9.-]{0,20}[a-z0-9]",
                                                                       fullmatch=True), max_size=5))
@hsettings(max_examples=40, deadline=None, suppress_health_check=[HealthCheck.too_slow])
def test_valid_specs_normalise_idempotently(cpu, memory, disk, mirrors) -> None:
    first = spec.clean_spec({**SPEC, "cpu_limit": cpu, "memory_limit_mb": memory, "disk_limit_mb": disk,
                             "egress_policy": {"mirrors": mirrors}})
    again = spec.clean_spec({**first, "egress_policy": first["egress_policy_json"], "env": first["env_json"],
                             "tools": first["tools_json"]})
    assert again == first


@pytest.fixture
def api(db):
    db.execute(delete(User))
    db.commit()
    accounts.create_user(db, email="wsprof-admin@example.com", password="correct-horse-battery", role="admin")
    accounts.create_user(db, email="wsprof-viewer@example.com", password="correct-horse-battery", role="viewer")
    client = TestClient(app)

    def login(email: str) -> dict:
        reply = client.post("/api/auth/login", json={"email": email, "password": "correct-horse-battery"})
        return {"Authorization": "Bearer " + reply.json()["access_token"]}

    return client, login("wsprof-admin@example.com"), login("wsprof-viewer@example.com")


def test_profile_and_workspace_config_routes(api) -> None:
    client, admin, viewer = api
    listed = client.get("/api/execution-profiles", headers=admin).json()
    assert {p["name"] for p in listed} == SHIPPED
    body = {"name": "mine", "project_id": PROJECT, **{k: v for k, v in SPEC.items()}}
    created = client.post("/api/execution-profiles", json=body, headers=admin)
    assert created.status_code == 201
    pid = created.json()["id"]
    assert client.put(f"/api/execution-profiles/{pid}", json={"cpu_limit": 3}, headers=admin).json()["cpu_limit"] == 3
    url = f"/api/projects/{PROJECT}/workspace-config"
    assert client.get(url, headers=admin).json() is None
    saved = client.put(url, json={"profile_id": pid, "docker_host": "tcp://remote.example.org:2376"}, headers=admin)
    assert saved.status_code == 200 and saved.json()["version"] == 1
    assert client.put(url, json={"profile_id": pid, "docker_host": "unix:///var/run/docker.sock"},
                      headers=admin).status_code == 422
    assert len(client.get(url + "/versions", headers=admin).json()) == 1
    assert client.put(f"/api/execution-profiles/{pid}", json={"cpu_limit": 1}, headers=viewer).status_code == 403
    assert client.delete(f"/api/execution-profiles/{pid}", headers=admin).status_code == 204
