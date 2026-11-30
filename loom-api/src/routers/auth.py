"""Login, logout and the current session."""
from fastapi import APIRouter, Depends, Request
from sqlalchemy.orm import Session

from config import settings
from lib.db import get_db
from lib.exceptions import AuthenticationError
from lib.timeutil import iso
from rbac import accounts, sessions
from rbac.schemas import LoginIn, LoginOut, LogoutOut, UserOut
from services import audit

router = APIRouter(prefix="/api/auth", tags=["auth"])


@router.post("/login", summary="Sign in and receive a session token", response_model=LoginOut)
def login(body: LoginIn, db: Session = Depends(get_db)) -> dict:
    email = body.email or settings.bootstrap_admin_email
    user = accounts.authenticate(db, email, body.password)
    if user is None:
        audit.record("auth.login", target=email[:240], outcome="failure")
        raise AuthenticationError("invalid email or password")
    token, expires = sessions.issue(db, user)
    audit.record("auth.login", actor_user_id=user.id, target=user.email)
    return {"access_token": token, "token_type": "bearer", "expires_at": iso(expires),
            "user": accounts.user_json(user)}


@router.post("/logout", summary="Revoke the current session", response_model=LogoutOut)
def logout(request: Request, db: Session = Depends(get_db)) -> dict:
    principal = request.state.principal
    if principal.session_id:
        sessions.revoke(db, principal.session_id)
        audit.record("auth.logout", actor_user_id=principal.user_id)
    return {"logged_out": True}


@router.get("/me", summary="Describe the signed-in user", response_model=UserOut)
def me(request: Request, db: Session = Depends(get_db)) -> dict:
    principal = request.state.principal
    if principal.service:
        return {"id": principal.user_id, "email": "", "display_name": "Internal service",
                "role": principal.role, "is_active": True, "created_at": None, "last_login_at": None}
    return accounts.user_json(accounts.get_user(db, principal.user_id))
