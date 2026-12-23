"""Credential, pool and usage operations. Every change writes an audit entry.

Plaintext secrets exist only inside `create`, `replace_secret` and `rotate_encryption_key`. No
function here returns, logs or audits a secret; views carry the masked form only.
"""
from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from credentials import crypto
from credentials.selection import Candidate, Requirements, headroom, select_credential
from lib.exceptions import ConflictError, NotFoundError
from lib.timeutil import iso, new_id, utcnow
from models.credential import Credential, CredentialPool, CredentialPoolMember, CredentialUsage
from models.project import Project
from services import audit

LIMIT_FIELDS = (
    "request_limit",
    "token_limit",
    "budget_cents",
    "rpm_limit",
    "tpm_limit",
    "daily_cost_micro",
    "allowed_roles",
)


def usage_window(now: datetime | None = None) -> datetime:
    """Start of the current usage window: midnight UTC."""
    moment = now or utcnow()
    return moment.replace(hour=0, minute=0, second=0, microsecond=0)


def credential_view(row: Credential) -> dict:
    """API shape of a credential. The encrypted value is never included."""
    return {
        "id": row.id,
        "provider": row.provider,
        "masked": row.masked_display,
        "request_limit": row.request_limit,
        "token_limit": row.token_limit,
        "budget_cents": row.budget_cents,
        "rpm_limit": getattr(row, "rpm_limit", None),
        "tpm_limit": getattr(row, "tpm_limit", None),
        "daily_cost_micro": getattr(row, "daily_cost_micro", None),
        "allowed_roles": getattr(row, "allowed_roles", None),
        "created_at": iso(row.created_at),
    }


def pool_view(db: Session, pool: CredentialPool) -> dict:
    members = db.scalars(select(CredentialPoolMember.credential_id)
                         .where(CredentialPoolMember.pool_id == pool.id)
                         .order_by(CredentialPoolMember.credential_id)).all()
    return {"id": pool.id, "project_id": pool.project_id, "name": pool.name,
            "credential_ids": list(members)}


def _audit(action: str, target: str, actor: str | None, project_id: str | None = None) -> None:
    audit.record(action, actor_user_id=actor, project_id=project_id, target=target)


def get_credential(db: Session, credential_id: str) -> Credential:
    row = db.get(Credential, credential_id)
    if row is None:
        raise NotFoundError(f"credential {credential_id} not found")
    return row


def get_pool(db: Session, pool_id: str) -> CredentialPool:
    row = db.get(CredentialPool, pool_id)
    if row is None:
        raise NotFoundError(f"credential pool {pool_id} not found")
    return row


def create_credential(db: Session, provider: str, secret: str, limits: dict[str, Any],
                      actor: str | None = None) -> dict:
    values = {name: limits.get(name) for name in LIMIT_FIELDS if hasattr(Credential, name)}
    row = Credential(id=new_id("cred"), provider=provider, encrypted_secret=crypto.encrypt(secret),
                     masked_display=crypto.mask(secret), **values)
    db.add(row)
    db.commit()
    _audit("credential.create", f"credential:{row.id} {row.masked_display}", actor)
    return credential_view(row)


def list_credentials(db: Session) -> list[dict]:
    return [credential_view(r) for r in db.scalars(select(Credential).order_by(Credential.created_at))]


def update_limits(db: Session, credential_id: str, limits: dict[str, Any],
                  actor: str | None = None) -> dict:
    """Set the limits named in `limits`; a value of None clears that limit."""
    row = get_credential(db, credential_id)
    for name in LIMIT_FIELDS:
        if name in limits and hasattr(row, name):
            setattr(row, name, limits[name])
    db.commit()
    _audit("credential.update", f"credential:{row.id} {row.masked_display}", actor)
    return credential_view(row)


def replace_secret(db: Session, credential_id: str, secret: str, actor: str | None = None) -> dict:
    """Swap in a new secret; usage history stays because the credential id is unchanged."""
    row = get_credential(db, credential_id)
    row.encrypted_secret = crypto.encrypt(secret)
    row.masked_display = crypto.mask(secret)
    db.commit()
    _audit("credential.rotate_secret", f"credential:{row.id} {row.masked_display}", actor)
    return credential_view(row)


def delete_credential(db: Session, credential_id: str, actor: str | None = None) -> None:
    row = get_credential(db, credential_id)
    target = f"credential:{row.id} {row.masked_display}"
    db.delete(row)
    db.commit()
    _audit("credential.delete", target, actor)


def create_pool(db: Session, project_id: str, name: str, actor: str | None = None) -> dict:
    if db.get(Project, project_id) is None:
        raise NotFoundError(f"project {project_id} not found")
    taken = db.scalar(select(CredentialPool.id).where(CredentialPool.project_id == project_id,
                                                      CredentialPool.name == name))
    if taken:
        raise ConflictError(f"pool '{name}' already exists in project {project_id}", field="name")
    pool = CredentialPool(id=new_id("pool"), project_id=project_id, name=name)
    db.add(pool)
    db.commit()
    _audit("credential_pool.create", f"pool:{pool.id} {name}", actor, project_id)
    return pool_view(db, pool)


def list_pools(db: Session, project_id: str) -> list[dict]:
    pools = db.scalars(select(CredentialPool).where(CredentialPool.project_id == project_id)
                       .order_by(CredentialPool.name))
    return [pool_view(db, p) for p in pools]


