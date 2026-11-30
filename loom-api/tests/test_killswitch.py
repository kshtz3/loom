"""Kill switch against the real Postgres and Valkey: scopes, effects, audit, rebuild and the 2 second bound.

**Validates: Requirements 31.1, 31.2, 31.3, 31.4, 31.5, 31.6, 9.6**
"""
import math
import time
import uuid

import pytest
import redis
from fastapi.testclient import TestClient
from sqlalchemy import delete, select

from config import settings
from killswitch import service, state
from lib.db import session_scope
from lib.exceptions import KillSwitchActive, NotFoundError, ValidationFailed
from lib.leases import LeaseStore, default_store
from main import app
from models.agent import Agent
from models.audit_log import AuditLog
from models.comms import Event
from models.coordination import KillSwitchState
from models.identity import User, UserSession
from models.project import Project, ProjectAgent
from models.run import Run, Runner
from models.work import Mission, Task
from orchestrator import dispatcher, llm
from rbac import accounts, sessions
from scheduler import jobs
from lib.schemas import RunnerClaim, RunnerHello
from services import claims, runs, system

OPERATOR = {"x-loom-token": settings.api_token}
RUNNER = {"x-runner-token": settings.runner_token}
ACTIVATE = "/api/system/kill-switch/activate"
RELEASE = "/api/system/kill-switch/release"
LATENCY_RUNS = 20
RUNNER_POLL_SECONDS = 0.5
BOUND_SECONDS = 2.0


@pytest.fixture()
def valkey():
    client = redis.Redis.from_url(settings.valkey_url, socket_connect_timeout=2)
    yield client
    client.close()


@pytest.fixture(autouse=True)
def clean(valkey):
    def wipe() -> None:
        with session_scope() as db:
            db.execute(delete(KillSwitchState))
            db.execute(delete(Runner).where(Runner.id == "runner-test"))
        valkey.delete(state.STATE_KEY, state.READY_KEY)

    wipe()
    yield
    wipe()


@pytest.fixture()
def http() -> TestClient:
    return TestClient(app, headers=OPERATOR)


@pytest.fixture()
def world():
    suffix = uuid.uuid4().hex[:6]
    ids = {"p1": f"kp1-{suffix}", "p2": f"kp2-{suffix}", "a": f"ka-{suffix}", "b": f"kb-{suffix}"}
    with session_scope() as db:
        for key in ("p1", "p2"):
            db.add(Project(id=ids[key], name=key, root_path=f"/projects/{ids[key]}"))
        for key in ("a", "b"):
            db.add(Agent(id=ids[key], display_name=f"Agent {key}", runtime="ide_panel"))
        db.flush()
        for project in ("p1", "p2"):
            for agent in ("a", "b"):
                db.add(ProjectAgent(project_id=ids[project], agent_id=ids[agent]))
    yield ids
    with session_scope() as db:
        db.execute(delete(Project).where(Project.id.in_([ids["p1"], ids["p2"]])))
        db.execute(delete(Agent).where(Agent.id.in_([ids["a"], ids["b"]])))


def _task(project_id: str, status: str = "ready") -> str:
    task_id = "t-" + uuid.uuid4().hex[:10]
    with session_scope() as db:
        db.add(Task(id=task_id, project_id=project_id, title="Work", status=status,
                    touches=[f"src/{task_id}"]))
    return task_id


def _run(project_id: str, agent_id: str, status: str = "running", task_status: str = "running") -> tuple[str, str]:
    task_id = _task(project_id, task_status)
    run_id = "r-" + uuid.uuid4().hex[:10]
    with session_scope() as db:
        db.add(Run(id=run_id, task_id=task_id, project_id=project_id, agent_id=agent_id, status=status,
                   prompt="p", cwd="/x", runner_id="runner-test"))
    return run_id, task_id


def _status(model, key: str) -> str:
    with session_scope() as db:
        return db.get(model, key).status


def _audit(action: str, target: str) -> list[AuditLog]:
    with session_scope() as db:
        return list(db.scalars(select(AuditLog).where(AuditLog.action == action, AuditLog.target == target)))


def _live_session() -> str:
    with session_scope() as db:
        user = accounts.create_user(db, email=f"{uuid.uuid4().hex[:8]}@kill.test", password="correct-horse-battery",
                                    role="viewer")
        _, _ = sessions.issue(db, user)
        return db.scalars(select(UserSession.id).where(UserSession.user_id == user.id)).first()


