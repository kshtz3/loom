"""Scoped MCP API key management and verification endpoints (Layer 1 auth)."""
from datetime import datetime
import hashlib
import hmac
import secrets

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from lib.db import get_db
from lib.exceptions import AuthorizationError, NotFoundError, ValidationFailed
from lib.timeutil import aware, iso, utcnow
from models.mcp_api_key import McpApiKey
from services import audit

router = APIRouter(prefix="/api/mcp-keys", tags=["mcp-keys"])

TOKEN_PREFIX = "loom_mcp_"


def _clean_string_list(values: list[str], field_name: str) -> list[str]:
    seen: list[str] = []
    for raw in values:
        item = raw.strip()
        if not item:
            raise ValueError(f"{field_name} entries must be non-empty strings")
        if item not in seen:
            seen.append(item)
    return seen


def _hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _key_prefix(key_id: str) -> str:
    return f"{TOKEN_PREFIX}{key_id}"


def _is_active(row: McpApiKey, now: datetime) -> bool:
    if row.revoked_at is not None:
        return False
    expires = aware(row.expires_at)
    return expires is None or expires > now


def _key_view(row: McpApiKey, now: datetime | None = None) -> dict:
    moment = now or utcnow()
    return {
        "id": row.id,
        "name": row.name,
        "prefix": _key_prefix(row.id),
        "project_ids": list(row.project_ids or []),
        "allowed_tools": list(row.allowed_tools or []),
        "rate_limit": row.rate_limit,
        "expires_at": iso(row.expires_at),
        "revoked_at": iso(row.revoked_at),
        "created_at": iso(row.created_at),
        "active": _is_active(row, moment),
    }


def _actor(request: Request) -> str | None:
    return getattr(request.state, "user_id", None)


class McpKeyIn(BaseModel):
    """Request body for minting a new scoped Layer 1 MCP API key."""

    name: str = Field(min_length=1, max_length=120)
    project_ids: list[str] = Field(default_factory=list, max_length=100)
    allowed_tools: list[str] = Field(default_factory=list, max_length=200)
    rate_limit: int = Field(default=60, ge=1, le=100_000)
    expires_at: datetime | None = None

    @field_validator("name")
    @classmethod
    def _strip_name(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("name must be non-empty")
        return cleaned

    @field_validator("project_ids")
    @classmethod
    def _clean_projects(cls, values: list[str]) -> list[str]:
        return _clean_string_list(values, "project_ids")

    @field_validator("allowed_tools")
    @classmethod
    def _clean_tools(cls, values: list[str]) -> list[str]:
        return _clean_string_list(values, "allowed_tools")


class McpKeyOut(BaseModel):
    """Public metadata view of a scoped MCP API key (never includes key_hash or plaintext)."""

    id: str
    name: str
    prefix: str
    project_ids: list[str]
    allowed_tools: list[str]
    rate_limit: int
    expires_at: str | None
    revoked_at: str | None
    created_at: str | None
    active: bool


class McpKeyCreateOut(McpKeyOut):
    """Creation response returning the plaintext token once."""

    token: str


class McpKeyVerifyIn(BaseModel):
    """Verification request submitted by loom-mcp for a Layer 1 Bearer key."""

    token: str = Field(min_length=1, max_length=512)


class McpKeyVerifyOut(BaseModel):
    """Verification result carrying key scopes when valid."""

    valid: bool
    reason: str | None = None
    key_id: str | None = None
    name: str | None = None
    prefix: str | None = None
    project_ids: list[str] = []
    allowed_tools: list[str] = []
    rate_limit: int | None = None
    expires_at: str | None = None


@router.get("", response_model=list[McpKeyOut], summary="List scoped MCP API keys")
def list_mcp_keys(db: Session = Depends(get_db)) -> list[dict]:
    """Return metadata for all MCP API keys ordered newest first."""
    now = utcnow()
    rows = db.scalars(select(McpApiKey).order_by(McpApiKey.created_at.desc()))
    return [_key_view(row, now) for row in rows]


@router.post("", response_model=McpKeyCreateOut, status_code=201,
             summary="Create a scoped MCP API key and return its token once")
def create_mcp_key(body: McpKeyIn, request: Request, db: Session = Depends(get_db)) -> dict:
    """Generate a loom_mcp_ API key, store only its SHA-256 hash, and return plaintext once."""
    now = utcnow()
    expires_at = aware(body.expires_at)
    if expires_at is not None and expires_at <= now:
        raise ValidationFailed("expires_at must be in the future", field="expires_at")

    key_id = f"mcpk_{secrets.token_hex(8)}"
    secret = secrets.token_urlsafe(32)
    token = f"{TOKEN_PREFIX}{key_id}_{secret}"
    row = McpApiKey(
        id=key_id,
        name=body.name,
        key_hash=_hash_token(token),
        project_ids=list(body.project_ids),
        allowed_tools=list(body.allowed_tools),
        rate_limit=body.rate_limit,
        expires_at=expires_at,
        created_at=now,
    )
    db.add(row)
    db.commit()
    db.refresh(row)

    project_id = body.project_ids[0] if len(body.project_ids) == 1 else None
    audit.record("mcp_key.create", actor_user_id=_actor(request), project_id=project_id, target=key_id)
    payload = _key_view(row, now)
    payload["token"] = token
    return payload


@router.delete("/{key_id}", response_model=McpKeyOut, summary="Revoke a scoped MCP API key")
def revoke_mcp_key(key_id: str, request: Request, db: Session = Depends(get_db)) -> dict:
    """Revoke an existing MCP API key by setting revoked_at."""
    row = db.get(McpApiKey, key_id)
    if row is None:
        raise NotFoundError(f"MCP API key '{key_id}' not found", field="id")
    now = utcnow()
    if row.revoked_at is None:
        row.revoked_at = now
        db.commit()
        db.refresh(row)
        project_id = row.project_ids[0] if len(row.project_ids or []) == 1 else None
        audit.record("mcp_key.revoke", actor_user_id=_actor(request), project_id=project_id, target=key_id)
    return _key_view(row, now)


@router.post("/verify", response_model=McpKeyVerifyOut,
             summary="Verify a Layer 1 MCP API key and return its active scopes")
def verify_mcp_key(body: McpKeyVerifyIn, request: Request, db: Session = Depends(get_db)) -> dict:
    """Validate a plaintext loom_mcp_ token by SHA-256 hash lookup, revocation, and expiry."""
    principal = getattr(request.state, "principal", None)
    if principal is None or (not principal.service and principal.role not in ("admin", "owner")):
        raise AuthorizationError("service or admin role is required to verify MCP keys")

    token = body.token.strip()
    if not token.startswith(TOKEN_PREFIX):
        return {"valid": False, "reason": "invalid_format"}

    digest = _hash_token(token)
    row = db.scalar(select(McpApiKey).where(McpApiKey.key_hash == digest))
    if row is None or not hmac.compare_digest(row.key_hash, digest):
        return {"valid": False, "reason": "invalid_key"}
    if row.revoked_at is not None:
        return {"valid": False, "reason": "revoked"}

    now = utcnow()
    expires = aware(row.expires_at)
    if expires is not None and expires <= now:
        return {"valid": False, "reason": "expired"}

    return {
        "valid": True,
        "key_id": row.id,
        "name": row.name,
        "prefix": _key_prefix(row.id),
        "project_ids": list(row.project_ids or []),
        "allowed_tools": list(row.allowed_tools or []),
        "rate_limit": row.rate_limit,
        "expires_at": iso(row.expires_at),
    }
