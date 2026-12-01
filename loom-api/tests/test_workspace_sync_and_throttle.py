"""Unit and route tests for M11 workspace sync (12.3) and swarm throttle/topology (12.4)."""
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from lib.db import SessionLocal
from main import app
from models.agent import Agent
from models.project import Project
from models.run import Run
from models.usage import UsageLedger
from models.work import Mission, Task
from models.worktree import Worktree
from rbac import accounts
from scheduler.throttle import (
    WorkspaceThrottleIn,
    build_swarm_topology,
    check_workspace_quota,
    get_workspace_cap,
    set_workspace_cap,
)
from workspace.vscode_workspace import compute_workspace_diff, sync_workspace_folders

PASSWORD = "correct-horse-battery"
TABLES = "projects, agents, settings, users, events"


@pytest.fixture
def db():
    session = SessionLocal()
    session.execute(text(f"TRUNCATE {TABLES} CASCADE"))
    session.commit()
    yield session
    session.rollback()
    session.execute(text(f"TRUNCATE {TABLES} CASCADE"))
    session.commit()
    session.close()


@pytest.fixture
def client() -> TestClient:
    return TestClient(app)


def _admin_headers(db, client: TestClient) -> dict[str, str]:
    accounts.create_user(db, email="sync-admin@example.com", password=PASSWORD, role="admin")
    reply = client.post("/api/auth/login", json={"email": "sync-admin@example.com", "password": PASSWORD})
    assert reply.status_code == 200, reply.text
    return {"Authorization": "Bearer " + reply.json()["access_token"]}


def test_compute_workspace_diff_detects_added_removed_and_unchanged() -> None:
    folders = [
        {"id": "alpha", "name": "Alpha", "host_path": "/srv/alpha", "container_path": "/projects/alpha"},
        {"id": "gamma", "name": "Gamma", "host_path": "/srv/gamma", "container_path": "/projects/gamma"},
    ]
    known = [
        {"id": "alpha", "name": "Alpha", "root_path": "/projects/alpha", "mount_path": "/srv/alpha"},
        {"id": "beta", "name": "Beta", "root_path": "/projects/beta", "mount_path": "/srv/beta"},
    ]
    diff = compute_workspace_diff(folders, known)
    assert [f["id"] for f in diff["added"]] == ["gamma"]
    assert [p["id"] for p in diff["removed"]] == ["beta"]
    assert diff["unchanged"] == ["alpha"]


def test_sync_workspace_folders_dry_run_and_apply(db, tmp_path: Path) -> None:
    db.add(Project(id="legacy", name="Legacy", root_path="/projects/legacy", mount_path="/tmp/legacy"))
    db.commit()

    folders = [
        {"id": "alpha", "name": "Alpha", "host_path": str(tmp_path / "alpha"), "container_path": "/projects/alpha"},
    ]
    dry = sync_workspace_folders(db, folders, apply=False)
    assert dry["applied"] is False
    assert [f["id"] for f in dry["added"]] == ["alpha"]
    assert [p["id"] for p in dry["removed"]] == ["legacy"]
    assert db.get(Project, "alpha") is None

    applied = sync_workspace_folders(db, folders, apply=True, archive_removed=True)
    assert applied["applied"] is True
    assert applied["created"] == ["alpha"]
    assert applied["archived"] == ["legacy"]
    assert db.get(Project, "alpha") is not None
    assert db.get(Project, "legacy").archived_at is not None


def test_sync_workspace_route(db, client: TestClient, tmp_path: Path) -> None:
    headers = _admin_headers(db, client)
    repo = tmp_path / "DeltaSvc"
    repo.mkdir()
    ws_file = tmp_path / "team.code-workspace"
    ws_file.write_text('{"folders": [{"path": "./DeltaSvc", "name": "Delta Svc"}]}', encoding="utf-8")

    bad = client.post("/api/projects/sync-workspace", json={}, headers=headers)
    assert bad.status_code == 422

    res = client.post(
        "/api/projects/sync-workspace",
        json={"workspace_path": str(ws_file), "apply": True},
        headers=headers,
    )
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["created"] == ["delta-svc"]
    assert body["total_folders"] == 1
    assert ":/projects/delta-svc:ro" in body["compose_override"]


