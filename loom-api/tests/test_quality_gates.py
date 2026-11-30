"""Tests for Task 8.13: independent verification and ordered quality gates."""
import pytest
from sqlalchemy import select, text

from lib.db import SessionLocal
from lib.exceptions import ValidationFailed
from models.coordination import Evidence
from models.project import Project
from models.work import Task
from orchestrator.quality_gates import GATE_ORDER, GateOutcome, run_quality_gates

PROJ = "qg-proj"
TABLES = "evidence, events, tasks, projects"


@pytest.fixture
def db():
    s = SessionLocal()
    s.execute(text(f"TRUNCATE {TABLES} CASCADE"))
    s.add(Project(id=PROJ, name="QG", root_path="/projects/qg"))
    s.commit()
    yield s
    s.execute(text(f"TRUNCATE {TABLES} CASCADE"))
    s.commit()
    s.close()


def test_verifier_rejects_same_model_and_credential_unless_deterministic(db) -> None:
    t = Task(id="tk-ind", project_id=PROJ, title="Feature", status="verifying")
    db.add(t)
    db.commit()

    with pytest.raises(ValidationFailed):
        run_quality_gates(
            db,
            task_id=t.id,
            runners={},
            implementer_model="qwen2.5:7b",
            implementer_credential_id="cred-1",
            verifier_model="qwen2.5:7b",
            verifier_credential_id="cred-1",
            deterministic=False,
        )


def test_quality_gates_run_in_order_and_create_repair_task_on_failure(db) -> None:
    t = Task(id="tk-qg", project_id=PROJ, title="Implement endpoint", status="verifying", component="api")
    db.add(t)
    db.commit()

    executed: list[str] = []

    def make_runner(stage: str, ok: bool):
        def _run(_task: Task) -> GateOutcome:
            executed.append(stage)
            return GateOutcome(stage=stage, passed=ok, summary=f"{stage} {'ok' if ok else 'failed'}")
        return _run

    runners = {
        "static_hygiene": make_runner("static_hygiene", True),
        "unit_property": make_runner("unit_property", True),
        "integration": make_runner("integration", False),
        "sonarqube": make_runner("sonarqube", True),
        "independent_verifier": make_runner("independent_verifier", True),
    }

    res = run_quality_gates(
        db,
        task_id=t.id,
        runners=runners,
        implementer_model="qwen2.5:7b",
        verifier_model="claude-3-7-sonnet",
    )

    assert res.passed is False
    assert res.failed_stage == "integration"
    assert executed == ["static_hygiene", "unit_property", "integration"]
    assert res.repair_task_id is not None
    assert db.get(Task, t.id).status == "in_review"
    repair = db.get(Task, res.repair_task_id)
    assert repair is not None and repair.status == "ready"
    evs = db.scalars(select(Evidence).where(Evidence.task_id == t.id)).all()
    assert len(evs) == 3


def test_quality_gates_all_pass_stores_evidence_for_all_stages(db) -> None:
    t = Task(id="tk-pass", project_id=PROJ, title="Clean task", status="verifying")
    db.add(t)
    db.commit()

    runners = {s: (lambda task, st=s: GateOutcome(stage=st, passed=True, summary="ok")) for s in GATE_ORDER}
    res = run_quality_gates(db, task_id=t.id, runners=runners, deterministic=True)
    assert res.passed is True
    assert res.repair_task_id is None
    assert len(res.evidence_ids) == len(GATE_ORDER)
