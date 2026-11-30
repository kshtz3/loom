"""Server-side credential resolution for loom-gateway (Requirements 16.5 to 16.8, 28.6).

The gateway asks for one credential per model call. The secret is decrypted here and returned only on the
authenticated gateway route; nothing in this module logs or audits it. Selection looks only at credentials
bound to a pool of the call's project, so a credential outside the pool is never handed out. A pool with no
headroom returns None and records an operator notification so the caller can queue the Task.
"""
from datetime import datetime

from sqlalchemy.orm import Session

from credentials import crypto, service
from credentials.selection import Requirements, select_credential
from models.agent import Agent
from models.credential import Credential, CredentialPool
from services import audit, events

EXHAUSTED_EVENT = "credential.pool_exhausted"
FAILOVER_ACTION = "credential.failover"


def _record_failover(project_id: str, provider: str, exclude: frozenset[str], chosen: str | None) -> None:
    target = f"provider:{provider} failed:{','.join(sorted(exclude))} next:{chosen or 'none'}"
    audit.record(FAILOVER_ACTION, actor_user_id="service:gateway", project_id=project_id, target=target[:500],
                 outcome="success" if chosen else "failure")


def resolve(db: Session, project_id: str, provider: str, exclude: frozenset[str] = frozenset(),
            now: datetime | None = None) -> dict | None:
    """Return `{id, provider, secret}` for the best credential of `provider`, or None when the pool has none.

    A non-empty `exclude` means earlier credentials failed with 429 or 5xx, so this is a failover and is audited.
    """
    candidates = service.project_candidates(db, project_id, now)
    chosen = select_credential(candidates, Requirements(provider=provider), exclude)
    if exclude:
        _record_failover(project_id, provider, exclude, chosen.id if chosen else None)
    if chosen is None:
        if any(c.provider == provider for c in candidates) or exclude:
            events.record(db, EXHAUSTED_EVENT, f"no {provider} credential with headroom in project {project_id}",
                          actor="gateway", project_id=project_id, data={"provider": provider})
            db.commit()
        return None
    row = db.get(Credential, chosen.id)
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
