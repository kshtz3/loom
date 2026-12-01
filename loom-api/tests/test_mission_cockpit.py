"""Mission submission, plan versions and roster for the Project Autopilot cockpit."""
from sqlalchemy import delete

from lib.db import SessionLocal
from models.work import Mission, PlanVersion
from tests.m8_support import PROJECT_A, PROJECT_B, make_bed

GOAL = "Build the reporting page with tests"


def _mission(bed, project_id: str = PROJECT_A) -> dict:
    reply = bed.client.post("/api/missions", headers=bed.member if project_id == PROJECT_A else bed.admin,
                            json={"project_id": project_id, "goal": GOAL, "autostart": False})
    assert reply.status_code == 200, reply.text
    return reply.json()


def test_submit_is_authenticated_and_project_scoped(tmp_path) -> None:
    with make_bed(tmp_path) as bed:
        body = {"project_id": PROJECT_A, "goal": GOAL, "autostart": False}
        assert bed.client.post("/api/missions", json=body).status_code == 401
        assert bed.client.post("/api/missions", headers=bed.member, json={**body, "project_id": PROJECT_B}).status_code == 403
        assert bed.client.post("/api/missions", headers=bed.member, json={**body, "goal": "short"}).status_code == 422
        assert _mission(bed)["status"] == "planning"


def test_plan_versions_and_roster(tmp_path) -> None:
    with make_bed(tmp_path) as bed:
        mission = _mission(bed)
        allocation = [{"role": "backend", "count": 2}]
        with SessionLocal() as db:
            db.add_all([PlanVersion(id="m8pv-1", mission_id=mission["id"], project_id=PROJECT_A, version=1,
                                    plan_json={"summary": "first"}, rationale="first"),
                        PlanVersion(id="m8pv-2", mission_id=mission["id"], project_id=PROJECT_A, version=2,
                                    plan_json={"role_allocations": allocation}, rationale="second")])
            db.commit()
        versions = bed.client.get(f"/api/missions/{mission['id']}/plan-versions", headers=bed.member).json()
        assert [v["version"] for v in versions] == [1, 2] and versions[1]["rationale"] == "second"
        roster = bed.client.get(f"/api/missions/{mission['id']}/roster", headers=bed.member).json()
        assert roster["plan_version"] == 2 and roster["role_allocations"] == allocation
        with SessionLocal() as db:
            db.execute(delete(PlanVersion).where(PlanVersion.mission_id == mission["id"]))
            db.commit()
        empty = bed.client.get(f"/api/missions/{mission['id']}/roster", headers=bed.member).json()
        assert empty["plan_version"] is None and empty["role_allocations"] == []


def test_cockpit_reads_are_project_scoped(tmp_path) -> None:
    with make_bed(tmp_path) as bed:
        other = _mission(bed, PROJECT_B)
        for suffix in ("plan-versions", "roster"):
            url = f"/api/missions/{other['id']}/{suffix}"
            assert bed.client.get(url).status_code == 401
            assert bed.client.get(url, headers=bed.member).status_code == 403
            assert bed.client.get(url, headers=bed.admin).status_code == 200
        assert bed.client.get("/api/missions/m-none/roster", headers=bed.admin).status_code == 404
        with SessionLocal() as db:
            db.execute(delete(Mission).where(Mission.project_id.in_((PROJECT_A, PROJECT_B))))
            db.commit()
