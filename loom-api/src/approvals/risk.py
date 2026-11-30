"""The editable risk table. Operations that are not in the table are treated as High risk."""
from sqlalchemy import select
from sqlalchemy.orm import Session

from lib.exceptions import ValidationFailed
from models.coordination import RiskClass
from registry.risk import RISK_LEVELS
from services import audit, events

HIGH = "high"
UNKNOWN_OPERATION_RISK = HIGH
AUDIT_RISK_CHANGE = "risk_class.change"


def classify(db: Session, operation: str) -> str:
    """Risk class of an operation. Unknown operations fail closed to High."""
    row = db.get(RiskClass, operation)
    return row.risk_class if row is not None else UNKNOWN_OPERATION_RISK


def is_high(db: Session, operation: str) -> bool:
    return classify(db, operation) == HIGH


def risk_json(row: RiskClass) -> dict:
    return {"operation": row.operation, "risk_class": row.risk_class, "description": row.description}


def list_all(db: Session) -> list[dict]:
    return [risk_json(r) for r in db.scalars(select(RiskClass).order_by(RiskClass.operation))]


def set_class(db: Session, operation: str, risk_class: str, description: str | None, actor: str) -> dict:
    """Create or change one row of the table. The change is recorded as an event and an audit entry."""
    if risk_class not in RISK_LEVELS:
        raise ValidationFailed(f"risk_class must be one of {', '.join(RISK_LEVELS)}", field="risk_class")
    row = db.get(RiskClass, operation)
    previous = row.risk_class if row is not None else None
    if row is None:
        row = RiskClass(operation=operation, risk_class=risk_class, description=description or "")
        db.add(row)
    else:
        row.risk_class = risk_class
        if description is not None:
            row.description = description
    events.record(db, "risk_class.changed", f"Risk of {operation}: {previous or 'new'} to {risk_class}",
                  actor=actor, data={"operation": operation, "from": previous, "to": risk_class})
    db.commit()
    audit.record(AUDIT_RISK_CHANGE, actor_user_id=actor, target=f"{operation}:{risk_class}")
    return risk_json(row)
