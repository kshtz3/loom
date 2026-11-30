"""Owner password reset command: audited, never prints the password, revokes sessions."""
import io
from datetime import timedelta

import pytest
from sqlalchemy import delete, select

from config import settings
from lib.db import SessionLocal
from lib.timeutil import new_id, utcnow
from maintenance import reset_owner
from models.audit_log import AuditLog
from models.identity import User, UserSession
from rbac import accounts

OLD = "old-password-12345"
NEW = "brand-new-secret-9876"
EMAIL = "owner-reset@loom.test"


@pytest.fixture
def db():
    session = SessionLocal()
    session.execute(delete(User))
    session.commit()
    yield session
    session.close()


@pytest.fixture(autouse=True)
def _no_env_password(monkeypatch):
    monkeypatch.setattr(settings, "owner_new_password", "")


def _owner(db, role: str = "owner") -> User:
    return accounts.create_user(db, email=EMAIL, password=OLD, role=role)


def _audit(db) -> list[AuditLog]:
    return list(db.scalars(select(AuditLog).where(AuditLog.action == reset_owner.ACTION).order_by(AuditLog.id)))


def test_reset_from_stdin_changes_password_and_audits(db, capsys) -> None:
    owner = _owner(db)
    before = len(_audit(db))
    assert reset_owner.main(["--email", EMAIL], io.StringIO(NEW + "\n")) == 0
    db.expire_all()
    assert accounts.authenticate(db, EMAIL, NEW) is not None and accounts.authenticate(db, EMAIL, OLD) is None
    entries = _audit(db)[before:]
    assert [(e.outcome, e.target) for e in entries] == [("success", f"user:{EMAIL}")]
    captured = capsys.readouterr()
    assert NEW not in captured.out + captured.err and OLD not in captured.out + captured.err
    assert owner.id


def test_reset_from_setting_and_open_sessions_are_revoked(db, monkeypatch) -> None:
    owner = _owner(db)
    db.add(UserSession(id=new_id("ses"), user_id=owner.id, token_hash="h" * 64,
                       expires_at=utcnow() + timedelta(hours=1)))
    db.commit()
    monkeypatch.setattr(settings, "owner_new_password", NEW)
    assert reset_owner.main(["--email", EMAIL], io.StringIO("")) == 0
    db.expire_all()
    assert db.scalar(select(UserSession.revoked_at).where(UserSession.user_id == owner.id)) is not None


def test_no_password_exits_without_change(db) -> None:
    _owner(db)
    assert reset_owner.main(["--email", EMAIL], io.StringIO("")) == reset_owner.EXIT_NO_PASSWORD
    assert accounts.authenticate(db, EMAIL, OLD) is not None


def test_short_password_is_refused_and_audited(db) -> None:
    _owner(db)
    before = len(_audit(db))
    assert reset_owner.main(["--email", EMAIL], io.StringIO("short\n")) == reset_owner.EXIT_FAILED
    assert accounts.authenticate(db, EMAIL, OLD) is not None
    assert [e.outcome for e in _audit(db)[before:]] == ["failure"]


def test_unknown_or_non_owner_account_is_refused(db) -> None:
    _owner(db, role="admin")
    assert reset_owner.main(["--email", EMAIL], io.StringIO(NEW)) == reset_owner.EXIT_FAILED
    assert reset_owner.main(["--email", "nobody@loom.test"], io.StringIO(NEW)) == reset_owner.EXIT_FAILED
    assert accounts.authenticate(db, EMAIL, OLD) is not None
