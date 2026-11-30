"""Task 10.10: Unit tests for the meta-skill approval gate (Requirements 48.3).

A `pending` Skill_Version is never returned by `route_skills` before Approval, and is
eligible immediately after an operator Approval promotes it to `active`.
"""
from __future__ import annotations

from pathlib import Path

from approvals import skill_version_promote
from approvals import service as approvals
from lib.db import SessionLocal
from sqlalchemy import text
from models.project import Project
from models.skill import SkillVersion
from skills import registry, router

PROJECT = "meta-skill-proj"
APPROVED = frozenset({"mit"})
TABLES = "skill_versions, skills, approvals, projects"


def _write(root: Path, name: str, license_id: str = "MIT") -> Path:
    folder = root / name
    folder.mkdir(parents=True)
    lines = ["---", f"name: {name}", f"description: Proposed skill {name}.",
             f"license: {license_id}", "---", f"Body for {name}."]
    (folder / "SKILL.md").write_text("\n".join(lines), encoding="utf-8")
    return folder


def _cleanup(session) -> None:
    session.execute(
        text(f"TRUNCATE {TABLES} RESTART IDENTITY CASCADE"))
    session.commit()


def _import_pending(session, root: Path, name: str):
    result = registry.import_skill(session, _write(root, name), status="pending",
                                   approved=APPROVED)
    session.commit()
    return result.skill.id, result.version.id


def test_pending_version_excluded_until_approval_then_eligible(tmp_path: Path) -> None:
    session = SessionLocal()
    try:
        _cleanup(session)
        if session.get(Project, PROJECT) is None:
            session.add(Project(id=PROJECT, name="Meta Skill", root_path="/projects/meta"))
        session.commit()

        skill_id, version_id = _import_pending(session, tmp_path, "proposed-lint")
        registry.set_enabled(session, skill_id, True, approved=APPROVED)
        session.commit()

        # Before approval: pending version is NOT a candidate.
        before = router.route_skills(session, "lint code quality", "coder", PROJECT,
                                     1000, max_skills=5, approved=APPROVED)
        assert version_id not in [s.candidate.skill_version_id for s in before.selected]

        # Request and grant an operator Approval to promote the pending version.
        approval = approvals.request(session, project_id=PROJECT,
                                     operation=skill_version_promote.OPERATION,
                                     requested_by="requester",
                                     target=skill_version_promote.target_for(version_id))
        granted = approvals.decide(session, approval.id, "grant", "approver", "looks good")
        assert granted["decision"] == "granted"

        # The version is now active and eligible for routing.
        version = session.get(SkillVersion, version_id)
        assert version.status == "active"

        after = router.route_skills(session, "lint code quality", "coder", PROJECT,
                                    1000, max_skills=5, approved=APPROVED)
        assert version_id in [s.candidate.skill_version_id for s in after.selected]
    finally:
        _cleanup(session)
        session.close()

