"""Reset an owner's password. Bootstrap sets the password only while the users table is empty.

Usage (inside the container):
  LOOM_OWNER_NEW_PASSWORD=... python -m maintenance.reset_owner [--email owner@example.com]
  echo "new password" | python -m maintenance.reset_owner
The new password comes from LOOM_OWNER_NEW_PASSWORD or the first line of stdin. It is never printed
or logged. Every attempt is written to the audit log, and the owner's open sessions are revoked.
"""
import argparse
import logging
import sys
from typing import TextIO

from sqlalchemy import update
from sqlalchemy.orm import Session

from config import settings
from lib.db import session_scope
from lib.exceptions import LoomError, NotFoundError, ValidationFailed
from lib.timeutil import utcnow
from models.identity import UserSession
from rbac import accounts
from services import audit

logger = logging.getLogger("loom.reset_owner")
ACTION = "owner.password_reset"
EXIT_OK, EXIT_FAILED, EXIT_NO_PASSWORD = 0, 1, 2


def read_password(stream: TextIO) -> str:
    """The configured password, else the first line of `stream`, else an empty string."""
    return settings.owner_new_password or stream.readline().rstrip("\r\n")


def reset(db: Session, email: str, password: str) -> str:
    """Set a new password for the owner with `email`, revoke their sessions and return the user id."""
    user = accounts.find_by_email(db, email)
    if user is None or user.role != "owner":
        raise NotFoundError(f"no owner account for {accounts.normalize_email(email)}")
    if len(password) < accounts.MIN_PASSWORD_LENGTH:
        raise ValidationFailed(f"password needs at least {accounts.MIN_PASSWORD_LENGTH} characters",
                               field="password")
    user.password_hash = accounts.hash_password(password)
    user.is_active = True
    db.execute(update(UserSession).where(UserSession.user_id == user.id, UserSession.revoked_at.is_(None))
               .values(revoked_at=utcnow()))
    db.commit()
    return user.id


def main(argv: list[str] | None = None, stream: TextIO | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--email", default=settings.bootstrap_admin_email, help="owner account to reset")
    args = parser.parse_args(argv)
    password = read_password(stream or sys.stdin)
    if not password:
        logger.error("no password supplied: set LOOM_OWNER_NEW_PASSWORD or pipe it on stdin")
        return EXIT_NO_PASSWORD
    target = f"user:{accounts.normalize_email(args.email)}"
    try:
        with session_scope() as db:
            reset(db, args.email, password)
    except LoomError as exc:
        audit.record(ACTION, target=target, outcome="failure")
        logger.error("reset refused: %s", exc)
        return EXIT_FAILED
    audit.record(ACTION, target=target, outcome="success")
    logger.info("password reset for %s", args.email)
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
