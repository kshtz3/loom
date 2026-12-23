"""Adversarial & integration tests for Wave 2 B2: AIDE routes, SSE, OpenAPI, and CaMeL quarantine."""
from __future__ import annotations

import asyncio
import json
import subprocess
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, select

from config import settings
from containers import spec
from containers.spec import CreateRequest
from lib.db import SessionLocal
from lib.exceptions import ValidationFailed
from lib.leases import default_store
from main import app
from models.agent import Agent, AgentRole
from models.audit_log import AuditLog
from models.comms import AgentGroupThread, AgentThreadMessage, Event
from models.durable import MissionRun
from models.ide import IdeSession, TerminalAuditLog, WorkspaceTab
from models.identity import User
from models.knowledge import KnowledgeRecord
from models.project import Project
from models.self_coding import FourGateVerdict, MetaSkillProposal, SelfAuditReport, SelfCodingTool
from models.work import Mission, Task
from orchestrator import sandbox_dispatch
from rbac import accounts
from rbac.sessions import Principal
from routers.audit_log import DESKTOP_AUDIT_ACTIONS
from routers.stream import sse_stream, stream_events
from services import events
from services.event_bus import EventBus
from workspace import clone

PASSWORD = "correct-horse-battery"
PROJ_A = "b2-alpha"
PROJ_B = "b2-beta"


def _cleanup(session) -> None:
    b2_users = select(User.id).where(User.email.like("b2-%"))
    session.execute(delete(Event).where(Event.actor.in_(b2_users)))
    session.execute(delete(FourGateVerdict).where(FourGateVerdict.reviewer.in_(b2_users)))
    for tbl in (AgentThreadMessage, AgentGroupThread, WorkspaceTab, IdeSession, MissionRun,
                KnowledgeRecord, SelfCodingTool, SelfAuditReport, MetaSkillProposal, Task, Mission, Event):
        session.execute(delete(tbl).where(tbl.project_id.in_([PROJ_A, PROJ_B])))
    session.execute(delete(Agent).where(Agent.id.in_(["b2-agent-1", "b2-explorer"])))
    session.execute(delete(AgentRole).where(AgentRole.id == "role_b2_explorer"))
    session.execute(delete(Project).where(Project.id.in_([PROJ_A, PROJ_B])))
    session.execute(delete(User).where(User.email.like("b2-%")))
    session.commit()
    client = default_store().client
    for prefix in ("loom:atlas:map:b2-", "aide:wiki:b2-"):
        keys = list(client.scan_iter(match=f"{prefix}*", count=200))
        if keys:
            client.delete(*keys)


