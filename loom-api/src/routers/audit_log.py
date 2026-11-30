"""Read-only audit log query. There is deliberately no write route."""
from datetime import datetime

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from lib.db import get_db
from services import audit

router = APIRouter(tags=["audit"])


@router.get("/api/audit", summary="Query the append-only audit log, newest first")
def list_audit(actor: str | None = None, project_id: str | None = None, action: str | None = None,
               since: datetime | None = None, until: datetime | None = None,
               before_id: int | None = None, limit: int = Query(default=100, ge=1, le=audit.MAX_PAGE),
               db: Session = Depends(get_db)) -> list[dict]:
    rows = audit.query(db, actor=actor, project_id=project_id, action=action, since=since,
                       until=until, before_id=before_id, limit=limit)
    return [audit.entry_json(row) for row in rows]
