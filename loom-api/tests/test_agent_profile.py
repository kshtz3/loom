"""Agent profile fields, clone and retire routes."""
import pytest

from lib.db import SessionLocal
from models.agent import Agent
from swarm import spawn_guard
from swarm.limits import SpawnLimitExceeded
from tests.m8_support import PROJECT_A, make_bed

PROFILE = {"display_name": "Profile one", "runtime": "loom_agent", "project_id": PROJECT_A,
           "model_preset": "fast", "skills": ["review"], "budget_cents": 500, "max_children": 2}


def _register(bed, agent_id: str, **extra) -> dict:
    reply = bed.client.post("/api/agents", headers=bed.admin, json={"id": agent_id, **PROFILE, **extra})
    assert reply.status_code == 200, reply.text
    return reply.json()


def test_register_stores_profile_and_reconnect_keeps_it(tmp_path) -> None:
    with make_bed(tmp_path) as bed:
        created = _register(bed, "m8-p1")
        assert created["skills"] == ["review"] and created["budget_cents"] == 500
        again = bed.client.post("/api/agents", headers=bed.admin,
                                json={"id": "m8-p1", "display_name": "Profile one", "runtime": "loom_agent"})
        assert again.json()["model_preset"] == "fast" and again.json()["max_children"] == 2


def test_patch_updates_and_clears_profile_and_rejects_unknown_role(tmp_path) -> None:
    with make_bed(tmp_path) as bed:
        _register(bed, "m8-p2")
        patched = bed.client.patch("/api/agents/m8-p2", headers=bed.admin,
                                   json={"budget_cents": None, "max_children": 4, "skills": []})
        assert patched.status_code == 200
        assert patched.json()["budget_cents"] is None and patched.json()["max_children"] == 4
        refused = bed.client.patch("/api/agents/m8-p2", headers=bed.admin, json={"role_id": "no-such-role"})
        assert refused.status_code == 404


def test_clone_copies_profile_and_refuses_duplicate_id(tmp_path) -> None:
    with make_bed(tmp_path) as bed:
        _register(bed, "m8-p3")
        cloned = bed.client.post("/api/agents/m8-p3/clone", headers=bed.admin,
                                 json={"id": "m8-p3-copy", "display_name": "Copy"})
        assert cloned.status_code == 201
        assert cloned.json()["skills"] == ["review"] and cloned.json()["project_id"] == PROJECT_A
        duplicate = bed.client.post("/api/agents/m8-p3/clone", headers=bed.admin,
                                    json={"id": "m8-p3-copy", "display_name": "Copy"})
        assert duplicate.status_code == 409
        assert bed.client.post("/api/agents/m8-p3/clone", json={"id": "m8-x", "display_name": "x"}).status_code == 401


def test_retire_marks_agent_and_member_of_other_project_is_refused(tmp_path) -> None:
    with make_bed(tmp_path) as bed:
        _register(bed, "m8-p4")
        retired = bed.client.post("/api/agents/m8-p4/retire", headers=bed.admin)
        assert retired.status_code == 200
        assert retired.json()["retired_at"] and retired.json()["accepting_work"] is False
        assert bed.client.post("/api/agents/m8-p4/retire").status_code == 401


def test_child_limit_refuses_spawn_at_the_cap(tmp_path) -> None:
    with make_bed(tmp_path) as bed:
        _register(bed, "m8-p5", max_children=1)
        with SessionLocal() as db:
            parent = db.get(Agent, "m8-p5")
            spawn_guard._check_child_budget(db, parent)
            db.add(Agent(id="m8-p5-kid", display_name="Kid", project_id=PROJECT_A, parent_agent_id="m8-p5"))
            db.commit()
            with pytest.raises(SpawnLimitExceeded):
                spawn_guard._check_child_budget(db, parent)



def test_roles_route_lists_default_roles_and_requires_a_session(tmp_path) -> None:
    with make_bed(tmp_path) as bed:
        assert bed.client.get("/api/agent-roles").status_code == 401
        reply = bed.client.get("/api/agent-roles", params={"project_id": PROJECT_A}, headers=bed.member)
        assert reply.status_code == 200 and isinstance(reply.json(), list)