@pytest.fixture
def env_bed(tmp_path: Path):
    """Set up isolated projects, users (admin, project maintainer, project viewer), and agents."""
    session = SessionLocal()
    _cleanup(session)
    root_a, root_b, ws_root = tmp_path / "proj_a", tmp_path / "proj_b", tmp_path / "workspaces"
    (root_a / "src").mkdir(parents=True)
    (root_a / "docs").mkdir(parents=True)
    (root_a / "src" / "app.py").write_text("class Engine:\n    def run(self) -> int:\n        return 1\n")
    (root_a / "src" / "ui.ts").write_text("export function renderDock(): void {}\n")
    (root_a / "docs" / "guide.md").write_text("# AIDE Guide\n\nHot wiki content about Engine.\n")
    root_b.mkdir(parents=True)
    (ws_root / PROJ_A).mkdir(parents=True)

    admin = accounts.create_user(session, email="b2-admin@example.com", password=PASSWORD, role="admin")
    maint_a = accounts.create_user(session, email="b2-maint@example.com", password=PASSWORD, role="maintainer")
    viewer_only = accounts.create_user(session, email="b2-viewer@example.com", password=PASSWORD, role="viewer")
    session.add(Project(id=PROJ_A, name="B2 Alpha", root_path=str(root_a), worktree_root=str(ws_root / PROJ_A)))
    session.add(Project(id=PROJ_B, name="B2 Beta", root_path=str(root_b), worktree_root=str(ws_root / PROJ_B)))
    session.flush()
    session.add(AgentRole(id="role_b2_explorer", project_id=PROJ_A, scope_key=PROJ_A, name="explorer_researcher",
                          description="Explorer", allowed_tool_groups=["files", "knowledge"], risk_ceiling="low"))
    session.flush()
    session.add(Agent(id="b2-agent-1", display_name="Backend Bot", state="working"))
    session.add(Agent(id="b2-explorer", display_name="Explorer Bot", role_id="role_b2_explorer"))
    session.commit()
    accounts.set_membership(session, maint_a.id, PROJ_A, "maintainer")
    accounts.set_membership(session, viewer_only.id, PROJ_A, "viewer")

    client = TestClient(app)
    toks = {
        k: client.post("/api/auth/login", json={"email": email, "password": PASSWORD}).json()["access_token"]
        for k, email in (("admin", "b2-admin@example.com"), ("maint_a", "b2-maint@example.com"), ("viewer_a", "b2-viewer@example.com"))
    }
    yield {
        "db": session, "client": client,
        "admin": {"Authorization": f"Bearer {toks['admin']}"},
        "maint_a": {"Authorization": f"Bearer {toks['maint_a']}"},
        "viewer_a": {"Authorization": f"Bearer {toks['viewer_a']}"},
        "service": {"x-loom-token": settings.api_token},
        "root_a": root_a, "ws_root": ws_root, "admin_user": admin,
    }
    session.rollback()
    _cleanup(session)
    session.close()


def test_desktop_audit_operator_only_and_allowlist(env_bed) -> None:
    """Service tokens, agent tokens, non-admins get 403; only allowlisted operator actions succeed."""
    client: TestClient = env_bed["client"]
    url = "/api/audit/desktop-event"
    payload = {"action": "desktop.terminal.elevated", "project_id": PROJ_A, "path": "/work", "details": {"command": "id"}}

    assert client.post(url, json=payload).status_code == 401
    assert client.post(url, headers=env_bed["service"], json=payload).status_code == 403
    assert client.post(url, headers=env_bed["maint_a"], json=payload).status_code == 403
    assert client.post(url, headers=env_bed["viewer_a"], json=payload).status_code == 403

    from routers.audit_log import DesktopEventIn, record_desktop_event

    agent_req = SimpleNamespace(state=SimpleNamespace(principal=Principal(user_id="agent:bot", role="admin", service=False)))
    with pytest.raises(Exception) as exc_info:
        record_desktop_event(DesktopEventIn(**payload), agent_req, env_bed["db"])
    assert getattr(exc_info.value, "status_code", None) == 403

    bad = client.post(url, headers=env_bed["admin"], json={"action": "desktop.evil.exec", "project_id": PROJ_A})
    assert bad.status_code == 422

    for action in sorted(DESKTOP_AUDIT_ACTIONS):
        resp = client.post(
            url,
            headers=env_bed["admin"],
            json={"action": action, "project_id": PROJ_A, "path": "/repo/app.py", "details": {"secret": "sk-test-1234567890abcdef"}},
        )
        assert resp.status_code == 201, resp.text
        body = resp.json()
        assert body["action"] == action
        assert body["outcome"] == ("denied" if action.endswith("_denied") else "success")
        assert "sk-test-1234567890abcdef" not in json.dumps(body)

    rows = list(env_bed["db"].scalars(select(AuditLog.action).where(AuditLog.project_id == PROJ_A)))
    assert set(DESKTOP_AUDIT_ACTIONS) <= set(rows)
    term_rows = list(env_bed["db"].scalars(select(TerminalAuditLog.action).where(TerminalAuditLog.project_id == PROJ_A)))
    assert "desktop.terminal.elevated" in term_rows


