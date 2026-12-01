"""Command Center summary: shape, project scope and the unauthenticated rejection."""
from lib.db import SessionLocal
from lib.timeutil import utcnow
from models.agent import Agent
from models.run import Run
from models.work import Task
from tests.m8_support import PROJECT_A, PROJECT_B, make_bed


def _seed(bed) -> None:
    with SessionLocal() as db:
        db.add_all([Agent(id="m8-a1", display_name="Alpha", project_id=PROJECT_A, state="connected"),
                    Agent(id="m8-b1", display_name="Beta", project_id=PROJECT_B, state="stalled")])
        for project_id, status in ((PROJECT_A, "running"), (PROJECT_B, "failed")):
            task = Task(id=f"m8t-{project_id}", project_id=project_id, title="seed", status="ready")
            db.add(task)
            db.flush()
            db.add(Run(id=f"m8r-{project_id}", task_id=task.id, project_id=project_id, status=status,
                       prompt="p", cwd="/x", created_at=utcnow()))
        db.commit()


def test_summary_requires_authentication(tmp_path) -> None:
    with make_bed(tmp_path) as bed:
        reply = bed.client.get("/api/dashboard/summary")
        assert reply.status_code == 401 and reply.json()["error"]["code"] == "unauthorized"


def test_admin_sees_every_project(tmp_path) -> None:
    with make_bed(tmp_path) as bed:
        _seed(bed)
        body = bed.client.get("/api/dashboard/summary", headers=bed.admin).json()
        assert {"active_runs", "agent_map", "pending_approvals", "failed_executions", "container_health", "usage",
                "recent_commits", "recent_screenshots", "daily_brief"} <= set(body)
        assert {"m8-a1", "m8-b1"} <= {a["agent_id"] for a in body["agent_map"]}
        assert body["active_runs"]["count"] >= 1 and body["failed_executions"]["count"] >= 1
        assert body["daily_brief"]["stalled_agents"] >= 1


def test_member_sees_only_the_projects_they_belong_to(tmp_path) -> None:
    with make_bed(tmp_path) as bed:
        _seed(bed)
        body = bed.client.get("/api/dashboard/summary", headers=bed.member).json()
        assert body["projects"]["count"] == 1
        assert {a["agent_id"] for a in body["agent_map"]} == {"m8-a1"}
        assert [r["project_id"] for r in body["active_runs"]["items"]] == [PROJECT_A]
        assert body["failed_executions"]["count"] == 0
        assert body["daily_brief"]["stalled_agents"] == 0
