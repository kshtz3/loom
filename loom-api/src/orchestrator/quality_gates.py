"""Multi-stage quality gates and independent verification (Task 8.13, Requirements 21.2-21.5)."""
import hashlib
import json
from dataclasses import asdict, dataclass
from typing import Any, Callable

from sqlalchemy.orm import Session

from lib.exceptions import NotFoundError, ValidationFailed
from lib.schemas import TaskIn
from lib.timeutil import new_id
from models.coordination import Evidence
from models.work import Task
from services import events, tasks as task_service

GATE_ORDER: tuple[str, ...] = (
    "static_hygiene",
    "unit_property",
    "integration",
    "sonarqube",
    "independent_verifier",
)


@dataclass(frozen=True)
class GateOutcome:
    """Result of running one quality gate stage."""

    stage: str
    passed: bool
    summary: str = ""
    details: dict[str, Any] | None = None


@dataclass(frozen=True)
class GateRunResult:
    """Aggregate result of running the ordered quality gate pipeline for a Task."""

    task_id: str
    passed: bool
    failed_stage: str | None
    repair_task_id: str | None
    evidence_ids: list[str]
    outcomes: list[dict[str, Any]]

    def to_dict(self) -> dict[str, Any]:
        """Return a JSON-serializable summary."""
        return asdict(self)


def validate_verifier_independence(
    *,
    implementer_model: str,
    implementer_credential_id: str | None,
    verifier_model: str,
    verifier_credential_id: str | None,
    deterministic: bool = False,
) -> None:
    """Ensure the verifier uses a different credential or model than the implementer, or is deterministic."""
    if deterministic:
        return
    same_model = (verifier_model or "") == (implementer_model or "")
    same_cred = verifier_credential_id == implementer_credential_id
    if same_model and same_cred:
        raise ValidationFailed(
            "independent verifier must use a different model or credential than the implementer, "
            "or run a deterministic pipeline",
            field="verifier_model",
        )


def _record_evidence(
    db: Session,
    *,
    task_id: str,
    attempt_id: str | None,
    outcome: GateOutcome,
    actor: str,
) -> str:
    payload = json.dumps(
        {"stage": outcome.stage, "passed": outcome.passed, "summary": outcome.summary, "details": outcome.details or {}},
        sort_keys=True,
    )
    digest = hashlib.sha256(payload.encode("utf-8")).hexdigest()
    ev = Evidence(
        id=new_id("ev"),
        task_id=task_id,
        attempt_id=attempt_id,
        acceptance_criterion_id=f"gate:{outcome.stage}"[:64],
        checksum=digest,
        evidence_type="gate_pass" if outcome.passed else "gate_fail",
        storage_ref=outcome.summary[:500],
        creator=actor[:120],
    )
    db.add(ev)
    db.flush()
    return ev.id


def _handle_gate_failure(
    db: Session,
    *,
    task: Task,
    stage: str,
    outcome: GateOutcome,
    actor: str,
) -> str:
    repair = task_service.create(
        db,
        TaskIn(
            project_id=task.project_id,
            mission_id=task.mission_id,
            title=f"Repair ({stage}): {task.title}"[:240],
            description=f"Failing quality gate '{stage}' on task {task.id}: {outcome.summary}",
            acceptance=[f"Quality gate '{stage}' passes on re-verification"],
            component=task.component or "root",
            touches=list(task.touches or []),
            priority=max(1, int(task.priority or 3) - 1),
        ),
        actor=actor,
        commit=False,
    )
    task.status = "in_review"
    events.record(
        db,
        "quality_gate.failed",
        f"Gate {stage} failed for task {task.id}; created repair task {repair.id}",
        actor=actor,
        project_id=task.project_id,
        data={"task_id": task.id, "stage": stage, "repair_task_id": repair.id},
    )
    db.commit()
    return repair.id


def run_quality_gates(
    db: Session,
    *,
    task_id: str,
    runners: dict[str, Callable[[Task], GateOutcome]],
    implementer_model: str = "",
    implementer_credential_id: str | None = None,
    verifier_model: str = "",
    verifier_credential_id: str | None = None,
    deterministic: bool = False,
    attempt_id: str | None = None,
    actor: str = "verifier",
) -> GateRunResult:
    """Execute quality gates in strict order, store Evidence, and create a repair Task on failure."""
    task = db.get(Task, task_id)
    if task is None:
        raise NotFoundError(f"task {task_id} not found")

    validate_verifier_independence(
        implementer_model=implementer_model,
        implementer_credential_id=implementer_credential_id,
        verifier_model=verifier_model,
        verifier_credential_id=verifier_credential_id,
        deterministic=deterministic,
    )

    evidence_ids: list[str] = []
    outcomes: list[dict[str, Any]] = []

    for stage in GATE_ORDER:
        fn = runners.get(stage)
        if fn is None:
            continue
        outcome = fn(task)
        ev_id = _record_evidence(db, task_id=task.id, attempt_id=attempt_id, outcome=outcome, actor=actor)
        evidence_ids.append(ev_id)
        outcomes.append(asdict(outcome))

        if not outcome.passed:
            repair_id = _handle_gate_failure(db, task=task, stage=stage, outcome=outcome, actor=actor)
            return GateRunResult(
                task_id=task.id,
                passed=False,
                failed_stage=stage,
                repair_task_id=repair_id,
                evidence_ids=evidence_ids,
                outcomes=outcomes,
            )

    events.record(
        db,
        "quality_gate.passed",
        f"All quality gates passed for task {task.id}",
        actor=actor,
        project_id=task.project_id,
        data={"task_id": task.id, "evidence_ids": evidence_ids},
    )
    db.commit()
    return GateRunResult(
        task_id=task.id,
        passed=True,
        failed_stage=None,
        repair_task_id=None,
        evidence_ids=evidence_ids,
        outcomes=outcomes,
    )