def test_sse_headers_and_run_done_event(env_bed) -> None:
    """SSE stream emits Cache-Control: no-cache, no-transform, X-Accel-Buffering: no, and event: done."""
    db = env_bed["db"]
    db.add(Mission(id="b2-mis-sse", project_id=PROJ_A, goal="SSE test", status="running"))
    db.flush()
    db.add(MissionRun(id="b2-run-done", mission_id="b2-mis-sse", project_id=PROJ_A, status="completed"))
    db.add(MissionRun(id="b2-run-live", mission_id="b2-mis-sse", project_id=PROJ_A, status="running"))
    db.commit()

    async def _verify() -> None:
        req = SimpleNamespace(state=SimpleNamespace(principal=Principal(user_id="usr-1", role="admin", service=False)))
        resp = await stream_events(req, project_id=[PROJ_A], run_id="b2-run-done", last_event_id=None)
        assert resp.headers["Cache-Control"] == "no-cache, no-transform"
        assert resp.headers["X-Accel-Buffering"] == "no"
        first = await asyncio.wait_for(resp.body_iterator.__anext__(), timeout=2.0)
        second = await asyncio.wait_for(resp.body_iterator.__anext__(), timeout=2.0)
        await resp.body_iterator.aclose()
        assert first == ": connected\n\n"
        assert second.startswith("event: done\n")
        assert json.loads(second.splitlines()[1][6:])["run_id"] == "b2-run-done"

        bus = EventBus(settings.valkey_url)
        await bus.start()
        try:
            assert await bus.wait_ready(5.0)
            stream = sse_stream(bus, {PROJ_A}, keepalive=0.2, run_id="b2-run-live")
            assert await asyncio.wait_for(stream.__anext__(), timeout=2.0) == ": connected\n\n"
            bus.publish(events.envelope({
                "type": "event",
                "event": {"id": 99, "ts": "2026-12-22T00:00:00Z", "kind": "run.completed", "actor": "orch",
                          "project_id": PROJ_A, "summary": "done", "data": {"run_id": "b2-run-live", "status": "completed"}},
            }))
            frames: list[str] = []
            for _ in range(12):
                frame = await asyncio.wait_for(stream.__anext__(), timeout=3.0)
                if frame.startswith(": ping"):
                    continue
                frames.append(frame)
                if frame.startswith("event: done\n"):
                    break
            await stream.aclose()
            assert any("event: run.completed\n" in f for f in frames)
            assert any(f.startswith("event: done\n") for f in frames)
        finally:
            await bus.stop()

    asyncio.run(_verify())


