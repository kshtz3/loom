"""Skill outcome tracking and meta-skill proposal workflow (Task 10.9)."""
from sqlalchemy import Integer, case, func, select
from sqlalchemy.orm import Session

from approvals import service as approvals
from approvals import skill_version_promote
from lib.exceptions import ConflictError, NotFoundError
from lib.timeutil import iso, new_id
from models.coordination import Approval
from models.skill import Skill, SkillActivation, SkillOutcome, SkillVersion
from services import audit, events


def record_attempt_outcomes(
    db: Session,
    attempt_id: str,
    *,
    quality_gate_passed: bool,
    tokens_consumed: int = 0,
    cost_cents: int = 0,
    retry_count: int = 0,
) -> list[SkillOutcome]:
    """Write one SkillOutcome row per SkillActivation for a finished Attempt."""
    activations = list(
        db.scalars(select(SkillActivation).where(SkillActivation.attempt_id == attempt_id))
    )
    if not activations:
        return []
    existing_ids = set(
        db.scalars(
            select(SkillOutcome.skill_activation_id).where(
                SkillOutcome.skill_activation_id.in_([a.id for a in activations])
            )
        )
    )
    created: list[SkillOutcome] = []
    for activation in activations:
        if activation.id in existing_ids:
            continue
        row = SkillOutcome(
            id=new_id("sko"),
            skill_activation_id=activation.id,
            quality_gate_passed=quality_gate_passed,
            tokens_consumed=max(0, int(tokens_consumed)),
            cost_cents=max(0, int(cost_cents)),
            retry_count=max(0, int(retry_count)),
        )
        db.add(row)
        created.append(row)
    if created:
        db.commit()
    return created


def aggregate_outcomes(db: Session, skill_id: str | None = None) -> list[dict]:
    """Return aggregated SkillOutcome evidence per Skill for meta-skill analysis."""
    passed_expr = func.sum(case((SkillOutcome.quality_gate_passed.is_(True), 1), else_=0).cast(Integer))
    query = (
        select(
            Skill.id,
            Skill.name,
            func.count(SkillOutcome.id),
            passed_expr,
            func.avg(SkillOutcome.tokens_consumed),
            func.avg(SkillOutcome.cost_cents),
            func.avg(SkillOutcome.retry_count),
        )
        .join(SkillVersion, SkillVersion.skill_id == Skill.id)
        .join(SkillActivation, SkillActivation.skill_version_id == SkillVersion.id)
        .join(SkillOutcome, SkillOutcome.skill_activation_id == SkillActivation.id)
        .group_by(Skill.id, Skill.name)
        .order_by(Skill.name)
    )
    if skill_id is not None:
        query = query.where(Skill.id == skill_id)
    out: list[dict] = []
    for sid, name, runs, passes, avg_tokens, avg_cost, avg_retries in db.execute(query):
        run_count = int(runs or 0)
        pass_count = int(passes or 0)
        out.append({
            "skill_id": sid,
            "skill_name": name,
            "runs": run_count,
            "passes": pass_count,
            "failures": run_count - pass_count,
            "pass_rate": round(pass_count / run_count, 4) if run_count else 0.0,
            "avg_tokens": round(float(avg_tokens or 0.0), 2),
            "avg_cost_cents": round(float(avg_cost or 0.0), 2),
            "avg_retries": round(float(avg_retries or 0.0), 2),
        })
    return out


def list_proposals(db: Session, status: str = "pending") -> list[dict]:
    """List proposed Skill_Versions filtered by status (default `pending`)."""
    rows = db.execute(
        select(SkillVersion, Skill.name)
        .join(Skill, Skill.id == SkillVersion.skill_id)
        .where(SkillVersion.status == status)
        .order_by(SkillVersion.imported_at.desc())
    )
    return [
        {
            "id": version.id,
            "skill_id": version.skill_id,
            "skill_name": skill_name,
            "version": version.version,
            "status": version.status,
            "checksum": version.checksum,
            "frontmatter": version.frontmatter_json,
            "imported_at": iso(version.imported_at),
        }
        for version, skill_name in rows
    ]


def _pending_version(db: Session, version_id: str) -> SkillVersion:
    version = db.get(SkillVersion, version_id)
    if version is None:
        raise NotFoundError(f"skill proposal {version_id} not found")
    if version.status != "pending":
        raise ConflictError(
            f"skill proposal {version_id} is not pending (status {version.status})",
            field="status",
        )
    return version


def _find_pending_approval(db: Session, version_id: str) -> Approval | None:
    target = skill_version_promote.target_for(version_id)
    return db.scalars(
        select(Approval)
        .where(
            Approval.operation == skill_version_promote.OPERATION,
            Approval.target == target,
            Approval.decision.is_(None),
        )
        .order_by(Approval.requested_at.desc())
    ).first()


def approve_proposal(
    db: Session,
    version_id: str,
    *,
    actor: str,
    project_id: str | None = None,
    reason: str = "",
) -> dict:
    """Approve a pending Skill_Version proposal, promoting it to active."""
    version = _pending_version(db, version_id)
    pending_approval = _find_pending_approval(db, version_id)
    if pending_approval is None and project_id is not None:
        pending_approval = approvals.request(
            db,
            project_id=project_id,
            operation=skill_version_promote.OPERATION,
            requested_by="meta-skill",
            target=skill_version_promote.target_for(version_id),
            reason=reason,
        )
    if pending_approval is not None:
        result = approvals.decide(db, pending_approval.id, "grant", actor, reason)
        db.refresh(version)
        return {
            "id": version.id,
            "skill_id": version.skill_id,
            "version": version.version,
            "status": version.status,
            "approval_id": result["id"],
        }
    version.status = "active"
    db.commit()
    audit.record(
        "skill_version.promoted",
        actor_user_id=actor,
        project_id=project_id,
        target=f"skill_version:{version.id}",
    )
    if project_id:
        events.record(
            db,
            "skill_version.promoted",
            f"Skill proposal {version.id} approved",
            actor=actor,
            project_id=project_id,
            data={"skill_version_id": version.id, "skill_id": version.skill_id},
        )
    return {
        "id": version.id,
        "skill_id": version.skill_id,
        "version": version.version,
        "status": version.status,
        "approval_id": None,
    }


def reject_proposal(
    db: Session,
    version_id: str,
    *,
    actor: str,
    project_id: str | None = None,
    reason: str = "",
) -> dict:
    """Reject a pending Skill_Version proposal so it remains excluded from routing."""
    version = _pending_version(db, version_id)
    pending_approval = _find_pending_approval(db, version_id)
    approval_id: str | None = None
    if pending_approval is not None:
        result = approvals.decide(db, pending_approval.id, "deny", actor, reason)
        approval_id = result["id"]
    version.status = "rejected"
    db.commit()
    audit.record(
        "skill_version.rejected",
        actor_user_id=actor,
        project_id=project_id,
        target=f"skill_version:{version.id}",
    )
    if project_id:
        events.record(
            db,
            "skill_version.rejected",
            f"Skill proposal {version.id} rejected",
            actor=actor,
            project_id=project_id,
            data={"skill_version_id": version.id, "skill_id": version.skill_id},
        )
    return {
        "id": version.id,
        "skill_id": version.skill_id,
        "version": version.version,
        "status": version.status,
        "approval_id": approval_id,
    }
