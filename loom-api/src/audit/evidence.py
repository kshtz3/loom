"""Evidence bundle assembly: page the audit log, export it deterministically and sign the digest."""
import hashlib
import hmac
from datetime import datetime
from sqlalchemy.orm import Session
from audit.exporter import AuditExportBundle, export_audit_bundle
from config import settings
from services import audit
MAX_EXPORT_ROWS = 50_000
def collect(db: Session, project_id: str | None, since: datetime | None, until: datetime | None) -> list[dict]:
    """Audit entries in the window, oldest first, capped at MAX_EXPORT_ROWS."""
    rows: list[dict] = []
    before_id: int | None = None
    while len(rows) < MAX_EXPORT_ROWS:
        page = audit.query(db, project_id=project_id, since=since, until=until, before_id=before_id,
                           limit=audit.MAX_PAGE)
        if not page:
            break
        rows.extend(audit.entry_json(row) for row in page)
        before_id = page[-1].id
    return sorted(rows[:MAX_EXPORT_ROWS], key=lambda item: item["id"])
def sign_digest(sha256: str) -> str | None:
    """HMAC-SHA256 of the bundle digest under LOOM_SIGNING_KEY, or None when no signing key is set."""
    if not settings.signing_key:
        return None
    return hmac.new(settings.signing_key.encode("utf-8"), sha256.encode("ascii"), hashlib.sha256).hexdigest()
def build(db: Session, fmt: str, project_id: str | None, since: datetime | None,
          until: datetime | None) -> tuple[AuditExportBundle, str | None]:
    """Return the exported bundle and its HMAC signature (None when unsigned)."""
    bundle = export_audit_bundle(collect(db, project_id, since, until), fmt)
    return bundle, sign_digest(bundle.sha256)