def test_ide_sessions_tabs_isolation_and_git_clone(env_bed, monkeypatch: pytest.MonkeyPatch) -> None:
    """IDE sessions/tabs CRUD enforces multi-project isolation; git clone validates SSRF and clones."""
    client: TestClient = env_bed["client"]
    created = client.post(
        "/api/ide/sessions",
        headers=env_bed["maint_a"],
        json={"project_id": PROJ_A, "client_kind": "desktop", "host_os": "windows", "active_view": "workbench"},
    )
    assert created.status_code == 201, created.text
    sid = created.json()["id"]

    # Create a session in PROJ_B as admin; maint_a must not access or modify it.
    sess_b = client.post(
        "/api/ide/sessions",
        headers=env_bed["admin"],
        json={"project_id": PROJ_B, "client_kind": "browser"},
    ).json()["id"]
    assert client.patch(f"/api/ide/sessions/{sess_b}", headers=env_bed["maint_a"], json={"active_view": "git"}).status_code == 403
    assert client.get(f"/api/ide/sessions/{sess_b}/tabs", headers=env_bed["maint_a"]).status_code == 403

    listed = client.get("/api/ide/sessions", headers=env_bed["maint_a"])
    assert listed.status_code == 200 and [s["id"] for s in listed.json()] == [sid]

    patched = client.patch(f"/api/ide/sessions/{sid}", headers=env_bed["maint_a"], json={"active_view": "code", "status": "active"})
    assert patched.status_code == 200 and patched.json()["active_view"] == "code"

    bad_tab = client.put(
        f"/api/ide/sessions/{sid}/tabs",
        headers=env_bed["maint_a"],
        json={"tabs": [{"tab_kind": "editor", "title": "bad", "file_path": "../etc/passwd"}]},
    )
    assert bad_tab.status_code == 422

    saved_tabs = client.put(
        f"/api/ide/sessions/{sid}/tabs",
        headers=env_bed["maint_a"],
        json={"active_tab_id": "tab-main", "tabs": [{"id": "tab-main", "tab_kind": "editor", "title": "app.py", "file_path": "src/app.py", "pinned": True}]},
    )
    assert saved_tabs.status_code == 200 and saved_tabs.json()["active_tab_id"] == "tab-main"
    got_tabs = client.get(f"/api/ide/sessions/{sid}/tabs", headers=env_bed["maint_a"])
    assert got_tabs.status_code == 200 and got_tabs.json()["tabs"][0]["file_path"] == "src/app.py"

    # Git clone endpoint: SSRF blocked + mocked clone succeeds.
    assert client.post(
        f"/api/projects/{PROJ_A}/git/clone",
        headers=env_bed["maint_a"],
        json={"repo_url": "http://127.0.0.1/private.git"},
    ).status_code == 403

    monkeypatch.setattr(settings, "workspaces_root", str(env_bed["ws_root"]))
    async def _pub_dns(_h: str, _p: int) -> list[str]:
        return ["93.184.216.34"]

    def _fake_runner(args, _env, _timeout):
        Path(args[-1]).mkdir(parents=True, exist_ok=True)
        (Path(args[-1]) / "README.md").write_text("# cloned")
        return subprocess.CompletedProcess(args, 0, "", "")

    monkeypatch.setattr(clone.validate_clone_url, "__defaults__", (None, _pub_dns))
    monkeypatch.setattr(
        clone.connect_repository,
        "__kwdefaults__",
        {**(clone.connect_repository.__kwdefaults__ or {}), "resolver": _pub_dns, "runner": _fake_runner},
    )
    monkeypatch.setattr(clone, "_run_git", _fake_runner)
    cloned = client.post(
        f"/api/projects/{PROJ_A}/git/clone",
        headers=env_bed["maint_a"],
        json={"repo_url": "https://git.example.com/org/aide.git"},
    )
    assert cloned.status_code == 200, cloned.text
    assert cloned.json()["clone_status"] == "cloned"


def test_threads_topology_and_orchestrator_dispatch(env_bed) -> None:
    """Group threads enforce ordering, mentions, Valkey SSE, topology snapshot, and dispatch."""
    client: TestClient = env_bed["client"]
    thr = client.post(
        f"/api/projects/{PROJ_A}/threads",
        headers=env_bed["maint_a"],
        json={"title": "Wave 2 sync", "topic": "architecture", "participants": ["b2-agent-1"]},
    )
    assert thr.status_code == 201, thr.text
    tid = thr.json()["id"]

    msg1 = client.post(
        f"/api/threads/{tid}/messages",
        headers=env_bed["maint_a"],
        json={"sender_kind": "user", "content": "Hello @b2-agent-1 please check src/app.py"},
    )
    assert msg1.status_code == 201 and msg1.json()["seq"] == 1
    assert "b2-agent-1" in msg1.json()["mentions"]

    msg2 = client.post(
        f"/api/threads/{tid}/messages",
        headers=env_bed["admin"],
        json={"sender_kind": "agent", "sender_agent_id": "b2-agent-1", "content": "Checked", "parent_message_id": msg1.json()["id"]},
    )
    assert msg2.status_code == 201 and msg2.json()["seq"] == 2
    assert [m["seq"] for m in client.get(f"/api/threads/{tid}/messages", headers=env_bed["maint_a"]).json()] == [1, 2]

    thr_b = client.post(f"/api/projects/{PROJ_B}/threads", headers=env_bed["admin"], json={"title": "Secret B"}).json()["id"]
    assert client.get(f"/api/threads/{thr_b}/messages", headers=env_bed["maint_a"]).status_code == 403

    topo = client.get(f"/api/projects/{PROJ_A}/topology", headers=env_bed["maint_a"])
    assert topo.status_code == 200, topo.text
    assert topo.json()["tiers"] == ["incoming", "orchestrator", "specialists", "checkers_gates"]
    assert any(n["id"] == "orchestrator:aide" for n in topo.json()["nodes"])

    assert client.post("/api/orchestrator/dispatch", headers=env_bed["viewer_a"]).status_code == 403
    assert client.post("/api/orchestrator/dispatch", headers=env_bed["maint_a"]).status_code == 200
    disp = client.post("/api/orchestrator/dispatch", headers=env_bed["admin"], json={"project_id": PROJ_A})
    assert disp.status_code == 200, disp.text
    assert "capacity" in disp.json() and "sandbox_free" in disp.json()["capacity"]