def _revoked(session_id: str) -> bool:
    with session_scope() as db:
        return db.get(UserSession, session_id).revoked_at is not None


@pytest.fixture(autouse=True)
def _users():
    yield
    with session_scope() as db:
        db.execute(delete(User).where(User.email.like("%@kill.test")))


def test_normalize_validates_scope_and_id():
    assert state.normalize("platform", "ignored") == ""
    assert state.normalize("project", " p1 ") == "p1"
    for scope, ident in (("galaxy", "x"), ("project", ""), ("agent", None), ("agent", "x" * 65)):
        with pytest.raises(ValidationFailed):
            state.normalize(scope, ident)


@pytest.mark.parametrize("entries,project,agent,expected", [
    ({}, "p", "a", None),
    ({"platform": "pause", "project:p": "stop"}, "p", "a", ("platform", "", "pause")),
    ({"project:p": "stop", "agent:a": "pause"}, "p", "a", ("project", "p", "stop")),
    ({"agent:a": "pause"}, "p", "a", ("agent", "a", "pause")),
    ({"project:q": "stop", "agent:b": "stop"}, "p", "a", None),
])
def test_snapshot_returns_the_widest_covering_switch(entries, project, agent, expected):
    block = state.Snapshot(entries).block_for(project, agent)
    assert (block is None and expected is None) or (block.scope, block.scope_id, block.mode) == expected


def test_block_message_names_the_scope():
    assert "platform" in state.Block("platform", "", "stop").message("claim")
    assert "agent a1" in state.Block("agent", "a1", "pause").message("spawn")


def test_platform_stop_has_every_required_effect_and_audit(http, world, valkey):
    run_id, task_id = _run(world["p1"], world["a"])
    session_id = _live_session()
    reply = http.post(ACTIVATE, json={"scope": "platform", "mode": "stop"})
    assert reply.status_code == 200, reply.text
    body = reply.json()
    assert body["mirrored"] and body["runs_cancelled"] == 1 and body["sessions_revoked"] >= 1
    assert body["propagation_ms"] < BOUND_SECONDS * 1000
    assert valkey.hget(state.STATE_KEY, "platform") == b"stop"
    assert _revoked(session_id)
    assert _status(Run, run_id) == "cancelled" and _status(Task, task_id) == "ready"
    stop = http.post("/api/runner/kill-poll", json={"runner_id": "runner-test", "active_runs": [run_id]},
                     headers=RUNNER).json()
    assert stop == {"stop": [run_id], "kill_switch": True}
    with session_scope() as db, pytest.raises(KillSwitchActive):
        claims.claim(db, _task(world["p2"]), world["b"])
    assert _audit("killswitch.activate", "platform:stop")[0].actor_user_id == "service:api-token"
    with session_scope() as db:
        assert db.scalar(select(Event.id).where(Event.kind == "killswitch.activated")) is not None
    assert http.get("/api/system/kill-switch").json()["platform"]["mode"] == "stop"


def test_release_resumes_work_and_writes_audit(http, world, valkey):
    task_id = _task(world["p1"])
    http.post(ACTIVATE, json={"scope": "platform", "mode": "pause"})
    with session_scope() as db, pytest.raises(KillSwitchActive):
        claims.claim(db, task_id, world["a"])
    reply = http.post(RELEASE, json={"scope": "platform"})
    assert reply.json()["changed"] is True
    assert valkey.hget(state.STATE_KEY, "platform") is None
    with session_scope() as db:
        assert claims.claim(db, task_id, world["a"])["status"] == "running"
        claims.release(db, task_id)
    assert len(_audit("killswitch.release", "platform:pause")) == 1
    assert http.get("/api/system/kill-switch").json() == {"platform": None, "projects": [], "agents": []}


def test_release_of_an_inactive_switch_changes_nothing(world):
    with session_scope() as db:
        assert service.release(db, "project", world["p1"], "op")["changed"] is False
    assert _audit("killswitch.release", f"project:{world['p1']}:stop") == []


def test_activation_rejects_bad_input_and_unknown_targets(world):
    with session_scope() as db:
        with pytest.raises(ValidationFailed):
            service.activate(db, "platform", None, "freeze", "op")
        with pytest.raises(NotFoundError):
            service.activate(db, "project", "missing-project", "stop", "op")
        with pytest.raises(NotFoundError):
            service.activate(db, "agent", "missing-agent", "pause", "op")