def test_workspace_throttle_caps_and_quota_checks(db) -> None:
    db.add(Project(id="ws-one", name="Workspace One", root_path="/projects/ws-one"))
    db.commit()

    default_cap = get_workspace_cap(db, "ws-one")
    assert default_cap.max_containers == 4
    assert default_cap.paused is False

    updated = set_workspace_cap(
        db,
        WorkspaceThrottleIn(
            project_id="ws-one",
            max_containers=2,
            max_cpu_cores=2.0,
            max_memory_mb=1024,
            max_daily_tokens=500,
        ),
    )
    assert updated.max_containers == 2

    ok = check_workspace_quota(db, "ws-one", requested_containers=1, requested_cpu_cores=1.0, requested_memory_mb=512)
    assert ok.allowed is True

    over_ctr = check_workspace_quota(db, "ws-one", active_containers=2, requested_containers=1)
    assert over_ctr.allowed is False
    assert "container cap exceeded" in over_ctr.reason

    over_mem = check_workspace_quota(db, "ws-one", active_memory_mb=900, requested_memory_mb=256)
    assert over_mem.allowed is False
    assert "memory cap exceeded" in over_mem.reason

    db.add(
        UsageLedger(
            id="u1",
            project_id="ws-one",
            input_tokens=300,
            output_tokens=250,
            latency_ms=10,
        )
    )
    db.commit()
    over_tok = check_workspace_quota(db, "ws-one", requested_containers=0)
    assert over_tok.allowed is False
    assert "daily token cap exceeded" in over_tok.reason

    set_workspace_cap(db, WorkspaceThrottleIn(project_id="ws-one", paused=True))
    paused_check = check_workspace_quota(db, "ws-one", requested_containers=0, daily_tokens=0)
    assert paused_check.allowed is False
    assert paused_check.reason == "workspace is paused"


def test_swarm_topology_and_routes(db, client: TestClient) -> None:
    headers = _admin_headers(db, client)
    db.add(Project(id="swarm-p", name="Swarm Project", root_path="/projects/swarm-p"))
    db.flush()
    db.add(Agent(id="ag-1", display_name="Coder 1", project_id="swarm-p", state="online"))
    db.add(Mission(id="m-1", project_id="swarm-p", goal="Build feature X", status="running"))
    db.flush()
    db.add(
        Task(
            id="t-1",
            project_id="swarm-p",
            mission_id="m-1",
            title="Implement API",
            status="running",
            assigned_agent_id="ag-1",
        )
    )
    db.flush()
    db.add(
        Worktree(
            id="wt-1",
            project_id="swarm-p",
            task_id="t-1",
            agent_id="ag-1",
            branch="loom/t-1",
            path="/worktrees/t-1",
            base_commit="abc123",
            status="active",
        )
    )
    db.add(
        Run(
            id="r-1",
            task_id="t-1",
            project_id="swarm-p",
            agent_id="ag-1",
            status="running",
            prompt="run",
            cwd="/projects/swarm-p",
        )
    )
    db.commit()

    topo = build_swarm_topology(
        db,
        containers=[{"id": "ctr-1", "name": "sandbox-1", "status": "running", "project_id": "swarm-p", "task_id": "t-1"}],
    )
    assert topo["counts"] == {
        "projects": 1,
        "missions": 1,
        "tasks": 1,
        "agents": 1,
        "worktrees": 1,
        "containers": 1,
        "edges": 5,
    }
    relations = {(e["source"], e["relation"], e["target"]) for e in topo["edges"]}
    assert ("project:swarm-p", "has_mission", "mission:m-1") in relations
    assert ("mission:m-1", "has_task", "task:t-1") in relations
    assert ("task:t-1", "assigned_to", "agent:ag-1") in relations
    assert ("task:t-1", "uses_worktree", "worktree:wt-1") in relations
    assert ("task:t-1", "runs_in", "container:ctr-1") in relations

    th_res = client.post(
        "/api/swarms/throttle",
        json={"project_id": "swarm-p", "max_containers": 3, "paused": False},
        headers=headers,
    )
    assert th_res.status_code == 200, th_res.text
    assert th_res.json()["max_containers"] == 3

    topo_res = client.get("/api/swarms/topology?project_id=swarm-p", headers=headers)
    assert topo_res.status_code == 200, topo_res.text
    body = topo_res.json()
    assert len(body["workspaces"]) == 1
    assert body["workspaces"][0]["cap"]["max_containers"] == 3
    assert body["workspaces"][0]["active_containers"] == 1
