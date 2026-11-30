"""User accounts and per-project memberships. The middleware limits these routes to admins."""
from fastapi import APIRouter, Depends, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from lib.db import get_db
from lib.exceptions import AuthorizationError
from models.identity import User
from rbac import accounts
from rbac.schemas import MembershipIn, MembershipOut, UserIn, UserOut, UserPatch
from services import audit

router = APIRouter(prefix="/api/users", tags=["users"])


def _guard_owner_role(request: Request, *roles: str | None) -> None:
    """Only an owner may grant, change or remove the owner role."""
    if "owner" in roles and request.state.principal.role != "owner":
        raise AuthorizationError("only an owner can manage owner accounts", field="role")


def _actor(request: Request) -> str:
    return request.state.principal.user_id


@router.get("", summary="List user accounts", response_model=list[UserOut])
def list_users(db: Session = Depends(get_db)) -> list[dict]:
    return [accounts.user_json(u) for u in db.scalars(select(User).order_by(User.email))]


@router.post("", summary="Create a user account", response_model=UserOut, status_code=201)
def create_user(body: UserIn, request: Request, db: Session = Depends(get_db)) -> dict:
    _guard_owner_role(request, body.role)
    user = accounts.create_user(db, email=body.email, password=body.password, role=body.role,
                                display_name=body.display_name)
    audit.record("user.create", actor_user_id=_actor(request), target=user.id)
    return accounts.user_json(user)


@router.patch("/{user_id}", summary="Change a user's role, state or password", response_model=UserOut)
def update_user(user_id: str, body: UserPatch, request: Request, db: Session = Depends(get_db)) -> dict:
    user = accounts.get_user(db, user_id)
    _guard_owner_role(request, user.role, body.role)
    if body.role is not None:
        user.role = body.role
    if body.display_name is not None:
        user.display_name = body.display_name
    if body.is_active is not None:
        user.is_active = body.is_active
    if body.password is not None:
        user.password_hash = accounts.hash_password(body.password)
    db.commit()
    audit.record("user.update", actor_user_id=_actor(request), target=user.id)
    return accounts.user_json(user)


@router.get("/{user_id}/memberships", summary="List a user's project memberships",
            response_model=list[MembershipOut])
def list_memberships(user_id: str, db: Session = Depends(get_db)) -> list[dict]:
    return [{"project_id": m.project_id, "user_id": m.user_id, "role": m.role}
            for m in accounts.list_memberships(db, user_id)]


@router.put("/{user_id}/memberships/{project_id}", summary="Grant or change a project membership",
            response_model=MembershipOut)
def put_membership(user_id: str, project_id: str, body: MembershipIn, request: Request,
                   db: Session = Depends(get_db)) -> dict:
    row = accounts.set_membership(db, user_id, project_id, body.role)
    audit.record("membership.set", actor_user_id=_actor(request), project_id=project_id,
                 target=f"{user_id}:{body.role}")
    return {"project_id": row.project_id, "user_id": row.user_id, "role": row.role}


@router.delete("/{user_id}/memberships/{project_id}", summary="Remove a project membership")
def delete_membership(user_id: str, project_id: str, request: Request,
                      db: Session = Depends(get_db)) -> dict:
    accounts.remove_membership(db, user_id, project_id)
    audit.record("membership.remove", actor_user_id=_actor(request), project_id=project_id, target=user_id)
    return {"removed": True}
