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

MAX_TRAJECTORY_STEPS = 20
MAX_SEMANTIC_RETRIES = 1
MAX_DETERMINISTIC_RETRIES = 2

FOUR_GATE_ORDER: tuple[str, ...] = (
    "critic",
    "challenger",
    "auditor",
    "success_auditor",
)

FOUR_GATE_LABELS: dict[str, str] = {
    "critic": "Critic",
    "challenger": "Challenger",
    "auditor": "Auditor",
    "success_auditor": "Success Auditor",
}


@dataclass(frozen=True)
class TrajectoryCheckResult:
    """Evaluation of an attempt's model-step count against the 20-step ceiling."""

    step_count: int
    max_steps: int
    allowed: bool
    should_decompose: bool
    reason: str


@dataclass(frozen=True)
class RetryDecision:
    """Single-retry escalation decision for semantic vs deterministic failures."""

    retry_allowed: bool
    escalate: bool
    failure_kind: str
    attempt_number: int
    max_retries: int
    reason: str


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


def enforce_trajectory_cap(
    step_count: int,
    *,
    max_steps: int = MAX_TRAJECTORY_STEPS,
    raise_on_exceed: bool = False,
) -> TrajectoryCheckResult:
    """Enforce the 20-step trajectory cap and signal recursive decomposition when exceeded."""
    if step_count < 0:
        raise ValidationFailed("step_count must be non-negative", field="step_count")
    if max_steps < 1:
        raise ValidationFailed("max_steps must be at least 1", field="max_steps")
    if step_count > max_steps:
        reason = (
            f"trajectory exceeded {max_steps}-step cap ({step_count} > {max_steps}); "
            "decompose task into sub-milestones"
        )
        if raise_on_exceed:
            raise ValidationFailed(reason, field="step_count")
        return TrajectoryCheckResult(
            step_count=step_count,
            max_steps=max_steps,
            allowed=False,
            should_decompose=True,
            reason=reason,
        )
    return TrajectoryCheckResult(
        step_count=step_count,
        max_steps=max_steps,
        allowed=True,
        should_decompose=False,
        reason="within trajectory cap",
    )


def evaluate_retry_escalation(
    *,
    failure_kind: str = "semantic",
    retries_used: int = 0,
) -> RetryDecision:
    """Allow at most 1 targeted retry on semantic failures (2 on deterministic lint/type fixes)."""
    kind = (failure_kind or "").strip().lower()
    if kind not in ("semantic", "deterministic"):
        raise ValidationFailed(
            "failure_kind must be 'semantic' or 'deterministic'",
            field="failure_kind",
        )
    if retries_used < 0:
        raise ValidationFailed("retries_used must be non-negative", field="retries_used")
    max_retries = MAX_DETERMINISTIC_RETRIES if kind == "deterministic" else MAX_SEMANTIC_RETRIES
    if retries_used < max_retries:
        return RetryDecision(
            retry_allowed=True,
            escalate=False,
            failure_kind=kind,
            attempt_number=retries_used + 1,
            max_retries=max_retries,
            reason=f"targeted retry {retries_used + 1}/{max_retries} permitted for {kind} failure",
        )
    return RetryDecision(
        retry_allowed=False,
        escalate=True,
        failure_kind=kind,
        attempt_number=retries_used,
        max_retries=max_retries,
        reason=f"escalate to orchestrator: {kind} failure exhausted retry budget ({retries_used}/{max_retries})",
    )


def is_mocked_or_skipped_evidence(details: dict[str, Any] | None) -> tuple[bool, str]:
    """Detect mocked, stubbed, skipped, or unverified command output in gate details."""
    if not details:
        return False, ""
    if details.get("mocked") is True:
        return True, "mocked test or command output rejected"
    if details.get("stubbed") is True:
        return True, "stubbed pass rejected"
    if int(details.get("skipped_count", 0) or 0) > 0 and not details.get("allow_skipped"):
        return True, "skipped assertions rejected by anti-mocking gate"
    exit_code = details.get("command_exit_code")
    if exit_code is not None and exit_code != 0:
        return True, f"non-zero command exit code ({exit_code})"
    if details.get("stdout_verified") is False:
        return True, "command stdout not verified"
    return False, ""