def test_project_scope_covers_only_that_project_and_audits_it(http, world, monkeypatch):
    monkeypatch.setattr(settings, "legacy_host_runner_enabled", True)  # the legacy runner path is opt-in
    blocked, other = _task(world["p1"]), _task(world["p2"])
    queued_blocked, _ = _run(world["p1"], world["a"], status="queued", task_status="claimed")
    queued_other, _ = _run(world["p2"], world["a"], status="queued", task_status="claimed")
    http.post(ACTIVATE, json={"scope": "project", "scope_id": world["p1"], "mode": "pause"})
    with session_scope() as db, pytest.raises(KillSwitchActive):
        claims.claim(db, blocked, world["a"])
    with session_scope() as db:
        assert claims.claim(db, other, world["a"])["status"] == "running"
        claims.release(db, other)
        handed = [r["id"] for r in runs.claim(db, RunnerClaim(runner_id="runner-test", max_runs=16))]
    assert queued_other in handed and queued_blocked not in handed
    assert _audit("killswitch.activate", f"project:{world['p1']}:pause")[0].project_id == world["p1"]


def test_agent_scope_stops_only_that_agents_runs(http, world):
    mine, _ = _run(world["p1"], world["a"])
    theirs, _ = _run(world["p1"], world["b"])
    http.post(ACTIVATE, json={"scope": "agent", "scope_id": world["a"], "mode": "stop"})
    assert _status(Run, mine) == "cancelled" and _status(Run, theirs) == "running"
    with session_scope() as db:
        assert state.runs_to_stop(db, [mine, theirs]) == [mine]
        assert runs.hello(db, RunnerHello(runner_id="runner-test", active_runs=[theirs]))["cancel"] == []
    with pytest.raises(KillSwitchActive):
        state.require_open(world["p1"], world["a"], "spawn")
    state.require_open(world["p1"], world["b"], "spawn")


def test_pause_refuses_new_work_but_leaves_running_work_alone(http, world):
    run_id, _ = _run(world["p1"], world["a"])
    http.post(ACTIVATE, json={"scope": "project", "scope_id": world["p1"], "mode": "pause"})
    assert _status(Run, run_id) == "running"
    with session_scope() as db:
        assert state.runs_to_stop(db, [run_id]) == []
    with pytest.raises(KillSwitchActive):
        llm.chat("model", [], project_id=world["p1"])


def test_dispatch_refuses_while_a_platform_switch_is_active(http, world):
    http.post(ACTIVATE, json={"scope": "platform", "mode": "pause"})
    with session_scope() as db:
        assert dispatcher.dispatch_all(db) == "kill switch pause active: no dispatch"


def test_valkey_restart_rebuilds_state_and_leases_before_dispatch(http, world, valkey):
    http.post(ACTIVATE, json={"scope": "project", "scope_id": world["p2"], "mode": "stop"})
    task_id = _task(world["p1"])
    with session_scope() as db:
        lease = claims.claim(db, task_id, world["a"])
    valkey.flushdb()
    assert not valkey.exists(state.READY_KEY)
    with session_scope() as db:
        snap = state.load_snapshot(db)
    assert snap.block_for(world["p2"]) is not None and snap.block_for(world["p1"]) is None
    assert valkey.exists(state.READY_KEY)
    store = LeaseStore(valkey)
    assert store.holder(claims.lease_name(task_id)) == lease["lease_token"]
    assert int(valkey.get("loom:fence:task:" + task_id)) > 0
    with session_scope() as db:
        claims.release(db, task_id)


def test_hot_path_check_rebuilds_a_flushed_valkey(http, world, valkey):
    http.post(ACTIVATE, json={"scope": "platform", "mode": "stop"})
    valkey.flushdb()
    assert state.check() is not None and valkey.exists(state.READY_KEY)


def test_unreachable_valkey_fails_dispatch_closed_but_checks_still_see_the_stop(http, world, monkeypatch):
    http.post(ACTIVATE, json={"scope": "platform", "mode": "stop"})
    broken = redis.Redis(host="127.0.0.1", port=1, socket_connect_timeout=0.2)
    monkeypatch.setattr(state, "_client", lambda: broken)
    with session_scope() as db:
        with pytest.raises(state.CoordinationNotReady):
            state.load_snapshot(db)
        assert dispatcher.dispatch_all(db).startswith("dispatch refused")
        assert runs.claim(db, RunnerClaim(runner_id="runner-test")) == []
    assert state.check().scope == "platform"


