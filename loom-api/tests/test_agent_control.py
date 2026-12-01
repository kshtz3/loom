"""Agent telemetry and lifecycle routes: pause, resume, restart, reassign, context and stop."""
from lib.db import SessionLocal
from models.agent import Agent
from models.project import ProjectAgent
from models.work import Task
from tests.m8_support import PROJECT_A, PROJECT_B, make_bed

LIFECYCLE = ("pause", "resume", "restart", "stop")


def _seed() -> None:
    with SessionLocal() as db:
        db.add_all([Agent(id="m8-a1", display_name="Alpha", project_id=PROJECT_A, state="connected"),
                    Agent(id="m8-a2", display_name="Alpha two", project_id=PROJECT_A, state="connected"),
                    Agent(id="m8-b1", display_name="Beta", project_id=PROJECT_B, state="connected")])
        db.flush()
        db.add_all([ProjectAgent(project_id=PROJECT_A, agent_id="m8-a1"),
                    ProjectAgent(project_id=PROJECT_A, agent_id="m8-a2"),
                    ProjectAgent(project_id=PROJECT_B, agent_id="m8-b1")])
        db.commit()


def _assigned_task(bed, status: str, agent_id: str = "m8-a1") -> str:
    task = bed.client.post("/api/tasks", headers=bed.admin, json={"project_id": PROJECT_A, "title": "Owned"}).json()
    with SessionLocal() as db:
        row = db.get(Task, task["id"])
        row.status, row.assigned_agent_id = status, agent_id
        db.commit()
    return task["id"]


def test_every_agent_route_is_authenticated_and_project_scoped(tmp_path) -> None:
    with make_bed(tmp_path) as bed:
        _seed()
        for action in LIFECYCLE:
            assert bed.client.post(f"/api/agents/m8-a1/{action}").status_code == 401
            assert bed.client.post(f"/api/agents/m8-b1/{action}", headers=bed.member).status_code == 403
        assert bed.client.get("/api/agents/m8-a1/telemetry").status_code == 401
        assert bed.client.get("/api/agents/m8-b1/telemetry", headers=bed.member).status_code == 403
        assert bed.client.post("/api/agents/m8-b1/context", headers=bed.member, json={"note": "x"}).status_code == 403
        assert bed.client.get("/api/agents/m8-a1/telemetry", headers=bed.member).status_code == 200


def test_telemetry_reports_task_blockers_and_unknown_agent(tmp_path) -> None:
    with make_bed(tmp_path) as bed:
        _seed()
        task_id = _assigned_task(bed, "running")
        bed.client.post("/api/agents/m8-a1/pause", headers=bed.admin)
        body = bed.client.get("/api/agents/m8-a1/telemetry", headers=bed.admin).json()
        assert body["project_id"] == PROJECT_A and body["task"]["id"] == task_id
        assert {"identity", "role", "model", "credential", "container_id", "duration_seconds", "tokens",
                "recent_tool_calls", "blockers"} <= set(body)
        assert "agent is paused and accepts no new work" in body["blockers"]
        assert bed.client.get("/api/agents/m8-missing/telemetry", headers=bed.admin).status_code == 404


def test_pause_resume_and_context(tmp_path) -> None:
    with make_bed(tmp_path) as bed:
        _seed()
        paused = bed.client.post("/api/agents/m8-a1/pause", headers=bed.member).json()
        assert paused["accepting_work"] is False
        resumed = bed.client.post("/api/agents/m8-a1/resume", headers=bed.member).json()
        assert resumed["accepting_work"] is True
        sent = bed.client.post("/api/agents/m8-a1/context", headers=bed.member, json={"note": "use the cache"})
        assert sent.status_code == 200 and sent.json()["kind"] == "context"
        inbox = bed.client.get("/api/agents/m8-a1/inbox", headers=bed.member).json()
        assert [m["body"] for m in inbox] == ["use the cache"]
        assert bed.client.post("/api/agents/m8-a1/context", headers=bed.member, json={"note": ""}).status_code == 422


def test_reassign_moves_a_task_inside_the_project(tmp_path) -> None:
    with make_bed(tmp_path) as bed:
        _seed()
        task_id = _assigned_task(bed, "ready")
        body = {"task_id": task_id, "target_agent_id": "m8-a2"}
        moved = bed.client.post("/api/agents/m8-a1/reassign", headers=bed.member, json=body)
        assert moved.status_code == 200 and moved.json()["assigned_agent_id"] == "m8-a2"
        again = bed.client.post("/api/agents/m8-a1/reassign", headers=bed.member, json=body)
        assert again.status_code == 404
        other = bed.client.post("/api/agents/m8-a2/reassign", headers=bed.member,
                                json={"task_id": task_id, "target_agent_id": "m8-b1"})
        assert other.status_code == 403
        bed.client.post("/api/agents/m8-a1/pause", headers=bed.member)
        with SessionLocal() as db:
            db.get(Task, task_id).assigned_agent_id = "m8-a2"
            db.commit()
        refused = bed.client.post("/api/agents/m8-a2/reassign", headers=bed.member,
                                  json={"task_id": task_id, "target_agent_id": "m8-a1"})
        assert refused.status_code == 409


def test_restart_returns_live_work_to_ready(tmp_path) -> None:
    with make_bed(tmp_path) as bed:
        _seed()
        task_id = _assigned_task(bed, "running")
        restarted = bed.client.post("/api/agents/m8-a1/restart", headers=bed.member)
        assert restarted.status_code == 200 and restarted.json()["state"] == "offline"
        with SessionLocal() as db:
            row = db.get(Task, task_id)
            assert row.status == "ready" and row.assigned_agent_id is None


def test_stop_activates_the_agent_switch_and_resume_releases_it(tmp_path) -> None:
    with make_bed(tmp_path) as bed:
        _seed()
        stopped = bed.client.post("/api/agents/m8-a1/stop", headers=bed.member)
        assert stopped.status_code == 200 and stopped.json()["kill_switch"]["mode"] == "stop"
        active = bed.client.get("/api/system/kill-switch", headers=bed.admin).json()["agents"]
        assert [row["scope_id"] for row in active] == ["m8-a1"]
        bed.client.post("/api/agents/m8-a1/resume", headers=bed.member)
        assert bed.client.get("/api/system/kill-switch", headers=bed.admin).json()["agents"] == []