class FourGateVerifier:
    """Independent 4-gate anti-mocking verifier (Critic, Challenger, Auditor, Success Auditor)."""

    def __init__(
        self,
        *,
        max_trajectory_steps: int = MAX_TRAJECTORY_STEPS,
        require_all_four_gates: bool = True,
    ) -> None:
        self.max_trajectory_steps = max_trajectory_steps
        self.require_all_four_gates = require_all_four_gates

    def check_trajectory(self, step_count: int, *, raise_on_exceed: bool = True) -> TrajectoryCheckResult:
        """Validate step_count against the configured trajectory cap."""
        return enforce_trajectory_cap(
            step_count,
            max_steps=self.max_trajectory_steps,
            raise_on_exceed=raise_on_exceed,
        )

    def check_retry(self, *, failure_kind: str = "semantic", retries_used: int = 0) -> RetryDecision:
        """Determine whether another targeted retry is allowed or escalation is required."""
        return evaluate_retry_escalation(failure_kind=failure_kind, retries_used=retries_used)

    def _validate_gates_present(self, gates: dict[str, Callable[[Task], GateOutcome]]) -> None:
        if not self.require_all_four_gates:
            return
        missing = [name for name in FOUR_GATE_ORDER if name not in gates]
        if missing:
            labels = ", ".join(FOUR_GATE_LABELS[m] for m in missing)
            raise ValidationFailed(
                f"missing mandatory verification gates: {labels}",
                field="gates",
            )

    def verify(
        self,
        db: Session,
        *,
        task_id: str,
        gates: dict[str, Callable[[Task], GateOutcome]],
        implementer_model: str = "",
        implementer_credential_id: str | None = None,
        verifier_model: str = "",
        verifier_credential_id: str | None = None,
        deterministic: bool = False,
        step_count: int = 0,
        attempt_id: str | None = None,
        actor: str = "four_gate_verifier",
    ) -> GateRunResult:
        """Execute Critic, Challenger, Auditor, and Success Auditor gates in strict order."""
        task = db.get(Task, task_id)
        if task is None:
            raise NotFoundError(f"task {task_id} not found")
        if step_count > 0:
            self.check_trajectory(step_count, raise_on_exceed=True)
        validate_verifier_independence(
            implementer_model=implementer_model,
            implementer_credential_id=implementer_credential_id,
            verifier_model=verifier_model,
            verifier_credential_id=verifier_credential_id,
            deterministic=deterministic,
        )
        self._validate_gates_present(gates)

        evidence_ids: list[str] = []
        outcomes: list[dict[str, Any]] = []
        for gate_name in FOUR_GATE_ORDER:
            fn = gates.get(gate_name)
            if fn is None:
                continue
            outcome = fn(task)
            flagged, reason = is_mocked_or_skipped_evidence(outcome.details)
            if flagged:
                outcome = GateOutcome(
                    stage=gate_name,
                    passed=False,
                    summary=f"anti-mocking violation in {FOUR_GATE_LABELS[gate_name]}: {reason}",
                    details=outcome.details,
                )
            ev_id = _record_evidence(db, task_id=task.id, attempt_id=attempt_id, outcome=outcome, actor=actor)
            evidence_ids.append(ev_id)
            outcomes.append(asdict(outcome))
            if not outcome.passed:
                repair_id = _handle_gate_failure(db, task=task, stage=gate_name, outcome=outcome, actor=actor)
                return GateRunResult(
                    task_id=task.id,
                    passed=False,
                    failed_stage=gate_name,
                    repair_task_id=repair_id,
                    evidence_ids=evidence_ids,
                    outcomes=outcomes,
                )

        events.record(
            db,
            "four_gate_verification.passed",
            f"All 4 anti-mocking gates passed for task {task.id}",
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
