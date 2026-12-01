"""Read-only audit log query. There is deliberately no write route."""
from datetime import datetime

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session
from audit import evidence

from lib.db import get_db
from services import audit

router = APIRouter(tags=["audit"])


class ExportOut(BaseModel):
    format: str
    sha256: str
    record_count: int
    hmac_sha256: str | None
    content: str
@router.get("/api/audit/export", response_model=ExportOut,
            summary="Export an evidence bundle with a SHA-256 manifest")
def export_audit(format: str = Query(default="jsonl", pattern="^(jsonl|csv)$"), project_id: str | None = None,
                 since: datetime | None = None, until: datetime | None = None,
                 db: Session = Depends(get_db)) -> dict:
    bundle, signature = evidence.build(db, format, project_id, since, until)
    return {"format": bundle.format, "sha256": bundle.sha256, "record_count": bundle.record_count,
            "hmac_sha256": signature, "content": bundle.data.decode("utf-8")}
@router.get("/api/audit", summary="Query the append-only audit log, newest first")
def list_audit(actor: str | None = None, project_id: str | None = None, action: str | None = None,
               since: datetime | None = None, until: datetime | None = None,
               before_id: int | None = None, limit: int = Query(default=100, ge=1, le=audit.MAX_PAGE),
               db: Session = Depends(get_db)) -> list[dict]:
    rows = audit.query(db, actor=actor, project_id=project_id, action=action, since=since,
                       until=until, before_id=before_id, limit=limit)
    return [audit.entry_json(row) for row in rows]
