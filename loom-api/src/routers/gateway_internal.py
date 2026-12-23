"""Internal routes for loom-gateway. Reachable only with the gateway service token (rbac.middleware).

Operators, agents and the shared API token cannot call these: the response carries a plaintext provider secret.
"""
from fastapi import APIRouter, Depends, Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from credentials import resolve
from lib.db import get_db

router = APIRouter(tags=["gateway-internal"])


class ResolveIn(BaseModel):
    project_id: str = Field(min_length=1, max_length=64)
    provider: str = Field(min_length=1, max_length=60)
    exclude: list[str] = Field(default_factory=list, max_length=32)
    role: str | None = Field(default=None, max_length=64)
    estimated_tokens: int = Field(default=0, ge=0)


class ResolvedOut(BaseModel):
    credential_id: str
    provider: str
    secret: str = Field(repr=False)


class ResolveOut(BaseModel):
    credential: ResolvedOut | None


@router.post("/api/internal/gateway/credential", response_model=ResolveOut,
             summary="Resolve one provider credential from the project's pools (gateway only)")
def resolve_credential(body: ResolveIn, response: Response, db: Session = Depends(get_db)) -> dict:
    response.headers["Cache-Control"] = "no-store"
    found = resolve.resolve(
        db,
        body.project_id,
        body.provider,
        frozenset(body.exclude),
        role=body.role,
        estimated_tokens=body.estimated_tokens,
    )
    if found is None:
        return {"credential": None}
    return {"credential": {"credential_id": found["id"], "provider": found["provider"],
                           "secret": found["secret"]}}
