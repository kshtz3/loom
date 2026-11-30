"""Session tokens: HS256 JWTs backed by a session row that carries the idle deadline.

The JWT `exp` is the absolute limit. The row's `expires_at` is the sliding idle deadline and is
pushed forward on every authenticated request, so a token dies after the idle time without use
or after the absolute time, whichever comes first. Logout revokes the row.
"""
import hashlib
import hmac
import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta

import jwt
from sqlalchemy.orm import Session

from config import settings
from lib.timeutil import aware, utcnow
from models.identity import User, UserSession

ALGORITHM = "HS256"
_REQUIRED_CLAIMS = ["exp", "sub", "sid"]


@dataclass(frozen=True)
class Principal:
    """The authenticated caller attached to a request."""

    user_id: str
    role: str
    session_id: str = ""
    service: bool = False


def _secret() -> str:
    """Signing secret: LOOM_SIGNING_KEY when set, otherwise derived from LOOM_API_TOKEN."""
    base = settings.signing_key or settings.api_token
    return hashlib.sha256(f"loom-session|{base}".encode()).hexdigest()


def _digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def issue(db: Session, user: User, now: datetime | None = None) -> tuple[str, datetime]:
    """Create a session row and return the signed token with its absolute expiry."""
    moment = now or utcnow()
    absolute = moment + timedelta(hours=settings.session_absolute_hours)
    session_id = secrets.token_hex(16)
    claims = {"sub": user.id, "sid": session_id, "iat": int(moment.timestamp()),
              "exp": int(absolute.timestamp())}
    token = jwt.encode(claims, _secret(), algorithm=ALGORITHM)
    db.add(UserSession(id=session_id, user_id=user.id, token_hash=_digest(token), created_at=moment,
                       expires_at=moment + timedelta(minutes=settings.session_idle_minutes)))
    db.commit()
    return token, absolute


def _claims(token: str) -> dict | None:
    try:
        return jwt.decode(token, _secret(), algorithms=[ALGORITHM], options={"require": _REQUIRED_CLAIMS})
    except jwt.PyJWTError:
        return None


def _live_session(db: Session, claims: dict, token: str, now: datetime) -> UserSession | None:
    row = db.get(UserSession, claims["sid"])
    if row is None or row.revoked_at is not None or row.user_id != claims["sub"]:
        return None
    if not hmac.compare_digest(row.token_hash, _digest(token)):
        return None
    expires = aware(row.expires_at)
    return row if expires is not None and expires > now else None


def resolve(db: Session, token: str | None, now: datetime | None = None) -> Principal | None:
    """Validate a token, extend the idle deadline and return the caller, or None."""
    if not token:
        return None
    claims = _claims(token)
    if claims is None:
        return None
    moment = now or utcnow()
    row = _live_session(db, claims, token, moment)
    if row is None:
        return None
    user = db.get(User, row.user_id)
    if user is None or not user.is_active:
        return None
    row.expires_at = moment + timedelta(minutes=settings.session_idle_minutes)
    db.flush()
    return Principal(user_id=user.id, role=user.role, session_id=row.id)


def revoke(db: Session, session_id: str) -> None:
    row = db.get(UserSession, session_id)
    if row is not None and row.revoked_at is None:
        row.revoked_at = utcnow()
        db.commit()


STREAM_PURPOSE = "sse"
STREAM_TOKEN_SECONDS = 900


def issue_stream_token(principal: Principal, now: datetime | None = None) -> str:
    """Short-lived token for the event stream cookie. Works only for the stream path.

    It carries the session id, so logging out (or an idle expiry) ends stream access too.
    It is never the session bearer token, which is not exposed to the cookie jar.
    """
    moment = now or utcnow()
    claims = {"sub": principal.user_id, "sid": principal.session_id, "purpose": STREAM_PURPOSE,
              "iat": int(moment.timestamp()), "exp": int(moment.timestamp()) + STREAM_TOKEN_SECONDS}
    return jwt.encode(claims, _secret(), algorithm=ALGORITHM)


def resolve_stream(db: Session, token: str | None, now: datetime | None = None) -> Principal | None:
    """Validate a stream cookie token against its live session. Does not extend the idle deadline."""
    claims = _claims(token) if token else None
    if claims is None or claims.get("purpose") != STREAM_PURPOSE:
        return None
    row = db.get(UserSession, claims["sid"])
    if row is None or row.revoked_at is not None or row.user_id != claims["sub"]:
        return None
    expires = aware(row.expires_at)
    if expires is None or expires <= (now or utcnow()):
        return None
    user = db.get(User, row.user_id)
    if user is None or not user.is_active:
        return None
    return Principal(user_id=user.id, role=user.role, session_id=row.id)
