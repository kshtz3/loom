"""Server-side credential resolution for loom-gateway (Requirements 16.5 to 16.8, 28.6).

The gateway asks for one credential per model call. The secret is decrypted here and returned only on the
authenticated gateway route; nothing in this module logs or audits it. Selection looks only at credentials
bound to a pool of the call's project, so a credential outside the pool is never handed out. A pool with no
headroom returns None and records an operator notification so the caller can queue the Task.
"""
from datetime import datetime

from sqlalchemy.orm import Session

from containers.cell_quota import (
    CellAcl,
    CellLedger,
    CellLimits,
    limits_from_credential,
    reserve_for_cell,
    sanitize_cell_id,
)
from credentials import crypto, service
from credentials.selection import Requirements, select_credential
from lib.exceptions import ValidationFailed
from models.agent import Agent
from models.credential import Credential, CredentialPool
from services import audit, events

EXHAUSTED_EVENT = "credential.pool_exhausted"
FAILOVER_ACTION = "credential.failover"
ACL_DENIED_ACTION = "credential.acl_denied"
_PROVIDER_FALLBACK_ALIASES = {
    "gemini": ("google",),
    "google": ("gemini",),
    "copilot": ("github_copilot",),
    "github-copilot": ("github_copilot",),
}


def _record_failover(project_id: str, provider: str, exclude: frozenset[str], chosen: str | None) -> None:
    target = f"provider:{provider} failed:{','.join(sorted(exclude))} next:{chosen or 'none'}"
    audit.record(FAILOVER_ACTION, actor_user_id="service:gateway", project_id=project_id, target=target[:500],
                 outcome="success" if chosen else "failure")


def _cell_limits(row: Credential) -> CellLimits:
    return limits_from_credential(
        {
            "rpm_limit": getattr(row, "rpm_limit", None),
            "tpm_limit": getattr(row, "tpm_limit", None),
            "daily_cost_micro": getattr(row, "daily_cost_micro", None),
            "request_limit": getattr(row, "request_limit", None),
            "token_limit": getattr(row, "token_limit", None),
            "budget_cents": getattr(row, "budget_cents", None),
        }
    )


def _authorize_credential_role(
    db: Session,
    project_id: str,
    provider: str,
    row: Credential,
    role: str | None,
) -> bool:
    raw_roles = getattr(row, "allowed_roles", None)
    if role is None or not isinstance(raw_roles, (list, tuple, set, frozenset)) or not raw_roles:
        return True
    roles = frozenset(str(item).strip() for item in raw_roles if str(item).strip())
    normalized_role = role.strip()
    cell_id = sanitize_cell_id(project_id, row.id)
    try:
        CellAcl(project_id=project_id, roles=roles).authorize(project_id, normalized_role)
        return True
    except ValidationFailed:
        audit.record(
            ACL_DENIED_ACTION,
            actor_user_id="service:gateway",
            project_id=project_id,
            target=f"cell:{cell_id} provider:{provider} role:{normalized_role}"[:500],
            outcome="failure",
        )
        events.record(
            db,
            ACL_DENIED_ACTION,
            f"credential {row.id} denied for role {normalized_role} in project {project_id}",
            actor="gateway",
            project_id=project_id,
            data={"provider": provider, "credential_id": row.id, "cell_id": cell_id, "role": normalized_role},
        )
        db.commit()
        return False


def _reserve_credential_cell(
    db: Session,
    project_id: str,
    provider: str,
    row: Credential,
    estimated_tokens: int,
    ledger: CellLedger | None,
) -> bool:
    limits = _cell_limits(row)
    if limits.rpm <= 0 and limits.tpm <= 0 and limits.daily_cost_micro <= 0:
        return True
    allowed, exceeded = reserve_for_cell(
        project_id,
        row.id,
        limits,
        ledger=ledger,
        tokens=estimated_tokens,
    )
    if allowed:
        return True
    cell_id = sanitize_cell_id(project_id, row.id)
    events.record(
        db,
        EXHAUSTED_EVENT,
        f"cell {cell_id} quota exhausted ({exceeded}) for {provider} in project {project_id}",
        actor="gateway",
        project_id=project_id,
        data={"provider": provider, "credential_id": row.id, "cell_id": cell_id, "exceeded": exceeded},
    )
    db.commit()
    return False


def resolve(
    db: Session,
    project_id: str,
    provider: str,
    exclude: frozenset[str] = frozenset(),
    now: datetime | None = None,
    role: str | None = None,
    estimated_tokens: int = 0,
    ledger: CellLedger | None = None,
) -> dict | None:
    """Return `{id, provider, secret}` for the best credential of `provider`, or None when denied or exhausted.

    A non-empty `exclude` means earlier credentials failed with 429 or 5xx, so this is a failover and is audited.
    When `allowed_roles` or cell quota limits are configured on the credential, both are enforced fail-closed.
    """
    candidates = service.project_candidates(db, project_id, now)
    tried = [provider, *_PROVIDER_FALLBACK_ALIASES.get(provider.strip().lower(), ())]
    chosen = None
    for candidate_provider in tried:
        chosen = select_credential(candidates, Requirements(provider=candidate_provider), exclude)
        if chosen is not None:
            break
    if exclude:
        _record_failover(project_id, provider, exclude, chosen.id if chosen else None)
    if chosen is None:
        if any(c.provider in tried for c in candidates) or exclude:
            events.record(db, EXHAUSTED_EVENT, f"no {provider} credential with headroom in project {project_id}",
                          actor="gateway", project_id=project_id, data={"provider": provider})
            db.commit()
        return None
    row = db.get(Credential, chosen.id)
    if row is None:
        return None
    if not _authorize_credential_role(db, project_id, provider, row, role):
        return None
    if not _reserve_credential_cell(db, project_id, provider, row, estimated_tokens, ledger):
        return None
    return {"id": row.id, "provider": row.provider, "secret": crypto.decrypt(row.encrypted_secret)}


def ensure_agent_pool_headroom(
    db: Session,
    project_id: str,
    agent: Agent,
    *,
    task_id: str | None = None,
    actor: str = "orchestrator",
) -> dict | None:
    """Verify the agent's bound Credential_Pool has headroom; never fall through to another pool."""
    pool_id = agent.credential_pool_id
    if pool_id is None:
        return {"pool_id": None, "credential": None}
    pool = db.get(CredentialPool, pool_id)
    if pool is None or pool.project_id != project_id:
        events.record(
            db,
            EXHAUSTED_EVENT,
            f"credential pool {pool_id} unavailable for agent {agent.id} in project {project_id}",
            actor=actor,
            project_id=project_id,
            data={"pool_id": pool_id, "agent_id": agent.id, "task_id": task_id},
        )
        return None
    chosen = service.select_for_pool(db, pool.id)
    if chosen is None:
        events.record(
            db,
            EXHAUSTED_EVENT,
            f"no credential with headroom in pool {pool.id} for agent {agent.id}",
            actor=actor,
            project_id=project_id,
            data={"pool_id": pool.id, "agent_id": agent.id, "task_id": task_id},
        )
        return None
    return {"pool_id": pool.id, "credential": chosen}
