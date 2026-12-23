"""Unit tests for Wave 2 Shard B1: CORS, capacity, watchdog, chat, loop, events, wiki cache, and proof ledger."""
from __future__ import annotations

import hashlib
import uuid
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
import redis
from fastapi.testclient import TestClient
from sqlalchemy import delete, select

import config
import main
from lib.db import session_scope
from lib.exceptions import ValidationFailed
from lib.timeutil import utcnow
from models.agent import Agent
from models.comms import AgentGroupThread, AgentMessage, AgentThreadMessage, ChatMessage, Event
from models.coordination import Evidence, WorkflowCheckpoint
from models.durable import MissionEvent, MissionRun
from models.knowledge import KnowledgeRecord
from models.mcp_api_key import McpApiKey
from models.project import Project, ProjectAgent
from models.run import Run
from models.work import Mission, Task
from orchestrator import capacity, chat, dispatcher, llm, loop_engine, loop_handlers, watchdog
from services import agent_messages, durable_engine, event_bus, events, proof_ledger, wiki_cache


class _FakeRedis:
    def __init__(self) -> None:
        self.store: dict[str, str] = {}

    def get(self, key: str) -> str | None:
        return self.store.get(key)

    def setex(self, key: str, _ttl: int, value: str) -> None:
        self.store[key] = value

    def scan_iter(self, match: str = "*", count: int = 200):
        prefix = match.rstrip("*")
        for key in list(self.store):
            if key.startswith(prefix):
                yield key

    def delete(self, *keys: str) -> int:
        return sum(1 for key in keys if self.store.pop(key, None) is not None)


class _BrokenRedis:
    def get(self, _key: str) -> None:
        raise redis.ConnectionError("valkey down")

    def setex(self, _key: str, _ttl: int, _value: str) -> None:
        raise redis.ConnectionError("valkey down")

    def scan_iter(self, match: str = "*", count: int = 200):
        raise redis.ConnectionError("valkey down")

    def delete(self, *keys: str) -> int:
        raise redis.ConnectionError("valkey down")


def _new_project(db, tmp_path: Path | None = None, *, autonomous: bool = True) -> Project:
    pid = f"b1-{uuid.uuid4().hex[:8]}"
    project = Project(
        id=pid, name=f"B1 {pid}", root_path=str(tmp_path) if tmp_path else "",
        status="active", autonomous=autonomous, autonomy_mode="autonomous",
    )
    db.add(project)
    db.flush()
    return project


def _new_agent(
    db, project_id: str, *, runtime: str = "loom_agent", state: str = "idle",
    display_name: str = "Nemotron Worker", max_concurrency: int = 1, retired: bool = False,
) -> Agent:
    aid = f"ag-{uuid.uuid4().hex[:8]}"
    agent = Agent(
        id=aid, display_name=display_name, runtime=runtime, project_id=project_id,
        state=state, accepting_work=True, max_concurrency=max_concurrency,
        retired_at=utcnow() if retired else None, last_heartbeat=utcnow(),
    )
    db.add(agent)
    db.flush()
    db.add(ProjectAgent(project_id=project_id, agent_id=aid))
    db.flush()
    return agent


def _cleanup(db, project_id: str) -> None:
    db.rollback()
    task_ids = list(db.scalars(select(Task.id).where(Task.project_id == project_id)))
    if task_ids:
        db.execute(delete(Evidence).where(Evidence.task_id.in_(task_ids)))
    for model, col in (
        (Run, Run.project_id), (AgentThreadMessage, AgentThreadMessage.project_id),
        (AgentGroupThread, AgentGroupThread.project_id), (AgentMessage, AgentMessage.project_id),
        (KnowledgeRecord, KnowledgeRecord.project_id), (Task, Task.project_id),
        (Mission, Mission.project_id), (ProjectAgent, ProjectAgent.project_id),
        (Event, Event.project_id), (ChatMessage, ChatMessage.project_id),
        (Agent, Agent.project_id), (Project, Project.id),
    ):
        db.execute(delete(model).where(col == project_id))
    db.execute(delete(WorkflowCheckpoint).where(WorkflowCheckpoint.workflow_key.like(f"%{project_id}%")))
    db.execute(delete(McpApiKey).where(McpApiKey.name.like(f"b1-{project_id}%")))
    db.commit()