def test_atlas_repomap_wiki_cache_and_ledger_staleness(env_bed) -> None:
    """Atlas /files/map caches in Valkey; PUT /files/content invalidates map/wiki & marks ledger stale."""
    client: TestClient = env_bed["client"]
    first_map = client.get(f"/api/projects/{PROJ_A}/files/map", headers=env_bed["maint_a"])
    assert first_map.status_code == 200, first_map.text
    m1 = first_map.json()
    assert m1["cache_hit"] is False and m1["file_count"] >= 3
    names = {s["name"] for s in m1["symbols"]}
    assert {"Engine", "run", "renderDock"} <= names

    second_map = client.get(f"/api/projects/{PROJ_A}/files/map", headers=env_bed["maint_a"])
    assert second_map.status_code == 200 and second_map.json()["cache_hit"] is True

    verified = client.post(
        f"/api/projects/{PROJ_A}/ledger/verify",
        headers=env_bed["maint_a"],
        json={"entry_id": "proof-engine", "file_paths": ["src/app.py"], "note": "initial proof"},
    )
    assert verified.status_code == 200, verified.text
    assert verified.json()["status"] == "verified"

    wiki_1 = client.get(f"/api/projects/{PROJ_A}/wiki", headers=env_bed["maint_a"])
    assert wiki_1.status_code == 200 and wiki_1.json()["cache_hit"] is False
    wiki_2 = client.get(f"/api/projects/{PROJ_A}/wiki", headers=env_bed["maint_a"])
    assert wiki_2.status_code == 200 and wiki_2.json()["cache_hit"] is True

    q_resp = client.post(f"/api/projects/{PROJ_A}/wiki/query", headers=env_bed["maint_a"], json={"question": "Engine"})
    assert q_resp.status_code == 200 and len(q_resp.json()["sources"]) >= 1
    assert client.post(f"/api/projects/{PROJ_A}/wiki/audit", headers=env_bed["maint_a"]).status_code == 200

    # Writing src/app.py must invalidate Atlas + Wiki caches and mark proof-engine stale.
    put_resp = client.put(
        f"/api/projects/{PROJ_A}/files/content",
        headers=env_bed["maint_a"],
        json={"path": "src/app.py", "content": "class Engine:\n    def run(self) -> int:\n        return 2\n"},
    )
    assert put_resp.status_code == 200, put_resp.text
    assert client.get(f"/api/projects/{PROJ_A}/files/map", headers=env_bed["maint_a"]).json()["cache_hit"] is False
    assert client.get(f"/api/projects/{PROJ_A}/wiki", headers=env_bed["maint_a"]).json()["cache_hit"] is False
    ledger = client.get(f"/api/projects/{PROJ_A}/ledger", headers=env_bed["maint_a"]).json()
    assert ledger["stale_count"] >= 1


def _route_has_schema(route: Any) -> bool:
    if getattr(route, "response_model", None) is not None or getattr(route, "status_code", None) in {204, 304}:
        return True
    return any(
        isinstance(info, dict) and (info.get("model") or info.get("content"))
        for info in (getattr(route, "responses", None) or {}).values()
    )


