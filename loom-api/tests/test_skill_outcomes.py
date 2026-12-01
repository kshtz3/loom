"""Unit tests for skill outcome tracking and proposal approve/reject routes (Task 10.9)."""
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, select, text

from lib.db import SessionLocal
from lib.timeutil import new_id
from main import app
from models.coordination import Attempt
from models.identity import User
from models.project import Project
from models.skill import SkillActivation, SkillOutcome, SkillVersion
from models.work import Task
from rbac import accounts
from skills import outcomes, registry, router

PROJECT = "outcomes-proj"
APPROVED = frozenset({"mit"})
TABLES = (
    "skill_outcomes, skill_activations, skill_resources, skill_versions, skills, "
    "approvals, attempts, tasks, missions, projects"
)


def _write_skill(root: Path, name: str, body: str = "Body.") -> Path:
    folder = root / name
    folder.mkdir(parents=True, exist_ok=True)
    lines = ["---", f"name: {name}", f"description: Skill {name}.", "license: MIT", "---", body]
    (folder / "SKILL.md").write_text("\n".join(lines), encoding="utf-8")
    return folder


@pytest.fixture
def db():
    session = SessionLocal()
    session.execute(text(f"TRUNCATE {TABLES} CASCADE"))
    session.add(Project(id=PROJECT, name="Outcomes", root_path="/projects/outcomes"))
    session.commit()
    yield session
    session.rollback()
    session.execute(text(f"TRUNCATE {TABLES} CASCADE"))
    session.commit()
    session.close()


@pytest.fixture
def api(db):
    db.execute(delete(User))
    db.commit()
    accounts.create_user(db, email="skills-op@example.com", password="correct-horse-battery", role="admin")
    client = TestClient(app)
    reply = client.post(
        "/api/auth/login",
        json={"email": "skills-op@example.com", "password": "correct-horse-battery"},
    )
    return client, {"Authorization": "Bearer " + reply.json()["access_token"]}


def test_record_attempt_outcomes_and_aggregate(db, tmp_path: Path) -> None:
    imported = registry.import_skill(db, _write_skill(tmp_path, "outcome-skill"), approved=APPROVED)
    registry.set_enabled(db, imported.skill.id, True, approved=APPROVED)

    task = Task(id="task-out-1", project_id=PROJECT, title="Test outcomes", component="root")
    db.add(task)
    db.flush()
    attempt = Attempt(id=new_id("att"), task_id=task.id, outcome="succeeded")
    db.add(attempt)
    db.flush()

    activation = SkillActivation(
        id=new_id("sac"),
        attempt_id=attempt.id,
        skill_version_id=imported.version.id,
        reasoning_text="selected",
    )
    db.add(activation)
    db.commit()

    written = outcomes.record_attempt_outcomes(
        db, attempt.id, quality_gate_passed=True, tokens_consumed=420, cost_cents=15, retry_count=0
    )
    assert len(written) == 1
    assert written[0].quality_gate_passed is True
    assert written[0].tokens_consumed == 420

    # Idempotent on repeat call for same attempt
    assert outcomes.record_attempt_outcomes(db, attempt.id, quality_gate_passed=True) == []

    summary = outcomes.aggregate_outcomes(db, skill_id=imported.skill.id)
    assert len(summary) == 1
    assert summary[0]["runs"] == 1
    assert summary[0]["passes"] == 1
    assert summary[0]["pass_rate"] == 1.0


def test_proposal_approve_and_reject_endpoints(db, api, tmp_path: Path) -> None:
    client, headers = api
    base = registry.import_skill(db, _write_skill(tmp_path, "meta-skill"), approved=APPROVED)
    registry.set_enabled(db, base.skill.id, True, approved=APPROVED)

    prop_approve = registry.propose_skill_edit(
        db, base.skill.id, {"name": "meta-skill", "description": "Improved v2"}, "New body v2"
    )
    prop_reject = registry.propose_skill_edit(
        db, base.skill.id, {"name": "meta-skill", "description": "Bad v3"}, "New body v3"
    )

    # Pending proposals are listed and invisible to route_skills
    listed = client.get("/api/skills/proposals", headers=headers)
    assert listed.status_code == 200
    assert {item["id"] for item in listed.json()} >= {prop_approve.id, prop_reject.id}

    # Approve via API
    ok = client.post(
        f"/api/skills/proposals/{prop_approve.id}/approve",
        json={"reason": "verified improvement", "project_id": PROJECT},
        headers=headers,
    )
    assert ok.status_code == 200
    assert ok.json()["status"] == "active"
    db.expire_all()
    assert db.get(SkillVersion, prop_approve.id).status == "active"

    # Reject via API
    rej = client.post(
        f"/api/skills/proposals/{prop_reject.id}/reject",
        json={"reason": "regresses quality"},
        headers=headers,
    )
    assert rej.status_code == 200
    assert rej.json()["status"] == "rejected"
    db.expire_all()
    assert db.get(SkillVersion, prop_reject.id).status == "rejected"

    # Rejected version is never selected by router
    decision = router.route_skills(db, "meta skill", "coder", PROJECT, 1000, approved=APPROVED)
    assert prop_reject.id not in decision.skill_version_ids
    assert db.scalar(select(SkillOutcome)) is None