def test_mirror_failure_is_reported_and_postgres_still_holds_the_switch(monkeypatch, world):
    broken = redis.Redis(host="127.0.0.1", port=1, socket_connect_timeout=0.2)
    monkeypatch.setattr(state, "_client", lambda: broken)
    with session_scope() as db:
        result = service.activate(db, "platform", None, "pause", "op")
    assert result["mirrored"] is False
    with session_scope() as db:
        assert state.active_entries(db) == {"platform": "pause"}


def test_reconcile_rebuilds_repairs_and_settles(http, world, valkey):
    http.post(ACTIVATE, json={"scope": "agent", "scope_id": world["a"], "mode": "pause"})
    valkey.flushdb()
    with session_scope() as db:
        assert state.reconcile(db).startswith("rebuilt")
        assert state.reconcile(db) == "ok"
        valkey.hset(state.STATE_KEY, "project:ghost", "stop")
        assert state.reconcile(db).startswith("repaired")
        assert state.reconcile(db) == "ok"


def test_dispatch_team_skips_agents_under_a_switch_and_skips_paused_projects(http, world):
    http.post(ACTIVATE, json={"scope": "agent", "scope_id": world["a"], "mode": "pause"})
    with session_scope() as db:
        project = db.get(Project, world["p1"])
        snap = state.load_snapshot(db)
        assert {a.id for a in dispatcher._team(db, project)} == {world["a"], world["b"]}
        assert {a.id for a in dispatcher._team(db, project, snap)} == {world["b"]}
        project.autonomous = True
        project.status = "active"
    http.post(ACTIVATE, json={"scope": "project", "scope_id": world["p1"], "mode": "pause"})
    with session_scope() as db:
        assert dispatcher.dispatch_all(db).startswith("runs=0 ide=0")


def test_coordination_job_rebuilds_and_survives_an_unreachable_valkey(world, valkey, monkeypatch):
    valkey.flushdb()
    assert jobs.run_coordination().startswith("rebuilt")
    assert jobs.run_coordination() == "ok"
    monkeypatch.setattr(state, "_client", lambda: redis.Redis(host="127.0.0.1", port=1, socket_connect_timeout=0.2))
    assert jobs.run_coordination().startswith("valkey unreachable")


def test_planning_is_deferred_not_failed_while_a_switch_covers_the_project(http, world):
    mission_id = "m-" + uuid.uuid4().hex[:8]
    with session_scope() as db:
        db.execute(delete(Mission).where(Mission.status.in_(("planning", "replanning"))))
        db.add(Mission(id=mission_id, project_id=world["p1"], goal="Plan something useful here", status="planning"))
    http.post(ACTIVATE, json={"scope": "project", "scope_id": world["p1"], "mode": "pause"})
    assert "deferred" in jobs.run_planner()
    with session_scope() as db:
        assert db.get(Mission, mission_id).status == "planning"


def _p95(values: list[float]) -> float:
    return sorted(values)[math.ceil(0.95 * len(values)) - 1]


def test_platform_stop_propagates_within_two_seconds_p95(http, world, valkey):
    """Measured_Latency: from sending the request to the last effect seen through the public API and Valkey."""
    samples: list[float] = []
    for _ in range(LATENCY_RUNS):
        run_ids = [_run(world["p1"], world["a"])[0] for _ in range(3)]
        session_id = _live_session()
        started = time.perf_counter()
        assert http.post(ACTIVATE, json={"scope": "platform", "mode": "stop"}).status_code == 200
        seen = http.post("/api/runner/kill-poll", json={"runner_id": "runner-test", "active_runs": run_ids},
                         headers=RUNNER).json()
        refused = state.check() is not None and valkey.hget(state.STATE_KEY, "platform") == b"stop"
        elapsed = time.perf_counter() - started
        assert sorted(seen["stop"]) == sorted(run_ids) and refused and _revoked(session_id)
        samples.append(elapsed)
        http.post(RELEASE, json={"scope": "platform"})
    print(f"kill switch propagation p95={_p95(samples) * 1000:.0f} ms max={max(samples) * 1000:.0f} ms n={len(samples)}")
    assert _p95(samples) + RUNNER_POLL_SECONDS < BOUND_SECONDS, samples


def test_status_payload_reports_the_kill_switch(http, world, monkeypatch):
    monkeypatch.setattr(system, "ollama_status", lambda model: {})
    http.post(ACTIVATE, json={"scope": "project", "scope_id": world["p1"], "mode": "pause"})
    with session_scope() as db:
        payload = system.status(db, None)
    assert payload["emergency_stop"] is False
    assert payload["kill_switch"]["projects"][0]["scope_id"] == world["p1"]
    assert default_store().client is default_store().client
