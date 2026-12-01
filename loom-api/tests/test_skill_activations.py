"""Skill activations of a project: reasoning, fallback flag and project scope."""
from sqlalchemy import delete

from lib.db import SessionLocal
from models.coordination import Attempt
from models.skill import Skill, SkillActivation, SkillVersion
from models.work import Task
from tests.m8_support import PROJECT_A, PROJECT_B, make_bed


def _seed(project_id: str, suffix: str) -> None:
    with SessionLocal() as db:
        db.add(Skill(id=f"m8sk-{suffix}", name=f"m8-skill-{suffix}", enabled=True))
        db.add(Task(id=f"m8t-{suffix}", project_id=project_id, title="T", status="ready"))
        db.flush()
        db.add(SkillVersion(id=f"m8sv-{suffix}", skill_id=f"m8sk-{suffix}", version=1, frontmatter_json={},
                            body_text="b", body_tokens_estimate=1, checksum="c", embedding=[0.0],
                            embedding_model="m"))
        db.add(Attempt(id=f"m8at-{suffix}", task_id=f"m8t-{suffix}"))
        db.flush()
        db.add(SkillActivation(id=f"m8sa-{suffix}", attempt_id=f"m8at-{suffix}", skill_version_id=f"m8sv-{suffix}",
                               reasoning_text=f"picked {suffix}", used_fallback=suffix == "b"))
        db.commit()


def _clear() -> None:
    with SessionLocal() as db:
        db.execute(delete(SkillActivation).where(SkillActivation.id.like("m8sa-%")))
        db.execute(delete(Skill).where(Skill.id.like("m8sk-%")))
        db.commit()


def test_activations_are_listed_per_project(tmp_path) -> None:
    with make_bed(tmp_path) as bed:
        try:
            _seed(PROJECT_A, "a")
            _seed(PROJECT_B, "b")
            url = f"/api/projects/{PROJECT_A}/skill-activations"
            rows = bed.client.get(url, headers=bed.member).json()
            assert [(r["skill_name"], r["reasoning"], r["used_fallback"]) for r in rows] == [
                ("m8-skill-a", "picked a", False)]
            assert rows[0]["task_id"] == "m8t-a" and rows[0]["skill_version"] == 1
            both = bed.client.get(f"/api/projects/{PROJECT_B}/skill-activations", headers=bed.admin).json()
            assert [r["used_fallback"] for r in both] == [True]
        finally:
            _clear()


def test_activations_reject_unauthenticated_and_other_projects(tmp_path) -> None:
    with make_bed(tmp_path) as bed:
        assert bed.client.get(f"/api/projects/{PROJECT_A}/skill-activations").status_code == 401
        assert bed.client.get(f"/api/projects/{PROJECT_B}/skill-activations", headers=bed.member).status_code == 403
        assert bed.client.get(f"/api/projects/{PROJECT_A}/skill-activations", headers=bed.member,
                              params={"limit": 0}).status_code == 422
        assert bed.client.get(f"/api/projects/{PROJECT_A}/skill-activations", headers=bed.member).json() == []
