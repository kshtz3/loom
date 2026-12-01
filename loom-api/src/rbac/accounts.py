"""Individual accounts: Argon2id hashing, creation, authentication, memberships and bootstrap."""
import logging

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from config import settings
from lib.exceptions import ConflictError, NotFoundError, ValidationFailed
from lib.timeutil import iso, new_id, utcnow
from models.agent import Agent
from models.comms import AgentMessage
from models.coordination import Approval
from models.credential import CredentialPool
from models.execution_profile import ExecutionProfile
from models.identity import ProjectMembership, User
from models.preset import Preset
from models.project import Project
from models.run import Run
from models.work import Mission, Task
from rbac.policy import PRIVILEGED_ROLES, is_valid_role
from rbac.sessions import Principal

logger = logging.getLogger("loom.rbac")

_HASHER = PasswordHasher()
# Verifying against this hash when an account does not exist keeps login timing uniform.
_TIMING_HASH = _HASHER.hash("loom-timing-equaliser")
MIN_PASSWORD_LENGTH = 12
_OWNED_MODELS = {"tasks": Task, "missions": Mission, "runs": Run, "credential_pools": CredentialPool,
                 "approvals": Approval, "presets": Preset,
                 "execution_profiles": ExecutionProfile, "agent_messages": AgentMessage}


def hash_password(password: str) -> str:
    """Salted Argon2id hash in the standard encoded format."""
    return _HASHER.hash(password)


def verify_password(encoded: str, password: str) -> bool:
    try:
        return _HASHER.verify(encoded, password)
    except (VerificationError, InvalidHashError):
        return False


def normalize_email(email: str) -> str:
    return email.strip().lower()


def _require_role(role: str) -> None:
    if not is_valid_role(role):
        raise ValidationFailed(f"unknown role {role}", field="role")


def find_by_email(db: Session, email: str) -> User | None:
    return db.scalar(select(User).where(User.email == normalize_email(email)))


def create_user(db: Session, *, email: str, password: str, role: str = "viewer",
                display_name: str = "") -> User:
    _require_role(role)
    if len(password) < MIN_PASSWORD_LENGTH:
        raise ValidationFailed(f"password needs at least {MIN_PASSWORD_LENGTH} characters", field="password")
    address = normalize_email(email)
    if find_by_email(db, address) is not None:
        raise ConflictError(f"user {address} already exists", field="email")
    user = User(id=new_id("usr"), email=address, display_name=display_name or address,
                password_hash=hash_password(password), role=role)
    db.add(user)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise ConflictError(f"user {address} already exists", field="email") from exc
    return user


def authenticate(db: Session, email: str, password: str) -> User | None:
    """Return the active user when the password matches, otherwise None."""
    user = find_by_email(db, email)
    if user is None:
        verify_password(_TIMING_HASH, password)
        return None
    if not verify_password(user.password_hash, password) or not user.is_active:
        return None
    user.last_login_at = utcnow()
    db.commit()
    return user


def ensure_bootstrap_admin(db: Session) -> bool:
    """Create the first owner from LOOM_API_TOKEN when no user exists yet.

    The operator signs in with that token as the password, so an existing deployment keeps
    working. Once real accounts exist the token is not consulted again.
    """
    if db.scalar(select(func.count(User.id))):
        return False
    try:
        create_user(db, email=settings.bootstrap_admin_email, password=settings.api_token,
                    role="owner", display_name="Operator")
    except ConflictError:
        return False
    logger.info("Created bootstrap owner %s from LOOM_API_TOKEN", settings.bootstrap_admin_email)
    return True


def get_user(db: Session, user_id: str) -> User:
    user = db.get(User, user_id)
    if user is None:
        raise NotFoundError(f"user {user_id} not found")
    return user


def user_json(user: User) -> dict:
    return {"id": user.id, "email": user.email, "display_name": user.display_name,
            "role": user.role, "is_active": user.is_active, "created_at": iso(user.created_at),
            "last_login_at": iso(user.last_login_at)}


def set_membership(db: Session, user_id: str, project_id: str, role: str) -> ProjectMembership:
    _require_role(role)
    get_user(db, user_id)
    if db.get(Project, project_id) is None:
        raise NotFoundError(f"project {project_id} not found")
    row = db.get(ProjectMembership, (project_id, user_id))
    if row is None:
        row = ProjectMembership(project_id=project_id, user_id=user_id, role=role)
        db.add(row)
    else:
        row.role = role
    db.commit()
    return row


def remove_membership(db: Session, user_id: str, project_id: str) -> None:
    row = db.get(ProjectMembership, (project_id, user_id))
    if row is None:
        raise NotFoundError("membership not found")
    db.delete(row)
    db.commit()


def list_memberships(db: Session, user_id: str) -> list[ProjectMembership]:
    get_user(db, user_id)
    query = select(ProjectMembership).where(ProjectMembership.user_id == user_id)
    return list(db.scalars(query.order_by(ProjectMembership.project_id)))


def membership_role(db: Session, user_id: str, project_id: str | None) -> str | None:
    if project_id is None:
        return None
    row = db.get(ProjectMembership, (project_id, user_id))
    return row.role if row else None


def member_project_ids(db: Session, user_id: str) -> set[str]:
    return set(db.scalars(select(ProjectMembership.project_id).where(ProjectMembership.user_id == user_id)))


def restrict(query, column, allowed: set[str] | None, include_global: bool = False):
    """Limit a select to rows whose project is in `allowed`. None means no restriction.

    With `include_global`, rows that belong to no project (platform events) stay visible.
    """
    if allowed is None:
        return query
    clause = column.in_(allowed)
    return query.where(clause | column.is_(None)) if include_global else query.where(clause)


def visible_project_ids(db: Session, principal: Principal) -> set[str] | None:
    """Projects the caller may see. None means every project (admins, owners and services)."""
    if principal.service or principal.role in PRIVILEGED_ROLES:
        return None
    return member_project_ids(db, principal.user_id)


def project_of_record(db: Session, table: str, record_id: str) -> str | None:
    """The project that owns a task, mission, run or credential pool, or None when it is unknown."""
    if table == "agents":
        owner = func.coalesce(Agent.project_id, Agent.home_project_id)
        return db.scalar(select(owner).where(Agent.id == record_id))
    model = _OWNED_MODELS.get(table)
    if model is None:
        return None
    return db.scalar(select(model.project_id).where(model.id == record_id))
