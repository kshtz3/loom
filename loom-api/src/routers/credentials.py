"""Credential, pool and usage routes. Responses carry the masked secret only."""
from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from credentials import probe, rotator, service
from credentials.crypto import MIN_SECRET_LENGTH
from credentials.selection import Requirements
from lib.db import get_db

router = APIRouter(tags=["credentials"])


class CredentialIn(BaseModel):
    provider: str = Field(min_length=1, max_length=60)
    secret: str = Field(min_length=MIN_SECRET_LENGTH, max_length=4096, repr=False)
    request_limit: int | None = Field(default=None, ge=1, le=2_000_000_000)
    token_limit: int | None = Field(default=None, ge=1)
    budget_cents: int | None = Field(default=None, ge=0, le=2_000_000_000)
    rpm_limit: int | None = Field(default=None, ge=1, le=10_000_000)
    tpm_limit: int | None = Field(default=None, ge=1)
    daily_cost_micro: int | None = Field(default=None, ge=0)
    allowed_roles: list[str] | None = Field(default=None, max_length=64)


class LimitsPatch(BaseModel):
    request_limit: int | None = Field(default=None, ge=1, le=2_000_000_000)
    token_limit: int | None = Field(default=None, ge=1)
    budget_cents: int | None = Field(default=None, ge=0, le=2_000_000_000)
    rpm_limit: int | None = Field(default=None, ge=1, le=10_000_000)
    tpm_limit: int | None = Field(default=None, ge=1)
    daily_cost_micro: int | None = Field(default=None, ge=0)
    allowed_roles: list[str] | None = Field(default=None, max_length=64)


class SecretIn(BaseModel):
    secret: str = Field(min_length=MIN_SECRET_LENGTH, max_length=4096, repr=False)


class PoolIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)


class BindIn(BaseModel):
    credential_id: str


class SelectIn(BaseModel):
    provider: str | None = None
    exclude: list[str] = []


class CredentialOut(BaseModel):
    id: str
    provider: str
    masked: str
    request_limit: int | None
    token_limit: int | None
    budget_cents: int | None
    rpm_limit: int | None = None
    tpm_limit: int | None = None
    daily_cost_micro: int | None = None
    allowed_roles: list[str] | None = None
    created_at: str | None


class RotationOut(BaseModel):
    credential: CredentialOut
    rotated_at: str
class PoolOut(BaseModel):
    id: str
    project_id: str
    name: str
    credential_ids: list[str]


class UsageOut(BaseModel):
    credential_id: str
    masked: str
    window_start: str | None
    requests: int
    tokens: int
    cost_cents: int
    headroom: dict[str, int | None]


class ProbeCheck(BaseModel):
    ok: bool
    detail: str


class ProbeOut(BaseModel):
    credential_id: str
    provider: str
    masked: str
    ok: bool
    checks: dict[str, ProbeCheck]
    models: list[str]
    headroom: dict[str, int | None]


class SelectionOut(BaseModel):
    credential: CredentialOut | None


def _actor(request: Request) -> str | None:
    """User id placed on the request by the auth layer, when one is present."""
    return getattr(request.state, "user_id", None)


@router.post("/api/credentials", response_model=CredentialOut, status_code=201,
             summary="Create an encrypted credential")
def create_credential(body: CredentialIn, request: Request, db: Session = Depends(get_db)) -> dict:
    limits = body.model_dump(
        include={
            "request_limit",
            "token_limit",
            "budget_cents",
            "rpm_limit",
            "tpm_limit",
            "daily_cost_micro",
            "allowed_roles",
        }
    )
    return service.create_credential(db, body.provider, body.secret, limits, _actor(request))


@router.get("/api/credentials", response_model=list[CredentialOut], summary="List credentials, masked")
def list_credentials(db: Session = Depends(get_db)) -> list[dict]:
    return service.list_credentials(db)


@router.patch("/api/credentials/{credential_id}", response_model=CredentialOut,
              summary="Change credential limits")
def update_limits(credential_id: str, body: LimitsPatch, request: Request,
                  db: Session = Depends(get_db)) -> dict:
    limits = body.model_dump(exclude_unset=True)
    return service.update_limits(db, credential_id, limits, _actor(request))


@router.put("/api/credentials/{credential_id}/secret", response_model=CredentialOut,
            summary="Replace a credential secret")
def replace_secret(credential_id: str, body: SecretIn, request: Request,
                   db: Session = Depends(get_db)) -> dict:
    return service.replace_secret(db, credential_id, body.secret, _actor(request))


@router.post("/api/credentials/{credential_id}/rotate", response_model=RotationOut,
             summary="Rotate a credential secret without stopping running agents")
def rotate_credential(credential_id: str, body: SecretIn, request: Request,
                      db: Session = Depends(get_db)) -> dict:
    return rotator.rotate(db, credential_id, body.secret, _actor(request))
@router.delete("/api/credentials/{credential_id}", status_code=204, summary="Delete a credential")
def delete_credential(credential_id: str, request: Request, db: Session = Depends(get_db)) -> Response:
    service.delete_credential(db, credential_id, _actor(request))
    return Response(status_code=204)


@router.get("/api/credentials/{credential_id}/usage", response_model=UsageOut,
            summary="Current usage window and headroom of a credential")
def credential_usage(credential_id: str, db: Session = Depends(get_db)) -> dict:
    return service.usage_view(db, credential_id)


@router.post("/api/credentials/{credential_id}/test", response_model=ProbeOut,
             summary="Probe a credential: decryption, gateway, provider models and headroom")
def test_credential(credential_id: str, request: Request, db: Session = Depends(get_db)) -> dict:
    return probe.probe(db, credential_id, _actor(request))


@router.post("/api/projects/{project_id}/credential-pools", response_model=PoolOut, status_code=201,
             summary="Create a credential pool in a project")
def create_pool(project_id: str, body: PoolIn, request: Request, db: Session = Depends(get_db)) -> dict:
    return service.create_pool(db, project_id, body.name, _actor(request))


@router.get("/api/projects/{project_id}/credential-pools", response_model=list[PoolOut],
            summary="List the credential pools of a project")
def list_pools(project_id: str, db: Session = Depends(get_db)) -> list[dict]:
    return service.list_pools(db, project_id)


@router.delete("/api/credential-pools/{pool_id}", status_code=204, summary="Delete a credential pool")
def delete_pool(pool_id: str, request: Request, db: Session = Depends(get_db)) -> Response:
    service.delete_pool(db, pool_id, _actor(request))
    return Response(status_code=204)


@router.post("/api/credential-pools/{pool_id}/members", response_model=PoolOut,
             summary="Bind a credential to a pool")
def bind_credential(pool_id: str, body: BindIn, request: Request, db: Session = Depends(get_db)) -> dict:
    return service.bind(db, pool_id, body.credential_id, _actor(request))


@router.delete("/api/credential-pools/{pool_id}/members/{credential_id}", response_model=PoolOut,
               summary="Remove a credential from a pool")
def unbind_credential(pool_id: str, credential_id: str, request: Request,
                      db: Session = Depends(get_db)) -> dict:
    return service.unbind(db, pool_id, credential_id, _actor(request))


@router.post("/api/credential-pools/{pool_id}/select", response_model=SelectionOut,
             summary="Select the eligible credential with the most headroom")
def select_credential(pool_id: str, body: SelectIn, db: Session = Depends(get_db)) -> dict:
    chosen = service.select_for_pool(db, pool_id, Requirements(provider=body.provider),
                                     frozenset(body.exclude))
    return {"credential": chosen}