def _collect_openapi_problems(target_app: Any) -> list[str]:
    ignored = {"/openapi.json", "/docs", "/docs/oauth2-redirect", "/redoc"}
    problems: list[str] = []
    for route in getattr(target_app, "routes", []):
        methods = getattr(route, "methods", None)
        path = getattr(route, "path", "")
        if not methods or path in ignored or not getattr(route, "include_in_schema", True):
            continue
        has_summary = bool((getattr(route, "summary", None) or "").strip())
        if not has_summary or not _route_has_schema(route):
            problems.append(f"{sorted(methods)} {path}")
    return problems


def test_openapi_schema_completeness_and_self_coding_metrics(env_bed) -> None:
    """Every /api route has a summary and response schema; self-coding and metrics endpoints work."""
    problems = _collect_openapi_problems(app)
    assert problems == [], f"OpenAPI findings remain: {problems}"
    schema = app.openapi()
    assert "/api/metrics" in schema["paths"] and "/api/audit/desktop-event" in schema["paths"]

    client: TestClient = env_bed["client"]
    assert client.get("/api/metrics", headers=env_bed["admin"]).status_code == 200
    gen = client.post(
        "/api/self-coding/tools/generate",
        headers=env_bed["admin"],
        json={"name": "b2-tool", "kind": "analyzer", "source": "internal", "project_id": PROJ_A},
    )
    assert gen.status_code == 201 and gen.json()["status"] == "pending"
    tid = gen.json()["id"]
    assert client.get("/api/self-coding/tools", headers=env_bed["admin"], params={"project_id": PROJ_A}).status_code == 200
    assert client.post(f"/api/self-coding/tools/{tid}/verify", headers=env_bed["admin"]).json()["status"] == "verifying"
    assert client.post(
        "/api/self-coding/verdicts",
        headers=env_bed["admin"],
        json={"artifact_id": tid, "artifact_type": "tool", "gate": "critic", "verdict": "pass", "reviewer": "critic"},
    ).status_code == 201
    assert client.post(
        "/api/self-coding/audit/report",
        headers=env_bed["admin"],
        json={"scope": "b2", "findings": [], "risk_level": "low", "auditor": "auditor", "project_id": PROJ_A},
    ).status_code == 201
    prop = client.post(
        "/api/self-coding/skills/propose",
        headers=env_bed["admin"],
        json={"title": "b2 skill", "description": "desc", "proposed_by": "b2", "project_id": PROJ_A},
    )
    assert prop.status_code == 201
    pid = prop.json()["proposal_id"]
    decided = client.post(
        f"/api/self-coding/skills/proposals/{pid}/decide",
        headers=env_bed["admin"],
        json={"decision": "approve", "decided_by": "admin"},
    )
    assert decided.status_code == 200 and decided.json()["status"] == "approved"