def test_cors_origins_and_config_flag(monkeypatch: pytest.MonkeyPatch) -> None:
    assert config.settings.dev_cors_enabled is False
    prod = main.allowed_cors_origins(dev_cors_enabled=False)
    assert {"tauri://localhost", "http://tauri.localhost", "https://tauri.localhost"} <= set(prod)
    assert "http://localhost:5173" not in prod and "http://127.0.0.1:5173" not in prod
    dev = main.allowed_cors_origins(dev_cors_enabled=True)
    assert {"http://localhost:5173", "http://127.0.0.1:5173"} <= set(dev)

    client = TestClient(main.app)
    ok = client.options("/api/v1/projects", headers={
        "Origin": "tauri://localhost", "Access-Control-Request-Method": "GET",
    })
    assert ok.status_code == 200 and ok.headers.get("access-control-allow-origin") == "tauri://localhost"
    denied = client.options("/api/v1/projects", headers={
        "Origin": "http://localhost:5173", "Access-Control-Request-Method": "GET",
    })
    assert denied.headers.get("access-control-allow-origin") is None

    monkeypatch.setenv("LOOM_DEV_CORS_ENABLED", "true")
    monkeypatch.setenv("LOOM_DATABASE_URL", "sqlite:///:memory:")
    monkeypatch.setenv("LOOM_API_TOKEN", "operator-token-0123456789")
    monkeypatch.setenv("LOOM_RUNNER_TOKEN", "runner-token-0123456789")
    assert config.load_settings().dev_cors_enabled is True


def test_capacity_snapshot_includes_sandbox_free() -> None:
    with session_scope() as db:
        project = _new_project(db)
        try:
            _new_agent(db, project.id, runtime="loom_agent", max_concurrency=3)
            _new_agent(db, project.id, runtime="ide_panel", max_concurrency=1)
            task = Task(id=f"t-{uuid.uuid4().hex[:8]}", project_id=project.id, title="Box", status="running")
            db.add(task)
            db.flush()
            db.add(Run(
                id=f"r-{uuid.uuid4().hex[:8]}", task_id=task.id, project_id=project.id,
                status="running", prompt="go", cwd="/work", runner_id="sandbox:abc123def456",
            ))
            db.commit()
            snap = capacity.snapshot(db)
            assert snap["sandbox_in_use"] >= 1 and snap["sandbox_free"] >= 2
            assert snap["sandbox_capacity"] == snap["sandbox_in_use"] + snap["sandbox_free"]
            assert snap["total_capacity"] == snap["headless_capacity"] + snap["ide_capacity"] + snap["sandbox_free"]
            assert snap["limiting_factor"] != "host runner slots"

            orphan_no_run = Task(
                id=f"t-{uuid.uuid4().hex[:8]}",
                project_id=project.id,
                title="Orphan No Run",
                status="running",
                assigned_agent_id=None,
                updated_at=utcnow() - timedelta(minutes=5),
            )
            db.add(orphan_no_run)
            db.commit()
            sweep_out = watchdog.sweep(db, live_containers=set(), grace_seconds=30)
            assert "stale_sandboxes=" in sweep_out
            db.refresh(orphan_no_run)
            assert orphan_no_run.status == "ready"
        finally:
            _cleanup(db, project.id)


def test_watchdog_recovers_stale_sandbox_and_orphaned_agents() -> None:
    with session_scope() as db:
        project = _new_project(db)
        try:
            agent = _new_agent(db, project.id, runtime="loom_agent", state="working")
            orphan = _new_agent(db, project.id, runtime="loom_agent", state="working")
            t_miss = Task(id=f"t-{uuid.uuid4().hex[:8]}", project_id=project.id, title="Miss",
                          status="running", assigned_agent_id=agent.id, attempts=1)
            t_grace = Task(id=f"t-{uuid.uuid4().hex[:8]}", project_id=project.id, title="Grace",
                           status="running", assigned_agent_id=agent.id, attempts=1)
            t_orph = Task(id=f"t-{uuid.uuid4().hex[:8]}", project_id=project.id, title="Orph",
                          status="running", assigned_agent_id=agent.id, attempts=1)
            db.add_all([t_miss, t_grace, t_orph])
            db.flush()
            r_miss = Run(
                id=f"r-{uuid.uuid4().hex[:8]}", task_id=t_miss.id, project_id=project.id,
                agent_id=agent.id, status="running", prompt="p", cwd="/work",
                runner_id="sandbox:dead00000001", lease_until=utcnow() + timedelta(minutes=2),
            )
            r_grace = Run(
                id=f"r-{uuid.uuid4().hex[:8]}", task_id=t_grace.id, project_id=project.id,
                agent_id=agent.id, status="running", prompt="p", cwd="/work",
                runner_id="sandbox:live00000002", lease_until=utcnow() - timedelta(seconds=5),
            )
            r_closed = Run(
                id=f"r-{uuid.uuid4().hex[:8]}", task_id=t_orph.id, project_id=project.id,
                agent_id=agent.id, status="failed", prompt="p", cwd="/work",
                runner_id="sandbox:done00000003",
            )
            db.add_all([r_miss, r_grace, r_closed])
            db.commit()

            summary = watchdog.sweep(db, live_containers={"live00000002"}, grace_seconds=30)
            assert "stale_sandboxes=2" in summary and "idle_reset=1" in summary
            for obj in (t_miss, t_grace, t_orph, r_miss, orphan):
                db.refresh(obj)
            assert t_miss.status == "ready" and t_miss.assigned_agent_id is None
            assert r_miss.status == "expired" and t_grace.status == "running"
            assert t_orph.status == "ready" and orphan.state == "idle"
            recs = list(db.scalars(select(Event).where(
                Event.project_id == project.id, Event.kind == "watchdog.stale_sandbox_recovered",
            )))
            assert len(recs) == 2
        finally:
            _cleanup(db, project.id)