def delete_pool(db: Session, pool_id: str, actor: str | None = None) -> None:
    pool = get_pool(db, pool_id)
    project_id, target = pool.project_id, f"pool:{pool.id} {pool.name}"
    db.delete(pool)
    db.commit()
    _audit("credential_pool.delete", target, actor, project_id)


def bind(db: Session, pool_id: str, credential_id: str, actor: str | None = None) -> dict:
    pool = get_pool(db, pool_id)
    cred = get_credential(db, credential_id)
    if db.get(CredentialPoolMember, (pool_id, credential_id)) is None:
        db.add(CredentialPoolMember(pool_id=pool_id, credential_id=credential_id))
        db.commit()
    _audit("credential_pool.bind", f"pool:{pool.id} credential:{cred.id} {cred.masked_display}",
           actor, pool.project_id)
    return pool_view(db, pool)


def unbind(db: Session, pool_id: str, credential_id: str, actor: str | None = None) -> dict:
    pool = get_pool(db, pool_id)
    member = db.get(CredentialPoolMember, (pool_id, credential_id))
    if member is None:
        raise NotFoundError(f"credential {credential_id} is not in pool {pool_id}")
    db.delete(member)
    db.commit()
    _audit("credential_pool.unbind", f"pool:{pool.id} credential:{credential_id}", actor, pool.project_id)
    return pool_view(db, pool)


def record_usage(db: Session, credential_id: str, *, requests: int = 0, tokens: int = 0,
                 cost_cents: int = 0, now: datetime | None = None) -> None:
    """Add to the current window counters, creating the window row on first use."""
    get_credential(db, credential_id)
    start = usage_window(now)
    row = db.scalar(select(CredentialUsage).where(CredentialUsage.credential_id == credential_id,
                                                  CredentialUsage.window_start == start)
                    .with_for_update())
    if row is None:
        row = CredentialUsage(credential_id=credential_id, window_start=start,
                              requests=0, tokens=0, cost_cents=0)
        db.add(row)
    row.requests += requests
    row.tokens += tokens
    row.cost_cents += cost_cents
    db.commit()


def usage_view(db: Session, credential_id: str, now: datetime | None = None) -> dict:
    """Current window usage together with remaining headroom per dimension."""
    row = get_credential(db, credential_id)
    candidate = _candidate(db, row, usage_window(now))
    return {"credential_id": row.id, "masked": row.masked_display,
            "window_start": iso(usage_window(now)), "requests": candidate.used_requests,
            "tokens": candidate.used_tokens, "cost_cents": candidate.used_cost_cents,
            "headroom": headroom(candidate)}


def _candidate(db: Session, row: Credential, window: datetime) -> Candidate:
    usage = db.scalar(select(CredentialUsage).where(CredentialUsage.credential_id == row.id,
                                                    CredentialUsage.window_start == window))
    last = db.scalar(select(CredentialUsage.window_start)
                     .where(CredentialUsage.credential_id == row.id)
                     .order_by(CredentialUsage.window_start.desc()).limit(1))
    return Candidate(row.id, row.provider, row.request_limit, row.token_limit, row.budget_cents,
                     usage.requests if usage else 0, usage.tokens if usage else 0,
                     usage.cost_cents if usage else 0, last)


def select_for_pool(db: Session, pool_id: str, requirements: Requirements | None = None,
                    exclude: frozenset[str] = frozenset(), now: datetime | None = None) -> dict | None:
    """Select a credential from one pool only. None means queue the task and notify the operator."""
    get_pool(db, pool_id)
    window = usage_window(now)
    rows = db.scalars(select(Credential).join(CredentialPoolMember,
                                              CredentialPoolMember.credential_id == Credential.id)
                      .where(CredentialPoolMember.pool_id == pool_id))
    chosen = select_credential([_candidate(db, r, window) for r in rows], requirements, exclude)
    return credential_view(db.get(Credential, chosen.id)) if chosen else None


def project_candidates(db: Session, project_id: str, now: datetime | None = None) -> list[Candidate]:
    """Every credential bound to any pool of the project, as selector candidates. No other credential appears."""
    window = usage_window(now)
    rows = db.scalars(
        select(Credential)
        .join(CredentialPoolMember, CredentialPoolMember.credential_id == Credential.id)
        .join(CredentialPool, CredentialPool.id == CredentialPoolMember.pool_id)
        .where(CredentialPool.project_id == project_id)
    )
    seen: dict[str, Credential] = {}
    for row in rows:
        seen.setdefault(row.id, row)
    return [_candidate(db, r, window) for r in seen.values()]


def rotate_encryption_key(db: Session, old_key: str, new_key: str, actor: str | None = None) -> int:
    """Re-encrypt every stored secret from `old_key` to `new_key` in one transaction.

    Every row is decrypted before any is written, so a wrong old key changes nothing.
    Returns the number of rows re-encrypted.
    """
    rows = list(db.scalars(select(Credential)))
    fresh = [crypto.encrypt(crypto.decrypt(r.encrypted_secret, old_key), new_key) for r in rows]
    for row, value in zip(rows, fresh):
        row.encrypted_secret = value
    db.commit()
    _audit("credential.rotate_key", f"credentials:{len(rows)}", actor)
    return len(rows)
