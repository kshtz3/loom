"""Service layer for the self-coding platform: generated tools, audit reports, 4-gate verdicts."""
from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy.orm import Session

from lib.timeutil import new_id, utcnow
from models.self_coding import (
    FourGateVerdict,
    MetaSkillProposal,
    SelfAuditReport,
    SelfCodingTool,
)
from services import events


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def register_tool(
    db: Session,
    *,
    name: str,
    kind: str,
    source: str,
    generated_by: str,
    project_id: str,
) -> SelfCodingTool:
    """Register a new self-generated tool/skill with pending status."""
    row = SelfCodingTool(
        id=new_id("sct"),
        name=name,
        kind=kind,
        source=source,
        generated_by=generated_by,
        status="pending",
        project_id=project_id,
    )
    db.add(row)
    db.flush()
    events.record(
        db,
        "self_coding.tool_registered",
        f"Self-coding tool registered: {name}",
        actor=generated_by,
        project_id=project_id,
        data={"tool_id": row.id, "name": name, "kind": kind},
    )
    db.commit()
    return row


def list_tools(db: Session, project_id: str | None = None) -> list[SelfCodingTool]:
    """List self-coding tools, optionally filtered by project."""
    query = db.query(SelfCodingTool)
    if project_id is not None:
        query = query.filter(SelfCodingTool.project_id == project_id)
    return query.order_by(SelfCodingTool.created_at.desc()).all()


def get_tool(db: Session, tool_id: str) -> SelfCodingTool | None:
    """Get a self-coding tool by id."""
    return db.get(SelfCodingTool, tool_id)


def set_tool_status(
    db: Session, tool_id: str, status: str, evidence_checksum: str | None = None
) -> SelfCodingTool | None:
    """Update a tool's status and optional evidence checksum."""
    row = db.get(SelfCodingTool, tool_id)
    if row is None:
        return None
    row.status = status
    if evidence_checksum is not None:
        row.evidence_checksum = evidence_checksum
    db.flush()
    db.commit()
    return row


def record_audit_report(
    db: Session,
    *,
    scope: str,
    findings: list[dict[str, Any]],
    risk_level: str,
    auditor: str,
    project_id: str,
) -> SelfAuditReport:
    """Record a self-audit report."""
    row = SelfAuditReport(
        id=new_id("sar"),
        scope=scope,
        findings=findings,
        risk_level=risk_level,
        auditor=auditor,
        project_id=project_id,
    )
    db.add(row)
    db.flush()
    events.record(
        db,
        "self_audit.report_recorded",
        f"Self-audit report recorded: {scope} ({risk_level})",
        actor=auditor,
        project_id=project_id,
        data={"report_id": row.id, "scope": scope, "risk_level": risk_level},
    )
    db.commit()
    return row


def record_gate_verdict(
    db: Session,
    *,
    artifact_id: str,
    artifact_type: str,
    gate: str,
    verdict: str,
    reasoning: str,
    reviewer: str,
    project_id: str,
) -> FourGateVerdict:
    """Record one 4-gate verdict on a self-generated artifact."""
    row = FourGateVerdict(
        id=new_id("fgv"),
        artifact_id=artifact_id,
        artifact_type=artifact_type,
        gate=gate,
        verdict=verdict,
        reasoning=reasoning,
        reviewer=reviewer,
        project_id=project_id,
    )
    db.add(row)
    db.flush()
    events.record(
        db,
        "four_gate.verdict_recorded",
        f"4-gate verdict: {gate}={verdict} for {artifact_type} {artifact_id}",
        actor=reviewer,
        project_id=project_id,
        data={
            "verdict_id": row.id,
            "artifact_id": artifact_id,
            "gate": gate,
            "verdict": verdict,
        },
    )
    db.commit()
    return row


def list_verdicts(db: Session, artifact_id: str | None = None) -> list[FourGateVerdict]:
    """List 4-gate verdicts, optionally filtered by artifact."""
    query = db.query(FourGateVerdict)
    if artifact_id is not None:
        query = query.filter(FourGateVerdict.artifact_id == artifact_id)
    return query.order_by(FourGateVerdict.created_at.desc()).all()


def propose_meta_skill(
    db: Session,
    *,
    title: str,
    description: str,
    proposed_by: str,
    project_id: str,
) -> MetaSkillProposal:
    """Propose a meta-skill improvement from skill outcome evidence."""
    row = MetaSkillProposal(
        id=new_id("msp"),
        title=title,
        description=description,
        status="pending",
        proposed_by=proposed_by,
        project_id=project_id,
    )
    db.add(row)
    db.flush()
    events.record(
        db,
        "meta_skill.proposed",
        f"Meta-skill proposed: {title}",
        actor=proposed_by,
        project_id=project_id,
        data={"proposal_id": row.id, "title": title},
    )
    db.commit()
    return row


def approve_meta_skill(
    db: Session, proposal_id: str, approved_by: str
) -> MetaSkillProposal | None:
    """Approve a pending meta-skill proposal."""
    row = db.get(MetaSkillProposal, proposal_id)
    if row is None or row.status != "pending":
        return None
    row.status = "approved"
    row.approved_by = approved_by
    row.approved_at = utcnow()
    db.flush()
    events.record(
        db,
        "meta_skill.approved",
        f"Meta-skill approved: {row.title}",
        actor=approved_by,
        project_id=row.project_id,
        data={"proposal_id": proposal_id},
    )
    db.commit()
    return row


def reject_meta_skill(
    db: Session, proposal_id: str, rejected_by: str
) -> MetaSkillProposal | None:
    """Reject a pending meta-skill proposal."""
    row = db.get(MetaSkillProposal, proposal_id)
    if row is None or row.status != "pending":
        return None
    row.status = "rejected"
    db.flush()
    events.record(
        db,
        "meta_skill.rejected",
        f"Meta-skill rejected: {row.title}",
        actor=rejected_by,
        project_id=row.project_id,
        data={"proposal_id": proposal_id},
    )
    db.commit()
    return row