def test_dispatcher_assigns_ide_panel_and_skips_retired() -> None:
    with session_scope() as db:
        project = _new_project(db)
        try:
            _new_agent(db, project.id, runtime="ide_panel", display_name="Retired", retired=True)
            live = _new_agent(db, project.id, runtime="ide_panel", display_name="Live IDE")
            task = Task(id=f"t-{uuid.uuid4().hex[:8]}", project_id=project.id,
                        title="IDE Task", status="ready", touches=["docs/ide.md"])
            db.add(task)
            db.commit()
            assert dispatcher.dispatch_project(db, project, 0, None, sandbox_free=0) == (0, 1, 0)
            db.refresh(task)
            assert task.status == "claimed" and task.assigned_agent_id == live.id
        finally:
            _cleanup(db, project.id)


def test_aide_chat_state_brief_and_operational_dispatch(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (tmp_path / "spec.md").write_text("v1", encoding="utf-8")
    published: list[dict[str, Any]] = []
    dispatched: list[bool] = []
    monkeypatch.setattr(events.bus, "publish", lambda env: published.append(env) or True)
    monkeypatch.setattr(llm, "chat", lambda *_a, **_kw: llm.LLMResult("Acknowledged.", 12, "mock-model"))
    monkeypatch.setattr(dispatcher, "dispatch_all",
                        lambda _db: dispatched.append(True) or "runs=0 ide=0 sandbox=1 free_before=0 sandbox_free=1")

    with session_scope() as db:
        project = _new_project(db, tmp_path)
        try:
            backend = _new_agent(db, project.id, display_name="Backend Bot", state="working")
            db.add(Task(id=f"t-{uuid.uuid4().hex[:8]}", project_id=project.id,
                        title="Build API", status="running", assigned_agent_id=backend.id))
            db.add(Mission(id=f"m-{uuid.uuid4().hex[:8]}", project_id=project.id, goal="Ship B1", status="running"))
            db.add(McpApiKey(
                id=f"k-{uuid.uuid4().hex[:8]}", name=f"b1-{project.id}-key",
                key_hash=hashlib.sha256(project.id.encode()).hexdigest(),
                project_ids=[project.id], allowed_tools=["*"],
            ))
            db.commit()
            proof_ledger.verify_entry(db, project.id, "e-spec", ["spec.md"], note="initial")
            (tmp_path / "spec.md").write_text("v2 drifted", encoding="utf-8")

            res = chat.reply(db, project.id, "dispatch @backend /swarm start self development")
            assert res["reply"] == "Acknowledged." and res["identity"] == "AIDE Orchestrator"
            assert "sandbox=1" in res["dispatched"] and len(dispatched) == 1
            assert res["thread_id"] and res["agent_message_id"]

            brief = chat.state_brief(db, project.id)
            for marker in ("AIDE Orchestrator", "Sandbox Capacity:", "active_task=",
                           "MCP Keys: present", "Recent Group Threads", "Stale Proof Ledger Warnings"):
                assert marker in brief

            msgs = list(db.scalars(select(AgentThreadMessage).where(
                AgentThreadMessage.thread_id == res["thread_id"]).order_by(AgentThreadMessage.seq)))
            assert len(msgs) == 2 and msgs[0].sender_kind == "user" and msgs[1].sender_kind == "orchestrator"

            res2 = chat.reply(db, project.id, "check status")
            assert res2.get("dispatched") is None and len(dispatched) == 1
            assert any(e.get("stream") == "thread" for e in published)
            assert any(e.get("stream") == "chat" for e in published)
        finally:
            _cleanup(db, project.id)


def test_loop_handlers_verify_four_gates_and_integrate_ledger(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (tmp_path / "app.py").write_text("print('ok')\n", encoding="utf-8")
    published: list[dict[str, Any]] = []
    monkeypatch.setattr(events.bus, "publish", lambda env: published.append(env) or True)

    with session_scope() as db:
        project = _new_project(db, tmp_path)
        try:
            proof_ledger.verify_entry(db, project.id, "app-proof", ["app.py"])
            review_task = Task(id=f"t-{uuid.uuid4().hex[:8]}", project_id=project.id,
                               title="Verify me", status="in_review")
            db.add(review_task)
            db.commit()

            v_out = loop_handlers.run_default_phase(
                db, project, {"loop_id": f"loop-{project.id}", "iteration": 0}, "verify")
            assert v_out["success"] is True and v_out["data"]["gates_passed"] is True
            assert len(list(db.scalars(select(Evidence).where(Evidence.task_id == review_task.id)))) == 4

            i_out = loop_handlers.run_default_phase(
                db, project, {"loop_id": f"loop-{project.id}", "iteration": 0, "changed_paths": ["app.py"]},
                "integrate")
            assert i_out["success"] is True and i_out["data"]["stale_marked"] == 1
            assert proof_ledger.list_ledger(db, project.id)["stale_count"] == 1

            loop_engine.start_loop(db, project.id, goal="Trace loop", mode="autonomous_within_policy")
            loop_engine.step(db, project.id)
            streams = {env.get("stream") for env in published}
            assert {"reasoning", "topology_flow"} <= streams
        finally:
            _cleanup(db, project.id)


def test_multiplexed_events_agent_messages_and_durable_envelopes(monkeypatch: pytest.MonkeyPatch) -> None:
    expected = {"mission", "trajectory", "logs", "chat", "thread",
                "approval", "agent_message", "topology_flow", "file_changed", "reasoning"}
    assert set(event_bus.STREAM_TYPES) == expected
    for name in expected:
        assert event_bus.make_envelope(f"{name}.test", {"ok": True}, project_id="p1")["stream"] == name

    published: list[dict[str, Any]] = []
    monkeypatch.setattr(events.bus, "publish", lambda env: published.append(env) or True)

    with session_scope() as db:
        project = _new_project(db)
        try:
            a1 = _new_agent(db, project.id, display_name="Sender")
            a2 = _new_agent(db, project.id, display_name="Receiver")
            with pytest.raises(ValueError):
                events.emit(db, "invalid_stream", {"x": 1})
            events.emit(db, "logs", {"line": "hello"}, project_id=project.id)
            db.commit()
            assert any(e.get("stream") == "logs" for e in published)

            msg = agent_messages.send_agent_message(
                db, project_id=project.id, sender_agent_id=a1.id, recipient_agent_id=a2.id,
                message_type="handoff", payload={"target_agent_id": a2.id, "summary": "ready"},
            )
            agent_messages.ack_agent_message(db, msg["id"])
            assert any(e.get("stream") == "agent_message" and e.get("type") == "agent_message.new" for e in published)
            assert any(e.get("stream") == "topology_flow" for e in published)
            assert any(e.get("type") == "agent_message.acked" for e in published)

            mrun = MissionRun(id=f"mr-{uuid.uuid4().hex[:8]}", mission_id="none", project_id=project.id, status="pending")
            mev = MissionEvent(event_id="mev-1", run_id=mrun.id, seq=1, payload_json={"event_type": "mission.started"})
            assert durable_engine.mission_event_envelope(mev, project.id)["stream"] == "mission"
        finally:
            _cleanup(db, project.id)


def test_wiki_cache_three_layers_audit_invalidation_and_outage(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    docs, raw = tmp_path / "docs", tmp_path / "wiki" / "raw"
    docs.mkdir(parents=True)
    raw.mkdir(parents=True)
    (docs / "guide.md").write_text(
        "# Guide\nServices must use TLS encryption.\nSee [missing](./nope.md) and [[ghost-page]].\nDEPRECATED note.\n",
        encoding="utf-8",
    )
    (docs / "policy.md").write_text("# Policy\nServices must not use TLS encryption.\n", encoding="utf-8")
    (raw / "notes.md").write_text("# Raw Notes\nInitial discovery notes.\n", encoding="utf-8")

    monkeypatch.setattr(wiki_cache, "_get_redis", lambda fake=_FakeRedis(): fake)

    with session_scope() as db:
        project = _new_project(db, tmp_path)
        try:
            db.add(KnowledgeRecord(
                id=f"kn-{uuid.uuid4().hex[:8]}", project_id=project.id, kind="decision",
                title="Valkey Hot Cache", content="Use Valkey hot cache for wiki queries with TTL.",
                source_path="docs/guide.md", content_hash="outdated-hash",
            ))
            db.commit()

            ov1 = wiki_cache.get_wiki_overview(db, project.id)
            assert ov1["cache_hit"] is False and ov1["layers"]["raw_sources"]["workspace_count"] == 1
            assert ov1["layers"]["compiled_wiki"]["workspace_count"] == 2
            assert wiki_cache.get_wiki_overview(db, project.id)["cache_hit"] is True

            q1 = wiki_cache.query_wiki(db, project.id, "Valkey hot cache")
            assert q1["cache_hit"] is False and any(s["source_type"] == "db" for s in q1["sources"])
            assert wiki_cache.query_wiki(db, project.id, "Valkey hot cache")["cache_hit"] is True

            audit = wiki_cache.audit_wiki(db, project.id)
            assert audit["healthy"] is False and len(audit["broken_refs"]) >= 2
            assert len(audit["stale_claims"]) >= 1 and len(audit["contradictions"]) >= 1

            wiki_cache.invalidate_project_cache(project.id)
            assert wiki_cache.get_wiki_overview(db, project.id)["cache_hit"] is False
            with pytest.raises(ValidationFailed):
                wiki_cache.query_wiki(db, project.id, "   ")

            monkeypatch.setattr(wiki_cache, "_get_redis", lambda: _BrokenRedis())
            assert wiki_cache.get_wiki_overview(db, project.id)["cache_hit"] is False
            assert wiki_cache.query_wiki(db, project.id, "TLS")["cache_hit"] is False
            assert "summary" in wiki_cache.audit_wiki(db, project.id)
            wiki_cache.invalidate_project_cache(project.id)
        finally:
            _cleanup(db, project.id)


def test_proof_ledger_hashes_drift_stale_and_topology(tmp_path: Path) -> None:
    target = tmp_path / "src" / "service.py"
    target.parent.mkdir(parents=True)
    target.write_text("VALUE = 1\n", encoding="utf-8")

    with session_scope() as db:
        project = _new_project(db, tmp_path)
        try:
            with pytest.raises(ValidationFailed):
                proof_ledger.verify_entry(db, project.id, "bad", ["../escape.py"])
            a1 = _new_agent(db, project.id, display_name="Architect", state="working")
            a2 = _new_agent(db, project.id, display_name="Auditor", state="idle")
            task = Task(id=f"t-{uuid.uuid4().hex[:8]}", project_id=project.id,
                        title="Proof", status="running", assigned_agent_id=a1.id)
            db.add(task)
            db.flush()
            db.add(Evidence(id=f"ev-{uuid.uuid4().hex[:8]}", task_id=task.id,
                            acceptance_criterion_id="gate:critic", checksum="abc",
                            evidence_type="gate_pass", creator="verifier"))
            db.add(AgentMessage(id=f"amsg-{uuid.uuid4().hex[:8]}", project_id=project.id,
                                sender_agent_id=a1.id, recipient_agent_id=a2.id,
                                message_type="handoff", payload={"summary": "check"}, status="queued"))
            db.commit()

            entry = proof_ledger.verify_entry(db, project.id, "block-1", ["src/service.py"], note="ok")
            assert entry["status"] == "verified" and (tmp_path / "verify" / "ledger.tsv").is_file()
            target.write_text("VALUE = 2\n", encoding="utf-8")
            drifted = proof_ledger.list_ledger(db, project.id)
            assert drifted["stale_count"] == 1 and drifted["entries"][0]["drifted_files"] == ["src/service.py"]

            proof_ledger.verify_entry(db, project.id, "block-1", ["src/service.py"], note="re-verified")
            assert proof_ledger.mark_stale_for_paths(db, project.id, ["src/service.py"]) == 1
            assert proof_ledger.mark_stale_for_paths(db, project.id, ["src/service.py"]) == 0

            topo = proof_ledger.build_topology(db, project.id)
            assert topo["tiers"] == ["incoming", "orchestrator", "specialists", "checkers_gates"]
            assert {n["tier"] for n in topo["nodes"]} == set(topo["tiers"])
            assert any(n["id"] == "gate:proof_ledger" for n in topo["nodes"])
            assert any(e["data"]["kind"] == "handoff" for e in topo["edges"])
            assert next(n for n in topo["nodes"] if n["id"] == "gate:critic")["data"]["status"] == "pass"
        finally:
            _cleanup(db, project.id)
