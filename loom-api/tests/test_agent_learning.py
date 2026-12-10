"""Unit and API tests for agent_learning persistence and fresh-context brief formatting."""
from fastapi.testclient import TestClient
from sqlalchemy import delete, text

from lib.db import SessionLocal
from main import app
from models.identity import User
from rbac import accounts
from skills import learning

TABLES = "agent_learning, skills"


def _reset_tables(session) -> None:
    session.execute(text(f"TRUNCATE {TABLES} CASCADE"))
    session.commit()


def test_format_learning_brief_respects_budget() -> None:
    lessons = [
        {"outcome_passed": False, "failure_category": "css", "lesson_learned": "Keep input borders >= 3:1 contrast."},
        {"outcome_passed": True, "failure_category": None, "lesson_learned": "Use 1lh icons in buttons."},
        {"outcome_passed": True, "failure_category": None, "lesson_learned": "X" * 500},
    ]
    brief = learning.format_learning_brief(lessons, max_chars=95)
    assert "[FAIL:css] Keep input borders >= 3:1 contrast." in brief
    assert "[PASS] Use 1lh icons in buttons." in brief
    assert "XXX" not in brief
    assert len(brief) <= 95


def test_record_list_and_summarize_role_learnings() -> None:
    db = SessionLocal()
    try:
        _reset_tables(db)
        first = learning.record_lesson(
            db,
            role_tag="Frontend-Dev",
            attempt_id="att-001",
            outcome_passed=False,
            failure_category="a11y",
            lesson_learned="Set explicit --input-border contrast >= 3:1.",
            tokens_saved=120,
        )
        second = learning.record_lesson(
            db,
            role_tag="frontend-dev",
            attempt_id="att-002",
            outcome_passed=True,
            lesson_learned="Use fresh context + progress ledger across iterations.",
            tokens_saved=340,
        )
        assert first.role_tag == "frontend-dev"
        assert second.tokens_saved == 340

        summary = learning.summarize_role_learnings(db, "frontend-dev", limit=5)
        assert summary["total_lessons"] == 2
        assert summary["passes"] == 1
        assert summary["failures"] == 1
        assert summary["tokens_saved"] == 460
        assert "[FAIL:a11y]" in summary["brief"]
        assert "[PASS]" in summary["brief"]
    finally:
        _reset_tables(db)
        db.close()


def test_learning_api_roundtrip() -> None:
    db = SessionLocal()
    try:
        _reset_tables(db)
        db.execute(delete(User))
        db.commit()
        accounts.create_user(db, email="learn-op@example.com", password="correct-horse-battery", role="admin")
        client = TestClient(app)
        token = client.post(
            "/api/auth/login",
            json={"email": "learn-op@example.com", "password": "correct-horse-battery"},
        ).json()["access_token"]
        headers = {"Authorization": f"Bearer {token}"}

        created = client.post(
            "/api/skills/learnings",
            json={
                "role_tag": "qa-verifier",
                "attempt_id": "att-api-1",
                "outcome_passed": True,
                "lesson_learned": "Check real test runner exit codes before approval.",
                "tokens_saved": 250,
            },
            headers=headers,
        )
        assert created.status_code == 201, created.text
        assert created.json()["role_tag"] == "qa-verifier"

        listed = client.get("/api/skills/learnings?role_tag=qa-verifier", headers=headers)
        assert listed.status_code == 200
        assert len(listed.json()) == 1

        brief = client.get("/api/skills/learnings/brief/qa-verifier", headers=headers)
        assert brief.status_code == 200
        assert brief.json()["passes"] == 1
        assert brief.json()["tokens_saved"] == 250
    finally:
        _reset_tables(db)
        db.close()