def test_quarantined_explorer_env_and_fail_closed_cell_acl(env_bed, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Explorer/reviewer roles receive LOOM_QUARANTINED_EXPLORER=true; CellAcl & container caps stay fail-closed."""
    env_exp = sandbox_dispatch.agent_env("tok-1", role="explorer_researcher", allowed_tools="file_read,file_write,shell", writable_paths="src/**")
    assert env_exp["LOOM_QUARANTINED_EXPLORER"] == "true"
    assert env_exp["LOOM_ALLOWED_TOOLS"] == "file_list,file_read"
    assert "LOOM_WRITABLE_PATHS" not in env_exp

    env_rev = sandbox_dispatch.agent_env("tok-2", role="appsec_reviewer", allowed_tools="shell,git")
    assert env_rev["LOOM_QUARANTINED_EXPLORER"] == "true"
    assert env_rev["LOOM_ALLOWED_TOOLS"] == "file_list,file_read"

    env_eng = sandbox_dispatch.agent_env("tok-3", role="backend_engineer", allowed_tools="file_read,file_write", writable_paths="src/**")
    assert "LOOM_QUARANTINED_EXPLORER" not in env_eng
    assert env_eng["LOOM_ALLOWED_TOOLS"] == "file_read,file_write"

    # Profile env cannot override LOOM_QUARANTINED_EXPLORER=true or widen tools in containers/spec.py.
    profile = {"image": "loom-agent:local", "cpu_limit": 1, "memory_limit_mb": 256, "disk_limit_mb": 64,
               "env": {"LOOM_QUARANTINED_EXPLORER": "false"}, "egress_policy": {"mirrors": []}}
    kwargs = spec.create_kwargs("sbx-q", profile, {}, [], [], ["loom-b2-cell-default"], None, None, extra_env=env_exp)
    assert kwargs["environment"]["LOOM_QUARANTINED_EXPLORER"] == "true"
    assert kwargs["environment"]["LOOM_ALLOWED_TOOLS"] == "file_list,file_read"
    assert kwargs["cap_drop"] == ["ALL"] and kwargs["read_only"] is True and kwargs["user"] == "10001:10001"
    assert "no-new-privileges" in kwargs["security_opt"]

    # Fail-closed CellAcl: empty allowed_roles denies, mismatched project denies, malformed headroom denies.
    proj = env_bed["db"].get(Project, PROJ_A)
    with pytest.raises(ValidationFailed):
        sandbox_dispatch._authorize_cell(proj, {"credential": {"project_id": PROJ_A, "allowed_roles": []}}, "backend_engineer")
    with pytest.raises(ValidationFailed):
        sandbox_dispatch._authorize_cell(proj, {"credential": {"project_id": PROJ_B, "allowed_roles": ["backend_engineer"]}}, "backend_engineer")
    with pytest.raises(ValidationFailed):
        sandbox_dispatch._authorize_cell(proj, "bad-headroom", "backend_engineer")

    # Full sandbox_dispatch.start with explorer_researcher agent passes LOOM_QUARANTINED_EXPLORER=true.
    captured: list[CreateRequest] = []
    class _FakeMgr:
        def create(self, _pid, _prof, req: CreateRequest, pooled=False) -> dict:
            captured.append(req)
            return {"id": "cid-q1", "name": "loom-sbx-q1", "image": "loom-agent:local"}
        def start(self, _pid, cid) -> dict:
            return {"id": cid, "name": "loom-sbx-q1", "image": "loom-agent:local"}
        def destroy(self, _pid, _cid) -> None:
            return None

    wt = tmp_path / "wt-q"
    wt.mkdir()
    monkeypatch.setattr(sandbox_dispatch.budgets, "check_call", lambda *a, **kw: SimpleNamespace(allowed=True))
    monkeypatch.setattr(sandbox_dispatch.credential_resolve, "ensure_agent_pool_headroom", lambda *a, **kw: {"pool_id": None, "credential": None})
    monkeypatch.setattr(sandbox_dispatch.worktrees, "create_worktree", lambda *a, **kw: {"path": str(wt)})
    monkeypatch.setattr(sandbox_dispatch.container_service, "manager_for", lambda *a, **kw: (_FakeMgr(), {"profile": profile}))
    monkeypatch.setattr(sandbox_dispatch.claims, "hold", lambda *a, **kw: None)
    monkeypatch.setattr(sandbox_dispatch.claims, "begin_attempt", lambda *a, **kw: SimpleNamespace(id="att-q1"))
    monkeypatch.setattr(sandbox_dispatch.runs, "create", lambda *a, **kw: SimpleNamespace(id="run-q1", cwd="", status="queued"))
    monkeypatch.setattr(sandbox_dispatch.tasks, "set_status", lambda *a, **kw: None)
    monkeypatch.setattr(sandbox_dispatch.agents, "touch", lambda *a, **kw: None)
    monkeypatch.setattr(sandbox_dispatch.events, "record", lambda *a, **kw: None)

    explorer_agent = env_bed["db"].get(Agent, "b2-explorer")
    task = Task(
        id="t-q-1",
        project_id=PROJ_A,
        title="Investigate auth flow",
        description="Read auth files only",
        component="auth",
        touches=[],
        status="ready",
    )
    assert sandbox_dispatch.start(env_bed["db"], proj, task, explorer_agent) is True
    assert captured and captured[0].env.get("LOOM_QUARANTINED_EXPLORER") == "true"
    assert captured[0].env.get("LOOM_ALLOWED_TOOLS") == "file_list,file_read"
